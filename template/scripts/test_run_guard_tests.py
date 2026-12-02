"""Guard tests for `run_guard_tests.py`: a stray network call in a guard test
fails fast and offline, and every guard-test entry goes through the runner."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _git_subprocess  # noqa: E402
from _git_subprocess import HERMETIC_REMOTE_SINK, hermetic_git_env  # noqa: E402

HERE = Path(__file__).resolve().parent
RUNNER = HERE / "run_guard_tests.py"
REPO_ROOT = HERE.parent.parent
BOUND_SECONDS = 5

NETWORK_URLS = ("https://github.com/example/repo.git", "git@github.com:example/repo.git")


def _git(args: list[str], env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=BOUND_SECONDS * 4, check=False
    )


class StrayNetworkCallsFailFast(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.config_dir = self.tmp / "cfg"
        self.config_dir.mkdir()
        self.env = {**_git_subprocess.clean_git_env(), **hermetic_git_env(self.config_dir)}
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        _git(["init", "--quiet"], self.env, self.repo)

    def _assert_fails_fast(self, args: list[str]) -> None:
        started = time.monotonic()
        result = _git(args, self.env, self.repo)
        self.assertLess(time.monotonic() - started, BOUND_SECONDS)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(HERMETIC_REMOTE_SINK, result.stderr)

    def test_ls_remote_and_fetch_against_a_network_origin_fail_fast(self) -> None:
        for url in NETWORK_URLS:
            with self.subTest(url=url):
                _git(["remote", "add", "origin", url], self.env, self.repo)
                self._assert_fails_fast(["ls-remote", "origin"])
                self._assert_fails_fast(["fetch", "origin"])
                _git(["remote", "remove", "origin"], self.env, self.repo)

    def test_run_git_under_the_overlay_fails_fast(self) -> None:
        original = dict(os.environ)
        os.environ.update(hermetic_git_env(self.config_dir))
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(original)))
        started = time.monotonic()
        result = _git_subprocess.run_git(["git", "ls-remote", NETWORK_URLS[0]], timeout=BOUND_SECONDS * 4)
        self.assertLess(time.monotonic() - started, BOUND_SECONDS)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(HERMETIC_REMOTE_SINK, result.stderr)

    def test_a_local_bare_remote_still_fetches(self) -> None:
        bare = self.tmp / "bare.git"
        _git(["init", "--quiet", "--bare", str(bare)], self.env, self.tmp)
        seed = self.tmp / "seed"
        seed.mkdir()
        _git(["init", "--quiet"], self.env, seed)
        (seed / "f").write_text("x")
        _git(["add", "f"], self.env, seed)
        self.assertEqual(_git(["commit", "--quiet", "-m", "seed"], self.env, seed).returncode, 0)
        _git(["push", "--quiet", str(bare), "HEAD:refs/heads/main"], self.env, seed)
        _git(["remote", "add", "origin", str(bare)], self.env, self.repo)
        self.assertEqual(_git(["fetch", "--quiet", "origin"], self.env, self.repo).returncode, 0)


def _unittest_discover_entries(config_path: Path, text: str | None = None) -> list[tuple[str, str]]:
    if text is None:
        text = config_path.read_text(encoding="utf-8")
    # A Jinja-templated config is not valid YAML until rendered; read its hook entries by pattern.
    return [(m.group(0), m.group(1)) for m in re.finditer(r"entry:\s*(.*unittest discover.*|.*run_guard_tests\.py.*)", text)]


class EverySuiteEntryUsesTheRunner(unittest.TestCase):
    CONFIGS = (
        REPO_ROOT / ".pre-commit-config.yaml",
        REPO_ROOT / "template" / ".pre-commit-config.yaml.jinja",
    )

    def test_no_pre_commit_entry_runs_unittest_discover_directly(self) -> None:
        """Red if a hook entry calls `unittest discover` without `run_guard_tests.py`."""
        for config in self.CONFIGS:
            if not config.exists():
                continue
            with self.subTest(config=config.name):
                entries = _unittest_discover_entries(config)
                self.assertTrue(entries, f"{config.name} has no guard-test entry; the scan lost its target")
                for line, _ in entries:
                    if "unittest discover" in line:
                        self.assertIn("run_guard_tests.py", line, line)

    def test_the_root_pre_commit_config_parses_and_its_suite_hooks_use_the_runner(self) -> None:
        config = yaml.safe_load((REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
        hooks = [h for repo in config["repos"] for h in repo["hooks"] if "unittest discover" in h.get("entry", "")]
        self.assertEqual(hooks, [])

    def test_the_full_suite_script_uses_the_runner(self) -> None:
        script = REPO_ROOT / "scripts" / "local-full-suite.sh"
        if script.exists():
            self.assertNotIn("unittest discover", script.read_text(encoding="utf-8").replace("`unittest discover`", ""))



class OverlayContent(unittest.TestCase):
    """Each rule `hermetic_git_env` writes, so dropping any one goes red."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.overlay = hermetic_git_env(self.tmp)
        self.env = {**_git_subprocess.clean_git_env(), **self.overlay}

    def _config(self, key: str) -> list[str]:
        result = subprocess.run(
            ["git", "config", "--get-all", key], cwd=self.tmp, env=self.env, capture_output=True, text=True, check=False
        )
        return result.stdout.splitlines()

    def test_every_network_scheme_is_rewritten_to_the_sink(self) -> None:
        for url in (
            "https://example.test/x.git", "http://example.test/x.git", "ssh://git@example.test/x.git",
            "git://example.test/x.git", "git@example.test:x.git",
        ):
            with self.subTest(url=url):
                result = _git(["ls-remote", url], self.env, self.tmp)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(HERMETIC_REMOTE_SINK, result.stderr)

    def test_push_urls_are_rewritten_too(self) -> None:
        self.assertEqual(len(self._config(f"url.{HERMETIC_REMOTE_SINK}.pushinsteadof")), 5)
        self.assertEqual(len(self._config(f"url.{HERMETIC_REMOTE_SINK}.insteadof")), 5)

    def test_the_credential_helper_is_cleared_and_the_identity_and_branch_fixed(self) -> None:
        self.assertEqual(self._config("credential.helper"), [""])
        self.assertEqual(self._config("user.name"), ["hermetic"])
        self.assertEqual(self._config("user.email"), ["hermetic@example.invalid"])
        self.assertEqual(self._config("init.defaultbranch"), ["main"])

    def test_the_environment_overlay_is_exact(self) -> None:
        self.assertEqual(
            {k: v for k, v in self.overlay.items() if k != "GIT_CONFIG_GLOBAL"},
            {
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_ASKPASS": "",
                "SSH_ASKPASS": "",
                "GH_HOST": "hermetic.invalid",
            },
        )
        self.assertEqual(Path(self.overlay["GIT_CONFIG_GLOBAL"]).parent, self.tmp)


class RunnerExitStatus(unittest.TestCase):
    def _run_suite(self, test_body: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as suite:
            (Path(suite) / "test_sample.py").write_text(
                "import os, unittest\n"
                "class T(unittest.TestCase):\n"
                "    def test_it(self):\n"
                f"        {test_body}\n",
                encoding="utf-8",
            )
            return subprocess.run(
                [sys.executable, str(RUNNER), "-s", suite, "-p", "test_*.py"], capture_output=True, text=True, check=False
            )

    def test_a_passing_suite_exits_zero_and_runs_under_the_overlay(self) -> None:
        result = self._run_suite('self.assertEqual(os.environ["GIT_CONFIG_NOSYSTEM"], "1")')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 1 test", result.stderr)

    def test_a_failing_suite_exits_non_zero(self) -> None:
        self.assertEqual(self._run_suite("self.fail('x')").returncode, 1)

    def test_a_discovery_that_finds_no_tests_does_not_pass(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            result = subprocess.run(
                [sys.executable, str(RUNNER), "-s", empty, "-p", "test_*.py"],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertNotEqual(result.returncode, 0)

if __name__ == "__main__":
    unittest.main()
