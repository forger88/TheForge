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
from unittest import mock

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
        answers: str | None = "current",
        donated: tuple[str, ...] | None = None,
    ) -> None:
        """`answers` is the answers text the manifest claims it was rendered from, recorded as its blob id;
        the default records the committed answers file as it is now, and None omits the key."""
        if answers == "current":
            answers = self.read(".copier-answers.yml")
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
        if donated is not None:
            manifest["donated"] = list(donated)
        self.write("forge-manifest.json", json.dumps(manifest))

    def commit(self, message: str = "c") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def read(self, path: str) -> str:
        return (self.root / path).read_text(encoding="utf-8")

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
        self.assertIn("changed but _commit did not", self.p.check()[0][0])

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
        self.assertIn("forge-manifest.json names _commit 'v1' but .copier-answers.yml says 'v2'; rebuild it from a render of v2", self.p.check()[0][0])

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
        self.assertIn("changed but _commit did not", self.p.check()[0][0])

    def test_a_stale_entry_warns_without_failing(self) -> None:
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md"))
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual(violations, [])
        self.assertIn("can be removed", warnings[0])


class ManifestAfterRecopy(ProjectCase):
    """A recopy that fills in tracker numbers re-renders files while `_commit` stays put, so the
    manifest is rebuilt in the same breath and the move carries its own log entry."""

    ANSWERS_V2 = "_commit: v1\n_src_path: x\nhanging_epic: '7'\n"

    def recopy(self) -> None:
        self.p.write(".copier-answers.yml", self.ANSWERS_V2)
        self.p.write(".forge/a.md", "upstream cites #7\n")

    def refresh(self, answers: str | None = None, a_text: str = "upstream cites #7\n") -> None:
        self.p.write_manifest(
            "v1",
            [".forge/a.md", "scripts/baseline.json"],
            contents={".forge/a.md": a_text, "scripts/baseline.json": "{}\n"},
            answers=self.ANSWERS_V2 if answers is None else answers,
        )

    def log_the_move(self, text: str = "rebuilt after the recopy") -> None:
        self.p.write("docs/forge-overrides.md", self.p.read("docs/forge-overrides.md").split("### `forge-manifest.json`")[0] + entry("forge-manifest.json", text))

    def test_a_recopy_without_a_refreshed_manifest_fails(self) -> None:
        self.baseline()
        self.recopy()
        self.p.stage()
        self.assertTrue(any("differs from upstream's render" in v for v in self.p.check()[0]))

    def test_a_recopy_with_a_rebuilt_manifest_and_no_log_entry_fails(self) -> None:
        self.baseline()
        self.recopy()
        self.refresh()
        self.p.stage()
        violations = self.p.check()[0]
        self.assertIn("forge-manifest.json changed but _commit did not; add or update a `### `forge-manifest.json`` entry in docs/forge-overrides.md saying what moved and why", violations[0])
        self.assertTrue(any(v.startswith(".forge/a.md differs from upstream's render") for v in violations), violations)

    def test_a_recopy_with_a_rebuilt_manifest_and_its_log_entry_passes_and_names_what_it_re_blesses(self) -> None:
        self.baseline()
        self.recopy()
        self.refresh()
        self.log_the_move()
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual(violations, [])
        self.assertTrue(any("forge-manifest.json moved under its docs/forge-overrides.md entry; it re-blesses: .forge/a.md" in w for w in warnings), warnings)

    def test_the_rebuilt_manifest_passes_when_the_answers_were_committed_earlier(self) -> None:
        self.baseline()
        self.p.write(".copier-answers.yml", self.ANSWERS_V2)
        self.p.commit("record the tracker numbers")
        self.p.write(".forge/a.md", "upstream cites #7\n")
        self.refresh()
        self.log_the_move()
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def test_a_manifest_naming_answers_other_than_the_current_ones_fails_even_with_its_entry(self) -> None:
        self.baseline()
        self.recopy()
        self.refresh(answers="_commit: v1\n_src_path: x\nhanging_epic: '8'\n")
        self.log_the_move()
        self.p.stage()
        self.assertIn("forge-manifest.json records answers other than the current .copier-answers.yml; rebuild it from the current answers", self.p.check()[0][0])

    def test_a_manifest_with_no_recorded_answers_fails_even_with_its_entry(self) -> None:
        self.baseline()
        self.p.write_manifest("v1", [".forge/a.md"], contents={".forge/a.md": "upstream\n"}, answers=None)
        self.log_the_move()
        self.p.stage()
        self.assertIn("forge-manifest.json records answers other than the current .copier-answers.yml; rebuild it from the current answers", self.p.check()[0][0])

    def test_a_second_rebuild_needs_its_own_fresh_log_edit(self) -> None:
        self.baseline()
        self.recopy()
        self.refresh()
        self.log_the_move()
        self.p.commit("refreshed")
        self.p.as_origin_main()
        self.refresh(a_text="mine\n")
        self.p.write(".forge/a.md", "mine\n")
        self.p.stage()
        self.assertIn("changed but _commit did not", self.p.check()[0][0])
        self.log_the_move("rebuilt again")
        self.p.stage()
        self.assertEqual(self.p.check()[0], [])

    def previous_manifest_is(self, broken: str) -> None:
        self.baseline()
        self.p.write("forge-manifest.json", broken)
        self.p.commit("broken manifest")
        self.p.as_origin_main()
        self.recopy()
        self.refresh()
        self.p.stage()
        code, err = self.p.run_main("check")
        self.assertEqual(code, 1)
        self.assertIn("changed but _commit did not", err)
        self.log_the_move()
        self.p.stage()
        code, err = self.p.run_main("check")
        self.assertEqual(code, 0)
        self.assertNotIn("re-blesses:", err)
        self.assertIn("base's copy is unreadable, so every path in it is re-blessed", err)

    def test_a_logged_move_that_changes_only_the_donated_list_says_so(self) -> None:
        self.baseline()
        self.p.write_manifest(
            "v1", [".forge/a.md", "scripts/baseline.json"], contents={".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"},
            donated=("scripts/x.py",), answers=self.p.read(".copier-answers.yml"),
        )
        self.log_the_move()
        self.p.stage()
        warnings = self.p.check()[1]
        self.assertTrue(any("(donated list)" in w for w in warnings), warnings)

    def _moved_to(self, paths: list[str]) -> list[str]:
        """The warnings of a logged same-`_commit` manifest move whose new manifest holds exactly `paths`."""
        contents = {".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n", ".forge/b.md": "upstream\n"}
        self.p.write(".forge/b.md", "upstream\n")
        self.p.write_manifest("v1", paths, contents=contents, answers=self.p.read(".copier-answers.yml"))
        self.log_the_move()
        self.p.stage()
        return self.p.check()[1]

    def test_a_logged_move_that_adds_a_path_names_the_added_path(self) -> None:
        self.baseline()
        warnings = self._moved_to([".forge/a.md", "scripts/baseline.json", ".forge/b.md"])
        self.assertTrue(any("re-blesses: .forge/b.md" in w for w in warnings), warnings)

    def test_a_logged_move_that_drops_a_path_names_the_dropped_path(self) -> None:
        self.baseline()
        warnings = self._moved_to([".forge/a.md"])
        self.assertTrue(any("re-blesses: scripts/baseline.json" in w for w in warnings), warnings)

    def test_a_logged_move_that_changes_no_path_says_nothing_is_re_blessed(self) -> None:
        self.p.write_manifest("v1", [".forge/a.md", "scripts/baseline.json"], contents={".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"}, answers=None)
        self.baseline()
        self.p.write_manifest(
            "v1", [".forge/a.md", "scripts/baseline.json"], contents={".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"},
            answers=self.p.read(".copier-answers.yml"),
        )
        self.log_the_move()
        self.p.stage()
        self.assertTrue(any("re-blesses: nothing" in w for w in self.p.check()[1]))

    def test_a_logged_move_that_changes_the_seeded_list_says_so(self) -> None:
        self.baseline()
        self.p.write_manifest(
            "v1", [".forge/a.md", "scripts/baseline.json"], contents={".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"},
            seeded=("scripts/baseline.json", ".forge/a.md"), answers=self.p.read(".copier-answers.yml"),
        )
        self.log_the_move()
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual(violations, [])
        self.assertTrue(any("(seeded list)" in w for w in warnings), warnings)

    def test_a_previous_manifest_that_is_not_json_counts_as_a_move(self) -> None:
        self.previous_manifest_is("not json")

    def test_a_previous_manifest_that_is_not_an_object_counts_as_a_move(self) -> None:
        self.previous_manifest_is("[1]")

    def test_build_records_the_answers_blob(self) -> None:
        render = self.p.root / "render"
        (render / ".forge").mkdir(parents=True)
        (render / ".forge" / "a.md").write_text("upstream\n", encoding="utf-8")
        (render / ".forge" / "forge-overrides.md").write_text(RULES, encoding="utf-8")
        (render / ".copier-answers.yml").write_text(self.p.read(".copier-answers.yml"), encoding="utf-8")
        yml = self.p.root / "copier.yml"
        yml.write_text("_skip_if_exists:\n  - CLAUDE.md\n", encoding="utf-8")
        manifest = guard.build(render, self.p.root, yml)
        self.assertEqual(manifest["answers"], guard.git_blob_id(self.p.root / ".copier-answers.yml"))


