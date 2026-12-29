"""Tests for `guard_rules.py --draft`, which grades uncommitted working files in the throwaway worktree."""

from __future__ import annotations

import contextlib
import hashlib
import io
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard_rules  # noqa: E402
from test_guard_rules import GUARD, TESTS, RepoCase, git  # noqa: E402

EXTRA_TEST = (
    "import unittest\nimport guard\n\n\nclass T(unittest.TestCase):\n"
    "    def test_live(self):\n        self.assertTrue(guard.allow(99, 'live'))\n"
)


class DraftRunTests(RepoCase):
    def weaken_committed_tests(self) -> None:
        marker = '    def test_limit_is_exclusive(self):\n        self.assertTrue(guard.allow(4, "zzz"))\n        self.assertFalse(guard.allow(5, "zzz"))\n\n'
        self.assertIn(marker, TESTS)
        self.write("scripts/test_guard.py", TESTS.replace(marker, ""))
        self.commit("weaken the tests")

    def snapshot(self) -> tuple[str, str, str, str]:
        return tuple(  # type: ignore[return-value]
            git(self.root, *a) for a in (("status", "--porcelain", "-uall"), ("worktree", "list"), ("branch", "--list"), ("stash", "list"))
        )

    def test_an_uncommitted_fix_to_a_green_rule_shows_red_in_a_draft_run(self):
        self.weaken_committed_tests()
        code, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"bound .*: green")
        self.write("scripts/test_guard.py", TESTS)  # the fix, still uncommitted
        code, out, err = self.run_cli("--draft", "--all", "scripts/guard.py")
        self.assertEqual(code, 0, err + out)
        self.assertNotIn(": green", out)

    def test_a_draft_run_grades_only_the_uncommitted_changed_lines_of_a_tracked_script(self):
        self.write("scripts/guard.py", GUARD.replace('"ready")', '"ready", "live")'))
        self.write("scripts/test_extra.py", EXTRA_TEST)
        code, out, err = self.run_cli("--draft", "--base", "HEAD", "--tests", "test_guard", "test_extra")
        self.assertEqual(code, 0, err + out)
        self.assertIn("element `'live'`: red", out)
        self.assertIn("4 rules on changed lines", out)

    def test_changed_lines_come_from_the_merge_base_not_the_base_tip(self):
        git(self.root, "checkout", "-q", "-b", "other")
        self.write("scripts/guard.py", GUARD.replace("alpha|beta|gamma", "alpha|beta|gamma|delta"))
        self.commit("diverge")
        git(self.root, "checkout", "-q", "-")
        self.write("scripts/guard.py", GUARD.replace('"ready")', '"ready", "live")'))
        self.write("scripts/test_extra.py", EXTRA_TEST)
        code, out, err = self.run_cli("--draft", "--base", "other", "--tests", "test_guard", "test_extra")
        self.assertEqual(code, 0, err + out)
        self.assertIn("4 rules on changed lines", out)

    def test_a_draft_run_seeds_hints_that_make_the_evidence_run_replay(self):
        code, _, err = self.run_cli("--draft", "--all", "scripts/guard.py", "--tests", "test_guard")
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cli("--all", "scripts/guard.py", "--tests", "test_guard")
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"\d+ replayed")

    def test_an_unknown_base_is_refused_in_a_draft_run(self):
        code, _, err = self.run_cli("--draft", "--base", "no-such-ref", "scripts/guard.py")
        self.assertEqual(code, 2)
        self.assertIn("merge base", err)

    def test_a_draft_run_picks_up_an_untracked_guard_script_as_all_new(self):
        self.write("scripts/fresh.py", "def f(x):\n    return x > 1\n")
        self.write("scripts/test_fresh.py", "import unittest\nimport fresh\n\n\nclass T(unittest.TestCase):\n    def test_f(self):\n        self.assertTrue(fresh.f(2))\n        self.assertFalse(fresh.f(1))\n")
        code, out, err = self.run_cli("--draft", "--base", "HEAD")
        self.assertEqual(code, 0, err + out)
        self.assertIn("scripts/fresh.py:2 bound", out)

    def test_an_ignored_untracked_script_is_not_a_draft_target(self):
        self.write(".gitignore", "scripts/ignored.py\n")
        self.write("scripts/ignored.py", "X = (1, 2)\n")
        self.assertEqual(guard_rules.default_targets(self.root, "HEAD", True), [])

    def test_a_draft_list_honours_the_working_files(self):
        self.write("scripts/guard.py", GUARD.replace('"ready")', '"ready", "live")'))
        code, out, _ = self.run_cli("--draft", "--list", "--base", "HEAD")
        self.assertEqual(code, 0)
        self.assertIn("'live'", out)

    def test_a_draft_summary_is_labelled_and_is_not_an_evidence_summary(self):
        import check_review_gate

        self.write("scripts/guard.py", GUARD + "\n# edit\n")
        code, out, _ = self.run_cli("--draft", "--all", "scripts/guard.py")
        self.assertEqual(code, 0)
        self.assertIn("DRAFT", out.splitlines()[0])
        self.assertIn("NOT EVIDENCE", out)
        self.assertNotRegex(out, check_review_gate.GUARD_RULES_SUMMARY_RE)

    def test_an_evidence_run_on_a_dirty_graded_file_or_test_is_still_refused(self):
        for name, text in (("scripts/guard.py", GUARD + "\n# edit\n"), ("scripts/test_guard.py", TESTS + "\n# edit\n")):
            with self.subTest(name=name):
                self.write(name, text)
                code, _, err = self.run_cli("--all", "scripts/guard.py")
                self.assertEqual(code, 2)
                self.assertIn("not committed", err)
                self.assertIn("--draft", err)
                git(self.root, "checkout", "--", name)

    def test_an_uncommitted_test_deletion_or_new_test_refuses_an_evidence_run(self):
        self.write("scripts/test_other.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail('x')\n")
        self.commit("failing test")
        (self.root / "scripts/test_other.py").unlink()
        code, _, err = self.run_cli("--all", "scripts/guard.py", "--tests", "test_guard")
        self.assertEqual(code, 2)
        self.assertIn("not committed", err)
        git(self.root, "checkout", "--", "scripts/test_other.py")
        self.write("scripts/test_new.py", "import unittest\n")
        code, _, err = self.run_cli("--all", "scripts/guard.py", "--tests", "test_guard")
        self.assertEqual(code, 2)
        self.assertIn("not committed", err)

    def test_a_dirty_tree_does_not_refuse_a_run_that_has_no_targets(self):
        self.write("scripts/scratch_notes.txt", "dirty\n")
        code, out, err = self.run_cli("--base", "HEAD")
        self.assertEqual(code, 0, err + out)

    def test_a_stray_non_test_file_blocks_neither_kind_of_run(self):
        self.write("scripts/scratch_notes.txt", "dirty\n")
        self.write("scripts/test_data.json", "{}\n")
        for argv in (("--all", "scripts/guard.py"), ("--draft", "--all", "scripts/guard.py")):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, err + out)

    def test_a_failing_untracked_listing_is_refused_in_a_draft(self):
        real = guard_rules._git

        def failing(args, cwd):
            if "--others" in args:
                return subprocess.CompletedProcess(args, 128, "", "boom")
            return real(args, cwd)

        with mock.patch.object(guard_rules, "_git", side_effect=failing):
            code, _, err = self.run_cli("--draft", "--base", "HEAD")
        self.assertEqual(code, 2)
        self.assertIn("cannot list untracked files", err)

    def test_a_stray_untested_script_does_not_block_a_default_draft_run(self):
        self.write("scripts/guard.py", GUARD + "\n# edit\n")
        self.write("scripts/scratch.py", "X = 1\n")
        code, out, err = self.run_cli("--draft", "--base", "HEAD")
        self.assertEqual(code, 0, err + out)
        self.assertIn("skipped scripts/scratch.py: no tests found", out)

    def test_the_untested_script_skip_is_only_for_a_default_draft_run_without_tests(self):
        self.write("scripts/scratch.py", "X = (1, 2)\n")
        code, _, err = self.run_cli("--draft", "--all", "scripts/scratch.py")
        self.assertEqual(code, 2)
        self.assertIn("no tests found", err)
        code, out, err = self.run_cli("--draft", "--list", "--base", "HEAD")
        self.assertEqual(code, 0, err)
        self.assertIn("scripts/scratch.py", out)
        self.assertNotIn("skipped scripts/scratch.py", out)
        code, out, err = self.run_cli("--draft", "--base", "HEAD", "--tests", "test_guard")
        self.assertNotIn("skipped scripts/scratch.py", out)
        self.commit("scratch")
        code, _, err = self.run_cli("--base", "HEAD~1")
        self.assertEqual(code, 2)
        self.assertIn("no tests found", err)

    def test_a_default_draft_run_grades_a_tested_script_outside_the_first_scripts_directory(self):
        self.write("template/scripts/fresh.py", "X = (1, 2)\n")
        self.write("template/scripts/test_fresh.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        import fresh\n        self.assertEqual(fresh.X, (1, 2))\n")
        code, out, err = self.run_cli("--draft", "--base", "HEAD", "--tests", "test_fresh")
        self.assertNotIn("skipped template/scripts/fresh.py", out)
        code, out, err = self.run_cli("--draft", "--base", "HEAD")
        self.assertNotIn("skipped template/scripts/fresh.py", out)

    def test_the_checkout_is_untouched_by_a_draft_run_even_one_that_is_interrupted(self):
        self.write("scripts/guard.py", GUARD + "\n# edit\n")
        self.write("scripts/scratch.py", "X = 1\n")
        before_state = self.snapshot()
        names = ("scripts/guard.py", "scripts/scratch.py", "scripts/test_guard.py")
        before_files = {n: hashlib.sha256((self.root / n).read_bytes()).hexdigest() for n in names}
        self.run_cli("--draft", "--all", "scripts/guard.py")
        with mock.patch.object(guard_rules, "_run", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_cli("--draft", "--all", "scripts/guard.py")
        self.assertEqual(self.snapshot(), before_state)
        self.assertEqual({n: hashlib.sha256((self.root / n).read_bytes()).hexdigest() for n in names}, before_files)

    def test_a_draft_run_refuses_a_cache_dir(self):
        code, _, err = self.run_cli("--draft", "--all", "scripts/guard.py", "--cache-dir", str(Path(self._tmp.name) / "c"))
        self.assertEqual(code, 2)
        self.assertIn("--draft", err)


class EvidenceRunRefusalTests(RepoCase):
    def test_a_script_named_testing_is_a_guard_script(self):
        self.assertTrue(guard_rules._is_guard_script("scripts/testing.py"))
        self.assertFalse(guard_rules._is_guard_script("scripts/happy"))

    def test_a_templated_name_script_is_a_guard_script_with_its_rendered_stem(self):
        """Guard: red if the selector or stem read the raw templated name instead of the rendered one."""
        name = "scripts/{% if flag == 'on' %}guard.py{% endif %}"
        self.assertTrue(guard_rules._is_guard_script(name))
        self.assertEqual(guard_rules.script_stem(name), "guard")
        self.assertFalse(guard_rules._is_guard_script("scripts/{% if flag == 'on' %}test_guard.py{% endif %}"))
        self.assertFalse(guard_rules._is_guard_script("scripts/{% if flag == 'on' %}guard.sh{% endif %}"))

    def test_a_python_jinja_template_is_a_guard_script_with_its_rendered_stem(self):
        """Guard: red if the selector or stem read the raw `.py.jinja` name, so a changed template was never graded."""
        self.assertTrue(guard_rules._is_guard_script("scripts/tool.py.jinja"))
        self.assertTrue(guard_rules._is_guard_script("scripts/{% if flag == 'on' %}tool.py{% endif %}.jinja"))
        self.assertEqual(guard_rules.script_stem("scripts/tool.py.jinja"), "tool")
        self.assertFalse(guard_rules._is_guard_script("scripts/test_tool.py.jinja"))
        self.assertFalse(guard_rules._is_guard_script("scripts/tool.sh.jinja"))

    def test_a_python_jinja_template_reports_each_changed_line_as_manual_not_nothing(self):
        """Guard: red if a changed template line were dropped from the report, so the run printed nothing and exited 0."""
        source = "A = 1\n\n{% if x %}\nB = 2\n{% endif %}\n"
        report = guard_rules.jinja_report("scripts/tool.py.jinja", source, {1, 4})
        self.assertEqual(report.manual_lines, [1, 4])
        self.assertEqual(report.counts["manual"], 2)
        self.assertEqual(guard_rules.jinja_report("scripts/tool.py.jinja", source, None).manual_lines, [1, 3, 4, 5])
        self.assertEqual(guard_rules.jinja_report("scripts/tool.py.jinja", source, set()).manual_lines, [])

    def test_a_changed_python_jinja_template_is_listed_by_a_default_run(self):
        """Guard: red if a default run skipped a changed `.py.jinja` guard script, printing nothing and exiting 0."""
        self.write("scripts/tool.py.jinja", "A = 1\n{% if x %}\nB = 2\n{% endif %}\n")
        self.commit("add template")
        self.write("scripts/tool.py.jinja", "A = 1\n{% if x %}\nB = 3\n{% endif %}\n")
        self.commit("change it")
        code, out, _ = self.run_cli("--list", "--base", "HEAD~1")
        self.assertIn("scripts/tool.py.jinja:3 manual", out)

    def test_a_python_jinja_template_with_deleted_lines_reports_one_manual_item_at_line_zero(self):
        """Guard: red if the deleted lines of a template were dropped, so a deletion-only change printed 0 rules and exited 0."""
        report = guard_rules.jinja_report("scripts/tool.py.jinja", "A = 1\n", set(), deleted=True)
        self.assertEqual(report.manual_lines, [0])
        self.assertEqual(report.counts["manual"], 1)
        self.assertEqual(guard_rules.jinja_report("scripts/tool.py.jinja", "A = 1\n", {1}, deleted=True).manual_lines, [0, 1])

    def test_a_deletion_only_change_to_a_python_jinja_template_is_listed_and_needs_a_red_entry(self):
        """Guard: red if `main` never asked git for the deleted lines, so deleting a template guard's line passed unseen."""
        self.write("scripts/tool.py.jinja", "A = 1\n{% if x %}\nB = 2\n{% endif %}\n")
        self.commit("add template")
        self.write("scripts/tool.py.jinja", "A = 1\n{% if x %}\n{% endif %}\n")
        self.commit("delete a line")
        self.assertEqual(guard_rules.deleted_line_count(self.root, "HEAD~1", "scripts/tool.py.jinja"), 1)
        code, out, _ = self.run_cli("--list", "--base", "HEAD~1")
        self.assertIn("scripts/tool.py.jinja:0 manual", out)
        (self.root / "evidence.txt").write_text("nothing here\n", encoding="utf-8")
        code, out, _ = self.run_cli("--base", "HEAD~1", "--evidence", str(self.root / "evidence.txt"))
        self.assertEqual(code, 1)
        self.assertIn("scripts/tool.py.jinja:0 manual rule has no", out)
        (self.root / "evidence.txt").write_text("scripts/tool.py.jinja:0 neutered -> red: test_tool.X.test_y\n", encoding="utf-8")
        self.assertEqual(self.run_cli("--base", "HEAD~1", "--evidence", str(self.root / "evidence.txt"))[0], 0)
        self.assertNotIn("tool.py.jinja:0 manual", self.run_cli("--list", "--all", "--base", "HEAD~1")[1])

    def test_a_change_that_deletes_no_line_of_a_python_jinja_template_reports_no_deletion_item(self):
        """Guard: red if the deleted-line item were reported for a change that only adds lines."""
        self.write("scripts/tool.py.jinja", "A = 1\n")
        self.commit("add template")
        self.write("scripts/tool.py.jinja", "A = 1\nB = 2\n")
        self.commit("add a line")
        self.assertEqual(guard_rules.deleted_line_count(self.root, "HEAD~1", "scripts/tool.py.jinja"), 0)
        self.assertNotIn("tool.py.jinja:0 manual", self.run_cli("--list", "--base", "HEAD~1")[1])

    def test_deleted_lines_are_counted_across_a_rename_and_a_pure_rename_deletes_none(self):
        """Guard: red if the count ignored a rename (a pure rename reads as a whole-file deletion, a rename with a deleted line as none) or a bad base were swallowed."""
        self.write("scripts/tool.py.jinja", "A = 1\nB = 2\n")
        self.commit("add template")
        (self.root / "scripts/tool.py.jinja").rename(self.root / "scripts/moved.py.jinja")
        self.commit("rename only")
        self.assertEqual(guard_rules.deleted_line_count(self.root, "HEAD~1", "scripts/moved.py.jinja", "scripts/tool.py.jinja"), 0)
        self.write("scripts/other.py.jinja", "C = 3\nD = 4\n")
        self.commit("add another template")
        subprocess.run(["git", "config", "diff.renames", "false"], cwd=self.root, check=True)
        self.write("scripts/moved.py.jinja", "A = 1\n")
        self.write("scripts/other.py.jinja", "C = 3\n")
        self.commit("delete a line from each")
        self.assertEqual(guard_rules.deleted_line_count(self.root, "HEAD~1", "scripts/other.py.jinja"), 1)
        self.assertEqual(guard_rules.deleted_line_count(self.root, "HEAD~3", "scripts/moved.py.jinja", "scripts/tool.py.jinja"), 1)
        with self.assertRaises(guard_rules.Refused):
            guard_rules.deleted_line_count(self.root, "no-such-revision", "scripts/moved.py.jinja")

    def test_a_renamed_template_with_a_deleted_line_needs_a_red_entry_through_run(self):
        """Guard: red if `run()` dropped `old` from the deletion count, so a renamed template's deleted line printed 0 rules and exited 0."""
        body = "".join(f"A{i} = {i}\n" for i in range(12))
        self.write("scripts/tool.py.jinja", body)
        self.commit("add template")
        (self.root / "scripts/tool.py.jinja").rename(self.root / "scripts/moved.py.jinja")
        self.write("scripts/moved.py.jinja", body.replace("A5 = 5\n", ""))
        self.commit("rename and delete a line")
        (self.root / "evidence.txt").write_text("nothing here\n", encoding="utf-8")
        code, out, _ = self.run_cli("--no-cache", "--base", "HEAD~1", "--evidence", str(self.root / "evidence.txt"))
        self.assertEqual(code, 1)
        self.assertIn("scripts/moved.py.jinja:0 manual rule has no", out)

    def test_an_uncommitted_deletion_from_a_template_is_listed_by_a_draft_run(self):
        """Guard: red if `run()` dropped `draft` from the deletion count, so a draft run never saw an uncommitted deleted line."""
        self.write("scripts/tool.py.jinja", "A = 1\n{% if x %}\nB = 2\n{% endif %}\n")
        self.write("scripts/test_tool.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        pass\n")
        self.commit("add template")
        self.write("scripts/tool.py.jinja", "A = 1\n{% if x %}\n{% endif %}\n")
        code, out, _ = self.run_cli("--draft", "--base", "HEAD")
        self.assertIn("scripts/tool.py.jinja:0 manual", out)

    def test_a_name_that_is_not_one_wrapper_around_a_plain_name_is_left_unchanged(self):
        """Guard: red if the wrapper pattern accepted a brace or percent sign in the wrapped name, or a keyword that only starts with `if`."""
        for name in ("{% if x %}a{b.py{% endif %}", "{% if x %}a}b.py{% endif %}", "{% if x %}a%b.py{% endif %}", "{% iffy x %}a.py{% endif %}"):
            self.assertEqual(guard_rules.rendered_name(name), name)

    def test_a_changed_templated_name_script_is_graded_by_a_default_run(self):
        """Guard: red if a default run skipped a changed templated-name guard script, printing nothing and exiting 0."""
        name = "scripts/{% if flag == 'on' %}guard.py{% endif %}"
        (self.root / "scripts" / "guard.py").rename(self.root / name)
        self.write("scripts/test_guard.py", TESTS.replace("import guard\n", "import importlib.machinery as m, importlib.util as u, sys\nfrom pathlib import Path\nl = m.SourceFileLoader('guard', str(Path(__file__).parent / \"" + Path(name).name + "\"))\nguard = u.module_from_spec(u.spec_from_loader('guard', l))\nsys.modules['guard'] = guard\nl.exec_module(guard)\n"))
        self.commit("template the name")
        self.write(name, GUARD.replace('"ready")', '"ready", "alive")'))
        self.commit("change it")
        code, out, _ = self.run_cli("--base", "HEAD~1")
        self.assertIn("guard-rules @", out)
        self.assertIn("{% if flag == 'on' %}guard.py{% endif %}", out)

    def test_a_default_draft_run_grades_a_tested_templated_name_script(self):
        """Guard: red if the draft no-tests skip read the templated file name, not its rendered stem."""
        name = "scripts/{% if flag == 'on' %}guard.py{% endif %}"
        (self.root / "scripts" / "guard.py").rename(self.root / name)
        self.write("scripts/test_guard.py", TESTS.replace("import guard\n", "import importlib.machinery as m, importlib.util as u, sys\nfrom pathlib import Path\nl = m.SourceFileLoader('guard', str(Path(__file__).parent / \"" + Path(name).name + "\"))\nguard = u.module_from_spec(u.spec_from_loader('guard', l))\nsys.modules['guard'] = guard\nl.exec_module(guard)\n"))
        self.commit("template the name")
        self.write(name, GUARD.replace('"ready")', '"ready", "alive")'))
        code, out, err = self.run_cli("--draft", "--base", "HEAD")
        self.assertNotIn("no tests found", out + err)
        self.assertIn("guard-rules", out)

    def test_an_evidence_run_diffs_from_the_merge_base(self):
        git(self.root, "checkout", "-q", "-b", "other")
        self.write("scripts/guard.py", GUARD.replace("alpha|beta|gamma", "alpha|beta|gamma|delta"))
        self.commit("diverge")
        git(self.root, "checkout", "-q", "-")
        self.assertEqual(guard_rules.changed_lines(self.root, "other", "scripts/guard.py"), set())

    def test_a_tracked_file_named_like_an_option_is_still_tracked(self):
        self.write("-g.py", "X = 1\n")
        self.commit("dash file")
        self.assertFalse(guard_rules._is_untracked(self.root, "-g.py"))
        self.assertTrue(guard_rules._is_untracked(self.root, "-absent.py"))

    def test_a_dirty_file_named_like_an_option_is_refused(self):
        self.write("-g.py", "X = 1\n")
        self.commit("dash file")
        self.write("-g.py", "X = 2\n")
        with self.assertRaisesRegex(guard_rules.Refused, "not committed"):
            guard_rules._require_clean(self.root, ["-g.py"])

    def test_a_clean_file_named_like_an_option_is_accepted(self):
        self.write("-g.py", "X = 1\n")
        self.commit("dash file")
        guard_rules._require_clean(self.root, ["-g.py"])

    def test_an_unknown_base_is_refused_for_an_explicit_target(self):
        code, _, err = self.run_cli("--base", "no-such-ref", "scripts/guard.py")
        self.assertEqual(code, 2)
        self.assertIn("cannot diff", err)

    def test_an_uncommitted_guard_script_nobody_grades_is_refused(self):
        self.write("scripts/other.py", "X = 1\n")
        code, _, err = self.run_cli("--base", "HEAD")
        self.assertEqual(code, 2)
        self.assertIn("scripts/other.py", err)

    def test_a_deleted_guard_script_is_refused_too(self):
        self.write("scripts/other.py", "X = 1\n")
        self.commit("other")
        (self.root / "scripts/other.py").unlink()
        code, _, err = self.run_cli("--base", "HEAD")
        self.assertEqual(code, 2)
        self.assertIn("scripts/other.py", err)

    def test_a_failing_git_status_is_refused_not_read_as_clean(self):
        (self.root / ".git/index").write_bytes(b"corrupt")
        for call in (lambda: guard_rules._require_clean(self.root, ["scripts/guard.py"]), lambda: guard_rules._dirty_files(self.root)):
            with self.assertRaisesRegex(guard_rules.Refused, "git status failed"):
                call()

    def test_a_new_test_file_is_refused_even_when_git_hides_untracked_files(self):
        git(self.root, "config", "status.showUntrackedFiles", "no")
        self.write("scripts/test_new.py", "X = 1\n")
        with self.assertRaises(guard_rules.Refused):
            guard_rules._require_clean(self.root, ["scripts/guard.py", "scripts/test_*.py"])

    def test_an_untracked_or_ignored_explicit_target_is_refused_without_draft(self):
        self.write(".gitignore", "scripts/ign.py\n")
        self.write("scripts/ign.py", "X = (1, 2)\n")
        self.commit("ignore")
        code, _, err = self.run_cli("--all", "scripts/ign.py", "--tests", "test_guard")
        self.assertEqual(code, 2)
        self.assertIn("not tracked", err)


class OverlayTests(RepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.work = self.root.parent / (self.root.name + "-work")
        self.addCleanup(shutil.rmtree, self.work, True)
        shutil.copytree(self.root, self.work, ignore=shutil.ignore_patterns(".git"))

    def test_a_skipped_symlink_does_not_stop_later_files_being_copied(self):
        (self.root / "a_link").symlink_to("elsewhere")
        self.write("b.txt", "x\n")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertTrue((self.work / "b.txt").is_file())

    def test_a_modified_root_file_starting_with_d_is_not_a_deletion(self):
        self.write("Dockerfile", "x\n")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertTrue((self.work / "Dockerfile").is_file())

    def test_a_file_in_two_new_directories_is_copied(self):
        self.write("a/b/c.txt", "x\n")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertTrue((self.work / "a/b/c.txt").is_file())

    def test_a_path_with_a_space_is_copied_unquoted(self):
        self.write("conf/a b.txt", "x\n")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertTrue((self.work / "conf/a b.txt").is_file())

    def test_the_executable_bit_is_copied(self):
        self.write("scripts/x.sh", "x\n")
        (self.root / "scripts/x.sh").chmod(0o755)
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertTrue((self.work / "scripts/x.sh").stat().st_mode & 0o100)

    def test_an_ordinary_overlay_prints_no_skip_note(self):
        self.write("conf/v.txt", "x\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            guard_rules.overlay_working_files(self.root, self.work)
        self.assertEqual(err.getvalue(), "")

    def test_a_capital_d_in_a_path_is_not_a_deletion(self):
        self.write("conf/D.txt", "d\n")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertTrue((self.work / "conf/D.txt").is_file())

    def test_a_file_deleted_in_the_checkout_is_removed_from_the_copy(self):
        (self.root / "scripts/test_guard.py").unlink()
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertFalse((self.work / "scripts/test_guard.py").exists())

    def test_a_guard_that_reads_a_deleted_file_passes_the_draft_baseline(self):
        self.write("scripts/flag.txt", "x\n")
        self.write("scripts/test_flag.py", "import unittest\nfrom pathlib import Path\n\n\nclass T(unittest.TestCase):\n    def test_gone(self):\n        self.assertFalse(Path(__file__).with_name('flag.txt').exists())\n")
        self.commit("flag")
        (self.root / "scripts/flag.txt").unlink()
        code, out, err = self.run_cli("--draft", "--all", "scripts/guard.py", "--tests", "test_guard", "test_flag")
        self.assertEqual(code, 0, err + out)

    def test_a_staged_rename_moves_the_file_in_the_copy(self):
        git(self.root, "mv", "scripts/test_guard.py", "scripts/test_guard_b.py")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertFalse((self.work / "scripts/test_guard.py").exists())
        self.assertTrue((self.work / "scripts/test_guard_b.py").is_file())

    def test_a_dirty_file_outside_the_guard_directory_is_copied(self):
        self.write("conf/v.txt", "v1\n")
        self.commit("conf")
        self.write("conf/v.txt", "v2\n")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertEqual((self.work / "conf/v.txt").read_text(encoding="utf-8"), "v2\n")

    def test_an_untracked_file_in_a_new_directory_is_copied(self):
        self.write("scripts/newdir/data.txt", "d\n")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertEqual((self.work / "scripts/newdir/data.txt").read_text(encoding="utf-8"), "d\n")

    def test_the_overlay_skips_a_symlink_and_never_follows_it_out(self):
        outside = Path(self._tmp.name) / "elsewhere.txt"
        outside.write_text("secret\n", encoding="utf-8")
        (self.root / "scripts" / "link.py").symlink_to(outside)
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertFalse((self.work / "scripts" / "link.py").exists())
        self.assertEqual(outside.read_text(encoding="utf-8"), "secret\n")

    def test_a_file_staged_then_deleted_is_not_an_error(self):
        self.write("scripts/tmp.py", "X = 1\n")
        git(self.root, "add", "scripts/tmp.py")
        (self.root / "scripts/tmp.py").unlink()
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertFalse((self.work / "scripts/tmp.py").exists())

    def test_a_tracked_directory_replaced_by_a_file_is_copied_not_a_traceback(self):
        self.write("data/a.txt", "a\n")
        self.commit("data dir")
        shutil.copytree(self.root / "data", self.work / "data")
        shutil.rmtree(self.root / "data")
        self.write("data", "now a file\n")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertEqual((self.work / "data").read_text(encoding="utf-8"), "now a file\n")

    def test_a_symlink_to_a_directory_in_the_copy_is_replaced_not_followed(self):
        outside = Path(self._tmp.name) / "elsewhere_dir"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep\n", encoding="utf-8")
        (self.work / "scripts" / "linked").symlink_to(outside, target_is_directory=True)
        self.write("scripts/linked", "file\n")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertTrue((outside / "keep.txt").is_file())
        self.assertEqual((self.work / "scripts" / "linked").read_text(encoding="utf-8"), "file\n")

    def test_a_skipped_symlink_is_reported(self):
        outside = Path(self._tmp.name) / "elsewhere.txt"
        outside.write_text("x\n", encoding="utf-8")
        (self.root / "scripts" / "link.py").symlink_to(outside)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            guard_rules.overlay_working_files(self.root, self.work)
        self.assertIn("scripts/link.py", err.getvalue())

    def test_a_regular_file_replaces_a_symlink_in_the_copy_without_writing_through_it(self):
        outside = Path(self._tmp.name) / "elsewhere.txt"
        outside.write_text("secret\n", encoding="utf-8")
        (self.work / "scripts" / "link.py").symlink_to(outside)
        self.write("scripts/link.py", "new\n")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertEqual(outside.read_text(encoding="utf-8"), "secret\n")
        self.assertFalse((self.work / "scripts" / "link.py").is_symlink())
        self.assertEqual((self.work / "scripts" / "link.py").read_text(encoding="utf-8"), "new\n")

    def test_a_nested_repository_directory_is_skipped_rather_than_copied_as_a_file(self):
        nested = self.root / "scripts" / "nested"
        nested.mkdir()
        git(nested, "init", "-q")
        guard_rules.overlay_working_files(self.root, self.work)
        self.assertFalse((self.work / "scripts" / "nested").exists())


if __name__ == "__main__":
    unittest.main()
