"""Tests for `check_review_gate.py`'s cross-PR mode (a sub-agent is started for one PR alone).

Split from `test_check_review_gate.py` to keep each test module under the size cap."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402
from test_check_review_gate import REAL_SELF_REVIEW, body  # noqa: E402


class CrossPrReuse(unittest.TestCase):
    """.forge/review-gate.md, "A clean-context review needs a sub-agent that really ran": a Standards or
    Spec sub-agent is started for one PR alone, so an id seen in an earlier PR's Standards or Spec slot fails."""

    SESSION = "https://example.invalid/session"

    def entry(self, ident: str) -> str:
        return f"sub-agent {ident} of {self.SESSION}, build-tier, clean-context -- no findings"

    def pr(self, standards_id: str = "aaa1", spec_id: str = "bbb2", self_id: str | None = None) -> str:
        selfreview = (
            f"sub-agent {self_id} of {self.SESSION}, build-tier, clean-context -- covered all parts"
            if self_id
            else REAL_SELF_REVIEW
        )
        return body(self.entry(standards_id), self.entry(spec_id), selfreview)

    def failures(self, mine: str, earlier: dict[int, str]) -> list[str]:
        return check_review_gate.reused_performer_failures(mine, earlier)

    def test_a_standards_id_reused_as_an_earlier_spec_id_fails_naming_that_pr(self) -> None:
        result = self.failures(self.pr("ccc3", "ddd4"), {7: self.pr("eee5", "ccc3")})
        self.assertEqual(len(result), 1)
        self.assertIn("ccc3", result[0])
        self.assertIn("PR #7", result[0])

    def test_a_spec_id_reused_as_an_earlier_standards_id_fails(self) -> None:
        self.assertEqual(len(self.failures(self.pr("ccc3", "ddd4"), {7: self.pr("ddd4", "eee5")})), 1)

    def test_fresh_ids_pass(self) -> None:
        self.assertEqual(self.failures(self.pr("ccc3", "ddd4"), {7: self.pr("eee5", "fff6")}), [])

    def test_an_id_shared_only_in_self_review_passes(self) -> None:
        self.assertEqual(self.failures(self.pr("ccc3", "ddd4"), {7: self.pr("eee5", "fff6", self_id="ccc3")}), [])
        self.assertEqual(self.failures(self.pr("ccc3", "ddd4", self_id="eee5"), {7: self.pr("eee5", "fff6")}), [])

    def test_a_second_id_in_the_same_slot_is_caught(self) -> None:
        earlier = body(
            f"sub-agent zzz9 of {self.SESSION} and sub-agent ccc3 of {self.SESSION}, build-tier, clean-context -- ok",
            self.entry("fff6"),
            REAL_SELF_REVIEW,
        )
        self.assertEqual(len(self.failures(self.pr("ccc3", "ddd4"), {7: earlier})), 1)

    def test_the_match_ignores_case(self) -> None:
        self.assertEqual(len(self.failures(self.pr("CCC3", "ddd4"), {7: self.pr("eee5", "ccc3")})), 1)

    def test_an_earlier_body_with_no_review_field_contributes_nothing(self) -> None:
        self.assertEqual(self.failures(self.pr("ccc3", "ddd4"), {7: "Before: x\n\nAfter: y"}), [])

    def test_each_earlier_pr_that_shares_an_id_is_reported_in_number_order(self) -> None:
        result = self.failures(self.pr("ccc3", "ddd4"), {9: self.pr("ccc3", "x1y1"), 4: self.pr("z2z2", "ddd4")})
        self.assertEqual([("PR #4" in r, "PR #9" in r) for r in result], [(True, False), (False, True)])

    MANY_IDS = [f"{letter}{letter}1" for letter in "abcdefghijkl"]

    def _entry_naming(self, ids: list[str]) -> str:
        named = " and ".join(f"sub-agent {ident} of {self.SESSION}" for ident in ids)
        return f"{named}, build-tier, clean-context -- ok"

    def test_shared_ids_are_listed_in_sorted_order_whatever_the_hash_seed(self) -> None:
        slots = [("Standards", self._entry_naming(self.MANY_IDS)), ("Spec", self._entry_naming(self.MANY_IDS[::-1]))]
        result = check_review_gate.shared_performer_failures(slots)
        self.assertEqual(len(result), 1)
        self.assertIn(f"({', '.join(sorted(self.MANY_IDS))})", result[0])

    def test_cross_pr_shared_ids_are_listed_in_sorted_order_whatever_the_hash_seed(self) -> None:
        mine = body(self._entry_naming(self.MANY_IDS), self.entry("zzz9"), REAL_SELF_REVIEW)
        earlier = body(self._entry_naming(self.MANY_IDS[::-1]), self.entry("yyy8"), REAL_SELF_REVIEW)
        result = self.failures(mine, {7: earlier})
        self.assertEqual(len(result), 1)
        self.assertIn(f"Review: {', '.join(sorted(self.MANY_IDS))} named", result[0])

    def test_an_id_with_a_hyphen_before_its_first_digit_is_read_whole(self) -> None:
        self.assertEqual(check_review_gate.sub_agent_ids(f"sub-agent ab-cd-1 of {self.SESSION}"), {"ab-cd-1"})

    def test_cited_reviewer_ids_reads_a_superseded_performer_named_in_parens(self) -> None:
        text = "a Standards sub-agent (b2c4d6e8f0a1b2c3) flagged a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"b2c4d6e8f0a1b2c3"})

    def test_cited_reviewer_ids_ignores_a_parenthetical_with_no_review_verb(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (a1b2c3d4), review-tier, clean-context"), set())

    def test_cited_reviewer_ids_matches_the_found_verb(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd) found a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_the_flagged_verb(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd) flagged a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_the_raised_verb(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd) raised a Should"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_the_identified_verb(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd) identified a gap"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_the_ran_verb(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd) ran the guard test"), {"ab12cd"})

    def test_cited_reviewer_ids_is_case_insensitive(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("SUB-AGENT (AB12CD) FOUND a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_lower_cases_the_id(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (AB12cd) found a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_strips_a_trailing_underscore(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd_) found a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_requires_a_digit_in_the_id(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (abcdef) found a stale example"), set())

    def test_cited_reviewer_ids_requires_a_word_boundary_after_the_verb(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd) founded a new team"), set())
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd) ranching nearby"), set())

    def test_cited_reviewer_ids_matches_with_no_parentheses(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent ab12cd found a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_a_backticked_id_with_no_parentheses(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent `ab12cd` found a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_a_backticked_id_in_parentheses(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (`ab12cd`) found a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_a_tier_inside_parentheses(self) -> None:
        self.assertEqual(
            check_review_gate.cited_reviewer_ids("sub-agent (ab12cd, build-tier) found a stale example"), {"ab12cd"}
        )

    def test_cited_reviewer_ids_matches_had_found(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd) had found a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_the_reported_verb(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd) reported a gap"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_the_caught_verb(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("sub-agent (ab12cd) caught a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_the_passive_form(self) -> None:
        text = "a stale example flagged by a superseded Standards sub-agent (ab12cd)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_matches_the_one_word_spelling(self) -> None:
        self.assertEqual(check_review_gate.cited_reviewer_ids("subagent (ab12cd) found a stale example"), {"ab12cd"})

    def test_cited_reviewer_ids_matches_the_one_word_spelling_in_the_passive_form(self) -> None:
        """Guard: red if the passive regex's `sub-?agent` loses its optional hyphen, so the passive
        form only reads the hyphenated "sub-agent" spelling."""
        text = "a stale example flagged by a superseded Standards subagent (ab12cd)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_matches_the_passive_form_with_no_parentheses(self) -> None:
        """Guard: red if the passive regex's `\\(?` is made mandatory, so an unparenthesised id after
        the passive "sub-agent" is missed."""
        text = "a stale example flagged by a superseded Standards sub-agent ab12cd"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_lower_cases_and_strips_a_passive_id(self) -> None:
        """Guard: red if the passive branch's id is read without the same `.lower().rstrip("_")`
        normalisation the active branch gets, so an upper-cased or underscore-trailed passive id is
        kept as found instead of folded to the active branch's own id."""
        text = "a stale example flagged by a superseded Standards sub-agent (AB12CD_)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_tier_note_does_not_swallow_a_stray_closing_paren(self) -> None:
        """Guard: red if the tier note's `[^()]` character class is widened to allow a literal paren,
        so a stray `)` inside the tier-note text (not the id's own closing paren) is consumed instead
        of stopping the match there -- this text has no real match either way, since the words after
        the stray `)` don't form a verb straight after the id, but a widened class wrongly finds one."""
        text = "sub-agent (ab12cd, build) tier) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_tier_note_has_a_forty_character_bound(self) -> None:
        """Guard: red if the tier note's `{0,40}` length bound is widened, so a tier note longer than
        40 characters is still accepted instead of failing the match."""
        text = f"sub-agent (ab12cd, {'x' * 45}) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_tier_note_allows_space_before_its_comma(self) -> None:
        """Guard: red if the `\\s*` before the tier note's comma is dropped, so a space between the id
        and the comma (e.g. "ab12cd , build-tier") is no longer accepted."""
        text = "sub-agent (ab12cd , build-tier) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_had_found_requires_at_least_one_space(self) -> None:
        """Guard: red if `had\\s+` loses its `+` (becomes `had\\s*`), so "hadfound" with no space is
        wrongly accepted as the "had found" shape."""
        text = "sub-agent (ab12cd) hadfound a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_had_found_requires_the_plus_quantifier(self) -> None:
        """Guard: red if `had\\s+` loses its `+` for a bare `\\s` (exactly one space), so two spaces
        between "had" and the verb -- which `\\s+` still accepts -- are wrongly rejected."""
        text = "sub-agent (ab12cd) had  found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_tier_note_allows_space_after_its_comma(self) -> None:
        """Guard: red if the `\\s*` after the tier note's comma is dropped, so the comma's own leading
        whitespace counts against the tier note's forty-character bound instead of being free, pushing
        a forty-character tier note separated from the comma by whitespace past that bound."""
        text = f"sub-agent (ab12cd,     {'x' * 40}) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_requires_an_alphanumeric_first_character(self) -> None:
        """Guard: red if the id's first-character class widens from `[A-Za-z0-9]` to `[\\w.-]`, so an
        id starting with a hyphen (e.g. "-ab12cd") is wrongly accepted."""
        text = "sub-agent (-ab12cd) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_has_a_sixty_three_character_bound(self) -> None:
        """Guard: red if the id's length bound widens past `{1,63}`, so a 65-character id is wrongly
        accepted instead of being rejected for exceeding the bound. The digit sits at the id's start
        (not its end) so the lookahead's own digit search, satisfied immediately, never masks this
        bound: a digit placed past the lookahead's reach would reject the id before the length bound
        is even tested, as happened when this test used a 65-character id with its only digit last."""
        text = f"sub-agent (1{'a' * 64}) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_accepts_the_sixty_four_character_boundary(self) -> None:
        """Guard: red if the id's length bound narrows below `{1,63}` (e.g. to `{1,62}`), so a
        64-character id -- exactly at the capture group's own max (`[A-Za-z0-9]` plus `{1,63}`) --
        is wrongly rejected instead of accepted."""
        text = f"sub-agent (1{'a' * 63}) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {f"1{'a' * 63}"})

    def test_cited_reviewer_ids_allows_zero_space_before_the_open_paren(self) -> None:
        """Guard: red if the `\\s*` before the optional open parenthesis is tightened to `\\s+`, so
        "sub-agent(ab12cd)" with no space before the parenthesis is wrongly rejected."""
        text = "sub-agent(ab12cd) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_allows_two_spaces_after_the_close_paren(self) -> None:
        """Guard: red if the `\\s+` after the closing parenthesis loses its `+` for a bare `\\s`, so
        two spaces between the parenthesis and the verb are wrongly rejected."""
        text = "sub-agent (ab12cd)  found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_allows_space_after_the_open_paren(self) -> None:
        """Guard: red if the active regex's `\\(?\\s*` before the id loses its `\\s*`, so a space
        right after the opening parenthesis (e.g. "sub-agent ( ab12cd)") is wrongly rejected."""
        text = "sub-agent ( ab12cd) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_requires_a_space_after_the_close_paren(self) -> None:
        """Guard: red if the `\\s+` after the closing parenthesis is loosened to `\\s*`, so zero
        spaces between the parenthesis and the verb (e.g. "(ab12cd)found") are wrongly accepted."""
        text = "sub-agent (ab12cd)found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_requires_at_least_two_characters(self) -> None:
        """Guard: red if the id core's `{1,63}` widens to `{0,63}`, so a one-character id (e.g.
        "1") is wrongly accepted instead of needing a second character."""
        text = "sub-agent (1) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_leading_wrapper_allows_an_underscore(self) -> None:
        """Guard: red if the id core's leading wrapper loses its underscore option (narrows from
        `` [`*_]{0,2} `` to `` [`*]{0,2} ``), so an id wrapped in underscores (e.g. "_ab12cd_") is
        no longer read as wrapped and so fails to match."""
        text = "sub-agent _ab12cd_ found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_passive_form_is_case_insensitive(self) -> None:
        """Guard: red if the passive regex's `re.IGNORECASE` flag is dropped, so the passive form
        only matches the exact-case "found"/"by"/"sub-agent" spelling."""
        text = "Found BY a superseded Standards SUB-AGENT (AB12CD)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_passive_form_allows_space_after_the_open_paren(self) -> None:
        """Guard: red if the passive regex's `\\(?\\s*` before the id loses its `\\s*`, so a space
        right after the opening parenthesis in the passive form is wrongly rejected."""
        text = "a stale example found by a superseded Standards sub-agent ( ab12cd)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_passive_form_requires_the_word_by(self) -> None:
        """Guard: red if the passive regex's literal `by` is dropped (narrowing `\\s+by\\s+` to
        `\\s+`), so a passive sentence crediting the sub-agent without saying "by" (e.g. "found in
        review a sub-agent (ab12cd)") is wrongly accepted."""
        text = "found in review a sub-agent (ab12cd)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_passive_form_has_a_sixty_character_gap_bound(self) -> None:
        """Guard: red if the passive regex's gap bound `{0,60}?` loses its upper bound (widens to
        `*?`), so a gap between "by" and "sub-agent" longer than sixty characters is wrongly
        accepted."""
        text = f"a stale example flagged by {'x ' * 40}sub-agent (ab12cd)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_passive_form_gap_excludes_punctuation(self) -> None:
        """Guard: red if the passive regex's gap character class `[\\w\\s]` widens to `.`, so
        punctuation in the gap between "by" and "sub-agent" (e.g. a parenthetical) is wrongly
        accepted."""
        text = "found by a (Spec), sub-agent (ab12cd)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_passive_form_allows_more_than_one_space_around_by(self) -> None:
        """Guard: red if either `\\s+` around "by" narrows to a single literal space, so two spaces
        between the verb and "by" are wrongly rejected."""
        text = "a stale example found  by  a superseded Standards sub-agent (ab12cd)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_passive_form_allows_zero_space_before_the_open_paren(self) -> None:
        """Guard: red if the passive regex's `\\s*` before the optional open parenthesis is
        tightened to `\\s+`, so "sub-agent(ab12cd)" with no space before the parenthesis in the
        passive form is wrongly rejected. Not one of the report's ten named rows, but the same
        shape as the active form's own zero-space test, found by enumerating every rule in both
        regexes rather than only the ones the report named."""
        text = "a stale example flagged by a superseded Standards sub-agent(ab12cd)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_ignores_a_performer_slot_followed_by_unrelated_prose(self) -> None:
        text = (
            "Standards: sub-agent `ab12cd` of this thread, build-tier (Sonnet 5), "
            "clean-context — found no issues"
        )
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), set())

    def test_cited_reviewer_ids_core_id_class_includes_a_period(self) -> None:
        """Guard: red if the id core's character class `[\\w.-]` drops its period, so a period
        inside the id (e.g. "ab.12cd") is wrongly rejected."""
        text = "sub-agent (ab.12cd) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab.12cd"})

    def test_cited_reviewer_ids_core_id_class_includes_a_hyphen(self) -> None:
        """Guard: red if the id core's character class `[\\w.-]` drops its hyphen, so a hyphen
        inside the id (e.g. "ab-12cd") is wrongly rejected."""
        text = "sub-agent (ab-12cd) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab-12cd"})

    def test_cited_reviewer_ids_lookahead_class_includes_a_period(self) -> None:
        """Guard: red if the lookahead's character class `[\\w.-]` drops its period, so an id whose
        only digit sits past a period (e.g. "ab.cd1") is wrongly rejected: the lookahead can no
        longer see past the period to find the digit."""
        text = "sub-agent (ab.cd1) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab.cd1"})

    def test_cited_reviewer_ids_lookahead_class_includes_a_hyphen(self) -> None:
        """Guard: red if the lookahead's character class `[\\w.-]` drops its hyphen, so an id whose
        only digit sits past a hyphen (e.g. "ab-cd1") is wrongly rejected."""
        text = "sub-agent (ab-cd1) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab-cd1"})

    def test_cited_reviewer_ids_lookahead_has_a_sixty_three_character_reach(self) -> None:
        """Guard: red if the lookahead's `{0,63}` reach narrows (e.g. to `{0,5}`), so an id whose
        only digit sits past that narrowed reach (e.g. "abcdefgh1", the digit at position nine) is
        wrongly rejected."""
        text = "sub-agent (abcdefgh1) found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"abcdefgh1"})

    def test_cited_reviewer_ids_matches_a_double_asterisk_wrapped_id(self) -> None:
        """Guard: red if the leading or trailing wrapper's `{0,2}` bound narrows to `{0,1}`, or
        either wrapper's class drops its asterisk, so a double-asterisk-wrapped id (markdown bold,
        e.g. "**ab12cd**") is wrongly rejected -- all four mutants break on this one witness, since
        each leaves one wrapper asterisk unconsumed and the id core cannot swallow it."""
        text = "sub-agent **ab12cd** found a stale example"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_passive_form_gap_is_lazy_not_greedy(self) -> None:
        """Guard: red if the passive regex's gap quantifier `{0,60}?` loses its laziness (becomes
        greedy `{0,60}`), so with two "sub-agent" mentions in the text the gap swallows the nearer
        one and the regex credits the farther, wrong, id."""
        text = "a gap found by subagent ab12cd sub-agent cd34ef"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_passive_form_gap_class_includes_any_whitespace(self) -> None:
        """Guard: red if the passive regex's gap character class `[\\w\\s]` narrows to `[\\w ]`
        (only a literal space), so a tab character inside the gap between "by" and "sub-agent" is
        wrongly rejected."""
        text = "a gap found by a\tStandards sub-agent (ab12cd)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_cited_reviewer_ids_passive_form_gap_class_includes_digits_and_uppercase(self) -> None:
        """Guard: red if the passive regex's gap character class `[\\w\\s]` narrows to `[a-z\\s]`,
        so a digit or uppercase letter inside the gap between "by" and "sub-agent" (e.g. "run 2") is
        wrongly rejected."""
        text = "a gap found by run 2 sub-agent (ab12cd)"
        self.assertEqual(check_review_gate.cited_reviewer_ids(text), {"ab12cd"})

    def test_review_entries_reads_the_last_line_starting_field(self) -> None:
        quoted = "Review: Standards: quoted. Spec: quoted. Self-review: quoted.\n\n"
        real = self.pr("ccc3", "ddd4")
        entries = check_review_gate.review_entries(quoted + real)
        self.assertIsNotNone(entries)
        self.assertIn("ccc3", entries[0])

    def _run_cli(self, mine: str, earlier: dict[str, str]) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "mine.txt").write_text(mine, encoding="utf-8")
            directory = root / "earlier"
            directory.mkdir()
            for name, text in earlier.items():
                (directory / name).write_text(text, encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = check_review_gate.main(["--cross-pr", str(root / "mine.txt"), str(directory)])
            return code, err.getvalue()

    def test_cli_exits_1_on_reuse_and_0_when_fresh(self) -> None:
        code, err = self._run_cli(self.pr("ccc3", "ddd4"), {"7.body": self.pr("ccc3", "eee5")})
        self.assertEqual(code, 1)
        self.assertIn("PR #7", err)
        self.assertEqual(self._run_cli(self.pr("ccc3", "ddd4"), {"7.body": self.pr("eee5", "fff6")})[0], 0)

    def test_cli_ignores_non_body_files_and_passes_an_empty_directory(self) -> None:
        self.assertEqual(self._run_cli(self.pr("ccc3", "ddd4"), {"notes.txt": self.pr("ccc3", "ddd4")})[0], 0)
        self.assertEqual(self._run_cli(self.pr("ccc3", "ddd4"), {})[0], 0)

    def test_cli_exits_2_on_a_non_numeric_body_name(self) -> None:
        code, err = self._run_cli(self.pr(), {"abc.body": self.pr()})
        self.assertEqual(code, 2)
        self.assertIn("earlier-PR file name must be <pr number>.body: 'abc.body'", err)

    def test_an_id_only_mentioned_in_the_findings_text_is_not_a_performer(self) -> None:
        earlier = body(
            f"sub-agent eee5 of {self.SESSION}, build-tier, clean-context -- agreed with sub-agent ccc3 of {self.SESSION}",
            f"sub-agent fff6 of {self.SESSION}, build-tier, clean-context -- no findings; sub-agent ccc3 of {self.SESSION} said so",
            REAL_SELF_REVIEW,
        )
        self.assertEqual(check_review_gate.axis_ids(earlier), {"eee5", "fff6"})
        self.assertEqual(self.failures(self.pr("ccc3", "ddd4"), {7: earlier}), [])

    def test_cli_exits_2_on_a_wrong_argument_count(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check_review_gate.main(["--cross-pr", "only-one"]), 2)

    def test_cli_exits_1_when_an_input_is_unreadable(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(check_review_gate.main(["--cross-pr", "/nonexistent/body", "/nonexistent/dir"]), 1)
        self.assertIn("failing closed", err.getvalue())

    def test_a_started_but_incomplete_review_field_has_no_entries(self) -> None:
        self.assertIsNone(check_review_gate.review_entries("Review: Standards: only this"))
        self.assertEqual(check_review_gate.axis_ids("Review: Standards: only this"), set())


class LocalSessionPerformer(unittest.TestCase):
    """`.forge/review-gate.md`, "A review record names its performer's real tier": a performer's
    `<session>` is the harness's link where it gives one, else `local session <session id>`, a
    token the harness itself reports; the check reads the sub-agent id, tier and model, never the
    session, so both forms are graded alike."""

    SHAPED_LOCAL_SELF = (
        "local session s9t8u7v6, build-tier, builder's own -- 1 guards: neutered each rule, all red; "
        "2 dependents: grepped the one caller, checked; 3 old behaviour: n/a, no default changed; "
        "4 class: n/a, not a fix; 5 reuse: the existing helper reused; "
        "triggers met: none; not triggered: the rest."
    )

    def pr(self, standards_id: str = "a1b2c3d4", spec_id: str = "e5f6a7b8") -> str:
        return body(
            f"sub-agent {standards_id} of local session 7f3e9c2a-1b4d, review-tier, Opus 5.5, "
            f"clean-context -- no findings",
            f"sub-agent {spec_id} of local session 4c5d6e7f, review-tier, Opus 5.5, "
            f"clean-context -- no findings",
            self.SHAPED_LOCAL_SELF,
        )

    def test_local_session_axes_pass(self) -> None:
        """Guard: red if the generic `of <session>` reading narrows back to a session-link-only shape.
        check() alone can't tell: it passes an id-less record just as readily, so the assertion below
        pins the actual ids axis_ids() reads from the local-session performer slots."""
        tier_models = check_review_gate.load_tier_models(check_review_gate.DEFAULT_MODEL_TIERS)
        pr = self.pr()
        self.assertEqual(
            check_review_gate.check(pr, paths=["scripts/x.py"], tier_models=tier_models, today=date(2026, 12, 14)),
            [],
        )
        self.assertEqual(check_review_gate.axis_ids(pr), {"a1b2c3d4", "e5f6a7b8"})

    def test_session_id_is_not_read_as_a_sub_agent_id(self) -> None:
        slot = "sub-agent a1b2c3d4 of local session 7f3e9c2a-1b4d, review-tier, Opus 5.5, clean-context"
        self.assertEqual(check_review_gate.sub_agent_ids(slot), {"a1b2c3d4"})

    def test_one_local_session_id_on_two_axes_fails(self) -> None:
        standards = "sub-agent zzz9 of local session 7f3e9c2a-1b4d, review-tier, Opus 5.5, clean-context"
        spec = "sub-agent zzz9 of local session 4c5d6e7f, review-tier, Opus 5.5, clean-context"
        failures = check_review_gate.shared_performer_failures([("Standards", standards), ("Spec", spec)])
        self.assertEqual(len(failures), 1)
        self.assertIn("zzz9", failures[0])

    def test_local_session_id_reused_across_prs_fails(self) -> None:
        earlier = {7: self.pr("a1b2c3d4", "x1y1x1y1")}
        failures = check_review_gate.reused_performer_failures(self.pr("a1b2c3d4", "e5f6a7b8"), earlier)
        self.assertEqual(len(failures), 1)
        self.assertIn("a1b2c3d4", failures[0])
        self.assertIn("PR #7", failures[0])

    def test_local_session_entry_without_tier_fails(self) -> None:
        text = "sub-agent a1b2c3d4 of local session 7f3e9c2a-1b4d, Opus 5.5, clean-context -- no findings"
        tier_models = check_review_gate.load_tier_models(check_review_gate.DEFAULT_MODEL_TIERS)
        self.assertIsNotNone(check_review_gate.tier_failure("Standards", text, tier_models))


if __name__ == "__main__":
    unittest.main()
