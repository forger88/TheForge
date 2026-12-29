"""Guard tests for markers.py. Standalone: python3 scripts/test_markers.py

The decision functions are tested over plain lists, `push_marker` against a throwaway bare
remote, and the trust filter over hand-made API payloads, so nothing here needs a network or `gh`.
Each test names the rule it pins and goes red when that rule is removed alone.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import markers  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402
from markers import Finding  # noqa: E402

ORDER = ["c0", "c1", "c2", "c3", "c4", "c5", "c6"]


def finding(number: int = 1, severity: str = "must", against: str = "c2", **over: object) -> Finding:
    base = dict(open=True, not_planned=False, labels=frozenset(), fix=None)
    base.update(over)
    return Finding(number=number, severity=severity, against=against, **base)  # type: ignore[arg-type]


class Blocking(unittest.TestCase):
    def test_a_parked_should_does_not_block_but_a_parked_must_does(self) -> None:
        """Guard: red if SDLC-121's exemption covers Musts, or `hanging` and `deferred-` stop parking a Should."""
        for label in ("hanging", "deferred-arch-finding", "deferred-accepted-risk"):
            self.assertFalse(markers.blocks(finding(severity="should", labels=frozenset({label}))), label)
            self.assertTrue(markers.blocks(finding(severity="must", labels=frozenset({label}))), label)
        self.assertTrue(markers.blocks(finding(severity="should", labels=frozenset({"other"}))))

    def test_a_finding_closed_as_not_planned_never_blocks(self) -> None:
        """Guard: red if a not-planned Must still blocks."""
        self.assertFalse(markers.blocks(finding(open=False, not_planned=True)))

    def test_a_waived_finding_never_blocks_and_is_not_logged_as_stalled(self) -> None:
        """Guard: red if a closed finding with an owner waiver still blocks `review-clean` or still logs `REVIEW-CLEAN-BLOCKED`."""
        for severity in ("must", "should"):
            waived = finding(open=False, severity=severity, waived=True)
            self.assertFalse(markers.blocks(waived), severity)
            self.assertEqual(markers.blocked_unfixed([waived], ORDER), [], severity)
        self.assertTrue(markers.blocks(finding(open=False)))


class ResolveDuplicates(unittest.TestCase):
    """SDLC-121: a duplicate-closed Must or Should unblocks `review-clean` only when its original covers it."""

    @staticmethod
    def dup(number: int, original: int | None, against: str = "c2", severity: str = "must") -> Finding:
        return finding(number, severity, against, open=False, duplicate=True, duplicate_of=original)

    def resolve(self, *findings: Finding) -> dict[int, Finding]:
        return {f.number: f for f in markers.resolve_duplicates(list(findings), ORDER)}

    def test_an_original_closed_with_a_fix_gives_the_duplicate_that_fix(self) -> None:
        """Guard: red if the duplicate stops taking its original's fix, so review-clean passes before that fix."""
        done = self.resolve(finding(5, against="c1", open=False, fix="c4"), self.dup(6, 5))
        self.assertEqual(done[6].fix, "c4")
        self.assertEqual(markers.review_clean_target(ORDER, "c3", None, [done[5], done[6]]), "c0")
        self.assertEqual(markers.review_clean_target(ORDER, "c6", None, [done[5], done[6]]), "c6")

    def test_a_blocking_original_from_no_later_a_commit_covers_the_duplicate(self) -> None:
        """Guard: red if a still-blocking original no longer covers its duplicate."""
        done = self.resolve(finding(5, against="c1"), self.dup(6, 5, against="c2"))
        self.assertFalse(markers.blocks(done[6]))
        self.assertTrue(markers.blocks(done[5]))

    def test_an_original_fix_that_predates_the_duplicate_does_not_cover_it(self) -> None:
        """Guard: red if the duplicate takes an original's fix at or before its own `against`, so review-clean passes a commit it was raised against."""
        for fix in ("c2", "c5"):
            done = self.resolve(finding(5, against="c1", open=False, fix=fix), self.dup(6, 5, against="c5"))
            self.assertIsNone(done[6].fix, fix)
            self.assertTrue(markers.blocks(done[6]), fix)
        done = self.resolve(finding(5, against="c1", open=False, fix="c2"), self.dup(6, 5, against="c5"))
        self.assertEqual(markers.review_clean_target(ORDER, "c6", None, [done[5], done[6]]), "c4")

    def test_an_original_fix_after_the_duplicate_is_taken(self) -> None:
        """Guard: red if the later-than check is inverted or made inclusive of the wrong side."""
        done = self.resolve(finding(5, against="c1", open=False, fix="c5"), self.dup(6, 5, against="c4"))
        self.assertEqual(done[6].fix, "c5")

    def test_an_original_fix_off_main_does_not_cover_the_duplicate(self) -> None:
        """Guard: red if an original fix with no place on main is ranked, which would raise instead of leaving the duplicate blocking."""
        done = self.resolve(finding(5, against="c1", open=False, fix="not-on-main"), self.dup(6, 5, against="c2"))
        self.assertTrue(markers.blocks(done[6]))

    def test_an_original_fix_equal_to_the_duplicates_commit_does_not_cover_it(self) -> None:
        """Guard: red if the later-than check becomes at-or-after, so a fix on the commit the duplicate was raised against counts."""
        done = self.resolve(finding(5, against="c1", open=False, fix="c3"), self.dup(6, 5, against="c3"))
        self.assertIsNone(done[6].fix)

    def test_a_duplicate_keeps_its_own_fix_over_its_originals(self) -> None:
        """Guard: red if a duplicate's own fix is replaced by its original's, in either direction (T33b detail: it clears by its own closing commit)."""
        later_own = replace(self.dup(6, 5, against="c3"), fix="c6")
        done = self.resolve(finding(5, against="c1", open=False, fix="c2"), later_own)
        self.assertEqual(done[6].fix, "c6")
        self.assertEqual(markers.review_clean_target(ORDER, "c5", None, [done[5], done[6]]), "c2")
        order = [*ORDER, "c7"]
        earlier_own = replace(self.dup(6, 5, against="c2"), fix="c3")
        done = {f.number: f for f in markers.resolve_duplicates([finding(5, against="c6", open=False, fix="c7"), earlier_own], order)}
        self.assertEqual(done[6].fix, "c3")
        self.assertEqual(markers.review_clean_target(order, "c5", None, [done[5], done[6]]), "c5")

    def test_an_original_raised_against_a_later_commit_does_not_cover_the_duplicate(self) -> None:
        """Guard: red if the `against` comparison is dropped, so commits between the two stay unchecked."""
        done = self.resolve(finding(5, against="c4"), self.dup(6, 5, against="c2"))
        self.assertTrue(markers.blocks(done[6]))

    def test_an_original_raised_against_the_same_commit_covers_the_duplicate(self) -> None:
        """Guard: red if the reach comparison stops being inclusive; "at or behind" covers an equal commit."""
        done = self.resolve(finding(5, against="c2"), self.dup(6, 5, against="c2"))
        self.assertFalse(markers.blocks(done[6]))

    def test_an_original_that_blocks_nothing_leaves_the_duplicate_blocking(self) -> None:
        """Guard: red if a closed-without-fix, not-planned, waived or parked original is treated as covering."""
        for over in (
            dict(open=False, not_planned=True),
            dict(open=False, waived=True),
            dict(severity="should", labels=frozenset({"hanging"})),
        ):
            done = self.resolve(finding(5, against="c1", **over), self.dup(6, 5))
            self.assertTrue(markers.blocks(done[6]), over)

    def test_a_chain_listed_dependent_first_settles_over_several_rounds(self) -> None:
        """Guard: red if a duplicate listed before its original is settled in a single pass only."""
        done = self.resolve(self.dup(7, 6), self.dup(6, 5), finding(5, against="c1", open=False, fix="c4"))
        self.assertEqual((done[7].fix, done[6].fix), ("c4", "c4"))
        done = self.resolve(self.dup(7, 6), self.dup(6, 5), finding(5, against="c1"))
        self.assertFalse(markers.blocks(done[7]) or markers.blocks(done[6]))

    def test_an_original_closed_without_a_fix_still_blocks_so_it_covers(self) -> None:
        """Guard: red if a blocking closed-without-fix Must original stops covering; it holds review-clean itself."""
        done = self.resolve(finding(5, against="c1", open=False), self.dup(6, 5))
        self.assertFalse(markers.blocks(done[6]))

    def test_a_missing_unnamed_or_self_named_original_leaves_the_duplicate_blocking(self) -> None:
        """Guard: red if a duplicate with no usable original is let through."""
        for original in (None, 99, 6):
            self.assertTrue(markers.blocks(self.resolve(self.dup(6, original))[6]), original)

    def test_a_duplicate_of_a_covered_duplicate_is_covered_too(self) -> None:
        """Guard: red if a chain of duplicates stops resolving at the first link."""
        blocking = self.resolve(finding(5, against="c1"), self.dup(6, 5, against="c2"), self.dup(7, 6, against="c3"))
        self.assertFalse(markers.blocks(blocking[7]))
        fixed = self.resolve(finding(5, against="c1", open=False, fix="c4"), self.dup(6, 5), self.dup(7, 6))
        self.assertEqual(fixed[7].fix, "c4")

    def test_a_duplicate_of_a_duplicate_is_covered_only_from_the_roots_reach(self) -> None:
        """Guard: red if a settled duplicate's reach is not the root's, or `against` rather than reach is compared down the chain."""
        later_root = self.resolve(finding(5, against="c3"), self.dup(6, 5, against="c4"), self.dup(7, 6, against="c2"))
        self.assertFalse(markers.blocks(later_root[6]))
        self.assertTrue(markers.blocks(later_root[7]))
        earlier_root = self.resolve(finding(5, against="c1"), self.dup(6, 5, against="c3"), self.dup(7, 6, against="c2"))
        self.assertFalse(markers.blocks(earlier_root[6]) or markers.blocks(earlier_root[7]))

    def test_a_chain_of_three_duplicates_keeps_the_roots_reach_at_every_link(self) -> None:
        """Guard: red if a link takes its reach from the original's own `against` instead of the reach the chain already carries."""
        chain = (finding(5, against="c1"), self.dup(6, 5, against="c2"), self.dup(7, 6, against="c3"))
        covered = self.resolve(*chain, self.dup(8, 7, against="c1"))
        self.assertFalse(any(markers.blocks(covered[n]) for n in (6, 7, 8)))
        uncovered = self.resolve(*chain, self.dup(8, 7, against="c0"))
        self.assertTrue(markers.blocks(uncovered[8]))
        self.assertFalse(markers.blocks(uncovered[7]))

    def test_two_duplicates_naming_each_other_stay_blocking(self) -> None:
        """Guard: red if a cycle of duplicates settles itself."""
        done = self.resolve(self.dup(5, 6), self.dup(6, 5))
        self.assertTrue(markers.blocks(done[5]) and markers.blocks(done[6]))

    def test_a_duplicate_closed_should_with_no_usable_original_keeps_blocking(self) -> None:
        """Guard: red if a duplicate-closed Should is let through with no named, completed or blocking original."""
        for original in (None, 99, 6):
            self.assertTrue(markers.blocks(self.resolve(self.dup(6, original, severity="should"))[6]), original)

    def test_a_duplicate_closed_should_follows_the_same_original_rule_as_a_must(self) -> None:
        """Guard: red if a duplicate-closed Should takes its original's fix, or is covered by a blocking one, differently from a Must."""
        for severity in ("must", "should"):
            fixed = self.resolve(finding(5, against="c1", open=False, fix="c4"), self.dup(6, 5, severity=severity))
            self.assertEqual(fixed[6].fix, "c4", severity)
            early = self.resolve(finding(5, against="c1", open=False, fix="c2"), self.dup(6, 5, severity=severity))
            self.assertTrue(markers.blocks(early[6]), severity)
            holding = self.resolve(finding(5, against="c1"), self.dup(6, 5, severity=severity))
            self.assertFalse(markers.blocks(holding[6]), severity)
            nothing = self.resolve(finding(5, against="c1", open=False, not_planned=True), self.dup(6, 5, severity=severity))
            self.assertTrue(markers.blocks(nothing[6]), severity)


class ReviewCleanTarget(unittest.TestCase):
    def target(self, findings: list[Finding], reviewed: str = "c5", current: str | None = None) -> str | None:
        return markers.review_clean_target(ORDER, reviewed, current, findings)

    def test_no_findings_reaches_reviewed(self) -> None:
        self.assertEqual(self.target([]), "c5")

    def test_an_unfixed_blocking_finding_stops_the_marker_just_before_its_commit(self) -> None:
        """Guard: red if a Must raised against c2 lets the marker reach c2 or beyond."""
        self.assertEqual(self.target([finding(against="c2")]), "c1")

    def test_a_fix_at_or_behind_the_reach_clears_the_finding(self) -> None:
        """Guard: red if a fix commit later than the reach still counts as fixed."""
        self.assertEqual(self.target([finding(against="c1", fix="c4", open=False)]), "c5")
        self.assertEqual(self.target([finding(against="c1", fix="c6", open=False)], reviewed="c5"), "c0")

    def test_a_fix_commit_that_is_not_on_main_does_not_clear_the_finding(self) -> None:
        """Guard: red if a fix naming a commit off main's first-parent list counts as fixed (a typo or side-branch sha must keep blocking)."""
        self.assertEqual(self.target([finding(against="c2", fix="deadbeef", open=False)]), "c1")

    def test_a_fix_moves_the_marker_only_as_far_as_its_own_commit(self) -> None:
        """Guard: red if the reach ignores the fix's position (a fix at c4 cannot clear a reach of c3)."""
        self.assertEqual(self.target([finding(against="c1", fix="c4", open=False)], reviewed="c3"), "c0")

    def test_a_closed_finding_with_no_fix_commit_still_blocks(self) -> None:
        """Guard: red if closed-without-commit counts as fixed."""
        self.assertEqual(self.target([finding(against="c3", open=False, fix=None)]), "c2")

    def test_the_earliest_unfixed_finding_wins_and_the_walk_repeats(self) -> None:
        """Guard: red if only the first pass of violators is considered."""
        found = [finding(1, against="c4"), finding(2, against="c2", fix="c4", open=False)]
        self.assertEqual(self.target(found), "c1")

    def test_a_finding_raised_against_the_reviewed_commit_itself_blocks(self) -> None:
        """Guard: red if the comparison against the reach is strict, leaving the boundary commit unchecked."""
        self.assertEqual(self.target([finding(against="c5")]), "c4")

    def test_a_finding_raised_beyond_reviewed_is_ignored(self) -> None:
        """Guard: red if a finding against a commit past `reviewed` holds the marker back."""
        self.assertEqual(self.target([finding(against="c6")]), "c5")

    def test_a_blocking_finding_on_the_first_commit_gives_none(self) -> None:
        self.assertIsNone(self.target([finding(against="c0")]))

    def test_the_marker_never_moves_backward_or_stays_put_as_a_move(self) -> None:
        """Guard: red if a target at or behind `current` is returned."""
        self.assertIsNone(self.target([finding(against="c4")], current="c3"))
        self.assertIsNone(self.target([], current="c5"))
        self.assertEqual(self.target([], current="c4"), "c5")

    def test_a_parked_should_does_not_hold_the_marker_back(self) -> None:
        self.assertEqual(self.target([finding(severity="should", labels=frozenset({"hanging"}))]), "c5")

    def test_a_finding_against_a_commit_not_on_main_is_an_error(self) -> None:
        """Guard: red if an unplaceable finding is silently ignored."""
        with self.assertRaises(ValueError):
            self.target([finding(against="elsewhere")])


class SuiteTarget(unittest.TestCase):
    def test_review_clean_is_tested_first_when_it_has_no_result(self) -> None:
        self.assertEqual(markers.suite_target("c6", "c3", {}), "c3")

    def test_main_is_tested_next_until_it_passes(self) -> None:
        """Guard: red if a failed head is not retried."""
        self.assertEqual(markers.suite_target("c6", "c3", {"c3": "pass"}), "c6")
        self.assertEqual(markers.suite_target("c6", "c3", {"c3": "fail", "c6": "fail"}), "c6")

    def test_a_failed_review_clean_is_not_retried_before_main(self) -> None:
        """Guard: red if a failed result counts as no result."""
        self.assertEqual(markers.suite_target("c6", "c3", {"c3": "fail"}), "c6")

    def test_nothing_to_test_skips_the_firing(self) -> None:
        self.assertIsNone(markers.suite_target("c6", "c3", {"c3": "pass", "c6": "pass"}))

    def test_with_no_review_clean_marker_main_is_the_target(self) -> None:
        self.assertEqual(markers.suite_target("c6", None, {}), "c6")


class CarryAllowed(unittest.TestCase):
    PATTERNS = ["docs/release-notes.md", "docs/notes/*.json"]

    def test_only_allowlisted_paths_qualify(self) -> None:
        """Guard: red if one non-allowlisted file among allowed ones still qualifies (all -> any)."""
        self.assertTrue(markers.carry_allowed(["docs/release-notes.md", "docs/notes/a.json"], self.PATTERNS))
        self.assertFalse(markers.carry_allowed(["docs/release-notes.md", "scripts/x.py"], self.PATTERNS))

    def test_an_empty_change_list_does_not_qualify(self) -> None:
        """Guard: red if `all([])` is allowed to pass."""
        self.assertFalse(markers.carry_allowed([], self.PATTERNS))

    def test_an_empty_allowlist_qualifies_nothing(self) -> None:
        self.assertFalse(markers.carry_allowed(["docs/release-notes.md"], []))


class CleanGreenTarget(unittest.TestCase):
    def pick(self, review_clean="c4", current=None, passed=("c2",), carry_diff=None, patterns=("docs/n.md",)):
        return markers.clean_green_target(ORDER, review_clean, current, set(passed), carry_diff, list(patterns))

    def test_the_newest_passed_commit_at_or_behind_review_clean(self) -> None:
        self.assertEqual(self.pick(passed=("c1", "c3", "c6")), ("c3", None))

    def test_a_passed_commit_beyond_review_clean_is_never_chosen(self) -> None:
        """Guard: red if the upper bound is dropped, which would let clean-green pass review-clean."""
        self.assertIsNone(self.pick(passed=("c6",)))

    def test_a_passed_commit_not_ahead_of_the_marker_is_not_a_move(self) -> None:
        """Guard: red if the lower bound is dropped, which would move clean-green backward."""
        self.assertIsNone(self.pick(current="c3", passed=("c2", "c3")))

    def test_review_clean_itself_passing_is_chosen_uncarried(self) -> None:
        self.assertEqual(self.pick(passed=("c2", "c4")), ("c4", None))

    def test_a_marker_already_at_review_clean_does_not_move(self) -> None:
        """Guard: red if the move is not required to be strictly ahead of the marker."""
        self.assertIsNone(self.pick(current="c4", passed=("c2", "c4")))

    def test_review_clean_passing_its_own_suite_is_never_recorded_as_a_carry(self) -> None:
        """Guard: red if a real pass is reported as carried from an earlier commit."""
        self.assertEqual(self.pick(passed=("c2", "c4"), carry_diff=["docs/n.md"]), ("c4", None))

    def test_a_carry_needs_release_prep_and_an_allowlisted_diff(self) -> None:
        """Guard: red if the carry applies without a carry diff or with a disallowed one."""
        self.assertEqual(self.pick(carry_diff=["docs/n.md"]), ("c4", "c2"))
        self.assertEqual(self.pick(carry_diff=None), ("c2", None))
        self.assertEqual(self.pick(carry_diff=["scripts/x.py"]), ("c2", None))

    def test_a_carry_is_recorded_from_the_newest_earlier_passed_commit(self) -> None:
        """Guard: red if the carry names the oldest earlier pass, hiding files a later tested commit changed."""
        self.assertEqual(self.pick(passed=("c1", "c2"), carry_diff=["docs/n.md"]), ("c4", "c2"))

    def test_a_carry_needs_an_earlier_passed_commit(self) -> None:
        """Guard: red if a carry is allowed with nothing ever having passed."""
        self.assertIsNone(self.pick(passed=(), carry_diff=["docs/n.md"]))


class Trust(unittest.TestCase):
    def test_only_trusted_authors_count_for_evidence(self) -> None:
        """Guard: red if a forged evidence comment from any other association is read."""
        sha = "a" * 40
        body = f"<!-- local-full-suite-evidence sha={sha} finished=2026-01-01T00:00:00Z aggregate=pass -->"
        for association in ("OWNER", "MEMBER", "COLLABORATOR"):
            self.assertEqual(markers.evidence_results([{"author_association": association, "body": body}]), {sha: "pass"})
        for association in ("CONTRIBUTOR", "NONE", "FIRST_TIME_CONTRIBUTOR", None):
            self.assertEqual(markers.evidence_results([{"author_association": association, "body": body}]), {})

    def test_a_pass_beats_a_fail_for_the_same_commit(self) -> None:
        sha = "b" * 40
        mark = lambda r: {"author_association": "OWNER", "body": f"<!-- local-full-suite-evidence sha={sha} finished=x aggregate={r} -->"}  # noqa: E731
        self.assertEqual(markers.evidence_results([mark("fail"), mark("pass")]), {sha: "pass"})
        self.assertEqual(markers.evidence_results([mark("pass"), mark("fail")]), {sha: "pass"})
        self.assertEqual(markers.evidence_results([mark("fail")]), {sha: "fail"})


class Pure(unittest.TestCase):
    def test_the_window_is_everything_after_the_base(self) -> None:
        self.assertEqual(markers.window_after(ORDER, "c4"), ["c5", "c6"])
        self.assertEqual(markers.window_after(ORDER, None), ORDER)
        self.assertEqual(markers.window_after(ORDER, "elsewhere"), ORDER)
        self.assertEqual(markers.window_after(ORDER, "c6"), [])

    def test_the_repository_is_read_from_either_remote_form(self) -> None:
        for url in ("https://github.com/o/r.git", "git@github.com:o/r.git", "https://github.com/o/r"):
            self.assertEqual(markers.parse_repo(url), "o/r")
        with self.assertRaises(RuntimeError):
            markers.parse_repo("/some/local/path")

    def test_the_allowlist_skips_blank_and_comment_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "allow.txt"
            path.write_text("# header\n\ndocs/a.md\n  docs/b/*.json  \n", encoding="utf-8")
            self.assertEqual(markers.read_allowlist(path), ["docs/a.md", "docs/b/*.json"])
            self.assertEqual(markers.read_allowlist(Path(tmp) / "missing.txt"), [])


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=clean_git_env())
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr}")
    return done.stdout.strip()


