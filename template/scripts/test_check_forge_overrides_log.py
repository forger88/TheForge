"""Guard tests for check_forge_overrides_log.py: each goes red with the rule it names removed.

Every case builds its own throwaway git repository through `clean_git_env`, as `_git_subprocess`'s
docstring requires, so a leaked pre-commit-hook environment never redirects git at the real repo.

    python3 scripts/test_check_forge_overrides_log.py
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_forge_overrides_log as guard  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

RULES = """# Forge-owned, seeded and project-owned files

## Seeded files

These are pure data, which a project edits as part of normal work:
- `scripts/baseline.json`

## Project rules go in project-owned files
"""

LOG_HEAD = """# Forge overrides

## Entry shape

```md
### <path of the forge-owned file>

**Changed:** x
```

## Overrides

"""


def entry(path: str, text: str = "kept ours") -> str:
    return f"### `{path}`\n\n**Changed:** {text}\n\n"


class Project:
    """A throwaway project whose forge-owned file `.forge/a.md` upstream renders as 'upstream\\n'."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.write(".copier-answers.yml", "_commit: v1\n_src_path: x\n")
        self.write(".forge/forge-overrides.md", RULES)
        self.write("docs/forge-overrides.md", LOG_HEAD)
        self.write(".forge/a.md", "upstream\n")
        self.write("scripts/baseline.json", "{}\n")
        self.write("scripts/mine.py", "project only\n")
        self.write_manifest("v1", [".forge/a.md", "scripts/baseline.json"], contents={".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"})

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True, env=clean_git_env(), check=True)
        return done.stdout.strip()

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def write_manifest(
        self,
        commit: str,
        paths: list[str],
        contents: dict[str, str],
        seeded: tuple[str, ...] | None = ("scripts/baseline.json",),
        answers: str | None = None,
    ) -> None:
        """`answers` is the answers text the manifest claims it was rendered from, recorded as its blob id."""
        scratch = self.root / ".scratch-blob"
        files = {}
        for path in paths:
            scratch.write_text(contents[path], encoding="utf-8")
            files[path] = guard.git_blob_id(scratch)
        scratch.unlink()
        manifest: dict[str, object] = {"_commit": commit, "files": files}
        if answers is not None:
            scratch.write_text(answers, encoding="utf-8")
            manifest["answers"] = guard.git_blob_id(scratch)
            scratch.unlink()
        if seeded is not None:
            manifest["seeded"] = list(seeded)
        self.write("forge-manifest.json", json.dumps(manifest))

    def commit(self, message: str = "c") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def stage(self) -> None:
        self.git("add", "-A")

    def as_origin_main(self) -> None:
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def check(self, range_arg: str | None = None) -> tuple[list[str], list[str]]:
        return guard.check(self.root, range_arg)

    def run_main(self, *argv: str) -> tuple[int, str]:
        err = io.StringIO()
        old = Path.cwd()
        os.chdir(self.root)
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = guard.main(list(argv))
        finally:
            os.chdir(old)
        return code, err.getvalue()


class ProjectCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Project(Path(tmp.name))

    def baseline(self) -> None:
        """A first commit of the untouched render, as `origin/main`."""
        self.p.commit("base")
        self.p.as_origin_main()


