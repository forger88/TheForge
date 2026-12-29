"""Guard tests for `run_guard_tests.py`: a stray network call in a guard test
fails fast and offline, and every guard-test entry goes through the runner."""

from __future__ import annotations

import contextlib
import io
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _git_subprocess  # noqa: E402
import run_guard_tests  # noqa: E402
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


LINGERING_TEST = """
import subprocess, sys, unittest


class Spawns(unittest.TestCase):
    def test_leaves_a_child_holding_the_inherited_pipes(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)
        print("CHILD", child.pid, flush=True)
"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = Path(f"/proc/{pid}/stat")
    return not (stat.exists() and stat.read_text().rsplit(")", 1)[1].split()[0] == "Z")


@unittest.skipUnless(Path("/proc/self/environ").exists(), "the runner reaps by /proc, which this platform lacks")
class RunnerExitsWithItsResult(unittest.TestCase):
    def test_a_test_that_leaves_a_non_daemon_thread_does_not_hang_the_runner(self) -> None:
        """Guard: red if the runner returns through normal interpreter shutdown, which waits for a test's non-daemon thread."""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test_thread.py").write_text(
                "import threading, time, unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_starts_a_thread(self):\n        threading.Thread(target=time.sleep, args=(120,)).start()\n",
                encoding="utf-8",
            )
            started = time.monotonic()
            result = subprocess.run(
                [sys.executable, str(RUNNER), "-s", tmp, "-p", "test_*.py"], capture_output=True, text=True, check=False, timeout=BOUND_SECONDS * 4
            )
        self.assertLess(time.monotonic() - started, BOUND_SECONDS * 3)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_test_that_leaves_a_child_holding_the_pipes_does_not_hang_the_runner(self) -> None:
        """Guard: red if a lingering child of a test, holding the inherited stdout/stderr, keeps the runner's caller waiting."""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test_lingers.py").write_text(LINGERING_TEST, encoding="utf-8")
            started = time.monotonic()
            try:
                result = subprocess.run(
                    [sys.executable, str(RUNNER), "-s", tmp, "-p", "test_*.py"],
                    capture_output=True, text=True, timeout=BOUND_SECONDS * 4, check=False,
                )
            except subprocess.TimeoutExpired as hung:
                pids = re.findall(r"CHILD (\d+)", (hung.stdout or b"").decode() if isinstance(hung.stdout, bytes) else str(hung.stdout or ""))
                for pid in pids:
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(int(pid), signal.SIGKILL)
                self.fail("the runner's caller was still waiting after the result was printed")
        self.assertLess(time.monotonic() - started, BOUND_SECONDS * 3)
        self.assertEqual(result.returncode, 0, result.stderr)
        pid = int(re.search(r"CHILD (\d+)", result.stdout).group(1))
        for _ in range(20):
            if not _alive(pid):
                break
            time.sleep(0.1)
        else:
            os.kill(pid, signal.SIGKILL)
            self.fail("the lingering child was left running")


class ReaperWithoutProc(unittest.TestCase):
    def test_the_reaper_does_nothing_without_proc(self) -> None:
        """Guard: red if a platform with no /proc crashed the runner after the tests passed."""
        with (
            mock.patch.object(run_guard_tests, "PROC", Path("/nonexistent-proc")),
            mock.patch.object(run_guard_tests.os, "kill") as kill,
        ):
            run_guard_tests._reap_children("any-tag")
        kill.assert_not_called()