class FindingFromIssue(unittest.TestCase):
    """`build_finding` reads one issue; it needs a repository only to resolve short shas."""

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

    def issue(self, body: str, association: str = "OWNER", **over: object) -> dict:
        return {"number": 7, "state": "open", "author_association": association, "body": body, "labels": [{"name": "x"}], **over}

    def test_a_marker_in_an_untrusted_issue_body_is_ignored(self) -> None:
        """Guard: red if the issue author's association is not checked (anyone may open a labelled issue)."""
        body = self.mark("must", self.shas[1][:10])
        with self.assertRaises(ValueError):
            markers.build_finding(self.issue(body, "NONE"), [], None, self.shas)
        self.assertIsNotNone(markers.build_finding(self.issue(body, "MEMBER"), [], None, self.shas))

    def test_an_untrusted_fix_comment_on_a_closed_issue_adds_no_fix(self) -> None:
        """Guard: red if the comment filter is removed; the issue is closed with no closing commit, so only the filter keeps the forged fix out."""
        closed = self.issue(self.mark("must", self.shas[1]), state="closed", state_reason="completed")
        for association in ("NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", None):
            forged = [{"author_association": association, "body": f"<!-- post-merge-fix sha={self.shas[2]} -->"}]
            with self.subTest(association=association):
                self.assertIsNone(markers.build_finding(closed, forged, None, self.shas).fix)  # type: ignore[union-attr]
        trusted = [{"author_association": "OWNER", "body": f"<!-- post-merge-fix sha={self.shas[2]} -->"}]
        self.assertEqual(markers.build_finding(closed, trusted, None, self.shas).fix, self.shas[2])  # type: ignore[union-attr]

    def test_an_untrusted_severity_comment_cannot_raise_a_finding_to_a_must(self) -> None:
        """Guard: red if the comment filter is removed; a forged Must marker on a Should finding would block `review-clean`."""
        should = self.issue(self.mark("should", self.shas[3]))
        forged = [{"author_association": "NONE", "body": self.mark("must", self.shas[1])}]
        found = markers.build_finding(should, forged, None, self.shas)
        self.assertEqual((found.severity, found.against), ("should", self.shas[3]))  # type: ignore[union-attr]

    def test_an_untrusted_comment_alone_cannot_place_a_finding(self) -> None:
        """Guard: red if the comment filter is removed; the issue body carries no trusted marker."""
        forged = [{"author_association": "NONE", "body": self.mark("must", self.shas[1])}]
        with self.assertRaises(ValueError):
            markers.build_finding(self.issue("no marker here"), forged, None, self.shas)

    def test_severity_is_must_if_any_marker_is_and_against_is_the_oldest(self) -> None:
        comments = [{"author_association": "OWNER", "body": self.mark("must", self.shas[1])}]
        found = markers.build_finding(self.issue(self.mark("should", self.shas[3])), comments, None, self.shas)
        self.assertEqual((found.severity, found.against), ("must", self.shas[1]))  # type: ignore[union-attr]

    def test_the_closing_commit_is_the_fix_and_a_trusted_comment_is_the_fallback(self) -> None:
        body = self.mark("must", self.shas[1])
        closed = self.issue(body, state="closed", state_reason="completed")
        self.assertEqual(markers.build_finding(closed, [], self.shas[2], self.shas).fix, self.shas[2])  # type: ignore[union-attr]
        fallback = [{"author_association": "OWNER", "body": f"<!-- post-merge-fix sha={self.shas[3][:9]} -->"}]
        self.assertEqual(markers.build_finding(closed, fallback, None, self.shas).fix, self.shas[3])  # type: ignore[union-attr]

    def test_closed_as_not_planned_is_flagged_and_open_is_read_from_state(self) -> None:
        body = self.mark("should", self.shas[1])
        done = markers.build_finding(self.issue(body, state="closed", state_reason="not_planned"), [], None, self.shas)
        self.assertEqual((done.open, done.not_planned), (False, True))  # type: ignore[union-attr]
        completed = markers.build_finding(self.issue(body, state="closed", state_reason="completed"), [], None, self.shas)
        self.assertFalse(completed.not_planned)  # type: ignore[union-attr]

    def test_a_duplicate_closed_should_is_flagged_duplicate_and_names_its_original(self) -> None:
        """Guard: red if a duplicate-closed Should is flagged never-blocking again, or its named original is not read."""
        body = self.mark("should", self.shas[1])
        named = [{"author_association": "OWNER", "body": "<!-- post-merge-duplicate-of #9 -->"}]
        done = markers.build_finding(self.issue(body, state="closed", state_reason="duplicate"), named, None, self.shas)
        self.assertEqual((done.open, done.not_planned, done.duplicate, done.duplicate_of), (False, False, True, 9))  # type: ignore[union-attr]
        self.assertTrue(markers.blocks(done))  # type: ignore[arg-type]

    def test_a_duplicate_closed_must_still_blocks_and_names_its_original(self) -> None:
        """Guard: red if a duplicate-closed Must is flagged never-blocking again, or an untrusted comment names its original."""
        body = self.mark("must", self.shas[1])
        issue = self.issue(body, state="closed", state_reason="duplicate")
        named = [{"author_association": "OWNER", "body": "<!-- post-merge-duplicate-of #9 -->"}]
        done = markers.build_finding(issue, named, None, self.shas)
        self.assertEqual((done.not_planned, done.duplicate_of), (False, 9))  # type: ignore[union-attr]
        self.assertTrue(done.duplicate)  # type: ignore[union-attr]
        for reason in ("completed", "not_planned"):
            other = markers.build_finding(self.issue(body, state="closed", state_reason=reason), [], None, self.shas)
            self.assertFalse(other.duplicate, reason)  # type: ignore[union-attr]
        self.assertTrue(markers.blocks(done))  # type: ignore[arg-type]
        stranger = [{"author_association": "NONE", "body": "<!-- post-merge-duplicate-of #9 -->"}]
        self.assertIsNone(markers.build_finding(issue, stranger, None, self.shas).duplicate_of)  # type: ignore[union-attr]
        self.assertIsNone(markers.build_finding(issue, [], None, self.shas).duplicate_of)  # type: ignore[union-attr]
        completed = self.issue(body, state="closed", state_reason="completed")
        self.assertIsNone(markers.build_finding(completed, named, None, self.shas).duplicate_of)  # type: ignore[union-attr]

    def test_a_duplicate_closed_should_without_a_trusted_named_original_still_blocks(self) -> None:
        """Guard: red if a duplicate-closed Should with no name, or only an untrusted one, is flagged never-blocking."""
        body = self.mark("should", self.shas[1])
        issue = self.issue(body, state="closed", state_reason="duplicate")
        stranger = [{"author_association": "NONE", "body": "<!-- post-merge-duplicate-of #9 -->"}]
        for comments in ([], stranger):
            done = markers.build_finding(issue, comments, None, self.shas)
            self.assertEqual((done.duplicate, done.duplicate_of, done.not_planned), (True, None, False))  # type: ignore[union-attr]
            self.assertTrue(markers.blocks(done))  # type: ignore[arg-type]

    def test_a_duplicate_flag_needs_a_closed_finding_and_the_newest_name_wins(self) -> None:
        """Guard: red if `closed` or the newest-comment pick is dropped."""
        body = self.mark("must", self.shas[1])
        reopened = markers.build_finding(self.issue(body, state="open", state_reason="duplicate"), [], None, self.shas)
        self.assertEqual((reopened.open, reopened.duplicate), (True, False))  # type: ignore[union-attr]
        two = [
            {"author_association": "OWNER", "body": "<!-- post-merge-duplicate-of #8 -->"},
            {"author_association": "MEMBER", "body": "<!-- post-merge-duplicate-of #" + "12 -->"},
        ]
        closed = self.issue(body, state="closed", state_reason="duplicate")
        self.assertEqual(markers.build_finding(closed, two, None, self.shas).duplicate_of, 12)  # type: ignore[union-attr]
        should = self.issue(self.mark("should", self.shas[1]), state="closed", state_reason="duplicate")
        self.assertEqual(markers.build_finding(should, two, None, self.shas).duplicate_of, 12)  # type: ignore[union-attr]

    def test_a_naming_comment_counts_only_on_a_closed_duplicate_and_may_have_no_body(self) -> None:
        """Guard: red if an open or non-duplicate issue's name is read, or a comment with no body raises."""
        body = self.mark("must", self.shas[1])
        named = [{"author_association": "OWNER", "body": "<!-- post-merge-duplicate-of #9 -->"}]
        for state, reason in (("open", "duplicate"), ("closed", None)):
            issue = self.issue(body, state=state, state_reason=reason)
            self.assertIsNone(markers.duplicate_original(issue, named), (state, reason))
        closed = self.issue(body, state="closed", state_reason="duplicate")
        blank = [{"author_association": "OWNER", "body": None}, *named]
        self.assertEqual(markers.duplicate_original(closed, blank), 9)

    def test_an_open_ticket_with_a_never_blocking_reason_still_blocks(self) -> None:
        """Guard: red if the `state == closed` operand is dropped; a reopened ticket would stop blocking."""
        body = self.mark("should", self.shas[1])
        for reason in ("not_planned", "duplicate"):
            reopened = markers.build_finding(self.issue(body, state="open", state_reason=reason), [], None, self.shas)
            self.assertFalse(reopened.not_planned, reason)  # type: ignore[union-attr]

    def test_a_marker_against_a_commit_off_main_is_an_error(self) -> None:
        """Guard: red if an unplaceable `against` is dropped instead of failing closed."""
        with self.assertRaises(ValueError):
            markers.build_finding(self.issue(self.mark("must", self.shas[3])), [], None, self.shas[:3])

    def test_a_labelled_issue_with_no_trusted_marker_fails_closed(self) -> None:
        """Guard: red if it is skipped, which would let `review-clean` pass an open Must."""
        with self.assertRaises(ValueError):
            markers.build_finding(self.issue("no marker here"), [], None, self.shas)

    def test_the_newest_trusted_fix_comment_wins_over_an_older_one(self) -> None:
        """Guard: red if the first fix comment still wins; a reopened finding's later comment names the real fix."""
        body = self.mark("must", self.shas[1])
        comments = [
            {"author_association": "OWNER", "body": f"<!-- post-merge-fix sha={self.shas[2]} -->"},
            {"author_association": "OWNER", "body": f"<!-- post-merge-fix sha={self.shas[3]} -->"},
        ]
        closed = markers.build_finding(self.issue(body, state="closed"), comments, None, self.shas)
        self.assertEqual(closed.fix, self.shas[3])  # type: ignore[union-attr]

    def test_a_last_close_with_a_commit_beats_any_fix_comment(self) -> None:
        """Guard: red if a comment overrides the closing commit of the last close."""
        body = self.mark("must", self.shas[1])
        comments = [{"author_association": "OWNER", "body": f"<!-- post-merge-fix sha={self.shas[3]} -->"}]
        closed = markers.build_finding(self.issue(body, state="closed"), comments, self.shas[2], self.shas)
        self.assertEqual(closed.fix, self.shas[2])  # type: ignore[union-attr]

    CHOICE = 'Decision recorded: chose "Accept the waiver" on the question "Waive the lint exception for the legacy module".'
    CARD = "Waiver accepted on decision card dc-4821 for the legacy module."

    def waived(self, comments: list[dict], reopened_at: str | None = None, **over: object) -> bool:
        issue = self.issue(self.mark("must", self.shas[1]), **{"state": "closed", **over})
        found = markers.build_finding(issue, comments, None, self.shas, reopened_at)
        return found.waived  # type: ignore[union-attr]

    def test_each_accept_and_waive_form_of_the_option_counts(self) -> None:
        """Guard: red if any one of the accept or waive word forms stops counting as the choice."""
        for option in ("Accepted the waiver", "Accept the waiver", "Accept and waive it", "Accept, waived"):
            with self.subTest(option=option):
                body = f'Owner chose "{option}" for the legacy module.'
                self.assertTrue(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_a_trusted_waiver_quoting_the_chosen_option_or_a_card_id_resolves_the_finding(self) -> None:
        """Guard: red if a closed finding with a trusted waiver comment stays blocking, for either quoted form."""
        for body in (self.CHOICE, self.CARD, self.CHOICE.upper(), self.CARD.upper()):
            for association in ("OWNER", "MEMBER", "COLLABORATOR"):
                with self.subTest(body=body[:30], association=association):
                    self.assertTrue(self.waived([{"author_association": association, "body": body}]))

    def test_a_waiver_from_an_untrusted_author_does_not_resolve_the_finding(self) -> None:
        """Guard: red if the comment author's association is not checked, so anyone could waive a Must."""
        for association in ("NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", None):
            with self.subTest(association=association):
                self.assertFalse(self.waived([{"author_association": association, "body": self.CHOICE}]))

    def test_a_waiver_quoting_neither_the_option_nor_a_card_id_does_not_resolve_the_finding(self) -> None:
        """Guard: red if the word `waiver` alone, or a quoted choice without it, resolves the finding."""
        for body in (
            "Owner waiver accepted.",
            'Owner decision: chose "Fix it now" on the question "Waive the lint exception?".',
            "Owner waiver: see the decision card for details.",
            "The decision card dc-4821 is still open.",
            "Owner waiver: the owner chose to accept it.",
            'Owner chose "Fix it now" on decision card dc-1. No waiver.',
            'Owner decision: chose "Reject the waiver".',
            'Waiver offered; owner chose "Fix it now".',
            "Waiver discussion pending, see decision card later.",
            "Waiver accepted, see decision card later.",
            "Waiver discussion pending on decision card dc-4821.",
            'Waiver note: owner chose "Accept the change" earlier.',
            "Accepted on decision card dc-4821.",
            "Waiver accepted on decision card alpha.",
            "Waiver accepted on decision card 2026-01-01.",
            'Options: "Accept the waiver" or "Fix it now"; owner has not answered.',
            "Waiver accepted on decision card",
            'Owner chose "Fix now" over "Accept the waiver".',
            'Options: "Accept the waiver" or "Fix it now"; the owner has not yet chosen.',
            "Waiver not accepted on decision card dc-4821.",
            'Owner chose "Accept the waiver" unless the fix lands first.',
            'Owner chose "Accept the waiver" - not yet confirmed.',
            "Waiver accepted on decision card dc-4821 (not yet)",
            "Waiver accepted? See decision card dc-4821.",
            'Owner chose "Accept the waiver" or "Fix it now"?',
            "Waiver accepted on decision card dc-4821, owner didn't say.",
            "Owner hasn't chose \"Accept the waiver\".",
            "Owner chose to accept the waiver.",
            'Owner chose "Waive the lint exception".',
            "Owner hasn\u2019t chose \"Accept the waiver\".",
            "Waiver accepted on decision card dc-4821 isn\u2019t final.",
            "Unaccepted waiver on decision card dc-4821.",
            'Owner chose "Accept the waiver". Later the owner chose "Fix it now"; waiver not granted.',
            'Owner chose "Reject the waiver; accept the fix".',
            None,
        ):
            with self.subTest(body=body):
                self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_a_card_id_after_the_word_id_resolves_the_finding(self) -> None:
        """Guard: red if the optional `id` word is taken as the card id."""
        self.assertTrue(self.waived([{"author_association": "OWNER", "body": "Waiver accepted on decision card id dc-4821."}]))

    def test_every_refusal_word_defeats_a_waiver_in_both_forms(self) -> None:
        """Guard: red if any word of the refusal set stops refusing, or trailing punctuation hides it."""
        for word in ("not", "no", "never", "pending", "rejected", "reject", "declined", "decline", "refuse", "refused", "cannot", "unless", "until", "maybe", "revoked", "withdrawn", "reversed", "if", "without", "over", "instead", "yet"):
            for form in (word, word + ",", word + ".", word + ";", word + ":", word + "!", "(" + word + ")"):
                with self.subTest(word=form, branch="card"):
                    body = f"Waiver accepted on decision card dc-4821 {form} more."
                    self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))
                with self.subTest(word=form, branch="choice-before"):
                    body = f'Owner {form} chose "Accept the waiver".'
                    self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))
                with self.subTest(word=form, branch="choice-option"):
                    body = f'Owner chose "Accept the waiver {form}".'
                    self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_the_accepted_waiver_word_order_resolves_the_finding(self) -> None:
        """Guard: red if the `accepted waiver` word order stops counting beside `waiver accepted`."""
        self.assertTrue(self.waived([{"author_association": "OWNER", "body": "Accepted waiver on decision card dc-4821."}]))

    def test_curly_quotes_around_the_chosen_option_resolve_the_finding(self) -> None:
        """Guard: red if either curly quote is no longer normalised, so a pasted option never matches."""
        for body in ("Owner chose \u201cAccept the waiver\u201d to move on.", 'Owner chose \u201cAccept the waiver" on the question.', 'Owner chose "Accept the waiver\u201d on the question.'):
            with self.subTest(body=body):
                self.assertTrue(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_a_refusal_word_joined_to_its_neighbour_by_punctuation_still_refuses(self) -> None:
        """Guard: red if a refusal word is only read when whitespace separates it, in either form."""
        for joiner in ("\u2014", "/", "-", ":", "(", ")", "'", "\u2013"):
            for body in (
                f'Owner chose "Accept the waiver"{joiner}not today.',
                f'Owner chose "Accept the waiver" later{joiner}pending{joiner}review.',
                f"Waiver accepted on decision card dc-7305: scope{joiner}not{joiner}agreed.",
            ):
                with self.subTest(body=body):
                    self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_an_option_that_only_contains_the_accept_and_waive_letters_is_not_an_acceptance(self) -> None:
        """Guard: red if the option is matched as a substring, so a decline option reads as an acceptance."""
        for body in ('Owner chose "Unacceptable waiver, rework it".', 'Owner chose "Unaccepted waiver terms".', 'Owner chose "Waivers are acceptable".'):
            with self.subTest(body=body):
                self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_the_word_chose_needs_a_space_after_it(self) -> None:
        """Guard: red if `chose` glued to the quote counts as a choice."""
        for body in ('Owner chose"Accept it as a waiver".', 'Owner chosen"Accept it as a waiver".'):
            with self.subTest(body=body):
                self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_invisible_characters_inside_a_refusal_word_do_not_hide_it(self) -> None:
        """Guard: red if a zero-width character or soft hyphen inside a refusal word hides it from the glued read."""
        for body in ('Owner chose "Accept the waiver" \u2014 n\u200bot.', 'Owner chose "Accept the waiver" n\u00adot final.', "Waiver accepted on decision card dc-7305 not\u200b."):
            with self.subTest(body=body):
                self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_a_waive_word_hidden_inside_a_longer_word_is_not_an_acceptance(self) -> None:
        """Guard: red if the waive side of the option is matched by letters instead of whole words."""
        self.assertFalse(self.waived([{"author_association": "OWNER", "body": 'Owner chose "Accept the unwaivable risk".'}]))

    def test_the_second_choice_needs_a_space_after_chose_too(self) -> None:
        """Guard: red if a later `chose` glued to its quote counts."""
        self.assertFalse(self.waived([{"author_association": "OWNER", "body": 'Owner chose "Fix now"; owner chosen"Accept it as a waiver".'}]))

    def test_a_refusal_word_with_punctuation_or_a_mark_inside_it_still_refuses(self) -> None:
        """Guard: red if a refusal word spelled with a separator, combining mark or variation selector inside it is read as fragments."""
        words = ("re-fuse", "de-cline", "can-not", "i-f", "r\u0300eject", "decl\u0302ine", "w\u20ddithout", "nev\u0903er", "y\ufe0eet")
        for word in words:
            for body in (f'Owner chose "Accept the waiver" {word} for now.', f"Waiver accepted on decision card dc-6612, {word} for now."):
                with self.subTest(body=body):
                    self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_a_refusal_word_split_inside_and_joined_to_a_neighbour_still_refuses(self) -> None:
        """Guard: red if only the single pieces or the whole glued word are read, not every contiguous run of a word's pieces."""
        shapes = (
            "re{i}ject{o}now", "de{i}cline{o}ok", "can{i}not{o}go", "i{i}f{o}needed", "soon{o}re{i}fuse", "x{o}y{o}can{i}not{o}z",
            "n{i}e{i}v{i}e{i}r{o}done", "x{o}u{i}n{i}l{i}e{i}s{i}s{o}y", "w{i}i{i}t{i}h{i}o{i}u{i}t{o}ok", "r{i}e{i}f{i}u{i}s{i}e{i}d{o}soon",
        )
        for inner, outer in (("-", "-"), (".", "-"), ("/", "."), ("_", "/"), ("-", "_"), (".", "."), ("3", "-"), ("\u2014", "."), ("\u0301", "/")):
            for shape in shapes:
                word = shape.format(i=inner, o=outer)
                for body in (f'Owner chose "Accept the waiver", {word}.', f"Waiver accepted on decision card dc-6612, {word}."):
                    with self.subTest(body=body):
                        self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_neighbouring_whitespace_words_that_would_glue_into_a_refusal_word_still_accept(self) -> None:
        """Guard: red if a glued run may cross from one whitespace word into the next, so `with` `out-of-scope` reads as `without`."""
        for body in (
            'Owner chose "Accept the waiver" with out-of-scope items deferred.',
            "Waiver accepted on decision card dc-12a; the work goes on with out-of-band checks.",
        ):
            with self.subTest(body=body):
                self.assertTrue(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_an_apostrophe_inside_a_refusal_word_still_refuses(self) -> None:
        """Guard: red if an apostrophe between the letters of a refusal word hides it from the list."""
        for word in ("n'o't", "n'o-t", "with'out", "un\u2019til", "r\u2018e\u2019fused", "x-n'o't"):
            for body in (f'Owner chose "Accept the waiver" {word} now.', f"Waiver accepted on decision card dc-6612, {word} now."):
                with self.subTest(body=body):
                    self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_the_runs_of_a_long_punctuated_word_grow_linearly(self) -> None:
        """Guard: red if a word's runs are not capped, so their count grows with the square of its pieces."""
        runs = sum(1 for _ in markers._runs(["a-" * 1000 + "z"]))
        self.assertLess(runs, 30_000)
        # 21 one-letter pieces: each start reaches RUN_LIMIT + 1 = 17 glued characters, then stops.
        self.assertEqual(sum(1 for _ in markers._runs(["a-" * 20 + "a"])), 221)
        body = 'Owner chose "Accept the waiver" ' + "a-" * 1000 + "z."
        self.assertTrue(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_hyphenated_ordinary_words_do_not_withhold_a_genuine_waiver(self) -> None:
        """Guard: red if gluing runs of pieces refuses ordinary hyphenated words whose runs hold no refusal word."""
        body = 'Owner chose "Accept the waiver" for the follow-up work on the well-known module.'
        self.assertTrue(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_a_refusal_word_followed_by_a_digit_still_refuses(self) -> None:
        """Guard: red if a digit is kept as part of a word, so `never3x` reads as one unlisted word."""
        self.assertFalse(self.waived([{"author_association": "OWNER", "body": 'Owner chose "Accept the waiver" never3x.'}]))

    def test_a_card_phrase_followed_by_punctuation_is_not_a_waiver(self) -> None:
        """Guard: red if the padding after the card phrase is dropped, so `waiver accepted,` matches as a phrase."""
        self.assertFalse(self.waived([{"author_association": "OWNER", "body": "Waiver accepted, decision card dc-6612."}]))

    def test_a_quoted_contraction_still_refuses(self) -> None:
        """Guard: red if the quotes around a contraction stop it reading as a refusal."""
        body = "Owner chose \"Accept the waiver\" but 'isn't' final."
        self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))
        body = "Owner chose \"Accept the waiver\" but \u2018isn\u2018t final."
        self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_a_card_phrase_at_the_end_or_after_a_newline_resolves_the_finding(self) -> None:
        """Guard: red if the padding that makes the card phrase match whole words drops the phrase at either edge."""
        for body in ("Recorded on decision card dc-7305 as a waiver accepted", "Done.\nWaiver accepted on decision card dc-7305."):
            with self.subTest(body=body):
                self.assertTrue(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_the_closing_curly_quote_ends_the_option(self) -> None:
        """Guard: red if the closing curly quote is not normalised, so the option runs on into the next words."""
        self.assertFalse(self.waived([{"author_association": "OWNER", "body": "Owner chose \u201cFix now\u201d to accept the waiver."}]))

    def test_only_the_three_words_before_the_choice_and_every_later_choice_are_read(self) -> None:
        """Guard: red if the look-back widens past three words, or only the first `chose` is read."""
        self.assertTrue(self.waived([{"author_association": "OWNER", "body": 'Not sure, the owner chose "Accept the waiver".'}]))
        self.assertTrue(self.waived([{"author_association": "OWNER", "body": 'Owner chose "Fix it now". Later the owner chose "Accept the waiver".'}]))

    def test_the_window_the_opening_quote_and_the_body_start_are_read(self) -> None:
        """Guard: red if the three-word window shrinks, an unquoted option counts, or a body starting with `chose` is skipped."""
        for body in ('Owner not sure but chose "Accept the waiver".', 'Not now: owner chose "Accept the waiver".'):
            with self.subTest(body=body):
                self.assertFalse(self.waived([{"author_association": "OWNER", "body": body}]))
        for body in ('Chose "Accept the waiver" on the card.', 'Owner chose   "Accept the waiver" on the card.', "Waiver was accepted on decision card dc-4821.", "Waiver has been accepted on decision card dc-4821."):
            with self.subTest(body=body):
                self.assertTrue(self.waived([{"author_association": "OWNER", "body": body}]))

    def test_a_refused_waiver_on_a_must_still_blocks_review_clean(self) -> None:
        """Guard: red if a refused waiver comment lets a Must through to review-clean."""
        found = self.read([{"event": "closed", "commit_id": None}], [{"author_association": "OWNER", "body": "Waiver not accepted on decision card dc-4821."}])
        self.assertFalse(found.waived)
        self.assertTrue(markers.blocks(found))
        self.assertEqual(markers.review_clean_target(ORDER, "c5", None, [replace(found, against="c2", fix=None)]), "c1")

    def test_a_waiver_counts_only_on_a_closed_issue_and_only_after_the_last_reopen(self) -> None:
        """Guard: red if an open finding is waived, or a waiver posted before the last reopen still counts."""
        comment = {"author_association": "OWNER", "created_at": "2026-01-01T00:00:00Z", "body": self.CHOICE}
        self.assertFalse(self.waived([comment], state="open"))
        self.assertFalse(self.waived([comment], reopened_at="2026-01-02T00:00:00Z"))
        self.assertTrue(self.waived([{**comment, "created_at": "2026-01-03T00:00:00Z"}], reopened_at="2026-01-02T00:00:00Z"))

    def test_a_waived_finding_skips_the_fix_derivation_and_keeps_no_fix(self) -> None:
        """Guard: red if derivation still runs for a waived finding, or a fix is invented for it."""
        original = markers.derive_fix
        markers.derive_fix = mock.Mock(return_value=self.shas[3])  # type: ignore[assignment]
        self.addCleanup(setattr, markers, "derive_fix", original)
        found = self.read([{"event": "closed", "commit_id": None}], [{"author_association": "OWNER", "body": self.CHOICE}])
        self.assertTrue(found.waived)
        self.assertIsNone(found.fix)
        markers.derive_fix.assert_not_called()  # type: ignore[attr-defined]

    def read(self, events: list[dict], comments: list[dict]) -> Finding:
        """`read_findings` over one closed Must raised against shas[1], with canned API payloads."""
        issue = self.issue(self.mark("must", self.shas[1]), state="closed", state_reason="completed")

        def fake(path: str, paginate: bool = False) -> list[dict] | dict:
            if "/timeline" in path:
                return []  # no merged PR cross-references this issue
            if "/events" in path:
                return events
            if "/comments" in path:
                return comments
            if "/issues?" in path:
                return [issue]
            return {"default_branch": "main"}  # the repo lookup `read_findings` makes before trying derivation

        original = markers.gh_json
        markers.gh_json = fake  # type: ignore[assignment]
        self.addCleanup(setattr, markers, "gh_json", original)
        real_run = subprocess.run

        def refuse_gh(cmd: list[str], *a: object, **kw: object) -> subprocess.CompletedProcess[str]:
            self.assertNotEqual(cmd[0], "gh", "an underivable finding must never post a fix comment")
            return real_run(cmd, *a, **kw)  # type: ignore[call-overload]

        with mock.patch.object(subprocess, "run", side_effect=refuse_gh):
            [found] = markers.read_findings("o/r", self.shas)
        return found

    def test_the_comment_record_fix_by_owner_posts_is_read_as_the_fix(self) -> None:
        """Guard: red if the posted body is not what `read_findings` accepts from a trusted author, or if an untrusted author's copy counts."""
        posted: list[list[str]] = []
        with mock.patch.object(markers, "git"), mock.patch.object(markers, "order_of_main", return_value=self.shas), \
                mock.patch.object(markers, "gh_json", return_value=_closed_issue()), \
                mock.patch.object(markers.subprocess, "run", side_effect=lambda cmd, **_k: posted.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")), \
                mock.patch("sys.stderr"):
            self.assertEqual(markers.record_fix_by_owner("o/r", 7, "dc-4821", "Accept", "2026-01-01", "decided"), 0)
        body = next(arg for arg in posted[0] if arg.startswith("body="))[len("body="):]
        events = [{"event": "closed", "commit_id": None}]
        self.assertEqual(self.read(events, [{"author_association": "OWNER", "body": body}]).fix, self.shas[-1])
        self.assertIsNone(self.read(events, [{"author_association": "NONE", "body": body}]).fix)

    def test_a_reopened_must_closed_by_hand_takes_the_comment_fix_not_the_first_closing_commit(self) -> None:
        """Guard: red if the first closing commit survives a manual last close; `review-clean` then passes a Must still on main."""
        events = [{"event": "closed", "commit_id": self.shas[2]}, {"event": "reopened"}, {"event": "closed", "commit_id": None}]
        comments = [{"author_association": "OWNER", "body": f"<!-- post-merge-fix sha={self.shas[3]} -->"}]
        self.assertEqual(self.read(events, comments).fix, self.shas[3])

    def test_a_reopened_must_closed_by_hand_with_no_comment_has_no_fix(self) -> None:
        """Guard: red if the first closing commit is kept; with no fix the finding keeps blocking."""
        events = [{"event": "closed", "commit_id": self.shas[2]}, {"event": "reopened"}, {"event": "closed", "commit_id": None}]
        self.assertIsNone(self.read(events, []).fix)

    def test_a_fix_comment_from_before_the_last_reopen_does_not_count(self) -> None:
        """Guard: red if a comment posted before the reopen still names the fix, so a Must closed by hand again with no new comment would pass."""
        events = [
            {"event": "closed", "commit_id": None, "created_at": "2026-01-01T00:00:00Z"},
            {"event": "reopened", "created_at": "2026-01-02T00:00:00Z"},
            {"event": "closed", "commit_id": None, "created_at": "2026-01-03T00:00:00Z"},
        ]
        old = {"author_association": "OWNER", "created_at": "2026-01-01T00:00:00Z", "body": f"<!-- post-merge-fix sha={self.shas[2]} -->"}
        new = {"author_association": "OWNER", "created_at": "2026-01-03T00:00:00Z", "body": f"<!-- post-merge-fix sha={self.shas[3]} -->"}
        self.assertIsNone(self.read(events, [old]).fix)
        self.assertEqual(self.read(events, [old, new]).fix, self.shas[3])

    def test_two_reopens_use_the_last_one(self) -> None:
        """Guard: red if the earliest reopen is used; a fix comment between two reopens then counts again and `review-clean` passes a Must still present."""
        events = [
            {"event": "closed", "commit_id": None, "created_at": "2026-01-01T00:00:00Z"},
            {"event": "reopened", "created_at": "2026-01-02T00:00:00Z"},
            {"event": "closed", "commit_id": None, "created_at": "2026-01-03T00:00:00Z"},
            {"event": "reopened", "created_at": "2026-01-05T00:00:00Z"},
            {"event": "closed", "commit_id": None, "created_at": "2026-01-06T00:00:00Z"},
        ]
        between = {"author_association": "OWNER", "created_at": "2026-01-03T00:00:00Z", "body": f"<!-- post-merge-fix sha={self.shas[2]} -->"}
        self.assertIsNone(self.read(events, [between]).fix)
        after = {"author_association": "OWNER", "created_at": "2026-01-06T00:00:00Z", "body": f"<!-- post-merge-fix sha={self.shas[3]} -->"}
        self.assertEqual(self.read(events, [between, after]).fix, self.shas[3])

    def test_the_newest_fix_comment_after_the_last_reopen_wins(self) -> None:
        """Guard: red if the first valid comment is kept over a later one."""
        events = [{"event": "closed", "commit_id": None, "created_at": "2026-01-01T00:00:00Z"}]
        first = {"author_association": "OWNER", "created_at": "2026-01-02T00:00:00Z", "body": f"<!-- post-merge-fix sha={self.shas[2]} -->"}
        second = {**first, "created_at": "2026-01-03T00:00:00Z", "body": f"<!-- post-merge-fix sha={self.shas[3]} -->"}
        self.assertEqual(self.read(events, [first, second]).fix, self.shas[3])

    def test_a_reopened_must_closed_by_a_second_fix_commit_takes_that_commit(self) -> None:
        """Behaviour test, not a guard: the old code also took the last commit."""
        events = [{"event": "closed", "commit_id": self.shas[2]}, {"event": "reopened"}, {"event": "closed", "commit_id": self.shas[3]}]
        self.assertEqual(self.read(events, []).fix, self.shas[3])

    def test_a_fix_comment_counts_only_on_a_closed_issue(self) -> None:
        """Guard: red if an open or reopened finding takes a fix from a comment."""
        comments = [{"author_association": "OWNER", "body": f"<!-- post-merge-fix sha={self.shas[2]} -->"}]
        body = self.mark("must", self.shas[1])
        self.assertIsNone(markers.build_finding(self.issue(body), comments, None, self.shas).fix)  # type: ignore[union-attr]
        closed = markers.build_finding(self.issue(body, state="closed"), comments, None, self.shas)
        self.assertEqual(closed.fix, self.shas[2])  # type: ignore[union-attr]


class ClosingCommit(unittest.TestCase):
    def test_only_the_last_closed_event_names_the_fix(self) -> None:
        """Guard: red if an earlier closing commit stands in for the last close (a reopened Must keeps a fix that failed)."""
        events = [
            {"event": "closed", "commit_id": "c2"},
            {"event": "reopened"},
            {"event": "closed", "commit_id": "c4"},
        ]
        self.assertEqual(markers.closing_commit(events), "c4")

    def test_a_manual_last_close_after_a_commit_close_names_no_commit(self) -> None:
        """Guard: red if the commit of the earlier close is kept when the last close has none (the reopen-then-manual-close case)."""
        events = [{"event": "closed", "commit_id": "c2"}, {"event": "reopened"}, {"event": "closed", "commit_id": None}]
        self.assertIsNone(markers.closing_commit(events))
        self.assertIsNone(markers.closing_commit([{"event": "reopened"}]))

    def test_only_a_closed_event_names_the_fix_never_a_referenced_one(self) -> None:
        """Guard: red if any event with a commit counts; a commit that merely mentions the issue would become its fix."""
        self.assertEqual(markers.closing_commit([{"event": "closed", "commit_id": "c2"}, {"event": "referenced", "commit_id": "c9"}]), "c2")
        self.assertIsNone(markers.closing_commit([{"event": "referenced", "commit_id": "c9"}]))

    def test_a_reopened_must_closed_by_hand_with_no_comment_keeps_blocking(self) -> None:
        """Guard: red if the first closing commit survives a manual last close, so the Must is wrongly fixed."""
        events = [{"event": "closed", "commit_id": "c2"}, {"event": "reopened"}, {"event": "closed"}]
        self.assertIsNone(markers.closing_commit(events))

    def test_a_reopened_follow_up_still_open_names_no_commit(self) -> None:
        """Guard: red if a stale close's commit survives a later reopen with no further close, so a still-open
        follow-up (reopened as not enough) reads as fixed."""
        events = [
            {"event": "closed", "commit_id": "c2", "created_at": "2026-01-01T00:00:00Z"},
            {"event": "reopened", "created_at": "2026-01-02T00:00:00Z"},
        ]
        self.assertIsNone(markers.closing_commit(events))

    def test_a_later_non_reopened_event_does_not_stale_the_close(self) -> None:
        """Guard: red if the `event == "reopened"` filter is dropped, so a later event of any other type (here
        `labeled`) is wrongly read as a reopen just because its timestamp is after the last close."""
        events = [
            {"event": "closed", "commit_id": "c2", "created_at": "2026-01-01T00:00:00Z"},
            {"event": "labeled", "created_at": "2026-01-02T00:00:00Z"},
        ]
        self.assertEqual(markers.closing_commit(events), "c2")

    def test_a_reopen_before_the_last_close_does_not_stale_it(self) -> None:
        """Guard: red if the close-versus-reopen comparison is done against the first close instead of the last,
        uses `!=` instead of `>`, or otherwise compares the reopen's timestamp against the wrong close: here the
        reopen (2026-01-02) sits between an earlier close (2026-01-01) and a later one (2026-01-03), so it is stale
        against the real last close and must not block it."""
        events = [
            {"event": "closed", "commit_id": "c2", "created_at": "2026-01-01T00:00:00Z"},
            {"event": "reopened", "created_at": "2026-01-02T00:00:00Z"},
            {"event": "closed", "commit_id": "c4", "created_at": "2026-01-03T00:00:00Z"},
        ]
        self.assertEqual(markers.closing_commit(events), "c4")


class ReadFindings(unittest.TestCase):
    def test_a_pull_request_carrying_the_label_is_not_a_finding(self) -> None:
        """Guard: red if a labelled pull request is read as a finding (the issues API lists both)."""
        asked: list[str] = []

        def gh(path: str, **_kw: object) -> list[dict]:
            asked.append(path)
            return [{"number": 1, "pull_request": {}}, {"number": 2}] if "labels=" in path else []

        stand_in = lambda issue, *a: finding(issue["number"], open=False, fix="deadbeef")  # noqa: E731
        with mock.patch.object(markers, "gh_json", side_effect=gh), mock.patch.object(markers, "build_finding", side_effect=stand_in):
            self.assertEqual([f.number for f in markers.read_findings("o/r", ORDER)], [2])
        self.assertFalse([path for path in asked if "/issues/1/" in path])


class Answers(unittest.TestCase):
    def answer(self, value: str | None) -> str:
        found = {} if value is None else {"post_merge_review_tracker": value}
        with mock.patch.object(markers, "parse_answers", return_value=found), mock.patch.object(Path, "read_text", return_value=""):
            return markers.answer("post_merge_review_tracker")

    def test_a_digits_only_answer_is_returned(self) -> None:
        self.assertEqual(self.answer("42"), "42")

    def test_anything_else_is_refused_because_it_is_pasted_into_an_api_path(self) -> None:
        """Guard: red if the digits-only rule is dropped; the value builds a `gh api` path."""
        for value in ("12x", "", "-3", "4/5", None):
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, "not a number"):
                self.answer(value)


class LegacyWatermark(unittest.TestCase):
    def body(self, text: str) -> str | None:
        with mock.patch.object(markers, "gh_json", return_value={"body": text}), mock.patch.object(markers, "answer", return_value="9"):
            return markers.legacy_watermark("o/r")

    def test_the_watermark_is_read_from_the_trackers_body(self) -> None:
        """Guard: red if the `**Watermark:**` pattern stops matching the tracker's own wording."""
        self.assertEqual(self.body("intro\n**Watermark:** `0123abc`\n"), "0123abc")
        self.assertEqual(self.body("**Watermark:** " + "a" * 40), "a" * 40)
        self.assertIsNone(self.body("Watermark: 0123abc"))
        self.assertIsNone(self.body("**Watermark:** 012345"))
        self.assertIsNone(self.body(""))

    def test_reviewed_wins_and_the_legacy_watermark_is_read_only_without_it(self) -> None:
        """Guard: red if the legacy watermark is read while `reviewed` exists, or not read when it does not."""
        with mock.patch.object(markers, "remote_marker", return_value="tip"), mock.patch.object(markers, "legacy_watermark") as legacy:
            self.assertEqual(markers.reviewed_base("o/r", ORDER), "tip")
            legacy.assert_not_called()
        with mock.patch.object(markers, "remote_marker", return_value=None), mock.patch.object(markers, "legacy_watermark", return_value="0123abc"), \
                mock.patch.object(markers, "must_git", return_value="full") as resolved:
            self.assertEqual(markers.reviewed_base("o/r", ORDER), "full")
            resolved.assert_called_once_with("rev-parse", "--verify", "0123abc^{commit}")
        with mock.patch.object(markers, "remote_marker", return_value=None), mock.patch.object(markers, "legacy_watermark", return_value=None):
            self.assertIsNone(markers.reviewed_base("o/r", ORDER))


class ChangedFiles(unittest.TestCase):
    def test_a_rename_lists_both_paths(self) -> None:
        """Guard: red if rename detection collapses a move into the allowlisted path alone."""
        with tempfile.TemporaryDirectory() as tmp:
            def run(*args: str) -> str:
                done = subprocess.run(["git", "-C", tmp, *args], capture_output=True, text=True, env=clean_git_env(), check=True)
                return done.stdout.strip()

            run("init", "-q")
            run("config", "user.email", "t@example.com")
            run("config", "user.name", "t")
            Path(tmp, "scripts").mkdir()
            Path(tmp, "scripts", "check.py").write_text("print('x')\n" * 20)
            run("add", "-A")
            run("commit", "-q", "-m", "a")
            first = run("rev-parse", "HEAD")
            Path(tmp, "docs").mkdir()
            run("mv", "scripts/check.py", "docs/release-notes.md")
            run("commit", "-q", "-m", "b")
            second = run("rev-parse", "HEAD")
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                self.assertEqual(sorted(markers.changed_files(first, second)), ["docs/release-notes.md", "scripts/check.py"])
            finally:
                os.chdir(cwd)


class PushMarker(unittest.TestCase):
    """A throwaway bare remote and clone; `push_marker` runs with the clone as its cwd."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.remote = root / "remote.git"
        self.remote.mkdir()
        _git(self.remote, "init", "-q", "--bare")
        self.work = root / "work"
        self.work.mkdir()
        _git(self.work, "init", "-q", "-b", "main")
        _git(self.work, "config", "user.email", "t@example.com")
        _git(self.work, "config", "user.name", "T")
        _git(self.work, "remote", "add", "origin", str(self.remote))
        self.shas: list[str] = []
        for i in range(4):
            self.commit(f"c{i}")
        _git(self.work, "push", "-q", "origin", "main")
        self.cwd = os.getcwd()
        os.chdir(self.work)
        self.addCleanup(os.chdir, self.cwd)

    def commit(self, message: str) -> str:
        (self.work / "f").write_text(message)
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-q", "-m", message)
        sha = _git(self.work, "rev-parse", "HEAD")
        self.shas.append(sha)
        return sha

    def remote_ref(self, marker: str) -> str | None:
        out = _git(self.remote, "for-each-ref", "--format=%(objectname)", f"refs/heads/{marker}")
        return out or None

    def set_remote(self, marker: str, sha: str) -> None:
        _git(self.work, "push", "-q", "origin", f"{sha}:refs/heads/{marker}")

    def test_the_first_push_creates_the_marker_and_a_later_one_fast_forwards(self) -> None:
        self.assertEqual(markers.push_marker("green", self.shas[1]), (f"GREEN-PUSH-OK {self.shas[1]}", 0))
        self.assertEqual(self.remote_ref("green"), self.shas[1])
        self.assertEqual(markers.push_marker("green", self.shas[3])[1], 0)
        self.assertEqual(self.remote_ref("green"), self.shas[3])

    def test_a_commit_not_on_main_is_skipped_as_stale(self) -> None:
        """Guard: red if the ancestor-of-main check is dropped, which would publish an unreviewed side branch."""
        _git(self.work, "checkout", "-q", "-b", "side", self.shas[1])
        side = self.commit("side")
        token, code = markers.push_marker("green", side)
        self.assertEqual((token.split()[0], code), ("GREEN-PUSH-SKIPPED-STALE", 0))
        self.assertIsNone(self.remote_ref("green"))

    def test_a_commit_at_or_behind_the_marker_is_skipped_as_stale(self) -> None:
        """Guard: red if a push may move the marker backward or re-push it."""
        self.set_remote("green", self.shas[2])
        for sha in (self.shas[2], self.shas[1]):
            self.assertEqual(markers.push_marker("green", sha)[0].split()[0], "GREEN-PUSH-SKIPPED-STALE")
        self.assertEqual(self.remote_ref("green"), self.shas[2])

    def test_a_diverged_marker_is_refused_and_never_forced(self) -> None:
        """Guard: red if the push is forced, which would discard the commit the marker protects."""
        other = Path(self.tmp.name) / "other"
        subprocess.run(["git", "clone", "-q", str(self.remote), str(other)], check=True, env=clean_git_env())
        _git(other, "config", "user.email", "t@example.com")
        _git(other, "config", "user.name", "T")
        _git(other, "checkout", "-q", "--orphan", "unrelated")
        (other / "u").write_text("u")
        _git(other, "add", "-A")
        _git(other, "commit", "-q", "-m", "unrelated")
        _git(other, "push", "-q", "origin", "unrelated:refs/heads/green")
        orphan = _git(other, "rev-parse", "HEAD")
        token, code = markers.push_marker("green", self.shas[3])
        self.assertEqual((token.split()[0], code), ("GREEN-PUSH-REFUSED", 2))
        self.assertEqual(self.remote_ref("green"), orphan)

    def test_a_marker_that_moved_during_the_push_is_rejected_by_the_remote_not_overwritten(self) -> None:
        """Guard: red if the push is forced, since a race between the check and the push would then overwrite the marker."""
        _git(self.work, "checkout", "-q", "-b", "side", self.shas[0])
        sibling = self.commit("sibling")
        self.set_remote("green", sibling)
        _git(self.work, "checkout", "-q", "main")
        real = markers.remote_marker
        markers.remote_marker = lambda marker: self.shas[1]  # type: ignore[assignment]
        self.addCleanup(setattr, markers, "remote_marker", real)
        token, code = markers.push_marker("green", self.shas[3])
        self.assertEqual((token.split()[0], code), ("GREEN-PUSH-REFUSED", 2))
        self.assertEqual(self.remote_ref("green"), sibling)

    def test_a_marker_may_not_pass_the_one_that_bounds_it(self) -> None:
        """Guard: red if review-clean may pass reviewed, or clean-green pass review-clean (SDLC-121, SDLC-122)."""
        token, code = markers.push_marker("review-clean", self.shas[1])
        self.assertEqual((token.split()[0], code), ("REVIEW-CLEAN-PUSH-REFUSED", 2))
        self.set_remote("reviewed", self.shas[2])
        self.assertEqual(markers.push_marker("review-clean", self.shas[3])[1], 2)
        self.assertEqual(markers.push_marker("review-clean", self.shas[2])[1], 0)
        self.assertEqual(markers.push_marker("clean-green", self.shas[3])[1], 2)
        self.assertEqual(markers.push_marker("clean-green", self.shas[1])[1], 0)
        self.assertEqual(self.remote_ref("review-clean"), self.shas[2])
        self.assertEqual(self.remote_ref("clean-green"), self.shas[1])

    def test_reviewed_and_green_have_no_bounding_marker(self) -> None:
        self.assertEqual(markers.push_marker("reviewed", self.shas[3])[1], 0)
        self.assertEqual(markers.push_marker("green", self.shas[3])[1], 0)

    def test_an_unknown_marker_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            markers.push_marker("main", self.shas[1])

    def test_a_remote_declining_the_update_is_refused_not_failed(self) -> None:
        """Guard: red if a policy block or non-fast-forward text reads as a script failure."""
        for text in ("GH007: Your push would publish a private email address", "! [rejected] (non-fast-forward)", "(fetch first)"):
            self.assertTrue(markers.refused(text), text)
        self.assertFalse(markers.refused("fatal: unable to access"))

    def test_each_refusal_text_counts_on_its_own(self) -> None:
        """Guard: red if any one of the four policy or race texts stops reading as a refusal (a real remote words each differently)."""
        for text in ("GH007", "private email address", "non-fast-forward", "fetch first"):
            with self.subTest(text=text):
                self.assertTrue(markers.refused(f"remote: {text}"))

    def test_a_failed_fetch_of_main_exits_2_and_pushes_nothing(self) -> None:
        """Guard: red if the push carries on after `git fetch origin main` failed, on a stale view of main."""
        _git(self.work, "remote", "set-url", "origin", str(Path(self.tmp.name) / "no-such-remote.git"))
        token, code = markers.push_marker("green", self.shas[1])
        self.assertEqual((token.split()[0], code), ("GREEN-PUSH-FETCH-FAILED", 2))
        self.assertIsNone(self.remote_ref("green"))

    def side_commit_on_remote(self, marker: str, base: str) -> str:
        """A commit on top of `base`, never on main, pushed as `marker` from a second clone."""
        other = Path(self.tmp.name) / f"other-{marker}"
        subprocess.run(["git", "clone", "-q", str(self.remote), str(other)], check=True, env=clean_git_env())
        _git(other, "config", "user.email", "t@example.com")
        _git(other, "config", "user.name", "T")
        _git(other, "checkout", "-q", "-b", "side", base)
        (other / "side").write_text(marker)
        _git(other, "add", "-A")
        _git(other, "commit", "-q", "-m", f"side {marker}")
        _git(other, "push", "-q", "origin", f"HEAD:refs/heads/{marker}")
        return _git(other, "rev-parse", "HEAD")

    def test_a_current_marker_missing_locally_is_fetched_before_it_is_judged(self) -> None:
        """Guard: red if the marker is not fetched when this clone lacks its commit; it would read as diverged and be refused, not skipped as ahead."""
        ahead = self.side_commit_on_remote("green", self.shas[1])
        self.assertFalse(markers.have(ahead))
        token, code = markers.push_marker("green", self.shas[1])
        self.assertEqual((token.split()[0], code), ("GREEN-PUSH-SKIPPED-STALE", 0))
        self.assertEqual(self.remote_ref("green"), ahead)

    def test_a_bounding_marker_missing_locally_is_fetched_before_it_is_judged(self) -> None:
        """Guard: red if the bounding marker is not fetched when this clone lacks its commit; the push would be refused as past the bound."""
        bound = self.side_commit_on_remote("reviewed", self.shas[1])
        self.assertFalse(markers.have(bound))
        token, code = markers.push_marker("review-clean", self.shas[1])
        self.assertEqual((token.split()[0], code), ("REVIEW-CLEAN-PUSH-OK", 0))
        self.assertEqual(self.remote_ref("review-clean"), self.shas[1])

    def test_a_shallow_clone_is_refused(self) -> None:
        """Guard: red if a shallow clone is read as full history; the ancestry argument needs every first-parent commit."""
        shallow = Path(self.tmp.name) / "shallow"
        subprocess.run(["git", "clone", "-q", "--branch", "main", "--depth", "1", f"file://{self.remote}", str(shallow)], check=True, env=clean_git_env())
        os.chdir(shallow)
        self.addCleanup(os.chdir, self.work)
        with self.assertRaisesRegex(RuntimeError, "shallow clone"):
            markers.order_of_main()

    def test_the_order_of_main_follows_first_parents_through_a_merge(self) -> None:
        """Guard: red if `--first-parent` is dropped; a merged side commit would then take a place in the order."""
        _git(self.work, "checkout", "-q", "-b", "side")
        (self.work / "side-file").write_text("s")
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-q", "-m", "side")
        side = _git(self.work, "rev-parse", "HEAD")
        _git(self.work, "checkout", "-q", "main")
        fourth = self.commit("c4")
        _git(self.work, "merge", "-q", "--no-ff", "side", "-m", "merge")
        merge = _git(self.work, "rev-parse", "HEAD")
        _git(self.work, "push", "-q", "origin", "main")
        order = markers.order_of_main()
        self.assertNotIn(side, order)
        self.assertEqual(order, [*self.shas[:4], fourth, merge])

    def test_the_order_of_main_is_the_first_parent_list_oldest_first(self) -> None:
        self.assertEqual(markers.order_of_main(), self.shas[:4])


SHAS = [f"{i:040x}" for i in range(7)]


def evidence(sha: str, aggregate: str = "pass") -> dict:
    body = f"<!-- local-full-suite-evidence sha={sha} finished=2026-01-01T00:00:00Z aggregate={aggregate} -->"
    return {"author_association": "OWNER", "body": body}


class AdvanceCommands(unittest.TestCase):
    """The two `advance-*` commands with git, `gh` and the push stubbed out, one test per check."""

    def setUp(self) -> None:
        self.markers = {"reviewed": SHAS[5], "review-clean": SHAS[4], "clean-green": None}
        self.comments = [evidence(SHAS[2])]
        self.diff = ["docs/n.md"]
        self.changed_calls: list[tuple[str, str]] = []
        self.push = mock.Mock(side_effect=lambda marker, sha: (f"{marker.upper()}-PUSH-OK {sha}", 0))
        self.post_code = 0
        self.posted: list[list[str]] = []
        self.findings: list[Finding] = []

    def run_cmd(self, fn, *args):
        def post(cmd, **_kw):
            self.posted.append(cmd)
            return subprocess.CompletedProcess(cmd, self.post_code, "", "boom")

        patches = [
            mock.patch.object(markers, "repo_slug", return_value="o/r"),
            mock.patch.object(markers, "order_of_main", return_value=SHAS),
            mock.patch.object(markers, "remote_marker", side_effect=lambda m: self.markers.get(m)),
            mock.patch.object(markers, "answer", return_value="9"),
            mock.patch.object(markers, "gh_json", side_effect=lambda *a, **k: self.comments),
            mock.patch.object(markers, "read_allowlist", return_value=["docs/n.md", "docs/other.md"]),
            mock.patch.object(markers, "changed_files", side_effect=lambda base, tip: (self.changed_calls.append((base, tip)), list(self.diff))[1]),
            mock.patch.object(markers, "push_marker", self.push),
            mock.patch.object(markers, "read_findings", side_effect=lambda repo, order: self.findings),
            mock.patch.object(markers.subprocess, "run", side_effect=post),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            result = fn(*args)
        self.stderr = err.getvalue()
        return result

    def test_a_plain_run_never_carries_over_an_untested_diff(self) -> None:
        """Guard: red if the carry diff is built without `--release-prep` (SDLC-123)."""
        self.assertEqual(self.run_cmd(markers.cmd_advance_clean_green, False), 0)
        self.push.assert_called_once_with("clean-green", SHAS[2])
        self.assertEqual(self.posted, [])

    def test_release_prep_carries_over_an_allowlisted_diff_and_records_it(self) -> None:
        """Guard: red if release prep stops carrying, or the carry is pushed unrecorded."""
        self.assertEqual(self.run_cmd(markers.cmd_advance_clean_green, True), 0)
        self.push.assert_called_once_with("clean-green", SHAS[4])
        self.assertEqual(len(self.posted), 1)
        self.assertIn(f"from={SHAS[2]}", " ".join(self.posted[0]))

    def test_the_carry_diff_is_taken_from_the_newest_passed_commit_before_review_clean(self) -> None:
        """Guard: red if the base is the oldest passed commit; the carry would then allow files an already-tested later commit changed."""
        self.comments = [evidence(SHAS[1]), evidence(SHAS[2])]
        self.assertEqual(self.run_cmd(markers.cmd_advance_clean_green, True), 0)
        self.assertEqual(self.changed_calls[0], (SHAS[2], SHAS[4]))
        self.assertIn(f"from={SHAS[2]}", " ".join(self.posted[0]))

    def carry_with_push(self, outcome: tuple[str, int]) -> int:
        self.push.side_effect = None
        self.push.return_value = outcome
        return self.run_cmd(markers.cmd_advance_clean_green, True)

    def test_a_skipped_stale_push_with_exit_0_posts_no_carry_record(self) -> None:
        """Guard: red if the PUSH-OK condition is dropped; a push that never happened would be recorded as a carry."""
        self.assertEqual(self.carry_with_push((f"CLEAN-GREEN-PUSH-SKIPPED-STALE {SHAS[4]}", 0)), 0)
        self.assertEqual(self.posted, [])

    def test_a_push_ok_text_after_the_first_word_is_not_a_pushed_marker(self) -> None:
        """Guard: red if PUSH-OK is searched anywhere in the output, not only as its first word."""
        self.assertEqual(self.carry_with_push(("CLEAN-GREEN-PUSH-SKIPPED-STALE PUSH-OK", 0)), 0)
        self.assertEqual(self.posted, [])

    def test_a_token_that_only_starts_with_push_ok_is_not_a_pushed_marker(self) -> None:
        """Guard: red if the first word need only contain PUSH-OK rather than end with it."""
        self.assertEqual(self.carry_with_push(("CLEAN-GREEN-PUSH-OKAY x", 0)), 0)
        self.assertEqual(self.posted, [])

    def test_a_push_ok_token_with_a_nonzero_exit_posts_no_carry_record(self) -> None:
        """Guard: red if the exit code is dropped from the condition and only the token is read."""
        self.assertEqual(self.carry_with_push((f"CLEAN-GREEN-PUSH-OK {SHAS[4]}", 2)), 2)
        self.assertEqual(self.posted, [])

    def test_a_refused_push_posts_no_carry_record(self) -> None:
        """Behaviour: a refused carry push is not recorded as carried (no single clause removal turns it red)."""
        self.assertEqual(self.carry_with_push((f"CLEAN-GREEN-PUSH-REFUSED {SHAS[4]}", 2)), 2)
        self.assertEqual(self.posted, [])

    def test_the_carry_diff_and_the_record_both_span_the_passed_commit_to_the_carried_commit(self) -> None:
        """Guard: red if either `changed_files` call gets swapped, wrong-based or wrong-tipped arguments; the allowlist and the record would describe different files."""
        self.assertEqual(self.run_cmd(markers.cmd_advance_clean_green, True), 0)
        self.assertEqual(self.changed_calls, [(SHAS[2], SHAS[4]), (SHAS[2], SHAS[4])])

    def test_no_carry_diff_is_taken_when_not_carrying(self) -> None:
        """Guard: red if the diff is computed on a plain run, with no earlier passed base, or over a review-clean commit that has its own result."""
        self.run_cmd(markers.cmd_advance_clean_green, False)
        self.assertEqual(self.changed_calls, [])
        self.comments = [evidence(SHAS[2]), evidence(SHAS[4], "fail")]
        self.run_cmd(markers.cmd_advance_clean_green, True)
        self.assertEqual(self.changed_calls, [])
        self.comments = [evidence(SHAS[5])]
        self.run_cmd(markers.cmd_advance_clean_green, True)
        self.assertEqual(self.changed_calls, [])

    def test_a_disallowed_diff_is_not_carried(self) -> None:
        """Guard: red if the allowlist no longer gates the carry."""
        self.diff = ["scripts/x.py"]
        self.run_cmd(markers.cmd_advance_clean_green, True)
        self.push.assert_called_once_with("clean-green", SHAS[2])
        self.assertEqual(self.posted, [])

    def test_no_carry_over_a_review_clean_whose_own_suite_failed(self) -> None:
        """Guard: red if the `review_clean not in results` check is dropped."""
        self.comments = [evidence(SHAS[2]), evidence(SHAS[4], "fail")]
        self.assertEqual(self.run_cmd(markers.cmd_advance_clean_green, True), 0)
        self.push.assert_called_once_with("clean-green", SHAS[2])
        self.assertEqual(self.posted, [])

    def test_a_failed_result_is_not_a_pass(self) -> None:
        """Guard: red if every result, failed ones included, counts as passed."""
        self.comments = [evidence(SHAS[2], "fail")]
        self.assertEqual(self.run_cmd(markers.cmd_advance_clean_green, True), 0)
        self.push.assert_not_called()

    def test_the_dispatch_passes_release_prep_only_when_asked(self) -> None:
        """Guard: red if the flag is always or never forwarded to the command."""
        with mock.patch.object(markers, "cmd_advance_clean_green", return_value=0) as cmd:
            markers.main(["advance-clean-green"])
            cmd.assert_called_with(False)
            markers.main(["advance-clean-green", "--release-prep"])
            cmd.assert_called_with(True)

    def test_the_carry_record_lists_the_changed_files_on_the_evidence_tracker(self) -> None:
        """Guard: red if the record omits the carried files, or goes to another issue than the evidence tracker."""
        self.diff = ["docs/n.md", "docs/other.md"]
        self.run_cmd(markers.cmd_advance_clean_green, True)
        command = self.posted[0]
        self.assertIn("repos/o/r/issues/9/comments", command)
        body = next(arg for arg in command if arg.startswith("body="))
        self.assertIn("\n- docs/n.md\n- docs/other.md", body)

    def test_a_failed_carry_record_post_exits_2(self) -> None:
        """Guard: red if a carry whose record could not be posted still exits 0."""
        self.post_code = 1
        self.assertEqual(self.run_cmd(markers.cmd_advance_clean_green, True), 2)

    def test_a_missing_review_clean_skips_clean_green(self) -> None:
        """Guard: red if clean-green is attempted with no `review-clean` marker."""
        self.markers["review-clean"] = None
        self.assertEqual(self.run_cmd(markers.cmd_advance_clean_green, True), 0)
        self.push.assert_not_called()

    def test_a_missing_reviewed_skips_review_clean(self) -> None:
        """Guard: red if review-clean is attempted with no `reviewed` marker."""
        self.markers["reviewed"] = None
        self.assertEqual(self.run_cmd(markers.cmd_advance_review_clean), 0)
        self.push.assert_not_called()

    def test_review_clean_pushes_the_target_and_returns_the_push_code(self) -> None:
        """Guard: red if the command pushes nowhere or swallows a refused push."""
        self.push.side_effect = None
        self.push.return_value = ("REVIEW-CLEAN-PUSH-REFUSED x", 2)
        self.assertEqual(self.run_cmd(markers.cmd_advance_review_clean), 2)
        self.push.assert_called_once_with("review-clean", SHAS[5])

    def test_review_clean_logs_each_closed_blocking_finding_that_names_no_fix_on_main(self) -> None:
        """Guard: red if the command stops printing `blocked_unfixed`'s lines, or prints them for any other finding."""
        shas = SHAS
        self.findings = [
            finding(1, against=shas[1], open=False, fix=None),
            finding(2, against=shas[1], open=False, fix="f" * 40),  # fix not on main
            finding(3, against=shas[1], open=False, fix=shas[2]),  # fixed
            finding(4, against=shas[1], open=True, fix=None),  # still open
            finding(5, severity="should", against=shas[1], open=False, labels=frozenset({"hanging"})),  # parked
            finding(6, against=shas[1], open=False, not_planned=True),  # closed as not planned
        ]
        self.run_cmd(markers.cmd_advance_review_clean)
        self.assertEqual(
            [line for line in self.stderr.splitlines() if line.startswith("REVIEW-CLEAN-BLOCKED")],
            [f"REVIEW-CLEAN-BLOCKED #{n} closed, no fix on main" for n in (1, 2)],
        )

    def test_review_clean_with_nothing_ahead_does_not_push(self) -> None:
        """Guard: red if a None target is pushed anyway."""
        self.markers["review-clean"] = SHAS[5]
        self.assertEqual(self.run_cmd(markers.cmd_advance_review_clean), 0)
        self.push.assert_not_called()

    def test_main_exits_2_on_a_runtime_or_value_error(self) -> None:
        """Guard: red if either error escapes `main` or reads as success."""
        for exc in (RuntimeError("x"), ValueError("y"), KeyError("z"), OSError("w"), subprocess.TimeoutExpired("git", 1)):
            with self.subTest(error=type(exc).__name__), mock.patch.object(markers, "cmd_window", side_effect=exc), mock.patch("sys.stderr"):
                self.assertEqual(markers.main(["window"]), 2)


class ClosingRefs(unittest.TestCase):
    """`closing_refs` reads the issues a merged PR's text closes, as GitHub does."""

    REPO = "acme/widgets"

    def test_every_closing_keyword_in_any_case_with_an_optional_colon_matches(self) -> None:
        """Guard: red if a keyword is dropped or the match is case-sensitive; the ticket then gets no fix record."""
        for word in ("close", "closes", "closed", "fix", "fixes", "fixed", "resolve", "resolves", "resolved", "CLOSES", "Fixes:"):
            with self.subTest(word=word):
                self.assertEqual(markers.closing_refs(f"{word} #5", self.REPO), {5})

    def test_this_repository_in_either_form_matches(self) -> None:
        """Guard: red if the qualified or URL form is not read."""
        self.assertEqual(markers.closing_refs("Closes acme/widgets#6", self.REPO), {6})
        self.assertEqual(markers.closing_refs("Closes https://github.com/acme/widgets/issues/7", self.REPO), {7})

    def test_another_repository_a_bare_number_and_a_glued_word_do_not_match(self) -> None:
        """Guard: red if a foreign issue, a keyword-less number or `prefix#N` is taken as closed by this PR."""
        text = "Closes other/repo@8, see @9, prefix@10, Closes https://github.com/other/repo/issues/11, xfixes @12".replace("@", "#")
        self.assertEqual(markers.closing_refs(text, self.REPO), set())


class TicketLineRefs(unittest.TestCase):
    """`ticket_line_refs` reads only what the PR body's first `Ticket:` line closes."""

    REPO = "acme/widgets"

    def test_a_closing_keyword_on_the_ticket_line_is_read(self) -> None:
        """Guard: red if the line is not read or its keyword is not required."""
        self.assertEqual(markers.ticket_line_refs("Intro\nTicket: Closes #7\n", self.REPO), {7})

    def test_a_refs_line_closes_nothing(self) -> None:
        """Guard: red if a bare reference on the line counts as closed."""
        self.assertEqual(markers.ticket_line_refs("Ticket: Refs #7", self.REPO), set())

    def test_only_the_closed_number_on_a_mixed_line_is_read(self) -> None:
        """Guard: red if every number on the line is taken."""
        self.assertEqual(markers.ticket_line_refs("Ticket: Closes #7. Refs #9 (not closed by this PR)", self.REPO), {7})

    def test_no_ticket_line_closes_nothing(self) -> None:
        """Guard: red if a keyword in the rest of the body is read."""
        self.assertEqual(markers.ticket_line_refs("Closes #8\nOther: text", self.REPO), set())
        self.assertEqual(markers.ticket_line_refs("", self.REPO), set())

    def test_a_closing_keyword_on_another_line_is_not_read(self) -> None:
        """Guard: red if the whole body is scanned beside the line."""
        self.assertEqual(markers.ticket_line_refs("Ticket: Closes #7\nCloses #8", self.REPO), {7})

    def test_only_the_first_ticket_line_is_read(self) -> None:
        """Guard: red if a later `Ticket:` line adds numbers."""
        self.assertEqual(markers.ticket_line_refs("Ticket: Closes #7\nTicket: Closes #8", self.REPO), {7})

    def test_another_repository_on_the_line_is_not_read(self) -> None:
        """Guard: red if a foreign reference counts."""
        self.assertEqual(markers.ticket_line_refs("Ticket: Closes other/repo#7", self.REPO), set())

    def test_a_ticket_label_inside_a_line_is_not_a_ticket_line(self) -> None:
        """Guard: red if the line anchor is dropped, so prose mentioning `Ticket:` mid-sentence counts."""
        self.assertEqual(markers.ticket_line_refs("See the Ticket: Closes #7 line", self.REPO), set())

    def test_a_tab_indented_ticket_line_is_read(self) -> None:
        """Guard: red if only spaces may precede the label."""
        self.assertEqual(markers.ticket_line_refs("\tTicket: Closes #7", self.REPO), {7})

    def test_a_missing_body_closes_nothing(self) -> None:
        """Guard: red if a PR with a null body crashes the keyword path."""
        self.assertEqual(markers.ticket_line_refs(None, self.REPO), set())  # type: ignore[arg-type]

    def test_an_indented_ticket_line_is_read(self) -> None:
        """Guard: red if leading whitespace hides the line."""
        self.assertEqual(markers.ticket_line_refs("  Ticket: Closes #7", self.REPO), {7})


def _pr(**over: object) -> dict:
    return {"merged": True, "merged_at": "2026-03-10T10:00:00Z", "merge_commit_sha": FIX_SHA, "base": {"ref": "main"}, "author_association": "OWNER", **over}


def _closed_issue(**over: object) -> dict:
    return {"number": 7, "state": "closed", "state_reason": None, "created_at": "2026-03-05T00:00:00Z", "labels": [{"name": markers.FINDING_LABEL}], **over}


def _cross_ref(number: int, *, repo: str = "o/r") -> dict:
    return {"event": "cross-referenced", "source": {"issue": {"number": number, "pull_request": {}, "repository_url": f"https://api.github.com/repos/{repo}"}}}


FIX_SHA = "e" * 40
CLOSED_AFTER_MERGE = [{"event": "closed", "commit_id": None, "created_at": "2026-03-10T10:04:17Z"}]


class FixRecordDecision(unittest.TestCase):
    """`fix_record_decision`: one test per refusal, each red with its rule removed."""

    ORDER = ["a" * 40, FIX_SHA]

    def decide(self, pr: dict | None = None, issue: dict | None = None, events: list[dict] | None = None, comments: list[dict] | None = None, ticket_refs: set[int] | None = None):
        return markers.fix_record_decision(
            pr if pr is not None else _pr(), "main", self.ORDER,
            issue if issue is not None else _closed_issue(),
            CLOSED_AFTER_MERGE if events is None else events, comments or [],
            ticket_refs={7} if ticket_refs is None else ticket_refs,
        )

    def test_a_number_missing_from_the_ticket_line_is_refused(self) -> None:
        """Guard: red with the Ticket: line check removed; a keyword the PR did not mean would record a fix."""
        token, fix = self.decide(ticket_refs={9})
        self.assertEqual(token, "FIX-REFUSED #7: closing keyword is not on the PR's Ticket: line")
        self.assertIsNone(fix)

    def test_a_number_on_the_ticket_line_records(self) -> None:
        self.assertEqual(self.decide(ticket_refs={7}), (f"FIX-RECORDED #7 {FIX_SHA}", FIX_SHA))

    def test_the_ticket_line_check_comes_after_the_quiet_skips_and_before_not_closed(self) -> None:
        """Guard: red if the check moves before the skips or after the open check (the order is the contract)."""
        unlabelled = _closed_issue(labels=[])
        self.assertEqual(self.decide(issue=unlabelled, ticket_refs=set())[0], "FIX-SKIPPED-NOT-FINDING #7")
        not_planned = _closed_issue(state_reason="not_planned")
        self.assertEqual(self.decide(issue=not_planned, ticket_refs=set())[0], "FIX-SKIPPED-NOT-PLANNED #7")
        still_open = _closed_issue(state="open")
        self.assertIn("Ticket: line", self.decide(issue=still_open, ticket_refs=set())[0])

    def test_a_merged_pr_closing_a_finding_records_its_merge_commit(self) -> None:
        self.assertEqual(self.decide(), (f"FIX-RECORDED #7 {FIX_SHA}", FIX_SHA))

    def test_a_pr_not_merged_records_nothing(self) -> None:
        """Guard: red if `merged` is not checked."""
        token, fix = self.decide(pr=_pr(merged=False))
        self.assertTrue(token.startswith("FIX-REFUSED"))
        self.assertIsNone(fix)

    def test_a_pr_merged_to_another_branch_records_nothing(self) -> None:
        """Guard: red if the base branch is not checked."""
        self.assertIsNone(self.decide(pr=_pr(base={"ref": "other"}))[1])

    def test_a_merge_commit_not_on_main_records_nothing(self) -> None:
        """Guard: red if the sha is not required on first-parent main."""
        token, fix = self.decide(pr=_pr(merge_commit_sha="f" * 40))
        self.assertIn("not on main", token)
        self.assertIsNone(fix)

    def test_an_untrusted_pr_author_records_nothing(self) -> None:
        """Guard: red if the PR author's association is not checked."""
        for association in ("NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", None):
            with self.subTest(association=association):
                self.assertIsNone(self.decide(pr=_pr(author_association=association))[1])

    def test_an_unlabelled_ticket_is_skipped(self) -> None:
        """Guard: red if the label is not required."""
        self.assertEqual(self.decide(issue=_closed_issue(labels=[])), ("FIX-SKIPPED-NOT-FINDING #7", None))

    def test_a_ticket_closed_as_not_planned_is_skipped(self) -> None:
        """Guard: red if a not-planned close is recorded as a fix."""
        self.assertEqual(self.decide(issue=_closed_issue(state_reason="not_planned")), ("FIX-SKIPPED-NOT-PLANNED #7", None))

    def test_a_ticket_closed_as_duplicate_is_skipped(self) -> None:
        """Guard: red if a duplicate close is recorded as a fix."""
        self.assertEqual(self.decide(issue=_closed_issue(state_reason="duplicate")), ("FIX-SKIPPED-NOT-PLANNED #7", None))

    def test_an_open_ticket_with_a_never_blocking_reason_records_nothing(self) -> None:
        """Guard: red if the `state == closed` operand is dropped; the skip token would hide a reopened ticket."""
        for reason in ("not_planned", "duplicate"):
            token, fix = self.decide(issue=_closed_issue(state="open", state_reason=reason))
            self.assertIn("not closed", token)
            self.assertIsNone(fix)

    def test_an_open_ticket_records_nothing(self) -> None:
        """Guard: red if an open ticket takes a fix; a later hand close with no fix would then count."""
        token, fix = self.decide(issue=_closed_issue(state="open"))
        self.assertIn("not closed", token)
        self.assertIsNone(fix)

    def test_a_ticket_filed_after_the_merge_records_nothing(self) -> None:
        """Guard: red if `created_at` is not compared with `merged_at`; an older PR would otherwise "fix" a finding filed later."""
        for created in ("2026-03-10T10:00:00Z", "2026-03-11T00:00:00Z", None):
            with self.subTest(created=created):
                token, fix = self.decide(issue=_closed_issue(created_at=created))
                self.assertIn("filed after", token)
                self.assertIsNone(fix)

    def test_a_ticket_reopened_in_the_same_second_as_the_merge_records_nothing(self) -> None:
        """Guard: red if the reopen comparison excludes equal timestamps."""
        events = [{"event": "reopened", "created_at": "2026-03-10T10:00:00Z"}, *CLOSED_AFTER_MERGE]
        self.assertIsNone(self.decide(events=events)[1])

    def test_a_ticket_last_closed_before_the_merge_records_nothing(self) -> None:
        """Guard: red if the last close time is not compared with `merged_at`."""
        early = [{"event": "closed", "created_at": "2026-03-10T09:40:00Z"}]
        self.assertIsNone(self.decide(events=early)[1])
        self.assertIsNone(self.decide(events=[])[1])

    def test_a_ticket_reopened_after_the_merge_records_nothing(self) -> None:
        """Guard: red if a reopen after the merge is ignored; that fix was not enough."""
        events = [
            {"event": "closed", "created_at": "2026-03-10T10:04:17Z"},
            {"event": "reopened", "created_at": "2026-03-10T11:00:00Z"},
            {"event": "closed", "created_at": "2026-03-10T11:05:00Z"},
        ]
        self.assertIsNone(self.decide(events=events)[1])

    def test_a_late_reopen_blocks_even_when_an_earlier_one_predates_the_merge(self) -> None:
        """Guard: red if the earliest reopen is the one compared with the merge time."""
        events = [
            {"event": "reopened", "created_at": "2026-03-09T10:00:00Z"},
            {"event": "closed", "created_at": "2026-03-10T10:04:17Z"},
            {"event": "reopened", "created_at": "2026-03-10T11:00:00Z"},
            {"event": "closed", "created_at": "2026-03-10T11:05:00Z"},
        ]
        self.assertIsNone(self.decide(events=events)[1])

    def test_a_same_sha_comment_between_two_reopens_does_not_count_as_present(self) -> None:
        """Guard: red if the earliest reopen bounds which comments count as present."""
        events = [
            {"event": "reopened", "created_at": "2026-03-09T10:00:00Z"},
            {"event": "reopened", "created_at": "2026-03-10T09:50:00Z"},
            {"event": "closed", "created_at": "2026-03-10T10:04:17Z"},
        ]
        between = {"author_association": "OWNER", "created_at": "2026-03-09T11:00:00Z", "body": f"<!-- post-merge-fix sha={FIX_SHA} -->"}
        self.assertEqual(self.decide(events=events, comments=[between])[1], FIX_SHA)

    def test_a_reopen_before_the_merge_does_not_block_the_fix(self) -> None:
        """Guard: red if any reopen blocks; a second fix PR after a reopen must record."""
        events = [
            {"event": "closed", "created_at": "2026-03-09T09:00:00Z"},
            {"event": "reopened", "created_at": "2026-03-09T10:00:00Z"},
            {"event": "closed", "created_at": "2026-03-10T10:04:17Z"},
        ]
        self.assertEqual(self.decide(events=events)[1], FIX_SHA)

    def test_a_trusted_comment_with_the_same_sha_is_not_posted_twice(self) -> None:
        """Guard: red if a rerun posts a second comment."""
        comment = {"author_association": "OWNER", "created_at": "2026-03-10T10:05:00Z", "body": f"<!-- post-merge-fix sha={FIX_SHA} -->"}
        self.assertEqual(self.decide(comments=[comment]), ("FIX-SKIPPED-PRESENT #7", None))
        self.assertEqual(self.decide(comments=[{**comment, "author_association": "NONE"}])[1], FIX_SHA)

    def test_a_trusted_comment_naming_a_different_sha_does_not_count_as_present(self) -> None:
        """Guard: red if any trusted fix comment suppresses the record; a stale fix must not hide the new one."""
        other = {"author_association": "OWNER", "created_at": "2026-03-10T10:05:00Z", "body": f"<!-- post-merge-fix sha={'d' * 40} -->"}
        self.assertEqual(self.decide(comments=[other])[1], FIX_SHA)

    def test_a_same_sha_comment_from_before_the_last_reopen_does_not_count_as_present(self) -> None:
        """Guard: red if a comment from before the last reopen suppresses the new record."""
        events = [
            {"event": "reopened", "created_at": "2026-03-10T09:50:00Z"},
            {"event": "closed", "created_at": "2026-03-10T10:04:17Z"},
        ]
        old = {"author_association": "OWNER", "created_at": "2026-03-10T09:40:00Z", "body": f"<!-- post-merge-fix sha={FIX_SHA} -->"}
        self.assertEqual(self.decide(events=events, comments=[old])[1], FIX_SHA)

    def test_the_recorded_sha_round_trips_through_the_reader(self) -> None:
        """Guard: red if the comment writer and `FIX_RE` disagree; the posted body must name the full sha."""
        self.assertEqual(markers.FIX_RE.search(f"<!-- post-merge-fix sha={FIX_SHA} -->").group(1), FIX_SHA)


class DeriveFix(unittest.TestCase):
    """`derive_fix` walks an issue's merged-PR Timeline, reusing `fix_record_decision`'s own checks.

    `cross-referenced` is Timeline-API-only (the Events API `fix_record_decision` itself reads never emits it),
    so each test asserts the exact queried path to guard against silently reverting to the Events API.
    """

    ORDER = ["a" * 40, FIX_SHA]
    TIMELINE = [_cross_ref(99)]

    def derive(self, pr: dict, message: str, timeline: list[dict] | None = None, events: list[dict] | None = None, issue: dict | None = None) -> str | None:
        issue = issue if issue is not None else _closed_issue()
        timeline_path = f"repos/o/r/issues/{issue['number']}/timeline?per_page=100"

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            if path == timeline_path:
                return timeline if timeline is not None else self.TIMELINE
            self.assertEqual(path, "repos/o/r/pulls/99")
            return pr

        with mock.patch.object(markers, "gh_json", side_effect=gh), mock.patch.object(markers, "must_git", return_value=message):
            return markers.derive_fix(
                "o/r", self.ORDER, "main", issue, events if events is not None else CLOSED_AFTER_MERGE, [],
            )

    def test_a_cross_referenced_entry_in_events_alone_is_never_derived(self) -> None:
        """Guard: red if this reverts to filtering the `events` parameter for `cross-referenced`; the Events API never actually carries one, only the Timeline API does."""
        pr = _pr(body="Ticket: Closes #7")
        planted_in_events = [*CLOSED_AFTER_MERGE, _cross_ref(99)]
        self.assertIsNone(self.derive(pr, message="Closes #7", timeline=[], events=planted_in_events))

    def test_a_ticket_line_claim_that_does_not_survive_in_the_squash_message_is_never_derived(self) -> None:
        """Guard: red if the squash-message cross-check is removed; an edited PR body could otherwise claim a fix it never actually closed."""
        pr = _pr(body="Ticket: Closes #7")
        self.assertIsNone(self.derive(pr, message="a commit message naming no ticket"))

    def test_a_pr_with_no_ticket_line_is_never_derived(self) -> None:
        """Guard: red if a PR is derived without its own Ticket: line claiming the finding; a person must still name it."""
        pr = _pr(body="no ticket line here")
        self.assertIsNone(self.derive(pr, message="Closes #7"))

    def test_a_claim_surviving_in_both_the_ticket_line_and_the_squash_message_is_derived(self) -> None:
        pr = _pr(body="Ticket: Closes #7")
        self.assertEqual(self.derive(pr, message="Closes #7"), FIX_SHA)

    def test_an_untrusted_pr_author_is_never_derived(self) -> None:
        """Guard: red if derivation bypasses `fix_record_decision`'s own trust check."""
        pr = _pr(body="Ticket: Closes #7", author_association="NONE")
        self.assertIsNone(self.derive(pr, message="Closes #7"))

    def test_a_cross_referenced_source_in_a_different_repo_is_never_derived(self) -> None:
        """Guard: red if a same-numbered PR in this repo is fetched instead of skipping a cross-repo source."""
        pr = _pr(body="Ticket: Closes #7")
        self.assertIsNone(self.derive(pr, message="Closes #7", timeline=[_cross_ref(99, repo="other/repo")]))

    def test_a_non_cross_referenced_event_is_never_derived(self) -> None:
        """Guard: red if the event-type filter is bypassed; a `referenced` event, even PR-shaped, must not become a candidate."""
        referenced = {"event": "referenced", "source": {"issue": {"number": 99, "pull_request": {}, "repository_url": "https://api.github.com/repos/o/r"}}}
        self.assertIsNone(self.derive(_pr(body="Ticket: Closes #7"), message="Closes #7", timeline=[referenced]))

    def test_a_cross_referenced_event_with_no_source_key_is_skipped_not_crashed(self) -> None:
        """Guard: red if the `source` fallback is removed; a malformed event must not crash the walk."""
        malformed = {"event": "cross-referenced"}
        self.assertIsNone(self.derive(_pr(body="Ticket: Closes #7"), message="Closes #7", timeline=[malformed]))

    def test_a_cross_referenced_event_with_no_issue_key_is_skipped_not_crashed(self) -> None:
        """Guard: red if the `issue` fallback is removed; a source with no `issue` key must not crash the walk."""
        malformed = {"event": "cross-referenced", "source": {}}
        self.assertIsNone(self.derive(_pr(body="Ticket: Closes #7"), message="Closes #7", timeline=[malformed]))

    def test_a_cross_referenced_source_with_no_number_is_never_derived(self) -> None:
        """Guard: red if a source with no `number` is still fetched (as `pulls/None`) instead of skipped."""
        no_number = {"event": "cross-referenced", "source": {"issue": {"pull_request": {}, "repository_url": "https://api.github.com/repos/o/r"}}}
        self.assertIsNone(self.derive(_pr(body="Ticket: Closes #7"), message="Closes #7", timeline=[no_number]))

    def test_a_cross_referenced_plain_issue_is_never_derived(self) -> None:
        """Guard: red if a source naming a real merged PR's own number, but with no `pull_request` key (a plain issue mention), is still fetched as if it were that PR."""
        plain_issue = {"event": "cross-referenced", "source": {"issue": {"number": 99, "repository_url": "https://api.github.com/repos/o/r"}}}
        self.assertIsNone(self.derive(_pr(body="Ticket: Closes #7"), message="Closes #7", timeline=[plain_issue]))

    def test_a_cross_referenced_source_with_no_repository_url_is_never_derived(self) -> None:
        """Guard: red if the `repository_url` fallback is removed; a missing key must not crash the `endswith` check."""
        no_repo_url = {"event": "cross-referenced", "source": {"issue": {"number": 99, "pull_request": {}}}}
        self.assertIsNone(self.derive(_pr(body="Ticket: Closes #7"), message="Closes #7", timeline=[no_repo_url]))

    def test_a_merged_pr_not_on_main_is_never_derived(self) -> None:
        """Guard: red if a candidate whose merge commit is off `order` is still read with `git log`, not just skipped.

        `must_git` raises on a sha `git log` cannot find, so a `must_git` call for this off-`order` sha, rather than
        a clean skip, surfaces as an uncaught `RuntimeError` here instead of the `None` this test expects.
        """
        issue = _closed_issue()
        pr = _pr(body="Ticket: Closes #7", merge_commit_sha="d" * 40)
        timeline_path = f"repos/o/r/issues/{issue['number']}/timeline?per_page=100"

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            if path == timeline_path:
                return self.TIMELINE
            return pr

        def unexpected_must_git(*args: str) -> str:
            raise AssertionError(f"must_git called on a sha off order: {args}")

        with mock.patch.object(markers, "gh_json", side_effect=gh), mock.patch.object(markers, "must_git", side_effect=unexpected_must_git):
            self.assertIsNone(markers.derive_fix("o/r", self.ORDER, "main", issue, CLOSED_AFTER_MERGE, []))

    def test_a_pr_missing_merged_at_is_never_derived(self) -> None:
        """Guard: red if `fix_record_decision`'s own "ticket filed after merge" check (which treats a missing
        `merged_at` as the earliest possible date) is bypassed, so a PR with no `merged_at` at all is derived anyway."""
        pr = _pr(body="Ticket: Closes #7", merge_commit_sha=FIX_SHA)
        del pr["merged_at"]
        self.assertIsNone(self.derive(pr, message="Closes #7"))

    def test_the_newest_of_several_merged_candidates_wins(self) -> None:
        """Guard: red if an earlier qualifying PR is returned instead of the newest; a later fix PR must win."""
        later_sha = "f" * 40
        earlier = _pr(body="Ticket: Closes #7", merge_commit_sha=FIX_SHA, merged_at="2026-03-10T10:00:00Z")
        later = _pr(body="Ticket: Closes #7", merge_commit_sha=later_sha, merged_at="2026-03-11T10:00:00Z")
        timeline = [_cross_ref(99), _cross_ref(100)]
        events = [{"event": "closed", "commit_id": None, "created_at": "2026-03-11T10:04:17Z"}]
        order = [*self.ORDER, later_sha]
        issue = _closed_issue()
        timeline_path = f"repos/o/r/issues/{issue['number']}/timeline?per_page=100"

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            if path == timeline_path:
                return timeline
            return earlier if path == "repos/o/r/pulls/99" else later

        with mock.patch.object(markers, "gh_json", side_effect=gh), mock.patch.object(markers, "must_git", return_value="Closes #7"):
            self.assertEqual(markers.derive_fix("o/r", order, "main", issue, events, []), later_sha)


class ReadFindingsDerivation(unittest.TestCase):
    """`read_findings` tries derivation only once the trusted-comment cache (via `build_finding`) finds no fix."""

    def test_a_fix_already_found_by_build_finding_skips_derivation(self) -> None:
        """Guard: red if the cache is not read before the timeline is walked; a found fix must short-circuit derivation."""

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            if "labels=" in path:
                return [_closed_issue()]
            if path.endswith("/comments") or "/comments?" in path:
                return []
            if path.endswith("/events") or "/events?" in path:
                return CLOSED_AFTER_MERGE
            return {"default_branch": "main"}

        cached = finding(7, open=False, fix=FIX_SHA)
        with mock.patch.object(markers, "gh_json", side_effect=gh), \
                mock.patch.object(markers, "build_finding", return_value=cached), \
                mock.patch.object(markers, "derive_fix") as derive:
            result = markers.read_findings("o/r", ORDER)
        derive.assert_not_called()
        self.assertEqual(result, [cached])

    def test_read_findings_settles_a_duplicate_against_its_original(self) -> None:
        """Guard: red if `read_findings` returns findings before `resolve_duplicates` has run on them."""

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            if "labels=" in path:
                return [_closed_issue(), _closed_issue()]
            if "/comments" in path or "/events" in path:
                return []
            return {"default_branch": "main"}

        original = finding(5, against="c1", open=False, fix="c4")
        duplicate = finding(6, against="c2", open=False, fix=None, duplicate=True, duplicate_of=5)
        with mock.patch.object(markers, "gh_json", side_effect=gh), \
                mock.patch.object(markers, "build_finding", side_effect=[original, duplicate]), \
                mock.patch.object(markers, "derive_fix", return_value=None), \
                mock.patch.object(subprocess, "run"):
            result = markers.read_findings("o/r", ORDER)
        self.assertEqual([f.fix for f in result], ["c4", "c4"])

    def test_a_fix_found_by_neither_cache_nor_decided_via_tries_derivation(self) -> None:
        """Guard: red if derivation is never reached once the cache and decided-via fallback both miss."""

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            if "labels=" in path:
                return [_closed_issue()]
            if path.endswith("/comments") or "/comments?" in path:
                return []
            if path.endswith("/events") or "/events?" in path:
                return CLOSED_AFTER_MERGE
            return {"default_branch": "main"}

        uncached = finding(7, open=False, fix=None)
        with mock.patch.object(markers, "gh_json", side_effect=gh), \
                mock.patch.object(markers, "build_finding", return_value=uncached), \
                mock.patch.object(markers, "derive_fix", return_value=FIX_SHA) as derive, \
                mock.patch.object(subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0)
            result = markers.read_findings("o/r", ORDER)
        derive.assert_called_once()
        self.assertEqual(result[0].fix, FIX_SHA)
        self.assertEqual(
            run.call_args[0][0],
            ["gh", "api", "--silent", "repos/o/r/issues/7/comments", "-f", f"body=<!-- post-merge-fix sha={FIX_SHA} -->"],
        )

    def test_an_underivable_closed_finding_posts_no_fix_comment(self) -> None:
        """Guard: red if a closed finding derive_fix cannot resolve (every not-planned one) gets a sha-less fix comment posted on every tick."""

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            if "labels=" in path:
                return [_closed_issue()]
            if path.endswith("/comments") or "/comments?" in path:
                return []
            if path.endswith("/events") or "/events?" in path:
                return CLOSED_AFTER_MERGE
            return {"default_branch": "main"}

        uncached = finding(7, open=False, fix=None)
        with mock.patch.object(markers, "gh_json", side_effect=gh), \
                mock.patch.object(markers, "build_finding", return_value=uncached), \
                mock.patch.object(markers, "derive_fix", return_value=None) as derive, \
                mock.patch.object(subprocess, "run") as run:
            result = markers.read_findings("o/r", ORDER)
        derive.assert_called_once()
        run.assert_not_called()
        self.assertIsNone(result[0].fix)

    def test_a_missing_finding_never_attempts_derivation(self) -> None:
        """Guard: red if derivation is attempted for an issue `build_finding` could not even build."""

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            if "labels=" in path:
                return [_closed_issue()]
            if path.endswith("/comments") or "/comments?" in path:
                return []
            if path.endswith("/events") or "/events?" in path:
                return CLOSED_AFTER_MERGE
            return {"default_branch": "main"}

        with mock.patch.object(markers, "gh_json", side_effect=gh), \
                mock.patch.object(markers, "build_finding", return_value=None), \
                mock.patch.object(markers, "derive_fix") as derive:
            result = markers.read_findings("o/r", ORDER)
        derive.assert_not_called()
        self.assertEqual(result, [None])

    def test_an_open_finding_never_attempts_derivation(self) -> None:
        """Guard: red if derivation is attempted for an issue that is still open."""

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            if "labels=" in path:
                return [_closed_issue()]
            if path.endswith("/comments") or "/comments?" in path:
                return []
            if path.endswith("/events") or "/events?" in path:
                return CLOSED_AFTER_MERGE
            return {"default_branch": "main"}

        still_open = finding(7, open=True, fix=None)
        with mock.patch.object(markers, "gh_json", side_effect=gh), \
                mock.patch.object(markers, "build_finding", return_value=still_open), \
                mock.patch.object(markers, "derive_fix") as derive:
            result = markers.read_findings("o/r", ORDER)
        derive.assert_not_called()
        self.assertEqual(result, [still_open])

    def test_default_branch_is_fetched_once_across_several_derivations(self) -> None:
        """Guard: red if the default-branch fetch is forced on every derivation instead of cached across the loop."""

        calls: list[str] = []

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            calls.append(path)
            if "labels=" in path:
                return [_closed_issue(number=7), _closed_issue(number=8)]
            if path.endswith("/comments") or "/comments?" in path:
                return []
            if path.endswith("/events") or "/events?" in path:
                return CLOSED_AFTER_MERGE
            if path == "repos/o/r":
                return {"default_branch": "main"}
            return {}

        def fake_build_finding(issue: dict, *a: object, **kw: object) -> markers.Finding:
            return finding(issue["number"], open=False, fix=None)

        with mock.patch.object(markers, "gh_json", side_effect=gh), \
                mock.patch.object(markers, "build_finding", side_effect=fake_build_finding), \
                mock.patch.object(markers, "derive_fix", return_value=None) as derive, \
                mock.patch.object(subprocess, "run") as run:
            markers.read_findings("o/r", ORDER)
        self.assertEqual(derive.call_count, 2)
        self.assertEqual(calls.count("repos/o/r"), 1)
        run.assert_not_called()

    def test_a_failed_fix_comment_post_is_logged(self) -> None:
        """Guard: red if a non-zero `gh api` exit for the derived fix comment is swallowed silently."""

        def gh(path: str, **_kw: object) -> list[dict] | dict:
            if "labels=" in path:
                return [_closed_issue()]
            if path.endswith("/comments") or "/comments?" in path:
                return []
            if path.endswith("/events") or "/events?" in path:
                return CLOSED_AFTER_MERGE
            return {"default_branch": "main"}

        uncached = finding(7, open=False, fix=None)
        failed = mock.Mock(returncode=1, stderr="rate limited")
        with mock.patch.object(markers, "gh_json", side_effect=gh), \
                mock.patch.object(markers, "build_finding", return_value=uncached), \
                mock.patch.object(markers, "derive_fix", return_value=FIX_SHA), \
                mock.patch.object(subprocess, "run", return_value=failed), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            result = markers.read_findings("o/r", ORDER)
        self.assertEqual(result[0].fix, FIX_SHA)
        self.assertIn("FIX-RECORD-FAILED #7: rate limited", err.getvalue())


class RealShapedPrClose(unittest.TestCase):
    """The payload GitHub really sends when a merged PR's closing keyword closes a ticket."""

    def test_a_close_with_no_commit_and_a_branch_reference_has_no_fix_until_the_record_is_posted(self) -> None:
        """Guard: red if `closing_commit` takes the `referenced` branch commit, or a fix needs more than the trusted comment."""
        events = [
            {"event": "referenced", "commit_id": "b" * 40, "created_at": "2026-03-10T09:59:00Z"},
            {"event": "closed", "commit_id": None, "commit_url": None, "state_reason": None, "created_at": "2026-03-10T10:04:17Z"},
        ]
        self.assertIsNone(markers.closing_commit(events))
        order = ["a" * 40, "c" * 40]
        blocked = finding(against="a" * 40, open=False, fix=markers.closing_commit(events))
        self.assertEqual(markers.review_clean_target(order, order[1], None, [blocked]), None)
        self.assertEqual(markers.blocked_unfixed([blocked], order), ["REVIEW-CLEAN-BLOCKED #1 closed, no fix on main"])
        recorded = finding(against="a" * 40, open=False, fix=order[1])
        self.assertEqual(markers.review_clean_target(order, order[1], None, [recorded]), order[1])
        self.assertEqual(markers.blocked_unfixed([recorded], order), [])


class BlockedUnfixed(unittest.TestCase):
    """`blocked_unfixed` names exactly the closed, blocking findings whose fix is not on `main`."""

    ORDER = ["a" * 40, "b" * 40]

    def lines(self, **over: object) -> list[str]:
        return markers.blocked_unfixed([finding(against=self.ORDER[0], open=False, **over)], self.ORDER)

    def test_a_closed_blocking_finding_with_no_fix_or_a_fix_off_main_is_named(self) -> None:
        """Guard: red if `fix not in index` becomes `fix is None`, so an off-main fix reads as fixed."""
        want = ["REVIEW-CLEAN-BLOCKED #1 closed, no fix on main"]
        self.assertEqual(self.lines(fix=None), want)
        self.assertEqual(self.lines(fix="f" * 40), want)

    def test_a_fixed_open_or_non_blocking_finding_is_not_named(self) -> None:
        """Guard: red if the `not f.open` or `blocks(f)` condition is dropped."""
        self.assertEqual(self.lines(fix=self.ORDER[1]), [])
        self.assertEqual(markers.blocked_unfixed([finding(against=self.ORDER[0], open=True)], self.ORDER), [])
        self.assertEqual(self.lines(not_planned=True), [])


class PassCoverage(unittest.TestCase):
    ORDER = ["c0", "c1", "c2", "c3"]

    def verdict(self, blockers: list[markers.Blocker], reviewed: str | None = "c2") -> str:
        return markers.pass_coverage(self.ORDER, reviewed, blockers)[0]

    def test_a_fix_at_or_behind_reviewed_is_covered(self) -> None:
        """Guard: red if the comparison is strict, or points the wrong way."""
        self.assertEqual(self.verdict([markers.Blocker(1, True, True, "c2"), markers.Blocker(2, True, True, "c0")]), "covered")

    def test_a_fix_after_reviewed_is_open(self) -> None:
        """Guard: red if a fix past the marker counts as covered."""
        self.assertEqual(self.verdict([markers.Blocker(1, True, True, "c3")]), "open")

    def test_one_open_blocker_keeps_it_open(self) -> None:
        """Guard: red if only some blockers are checked."""
        self.assertEqual(self.verdict([markers.Blocker(1, True, True, "c1"), markers.Blocker(2, True, False, None)]), "open")

    def test_every_closed_blocker_must_be_at_or_behind_reviewed_in_any_order(self) -> None:
        """Guard: red if one early fix covers a later one (any/all), or only the first or last blocker is compared."""
        early, late = markers.Blocker(1, True, True, "c1"), markers.Blocker(2, True, True, "c3")
        self.assertEqual(self.verdict([early, late]), "open")
        self.assertEqual(self.verdict([late, early]), "open")
        self.assertEqual(self.verdict([markers.Blocker(1, True, True, "c0"), markers.Blocker(2, True, True, "c1"), late]), "open")

    def test_an_open_blocker_anywhere_keeps_it_open(self) -> None:
        """Guard: red if only the first blocker's state is read."""
        done, waiting = markers.Blocker(1, True, True, "c1"), markers.Blocker(2, True, False, None)
        self.assertEqual(self.verdict([done, waiting]), "open")
        self.assertEqual(self.verdict([waiting, done]), "open")
        self.assertEqual(self.verdict([done, done, waiting]), "open")

    def test_what_cannot_be_judged_is_manual_never_covered(self) -> None:
        """Guard: red if any of these fail-closed checks is removed."""
        cases = {
            "other repo": [markers.Blocker(1, False, True, "c1")],
            "no fix": [markers.Blocker(1, True, True, None)],
            "fix off main": [markers.Blocker(1, True, True, "zz")],
            "no blockers": [],
            "second in another repo": [markers.Blocker(1, True, True, "c1"), markers.Blocker(2, False, True, "c1")],
            "second with no fix": [markers.Blocker(1, True, True, "c1"), markers.Blocker(2, True, True, None)],
            "second fix off main": [markers.Blocker(1, True, True, "c1"), markers.Blocker(2, True, True, "zz")],
        }
        for name, blockers in cases.items():
            with self.subTest(name):
                self.assertEqual(self.verdict(blockers), "manual")
        self.assertEqual(self.verdict([markers.Blocker(1, True, True, "c1")], reviewed=None), "manual")
        self.assertEqual(self.verdict([markers.Blocker(1, True, True, "c1")], reviewed="zz"), "manual")


class TickItem8(unittest.TestCase):
    BODY = "intro\n\n## Feature pipeline\n\n- [x] 7. Build\n- [ ] 8. Post-merge review pass (later)\n- [ ] 9. Architecture pass\n\n## Other\n- [ ] 8. Post-merge review pass\n"

    def test_ticks_only_item_8_in_the_section_and_keeps_every_other_line(self) -> None:
        """Guard: red if another line or the out-of-section item 8 changes, or the annotation is dropped."""
        out = markers.tick_item_8(self.BODY, "note")
        self.assertEqual(out, self.BODY.replace("- [ ] 8. Post-merge review pass (later)", "- [x] 8. Post-merge review pass (later) (note)"))

    def test_already_ticked_is_unchanged(self) -> None:
        """Guard: red if a ticked item is rewritten or un-ticked."""
        body = self.BODY.replace("- [ ] 8. Post-merge review pass (later)", "- [x] 8. Post-merge review pass")
        self.assertEqual(markers.tick_item_8(body, "note"), body)

    def test_missing_section_or_item_is_none(self) -> None:
        """Guard: red if an item 8 outside the section is ticked."""
        self.assertIsNone(markers.tick_item_8("## Other\n- [ ] 8. Post-merge review pass\n", "n"))
        self.assertIsNone(markers.tick_item_8("## Feature pipeline\n- [ ] 9. Architecture pass\n", "n"))

    def test_crlf_endings_survive(self) -> None:
        """Guard: red if the line ending is swallowed into the annotation."""
        out = markers.tick_item_8("## Feature pipeline\r\n- [ ] 8. Post-merge review pass\r\n", "n")
        self.assertEqual(out, "## Feature pipeline\r\n- [x] 8. Post-merge review pass (n)\r\n")


class TickItem8Sections(unittest.TestCase):
    def test_an_item_8_in_a_later_section_is_never_ticked(self) -> None:
        """Guard: red if the section end is not honoured, so a later section's item 8 is ticked."""
        body = "## Feature pipeline\n- [x] 7. Build\n## Other\n- [ ] 8. Post-merge review pass\n"
        self.assertIsNone(markers.tick_item_8(body, "n"))
        both = "## Feature pipeline\n- [ ] 8. Post-merge review pass\n## Other\n- [ ] 8. Post-merge review pass\n"
        self.assertEqual(markers.tick_item_8(both, "n"), "## Feature pipeline\n- [x] 8. Post-merge review pass (n)\n## Other\n- [ ] 8. Post-merge review pass\n")
        ticked_first = "## Feature pipeline\n- [x] 8. Post-merge review pass\n## Other\n- [ ] 8. Post-merge review pass\n"
        self.assertEqual(markers.tick_item_8(ticked_first, "n"), ticked_first)


class BodyBlockers(unittest.TestCase):
    def read(self, body: str) -> list[tuple[str, int]]:
        with mock.patch.object(markers, "gh_json", return_value=[]):
            return markers.listed_blockers({"number": 1, "body": body, "author_association": "OWNER"}, "o/r")

    def test_an_issue_url_is_read(self) -> None:
        """Guard: red if a pasted issue URL is dropped, or loses its repo."""
        self.assertEqual(self.read("Blocked by: https://github.com/x/y/issues/12 and #3"), [("x/y", 12), ("o/r", 3)])
        self.assertEqual(self.read("## Blocked by\n- https://github.com/o/r/issues/4"), [("o/r", 4)])

    def test_an_issue_url_with_a_dotted_hyphenated_slug_and_a_long_number_is_read(self) -> None:
        """Guard: red if the URL pattern drops `.` or `-` from the owner or repo, or reads only one digit of the number."""
        self.assertEqual(self.read("Blocked by: https://github.com/a.b-c/d.e-f/issues/1234"), [("a.b-c/d.e-f", 1234)])

    def test_heading_levels_one_to_six_start_the_list_and_seven_hashes_do_not(self) -> None:
        """Guard: red if the heading pattern accepts a seventh hash, or refuses level one or six."""
        self.assertEqual(self.read(f"# Blocked by\n- #{5}"), [("o/r", 5)])
        self.assertEqual(self.read(f"###### Blocked by\n- #{5}"), [("o/r", 5)])
        self.assertEqual(self.read(f"####### Blocked by\n- #{5}"), [])

    def test_a_continuation_of_an_inline_line_is_read(self) -> None:
        """Guard: red if a wrapped line or a bullet under an inline `Blocked by` line is dropped."""
        self.assertEqual(self.read(f"Blocked by: #{5},\n#{6}"), [("o/r", 5), ("o/r", 6)])
        self.assertEqual(self.read(f"Blocked by: #{5}\n- #{6}\n\n- #{7}"), [("o/r", 5), ("o/r", 6)])

    def test_a_line_that_yields_no_reference_is_unreadable(self) -> None:
        """Guard: red if a wrapped, mis-shaped or unparsed list entry is skipped instead of failing closed."""
        for name, body in {
            "wrapped onto a prose second line": f"Blocked by: #{5},\nand the other one",
            "prose entry in a heading list": f"## Blocked by\n- #{5}\n- see the other ticket",
            "other tracker id": f"## Blocked by\n- GH-{6}",
            "unparsed id beside a parsed one": f"Blocked by: #{5} and GH-{6}",
            "sub-heading inside the list": f"## Blocked by\n- #{5}\n### More\n- #{6}",
            "inline with nothing": "Blocked by: none",
        }.items():
            with self.subTest(name), self.assertRaises(markers.UnreadableBlockers):
                self.read(body)

    def test_ordinary_text_around_a_list_is_not_unreadable(self) -> None:
        """Guard: red if prose outside a list, a blank line in one, or the next section is read as list content."""
        body = f"Intro mentions nothing.\n\n## Blocked by\n\n- #{5}\n\n- #{6}\n\n## Notes\nSee GH-{7} later.\nBlocked by: #{8}\n\nAfter the blank line: GH-{9}\n"
        self.assertEqual(self.read(body), [("o/r", 5), ("o/r", 6), ("o/r", 8)])

    def test_marked_up_forms_of_the_inline_line_are_read(self) -> None:
        """Guard: red if a bold, quoted, indented or differently bulleted `Blocked by` line is read as prose."""
        for body in (
            f"**Blocked by:** o/companion#{6}",
            f"**Blocked by**: o/companion#{6}",
            f"__Blocked by:__ o/companion#{6}",
            f"- **Blocked by:** o/companion#{6}",
            f"+ Blocked by: o/companion#{6}",
            f"1. Blocked by: o/companion#{6}",
            f"2) Blocked by: o/companion#{6}",
            f"> Blocked by: o/companion#{6}",
            f"> > **Blocked by:** o/companion#{6}",
            f"\t- [ ] **Blocked by** o/companion#{6}",
            f"12. Blocked by: o/companion#{6}",
            f"-Blocked by: o/companion#{6}",
            f"- [x]Blocked by: o/companion#{6}",
        ):
            with self.subTest(body):
                self.assertEqual(self.read(body), [("o/companion", 6)])

    def test_a_tab_is_read_as_a_space_in_every_prefix_position(self) -> None:
        """Guard: red if a tab is refused before a quote mark, after one, after a bullet or after a checkbox, or in a heading's indent or quote gap."""
        for body in (f"\tBlocked by: #{5}", f">\tBlocked by: #{5}", f"-\tBlocked by: #{5}", f"- [ ]\tBlocked by: #{5}", f"\t> \t- [x]\t**Blocked by:** #{5}"):
            with self.subTest(body):
                self.assertEqual(self.read(body), [("o/r", 5)])
        for heading in ("\t## Blocked by", ">\t## Blocked by", "\t>\t## Blocked by"):
            with self.subTest(heading):
                self.assertEqual(self.read(f"{heading}\n- #{5}"), [("o/r", 5)])

    def test_a_mention_inside_a_longer_word_is_not_a_mention(self) -> None:
        """Guard: red if the sentence check loses either word boundary of `Blocked by`."""
        self.assertEqual(self.read(f"It was unblocked by #{5} earlier.\nThe Blocked bytes #{6} are odd."), [])

    def test_a_bare_bold_or_plain_line_heads_the_list_under_it(self) -> None:
        """Guard: red if a `Blocked by` line with no reference does not take the lines under it as its list."""
        self.assertEqual(self.read(f"**Blocked by:**\n- #{5}\n- x/y#{6}"), [("o/r", 5), ("x/y", 6)])
        self.assertEqual(self.read(f"Blocked by:\n\n1. #{5}\n+ #{6}"), [("o/r", 5), ("o/r", 6)])
        self.assertEqual(self.read(f"**Blocked by**\n> - #{5}\n\n## Notes\nGH-{7} later"), [("o/r", 5)])
        for bare in ("__Blocked by__", "Blocked by \t", "Blocked by _: *", "*Blocked by*:"):
            with self.subTest(bare):
                self.assertEqual(self.read(f"{bare}\n- #{5}"), [("o/r", 5)])

    def test_a_bare_line_with_no_list_under_it_is_unreadable(self) -> None:
        """Guard: red if a `Blocked by` line that names nothing, with no list under it, reads as no blockers."""
        for name, body in {
            "bold line alone": "**Blocked by:**",
            "plain line then a heading": "Blocked by:\n## Notes\n- #5",
            "bold line then another such line with nothing under it": f"**Blocked by:**\nBlocked by:\n- #{5}",
            "bare line then a rule": "Blocked by:\n---\nfooter",
        }.items():
            with self.subTest(name), self.assertRaises(markers.UnreadableBlockers):
                self.read(body)

    def test_each_way_a_bare_line_can_end_is_checked(self) -> None:
        """Guard: red if the heading, another bare line, an inline line or the end of the body stops ending a bare `Blocked by` line with an error."""
        # A rule line's own `end_bare()` is equivalent to the next ender's, since a rule does not reset `bare_since`; the case still raises through that later ender.
        for name, body in {
            "a heading ends it": "**Blocked by:**\n## Notes\n- #5",
            "a thematic break ends it": "**Blocked by:**\n---\n- #5",
            "another bare line ends it": "**Blocked by:**\nBlocked by:\n- #5",
            "an inline line ends it": "**Blocked by:**\nBlocked by: #1",
            "an inline line with a list under it ends it": "**Blocked by:**\nBlocked by: #1\n- #2",
            "the end of the body ends it": "Intro\n\n**Blocked by:**",
        }.items():
            with self.subTest(name), self.assertRaises(markers.UnreadableBlockers):
                self.read(body)
        self.assertEqual(self.read("**Blocked by:**\n- #5\nBlocked by: #1"), [("o/r", 5), ("o/r", 1)])

    def test_marked_up_and_suffixed_headings_start_the_list(self) -> None:
        """Guard: red if a heading with a colon, bold, a parenthesised suffix, a quote mark or indentation is not read as the list."""
        for heading in ("## Blocked by:", "## **Blocked by**", "## **Blocked by:**", "## Blocked by (slices)", "## Blocked by (slices):", "   ## Blocked by", "> ## Blocked by", "> > ## Blocked by", "## __Blocked by__", "## __Blocked by:__", "## *Blocked by*", "## **Blocked by**:", "## Blocked by:__", "## Blocked by:**", "## Blocked by(slices)", "## Blocked by :", "## Blocked by (slices) :", "## **Blocked by (slices)**", "## __Blocked by (slices)__", "> ## Blocked by", ">## Blocked by"):
            with self.subTest(heading):
                self.assertEqual(self.read(f"{heading}\n- #{5}\n+ #{6}\n1. #{7}\n\n## Notes\n- GH-{8}"), [("o/r", 5), ("o/r", 6), ("o/r", 7)])

    def test_a_heading_that_names_the_blockers_itself_is_unreadable(self) -> None:
        """Guard: red if a heading that holds a reference after `Blocked by` is skipped as prose."""
        for heading in (f"# Blocked by https://github.com/o/r/issues/{5}", f"# Blocked by #{5}", f"## **Blocked by** #{5}", f"## Blocked by (#{5})", f"## Blocked by (see o/x#{5}):"):
            with self.subTest(heading), self.assertRaises(markers.UnreadableBlockers):
                self.read(heading)

    def test_a_mid_sentence_mention_with_a_reference_is_unreadable(self) -> None:
        """Guard: red if a sentence holding `Blocked by` and a reference is skipped, or one with no reference is not."""
        for sentence in (f"This slice is Blocked by #{5} for now.", f"note: Blocked by #{5}", f"It is wrong (see Blocked by https://github.com/o/r/issues/{6})"):
            with self.subTest(sentence), self.assertRaises(markers.UnreadableBlockers):
                self.read(f"Intro.\n\n{sentence}")
        self.assertEqual(self.read("It was Blocked by nothing, see GH-1 later."), [])

    def test_a_bare_label_list_takes_the_level_of_the_heading_it_sits_under(self) -> None:
        """Guard: red if a bare `Blocked by` line's list ignores heading levels (a deeper heading ends it silently) or ends at any heading."""
        for level in range(1, 6):
            deeper = "#" * (level + 1)
            for name, body in {
                "under a heading of the same level": f"{'#' * level} Notes\nBlocked by:\n- #5\n{deeper} Sub\n- #6",
                "bold label": f"{'#' * level} Notes\n**Blocked by:**\n- #5\n{deeper} Sub\n- #6",
                "after a `Blocked by` heading": f"{'#' * level} Blocked by\nBlocked by:\n- #5\n{deeper} S\n- #6",
            }.items():
                with self.subTest(level=level, name=name), self.assertRaises(markers.UnreadableBlockers):
                    self.read(body)
        with self.assertRaises(markers.UnreadableBlockers):
            self.read("Blocked by:\n- #5\n### Sub\n- #6")
        with self.assertRaises(markers.UnreadableBlockers):
            self.read("Blocked by:\n- #5\n#### Sub\n- #6")
        self.assertEqual(self.read("## Notes\nBlocked by:\n- #5\n## Next\n- #6"), [("o/r", 5)])
        self.assertEqual(self.read("### Notes\nBlocked by:\n- #5\n## Next\n- #6"), [("o/r", 5)])

    def test_an_indented_heading_inside_an_open_list_is_unreadable(self) -> None:
        """Guard: red if an indented non-`Blocked by` heading ends a list or continued label silently, or a column-0 or quoted one stops ending it."""
        for name, body in {
            "one space": "## Blocked by\n- #5\n ## X\n- #6",
            "two spaces": "## Blocked by\n- #5\n  ## X\n- #6",
            "three spaces": "## Blocked by\n- #5\n   ## X\n- #6",
            "four spaces": "## Blocked by\n- #5\n    ## X\n- #6",
            "tab": "## Blocked by\n- #5\n\t## X\n- #6",
            "quoted": "> ## Blocked by\n> - #5\n>   ## X\n> - #6",
            "quoted, tab after the marker": "> ## Blocked by\n> - #5\n>\t## X\n> - #6",
            "quoted, indented before the marker": "> ## Blocked by\n> - #5\n  > ## X\n> - #6",
            "continued label": "Blocked by: #5,\n  ## X\n#6",
            "bare label list": "Blocked by:\n- #5\n  ## X\n- #6",
        }.items():
            with self.subTest(name), self.assertRaises(markers.UnreadableBlockers):
                self.read(body)
        self.assertEqual(self.read("## Blocked by\n- #5\n## Next\n- #6"), [("o/r", 5)])
        self.assertEqual(self.read("> ## Blocked by\n> - #5\n> ## Next\n> - #6"), [("o/r", 5)])
        self.assertEqual(self.read("> > ## Blocked by\n> > - #5\n> > ## Next\n- #6"), [("o/r", 5)])
        self.assertEqual(self.read("Intro\n  ## Aside\nBlocked by: #5"), [("o/r", 5)])
        self.assertEqual(self.read("> ## Blocked by\n> - #5\n>## Next\n- #6"), [("o/r", 5)])
        self.assertEqual(self.read("## Blocked by\n- #5\n   ## Blocked by\n- #6"), [("o/r", 5), ("o/r", 6)])

    def test_a_digit_after_by_is_never_skipped(self) -> None:
        """Guard: red if `blocked by5 #6` is skipped mid-sentence, or a heading with a digit after `by` is read as no list."""
        for name, body in {
            "at line start": "blocked by5 and #6",
            "mid-sentence": "This is blocked by5 and #6 here",
            "mid-sentence url": "This is blocked by5 and https://github.com/o/r/issues/6 here",
            "mid-sentence owner/name": "This is blocked by5 and x/y#6 here",
            "heading, digit joined": "## Blocked by5\n- #6",
            "heading, digit apart": "## Blocked by 5\n- #6",
            "bold heading": "## **Blocked by** 5\n- #6",
        }.items():
            with self.subTest(name), self.assertRaises(markers.UnreadableBlockers):
                self.read(body)
        self.assertEqual(self.read("The Blocked bytes #6 are odd."), [])
        self.assertEqual(self.read("Intro\n\nThis is Blocked by5 alone."), [])
        self.assertEqual(self.read("## Blocked by (2 slices)\n- #6"), [("o/r", 6)])
        self.assertEqual(self.read("## Blocked by two\n- #6"), [])

    def test_a_parenthesised_note_after_a_reference_is_read(self) -> None:
        """Guard: red if a note after a reference makes the list unreadable, its digits become blockers, or it is dropped when it follows no reference."""
        body = f"## Blocked by\n\n- #{1} (part 2, cleanup)\n- #{2} (Q7)\n- x/y#{3}(part 4)\n- https://github.com/o/r/issues/{4} (part 5)\n"
        self.assertEqual(self.read(body), [("o/r", 1), ("o/r", 2), ("x/y", 3), ("o/r", 4)])
        self.assertEqual(self.read(f"Blocked by: #{5} (part 4)"), [("o/r", 5)])
        self.assertEqual(self.read(f"Blocked by: #{5} (follow-up, part 4)"), [("o/r", 5)])
        self.assertEqual(self.read(f"## Blocked by\n- (#{5} (part 4), #{6})"), [("o/r", 5), ("o/r", 6)])
        for note in ("PR text, part 4", "parts 2-3", "sub-issue, part 4", "Step 2 - 3", "phase 3, cleanup", "stage 3", "phase 2", "slice 5", "step 10", "stages 9-10", "Q12", "q7"):
            with self.subTest(note):
                self.assertEqual(self.read(f"Blocked by: #{5} ({note})"), [("o/r", 5)])
        self.assertEqual(self.read(f"Blocked by: #{5} (part 4), #{6} (part 5)"), [("o/r", 5), ("o/r", 6)])
        for name, text in {
            "note opener missing": f"## Blocked by\n- #{5} (#{6}'s part 4)",
            "note opener missing on the first entry": f"## Blocked by\n- (#{5}, 6)",
            "note alone": "## Blocked by\n- (part 4)",
            "digits after a closed note": f"## Blocked by\n- #{5} (part 4) and 9",
            "unterminated note": f"## Blocked by\n- #{5} (part 4",
            "note after prose, not a reference": f"## Blocked by\n- #{5} and the other one (7)",
            "labelled note after prose": f"## Blocked by\n- #{5} and the other one (part 4)",
            "digit glued after a dropped note": f"## Blocked by\n- #{5} (part 4)6",
            "digit glued after a dropped note on a url": f"## Blocked by\n- https://github.com/o/r/issues/{5} (part 4)6",
            "nested note": f"## Blocked by\n- #{5} (part 4 (Q7))",
            "label then a letter": f"## Blocked by\n- #{5} (step 5a)",
        }.items():
            with self.subTest(name), self.assertRaises(markers.UnreadableBlockers):
                self.read(text)

    def test_a_note_naming_a_reference_is_never_dropped(self) -> None:
        """Guard: red if a note holding a blocker reference is dropped unread, which would close a pass ticket early."""
        for text in (f"- #{5} (and #{6})", f"- #{5} (after x/y#{6})", f"- #{5} (GH-{6})", f"- #{5} (see https://github.com/o/r/issues/{6})", f"- #{5} (see http://github.com/o/r/issues/{6})", f"- #{5} (also issue {6})", f"- #{5} (and # {6})", f"- #{5} (GH{6})", f"- #{5} (o/r/issues/{6})", f"- #{5} (https://github.com/o/r/pull/{6})", f"- #{5} (ticket {6})", f"- #{5} (tickets {6})", f"- #{5} (PR {6})", f"- #{5} (PRs {6})", f"- #{5} (pull {6})", f"- #{5} (issues {6})", f"- #{5} (Issue {6})", f"- #{5} (ABC-{6})", f"- #{5} (abc-{6})", f"- #{5} (and {6})", f"- #{5} (needs {6} first)", f"- #{5} (pull request {6})", f"- #{5} (issue number {6})", f"- #{5} (Tickets: {6})", f"- #{5} (Issue: {6})", f"- #{5} (PR: {6})", f"- #{5} (issue no. {6})", f"- #{5} (also blocked by {6})", f"- #{5} (2000-01-06)", f"- #{5} (xslice {6})", f"- #{5} (v{6}.0)"):
            with self.subTest(text):
                body = f"## Blocked by\n{text}\n"
                try:
                    got = self.read(body)
                except markers.UnreadableBlockers:
                    continue
                self.assertIn(("x/y" if "x/y" in text else "o/r", 6), got)

    def test_a_trailing_footer_after_a_rule_is_not_list_content(self) -> None:
        """Guard: red if a rule-line footer inside or after the `Blocked by` section is read as a list entry, a rule fails to end the list, or a list entry after the rule is dropped."""
        footer = "_a footer line_"
        self.assertEqual(self.read(f"## Blocked by\n- #{5}\n- #{6} (Q7)\n\n---\n{footer}\n"), [("o/r", 5), ("o/r", 6)])
        self.assertEqual(self.read(f"Blocked by: #{5}\n---\n{footer}\n"), [("o/r", 5)])
        for rule in ("***", "___", "-----", "****", "____", "*****", "_____", "  ---  "):
            with self.subTest(rule):
                self.assertEqual(self.read(f"## Blocked by\n- #{5}\n{rule}\n{footer}\n"), [("o/r", 5)])
        for not_rule in ("--", "**", "__", "--- x"):
            with self.subTest(not_rule), self.assertRaises(markers.UnreadableBlockers):
                self.read(f"## Blocked by\n- #{5}\n{not_rule}\n")
        below = {
            "second rule": f"## Blocked by\n- #{5}\n---\n---\n- #{6}\n",
            "plus bullet": f"## Blocked by\n- #{5}\n---\n+ #{6}\n",
            "numbered entry": f"## Blocked by\n- #{5}\n---\n1. #{6}\n",
            "star bullet": f"## Blocked by\n- #{5}\n---\n* #{6}\n",
            "indented bullet": f"## Blocked by\n- #{5}\n---\n  - #{6}\n",
            "quoted bullet": f"## Blocked by\n- #{5}\n---\n> - #{6}\n",
            "unspaced bullet": f"## Blocked by\n- #{5}\n---\n-#{6}\n",
            "unbulleted": f"## Blocked by\n- #{5}\n---\n#{6}\n",
            "bold footer naming one": f"## Blocked by\n- #{5}\n---\n**Note:** see #{6}\n",
            "other tracker id": f"## Blocked by\n- #{5}\n---\n- GH-{6}\n",
            "url only": f"## Blocked by\n- #{5}\n---\n- https://github.com/o/r/issues/{6}\n",
            "right under the heading": f"## Blocked by\n---\n- #{6}\n",
            "after an inline line": f"Blocked by: #{5}\n---\n- #{6}\n",
        }
        for name, text in below.items():
            with self.subTest(name), self.assertRaisesRegex(markers.UnreadableBlockers, "below the rule"):
                self.read(text)
        self.assertEqual(self.read(f"## Blocked by\n- #{5}\n---\n- a plain note\n"), [("o/r", 5)])
        for footer_line in ("_Filed on a date_", "_another footer line_", "_from sha-1_", "_phase Q7_", "_GH6_", "_Exported by a tool_"):
            with self.subTest(footer_line):
                self.assertEqual(self.read(f"## Blocked by\n- #{5}\n---\n{footer_line}\n"), [("o/r", 5)])
        with self.assertRaisesRegex(markers.UnreadableBlockers, "#6"):
            self.read(f"## Blocked by\n- #{5}\n---\n- #{6}\n")
        self.assertEqual(self.read(f"## Blocked by\n- #{5}\n---\n## Notes\n- #{7} is unrelated\n"), [("o/r", 5)])
        self.assertEqual(self.read(f"Intro\n---\n- #{7} is unrelated\n\n## Blocked by\n- #{5}\n"), [("o/r", 5)])

    def test_the_unreadable_reason_names_the_line(self) -> None:
        """Guard: red if the reason loses the offending line."""
        with self.assertRaisesRegex(markers.UnreadableBlockers, "GH-6"):
            self.read(f"Blocked by: GH-{6}")


class ListedBlockers(unittest.TestCase):
    def listed(self, issue: dict, api: list[dict]) -> list[tuple[str, int]]:
        with mock.patch.object(markers, "gh_json", return_value=api):
            return markers.listed_blockers({"number": 9, **issue}, "o/r")

    def test_the_native_list_is_united_with_the_body_list(self) -> None:
        """Guard: red if the body is ignored once the API returned blockers, or a repeat is listed twice."""
        api = [{"number": 5, "repository_url": "https://api.github.com/repos/o/r"}]
        issue = {"body": f"Blocked by: #{5} o/companion#{6}", "author_association": "OWNER"}
        self.assertEqual(self.listed(issue, api), [("o/r", 5), ("o/companion", 6)])
        self.assertEqual(self.listed({"body": f"Blocked by: #{5}", "author_association": "NONE"}, api), [("o/r", 5)])

    def test_the_native_list_is_read_with_paging(self) -> None:
        """Guard: red if the dependency list is read without paging, or from the wrong issue."""
        with mock.patch.object(markers, "gh_json", return_value=[]) as read:
            markers.listed_blockers({"number": 9, "body": "", "author_association": "OWNER"}, "o/r")
        read.assert_called_once_with("repos/o/r/issues/9/dependencies/blocked_by?per_page=100", paginate=True)

    def test_body_fallback_reads_a_heading_list_and_an_inline_line_from_a_trusted_author(self) -> None:
        """Guard: red if either body shape is dropped, or a cross-repo ref loses its repo."""
        body = "text #1\n## Blocked by\n- #5\n- x/y#6\n\n## Next\n- #7\nBlocked by: #8"
        self.assertEqual(self.listed({"body": body, "author_association": "OWNER"}, []), [("o/r", 5), ("x/y", 6), ("o/r", 8)])

    def test_an_untrusted_body_is_ignored(self) -> None:
        """Guard: red if the trust check on the body fallback is removed."""
        self.assertEqual(self.listed({"body": "Blocked by: #5", "author_association": "NONE"}, []), [])


class PassHelpersExact(unittest.TestCase):
    """Edges the other pass tests leave to chance: reasons, regex shapes and the exact `gh` argv."""

    def test_the_manual_reasons_are_exact(self) -> None:
        """Guard: red if a fail-closed reason is lost or blank."""
        order = ["c0", "c1"]
        self.assertEqual(markers.pass_coverage(order, None, [markers.Blocker(1, True, True, "c0")]), ("manual", "`reviewed` is missing or not on main"))
        self.assertEqual(markers.pass_coverage(order, "zz", [markers.Blocker(1, True, True, "c0")])[1], "`reviewed` is missing or not on main")
        self.assertEqual(markers.pass_coverage(order, "c1", [markers.Blocker(4, True, True, None)]), ("manual", "blocker #4 is closed with no fix commit on main"))
        self.assertEqual(markers.pass_coverage(order, "c1", [markers.Blocker(4, True, True, "zz")])[1], "blocker #4 is closed with no fix commit on main")

    def test_a_capital_x_tick_is_already_ticked(self) -> None:
        """Guard: red if `[X]` is not read as ticked."""
        body = "## Feature pipeline\n- [X] 8. Post-merge review pass\n"
        self.assertEqual(markers.tick_item_8(body, "n"), body)

    def test_a_null_body_lists_no_blockers(self) -> None:
        """Guard: red if a null issue body is not read as empty."""
        with mock.patch.object(markers, "gh_json", return_value=[]):
            self.assertEqual(markers.listed_blockers({"number": 1, "body": None, "author_association": "OWNER"}, "o/r"), [])

    def test_blocked_by_line_shapes(self) -> None:
        """Guard: red if a bullet, a checkbox, a colon, the case or the line anchors change what is read."""
        def refs(line: str) -> list[tuple[str, int]]:
            with mock.patch.object(markers, "gh_json", return_value=[]):
                return markers.listed_blockers({"number": 1, "body": line, "author_association": "OWNER"}, "o/r")
        for line in ("Blocked by: #5", "blocked by #5", "- Blocked by: #5", "* Blocked by #5", "  - [ ] Blocked by: #5", "- [x] Blocked by #5", "- [X] Blocked by #5", "BLOCKED BY:#5"):
            with self.subTest(line):
                self.assertEqual(refs(line), [("o/r", 5)])
        for line in ("see Blocked by", "####### Blocked by", "Blockedby #5"):
            with self.subTest(line):
                self.assertEqual(refs(line), [])
        for line in ("note: Blocked by #5", "# Blocked by #5"):
            with self.subTest(line), self.assertRaises(markers.UnreadableBlockers):
                refs(line)

    def test_multi_digit_numbers_and_a_level_six_heading(self) -> None:
        """Guard: red if an issue number is cut to one digit or a six-hash heading no longer ends the list."""
        with mock.patch.object(markers, "gh_json", return_value=[]):
            got = markers.listed_blockers({"number": 1, "body": f"Blocked by: #{12} x/y#{123}\n###### Notes\n- #{45}", "author_association": "OWNER"}, "o/r")
            under = markers.listed_blockers({"number": 1, "body": f"###### Blocked by\n- #{12}\n## Notes\n- #{45}", "author_association": "OWNER"}, "o/r")
        self.assertEqual(got, [("o/r", 12), ("x/y", 123)])
        self.assertEqual(under, [("o/r", 12)])

    def test_issue_ref_shapes(self) -> None:
        """Guard: red if a dotted or hyphenated repo slug, or the lookbehind, changes."""
        def refs(text: str) -> list[tuple[str, int]]:
            with mock.patch.object(markers, "gh_json", return_value=[]):
                return markers.listed_blockers({"number": 1, "body": f"Blocked by: {text}", "author_association": "OWNER"}, "o/r")
        self.assertEqual(refs("my-org/my.repo#7"), [("my-org/my.repo", 7)])
        self.assertEqual(refs("a.b-c/d-e_f.g#8 #9"), [("a.b-c/d-e_f.g", 8), ("o/r", 9)])
        for text in ("abc#5", "foo/#5", "x/y/#5"):
            with self.subTest(text), self.assertRaises(markers.UnreadableBlockers):
                refs(text)

    def test_the_archive_marker_needs_a_full_sha_and_a_space_after(self) -> None:
        """Guard: red if the sha length, hex class or trailing space is loosened."""
        order = ["a" * 40]
        def comment(sha: str, tail: str = " review-clean=none -->") -> list[dict]:
            return [{"body": f"<!-- post-merge-review-archive reviewed={sha}{tail}", "author_association": "OWNER", "html_url": "u"}]
        self.assertIsNotNone(markers.archive_after(order, comment("a" * 40), 0))
        digits = ["0123456789" * 4]
        self.assertIsNotNone(markers.archive_after(digits, comment(digits[0]), 0))
        self.assertIsNone(markers.archive_after(order, comment("a" * 39), 0))
        self.assertIsNone(markers.archive_after(order, comment("A" * 40), 0))
        self.assertIsNone(markers.archive_after(order, comment("a" * 40, "x"), 0))
        self.assertIsNone(markers.archive_after(order, [{"body": None, "author_association": "OWNER"}], 0))

    def test_an_archive_at_exactly_the_fix_is_accepted(self) -> None:
        """Guard: red if `>=` becomes `>`."""
        order = ["a" * 40, "b" * 40]
        found = [{"body": f"<!-- post-merge-review-archive reviewed={'b' * 40} -->", "author_association": "OWNER", "html_url": "u"}]
        self.assertIsNotNone(markers.archive_after(order, found, 1))

    def test_gh_write_passes_the_exact_argv(self) -> None:
        """Guard: red if any argument of the `gh api` call is dropped or reordered."""
        with mock.patch.object(markers.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            markers.gh_write("repos/o/r/issues/7", "PATCH", state="closed", state_reason="completed")
        self.assertEqual(run.call_args.args[0], ["gh", "api", "--silent", "-X", "PATCH", "repos/o/r/issues/7", "-f", "state=closed", "-f", "state_reason=completed"])

    def test_the_title_prefix_and_label_are_the_feature_pipeline_contract(self) -> None:
        """Guard: red if the contract strings drift from the ones `feature-pipeline` job (b) files."""
        self.assertEqual((markers.PASS_LABEL, markers.PASS_TITLE_PREFIX), ("main-health", "Post-merge review pass for "))


class CloseCoveredPasses(unittest.TestCase):
    ORDER = ["c0", "c1", "c2", "c3"]
    TRACKER = "## Feature pipeline\n- [ ] 8. Post-merge review pass\n"

    def run_cmd(self, blockers: list[tuple[str, int]], *, closed: bool = True, fix: str | None = "c1", parent: bool = True,
                tracker_body: str | None = None, patch_fails: bool = False, archives: list[dict] | None = None,
                fail_path: str | None = None, parent_url: str | None = None, reviewed: str | None = "c2", body_none: bool = False, pass_extra: dict | None = None, later_tracker_body: str | None = None, later_body_none: bool = False,
                states: dict[int, str] | None = None, fixes: dict[int, str] | None = None, extra_issues: list[dict] | None = None, read_raises: dict[str, Exception] | None = None, write_raises: dict[str, Exception] | None = None, reread_raises: Exception | None = None):
        calls: list[tuple[str, str]] = []
        self.fields: list[tuple[str, dict]] = []
        tracker_reads: list[int] = []
        pass_issue = {"number": 7, "title": "Post-merge review pass for X", "parent_issue_url": (parent_url or "https://api.github.com/repos/o/r/issues/3") if parent else None, "author_association": "OWNER", "body": "", **(pass_extra or {})}

        self.reads: list[tuple[str, dict]] = []

        def gh(path: str, **_kw: object):
            self.reads.append((path, _kw))
            if read_raises and path in read_raises:
                raise read_raises[path]
            if path == "repos/o/r":
                return {"default_branch": "main"}
            if "labels=main-health" in path:
                return [*(extra_issues or []), pass_issue, {"number": 8, "title": "Other", "labels": []}]
            if path.endswith("/dependencies/blocked_by?per_page=100"):
                return [{"number": n, "repository_url": f"https://api.github.com/repos/{slug}"} for slug, n in blockers]
            if path.endswith(("/issues/3", "/issues/30")):
                tracker_reads.append(1)
                if reread_raises and len(tracker_reads) > 1:
                    raise reread_raises
                if later_body_none and len(tracker_reads) > 1:
                    return {"body": None}
                if later_tracker_body is not None and len(tracker_reads) > 1:
                    return {"body": later_tracker_body}
                return {"body": None if body_none else (self.TRACKER if tracker_body is None else tracker_body)}
            if path.endswith("/comments?per_page=100"):
                return archives if archives is not None else [{"body": "<!-- post-merge-review-archive reviewed=" + "c2" + " -->", "author_association": "OWNER", "html_url": "http://archive"}]
            number = int(path.rsplit("/", 1)[-1])
            return {"state": (states or {}).get(number, "closed" if closed else "open")}

        def fix_of(repo: str, order: list[str], default_branch: str, number: int):
            self.fix_calls.append((repo, order, default_branch, number))
            return (fixes or {}).get(number, fix)

        def write(path: str, method: str, **fields: str):
            if write_raises and path in write_raises:
                raise write_raises[path]
            calls.append((path, method))
            self.fields.append((method + " " + path, fields))
            bad = (patch_fails and path.endswith(("/issues/3", "/issues/30"))) or path == fail_path
            return subprocess.CompletedProcess([], 1 if bad else 0, "", "boom" if bad else "")

        err = io.StringIO()
        self.fix_calls: list[tuple] = []
        with mock.patch.object(markers, "repo_slug", return_value="o/r"), mock.patch.object(markers, "order_of_main", return_value=self.ORDER), \
                mock.patch.object(markers, "remote_marker", return_value=reviewed) as self.marker_mock, mock.patch.object(markers, "gh_json", side_effect=gh), \
                mock.patch.object(markers, "follow_up_fix", side_effect=fix_of), mock.patch.object(markers, "gh_write", side_effect=write), \
                mock.patch.object(markers, "answer", return_value="60") as self.answer_mock, mock.patch("sys.stderr", err):
            code = markers.cmd_close_covered_passes()
        return code, calls, err.getvalue()

    def test_covered_comments_then_closes_then_ticks_the_tracker(self) -> None:
        """Guard: red if the order changes, a step is skipped or the sweep touches a non-pass ticket."""
        code, calls, err = self.run_cmd([("o/r", 5)])
        self.assertEqual(code, 0)
        self.assertEqual(calls, [("repos/o/r/issues/7/comments", "POST"), ("repos/o/r/issues/7", "PATCH"), ("repos/o/r/issues/3", "PATCH")])
        self.assertIn("FEATURE-PASS-CLOSED #7 tracker #3", err)

    def test_nothing_is_written_when_not_covered_or_not_judgeable(self) -> None:
        """Guard: red if open, cross-repo, parentless or tickless cases write anything."""
        for name, kwargs in {
            "open blocker": dict(blockers=[("o/r", 5)], closed=False, fix=None),
            "fix after reviewed": dict(blockers=[("o/r", 5)], fix="c3"),
            "cross repo": dict(blockers=[("x/y", 5)]),
            "no blockers": dict(blockers=[]),
            "no parent": dict(blockers=[("o/r", 5)], parent=False),
            "no item 8": dict(blockers=[("o/r", 5)], tracker_body="## Feature pipeline\n- [x] 7. Build\n"),
        }.items():
            with self.subTest(name):
                _, calls, err = self.run_cmd(**kwargs)  # type: ignore[arg-type]
                self.assertEqual(calls, [])
                self.assertEqual("FEATURE-PASS-CLOSED" in err, False)

    def test_manual_cases_are_reported_and_open_is_quiet(self) -> None:
        """Guard: red if a judged-manual ticket is silent, or an open one is reported."""
        self.assertIn("FEATURE-PASS-MANUAL #7", self.run_cmd([("x/y", 5)])[2])
        self.assertEqual(self.run_cmd([("o/r", 5)], closed=False, fix=None)[2], "")

    def test_a_failed_tracker_patch_after_the_close_is_reported(self) -> None:
        """Guard: red if the tick failure is swallowed."""
        _, calls, err = self.run_cmd([("o/r", 5)], patch_fails=True)
        self.assertIn(("repos/o/r/issues/7", "PATCH"), calls)
        self.assertIn("FEATURE-PASS-TICK-FAILED #3", err)
        self.assertNotIn("FEATURE-PASS-CLOSED", err)

    def test_the_comment_cites_the_earliest_archive_at_or_after_the_fix(self) -> None:
        """Guard: red if an untrusted or earlier-than-fix archive is cited."""
        order = [ch * 40 for ch in "abcd"]

        def archive(sha: str, assoc: str, url: str) -> dict:
            return {"body": f"<!-- post-merge-review-archive reviewed={sha} review-clean=none covered=1 -->", "author_association": assoc, "html_url": url}

        archives = [archive(order[0], "OWNER", "http://early"), archive(order[2], "NONE", "http://forged"), archive(order[3], "OWNER", "http://late"), archive(order[2], "OWNER", "http://right")]
        self.assertEqual(markers.archive_after(order, archives, 1)["html_url"], "http://right")
        self.assertIsNone(markers.archive_after(order, archives[:2], 1))


    def test_a_parent_in_another_repo_is_never_ticked(self) -> None:
        """Guard: red if the parent's repo is not compared with ours."""
        _, calls, err = self.run_cmd([("o/r", 5)], parent_url="https://api.github.com/repos/x/y/issues/3")
        self.assertEqual(calls, [])
        self.assertIn("no parent tracker in this repo", err)

    def test_manual_reasons_name_the_cause_and_a_missing_parent(self) -> None:
        """Guard: red if the manual line loses the judged reason or the no-parent fallback."""
        self.assertIn("FEATURE-PASS-MANUAL #7: the ticket lists no blockers", self.run_cmd([])[2])
        self.assertIn("FEATURE-PASS-MANUAL #7: no parent tracker in this repo", self.run_cmd([("o/r", 5)], parent=False)[2])

    def test_a_failed_comment_or_close_stops_the_later_writes(self) -> None:
        """Guard: red if a failed step does not stop the sequence or goes unreported."""
        _, calls, err = self.run_cmd([("o/r", 5)], fail_path="repos/o/r/issues/7/comments")
        self.assertEqual(calls, [("repos/o/r/issues/7/comments", "POST")])
        self.assertIn("FEATURE-PASS-MANUAL #7: boom", err)
        _, calls, err = self.run_cmd([("o/r", 5)], fail_path="repos/o/r/issues/7")
        self.assertEqual(len(calls), 2)
        self.assertIn("FEATURE-PASS-MANUAL #7: boom", err)
        self.assertNotIn("FEATURE-PASS-CLOSED", err)

    def test_a_tracker_with_no_body_is_manual_not_a_crash(self) -> None:
        """Guard: red if a null tracker body is not read as empty."""
        _, calls, err = self.run_cmd([("o/r", 5)], body_none=True)
        self.assertEqual(calls, [])
        self.assertIn("FEATURE-PASS-MANUAL", err)

    def test_an_already_ticked_tracker_is_not_patched_again(self) -> None:
        """Guard: red if an unchanged body is still written back."""
        _, calls, err = self.run_cmd([("o/r", 5)], tracker_body="## Feature pipeline\n- [x] 8. Post-merge review pass\n")
        self.assertEqual(calls, [("repos/o/r/issues/7/comments", "POST"), ("repos/o/r/issues/7", "PATCH")])
        self.assertIn("FEATURE-PASS-CLOSED", err)

    def written(self, **kw: object) -> list[tuple[str, dict]]:
        self.run_cmd([("o/r", 5)], **kw)  # type: ignore[arg-type]
        return self.fields

    def test_a_multi_digit_parent_tracker_number_is_accepted(self) -> None:
        """Guard: red if the parent URL's issue number is read as one digit."""
        _, calls, _ = self.run_cmd([("o/r", 5)], parent_url="https://api.github.com/repos/o/r/issues/30")
        self.assertEqual(len(calls), 3)

    def test_the_comment_cites_the_archive_or_names_reviewed(self) -> None:
        """Guard: red if the citation fallback or the archive link is dropped."""
        self.ORDER = [ch * 40 for ch in "0123"]
        kw = dict(fix=self.ORDER[1], reviewed=self.ORDER[2])
        archive = {"body": f"<!-- post-merge-review-archive reviewed={self.ORDER[2]} -->", "author_association": "OWNER", "html_url": "http://archive"}
        self.assertIn(f"Run record: `reviewed` at {self.ORDER[2]}.", self.written(archives=[], **kw)[0][1]["body"])
        self.assertIn("Run record: http://archive.", self.written(archives=[archive], **kw)[0][1]["body"])

    def test_each_write_carries_its_exact_fields(self) -> None:
        """Guard: red if a field of the comment, close or tick is dropped."""
        writes = self.written()
        self.assertEqual([w[0] for w in writes], ["POST repos/o/r/issues/7/comments", "PATCH repos/o/r/issues/7", "PATCH repos/o/r/issues/3"])
        self.assertIn("#5 at c1", writes[0][1]["body"])
        self.assertEqual(writes[1][1], {"state": "closed", "state_reason": "completed"})
        self.assertEqual(set(writes[2][1]), {"body"})
        self.assertIn("- [x] 8. Post-merge review pass (post-merge review pass #7, covered by `reviewed`)", writes[2][1]["body"])

    def test_a_tracker_that_loses_item_8_during_the_close_reports_the_tick_failure(self) -> None:
        """Guard: red if a body with no unticked item 8 after the close is treated as ticked."""
        _, calls, err = self.run_cmd([("o/r", 5)], later_tracker_body="## Feature pipeline\n- [x] 7. Build\n")
        self.assertEqual(len(calls), 2)
        self.assertIn("FEATURE-PASS-TICK-FAILED #3", err)
        _, calls, err = self.run_cmd([("o/r", 5)], later_body_none=True)
        self.assertEqual(len(calls), 2)
        self.assertIn("FEATURE-PASS-TICK-FAILED #3", err)

    def test_without_reviewed_nothing_is_read_at_all(self) -> None:
        """Guard: red if a missing marker lets the sweep read or write anything."""
        with mock.patch.object(markers, "repo_slug", return_value="o/r"), mock.patch.object(markers, "order_of_main", return_value=[]), \
                mock.patch.object(markers, "remote_marker", return_value=None), mock.patch.object(markers, "gh_json", side_effect=AssertionError("read")), \
                mock.patch.object(markers, "gh_write", side_effect=AssertionError("wrote")):
            self.assertEqual(markers.cmd_close_covered_passes(), 0)

    def test_no_reviewed_marker_means_no_calls_and_pull_requests_are_skipped(self) -> None:
        """Guard: red if a missing marker proceeds, or a PR or untitled issue is treated as a pass ticket."""
        self.assertEqual(self.run_cmd([("o/r", 5)], reviewed=None)[1], [])
        self.assertEqual(self.run_cmd([("o/r", 5)], pass_extra={"pull_request": {}})[1], [])
        self.assertEqual(self.run_cmd([("o/r", 5)], pass_extra={"title": None})[1], [])

    def test_a_later_blocker_past_reviewed_keeps_the_ticket_open_in_either_order(self) -> None:
        """Guard: red if one early fix covers a later one, or only the first or last blocker is judged end to end."""
        for name, fixes in {"late last": {5: "c1", 6: "c3"}, "late first": {5: "c3", 6: "c1"}}.items():
            with self.subTest(name):
                code, calls, err = self.run_cmd([("o/r", 5), ("o/r", 6)], fixes=fixes)
                self.assertEqual((code, calls, err), (0, [], ""))
        for name, states in {"open last": {5: "closed", 6: "open"}, "open first": {5: "open", 6: "closed"}}.items():
            with self.subTest(name):
                self.assertEqual(self.run_cmd([("o/r", 5), ("o/r", 6)], states=states, fixes={5: "c1", 6: "c1"})[1], [])

    def test_each_blocker_is_judged_by_its_own_number(self) -> None:
        """Guard: red if a blocker's state or fix is read from the pass ticket or another blocker."""
        code, calls, _ = self.run_cmd([("o/r", 5)], states={5: "open", 7: "closed"})
        self.assertEqual(calls, [])
        _, calls, _ = self.run_cmd([("o/r", 5)], fixes={5: "c3", 7: "c1"})
        self.assertEqual(calls, [])
        self.run_cmd([("o/r", 5), ("o/r", 6)], fixes={5: "c0", 6: "c1"})
        self.assertEqual(self.fix_calls, [("o/r", self.ORDER, "main", 5), ("o/r", self.ORDER, "main", 6)])

    def test_every_covered_blocker_is_named_in_the_comment(self) -> None:
        """Guard: red if the comment names only one of several blockers."""
        self.run_cmd([("o/r", 5), ("o/r", 6)], fixes={5: "c0", 6: "c1"})
        self.assertIn("(#5 at c0, #6 at c1)", self.fields[0][1]["body"])

    def test_the_marker_and_tracker_are_looked_up_by_their_own_names(self) -> None:
        """Guard: red if the sweep reads another marker or another answer than the design names."""
        self.run_cmd([("o/r", 5)])
        self.marker_mock.assert_called_once_with("reviewed")
        self.answer_mock.assert_called_once_with("post_merge_review_tracker")

    def test_the_sweep_reads_open_main_health_issues_and_pages_every_list(self) -> None:
        """Guard: red if the sweep lists closed or unlabelled issues, or any list stops at its first page."""
        self.run_cmd([("o/r", 5)])
        reads = dict(self.reads)
        self.assertEqual(reads["repos/o/r/issues?labels=main-health&state=open&per_page=100"], {"paginate": True})
        self.assertEqual(reads["repos/o/r/issues/7/dependencies/blocked_by?per_page=100"], {"paginate": True})
        self.assertEqual(reads["repos/o/r/issues/60/comments?per_page=100"], {"paginate": True})

    def test_the_newest_blocking_fix_picks_the_archive(self) -> None:
        """Guard: red if the oldest fix, not the newest, decides which run record is cited."""
        self.ORDER = [ch * 40 for ch in "0123"]

        def archive(sha: str, url: str) -> dict:
            return {"body": f"<!-- post-merge-review-archive reviewed={sha} -->", "author_association": "OWNER", "html_url": url}

        self.run_cmd([("o/r", 5), ("o/r", 6)], fixes={5: self.ORDER[0], 6: self.ORDER[1]}, reviewed=self.ORDER[2],
                     archives=[archive(self.ORDER[0], "http://early"), archive(self.ORDER[2], "http://late")])
        self.assertIn("Run record: http://late.", self.fields[0][1]["body"])

    def test_only_titled_pass_tickets_are_swept(self) -> None:
        """Guard: red if a title that merely contains the prefix is treated as a pass ticket."""
        stray = {"number": 9, "title": "x Post-merge review pass for Y", "parent_issue_url": None, "author_association": "OWNER", "body": ""}
        code, calls, err = self.run_cmd([("o/r", 5)], extra_issues=[stray])
        self.assertNotIn("#9", err)
        self.assertEqual(len(calls), 3)

    def test_one_unreadable_ticket_is_reported_and_the_sweep_carries_on(self) -> None:
        """Guard: red if a failing ticket stops the sweep, goes unreported, or the exit hides it."""
        broken = {"number": 9, "title": "Post-merge review pass for Y", "parent_issue_url": None, "author_association": "OWNER", "body": ""}
        code, calls, err = self.run_cmd([("o/r", 5)], extra_issues=[broken],
                                        read_raises={"repos/o/r/issues/9/dependencies/blocked_by?per_page=100": RuntimeError("HTTP 410")})
        self.assertEqual(code, 2)
        self.assertIn("FEATURE-PASS-MANUAL #9: HTTP 410", err)
        self.assertIn("FEATURE-PASS-CLOSED #7 tracker #3", err)
        self.assertEqual(len(calls), 3)
        for error in (ValueError("bad json"), KeyError("repository_url")):
            with self.subTest(type(error).__name__):
                code, calls, err = self.run_cmd([("o/r", 5)], extra_issues=[broken], read_raises={"repos/o/r/issues/9/dependencies/blocked_by?per_page=100": error})
                self.assertEqual(code, 2)
                self.assertIn("FEATURE-PASS-MANUAL #9:", err)
                self.assertIn("FEATURE-PASS-CLOSED #7", err)

    def test_a_timed_out_write_before_the_close_is_reported_not_raised(self) -> None:
        """Guard: red if a timeout while commenting escapes the sweep or the close still runs."""
        code, calls, err = self.run_cmd([("o/r", 5)], write_raises={"repos/o/r/issues/7/comments": subprocess.TimeoutExpired("gh", 1)})
        self.assertEqual((code, calls), (2, []))
        self.assertIn("FEATURE-PASS-MANUAL #7:", err)

    def test_a_failed_reread_or_timed_out_tick_after_the_close_is_reported(self) -> None:
        """Guard: red if an error after the close is not reported against the tracker, or aborts the sweep."""
        for name, kwargs in {
            "re-read fails": dict(reread_raises=RuntimeError("HTTP 502")),
            "tick times out": dict(write_raises={"repos/o/r/issues/3": subprocess.TimeoutExpired("gh", 1)}),
        }.items():
            with self.subTest(name):
                code, calls, err = self.run_cmd([("o/r", 5)], **kwargs)  # type: ignore[arg-type]
                self.assertEqual(calls[:2], [("repos/o/r/issues/7/comments", "POST"), ("repos/o/r/issues/7", "PATCH")])
                self.assertIn("FEATURE-PASS-TICK-FAILED #3", err)
                self.assertNotIn("FEATURE-PASS-CLOSED", err)
                self.assertEqual(code, 0)

    def test_an_unreadable_blocked_by_list_is_reported_and_nothing_is_written(self) -> None:
        """Guard: red if a list the parser cannot read whole lets the ticket close, or is silent."""
        code, calls, err = self.run_cmd([], pass_extra={"body": "Blocked by: GH-6"})
        self.assertEqual((code, calls), (0, []))
        self.assertIn("FEATURE-PASS-MANUAL #7: cannot read the `Blocked by` line", err)

    def test_a_cross_repo_body_blocker_next_to_a_native_one_is_manual(self) -> None:
        """Guard: red if the body list is ignored once the native list has an entry."""
        code, calls, err = self.run_cmd([("o/r", 5)], pass_extra={"body": f"Blocked by: o/companion#{6}"})
        self.assertEqual(calls, [])
        self.assertIn("FEATURE-PASS-MANUAL #7: blocker #6 is in another repo", err)


class FixRecordDecisionByOwner(unittest.TestCase):
    """`fix_record_decision_by_owner`: one test per refusal, each red with its rule removed."""

    def decide(self, issue: dict | None = None, card: str = "dc-4821", choice: str = "Accept", date: str = "2026-01-01", reason: str = "stale"):
        return markers.fix_record_decision_by_owner(issue if issue is not None else _closed_issue(), card, choice, date, reason)

    def test_an_unlabelled_ticket_is_refused(self) -> None:
        """Guard: red if the label is not required; a non-finding issue would take an owner-confirmed fix."""
        token, quote = self.decide(issue=_closed_issue(labels=[]))
        self.assertEqual(token, f"FIX-REFUSED #7: not a {markers.FINDING_LABEL} ticket")
        self.assertIsNone(quote)

    def test_an_open_ticket_is_refused(self) -> None:
        """Guard: red if an open ticket takes a fix; nothing has been resolved yet."""
        token, quote = self.decide(issue=_closed_issue(state="open"))
        self.assertIn("not closed", token)
        self.assertIsNone(quote)

    def test_a_ticket_closed_as_not_planned_or_duplicate_is_skipped(self) -> None:
        """Guard: red if a never-blocking close is recorded as a fix; no fix is owed."""
        for reason in ("not_planned", "duplicate"):
            with self.subTest(reason=reason):
                self.assertEqual(self.decide(issue=_closed_issue(state_reason=reason)), ("FIX-SKIPPED-NOT-PLANNED #7", None))

    def test_a_missing_card_choice_or_date_is_refused(self) -> None:
        """Guard: red if any of the three is optional; the owner's record is the whole trust anchor."""
        for card, choice, date in (("", "Accept", "2026-01-01"), ("dc-4821", "", "2026-01-01"), ("dc-4821", "Accept", ""), (" ", "Accept", "2026-01-01"), ("dc-4821", " ", "2026-01-01"), ("dc-4821", "Accept", " ")):
            with self.subTest(card=card, choice=choice, date=date):
                token, quote = self.decide(card=card, choice=choice, date=date)
                self.assertIn("required", token)
                self.assertIsNone(quote)

    def test_a_closed_labelled_ticket_with_the_owner_record_is_recorded(self) -> None:
        token, quote = self.decide()
        self.assertEqual(token, "FIX-RECORDED-BY-OWNER #7")
        self.assertEqual(quote, 'Owner chose "Accept" on decision card dc-4821, 2026-01-01. Reason: stale.')

    def test_a_missing_or_unknown_reason_is_refused(self) -> None:
        """Guard: red if the reason category is optional or open-ended; the comment must say which case applied."""
        for reason in ("", "because", "Stale"):
            with self.subTest(reason=reason):
                token, quote = self.decide(reason=reason)
                self.assertIn("reason must be one of", token)
                self.assertIsNone(quote)
        for reason in ("already-fixed", "stale", "decided"):
            with self.subTest(reason=reason):
                self.assertEqual(self.decide(reason=reason)[0], "FIX-RECORDED-BY-OWNER #7")


class RecordFixByOwner(unittest.TestCase):
    """`record_fix_by_owner` with git and `gh` stubbed."""

    ORDER = ["a" * 40, FIX_SHA]

    def run_record(self, issue: dict | None = None, post_fails: bool = False, reason: str = "stale"):
        posted: list[list[str]] = []

        def run(cmd: list[str], **_kw: object):
            posted.append(cmd)
            return subprocess.CompletedProcess(cmd, 1 if post_fails else 0, "", "boom" if post_fails else "")

        with mock.patch.object(markers, "git") as git, mock.patch.object(markers, "order_of_main", return_value=self.ORDER), \
                mock.patch.object(markers, "gh_json", return_value=issue if issue is not None else _closed_issue()), \
                mock.patch.object(markers.subprocess, "run", side_effect=run), mock.patch("sys.stderr", io.StringIO()) as err:
            self.git = git
            code = markers.record_fix_by_owner("o/r", 7, "dc-4821", "Accept", "2026-01-01", reason)
        self.err = err.getvalue()
        return code, posted

    def test_the_issue_gets_the_fix_comment_the_reader_parses_against_the_main_tip(self) -> None:
        """Guard: red if the body is not a marker `FIX_RE` reads, or its sha is not the tip."""
        code, posted = self.run_record()
        self.assertEqual(code, 0)
        self.assertEqual(self.err.strip(), "FIX-RECORDED-BY-OWNER #7")
        self.assertEqual(len(posted), 1)
        self.assertEqual(posted[0][:6], ["gh", "api", "--silent", "-X", "POST", "repos/o/r/issues/7/comments"])
        self.git.assert_called_once_with("fetch", "origin", "main")
        body = next(arg for arg in posted[0] if arg.startswith("body="))[len("body="):]
        found = markers.FIX_RE.search(body)
        assert found is not None
        self.assertEqual(found.group(1), FIX_SHA)
        self.assertIn('Owner chose "Accept" on decision card dc-4821, 2026-01-01. Reason: stale.', body)

    def test_the_comment_says_a_change_fixed_it_only_for_the_already_fixed_reason(self) -> None:
        """Guard: red if every reason gets the "No commit closed this finding" text, which is false when a merged PR fixed it."""

        def posted_body(reason: str) -> str:
            _code, posted = self.run_record(reason=reason)
            return next(arg for arg in posted[0] if arg.startswith("body="))

        self.assertIn("already fixed this finding", posted_body("already-fixed"))
        self.assertNotIn("No commit closed", posted_body("already-fixed"))
        for reason in ("stale", "decided"):
            self.assertIn("No commit closed this finding", posted_body(reason))

    def test_a_not_planned_ticket_posts_nothing_and_exits_0(self) -> None:
        """Guard: red if a skip is treated as a refusal, or still posts."""
        self.assertEqual(self.run_record(issue=_closed_issue(state_reason="not_planned")), (0, []))

    def test_a_refusal_posts_nothing_and_exits_2(self) -> None:
        self.assertEqual(self.run_record(issue=_closed_issue(state="open")), (2, []))
        self.assertEqual(self.err.strip(), "FIX-REFUSED #7: not closed")

    def test_a_failed_post_exits_2(self) -> None:
        """Guard: red if a failed `gh` post reads as recorded."""
        code, posted = self.run_record(post_fails=True)
        self.assertEqual((code, len(posted)), (2, 1))
        self.assertIn("FIX-RECORD-FAILED #7: boom", self.err)


class MainDispatch(unittest.TestCase):
    def test_an_unknown_subcommand_is_a_usage_error(self) -> None:
        self.assertEqual(markers.main(["bogus"]), 2)
        self.assertEqual(markers.main(["push", "green"]), 2)
        for argv in (["record-fix"], ["record-fix", "x"], ["record-fix", "5", "--issue"], ["record-fix", "5", "7"]):
            with self.subTest(argv=argv), mock.patch("sys.stderr"):
                self.assertEqual(markers.main(argv), 2)
        for argv in (["record-decided-via"], ["record-decided-via", "x", "--via", "11"], ["record-decided-via", "7", "11,12"], ["record-decided-via", "7", "--via", "11,x"], ["record-decided-via", "7", "--via", ""], ["record-decided-via", "7", "--via", "11", "extra"]):
            with self.subTest(argv=argv), mock.patch("sys.stderr"):
                self.assertEqual(markers.main(argv), 2)

    def test_close_covered_passes_takes_no_arguments(self) -> None:
        """Guard: red if the exact-argument match is loosened."""
        with mock.patch.object(markers, "cmd_close_covered_passes", return_value=0) as cmd, mock.patch("sys.stderr"):
            self.assertEqual(markers.main(["close-covered-passes"]), 0)
            self.assertEqual(markers.main(["close-covered-passes", "x"]), 2)
        cmd.assert_called_once_with()

    def test_record_fix_by_owner_needs_every_flag_and_its_own_name(self) -> None:
        """Guard: red if a missing or misnamed flag, another subcommand's name or a non-numeric issue still dispatches."""
        full = ["--card", "c", "--choice", "a", "--date", "d", "--reason", "stale"]
        bad = [
            ["record-fix-by-owner"],
            ["record-fix-by-owner", "x", *full],
            ["record-fix-by-owner", "-7", *full],
            ["record-fix", "7", *full],
            ["record-fix-by-owner", "7", "--card", "c", "--choice", "a", "--date", "d"],
            ["record-fix-by-owner", "7", *full, "--extra", "x"],
            ["record-fix-by-owner", "7", "--card", "a", "--card", "b", "--choice", "a", "--date", "d", "--reason", "stale"],
            ["record-fix-by-owner", "7", "--wrong", "c", "--choice", "a", "--date", "d", "--reason", "stale"],
        ]
        for argv in bad:
            with self.subTest(argv=argv), mock.patch("sys.stderr"), mock.patch.object(markers, "repo_slug", return_value="o/r"), \
                    mock.patch.object(markers, "record_fix_by_owner") as rec:
                self.assertEqual(markers.main(argv), 2)
                rec.assert_not_called()

    def test_record_fix_by_owner_dispatches_with_every_flag(self) -> None:
        with mock.patch.object(markers, "repo_slug", return_value="o/r"), \
                mock.patch.object(markers, "record_fix_by_owner", return_value=0) as mocked:
            self.assertEqual(markers.main(["record-fix-by-owner", "7", "--card", "c", "--choice", "a", "--date", "d", "--reason", "stale"]), 0)
        mocked.assert_called_once_with("o/r", 7, "c", "a", "d", "stale")

    def test_record_decided_via_passes_the_issue_and_every_via_number(self) -> None:
        """Guard: red if a comma-separated `--via` number is dropped or the issue number is not passed through."""
        with mock.patch.object(markers, "repo_slug", return_value="o/r"), mock.patch.object(markers, "record_decided_via", return_value=0) as rec:
            self.assertEqual(markers.main(["record-decided-via", "7", "--via", "11,12"]), 0)
        rec.assert_called_once_with("o/r", 7, [11, 12])

    def test_record_decided_via_tolerates_a_space_after_the_comma(self) -> None:
        """Guard: red if `.strip()` were dropped from the `isdigit()` validation in the dispatch --
        `" 12".isdigit()` is `False`, so a space-separated list like "11, 12" would fail validation
        and fall through to the usage error, even though `int(" 12")` itself tolerates the space."""
        with mock.patch.object(markers, "repo_slug", return_value="o/r"), mock.patch.object(markers, "record_decided_via", return_value=0) as rec:
            self.assertEqual(markers.main(["record-decided-via", "7", "--via", "11, 12"]), 0)
        rec.assert_called_once_with("o/r", 7, [11, 12])

    def test_record_decided_via_rejects_a_mis_shaped_command_name_or_via_flag(self) -> None:
        """Guard: red if the `argv[0] == "record-decided-via"`, `argv[1].isdigit()` or `argv[2] == "--via"` check
        is dropped: a plain non-digit issue number like "x" still reaches `int()` and fails there with the same
        return code, so `-5` (which `isdigit()` rejects but `int()` accepts) is what actually distinguishes the
        `argv[1]` check from that fallback. `-3` is the same distinguishing case for the `--via` parts' own
        `isdigit()` check: dropping it would let `int("-3")` through and post a negative issue number."""
        with mock.patch.object(markers, "repo_slug", return_value="o/r"), mock.patch.object(markers, "record_decided_via") as rec, mock.patch("sys.stderr"):
            self.assertEqual(markers.main(["bogus-command", "7", "--via", "11"]), 2)
            self.assertEqual(markers.main(["record-decided-via", "7", "wrong", "11"]), 2)
            self.assertEqual(markers.main(["record-decided-via", "-5", "--via", "11"]), 2)
            self.assertEqual(markers.main(["record-decided-via", "7", "--via", "-3"]), 2)
        rec.assert_not_called()

    def test_lag_dispatches_to_cmd_lag(self) -> None:
        with mock.patch.object(markers, "cmd_lag", return_value=0) as cmd:
            self.assertEqual(markers.main(["lag"]), 0)
        cmd.assert_called_once_with()


class MarkerLag(unittest.TestCase):
    """`marker_lag` never counts against a bare `<marker>` ref, only a sha read from the remote."""

    def test_a_missing_marker_reports_none(self) -> None:
        with mock.patch.object(markers, "remote_marker", return_value=None):
            self.assertIsNone(markers.marker_lag("clean-green"))

    def test_counts_commits_between_the_remote_sha_and_origin_main(self) -> None:
        """Guard: red if the count is taken against a bare marker name instead of its remote sha."""
        with mock.patch.object(markers, "remote_marker", return_value="deadbeef"), \
                mock.patch.object(markers, "have", return_value=True), \
                mock.patch.object(markers, "must_git", return_value="7") as must:
            self.assertEqual(markers.marker_lag("green"), 7)
        must.assert_called_once_with("rev-list", "--count", "deadbeef..origin/main")

    def test_fetches_the_marker_ref_when_the_sha_is_not_held_locally(self) -> None:
        """Guard: red if a fresh clone (which never has a marker's commit yet) is counted without fetching it first."""
        with mock.patch.object(markers, "remote_marker", return_value="deadbeef"), \
                mock.patch.object(markers, "have", return_value=False), \
                mock.patch.object(markers, "git") as git_call, \
                mock.patch.object(markers, "must_git", return_value="3"):
            self.assertEqual(markers.marker_lag("reviewed"), 3)
        git_call.assert_called_once_with("fetch", "origin", "refs/heads/reviewed")


class CmdLag(unittest.TestCase):
    def test_reports_every_marker_after_fetching_main(self) -> None:
        lags = {"reviewed": 12, "review-clean": 5, "green": None, "clean-green": 0}
        with mock.patch.object(markers, "git") as git_call, \
                mock.patch.object(markers, "marker_lag", side_effect=lambda m: lags[m]), \
                mock.patch("builtins.print") as mock_print:
            self.assertEqual(markers.cmd_lag(), 0)
        git_call.assert_called_once_with("fetch", "origin", "main")
        mock_print.assert_has_calls(
            [
                mock.call("reviewed: 12 commits behind head"),
                mock.call("review-clean: 5 commits behind head"),
                mock.call("green: none"),
                mock.call("clean-green: 0 commits behind head"),
            ]
        )


SHA_A = "a" * 40
SHA_B = "b" * 40


def _report(sha: str, changed: int | None, assoc: str = "OWNER") -> dict:
    body = f"<!-- local-full-suite-evidence sha={sha} finished=2026-01-01T00:00:00Z aggregate=pass -->"
    if changed is not None:
        body += f"\n<!-- local-full-suite-screenshots sha={sha} changed={changed} -->"
    return {"author_association": assoc, "body": body}


def _refresh_pr(number: int, ref: str, repo: str = "o/r") -> dict:
    return {"number": number, "head": {"ref": ref, "repo": {"full_name": repo}}}


class ScreenshotsVerdict(unittest.TestCase):
    def test_an_unconfigured_project_passes_whatever_the_comments_say(self) -> None:
        """Guard: red if an empty answer is checked against the comments."""
        self.assertEqual(markers.screenshots_verdict("", [_report(SHA_A, 5)], [], "o/r"), ("SCREENSHOTS-NOT-CAPTURED", 0))

    def test_no_changes_and_no_open_refresh_pr_is_current(self) -> None:
        verdict = markers.screenshots_verdict("make shots", [_report(SHA_A, 0)], [_refresh_pr(3, "other")], "o/r")
        self.assertEqual(verdict, (f"SCREENSHOTS-CURRENT sha={SHA_A}", 0))

    def test_changed_files_stop_release_prep(self) -> None:
        """Guard: red if a positive changed count is not a stop."""
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, 2)], [], "o/r"), (f"SCREENSHOTS-CHANGED 2 sha={SHA_A}", 1))
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, 1)], [], "o/r"), (f"SCREENSHOTS-CHANGED 1 sha={SHA_A}", 1))

    def test_a_report_without_a_screenshots_line_stops(self) -> None:
        """Guard: red if a missing line reads as zero changes."""
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, None)], [], "o/r"), ("SCREENSHOTS-UNKNOWN", 1))

    def test_a_newer_report_without_a_screenshots_line_overrides_an_older_passing_one(self) -> None:
        """Guard: red if the newest evidence comment is replaced by the newest one carrying a screenshots line."""
        verdict = markers.screenshots_verdict("make shots", [_report(SHA_A, 0), _report(SHA_B, None)], [], "o/r")
        self.assertEqual(verdict, ("SCREENSHOTS-UNKNOWN", 1))

    def test_no_report_at_all_stops(self) -> None:
        self.assertEqual(markers.screenshots_verdict("make shots", [], [], "o/r"), ("SCREENSHOTS-UNKNOWN", 1))

    def test_an_open_refresh_pr_stops(self) -> None:
        """Guard: red if an unmerged refresh PR is ignored."""
        prs = [_refresh_pr(9, "refresh-screenshots-abc1234")]
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, 0)], prs, "o/r"), ("SCREENSHOTS-REFRESH-OPEN #9", 1))

    def test_a_pr_with_no_head_is_not_a_refresh_pr(self) -> None:
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, 0)], [{"number": 1}], "o/r")[1], 0)

    def test_a_refresh_pr_from_a_fork_does_not_stop_release_prep(self) -> None:
        """Guard: red if the head repository is not compared with this repository."""
        prs = [_refresh_pr(5, "refresh-screenshots-abc1234", "someone/fork")]
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, 0)], prs, "o/r")[1], 0)

    def test_a_refresh_pr_with_no_head_repo_is_not_trusted(self) -> None:
        prs = [{"number": 6, "head": {"ref": "refresh-screenshots-abc1234", "repo": None}}]
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, 0)], prs, "o/r")[1], 0)

    def test_a_branch_sharing_only_the_start_of_the_prefix_is_not_a_refresh_pr(self) -> None:
        """Guard: red if the prefix constant is shortened."""
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, 0)], [_refresh_pr(7, "refresh-other-1")], "o/r")[1], 0)

    def test_an_untrusted_authors_comment_is_ignored(self) -> None:
        """Guard: red if trust is not checked: a stranger's later clean report would hide the real one."""
        comments = [_report(SHA_A, 3), _report(SHA_B, 0, assoc="NONE")]
        self.assertEqual(markers.screenshots_verdict("make shots", comments, [], "o/r"), (f"SCREENSHOTS-CHANGED 3 sha={SHA_A}", 1))

    def test_the_newest_trusted_report_wins(self) -> None:
        """Guard: red if an older report is read instead of the newest."""
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, 3), _report(SHA_B, 0)], [], "o/r")[0], f"SCREENSHOTS-CURRENT sha={SHA_B}")
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, 0), _report(SHA_B, 3)], [], "o/r")[1], 1)


