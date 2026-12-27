"""Guard tests for scripts/check_template_pins.py.

Standalone: python3 scripts/test_check_template_pins.py

Each test here proves the checker actually fails when a pin in
template/.devcontainer/devcontainer.json.jinja or
template/.github/workflows/*.yml(.jinja) is dropped or weakened to a
floating tag, not only that it passes on the clean tree today.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_template_pins  # noqa: E402

import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "check_template_pins.py"


class RealTreeIsClean(unittest.TestCase):
    """The checker must pass against this repository's own template/ as it stands."""

    def test_real_template_passes(self):
        result = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class DevcontainerDigestPin(unittest.TestCase):
    """The guard test: a devcontainer image losing its @sha256: pin must go red here."""

    def test_digest_pinned_image_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "devcontainer.json.jinja"
            path.write_text('{\n  "image": "mcr.microsoft.com/devcontainers/base:ubuntu-24.04@sha256:' + "a" * 64 + '"\n}\n')
            with mock.patch.object(check_template_pins, "DEVCONTAINER", path):
                self.assertEqual(check_template_pins.check_devcontainer(), [])

    def test_floating_tag_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "devcontainer.json.jinja"
            path.write_text('{\n  "image": "mcr.microsoft.com/devcontainers/base:ubuntu-24.04"\n}\n')
            with mock.patch.object(check_template_pins, "DEVCONTAINER", path):
                self.assertNotEqual(check_template_pins.check_devcontainer(), [])

    def test_short_or_malformed_digest_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "devcontainer.json.jinja"
            path.write_text('{\n  "image": "mcr.microsoft.com/devcontainers/base:ubuntu-24.04@sha256:deadbeef"\n}\n')
            with mock.patch.object(check_template_pins, "DEVCONTAINER", path):
                self.assertNotEqual(check_template_pins.check_devcontainer(), [])

    def test_missing_file_fails(self):
        with mock.patch.object(check_template_pins, "DEVCONTAINER", Path("/nonexistent/devcontainer.json.jinja")):
            self.assertNotEqual(check_template_pins.check_devcontainer(), [])


class WorkflowActionPin(unittest.TestCase):
    """The guard test: a workflow action losing its full-SHA pin must go red here."""

    def test_full_sha_pinned_action_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflows = Path(tmp)
            (workflows / "ci.yml").write_text("steps:\n  - uses: actions/checkout@" + "1" * 40 + " # v4.2.2\n")
            with mock.patch.object(check_template_pins, "WORKFLOWS_DIR", workflows):
                self.assertEqual(check_template_pins.check_workflows(), [])

    def test_floating_tag_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflows = Path(tmp)
            (workflows / "ci.yml").write_text("steps:\n  - uses: actions/checkout@v4\n")
            with mock.patch.object(check_template_pins, "WORKFLOWS_DIR", workflows):
                self.assertNotEqual(check_template_pins.check_workflows(), [])

    def test_short_sha_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflows = Path(tmp)
            (workflows / "ci.yml").write_text("steps:\n  - uses: actions/checkout@11bd719\n")
            with mock.patch.object(check_template_pins, "WORKFLOWS_DIR", workflows):
                self.assertNotEqual(check_template_pins.check_workflows(), [])

    def test_no_ref_at_all_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflows = Path(tmp)
            (workflows / "ci.yml").write_text("steps:\n  - uses: actions/checkout\n")
            with mock.patch.object(check_template_pins, "WORKFLOWS_DIR", workflows):
                self.assertNotEqual(check_template_pins.check_workflows(), [])

    def test_jinja_workflow_files_are_scanned_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflows = Path(tmp)
            (workflows / "tests.yml.jinja").write_text("steps:\n  - uses: actions/checkout@v4\n")
            with mock.patch.object(check_template_pins, "WORKFLOWS_DIR", workflows):
                self.assertNotEqual(check_template_pins.check_workflows(), [])

    def test_missing_directory_fails(self):
        with mock.patch.object(check_template_pins, "WORKFLOWS_DIR", Path("/nonexistent/workflows")):
            self.assertNotEqual(check_template_pins.check_workflows(), [])