class StateRule(ProjectCase):
    def test_an_untouched_render_passes(self) -> None:
        self.p.stage()
        self.assertEqual(self.p.check(), ([], []))

    def test_unlogged_divergent_file_fails(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.p.stage()
        violations, _ = self.p.check()
        self.assertEqual(len(violations), 1)
        self.assertIn(".forge/a.md differs", violations[0])

    def test_a_logged_divergent_file_passes(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md"))
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_deleted_forge_file_needs_entry(self) -> None:
        self.baseline()
        (self.p.root / ".forge/a.md").unlink()
        self.p.stage()
        self.assertIn(".forge/a.md differs", self.p.check()[0][0])

    def test_project_only_script_not_in_manifest_is_ignored(self) -> None:
        self.baseline()
        self.p.write("scripts/mine.py", "edited, never upstream's\n")
        self.p.write("scripts/new_project_script.py", "x\n")
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_seeded_file_edit_needs_no_entry(self) -> None:
        self.baseline()
        self.p.write("scripts/baseline.json", '{"grown": 1}\n')
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_a_commit_cannot_exempt_a_file_by_adding_it_to_its_own_seeded_list(self) -> None:
        """The seeded set comes from the manifest (upstream's render), not the commit judged."""
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.p.write(".forge/forge-overrides.md", RULES.replace("- `scripts/baseline.json`\n", "- `scripts/baseline.json`\n- `.forge/a.md`\n"))
        self.p.stage()
        violations, _ = self.p.check()
        self.assertEqual(len(violations), 1)
        self.assertIn(".forge/a.md differs", violations[0])

    def test_a_manifest_with_no_seeded_list_falls_back_to_the_target_with_a_warning(self) -> None:
        self.p.write_manifest("v1", [".forge/a.md", "scripts/baseline.json"], {".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"}, seeded=None)
        self.baseline()
        self.p.write("scripts/baseline.json", '{"grown": 1}\n')
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual(violations, [])
        self.assertTrue(any("no 'seeded' list" in w for w in warnings))

    def test_a_malformed_seeded_list_exits_2(self) -> None:
        self.p.write("forge-manifest.json", json.dumps({"_commit": "v1", "files": {}, "seeded": "scripts/baseline.json"}))
        self.p.stage()
        self.assertEqual(self.p.run_main("check")[0], 2)

    def test_a_seeded_list_with_a_non_string_item_exits_2_as_malformed(self) -> None:
        for seeded in ([1], ["scripts/baseline.json", 2], [None], [["scripts/baseline.json"]]):
            with self.subTest(seeded=seeded):
                self.p.write("forge-manifest.json", json.dumps({"_commit": "v1", "files": {}, "seeded": seeded}))
                self.p.stage()
                status, output = self.p.run_main("check")
                self.assertEqual(status, 2, output)
                self.assertIn("malformed", output)

    def test_an_unbackticked_entry_heading_is_named_in_the_message(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + "### .forge/a.md\n\n**Changed:** x\n")
        self.p.stage()
        message = self.p.check()[0][0]
        self.assertIn("without backticks", message)

    def test_a_longer_path_in_a_heading_is_not_taken_for_the_file(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + "### .forge/a.md.bak\n\n**Changed:** x\n")
        self.p.stage()
        self.assertNotIn("backticks", self.p.check()[0][0])

    def test_a_missing_entry_gets_no_backtick_hint(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.p.stage()
        self.assertNotIn("backticks", self.p.check()[0][0])

    def test_entry_shape_example_heading_is_not_an_entry(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD.replace("<path of the forge-owned file>", "`.forge/a.md`"))
        self.p.stage()
        self.assertIn(".forge/a.md differs", self.p.check()[0][0])

    def test_a_heading_with_no_backticked_path_never_satisfies_the_check(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + "### .forge/a.md\n\n**Changed:** x\n")
        self.p.stage()
        self.assertEqual(len(self.p.check()[0]), 1)

    def test_one_entry_may_name_several_files_in_one_heading(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("scripts/baseline.json", "{}\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry("scripts/other.md` and `.forge/a.md"))
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_staged_changes_are_judged_not_the_working_tree(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.assertEqual(self.p.check()[0], [], "an unstaged edit is not in the commit")


class ChangeRule(ProjectCase):
    def logged_divergence_on_main(self) -> None:
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md") + entry(".forge/b.md", "other"))
        self.baseline()

    def test_edit_to_logged_file_without_touching_its_entry_fails(self) -> None:
        self.logged_divergence_on_main()
        self.p.write(".forge/a.md", "ours again\n")
        self.p.stage()
        violations, _ = self.p.check()
        self.assertEqual(len(violations), 1)
        self.assertIn("its entry", violations[0])

    def test_editing_a_neighbouring_entry_does_not_count(self) -> None:
        self.logged_divergence_on_main()
        self.p.write(".forge/a.md", "ours again\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md") + entry(".forge/b.md", "other, edited"))
        self.p.stage()
        self.assertEqual(len(self.p.check()[0]), 1)

    def test_edit_with_its_entry_touched_passes(self) -> None:
        self.logged_divergence_on_main()
        self.p.write(".forge/a.md", "ours again\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md", "kept ours, tightened") + entry(".forge/b.md", "other"))
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_a_later_commit_on_the_branch_repairs_an_earlier_one(self) -> None:
        self.logged_divergence_on_main()
        self.p.write(".forge/a.md", "ours again\n")
        self.p.commit("edit")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md", "now explained") + entry(".forge/b.md", "other"))
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_an_unchanged_logged_file_needs_no_new_log_line(self) -> None:
        self.logged_divergence_on_main()
        self.p.write("scripts/mine.py", "unrelated\n")
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_deleting_a_logged_file_must_touch_its_entry(self) -> None:
        self.logged_divergence_on_main()
        (self.p.root / ".forge/a.md").unlink()
        self.p.stage()
        self.assertIn("its entry", self.p.check()[0][0])

    def test_an_earlier_entry_edit_does_not_count_for_a_later_entry(self) -> None:
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/c.md", "first") + entry(".forge/a.md"))
        self.baseline()
        self.p.write(".forge/a.md", "ours again\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/c.md", "first, edited") + entry(".forge/a.md"))
        self.p.stage()
        self.assertIn("its entry", self.p.check()[0][0])

    def test_an_entry_edit_earlier_on_the_branch_covers_a_later_file_edit(self) -> None:
        self.logged_divergence_on_main()
        self.p.write(".forge/a.md", "ours again\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md", "explained") + entry(".forge/b.md", "other"))
        self.p.commit("edit with its entry")
        self.p.write(".forge/a.md", "ours a third time\n")
        self.p.stage()
        self.assertEqual(self.p.check()[0], [], "the span is the branch, not the single commit")

    def test_a_first_commit_with_a_logged_divergence_passes(self) -> None:
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md"))
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_deleting_a_line_of_its_entry_counts_as_touching_it(self) -> None:
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md").rstrip("\n") + "\n**Note:** to delete\n\n")
        self.baseline()
        self.p.write(".forge/a.md", "ours again\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md"))
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_only_the_staged_log_counts_not_the_working_tree(self) -> None:
        self.logged_divergence_on_main()
        self.p.write(".forge/a.md", "ours again\n")
        self.p.stage()
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md", "edited, unstaged") + entry(".forge/b.md", "other"))
        self.assertIn("its entry", self.p.check()[0][0])

    def test_a_deeper_heading_is_not_an_entry(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + "#### `.forge/a.md`\n\n**Changed:** x\n")
        self.p.stage()
        self.assertIn(".forge/a.md differs", self.p.check()[0][0])

    def test_range_mode_judges_the_given_span(self) -> None:
        self.logged_divergence_on_main()
        base = self.p.git("rev-parse", "HEAD")
        self.p.write(".forge/a.md", "ours again\n")
        head = self.p.commit("edit")
        violations, _ = self.p.check(f"{base}..{head}")
        self.assertIn("its entry", violations[0])

    def test_a_malformed_range_is_unverifiable(self) -> None:
        self.baseline()
        code, err = self.p.run_main("check", "--range", "nonsense")
        self.assertEqual(code, 2)
        self.assertIn("BASE..HEAD", err)

    def test_without_origin_main_the_span_falls_back_to_the_current_commit(self) -> None:
        self.p.write(".forge/a.md", "ours\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md"))
        self.p.commit("base")
        self.p.write(".forge/a.md", "ours again\n")
        self.p.stage()
        self.assertIn("its entry", self.p.check()[0][0])


