"""Guard tests for draft_pr_body.py.

The generator fills only what the review gate itself computes. Each test builds a throwaway git repository,
renders a body from it and grades that body with the real checker, so a generator that filled a field the
builder must judge (or dropped one the gate reads) goes red here.

Standalone, standard-library-only:

    python3 scripts/test_draft_pr_body.py
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate as gate  # noqa: E402
import draft_pr_body  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402
from jinja_paths import render_pr_template  # noqa: E402

HERE = Path(__file__).resolve().parent
MODEL = "| T1 | B1 | Tampering | a thing | `src/guarded.py` | c | t | r |\n"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, env=clean_git_env(), check=True, capture_output=True)


def _make_repo(
    tmp: Path, changed: dict[str, str], baseline: dict[str, float] | None = None, model: str = MODEL
) -> tuple[Path, Path]:
    """A repo whose `origin/main` holds the template and threat model, and whose HEAD adds `changed`; returns (repo, scripts dir)."""
    repo = tmp / "repo"
    repo.mkdir()
    scripts = tmp / "scripts"
    scripts.mkdir()
    shutil.copy(HERE / "check_coverage_baseline.py", scripts)
    shutil.copy(HERE / "_git_subprocess.py", scripts)
    (scripts / "coverage_baseline.json").write_text(json.dumps({"modules": baseline or {}}), encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / ".github").mkdir()
    (repo / ".github" / "pull_request_template.md").write_text(render_pr_template(), encoding="utf-8")
    (repo / "docs" / "security").mkdir(parents=True)
    (repo / "docs" / "security" / "threat-model.md").write_text(model, encoding="utf-8")
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    for path in baseline or {}:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    for path, text in changed.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "work")
    return repo, scripts


TODAY = date(2027, 1, 1)


def _body(changed: dict[str, str], baseline: dict[str, float] | None = None, model: str = MODEL) -> tuple[str, list[str]]:
    """The generated body, and the real checker's failures for it (template fields, governed fields, security docs)."""
    with tempfile.TemporaryDirectory() as tmp_str:
        repo, scripts = _make_repo(Path(tmp_str), changed, baseline, model)
        body = draft_pr_body.build_body(repo, "refs/remotes/origin/main", scripts)
        fields = gate.load_pr_template_fields(repo / ".github" / "pull_request_template.md")
        paths = [line for line in _out(repo, "diff", "--name-only", "refs/remotes/origin/main", "HEAD").splitlines() if line]
        matched = gate.matched_threat_rows(paths, repo / "docs" / "security" / "threat-model.md", None)
        failures = gate.template_field_failures(body, fields)
        failures += gate.governed_field_failures(body, fields, paths, gate.load_coverage_modules(scripts), TODAY)
        failures += gate.security_docs_failures(body, fields, paths, matched, None, TODAY)
        return body, failures


def _out(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, env=clean_git_env(), check=True, capture_output=True, text=True).stdout


def _failing_labels(failures: list[str]) -> set[str]:
    return {m.group(1) for f in failures for m in [re.search(r"`([A-Za-z ]+):`", f)] if m}


