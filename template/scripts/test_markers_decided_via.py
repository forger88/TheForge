"""Tests for the `decided-via` fallback in markers.py: `decided_via_issues`, `decided_via_fix`,
their use in `read_findings`, and `record_decided_via`'s posting side.

Split from `test_markers.py` to keep each test module under the size cap."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import markers  # noqa: E402
from test_markers import Finding, _git  # noqa: E402


class DecidedViaCase(unittest.TestCase):
    """Fixtures: a four-commit history on `main`, and `read_findings` over one decided finding with canned payloads."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        _git(self.work, "init", "-q", "-b", "main")
        _git(self.work, "config", "user.email", "t@example.com")
        _git(self.work, "config", "user.name", "T")
        self.shas = []
        for i in range(4):
            (self.work / "f").write_text(str(i))
            _git(self.work, "add", "-A")
            _git(self.work, "commit", "-q", "-m", f"c{i}")
            self.shas.append(_git(self.work, "rev-parse", "HEAD"))
        self.cwd = os.getcwd()
        os.chdir(self.work)
        self.addCleanup(os.chdir, self.cwd)

    def mark(self, severity: str, sha: str) -> str:
        return f"<!-- post-merge-finding severity={severity} against={sha} -->"

    def read(
        self,
        decision_events: list[dict],
        decision_comments: list[dict],
        follow_up_events: dict[int, list[dict]],
        state: str = "closed",
        follow_ups: dict[int, dict] | None = None,
        timelines: dict[int, list[dict]] | None = None,
        pulls: dict[int, dict] | None = None,
        message: str = "",
    ) -> Finding:
        """`read_findings` over one Should (the decision ticket, closed unless `state` says otherwise) with canned
        API payloads; `follow_ups`, `timelines` and `pulls` shape the live case of a PR-closed follow-up."""
        issue = self.issue(state)

        def fake(path: str, **_kw: object) -> list[dict] | dict:
            if "/issues/7/timeline" in path:
                return []  # no merged PR cross-references the decision ticket itself
            if "/issues/7/events" in path:
                return decision_events
            if "/issues/7/comments" in path:
                return decision_comments
            if "/timeline" in path:
                return (timelines or {}).get(int(path.split("/issues/")[1].split("/")[0]), [])
            if "/pulls/" in path:
                return (pulls or {})[int(path.rsplit("/", 1)[1])]
            if path.startswith("repos/o/r/issues/") and path.rsplit("/", 1)[1].isdigit():
                number = int(path.rsplit("/", 1)[1])
                return (follow_ups or {}).get(number, {"number": number, "state": "closed"})
            if "/events" in path:
                number = int(path.split("/issues/")[1].split("/")[0])
                return follow_up_events.get(number, [])
            if "/issues?" in path:
                return [issue]
            return {"default_branch": "main"}  # the repo lookup `read_findings` makes before trying derivation

        original = markers.gh_json
        markers.gh_json = fake  # type: ignore[assignment]
        self.addCleanup(setattr, markers, "gh_json", original)
        real_git = markers.must_git

        def fake_git(*args: str) -> str:
            return message if args[0] == "log" else real_git(*args)

        real_run = subprocess.run

        def refuse_gh(cmd: list[str], *a: object, **kw: object) -> subprocess.CompletedProcess[str]:
            self.assertNotEqual(cmd[0], "gh", "an underivable finding must never post a fix comment")
            return real_run(cmd, *a, **kw)  # type: ignore[call-overload]

        with mock.patch.object(markers, "must_git", side_effect=fake_git), mock.patch.object(subprocess, "run", side_effect=refuse_gh):
            [found] = markers.read_findings("o/r", self.shas)
        return found

    def issue(self, state: str = "closed") -> dict:
        return {
            "number": 7, "state": state, "state_reason": "completed", "author_association": "OWNER",
            "labels": [{"name": markers.FINDING_LABEL}], "body": self.mark("should", self.shas[0]),
        }