class ManifestRule(ProjectCase):
    def test_manifest_change_without_commit_change_fails(self) -> None:
        self.baseline()
        self.p.write_manifest("v1", [".forge/a.md"], contents={".forge/a.md": "upstream\n"})
        self.p.stage()
        self.assertIn("moves only with _commit", self.p.check()[0][0])

    def test_manifest_change_with_a_commit_change_passes(self) -> None:
        self.baseline()
        self.p.write(".copier-answers.yml", "_commit: v2\n_src_path: x\n")
        self.p.write_manifest("v2", [".forge/a.md", "scripts/baseline.json"], contents={".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"})
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_manifest_commit_mismatch_fails(self) -> None:
        self.baseline()
        self.p.write(".copier-answers.yml", "_commit: v2\n_src_path: x\n")
        self.p.stage()
        self.assertIn("names _commit 'v1'", self.p.check()[0][0])

    def test_first_commit_adding_manifest_with_answers_passes(self) -> None:
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_first_commit_adding_manifest_without_commit_fails(self) -> None:
        self.p.write(".copier-answers.yml", "_src_path: x\n")
        self.p.stage()
        code, err = self.p.run_main("check")
        self.assertNotEqual(code, 0)
        self.assertIn("_commit", err)

    def test_manifest_added_to_an_existing_project_without_a_commit_change_fails(self) -> None:
        self.p.commit("base")
        self.p.git("rm", "-q", "--cached", "forge-manifest.json")
        self.p.git("commit", "-q", "-m", "project without a manifest")
        self.p.as_origin_main()
        self.p.stage()
        self.assertIn("moves only with _commit", self.p.check()[0][0])

    def test_a_stale_entry_warns_without_failing(self) -> None:
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md"))
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual(violations, [])
        self.assertIn("can be removed", warnings[0])


