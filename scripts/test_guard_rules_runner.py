"""Tests for scripts/guard_rules.py's module-scope runs: the trusted parallel runner, the on-demand baseline and the two-sided red check."""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard_rules  # noqa: E402
from _git_env import clean_git_env  # noqa: E402
from test_guard_rules import GUARD, RepoCase  # noqa: E402

GATE = "def gate(x):\n    if x < 0:\n        raise ValueError(x)\n    return x\n\n\ndef entry(x):\n    return gate(x)\n"
HEADER = "import os\nimport unittest\n\nimport guard\n\n\nclass T(unittest.TestCase):\n"
CATCHES = HEADER + "    def test_entry(self):\n        self.assertRaises(ValueError, guard.entry, -1)\n"
BLIND = HEADER + "    def test_entry(self):\n        self.assertEqual(guard.entry(1), 1)\n"
# Order-dependent: a state a first test leaves behind is what lets the second one see the neutered rule.
FIRST_THEN_CATCHES = (
    HEADER
    + "    def test_a_first(self):\n        os.environ['GUARD_SEEN'] = '1'\n        self.assertEqual(guard.entry(1), 1)\n\n"
    + "    def test_b_second(self):\n        if os.environ.get('GUARD_SEEN'):\n            self.assertRaises(ValueError, guard.entry, -1)\n"
)
NEEDS_THE_FIRST = (
    HEADER
    + "    def test_a_first(self):\n        os.environ['GUARD_SEEN'] = '1'\n        self.assertEqual(guard.entry(1), 1)\n\n"
    + "    def test_b_second(self):\n        self.assertEqual(os.environ.get('GUARD_SEEN'), '1')\n        self.assertRaises(ValueError, guard.entry, -1)\n"
)
IF_LINE = "scripts/guard.py:2 test"


