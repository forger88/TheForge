"""Guard tests for the governed-field check: a `Process:` or `Tests:` entry must account for the governed files a PR changes."""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402

SCRIPT_DIR = Path(__file__).resolve().parent
ON = check_review_gate.GOVERNED_FIELDS_REQUIRED_FROM
FIELDS = [("Process", "<the SDLC- statement(s), or none, or n/a>"), ("Tests", "<scoped test commands; coverage: `<module>: baseline <pct> → branch <pct>`>")]
MODULES = {"tools/cli.py": "tools/cli.py", "src/app/core.py": "core.py", "pkg/load_rules.py": "load_rules.py", "pkg/my_*mod.py": "my_*mod.py"}


def failures(process: str | None = "SDLC-001", tests: str | None = "pytest: 3 passed; n/a", paths: list[str] | None = None, today: date = ON) -> list[str]:
    body = ""
    if process is not None:
        body += f"Process: {process}\n\n"
    if tests is not None:
        body += f"Tests: {tests}\n"
    return check_review_gate.governed_field_failures(body, FIELDS, paths or [], MODULES, today)


class GovernedFieldsSwitchOnDate(unittest.TestCase):
    def test_the_governed_field_check_switches_on_the_documented_date(self) -> None:
        """The other tests read the date from the constant, so moving the constant would leave them
        green; the threat model states this date literally."""
        self.assertEqual(ON, date(2026, 12, 13))


class ProcessNaOnGovernedPathFails(unittest.TestCase):
    PATHS = ("CLAUDE.md", "template/CLAUDE.md", ".forge/a.md", "template/.forge/a.md", ".agents/skills/x/SKILL.md", "template/.agents/skills/x/SKILL.md.jinja", "docs/agents/x.md", "template/docs/agents/x.md", "docs/software-development-lifecycle.md", "template/docs/software-development-lifecycle.md")

    def test_n_a_fails_on_every_governed_pattern(self) -> None:
        """Guard: red if a pattern is dropped from PROCESS_GOVERNED_PATTERNS."""
        for path in self.PATHS:
            with self.subTest(path=path):
                found = failures(process="n/a", paths=[path])
                self.assertEqual(len(found), 1, found)
                self.assertIn(path, found[0])

    def test_a_dressed_n_a_still_fails(self) -> None:
        """Guard: red if markdown dressing hides the `n/a`."""
        for value in ("**n/a**", "`n/a`", "_n/a_", "n/a, nothing"):
            with self.subTest(value=value):
                self.assertEqual(len(failures(process=value, paths=["CLAUDE.md"])), 1)

    def test_an_sdlc_citation_or_none_passes(self) -> None:
        for value in ("SDLC-001", "**SDLC-014**, SDLC-037", "none", "None, it introduces no policy", "`none`"):
            with self.subTest(value=value):
                self.assertEqual(failures(process=value, paths=["CLAUDE.md"]), [])

    def test_a_word_that_only_starts_with_none_fails(self) -> None:
        """Guard: red if `none` is matched as a bare prefix."""
        self.assertEqual(len(failures(process="nonetheless n/a", paths=["CLAUDE.md"])), 1)

    def test_n_a_on_an_ungoverned_path_passes(self) -> None:
        self.assertEqual(failures(process="n/a", paths=["scripts/x.py", "docs/guide.md", "README.md", "my.forge/a.md", "notCLAUDE.md", "CLAUDE.md.bak", "xdocs/agents/a.md", "my.agents/skills/a", "xdocs/software-development-lifecycle.md", "docs/software-development-lifecycle.md.bak"]), [])

    def test_the_first_matching_path_is_named(self) -> None:
        found = failures(process="n/a", paths=["scripts/x.py", ".forge/a.md", "CLAUDE.md"])
        self.assertIn(".forge/a.md", found[0])

    def test_a_missing_or_placeholder_process_field_is_left_to_the_template_check(self) -> None:
        """Guard: red if a missing field is reported a second time here."""
        self.assertEqual(failures(process=None, paths=["CLAUDE.md"]), [])
        self.assertEqual(failures(process="<the SDLC- statement(s), or none, or n/a>", paths=["CLAUDE.md"]), [])

    def test_the_check_is_independent_of_which_template_has_a_process_field(self) -> None:
        body = "Process: n/a\n"
        self.assertEqual(check_review_gate.governed_field_failures(body, [("Tests", "<t>")], ["CLAUDE.md"], {}, ON), [])


