"""Guard tests for `hook_timings.py`: the parser reads only pre-commit's own header lines, and a report never carries a hook's output."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hook_timings  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402
from hook_timings import HookTiming  # noqa: E402

PASSED = "first hook...............................................................Passed\n- hook id: aaa\n- duration: 0.21s\n"
FAILED = "failing hook.............................................................Failed\n- hook id: ccc\n- duration: 2s\n- exit code: 3\n"
SKIPPED = "second hook..........................................(no files to check)Skipped\n- hook id: bbb\n"
SENTINEL = "SENTINEL-HOOK-OUTPUT-7f3a"


class ParseRunOutput(unittest.TestCase):
    def test_passed_failed_and_skipped_records(self) -> None:
        got = hook_timings.parse_run_output(PASSED + "\n" + SKIPPED + FAILED)
        self.assertEqual(got, [HookTiming("aaa", "Passed", 0.21), HookTiming("bbb", "Skipped", None), HookTiming("ccc", "Failed", 2.0)])

    def test_a_duration_or_hook_id_inside_hook_output_is_not_attributed(self) -> None:
        """Guard: red if the header is read past its own lines into the hook's output."""
        noisy = PASSED + "\n- duration: 999s\n- hook id: x\n- hook id: y\n- duration: 998s\n"
        self.assertEqual(hook_timings.parse_run_output(noisy), [HookTiming("aaa", "Passed", 0.21)])

    def test_a_status_looking_line_in_hook_output_starts_no_record(self) -> None:
        """Guard: red if a status line without a hook id line after it is taken as a record."""
        noisy = PASSED + "\nfake......Passed\nsome output\n"
        self.assertEqual(hook_timings.parse_run_output(noisy), [HookTiming("aaa", "Passed", 0.21)])

    def test_a_record_at_the_very_end_with_no_header_lines(self) -> None:
        self.assertEqual(hook_timings.parse_run_output(SKIPPED.rstrip("\n")), [HookTiming("bbb", "Skipped", None)])

    def test_a_status_line_as_the_last_line_is_ignored(self) -> None:
        self.assertEqual(hook_timings.parse_run_output("lonely....Passed"), [])

    def test_a_duration_after_a_blank_line_is_not_a_header(self) -> None:
        text = "h......Passed\n- hook id: a\n\n- duration: 5s\n"
        self.assertEqual(hook_timings.parse_run_output(text), [HookTiming("a", "Passed", None)])


class LineShapes(unittest.TestCase):
    def ids(self, text: str) -> list[str]:
        return [t.hook_id for t in hook_timings.parse_run_output(text)]

    def test_three_dots_are_the_minimum_and_two_are_not_a_status_line(self) -> None:
        """Guard: red if the dot run is loosened or tightened."""
        self.assertEqual(self.ids("a...Passed\n- hook id: h\n"), ["h"])
        self.assertEqual(self.ids("a..Passed\n- hook id: h\n"), [])

    def test_the_skipped_reason_may_be_empty_or_absent(self) -> None:
        """Guard: red if the parenthesised reason becomes required or non-empty."""
        self.assertEqual(self.ids("a...()Skipped\n- hook id: h\n"), ["h"])
        self.assertEqual(self.ids("a...(no files to check)Skipped\n- hook id: h\n"), ["h"])

    def test_a_multi_character_name_and_id_are_read(self) -> None:
        self.assertEqual(self.ids("a long hook name...Passed\n- hook id: some-hook_id.v2\n"), ["some-hook_id.v2"])

    def test_durations_may_have_several_digits_and_a_fraction(self) -> None:
        """Guard: red if the integer or fractional digits are limited to one."""
        for text, seconds in (("12s", 12.0), ("0.25s", 0.25), ("3s", 3.0), ("100.125s", 100.125)):
            with self.subTest(text=text):
                got = hook_timings.parse_run_output(f"a...Passed\n- hook id: h\n- duration: {text}\n")
                self.assertEqual(got[0].seconds, seconds)

    def test_a_status_line_with_no_name_before_the_dots_is_not_a_record(self) -> None:
        """Guard: red if the name before the dots may be empty."""
        self.assertEqual(self.ids("...Passed\n- hook id: h\n"), [])

    def test_an_empty_hook_id_is_not_a_header(self) -> None:
        """Guard: red if the id may be empty."""
        self.assertEqual(self.ids("a...Passed\n- hook id: \n"), [])

    def test_a_duration_needs_digits_on_both_sides_of_the_point(self) -> None:
        """Guard: red if the integer or fractional digits may be empty, which would reach `float("")` or read a half number."""
        for text in (".5s", "1.s", "s", ".s"):
            with self.subTest(text=text):
                got = hook_timings.parse_run_output(f"a...Passed\n- hook id: h\n- duration: {text}\n")
                self.assertEqual(got, [HookTiming("h", "Passed", None)])

    def test_an_id_with_a_trailing_space_is_not_a_header(self) -> None:
        self.assertEqual(self.ids("a...Passed\n- hook id: h x\n"), [])


