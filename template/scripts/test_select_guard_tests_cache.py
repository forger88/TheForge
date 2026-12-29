"""Guard tests for the pass cache in `select_guard_tests.py`: a pass is reused only for identical content in a commit-hook or range run."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import select_guard_tests  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

SCOPED = (["test_a.py"], "static name map")
FULL = (None, "no changed files")


class ThrowawayRepo(unittest.TestCase):
    """A real git repository, so the tree id and the cache location are the real ones; the runner is counted, not run."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name, text in (("scripts/a.py", "x = 1\n"), ("other.txt", "one\n"), (".gitignore", "ignored.txt\n")):
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text(text, encoding="utf-8")
        self.git("init", "-q")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "init")
        previous = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        self.cache_dir = self.root / ".git" / "guard-tests-pass-cache"

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True, env=clean_git_env()).stdout

    def hook_env(self) -> dict[str, str]:
        return {"GIT_INDEX_FILE": str(self.root / ".git" / "index")}

    def run_main(self, select_result, *, env: dict[str, str] | None = None, codes: list[int] | None = None, files=("scripts/a.py",), pattern="test_*.py"):
        calls: list[list[str]] = []
        pending = list(codes or [])

        def fake_run(args: list[str]) -> int:
            calls.append(args)
            return pending.pop(0) if pending else 0

        out = io.StringIO()
        base = {"PATH": os.environ["PATH"], "HOME": str(self.root)}
        with (
            mock.patch.dict(os.environ, {**base, **(env or {})}, clear=True),
            mock.patch.object(select_guard_tests, "select", return_value=select_result),
            mock.patch.object(select_guard_tests, "_run", side_effect=fake_run),
            redirect_stdout(out),
        ):
            status = select_guard_tests.main(["-s", "scripts", "-p", pattern, "--", *files])
        return status, calls, out.getvalue()


