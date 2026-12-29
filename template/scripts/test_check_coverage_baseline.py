"""Guard tests for check_coverage_baseline.py, run standalone:
python3 scripts/test_check_coverage_baseline.py"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_coverage_baseline  # noqa: E402

try:
    from _git_env import clean_git_env  # noqa: E402
except ImportError:
    from _git_subprocess import clean_git_env  # noqa: E402


def _write_baseline(path: Path, modules: dict) -> None:
    path.write_text(json.dumps({"modules": modules}), encoding="utf-8")


class Checks(unittest.TestCase):
    """The guard test: each of these must go red if the shape check, the
    range check, the growth check, or the missing-file/unreachable-origin
    fallbacks are removed."""

    def _run(self, *, modules: dict, module_root: Path, origin_modules: dict | None) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            baseline = Path(tmp) / "coverage_baseline.json"
            _write_baseline(baseline, modules)
            stderr = io.StringIO()
            with (
                mock.patch.object(check_coverage_baseline, "BASELINE", baseline),
                mock.patch.object(check_coverage_baseline, "MODULE_ROOT", module_root),
                mock.patch.object(check_coverage_baseline, "_origin_main_modules", return_value=origin_modules),
                contextlib.redirect_stderr(stderr),
            ):
                return check_coverage_baseline.main(), stderr.getvalue()

    def test_no_baseline_file_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stderr = io.StringIO()
            with (
                mock.patch.object(check_coverage_baseline, "BASELINE", Path(tmp) / "missing.json"),
                mock.patch.object(check_coverage_baseline, "MODULE_ROOT", Path(tmp)),
                mock.patch.object(check_coverage_baseline, "_origin_main_modules", return_value=None),
                contextlib.redirect_stderr(stderr),
            ):
                status = check_coverage_baseline.main()
        self.assertEqual(status, 0)

    def test_entry_for_a_module_that_does_not_exist_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            status, stderr = self._run(modules={"missing/module.py": 90}, module_root=tmp, origin_modules=None)
        self.assertEqual(status, 1)
        self.assertIn("not found under", stderr)

    def test_entry_for_a_real_module_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            (tmp / "real_module.py").write_text("x = 1\n", encoding="utf-8")
            status, stderr = self._run(modules={"real_module.py": 90}, module_root=tmp, origin_modules=None)
        self.assertEqual(status, 0)
        self.assertEqual(stderr, "")

    def test_percentage_above_100_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            (tmp / "m.py").write_text("x = 1\n", encoding="utf-8")
            status, stderr = self._run(modules={"m.py": 150}, module_root=tmp, origin_modules=None)
        self.assertEqual(status, 1)
        self.assertIn("not a 0-100 coverage percentage", stderr)

    def test_negative_percentage_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            (tmp / "m.py").write_text("x = 1\n", encoding="utf-8")
            status, stderr = self._run(modules={"m.py": -5}, module_root=tmp, origin_modules=None)
        self.assertEqual(status, 1)
        self.assertIn("not a 0-100 coverage percentage", stderr)

    def test_non_numeric_percentage_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            (tmp / "m.py").write_text("x = 1\n", encoding="utf-8")
            status, stderr = self._run(modules={"m.py": "high"}, module_root=tmp, origin_modules=None)
        self.assertEqual(status, 1)
        self.assertIn("not a 0-100 coverage percentage", stderr)

    def test_unreachable_origin_skips_growth_check_and_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            (tmp / "m.py").write_text("x = 1\n", encoding="utf-8")
            stdout = io.StringIO()
            with (
                mock.patch.object(check_coverage_baseline, "BASELINE", tmp / "coverage_baseline.json"),
                mock.patch.object(check_coverage_baseline, "MODULE_ROOT", tmp),
                mock.patch.object(check_coverage_baseline, "_origin_main_modules", return_value=None),
                contextlib.redirect_stdout(stdout),
            ):
                _write_baseline(tmp / "coverage_baseline.json", {"m.py": 90})
                status = check_coverage_baseline.main()
        self.assertEqual(status, 0)
        self.assertIn("origin/main not reachable", stdout.getvalue())

    def test_coverage_fallen_against_origin_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            (tmp / "m.py").write_text("x = 1\n", encoding="utf-8")
            status, stderr = self._run(modules={"m.py": 80}, module_root=tmp, origin_modules={"m.py": 90})
        self.assertEqual(status, 1)
        self.assertIn("fell from 90", stderr)
        self.assertIn("to 80", stderr)

    def test_coverage_equal_to_origin_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            (tmp / "m.py").write_text("x = 1\n", encoding="utf-8")
            status, stderr = self._run(modules={"m.py": 90}, module_root=tmp, origin_modules={"m.py": 90})
        self.assertEqual(status, 0)

    def test_coverage_risen_above_origin_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            (tmp / "m.py").write_text("x = 1\n", encoding="utf-8")
            status, stderr = self._run(modules={"m.py": 95}, module_root=tmp, origin_modules={"m.py": 90})
        self.assertEqual(status, 0)

    def test_an_origin_module_not_in_the_current_baseline_is_not_a_regression(self) -> None:
        """A module dropped from the current baseline (deleted, or genuinely
        untracked now) is not the same thing as its coverage falling."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            status, stderr = self._run(modules={}, module_root=tmp, origin_modules={"gone.py": 90})
        self.assertEqual(status, 0)