class OnlyWhatTheGateComputesIsFilled(unittest.TestCase):
    def test_a_plain_doc_change_fills_process_and_security_and_nothing_else(self) -> None:
        """Guard: red if the generator filled a field that needs the builder's own words."""
        body, failures = _body({"docs/guide.md": "hello\n"})
        self.assertIn("Process: n/a", body)
        self.assertIn("Security docs: none matched", body)
        labels = _failing_labels(failures)
        self.assertNotIn("Process", labels)
        self.assertTrue({"Before", "After", "Ticket", "Evidence"} <= labels, labels)
        self.assertNotIn("Security docs", labels)
        with tempfile.TemporaryDirectory() as tmp:
            template = Path(tmp) / "pull_request_template.md"
            template.write_text(render_pr_template(), encoding="utf-8")
            every_label = {label for label, _ in gate.load_pr_template_fields(template)}
        # `Review` is graded by the review-gate check, not by these field checks, and keeps its placeholder.
        self.assertEqual(labels, every_label - {"Process", "Security docs", "Review"})
        self.assertRegex(body, r"(?m)^Review: Standards: <")

    def test_a_governed_path_leaves_process_unfilled(self) -> None:
        """Guard: red if `Process: n/a` were written for a path the gate governs."""
        body, failures = _body({".agents/skills/example/SKILL.md": "x\n"})
        self.assertNotIn("Process: n/a", body)
        self.assertIn("Process", _failing_labels(failures))
        self.assertIn(".agents/skills/example/SKILL.md", body)
        self.assertIn("<!-- governed paths changed: .agents/skills/example/SKILL.md -->", body)

    def test_a_matched_threat_model_row_leaves_security_docs_unfilled(self) -> None:
        """Guard: red if `none matched` were written while the matcher finds a row."""
        body, failures = _body({"src/guarded.py": "x = 1\n"})
        self.assertNotIn("Security docs: none matched", body)
        self.assertIn("Security docs", _failing_labels(failures))
        self.assertIn("rows matched: T1", body)

    def test_a_row_whose_token_is_an_identifier_added_only_in_the_diff_is_matched(self) -> None:
        """Guard: red if the diff were not passed to the matcher, so a row matched only by a changed identifier read `none matched`."""
        row = "| T1 | B1 | Tampering | a thing | `guarded_fn` | c | t | r |\n"
        body, failures = _body({"src/other.py": "guarded_fn()\n"}, model=row)
        self.assertNotIn("Security docs: none matched", body)
        self.assertIn("rows matched: T1", body)
        self.assertIn("Security docs", _failing_labels(failures))

    def test_a_security_docs_edit_names_the_required_shapes(self) -> None:
        body, failures = _body({"docs/security/threat-model.md": MODEL + "| T2 | B1 | Spoofing | x | `a` | c | t | r |\n"})
        self.assertNotIn("Security docs: none matched", body)
        self.assertIn("Security docs", _failing_labels(failures))
        self.assertIn("the shape must be delta", body)

    def test_a_listed_coverage_module_gets_a_baseline_line_the_checker_rejects(self) -> None:
        """Guard: red if `<pct>` were replaced by a number the builder never measured."""
        body, failures = _body({"src/mod.py": "x = 2\n"}, baseline={"src/mod.py": 91.5})
        self.assertIn("src/mod.py: baseline 91.5 → branch <pct>", body)
        self.assertRegex(body, r"(?m)^Tests: <the scoped test commands")
        self.assertIn("Tests", _failing_labels(failures))

    def test_a_baseline_key_that_differs_from_the_path_is_looked_up_by_key(self) -> None:
        """Guard: red if the baseline were indexed by the repo path, which differs from its key under a module root."""
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"pkg/mod.py": "x = 2\n"})
            scripts = repo / "scripts"
            scripts.mkdir()
            shutil.copy(HERE / "_git_subprocess.py", scripts)
            checker = (HERE / "check_coverage_baseline.py").read_text(encoding="utf-8")
            old = "MODULE_ROOT = Path(__file__).resolve().parent.parent"
            self.assertEqual(checker.count(old), 1)
            (scripts / "check_coverage_baseline.py").write_text(checker.replace(old, f'{old} / "pkg"'), encoding="utf-8")
            (scripts / "coverage_baseline.json").write_text(json.dumps({"modules": {"mod.py": 91.5}}), encoding="utf-8")
            body = draft_pr_body.build_body(repo, "refs/remotes/origin/main", scripts)
        self.assertIn("mod.py: baseline 91.5 → branch <pct>", body)

    def test_the_coverage_baseline_is_read_from_the_scripts_directory_by_default(self) -> None:
        """Guard: red if the default scripts directory were the working directory, which holds no baseline."""
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"docs/guide.md": "hello\n"})
            with mock.patch.object(gate, "load_coverage_modules", return_value={}) as load, mock.patch(
                "pathlib.Path.cwd", return_value=repo
            ):
                draft_pr_body.build_body(repo, "refs/remotes/origin/main")
        load.assert_called_once_with(HERE)

    def test_an_unlisted_module_gets_no_baseline_line(self) -> None:
        body, _ = _body({"src/other.py": "x = 2\n"}, baseline={"src/mod.py": 91.5})
        self.assertNotIn("src/other.py: baseline", body)
        self.assertNotIn("\n\n\n", body)

    def test_a_prose_only_change_says_the_light_gate_is_possible(self) -> None:
        body, _ = _body({"docs/guide.md": "hello\n"})
        self.assertIn("light gate is possible", body)

    def test_the_review_hint_names_the_gate_and_guard_scripts(self) -> None:
        body, _ = _body({"scripts/check_thing.py": "x = 1\n"})
        self.assertIn("full gate applies, first disqualifying path: scripts/check_thing.py", body)
        self.assertIn("guard scripts changed (scripts/check_thing.py)", body)
        self.assertIn("Evidence needs the guard_rules.py summary line and a `Rule list (before fix):` block", body)

    def test_hints_are_comments_the_checker_never_reads_as_a_value(self) -> None:
        body, _ = _body({".agents/skills/example/SKILL.md": "x\n"})
        fields = gate.parse_template_fields(render_pr_template())
        self.assertIn("<!--", body)
        review = gate.field_value(body, "Review", fields)
        self.assertTrue(gate.is_unfilled(review, dict(fields)["Review"]))
        self.assertNotIn("full gate applies", review or "")

    def test_the_output_lists_exactly_the_templates_fields_in_order(self) -> None:
        body, _ = _body({"docs/guide.md": "hello\n"})
        template = [label for label, _ in gate.parse_template_fields(render_pr_template())]
        seen = [line.split(":", 1)[0] for line in body.splitlines() if line.split(":", 1)[0] in template]
        self.assertEqual(seen, template)