class AnswersInvariant(ProjectCase):
    """The manifest's recorded answers must match the committed answers file on every span."""

    def moved_commit(self, recorded: str) -> None:
        answers = "_commit: v2\n_src_path: x\nwidget_limit: '5'\n"
        self.p.write(".copier-answers.yml", answers)
        self.p.write_manifest("v2", [".forge/a.md", "scripts/baseline.json"], contents={".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"}, answers=recorded)
        self.p.stage()

    def test_a_sync_that_moves_commit_but_records_older_answers_fails(self) -> None:
        self.baseline()
        self.moved_commit("_commit: v1\n_src_path: x\n")
        self.assertIn("records answers other than the current .copier-answers.yml", self.p.check()[0][0])

    def test_a_sync_that_records_the_current_answers_passes(self) -> None:
        self.baseline()
        self.moved_commit("_commit: v2\n_src_path: x\nwidget_limit: '5'\n")
        self.assertEqual(self.p.check()[0], [])

    def test_an_answer_change_with_the_same_commit_and_no_manifest_rebuild_fails(self) -> None:
        self.p.write_manifest("v1", [".forge/a.md", "scripts/baseline.json"], contents={".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"}, answers=self.p.read(".copier-answers.yml"))
        self.baseline()
        self.p.write(".copier-answers.yml", "_commit: v1\n_src_path: x\nwidget_limit: '5'\n")
        self.p.stage()
        self.assertIn("records answers other than the current .copier-answers.yml", self.p.check()[0][0])

    def test_a_manifest_with_no_answers_key_outside_a_move_only_warns(self) -> None:
        self.p.write_manifest("v1", [".forge/a.md", "scripts/baseline.json"], contents={".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"}, answers=None)
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual(violations, [])
        self.assertTrue(any("no 'answers' blob" in w for w in warnings), warnings)

    def build_with(self, render_answers: str | None) -> dict[str, object]:
        render = self.p.root / "render"
        (render / ".forge").mkdir(parents=True)
        (render / ".forge" / "forge-overrides.md").write_text(RULES, encoding="utf-8")
        if render_answers is not None:
            (render / ".copier-answers.yml").write_text(render_answers, encoding="utf-8")
        yml = self.p.root / "copier.yml"
        yml.write_text("_skip_if_exists:\n", encoding="utf-8")
        return guard.build(render, self.p.root, yml)

    def test_build_refuses_a_render_made_from_other_answers(self) -> None:
        self.p.write(".copier-answers.yml", "_commit: v1\n_src_path: x\nwidget_limit: '5'\n")
        with self.assertRaises(guard.Unverifiable):
            self.build_with("_commit: v1\n_src_path: x\nwidget_limit: '4'\n")

    def test_build_refuses_a_render_missing_an_answer_the_project_has(self) -> None:
        self.p.write(".copier-answers.yml", "_commit: v1\n_src_path: x\nwidget_limit: '5'\n")
        with self.assertRaises(guard.Unverifiable):
            self.build_with("_commit: v1\n_src_path: x\n")

    def test_build_refuses_a_render_with_an_answer_the_project_lacks(self) -> None:
        self.p.write(".copier-answers.yml", "_commit: v1\n_src_path: x\n")
        with self.assertRaises(guard.Unverifiable):
            self.build_with("_commit: v1\n_src_path: x\nwidget_limit: '5'\n")

    def test_build_ignores_underscore_keys_that_differ(self) -> None:
        self.p.write(".copier-answers.yml", "_commit: v1\n_src_path: x\nwidget_limit: '5'\n")
        manifest = self.build_with("_commit: abc123\n_src_path: /tmp/clone\nwidget_limit: '5'\n")
        self.assertEqual(manifest["_commit"], "v1")

    def test_build_refuses_a_render_differing_only_in_a_wrapped_answer_tail(self) -> None:
        self.p.write(".copier-answers.yml", "_commit: v1\n_src_path: x\nwidget_cmd: run one two\n  three\n")
        with self.assertRaises(guard.Unverifiable):
            self.build_with("_commit: v1\n_src_path: x\nwidget_cmd: run one two\n  four\n")

    def test_build_refuses_a_render_with_no_answers_file(self) -> None:
        with self.assertRaises(guard.Unverifiable):
            self.build_with(None)


