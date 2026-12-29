"""Guard tests for the forge-sync PR checks inside check_review_gate_premerge.sh.

The wrapper fetches `origin/main`'s own `check_forge_sync_pr.py` driver and its three checkers when the PR changes
`.copier-answers.yml`, and runs the driver there. Stub drivers on main stand in for the real one, so these tests
cover the wrapper's wiring only (the driver has its own tests).

Standalone, standard-library-only:

    python3 scripts/test_check_review_gate_premerge_sync.py
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_check_review_gate_premerge import (  # noqa: E402
    PASSING_BODY,
    _git,
    _make_fake_gh,
    _repo_with_origin,
    _run,
)

STUB_DRIVER_OK = 'import sys\nprint("stub driver ran: " + " ".join(sys.argv[1:]), file=sys.stderr)\n'
STUB_DRIVER_FAIL = 'import sys\nprint("stub driver ran and refused", file=sys.stderr)\nsys.exit(1)\n'
STUB_DRIVER_SHOWS = (
    "import sys\n"
    "from pathlib import Path\n"
    "args = sys.argv[1:]\n"
    "for name in ('check_forge_sync_trust_record.py', 'check_sdlc_wording_hold.py', 'check_integrator_steps.py'):\n"
    "    if not (Path(__file__).parent / name).is_file():\n"
    "        print('MISSING beside the driver: ' + name, file=sys.stderr)\n"
    "        sys.exit(1)\n"
    "print('--body => ' + open(args[args.index('--body') + 1]).read().strip(), file=sys.stderr)\n"
    "for flag in ('--old-answers', '--new-answers', '--old-sdlc', '--new-sdlc'):\n"
    "    print(flag + ' => ' + open(args[args.index(flag) + 1]).read().strip(), file=sys.stderr)\n"
)
STUB_CHECKER = "import sys\nsys.exit(0)\n"
# The real hold checker imports this sibling and the driver imports the three checkers' shared modules.
IMPORTING_HOLD = "import check_sdlc_wording_changes, bootstrap, _git_subprocess, forge_values\nimport sys\nsys.exit(0)\n"
SIBLINGS = ("check_sdlc_wording_changes.py",)
CHECKERS = ("check_forge_sync_trust_record.py", "check_sdlc_wording_hold.py", "check_integrator_steps.py")


def _main_files(driver: str | None) -> dict[str, str]:
    files = {f"scripts/{name}": STUB_CHECKER for name in CHECKERS}
    files.update({f"scripts/{name}": "X = 1\n" for name in SIBLINGS})
    files[".copier-answers.yml"] = "_commit: v1\nside: main\n"
    files["docs/software-development-lifecycle.md"] = "main lifecycle\n"
    if driver is not None:
        files["scripts/check_forge_sync_pr.py"] = driver
    return files


class SyncChecksReachTheMergeGrade(unittest.TestCase):
    def _run(self, driver: str | None, files: list[str], *, branch_driver: str | None = None):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, main_files=_main_files(driver))
            if branch_driver is not None:
                (repo / "scripts").mkdir(exist_ok=True)
                (repo / "scripts" / "check_forge_sync_pr.py").write_text(branch_driver, encoding="utf-8")
                _git(repo, "add", "-A")
                _git(repo, "commit", "-q", "-m", "branch driver")
            return _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=files)

    def test_a_failing_driver_on_main_refuses_the_merge(self) -> None:
        """Guard: red if the wrapper stops running the driver or ignores its status."""
        result = self._run(STUB_DRIVER_FAIL, [".copier-answers.yml"])
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("stub driver ran and refused", result.stderr)
        self.assertIn("forge-sync PR checks failed", result.stderr)
        self.assertNotIn("review gate clears", result.stdout)

    def test_a_passing_driver_lets_the_merge_clear(self) -> None:
        result = self._run(STUB_DRIVER_OK, [".copier-answers.yml"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stub driver ran", result.stderr)
        self.assertIn("--old-answers", result.stderr)

    def test_a_pr_that_leaves_the_answers_file_alone_runs_no_driver(self) -> None:
        result = self._run(STUB_DRIVER_FAIL, ["docs/guide.md"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("stub driver ran", result.stderr)
        self.assertIn("forge-sync PR checks do not apply", result.stdout)

    def test_a_main_without_the_driver_skips_the_checks(self) -> None:
        result = self._run(None, [".copier-answers.yml"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("forge-sync PR checks do not apply here", result.stdout)

    def test_a_passing_driver_on_the_branch_does_not_excuse_a_failing_one_on_main(self) -> None:
        """Guard: red if the driver is read from the PR head instead of origin/main."""
        result = self._run(STUB_DRIVER_FAIL, [".copier-answers.yml"], branch_driver=STUB_DRIVER_OK)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("stub driver ran and refused", result.stderr)

    def _branch(self, driver: str, *, answers: str | None, checker: str | None = None):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            files = _main_files(driver)
            if checker is not None:
                files["scripts/check_sdlc_wording_hold.py"] = checker
            repo = _repo_with_origin(tmp, main_files=files)
            (repo / "docs").mkdir(exist_ok=True)
            (repo / "docs" / "software-development-lifecycle.md").write_text("head lifecycle\n", encoding="utf-8")
            if answers is None:
                (repo / ".copier-answers.yml").unlink(missing_ok=True)
            else:
                (repo / ".copier-answers.yml").write_text(answers, encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "branch")
            return _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=[".copier-answers.yml"])

    def test_old_side_is_main_and_new_side_is_the_pr_head(self) -> None:
        """Guard: red if the wrapper reads either side of the answers or lifecycle doc from the wrong revision."""
        result = self._branch(STUB_DRIVER_SHOWS, answers="_commit: v1\nside: head\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("MISSING beside the driver", result.stderr)
        self.assertIn("--body => ", result.stderr)
        self.assertIn(PASSING_BODY.strip().splitlines()[0], result.stderr)
        self.assertIn("--old-answers => _commit: v1\nside: main", result.stderr)
        self.assertIn("--new-answers => _commit: v1\nside: head", result.stderr)
        self.assertIn("--old-sdlc => main lifecycle", result.stderr)
        self.assertIn("--new-sdlc => head lifecycle", result.stderr)

    def test_a_head_without_the_answers_file_is_refused(self) -> None:
        """Guard: red if a deleted answers file reads as "not a sync" and skips every check."""
        result = self._branch(STUB_DRIVER_OK, answers=None)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("is missing at head SHA", result.stderr)
        self.assertIn("forge-sync PR checks failed", result.stderr)

    def test_every_sibling_a_checker_imports_is_fetched_from_main(self) -> None:
        """Guard: red if the wrapper fetches too few modules for the real checkers to import."""
        driver = "import sys\nimport subprocess\nsys.exit(subprocess.call([sys.executable, 'check_sdlc_wording_hold.py'], cwd=sys.path[0]))\n"
        result = self._branch(driver, answers="_commit: v1\nside: head\n", checker=IMPORTING_HOLD)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_main_without_the_lifecycle_doc_still_runs_the_driver(self) -> None:
        """Guard: red if an absent lifecycle doc on main kills the wrapper before the driver runs."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            files = _main_files(STUB_DRIVER_OK)
            del files["docs/software-development-lifecycle.md"]
            repo = _repo_with_origin(tmp, main_files=files)
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=[".copier-answers.yml"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stub driver ran", result.stderr)

    def test_a_main_missing_a_checker_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            files = _main_files(STUB_DRIVER_OK)
            del files["scripts/check_integrator_steps.py"]
            repo = _repo_with_origin(tmp, main_files=files)
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=[".copier-answers.yml"])
        self.assertNotEqual(result.returncode, 0, result.stdout)


if __name__ == "__main__":
    unittest.main()