class ReadsTheMergeBaseNotTheMainTip(unittest.TestCase):
    def test_a_change_made_only_on_main_after_the_branch_point_is_not_the_branchs_change(self) -> None:
        """Guard: red if either diff call in `changes` reads the base ref's tip instead of the merge base."""
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, scripts = _make_repo(Path(tmp_str), {"docs/guide.md": "hello\n"})
            _git(repo, "checkout", "-q", "-b", "side", "refs/remotes/origin/main")
            for path in (".agents/skills/example/SKILL.md", "src/guarded.py"):
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text("x = 1\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "main moves on")
            _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
            _git(repo, "checkout", "-q", "main")
            paths, diff = draft_pr_body.changes(repo, "refs/remotes/origin/main")
            self.assertEqual(paths, ["docs/guide.md"])
            self.assertIn("docs/guide.md", diff)
            self.assertNotIn("guarded", diff)
            self.assertNotIn("SKILL", diff)
            body = draft_pr_body.build_body(repo, "refs/remotes/origin/main", scripts)
            self.assertIn("Process: n/a", body)
            self.assertIn("Security docs: none matched", body)


class ClearsOnceFilled(unittest.TestCase):
    def _filled_failures(self, changed: dict[str, str], baseline: dict[str, float] | None = None) -> list[str]:
        """Guard: red if the generator left a shape the builder cannot fill into a passing field."""
        body, _ = _body(changed, baseline)
        body = re.sub(r"<!--.*?-->\n?", "", body, flags=re.DOTALL).replace("branch <pct>", "branch 99")
        body = re.sub(r"<[^>\n]*>", "filled", body)
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, scripts = _make_repo(Path(tmp_str), changed, baseline)
            fields = gate.load_pr_template_fields(repo / ".github" / "pull_request_template.md")
            paths = [line for line in _out(repo, "diff", "--name-only", "refs/remotes/origin/main", "HEAD").splitlines() if line]
            matched = gate.matched_threat_rows(paths, repo / "docs" / "security" / "threat-model.md", None)
            failures = gate.template_field_failures(body, fields)
            failures += gate.governed_field_failures(body, fields, paths, gate.load_coverage_modules(scripts), TODAY)
            failures += gate.security_docs_failures(body, fields, paths, matched, None, TODAY)
        return failures

    def test_a_prose_change_clears_once_the_placeholders_are_filled(self) -> None:
        self.assertEqual(self._filled_failures({"docs/guide.md": "hello\n"}), [])

    def test_a_listed_module_clears_once_its_percentage_is_filled(self) -> None:
        self.assertEqual(self._filled_failures({"src/mod.py": "x = 2\n"}, {"src/mod.py": 91.5}), [])


class FixOfCarriesOnlyWhatStillHolds(unittest.TestCase):
    """`--fix-of` writes the `Lane:` field and carries over only the fields a small fix cannot change."""

    ORIGINAL = (
        "Requirements: FR-001\n\nProcess: SDLC-042\n\nGuides: n/a, no behaviour change\n\nDoor: two-way, one script\n\n"
        "Security docs: rows T1 matched, still true: unchanged\n\nNeutrality: sub-agent n1 of this thread, none raised\n\n"
        "Evidence: red then green\n\nHow: by hand"
    )

    def body(self, changed: dict[str, str], original: str | None = None) -> str:
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, scripts = _make_repo(Path(tmp_str), changed)
            return draft_pr_body.build_body(repo, "refs/remotes/origin/main", scripts, fix_of=(7, original or self.ORIGINAL))

    def test_the_lane_field_names_the_original_and_the_release_note_is_none(self) -> None:
        text = self.body({"docs/guide.md": "hello\n"})
        self.assertIn("Lane: small-fix of #7", text)
        self.assertIn("Release note: none", text)

    def test_requirements_door_and_guides_are_carried_but_evidence_and_review_are_not(self) -> None:
        text = self.body({"docs/guide.md": "hello\n"})
        for line in ("Requirements: FR-001", "Door: two-way, one script", "Guides: n/a, no behaviour change"):
            self.assertIn(line, text)
        self.assertNotIn("red then green", text)
        self.assertRegex(text, r"(?m)^Review: Standards: <")

    def test_neutrality_keeps_its_placeholder_with_the_original_in_a_comment_only(self) -> None:
        fields = [("Door", "<d>"), ("Neutrality", "<reader>"), ("Review", "<r>")]
        text = draft_pr_body.lane_field("Neutrality", "<reader>", 7, self.ORIGINAL, fields, set(), False)
        self.assertRegex(text, r"(?m)^Neutrality: <reader>$")
        self.assertRegex(text, r"<!-- original PR's value: sub-agent n1")

    def test_security_docs_is_carried_only_when_the_matched_rows_are_a_subset(self) -> None:
        carried = self.body({"docs/guide.md": "hello\n"})
        self.assertIn("Security docs: rows T1 matched, still true: unchanged", carried)
        wider = self.body({"src/guarded.py": "x = 1\n"}, original="Security docs: none matched\n")
        self.assertNotIn("Security docs: none matched\n\nSecurity", wider)
        self.assertNotIn("Security docs: rows", wider)

    def test_a_hyphenated_matched_row_named_by_the_original_is_carried(self) -> None:
        """Guard: red if the carry read only plain row IDs, so a hyphenated matched row looked unnamed."""
        fields = [("Security docs", "<shape>")]
        original = "Security docs: rows T-API-7 matched, still true: unchanged"
        carried = draft_pr_body.lane_field("Security docs", "<shape>", 7, original, fields, {"T-API-7"}, False)
        self.assertEqual(carried, "Security docs: rows T-API-7 matched, still true: unchanged")
        self.assertIsNone(draft_pr_body.lane_field("Security docs", "<shape>", 7, original, fields, {"T-API-7", "T-DB-4"}, False))

    def test_a_security_docs_edit_never_carries_the_original_shape(self) -> None:
        text = self.body({"docs/security/threat-model.md": MODEL + "| T2 | B | S | d | `x` | c | t | r |\n"})
        self.assertNotIn("Security docs: rows T1 matched, still true", text)


class FixOfPlumbing(unittest.TestCase):
    ORIGINAL = FixOfCarriesOnlyWhatStillHolds.ORIGINAL

    def test_a_carried_process_field_replaces_the_computed_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, scripts = _make_repo(Path(tmp_str), {"docs/guide.md": "hello\n"})
            text = draft_pr_body.build_body(repo, "refs/remotes/origin/main", scripts, fix_of=(7, self.ORIGINAL))
            self.assertIn("Process: SDLC-042", text)
            self.assertNotIn("Process: n/a", text)

    def test_an_original_without_a_field_or_with_it_unfilled_carries_nothing(self) -> None:
        fields = [("Door", "<d>"), ("Requirements", "<r>")]
        self.assertIsNone(draft_pr_body.lane_field("Door", "<d>", 7, "Requirements: FR-001", fields, set(), False))
        self.assertIsNone(draft_pr_body.lane_field("Door", "<d>", 7, "Door: <d>\n\nRequirements: FR-001", fields, set(), False))

    def test_neutrality_has_no_hint_when_the_original_has_no_value(self) -> None:
        fields = [("Neutrality", "<n>"), ("Review", "<r>")]
        self.assertEqual(draft_pr_body.lane_field("Neutrality", "<n>", 7, "Review: x", fields, set(), False), None)

    def test_only_the_security_docs_field_is_carried_by_the_security_rule(self) -> None:
        fields = [("Evidence", "<e>"), ("Security docs", "<s>")]
        self.assertIsNone(draft_pr_body.lane_field("Evidence", "<e>", 7, "Evidence: none matched", fields, set(), False))

    def test_an_unfilled_security_docs_value_is_not_carried(self) -> None:
        fields = [("Security docs", "none matched"), ("Review", "<r>")]
        self.assertIsNone(draft_pr_body.lane_field("Security docs", "none matched", 7, "Security docs: none matched", fields, set(), False))

    def test_security_docs_carries_only_for_a_subset_of_the_originals_rows(self) -> None:
        fields = [("Security docs", "<s>"), ("Review", "<r>")]
        carry = lambda text, matched: draft_pr_body.lane_field("Security docs", "<s>", 7, text, fields, matched, False)  # noqa: E731
        self.assertEqual(carry("Security docs: rows T1 matched, still true", {"T1"}), "Security docs: rows T1 matched, still true")
        self.assertIsNone(carry("Security docs: rows T1 matched, still true", {"T1", "T2"}))
        self.assertEqual(carry("Security docs: none matched", set()), "Security docs: none matched")
        self.assertIsNone(carry("Security docs: delta by someone", set()))
        self.assertIsNone(carry("Security docs: rowsX matched, still true", set()))
        self.assertIsNone(carry("Security docs: matched rows no longer none matched", set()))

    def test_the_threat_model_is_read_when_present_so_matched_rows_stop_a_carried_none_matched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, scripts = _make_repo(Path(tmp_str), {"src/guarded.py": "x = 1\n"})
            text = draft_pr_body.build_body(repo, "refs/remotes/origin/main", scripts, fix_of=(7, "Security docs: none matched"))
            self.assertNotRegex(text, r"(?m)^Security docs: none matched")

    def test_fetch_asks_gh_for_the_named_pr_with_a_timeout_and_raises_on_failure(self) -> None:
        from unittest import mock
        done = subprocess.CompletedProcess([], 0, stdout="body text", stderr="")
        with mock.patch.object(draft_pr_body.subprocess, "run", return_value=done) as run:
            self.assertEqual(draft_pr_body.fetch_pr_body(7), "body text")
        argv = run.call_args.args[0]
        self.assertEqual(argv[:2], ["gh", "api"])
        self.assertTrue(argv[2].endswith("/pulls/7"))
        self.assertEqual(argv[3:], ["--jq", ".body // \"\""])
        self.assertEqual(run.call_args.kwargs["timeout"], draft_pr_body.GH_TIMEOUT)
        self.assertEqual(draft_pr_body.GH_TIMEOUT, 60)
        failed = subprocess.CompletedProcess([], 1, stdout="", stderr="nope")
        with mock.patch.object(draft_pr_body.subprocess, "run", return_value=failed):
            with self.assertRaises(ValueError):
                draft_pr_body.fetch_pr_body(7)

    def _main(self, repo: Path, *args: str) -> tuple[int, str, str]:
        import contextlib
        import io
        import os

        out, err, cwd = io.StringIO(), io.StringIO(), os.getcwd()
        os.chdir(repo)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = draft_pr_body.main(list(args))
                except SystemExit as exc:
                    code = int(exc.code)
        finally:
            os.chdir(cwd)
        return code, out.getvalue(), err.getvalue()

    def test_fix_of_body_without_fix_of_is_a_usage_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"docs/guide.md": "hello\n"})
            (Path(tmp_str) / "orig.md").write_text(self.ORIGINAL, encoding="utf-8")
            self.assertEqual(self._main(repo, "--fix-of-body", str(Path(tmp_str) / "orig.md"))[0], 2)

    def test_the_lane_field_appears_only_with_fix_of_and_names_that_pr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"docs/guide.md": "hello\n"})
            orig = Path(tmp_str) / "orig.md"
            orig.write_text(self.ORIGINAL, encoding="utf-8")
            code, printed, _ = self._main(repo, "--fix-of", "7", "--fix-of-body", str(orig))
            self.assertEqual(code, 0)
            self.assertIn("Lane: small-fix of #7", printed)
            self.assertIn("Requirements: FR-001", printed)
            code, printed, _ = self._main(repo)
            self.assertNotIn("Lane: small-fix of", printed)

    def test_an_unreadable_fix_of_body_or_failed_fetch_exits_one_with_a_message(self) -> None:
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"docs/guide.md": "hello\n"})
            code, _, err = self._main(repo, "--fix-of", "7", "--fix-of-body", str(Path(tmp_str) / "missing.md"))
            self.assertEqual(code, 1)
            self.assertIn("draft_pr_body:", err)
            with mock.patch.object(draft_pr_body, "fetch_pr_body", side_effect=subprocess.TimeoutExpired("gh", 60)):
                code, _, err = self._main(repo, "--fix-of", "7")
            self.assertEqual(code, 1)
            self.assertIn("draft_pr_body:", err)
            with mock.patch.object(draft_pr_body, "fetch_pr_body", side_effect=ValueError("boom")):
                self.assertEqual(self._main(repo, "--fix-of", "7")[0], 1)


