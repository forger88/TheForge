"""Guard tests for standing_parent.py. Standalone: python3 scripts/test_standing_parent.py

The decision functions run over plain dicts and the CLI over an in-memory fake of the `gh api`
calls it makes, so nothing here needs a network. Each test names the rule it pins and goes red
when that rule is removed alone.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import standing_parent as sp  # noqa: E402
from bootstrap import STANDING  # noqa: E402


def sub(number: int, *, labels: tuple[str, ...] = (), body: str = "", state: str = "open") -> dict:
    return {"number": number, "id": number * 10, "title": f"t{number}", "state": state, "body": body, "labels": [{"name": n} for n in labels]}


def link(number: int, parent: int) -> dict:
    return sub(number, labels=("epic",), body=f"Continuation of #{parent}\n\nSame purpose.")


HOME = "o/r"


def ref(repo: str, number: int | str) -> str:
    return f"{repo}#{number}"


def foreign(repo: str, number: int, **kwargs) -> dict:
    """An issue of another repository, as the sub-issues API returns it, with its `repository_url`."""
    return dict(sub(number, **kwargs), id=1_000_000 + zlib.crc32(repo.encode()) % 1000 * 1000 + number, repository_url=f"https://api.github.com/repos/{repo}")


class FakeGh:
    """An in-memory stand-in for the `gh api` calls: issues, sub-issue lists, and the writes made."""

    def __init__(self, subs: dict[int, list[dict]], issues: dict[int, dict], others: dict[tuple[str, int], dict] | None = None, home: str = HOME) -> None:
        self.subs, self.issues, self.calls, self.others, self.home = subs, issues, [], others or {}, home

    def __call__(self, *args: str):
        self.calls.append(args)
        if args[0] == "--paginate":
            parent = int(args[2].split("/issues/")[1].split("/")[0])
            return [self.subs.get(parent, [])]
        if args[0] == "-X" and args[1] == "POST" and args[2].endswith("/issues"):
            fields = [a for a in args if a.startswith(("title=", "body=", "labels[]="))]
            number = 900 + len(self.issues)
            self.issues[number] = dict(sub(number), **{"id": number * 10, "title": fields[0][6:], "body": fields[1][5:]})
            self.subs.setdefault(number, [])
            return self.issues[number]
        if args[0] == "-X":
            parent = int(args[2].split("/issues/")[1].split("/")[0])
            sid = int(args[-1].split("=")[1])
            target = next(i for i in [*self.issues.values(), *self.others.values()] if i["id"] == sid)
            if args[1] == "POST":
                self.subs.setdefault(parent, []).append(target)
            else:
                self.subs[parent] = [s for s in self.subs[parent] if s["id"] != sid]
            return None
        _, owner, name, _, number = args[0].split("/")
        if f"{owner}/{name}" != self.home:
            return self.others[(f"{owner}/{name}", int(number))]
        return self.issues[int(number)]


def world(held: int = 3, with_link: bool = False) -> FakeGh:
    original = dict(sub(1, labels=("epic",), body=f"intro\n\n{STANDING}"), title="Tracker")
    subs = {1: [sub(100 + i) for i in range(held)]}
    issues = {1: original, **{s["number"]: s for s in subs[1]}, 7: sub(7)}
    if with_link:
        subs[1].append(link(2, 1))
        subs[2] = [sub(200 + i) for i in range(2)]
        issues[2] = dict(link(2, 1), title="Tracker (2)")
        issues.update({s["number"]: s for s in subs[2]})
    return FakeGh(subs, issues)


class Discovery(unittest.TestCase):
    def test_a_multi_digit_parent_is_read_whole(self) -> None:
        """Guard: red if the marker pattern reads only one digit of the parent number."""
        parent = 12345
        self.assertEqual(sp.continuation_parent(f"Continuation of #{parent}\n\nSame purpose."), parent)
        self.assertIsNone(sp.continuation_parent(f"Continuation of #{parent}x"))

    def test_marker_must_name_the_immediate_parent_and_come_first(self) -> None:
        """Guard: red if a marker naming another parent, or one not on the first non-blank line, is followed."""
        self.assertEqual(sp.continuation_parent("\n\nContinuation of #5 and more"), 5)
        self.assertIsNone(sp.continuation_parent("Intro\nContinuation of #5"))
        self.assertIsNone(sp.next_link(1, [link(2, 9)], HOME))
        self.assertEqual(sp.next_link(1, [link(2, 1)], HOME), 2)

    def test_epic_label_is_required(self) -> None:
        """Guard: red if an ordinary ticket quoting the marker line is followed as a continuation."""
        self.assertIsNone(sp.next_link(1, [sub(2, body="Continuation of #1")], HOME))

    def test_two_continuations_raise(self) -> None:
        """Guard: red if a forked chain is resolved silently by picking one."""
        with self.assertRaises(RuntimeError):
            sp.next_link(1, [link(2, 1), link(3, 1)], HOME)

    def test_a_loop_raises(self) -> None:
        """Guard: red if resolve_chain stops detecting a link that points back into the chain."""
        subs = {1: [link(2, 1)], 2: [link(1, 2)]}
        with self.assertRaises(RuntimeError):
            sp.resolve_chain(1, lambda n: subs[n], HOME)

    def test_chain_follows_to_the_tail(self) -> None:
        subs = {1: [link(2, 1)], 2: [link(3, 2)], 3: []}
        self.assertEqual(sp.resolve_chain(1, lambda n: subs[n], HOME), [1, 2, 3])


class Threshold(unittest.TestCase):
    def test_fires_at_99_not_98(self) -> None:
        """Guard: red if the threshold moves off CAP - 1."""
        self.assertFalse(sp.needs_continuation(98))
        self.assertTrue(sp.needs_continuation(99))

    def test_title_counts_the_original_as_one(self) -> None:
        self.assertEqual(sp.continuation_title("Tracker", 2), "Tracker (2)")
        self.assertEqual(sp.continuation_title("Tracker (2)", 3), "Tracker (3)")

    def test_body_carries_standing_sentence_only_when_given(self) -> None:
        self.assertIn(STANDING, sp.continuation_body(1, STANDING))
        self.assertNotIn("standing", sp.continuation_body(1, None))
        self.assertTrue(sp.continuation_body(1, None).startswith("Continuation of #1\n"))


class Members(unittest.TestCase):
    def test_links_are_excluded_and_members_deduplicated(self) -> None:
        """Guard: red if a continuation link is listed as a member, or a ticket held by two shards is listed twice."""
        by_parent = {1: [sub(5), link(2, 1)], 2: [sub(5), sub(6, state="closed")]}
        self.assertEqual([s["number"] for s in sp.members([1, 2], by_parent, home=HOME)], [5, 6])
        self.assertEqual([s["number"] for s in sp.members([1, 2], by_parent, "closed", home=HOME)], [6])


class Cli(unittest.TestCase):
    def run_cli(self, fake: FakeGh, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(sp, "gh", fake), mock.patch.object(sp, "repo_slug", return_value="o/r"), redirect_stdout(out):
            return sp.main(list(argv)), out.getvalue()

    def test_link_opens_then_links_at_99(self) -> None:
        """Guard: red if the writer links the child into a full tail, or skips opening the continuation."""
        fake = world(held=99)
        self.assertEqual(self.run_cli(fake, "link", "1", "7")[0], 0)
        cont = next(n for n in fake.issues if n >= 900)
        self.assertEqual([s["number"] for s in fake.subs[1]][-1], cont)
        self.assertEqual([s["number"] for s in fake.subs[cont]], [7])
        self.assertTrue(fake.issues[cont]["body"].startswith("Continuation of #1"))
        self.assertEqual(fake.issues[cont]["title"], "Tracker (2)")

    def test_link_below_threshold_just_links(self) -> None:
        fake = world(held=98)
        self.assertEqual(self.run_cli(fake, "link", "1", "7")[0], 0)
        self.assertEqual(len(fake.subs[1]), 99)
        self.assertFalse(any(n >= 900 for n in fake.issues))

    def test_link_is_a_noop_for_a_child_already_in_the_chain(self) -> None:
        """Guard: red if link re-adds a child a continuation already holds."""
        fake = world(with_link=True)
        self.assertEqual(self.run_cli(fake, "link", "1", "200")[0], 0)
        self.assertFalse([c for c in fake.calls if c[0] == "-X"])

    def test_link_goes_to_the_tail(self) -> None:
        fake = world(with_link=True)
        self.run_cli(fake, "link", "1", "7")
        self.assertEqual([s["number"] for s in fake.subs[2]][-1], 7)

    def test_full_parent_with_no_continuation_refuses(self) -> None:
        """Guard: red if a parent already at the cap silently attempts the link."""
        fake = world(held=100)
        self.assertEqual(self.run_cli(fake, "link", "1", "7")[0], 2)
        self.assertFalse([c for c in fake.calls if c[0] == "-X"])

    def test_full_parent_refusal_names_the_recovery_path(self) -> None:
        """Guard: red if the refusal at 100 stops saying why no continuation can open and how to free a slot."""
        fake, err = world(held=100), io.StringIO()
        with redirect_stderr(err):
            self.run_cli(fake, "link", "1", "7")
        self.assertIn("opening one needs a free slot", err.getvalue())
        self.assertIn("detach 1 <child>", err.getvalue())

    def test_a_tail_freed_back_to_99_opens_the_continuation_on_the_next_link(self) -> None:
        """Guard: red if detaching one child from a full tail does not let link recover by opening a continuation."""
        fake = world(held=100)
        self.assertEqual(self.run_cli(fake, "detach", "1", "100")[0], 0)
        self.assertEqual(self.run_cli(fake, "link", "1", "7")[0], 0)
        cont = next(n for n in fake.issues if n >= 900)
        self.assertEqual([s["number"] for s in fake.subs[cont]], [7])

    def test_children_excludes_links_and_spans_shards(self) -> None:
        fake = world(held=2, with_link=True)
        code, out = self.run_cli(fake, "children", "1", "--state", "all")
        self.assertEqual(code, 0)
        self.assertEqual([__import__("json").loads(l)["number"] for l in out.splitlines()], [100, 101, 200, 201])

    def test_detach_removes_from_the_shard_that_holds_it(self) -> None:
        """Guard: red if detach targets the original parent instead of the shard holding the child."""
        fake = world(with_link=True)
        self.assertEqual(self.run_cli(fake, "detach", "1", "200")[0], 0)
        self.assertEqual([s["number"] for s in fake.subs[2]], [201])
        self.assertIn("repos/o/r/issues/2/sub_issue", [c[2] for c in fake.calls if c[0] == "-X"])

    def test_non_numeric_arguments_are_refused_before_gh(self) -> None:
        """Guard: red if an argument reaches a gh path without the numeric check."""
        fake = world()
        for argv in (("link", "1", "../x"), ("link", "1", "-5"), ("detach", "1", "o/r#1x"), ("link", "1", "../x#1"), ("detach", "+1", "2"), ("chain", "a"), ("children", "1", "--state", "bogus"), ("nope",)):
            with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
                self.assertEqual(self.run_cli(fake, *argv)[0], 2, argv)
        self.assertEqual(fake.calls, [])


class Details(unittest.TestCase):
    def test_marker_edges(self) -> None:
        """Guard: red if the marker accepts a number with trailing word characters, or a missing body."""
        self.assertIsNone(sp.continuation_parent("Continuation of #5x"))
        self.assertIsNone(sp.continuation_parent(None))
        self.assertIsNone(sp.continuation_parent("   \n"))

    def test_title_suffix_is_stripped_only_at_the_end(self) -> None:
        self.assertEqual(sp.continuation_title("Tracker (2) extra", 3), "Tracker (2) extra (3)")

    def test_loop_message_names_the_repeated_link(self) -> None:
        subs = {1: [link(2, 1)], 2: [link(1, 2)]}
        with self.assertRaisesRegex(RuntimeError, r"#1.*\[1, 2, 1\]"):
            sp.resolve_chain(1, lambda n: subs[n], HOME)

    def test_continuation_body_is_exact(self) -> None:
        self.assertEqual(sp.continuation_body(4, None), "Continuation of #4\n\nSame purpose and rules as #4; see it for the full text.\n")
        self.assertEqual(sp.continuation_body(4, "S"), "Continuation of #4\n\nSame purpose and rules as #4; see it for the full text.\n\nS\n")

    def test_standing_sentence_only_when_the_original_carries_it(self) -> None:
        """Guard: red if a continuation of a non-standing parent is made standing, or a standing one is not."""
        self.assertEqual(sp.standing_sentence(f"x\n\n{STANDING}"), STANDING)
        self.assertIsNone(sp.standing_sentence("x"))
        self.assertIsNone(sp.standing_sentence(None))


class Gh(unittest.TestCase):
    def completed(self, rc: int = 0, out: str = "", err: str = "") -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess([], rc, out, err)

    def test_gh_runs_api_and_parses_json(self) -> None:
        with mock.patch.object(sp.subprocess, "run", return_value=self.completed(out='{"a": 1}')) as run:
            self.assertEqual(sp.gh("repos/o/r/issues/1"), {"a": 1})
        self.assertEqual(run.call_args.args[0], ["gh", "api", "repos/o/r/issues/1"])

    def test_gh_failure_raises_and_empty_output_is_none(self) -> None:
        """Guard: red if a failing gh call is read as success, or empty output is parsed as JSON."""
        with mock.patch.object(sp.subprocess, "run", return_value=self.completed(rc=1, err="boom")):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                sp.gh("x")
        with mock.patch.object(sp.subprocess, "run", return_value=self.completed(out="  \n")):
            self.assertIsNone(sp.gh("x"))

    def test_every_failure_kind_exits_2(self) -> None:
        """Guard: red if main stops catching a failure kind gh or the data can raise."""
        errors = [ValueError("bad"), KeyError("id"), FileNotFoundError("gh"), subprocess.TimeoutExpired("gh", 1)]
        for exc in errors:
            err = io.StringIO()
            with mock.patch.object(sp, "repo_slug", return_value="o/r"), mock.patch.object(sp, "gh", side_effect=exc), mock.patch("sys.stderr", err):
                self.assertEqual(sp.main(["chain", "1"]), 2, exc)
            self.assertIn("standing_parent:", err.getvalue())

    def test_script_without_arguments_prints_usage_and_exits_2(self) -> None:
        """Guard: red if the entry point stops running main."""
        done = subprocess.run([sys.executable, str(Path(sp.__file__)), "chain"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("Usage", done.stderr)


class CliShape(unittest.TestCase):
    def run_cli(self, fake: FakeGh, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(sp, "gh", fake), mock.patch.object(sp, "repo_slug", return_value="o/r"), redirect_stdout(out), mock.patch("sys.stderr", io.StringIO()):
            return sp.main(list(argv)), out.getvalue()

    def test_chain_prints_one_number_per_line(self) -> None:
        self.assertEqual(self.run_cli(world(with_link=True), "chain", "1"), (0, "1\n2\n"))

    def test_children_defaults_to_open_and_prints_every_field(self) -> None:
        fake = world(held=1, with_link=True)
        fake.subs[1][0]["state"] = "closed"
        fake.subs[1][0].update(created_at="c", closed_at="d")
        self.assertEqual([json.loads(l)["number"] for l in self.run_cli(fake, "children", "1")[1].splitlines()], [200, 201])
        row = json.loads(self.run_cli(fake, "children", "1", "--state", "closed")[1])
        self.assertEqual(row, {"number": 100, "repo": "o/r", "title": "t100", "state": "closed", "labels": [], "created_at": "c", "closed_at": "d"})

    def test_argument_shapes_are_refused(self) -> None:
        """Guard: red if a subcommand accepts the wrong arity, an unknown verb or a bad state."""
        fake = world()
        for argv in (("chain",), ("chain", "-5"), ("children", "+1"), ("chain", "1", "2"), ("children",), ("children", "1", "--state"), ("children", "1", "x", "all"),
                     ("children", "1", "--state", "closed", "x"), ("frob", "1", "2"), ("link", "1"), ("children", "1", "--state", "all", "x")):
            self.assertEqual(self.run_cli(fake, *argv)[0], 2, argv)
        self.assertEqual(self.run_cli(fake, "children", "1", "--state", "closed")[0], 0)

    def test_an_unknown_verb_with_a_child_the_chain_holds_is_refused_and_writes_nothing(self) -> None:
        """Guard: red if the verb check goes and any three-argument call falls through to `cmd_detach` (a DELETE of a sub-issue)."""
        fake = world()
        before = len(fake.calls)
        self.assertEqual(self.run_cli(fake, "frob", "1", "100")[0], 2)
        self.assertEqual([c for c in fake.calls[before:] if c[0] == "-X"], [])
        self.assertEqual([s["number"] for s in fake.subs[1]], [100, 101, 102])

    def test_link_copies_the_tails_labels_and_a_non_standing_original_stays_non_standing(self) -> None:
        """Guard: red if the continuation loses the tail's labels or is made standing when the original is not."""
        fake = world(held=99)
        fake.issues[1]["body"] = "plain"
        fake.issues[1]["labels"] = [{"name": "epic"}, {"name": "extra"}]
        self.run_cli(fake, "link", "1", "7")
        create = next(c for c in fake.calls if c[:3] == ("-X", "POST", "repos/o/r/issues"))
        self.assertEqual(create.count("-f"), 4)
        self.assertIn("labels[]=epic", create)
        self.assertIn("labels[]=extra", create)
        self.assertNotIn("standing", fake.issues[next(n for n in fake.issues if n >= 900)]["body"])

    def test_detach_of_a_child_the_chain_does_not_hold_exits_2(self) -> None:
        """Guard: red if detach reports success, or calls the API, for a child no link holds."""
        fake = world(with_link=True)
        self.assertEqual(self.run_cli(fake, "detach", "1", "7")[0], 2)
        self.assertFalse([c for c in fake.calls if c[0] == "-X"])


