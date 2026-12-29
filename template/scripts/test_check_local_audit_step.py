"""Guard tests for check_local_audit_step.py, run standalone: python3 scripts/test_check_local_audit_step.py"""

from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_local_audit_step as guard  # noqa: E402

SCRIPT = "scripts/full-suite.sh"


def project(script_text: str | None, values: str | None = f"local_full_suite_script: '{SCRIPT}'\n") -> Path:
    root = Path(tempfile.mkdtemp())
    if values is not None:
        (root / "forge-values.yml").write_text(values)
    if script_text is not None:
        (root / "scripts").mkdir()
        (root / SCRIPT).write_text(script_text)
    return root


class TheAuditStepIsRequired(unittest.TestCase):
    def test_a_script_naming_the_step_passes(self) -> None:
        code, lines = guard.check(project("run_step dependency-audit pip-audit\n"))
        self.assertEqual((code, lines), (0, []))

    def test_the_step_name_only_inside_a_workflow_file_name_fails(self) -> None:
        code, lines = guard.check(project("# the dependency-audit.yml workflow was dropped\n"))
        self.assertEqual(code, 1)
        self.assertIn(SCRIPT, lines[0])

    def test_the_step_name_as_part_of_a_longer_word_fails(self) -> None:
        self.assertEqual(guard.check(project("run_step my-dependency-audit-x\n"))[0], 1)

    def test_the_step_name_with_only_a_prefix_attached_fails(self) -> None:
        self.assertEqual(guard.check(project("run_step my-dependency-audit x\n"))[0], 1)

    def test_a_script_with_neither_form_fails_naming_the_file_and_both_forms(self) -> None:
        code, lines = guard.check(project("run_step tests pytest\n"))
        self.assertEqual(code, 1)
        self.assertIn(SCRIPT, lines[0])
        self.assertIn("dependency-audit", lines[0])
        self.assertIn("omitted", lines[0])


class AnOmissionNeedsAReason(unittest.TestCase):
    def test_an_omission_with_a_reason_passes_and_prints_the_reason(self) -> None:
        code, lines = guard.check(project("# dependency-audit: omitted — no network in the sandbox\n"))
        self.assertEqual(code, 0)
        self.assertIn("no network in the sandbox", lines[0])

    def test_an_omission_with_a_prefixed_name_does_not_count(self) -> None:
        self.assertEqual(guard.check(project("# my-dependency-audit: omitted — because\n"))[0], 1)

    def test_an_omission_without_a_dash_but_with_a_reason_passes(self) -> None:
        self.assertEqual(guard.check(project("# dependency-audit: omitted because the registry is private\n"))[0], 0)

    def test_an_omission_with_only_a_dash_after_it_fails_for_each_dash(self) -> None:
        for dash in ("-", "–", "—"):
            code, lines = guard.check(project(f"# dependency-audit: omitted {dash}\n"))
            self.assertEqual(code, 1, dash)
            self.assertIn("without a reason", lines[0])

    def test_a_bare_omission_with_nothing_after_it_fails(self) -> None:
        self.assertEqual(guard.check(project("# dependency-audit: omitted\n"))[0], 1)

    def test_an_omission_with_an_empty_reason_fails(self) -> None:
        code, lines = guard.check(project("# dependency-audit: omitted —   \n"))
        self.assertEqual(code, 1)
        self.assertIn("without a reason", lines[0])

    def test_an_empty_omission_does_not_pass_through_a_later_step_name(self) -> None:
        code, _ = guard.check(project("# dependency-audit: omitted —\nrun_step dependency-audit x\n"))
        self.assertEqual(code, 1)


class MissingInputs(unittest.TestCase):
    def test_an_absent_script_passes_with_a_note(self) -> None:
        code, lines = guard.check(project(None))
        self.assertEqual(code, 0)
        self.assertIn("does not exist yet", lines[0])

    def test_a_missing_values_file_fails_closed(self) -> None:
        code, lines = guard.check(project("dependency-audit\n", values=None))
        self.assertEqual(code, 1)
        self.assertIn("forge-values.yml is missing", lines[0])

    def test_a_values_file_without_the_key_fails_closed(self) -> None:
        code, lines = guard.check(project("dependency-audit\n", values="role: 'single'\n"))
        self.assertEqual(code, 1)
        self.assertIn("has no local_full_suite_script value", lines[0])


class Main(unittest.TestCase):
    def test_a_failure_prints_to_stderr_and_returns_one(self) -> None:
        root = project("nothing\n")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(guard, "ROOT", root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = guard.main()
        self.assertEqual((code, out.getvalue()), (1, ""))
        self.assertIn("dependency-audit", err.getvalue())

    def test_a_pass_with_a_reason_prints_to_stdout(self) -> None:
        root = project("# dependency-audit: omitted — offline sandbox\n")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(guard, "ROOT", root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = guard.main()
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertIn("offline sandbox", out.getvalue())


class RunAsAScript(unittest.TestCase):
    def test_the_script_run_from_a_project_exits_with_the_verdict(self) -> None:
        for text, expected in (("nothing\n", 1), ("dependency-audit\n", 0)):
            root = project(text)
            (root / "scripts").mkdir(exist_ok=True)
            for name in ("check_local_audit_step.py", "forge_values.py"):
                shutil.copy(Path(guard.__file__).parent / name, root / "scripts" / name)
            run = subprocess.run([sys.executable, str(root / "scripts" / "check_local_audit_step.py")], capture_output=True, text=True)
            self.assertEqual(run.returncode, expected, run.stderr)


if __name__ == "__main__":
    unittest.main()