class ScreenshotsMarkerShape(unittest.TestCase):
    def verdict_for(self, line: str) -> str:
        body = f"<!-- local-full-suite-evidence sha={SHA_A} finished=2026-01-01T00:00:00Z aggregate=pass -->\n{line}"
        return markers.screenshots_verdict("make shots", [{"author_association": "OWNER", "body": body}], [], "o/r")[0]

    def test_a_sha_with_digits_and_letters_is_read(self) -> None:
        """Guard: red if the sha pattern drops the digit range."""
        sha = "0123456789abcdef" * 2 + "01234567"
        self.assertEqual(self.verdict_for(f"<!-- local-full-suite-screenshots sha={sha} changed=0 -->"), f"SCREENSHOTS-CURRENT sha={sha}")

    def test_a_short_or_long_sha_is_not_a_marker(self) -> None:
        """Guard: red if the sha length is loosened."""
        self.assertEqual(self.verdict_for("<!-- local-full-suite-screenshots sha=" + "a" * 39 + " changed=0 -->"), "SCREENSHOTS-UNKNOWN")
        self.assertEqual(self.verdict_for("<!-- local-full-suite-screenshots sha=" + "a" * 41 + " changed=0 -->"), "SCREENSHOTS-UNKNOWN")

    def test_an_empty_or_signed_count_is_not_a_marker(self) -> None:
        """Guard: red if the count may be empty."""
        for count in ("", "-1", "x"):
            with self.subTest(count=count):
                self.assertEqual(self.verdict_for(f"<!-- local-full-suite-screenshots sha={SHA_A} changed={count} -->"), "SCREENSHOTS-UNKNOWN")

    def test_a_multi_digit_count_is_read_whole(self) -> None:
        self.assertTrue(self.verdict_for(f"<!-- local-full-suite-screenshots sha={SHA_A} changed=12 -->").startswith("SCREENSHOTS-CHANGED 12 "))

    def test_comments_without_an_evidence_marker_or_body_are_skipped(self) -> None:
        """Guard: red if the newest comment is taken without requiring an evidence marker, or a null body breaks the scan."""
        comments = [_report(SHA_A, 3), {"author_association": "OWNER", "body": "chatter"}, {"author_association": "OWNER", "body": None}]
        self.assertEqual(markers.screenshots_verdict("make shots", comments, [], "o/r")[0], f"SCREENSHOTS-CHANGED 3 sha={SHA_A}")

    def test_a_branch_merely_containing_the_prefix_is_not_a_refresh_pr(self) -> None:
        prs = [_refresh_pr(4, "x-refresh-screenshots-1")]
        self.assertEqual(markers.screenshots_verdict("make shots", [_report(SHA_A, 0)], prs, "o/r")[1], 0)


