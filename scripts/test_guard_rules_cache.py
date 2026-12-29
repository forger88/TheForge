"""Tests for the red-only cache, replay hints and rule fingerprints of scripts/guard_rules.py (`--cache-dir`, `--no-hints`)."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard_rules  # noqa: E402
from test_guard_rules import GUARD, TESTS, RepoCase  # noqa: E402


class CacheTests(RepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.cache = Path(tempfile.mkdtemp(prefix="gr-cache-"))
        self.addCleanup(shutil.rmtree, self.cache, True)
        self.calls: list[tuple[object, list[str]]] = []
        real = guard_rules.run_rule

        def spy(work, file, source, rule, tests, timeout, sandbox=None):
            self.calls.append((rule, list(tests)))
            return real(work, file, source, rule, tests, timeout, sandbox)

        real_modules = guard_rules.run_modules

        def modules_spy(work, file, source, rule, modules, timeout, sandbox=None):
            self.calls.append((rule, list(modules)))
            return real_modules(work, file, source, rule, modules, timeout, sandbox)

        for name, fake in (("run_rule", spy), ("run_modules", modules_spy)):
            patcher = mock.patch.object(guard_rules, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def go(self, *extra: str, cache: bool = True, hints: bool = False) -> tuple[int, str, str]:
        self.calls.clear()
        argv = ["--all", "scripts/guard.py", *extra]
        if cache:
            argv += ["--cache-dir", str(self.cache)]
        else:
            argv.append("--no-cache")
        if not hints:
            argv.append("--no-hints")
        return self.run_cli(*argv)

    def neutered_runs(self) -> int:
        return sum(1 for rule, _ in self.calls if rule is not None)

    def shift_guard(self) -> None:
        """A new head whose rules all keep their code but move down the file."""
        self.write("scripts/guard.py", GUARD.replace("import re\n", "import re\n\n\ndef unrelated():\n    return 1\n", 1))
        self.commit("unrelated function")

    def test_second_run_reuses_reds_and_runs_no_tests(self):
        code, out, _ = self.go()
        self.assertEqual(code, 0, out)
        self.assertGreater(self.neutered_runs(), 0)
        code, out, _ = self.go()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls, [])  # no rule neutered, and not even the baseline
        self.assertIn("red (cached)", out)
        self.assertRegex(out, r"guard_rules: scripts/guard\.py: \d+ of \d+ rules red from an earlier run of this copy \(head [0-9a-f]+, base .+, guard_rules [0-9a-f]+\); not re-neutered")
        self.assertRegex(out, r"\d+ red, 0 green")

    def test_records_are_read_before_any_pr_head_code_runs(self):
        seen: list[bool] = []
        real = guard_rules.report_file

        def report_file(root, work, file, lines, tests, timeout, sandbox=None, memo=None, deleted=False):
            seen.append(memo is not None and file in memo.loaded)  # loaded by run(), before this target's tests run
            return real(root, work, file, lines, tests, timeout, sandbox, memo)

        with mock.patch.object(guard_rules, "report_file", report_file):
            code, out, _ = self.go()
        self.assertEqual(code, 0, out)
        self.assertEqual(seen, [True])

    def test_every_target_is_loaded_before_the_first_target_is_reported(self):
        self.write("scripts/guard2.py", GUARD)
        self.write("scripts/test_guard2.py", TESTS.replace("guard", "guard2"))
        self.commit("second target")
        seen: list[set[str]] = []
        real = guard_rules.report_file

        def report_file(root, work, file, lines, tests, timeout, sandbox=None, memo=None, deleted=False):
            seen.append(set(memo.loaded))
            return real(root, work, file, lines, tests, timeout, sandbox, memo)

        with mock.patch.object(guard_rules, "report_file", report_file):
            self.run_cli("--all", "scripts/guard.py", "scripts/guard2.py", "--cache-dir", str(self.cache), "--no-hints")
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0], {"scripts/guard.py", "scripts/guard2.py"})

    def test_a_commit_touching_only_an_unrelated_file_replays_the_earlier_reds_not_the_cache(self):
        self.go()
        self.write("README.md", "unrelated\n")
        self.commit("unrelated file")
        code, out, _ = self.go()
        self.assertEqual(code, 0, out)
        self.assertNotIn("(cached)", out)
        self.assertGreater(self.neutered_runs(), 0)

    def test_cache_key_moves_with_each_input(self):
        base = dict(tool={"guard_rules.py": "a"}, head="h", base="b", file="f.py", file_blob="x", lines={1, 2}, tests=["t"], test_blobs={"t": "y"}, python="3.13")
        reference = guard_rules.cache_key(**base)
        changes = {
            "tool": {"guard_rules.py": "other"},
            "head": "h2",
            "base": "b2",
            "file": "g.py",
            "file_blob": "x2",
            "lines": {1, 3},
            "tests": ["t", "u"],
            "test_blobs": {"t": "y2"},
            "python": "3.14",
        }
        for name, value in changes.items():
            with self.subTest(name):
                self.assertNotEqual(guard_rules.cache_key(**{**base, name: value}), reference)
        self.assertNotEqual(guard_rules.cache_key(**{**base, "lines": None}), reference)
        self.assertEqual(guard_rules.cache_key(**{**base, "tests": ["t"], "lines": {2, 1}}), reference)

    def test_a_differing_copy_of_the_helper_does_not_read_the_first_copys_records(self):
        self.go()
        with mock.patch.object(guard_rules, "tool_blobs", return_value={"guard_rules.py": "0" * 40, "_git_env.py": "1", "_git_subprocess.py": "2"}):
            code, out, _ = self.go()
        self.assertEqual(code, 0, out)
        self.assertGreater(self.neutered_runs(), 0)
        self.assertNotIn("(cached)", out)

    def test_green_and_timeout_are_rerun_and_never_stored(self):
        self.write("scripts/test_guard.py", TESTS.replace('        self.assertTrue(guard.allow(9, "gamma-f"))\n', ""))
        self.commit("drop a case")
        code, out, _ = self.go()
        self.assertEqual(code, 1)
        first = self.neutered_runs()
        code, out, _ = self.go()
        self.assertEqual(code, 1)
        self.assertRegex(out, r"alt alternative 'gamma': green")
        self.assertGreaterEqual(self.neutered_runs(), 1)
        self.assertLess(self.neutered_runs(), first)
        stored = [rid for f in self.cache.glob("*.json") for rid in guard_rules.json.loads(f.read_text())["red"]]
        self.assertEqual(len(stored), len(set(stored)))
        self.assertFalse(any("gamma" in line for line in out.splitlines() if "(cached)" in line))
        shutil.rmtree(self.cache)
        timing_out = lambda *a, **k: "timeout" if a[3] is not None else "pass"  # noqa: E731
        with mock.patch.object(guard_rules, "run_rule", timing_out), mock.patch.object(guard_rules, "run_modules", timing_out):
            self.go()
        self.assertEqual(list(self.cache.glob("*.json")) if self.cache.exists() else [], [])

    def stored_reds(self) -> list[Path]:
        return list(self.cache.glob("*.json"))

    def test_a_file_changed_between_the_key_and_the_read_and_restored_before_the_store_stores_no_red(self):
        path = self.root / "scripts/guard.py"
        original = path.read_bytes()
        real, real_run, real_modules = guard_rules.report_file, guard_rules.run_rule, guard_rules.run_modules

        def restoring(real_call):
            def call(*args, **kwargs):
                path.write_bytes(original)  # the tree is back to the keyed content before any red is stored
                return real_call(*args, **kwargs)

            return call

        def report_file(root, work, file, lines, tests, timeout, sandbox=None, memo=None, deleted=False):
            path.write_bytes(original + b"\n# edited after the key was taken\n")
            return real(root, work, file, lines, tests, timeout, sandbox, memo)

        with (
            mock.patch.object(guard_rules, "report_file", report_file),
            mock.patch.object(guard_rules, "run_rule", restoring(real_run)),
            mock.patch.object(guard_rules, "run_modules", restoring(real_modules)),
        ):
            self.go()
        self.assertEqual(self.stored_reds(), [])

    def test_a_file_changed_after_the_read_stores_no_red(self):
        path = self.root / "scripts/guard.py"
        real_run, real_modules = guard_rules.run_rule, guard_rules.run_modules
        original = path.read_bytes()

        def editing(real_call):
            def call(*args, **kwargs):
                status = real_call(*args, **kwargs)
                path.write_bytes(original + b"\n# edited mid-run\n")
                return status

            return call

        with mock.patch.object(guard_rules, "run_rule", editing(real_run)), mock.patch.object(guard_rules, "run_modules", editing(real_modules)):
            self.go()
        path.write_bytes(original)
        self.assertEqual(self.stored_reds(), [])

    def test_an_interrupted_run_keeps_the_reds_it_finished(self):
        real = guard_rules.run_rule
        seen = []

        def interrupt(work, file, source, rule, tests, timeout, sandbox=None):
            if rule is not None:
                seen.append(rule)
                if len(seen) == 4:
                    raise KeyboardInterrupt
            return real(work, file, source, rule, tests, timeout, sandbox)

        with mock.patch.object(guard_rules, "run_rule", interrupt), self.assertRaises(KeyboardInterrupt):
            self.go()
        stored = [rid for f in self.cache.glob("*.json") for rid in guard_rules.json.loads(f.read_text())["red"]]
        self.assertGreaterEqual(len(stored), 3)
        self.go()
        self.assertLess(len({rule for rule, _ in self.calls if rule is not None}), len(guard_rules.enumerate_rules(GUARD, None)))

    def test_no_cache_dir_writes_nothing(self):
        code, out, _ = self.go(cache=False)
        self.assertEqual(code, 0, out)
        self.assertEqual(list(self.cache.iterdir()), [])
        self.assertFalse((self.root / ".git" / "guard-rules-hints").exists())
        self.assertNotIn("(cached)", out)

    def test_the_default_cache_resumes_an_interrupted_run_with_no_flags(self):
        """Guard: red if a run with no cache flag stops keeping, or stops reading, the reds it finished."""
        real = guard_rules.run_rule
        seen = []

        def interrupt(work, file, source, rule, tests, timeout, sandbox=None):
            if rule is not None:
                seen.append(rule)
                if len(seen) == 4:
                    raise KeyboardInterrupt
            return real(work, file, source, rule, tests, timeout, sandbox)

        with mock.patch.object(guard_rules, "run_rule", interrupt), self.assertRaises(KeyboardInterrupt):
            self.run_cli("--all", "scripts/guard.py", "--no-hints")
        self.assertTrue(any((self.root / ".git" / guard_rules.DEFAULT_CACHE_NAME).glob("*.json")))
        self.calls.clear()
        code, out, _ = self.run_cli("--all", "scripts/guard.py", "--no-hints")
        self.assertEqual(code, 0, out)
        self.assertIn("red (cached)", out)
        self.assertLess(len({rule for rule, _ in self.calls if rule is not None}), len(guard_rules.enumerate_rules(GUARD, None)))

    def test_the_run_names_the_default_store_and_the_flag_that_turns_it_off_before_any_work(self):
        _, out, _ = self.run_cli("--all", "scripts/guard.py", "--no-hints")
        self.assertEqual(out.splitlines()[0], f"guard_rules: cache {self.root / '.git' / guard_rules.DEFAULT_CACHE_NAME} (rules shown red are kept for a rerun; --no-cache turns this off)")

    def test_no_cache_reads_and_writes_nothing_and_says_so(self):
        _, out, _ = self.run_cli("--all", "scripts/guard.py", "--no-hints", "--no-cache")
        self.assertEqual(out.splitlines()[0], "guard_rules: cache off (--no-cache)")
        self.assertFalse((self.root / ".git" / guard_rules.DEFAULT_CACHE_NAME).exists())
        self.assertNotIn("(cached)", out)

    def test_no_cache_with_a_cache_dir_is_bad_usage(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            self.run_cli("--all", "scripts/guard.py", "--no-cache", "--cache-dir", str(self.cache))
        self.assertEqual(caught.exception.code, 2)

    def test_a_draft_run_never_reads_or_fills_the_default_store(self):
        """Guard: red if a draft run, whose key names HEAD, reads or fills the red cache."""
        self.run_cli("--all", "scripts/guard.py", "--no-hints")
        store = self.root / ".git" / guard_rules.DEFAULT_CACHE_NAME
        before = sorted(p.name for p in store.glob("*.json"))
        self.assertTrue(before)
        code, out, _ = self.run_cli("--draft", "--all", "scripts/guard.py", "--no-hints")
        self.assertEqual(code, 0, out)
        self.assertIn("guard_rules: cache off for a --draft run", out)
        self.assertNotIn("(cached)", out)
        self.assertEqual(sorted(p.name for p in store.glob("*.json")), before)

    def test_an_unusable_default_store_fails_open_with_a_note(self):
        """Guard: red if an unwritable store refuses or crashes the run instead of running without it."""
        (self.root / ".git" / guard_rules.DEFAULT_CACHE_NAME).write_text("not a directory", encoding="utf-8")
        code, out, _ = self.run_cli("--all", "scripts/guard.py", "--no-hints")
        self.assertEqual(code, 0, out)
        self.assertRegex(out.splitlines()[0], r"guard_rules: cache .*guard-rules-cache is not writable \(.+\); running without it, so an interrupted run starts again")
        self.assertIn(": red", out)
        self.assertNotIn("(cached)", out)

    def test_a_linked_worktree_shares_the_main_repositorys_store(self):
        """Guard: red if the default store moves under a per-worktree git directory."""
        other = self.root.parent / (self.root.name + "-linked")
        guard_rules._git(["worktree", "add", "--detach", str(other)], self.root)
        self.addCleanup(shutil.rmtree, other, True)
        here = Path.cwd()
        try:
            os.chdir(other)
            code, out, _ = self.run_cli("--all", "scripts/guard.py", "--no-hints")
        finally:
            os.chdir(here)
        self.assertEqual(code, 0, out)
        store = self.root / ".git" / guard_rules.DEFAULT_CACHE_NAME
        self.assertTrue(any(store.glob("*.json")))
        self.assertFalse(list((self.root / ".git" / "worktrees").glob("*/" + guard_rules.DEFAULT_CACHE_NAME)))
        code, out, _ = self.run_cli("--all", "scripts/guard.py", "--no-hints")
        self.assertIn("red (cached)", out)

    def test_the_merge_time_run_uses_the_same_store_name(self):
        """Guard: red if the builder's default store and the pre-merge run's store drift apart."""
        script = Path(guard_rules.__file__).resolve().parent.parent / "template" / "scripts" / "check_review_gate_premerge.sh"
        self.assertIn(f"/{guard_rules.DEFAULT_CACHE_NAME}", script.read_text(encoding="utf-8"))

    def test_a_store_inside_the_checkout_is_refused_but_one_under_the_git_dir_is_not(self):
        for inside in (self.root / "scripts" / "cache", self.root / "cache"):
            code, _, err = self.run_cli("--all", "scripts/guard.py", "--cache-dir", str(inside), "--no-hints")
            self.assertEqual(code, 2, err)
            self.assertIn("inside the checkout", err)
            self.assertFalse(inside.exists())
        code, _, err = self.run_cli("--all", "scripts/guard.py", "--cache-dir", "relative/cache", "--no-hints")
        self.assertEqual(code, 2)
        self.assertIn("absolute", err)
        code, out, _ = self.run_cli("--all", "scripts/guard.py", "--cache-dir", str(self.root / ".git" / "rules-cache"), "--no-hints")
        self.assertEqual(code, 0, out)
        self.assertTrue(any((self.root / ".git" / "rules-cache").glob("*.json")))

    def test_a_mismatched_or_malformed_record_is_a_miss(self):
        self.go()
        (record,) = list(self.cache.glob("*.json"))
        record.write_text("{not json", encoding="utf-8")
        code, out, _ = self.go()
        self.assertEqual(code, 0, out)
        self.assertGreater(self.neutered_runs(), 0)
        data = guard_rules.json.loads(record.read_text())
        data["key"]["head"] = "somewhere else"
        record.write_text(guard_rules.json.dumps(data), encoding="utf-8")
        self.go()
        self.assertGreater(self.neutered_runs(), 0)
        record.write_text(guard_rules.json.dumps({"key": data["key"], "red": {"not": "a list"}}), encoding="utf-8")
        self.go()
        self.assertGreater(self.neutered_runs(), 0)

    def test_a_failing_baseline_stores_nothing(self):
        self.write("scripts/test_guard.py", TESTS + "\n    def test_broken(self):\n        self.fail('x')\n")
        self.commit("broken")
        code, _, err = self.go()
        self.assertEqual(code, 2)
        self.assertIn("baseline not green", err)
        self.assertEqual(list(self.cache.glob("*.json")), [])

    def test_a_red_at_an_earlier_head_is_replayed_by_its_failing_test(self):
        self.go(hints=True)
        self.shift_guard()
        code, out, _ = self.go(hints=True)
        self.assertEqual(code, 0, out)
        self.assertIn("red (replayed)", out)
        self.assertNotIn("(cached)", out)
        self.assertRegex(out, r"\d+ cached, \d+ replayed, 0 full-run")
        self.assertEqual([t for rule, t in self.calls if rule is None and t == ["test_guard"]], [])  # baselines stay lazy
        self.assertTrue(all(len(t) == 1 and t[0].startswith("test_guard.GuardTests.") for _, t in self.calls))

    def test_a_replay_is_stored_so_the_next_run_hits_the_exact_key(self):
        self.go(hints=True)
        self.shift_guard()
        self.go(hints=True)
        code, out, _ = self.go(hints=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls, [])
        self.assertNotIn("(replayed)", out)

    def test_no_replay_when_the_hinted_test_no_longer_passes_unneutered(self):
        self.go(hints=True)
        self.write("scripts/guard.py", GUARD.replace("import re\n", "import re\n\n\ndef unrelated():\n    return 1\n", 1))
        self.write("scripts/test_guard.py", TESTS.replace("    def test_pattern(self):", "    def test_pattern(self):\n        self.fail('new head breaks it')\n\n    def test_pattern_old(self):"))
        self.commit("hinted test now fails")
        code, out, _ = self.go(hints=True)
        self.assertEqual(code, 2, out)  # the baseline is red, so the replay never proved anything
        self.assertNotIn("(replayed)", out)

    def test_changed_code_around_a_rule_is_never_replayed(self):
        self.go(hints=True)
        self.write("scripts/guard.py", GUARD.replace("return bool(PATTERN.search(name))", "return PATTERN.search(name) is not None"))
        self.commit("edit allow")
        code, out, _ = self.go(hints=True)
        self.assertEqual(code, 0, out)
        for line in out.splitlines():
            if "(replayed)" in line:
                self.assertNotRegex(line, r"scripts/guard\.py:(8|9|10|11|12|13|14)\b.*(test|operand|except)")
        self.assertGreater(self.neutered_runs(), 0)

    def test_a_hint_that_is_not_a_plain_test_id_or_names_another_module_is_ignored(self):
        self.go(hints=True)
        self.shift_guard()
        (hint_file,) = list((self.root / ".git" / "guard-rules-hints").glob("*.json"))
        data = guard_rules.json.loads(hint_file.read_text())
        poisoned = ["x; echo pwned", "--help", "../../etc/passwd", "other_module.Case.test_x", "", "1abc", "test_guard.x y", "test_guard.--help", "test_guard.1abc", "test_guard..a", "test_guard.a;b"]
        data["hints"] = {k: poisoned[i % len(poisoned)] for i, k in enumerate(data["hints"])}
        hint_file.write_text(guard_rules.json.dumps(data), encoding="utf-8")
        code, out, _ = self.go(hints=True)
        self.assertEqual(code, 0, out)
        self.assertNotIn("(replayed)", out)
        self.assertFalse([t for _, t in self.calls if t and not t[0].startswith("test_guard")])

    def test_a_hint_whose_test_does_not_reach_the_rule_falls_back_to_a_full_run(self):
        self.go(hints=True)
        self.shift_guard()
        (hint_file,) = list((self.root / ".git" / "guard-rules-hints").glob("*.json"))
        data = guard_rules.json.loads(hint_file.read_text())
        data["hints"] = {k: "test_guard.GuardTests.test_under_limit_passes" for k in data["hints"]}
        hint_file.write_text(guard_rules.json.dumps(data), encoding="utf-8")
        code, out, _ = self.go(hints=True)
        self.assertEqual(code, 0, out)
        self.assertIn("full-run", out)
        self.assertRegex(out, r"(?m)alt alternative 'gamma': red$")
        self.assertNotIn("alternative 'gamma': red (replayed)", out)

    def test_hints_written_without_a_cache_dir_are_replayed_by_a_cache_dir_run(self):
        self.go(cache=False, hints=True)
        self.shift_guard()
        code, out, _ = self.go(hints=True)
        self.assertEqual(code, 0, out)
        self.assertIn("red (replayed)", out)

    def test_a_comment_inside_a_function_leaves_its_rules_replayed(self):
        self.go(hints=True)
        self.write("scripts/guard.py", GUARD.replace("return bool(PATTERN.search(name))", "# a note\n        return bool(PATTERN.search(name))"))
        self.commit("comment only")
        code, out, _ = self.go(hints=True)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"[1-9]\d* replayed, 0 full-run")

    def test_an_edit_inside_one_function_sends_only_its_rules_to_a_full_run(self):
        self.go(hints=True)
        self.write("scripts/guard.py", GUARD.replace("return bool(PATTERN.search(name))", "return PATTERN.search(name) is not None"))
        self.commit("edit allow")
        code, out, _ = self.go(hints=True)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"[1-9]\d* replayed, [1-9]\d* full-run")
        self.assertRegex(out, r"scripts/guard\.py:\d+ alt alternative 'gamma': red \(replayed\)")

    def test_a_timed_out_rule_is_run_again_next_time_and_keeps_its_verdict(self):
        neutered: list[int] = []

        def timing_out(*args, **kwargs):
            if args[3] is not None:
                neutered.append(1)
            return "timeout" if args[3] is not None else "pass"

        with mock.patch.object(guard_rules, "run_rule", timing_out), mock.patch.object(guard_rules, "run_modules", timing_out):
            first = self.go()
            after_first = len(neutered)
            second = self.go()
        for _, out, _ in (first, second):
            self.assertIn(": timeout", out)
        self.assertEqual((first[0], second[0]), (1, 1))
        self.assertEqual(len(neutered), 2 * after_first)  # the second run neutered every rule again

    def test_each_fingerprint_component_moves_it(self):
        source = "def f(a):\n    return a and a\n"
        (rule,) = guard_rules.enumerate_rules(source, None)[:1]
        reference = guard_rules.rule_fingerprint(source, rule, "scripts/guard.py")
        replace = guard_rules.dataclasses.replace
        variants = {
            "path": (source, rule, "scripts/other.py"),
            "qualified name": (source.replace("def f", "def g"), rule, "scripts/guard.py"),
            "holder body": (source.replace("return a and a", "return a and a or a"), rule, "scripts/guard.py"),
            "kind": (source, replace(rule, kind="test"), "scripts/guard.py"),
            "desc": (source, replace(rule, desc="other"), "scripts/guard.py"),
            "sub": (source, replace(rule, sub=rule.sub + 1), "scripts/guard.py"),
        }
        for name, (src, variant, path) in variants.items():
            with self.subTest(name), mock.patch.object(guard_rules, "enumerate_rules", return_value=[variant]):
                self.assertNotEqual(guard_rules.rule_fingerprint(src, variant, path), reference)

    def test_a_rules_ordinal_counts_only_its_own_holders_rules(self):
        twin = "def f(a):\n    return a and a\n\n\ndef g(a):\n    return a and a\n"
        richer = "def f(a, b):\n    return a and b and a\n\n\ndef g(a):\n    return a and a\n"
        g_before = {k: v for k, v in self.fingerprints(twin).items() if k.startswith("6:")}
        g_after = {k: v for k, v in self.fingerprints(richer).items() if k.startswith("6:")}
        self.assertEqual(list(g_before.values()), list(g_after.values()))

    def test_each_tool_file_and_the_cache_format_move_the_key(self):
        tool = {"guard_rules.py": "a", "_git_env.py": "b", "_git_subprocess.py": "c"}
        base = dict(tool=tool, head="h", base="b", file="f.py", file_blob="x", lines=None, tests=["t"], test_blobs={"t": "y"}, python="3.13")
        reference = guard_rules.cache_key(**base)
        for name in tool:
            with self.subTest(name):
                self.assertNotEqual(guard_rules.cache_key(**{**base, "tool": {**tool, name: "changed"}}), reference)
        with mock.patch.object(guard_rules, "CACHE_FORMAT", guard_rules.CACHE_FORMAT + 1):
            self.assertNotEqual(guard_rules.cache_key(**base), reference)

    def test_a_replay_is_refused_when_the_hinted_test_already_fails_unneutered(self):
        self.go(hints=True)
        self.shift_guard()
        (hint_file,) = list((self.root / ".git" / "guard-rules-hints").glob("*.json"))
        data = guard_rules.json.loads(hint_file.read_text())
        data["hints"] = {k: "test_guard.GuardTests.test_nonexistent" for k in data["hints"]}
        hint_file.write_text(guard_rules.json.dumps(data), encoding="utf-8")
        code, out, _ = self.go(hints=True)
        self.assertEqual(code, 0, out)
        self.assertNotIn("(replayed)", out)
        self.assertGreater(self.neutered_runs(), 0)

    def test_hints_are_kept_under_the_git_dir_and_no_hints_writes_none(self):
        self.go(hints=True)
        self.assertTrue(any((self.root / ".git" / "guard-rules-hints").glob("*.json")))
        shutil.rmtree(self.root / ".git" / "guard-rules-hints")
        self.go()
        self.assertFalse((self.root / ".git" / "guard-rules-hints").exists())

    def fingerprints(self, source: str, file: str = "scripts/guard.py") -> dict[str, str]:
        return {guard_rules.rule_id(r): guard_rules.rule_fingerprint(source, r, file) for r in guard_rules.enumerate_rules(source, None)}

    def test_a_fingerprint_survives_a_line_shift_but_not_a_change_to_its_function(self):
        before = set(self.fingerprints(GUARD).values())
        shifted = set(self.fingerprints(GUARD.replace("import re\n", "import re\n\n\ndef unrelated():\n    return 1\n", 1)).values())
        self.assertEqual(before, shifted)
        edited = set(self.fingerprints(GUARD.replace("return False", "return None")).values())
        self.assertNotEqual(before, edited)
        self.assertTrue(before & edited)  # rules in functions the edit did not touch keep their fingerprint

    def test_a_fingerprint_separates_identical_sibling_rules_files_and_kinds(self):
        twin = "def f(a):\n    return a and a\n\n\ndef g(a):\n    return a and a\n"
        prints = self.fingerprints(twin)
        self.assertEqual(len(set(prints.values())), len(prints))
        same = "def f(a):\n    if a and a:\n        return 1\n    return 2\n"
        mine, other = self.fingerprints(same), self.fingerprints(same, "scripts/other.py")
        self.assertEqual(set(mine), set(other))
        self.assertTrue(all(mine[k] != other[k] for k in mine))
        self.assertEqual(len(set(mine.values())), len(mine))

    def test_identical_methods_of_two_classes_and_alike_rules_of_one_function_get_distinct_fingerprints(self):
        classes = "class A:\n    def m(self, x):\n        return x and 1\n\n\nclass B:\n    def m(self, x):\n        return x and 1\n"
        prints = self.fingerprints(classes)
        self.assertEqual(len(prints), 4)
        self.assertEqual(len(set(prints.values())), 4)
        repeated = "def f(x):\n    if x:\n        return 1\n    if x:\n        return 1\n    return 2\n"
        prints = self.fingerprints(repeated)
        self.assertEqual(len(prints), 2)
        self.assertEqual(len(set(prints.values())), 2)

    def test_a_red_without_a_failing_test_id_records_no_hint(self):
        red_without_id = lambda *a, **k: "pass" if a[3] is None else "red"  # noqa: E731
        with mock.patch.object(guard_rules, "run_rule", red_without_id), mock.patch.object(guard_rules, "run_modules", red_without_id):
            code, out, _ = self.go(hints=True)
        self.assertEqual(code, 0, out)
        (hint_file,) = list((self.root / ".git" / "guard-rules-hints").glob("*.json")) or [None]
        self.assertIsNone(hint_file)

    def test_an_explicit_test_selection_is_part_of_the_stored_key(self):
        code, out, _ = self.go("--tests", "test_guard.GuardTests")
        self.assertEqual(code, 0, out)
        keys = [guard_rules.json.loads(f.read_text())["key"] for f in self.cache.glob("*.json")]
        self.assertEqual([k["tests"] for k in keys], [["test_guard.GuardTests"]])

    def test_a_replayed_run_rewrites_no_cache_record_for_a_rule_it_found_cached(self):
        self.go()
        writes = []
        with mock.patch.object(guard_rules, "store_red", lambda *a: writes.append(a)):
            self.go()
        self.assertEqual(writes, [])

    def test_a_module_level_rule_is_fingerprinted_by_its_statement(self):
        a = self.fingerprints("SKIP = ('x', 'y')\nOTHER = ('p', 'q')\n")
        b = self.fingerprints("SKIP = ('x', 'y')\nOTHER = ('p', 'z')\n")
        self.assertEqual(len(set(a.values()) & set(b.values())), 2)  # SKIP's two element rules are untouched
        self.assertLess(len(set(a.values()) & set(b.values())), len(a))


class UnitTests(unittest.TestCase):
    """Pure helpers of the cache and hint stores, called directly."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def test_tool_blobs_hash_exactly_the_files_the_helper_runs_from(self):
        here = Path(guard_rules.__file__).resolve().parent
        blobs = guard_rules.tool_blobs()
        self.assertEqual(sorted(blobs), ["_git_env.py", "_git_subprocess.py", "guard_rules.py", "run_guard_tests.py"])
        for name, blob in blobs.items():
            self.assertEqual(blob, guard_rules.blob_sha((here / name).read_bytes()))
        self.assertEqual((guard_rules.CACHE_FORMAT, guard_rules.HINT_FORMAT), (1, 1))
        self.assertEqual(guard_rules.blob_sha(b"hello\n"), "ce013625030ba8dba906f756967f9e9ca394464a")

    def test_the_first_failing_test_id_is_read_from_unittest_output(self):
        def failing(text: str, stream: str = "stderr") -> object:
            script = f"import sys; sys.{stream}.write({text!r}); sys.exit(1)"
            return guard_rules._run([sys.executable, "-c", script], self.dir, 30).test_id

        self.assertEqual(failing("FAIL: test_a (mod.Case.test_a)\n"), "mod.Case.test_a")
        self.assertEqual(failing("ERROR: test_b (mod.Case.test_b)\n"), "mod.Case.test_b")
        self.assertEqual(failing("ok\nFAIL: test_a (m.C.test_a)\nFAIL: test_b (m.C.test_b)\n"), "m.C.test_a")
        self.assertEqual(failing("ERROR: test_c (m.C.test_c)\n", "stdout"), "m.C.test_c")
        self.assertIsNone(failing("noted FAIL: test_a (m.C.test_a)\n"))
        self.assertIsNone(failing("FAIL: test_a (not a dotted id)\n"))
        self.assertIsNone(failing("WARN: test_a (m.C.test_a)\n"))
        self.assertIsNone(failing(""))
        self.assertEqual(guard_rules._run([sys.executable, "-c", "pass"], self.dir, 30), "pass")

    def test_a_hinted_test_id_is_a_dotted_name_inside_a_selected_module(self):
        modules = {"test_guard", "test_other"}
        for good in ("test_guard", "test_guard.GuardTests.test_x", "test_other.B1", "test_guard._a"):
            self.assertTrue(guard_rules.is_hinted_test_id(good, modules), good)
        for bad in ("", "1abc", "test_guard..a", "test_guard.a b", "--help", "test_guard;x", "../x", "test_guard.a-c", "test_guard.", ".test_guard", "test_guard.1", "test_guardx", "xtest_guard", "other.A", "test_guard\n", "test_guard.a\n"):
            self.assertFalse(guard_rules.is_hinted_test_id(bad, modules), bad)
        self.assertFalse(guard_rules.is_hinted_test_id("test_guard.a", set()))

    def test_reds_round_trip_and_accumulate_under_one_key(self):
        key = {"head": "h"}
        self.assertEqual(guard_rules.load_reds(self.dir, key), set())
        guard_rules.store_red(self.dir, key, "2:test:1:0")
        guard_rules.store_red(self.dir, key, "1:test:1:0")
        guard_rules.store_red(self.dir, key, "1:test:1:0")
        self.assertEqual(guard_rules.load_reds(self.dir, key), {"1:test:1:0", "2:test:1:0"})
        self.assertEqual(guard_rules.load_reds(self.dir, {"head": "other"}), set())
        (record,) = self.dir.glob("*.json")
        self.assertEqual(guard_rules.json.loads(record.read_text()), {"key": key, "red": ["1:test:1:0", "2:test:1:0"]})
        self.assertEqual(record, guard_rules.record_path(self.dir, key))

    def test_a_record_that_is_not_a_matching_key_with_a_list_is_empty(self):
        key = {"head": "h"}
        path = guard_rules.record_path(self.dir, key)
        for payload in (["x"], "x", {"red": ["a"]}, {"key": {"head": "z"}, "red": ["a"]}, {"key": key}, {"key": key, "red": "a"}, {"key": key, "red": {"a": 1}}):
            path.write_text(guard_rules.json.dumps(payload), encoding="utf-8")
            self.assertEqual(guard_rules.load_reds(self.dir, key), set(), payload)
        path.write_text(guard_rules.json.dumps({"key": key, "red": ["a", "b"]}), encoding="utf-8")
        self.assertEqual(guard_rules.load_reds(self.dir, key), {"a", "b"})

    def test_a_missing_or_unparsable_file_loads_as_nothing(self):
        path = self.dir / "x.json"
        self.assertIsNone(guard_rules._load_json(path))
        path.write_text("{no", encoding="utf-8")
        self.assertIsNone(guard_rules._load_json(path))
        path.write_text('{"a": 1}', encoding="utf-8")
        self.assertEqual(guard_rules._load_json(path), {"a": 1})

    def test_a_write_that_cannot_happen_is_silent_and_leaves_nothing_behind(self):
        blocker = self.dir / "blocker"
        blocker.write_text("a file, not a directory", encoding="utf-8")
        guard_rules._atomic_write(blocker / "sub" / "x.json", {"a": 1})
        guard_rules._atomic_write(self.dir / "new" / "x.json", {"a": 1})
        self.assertEqual(guard_rules.json.loads((self.dir / "new" / "x.json").read_text()), {"a": 1})
        self.assertEqual([p.name for p in (self.dir / "new").iterdir()], ["x.json"])

    def test_hints_round_trip_and_a_malformed_file_is_empty(self):
        self.assertEqual(guard_rules.load_hints(self.dir, "scripts/g.py"), {})
        guard_rules.store_hints(self.dir, "scripts/g.py", {"f1": "m.C.t"})
        self.assertEqual(guard_rules.load_hints(self.dir, "scripts/g.py"), {"f1": "m.C.t"})
        self.assertEqual(guard_rules.load_hints(self.dir, "scripts/other.py"), {})
        path = guard_rules.hints_path(self.dir, "scripts/g.py")
        self.assertEqual(guard_rules.json.loads(path.read_text()), {"format": guard_rules.HINT_FORMAT, "hints": {"f1": "m.C.t"}})
        for payload in (["x"], {"hints": {"a": "b"}}, {"format": 99, "hints": {"a": "b"}}, {"format": guard_rules.HINT_FORMAT}, {"format": guard_rules.HINT_FORMAT, "hints": ["a"]}):
            path.write_text(guard_rules.json.dumps(payload), encoding="utf-8")
            self.assertEqual(guard_rules.load_hints(self.dir, "scripts/g.py"), {}, payload)
        path.write_text(guard_rules.json.dumps({"format": 1, "hints": {"a": "b", "c": 2}}), encoding="utf-8")
        self.assertEqual(guard_rules.load_hints(self.dir, "scripts/g.py"), {"a": "b", "c": "2"})

    def test_the_holder_of_a_rule_is_its_innermost_def_or_class_else_its_statement(self):
        source = (
            "SKIP = ('a', 'b')\n"  # 1
            "\n"
            "\n"
            "class A:\n"  # 4
            "    LIMITS = ('x', 'y')\n"  # 5
            "\n"
            "    def m(self, x=1 or 2):\n"  # 7
            "        return x and 1\n"  # 8
            "\n"
            "    class B:\n"
            "        async def n(self, y):\n"  # 11
            "            return y and 2\n"  # 12
        )
        by_line = {}
        for rule in guard_rules.enumerate_rules(source, None):
            name, node = guard_rules._holder_of(source, rule)
            by_line.setdefault(rule.line, (name, type(node).__name__))
        self.assertEqual(
            by_line,
            {
                1: ("<module>", "Assign"),
                5: ("A", "ClassDef"),
                7: ("A.m", "FunctionDef"),
                8: ("A.m", "FunctionDef"),
                12: ("A.B.n", "AsyncFunctionDef"),
            },
        )
        rule = next(r for r in guard_rules.enumerate_rules(source, None) if r.line == 1)
        self.assertEqual(guard_rules.ast.unparse(guard_rules._holder_of(source, rule)[1]), "SKIP = ('a', 'b')")


