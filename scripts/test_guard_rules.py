"""Tests for scripts/guard_rules.py, driven through its CLI against throwaway git repositories."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard_rules  # noqa: E402
from _git_env import clean_git_env  # noqa: E402

GUARD = '''\
import re

LIMIT = 5
SKIP = ("health", "ping", "ready")
PATTERN = re.compile(r"^(?:alpha|beta|gamma)-[0-9a-f]$")


def allow(count, name):
    if name in SKIP or count < LIMIT:
        return True
    try:
        return bool(PATTERN.search(name))
    except TypeError:
        return False
'''

TESTS = '''\
import unittest

import guard


class GuardTests(unittest.TestCase):
    def test_skipped_names_pass(self):
        self.assertTrue(guard.allow(99, "health"))
        self.assertTrue(guard.allow(99, "ping"))
        self.assertTrue(guard.allow(99, "ready"))

    def test_under_limit_passes(self):
        self.assertTrue(guard.allow(1, "zzz"))

    def test_pattern(self):
        self.assertTrue(guard.allow(9, "alpha-1"))
        self.assertTrue(guard.allow(9, "beta-a"))
        self.assertTrue(guard.allow(9, "gamma-f"))
        self.assertFalse(guard.allow(9, "delta-1"))
        self.assertFalse(guard.allow(9, "alpha-g"))
        self.assertFalse(guard.allow(9, "alpha-1x"))
        self.assertFalse(guard.allow(9, "xalpha-1"))
        self.assertIs(guard.allow(9, None), False)
'''


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, env=clean_git_env(), capture_output=True, text=True, check=True
    ).stdout


class RepoCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        git(self.root, "init", "-q")
        git(self.root, "config", "user.email", "a@example.invalid")
        git(self.root, "config", "user.name", "a")
        self.write("scripts/guard.py", GUARD)
        self.write("scripts/test_guard.py", TESTS)
        self.commit("base")
        self._cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, self._cwd)

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, msg: str) -> None:
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", msg)

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = guard_rules.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def listing(self, *argv: str) -> list[str]:
        code, out, _ = self.run_cli("--list", *argv)
        self.assertEqual(code, 0)
        return out.splitlines()


class EnumerationTests(RepoCase):
    def kinds(self, kind: str) -> list[str]:
        return [ln for ln in self.listing("--all", "scripts/guard.py") if f" {kind} " in ln]

    def test_test_rules_cover_if_and_the_try_free_condition(self):
        self.assertTrue(any("if test `name in SKIP or count < LIMIT` -> False" in ln for ln in self.kinds("test")))

    def test_assert_test_becomes_true(self):
        self.write("scripts/guard.py", "def f(x):\n    assert x > 1\n")
        out = self.listing("--all", "scripts/guard.py")
        self.assertTrue(any("assert `x > 1` -> True" in ln for ln in out))

    def test_operand_rules(self):
        self.assertEqual(len(self.kinds("operand")), 2)

    def test_element_rules(self):
        self.assertEqual(len([k for k in self.kinds("element") if "'health'" in k or "'ping'" in k or "'ready'" in k]), 3)

    def test_dict_keys_are_elements(self):
        self.write("scripts/guard.py", "TABLE = {'a': 1, 'b': 2}\n")
        self.assertEqual(len(self.kinds("element")), 2)

    def test_except_rules(self):
        self.assertEqual(len(self.kinds("except")), 1)

    def test_alternatives(self):
        self.assertEqual(len(self.kinds("alt")), 3)

    def test_anchors(self):
        self.assertEqual(len(self.kinds("anchor")), 2)

    def test_lookarounds(self):
        self.write("scripts/guard.py", 'import re\nP = re.compile(r"(?<=a)b(?!c)")\n')
        self.assertEqual(len(self.kinds("lookaround")), 2)

    def test_class_members_only_when_two_or_more(self):
        self.write("scripts/guard.py", 'import re\nP = re.compile(r"[a][bc-f]")\n')
        self.assertEqual(len(self.kinds("member")), 2)

    def test_verbose_pattern_is_manual(self):
        self.write("scripts/guard.py", "import re\nP = re.compile(r'a b', re.X)\n")
        self.assertTrue(any("manual" in ln and "verbose" in ln for ln in self.kinds("manual")))

    def test_computed_pattern_is_manual(self):
        self.write("scripts/guard.py", "import re\n\ndef f(x):\n    return re.search(f'{x}+', 'a')\n")
        self.assertTrue(any("computed or f-string" in ln for ln in self.kinds("manual")))

    def test_rules_outside_changed_lines_are_not_enumerated(self):
        self.write("scripts/guard.py", GUARD.replace("LIMIT = 5", "LIMIT = 6"))
        self.commit("tweak")
        lines = self.listing("--base", "HEAD~1", "scripts/guard.py")
        self.assertEqual(lines, [])

    def test_a_changed_element_pulls_in_its_siblings(self):
        self.write("scripts/guard.py", GUARD.replace('"ready")', '"ready", "live")'))
        self.commit("tweak")
        lines = self.listing("--base", "HEAD~1", "scripts/guard.py")
        self.assertEqual(len(lines), 4)
        self.assertTrue(all(" element " in ln for ln in lines))

    def test_root_mirror_is_skipped(self):
        self.write("template/scripts/guard.py", GUARD)
        self.commit("mirror")
        code, out, _ = self.run_cli("--list", "--all", "scripts/guard.py")
        self.assertEqual(code, 0)
        self.assertIn("mirror of template/scripts/guard.py", out)
        self.assertNotIn(" test ", out)

    def test_neutered_pattern_that_does_not_compile_is_manual(self):
        self.write("scripts/guard.py", 'import re\nP = re.compile(r"(?<=a)+")\n')
        out = self.listing("--all", "scripts/guard.py")
        self.assertTrue(any("lookaround" in ln and "manual: neutered pattern does not compile" in ln for ln in out), out)

    def test_alternatives_of_a_nested_group_are_separate_from_the_top_level(self):
        pats = [d for k, d, _ in guard_rules.regex_rules(r"(?:a|b)+|c")[0] if k == "alt"]
        self.assertEqual(pats, ["alternative 'a'", "alternative 'b'", "alternative '(?:a|b)+'", "alternative 'c'"])


class RunTests(RepoCase):
    def test_untested_alternative_reports_green_and_exits_1(self):
        # the test suite never exercises "gamma"
        self.write("scripts/test_guard.py", TESTS.replace('        self.assertTrue(guard.allow(9, "gamma-f"))\n', ""))
        self.commit("drop a case")
        code, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"alt alternative 'gamma': green")

    def test_all_red_exits_0(self):
        code, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertIn("guard-rules @", out)
        self.assertEqual(code, 0, out)

    def test_summary_line_names_counts_and_command(self):
        _, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertRegex(out, r"guard-rules @ [0-9a-f]+ \(base .+\): scripts/guard.py \d+ rules in the file: \d+ red, 0 green")
        self.assertIn("command: python3 scripts/guard_rules.py", out)

    def test_summary_carries_each_manual_reason(self):
        self.write("scripts/guard.py", GUARD + "\nV = re.compile(r'a b', re.X)\n")
        self.commit("verbose")
        _, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertRegex(out, r"manual \(line \d+: verbose pattern\)")

    def test_absolute_target_inside_the_repo_works_and_leaves_the_checkout_clean(self):
        code, out, _ = self.run_cli("--all", str(self.root / "scripts" / "guard.py"))
        self.assertEqual(code, 0, out)
        self.assertIn("scripts/guard.py", out)
        self.assertEqual(git(self.root, "status", "--porcelain").strip(), "")

    def test_target_outside_the_repo_is_refused_and_left_untouched(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        victim = Path(outside.name) / "guard.py"
        victim.write_text(GUARD, encoding="utf-8")
        (Path(outside.name) / "test_guard.py").write_text(TESTS, encoding="utf-8")
        for target in (str(victim), "../" + victim.parent.name + "/guard.py"):
            code, _, err = self.run_cli("--all", target)
            self.assertEqual(code, 2)
            self.assertIn("outside the repository", err)
        self.assertEqual(victim.read_text(encoding="utf-8"), GUARD)

    def test_a_write_outside_the_throwaway_worktree_is_refused(self):
        outside = Path(self._tmp.name) / "elsewhere"
        outside.mkdir()
        with self.assertRaises(guard_rules.Refused):
            guard_rules.run_rule(outside / "wt", str(outside / "guard.py"), GUARD, None, ["test_guard"], 30)
        self.assertFalse((outside / "guard.py").exists())

    def test_a_write_through_a_symlink_leaving_the_worktree_is_refused(self):
        # The default-target path hands `run_rule` a committed symlink by its textual name.
        outside = Path(self._tmp.name) / "elsewhere"
        outside.mkdir()
        victim = outside / "guard.py"
        victim.write_text("untouched\n", encoding="utf-8")
        work = self.root / "wt"  # `self.root` is resolved: a symlinked temp root would refuse the unmutated check too
        (work / "scripts").mkdir(parents=True)
        (work / "scripts" / "zz_guard.py").symlink_to(victim)
        with self.assertRaises(guard_rules.Refused):
            guard_rules.run_rule(work, "scripts/zz_guard.py", GUARD, None, ["test_guard"], 30)
        self.assertEqual(victim.read_text(encoding="utf-8"), "untouched\n")

    def test_dirty_tree_is_refused(self):
        self.write("scripts/guard.py", GUARD + "\n# edit\n")
        code, _, err = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 2)
        self.assertIn("not clean", err)

    def test_baseline_red_is_refused(self):
        self.write("scripts/test_guard.py", TESTS + "\n    def test_broken(self):\n        self.fail('x')\n")
        self.commit("break")
        code, _, err = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 2)
        self.assertIn("baseline not green", err)

    def test_unimportable_neutering_is_manual_not_red(self):
        self.write("scripts/guard.py", "def f():\n    pass\nK = [1, 2][0]\nX = (1,)\nY = X[0] + K\n" "import sys\nassert len(sys.argv) > 0 or True\nZ = {'a': 1}['a']\n")
        self.write("scripts/test_guard.py", "import unittest\nimport guard\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertEqual(guard.Z, 1)\n")
        self.commit("dict lookup")
        code, out, _ = self.run_cli("--all", "scripts/guard.py")
        # dropping the dict key makes `Z = {}['a']` raise at import time: manual, never red
        self.assertRegex(out, r"element drop key `'a'`: manual: neutered module does not import")

    def test_builder_checkout_is_untouched_when_a_test_run_raises(self):
        before = hashlib.sha256((self.root / "scripts/guard.py").read_bytes()).hexdigest()
        with mock.patch.object(guard_rules, "_run", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                self.run_cli("--all", "scripts/guard.py")
        after = hashlib.sha256((self.root / "scripts/guard.py").read_bytes()).hexdigest()
        self.assertEqual(before, after)
        self.assertEqual(git(self.root, "status", "--porcelain").strip(), "")
        self.assertNotIn("guard-rules-", git(self.root, "worktree", "list"))

    def test_timeout_is_not_red(self):
        real = guard_rules._run

        calls = {"n": 0}

        def second_run_times_out(cmd, cwd, timeout):
            if "unittest" in cmd:
                calls["n"] += 1
                if calls["n"] == 2:
                    return "timeout"
            return real(cmd, cwd, timeout)

        with mock.patch.object(guard_rules, "_run", side_effect=second_run_times_out):
            code, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 1)
        self.assertIn(": timeout", out)
        self.assertNotIn("red: timeout", out)

    def test_no_tests_found_is_refused(self):
        self.write("scripts/lonely.py", "X = 1 if True else 2\n")
        self.commit("lonely")
        code, _, err = self.run_cli("--all", "scripts/lonely.py")
        self.assertEqual(code, 2)
        self.assertIn("no tests found", err)

    def test_tests_flag_overrides_discovery(self):
        self.write("scripts/lonely.py", "X = 1 if True else 2\n")
        self.commit("lonely")
        code, out, err = self.run_cli("--all", "scripts/lonely.py", "--tests", "test_guard")
        self.assertIn("lonely.py", out, err)

    def test_default_targets_are_changed_script_files_only(self):
        self.write("scripts/guard.py", GUARD.replace('"ready")', '"ready", "live")'))
        self.write("scripts/test_guard.py", TESTS + "\n")
        self.write("docs/notes.py", "X = 1\n")
        self.commit("tweak")
        self.assertEqual(guard_rules.default_targets(self.root, "HEAD~1"), ["scripts/guard.py"])


def neutered(pattern: str, kind: str) -> list[str]:
    return [n for k, _, n in guard_rules.regex_rules(pattern)[0] if k == kind]


class RegexScannerTests(unittest.TestCase):
    def test_verbose_patterns_are_manual(self):
        self.assertEqual(guard_rules.regex_rules("(?x) a b"), ([], "verbose pattern"))
        self.assertEqual(guard_rules.regex_rules("(?ix) a"), ([], "verbose pattern"))
        self.assertEqual(guard_rules.regex_rules("(?i)ab")[1], "")

    def test_anchor_escapes_but_not_other_escapes(self):
        self.assertEqual(neutered(r"\Aa\Z", "anchor"), [r"a\Z", r"\Aa"])
        self.assertEqual(neutered(r"\ba\B", "anchor"), [r"a\B", r"\ba"])
        self.assertEqual(neutered(r"\d\^", "anchor"), [])

    def test_class_members(self):
        self.assertEqual(neutered("[ab]", "member"), ["[b]", "[a]"])
        self.assertEqual(neutered("[a-cx]", "member"), ["[x]", "[a-c]"])
        self.assertEqual(neutered("[^ab]", "member"), ["[^b]", "[^a]"])
        self.assertEqual(neutered("[]a]", "member"), ["[a]", "[]]"])
        self.assertEqual(neutered(r"[a\]b]", "member"), [r"[\]b]", "[ab]", r"[a\]]"])
        self.assertEqual(neutered("[a-]", "member"), ["[-]", "[a]"])
        self.assertEqual(neutered("[a]", "member"), [])

    def test_escapes_are_one_member_each(self):
        self.assertEqual(neutered(r"[a\x41]", "member"), [r"[\x41]", r"[a]"])
        self.assertEqual(neutered(r"[\u00e9a]", "member"), ["[a]", r"[\u00e9]"])
        self.assertEqual(neutered(r"[\U0001F600a]", "member"), ["[a]", r"[\U0001F600]"])
        self.assertEqual(neutered(r"[\N{BULLET}a]", "member"), ["[a]", r"[\N{BULLET}]"])
        self.assertEqual(neutered(r"[\101a]", "member"), ["[a]", r"[\101]"])
        self.assertEqual(neutered(r"[\x41-\x5ab]", "member"), ["[b]", r"[\x41-\x5a]"])

    def test_a_name_escape_needs_its_own_braces(self):
        self.assertEqual(len(neutered(r"[\da}b]", "member")), 4)
        self.assertEqual(len(neutered(r"[\N{a]b]", "member")), 3)

    def test_class_contents_are_not_anchors_or_groups(self):
        self.assertEqual(neutered("[^$(|]", "anchor"), [])
        self.assertEqual(neutered("[(|)]", "alt"), [])

    def test_alternatives_in_every_group_form(self):
        for opener in ("(?:", "(?P<n>", "(?i:", "(", "(?=", "(?!", "(?<=", "(?<!"):
            self.assertEqual(neutered(f"x{opener}a|b)y", "alt"), [f"x{opener}b)y", f"x{opener}a)y"], opener)

    def test_three_alternatives_drop_one_at_a_time(self):
        self.assertEqual(neutered("a|b|c", "alt"), ["b|c", "a|c", "a|b"])

    def test_flag_only_group_and_comment_do_not_open_a_frame(self):
        self.assertEqual(neutered("(?i)a|b", "alt"), ["b", "(?i)a"])
        self.assertEqual(neutered("(?#note)a|b", "alt"), ["b", "(?#note)a"])
        self.assertEqual(neutered("x(?i)a|b", "alt"), ["b", "x(?i)a"])

    def test_lookarounds_in_every_form(self):
        for opener in ("(?=", "(?!", "(?<=", "(?<!"):
            self.assertEqual(neutered(f"x{opener}a)y", "lookaround"), ["xy"], opener)
        self.assertEqual(neutered("x(?:a)y", "lookaround"), [])
        self.assertEqual(neutered("x(?P<n>a)y", "lookaround"), [])

    def test_an_unbalanced_close_paren_does_not_raise(self):
        self.assertEqual(guard_rules.regex_rules("a)b|c")[1], "")

    def test_truncated_patterns_do_not_raise_or_hang(self):
        for pattern in ("[", "[^", "[a", "[a-", "[]", "(?i:a", "(?i", "(?P<n", "(?P<n>a|b", "(?=", "(", "(?", "\\"):
            guard_rules.regex_rules(pattern)

    def test_unterminated_group_is_skipped_not_scanned(self):
        self.assertEqual(neutered("(?i:a|b", "alt"), [])

    def test_inline_uppercase_flag_letters_still_find_verbose(self):
        self.assertEqual(guard_rules.regex_rules("(?Lx)a b")[1], "verbose pattern")

    def test_named_group_backreference_is_not_a_group(self):
        self.assertEqual(neutered("(?P<n>a)(?P=n)|b", "alt"), ["b", "(?P<n>a)(?P=n)"])

    def test_conditional_group_alternatives(self):
        self.assertEqual(neutered("(a)(?(1)b|c)", "alt"), ["(a)(?(1)c)", "(a)(?(1)b)"])

    def test_anchors_caret_and_dollar(self):
        self.assertEqual(neutered("^a$", "anchor"), ["a$", "^a"])

    def test_nested_group_alternatives_do_not_leak_to_the_outer_group(self):
        self.assertEqual(neutered("(?:a|b)+|c", "alt"), ["(?:b)+|c", "(?:a)+|c", "c", "(?:a|b)+"])


class PythonRuleTests(unittest.TestCase):
    def rules(self, source: str, lines: set[int] | None = None):
        return guard_rules.enumerate_rules(source, lines)

    def descs(self, source: str, kind: str):
        return [r.desc for r in self.rules(source) if r.kind == kind]

    def test_every_listed_re_function_is_found(self):
        for fn in ("compile", "search", "match", "fullmatch", "sub", "subn", "split", "findall", "finditer"):
            kinds = [r.kind for r in self.rules(f"import re\nre.{fn}('a|b', 'x')\n")]
            self.assertEqual(kinds.count("alt"), 2, fn)

    def test_other_receivers_and_functions_are_not_patterns(self):
        self.assertEqual(self.rules("import re\nfoo.match('a|b', 'x')\nre.escape('a|b')\nbar().compile('a|b')\n"), [])

    def test_pattern_keyword_and_named_constant_are_found(self):
        self.assertEqual(len(self.descs("import re\nre.compile(pattern='a|b')\n", "alt")), 2)
        self.assertEqual(len(self.descs("import re\nP = 'a|b'\nre.compile(P)\n", "alt")), 2)
        self.assertEqual(len(self.descs("import re\nP = 'a|b'\nre.compile(Q)\n", "alt")), 0)

    def test_a_constant_not_used_as_a_pattern_is_not_one(self):
        self.assertEqual(self.rules("P = 'a|b'\nprint(P)\n"), [])

    def test_non_string_pattern_is_manual(self):
        reasons = [r.manual for r in self.rules("import re\nre.compile(b'a')\n")]
        self.assertEqual(reasons, ["computed or f-string pattern"])

    def test_verbose_flag_spellings_are_manual(self):
        for flag in ("re.X", "re.VERBOSE", "flags=re.VERBOSE", "re.I | re.X", "VERBOSE", "X"):
            reasons = [r.manual for r in self.rules(f"import re\nre.compile('a b', {flag})\n")]
            self.assertEqual(reasons, ["verbose pattern"], flag)
        self.assertEqual(self.rules("import re\nre.compile('a', re.I)\n"), [])

    def test_while_and_conditional_expression_tests(self):
        self.assertEqual(self.descs("while x:\n    pass\n", "test"), ["while test `x` -> False"])
        self.assertEqual(self.descs("y = 1 if x else 2\n", "test"), ["ifexp test `x` -> False"])

    def test_and_or_operands_name_their_operator(self):
        self.assertEqual(self.descs("z = a and b\n", "operand"), ["drop and operand `a`", "drop and operand `b`"])
        self.assertEqual(self.descs("z = a or b\n", "operand"), ["drop or operand `a`", "drop or operand `b`"])

    def test_list_set_tuple_elements_but_not_assignment_targets(self):
        self.assertEqual(len(self.descs("x = [1, 2]\n", "element")), 2)
        self.assertEqual(len(self.descs("x = {1, 2}\n", "element")), 2)
        self.assertEqual(len(self.descs("x = (1, 2)\n", "element")), 2)
        self.assertEqual(self.descs("a, b = f()\n", "element"), [])

    def test_annotations_are_not_rules(self):
        src = "def f(a: tuple[int, int], b: int = 1) -> list[int, str]:\n    x: dict[str, int] = {}\n    return x\n"
        self.assertEqual(self.rules(src), [])

    def test_an_except_body_statement_per_statement(self):
        src = "try:\n    pass\nexcept E:\n    a()\n    b()\n"
        self.assertEqual(len(self.descs(src, "except")), 2)

    def test_scope_is_the_governing_node_not_the_whole_statement(self):
        src = "if x:\n    y = (1,\n         2)\n"
        self.assertEqual(self.rules(src, {1}).__len__(), 1)  # the test only
        self.assertEqual(len(self.rules(src, {3})), 2)  # a line of the tuple pulls in both elements
        self.assertEqual(self.rules(src, {9}), [])

    def test_async_function_annotations_are_not_rules(self):
        self.assertEqual(self.rules("async def f() -> tuple[int, int]:\n    return 1\n"), [])

    def test_inline_verbose_constant_is_a_manual_rule(self):
        rules = self.rules("import re\nP = re.compile('(?x) a b')\n")
        self.assertEqual([r.manual for r in rules], ["verbose pattern"])
        self.assertEqual(rules[0].desc, "regex constant")

    def test_rules_are_ordered_by_line_then_node(self):
        src = "import re\nP = re.compile(r'^(?:a|b)[0-9a-f]$')\nQ = (3, 4) if P else (1, 2)\n"
        order = [(r.line, r.kind) for r in self.rules(src)]
        self.assertEqual(order, sorted(order, key=lambda lk: lk[0]))
        self.assertEqual([k for ln, k in order if ln == 2], ["anchor", "alt", "alt", "member", "member", "anchor"])

    def test_changed_lines_ignore_other_files_and_header_text_in_a_body_line(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            git(root, "init", "-q")
            git(root, "config", "user.email", "a@example.invalid")
            git(root, "config", "user.name", "a")
            (root / "f.py").write_text("a = 1\nb = 2\n")
            (root / "g.py").write_text("c = 1\nd = 2\ne = 3\n")
            git(root, "add", "-A")
            git(root, "commit", "-q", "-m", "one")
            (root / "f.py").write_text("a = 1\nb = '@@ -1 +99 @@'\n")
            (root / "g.py").write_text("c = 0\nd = 2\ne = 0\n")
            git(root, "commit", "-qam", "two")
            self.assertEqual(guard_rules.changed_lines(root, "HEAD~1", "f.py"), {2})
            git(root, "branch", "f.py", "HEAD~1")
            self.assertEqual(guard_rules.changed_lines(root, "HEAD~1", "f.py"), {2})

    def test_changed_lines_parse_a_hunk_without_a_count(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            git(root, "init", "-q")
            git(root, "config", "user.email", "a@example.invalid")
            git(root, "config", "user.name", "a")
            (root / "f.py").write_text("a = 1\nb = 2\nc = 3\nd = 4\n")
            git(root, "add", "-A")
            git(root, "commit", "-q", "-m", "one")
            (root / "f.py").write_text("a = 9\nb = 2\nc = 8\nd = 7\n")
            git(root, "commit", "-qam", "two")
            self.assertEqual(guard_rules.changed_lines(root, "HEAD~1", "f.py"), {1, 3, 4})


class DriverEdgeTests(RepoCase):
    def test_not_a_git_repository_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            code, _, err = self.run_cli("--list", "x.py")
        self.assertEqual(code, 2)
        self.assertIn("not inside a git repository", err)

    def test_unknown_base_is_refused_when_listing_default_targets(self):
        code, _, err = self.run_cli("--list", "--base", "no-such-ref")
        self.assertEqual(code, 2)
        self.assertIn("cannot diff against no-such-ref", err)

    def test_worktree_creation_failure_is_refused(self):
        real = guard_rules._git

        def fail_worktree_add(args, cwd):
            if args[:2] == ["worktree", "add"]:
                return subprocess.CompletedProcess(args, 1, "", "no room")
            return real(args, cwd)

        with mock.patch.object(guard_rules, "_git", side_effect=fail_worktree_add):
            code, _, err = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 2)
        self.assertIn("cannot create the throwaway worktree: no room", err)

    def test_git_that_cannot_run_is_refused(self):
        with mock.patch.object(guard_rules.subprocess, "run", side_effect=OSError("gone")):
            with self.assertRaises(guard_rules.Refused):
                guard_rules._git(["status"], self.root)

    def test_no_temporary_directory_is_left_behind(self):
        scratch = self.root.parent / f"{self.root.name}-tmp"
        scratch.mkdir()
        self.addCleanup(shutil.rmtree, scratch, True)
        with mock.patch.object(tempfile, "tempdir", str(scratch)):
            self.run_cli("--all", "scripts/guard.py")
            self.run_cli("--list", "--all", "scripts/guard.py")
        self.assertEqual(list(scratch.iterdir()), [])

    def test_list_mode_never_requires_a_clean_tree(self):
        self.write("scripts/guard.py", GUARD + "\n# edit\n")
        code, out, _ = self.run_cli("--list", "--all", "scripts/guard.py")
        self.assertEqual(code, 0)
        self.assertIn("scripts/guard.py:", out)

    def test_main_reads_sys_argv_by_default(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["guard_rules.py", "--list", "--all", "scripts/guard.py"]):
            with contextlib.redirect_stdout(out):
                self.assertEqual(guard_rules.main(), 0)
        self.assertIn("scripts/guard.py:", out.getvalue())

    def test_script_entry_point_runs(self):
        done = subprocess.run(
            [sys.executable, str(Path(guard_rules.__file__)), "--list", "--all", "scripts/guard.py"],
            cwd=self.root, env=clean_git_env(), capture_output=True, text=True, check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("scripts/guard.py:", done.stdout)

    def test_summary_names_the_base_and_each_manual_item(self):
        self.write("scripts/guard.py", GUARD + "\nV = re.compile(r'a b', re.X)\n")
        self.commit("verbose")
        _, out, _ = self.run_cli("--all", "scripts/guard.py")
        self.assertIn("(base origin/main)", out)
        self.assertRegex(out, r"\b1 manual \(line \d+: verbose pattern\)")

    def test_a_timeout_is_counted_in_the_summary(self):
        self.write("scripts/guard.py", "OK = True if True else False\n")
        self.write(
            "scripts/test_guard.py",
            "import time\nimport unittest\n\nimport guard\n\n\nclass T(unittest.TestCase):\n"
            "    def test_x(self):\n        if not guard.OK:\n            time.sleep(30)\n",
        )
        self.commit("slow when neutered")
        code, out, _ = self.run_cli("--all", "scripts/guard.py", "--timeout", "2")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"if.* test .*: timeout")
        self.assertIn("1 timeout", out)

    def test_default_targets_filter_by_suffix_directory_prefix_and_status(self):
        self.write("template/scripts/a.py", "X = 1\n")
        self.write("scripts/b.txt", "x\n")
        self.write("scripts/sub/c.py", "X = 1\n")
        self.write("scripts/test_d.py", "X = 1\n")
        self.write("scripts/e.py", "X = 1\n")
        self.commit("add")
        git(self.root, "rm", "-q", "scripts/e.py")
        self.commit("remove")
        self.assertEqual(guard_rules.default_targets(self.root, "HEAD~2"), ["template/scripts/a.py"])

    def test_a_deleted_file_is_not_a_default_target(self):
        self.write("scripts/e.py", "X = 1\n")
        self.commit("add")
        git(self.root, "rm", "-q", "scripts/e.py")
        self.commit("remove")
        self.assertEqual(guard_rules.default_targets(self.root, "HEAD~1"), [])

    def test_summary_names_short_shas_for_head_and_base(self):
        self.write("scripts/guard.py", GUARD.replace('"ready")', '"ready", "live")'))
        self.commit("tweak")
        _, out, _ = self.run_cli("scripts/guard.py", "--base", "HEAD~1")
        self.assertRegex(out, r"guard-rules @ [0-9a-f]{7,12} \(base [0-9a-f]{7,12}\): ")

    def test_an_unrelated_dirty_file_does_not_block_a_run(self):
        self.write("docs/notes.txt", "dirty\n")
        code, out, err = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 0, err)

    def test_a_branch_named_like_the_target_directory_does_not_confuse_git(self):
        git(self.root, "branch", "scripts")
        code, out, err = self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(code, 0, err)

    def test_tests_flag_runs_only_the_named_modules(self):
        self.write("scripts/test_unrelated.py", "import unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail('x')\n")
        self.commit("unrelated failing test")
        code, _, err = self.run_cli("--all", "scripts/guard.py", "--tests", "test_guard")
        self.assertEqual(code, 0, err)

    def test_a_run_leaves_no_branch_or_worktree_behind(self):
        branches = git(self.root, "branch", "--list")
        self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(git(self.root, "branch", "--list"), branches)
        self.assertEqual(len(git(self.root, "worktree", "list").strip().splitlines()), 1)

    def test_a_worktree_registration_whose_directory_vanished_is_pruned(self):
        real = guard_rules._git

        def no_remove(args, cwd):
            if args[:2] == ["worktree", "remove"]:
                return subprocess.CompletedProcess(args, 0, "", "")
            return real(args, cwd)

        with mock.patch.object(guard_rules, "_git", side_effect=no_remove):
            self.run_cli("--all", "scripts/guard.py")
        self.assertEqual(len(git(self.root, "worktree", "list").strip().splitlines()), 1)

    def test_no_worktree_is_made_for_list_mode_or_when_every_target_is_a_mirror(self):
        calls = []
        real = guard_rules._git

        def spy(args, cwd):
            calls.append(args[:2])
            return real(args, cwd)

        self.write("template/scripts/guard.py", GUARD)
        self.commit("mirror")
        with mock.patch.object(guard_rules, "_git", side_effect=spy):
            self.run_cli("--list", "--all", "scripts/guard.py")
            self.run_cli("--all", "scripts/guard.py")
        self.assertNotIn(["worktree", "add"], calls)

    def test_running_from_a_subdirectory_finds_the_repository_root(self):
        os.chdir(self.root / "scripts")
        code, out, _ = self.run_cli("--list", "--all", "scripts/guard.py")
        self.assertEqual(code, 0)
        self.assertIn("scripts/guard.py:", out)

    def test_child_python_never_writes_bytecode_and_stops_at_the_first_failure(self):
        seen = []
        real = guard_rules._run

        def spy(cmd, cwd, timeout):
            seen.append(cmd)
            return real(cmd, cwd, timeout)

        with mock.patch.object(guard_rules, "_run", side_effect=spy):
            self.run_cli("--all", "scripts/guard.py")
        self.assertTrue(seen)
        self.assertTrue(all(cmd[1] == "-B" for cmd in seen))
        self.assertTrue(all("-f" in cmd for cmd in seen if "unittest" in cmd))

    def test_a_non_constant_assignment_is_not_a_pattern_and_is_reported_manual(self):
        src = "import re\nP = make()\nre.compile(P)\n"
        self.assertEqual([r.manual for r in guard_rules.enumerate_rules(src, None)], ["computed or f-string pattern"])

    def test_a_git_timeout_is_a_refusal(self):
        with mock.patch.object(guard_rules.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 1)):
            with self.assertRaises(guard_rules.Refused):
                guard_rules._git(["status"], self.root)

    def test_find_tests_needs_a_word_boundary_on_both_sides(self):
        self.write("scripts/test_prefix.py", "import xguard\n")
        self.write("scripts/test_suffix.py", "import guardx\n")
        self.commit("near misses")
        self.assertEqual(guard_rules.find_tests(self.root / "scripts", "guard"), ["test_guard"])

    def test_a_root_file_differing_from_its_template_twin_is_not_a_mirror(self):
        self.write("template/scripts/guard.py", GUARD + "\n# differs\n")
        self.commit("twin")
        self.assertIsNone(guard_rules.mirror_of(self.root, "scripts/guard.py"))
        self.assertIsNone(guard_rules.mirror_of(self.root, "template/scripts/guard.py"))
        self.assertIsNone(guard_rules.mirror_of(self.root, "scripts/lonely.py")) if (self.root / "scripts/lonely.py").exists() else None

    def test_tests_are_found_by_word_not_substring(self):
        self.write("scripts/test_other.py", "import guard_extra\n")
        self.write("scripts/test_more.py", "from guard import allow\n")
        self.commit("tests")
        found = guard_rules.find_tests(self.root / "scripts", "guard")
        self.assertEqual(found, ["test_more", "test_guard"])
        self.assertEqual(guard_rules.find_tests(self.root / "scripts", "absent"), [])

    def test_a_test_module_that_is_the_target_stem_is_listed_once(self):
        self.assertEqual(guard_rules.find_tests(self.root / "scripts", "guard"), ["test_guard"])


class NeuterTests(unittest.TestCase):
    def test_a_neutered_assert_no_longer_fails(self):
        source = "def f(x):\n    assert x > 1\n    return x\n"
        (rule,) = [r for r in guard_rules.enumerate_rules(source, None) if r.kind == "test"]
        original: dict = {}
        exec(guard_rules.neuter(source, None), original)
        with self.assertRaises(AssertionError):
            original["f"](0)
        neutered_ns: dict = {}
        exec(guard_rules.neuter(source, rule), neutered_ns)
        self.assertEqual(neutered_ns["f"](0), 0)

    def test_round_trip_keeps_behaviour(self):
        ns: dict = {}
        exec(guard_rules.neuter(GUARD, None), ns)
        self.assertTrue(ns["allow"](9, "alpha-1"))

    def test_each_rule_changes_the_source(self):
        base = guard_rules.neuter(GUARD, None)
        for rule in guard_rules.enumerate_rules(GUARD, None):
            if rule.manual:
                continue
            self.assertNotEqual(guard_rules.neuter(GUARD, rule), base, rule.desc)


if __name__ == "__main__":
    unittest.main()