class CrossRepo(unittest.TestCase):
    def run_cli(self, fake: FakeGh, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(sp, "gh", fake), mock.patch.object(sp, "repo_slug", return_value=HOME), redirect_stdout(out), mock.patch("sys.stderr", io.StringIO()):
            return sp.main(list(argv)), out.getvalue()

    def other_world(self, **kwargs) -> FakeGh:
        fake = world(**kwargs)
        fake.others = {("a/b", 7): foreign("a/b", 7), ("a/b", 100): foreign("a/b", 100)}
        return fake

    def test_parse_child_accepts_a_number_and_a_qualified_reference(self) -> None:
        """Guard: red if a bare number stops meaning the home repo, or a qualified reference is not read as (repo, number)."""
        self.assertEqual(sp.parse_child("7", HOME), (HOME, 7))
        self.assertEqual(sp.parse_child("a/b#7", HOME), ("a/b", 7))
        self.assertEqual(sp.parse_child("9x/b#7", HOME), ("9x/b", 7))

    def test_parse_child_reads_the_home_repo_in_any_case_as_home(self) -> None:
        """Guard: red if O/R#5 is treated as a different child from 5."""
        self.assertEqual(sp.parse_child("O/R#5", HOME), (HOME, 5))

    def test_parse_child_refuses_every_malformed_form(self) -> None:
        """Guard: red if any malformed child token is accepted, since the number and repository reach a `gh api` path."""
        for token in ("", "#5", "a/b", "a/b#", "a/b#0", ref("a/b", "05"), "a/b#5x", "a/b#-1", "a/b#5#6", "a/b/c#5", "../x#1", "-a/b#1", "a/-b#1", "a b/c#1", "a/b#5\n", "x#5", "a/b #5", "5\n", "5 ", "5_0"):
            with self.assertRaises(ValueError, msg=token):
                sp.parse_child(token, HOME)

    def test_sub_repo_reads_the_repository_url_and_defaults_to_home(self) -> None:
        """Guard: red if a sub-issue's own repository is ignored, or an absent field is not read as home."""
        self.assertEqual(sp.sub_repo(foreign("a/b", 1), HOME), "a/b")
        self.assertEqual(sp.sub_repo(sub(1), HOME), HOME)
        self.assertEqual(sp.sub_repo(dict(sub(1), repository_url="https://api.github.com/repos/a/b/"), HOME), "a/b")

    def test_link_reads_the_child_id_from_the_childs_repo_and_writes_to_home(self) -> None:
        """Guard: red if the id is read from the home repo's same-numbered issue, or the POST leaves the home tail."""
        fake = self.other_world()
        self.assertEqual(self.run_cli(fake, "link", "1", "a/b#7")[0], 0)
        self.assertIn(("repos/a/b/issues/7",), fake.calls)
        self.assertNotIn(("repos/o/r/issues/7",), fake.calls)
        self.assertEqual(fake.subs[1][-1]["repository_url"], "https://api.github.com/repos/a/b")
        self.assertIn("repos/o/r/issues/1/sub_issues", [c[2] for c in fake.calls if c[0] == "-X"])

    def test_the_same_repo_qualified_form_links_like_a_bare_number(self) -> None:
        fake = self.other_world()
        self.assertEqual(self.run_cli(fake, "link", "1", "o/r#7")[0], 0)
        self.assertEqual(fake.subs[1][-1]["number"], 7)
        self.assertIn(("repos/o/r/issues/7",), fake.calls)

    def test_linking_a_cross_repo_child_twice_writes_once(self) -> None:
        """Guard: red if a cross-repo child already in the chain is linked again."""
        fake = self.other_world()
        self.run_cli(fake, "link", "1", "a/b#7")
        writes = len([c for c in fake.calls if c[0] == "-X"])
        self.assertEqual(self.run_cli(fake, "link", "1", "a/b#7")[0], 0)
        self.assertEqual(len([c for c in fake.calls if c[0] == "-X"]), writes)

    def test_a_cross_repo_member_does_not_make_the_same_numbered_home_issue_linked(self) -> None:
        """Guard: red if link skips home issue 7 because a/b's issue 7 is already a member."""
        fake = self.other_world()
        self.run_cli(fake, "link", "1", ref("a/b", 7))
        self.assertEqual(self.run_cli(fake, "link", "1", "7")[0], 0)
        self.assertEqual([(sp.sub_repo(s, HOME), s["number"]) for s in fake.subs[1]][-2:], [("a/b", 7), (HOME, 7)])

    def test_a_member_with_the_same_number_in_another_repo_is_not_the_child(self) -> None:
        """Guard: red if link is skipped because the home repo's issue 100 is a member and the child is the same number in a/b (or the reverse)."""
        fake = self.other_world()
        self.assertEqual(self.run_cli(fake, "link", "1", ref("a/b", 100))[0], 0)
        self.assertEqual(fake.subs[1][-1]["repository_url"], "https://api.github.com/repos/a/b")
        before = len([c for c in fake.calls if c[0] == "-X"])
        self.assertEqual(self.run_cli(fake, "link", "1", "100")[0], 0)
        self.assertEqual(len([c for c in fake.calls if c[0] == "-X"]), before)

    def test_members_keeps_a_cross_repo_child_numbered_like_a_continuation_link_or_another_child(self) -> None:
        """Guard: red if members drops a cross-repo child for sharing a number with a link or with a home child."""
        by_parent = {1: [link(2, 1), sub(5), foreign("a/b", 2), foreign("a/b", 5), foreign("c/d", 5)], 2: []}
        self.assertEqual([(sp.sub_repo(s, HOME), s["number"]) for s in sp.members([1, 2], by_parent, home=HOME)],
                         [(HOME, 5), ("a/b", 2), ("a/b", 5), ("c/d", 5)])

    def test_a_continuation_marker_in_another_repo_is_not_followed(self) -> None:
        """Guard: red if next_link follows an `epic` sub-issue of another repository that carries the marker."""
        hostile = dict(link(2, 1), repository_url="https://api.github.com/repos/a/b")
        self.assertIsNone(sp.next_link(1, [hostile], HOME))
        self.assertEqual(sp.resolve_chain(1, lambda n: [hostile], HOME), [1])

    def test_detach_removes_a_cross_repo_child_using_its_own_id(self) -> None:
        """Guard: red if detach reads the home repo's issue for the id, or removes the same-numbered home child."""
        fake = self.other_world()
        self.run_cli(fake, "link", "1", "a/b#7")
        self.assertEqual(self.run_cli(fake, "detach", "1", "a/b#7")[0], 0)
        self.assertEqual([s["number"] for s in fake.subs[1]], [100, 101, 102])
        self.assertEqual(fake.calls[-1], ("-X", "DELETE", "repos/o/r/issues/1/sub_issue", "-F", f"sub_issue_id={fake.others[('a/b', 7)]['id']}"))

    def test_detach_of_an_unheld_cross_repo_child_exits_2_and_writes_nothing(self) -> None:
        """Guard: red if a cross-repo child is detached because a home child has its number."""
        fake = self.other_world()
        self.assertEqual(self.run_cli(fake, "detach", "1", ref("a/b", 100))[0], 2)
        self.assertFalse([c for c in fake.calls if c[0] == "-X"])

    def test_malformed_children_exit_2_before_any_gh_call(self) -> None:
        """Guard: red if a malformed child token reaches gh."""
        fake = self.other_world()
        for verb in ("link", "detach"):
            for token in ("a/b", "a/b#0", "../x#1", "a/b#1/../2", "#3"):
                self.assertEqual(self.run_cli(fake, verb, "1", token)[0], 2, (verb, token))
        self.assertEqual(fake.calls, [])

    def test_children_prints_the_repo_of_every_member(self) -> None:
        """Guard: red if a cross-repo child prints without its repository, reading as a home-repo number."""
        fake = self.other_world(held=1)
        self.run_cli(fake, "link", "1", "a/b#7")
        rows = [json.loads(line) for line in self.run_cli(fake, "children", "1", "--state", "all")[1].splitlines()]
        self.assertEqual([(r["repo"], r["number"]) for r in rows], [(HOME, 100), ("a/b", 7)])


class MixedCaseHome(unittest.TestCase):
    """The checkout's own slug and a sub-issue's `repository_url` may differ only in case; every comparison folds it."""

    PAIRS = (("own/repo", "Own/Repo"), ("Own/Repo", "own/repo"))

    def mixed(self, slug: str, url_repo: str) -> FakeGh:
        url = f"https://api.github.com/repos/{url_repo}"
        held = [dict(sub(200 + i), repository_url=url) for i in range(2)]
        marker = dict(link(2, 1), repository_url=url)
        issues = {1: dict(sub(1, labels=("epic",)), title="T"), 2: marker, 7: sub(7), **{s["number"]: s for s in held}}
        return FakeGh({1: [marker], 2: held}, issues, home=slug)

    def run_cli(self, fake: FakeGh, *argv: str) -> int:
        with mock.patch.object(sp, "gh", fake), mock.patch.object(sp, "repo_slug", return_value=fake.home), redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            return sp.main(list(argv))

    def test_a_continuation_in_the_same_repo_is_followed_whatever_the_case(self) -> None:
        """Guard: red if next_link or members compares the home repo's name without folding case."""
        for slug, url_repo in self.PAIRS:
            fake = self.mixed(slug, url_repo)
            self.assertEqual(sp.resolve_chain(1, lambda n: fake.subs[n], slug), [1, 2], slug)
            self.assertEqual([s["number"] for s in sp.members([1, 2], fake.subs, home=slug)], [200, 201], slug)

    def test_link_and_detach_match_a_member_whatever_the_case(self) -> None:
        """Guard: red if identity, cmd_link's no-op check or cmd_detach's holder search compares repositories case-sensitively."""
        for slug, url_repo in self.PAIRS:
            fake = self.mixed(slug, url_repo)
            self.assertEqual(self.run_cli(fake, "link", "1", "200"), 0)
            self.assertEqual(self.run_cli(fake, "link", "1", ref(slug.upper(), 201)), 0)
            self.assertFalse([c for c in fake.calls if c[0] == "-X"], slug)
            self.assertEqual(self.run_cli(fake, "detach", "1", "200"), 0)
            self.assertEqual([s["number"] for s in fake.subs[2]], [201], slug)

    def test_parse_child_returns_home_exactly_as_given(self) -> None:
        """Guard: red if a child of the home repo written in another case is not normalised to home."""
        for slug, _ in self.PAIRS:
            self.assertEqual(sp.parse_child(ref(slug.swapcase(), 5), slug), (slug, 5))


if __name__ == "__main__":
    unittest.main()