class DevRequirementsPin(unittest.TestCase):
    """The guard test: a floating or missing copier pin, or an unlocked file, must go red here."""

    def _check(self, in_text, txt_text):
        with tempfile.TemporaryDirectory() as tmp:
            in_path, txt_path = Path(tmp) / "requirements-dev.in", Path(tmp) / "requirements-dev.txt"
            in_path.write_text(in_text)
            txt_path.write_text(txt_text)
            with (
                mock.patch.object(check_template_pins, "DEV_REQUIREMENTS_IN", in_path),
                mock.patch.object(check_template_pins, "DEV_REQUIREMENTS", txt_path),
            ):
                return check_template_pins.check_dev_requirements()

    GOOD_IN = "# note\ncopier==9.19.2\n"
    GOOD_TXT = "# compiled\ncopier==9.19.2\n    # via -r requirements-dev.in\njinja2==3.1.6\npywin32==1; sys_platform == 'win32'\n"

    def test_exact_pins_pass(self):
        self.assertEqual(self._check(self.GOOD_IN, self.GOOD_TXT), [])

    def test_inline_comments_are_ignored(self):
        self.assertEqual(self._check("copier==9.19.2  # note\n", "copier==9.19.2  # note\njinja2==3.1.6\n"), [])

    def test_direct_pin_missing_from_lock_fails(self):
        self.assertNotEqual(self._check(self.GOOD_IN, "copier==9.19.1\njinja2==3.1.6\n"), [])

    def test_floating_copier_in_input_fails(self):
        self.assertNotEqual(self._check("copier>=9.6\n", self.GOOD_TXT), [])

    def test_range_in_compiled_file_fails(self):
        self.assertNotEqual(self._check(self.GOOD_IN, "copier==9.19.2\njinja2>=3\n"), [])

    def test_missing_copier_fails(self):
        self.assertNotEqual(self._check(self.GOOD_IN, "jinja2==3.1.6\npyyaml==6.0.5\n"), [])

    def test_missing_copier_fails_even_when_in_and_lock_agree(self):
        failures = self._check("jinja2==3.1.6\n", "jinja2==3.1.6\npyyaml==6.0.5\n")
        self.assertEqual(len(failures), 1)
        self.assertIn("copier", failures[0])

    def test_one_locked_transitive_is_enough(self):
        self.assertEqual(self._check(self.GOOD_IN, "copier==9.19.2\njinja2==3.1.6\n"), [])

    def test_unlocked_transitives_fail(self):
        self.assertNotEqual(self._check(self.GOOD_IN, "copier==9.19.2\n"), [])

    def test_is_exact_pin_shapes(self):
        for good in ("copier==9.19.2", "colorama==0.4.6 ; sys_platform == 'win32'", "httpx[http2]==0.28.1"):
            self.assertTrue(check_template_pins.is_exact_pin(good), good)
        for bad in ("copier", "==1.0", "copier==", "copier>=9", "copier==9.*", "copier==9,<10", "copier===9", "copier~=9.1", "copier==9 1"):
            self.assertFalse(check_template_pins.is_exact_pin(bad), bad)

    def test_main_runs_the_dev_requirements_check(self):
        with mock.patch.object(check_template_pins, "check_dev_requirements", return_value=["fake"]):
            self.assertEqual(check_template_pins.main(), 1)

    def test_each_missing_file_is_reported_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            good_in, good_txt = Path(tmp) / "a.in", Path(tmp) / "a.txt"
            good_in.write_text(self.GOOD_IN)
            good_txt.write_text(self.GOOD_TXT)
            for missing in ("DEV_REQUIREMENTS_IN", "DEV_REQUIREMENTS"):
                paths = {"DEV_REQUIREMENTS_IN": good_in, "DEV_REQUIREMENTS": good_txt, missing: Path(tmp) / "gone"}
                with (
                    mock.patch.object(check_template_pins, "DEV_REQUIREMENTS_IN", paths["DEV_REQUIREMENTS_IN"]),
                    mock.patch.object(check_template_pins, "DEV_REQUIREMENTS", paths["DEV_REQUIREMENTS"]),
                ):
                    failures = check_template_pins.check_dev_requirements()
                self.assertTrue(any("gone: file not found" in failure for failure in failures), (missing, failures))

    def test_missing_files_fail(self):
        with (
            mock.patch.object(check_template_pins, "DEV_REQUIREMENTS_IN", Path("/nonexistent/a.in")),
            mock.patch.object(check_template_pins, "DEV_REQUIREMENTS", Path("/nonexistent/a.txt")),
        ):
            self.assertNotEqual(check_template_pins.check_dev_requirements(), [])


class MainReturnsExitCode(unittest.TestCase):
    def test_main_returns_zero_on_clean_tree(self):
        self.assertEqual(check_template_pins.main(), 0)

    def test_main_returns_one_on_failure(self):
        with mock.patch.object(check_template_pins, "check_devcontainer", return_value=["fake failure"]):
            self.assertEqual(check_template_pins.main(), 1)


if __name__ == "__main__":
    unittest.main()