class DecidedViaFallback(DecidedViaCase):
    """A `needs-decision` finding is resolved by separate follow-up tickets, never by a PR that closes it."""

    def test_decided_via_issues_reads_the_newest_trusted_comment_after_the_last_reopen(self) -> None:
        """Guard: red if an untrusted or pre-reopen comment is read; the "stale" comment here is filtered by the
        reopen cutoff, not by losing a recency comparison -- `test_decided_via_issues_prefers_strict_recency`
        covers two comments that both pass the reopen filter."""
        reopened_at = "2026-01-02T00:00:00Z"
        forged = {"author_association": "NONE", "created_at": "2026-01-03T00:00:00Z", "body": "<!-- post-merge-decided-via issues=11,12 -->"}
        stale = {"author_association": "OWNER", "created_at": "2026-01-01T00:00:00Z", "body": "<!-- post-merge-decided-via issues=13 -->"}
        self.assertEqual(markers.decided_via_issues([forged, stale], reopened_at), [])
        newer = {"author_association": "OWNER", "created_at": "2026-01-04T00:00:00Z", "body": "<!-- post-merge-decided-via issues=11, 12 -->"}
        self.assertEqual(markers.decided_via_issues([stale, newer], reopened_at), [11, 12])

    def test_decided_via_issues_prefers_strict_recency_not_list_order(self) -> None:
        """Guard: red if `>` becomes `>=` (an equal-timestamp later comment would then wrongly win) or the
        comparison is dropped so list order alone decides."""
        reopened_at = "2026-01-02T00:00:00Z"
        earlier = {"author_association": "OWNER", "created_at": "2026-01-03T00:00:00Z", "body": "<!-- post-merge-decided-via issues=11 -->"}
        later = {"author_association": "OWNER", "created_at": "2026-01-04T00:00:00Z", "body": "<!-- post-merge-decided-via issues=12 -->"}
        self.assertEqual(markers.decided_via_issues([earlier, later], reopened_at), [12])
        self.assertEqual(markers.decided_via_issues([later, earlier], reopened_at), [12])
        tied_first = {"author_association": "OWNER", "created_at": "2026-01-05T00:00:00Z", "body": "<!-- post-merge-decided-via issues=13 -->"}
        tied_second = {"author_association": "OWNER", "created_at": "2026-01-05T00:00:00Z", "body": "<!-- post-merge-decided-via issues=14 -->"}
        self.assertEqual(markers.decided_via_issues([tied_first, tied_second], reopened_at), [13])

    def test_decided_via_issues_skips_a_comment_with_no_decided_via_marker(self) -> None:
        """Guard: red if a plain comment with no marker crashes the loop or is misread as naming follow-ups."""
        reopened_at = None
        plain = {"author_association": "OWNER", "created_at": "2026-01-01T00:00:00Z", "body": "just a note, no marker here"}
        marker = {"author_association": "OWNER", "created_at": "2026-01-02T00:00:00Z", "body": "<!-- post-merge-decided-via issues=11 -->"}
        self.assertEqual(markers.decided_via_issues([plain, marker], reopened_at), [11])

    def test_decided_via_issues_drops_a_trailing_empty_via_number(self) -> None:
        """Guard: red if the `n.strip()` filter is dropped, so a trailing comma raises `ValueError` on `int("")`."""
        comment = {"author_association": "OWNER", "created_at": "2026-01-01T00:00:00Z", "body": "<!-- post-merge-decided-via issues=11,12, -->"}
        self.assertEqual(markers.decided_via_issues([comment], None), [11, 12])

    def test_decided_via_issues_requires_the_closing_arrow(self) -> None:
        """Guard: red if the regex's trailing ` -->` is dropped, so a comment missing it still matches."""
        unterminated = {"author_association": "OWNER", "created_at": "2026-01-01T00:00:00Z", "body": "<!-- post-merge-decided-via issues=11,12"}
        self.assertEqual(markers.decided_via_issues([unterminated], None), [])

    def test_decided_via_fix_is_none_for_an_empty_follow_up_list(self) -> None:
        """Guard: red if the early-return check stops firing, since `max` of an empty `shas` list raises
        instead of returning None for a decided-via comment naming no follow-ups at all."""
        self.assertIsNone(markers.decided_via_fix([], {}, self.shas))

    def test_decided_via_fix_is_none_when_any_named_follow_up_has_no_closing_commit(self) -> None:
        """Guard: red under today's "any one on order" code, where one closed follow-up on `order` would win
        even though a second named follow-up (11, with no closing commit at all) never fixed anything."""
        order = self.shas
        commits = {11: None, 12: self.shas[1]}
        self.assertIsNone(markers.decided_via_fix([11, 12], commits, order))
        self.assertIsNone(markers.decided_via_fix([11], {11: None}, order))

    def test_decided_via_fix_is_none_when_any_named_follow_up_closed_off_order(self) -> None:
        """Guard: red under today's "any one on order" code, where one closed follow-up on `order` would win
        even though a second named follow-up (13) closed on a commit that never reached `order` (reopened,
        or on an abandoned branch)."""
        order = self.shas
        commits = {12: self.shas[1], 13: "deadbeef"}
        self.assertIsNone(markers.decided_via_fix([12, 13], commits, order))
        self.assertIsNone(markers.decided_via_fix([11], {11: "deadbeef"}, order))

    def test_decided_via_fix_picks_the_newest_on_order_not_the_oldest(self) -> None:
        """Guard: red if `max` becomes `min`, so the oldest named follow-up wins instead of the newest."""
        order = self.shas
        commits = {11: self.shas[0], 12: self.shas[2]}
        self.assertEqual(markers.decided_via_fix([11, 12], commits, order), self.shas[2])
        self.assertNotEqual(markers.decided_via_fix([11, 12], commits, order), self.shas[0])

    def test_decided_via_fix_picks_the_newest_by_order_not_the_last_named(self) -> None:
        """Guard: red if `max(on_order, key=index.__getitem__)` becomes `on_order[-1]`: the earlier-named
        follow-up (11) closed on the later commit, and the later-named one (12) closed on the earlier commit,
        so picking "last in the list" and picking "newest on order" disagree here."""
        order = self.shas
        commits = {11: self.shas[2], 12: self.shas[0]}
        self.assertEqual(markers.decided_via_fix([11, 12], commits, order), self.shas[2])
        self.assertNotEqual(markers.decided_via_fix([11, 12], commits, order), self.shas[0])

    def test_a_decided_finding_whose_follow_ups_are_fixed_on_main_is_not_blocked(self) -> None:
        """A decided finding's own reopen-then-close dance, with no closing commit and no fix comment, but a
        decided-via comment naming two follow-ups each closed with a fix on main — fails before the
        fallback existed."""
        events = [
            {"event": "closed", "commit_id": None, "created_at": "2026-01-01T00:00:00Z"},
            {"event": "reopened", "created_at": "2026-01-02T00:00:00Z"},
            {"event": "closed", "commit_id": None, "created_at": "2026-01-02T00:00:01Z"},
        ]
        decided = {"author_association": "OWNER", "created_at": "2026-01-02T00:00:02Z", "body": "<!-- post-merge-decided-via issues=11,12 -->"}
        follow_up_events = {11: [{"event": "closed", "commit_id": self.shas[1]}], 12: [{"event": "closed", "commit_id": self.shas[2]}]}
        found = self.read(events, [decided], follow_up_events)
        self.assertEqual(found.fix, self.shas[2])  # type: ignore[union-attr]

    def test_with_no_decided_via_comment_the_finding_still_has_no_fix(self) -> None:
        """Guard: red if the fallback invents a fix with no comment at all, masking a genuinely unfixed finding."""
        events = [
            {"event": "closed", "commit_id": None, "created_at": "2026-01-01T00:00:00Z"},
            {"event": "reopened", "created_at": "2026-01-02T00:00:00Z"},
            {"event": "closed", "commit_id": None, "created_at": "2026-01-02T00:00:01Z"},
        ]
        found = self.read(events, [], {})
        self.assertIsNone(found.fix)  # type: ignore[union-attr]

    def test_the_fallback_is_not_consulted_when_the_closing_commit_already_fixed_it(self) -> None:
        """Guard: red if the fallback runs (and so makes an unnecessary API call) even though build_finding already resolved a fix."""
        found = self.read([{"event": "closed", "commit_id": self.shas[1]}], [], {})
        self.assertEqual(found.fix, self.shas[1])  # type: ignore[union-attr]

    def test_a_follow_up_reopened_and_still_open_is_not_counted_as_a_fix(self) -> None:
        """Guard: red if a follow-up's stale pre-reopen closing commit stands in for a fix while it is open right
        now (reopened as not enough, with no later close)."""
        events = [
            {"event": "closed", "commit_id": None, "created_at": "2026-01-01T00:00:00Z"},
            {"event": "reopened", "created_at": "2026-01-02T00:00:00Z"},
            {"event": "closed", "commit_id": None, "created_at": "2026-01-02T00:00:01Z"},
        ]
        decided = {"author_association": "OWNER", "created_at": "2026-01-02T00:00:02Z", "body": "<!-- post-merge-decided-via issues=11 -->"}
        follow_up_events = {
            11: [
                {"event": "closed", "commit_id": self.shas[2], "created_at": "2026-01-03T00:00:00Z"},
                {"event": "reopened", "created_at": "2026-01-04T00:00:00Z"},
            ]
        }
        found = self.read(events, [decided], follow_up_events)
        self.assertIsNone(found.fix)  # type: ignore[union-attr]

    def test_the_fallback_never_overwrites_a_fix_already_resolved(self) -> None:
        """Guard: red if the `found.fix is None` guard is dropped, so a resolved fix is replaced by an unrelated
        decided-via follow-up's commit."""
        events = [{"event": "closed", "commit_id": self.shas[1]}]
        decided = {"author_association": "OWNER", "created_at": "2026-01-01T00:00:00Z", "body": "<!-- post-merge-decided-via issues=11 -->"}
        follow_up_events = {11: [{"event": "closed", "commit_id": self.shas[2]}]}
        found = self.read(events, [decided], follow_up_events)
        self.assertEqual(found.fix, self.shas[1])  # type: ignore[union-attr]

    def test_a_decided_finding_with_one_follow_up_still_open_keeps_blocking(self) -> None:
        """Guard: red under today's "any one on order" code, where follow-up 11's own closing commit would
        resolve the decision even though follow-up 12 (closed, then reopened, so open right now) never did."""
        events = [{"event": "closed", "commit_id": None, "created_at": "2026-01-01T00:00:00Z"}]
        decided = {"author_association": "OWNER", "created_at": "2026-01-01T00:00:01Z", "body": "<!-- post-merge-decided-via issues=11,12 -->"}
        follow_up_events = {
            11: [{"event": "closed", "commit_id": self.shas[2], "created_at": "2026-01-02T00:00:00Z"}],
            12: [
                {"event": "closed", "commit_id": self.shas[1], "created_at": "2026-01-02T00:00:00Z"},
                {"event": "reopened", "created_at": "2026-01-03T00:00:00Z"},
            ],
        }
        found = self.read(events, [decided], follow_up_events)
        self.assertIsNone(found.fix)  # type: ignore[union-attr]
        self.assertIn(f"REVIEW-CLEAN-BLOCKED #{found.number} closed, no fix on main", markers.blocked_unfixed([found], self.shas))  # type: ignore[union-attr]

    def test_the_fallback_never_gives_an_open_finding_a_fix(self) -> None:
        """Guard: red if the `not found.open` guard is dropped, so an open Must or Should reads as fixed via a
        decided-via comment alone."""
        decided = {"author_association": "OWNER", "created_at": "2026-01-01T00:00:00Z", "body": "<!-- post-merge-decided-via issues=11 -->"}
        follow_up_events = {11: [{"event": "closed", "commit_id": self.shas[2]}]}
        found = self.read([], [decided], follow_up_events, state="open")
        self.assertIsNone(found.fix)  # type: ignore[union-attr]
        self.assertTrue(found.open)  # type: ignore[union-attr]