class ManifestAfterRecopy(ProjectCase):
    """A recopy that fills in tracker numbers re-renders files while `_commit` stays put, so the
    manifest has to be rebuilt from the new answers in the same breath."""

    ANSWERS_V2 = "_commit: v1\n_src_path: x\nhanging_epic: '7'\n"

    def recopy(self) -> None:
        self.p.write(".copier-answers.yml", self.ANSWERS_V2)
        self.p.write(".forge/a.md", "upstream cites #7\n")

    def refresh(self, answers: str | None = None) -> None:
        self.p.write_manifest(
            "v1",
            [".forge/a.md", "scripts/baseline.json"],
            contents={".forge/a.md": "upstream cites #7\n", "scripts/baseline.json": "{}\n"},
            answers=self.ANSWERS_V2 if answers is None else answers,
        )

    def test_a_recopy_without_a_refreshed_manifest_fails(self) -> None:
        self.baseline()
        self.recopy()
        self.p.stage()
        self.assertIn("differs from upstream's render", self.p.check()[0][0])

    def test_a_recopy_with_a_manifest_rebuilt_from_the_new_answers_passes(self) -> None:
        self.baseline()
        self.recopy()
        self.refresh()
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_the_rebuilt_manifest_passes_when_the_answers_were_committed_earlier(self) -> None:
        self.baseline()
        self.p.write(".copier-answers.yml", self.ANSWERS_V2)
        self.p.commit("record the tracker numbers")
        self.p.write(".forge/a.md", "upstream cites #7\n")
        self.refresh()
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_a_manifest_naming_answers_other_than_the_current_ones_fails(self) -> None:
        self.baseline()
        self.recopy()
        self.refresh(answers="_commit: v1\n_src_path: x\nhanging_epic: '8'\n")
        self.p.stage()
        self.assertIn("moves only with _commit or with", self.p.check()[0][0])

    def test_a_second_rebuild_for_the_same_answers_fails(self) -> None:
        self.baseline()
        self.recopy()
        self.refresh()
        self.p.commit("refreshed")
        self.p.as_origin_main()
        self.p.write_manifest("v1", [".forge/a.md", "scripts/baseline.json"], contents={".forge/a.md": "mine\n", "scripts/baseline.json": "{}\n"}, answers=self.ANSWERS_V2)
        self.p.stage()
        self.assertIn("moves only with _commit or with", self.p.check()[0][0])

    def test_a_previous_manifest_that_is_not_a_json_object_does_not_count_as_one_to_rebuild(self) -> None:
        for broken in ("not json", "[1]"):
            with self.subTest(previous=broken):
                self.baseline()
                self.p.write("forge-manifest.json", broken)
                self.p.commit("broken manifest")
                self.p.as_origin_main()
                self.recopy()
                self.refresh()
                self.p.stage()
                code, _ = self.p.run_main("check")
                self.assertEqual(code, 1)

    def test_a_manifest_with_no_recorded_answers_still_fails_without_a_commit_change(self) -> None:
        self.baseline()
        self.p.write_manifest("v1", [".forge/a.md"], contents={".forge/a.md": "upstream\n"})
        self.p.stage()
        self.assertIn("moves only with _commit or with", self.p.check()[0][0])

    def test_build_records_the_answers_blob(self) -> None:
        render = self.p.root / "render"
        (render / ".forge").mkdir(parents=True)
        (render / ".forge" / "a.md").write_text("upstream\n", encoding="utf-8")
        (render / ".forge" / "forge-overrides.md").write_text(RULES, encoding="utf-8")
        yml = self.p.root / "copier.yml"
        yml.write_text("_skip_if_exists:\n  - CLAUDE.md\n", encoding="utf-8")
        manifest = guard.build(render, self.p.root, yml)
        self.assertEqual(manifest["answers"], guard.git_blob_id(self.p.root / ".copier-answers.yml"))