class Spied(RepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.commands: list[list[str]] = []
        self.modules_calls: list[object] = []
        real_run, real_modules = guard_rules._run, guard_rules.run_modules

        def run(cmd, cwd, timeout, sandbox=None, group=False):
            self.commands.append(cmd)
            return real_run(cmd, cwd, timeout, sandbox, group)

        def modules(work, file, source, rule, mods, timeout, sandbox=None):
            self.modules_calls.append(rule)
            return real_modules(work, file, source, rule, mods, timeout, sandbox)

        for name, spy in (("_run", run), ("run_modules", modules)):
            patcher = mock.patch.object(guard_rules, name, spy)
            patcher.start()
            self.addCleanup(patcher.stop)

    def pair(self, tests: str, guard: str = GATE) -> None:
        self.write("scripts/guard.py", guard)
        self.write("scripts/test_guard.py", tests)
        self.commit("fixtures")

    def if_rule(self, out: str) -> str:
        return next(ln for ln in out.splitlines() if ln.startswith(IF_LINE) and "-> False" in ln)

    def baselines(self) -> int:
        return sum(rule is None for rule in self.modules_calls)


class OnDemandBaselineTests(Spied):
    def test_a_red_that_fails_alone_neutered_needs_no_full_baseline(self):
        """Guard: red if every module-scope red still ran the full baseline."""
        self.pair(CATCHES)
        code, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertIn(": red", self.if_rule(out), out)
        self.assertEqual(self.baselines(), 0)

    def test_an_order_dependent_red_runs_the_full_baseline_once_and_stands(self):
        """Guard: red if a red that does not fail alone were dropped, or the baseline ran per rule."""
        self.pair(FIRST_THEN_CATCHES)
        code, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertIn(": red", self.if_rule(out), out)
        self.assertEqual(self.baselines(), 1)

    def test_a_red_whose_test_fails_alone_unneutered_falls_back_to_the_full_baseline(self):
        """Guard: red if a test that fails alone unneutered still counted as isolated."""
        self.pair(NEEDS_THE_FIRST)
        code, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertIn(": red", self.if_rule(out), out)
        self.assertEqual(self.baselines(), 1)

    def test_the_unparse_round_trip_failing_its_tests_is_refused_not_reported_red(self):
        """Guard: red if the two-sided check is removed, so every rule reads red over a suite the round trip breaks."""
        text = "# the round trip keeps no comment\n" + GATE
        self.write("scripts/guard.py", text)
        self.write(
            "scripts/test_guard.py",
            HEADER + "    def test_entry(self):\n        from pathlib import Path\n"
            f"        self.assertEqual(Path(guard.__file__).read_text(), {text!r})\n"
            "        self.assertRaises(ValueError, guard.entry, -1)\n",
        )
        self.commit("a test that reads the guard's own text")
        code, out, err = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 2, out)
        self.assertIn("baseline not green", err)
        self.assertIn("unparse round trip fails", err)
        self.assertNotIn("unmodified file too", err)
        self.assertNotIn(": red", out)

    def test_a_class_scoped_selection_still_blames_the_round_trip(self):
        """Guard: red if a `--tests module.Class` baseline failure was blamed on the suite because the verbatim run matched no tests."""
        text = "# the round trip keeps no comment\n" + GATE
        self.write("scripts/guard.py", text)
        self.write(
            "scripts/test_guard.py",
            HEADER + "    def test_entry(self):\n        from pathlib import Path\n"
            f"        self.assertEqual(Path(guard.__file__).read_text(), {text!r})\n",
        )
        self.commit("a test that reads the guard's own text")
        code, _, err = self.run_cli("--all", "scripts/guard.py", "--tests", "test_guard.T")
        self.assertEqual(code, 2)
        self.assertIn("unparse round trip fails", err)

    def test_a_timed_out_or_empty_verbatim_run_says_so(self):
        """Guard: red if a verbatim run that timed out read as a plain test failure."""
        self.pair(CATCHES + "\n    def test_broken(self):\n        self.fail('x')\n")
        with mock.patch.object(guard_rules, "run_unmodified", return_value=guard_rules._verdict("timeout")):
            code, _, err = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 2)
        self.assertIn("also timed out", err)
        with mock.patch.object(guard_rules, "run_unmodified", return_value=guard_rules._verdict("pass", code=0, complete=False)):
            code, _, err = self.run_cli("--all", "scripts/guard.py")
        self.assertIn("no usable result", err)
        with mock.patch.object(guard_rules, "run_unmodified", return_value=guard_rules._verdict("noimport")):
            code, _, err = self.run_cli("--all", "scripts/guard.py")
        self.assertIn("does not import even unmodified", err)

    def test_the_diagnosis_run_gets_the_run_timeout_the_sandbox_and_the_baselines_shape(self):
        """Guard: red if `baseline_error` stopped passing the run's timeout, sandbox or serial choice to the unmodified-file run."""
        self.pair(NEEDS_THE_FIRST + "\n    def test_c_broken(self):\n        self.fail('x')\n")
        calls: list[tuple] = []
        real = guard_rules.run_unmodified

        def spy(*args):
            calls.append(args)
            return real(*args)

        with mock.patch.object(guard_rules, "run_unmodified", spy):
            self.run_cli("--all", "scripts/guard.py", "--timeout", "77")
            self.run_cli("--all", "scripts/guard.py", "--tests", "test_guard", "--timeout", "77")
            self.run_cli("--all", "scripts/guard.py", "--tests", "test_guard.T", "--timeout", "77")
        self.assertTrue(all(a[0] != self.root and a[0].resolve().parent != self.root for a in calls), [a[0] for a in calls])
        self.assertEqual(
            [(a[3], a[4], a[5] is not None, a[6]) for a in calls],
            [(["test_guard"], 77, True, False), (["test_guard"], 77, True, True), (["test_guard.T"], 77, True, True)],
        )

    def test_every_run_gets_the_run_timeout_and_the_modules_directory(self):
        """Guard: red if a parallel or serial run lost the per-run timeout or ran outside the module's own directory."""
        self.pair(CATCHES)
        seen: list[tuple[object, object]] = []
        real = guard_rules._run

        def spy(cmd, cwd, timeout, sandbox=None, group=False):
            seen.append((cwd, timeout))
            return real(cmd, cwd, timeout, sandbox, group)

        with mock.patch.object(guard_rules, "_run", spy):
            self.run_cli("--all", "--no-hints", "scripts/guard.py", "--timeout", "77")
            self.run_cli("--all", "scripts/guard.py", "--tests", "test_guard", "--timeout", "77")
        self.assertGreater(len(seen), 4)
        self.assertEqual({timeout for _, timeout in seen}, {77})
        self.assertTrue(all(Path(str(cwd)).name == "scripts" and Path(str(cwd)).parent.name != "scripts" for cwd, _ in seen), seen)

    def test_every_selected_test_module_runs_on_both_paths(self):
        """Guard: red if a run kept only the first of several test modules, so a rule only a later module catches read as green."""
        self.write("scripts/guard.py", GATE)
        self.write("scripts/test_a_blind.py", HEADER.replace("import guard", "import guard  # noqa") + "    def test_blind(self):\n        self.assertEqual(guard.entry(1), 1)\n")
        self.write("scripts/test_guard.py", CATCHES)
        self.commit("the catching test is the second module")
        _, parallel, _ = self.run_cli("--all", "--no-hints", "--no-cache", "scripts/guard.py")
        _, serial, _ = self.run_cli("--all", "scripts/guard.py", "--tests", "test_a_blind", "test_guard")
        self.assertIn(": red", self.if_rule(parallel), parallel)
        self.assertIn(": red", self.if_rule(serial), serial)

    def test_the_diagnosis_runs_every_selected_module_not_just_the_first(self):
        """Guard: red if the unmodified-file diagnosis kept only the first selected module, so a broken second module read as a round-trip failure."""
        self.write("scripts/guard.py", GATE)
        self.write("scripts/test_a_ok.py", HEADER + "    def test_ok(self):\n        self.assertEqual(guard.entry(1), 1)\n")
        self.write("scripts/test_guard.py", CATCHES + "\n    def test_broken(self):\n        self.fail('x')\n")
        self.commit("only the second module is broken")
        for args in (["--no-hints"], ["--tests", "test_a_ok", "test_guard"]):
            code, _, err = self.run_cli("--all", "scripts/guard.py", *args)
            self.assertEqual(code, 2, args)
            self.assertIn("on the unmodified file too", err, args)

    def test_a_broken_suite_is_refused_when_a_red_cannot_be_isolated(self):
        """Guard: red if a failing full baseline stopped refusing a red it could not isolate."""
        self.pair(NEEDS_THE_FIRST + "\n    def test_c_broken(self):\n        self.fail('x')\n")
        code, _, err = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 2)
        self.assertIn("baseline not green", err)

    def test_a_green_needs_no_baseline(self):
        """Guard: red if a green rule paid for the full baseline."""
        self.pair(BLIND)
        code, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 1, out)
        self.assertIn(": green", self.if_rule(out), out)
        self.assertEqual(self.baselines(), 0)

    def test_no_single_module_timing_run_precedes_the_rules(self):
        """Guard: red if the separate unneutered timing pass came back."""
        self.pair(CATCHES)
        self.run_cli("--all", "scripts/guard.py")
        unittest_tails = [cmd[cmd.index("-f") + 1 :] for cmd in self.commands if "unittest" in cmd]
        self.assertEqual([tail for tail in unittest_tails if any("." not in name for name in tail)], [])

    def test_a_module_that_imports_neither_way_is_refused_not_manual(self):
        """Guard: red if an unneutered import failure still read as `manual` on every rule."""
        self.pair(
            BLIND,
            "from pathlib import Path\n\nassert 'MARK-' + 'COMMENT' in Path(__file__).read_text()  # MARK-COMMENT\n\n" + GATE,
        )
        code, out, err = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 2, out)
        self.assertIn("baseline not green", err)
        self.assertNotIn("manual", out)

    def test_explicit_tests_keep_the_serial_run_off_the_runner(self):
        """Guard: red if `--tests` moved onto the runner."""
        self.pair(CATCHES)
        code, out, _ = self.run_cli("--all", "--no-hints", "scripts/guard.py", "--tests", "test_guard")
        self.assertIn(": red", self.if_rule(out), out)
        self.assertEqual(self.modules_calls, [])
        self.assertFalse([cmd for cmd in self.commands if str(guard_rules.RUNNER) in cmd])