class DecidedViaPrClosedFollowUps(DecidedViaCase):
    """A follow-up closed by a merged PR's closing keyword has a `closed` event with a null `commit_id`."""

    DECISION_EVENTS = [
        {"event": "closed", "commit_id": None, "created_at": "2026-01-01T00:00:00Z"},
        {"event": "reopened", "created_at": "2026-01-02T00:00:00Z"},
        {"event": "closed", "commit_id": None, "created_at": "2026-01-02T00:00:01Z"},
    ]

    def decided(self, *numbers: int) -> dict:
        body = f"<!-- post-merge-decided-via issues={','.join(map(str, numbers))} -->"
        return {"author_association": "OWNER", "created_at": "2026-01-02T00:00:02Z", "body": body}

    def closing(self, *numbers: int) -> str:
        return "\n".join(f"Closes #{n}" for n in numbers)

    def follow_up(self, number: int, **over: object) -> dict:
        return {"number": number, "state": "closed", "state_reason": "completed", "created_at": "2026-01-01T00:00:00Z", "labels": [], **over}

    def pr(self, number: int, sha: str, **over: object) -> dict:
        return {
            "merged": True, "merged_at": "2026-01-04T00:00:00Z", "merge_commit_sha": sha, "base": {"ref": "main"},
            "author_association": "OWNER", "body": f"Ticket: Closes #{number}", **over,
        }

    def read_via(self, follow_ups: dict[int, dict], pulls: dict[int, dict], message: str, reopened_at: str | None = None) -> Finding:
        numbers = sorted(follow_ups)
        events = {n: [{"event": "closed", "commit_id": None, "created_at": "2026-01-05T00:00:00Z"}] for n in numbers}
        if reopened_at:
            events = {n: [{"event": "closed", "commit_id": None, "created_at": "2026-01-03T00:00:00Z"}, {"event": "reopened", "created_at": reopened_at}, {"event": "closed", "commit_id": None, "created_at": "2026-01-05T00:00:00Z"}] for n in numbers}
        timelines = {n: [{"event": "cross-referenced", "source": {"issue": {
            "number": 100 + n, "pull_request": {}, "repository_url": "https://api.github.com/repos/o/r"}}}] for n in numbers}
        return self.read(
            self.DECISION_EVENTS, [self.decided(*numbers)], events,
            follow_ups=follow_ups, timelines=timelines, pulls={100 + n: p for n, p in pulls.items()}, message=message,
        )

    def test_two_pr_closed_follow_ups_resolve_the_finding_to_the_newer_merge_commit(self) -> None:
        """Guard: red when a follow-up with a null `commit_id` is not resolved through its merged PR."""
        found = self.read_via(
            {11: self.follow_up(11), 12: self.follow_up(12)},
            {11: self.pr(11, self.shas[1]), 12: self.pr(12, self.shas[2])},
            self.closing(11, 12),
        )
        self.assertEqual(found.fix, self.shas[2])  # type: ignore[union-attr]

    def test_an_untrusted_follow_up_pr_author_keeps_the_finding_blocking(self) -> None:
        """Guard: red if the PR route reads `merge_commit_sha` without `fix_record_decision`'s trust check."""
        found = self.read_via({11: self.follow_up(11)}, {11: self.pr(11, self.shas[1], author_association="NONE")}, self.closing(11))
        self.assertIsNone(found.fix)  # type: ignore[union-attr]

    def test_a_ticket_line_claim_the_squash_message_does_not_repeat_keeps_the_finding_blocking(self) -> None:
        """Guard: red if the squash-message cross-check is dropped from the follow-up route."""
        found = self.read_via({11: self.follow_up(11)}, {11: self.pr(11, self.shas[1])}, "a message naming no ticket")
        self.assertIsNone(found.fix)  # type: ignore[union-attr]

    def test_one_open_follow_up_keeps_the_finding_blocking_though_the_other_is_pr_closed(self) -> None:
        """Guard: red if a PR-closed follow-up alone resolves a decision naming a second, still-open one."""
        found = self.read_via(
            {11: self.follow_up(11), 12: self.follow_up(12, state="open", state_reason=None)},
            {11: self.pr(11, self.shas[1]), 12: self.pr(12, self.shas[2])},
            self.closing(11, 12),
        )
        self.assertIsNone(found.fix)  # type: ignore[union-attr]

    def test_a_follow_up_closed_as_not_planned_keeps_the_finding_blocking(self) -> None:
        """Guard: red if the not-planned refusal is lost on the follow-up route."""
        found = self.read_via({11: self.follow_up(11, state_reason="not_planned")}, {11: self.pr(11, self.shas[1])}, self.closing(11))
        self.assertIsNone(found.fix)  # type: ignore[union-attr]

    def test_a_follow_up_filed_after_the_pr_merged_keeps_the_finding_blocking(self) -> None:
        """Guard: red if the filed-before-merge refusal is lost on the follow-up route."""
        found = self.read_via({11: self.follow_up(11, created_at="2026-01-04T12:00:00Z")}, {11: self.pr(11, self.shas[1])}, self.closing(11))
        self.assertIsNone(found.fix)  # type: ignore[union-attr]

    def test_a_follow_up_reopened_after_its_pr_merged_keeps_the_finding_blocking(self) -> None:
        """Guard: red if the reopened-after-merge refusal is lost on the follow-up route."""
        reopened = self.follow_up(11)
        found = self.read_via({11: reopened}, {11: self.pr(11, self.shas[1], merged_at="2026-01-04T00:00:00Z")}, self.closing(11), reopened_at="2026-01-04T06:00:00Z")
        self.assertIsNone(found.fix)  # type: ignore[union-attr]

    def test_only_require_finding_false_relaxes_the_finding_label_check(self) -> None:
        """Guard: red if the label check is dropped for every caller, or never relaxed for a follow-up."""
        unlabelled = self.follow_up(11)
        events = [{"event": "closed", "commit_id": None, "created_at": "2026-01-05T00:00:00Z"}]
        call = lambda **kw: markers.fix_record_decision(  # noqa: E731
            self.pr(11, self.shas[1]), "main", self.shas, unlabelled, events, [], False, ticket_refs={11}, **kw
        )
        self.assertEqual(call()[0], f"FIX-SKIPPED-NOT-FINDING #{unlabelled['number']}")
        self.assertEqual(call(require_finding=False)[1], self.shas[1])