class CommandLine(unittest.TestCase):
    def _main(self, repo: Path, *args: str) -> tuple[int, str]:
        import contextlib
        import io
        import os

        out = io.StringIO()
        cwd = os.getcwd()
        os.chdir(repo)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = draft_pr_body.main(list(args))
        finally:
            os.chdir(cwd)
        return code, out.getvalue()

    def test_the_body_goes_to_the_out_file_or_stdout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, _ = _make_repo(tmp, {"docs/guide.md": "hello\n"})
            target = tmp / "out.md"
            code, printed = self._main(repo, "--out", str(target))
            self.assertEqual((code, printed), (0, ""))
            self.assertIn("Process: n/a", target.read_text(encoding="utf-8"))
            code, printed = self._main(repo)
            self.assertEqual(code, 0)
            self.assertIn("Before:", printed)

    def test_the_body_is_found_from_a_subdirectory_of_the_repository(self) -> None:
        """Guard: red if the repository root were the working directory, so a run from a subdirectory found no template."""
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"docs/guide.md": "hello\n"})
            code, printed = self._main(repo / "docs")
        self.assertEqual(code, 0)
        self.assertIn("Before:", printed)

    def test_a_branch_with_no_change_exits_one_and_says_why(self) -> None:
        import contextlib
        import io
        import os

        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"a.md": "x\n"})
            _git(repo, "reset", "-q", "--hard", "refs/remotes/origin/main")
            err = io.StringIO()
            os.chdir(repo)
            try:
                with contextlib.redirect_stderr(err):
                    code = draft_pr_body.main([])
            finally:
                os.chdir(HERE)
        self.assertEqual(code, 1)
        self.assertIn("draft_pr_body: no file differs", err.getvalue())

    def test_an_unreadable_template_exits_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"a.md": "x\n"})
            (repo / ".github" / "pull_request_template.md").unlink()
            self.assertEqual(self._main(repo)[0], 1)

    def test_a_repo_without_a_threat_model_leaves_security_docs_to_the_builder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, scripts = _make_repo(Path(tmp_str), {"docs/guide.md": "hello\n"})
            (repo / "docs" / "security" / "threat-model.md").unlink()
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "drop model")
            body = draft_pr_body.build_body(repo, "refs/remotes/origin/main", scripts)
        self.assertNotIn("Security docs: none matched", body)