class TrustedRunnerTests(Spied):
    def test_the_runner_is_the_copy_beside_guard_rules_not_the_worktrees(self):
        """Guard: red if the worktree's own runner could decide a verdict."""
        self.write("scripts/run_guard_tests.py", "import sys\nsys.exit(1)\n")
        self.pair(BLIND)
        code, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertIn(": green", self.if_rule(out), out)
        runner_commands = [cmd for cmd in self.commands if str(guard_rules.RUNNER) in cmd]
        self.assertTrue(runner_commands)
        self.assertTrue(all(cmd[cmd.index("-s") - 1] == str(guard_rules.RUNNER) and "-f" in cmd for cmd in runner_commands))

    def test_the_runner_is_part_of_the_cache_key(self):
        """Guard: red if a stored red could outlive a change to the runner."""
        self.assertIn("run_guard_tests.py", guard_rules.TOOL_FILES)
        blobs = guard_rules.tool_blobs()
        moved = {**blobs, "run_guard_tests.py": "0" * 40}
        key = {"head": "h", "base": "b", "file": "f", "file_blob": "x", "lines": None, "tests": ["t"], "test_blobs": {}}
        self.assertNotEqual(guard_rules.cache_key(tool=blobs, **key), guard_rules.cache_key(tool=moved, **key))

    def test_a_module_written_outside_the_worktree_is_refused(self):
        """Guard: red if the runner path wrote anywhere but inside the throwaway worktree."""
        with tempfile.TemporaryDirectory() as outside, self.assertRaises(guard_rules.Refused):
            guard_rules.run_modules(Path(outside) / "wt", str(Path(outside) / "guard.py"), GUARD, None, ["test_guard"], 30)


class ExplicitTestsBaselineTests(Spied):
    def test_explicit_tests_refuse_a_broken_suite_up_front(self):
        """Guard: red if `--tests` lost its up-front baseline, so a broken suite reported every rule red and exited 0."""
        self.pair(CATCHES + "\n    def test_broken(self):\n        self.fail('x')\n")
        code, out, err = self.run_cli("--all", "--no-hints", "scripts/guard.py", "--tests", "test_guard")
        self.assertEqual(code, 2, out)
        self.assertIn("baseline not green", err)
        self.assertNotIn(": red", out)