class ProcessValueRulesEachFailAlone(unittest.TestCase):
    """One test per rule of the `Process:` check, so removing any one rule alone goes red."""

    def test_a_bare_sdlc_word_is_not_a_statement_citation(self) -> None:
        """Guard: red if the ID pattern is reduced to the bare word."""
        for value in ("n/a (no SDLC statement applies)", "SDLC- pending", "SDLC-x"):
            with self.subTest(value=value):
                self.assertEqual(len(failures(process=value, paths=["CLAUDE.md"])), 1)

    def test_none_counts_only_as_the_leading_word(self) -> None:
        """Guard: red if the `none` check searches the whole value instead of its start."""
        for value in ("n/a, none", "n/a (none apply)"):
            with self.subTest(value=value):
                self.assertEqual(len(failures(process=value, paths=["CLAUDE.md"])), 1)

    def test_a_commented_out_process_line_is_not_graded_or_credited(self) -> None:
        """Guard: red if the body's HTML comments are not stripped before the fields are read."""
        body = "<!--\nProcess: SDLC-001\n-->\nProcess: n/a\n\nTests: pytest\n"
        self.assertEqual(len(check_review_gate.governed_field_failures(body, FIELDS, ["CLAUDE.md"], MODULES, ON)), 1)

    def test_a_governed_directory_needs_its_trailing_slash(self) -> None:
        """Guard: red if a directory pattern loses its slash and so matches a longer name."""
        for path in (".forgery/a.md", ".agents/skillset/a.md", "docs/agentsmith/a.md", "x/.forgery/a.md"):
            with self.subTest(path=path):
                self.assertEqual(failures(process="n/a", paths=[path]), [])

    def test_a_governed_pattern_dot_is_a_literal_dot(self) -> None:
        """Guard: red if an escaped dot in a pattern becomes a wildcard."""
        for path in ("xforge/a.md", "xagents/skills/a.md", "CLAUDExmd", "docs/software-development-lifecyclexmd"):
            with self.subTest(path=path):
                self.assertEqual(failures(process="n/a", paths=[path]), [])


class TestsEntryRulesEachFailAlone(unittest.TestCase):
    """One test per rule of the `Tests:` entry pattern."""

    ENTRY = "tools/cli.py: baseline 80% \u2192 branch 82%"

    def _fails(self, tests: str) -> bool:
        return len(failures(tests=tests, paths=["tools/cli.py"])) == 1

    def test_a_dot_or_hyphen_before_the_name_does_not_satisfy(self) -> None:
        """Guard: red if `.` or `-` leaves the lookbehind's character set."""
        for prefix in ("old-", "v1.", "x/", "x_", "x9"):
            with self.subTest(prefix=prefix):
                self.assertTrue(self._fails(prefix + self.ENTRY))

    def test_a_separator_may_be_only_dressing_and_at_most_eight_long(self) -> None:
        """Guard: red if the separator class is widened to any character or its bound grows."""
        for sep in (":", " ", "`:", "*:", "_:", ": " * 4, " " * 8):
            with self.subTest(sep=sep):
                self.assertFalse(self._fails(f"tools/cli.py{sep}baseline 80 \u2192 branch 82"))
        for sep in (" and then ", " xy ", " " * 9, "; ", ", "):
            with self.subTest(sep=sep):
                self.assertTrue(self._fails(f"tools/cli.py{sep}baseline 80 \u2192 branch 82"))

    def test_each_dressing_character_of_the_separator_is_accepted(self) -> None:
        """Guard: red if a dressing character (backtick, `*`, `_`, colon, space) leaves the separator class."""
        for sep in ("`", "*", "_", ":", " "):
            with self.subTest(sep=sep):
                self.assertFalse(self._fails(f"tools/cli.py{sep} baseline 80 \u2192 branch 82"))

    def test_only_an_arrow_joins_the_two_numbers(self) -> None:
        """Guard: red if the arrow is replaced by a run of any non-space characters."""
        for joiner in ("=>", "to", "xyz", "-", "\u2014"):
            with self.subTest(joiner=joiner):
                self.assertTrue(self._fails(f"tools/cli.py: baseline 80 {joiner} branch 82"))

    def test_the_numbers_may_carry_up_to_four_decimals_and_three_integer_digits(self) -> None:
        """Guard: red if the decimal part is dropped or the digit bounds change."""
        for entry in ("baseline 90.5% \u2192 branch 91.25%", "baseline 90.1234 \u2192 branch 91.1234", "baseline 100 \u2192 branch 100"):
            with self.subTest(entry=entry):
                self.assertFalse(self._fails("tools/cli.py: " + entry))
        for entry in ("baseline 90.12345 \u2192 branch 91", "baseline 1000 \u2192 branch 91", "baseline 90. \u2192 branch 91"):
            with self.subTest(entry=entry):
                self.assertTrue(self._fails("tools/cli.py: " + entry))

    def test_the_entry_is_matched_without_regard_to_case(self) -> None:
        """Guard: red if the entry match becomes case-sensitive."""
        self.assertFalse(self._fails("TOOLS/CLI.PY: Baseline 80% \u2192 BRANCH 82%"))

    def test_a_commented_out_entry_does_not_satisfy(self) -> None:
        """Guard: red if the body's HTML comments are not stripped before the Tests entry is read."""
        body = f"Process: SDLC-001\n\n<!--\nTests: {self.ENTRY}\n-->\nTests: pytest\n"
        found = check_review_gate.governed_field_failures(body, FIELDS, ["tools/cli.py"], MODULES, ON)
        self.assertEqual(len(found), 1)