class CmdScreenshotsCurrent(unittest.TestCase):
    def test_an_unconfigured_project_makes_no_api_call(self) -> None:
        with mock.patch.object(markers, "repo_slug", return_value="o/r"), \
                mock.patch.object(markers, "text_answer", return_value=""), \
                mock.patch.object(markers, "gh_json") as gh_call:
            self.assertEqual(markers.cmd_screenshots_current(), 0)
        gh_call.assert_not_called()

    def test_reads_the_evidence_tracker_and_open_prs(self) -> None:
        calls: list[str] = []

        def fake(path: str, **_kw: object) -> list[dict]:
            calls.append(path)
            return [_report(SHA_A, 0)] if "/issues/" in path else []

        with mock.patch.object(markers, "repo_slug", return_value="o/r"), \
                mock.patch.object(markers, "text_answer", return_value="make shots"), \
                mock.patch.object(markers, "answer", return_value="44"), \
                mock.patch.object(markers, "gh_json", side_effect=fake), \
                mock.patch("sys.stderr"):
            self.assertEqual(markers.cmd_screenshots_current(), 0)
        self.assertEqual(calls, ["repos/o/r/issues/44/comments?per_page=100", "repos/o/r/pulls?state=open&per_page=100"])

    def test_main_dispatches_the_subcommand(self) -> None:
        with mock.patch.object(markers, "cmd_screenshots_current", return_value=0) as cmd:
            self.assertEqual(markers.main(["screenshots-current"]), 0)
        cmd.assert_called_once_with()