class Unverifiable(ProjectCase):
    def test_missing_manifest_exits_2(self) -> None:
        (self.p.root / "forge-manifest.json").unlink()
        self.p.stage()
        code, err = self.p.run_main("check")
        self.assertEqual(code, 2)
        self.assertIn("no forge-manifest.json", err)

    def test_malformed_manifest_exits_2(self) -> None:
        for text in (
            '{"files": []}',
            '{"files": {}}',
            '{"_commit": "v1"}',
            '{"_commit": "v1", "files": []}',
            '{"_commit": 1, "files": {}}',
            "not json",
        ):
            with self.subTest(text=text):
                self.p.write("forge-manifest.json", text)
                self.p.stage()
                self.assertEqual(self.p.run_main("check")[0], 2)

    def test_git_failure_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            old = Path.cwd()
            os.chdir(empty)
            try:
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(guard.main(["check"]), 2)
                self.assertIn("git ls-files failed", err.getvalue())
            finally:
                os.chdir(old)

    def test_missing_answers_exits_2(self) -> None:
        (self.p.root / ".copier-answers.yml").unlink()
        self.p.stage()
        self.assertEqual(self.p.run_main("check")[0], 2)

    def test_missing_seeded_section_exits_2_for_a_manifest_with_no_seeded_list(self) -> None:
        self.p.write_manifest("v1", [".forge/a.md"], {".forge/a.md": "upstream\n"}, seeded=None)
        self.p.write(".forge/forge-overrides.md", "# nothing\n")
        self.p.stage()
        self.assertEqual(self.p.run_main("check")[0], 2)

    def test_missing_log_exits_2(self) -> None:
        (self.p.root / "docs/forge-overrides.md").unlink()
        self.p.stage()
        self.assertEqual(self.p.run_main("check")[0], 2)

    def test_a_violation_exits_1_and_a_pass_exits_0(self) -> None:
        self.p.stage()
        self.assertEqual(self.p.run_main("check")[0], 0)
        self.p.write(".forge/a.md", "ours\n")
        self.p.stage()
        code, err = self.p.run_main("check")
        self.assertEqual(code, 1)
        self.assertIn("FAIL", err)


class Parsing(unittest.TestCase):
    def test_entry_paths_reads_only_after_the_overrides_heading(self) -> None:
        paths = guard.entry_paths(LOG_HEAD + entry("a/b.md") + "## Another section\n\n### `c.md`\n")
        self.assertEqual(set(paths), {"a/b.md"})

    def test_an_entry_section_runs_to_the_next_heading(self) -> None:
        log = LOG_HEAD + entry("a.md") + entry("b.md")
        paths = guard.entry_paths(log)
        self.assertEqual(paths["a.md"][1], paths["b.md"][0] - 1)

    def test_no_overrides_heading_means_no_entries(self) -> None:
        self.assertEqual(guard.entry_paths("### `a.md`\n"), {})

    def test_seeded_paths_stops_at_the_next_section(self) -> None:
        self.assertEqual(guard.seeded_paths(RULES + "\n## Another\n- `scripts/not-seeded.json`\n"), {"scripts/baseline.json"})

    def test_skip_if_exists_reads_a_block_list_with_comments_and_quotes(self) -> None:
        text = "_a: 1\n_skip_if_exists:\n  - CLAUDE.md\n  # note\n  - 'docs/x.md'\n  - \"y.md\"\n\n_tasks:\n  - z\n"
        self.assertEqual(guard.skip_if_exists(text), ["CLAUDE.md", "docs/x.md", "y.md"])

    def test_skip_if_exists_absent_is_empty(self) -> None:
        self.assertEqual(guard.skip_if_exists("_a: 1\n"), [])

    def test_a_flow_style_skip_list_is_refused_not_guessed(self) -> None:
        with self.assertRaises(guard.Unverifiable):
            guard.skip_if_exists("_skip_if_exists: [a, b]\n")