class ProcessPatternsMatchTheTemplate(unittest.TestCase):
    def test_every_pattern_names_a_path_the_template_process_placeholder_lists(self) -> None:
        """Guard: red if the pattern list and the template's own `Process:` placeholder drift apart."""
        template = (SCRIPT_DIR.parent / ".github" / "pull_request_template.md.jinja")
        if not template.is_file():
            template = SCRIPT_DIR.parent / ".github" / "pull_request_template.md"
        text = template.read_text(encoding="utf-8")
        process = next(line for line in text.splitlines() if line.startswith("Process:"))
        subjects = ("CLAUDE.md", "`.forge/`", "skill", "`docs/agents/`", "lifecycle doc")
        for subject in subjects:
            self.assertIn(subject, process)
        self.assertEqual(len(subjects), len(check_review_gate.PROCESS_GOVERNED_PATTERNS))


class TestsNeedsEveryListedTouchedModule(unittest.TestCase):
    def test_a_listed_module_with_no_entry_fails_and_is_named(self) -> None:
        """Guard: red if the Tests: rule is removed."""
        found = failures(tests="pytest 3 passed", paths=["tools/cli.py"])
        self.assertEqual(len(found), 1)
        self.assertIn("tools/cli.py", found[0])

    def test_no_code_touched_does_not_excuse_a_touched_module(self) -> None:
        self.assertEqual(len(failures(tests="n/a — no code touched", paths=["tools/cli.py"])), 1)
        self.assertEqual(len(failures(tests="coverage not recorded", paths=["tools/cli.py"])), 1)

    def test_key_or_full_path_entries_both_satisfy(self) -> None:
        self.assertEqual(failures(tests="`core.py: baseline 90% → branch 91%`", paths=["src/app/core.py"]), [])
        self.assertEqual(failures(tests="src/app/core.py: baseline 90 → branch 91.5", paths=["src/app/core.py"]), [])

    def test_an_ascii_arrow_and_a_removed_module_pass(self) -> None:
        self.assertEqual(failures(tests="tools/cli.py: baseline 80% -> branch 82%", paths=["tools/cli.py"]), [])
        self.assertEqual(failures(tests="tools/cli.py: baseline 80% → branch removed", paths=["tools/cli.py"]), [])

    def test_a_module_whose_name_holds_dressing_characters_can_be_satisfied(self) -> None:
        """Guard: red if dressing is stripped from the whole value, so an underscore name never matches."""
        for tests in ("pkg/load_rules.py: baseline 100 \u2192 branch 100", "`pkg/load_rules.py`: baseline 90% -> branch 91%", "**load_rules.py**: baseline 1 \u2192 branch 2", "my_*mod.py: baseline 1 \u2192 branch 2"):
            path = "pkg/my_*mod.py" if "my_" in tests else "pkg/load_rules.py"
            with self.subTest(tests=tests):
                self.assertEqual(failures(tests=tests, paths=[path]), [])

    def test_a_dressed_entry_passes(self) -> None:
        self.assertEqual(failures(tests="**tools/cli.py**: baseline 80% → branch 82%", paths=["tools/cli.py"]), [])

    def test_a_same_basename_entry_for_another_path_does_not_satisfy(self) -> None:
        """Guard: red if the name match has no path-character boundary."""
        self.assertEqual(len(failures(tests="other/tools/cli.py: baseline 80% → branch 82%", paths=["tools/cli.py"])), 1)
        self.assertEqual(len(failures(tests="xtools/cli.py: baseline 80% → branch 82%", paths=["tools/cli.py"])), 1)

    def test_an_entry_without_both_numbers_fails(self) -> None:
        for tests in ("tools/cli.py: baseline 80%", "tools/cli.py: branch 82%", "tools/cli.py: baseline x → branch y"):
            with self.subTest(tests=tests):
                self.assertEqual(len(failures(tests=tests, paths=["tools/cli.py"])), 1)

    def test_each_missing_module_gets_one_failure(self) -> None:
        found = failures(tests="tools/cli.py: baseline 80% → branch 82%", paths=["tools/cli.py", "src/app/core.py"])
        self.assertEqual(len(found), 1)
        self.assertIn("src/app/core.py", found[0])
        self.assertEqual(len(failures(tests="n/a", paths=["tools/cli.py", "src/app/core.py"])), 2)

    def test_an_unlisted_touched_file_needs_nothing(self) -> None:
        self.assertEqual(failures(tests="n/a — no code touched", paths=["tools/other.py", "README.md"]), [])

    def test_a_missing_or_placeholder_tests_field_is_left_to_the_template_check(self) -> None:
        self.assertEqual(failures(tests=None, paths=["tools/cli.py"]), [])
        self.assertEqual(failures(tests=FIELDS[1][1], paths=["tools/cli.py"]), [])

    def test_a_hostile_body_is_graded_in_linear_time(self) -> None:
        """Guard: red if the entry pattern backtracks on long input."""
        import time

        start = time.monotonic()
        failures(tests="tools/cli.py" + ":" * 50000 + " baseline " + "9" * 50000, paths=["tools/cli.py"])
        failures(process="*" * 100000, paths=["CLAUDE.md"])
        self.assertLess(time.monotonic() - start, 5)