SECRETS = {
    "GITHUB_TOKEN": "ghp-fake-token",
    "GH_TOKEN": "gh-fake-token",
    "ANTHROPIC_API_KEY": "sk-fake-key",
    "HTTPS_PROXY": "http://fake-proxy.invalid",
}


class CredentialScrubTests(RepoCase):
    """The PR-head code a run executes (import and tests, serial and parallel) never sees the merger's credentials."""

    def probe(self, seen: Path) -> tuple[str, str]:
        """A guard that records at import, and tests that record at run time, every secret name they can see."""
        record = (
            f"import os\nwith open({str(seen)!r}, 'a') as fh:\n"
            f"    fh.write(repr({{k: os.environ[k] for k in {sorted(SECRETS)!r} if k in os.environ}}) + '\\n')\n"
        )
        return GATE + record, record + "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_entry(self):\n        self.assertTrue(True)\n"

    def seen_by(self, *argv: str) -> list[str]:
        seen = Path(tempfile.mkdtemp(prefix="gr-seen-")) / "seen"
        self.addCleanup(__import__("shutil").rmtree, seen.parent, True)
        guard, tests = self.probe(seen)
        self.write("scripts/guard.py", guard)
        self.write("scripts/test_guard.py", "import guard  # noqa: F401\n" + tests)
        self.commit("probes")
        with mock.patch.dict(os.environ, SECRETS):
            code, out, err = self.run_cli("--all", "--no-hints", "scripts/guard.py", *argv)
        self.assertIn(code, (0, 1), out + err)
        lines = seen.read_text(encoding="utf-8").splitlines()
        self.assertGreater(len(lines), 2)  # imports and test runs both reported, not an unreachable probe
        return lines

    def test_the_serial_path_scrubs_credentials(self):
        """Guard: red if `_run` gave the serial import or unittest run `os.environ` instead of `sandbox_env`."""
        self.assertEqual(set(self.seen_by("--tests", "test_guard")), {"{}"})

    def test_the_parallel_path_scrubs_credentials(self):
        """Guard: red if the parallel runner (and so its units) ran under `os.environ` instead of `sandbox_env`."""
        self.assertEqual(set(self.seen_by()), {"{}"})

    def test_the_probe_sees_a_credential_that_is_not_scrubbed(self):
        """Guard: red if the probe could not observe a leak, so the two tests above passed vacuously."""
        with mock.patch.object(guard_rules, "sandbox_env", lambda home, cfg: {**os.environ, "HOME": str(home)}):
            lines = self.seen_by("--tests", "test_guard")
        self.assertTrue(any("ghp-fake-token" in ln for ln in lines))


TWO_GATES = (
    "def gate(x):\n    if x < 0:\n        raise ValueError(x)\n    return x\n\n\n"
    "def gate_b(x):\n    if x > 5:\n        raise ValueError(x)\n    return x\n\n\n"
    "def entry(x):\n    gate(x)\n    return gate_b(x)\n"
)
TWO_NEED_THE_FIRST = (
    HEADER
    + "    def test_a_first(self):\n        os.environ['GUARD_SEEN'] = '1'\n        self.assertEqual(guard.entry(2), 2)\n\n"
    + "    def test_b_second(self):\n        if os.environ.get('GUARD_SEEN'):\n"
    + "            self.assertRaises(ValueError, guard.entry, -1)\n            self.assertRaises(ValueError, guard.entry, 9)\n"
)


class FullBaselineScopeTests(Spied):
    def test_the_full_baseline_runs_every_chosen_test(self):
        """Guard: red if the full baseline ran only some of the chosen tests, so an order-dependent red stood on a partial suite."""
        self.write("scripts/test_guard_b.py", BLIND)
        self.pair(TWO_NEED_THE_FIRST, TWO_GATES)
        seen: list[list[str]] = []
        real_rule, real_modules = guard_rules.run_rule, guard_rules.run_modules

        def spy(real):
            def run(work, file, source, rule, tests, timeout, sandbox=None):
                if rule is None and len(tests) > 1:
                    seen.append(list(tests))
                return real(work, file, source, rule, tests, timeout, sandbox)

            return run

        with mock.patch.object(guard_rules, "run_rule", spy(real_rule)), mock.patch.object(guard_rules, "run_modules", spy(real_modules)):
            self.run_cli("--all", "--no-hints", "scripts/guard.py", "--tests", "test_guard", "test_guard_b")
        self.assertEqual(seen, [["test_guard", "test_guard_b"]])


