"""Guard: the root gate scripts are byte copies of the template's.

Each root script below is the forge-rendered copy this repository's own merge gate runs
(`check-merge-text.sh`, `check_review_gate_local.sh`); the `template/scripts/` file is where it is
edited, so an edit there reaches the root copy in the same change, with an entry in `docs/forge-overrides.md` for the root file (`forge-overrides-log` rejects an unlogged hand edit).

Standalone: python3 scripts/test_root_review_gate_matches_template.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
ROOT_CHECKER = ROOT / "scripts" / "check_review_gate.py"
# The merge gate (`check-merge-text.sh`) runs the first four, imports the next three (one only
# transitively, via `check_sdlc_wording_hold.py`); the next is run by `forge-sync`, `check_workflow_yaml.py` by the `workflow-yaml` hook, `run_guard_tests.py` by every guard-test hook, `check_review_gate_premerge.sh` by `implement-with-merge` step 3, `select_guard_tests.py` by the `guard-script-tests` hook, `draft_pr_body.py` by the builder before a PR opens (its body is then graded by `check_review_gate_premerge.sh --draft`), and `markers.py` by Main Health's marker advances and `implement-with-merge` step 3's `record-fix`, none of them the gate.
MIRRORED_GATE_SCRIPTS = (
    "check_review_gate.py",
    "check_review_gate_lane.py",
    "check_sdlc_wording_hold.py",
    "check_forge_sync_trust_record.py",
    "check_integrator_steps.py",
    "_git_subprocess.py",
    "bootstrap.py",
    "check_sdlc_wording_changes.py",
    "check_forge_sync_trust_diff.py",
    "check_workflow_yaml.py",
    "run_guard_tests.py",
    "check_review_gate_premerge.sh",
    "markers.py",
    "threat_model_match.py",
    "draft_pr_body.py",
    "select_guard_tests.py",
    "check_pr_closing_keywords.py",
)
# Run by the `forge-overrides-log` hook rather than a gate; pinned byte-for-byte here, but not in the list above, whose
# members also feed `GuardHookFiresOnEveryMirroredScript`'s hook-trigger check.
BYTE_MIRRORED_ONLY = ("check_forge_overrides_log.py",)


class RootCheckerMatchesTemplate(unittest.TestCase):
    def test_each_root_gate_script_is_byte_identical_to_the_template_source(self) -> None:
        """Red if either file of a pair is edited without the other, e.g. a template-only edit."""
        for name in MIRRORED_GATE_SCRIPTS:
            with self.subTest(script=name):
                self.assertEqual(
                    (ROOT / "scripts" / name).read_bytes(),
                    (ROOT / "template" / "scripts" / name).read_bytes(),
                    f"scripts/{name} differs from template/scripts/{name}; "
                    "copy the template file to the root in the same change",
                )

    def test_the_root_overrides_log_checker_is_byte_identical_to_the_template_source(self) -> None:
        """Red if the copy this repository's own `forge-overrides-log` hook runs drifts from the template's."""
        for name in BYTE_MIRRORED_ONLY:
            with self.subTest(script=name):
                self.assertEqual(
                    (ROOT / "scripts" / name).read_bytes(),
                    (ROOT / "template" / "scripts" / name).read_bytes(),
                    f"scripts/{name} differs from template/scripts/{name}; copy the template file to the root in the same change",
                )

    def test_the_root_copy_accepts_the_model_tiers_option_the_premerge_wrapper_passes(self) -> None:
        """Red if the root copy predates `--model-tiers`, which the template's
        `check_review_gate_premerge.sh` passes to `main`'s copy of this script."""
        with tempfile.TemporaryDirectory() as tmp:
            body, files, tiers = (Path(tmp) / name for name in ("body", "files", "tiers"))
            body.write_text("Review: n/a\n", encoding="utf-8")
            files.write_text("docs/x.md\n", encoding="utf-8")
            tiers.write_text("", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(ROOT_CHECKER), str(body), str(files), "--model-tiers", str(tiers)],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertNotEqual(result.returncode, 2, result.stderr)  # 2 is argparse-style usage failure


class GuardHookFiresOnEveryMirroredScript(unittest.TestCase):
    """The `guard-script-tests` hook is what runs the parity check at commit time, so a template-only
    edit to any mirrored script must match its `files:` trigger."""

    def _trigger(self) -> re.Pattern[str]:
        config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
        hooks = [h for repo in config["repos"] for h in repo["hooks"] if h["id"] == "guard-script-tests"]
        self.assertEqual(len(hooks), 1)
        return re.compile(hooks[0]["files"])

    def test_a_template_only_edit_to_each_mirrored_script_fires_the_hook(self) -> None:
        trigger = self._trigger()
        for name in MIRRORED_GATE_SCRIPTS:
            with self.subTest(script=name):
                self.assertRegex(f"template/scripts/{name}", trigger)

    def test_the_trigger_is_not_a_catch_all_for_template_scripts(self) -> None:
        self.assertNotRegex("template/scripts/not_a_mirrored_script.py", self._trigger())


if __name__ == "__main__":
    unittest.main()