class RecordDecidedVia(unittest.TestCase):
    """`record_decided_via`, the posting half of the decided-via fallback, with `gh` stubbed."""

    def post(self, returncode: int = 0) -> tuple[int, list[str], str]:
        posted: list[list[str]] = []

        def run(cmd: list[str], **_kw: object):
            posted.append(cmd)
            return subprocess.CompletedProcess(cmd, returncode, "", "boom" if returncode else "")

        with mock.patch.object(markers.subprocess, "run", side_effect=run), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            code = markers.record_decided_via("o/r", 7, [11, 12])
            stderr = err.getvalue()
        return code, posted[0] if posted else [], stderr

    def test_the_exact_trusted_marker_is_posted_on_the_named_issue(self) -> None:
        """Guard: red if the posted body is not exactly what `DECIDED_VIA_RE` parses, or the wrong issue is targeted."""
        code, posted, _ = self.post()
        self.assertEqual(code, 0)
        self.assertIn("repos/o/r/issues/7/comments", posted)
        self.assertIn("body=<!-- post-merge-decided-via issues=11,12 -->", posted)

    def test_a_failed_post_exits_2(self) -> None:
        """Guard: red if a failed `gh` post reads as recorded."""
        code, _, _ = self.post(returncode=1)
        self.assertEqual(code, 2)

    def test_a_successful_post_prints_the_recorded_message(self) -> None:
        """Guard: red if the success stderr message is dropped or loses the issue number or via list."""
        _, _, stderr = self.post()
        self.assertIn("DECIDED-VIA-RECORDED #7 via 11,12", stderr)

    def test_a_failed_post_prints_the_failure_message_with_gh_stderr(self) -> None:
        """Guard: red if the failure stderr message is dropped or loses the issue number or `gh`'s own stderr."""
        _, _, stderr = self.post(returncode=1)
        self.assertIn("DECIDED-VIA-RECORD-FAILED #7: boom", stderr)