class PinnedModuleScopeTests(Spied):
    def test_the_full_baseline_runs_once_however_many_reds_need_it(self):
        """Guard: red if the full baseline ran again for each red that fails only after another test."""
        self.pair(TWO_NEED_THE_FIRST, TWO_GATES)
        code, out, _ = self.run_cli("--all", "--no-hints", "--no-cache", "scripts/guard.py")
        reds = [ln for ln in out.splitlines() if ln.startswith("scripts/guard.py") and ln.endswith(": red") and "if test" in ln]
        self.assertGreaterEqual(len(reds), 2, out)
        self.assertEqual(self.baselines(), 1)

    def test_module_scope_runs_every_test_module(self):
        """Guard: red if a module-scope run covered only the first test module, so a rule only a later module catches read green."""
        work = Path(tempfile.mkdtemp(prefix="gr-work-"))
        self.addCleanup(__import__("shutil").rmtree, work, True)
        (work / "scripts").mkdir()
        (work / "scripts" / "test_blind.py").write_text(BLIND, encoding="utf-8")
        (work / "scripts" / "test_catches.py").write_text(CATCHES, encoding="utf-8")
        rule = next(r for r in guard_rules.enumerate_rules(GATE, None) if not r.manual)
        for modules in (["test_blind", "test_catches"], ["test_catches", "test_blind"]):
            self.assertEqual(guard_rules.run_modules(work, "scripts/guard.py", GATE, rule, modules, 60), "red", modules)
        self.assertEqual(guard_rules.run_modules(work, "scripts/guard.py", GATE, rule, ["test_blind"], 60), "green")

    def test_serial_run_with_several_modules_stops_at_the_first_failure(self):
        """Guard: red if the serial `unittest` run lost `-f`, so later modules kept running after a failure."""
        work = Path(tempfile.mkdtemp(prefix="gr-work-"))
        self.addCleanup(__import__("shutil").rmtree, work, True)
        marker = work / "second-ran"
        (work / "scripts").mkdir()
        (work / "scripts" / "test_first.py").write_text(CATCHES, encoding="utf-8")
        (work / "scripts" / "test_second.py").write_text(
            HEADER + f"    def test_entry(self):\n        open({str(marker)!r}, 'w').close()\n", encoding="utf-8"
        )
        rule = next(r for r in guard_rules.enumerate_rules(GATE, None) if not r.manual)
        verdict = guard_rules.run_rule(work, "scripts/guard.py", GATE, rule, ["test_first", "test_second"], 60)
        self.assertEqual(verdict, "red")
        self.assertFalse(marker.exists())