EXAMPLE_RULE = ("services/", "services/build.toml", r"(?m)^coverage\s*=")


class UnmeasuredEntries(unittest.TestCase):
    """Guard tests: each goes red if the unmeasured-entry check, its prefix
    scoping, its repo-relative matching or its fail-closed read is removed."""

    def _run(self, files: dict[str, str | bytes], modules: dict, *, rules=(EXAMPLE_RULE,), module_root: str = "") -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            for rel, text in files.items():
                (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
                if isinstance(text, bytes):
                    (tmp / rel).write_bytes(text)
                else:
                    (tmp / rel).write_text(text, encoding="utf-8")
            baseline = tmp / "scripts" / "coverage_baseline.json"
            baseline.parent.mkdir(exist_ok=True)
            _write_baseline(baseline, modules)
            stderr = io.StringIO()
            with (
                mock.patch.object(check_coverage_baseline, "BASELINE", baseline),
                mock.patch.object(check_coverage_baseline, "REPO_ROOT", tmp),
                mock.patch.object(check_coverage_baseline, "MODULE_ROOT", tmp / module_root),
                mock.patch.object(check_coverage_baseline, "COVERAGE_TOOL_RULES", rules),
                mock.patch.object(check_coverage_baseline, "_origin_main_modules", return_value=None),
                contextlib.redirect_stderr(stderr),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                return check_coverage_baseline.main(), stderr.getvalue()

    def test_entry_without_the_tool_fails_naming_entry_and_evidence_file(self) -> None:
        files = {"services/src/a.py": "", "services/build.toml": "name = 'svc'\n"}
        status, stderr = self._run(files, {"services/src/a.py": 80})
        self.assertEqual(status, 1)
        self.assertIn("services/src/a.py", stderr)
        self.assertIn("services/build.toml", stderr)
        self.assertIn("no coverage tool found in services/build.toml; delete the entry, or declare the tool there", stderr)
        self.assertIn("under 'services/'", stderr)

    def test_entry_with_the_tool_declared_passes(self) -> None:
        files = {"services/src/a.py": "", "services/build.toml": "name = 'café'\ncoverage = true\n"}
        status, _ = self._run(files, {"services/src/a.py": 80})
        self.assertEqual(status, 0)

    def test_missing_evidence_file_fails(self) -> None:
        status, stderr = self._run({"services/src/a.py": ""}, {"services/src/a.py": 80})
        self.assertEqual(status, 1)
        self.assertIn("no coverage tool found", stderr)

    def test_unreadable_evidence_file_fails_closed(self) -> None:
        files = {"services/src/a.py": "", "services/build.toml/placeholder": ""}
        status, _ = self._run(files, {"services/src/a.py": 80})
        self.assertEqual(status, 1)

    def test_undecodable_evidence_file_fails_closed(self) -> None:
        files = {"services/src/a.py": "", "services/build.toml": b"\xff\xfe\x00"}
        status, stderr = self._run(files, {"services/src/a.py": 80})
        self.assertEqual(status, 1)
        self.assertIn("no coverage tool found", stderr)

    def test_entry_outside_every_prefix_passes_while_the_tool_is_missing(self) -> None:
        files = {"backend/a.py": "", "services/build.toml": "name = 'svc'\n"}
        status, _ = self._run(files, {"backend/a.py": 80})
        self.assertEqual(status, 0)

    def test_empty_rule_table_is_inert(self) -> None:
        status, _ = self._run({"services/src/a.py": ""}, {"services/src/a.py": 80}, rules=())
        self.assertEqual(status, 0)

    def test_key_is_matched_on_its_repo_relative_path_when_module_root_is_a_subdirectory(self) -> None:
        files = {"services/src/a.py": "", "services/build.toml": "name = 'svc'\n"}
        status, stderr = self._run(files, {"a.py": 80}, module_root="services/src")
        self.assertEqual(status, 1)
        self.assertIn("a.py", stderr)

    def test_entry_resolving_outside_the_repo_is_an_error_when_rules_exist(self) -> None:
        with tempfile.TemporaryDirectory() as outside_str:
            outside = Path(outside_str)
            (outside / "x.py").write_text("", encoding="utf-8")
            files = {"services/build.toml": "name = 'svc'\n"}
            status, stderr = self._run(files, {f"../../{outside.name}/x.py": 80}, module_root="services")
        self.assertEqual(status, 1)
        self.assertIn("/x.py: resolves outside the repository root; fix or remove the entry", stderr)

    def test_tool_name_only_inside_a_string_value_still_fails(self) -> None:
        files = {
            "services/src/a.py": "",
            "services/build.toml": 'note = "enable coverage = true later"\n',
        }
        status, _ = self._run(files, {"services/src/a.py": 80})
        self.assertEqual(status, 1)

    def test_each_row_reads_its_own_evidence_file(self) -> None:
        rules = (EXAMPLE_RULE, ("tools/", "tools/build.cfg", r"(?m)^cov_on\b"))
        files = {"services/build.toml": "name = 'svc'\n", "tools/build.cfg": "cov_on = 1", "services/a.py": "", "tools/b.py": ""}
        status, stderr = self._run(files, {"services/a.py": 80, "tools/b.py": 80}, rules=rules)
        self.assertEqual(status, 1)
        self.assertIn("services/a.py: under", stderr)
        self.assertNotIn("tools/b.py", stderr)

    def test_an_outside_entry_does_not_hide_a_later_failing_entry(self) -> None:
        with tempfile.TemporaryDirectory() as outside_str:
            outside = Path(outside_str)
            (outside / "x.py").write_text("", encoding="utf-8")
            files = {"services/build.toml": "name = 'svc'\n", "services/src/a.py": ""}
            modules = {f"../../{outside.name}/x.py": 80, "src/a.py": 80}
            _, stderr = self._run(files, modules, module_root="services")
        self.assertIn("outside the repository root", stderr)
        self.assertIn("src/a.py: under", stderr)

    def test_overlapping_prefixes_each_apply_whether_the_earlier_row_passes_or_fails(self) -> None:
        rules = (EXAMPLE_RULE, ("services/src/", "services/src/build.toml", r"(?m)^coverage\s*="))
        passing_first = "coverage = true\n"
        for first_text in (passing_first, "name = 'svc'\n"):
            with self.subTest(first_text=first_text):
                files = {"services/build.toml": first_text, "services/src/build.toml": "name = 'svc'\n", "services/src/a.py": ""}
                status, stderr = self._run(files, {"services/src/a.py": 80}, rules=rules)
                self.assertEqual(status, 1)
                self.assertIn("services/src/build.toml", stderr)

    def test_an_undecodable_evidence_file_that_declares_the_tool_still_fails(self) -> None:
        files = {"services/a.py": "", "services/build.toml": b"coverage = true\n\xff"}
        status, stderr = self._run(files, {"services/a.py": 80})
        self.assertEqual(status, 1)
        self.assertIn("no coverage tool found", stderr)

    def test_every_row_is_applied_to_every_entry(self) -> None:
        rules = (EXAMPLE_RULE, ("tools/", "tools/build.cfg", r"(?m)^cov_on\b"))
        files = {
            "services/build.toml": "coverage = true\n",
            "tools/build.cfg": "",
            "services/a.py": "",
            "tools/b.py": "",
        }
        status, stderr = self._run(files, {"services/a.py": 80, "tools/b.py": 80}, rules=rules)
        self.assertEqual(status, 1)
        self.assertIn("tools/b.py", stderr)
        self.assertIn("tools/build.cfg", stderr)
        self.assertNotIn("services/a.py", stderr)

    def test_rows_sharing_a_prefix_each_read_their_own_evidence_file(self) -> None:
        rules = (EXAMPLE_RULE, ("services/", "services/other.cfg", r"(?m)^coverage\s*="))
        files = {"services/build.toml": "coverage = true\n", "services/other.cfg": "", "services/a.py": ""}
        status, stderr = self._run(files, {"services/a.py": 80}, rules=rules)
        self.assertEqual(status, 1)
        self.assertIn("services/other.cfg", stderr)

    def test_a_failing_first_entry_does_not_hide_a_failing_second_entry(self) -> None:
        files = {"services/build.toml": "name = 'svc'\n", "services/a.py": "", "services/b.py": ""}
        _, stderr = self._run(files, {"services/a.py": 80, "services/b.py": 80})
        self.assertIn("services/a.py", stderr)
        self.assertIn("services/b.py", stderr)

    def test_prefix_is_anchored_at_the_start_of_the_repo_relative_path(self) -> None:
        files = {"packages/services/x.py": "", "services-admin/y.py": "", "services/build.toml": "name = 'svc'\n"}
        status, _ = self._run(files, {"packages/services/x.py": 80, "services-admin/y.py": 80})
        self.assertEqual(status, 0)

    def test_evidence_file_is_read_from_the_repo_root_when_module_root_is_a_subdirectory(self) -> None:
        files = {"services/src/a.py": "", "services/build.toml": "coverage = true\n"}
        status, _ = self._run(files, {"a.py": 80}, module_root="services/src")
        self.assertEqual(status, 0)

    def test_repo_root_is_the_parent_of_the_scripts_directory(self) -> None:
        scripts_dir = Path(check_coverage_baseline.__file__).resolve().parent
        self.assertEqual(check_coverage_baseline.REPO_ROOT, scripts_dir.parent)

    def test_repo_root_stays_the_repository_root_when_module_root_moves_to_a_subdirectory(self) -> None:
        """Guard: red if REPO_ROOT is derived from MODULE_ROOT, which stage 0 points at a subdirectory."""
        source = Path(check_coverage_baseline.__file__).read_text(encoding="utf-8")
        moved = re.sub(r"^MODULE_ROOT = .*$", 'MODULE_ROOT = Path(__file__).resolve().parent.parent / "src"', source, flags=re.MULTILINE)
        self.assertNotEqual(moved, source)
        with tempfile.TemporaryDirectory() as tmp_str:
            scripts = Path(tmp_str) / "scripts"
            scripts.mkdir()
            (scripts / "copy_of_check.py").write_text(moved, encoding="utf-8")
            helper = Path(check_coverage_baseline.__file__).with_name("_git_subprocess.py")
            (scripts / "_git_subprocess.py").write_text(helper.read_text(encoding="utf-8"), encoding="utf-8")
            spec = importlib.util.spec_from_file_location("copy_of_check", scripts / "copy_of_check.py")
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.REPO_ROOT, scripts.parent.resolve())

    def test_importing_a_module_with_a_filled_table_reads_no_evidence_file(self) -> None:
        """Guard: red if a row's evidence file is read at import, which `load_coverage_modules` execs."""
        source = Path(check_coverage_baseline.__file__).read_text(encoding="utf-8")
        empty = "COVERAGE_TOOL_RULES: tuple[tuple[str, str, str], ...] = ()"
        self.assertIn(empty, source)
        filled = source.replace(empty, f"COVERAGE_TOOL_RULES: tuple[tuple[str, str, str], ...] = ({EXAMPLE_RULE!r},)")
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            (tmp / "copy_of_check.py").write_text(filled, encoding="utf-8")
            helper = Path(check_coverage_baseline.__file__).with_name("_git_subprocess.py")
            (tmp / "_git_subprocess.py").write_text(helper.read_text(encoding="utf-8"), encoding="utf-8")
            spec = importlib.util.spec_from_file_location("copy_of_check", tmp / "copy_of_check.py")
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            with mock.patch.object(Path, "read_text", side_effect=AssertionError("read at import")):
                spec.loader.exec_module(module)
        self.assertEqual(module.COVERAGE_TOOL_RULES, (EXAMPLE_RULE,))


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=clean_git_env())


