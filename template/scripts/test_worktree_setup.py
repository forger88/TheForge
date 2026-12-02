"""Guard tests for worktree_setup.py, run standalone:
python3 scripts/test_worktree_setup.py
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import worktree_setup as ws  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

HERE = Path(__file__).resolve().parent


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=clean_git_env()
    )


def _rev(cwd: Path, ref: str = "HEAD") -> str:
    return _git("rev-parse", ref, cwd=cwd).stdout.strip()


@contextlib.contextmanager
def _chdir(path: Path):
    old = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


_PRE_COMMIT_PATCH = mock.patch.object(ws, "PRE_COMMIT", "/nonexistent/pre-commit-for-tests")


def setUpModule() -> None:
    """No test may depend on the machine's own `pre-commit`: the render
    check runs these where one is installed."""
    _PRE_COMMIT_PATCH.start()


def tearDownModule() -> None:
    _PRE_COMMIT_PATCH.stop()


def _run_main_both(argv: list[str]) -> tuple[int, str, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = ws.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


def _run_main(argv: list[str]) -> tuple[int, str]:
    """Runs `ws.main`, returning (exit code, captured stderr) so a test
    can assert on *why* a call was refused, not just that it was."""
    code, _, stderr = _run_main_both(argv)
    return code, stderr


def _make_primary(tmp: Path) -> Path:
    """A bare 'origin' plus a clone with one commit on main, the clone
    configured as a usable git identity -- the shape worktree_setup.py
    assumes it runs inside."""
    origin = tmp / "origin.git"
    origin.mkdir()
    _git("init", "--bare", "-q", "-b", "main", cwd=origin)

    primary = tmp / "primary"
    _git("clone", "-q", str(origin), str(primary), cwd=tmp)
    _git("config", "user.email", "test@example.com", cwd=primary)
    _git("config", "user.name", "Test", cwd=primary)
    (primary / "README.md").write_text("seed\n", encoding="utf-8")
    _git("add", "README.md", cwd=primary)
    _git("commit", "-q", "-m", "seed", cwd=primary)
    _git("push", "-q", "origin", "main", cwd=primary)
    return primary


def _primary_with_gitignore(tmp: Path, patterns: str) -> Path:
    """A primary checkout with a committed `.gitignore`, so a worktree's
    symlink target is actually ignored (not merely untracked) -- and so
    `RemovalKeepsTheSymlinkTarget` can `git worktree remove` without
    `--force`."""
    primary = _make_primary(tmp)
    (primary / ".gitignore").write_text(patterns, encoding="utf-8")
    _git("add", ".gitignore", cwd=primary)
    _git("commit", "-q", "-m", "gitignore", cwd=primary)
    _git("push", "-q", "origin", "main", cwd=primary)
    (primary / "scripts").mkdir()
    return primary


class FreshRun(unittest.TestCase):
    def test_creates_the_worktree_on_origin_mains_sha(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            expected_sha = _rev(primary)
            with _chdir(primary):
                code = ws.main(["feature-a"])
            self.assertEqual(code, ws.HOOK_UNAVAILABLE)  # no hook, and pre-commit unavailable, in this fixture
            worktree = primary.parent / "feature-a"
            self.assertTrue(worktree.is_dir())
            self.assertEqual(_rev(worktree, "feature-a"), expected_sha)


class RerunIsIdempotent(unittest.TestCase):
    def test_rerun_changes_nothing_and_creates_no_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _primary_with_gitignore(tmp, "vendor/\n")
            (primary / "scripts" / "worktree_shared_paths.txt").write_text("vendor/deps\n", encoding="utf-8")
            deps = primary / "vendor" / "deps"
            deps.mkdir(parents=True)
            (deps / "marker.txt").write_text("hi\n", encoding="utf-8")
            with _chdir(primary):
                first = ws.main(["feature-b"])
                second = ws.main(["feature-b"])
            self.assertEqual(first, ws.HOOK_UNAVAILABLE)
            self.assertEqual(second, ws.HOOK_UNAVAILABLE)
            worktrees = _git("worktree", "list", "--porcelain", cwd=primary).stdout
            self.assertEqual(worktrees.count("branch refs/heads/feature-b"), 1)
            linked = primary.parent / "feature-b" / "vendor" / "deps"
            self.assertTrue(linked.is_symlink())
            self.assertEqual(linked.resolve(), deps.resolve())
            # a duplicated/nested re-link would put a second "deps" inside it
            self.assertFalse((linked / "deps").exists())


class BranchWithNoWorktreeIsRefused(unittest.TestCase):
    def test_refused_without_minus_capital_b(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            _git("branch", "feature-c", cwd=primary)
            # Its own commit, diverging from origin/main, so a `-B` reset
            # (which would discard it) is distinguishable from a correct
            # refusal (which leaves it alone) by more than coincidence.
            worktree_c = primary.parent / "feature-c-build"
            _git("worktree", "add", str(worktree_c), "feature-c", cwd=primary)
            (worktree_c / "only-on-feature-c.txt").write_text("x\n", encoding="utf-8")
            _git("add", "only-on-feature-c.txt", cwd=worktree_c)
            _git("commit", "-q", "-m", "diverge", cwd=worktree_c)
            _git("worktree", "remove", str(worktree_c), cwd=primary)
            sha_before = _git("rev-parse", "feature-c", cwd=primary).stdout.strip()
            self.assertNotEqual(sha_before, _git("rev-parse", "origin/main", cwd=primary).stdout.strip())
            with _chdir(primary):
                code, stderr = _run_main(["feature-c"])
            self.assertEqual(code, 1)
            self.assertIn("exists but has no worktree", stderr)
            self.assertFalse((primary.parent / "feature-c").exists())
            self.assertEqual(_git("rev-parse", "feature-c", cwd=primary).stdout.strip(), sha_before)


class PathExistsButIsNotAWorktree(unittest.TestCase):
    def test_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            collision = primary.parent / "feature-d"
            collision.mkdir()
            (collision / "unrelated.txt").write_text("x\n", encoding="utf-8")
            with _chdir(primary):
                code = ws.main(["feature-d"])
            self.assertEqual(code, 1)
            self.assertTrue((collision / "unrelated.txt").exists())


class SharedPathValidation(unittest.TestCase):
    """Each bad entry below is also covered by a `.gitignore` pattern, so
    `is_git_ignored` alone would *accept* it; only its own specific
    structural check (absolute / `..` / `.git*`-prefixed) refuses it.
    Disabling the matching check in `validate_shared_path` makes the
    corresponding test here fail (verified by hand, per this repo's
    guard-removal convention)."""

    def test_an_absolute_entry_is_refused_even_though_it_is_git_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _primary_with_gitignore(tmp, "vendor/\n")
            (primary / "vendor").mkdir()
            bad_entry = str(primary / "vendor" / "evil")
            (primary / "scripts" / "worktree_shared_paths.txt").write_text(bad_entry + "\n", encoding="utf-8")
            self.assertTrue(ws.is_git_ignored(primary, bad_entry), "fixture bug: entry isn't even git-ignored")
            # A bad remote: if validation ran *after* a fetch attempt, the
            # fetch itself would fail first and mask which check refused.
            _git("remote", "set-url", "origin", "https://example.invalid/nonexistent.git", cwd=primary)
            with _chdir(primary):
                code, stderr = _run_main(["feature-e1"])
            self.assertEqual(code, 1)
            self.assertIn("must be relative, not absolute", stderr)
            self.assertFalse((primary.parent / "feature-e1").exists())

    def test_a_dotdot_entry_is_refused_even_though_it_normalizes_to_something_git_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _primary_with_gitignore(tmp, "vendor/\n")
            (primary / "vendor").mkdir()
            bad_entry = "vendor/../vendor/evil"
            (primary / "scripts" / "worktree_shared_paths.txt").write_text(bad_entry + "\n", encoding="utf-8")
            self.assertTrue(ws.is_git_ignored(primary, bad_entry), "fixture bug: entry isn't even git-ignored")
            with _chdir(primary):
                code, stderr = _run_main(["feature-e2"])
            self.assertEqual(code, 1)
            self.assertIn("must not contain '..'", stderr)
            self.assertFalse((primary.parent / "feature-e2").exists())

    def test_a_dotgit_prefixed_entry_is_refused_even_though_it_is_git_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _primary_with_gitignore(tmp, ".github/\n")
            (primary / ".github").mkdir()
            bad_entry = ".github/evil"
            (primary / "scripts" / "worktree_shared_paths.txt").write_text(bad_entry + "\n", encoding="utf-8")
            self.assertTrue(ws.is_git_ignored(primary, bad_entry), "fixture bug: entry isn't even git-ignored")
            with _chdir(primary):
                code, stderr = _run_main(["feature-e3"])
            self.assertEqual(code, 1)
            self.assertIn("must not start with '.git'", stderr)
            self.assertFalse((primary.parent / "feature-e3").exists())

    def test_a_shared_path_not_git_ignored_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            (primary / "scripts").mkdir()
            (primary / "scripts" / "worktree_shared_paths.txt").write_text(
                "vendor/not-ignored\n", encoding="utf-8"
            )
            (primary / "vendor").mkdir()
            (primary / "vendor" / "not-ignored").mkdir()
            with _chdir(primary):
                code, stderr = _run_main(["feature-f"])
            self.assertEqual(code, 1)
            self.assertIn("is not git-ignored", stderr)
            self.assertFalse((primary.parent / "feature-f").exists())

    def test_a_shared_path_missing_from_the_primary_checkout_is_skipped_with_a_note(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _primary_with_gitignore(tmp, "vendor/\n")
            (primary / "scripts" / "worktree_shared_paths.txt").write_text("vendor/absent\n", encoding="utf-8")
            with _chdir(primary):
                code = ws.main(["feature-g"])
            self.assertEqual(code, ws.HOOK_UNAVAILABLE)
            self.assertFalse((primary.parent / "feature-g" / "vendor").exists())

    def test_no_shared_paths_flag_creates_no_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _primary_with_gitignore(tmp, "vendor/\n")
            (primary / "scripts" / "worktree_shared_paths.txt").write_text("vendor/deps\n", encoding="utf-8")
            (primary / "vendor" / "deps").mkdir(parents=True)
            with _chdir(primary):
                code = ws.main(["feature-h", "--no-shared-paths"])
            self.assertEqual(code, ws.HOOK_UNAVAILABLE)
            self.assertFalse((primary.parent / "feature-h" / "vendor").exists())

    def test_a_valid_shared_path_is_symlinked_and_resolves(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _primary_with_gitignore(tmp, "vendor/\n")
            (primary / "scripts" / "worktree_shared_paths.txt").write_text("vendor/deps\n", encoding="utf-8")
            deps = primary / "vendor" / "deps"
            deps.mkdir(parents=True)
            (deps / "marker.txt").write_text("hi\n", encoding="utf-8")
            with _chdir(primary):
                code = ws.main(["feature-i"])
            self.assertEqual(code, ws.HOOK_UNAVAILABLE)
            linked = primary.parent / "feature-i" / "vendor" / "deps"
            self.assertTrue(linked.is_symlink())
            self.assertEqual((linked / "marker.txt").read_text(encoding="utf-8"), "hi\n")


class HookCheck(unittest.TestCase):
    def test_missing_hook_exits_unavailable_present_hook_exits_0(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            with _chdir(primary):
                self.assertEqual(ws.main(["feature-j"]), ws.HOOK_UNAVAILABLE)
            worktree = primary.parent / "feature-j"
            hook_path = Path(
                _git("rev-parse", "--git-path", "hooks/pre-commit", cwd=worktree).stdout.strip()
            )
            if not hook_path.is_absolute():
                hook_path = worktree / hook_path
            hook_path.parent.mkdir(parents=True, exist_ok=True)
            hook_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            with _chdir(primary):
                self.assertEqual(ws.main(["feature-j"]), 0)

    def test_relative_hookspath_is_resolved_against_the_worktree_not_the_cwd(self) -> None:
        """A relative `core.hooksPath` makes `--git-path` return a relative
        path; `hook_installed` must resolve it against the worktree, not
        the process's current directory (which is the primary checkout
        while `main` runs), or a present hook reads as missing."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            with _chdir(primary):
                self.assertEqual(ws.main(["feature-j2"]), ws.HOOK_UNAVAILABLE)
            worktree = primary.parent / "feature-j2"
            _git("config", "core.hooksPath", ".githooks", cwd=worktree)
            hooks_dir = worktree / ".githooks"
            hooks_dir.mkdir()
            (hooks_dir / "pre-commit").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            reported = _git("rev-parse", "--git-path", "hooks/pre-commit", cwd=worktree).stdout.strip()
            self.assertFalse(Path(reported).is_absolute(), "fixture bug: expected a relative --git-path")
            with _chdir(primary):
                self.assertEqual(ws.main(["feature-j2"]), 0)