class RankAndOverhead(unittest.TestCase):
    TIMINGS = [HookTiming("a", "Passed", 1.0), HookTiming("s", "Skipped", None), HookTiming("b", "Passed", 3.0), HookTiming("c", "Failed", 2.0)]

    def test_slowest_first_and_skipped_last(self) -> None:
        """Guard: red if the order is ascending or skipped hooks are mixed in."""
        self.assertEqual([t.hook_id for t in hook_timings.ranked(self.TIMINGS)], ["b", "c", "a", "s"])

    def test_overhead_is_total_minus_the_sum_of_durations(self) -> None:
        self.assertAlmostEqual(hook_timings.overhead(self.TIMINGS, 10.0), 4.0)

    def test_the_report_lists_totals_overhead_and_shares(self) -> None:
        report = hook_timings.render_report(self.TIMINGS, 10.0, {"repo": "r", "head": "abc"})
        for expected in ("- repo: r", "- total wall-clock: 10.00s", "- sum of hook durations: 6.00s", "- overhead outside hooks: 4.00s", "| 1 | b | Passed | 3.00 | 30.0% |", "| 4 | s | Skipped | - | - |"):
            self.assertIn(expected, report)

    def test_the_report_has_its_table_header_and_rule(self) -> None:
        """Guard: red if the table loses its header row or separator."""
        report = hook_timings.render_report(self.TIMINGS, 10.0, {})
        self.assertIn("| Rank | Hook id | Status | Seconds | Share of total |\n|---|---|---|---|---|\n", report)

    def test_a_zero_total_does_not_divide(self) -> None:
        self.assertIn("0.0%", hook_timings.render_report([HookTiming("a", "Passed", 1.0)], 0.0, {}))

    def test_the_log_record_is_one_json_object_with_ids_statuses_and_seconds(self) -> None:
        record = json.loads(hook_timings.log_record(self.TIMINGS, 10.0, {"repo": "r"}))
        self.assertEqual(record["total"], 10.0)
        self.assertEqual(record["overhead"], 4.0)
        self.assertEqual(record["hooks"][0], {"id": "b", "status": "Passed", "seconds": 3.0})


def _fake_pre_commit(directory: Path, output: str, code: int) -> Path:
    """A stand-in `pre-commit` that prints `output`, records its argv, and exits `code`."""
    script = directory / "fake-pre-commit"
    script.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{directory}/argv'\ncat <<'EOF'\n{output}\nEOF\nexit {code}\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


class Main(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.report = self.dir / "report.md"
        self.log = self.dir / "log.jsonl"

    def run_main(self, output: str, code: int, *extra: str) -> tuple[int, str]:
        fake = _fake_pre_commit(self.dir, output, code)
        with mock.patch("sys.stdout") as out, mock.patch("sys.stderr"):
            status = hook_timings.main(["--pre-commit", str(fake), "--report", str(self.report), "--log", str(self.log), *extra])
        return status, "".join(call.args[0] for call in out.write.call_args_list)

    def test_the_command_is_a_verbose_uncoloured_run_for_the_stage_with_the_selection_passed_through(self) -> None:
        """Guard: red if --verbose is dropped (no durations) or the selection flags are lost."""
        self.run_main(PASSED, 0, "--hook-stage", "pre-push", "--from-ref", "a", "--to-ref", "b")
        argv = (self.dir / "argv").read_text().split()
        self.assertEqual(argv[:6], ["run", "--verbose", "--color", "never", "--hook-stage", "pre-push"])
        self.assertEqual(argv[6:], ["--from-ref", "a", "--to-ref", "b"])

    def test_files_are_passed_through(self) -> None:
        self.run_main(PASSED, 0, "--files", "x.py", "y.py")
        self.assertEqual((self.dir / "argv").read_text().split()[-3:], ["--files", "x.py", "y.py"])

    def test_a_lone_ref_is_a_usage_error(self) -> None:
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            hook_timings.main(["--from-ref", "a"])

    def test_a_clean_run_writes_the_report_and_one_log_line_and_exits_zero(self) -> None:
        status, out = self.run_main(PASSED, 0)
        self.assertEqual(status, 0)
        self.assertIn("| 1 | aaa | Passed | 0.21 |", self.report.read_text())
        self.assertEqual(len(self.log.read_text().splitlines()), 1)
        self.assertNotIn("- hook id: aaa", out)

    def test_a_second_run_appends_to_the_log(self) -> None:
        self.run_main(PASSED, 0)
        self.run_main(PASSED, 0)
        self.assertEqual(len(self.log.read_text().splitlines()), 2)

    def test_a_failing_run_propagates_its_exit_code_keeps_the_report_and_echoes_the_output(self) -> None:
        """Guard: red if a failed hook exits zero or its output is hidden."""
        status, out = self.run_main(FAILED, 1)
        self.assertEqual(status, 1)
        self.assertIn("ccc", self.report.read_text())
        self.assertIn("- exit code: 3", out)

    def test_hook_output_never_reaches_the_report_or_the_log(self) -> None:
        """Guard: red if any line of a hook's own output is copied into the report or the log."""
        noisy = PASSED + f"\n{SENTINEL}\n- duration: 999s\n"
        self.run_main(noisy, 0)
        self.assertNotIn(SENTINEL, self.report.read_text())
        self.assertNotIn(SENTINEL, self.log.read_text())
        self.assertNotIn("999s", self.report.read_text() + self.log.read_text())

    def test_the_default_log_sits_under_the_repository_git_dir(self) -> None:
        """Guard: red if the default log path falls back to a shared writable directory."""
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "-q", repo], check=True, env=clean_git_env())
            cwd = os.getcwd()
            os.chdir(repo)
            try:
                path = hook_timings.default_log_path()
            finally:
                os.chdir(cwd)
            self.assertEqual(path, Path(repo).resolve() / ".git" / "forge-hook-timings.jsonl")