class GrowthCheckAgainstARealOriginMain(unittest.TestCase):
    """Every other test here mocks `_origin_main_modules`, so none of them run
    the real `git show origin/main:...` read at all; a bug in that call (e.g.
    reading `HEAD:` instead of `origin/main:`) would pass every test above.
    This one builds a throwaway origin+clone pair with a real, divergent
    `origin/main` and calls `main()` with `_origin_main_modules` unmocked."""

    def test_growth_check_reads_the_real_origin_main_ref_not_head(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            origin = tmp / "origin"
            origin.mkdir()
            _git("init", "-q", "-b", "main", cwd=origin)
            (origin / "scripts").mkdir()
            _write_baseline(origin / "scripts" / "coverage_baseline.json", {"m.py": 90})
            _git("add", "scripts/coverage_baseline.json", cwd=origin)
            _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "init", cwd=origin)

            local = tmp / "local"
            _git("clone", "-q", str(origin), str(local), cwd=tmp)
            # A local-only commit, never pushed: HEAD now disagrees with the
            # origin/main remote-tracking ref captured at clone time (90).
            # If the guard ever reads `HEAD:` instead of `origin/main:`, it
            # would see this 70 instead and the assertions below would miss
            # the real regression (current 80 is not below 70).
            _write_baseline(local / "scripts" / "coverage_baseline.json", {"m.py": 70})
            _git("add", "scripts/coverage_baseline.json", cwd=local)
            _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "diverge", cwd=local)

            (local / "m.py").write_text("x = 1\n", encoding="utf-8")
            current_baseline = local / "current_coverage_baseline.json"
            _write_baseline(current_baseline, {"m.py": 80})

            cwd = Path.cwd()
            os.chdir(local)
            try:
                stderr = io.StringIO()
                with (
                    mock.patch.object(check_coverage_baseline, "BASELINE", current_baseline),
                    mock.patch.object(check_coverage_baseline, "MODULE_ROOT", local),
                    contextlib.redirect_stderr(stderr),
                ):
                    status = check_coverage_baseline.main()
            finally:
                os.chdir(cwd)
        self.assertEqual(status, 1)
        self.assertIn("fell from 90", stderr.getvalue())
        self.assertIn("to 80", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