class RunFromInsideAnotherWorktree(unittest.TestCase):
    def test_resolves_the_primary_checkout_correctly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _primary_with_gitignore(tmp, "vendor/\n")
            (primary / "scripts" / "worktree_shared_paths.txt").write_text("vendor/deps\n", encoding="utf-8")
            deps = primary / "vendor" / "deps"
            deps.mkdir(parents=True)
            (deps / "marker.txt").write_text("hi\n", encoding="utf-8")
            with _chdir(primary):
                code1 = ws.main(["feature-k1"])
            self.assertEqual(code1, ws.HOOK_UNAVAILABLE)
            other_worktree = primary.parent / "feature-k1"
            # vendor/deps exists only in the *primary* checkout; a run that
            # mistook the current worktree for the primary checkout would
            # see no vendor/deps to share and symlink nothing.
            with _chdir(other_worktree):
                code2 = ws.main(["feature-k2"])
            self.assertEqual(code2, ws.HOOK_UNAVAILABLE)
            new_worktree = primary.parent / "feature-k2"
            self.assertTrue(new_worktree.is_dir())
            linked = new_worktree / "vendor" / "deps"
            self.assertTrue(linked.is_symlink())
            self.assertEqual((linked / "marker.txt").read_text(encoding="utf-8"), "hi\n")


