"""Guard tests for check_integrator_history.py, run standalone:
python3 scripts/test_check_integrator_history.py
"""

from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_integrator_history as guard  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent
GOOD = '{"items": []}'
WITH_STEP = '{"items": [{"id": "1", "summary": "Do a thing."}]}'
BAD = '{"items": [{"id": "1"}]}'


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=clean_git_env()
    )
    return result.stdout.strip()


class HistoryFixture(unittest.TestCase):
    """A repo carrying the real steps script, so each test rejects through the real parser."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        (self.repo / "scripts").mkdir(parents=True)
        for name in ("check_integrator_steps.py", "_git_subprocess.py"):
            shutil.copy(SCRIPTS / name, self.repo / "scripts" / name)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "test@example.com")
        _git(self.repo, "config", "user.name", "Test")

    def release(self, version: str, sidecar: str | None, tag: bool = True) -> str:
        """Commit a sidecar for `version` and, by default, tag the commit `v<version>`."""
        if sidecar is not None:
            path = self.repo / "docs/release-notes" / f"{version}.integrator-steps.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(sidecar)
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "--allow-empty", "-m", f"release {version}")
        if tag:
            _git(self.repo, "tag", f"v{version}")
        return _git(self.repo, "rev-parse", "HEAD")

    def run_check(self, version: str, commit: str = "HEAD") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        argv = ["--version", version, "--commit", commit, "--repo", str(self.repo)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = guard.main(argv)
        return code, out.getvalue(), err.getvalue()


class TestHistory(HistoryFixture):
    def test_clean_history_passes(self) -> None:
        self.release("1.0.0", GOOD)
        self.release("1.1.0", GOOD)
        code, out, _ = self.run_check("1.2.0")
        self.assertEqual(code, 0, out)
        self.assertIn("INTEGRATOR HISTORY CHECK: OK", out)

    def test_pair_count_covers_root_and_tags_and_no_empty_pair(self) -> None:
        self.release("0.9.0", None, tag=False)
        self.release("1.0.0", GOOD)
        self.release("1.1.0", None, tag=False)
        # pairs: root..v1.0.0, root..v1.1.0, v1.0.0..v1.1.0; none from a commit to itself
        self.assertIn("(3 pairs)", self.run_check("1.1.0")[1])

    def test_only_older_commits_are_paired_with_newer_ones(self) -> None:
        self.release("0.9.0", None, tag=False)
        self.release("1.0.0", GOOD)
        self.release("1.1.0", GOOD)
        self.release("1.2.0", None, tag=False)
        # root x 3 newer tags, v1.0.0 x 2, v1.1.0 x 1; never a newer old with an older new
        self.assertIn("(6 pairs)", self.run_check("1.2.0")[1])

    def test_inner_script_crash_fails(self) -> None:
        self.release("1.0.0", GOOD)
        (self.repo / "scripts/check_integrator_steps.py").write_text("raise SystemExit(1)\n")
        _git(self.repo, "commit", "-q", "-am", "crashing script")
        code, out, _ = self.run_check("1.1.0")
        self.assertEqual(code, 1, out)
        self.assertIn("exit 1: (no stderr)", out)

    def test_range_with_steps_passes(self) -> None:
        # The steps script exits 1 when a range has steps to walk; that is normal, not a failure.
        self.release("1.0.0", WITH_STEP)
        self.release("1.0.1", None, tag=False)
        code, out, _ = self.run_check("1.1.0")
        self.assertEqual(code, 0, out)

    def test_tagged_sidecar_the_script_rejects_stops(self) -> None:
        self.release("1.0.0", GOOD)
        self.release("1.1.0", BAD)
        self.release("1.2.0", GOOD)
        code, out, _ = self.run_check("1.3.0")
        self.assertEqual(code, 1, out)
        self.assertIn("v1.0.0..v1.1.0: exit 2", out)
        self.assertIn("malformed", out)
        self.assertIn("STOP", out)

    def test_release_own_sidecar_is_checked_through_the_temporary_tag(self) -> None:
        self.release("1.0.0", GOOD)
        self.release("1.1.0", BAD, tag=False)
        code, out, _ = self.run_check("1.1.0")
        self.assertEqual(code, 1, out)
        self.assertIn("..v1.1.0: exit 2", out)

    def test_first_tag_is_checked_from_the_root_commit(self) -> None:
        root = self.release("0.9.0", None, tag=False)
        self.release("1.0.0", BAD)
        self.release("1.1.0", GOOD)
        code, out, _ = self.run_check("1.2.0")
        self.assertEqual(code, 1, out)
        self.assertIn(f"{root}..v1.0.0: exit 2", out)

    def test_released_script_is_run_not_the_working_tree_copy(self) -> None:
        self.release("1.0.0", BAD)
        self.release("1.0.1", None, tag=False)
        # An uncommitted relaxation of the working tree's script must not hide what the commit's rejects.
        (self.repo / "scripts/check_integrator_steps.py").write_text("import sys\nsys.exit(0)\n")
        code, out, _ = self.run_check("1.1.0")
        self.assertEqual(code, 1, out)

    def test_a_timed_out_pair_fails(self) -> None:
        self.release("1.0.0", GOOD)
        self.release("1.0.1", None, tag=False)
        original = guard.STEPS_TIMEOUT
        guard.STEPS_TIMEOUT = 0.0001
        self.addCleanup(setattr, guard, "STEPS_TIMEOUT", original)
        code, out, _ = self.run_check("1.1.0")
        self.assertEqual(code, 1, out)
        self.assertIn("timed out", out)

    def test_working_tree_is_left_alone(self) -> None:
        self.release("1.0.0", GOOD)
        self.run_check("1.1.0")
        self.assertNotIn("v1.1.0", _git(self.repo, "tag", "-l"))


class TestPreconditions(HistoryFixture):
    def test_existing_release_tag_is_refused(self) -> None:
        self.release("1.0.0", GOOD)
        code, _, err = self.run_check("1.0.0")
        self.assertEqual(code, 2)
        self.assertIn("it is being released", err)

    def test_shallow_clone_is_refused(self) -> None:
        self.release("1.0.0", GOOD)
        self.release("1.1.0", GOOD)
        shallow = Path(self.tmp.name) / "shallow"
        subprocess.run(
            ["git", "clone", "-q", "--depth", "1", f"file://{self.repo}", str(shallow)],
            check=True,
            capture_output=True,
            env=clean_git_env(),
        )
        _git(shallow, "fetch", "-q", "--depth", "1", "origin", "tag", "v1.0.0")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = guard.main(["--version", "1.2.0", "--commit", "HEAD", "--repo", str(shallow)])
        self.assertEqual(code, 2, err.getvalue())
        self.assertIn("shallow", err.getvalue())

    def test_unresolvable_commit_is_refused(self) -> None:
        self.release("1.0.0", GOOD)
        code, _, err = self.run_check("1.1.0", commit="nonexistent")
        self.assertEqual(code, 2, err)

    def test_no_release_tags_is_refused(self) -> None:
        self.release("1.0.0", GOOD, tag=False)
        code, _, err = self.run_check("1.0.0")
        self.assertEqual(code, 2)
        self.assertIn("no vMAJOR", err)

    def test_non_release_tags_do_not_count(self) -> None:
        self.release("1.0.0", GOOD, tag=False)
        _git(self.repo, "tag", "nightly")
        code, _, err = self.run_check("1.0.0")
        self.assertEqual(code, 2)
        self.assertIn("no vMAJOR", err)

    def test_tags_that_are_not_strict_releases_are_ignored(self) -> None:
        self.release("1.0.0", GOOD)
        for tag in ("v1.2.3-rc1", "vnext", "v1.2", "v1.2.3.4"):
            _git(self.repo, "tag", tag)
        self.assertEqual(guard.release_tags(self.repo), ["v1.0.0"])
        code, out, err = self.run_check("1.1.0")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Release tags checked: v1.0.0, plus v1.1.0", out)

    def test_failed_clone_exits_2_not_a_traceback(self) -> None:
        self.release("1.0.0", GOOD)
        real = guard.run_git

        def failing_clone(cmd: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
            if "clone" in cmd:
                return subprocess.CompletedProcess(cmd, 128, "", "fatal: cannot clone")
            return real(cmd, timeout)

        guard.run_git = failing_clone
        self.addCleanup(setattr, guard, "run_git", real)
        code, _, err = self.run_check("1.1.0")
        self.assertEqual(code, 2, err)
        self.assertIn("could not clone", err)

    def test_commit_without_the_steps_script_is_refused(self) -> None:
        self.release("1.0.0", GOOD)
        _git(self.repo, "rm", "-q", "-r", "scripts")
        _git(self.repo, "commit", "-q", "-m", "drop scripts")
        code, _, err = self.run_check("1.1.0")
        self.assertEqual(code, 2)
        self.assertIn("check_integrator_steps.py", err)

    def test_flag_shaped_commit_and_bad_version_are_refused(self) -> None:
        self.release("1.0.0", GOOD)
        self.assertEqual(self.run_check("1.1.0", commit="--upload-pack=x")[0], 2)
        self.assertEqual(self.run_check("1.1")[0], 2)

    def test_flag_shaped_commit_is_refused_before_any_git_call(self) -> None:
        # argparse rejects a separate `-x` value itself; `--commit=-x` reaches the guard.
        def must_not_run(*_args: object) -> None:
            raise AssertionError("check() reached with a flag-shaped --commit")

        original = guard.check
        guard.check = must_not_run  # type: ignore[assignment]
        self.addCleanup(setattr, guard, "check", original)
        with contextlib.redirect_stderr(io.StringIO()):
            code = guard.main(["--version", "1.1.0", "--commit=-x", "--repo", str(self.repo)])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