class GitReads(unittest.TestCase):
    def test_a_replace_ref_does_not_change_the_changed_paths(self) -> None:
        """Guard: red if git were run with replace objects on, letting a replace ref hide or invent a changed file."""
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"a.md": "x\n"})
            head = _out(repo, "rev-parse", "HEAD").strip()
            (repo / "invented.md").write_text("y\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "other")
            other = _out(repo, "rev-parse", "HEAD").strip()
            _git(repo, "reset", "-q", "--hard", head)
            _git(repo, "replace", head, other)
            paths, _ = draft_pr_body.changes(repo, "refs/remotes/origin/main")
        self.assertIn("a.md", paths)
        self.assertNotIn("invented.md", paths)

    def test_the_first_failing_git_call_is_the_one_reported(self) -> None:
        """Guard: red if a failed `git merge-base` were ignored and a later call's failure reported instead."""
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"a.md": "x\n"})
            with self.assertRaisesRegex(ValueError, "merge-base"):
                draft_pr_body.changes(repo, "refs/remotes/origin/nope")

    def test_run_as_a_script_it_writes_the_body(self) -> None:
        """Guard: red if the `__main__` entry were dropped, so the script exits 0 and prints nothing."""
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"docs/guide.md": "hello\n"})
            done = subprocess.run(
                [sys.executable, str(HERE / "draft_pr_body.py")], cwd=repo, env=clean_git_env(), capture_output=True, text=True
            )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Process: n/a", done.stdout)


    def test_run_as_a_script_a_failure_exits_non_zero(self) -> None:
        """Guard: red if the `__main__` entry discarded `main()`'s return value, so a failed run exited 0."""
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, _ = _make_repo(Path(tmp_str), {"a.md": "x\n"})
            (repo / ".github" / "pull_request_template.md").unlink()
            done = subprocess.run(
                [sys.executable, str(HERE / "draft_pr_body.py")], cwd=repo, env=clean_git_env(), capture_output=True, text=True
            )
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("draft_pr_body:", done.stderr)


class FailsClosed(unittest.TestCase):
    def test_a_branch_with_no_change_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, scripts = _make_repo(Path(tmp_str), {"a.md": "x\n"})
            _git(repo, "reset", "-q", "--hard", "refs/remotes/origin/main")
            with self.assertRaises(ValueError):
                draft_pr_body.build_body(repo, "refs/remotes/origin/main", scripts)

    def test_a_missing_base_ref_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            repo, scripts = _make_repo(Path(tmp_str), {"a.md": "x\n"})
            with self.assertRaises(ValueError):
                draft_pr_body.build_body(repo, "refs/remotes/origin/nope", scripts)


if __name__ == "__main__":
    unittest.main()