class ReuseOnIdenticalContent(ThrowawayRepo):
    def test_a_second_hook_run_on_unchanged_content_reuses_the_pass(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        status, calls, out = self.run_main(SCOPED, env=self.hook_env())
        self.assertEqual((status, calls), (0, []))
        self.assertIn("reused a pass on this tree for 1 of 1 files", out)

    def test_a_second_full_run_on_unchanged_content_reuses_the_pass(self) -> None:
        self.run_main(FULL, env=self.hook_env())
        status, calls, out = self.run_main(FULL, env=self.hook_env())
        self.assertEqual((status, calls), (0, []))
        self.assertIn("reused a full-suite pass on this tree", out)

    def test_a_range_run_reads_the_cache_too(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        env = {"PRE_COMMIT_FROM_REF": "HEAD", "PRE_COMMIT_TO_REF": "HEAD"}
        self.assertEqual(self.run_main(SCOPED, env=env)[1], [])

    def test_a_one_byte_change_to_a_tracked_file_outside_the_scripts_directory_runs_the_tests(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        (self.root / "other.txt").write_text("onf\n", encoding="utf-8")
        self.assertEqual(len(self.run_main(SCOPED, env=self.hook_env())[1]), 1)

    def test_a_new_untracked_file_runs_the_tests(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        (self.root / "new.txt").write_text("x", encoding="utf-8")
        self.assertEqual(len(self.run_main(SCOPED, env=self.hook_env())[1]), 1)

    def test_a_change_to_an_ignored_file_does_not_run_the_tests(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        (self.root / "ignored.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.run_main(SCOPED, env=self.hook_env())[1], [])

    def test_a_different_test_file_runs_the_tests(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        self.assertEqual(len(self.run_main((["test_b.py"], "r"), env=self.hook_env())[1]), 1)

    def test_a_different_scripts_directory_runs_the_tests(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        out = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"PATH": os.environ["PATH"], **self.hook_env()}, clear=True),
            mock.patch.object(select_guard_tests, "select", return_value=SCOPED),
            mock.patch.object(select_guard_tests, "_run", return_value=0) as run,
            redirect_stdout(out),
        ):
            select_guard_tests.main(["-s", "elsewhere", "-p", "test_*.py", "--", "scripts/a.py"])
        self.assertEqual(run.call_count, 1)

    def test_the_commits_own_index_is_untouched_and_the_tree_stays_clean(self) -> None:
        (self.root / "untracked.txt").write_text("u", encoding="utf-8")
        index = self.root / ".git" / "index"
        before, status_before = index.read_bytes(), self.git("status", "--porcelain")
        self.run_main(SCOPED, env=self.hook_env())
        self.assertEqual((index.read_bytes(), self.git("status", "--porcelain")), (before, status_before))
        self.assertEqual(list(self.root.glob("*guard*")), [])
        self.assertTrue(any(self.cache_dir.glob("*.json")))


class RacyIndexEntries(ThrowawayRepo):
    """An edit that keeps size and mtime, made in the same tick as the last index write, must still change the tree id."""

    def _stage_then_same_size_edit(self) -> tuple[str, Path]:
        self.git("config", "core.trustctime", "false")
        path = self.root / "other.txt"
        fixed = 1_700_000_000_000_000_000
        os.utime(path, ns=(fixed, fixed))
        self.git("add", "other.txt")
        index = self.root / ".git" / "index"
        before = select_guard_tests.tree_id()
        path.write_text("two\n", encoding="utf-8")
        os.utime(path, ns=(fixed, fixed))
        os.utime(index, ns=(fixed, fixed))
        return before, path

    def test_a_same_size_edit_in_the_index_write_tick_changes_the_tree_id(self) -> None:
        before, _ = self._stage_then_same_size_edit()
        self.assertNotEqual(select_guard_tests.tree_id(), before)

    def test_a_same_size_edit_in_the_index_write_tick_does_not_reuse_a_pass(self) -> None:
        self._stage_then_same_size_edit()
        self.git("add", "other.txt")
        self.run_main(SCOPED, env=self.hook_env())
        (self.root / "other.txt").write_text("one\n", encoding="utf-8")
        fixed = 1_700_000_000_000_000_000
        os.utime(self.root / "other.txt", ns=(fixed, fixed))
        os.utime(self.root / ".git" / "index", ns=(fixed, fixed))
        self.assertEqual(len(self.run_main(SCOPED, env=self.hook_env())[1]), 1)

    def test_a_pass_cannot_be_reused_when_the_index_is_rewritten_during_the_copy(self) -> None:
        before, _ = self._stage_then_same_size_edit()
        real_copy = select_guard_tests.shutil.copyfile
        index = self.root / ".git" / "index"

        def copy_then_rewrite(src, dst):
            real_copy(src, dst)
            os.utime(index, ns=(time.time_ns(), time.time_ns()))

        with mock.patch.object(select_guard_tests.shutil, "copyfile", side_effect=copy_then_rewrite):
            self.assertNotEqual(select_guard_tests.tree_id(), before)

    def test_a_failed_stamp_raises_so_the_tests_run_without_a_cache(self) -> None:
        self._stage_then_same_size_edit()
        with mock.patch.object(select_guard_tests.os, "utime", side_effect=OSError("denied")), self.assertRaises(OSError):
            select_guard_tests.tree_id()


class UnreadableTreeRunsTheTests(ThrowawayRepo):
    """A `git add -A` that fails (an uncommitted nested repository) must disable the cache, not let a stale tree id reuse a pass."""

    def test_a_failing_git_command_runs_the_tests_on_changed_content_and_says_the_cache_is_unavailable(self) -> None:
        nested = self.root / "nested"
        nested.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=nested, check=True, env=clean_git_env())
        (nested / "f.txt").write_text("one\n", encoding="utf-8")
        first = self.run_main(SCOPED, env=self.hook_env())
        (nested / "f.txt").write_text("two\n", encoding="utf-8")
        second = self.run_main(SCOPED, env=self.hook_env())
        self.assertEqual((len(first[1]), len(second[1])), (1, 1))
        self.assertIn("pass cache unavailable (CalledProcessError); running the tests", second[2])
        self.assertNotIn("reused a pass", second[2])


class OnlyPassesAreStored(ThrowawayRepo):
    def test_a_failed_run_stores_nothing_and_the_next_run_runs(self) -> None:
        status = self.run_main(SCOPED, env=self.hook_env(), codes=[1])[0]
        self.assertEqual(status, 1)
        self.assertEqual(list(self.cache_dir.glob("*.json")), [])
        self.assertEqual(len(self.run_main(SCOPED, env=self.hook_env())[1]), 1)

    def test_a_failed_scoped_run_stores_no_record_for_any_of_its_files(self) -> None:
        both = (["test_a.py", "test_b.py"], "r")
        self.run_main(both, env=self.hook_env(), codes=[1])
        calls = self.run_main(both, env=self.hook_env())[1]
        self.assertEqual(calls, [["-s", "scripts", "-p", "test_a.py", "-p", "test_b.py"]])

    def test_a_passing_scoped_run_stores_a_record_for_each_file_and_only_new_files_run_next(self) -> None:
        self.run_main((["test_a.py"], "r"), env=self.hook_env())
        calls = self.run_main((["test_a.py", "test_b.py"], "r"), env=self.hook_env())[1]
        self.assertEqual(calls, [["-s", "scripts", "-p", "test_b.py"]])

    def test_a_failed_full_run_stores_nothing(self) -> None:
        self.run_main(FULL, env=self.hook_env(), codes=[1])
        self.assertEqual(len(self.run_main(FULL, env=self.hook_env())[1]), 1)


class FullPassSatisfiesScoped(ThrowawayRepo):
    def test_a_full_pass_satisfies_a_later_scoped_run_on_the_same_tree(self) -> None:
        self.run_main(FULL, env=self.hook_env())
        self.assertEqual(self.run_main(SCOPED, env=self.hook_env())[1], [])

    def test_a_scoped_pass_never_satisfies_a_full_run(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        self.assertEqual(len(self.run_main(FULL, env=self.hook_env())[1]), 1)

    def test_a_full_pass_for_another_pattern_does_not_satisfy_a_scoped_run(self) -> None:
        self.run_main(FULL, env=self.hook_env(), pattern="test_x*.py")
        self.assertEqual(len(self.run_main(SCOPED, env=self.hook_env())[1]), 1)


class ReadOnlyWhereTheGateBacksOnTheFullSuite(ThrowawayRepo):
    def test_an_all_files_shape_never_reads_a_present_record(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        self.assertEqual(len(self.run_main(SCOPED, env={})[1]), 1)
        self.assertEqual(len(self.run_main(FULL, env={})[1]), 1)

    def test_only_one_range_variable_is_not_a_range_run(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        self.assertEqual(len(self.run_main(SCOPED, env={"PRE_COMMIT_FROM_REF": "a"})[1]), 1)

    def test_an_all_files_run_still_stores_its_pass_for_a_later_hook_run(self) -> None:
        self.run_main(SCOPED, env={})
        self.assertEqual(self.run_main(SCOPED, env=self.hook_env())[1], [])


class PassKeyMovesWithEveryInput(unittest.TestCase):
    BASE = ("t1", "scripts", "test_a.py", "2026-01-01")

    def test_each_input_changes_the_key(self) -> None:
        base = select_guard_tests.pass_key(*self.BASE)
        for index, other in enumerate(("t2", "elsewhere", "test_b.py", "2026-01-02")):
            args = list(self.BASE)
            args[index] = other
            self.assertNotEqual(select_guard_tests.pass_key(*args), base, other)
        with mock.patch.object(sys, "version", "other"):
            self.assertNotEqual(select_guard_tests.pass_key(*self.BASE), base)
        with mock.patch.object(sys, "executable", "/other/python"):
            self.assertNotEqual(select_guard_tests.pass_key(*self.BASE), base)
        self.assertIn("format", base)


class AnyCacheErrorRunsTheTests(ThrowawayRepo):
    def test_an_unwritable_cache_directory_runs_the_tests_and_keeps_the_exit_code(self) -> None:
        self.cache_dir.parent.joinpath("guard-tests-pass-cache").write_text("a file, not a directory", encoding="utf-8")
        status, calls, _ = self.run_main(SCOPED, env=self.hook_env(), codes=[0])
        self.assertEqual((status, len(calls)), (0, 1))
        status, calls, _ = self.run_main(SCOPED, env=self.hook_env(), codes=[1])
        self.assertEqual((status, len(calls)), (1, 1))

    def test_a_malformed_record_runs_the_tests(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        for record in self.cache_dir.glob("*.json"):
            record.write_text("{not json", encoding="utf-8")
        self.assertEqual(len(self.run_main(SCOPED, env=self.hook_env())[1]), 1)

    def test_a_record_whose_stored_key_differs_runs_the_tests(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        for record in self.cache_dir.glob("*.json"):
            data = json.loads(record.read_text(encoding="utf-8"))
            data["key"]["tree"] = "other"
            record.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(len(self.run_main(SCOPED, env=self.hook_env())[1]), 1)

    def test_a_record_not_marked_as_a_pass_runs_the_tests(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        for record in self.cache_dir.glob("*.json"):
            data = json.loads(record.read_text(encoding="utf-8"))
            data["pass"] = False
            record.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(len(self.run_main(SCOPED, env=self.hook_env())[1]), 1)

    def test_a_record_that_is_not_a_json_object_runs_the_tests(self) -> None:
        self.run_main(SCOPED, env=self.hook_env())
        for record in self.cache_dir.glob("*.json"):
            record.write_text("[]", encoding="utf-8")
        self.assertEqual(len(self.run_main(SCOPED, env=self.hook_env())[1]), 1)

    def test_a_git_dir_leaked_into_the_environment_does_not_redirect_the_cache(self) -> None:
        env = {**self.hook_env(), "GIT_DIR": str(self.root / "no-such-git-dir")}
        self.run_main(SCOPED, env=env)
        self.assertEqual(self.run_main(SCOPED, env=env)[1], [])

    def test_a_failing_tree_id_runs_the_tests_and_says_so(self) -> None:
        with mock.patch.object(select_guard_tests, "tree_id", side_effect=subprocess.CalledProcessError(128, "git")):
            status, calls, out = self.run_main(SCOPED, env=self.hook_env())
        self.assertEqual((status, len(calls)), (0, 1))
        self.assertIn("pass cache unavailable", out)


class RecordsAreLoadedBeforeTheTestsRun(ThrowawayRepo):
    def test_a_pass_planted_by_a_running_test_is_not_reused_in_that_run(self) -> None:
        both = (["test_a.py", "test_b.py"], "r")
        calls: list[list[str]] = []

        def planting_run(args: list[str]) -> int:
            calls.append(args)
            if len(calls) == 1:
                today = time.strftime("%Y-%m-%d", time.gmtime())
                select_guard_tests.PassCache(self.cache_dir, select_guard_tests.tree_id(), "scripts", today, True).store("test_b.py")
            return 0

        with (
            mock.patch.dict(os.environ, {"PATH": os.environ["PATH"], **self.hook_env()}, clear=True),
            mock.patch.object(select_guard_tests, "select", return_value=both),
            mock.patch.object(select_guard_tests, "_run", side_effect=planting_run),
            redirect_stdout(io.StringIO()),
        ):
            select_guard_tests.main(["-s", "scripts", "-p", "test_*.py", "--", "scripts/a.py"])
        self.assertEqual(calls, [["-s", "scripts", "-p", "test_a.py", "-p", "test_b.py"]])


class OldRecordsArePruned(ThrowawayRepo):
    def test_a_record_older_than_the_age_limit_is_removed_on_store(self) -> None:
        self.cache_dir.mkdir()
        old = self.cache_dir / "old.json"
        old.write_text("{}", encoding="utf-8")
        age = time.time() - (select_guard_tests.PASS_RECORD_MAX_AGE_DAYS + 1) * 86400
        os.utime(old, (age, age))
        fresh = self.cache_dir / "fresh.json"
        fresh.write_text("{}", encoding="utf-8")
        self.run_main(SCOPED, env=self.hook_env())
        self.assertEqual((old.exists(), fresh.exists()), (False, True))


class AgeLimitBoundary(ThrowawayRepo):
    def test_a_record_exactly_at_the_age_limit_is_kept(self) -> None:
        self.cache_dir.mkdir()
        edge = self.cache_dir / "edge.json"
        edge.write_text("{}", encoding="utf-8")
        now = 2_000_000_000.0
        at_limit = now - select_guard_tests.PASS_RECORD_MAX_AGE_DAYS * 86400
        os.utime(edge, (at_limit, at_limit))
        with mock.patch.object(select_guard_tests.time, "time", return_value=now):
            select_guard_tests.PassCache(self.cache_dir, select_guard_tests.tree_id(), "scripts", "d", True).store("test_a.py")
        self.assertTrue(edge.exists())


class ATreeEditedDuringTheRun(ThrowawayRepo):
    def test_a_pass_is_not_stored_for_a_tree_that_changed_during_the_run(self) -> None:
        """Guard: red if the store drops its comparison of the tree before and after the run."""
        edits = iter(["two\n"])

        def editing_run(args: list[str]) -> int:
            (self.root / "other.txt").write_text(next(edits, "one\n"), encoding="utf-8")
            return 0

        with mock.patch.object(select_guard_tests, "_run", side_effect=editing_run), redirect_stdout(io.StringIO()):
            with mock.patch.dict(os.environ, {"PATH": os.environ["PATH"], "HOME": str(self.root), **self.hook_env()}, clear=True), \
                    mock.patch.object(select_guard_tests, "select", return_value=SCOPED):
                select_guard_tests.main(["-s", "scripts", "-p", "test_*.py", "--", "scripts/a.py"])
        self.assertEqual(list(self.cache_dir.glob("*.json")), [])
        self.assertEqual(len(self.run_main(SCOPED, env=self.hook_env())[1]), 1)

    def test_an_unreadable_tree_after_the_run_stores_no_pass(self) -> None:
        """Guard: red if a failed read of the tree after the run still stores the pass."""
        cache = select_guard_tests.PassCache(self.cache_dir, select_guard_tests.tree_id(), "scripts", "d", True)
        with mock.patch.object(select_guard_tests, "tree_id", side_effect=subprocess.CalledProcessError(128, "git")), redirect_stdout(io.StringIO()):
            cache.store("test_a.py")
        self.assertEqual(list(self.cache_dir.glob("*.json")), [])

    def test_a_passing_scoped_run_of_several_files_reads_the_tree_twice(self) -> None:
        """Guard: red if the store re-reads the tree once per file instead of once per run."""
        with mock.patch.object(select_guard_tests, "tree_id", wraps=select_guard_tests.tree_id) as read:
            self.run_main((["test_a.py", "test_b.py", "test_c.py"], "r"), env=self.hook_env())
        self.assertEqual(read.call_count, 2)


class CacheReadable(unittest.TestCase):
    def test_the_two_allowed_shapes_only(self) -> None:
        self.assertTrue(select_guard_tests.cache_readable({"GIT_INDEX_FILE": "x"}))
        self.assertTrue(select_guard_tests.cache_readable({"PRE_COMMIT_FROM_REF": "a", "PRE_COMMIT_TO_REF": "b"}))
        self.assertFalse(select_guard_tests.cache_readable({}))
        self.assertFalse(select_guard_tests.cache_readable({"PRE_COMMIT_TO_REF": "b"}))


if __name__ == "__main__":
    unittest.main()