class RunMeta(unittest.TestCase):
    def meta_in(self, directory: Path, *argv: str) -> dict[str, str]:
        cwd = os.getcwd()
        os.chdir(directory)
        try:
            return hook_timings.run_meta(hook_timings.parse_args(list(argv)))
        finally:
            os.chdir(cwd)

    def test_a_git_repository_names_its_top_level_directory_its_head_its_range_and_stage(self) -> None:
        """Guard: red if the repo name is taken from the working directory, or any key is dropped."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve() / "proj"
            (repo / "sub").mkdir(parents=True)
            env = clean_git_env()
            subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=env)
            head = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True, env=env).stdout.strip()
            meta = self.meta_in(repo / "sub", "--from-ref", "a", "--to-ref", "b", "--hook-stage", "pre-push")
        self.assertEqual(meta, {"repo": "proj", "head": head, "range": "a..b", "stage": "pre-push"})

    def test_outside_a_repository_the_head_is_unknown_and_the_range_is_the_staged_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            meta = self.meta_in(Path(tmp))
        self.assertEqual((meta["head"], meta["range"], meta["stage"]), ("unknown", "staged or --files", "pre-commit"))
        self.assertEqual(meta["repo"], Path(tmp).name)


class AsScript(unittest.TestCase):
    def test_running_the_file_runs_main_and_exits_with_pre_commit_s_status(self) -> None:
        """Guard: red if the `__main__` entry is dropped or its exit status discarded."""
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            fake = _fake_pre_commit(directory, PASSED, 4)
            done = subprocess.run([sys.executable, hook_timings.__file__, "--pre-commit", str(fake), "--log", str(directory / "l"), "--report", str(directory / "r")], capture_output=True, text=True, check=False, cwd=tmp)
            self.assertEqual(done.returncode, 4)
            self.assertTrue((directory / "r").exists())

    def test_without_log_the_default_path_is_used(self) -> None:
        """Guard: red if the default log is not written when --log is absent."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            subprocess.run(["git", "init", "-q", str(repo)], check=True, env=clean_git_env())
            fake = _fake_pre_commit(repo, PASSED, 0)
            subprocess.run([sys.executable, hook_timings.__file__, "--pre-commit", str(fake)], capture_output=True, text=True, check=True, cwd=repo)
            self.assertEqual(len((repo / ".git" / "forge-hook-timings.jsonl").read_text().splitlines()), 1)


class RealPreCommitFormat(unittest.TestCase):
    def test_the_pinned_pre_commit_output_is_still_parsed(self) -> None:
        """Guard: red if a pre-commit pin move changes the verbose format this parser reads."""
        probe = subprocess.run(["pre-commit", "--version"], capture_output=True, text=True, check=False)
        self.assertEqual(probe.returncode, 0, "pre-commit is not installed: run `pip install pre-commit==4.3.0`")
        with tempfile.TemporaryDirectory() as repo:
            env = clean_git_env()
            subprocess.run(["git", "init", "-q", repo], check=True, env=env)
            config = "repos:\n- repo: local\n  hooks:\n" + "".join(
                f"  - id: {name}\n    name: hook {name}\n    entry: sh -c 'echo out; sleep 0.05'\n    language: system\n    pass_filenames: false\n    always_run: true\n"
                for name in ("one", "two")
            )
            (Path(repo) / ".pre-commit-config.yaml").write_text(config, encoding="utf-8")
            subprocess.run(["git", "-C", repo, "add", "-A"], check=True, env=env)
            done = subprocess.run(["pre-commit", "run", "--verbose", "--color", "never", "--hook-stage", "pre-commit"], cwd=repo, capture_output=True, text=True, check=False, env=env)
        timings = hook_timings.parse_run_output(done.stdout)
        self.assertEqual([t.hook_id for t in timings], ["one", "two"])
        self.assertTrue(all(t.seconds is not None and t.seconds >= 0 for t in timings))


if __name__ == "__main__":
    unittest.main()