class SelfApproval(ProjectCase):
    """A commit that edits a forge-owned file, touches the answers file without moving `_commit`, and
    rewrites the manifest to bless both must not approve its own edit."""

    def forge(self) -> None:
        self.baseline()
        self.p.write(".forge/a.md", "upstream, quietly edited\n")
        self.p.write(".copier-answers.yml", "_commit: v1\n_src_path: x\n# inert\n")
        self.p.write_manifest(
            "v1",
            [".forge/a.md", "scripts/baseline.json"],
            contents={".forge/a.md": "upstream, quietly edited\n", "scripts/baseline.json": "{}\n"},
            answers="_commit: v1\n_src_path: x\n# inert\n",
        )

    def assert_refused(self, violations: list[str]) -> None:
        self.assertTrue(any("changed but _commit did not" in v for v in violations), violations)
        self.assertTrue(any(v.startswith(".forge/a.md differs from upstream's render") for v in violations), violations)

    def test_staged_edit_is_refused(self) -> None:
        self.forge()
        self.p.stage()
        self.assert_refused(self.p.check()[0])

    def test_committed_range_is_refused(self) -> None:
        self.forge()
        base = self.p.git("rev-parse", "HEAD")
        head = self.p.commit("forged")
        self.assert_refused(self.p.check(f"{base}..{head}")[0])

    def test_the_judged_manifest_is_the_bases_not_the_targets(self) -> None:
        self.forge()
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md"))
        self.p.stage()
        violations = self.p.check()[0]
        self.assertEqual(len(violations), 1, violations)
        self.assertIn("changed but _commit did not", violations[0])
        # The target's manifest would call the logged file's entry stale; only the base's manifest keeps it needed.
        self.assertFalse(any("can be removed" in w for w in self.p.check()[1]))