class SwitchOn(unittest.TestCase):
    def test_no_failure_the_day_before_and_a_failure_on_the_day(self) -> None:
        """Guard: red if the date gate is removed or reversed."""
        self.assertEqual(failures(process="n/a", paths=["CLAUDE.md"], today=ON - timedelta(days=1)), [])
        self.assertEqual(len(failures(process="n/a", paths=["CLAUDE.md"], today=ON)), 1)
        self.assertEqual(failures(tests="n/a", paths=["tools/cli.py"], today=ON - timedelta(days=1)), [])


class ModuleRootPrefix(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.scripts = Path(tmp.name) / "scripts"
        self.scripts.mkdir()
        shutil.copy(SCRIPT_DIR / "_git_subprocess.py", self.scripts)

    def put(self, module_root: str, baseline: str | None, checker: str | None = None) -> None:
        source = (SCRIPT_DIR / "check_coverage_baseline.py").read_text(encoding="utf-8") if checker is None else checker
        source = re.sub(r"^MODULE_ROOT = .*$", f"MODULE_ROOT = {module_root}", source, flags=re.MULTILINE)
        (self.scripts / "check_coverage_baseline.py").write_text(source, encoding="utf-8")
        if baseline is not None:
            (self.scripts / "coverage_baseline.json").write_text(baseline, encoding="utf-8")

    def test_no_baseline_is_no_modules(self) -> None:
        self.put("Path(__file__).resolve().parent.parent", None)
        self.assertEqual(check_review_gate.load_coverage_modules(self.scripts), {})

    def test_a_repo_root_module_root_maps_keys_to_themselves(self) -> None:
        self.put("Path(__file__).resolve().parent.parent", json.dumps({"modules": {"a/b.py": 90}}))
        self.assertEqual(check_review_gate.load_coverage_modules(self.scripts), {"a/b.py": "a/b.py"})

    def test_a_non_root_module_root_maps_keys_to_repo_paths(self) -> None:
        """Guard: red if the prefix is dropped, so a key never matches the changed path."""
        self.put('Path(__file__).resolve().parent.parent / "backend" / "src"', json.dumps({"modules": {"app.py": 90}}))
        self.assertEqual(check_review_gate.load_coverage_modules(self.scripts), {"backend/src/app.py": "app.py"})

    def test_a_module_root_outside_the_repo_fails_closed(self) -> None:
        self.put('Path(__file__).resolve().parent.parent.parent', json.dumps({"modules": {"a.py": 1}}))
        with self.assertRaises(ValueError):
            check_review_gate.load_coverage_modules(self.scripts)

    def test_an_unreadable_baseline_fails_closed(self) -> None:
        """Guard: red if a broken baseline reads as no modules, which would excuse every Tests: entry."""
        for text in ("{not json", json.dumps({"nomodules": {}}), json.dumps({"modules": [1]})):
            with self.subTest(text=text):
                self.put("Path(__file__).resolve().parent.parent", text)
                with self.assertRaises(ValueError):
                    check_review_gate.load_coverage_modules(self.scripts)

    def test_a_baseline_moved_off_the_default_path_is_still_found_through_the_checker(self) -> None:
        """Guard: red if the baseline is looked for at a second hard-coded path, so a moved baseline reads as no modules."""
        self.put("Path(__file__).resolve().parent.parent", None)
        text = (self.scripts / "check_coverage_baseline.py").read_text(encoding="utf-8")
        moved = re.sub(r"with_name\(['\"]coverage_baseline\.json['\"]\)", 'with_name("moved.json")', text)
        self.assertNotEqual(moved, text)
        (self.scripts / "check_coverage_baseline.py").write_text(moved, encoding="utf-8")
        (self.scripts / "moved.json").write_text(json.dumps({"modules": {"a.py": 1}}), encoding="utf-8")
        self.assertEqual(check_review_gate.load_coverage_modules(self.scripts), {"a.py": "a.py"})

    def test_a_baseline_with_no_checker_fails_closed(self) -> None:
        self.put("Path(__file__).resolve().parent.parent", json.dumps({"modules": {}}))
        (self.scripts / "check_coverage_baseline.py").unlink()
        with self.assertRaises(ValueError):
            check_review_gate.load_coverage_modules(self.scripts)


class MainRunsTheCheck(unittest.TestCase):
    """`main()` with the real wiring: a template with the two fields, today past the switch-on date."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "template.md").write_text("Process: <p>\n\nTests: <t>\n", encoding="utf-8")

    def run_main(self, body: str, paths: list[str], today: str | None = None) -> tuple[int, str]:
        (self.tmp / "body.txt").write_text(body, encoding="utf-8")
        (self.tmp / "files.txt").write_text("\n".join(paths) + "\n", encoding="utf-8")
        argv = [str(self.tmp / "body.txt"), str(self.tmp / "files.txt"), today or (ON + timedelta(days=1)).isoformat(), "--pr-template", str(self.tmp / "template.md"), "--values-root", str(self.tmp)]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = check_review_gate.main(argv)
        return code, err.getvalue()

    def test_a_governed_change_with_process_n_a_fails_through_main(self) -> None:
        """Guard: red if `main()` never calls the check."""
        code, err = self.run_main("Process: n/a\n\nTests: x\n", ["docs/agents/x.md"], "2099-01-01")
        self.assertIn("`Process:` must name", err)
        self.assertEqual(code, 1)

    def test_the_same_body_passes_before_the_switch_on_date(self) -> None:
        _, err = self.run_main("Process: n/a\n\nTests: x\n", ["CLAUDE.md"], (ON - timedelta(days=1)).isoformat())
        self.assertNotIn("`Process:` must name", err)

    def test_a_missing_field_is_reported_once(self) -> None:
        _, err = self.run_main("Tests: x\n", ["CLAUDE.md"], "2099-01-01")
        self.assertEqual(err.count("`Process:`"), 1)
        self.assertIn("field missing", err)

    def test_an_unreadable_baseline_stops_the_check_through_main(self) -> None:
        """Guard: red if a baseline that cannot be read is swallowed, which would excuse every Tests: entry."""
        with mock.patch.object(check_review_gate, "load_coverage_modules", side_effect=ValueError("boom")):
            code, err = self.run_main("Process: SDLC-001\n\nTests: x\n", ["tools/cli.py"], "2099-01-01")
        self.assertEqual(code, 1)
        self.assertIn("could not check the `Tests:` field against the coverage baseline: boom", err)

    def test_the_baseline_is_not_read_before_the_switch_on_date(self) -> None:
        with mock.patch.object(check_review_gate, "load_coverage_modules", side_effect=ValueError("boom")):
            _, err = self.run_main("Process: SDLC-001\n\nTests: x\n", ["tools/cli.py"], (ON - timedelta(days=1)).isoformat())
        self.assertNotIn("coverage baseline", err)


if __name__ == "__main__":
    unittest.main()