class Build(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.upstream, self.project, self.render = base / "upstream", base / "project", base / "render"
        for d in (self.upstream, self.project, self.render):
            d.mkdir()
        self.git(self.upstream, "init", "-q", "-b", "main")
        self.git(self.upstream, "config", "user.email", "t@example.invalid")
        self.git(self.upstream, "config", "user.name", "t")
        (self.upstream / "copier.yml").write_text("_skip_if_exists:\n  - CLAUDE.md\n  - docs/own.md\n")
        self.git(self.upstream, "add", "-A")
        self.git(self.upstream, "commit", "-q", "-m", "u")
        self.commit = self.git(self.upstream, "rev-parse", "HEAD")
        (self.project / ".copier-answers.yml").write_text(f"_commit: {self.commit}\n_src_path: {self.upstream}\n")

    @staticmethod
    def git(cwd: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=clean_git_env(), check=True).stdout.strip()

    def fill_render(self) -> None:
        (self.render / "CLAUDE.md").write_text("project owned\n")
        (self.render / "docs").mkdir()
        (self.render / "docs/own.md").write_text("project owned\n")
        (self.render / ".forge").mkdir()
        (self.render / ".forge/a.md").write_text("upstream\n")
        (self.render / ".forge/forge-overrides.md").write_text(RULES)
        (self.render / ".copier-answers.yml").write_text("x: 1\n")
        (self.render / ".git").mkdir()
        (self.render / ".git/ignored").write_text("never\n")
        (self.render / ".forge/__pycache__").mkdir()
        (self.render / ".forge/__pycache__/a.pyc").write_text("bytecode the build itself imported\n")
        os.symlink("a.md", self.render / ".forge/link.md")

    def test_the_manifest_lists_forge_owned_files_with_git_blob_ids(self) -> None:
        self.fill_render()
        manifest = guard.build(self.render, self.project)
        self.assertEqual(manifest["_commit"], self.commit)
        self.assertEqual(set(manifest["files"]), {".forge/a.md", ".forge/link.md", ".forge/forge-overrides.md"})
        expected = subprocess.run(["git", "hash-object", "--no-filters", str(self.render / ".forge/a.md")], capture_output=True, text=True, env=clean_git_env(), check=True).stdout.strip()
        self.assertEqual(manifest["files"][".forge/a.md"], expected)

    def test_the_manifest_records_the_seeded_files_of_the_render(self) -> None:
        """Recorded at build from upstream's render, so the check never trusts the target's list."""
        self.fill_render()
        self.assertEqual(guard.build(self.render, self.project)["seeded"], ["scripts/baseline.json"])

    def test_a_render_with_no_rules_file_is_refused(self) -> None:
        self.fill_render()
        (self.render / ".forge/forge-overrides.md").unlink()
        with self.assertRaises(guard.Unverifiable):
            guard.build(self.render, self.project)

    def test_a_symlink_is_hashed_as_its_target_text(self) -> None:
        self.fill_render()
        link_blob = guard.build(self.render, self.project)["files"][".forge/link.md"]
        scratch = self.project / "t"
        scratch.write_text("a.md")
        self.assertEqual(link_blob, guard.git_blob_id(scratch))

    def test_project_owned_answers_and_manifest_files_are_left_out(self) -> None:
        self.fill_render()
        (self.render / "forge-manifest.json").write_text("{}")
        files = guard.build(self.render, self.project)["files"]
        self.assertNotIn("CLAUDE.md", files)
        self.assertNotIn("docs/own.md", files)
        self.assertNotIn(".copier-answers.yml", files)
        self.assertNotIn("forge-manifest.json", files)
        self.assertNotIn(".git/ignored", files)
        self.assertNotIn(".forge/__pycache__/a.pyc", files)

    def test_the_cli_writes_the_manifest_and_a_failure_exits_2(self) -> None:
        self.fill_render()
        old = Path.cwd()
        os.chdir(self.project)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(guard.main(["build", str(self.render)]), 0)
            written = json.loads((self.project / "forge-manifest.json").read_text())
            self.assertEqual(written["_commit"], self.commit)
            (self.project / ".copier-answers.yml").write_text(f"_commit: {self.commit}\n_src_path: {self.project / 'missing'}\n")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(guard.main(["build", str(self.render)]), 2)
        finally:
            os.chdir(old)

    def test_a_given_copier_yml_replaces_the_clone(self) -> None:
        self.fill_render()
        (self.project / ".copier-answers.yml").write_text("_commit: v0.1.0-3-gdeadbee\n")
        given = self.project / "given-copier.yml"
        given.write_text("_skip_if_exists:\n  - CLAUDE.md\n")
        files = guard.build(self.render, self.project, given)["files"]
        self.assertIn("docs/own.md", files, "the given file lists CLAUDE.md only, not the clone's docs/own.md")
        self.assertNotIn("CLAUDE.md", files)

    def test_the_cli_takes_a_copier_yml_option(self) -> None:
        self.fill_render()
        given = self.project / "given-copier.yml"
        given.write_text("_skip_if_exists:\n  - CLAUDE.md\n")
        old = Path.cwd()
        os.chdir(self.project)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(guard.main(["build", str(self.render), "--copier-yml", str(given)]), 0)
        finally:
            os.chdir(old)
        self.assertIn("docs/own.md", json.loads((self.project / "forge-manifest.json").read_text())["files"])

    def test_flag_shaped_answers_are_refused(self) -> None:
        (self.project / ".copier-answers.yml").write_text("_commit: --x\n_src_path: y\n")
        with self.assertRaisesRegex(guard.Unverifiable, "refusing to treat it as a git argument"):
            guard.build(self.render, self.project)

    def test_an_unreachable_source_is_refused_naming_the_clone(self) -> None:
        (self.project / ".copier-answers.yml").write_text(f"_commit: {self.commit}\n_src_path: {self.project / 'missing'}\n")
        with self.assertRaisesRegex(guard.Unverifiable, "could not clone"):
            guard.build(self.render, self.project)

    def test_answers_without_a_source_are_refused(self) -> None:
        (self.project / ".copier-answers.yml").write_text("_commit: abc\n")
        with self.assertRaisesRegex(guard.Unverifiable, "has no _commit or _src_path"):
            guard.build(self.render, self.project)

    def test_answers_without_a_commit_are_refused_whether_or_not_copier_yml_is_given(self) -> None:
        """Without `_commit` the manifest would record `null` and a later check could not match it."""
        self.fill_render()
        given = self.project / "given-copier.yml"
        given.write_text("_skip_if_exists:\n  - CLAUDE.md\n")
        (self.project / ".copier-answers.yml").write_text(f"_src_path: {self.upstream}\n")
        for copier_yml in (None, given):
            with self.subTest(copier_yml=copier_yml):
                with self.assertRaisesRegex(guard.Unverifiable, "has no _commit or _src_path"):
                    guard.build(self.render, self.project, copier_yml)

    def test_a_commit_with_no_copier_yml_is_refused(self) -> None:
        (self.project / ".copier-answers.yml").write_text(f"_commit: {self.commit}~0\n_src_path: {self.upstream}\n")
        self.git(self.upstream, "rm", "-q", "copier.yml")
        self.git(self.upstream, "commit", "-q", "-m", "drop")
        head = self.git(self.upstream, "rev-parse", "HEAD")
        (self.project / ".copier-answers.yml").write_text(f"_commit: {head}\n_src_path: {self.upstream}\n")
        with self.assertRaises(guard.Unverifiable):
            guard.build(self.render, self.project)

    def test_a_missing_answers_file_is_refused(self) -> None:
        (self.project / ".copier-answers.yml").unlink()
        with self.assertRaises(guard.Unverifiable):
            guard.build(self.render, self.project)


if __name__ == "__main__":
    unittest.main()
