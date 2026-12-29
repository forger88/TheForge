"""Guard tests for `.claude/hooks/session-start.sh` in companion role: runs the real hook in a fixture companion."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _git_subprocess import clean_git_env  # noqa: E402
HOOK = HERE.parent / ".claude" / "hooks" / "session-start.sh"
GUARD_FILES = ("check_donated_files.py", "forge_values.py", "_git_subprocess.py")


def _git(cwd: Path, *args: str) -> None:
    env = clean_git_env()
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=noreply@anthropic.com", *args], cwd=cwd, env=env, capture_output=True, check=True)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class SessionStartHookTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        bare = base / "acme" / "primary.git"
        bare.parent.mkdir()
        _git(base, "init", "-q", "--bare", "-b", "main", str(bare))
        self.primary = base / "primary"
        _git(base, "init", "-q", "-b", "main", str(self.primary))
        _git(self.primary, "remote", "add", "origin", str(bare))
        _write(self.primary / "forge-values.yml", "role: 'primary'\n")
        _write(self.primary / ".forge" / "donated-files.txt", ".claude/hooks/session-start.sh\n")
        (self.primary / ".claude" / "hooks").mkdir(parents=True)
        shutil.copy(HOOK, self.primary / ".claude" / "hooks" / "session-start.sh")
        _git(self.primary, "add", "-A")
        _git(self.primary, "commit", "-q", "-m", "primary")
        _git(self.primary, "push", "-q", "origin", "main")
        self.root = base / "companion"
        _git(base, "init", "-q", "-b", "main", str(self.root))
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_repo: 'acme/primary'\nprimary_path: '../primary'\n")
        for name in GUARD_FILES:
            _write(self.root / "scripts" / name, (HERE / name).read_text())
        (self.root / ".claude" / "hooks").mkdir(parents=True)
        shutil.copy(HOOK, self.root / ".claude" / "hooks" / "session-start.sh")
        # An installed pre-commit hook keeps the rest of the hook from installing anything.
        _write(self.root / ".git" / "hooks" / "pre-commit", "#!/bin/sh\n# pre-commit\n")

    def run_hook(self) -> subprocess.CompletedProcess[str]:
        env = clean_git_env()
        env.pop("FORGE_PRIMARY_ROOT", None)
        env["CLAUDE_PROJECT_DIR"] = str(self.root)
        return subprocess.run(["bash", str(self.root / ".claude" / "hooks" / "session-start.sh")], capture_output=True, text=True, env=env, cwd=self.root)

    def test_a_good_companion_prints_the_fallback_and_exits_zero(self) -> None:
        result = self.run_hook()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"{self.root.parent.resolve() / 'primary'}/.forge/entrypoint.md", result.stdout)
        self.assertIn("pre-commit hook: already installed", result.stdout)

    def test_session_start_prints_fallback(self) -> None:
        self.assertIn("read that file and every file it imports before any other work", self.run_hook().stdout)

    def test_a_failed_primary_check_exits_non_zero_with_the_failure_line_first(self) -> None:
        shutil.rmtree(self.primary)
        result = self.run_hook()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stdout.startswith("FORGE PRIMARY CHECK FAILED:"), result.stdout)
        self.assertNotIn("already installed", result.stdout)

    def test_a_single_repo_prints_only_the_install_line(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'single'\n")
        result = self.run_hook()
        self.assertEqual((result.returncode, result.stdout), (0, "pre-commit hook: already installed\n"))

    def test_a_companion_without_the_check_script_fails_closed(self) -> None:
        (self.root / "scripts" / "check_donated_files.py").unlink()
        result = self.run_hook()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stdout.startswith("FORGE PRIMARY CHECK FAILED:"), result.stdout)

    def test_a_single_repo_without_the_check_script_is_unchanged(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'single'\n")
        (self.root / "scripts" / "check_donated_files.py").unlink()
        result = self.run_hook()
        self.assertEqual((result.returncode, result.stdout), (0, "pre-commit hook: already installed\n"))

    def test_a_linked_worktree_sees_the_hook_installed_in_the_common_git_dir(self) -> None:
        """Guard: in a linked worktree `.git` is a file, so only `git rev-parse --git-path` finds the shared hook."""
        _write(self.root / "forge-values.yml", "role: 'single'\n")
        _git(self.root, "add", "forge-values.yml", ".claude")
        _git(self.root, "commit", "-q", "-m", "root")
        linked = self.root.parent / "linked"
        _git(self.root, "worktree", "add", "-q", str(linked), "-b", "linked")
        self.assertTrue((linked / ".git").is_file())
        env = clean_git_env()
        env["CLAUDE_PROJECT_DIR"] = str(linked)
        result = subprocess.run(["bash", str(linked / ".claude" / "hooks" / "session-start.sh")], capture_output=True, text=True, env=env, cwd=linked)
        self.assertEqual((result.returncode, result.stdout), (0, "pre-commit hook: already installed\n"))


if __name__ == "__main__":
    unittest.main()