class DonatedListRule(ProjectCase):
    """The donated list is seeded data, but a commit that drops a path upstream's list names needs a log entry naming it."""

    LIST = ".forge/donated-files.txt"
    UPSTREAM = ("scripts/a.py", "scripts/b.py")

    def setUp(self) -> None:
        super().setUp()
        self.p.write(self.LIST, "# why\nscripts/a.py\nscripts/b.py\n")
        self.p.write_manifest(
            "v1", [".forge/a.md", "scripts/baseline.json"], {".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"}, donated=self.UPSTREAM
        )
        self.baseline()

    def rebase_manifest(self, donated: tuple[str, ...] | None) -> None:
        """Commit a manifest with this `donated` value as the new baseline, so only the list changes after it."""
        self.p.write_manifest(
            "v1", [".forge/a.md", "scripts/baseline.json"], {".forge/a.md": "upstream\n", "scripts/baseline.json": "{}\n"}, donated=donated
        )
        self.baseline()

    def violations(self) -> list[str]:
        self.p.stage()
        return self.p.check()[0]

    def test_dropping_an_upstream_path_fails_without_an_entry(self) -> None:
        self.p.write(self.LIST, "scripts/a.py\n")
        failures = self.violations()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("no longer lists scripts/b.py", failures[0])

    def test_an_entry_naming_the_dropped_path_passes(self) -> None:
        self.p.write(self.LIST, "scripts/a.py\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(self.LIST, "dropped `scripts/b.py`, this project has no such script"))
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual(violations, [])
        self.assertFalse(any("can be removed" in w for w in warnings), warnings)

    def test_no_entry_and_nothing_dropped_has_nothing_to_report(self) -> None:
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual((violations, [w for w in warnings if self.LIST in w]), ([], []))

    def test_an_entry_naming_only_some_of_the_dropped_paths_fails_for_the_rest(self) -> None:
        self.p.write(self.LIST, "# nothing\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(self.LIST, "dropped `scripts/a.py`"))
        failures = self.violations()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("no longer lists scripts/b.py", failures[0])

    def test_a_path_named_without_backticks_does_not_count(self) -> None:
        self.p.write(self.LIST, "scripts/a.py\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(self.LIST, "dropped scripts/b.py"))
        self.assertEqual(len(self.violations()), 1)

    def test_an_entry_for_another_file_does_not_cover_a_dropped_path(self) -> None:
        self.p.write(self.LIST, "scripts/a.py\n")
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry("scripts/other.py", "mentions `scripts/b.py`"))
        self.assertEqual(len(self.violations()), 1)

    def test_adding_a_path_needs_no_entry(self) -> None:
        self.p.write(self.LIST, "scripts/a.py\nscripts/b.py\nscripts/c.py\n")
        self.assertEqual(self.violations(), [])

    def test_deleting_the_list_fails_for_every_upstream_path(self) -> None:
        (self.p.root / self.LIST).unlink()
        failures = self.violations()
        self.assertEqual(len(failures), 2, failures)

    def test_a_manifest_without_a_donated_key_warns_and_passes(self) -> None:
        self.rebase_manifest(donated=None)
        self.p.write(self.LIST, "# nothing\n")
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual(violations, [])
        self.assertTrue(any("no 'donated' list" in w for w in warnings), warnings)

    def test_a_manifest_with_no_key_and_no_list_has_nothing_to_warn_about(self) -> None:
        self.rebase_manifest(donated=None)
        (self.p.root / self.LIST).unlink()
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual(violations, [])
        self.assertFalse(any("donated" in w for w in warnings), warnings)

    def test_a_malformed_donated_value_exits_2(self) -> None:
        for donated in ("scripts/a.py", [1], ["scripts/a.py", None], {"a": 1}):
            with self.subTest(donated=donated):
                self.p.write("forge-manifest.json", json.dumps({"_commit": "v1", "files": {}, "seeded": [], "donated": donated}))
                self.p.stage()
                code, err = self.p.run_main("check")
                self.assertEqual(code, 2, err)

    def test_an_unparsable_list_exits_2_never_passes(self) -> None:
        for text in ("scripts/a.py\n\nscripts/b.py\n", "scripts/../a.py\n", "scripts/a.py\nscripts/a.py\n", "/abs/a.py\n"):
            with self.subTest(text=text):
                self.p.write(self.LIST, text)
                self.p.stage()
                code, err = self.p.run_main("check")
                self.assertEqual(code, 2, err)

    def test_an_entry_while_nothing_is_dropped_warns_it_can_go(self) -> None:
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(self.LIST, "`scripts/b.py` once dropped"))
        self.p.stage()
        violations, warnings = self.p.check()
        self.assertEqual(violations, [])
        self.assertTrue(any("can be removed" in w and self.LIST in w for w in warnings), warnings)

    def test_the_staged_list_is_judged_not_the_working_tree(self) -> None:
        self.p.write(self.LIST, "scripts/a.py\n")
        self.p.stage()
        self.p.write(self.LIST, "scripts/a.py\nscripts/b.py\n")
        self.assertEqual(len(self.p.check()[0]), 1)

    def test_a_single_mode_manifest_with_an_empty_donated_list_checks_nothing(self) -> None:
        self.rebase_manifest(donated=())
        self.p.write(self.LIST, "scripts/z.py\n")
        self.assertEqual(self.violations(), [])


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
                code, err = self.p.run_main("check")
                self.assertEqual(code, 2)
                self.assertIn("forge-manifest.json is malformed", err)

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
        (self.render / ".copier-answers.yml").write_text(f"_commit: {self.commit}\n_src_path: {self.upstream}\n")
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

    def test_the_manifest_records_upstreams_donated_list_sorted(self) -> None:
        """Read from the render, never the commit being judged, so a commit that trims its own list cannot move the baseline."""
        self.fill_render()
        (self.render / ".forge/donated-files.txt").write_text("# why\nscripts/b.py\nscripts/a.py\n")
        self.assertEqual(guard.build(self.render, self.project)["donated"], ["scripts/a.py", "scripts/b.py"])

    def test_a_render_without_a_donated_list_records_an_empty_one(self) -> None:
        self.fill_render()
        self.assertEqual(guard.build(self.render, self.project)["donated"], [])

    def test_a_render_with_an_unparsable_donated_list_is_refused(self) -> None:
        self.fill_render()
        (self.render / ".forge/donated-files.txt").write_text("scripts/a.py\n\n")
        with self.assertRaises(guard.Unverifiable):
            guard.build(self.render, self.project)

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


class CommitModes(ProjectCase):
    """The hook really runs under `git commit`, whose index differs by mode: `-a` and `<path>` use a temporary one."""

    def setUp(self) -> None:
        super().setUp()
        self.baseline()
        hook = self.p.root / ".git" / "hooks" / "pre-commit"
        script = Path(guard.__file__).resolve()
        hook.write_text(f"#!/bin/sh\nexec {sys.executable} {script} check\n", encoding="utf-8")
        hook.chmod(0o755)
        self.p.write(".forge/a.md", "ours\n")

    def commit_with(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(self.p.root), "commit", "-q", "-m", "edit", *args],
            capture_output=True,
            text=True,
            env=clean_git_env(),
        )

    def assertRefused(self, done: subprocess.CompletedProcess[str]) -> None:
        self.assertNotEqual(done.returncode, 0, "an unlogged edit to a forge-owned file was committed")
        self.assertIn(".forge/a.md differs", done.stderr)

    def test_an_added_then_committed_edit_is_refused(self) -> None:
        self.p.stage()
        self.assertRefused(self.commit_with())

    def test_commit_all_refuses_an_unlogged_edit(self) -> None:
        self.assertRefused(self.commit_with("-a"))

    def test_commit_of_a_path_refuses_an_unlogged_edit(self) -> None:
        self.assertRefused(self.commit_with(".forge/a.md"))

    def test_commit_all_accepts_an_edit_whose_entry_is_in_the_same_commit(self) -> None:
        self.p.write("docs/forge-overrides.md", LOG_HEAD + entry(".forge/a.md"))
        done = self.commit_with("-a")
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