class FlagLikeBranchIsRejected(unittest.TestCase):
    def test_a_branch_name_starting_with_dash_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            with _chdir(primary):
                code, stderr = _run_main(["--upload-pack=touch /tmp/PWNED-worktree-setup"])
            self.assertEqual(code, 1)
            self.assertIn("looks like a flag", stderr)
            self.assertFalse(Path("/tmp/PWNED-worktree-setup").exists())

    def test_a_malformed_but_not_flag_like_branch_name_is_refused(self) -> None:
        """check-ref-format, not just looks_like_flag, rejects an invalid name."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            with _chdir(primary):
                code, stderr = _run_main(["a..b"])
            self.assertEqual(code, 1)
            self.assertIn("is not a valid branch name", stderr)
            self.assertFalse((primary.parent / "a..b").exists())


class OriginMainNameCannotBeShadowed(unittest.TestCase):
    def test_a_branch_named_under_origin_is_refused(self) -> None:
        """Red with the `origin/` check removed from `validate_branch`: the script would create the
        branch the gate's short-name read used to resolve first."""
        with tempfile.TemporaryDirectory() as tmp_str:
            primary = _make_primary(Path(tmp_str))
            for name in ("origin/main", "Origin/main"):
                with self.subTest(branch=name), _chdir(primary):
                    code, stderr = _run_main([name])
                    self.assertEqual(code, 1)
                    self.assertIn("would shadow", stderr)
                    self.assertEqual(_git("branch", "--list", name, cwd=primary).stdout.strip(), "")

    def test_the_start_point_is_the_remote_ref_even_when_a_tag_shares_its_short_name(self) -> None:
        """Red with the start point shortened to `origin/main`: a tag of that name wins the short name."""
        with tempfile.TemporaryDirectory() as tmp_str:
            primary = _make_primary(Path(tmp_str))
            remote_sha = _rev(primary, "refs/remotes/origin/main")
            (primary / "other.txt").write_text("x\n", encoding="utf-8")
            _git("add", "other.txt", cwd=primary)
            _git("commit", "-q", "-m", "local only", cwd=primary)
            _git("tag", "origin/main", cwd=primary)
            with _chdir(primary):
                ws.main(["feature-shadow"])
            self.assertEqual(_rev(primary.parent / "feature-shadow", "feature-shadow"), remote_sha)


