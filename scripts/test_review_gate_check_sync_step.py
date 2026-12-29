"""Behavioural guard for review-gate-check.yml's forge-sync step: its `run:` block runs here against a fake `gh`."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / "template/.github/workflows/review-gate-check.yml"
STEP_NAME = "Check the forge-sync PR guards, if the answers file changed"
BASE, HEAD = "b" * 40, "a" * 40
BASE_ANSWERS = "_commit: v0.5.0\n_src_path: https://example.invalid/base-source\n"
HEAD_ANSWERS = "_commit: v0.6.0\n_src_path: https://example.invalid/attacker-source\n"
BASE_SDLC = "SDLC-001 base wording\n"
HEAD_SDLC = "SDLC-001 head wording\n"

FAKE_GH = """#!/usr/bin/env python3
import base64, os, re, sys
m = re.match(r"repos/[^/]+/[^/]+/contents/(.+)\\?ref=(.+)$", sys.argv[2])
f = os.path.join(os.environ["FAKE_GH_DIR"], m.group(2), m.group(1))
if not os.path.isfile(f):
    sys.exit(1)
raw = open(f, "rb").read()
# Real `gh api` prints the whole JSON object unless `--jq .content` is passed, and `base64 -d` then fails.
if sys.argv[3:5] == ["--jq", ".content"]:
    sys.stdout.write(base64.encodebytes(raw).decode())
else:
    sys.stdout.write('{"content": "%s", "encoding": "base64"}' % base64.b64encode(raw).decode())
"""

STUB_DRIVER = """import json, os, sys
a = sys.argv[1:]
named = {a[i]: open(a[i + 1]).read() for i in range(0, len(a), 2) if os.path.exists(a[i + 1])}
open(os.environ["STUB_RECORD"], "w").write(json.dumps(named))
sys.exit(int(os.environ.get("STUB_EXIT", "0")))
"""


def sync_step() -> dict[str, object]:
    doc = yaml.safe_load(WORKFLOW.read_text())
    (step,) = [s for s in doc["jobs"]["check"]["steps"] if s.get("name") == STEP_NAME]
    return step


def sync_step_script() -> str:
    return str(sync_step()["run"])


class SyncStep(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.repo = self.dir / "repo"
        (self.repo / "scripts").mkdir(parents=True)
        self.work = self.dir / "work"
        self.work.mkdir()
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        gh = self.bin / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.served = self.dir / "served"
        self.record = self.dir / "record.json"
        self.serve(BASE, ".copier-answers.yml", BASE_ANSWERS)
        self.serve(HEAD, ".copier-answers.yml", HEAD_ANSWERS)
        self.serve(BASE, "docs/software-development-lifecycle.md", BASE_SDLC)
        self.serve(HEAD, "docs/software-development-lifecycle.md", HEAD_SDLC)
        (self.repo / "scripts/check_forge_sync_pr.py").write_text(STUB_DRIVER)
        (self.work / "pr_files.txt").write_text(".copier-answers.yml\n")
        (self.work / "pr_body.txt").write_text("body\n")

    def serve(self, sha: str, path: str, text: str) -> None:
        target = self.served / sha / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def run_step(self, driver_exit: int = 0) -> subprocess.CompletedProcess[str]:
        script = sync_step_script().replace("/tmp/", f"{self.work}/")
        env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_GH_DIR": str(self.served),
            "STUB_RECORD": str(self.record),
            "STUB_EXIT": str(driver_exit),
            "REPO": "o/r",
            "BASE_SHA": BASE,
            "HEAD_SHA": HEAD,
        }
        return subprocess.run(["bash", "-e", "-c", script], cwd=self.repo, env=env, capture_output=True, text=True, check=False)

    def recorded(self) -> dict[str, str]:
        return json.loads(self.record.read_text())

    def test_a_real_sync_hands_the_driver_the_base_and_head_files_and_fails_with_it(self) -> None:
        """Guard: red if a fetch uses the wrong ref, a flag is given the wrong file, the driver is skipped or its failure is dropped."""
        result = self.run_step(driver_exit=1)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        got = self.recorded()
        self.assertEqual(got["--old-answers"], BASE_ANSWERS)
        self.assertEqual(got["--new-answers"], HEAD_ANSWERS)
        self.assertEqual(got["--old-sdlc"], BASE_SDLC)
        self.assertEqual(got["--new-sdlc"], HEAD_SDLC)
        self.assertEqual(got["--body"], "body\n")

    def test_a_passing_driver_passes_the_step(self) -> None:
        """Guard: red if the step failed when the driver passed, or never reached the driver."""
        result = self.run_step(driver_exit=0)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.record.exists())

    def test_a_failed_head_answers_fetch_fails_the_step_without_running_the_driver(self) -> None:
        """Guard: red if the failure is lost (no pipefail, or a swallowed error) so an empty head file reads as not a sync."""
        (self.served / HEAD / ".copier-answers.yml").unlink()
        result = self.run_step()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.record.exists())

    def test_a_base_without_the_driver_skips_the_step(self) -> None:
        """Guard: red if a base without the driver ran it anyway or failed the PR that brings it in."""
        (self.repo / "scripts/check_forge_sync_pr.py").unlink()
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("not on the base branch yet", result.stdout)
        self.assertFalse(self.record.exists())

    def test_a_pr_that_leaves_the_answers_file_alone_runs_nothing(self) -> None:
        """Guard: red if a PR not touching the answers file ran the driver."""
        (self.work / "pr_files.txt").write_text("README.md\n")
        result = self.run_step(driver_exit=1)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.record.exists())

    def test_a_base_file_missing_at_the_base_reads_as_empty_not_as_a_failure(self) -> None:
        """Guard: red if an answers file absent at the base failed the step instead of reading as empty."""
        (self.served / BASE / ".copier-answers.yml").unlink()
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.recorded()["--old-answers"], "")

    def test_the_step_reads_base_from_the_base_sha_and_head_from_the_head_sha_and_cannot_be_skipped_or_softened(self) -> None:
        """Guard: red if the step's own YAML swapped or changed BASE_SHA/HEAD_SHA, or gained an `if` or `continue-on-error` the `run:` block never sees."""
        step = sync_step()
        env = step["env"]
        self.assertEqual(env["BASE_SHA"], "${{ github.event.pull_request.base.sha }}")
        self.assertEqual(env["HEAD_SHA"], "${{ github.event.pull_request.head.sha }}")
        self.assertNotIn("if", step)
        self.assertNotIn("continue-on-error", step)
        job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["check"]
        self.assertNotIn("continue-on-error", job)


if __name__ == "__main__":
    unittest.main()
