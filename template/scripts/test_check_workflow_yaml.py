"""Guard tests for check_workflow_yaml.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "check_workflow_yaml.py"

VALID = "name: Build\non: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - name: 'Build: x'\n        run: echo ok\n"
UNQUOTED_COLON = "name: Build\non: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - name: Build: x\n        run: echo ok\n"


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=root, capture_output=True, text=True, check=False)


class CheckWorkflowYaml(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / ".github" / "workflows").mkdir(parents=True)

    def write(self, name: str, text: str) -> Path:
        path = self.root / ".github" / "workflows" / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_valid_workflows_pass(self) -> None:
        self.write("a.yml", VALID)
        self.write("b.yaml", VALID)
        self.assertEqual(run(self.root).returncode, 0)

    def test_an_unquoted_colon_in_a_step_name_fails_naming_the_file_and_line(self) -> None:
        self.write("a.yml", UNQUOTED_COLON)
        result = run(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("a.yml:7", result.stderr)

    def test_a_bad_file_among_good_ones_fails_and_a_good_one_is_not_named(self) -> None:
        self.write("good.yml", VALID)
        self.write("bad.yaml", UNQUOTED_COLON)
        result = run(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("bad.yaml", result.stderr)
        self.assertNotIn("good.yml", result.stderr)

    def test_named_files_are_checked_instead_of_the_directory(self) -> None:
        self.write("bad.yml", UNQUOTED_COLON)
        good = self.write("good.yml", VALID)
        self.assertEqual(run(self.root, str(good)).returncode, 0)

    def test_every_bad_file_is_reported_not_only_the_first(self) -> None:
        self.write("one.yml", UNQUOTED_COLON)
        self.write("two.yml", UNQUOTED_COLON)
        result = run(self.root)
        self.assertIn("one.yml", result.stderr)
        self.assertIn("two.yml", result.stderr)

    def test_an_unreadable_named_file_fails_closed(self) -> None:
        self.assertEqual(run(self.root, str(self.root / "missing.yml")).returncode, 2)

    def test_a_missing_yaml_library_fails_closed_with_exit_2(self) -> None:
        code = f"import runpy, sys; sys.modules['yaml'] = None; sys.argv = ['x']; runpy.run_path({str(SCRIPT)!r}, run_name='__main__')"
        self.write("a.yml", UNQUOTED_COLON)
        result = subprocess.run([sys.executable, "-c", code], cwd=self.root, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("PyYAML is not installed", result.stderr)

    def test_no_workflow_directory_is_nothing_to_check(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(run(Path(empty)).returncode, 0)

    def test_a_multi_document_file_is_parsed_in_full(self) -> None:
        self.write("a.yml", VALID + "---\n" + UNQUOTED_COLON)
        self.assertEqual(run(self.root).returncode, 1)


if __name__ == "__main__":
    unittest.main()