class ScreenshotsCover(unittest.TestCase):
    ORDER = [SHA_A, SHA_B, "c" * 40]

    def cover(self, report: str, commit: str, changed: list[str], patterns: list[str] | None = None) -> bool:
        return markers.screenshots_cover(self.ORDER, report, commit, changed, ["docs/*"] if patterns is None else patterns)

    def test_the_run_on_the_commit_itself_covers_it(self) -> None:
        self.assertTrue(self.cover(SHA_B, SHA_B, []))

    def test_an_earlier_run_covers_a_commit_whose_changes_are_all_allowlisted(self) -> None:
        self.assertTrue(self.cover(SHA_A, SHA_B, ["docs/a.md", "docs/b.md"]))

    def test_an_earlier_run_does_not_cover_a_commit_with_a_non_allowlisted_change(self) -> None:
        """Guard: red if the report's sha is not tied to the commit, or one non-allowlisted file among allowlisted ones is let through."""
        self.assertFalse(self.cover(SHA_A, SHA_B, ["docs/a.md", "app/ui.py"]))

    def test_an_earlier_run_with_no_listed_change_does_not_cover_a_later_commit(self) -> None:
        """Guard: red if an empty change list counts as covered."""
        self.assertFalse(self.cover(SHA_A, SHA_B, []))

    def test_a_run_after_the_commit_does_not_cover_it(self) -> None:
        """Guard: red if the order of the two commits is not checked."""
        self.assertFalse(self.cover(SHA_B, SHA_A, ["docs/a.md"]))

    def test_a_sha_outside_the_history_covers_nothing(self) -> None:
        """Guard: red if an unknown report sha or an unknown commit is let through."""
        self.assertFalse(self.cover("d" * 40, SHA_B, ["docs/a.md"]))
        self.assertFalse(self.cover(SHA_A, "d" * 40, ["docs/a.md"]))
        self.assertFalse(self.cover("d" * 40, "d" * 40, []))