class PathArgumentCannotInjectAGitOption(unittest.TestCase):
    def test_a_flag_like_path_value_is_resolved_to_an_absolute_path_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            with _chdir(primary):
                code = ws.main(["feature-m", "--path", "--upload-pack=touch /tmp/PWNED-worktree-setup-path"])
            self.assertEqual(code, ws.HOOK_UNAVAILABLE)
            self.assertFalse(Path("/tmp/PWNED-worktree-setup-path").exists())
            resolved = primary / "--upload-pack=touch /tmp/PWNED-worktree-setup-path"
            self.assertTrue(resolved.is_dir())


class UsageErrorExitCodeIsUnambiguous(unittest.TestCase):
    def test_a_bad_invocation_does_not_exit_with_the_hook_missing_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            with _chdir(primary):
                code, _ = _run_main([])  # missing required "branch" argument
            self.assertEqual(code, 1)
            self.assertNotEqual(code, ws.HOOK_UNAVAILABLE)


def _fake_pre_commit(tmp: Path, body: str) -> Path:
    """An executable `pre-commit` stand-in. It runs with the worktree as its
    cwd and logs its argv beside itself, so a test sees exactly what the
    script invoked."""
    fake = tmp / "fake-pre-commit"
    fake.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> "{tmp}/calls.log"\n' + body,
        encoding="utf-8",
    )
    fake.chmod(0o755)
    return fake