class MemoTests(RepoCase):
    def args(self, **over: object) -> guard_rules.argparse.Namespace:
        base = {"list": False, "cache_dir": None, "no_cache": False, "draft": False, "no_hints": False, "base": "HEAD"}
        return guard_rules.argparse.Namespace(**{**base, **over})

    def sha(self) -> str:
        return guard_rules._git(["rev-parse", "HEAD"], self.root).stdout.strip()

    def test_nothing_is_set_up_for_a_listing_or_a_run_with_both_stores_off(self):
        outside = tempfile.mkdtemp(prefix="gr-memo-")
        self.addCleanup(shutil.rmtree, outside, True)
        self.assertIs(guard_rules.build_memo(self.args(list=True, cache_dir="relative", no_hints=True), self.root), guard_rules.NO_MEMO)
        self.assertIs(guard_rules.build_memo(self.args(list=True), self.root), guard_rules.NO_MEMO)
        off = guard_rules.build_memo(self.args(no_hints=True, no_cache=True), self.root)
        self.assertEqual((off.cache_dir, off.hints_dir, off.cache_line), (None, None, "guard_rules: cache off (--no-cache)"))
        self.assertIsNot(guard_rules.build_memo(self.args(no_hints=True), self.root), guard_rules.NO_MEMO)
        self.assertIsNot(guard_rules.build_memo(self.args(cache_dir=outside, no_hints=True), self.root), guard_rules.NO_MEMO)
        self.assertIsNot(guard_rules.build_memo(self.args(), self.root), guard_rules.NO_MEMO)

    def test_each_store_is_set_only_when_asked_for(self):
        outside = tempfile.mkdtemp(prefix="gr-memo-")
        self.addCleanup(shutil.rmtree, outside, True)
        both = guard_rules.build_memo(self.args(cache_dir=outside), self.root)
        self.assertEqual((both.cache_dir, both.hints_dir), (Path(outside), self.root / ".git" / "guard-rules-hints"))
        default = guard_rules.build_memo(self.args(), self.root)
        self.assertEqual((default.cache_dir, default.hints_dir), (self.root / ".git" / guard_rules.DEFAULT_CACHE_NAME, self.root / ".git" / "guard-rules-hints"))
        hints_only = guard_rules.build_memo(self.args(no_cache=True), self.root)
        self.assertEqual((hints_only.cache_dir, hints_only.hints_dir), (None, self.root / ".git" / "guard-rules-hints"))
        cache_only = guard_rules.build_memo(self.args(cache_dir=outside, no_hints=True), self.root)
        self.assertEqual((cache_only.cache_dir, cache_only.hints_dir), (Path(outside), None))

    def test_a_relative_cache_dir_is_refused_and_one_inside_the_tree_is_refused_only_outside_the_git_dir(self):
        with self.assertRaisesRegex(guard_rules.Refused, "absolute"):
            guard_rules.build_memo(self.args(cache_dir="cache"), self.root)
        with self.assertRaisesRegex(guard_rules.Refused, "inside the checkout"):
            guard_rules.build_memo(self.args(cache_dir=str(self.root / "cache")), self.root)
        self.assertEqual(guard_rules.build_memo(self.args(cache_dir=str(self.root / ".git" / "c")), self.root).cache_dir, self.root / ".git" / "c")

    def test_a_directory_that_is_not_a_repository_is_refused(self):
        bare = Path(tempfile.mkdtemp(prefix="gr-nogit-"))
        self.addCleanup(shutil.rmtree, bare, True)
        with self.assertRaisesRegex(guard_rules.Refused, "git common directory"):
            guard_rules.build_memo(self.args(), bare)

    def test_the_memo_names_the_head_the_resolved_base_and_the_tool_blobs(self):
        memo = guard_rules.build_memo(self.args(base="HEAD"), self.root)
        self.assertEqual((memo.head, memo.base), (self.sha(), self.sha()))
        self.assertEqual(memo.tool, guard_rules.tool_blobs())
        self.assertEqual(guard_rules.build_memo(self.args(base="no-such-ref"), self.root).base, "no-such-ref")

    def test_a_cache_key_hashes_each_chosen_test_module_or_marks_it_missing(self):
        memo = guard_rules.build_memo(self.args(), self.root)
        key = guard_rules._cache_key_for(memo, self.root, "scripts/guard.py", None, ["test_guard.GuardTests", "test_guard", "no_such.Case"])
        self.assertEqual(key["test_blobs"], {"no_such": "missing", "test_guard": guard_rules.blob_sha((self.root / "scripts" / "test_guard.py").read_bytes())})

    def test_the_hit_note_is_short_only_when_every_rule_was_cached(self):
        memo = guard_rules.Memo(None, None, "a" * 40, "b" * 40, {"guard_rules.py": "c" * 40})
        ident = "head aaaaaaa, base bbbbbbb, guard_rules ccccccc"
        self.assertEqual(
            guard_rules._hit_note("f.py", memo, 3, 3, 0, 0),
            f"guard_rules: f.py: 3 of 3 rules red from an earlier run of this copy ({ident}); not re-neutered",
        )
        for replayed, full in ((1, 0), (0, 1), (1, 1)):
            self.assertEqual(
                guard_rules._hit_note("f.py", memo, 3, 1, replayed, full),
                f"guard_rules: f.py: 1 cached, {replayed} replayed, {full} full-run ({ident})",
            )

    def test_a_cache_key_without_an_interpreter_uses_this_one(self):
        base = dict(tool={}, head="h", base="b", file="f.py", file_blob="x", lines=None, tests=[], test_blobs={})
        self.assertEqual(guard_rules.cache_key(**base)["python"], sys.version)
        self.assertEqual(guard_rules.cache_key(**base, python="3.0")["python"], "3.0")


if __name__ == "__main__":
    unittest.main()