class InterruptTests(RepoCase):
    """An interrupt of the helper's process group stops the runner and its units, which live in a session of their own."""

    def start(self) -> tuple[subprocess.Popen[bytes], Path]:
        pid_file = Path(tempfile.mkdtemp(prefix="gr-pid-")) / "pid"
        self.addCleanup(__import__("shutil").rmtree, pid_file.parent, True)
        # Only a runner unit carries the run tag, so the serial class run passes quickly and the module-scope run is the one that hangs.
        sleeper = (
            HEADER
            + "    def test_entry(self):\n        self.assertEqual(guard.entry(1), 1)\n"
            + "        if os.environ.get('GUARD_TEST_RUN_TAG'):\n"
            + f"            open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n            import time\n            time.sleep(120)\n"
        )
        self.write("scripts/guard.py", GATE)
        self.write("scripts/test_guard.py", sleeper)
        self.commit("sleeper")
        helper = subprocess.Popen(
            [sys.executable, str(Path(guard_rules.__file__)), "--all", "--no-hints", "scripts/guard.py"],
            cwd=self.root, env=clean_git_env(), start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        self.addCleanup(self.reap, helper.pid)
        for _ in range(300):
            if pid_file.exists() and pid_file.read_text():
                return helper, pid_file
            time.sleep(0.1)
        self.fail("no runner unit started")

    @staticmethod
    def reap(pgid: int) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(pgid, signal.SIGKILL)

    def check(self, sig: int) -> None:
        helper, pid_file = self.start()
        unit = int(pid_file.read_text())
        self.addCleanup(RunnerVerdictTests.reap, unit)
        os.killpg(helper.pid, sig)
        _, err = helper.communicate(timeout=60)
        self.assertIn(b"KeyboardInterrupt", err)  # the interrupt propagated, not swallowed into a normal-looking failure
        listed = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=self.root, env=clean_git_env(), capture_output=True, text=True, check=True)
        self.assertEqual(listed.stdout.count("worktree "), 1, listed.stdout)  # the throwaway worktree was removed on the way out
        for _ in range(50):
            if not RunnerVerdictTests.alive(unit):
                break
            time.sleep(0.1)
        self.assertFalse(RunnerVerdictTests.alive(unit))

    def test_an_interrupt_reaps_the_runner_it_killed(self):
        """Guard: red if the runner was killed but never waited for, leaving a zombie behind an interrupted helper."""
        procs: list[subprocess.Popen[bytes]] = []
        popen = subprocess.Popen

        def recording(*args, **kwargs):
            procs.append(popen(*args, **kwargs))
            return procs[-1]

        with (
            mock.patch.object(guard_rules.subprocess, "Popen", recording),
            mock.patch.object(popen, "communicate", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            guard_rules._run_group([sys.executable, "-c", "import time; time.sleep(120)"], self.root, 60, {"PATH": os.environ["PATH"]})
        self.assertIsNotNone(procs[0].returncode)

    def test_main_restores_the_callers_sigterm_handler(self):
        """Guard: red if `main` left its SIGTERM handler installed in a process that called it as a library."""
        # A handler of its own: with the restore removed, an earlier test's leftover `_terminate` would equal both sides.
        def before(signum, frame):
            raise AssertionError("not called")

        original = signal.signal(signal.SIGTERM, before)
        self.addCleanup(signal.signal, signal.SIGTERM, original)
        self.run_cli("--list", "--all", "scripts/guard.py")
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    def test_ctrl_c_to_the_helpers_group_stops_the_units(self):
        """Guard: red if an interrupt left the runner's units running (the runner is in its own session)."""
        self.check(signal.SIGINT)

    def test_sigterm_to_the_helpers_group_stops_the_units(self):
        """Guard: red if SIGTERM killed the helper outright, without the unwind that kills the runner group."""
        self.check(signal.SIGTERM)


class RunnerVerdictTests(RepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.rule = next(r for r in guard_rules.enumerate_rules(GATE, None) if not r.manual)

    def verdict(self, tests: str, rule: guard_rules.Rule | None, timeout: int = 60) -> str:
        work = Path(tempfile.mkdtemp(prefix="gr-work-"))
        self.addCleanup(shutil.rmtree, work, True)
        (work / "scripts").mkdir()
        (work / "scripts" / "test_guard.py").write_text(tests, encoding="utf-8")
        return guard_rules.run_modules(work, "scripts/guard.py", GATE, rule, ["test_guard"], timeout)

    def test_a_run_that_ran_nothing_is_refused_at_a_rule_and_fails_the_baseline(self):
        """Guard: red if exit 5 (no tests ran) read as a pass or a green."""
        empty = "import unittest\n"
        with self.assertRaises(guard_rules.Refused):
            self.verdict(empty, self.rule)
        self.assertEqual(self.verdict(empty, None), "baseline-fail")

    def test_a_unit_that_dies_is_not_a_pass(self):
        """Guard: red if a test that kills its own process read as a pass."""
        dying = HEADER + "    def test_entry(self):\n        os._exit(0)\n"
        with self.assertRaises(guard_rules.Refused):
            self.verdict(dying, self.rule)
        self.assertEqual(self.verdict(dying, None), "baseline-fail")

    def test_an_exit_other_than_a_normal_failure_is_incomplete(self):
        """Guard: red if a usage error or kill (exit 2, -9) with a stray test id read as a complete red."""
        text = b"FAIL: test_entry (test_guard.T.test_entry)\nRan 1 test in 0.1s\n"
        self.assertTrue(guard_rules._outcome(1, b"", text).complete)
        for code in (2, 137, -9):
            self.assertFalse(guard_rules._outcome(code, b"", text).complete)
        self.assertFalse(guard_rules._outcome(1, b"", b"FAIL: test_entry (test_guard.T.test_entry)\n").complete)

    def test_a_pass_without_a_closing_line_is_not_a_baseline_pass(self):
        """Guard: red if a pass that printed no `Ran N tests` line counted as a complete baseline."""
        silent = guard_rules._verdict("pass", code=0, complete=False)
        with mock.patch.object(guard_rules, "_run_group", return_value=silent):
            self.assertEqual(self.verdict(CATCHES, None), "baseline-fail")
            with self.assertRaises(guard_rules.Refused):
                self.verdict(CATCHES, self.rule)

    def test_an_exit_5_is_never_a_verdict(self):
        """Guard: red if a runner exit 5 (nothing ran) read as a result."""
        nothing = guard_rules._outcome(5, b"Ran 0 tests in 0.0s\n", b"")
        self.assertFalse(nothing.complete)
        for line in (b"Ran 12 tests in 0.1s\n", b"Ran 1 test in 0.1s\n"):  # multi-digit counts and both plurals
            self.assertTrue(guard_rules._outcome(0, line, b"").complete, line)
        self.assertFalse(guard_rules._outcome(0, b"noise Ran 1 test in 0.1s\n", b"").complete)  # the closing line starts its line

    def test_a_timeout_kills_the_whole_process_group(self):
        """Guard: red if a test process a unit started survives the runner's timeout."""
        pid_file = Path(tempfile.mkdtemp(prefix="gr-pid-")) / "pid"
        self.addCleanup(shutil.rmtree, pid_file.parent, True)
        sleeper = (
            HEADER
            + "    def test_entry(self):\n        import subprocess, sys, time\n"
            + "        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
            + f"        open({str(pid_file)!r}, 'w').write(str(child.pid))\n        time.sleep(120)\n"
        )
        started = __import__("time").monotonic()
        popen = subprocess.Popen
        procs: list[subprocess.Popen] = []

        def recording(*args, **kwargs):
            procs.append(popen(*args, **kwargs))
            return procs[-1]

        with mock.patch.object(guard_rules.subprocess, "Popen", recording):
            self.assertEqual(self.verdict(sleeper, self.rule, timeout=6), "timeout")
        self.assertLess(__import__("time").monotonic() - started, 60)  # the kill, not the sleeper, ends the wait
        self.assertTrue(all(p.returncode is not None for p in procs))  # and the runner is reaped
        pid = int(pid_file.read_text())
        for _ in range(50):
            if not self.alive(pid):
                break
            __import__("time").sleep(0.1)
        self.assertFalse(self.alive(pid))

    def test_a_normal_run_leaves_no_test_process_behind(self):
        """Guard: red if the group kill after a normal run was removed, leaving a unit's grandchild running."""
        pid_file = Path(tempfile.mkdtemp(prefix="gr-pid-")) / "pid"
        self.addCleanup(__import__("shutil").rmtree, pid_file.parent, True)
        straggler = (
            HEADER
            + "    def test_entry(self):\n        import subprocess, sys\n"
            # Without the runner's tag the runner's own reaper cannot find the grandchild: only the group kill can.
            + "        env = {k: v for k, v in os.environ.items() if not k.startswith('GUARD_TEST')}\n"
            + "        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], env=env,\n"
            + "            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            + f"        open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
        )
        self.assertEqual(self.verdict(straggler, None), "pass")
        pid = int(pid_file.read_text())
        self.addCleanup(self.reap, pid)
        for _ in range(50):
            if not self.alive(pid):
                break
            __import__("time").sleep(0.1)
        self.assertFalse(self.alive(pid))

    @staticmethod
    def reap(pid: int) -> None:
        with __import__("contextlib").suppress(ProcessLookupError):
            os.kill(pid, 9)

    @staticmethod
    def alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        stat = Path(f"/proc/{pid}/stat")
        return not (stat.exists() and stat.read_text().rsplit(")", 1)[1].split()[0] == "Z")


class ManualImportCheckTests(RepoCase):
    def drive(self, statuses, imports_ok: bool, *extra: str):
        if not getattr(self, "_ready", False):
            self.write("scripts/guard.py", GATE)
            self.write("scripts/test_guard.py", CATCHES)
            self.commit("fixtures")
            self._ready = True
        tid = "test_guard.T.test_entry"
        manual = guard_rules._verdict("manual: neutered module does not import")

        def fake(work, file, source, rule, tests, timeout, sandbox=None):
            if rule is None:
                return guard_rules._verdict("pass", code=0, complete=True)
            return statuses(rule) and manual or guard_rules._verdict("red", tid)

        with mock.patch.object(guard_rules, "run_rule", fake), mock.patch.object(guard_rules, "run_modules", fake), mock.patch.object(
            guard_rules, "_imports", return_value=imports_ok
        ) as imports:
            code, out, err = self.run_cli("--all", "--no-hints", "--no-cache", *extra, "scripts/guard.py")
        self.imports = imports
        return code, err, imports.call_count


    def test_an_unimportable_round_trip_is_diagnosed_in_the_parallel_shape(self):
        """Guard: red if the import-check refusal asked for a serial diagnosis run instead of the parallel one."""
        with mock.patch.object(guard_rules, "run_unmodified", return_value=guard_rules._verdict("pass", code=0)) as run:
            self.drive(lambda rule: True, imports_ok=False)
        self.assertFalse(run.call_args.args[-1])
    def test_a_manual_verdict_over_a_module_that_does_not_import_is_refused(self):
        """Guard: red if the once-per-file import check were dropped for a manual verdict."""
        code, err, _ = self.drive(lambda rule: True, imports_ok=False)
        self.assertEqual(code, 2, err)

    def test_the_import_check_runs_once_per_file_and_only_for_manual_verdicts(self):
        """Guard: red if the import check ran per rule, or for a verdict that is not manual."""
        _, _, calls = self.drive(lambda rule: True, imports_ok=True)
        self.assertEqual(calls, 1)
        code, err, calls = self.drive(lambda rule: False, imports_ok=False)
        self.assertEqual((code, calls), (0, 0), err)


    def test_the_import_check_runs_under_the_runs_timeout_and_sandbox(self):
        """Guard: red if the import check of PR-head code dropped the run's `--timeout` or its sandbox."""
        self.drive(lambda rule: True, True, "--timeout", "17")
        _, timeout, sandbox = self.imports.call_args.args
        self.assertEqual(timeout, 17)
        self.assertIsInstance(sandbox, guard_rules.Sandbox)


class SerialAndParallelAgreeTests(Spied):
    def lines(self, jobs: str) -> list[str]:
        env = {"GUARD_TEST_JOBS": jobs}
        allowed = guard_rules.SANDBOX_ALLOWED_ENV + ("GUARD_TEST_JOBS",)
        with mock.patch.dict(os.environ, env), mock.patch.object(guard_rules, "SANDBOX_ALLOWED_ENV", allowed):
            _, out, _ = self.run_cli("--all", "--no-hints", "--no-cache", "scripts/guard.py")
        return [ln for ln in out.splitlines() if ln.startswith("scripts/guard.py:")]

    def test_serial_and_parallel_runs_give_the_same_verdict_for_every_rule(self):
        """Guard: red if the serial and parallel paths disagree on a red or a green."""
        self.pair(CATCHES + "\n    def test_other(self):\n        self.assertEqual(guard.entry(2), 2)\n")
        serial, parallel = self.lines("1"), self.lines("4")
        self.assertEqual(serial, parallel)
        self.assertTrue(any(": red" in ln for ln in serial), serial)
        self.assertTrue(any(": green" in ln for ln in serial), serial)


class BaselineRefusalTests(unittest.TestCase):
    def test_each_verdict_gets_its_own_exact_refusal(self):
        """Guard: red if a verdict's refusal text, its file name or its `baseline not green` prefix changed or two verdicts shared one."""
        v = guard_rules._verdict
        head = "baseline not green for scripts/g.py ("
        wanted = {
            "noimport": head + "the file does not import even unmodified, so the unparse round trip is not the cause)",
            "timeout": head + "the covering tests also timed out on the unmodified file)",
            "fail": head + "the covering tests fail, or gave no usable result, on the unmodified file too: a missing tool or a broken test, not the unparse round trip)",
            "incomplete": head + "the covering tests fail, or gave no usable result, on the unmodified file too: a missing tool or a broken test, not the unparse round trip)",
            "pass": head + "the unparse round trip fails its own tests, or the suite is flaky or near the timeout)",
        }
        got = {
            "noimport": v("noimport"),
            "timeout": v("timeout"),
            "fail": v("fail", code=1),
            "incomplete": v("pass", code=0, complete=False),
            "pass": v("pass", code=0),
        }
        for name, verdict in got.items():
            self.assertEqual(str(guard_rules.baseline_refusal("scripts/g.py", verdict)), wanted[name], name)


class VerbatimBaselineTests(unittest.TestCase):
    """`run_unmodified` tells a broken suite from a broken unparse round trip."""

    SOURCE = "# a comment the unparse round trip drops\nX = 1\n"

    def run_unmodified(self, result: guard_rules.Verdict, serial: bool, imports: bool = True):
        work = Path(tempfile.mkdtemp(prefix="gr-work-"))
        self.addCleanup(shutil.rmtree, work, True)
        (work / "scripts").mkdir()
        commands: list[tuple[list[str], bool]] = []

        sentinel = object()

        def fake(cmd, cwd, timeout, sandbox=None, group=False):
            self.assertEqual(timeout, 30)
            self.assertIs(sandbox, sentinel)
            self.assertEqual(cwd, work / "scripts")
            if "-c" in cmd:
                return guard_rules._verdict("pass" if imports else "fail", code=0 if imports else 1)
            commands.append((cmd, group))
            return result

        with mock.patch.object(guard_rules, "_run", fake):
            got = guard_rules.run_unmodified(work, "scripts/guard.py", self.SOURCE, ["test_a", "test_b"], 30, sentinel, serial)
        return got, commands, (work / "scripts" / "guard.py").read_text(encoding="utf-8")

    def test_the_parallel_baseline_is_rerun_by_the_runner_in_a_group_on_the_unchanged_text(self):
        """Guard: red if the verbatim run dropped the runner, its scope, failfast, bytecode suppression or the text's own bytes."""
        got, ((cmd, group),), written = self.run_unmodified(guard_rules._verdict("pass", code=0), serial=False)
        self.assertEqual(got, "pass")
        self.assertEqual(written, self.SOURCE)
        self.assertEqual(cmd[:4], [sys.executable, "-B", str(guard_rules.RUNNER), "-s"])
        self.assertTrue(cmd[4].endswith("scripts"))
        self.assertEqual(cmd[5:], ["-p", "test_a.py", "-p", "test_b.py", "-f"])
        self.assertTrue(group)

    def test_the_serial_baseline_is_rerun_serially_even_for_undotted_modules(self):
        """Guard: red if a serial baseline (any explicit `--tests`) was explained by a parallel run, or a class name became a file pattern."""
        _, ((cmd, group),), _ = self.run_unmodified(guard_rules._verdict("pass", code=0), serial=True)
        self.assertEqual(cmd[1:], ["-B", "-m", "unittest", "-f", "test_a", "test_b"])
        self.assertFalse(group)

    def test_a_file_that_does_not_import_is_reported_as_such_without_running_tests(self):
        """Guard: red if an unimportable file went on to a suite run or read as a round-trip failure."""
        got, commands, _ = self.run_unmodified(guard_rules._verdict("pass", code=0), serial=False, imports=False)
        self.assertEqual(got, "noimport")
        self.assertEqual(commands, [])


if __name__ == "__main__":
    unittest.main()