class CmdScreenshotsCurrentBound(unittest.TestCase):
    ORDER = [SHA_A, SHA_B, "1" + "a" * 39]

    def run_cmd_no_patch(self, report: str, commit: str) -> tuple[int, str]:
        err = io.StringIO()
        with mock.patch.object(markers, "repo_slug", return_value="o/r"), \
                mock.patch.object(markers, "text_answer", return_value="make shots"), \
                mock.patch.object(markers, "answer", return_value="44"), \
                mock.patch.object(markers, "gh_json", side_effect=lambda path, **_kw: [_report(report, 0)] if "/issues/" in path else []), \
                mock.patch.object(markers, "order_of_main", return_value=self.ORDER), \
                mock.patch.object(markers, "read_allowlist", return_value=["docs/*"]), \
                mock.patch("sys.stderr", err):
            return markers.cmd_screenshots_current(commit), err.getvalue().strip()

    def run_cmd(self, report: str, commit: str, changed: list[str]) -> tuple[int, str]:
        with mock.patch.object(markers, "have", return_value=True), \
                mock.patch.object(markers, "changed_files", return_value=changed):
            return self.run_cmd_no_patch(report, commit)

    def test_a_report_on_the_commit_passes(self) -> None:
        self.assertEqual(self.run_cmd(SHA_B, SHA_B, []), (0, f"SCREENSHOTS-CURRENT sha={SHA_B}"))

    def test_an_older_report_with_a_non_allowlisted_change_is_stale(self) -> None:
        """Guard: red if a CURRENT verdict is returned without checking the report against the commit."""
        self.assertEqual(self.run_cmd(SHA_A, SHA_B, ["app/ui.py"]), (1, f"SCREENSHOTS-STALE sha={SHA_A} commit={SHA_B}"))

    def test_an_older_report_with_only_allowlisted_changes_passes(self) -> None:
        self.assertEqual(self.run_cmd(SHA_A, SHA_B, ["docs/a.md"])[0], 0)

    def test_without_a_commit_the_report_is_not_bound(self) -> None:
        with mock.patch.object(markers, "repo_slug", return_value="o/r"), \
                mock.patch.object(markers, "text_answer", return_value="make shots"), \
                mock.patch.object(markers, "answer", return_value="44"), \
                mock.patch.object(markers, "gh_json", side_effect=lambda path, **_kw: [_report(SHA_A, 0)] if "/issues/" in path else []), \
                mock.patch.object(markers, "order_of_main") as order, \
                mock.patch("sys.stderr"):
            self.assertEqual(markers.cmd_screenshots_current(), 0)
        order.assert_not_called()

    def test_a_current_verdict_with_trailing_text_is_not_bound_to_the_commit(self) -> None:
        """Guard: red if the CURRENT verdict is matched by prefix, so a verdict with a long or suffixed sha is bound as though it were a bare 40-digit sha."""
        for verdict in (f"SCREENSHOTS-CURRENT sha={SHA_A}a", f"SCREENSHOTS-CURRENT sha={SHA_A} extra"):
            err = io.StringIO()
            with self.subTest(verdict=verdict), \
                    mock.patch.object(markers, "repo_slug", return_value="o/r"), \
                    mock.patch.object(markers, "text_answer", return_value="make shots"), \
                    mock.patch.object(markers, "answer", return_value="44"), \
                    mock.patch.object(markers, "gh_json", return_value=[]), \
                    mock.patch.object(markers, "screenshots_verdict", return_value=(verdict, 0)), \
                    mock.patch.object(markers, "order_of_main") as order, \
                    mock.patch("sys.stderr", err):
                self.assertEqual(markers.cmd_screenshots_current(SHA_B), 0)
                order.assert_not_called()
                self.assertEqual(err.getvalue().strip(), verdict)

    def test_a_changed_count_is_still_reported_when_a_commit_is_given(self) -> None:
        err = io.StringIO()
        with mock.patch.object(markers, "repo_slug", return_value="o/r"), \
                mock.patch.object(markers, "text_answer", return_value="make shots"), \
                mock.patch.object(markers, "answer", return_value="44"), \
                mock.patch.object(markers, "gh_json", side_effect=lambda path, **_kw: [_report(SHA_B, 2)] if "/issues/" in path else []), \
                mock.patch("sys.stderr", err):
            self.assertEqual(markers.cmd_screenshots_current(SHA_B), 1)
        self.assertEqual(err.getvalue().strip(), f"SCREENSHOTS-CHANGED 2 sha={SHA_B}")

    def test_main_passes_a_full_sha_through_and_refuses_a_short_one(self) -> None:
        with mock.patch.object(markers, "cmd_screenshots_current", return_value=0) as cmd:
            self.assertEqual(markers.main(["screenshots-current", "--commit", SHA_B]), 0)
        cmd.assert_called_once_with(SHA_B)
        with mock.patch.object(markers, "cmd_screenshots_current", return_value=0) as cmd, mock.patch("sys.stderr"):
            self.assertEqual(markers.main(["screenshots-current", "--commit", "abc"]), 2)
        cmd.assert_not_called()

    def test_main_refuses_a_commit_longer_than_a_full_sha(self) -> None:
        """Guard: red if the `--commit` value is matched by prefix, so a 41-digit value takes the bound branch."""
        for value in (SHA_B + "a", SHA_B + "\n", SHA_B + " x"):
            with self.subTest(value=value), mock.patch.object(markers, "cmd_screenshots_current", return_value=0) as cmd, mock.patch("sys.stderr"):
                self.assertEqual(markers.main(["screenshots-current", "--commit", value]), 2)
                cmd.assert_not_called()

    def test_main_accepts_a_sha_with_digits_and_refuses_other_shapes(self) -> None:
        digits = "0123456789" * 3 + "abcdef" * 1 + "0123"
        with mock.patch.object(markers, "cmd_screenshots_current", return_value=0) as cmd:
            self.assertEqual(markers.main(["screenshots-current", "--commit", digits]), 0)
        cmd.assert_called_once_with(digits)
        for argv in (["screenshots-current", "--commit"], ["screenshots-current", "--other", SHA_B], ["suite-target", "--commit", SHA_B]):
            with mock.patch.object(markers, "cmd_screenshots_current", return_value=0) as cmd, mock.patch("sys.stderr"):
                self.assertEqual(markers.main(argv), 2, argv)
            cmd.assert_not_called()

    def test_a_report_sha_with_digits_is_bound_to_the_commit(self) -> None:
        digit_sha = "1" + "a" * 39
        self.assertEqual(self.run_cmd(digit_sha, SHA_B, ["app/ui.py"]), (1, f"SCREENSHOTS-STALE sha={digit_sha} commit={SHA_B}"))

    def test_the_diff_is_not_taken_for_a_sha_outside_the_history_or_the_clone(self) -> None:
        for report, commit, have in ((SHA_A, "c" * 40, True), ("c" * 40, SHA_B, True), (SHA_A, SHA_B, False)):
            with self.subTest(report=report, commit=commit, have=have), \
                    mock.patch.object(markers, "have", return_value=have), \
                    mock.patch.object(markers, "changed_files") as diff:
                code, out = self.run_cmd_no_patch(report, commit)
                self.assertEqual((code, out), (1, f"SCREENSHOTS-STALE sha={report} commit={commit}"))
                diff.assert_not_called()


class TextAnswer(unittest.TestCase):
    def test_reads_a_string_answer_and_defaults_to_empty(self) -> None:
        with mock.patch.object(markers, "parse_answers", return_value={"k": " v w "}), mock.patch.object(Path, "read_text", return_value=""):
            self.assertEqual(markers.text_answer("k"), "v w")
            self.assertEqual(markers.text_answer("missing"), "")


if __name__ == "__main__":
    unittest.main()