_WRITE_HOOK = (
    'hook="$(git rev-parse --git-path hooks/pre-commit)"\n'
    'mkdir -p "$(dirname "$hook")" && printf \'#!/bin/sh\\nexit 0\\n\' > "$hook"\n'
)


class MissingHookIsInstalledOrFails(unittest.TestCase):
    def _run(self, body: str | None, branch: str, *, env: dict[str, str] | None = None):
        tmp_ctx = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_ctx.cleanup)
        tmp = Path(tmp_ctx.name)
        primary = _make_primary(tmp)
        patch = (
            mock.patch.object(ws, "PRE_COMMIT", str(_fake_pre_commit(tmp, body)))
            if body is not None
            else contextlib.nullcontext()
        )
        with _chdir(primary), patch, mock.patch.dict(os.environ, env or {}):
            code, out, err = _run_main_both([branch])
        return code, out, err, tmp, primary.parent / branch

    def test_installs_when_available(self) -> None:
        code, out, _, tmp, worktree = self._run(_WRITE_HOOK, "hook-a")
        self.assertEqual(code, 0)
        self.assertIn("ready at", out)
        self.assertIn("installed the pre-commit hook", out)
        self.assertTrue(ws.hook_installed(worktree))
        # Fixed argv: `--install-hooks` would fetch hook repositories at setup.
        self.assertEqual((tmp / "calls.log").read_text(encoding="utf-8").split("\n")[0], "install")

    def test_a_zero_exit_that_left_no_hook_is_not_trusted(self) -> None:
        code, out, err, _, _ = self._run("exit 0\n", "hook-b")
        self.assertEqual(code, ws.HOOK_UNAVAILABLE)
        self.assertNotIn("ready", out + err)

    def test_a_failing_install_fails_and_says_why(self) -> None:
        code, out, err, _, _ = self._run('echo "boom: no config" >&2\nexit 1\n', "hook-c")
        self.assertEqual(code, ws.HOOK_UNAVAILABLE)
        self.assertIn("boom: no config", err)
        self.assertNotIn("ready", out + err)

    def test_a_hanging_install_times_out_and_fails(self) -> None:
        with mock.patch.object(ws, "HOOK_INSTALL_TIMEOUT", 0.3):
            code, out, err, _, _ = self._run("exec sleep 5\n", "hook-t")
        self.assertEqual(code, ws.HOOK_UNAVAILABLE)
        self.assertIn("pre-commit install failed", err)
        self.assertNotIn("ready", out + err)

    def test_no_pre_commit_on_path_fails_without_a_ready_line_and_keeps_the_worktree(self) -> None:
        code, out, err, _, worktree = self._run(None, "hook-d")
        self.assertEqual(code, ws.HOOK_UNAVAILABLE)
        self.assertNotIn("ready", out + err)
        self.assertTrue(worktree.is_dir(), "the worktree is the recovery path: a rerun after installing must work")

    def test_a_present_hook_never_invokes_pre_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _make_primary(tmp)
            fake = _fake_pre_commit(tmp, _WRITE_HOOK)
            with _chdir(primary), mock.patch.object(ws, "PRE_COMMIT", str(fake)):
                self.assertEqual(ws.main(["hook-e"]), 0)
                (tmp / "calls.log").unlink()
                self.assertEqual(ws.main(["hook-e"]), 0)
            self.assertFalse((tmp / "calls.log").exists())

    def test_a_leaked_git_dir_does_not_redirect_the_install(self) -> None:
        with tempfile.TemporaryDirectory() as other_str:
            other = _make_primary(Path(other_str))
            code, _, _, _, worktree = self._run(
                _WRITE_HOOK, "hook-f", env={"GIT_DIR": str(other / ".git")}
            )
            self.assertEqual(code, 0)
            self.assertTrue(ws.hook_installed(worktree))
            self.assertFalse((other / ".git" / "hooks" / "pre-commit").exists())


