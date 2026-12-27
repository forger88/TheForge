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
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import standing_parent as sp  # noqa: E402
from bootstrap import STANDING  # noqa: E402


def sub(number: int, *, labels: tuple[str, ...] = (), body: str = "", state: str = "open") -> dict:
    return {"number": number, "id": number * 10, "title": f"t{number}", "state": state, "body": body, "labels": [{"name": n} for n in labels]}


def link(number: int, parent: int) -> dict:
    return sub(number, labels=("epic",), body=f"Continuation of #{parent}\n\nSame purpose.")


class FakeGh:
    """An in-memory stand-in for the `gh api` calls: issues, sub-issue lists, and the writes made."""

    def __init__(self, subs: dict[int, list[dict]], issues: dict[int, dict]) -> None:
        self.subs, self.issues, self.calls = subs, issues, []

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
            target = next(i for i in self.issues.values() if i["id"] == sid)
            if args[1] == "POST":
                self.subs.setdefault(parent, []).append(target)
            else:
                self.subs[parent] = [s for s in self.subs[parent] if s["id"] != sid]
            return None
        return self.issues[int(args[0].rsplit("/", 1)[1])]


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
    def test_marker_must_name_the_immediate_parent_and_come_first(self) -> None:
        """Guard: red if a marker naming another parent, or one not on the first non-blank line, is followed."""
        self.assertEqual(sp.continuation_parent("\n\nContinuation of #5 and more"), 5)
        self.assertIsNone(sp.continuation_parent("Intro\nContinuation of #5"))
        self.assertIsNone(sp.next_link(1, [link(2, 9)]))
        self.assertEqual(sp.next_link(1, [link(2, 1)]), 2)

    def test_epic_label_is_required(self) -> None:
        """Guard: red if an ordinary ticket quoting the marker line is followed as a continuation."""
        self.assertIsNone(sp.next_link(1, [sub(2, body="Continuation of #1")]))

    def test_two_continuations_raise(self) -> None:
        """Guard: red if a forked chain is resolved silently by picking one."""
        with self.assertRaises(RuntimeError):
            sp.next_link(1, [link(2, 1), link(3, 1)])

    def test_a_loop_raises(self) -> None:
        """Guard: red if resolve_chain stops detecting a link that points back into the chain."""
        subs = {1: [link(2, 1)], 2: [link(1, 2)]}
        with self.assertRaises(RuntimeError):
            sp.resolve_chain(1, lambda n: subs[n])

    def test_chain_follows_to_the_tail(self) -> None:
        subs = {1: [link(2, 1)], 2: [link(3, 2)], 3: []}
        self.assertEqual(sp.resolve_chain(1, lambda n: subs[n]), [1, 2, 3])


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
        self.assertEqual([s["number"] for s in sp.members([1, 2], by_parent)], [5, 6])
        self.assertEqual([s["number"] for s in sp.members([1, 2], by_parent, "closed")], [6])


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
        for argv in (("link", "1", "../x"), ("link", "1", "-5"), ("detach", "+1", "2"), ("chain", "a"), ("children", "1", "--state", "bogus"), ("nope",)):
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
            sp.resolve_chain(1, lambda n: subs[n])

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
        self.assertEqual(row, {"number": 100, "title": "t100", "state": "closed", "labels": [], "created_at": "c", "closed_at": "d"})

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


if __name__ == "__main__":
    unittest.main()