@unittest.skipUnless(Path("/proc/self/environ").exists(), "the runner reaps by /proc, which this platform lacks")
class ReapHelpers(unittest.TestCase):
    """The tag the runner puts in every test's environment, and the reaper that reads it."""

    def setUp(self) -> None:
        self.tag = uuid.uuid4().hex
        self.child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(120)"], env={**os.environ, run_guard_tests.RUN_TAG: self.tag}
        )
        self.addCleanup(self.child.wait)
        self.addCleanup(self.child.kill)
        deadline = time.monotonic() + BOUND_SECONDS  # a fresh child shows its parent's environment until its exec lands
        while time.monotonic() < deadline and self.child.pid not in run_guard_tests._tagged_pids(self.tag, exclude=0):
            time.sleep(0.02)

    def test_a_tagged_process_is_found_and_an_untagged_one_is_not(self) -> None:
        """Guard: red if the tag match were dropped or loosened to any process."""
        self.assertEqual(run_guard_tests._tagged_pids(self.tag, exclude=0), [self.child.pid])
        self.assertEqual(run_guard_tests._tagged_pids("another-run", exclude=0), [])

    def test_only_numeric_entries_are_pids(self) -> None:
        """Guard: red if a non-numeric /proc entry (`self`, `thread-self`) that carries the tag were read as a pid."""
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("self", "4242"):
                Path(tmp, name).mkdir()
                Path(tmp, name, "environ").write_bytes(f"A=1\0{run_guard_tests.RUN_TAG}={self.tag}\0".encode())
            with mock.patch.object(run_guard_tests, "PROC", Path(tmp)):
                self.assertEqual(run_guard_tests._tagged_pids(self.tag, exclude=0), [4242])

    def test_the_excluded_pid_is_left_out(self) -> None:
        """Guard: red if the excluded pid (the runner itself) were reported as its own leftover."""
        self.assertEqual(run_guard_tests._tagged_pids(self.tag, exclude=self.child.pid), [])

    def test_without_an_exclude_the_calling_process_is_left_out(self) -> None:
        """Guard: red if the default for `exclude` stopped being the calling process, so the runner could list itself."""
        with mock.patch.object(run_guard_tests.os, "getpid", return_value=self.child.pid):
            self.assertEqual(run_guard_tests._tagged_pids(self.tag), [])

    def test_the_reaper_kills_tagged_processes(self) -> None:
        """Guard: red if the reaper stopped killing, or killed with a signal the child can ignore."""
        real_kill = os.kill
        sent: list[tuple[int, int]] = []

        def kill_only_the_child(pid: int, sig: int) -> None:  # a loosened tag match must fail here, never signal the host's other processes
            sent.append((pid, sig))
            if pid == self.child.pid:
                real_kill(pid, sig)

        with mock.patch.object(run_guard_tests.os, "kill", kill_only_the_child):
            run_guard_tests._reap_children(self.tag)
        self.assertEqual(sent, [(self.child.pid, signal.SIGKILL)])
        self.assertEqual(self.child.wait(timeout=BOUND_SECONDS), -9)

    def test_the_reaper_kills_nothing_when_the_match_names_the_parent_or_init(self) -> None:
        """Guard: red if a broken match that reaches the runner's parent or init still got its kills sent."""
        for victim in (os.getppid(), 1):
            sent: list[int] = []
            with (
                mock.patch.object(run_guard_tests, "_tagged_pids", return_value=[self.child.pid, victim]),
                mock.patch.object(run_guard_tests.os, "kill", lambda pid, sig: sent.append(pid)),
            ):
                run_guard_tests._reap_children(self.tag)
            self.assertEqual(sent, [], f"killed despite {victim} in the match")

    def test_the_runner_puts_its_tag_in_the_environment_a_test_sees(self) -> None:
        """Guard: red if tests stop seeing the tag, so their children could not be found."""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test_sees_tag.py").write_text(
                "import os, unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_tag(self):\n        self.assertTrue(os.environ.get('GUARD_TEST_RUN_TAG'))\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [sys.executable, str(RUNNER), "-s", tmp, "-p", "test_*.py"], capture_output=True, text=True, check=False, timeout=BOUND_SECONDS * 4
            )
        self.assertEqual(result.returncode, 0, result.stderr)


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
    return [(m.group(0), m.group(1)) for m in re.finditer(r"entry:\s*(.*unittest discover.*|.*run_guard_tests\.py.*|.*select_guard_tests\.py.*)", text)]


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
    def _run_suite(self, test_body: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as suite:
            (Path(suite) / "test_sample.py").write_text(
                "import os, unittest\n"
                "class T(unittest.TestCase):\n"
                "    def test_it(self):\n"
                f"        {test_body}\n",
                encoding="utf-8",
            )
            return subprocess.run(
                [sys.executable, str(RUNNER), "-s", suite, "-p", "test_*.py"], capture_output=True, text=True, check=False, env=env
            )

    def test_a_passing_suite_exits_zero_and_runs_under_the_overlay(self) -> None:
        result = self._run_suite('self.assertEqual(os.environ["GIT_CONFIG_NOSYSTEM"], "1")')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 1 test", result.stderr)

    def test_a_leaked_commit_hook_environment_does_not_reach_the_tests(self) -> None:
        names = sorted(_git_subprocess._DANGEROUS_GIT_ENV_NAMES)
        leaked = {
            **os.environ,
            **{name: "x" for name in names},
            "GIT_CONFIG_KEY_0": "user.name",
            "GIT_CONFIG_VALUE_0": "leaked",
            "GIT_AUTHOR_NAME": "leaked",
            "GIT_COMMITTER_EMAIL": "leaked@example.invalid",
        }
        prefixes = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_", "GIT_AUTHOR_", "GIT_COMMITTER_")
        result = self._run_suite(
            f"leaked = [k for k in os.environ if k in {names!r} or k.startswith({prefixes!r})]"
            "; self.assertEqual(leaked, [])",
            env=leaked,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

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


def _module(name: str, classes: dict[str, int], body: str = "pass") -> str:
    out = ["import os, unittest"]
    for cls, count in classes.items():
        out.append(f"class {cls}(unittest.TestCase):")
        out += [f"    def test_{n:02d}(self):\n        {body}" for n in range(count)]
    return "\n".join(out) + "\n"


class ParallelRun(unittest.TestCase):
    def run_runner(self, files: dict[str, str], *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as suite:
            for name, text in files.items():
                (Path(suite) / name).write_text(text, encoding="utf-8")
            return subprocess.run([sys.executable, str(RUNNER), "-s", suite, "-p", "test_*.py", *args],
                                  capture_output=True, text=True, check=False, env=env, timeout=120)

    SUITE = {
        "test_a.py": _module("a", {"A": 12}),
        "test_b.py": _module("b", {"B1": 8, "B2": 8}),
        "test_c.py": _module("c", {"C": 1}),
    }

    @staticmethod
    def ran(result: subprocess.CompletedProcess[str]) -> int:
        return int(re.search(r"Ran (\d+) test", result.stderr).group(1))

    def test_a_parallel_run_runs_the_same_tests_as_a_serial_run(self) -> None:
        """Guard: red if sharding splits a module, class or chunk without running every id exactly once."""
        serial = self.run_runner(self.SUITE, "--jobs", "1")
        parallel = self.run_runner(self.SUITE, "--jobs", "3")
        self.assertEqual((serial.returncode, parallel.returncode), (0, 0), parallel.stderr)
        self.assertEqual((self.ran(serial), self.ran(parallel)), (29, 29))
        self.assertIn("units", parallel.stderr)
        self.assertNotIn("units", serial.stderr)

    def test_a_module_that_prepends_a_path_does_not_hijack_a_later_pattern(self) -> None:
        """Guard: red, in a parallel or a `--jobs 1` run, if one pattern's import-time `sys.path` edit makes a later pattern discover a same-named module elsewhere."""
        with tempfile.TemporaryDirectory() as suite:
            root = Path(suite)
            (root / "decoy").mkdir()
            (root / "decoy" / "test_b.py").write_text(_module("decoy", {"Decoy": 1}), encoding="utf-8")
            (root / "test_a.py").write_text(
                "import os, sys, unittest\nsys.path.insert(0, os.path.join(os.path.dirname(__file__), 'decoy'))\n"
                "class A(unittest.TestCase):\n    def test_a(self):\n        pass\n",
                encoding="utf-8",
            )
            (root / "test_b.py").write_text(_module("b", {"B": 2}), encoding="utf-8")
            for jobs in ("1", "2"):
                result = subprocess.run([sys.executable, str(RUNNER), "-s", suite, "-p", "test_a.py", "-p", "test_b.py", "-f", "--jobs", jobs],
                                        capture_output=True, text=True, check=False, timeout=120)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.ran(result), 3)

    def test_plan_units_splits_modules_then_classes_then_chunks_without_loss(self) -> None:
        """Guard: red if a split drops, repeats or over-sizes a test id."""
        found = {f"m.C{c}.t{n}": ("m", f"C{c}") for c in range(2) for n in range(20)}
        found.update({f"s.S.t{n}": ("s", "S") for n in range(3)})
        units = run_guard_tests.plan_units(found, jobs=1)
        flat = [i for unit in units for i in unit]
        self.assertEqual(sorted(flat), sorted(found))
        limit = max(run_guard_tests.MIN_UNIT_TESTS, -(-len(found) // run_guard_tests.UNITS_PER_JOB))
        self.assertTrue(all(len(unit) <= limit for unit in units), [len(u) for u in units])
        self.assertIn(["s.S.t0", "s.S.t1", "s.S.t2"], [sorted(u) for u in units])
        self.assertEqual(units, sorted(units, key=len, reverse=True))

    def test_plan_units_packs_whole_classes_and_chunks_big_ones_exactly(self) -> None:
        """Guard: red if packing over- or under-fills a unit, or mixes modules."""
        found = {f"a.A.t{n}": ("a", "A") for n in range(3)}
        found.update({f"a.B.t{n}": ("a", "B") for n in range(2)})
        found.update({f"a.C.t{n}": ("a", "C") for n in range(1)})
        found.update({f"b.D.t{n}": ("b", "D") for n in range(12)})
        found.update({f"c.E.t{n}": ("c", "E") for n in range(5)})
        units = run_guard_tests.plan_units(found, jobs=1)
        self.assertEqual(run_guard_tests.MIN_UNIT_TESTS, 5)
        self.assertEqual([len(u) for u in units], [5, 5, 5, 5, 2, 1])
        self.assertIn(["a.A.t0", "a.A.t1", "a.A.t2", "a.B.t0", "a.B.t1"], units)
        self.assertIn(["a.C.t0"], units)
        self.assertIn(["c.E.t0", "c.E.t1", "c.E.t2", "c.E.t3", "c.E.t4"], units)
        self.assertIn([f"b.D.t{n}" for n in range(10, 12)], units)
        self.assertEqual(sorted(i for u in units for i in u), sorted(found))

    def test_a_unit_is_labelled_by_its_first_id_class_or_module(self) -> None:
        """Guard: red if the unit label stops naming where the unit's ids come from."""
        self.assertEqual(run_guard_tests._label(["m.C.t1", "m.C.t2"]), "m.C")
        self.assertEqual(run_guard_tests._label(["broken_module"]), "broken_module")

    def test_a_unit_command_pins_one_job_so_it_can_never_fan_out_again(self) -> None:
        """Guard: red if a unit may start units of its own, which a broken mode switch would turn into a fork bomb."""
        seen: list[list[str]] = []

        def fake_run(command, **kwargs):
            seen.append(command)
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as scratch, mock.patch.object(subprocess, "run", fake_run):
            run_guard_tests._run_unit(["m.C.t"], "start", None, Path(scratch), 1)
        self.assertEqual(seen[0][seen[0].index("--jobs") : seen[0].index("--jobs") + 2], ["--jobs", "1"])

    def test_a_unit_command_passes_the_top_directory_only_when_given(self) -> None:
        """Guard: red if a unit loses the `-t` top directory or gains one nobody asked for."""
        seen: list[list[str]] = []

        def fake_run(command, **kwargs):
            seen.append(command)
            return subprocess.CompletedProcess(command, 0, stdout="out", stderr="")

        with tempfile.TemporaryDirectory() as scratch, mock.patch.object(subprocess, "run", fake_run):
            run_guard_tests._run_unit(["m.C.t"], "start", "toplevel", Path(scratch), 1)
            run_guard_tests._run_unit(["m.C.t"], "start", None, Path(scratch), 2)
        self.assertEqual(seen[0][-2:], ["-t", "toplevel"])
        self.assertNotIn("-t", seen[1])
        self.assertEqual(seen[1][2:4], ["-s", "start"])

    def test_a_unit_that_times_out_reports_a_timeout_result(self) -> None:
        """Guard: red if a hung unit raises, reports anything but a timeout carrying its label and size, or runs without `UNIT_TIMEOUT`."""

        timeouts: list[object] = []

        def hang(command, **kwargs):
            timeouts.append(kwargs.get("timeout"))
            raise subprocess.TimeoutExpired(command, kwargs.get("timeout"))

        with tempfile.TemporaryDirectory() as scratch, mock.patch.object(subprocess, "run", hang):
            result = run_guard_tests._run_unit(["m.C.t1", "m.C.t2"], "start", None, Path(scratch), 1)
        self.assertEqual(timeouts, [run_guard_tests.UNIT_TIMEOUT])
        self.assertEqual(
            result,
            {"label": "m.C", "report": None, "code": "timeout", "seconds": 3600,
             "stdout": "", "output": "unit timed out after 3600s"},
        )

    def test_a_single_pattern_serial_run_hands_unittest_every_option(self) -> None:
        """Guard: red if the serial path drops the start directory, pattern, top directory or extra options."""
        captured: list[list[str]] = []

        def fake_main(**kwargs):
            captured.append(kwargs["argv"])
            return mock.Mock(result=unittest.TestResult())

        with mock.patch.object(unittest, "main", fake_main):
            run_guard_tests._run_serial(run_guard_tests._parse(["-s", "d", "-p", "p*.py", "-t", "top", "-v"])[0], ["-v"])
            run_guard_tests._run_serial(run_guard_tests._parse(["-s", "d", "-p", "p*.py"])[0], [])
        self.assertEqual(captured[0], ["unittest", "discover", "-s", "d", "-p", "p*.py", "-t", "top", "-v"])
        self.assertEqual(captured[1], ["unittest", "discover", "-s", "d", "-p", "p*.py"])

    def test_a_unit_imports_from_the_top_directory_else_the_start_directory(self) -> None:
        """Guard: red if a unit puts the wrong directory first on sys.path."""
        with tempfile.TemporaryDirectory() as scratch:
            ids = Path(scratch, "ids")
            ids.write_text("m.C.t", encoding="utf-8")
            seen: list[str] = []

            def fake_main(**kwargs):
                seen.append(sys.path[0])
                return mock.Mock(result=unittest.TestResult())

            saved = list(sys.path)
            try:
                with mock.patch.object(unittest, "main", fake_main), contextlib.redirect_stderr(io.StringIO()):
                    run_guard_tests._run_ids(run_guard_tests._parse(["-s", "start", "-t", "top", "--ids", str(ids)])[0])
                    run_guard_tests._run_ids(run_guard_tests._parse(["-s", "start", "--ids", str(ids)])[0])
            finally:
                sys.path[:] = saved
        self.assertEqual([Path(p).name for p in seen], ["top", "start"])

    def test_a_serial_run_exits_1_on_failure_5_on_no_tests_else_0(self) -> None:
        """Guard: red if the serial exit code stops separating failure, an empty run and success."""
        failing = unittest.TestResult()
        failing.testsRun = 3
        failing.failures.append((None, "boom"))
        failing_empty = unittest.TestResult()
        failing_empty.failures.append((None, "boom"))
        empty, passing = unittest.TestResult(), unittest.TestResult()
        passing.testsRun = 3
        codes = []
        for result in (failing, failing_empty, empty, passing):
            with mock.patch.object(unittest, "main", lambda **kwargs: mock.Mock(result=result)):
                codes.append(run_guard_tests._run_serial(run_guard_tests._parse(["-s", "d"])[0], []))
        self.assertEqual(codes, [1, 1, 5, 0])

    def test_the_job_count_prefers_the_flag_then_the_environment_then_the_cpu_count(self) -> None:
        """Guard: red if the job count ignores a source or its precedence."""
        opts = run_guard_tests._parse(["--jobs", "3"])[0]
        no_flag = run_guard_tests._parse([])[0]
        with mock.patch.dict(os.environ, {"GUARD_TEST_JOBS": "2"}), mock.patch.object(os, "cpu_count", lambda: 8):
            self.assertEqual((run_guard_tests._jobs(opts), run_guard_tests._jobs(no_flag)), (3, 2))
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(os, "cpu_count", lambda: 8):
            self.assertEqual(run_guard_tests._jobs(no_flag), 8)
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(os, "cpu_count", lambda: None):
            self.assertEqual(run_guard_tests._jobs(no_flag), 1)
        with mock.patch.dict(os.environ, {"GUARD_TEST_JOBS": "junk"}), mock.patch.object(os, "cpu_count", lambda: 4):
            self.assertEqual(run_guard_tests._jobs(no_flag), 4)

    def test_the_unit_budget_is_eight_units_per_job(self) -> None:
        """Guard: red if the number of units per job drifts from the documented eight."""
        found = {f"m.C.t{n}": ("m", "C") for n in range(80)}
        self.assertEqual([len(u) for u in run_guard_tests.plan_units(found, jobs=1)], [10] * 8)

    def test_a_unit_reports_its_result_on_the_documented_line(self) -> None:
        """Guard: red if the machine-readable result line changes its prefix, which the parent parses."""
        with tempfile.TemporaryDirectory() as suite:
            Path(suite, "test_a.py").write_text(_module("a", {"A": 2}), encoding="utf-8")
            ids = Path(suite, "ids.txt")
            ids.write_text("test_a.A.test_00\ntest_a.A.test_01", encoding="utf-8")
            done = subprocess.run([sys.executable, str(RUNNER), "-s", suite, "--ids", str(ids)], capture_output=True, text=True, check=False, timeout=60)
        self.assertIn('GUARD_TEST_UNIT {"run": 2, "skipped": 0, "skips": 0}', done.stderr)

    def test_a_unit_that_dies_without_reporting_fails_the_run_though_no_test_failed(self) -> None:
        """Guard: red if the completeness check is removed, so a killed unit reads as a smaller green run."""
        files = {"test_die.py": _module("d", {"D": 1}, body="os._exit(0)"), "test_ok.py": _module("o", {"O": 2})}
        result = self.run_runner(files, "--jobs", "2")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("ended without a result", result.stderr)

    def test_a_count_mismatch_fails_the_run(self) -> None:
        """Guard: red if the parent stops comparing the units' total with the discovered count."""
        real = run_guard_tests._run_unit

        def short(*args, **kwargs):
            unit = real(*args, **kwargs)
            unit["report"] = dict(unit["report"], run=unit["report"]["run"] - 1)
            return unit

        opts, _ = run_guard_tests._parse(["-s", "x"])
        with tempfile.TemporaryDirectory() as suite:
            Path(suite, "test_a.py").write_text(_module("a", {"A": 3}), encoding="utf-8")
            opts.start = suite
            with mock.patch.object(run_guard_tests, "_run_unit", short), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertEqual(run_guard_tests._run_parallel(opts, 2), 1)
        self.assertIn("units ran 2 tests but discovery found 3", err.getvalue())

    def test_an_import_error_fails_the_run(self) -> None:
        """Guard: red if a module that fails to import is dropped from the units."""
        result = self.run_runner({"test_broken.py": "import no_such_module_anywhere\n", "test_ok.py": _module("o", {"O": 2})}, "--jobs", "2")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("no_such_module_anywhere", result.stderr)

    def test_a_failing_test_prints_its_output_and_a_passing_unit_prints_one_line(self) -> None:
        """Guard: red if a failing unit's output is hidden or a passing unit's output is not summarised."""
        files = {"test_bad.py": _module("b", {"Bad": 1}, body="self.fail('boom-marker')"), "test_ok.py": _module("o", {"O": 2})}
        result = self.run_runner(files, "--jobs", "2")
        self.assertEqual(result.returncode, 1)
        self.assertIn("boom-marker", result.stderr)
        self.assertRegex(result.stderr, r"(?m)^ok   test_ok\.O \(2 tests")

    def test_a_class_level_skip_is_accounted_for_like_a_serial_run(self) -> None:
        """Guard: red if tests a skipped setUpClass never ran make a parallel run fail the count check."""
        skipping = ("import unittest\nclass S(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n        raise unittest.SkipTest('no tool')\n"
                    "    def test_a(self): pass\n    def test_b(self): pass\n")
        files = {"test_skip.py": skipping, "test_ok.py": _module("o", {"O": 2})}
        self.assertEqual(self.run_runner(files, "--jobs", "2").returncode, 0)
        self.assertEqual(self.run_runner(files, "--jobs", "1").returncode, 0)

    def test_a_module_level_skip_is_accounted_for_like_a_serial_run(self) -> None:
        """Guard: red if tests a skipped setUpModule never ran make a parallel run fail the count check."""
        skipping = ("import unittest\ndef setUpModule():\n    raise unittest.SkipTest('no tool')\n"
                    "class S(unittest.TestCase):\n    def test_a(self): pass\n    def test_b(self): pass\n")
        files = {"test_skip.py": skipping, "test_ok.py": _module("o", {"O": 2})}
        self.assertEqual(self.run_runner(files, "--jobs", "2").returncode, 0)

    def test_a_run_where_every_test_is_skipped_at_module_level_exits_like_a_serial_run(self) -> None:
        """Guard: red if a parallel run whose tests were all skipped by setUpModule passes where a serial run reports no tests (5)."""
        skipping = ("import unittest\ndef setUpModule():\n    raise unittest.SkipTest('no tool')\n"
                    "class S(unittest.TestCase):\n    def test_a(self): pass\n")
        codes = [self.run_runner({"test_skip.py": skipping}, "--jobs", jobs).returncode for jobs in ("1", "2")]
        self.assertEqual(codes, [5, 5])

    def test_a_skip_count_is_shown_in_the_totals(self) -> None:
        """Guard: red if skipped-at-class-level tests are counted as run with no trace of the skip."""
        skipping = ("import unittest\nclass S(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n        raise unittest.SkipTest('no tool')\n"
                    "    def test_a(self): pass\n    def test_b(self): pass\n")
        result = self.run_runner({"test_skip.py": skipping, "test_ok.py": _module("o", {"O": 2})}, "--jobs", "2")
        self.assertIn(", 2 skipped", result.stderr)

    def test_a_module_that_skips_itself_at_import_passes_like_a_serial_run(self) -> None:
        """Guard: red if a module raising SkipTest at import fails a parallel run that a serial run passes."""
        files = {"test_skip.py": "import unittest\nraise unittest.SkipTest('no tool')\n", "test_ok.py": _module("o", {"O": 2})}
        codes = [self.run_runner(files, "--jobs", jobs).returncode for jobs in ("1", "2")]
        self.assertEqual(codes, [0, 0])

    def test_a_method_level_skip_is_shown_in_the_totals(self) -> None:
        """Guard: red if tests skipped by a decorator or skipTest read as plainly run in a parallel run."""
        skipping = "import unittest\nclass S(unittest.TestCase):\n    @unittest.skip('x')\n    def test_a(self): pass\n    def test_b(self): self.skipTest('y')\n"
        result = self.run_runner({"test_skip.py": skipping, "test_ok.py": _module("o", {"O": 2})}, "--jobs", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(", 2 skipped", result.stderr)

    def test_a_module_level_skip_counts_its_tests_not_its_fixture_in_the_totals(self) -> None:
        """Guard: red if a skipped setUpModule is counted as a skip of its own beside the tests it skipped."""
        skipping = ("import unittest\ndef setUpModule():\n    raise unittest.SkipTest('no tool')\n"
                    "class S(unittest.TestCase):\n    def test_a(self): pass\n    def test_b(self): pass\n")
        result = self.run_runner({"test_skip.py": skipping, "test_ok.py": _module("o", {"O": 2})}, "--jobs", "2")
        self.assertIn(", 2 skipped", result.stderr)

    def test_a_user_class_named_like_the_loaders_skip_stand_in_still_runs(self) -> None:
        """Guard: red if any test class named ModuleSkipped is treated as the loader's skipped-module stand-in and never run."""
        body = "import unittest\nclass ModuleSkipped(unittest.TestCase):\n    def test_a(self): self.fail('ran')\n"
        result = self.run_runner({"test_named.py": body}, "--jobs", "2")
        self.assertEqual(result.returncode, 1, result.stderr)

    def test_a_directory_whose_only_module_skips_itself_passes_like_a_serial_run(self) -> None:
        """Guard: red if a run whose only module skipped itself at import reads as `no tests found` (5)."""
        files = {"test_skip.py": "import unittest\nraise unittest.SkipTest('no tool')\n"}
        codes = [self.run_runner(files, "--jobs", jobs).returncode for jobs in ("1", "2")]
        self.assertEqual(codes, [0, 0])

    def test_output_that_is_not_utf8_does_not_crash_the_parent(self) -> None:
        """Guard: red if a test's non-UTF-8 output makes the parent raise instead of reporting."""
        files = {"test_bytes.py": _module("b", {"B": 1}, body="import sys; sys.stderr.buffer.write(b'\\xff\\n')"), "test_ok.py": _module("o", {"O": 2})}
        self.assertEqual(self.run_runner(files, "--jobs", "2").returncode, 0)

    def test_an_empty_directory_exits_5(self) -> None:
        """Guard: red if a parallel run that found nothing passes, since select_guard_tests reads 5 as `no tests`."""
        self.assertEqual(self.run_runner({}, "--jobs", "2").returncode, 5)

    def test_a_pattern_that_finds_nothing_fails_a_multi_pattern_run(self) -> None:
        """Guard: red if a scoped file that discovers no tests passes beside one that does."""
        for jobs in ([], ["--jobs", "1"]):
            self._empty_pattern_fails(jobs)

    def _empty_pattern_fails(self, jobs: list[str]) -> None:
        with tempfile.TemporaryDirectory() as suite:
            Path(suite, "test_a.py").write_text(_module("a", {"A": 1}), encoding="utf-8")
            result = subprocess.run([sys.executable, str(RUNNER), "-s", suite, "-p", "test_a.py", "-p", "test_none.py", *jobs],
                                    capture_output=True, text=True, check=False, timeout=60)
        self.assertEqual(result.returncode, 1)
        self.assertIn("test_none.py", result.stderr)

    def test_each_unit_gets_its_own_hermetic_git_config(self) -> None:
        """Guard: red if units share one config directory, or inherit the invoking repository's."""
        body = "print('CFG', os.environ['GIT_CONFIG_GLOBAL'])"
        result = self.run_runner({"test_x.py": _module("x", {"X": 1}, body=body), "test_y.py": _module("y", {"Y": 1}, body=body)}, "--jobs", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        configs = set(re.findall(r"CFG (\S+)", result.stdout))
        self.assertEqual(len(configs), 2, result.stdout)
        self.assertTrue(all("hermetic-git-" in c for c in configs), configs)

    def test_a_run_is_traced_when_a_trace_function_or_coverage_is_present(self) -> None:
        """Guard: red if either signal of a traced run stops forcing the serial path."""
        without_coverage = {k: v for k, v in sys.modules.items() if k != "coverage"}
        with mock.patch.dict(sys.modules, without_coverage, clear=True):
            with mock.patch.object(sys, "gettrace", lambda: None):
                self.assertFalse(run_guard_tests._tracing())
            with mock.patch.object(sys, "gettrace", lambda: print):
                self.assertTrue(run_guard_tests._tracing())
            with mock.patch.object(sys, "gettrace", lambda: None), mock.patch.dict(sys.modules, {"coverage": mock.Mock()}):
                self.assertTrue(run_guard_tests._tracing())

    def test_extra_options_keep_the_serial_path_whatever_the_job_count(self) -> None:
        """Guard: red if an unparsed option is ignored by a parallel run instead of reaching unittest."""
        result = self.run_runner(self.SUITE, "--jobs", "3", "-v")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("units", result.stderr)
        self.assertIn("ok", result.stderr)

    def test_jobs_one_and_an_active_tracer_keep_the_serial_path(self) -> None:
        """Guard: red if the coverage fallback is removed, so a traced run measures only the parent."""
        self.assertNotIn("units", self.run_runner(self.SUITE, "--jobs", "1").stderr)
        with tempfile.TemporaryDirectory() as suite:
            Path(suite, "test_a.py").write_text(_module("a", {"A": 2}), encoding="utf-8")
            code = ("import runpy, sys; sys.settrace(lambda *a: None); "
                    f"sys.argv = [{str(RUNNER)!r}, '-s', {suite!r}, '-p', 'test_*.py']; runpy.run_path({str(RUNNER)!r}, run_name='__main__')")
            traced = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False, timeout=60)
        self.assertEqual(traced.returncode, 0, traced.stderr)
        self.assertNotIn("units", traced.stderr)
        self.assertIn("Ran 2 tests", traced.stderr)

    def test_the_jobs_environment_variable_sets_the_worker_count(self) -> None:
        """Guard: red if GUARD_TEST_JOBS=1 stops selecting the serial path."""
        result = self.run_runner(self.SUITE, env={**os.environ, "GUARD_TEST_JOBS": "1"})
        self.assertNotIn("units", result.stderr)
        self.assertEqual(self.ran(result), 29)

    def test_the_worker_pool_runs_exactly_as_many_units_at_once_as_jobs(self) -> None:
        """Guard: red if the pool is narrower or wider than the job count (`ThreadPoolExecutor(jobs)`)."""
        for jobs in (2, 3):
            live = peak = 0
            lock = threading.Lock()

            def observe(ids, start, top, scratch, number, failfast=False):
                nonlocal live, peak
                with lock:
                    live += 1
                    peak = max(peak, live)
                time.sleep(0.3)
                with lock:
                    live -= 1
                return {"label": "m.C", "report": {"run": len(ids), "skipped": 0, "skips": 0},
                        "code": 0, "seconds": 0.3, "stdout": "", "output": ""}

            with tempfile.TemporaryDirectory() as suite:
                for n in range(8):
                    Path(suite, f"test_pool{jobs}_{n}.py").write_text(_module("m", {"C": 1}), encoding="utf-8")
                opts, _ = run_guard_tests._parse(["-s", suite])
                with mock.patch.object(run_guard_tests, "_run_unit", observe), mock.patch("sys.stderr", new_callable=io.StringIO):
                    self.assertEqual(run_guard_tests._run_parallel(opts, jobs), 0)
            self.assertEqual(peak, jobs)

    def test_the_job_count_is_at_least_one_whatever_its_source(self) -> None:
        """Guard: red if either `max(1, ...)` in `_jobs` is dropped, so zero or negative jobs reach the pool."""
        flagged = run_guard_tests._parse(["--jobs", "0"])[0]
        negative = run_guard_tests._parse(["--jobs", "-4"])[0]
        no_flag = run_guard_tests._parse([])[0]
        self.assertEqual((run_guard_tests._jobs(flagged), run_guard_tests._jobs(negative)), (1, 1))
        for value in ("0", "-3"):
            with mock.patch.dict(os.environ, {"GUARD_TEST_JOBS": value}), mock.patch.object(os, "cpu_count", lambda: 8):
                self.assertEqual(run_guard_tests._jobs(no_flag), 1)

    def test_a_unit_reads_the_last_result_line_it_printed(self) -> None:
        """Guard: red if the result line is read first-to-last, so an earlier line a test printed wins over the unit's own."""
        stderr = ('GUARD_TEST_UNIT {"run": 99, "skipped": 0, "skips": 0}\n'
                  'noise\n'
                  'GUARD_TEST_UNIT {"run": 2, "skipped": 0, "skips": 0}\n'
                  'trailing noise\n')

        def done(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="", stderr=stderr)

        with tempfile.TemporaryDirectory() as scratch, mock.patch.object(subprocess, "run", done):
            result = run_guard_tests._run_unit(["m.C.t1", "m.C.t2"], "start", None, Path(scratch), 1)
        self.assertEqual(result["report"], {"run": 2, "skipped": 0, "skips": 0})

    def test_an_interrupt_stops_queued_units_and_kills_running_ones(self) -> None:
        """Guard: red if Ctrl-C lets every queued unit start (no `cancel_futures`) or waits for running units (no reap)."""
        with tempfile.TemporaryDirectory() as suite, tempfile.TemporaryDirectory() as marks:
            body = "open(os.path.join(os.environ['MARKS'], self.id()), 'w').close(); __import__('time').sleep(6)"
            for n in range(6):
                Path(suite, f"test_slow{n}.py").write_text(_module("s", {"S": 1}, body=body), encoding="utf-8")
            proc = subprocess.Popen([sys.executable, str(RUNNER), "-s", suite, "-p", "test_*.py", "--jobs", "2"],
                                    env={**os.environ, "MARKS": marks}, stderr=subprocess.PIPE, text=True, start_new_session=True,
                                    preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))  # a launcher that ignores SIGINT would be inherited, and Python then installs no KeyboardInterrupt handler
            deadline = time.monotonic() + 30
            while len(os.listdir(marks)) < 2 and time.monotonic() < deadline:
                time.sleep(0.05)
            began = time.monotonic()
            proc.send_signal(signal.SIGINT)  # the runner alone, not its group: running units must be killed by the runner
            _, err = proc.communicate(timeout=30)
            elapsed = time.monotonic() - began
            started = len(os.listdir(marks))
        self.assertEqual(proc.returncode, 130, err)
        self.assertIn("interrupted", err)
        self.assertEqual(started, 2)
        self.assertLess(elapsed, 4)


    def test_failfast_stays_parallel_and_stops_each_unit_at_its_first_failure(self) -> None:
        """Guard: red if `-f` falls to the serial path or is not handed to the units."""
        files = {"test_bad.py": _module("b", {"Bad": 5}, body="self.fail('boom-marker')"), "test_ok.py": _module("o", {"O": 2})}
        plain = self.run_runner(files, "--jobs", "2")
        failfast = self.run_runner(files, "--jobs", "2", "-f")
        self.assertEqual((plain.returncode, failfast.returncode), (1, 1), failfast.stderr)
        self.assertIn("units", failfast.stderr)
        self.assertEqual(plain.stderr.count("AssertionError: boom-marker"), 5)
        self.assertEqual(failfast.stderr.count("AssertionError: boom-marker"), 1)

    def test_failfast_cancels_pending_units_only_after_a_failure_under_the_flag(self) -> None:
        """Guard: red if a pass cancelled pending units, if a failure cancelled them without `-f`, or if a cancelled run reported a count mismatch."""
        slow = "__import__('time').sleep(0.6)"
        pending = {f"test_p{i}.py": _module(f"p{i}", {"P": 1}, body=slow) for i in range(7)}
        files = {"test_a_bad.py": _module("b", {"Bad": 1}, body="self.fail('boom-marker')"), **pending}
        failfast = self.run_runner(files, "--jobs", "2", "-f")
        plain = self.run_runner(files, "--jobs", "2")
        passing = self.run_runner(pending, "--jobs", "2", "-f")
        self.assertEqual(plain.stderr.count("ok   "), 7, plain.stderr)
        self.assertEqual(passing.stderr.count("ok   "), 7, passing.stderr)
        self.assertLess(failfast.stderr.count("ok   "), 7, failfast.stderr)
        self.assertNotIn("units ran", failfast.stderr)
        self.assertNotIn("CancelledError", failfast.stderr)  # a cancelled unit is skipped, never read for a result

    def test_a_serial_failfast_run_stops_at_the_first_failure(self) -> None:
        """Guard: red if the serial path drops `-f`."""
        result = self.run_runner({"test_bad.py": _module("b", {"Bad": 3}, body="self.fail('boom-marker')")}, "--jobs", "1", "-f")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr.count("AssertionError: boom-marker"), 1)

    def test_a_failfast_unit_command_carries_the_flag_only_when_asked(self) -> None:
        """Guard: red if the flag stops reaching the unit's own command line."""
        with tempfile.TemporaryDirectory() as scratch, mock.patch.object(run_guard_tests.subprocess, "run") as run:
            run.return_value = mock.Mock(stderr="", stdout="", returncode=0)
            run_guard_tests._run_unit(["m.C.t"], "s", None, Path(scratch), 0, True)
            run_guard_tests._run_unit(["m.C.t"], "s", None, Path(scratch), 1)
        self.assertIn("-f", run.call_args_list[0].args[0])
        self.assertNotIn("-f", run.call_args_list[1].args[0])


if __name__ == "__main__":
    unittest.main()