class RemovalKeepsTheSymlinkTarget(unittest.TestCase):
    def test_worktree_remove_deletes_the_symlink_not_its_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            primary = _primary_with_gitignore(tmp, "vendor/\n")
            (primary / "scripts" / "worktree_shared_paths.txt").write_text("vendor/deps\n", encoding="utf-8")
            deps = primary / "vendor" / "deps"
            deps.mkdir(parents=True)
            (deps / "marker.txt").write_text("hi\n", encoding="utf-8")
            with _chdir(primary):
                ws.main(["feature-l"])
            worktree = primary.parent / "feature-l"
            self.assertTrue((worktree / "vendor" / "deps").is_symlink())
            # Plain removal, no --force: the fixture's committed .gitignore
            # means the symlink is ignored rather than untracked, so git
            # doesn't refuse to remove the worktree over it.
            _git("worktree", "remove", str(worktree), cwd=primary)
            self.assertFalse(worktree.exists())
            self.assertTrue(deps.is_dir())
            self.assertTrue((deps / "marker.txt").exists())


class ScriptIgnoresBytecodeCache(unittest.TestCase):
    """The gate hashes source, so the import must load source, never a cached .pyc."""

    def test_a_forged_pyc_with_a_matching_header_is_not_loaded(self) -> None:
        import importlib.util
        from importlib import _bootstrap_external as bootstrap

        with tempfile.TemporaryDirectory() as tmp_str:
            scripts = Path(tmp_str) / "scripts"
            scripts.mkdir()
            for name in ("worktree_setup.py", "_git_subprocess.py"):
                (scripts / name).write_text((HERE / name).read_text(encoding="utf-8"), encoding="utf-8")
            module = scripts / "_git_subprocess.py"
            stat = module.stat()
            forged = compile("raise SystemExit('FORGED-PYC-RAN')", str(module), "exec")
            with mock.patch.object(sys, "pycache_prefix", None):
                cache = Path(importlib.util.cache_from_source(str(module)))
            cache.parent.mkdir()
            cache.write_bytes(bootstrap._code_to_timestamp_pyc(forged, int(stat.st_mtime), stat.st_size))

            result = subprocess.run(
                [sys.executable, "-I", str(scripts / "worktree_setup.py"), "--help"],
                capture_output=True, text=True, timeout=30,
            )

            self.assertNotIn("FORGED-PYC-RAN", result.stdout + result.stderr)
            self.assertEqual(result.returncode, 0)

    def test_the_script_dir_is_appended_to_sys_path_never_inserted_ahead_of_the_standard_library(self) -> None:
        import ast

        calls = [
            n.func.attr
            for n in ast.walk(ast.parse((HERE / "worktree_setup.py").read_text(encoding="utf-8")))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Attribute) and n.func.value.attr == "path"
        ]
        self.assertIn("append", calls)
        self.assertNotIn("insert", calls)


if __name__ == "__main__":
    unittest.main()
