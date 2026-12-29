"""Guard tests for check_review_gate.py, run standalone: python3 scripts/test_check_review_gate.py"""

from __future__ import annotations

import contextlib
import io
import re
import sys
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402
from jinja_paths import render_pr_template  # noqa: E402
import tempfile  # noqa: E402

REAL_STANDARDS = "clean sub-agent, build-tier -- no findings"
REAL_SPEC = "clean sub-agent, build-tier -- matches issue #1, no findings"
REAL_SELF_REVIEW = "build-tier (builder's own) -- covered all parts; no findings"
LIGHT_NA = "n/a (light gate: prose-only doc edit)"

# Tests that predate the Self-review shape rule use free-prose entries, so they run on a date
# before its switch-on; the shape tests below pass `today` explicitly.
BEFORE_SHAPE_SWITCH_ON = date(2026, 11, 1)


def setUpModule() -> None:
    patcher = mock.patch.object(check_review_gate, "_today", return_value=BEFORE_SHAPE_SWITCH_ON)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)
    # These tests drive `main()` for the Review: field; the template-field check has its own file,
    # so here the default PR template holds only the Review: line.
    tmp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(tmp.cleanup)
    review_only = Path(tmp.name) / "pull_request_template.md"
    review_only.write_text("Review: Standards: <a> Spec: <b> Self-review: <c>\n", encoding="utf-8")
    template_patcher = mock.patch.object(check_review_gate, "DEFAULT_PR_TEMPLATE", review_only)
    template_patcher.start()
    unittest.addModuleCleanup(template_patcher.stop)


def body(standards: str, spec: str, selfreview: str) -> str:
    return (
        "Before: x\n\nAfter: y\n\nTicket: Closes #1\n\n"
        f"Review: Standards: {standards}. Spec: {spec}. Self-review: {selfreview}."
    )


class FullGateRealEntries(unittest.TestCase):
    def test_real_entries_on_code_change_pass(self) -> None:
        failures = check_review_gate.check(
            body(REAL_STANDARDS, REAL_SPEC, REAL_SELF_REVIEW), ["scripts/thing.py"]
        )
        self.assertEqual(failures, [])

    def test_missing_review_field_fails(self) -> None:
        failures = check_review_gate.check("Before: x\n\nAfter: y\n", ["scripts/thing.py"])
        self.assertEqual(len(failures), 1)
        self.assertIn("Review: field missing", failures[0])

    def test_placeholder_standards_fails(self) -> None:
        failures = check_review_gate.check(
            body("<performer, tier[, model]>", REAL_SPEC, REAL_SELF_REVIEW), ["scripts/thing.py"]
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("Standards", failures[0])

    def test_placeholder_spec_fails(self) -> None:
        failures = check_review_gate.check(
            body(REAL_STANDARDS, "<same, against the design doc slice>", REAL_SELF_REVIEW), ["scripts/thing.py"]
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("Spec", failures[0])

    def test_placeholder_self_review_fails(self) -> None:
        failures = check_review_gate.check(
            body(REAL_STANDARDS, REAL_SPEC, "<parts covered; found/addressed>"), ["scripts/thing.py"]
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("Self-review", failures[0])

    def test_empty_entries_fail(self) -> None:
        failures = check_review_gate.check(body("", "", ""), ["scripts/thing.py"])
        self.assertEqual(len(failures), 3)


class BuildersOwnAxisFails(unittest.TestCase):
    """An axis the builder reviewed itself never clears the full gate."""

    def test_builders_own_standards_fails(self) -> None:
        failures = check_review_gate.check(
            body("builder's own, no sub-agent tool available", REAL_SPEC, REAL_SELF_REVIEW),
            ["scripts/thing.py"],
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("Standards", failures[0])

    def test_no_sub_agent_tool_spec_fails(self) -> None:
        failures = check_review_gate.check(
            body(REAL_STANDARDS, "reviewed inline, no sub-agent tool", REAL_SELF_REVIEW),
            ["scripts/thing.py"],
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("Spec", failures[0])

    def test_negated_phrase_fails_closed(self) -> None:
        failures = check_review_gate.check(
            body("clean-context sub-agent, not the builder's own", REAL_SPEC, REAL_SELF_REVIEW),
            ["scripts/thing.py"],
        )
        self.assertEqual(len(failures), 1)

    def test_builders_own_self_review_still_passes(self) -> None:
        failures = check_review_gate.check(
            body(REAL_STANDARDS, REAL_SPEC, "builder's own, build-tier — five-item core, nothing found"),
            ["scripts/thing.py"],
        )
        self.assertEqual(failures, [])


class AxisMustRecordACleanContextReview(unittest.TestCase):
    """.forge/review-gate.md, "A builder with no sub-agent tool asks its parent for the
    review": an axis that is real content but still waiting for its reviewer, or
    reviewed only in chat, carries no clean-context marker and must not clear the
    full gate either."""

    def test_awaiting_standards_fails(self) -> None:
        failures = check_review_gate.check(
            body("awaiting independent review, requested from the parent build thread", REAL_SPEC, REAL_SELF_REVIEW),
            ["scripts/thing.py"],
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("Standards", failures[0])

    def test_awaiting_with_clean_context_wording_still_fails(self) -> None:
        """AWAITING_RE has to do its own work: this entry already contains `clean-context`,
        so only the `awaiting` clause, not CLEAN_CONTEXT_RE, is what catches it."""
        failures = check_review_gate.check(
            body("awaiting clean-context sign-off from whoever starts the reviewers", REAL_SPEC, REAL_SELF_REVIEW),
            ["scripts/thing.py"],
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("Standards", failures[0])

    def test_reviewed_in_chat_only_spec_fails(self) -> None:
        failures = check_review_gate.check(
            body(REAL_STANDARDS, "independent review could not run, left unmerged", REAL_SELF_REVIEW),
            ["scripts/thing.py"],
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("Spec", failures[0])

    def test_real_entry_with_no_context_marker_fails(self) -> None:
        failures = check_review_gate.check(
            body("sub-agent abc of https://example.invalid/session, build-tier -- no findings", REAL_SPEC, REAL_SELF_REVIEW),
            ["scripts/thing.py"],
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("Standards", failures[0])

    def test_parent_started_review_with_clean_context_passes(self) -> None:
        failures = check_review_gate.check(
            body(
                "sub-agent a1 of https://example.invalid/session, started by the parent on the builder's "
                "request, build-tier, clean-context -- no findings",
                REAL_SPEC,
                REAL_SELF_REVIEW,
            ),
            ["scripts/thing.py"],
        )
        self.assertEqual(failures, [])

    def test_light_gate_na_entry_still_passes_with_no_clean_context_text(self) -> None:
        failures = check_review_gate.check(
            body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW), ["docs/design/a.md"]
        )
        self.assertEqual(failures, [])


class NegatedCleanContextClaimFails(unittest.TestCase):
    """An entry that admits no clean-context review ran must not clear the full gate because it
    spells the phrase: the negation within four words, in the same clause, denies it."""

    PERFORMER = "sub-agent a1 of https://example.invalid/session, build-tier"

    def _standards(self, entry: str) -> list[str]:
        return check_review_gate.check(body(entry, REAL_SPEC, REAL_SELF_REVIEW), ["scripts/thing.py"])

    def test_a_negation_before_the_phrase_fails(self) -> None:
        for entry in (
            "no clean-context reviewer could be started, done in the main thread",
            "reviewed without a clean-context sub-agent",
            "never ran a clean context pass",
            "couldn't get a clean-context review",
            "unable to start a clean sub-agent",
        ):
            with self.subTest(entry=entry):
                failures = self._standards(entry)
                self.assertEqual(len(failures), 1, failures)
                self.assertIn("denies a clean-context review", failures[0])

    def test_each_negation_word_denies_the_phrase_on_its_own(self) -> None:
        for word in ("no", "not", "without", "never", "non", "nor", "neither", "cannot", "unable", "lacking"):
            with self.subTest(word=word):
                self.assertTrue(check_review_gate.denies_clean_context(f"{word} clean-context reviewer"))
                failures = self._standards(f"reviewed in the main thread, build-tier, {word} clean-context reviewer")
                self.assertEqual(len(failures), 1, failures)
                self.assertIn("denies a clean-context review", failures[0])

    def test_the_negation_word_set_is_the_one_the_per_word_test_covers(self) -> None:
        """Pins the set so a member cannot be dropped and leave the per-word loop above green."""
        self.assertEqual(
            check_review_gate.NEGATION_WORDS,
            {"no", "not", "without", "never", "non", "nor", "neither", "cannot", "unable", "lacking"},
        )

    def test_an_upper_case_negation_denies_the_phrase(self) -> None:
        for text in ("NO clean-context reviewer", "Cannot start a clean sub-agent", "Never ran clean context"):
            with self.subTest(text=text):
                self.assertTrue(check_review_gate.denies_clean_context(text))

    def test_a_curly_apostrophe_contraction_denies_the_phrase(self) -> None:
        self.assertTrue(check_review_gate.denies_clean_context("couldn\u2019t get a clean-context review"))
        self.assertTrue(check_review_gate.denies_clean_context("couldn't get a clean-context review"))
        failures = self._standards("done in the main thread, build-tier, wasn\u2019t a clean-context review")
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("denies a clean-context review", failures[0])

    def test_every_phrase_match_is_checked_not_only_the_first(self) -> None:
        text = "clean-context review ran and then was not clean-context"
        self.assertTrue(check_review_gate.denies_clean_context(text))
        self.assertFalse(check_review_gate.denies_clean_context("clean-context review ran and then was clean-context"))

    def test_a_negated_findings_count_earlier_in_the_entry_does_not_deny_the_claim(self) -> None:
        self.assertEqual(self._standards(f"{self.PERFORMER}, clean-context -- no blockers left; clean-context rerun agreed"), [])

    def test_a_negation_more_than_four_words_before_the_phrase_does_not_deny_it(self) -> None:
        self.assertEqual(self._standards(f"{self.PERFORMER}, clean-context -- no issue was raised in the clean-context rerun"), [])

    def test_each_clause_break_ends_the_clause(self) -> None:
        """Every member of CLAUSE_BREAK_RE separates a negated findings count from a later
        clean-context claim; without the break the negation is within the four-word window."""
        self.assertTrue(check_review_gate.denies_clean_context("no blockers clean-context rerun agreed"))
        for name, mark in (
            ("full stop", "."), ("comma", ","), ("exclamation", "!"), ("question", "?"),
            ("open paren", "("), ("close paren", ")"), ("open bracket", "["), ("close bracket", "]"),
            ("semicolon", ";"), ("colon", ":"), ("newline", "\n"), ("en dash", "\u2013"), ("em dash", "\u2014"), ("double hyphen", "--"),
        ):
            with self.subTest(mark=name):
                self.assertFalse(check_review_gate.denies_clean_context(f"no{mark}clean-context rerun agreed"))

    def test_a_spaced_hyphen_ends_the_clause(self) -> None:
        self.assertFalse(check_review_gate.denies_clean_context("no blockers left - clean-context rerun agreed"))

    def test_the_window_is_exactly_four_words(self) -> None:
        self.assertTrue(check_review_gate.denies_clean_context("no one raised issues clean-context"))
        self.assertFalse(check_review_gate.denies_clean_context("no one raised any issues clean-context"))

    def test_findings_prose_after_a_recorded_sub_agent_id_is_not_a_denial(self) -> None:
        self.assertEqual(self._standards(f"{self.PERFORMER}, clean-context -- nothing found, no clean-context concerns"), [])


class CleanContextEntryNamesItsPerformer(unittest.TestCase):
    """.forge/review-gate.md, "A clean-context review needs a sub-agent that really ran": from the switch-on
    date a clean-context entry names `sub-agent <id> of <session>` in its performer slot."""

    ON = check_review_gate.CLEAN_CONTEXT_IDENTITY_REQUIRED_FROM
    NAMED = "sub-agent a1b2c3 of this thread, build-tier, clean-context -- no findings"
    BARE = "reviewer, build-tier, clean-context -- no findings"
    FORGED = "reviewer, build-tier, clean-context -- the sub-agent a1b2c3 of the pool found nothing"

    def run_check(self, standards: str, spec: str, today: date, paths: list[str] | None = None) -> list[str]:
        failures = check_review_gate.check(body(standards, spec, REAL_SELF_REVIEW), paths or ["scripts/thing.py"], today=today)
        # Later switch-on dates (Self-review shape and the like) are not this rule's business.
        return [f for f in failures if "performer as `sub-agent <id> of <session>`" in f]

    def test_a_bare_clean_context_entry_passes_before_the_switch_on_date(self) -> None:
        self.assertEqual(self.run_check(self.BARE, self.BARE, self.ON - timedelta(days=1)), [])

    def test_a_bare_clean_context_entry_fails_from_the_switch_on_date(self) -> None:
        failures = self.run_check(self.BARE, self.NAMED, self.ON)
        self.assertEqual(len(failures), 1)
        self.assertIn("Standards", failures[0])
        self.assertIn("sub-agent <id> of <session>", failures[0])

    def test_each_axis_is_checked(self) -> None:
        failures = self.run_check(self.NAMED, self.BARE, self.ON)
        self.assertEqual(len(failures), 1)
        self.assertIn("Spec", failures[0])

    def test_a_named_performer_passes_whatever_the_session_part_says(self) -> None:
        for named in (
            self.NAMED,
            "sub-agent a1b2c3 of https://example.test/s/1, build-tier, clean-context -- no findings",
            "sub-agent a1b2c3 of local session 42, build-tier, clean-context -- no findings",
        ):
            with self.subTest(named=named):
                self.assertEqual(self.run_check(named, named.replace("a1b2c3", "d4e5f6"), self.ON), [])

    def test_a_sub_agent_sentence_in_the_findings_is_not_the_performer(self) -> None:
        failures = self.run_check(self.FORGED, self.NAMED, self.ON)
        self.assertEqual(len(failures), 1)
        self.assertIn("Standards", failures[0])

    def test_a_resumed_entry_on_a_lane_pr_is_held_to_the_lane_rules_not_this_one(self) -> None:
        resumed = "reviewer, build-tier, resumed -- no findings"
        lane_body = f"Lane: small-fix of #{12}\n\n" + body(resumed, resumed, REAL_SELF_REVIEW)
        failures = check_review_gate.check(lane_body, ["scripts/thing.py"], today=self.ON)
        self.assertEqual([f for f in failures if "performer as `sub-agent <id> of <session>`" in f], [])

    def test_resumed_without_a_lane_field_does_not_excuse_a_missing_performer(self) -> None:
        resumed = "reviewer, build-tier, clean-context, resumed -- no findings"
        failures = check_review_gate.check(body(resumed, resumed, REAL_SELF_REVIEW), ["scripts/thing.py"], today=self.ON)
        self.assertEqual(len([f for f in failures if "performer as `sub-agent <id> of <session>`" in f]), 2)

    def test_a_lane_pr_still_needs_a_performer_on_an_entry_that_is_not_resumed(self) -> None:
        lane_body = f"Lane: small-fix of #{12}\n\n" + body(self.BARE, self.BARE, REAL_SELF_REVIEW)
        failures = check_review_gate.check(lane_body, ["scripts/thing.py"], today=self.ON)
        self.assertEqual(len([f for f in failures if "performer as `sub-agent <id> of <session>`" in f]), 2)

    def test_the_switch_on_date_is_pinned(self) -> None:
        self.assertEqual(self.ON, date(2026, 12, 27))

    def test_a_light_gate_na_entry_needs_no_performer(self) -> None:
        self.assertEqual(self.run_check(LIGHT_NA, LIGHT_NA, self.ON, ["docs/guide.md"]), [])


class AwaitingWordsAnywhereInTheEntryFail(unittest.TestCase):
    """AWAITING_RE finds the words anywhere in an entry, not only as its first word, unless the
    entry's performer slot names a sub-agent by id."""

    def _standards(self, entry: str) -> list[str]:
        return check_review_gate.check(body(entry, REAL_SPEC, REAL_SELF_REVIEW), ["scripts/thing.py"])

    def test_each_form_of_the_waiting_words_fails_in_any_position(self) -> None:
        for entry in (
            "awaiting the reviewer pass that the coordinator starts",
            "not yet run; clean-context review queued",
            "reviewer yet to run; clean-context sub-agent requested",
            "the clean-context pass is yet to be run",
            "NOT YET RUN: clean-context review is queued",
        ):
            with self.subTest(entry=entry):
                failures = self._standards(entry)
                self.assertEqual(len(failures), 1, failures)
                self.assertIn("doesn't record a clean-context review that has run", failures[0])

    def test_awaiting_alone_fails_when_the_entry_otherwise_looks_complete(self) -> None:
        """A tier and the clean-context phrase are both present, so only the `awaiting` alternative
        of AWAITING_RE can produce the waiting-words failure."""
        failures = self._standards("awaiting clean-context sign-off from the parent thread, build-tier")
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("doesn't record a clean-context review that has run", failures[0])

    def test_each_waiting_alternative_fails_with_a_tier_and_the_phrase_present(self) -> None:
        for entry in (
            "build-tier, clean-context review awaiting",
            "build-tier, clean-context review not yet run",
            "build-tier, clean-context review yet to run",
            "build-tier, clean-context review yet to be run",
        ):
            with self.subTest(entry=entry):
                failures = self._standards(entry)
                self.assertEqual(len(failures), 1, failures)
                self.assertIn("doesn't record a clean-context review that has run", failures[0])

    def test_the_words_in_the_findings_of_a_recorded_sub_agent_do_not_trip_it(self) -> None:
        entry = (
            "sub-agent a1 of https://example.invalid/session, build-tier, clean-context -- "
            "the earlier note said awaiting review; it has since run, no findings"
        )
        self.assertEqual(self._standards(entry), [])


class LightGateOnNonDocFails(unittest.TestCase):
    """Light gate claimed on a non-`.md` config file -- never eligible."""

    def test_light_gate_on_config_file_fails(self) -> None:
        failures = check_review_gate.check(
            body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW), [".copier-answers.yml"]
        )
        self.assertEqual(len(failures), 2)
        for failure in failures:
            self.assertIn("not a prose-only doc", failure)
            self.assertIn(".copier-answers.yml", failure)

    def test_light_gate_on_code_file_fails(self) -> None:
        failures = check_review_gate.check(body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW), ["backend/app.py"])
        self.assertEqual(len(failures), 2)

    def test_light_gate_on_rule_bearing_md_fails(self) -> None:
        for path in (
            "CLAUDE.md",
            "docs/principles.md",
            "docs/software-development-lifecycle.md",
            "docs/requirements/requirements-specification.md",
            ".agents/skills/self-review/SKILL.md",
            ".forge/review-gate.md",
            "docs/agents/lessons.md",
            "docs/security/threat-model.md",
            "docs/forge-overrides.md",
            ".github/pull_request_template.md",
        ):
            with self.subTest(path=path):
                failures = check_review_gate.check(body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW), [path])
                self.assertEqual(len(failures), 2)

    def test_light_gate_on_other_security_docs_fails(self) -> None:
        """The whole docs/security/ directory is disqualifying, not just threat-model.md."""
        for path in (
            "docs/security/ism-audit/README.md",
            "docs/security/runbooks/incident.md",
        ):
            with self.subTest(path=path):
                failures = check_review_gate.check(body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW), [path])
                self.assertEqual(len(failures), 2)

    def test_detects_a_narrowed_security_pattern(self) -> None:
        """Guard-removal proof: narrowing the pattern back to threat-model.md alone lets
        a non-threat-model security doc wrongly pass the light gate."""
        original = check_review_gate.DISQUALIFYING_DOC_PATTERNS
        narrowed = [p for p in original if p.pattern != r"^docs/security/"] + [
            re.compile(r"^docs/security/threat-model\.md$")
        ]
        check_review_gate.DISQUALIFYING_DOC_PATTERNS = narrowed
        try:
            eligible, _reason = check_review_gate.is_light_gate_eligible(
                ["docs/security/ism-audit/README.md"]
            )
        finally:
            check_review_gate.DISQUALIFYING_DOC_PATTERNS = original
        self.assertTrue(eligible)


class RequirementsSpecIsNeverLightGateEligible(unittest.TestCase):
    """A status-only edit to the requirements specification reads like the
    most plausible light-gate claim this file can make (a status line is
    plain prose, changes no requirement wording, and touches no snippet
    text) -- which is exactly why it must still fail: the gate is chosen by
    path, never by how harmless the edit inside the path looks.
    `.forge/requirements-driven-changes.md`'s "needs no owner approval"
    carve-out for a non-wording edit answers the approval question only; it
    never answers which review gate that edit gets. This goes red if
    `docs/requirements/requirements-specification.md` is ever removed from
    DISQUALIFYING_DOC_PATTERNS."""

    def test_status_only_requirements_spec_edit_rejects_light_gate(self) -> None:
        failures = check_review_gate.check(
            body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW),
            ["docs/requirements/requirements-specification.md"],
        )
        self.assertEqual(len(failures), 2)
        for failure in failures:
            self.assertIn("not a prose-only doc", failure)
            self.assertIn("requirements-specification.md", failure)

    def test_full_gate_on_requirements_spec_still_passes(self) -> None:
        """A builder may always take the full gate instead."""
        failures = check_review_gate.check(
            body(REAL_STANDARDS, REAL_SPEC, REAL_SELF_REVIEW),
            ["docs/requirements/requirements-specification.md"],
        )
        self.assertEqual(failures, [])


class LightGateOnProseDocPasses(unittest.TestCase):
    def test_light_gate_on_ordinary_doc_passes(self) -> None:
        failures = check_review_gate.check(body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW), ["docs/design/widget.md"])
        self.assertEqual(failures, [])

    def test_light_gate_requires_every_changed_file_to_qualify(self) -> None:
        failures = check_review_gate.check(
            body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW), ["docs/design/widget.md", "scripts/thing.py"]
        )
        self.assertEqual(len(failures), 2)

    def test_self_review_still_required_on_light_gate(self) -> None:
        failures = check_review_gate.check(
            body(LIGHT_NA, LIGHT_NA, "<parts covered; found/addressed>"), ["docs/design/widget.md"]
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("Self-review", failures[0])


class InventedExemptionFails(unittest.TestCase):
    """A cited exemption that isn't the sanctioned light-gate phrase -- fails closed."""

    def test_invented_lifecycle_exception_fails(self) -> None:
        invented = "n/a (lifecycle-doc exception, SDLC-043/SDLC-117)"
        failures = check_review_gate.check(body(invented, invented, REAL_SELF_REVIEW), ["backend/app.py"])
        self.assertEqual(len(failures), 2)
        for failure in failures:
            self.assertIn("doesn't recognize", failure)

    def test_bare_na_with_no_reason_fails_even_on_an_eligible_doc(self) -> None:
        failures = check_review_gate.check(body("n/a", "n/a", REAL_SELF_REVIEW), ["docs/design/widget.md"])
        self.assertEqual(len(failures), 2)

    def test_mechanical_tier_citation_alone_is_not_accepted(self) -> None:
        failures = check_review_gate.check(
            body("n/a (mechanical-tier)", "n/a (mechanical-tier)", REAL_SELF_REVIEW), ["docs/design/widget.md"]
        )
        self.assertEqual(len(failures), 2)

    def test_light_gate_claim_with_an_unfilled_reason_placeholder_fails(self) -> None:
        """The template's own unfilled default text, `n/a (light gate:
        <reason>)`, must not itself read as a valid light-gate claim."""
        unfilled = "n/a (light gate: <reason>)"
        failures = check_review_gate.check(body(unfilled, unfilled, REAL_SELF_REVIEW), ["docs/design/widget.md"])
        self.assertEqual(len(failures), 2)

    def test_light_gate_claim_with_an_empty_reason_fails(self) -> None:
        failures = check_review_gate.check(
            body("n/a (light gate: )", "n/a (light gate: )", REAL_SELF_REVIEW), ["docs/design/widget.md"]
        )
        self.assertEqual(len(failures), 2)


class EmptyFileListFailsClosed(unittest.TestCase):
    """A PR always changes at least one file; an empty list means the
    caller's own data is broken, not that there's nothing to disqualify a
    light-gate claim."""

    def test_light_gate_claim_with_no_changed_files_fails(self) -> None:
        failures = check_review_gate.check(body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW), [])
        self.assertEqual(len(failures), 2)
        for failure in failures:
            self.assertIn("not a prose-only doc", failure)


class MixedChanges(unittest.TestCase):
    def test_one_disqualifying_file_among_many_docs_blocks_light_gate(self) -> None:
        failures = check_review_gate.check(
            body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW),
            ["docs/design/a.md", "docs/design/b.md", "CLAUDE.md"],
        )
        self.assertEqual(len(failures), 2)

    def test_full_gate_on_all_docs_still_passes(self) -> None:
        """A builder may always take the full gate even when the light gate
        would have been available."""
        failures = check_review_gate.check(
            body(REAL_STANDARDS, REAL_SPEC, REAL_SELF_REVIEW), ["docs/design/a.md"]
        )
        self.assertEqual(failures, [])


class RealBodyShapes(unittest.TestCase):
    """A real PR body isn't just the template's own fields: it often has more
    text after `Review:` (an attribution footer, say), and a drafter
    explaining a departure may quote the field's own format earlier in the
    body. Neither should confuse which occurrence is the real field or how
    much of the body belongs to Self-review."""

    def test_trailing_footer_after_review_line_does_not_swallow_into_self_review(self) -> None:
        text = (
            body(REAL_STANDARDS, REAL_SPEC, REAL_SELF_REVIEW)
            + "\n\n---\n_Generated by an agent <https://example.invalid/tool>_\n"
        )
        failures = check_review_gate.check(text, ["scripts/thing.py"])
        self.assertEqual(failures, [])

    def test_a_trailer_with_no_blank_line_before_it_does_not_swallow_into_self_review(self) -> None:
        """A commit-style attribution trailer (`Key: value`) is routinely
        appended right after the template's last field, with no blank line."""
        text = body(REAL_STANDARDS, REAL_SPEC, REAL_SELF_REVIEW) + "\nCo-Authored-By: Agent <noreply@example.invalid>\n"
        failures = check_review_gate.check(text, ["scripts/thing.py"])
        self.assertEqual(failures, [])

    def test_an_earlier_quoted_example_is_ignored_in_favour_of_the_real_field(self) -> None:
        quoted_example = (
            "For reference, the template's field reads:\n"
            "Review: Standards: <performer, tier[, model]>. Spec: <same>. Self-review: <parts covered>.\n\n"
        )
        text = quoted_example + body(REAL_STANDARDS, REAL_SPEC, REAL_SELF_REVIEW)
        failures = check_review_gate.check(text, ["scripts/thing.py"])
        self.assertEqual(failures, [])


class RealContentContainingAngleBrackets(unittest.TestCase):
    """A real, filled-in entry can legitimately cite a URL/autolink in angle
    brackets; that is not an unfilled template placeholder."""

    def test_self_review_citing_an_autolink_passes(self) -> None:
        selfreview = "build-tier (builder's own) -- verified against <https://example.invalid/pull/905#discussion_r1> for the other-caller sweep"
        failures = check_review_gate.check(body(REAL_STANDARDS, REAL_SPEC, selfreview), ["scripts/thing.py"])
        self.assertEqual(failures, [])

    def test_an_actual_placeholder_still_fails_even_with_a_url_elsewhere(self) -> None:
        selfreview = "<parts covered; found/addressed>, see <https://example.invalid/pull/905>"
        failures = check_review_gate.check(body(REAL_STANDARDS, REAL_SPEC, selfreview), ["scripts/thing.py"])
        self.assertEqual(len(failures), 1)
        self.assertIn("Self-review", failures[0])


class ComparisonOperatorsAreNotPlaceholders(unittest.TestCase):
    """`<=`, `>=` and spaced `<` / `>` in a real entry are prose, not an unfilled template span."""

    STANDARDS = (
        "sub-agent a1 of this thread, build-tier, clean-context -- no findings; the bound check "
        "rejects n >= 10, holds when x <= limit, and a < b and c > d holds"
    )

    def test_an_entry_with_comparison_operators_passes(self) -> None:
        for axis in ("standards", "spec", "selfreview"):
            with self.subTest(axis=axis):
                args = {"standards": REAL_STANDARDS, "spec": REAL_SPEC, "selfreview": REAL_SELF_REVIEW}
                args[axis] = self.STANDARDS if axis != "selfreview" else REAL_SELF_REVIEW + "; lo <= 3 and hi >= 7"
                failures = check_review_gate.check(body(args["standards"], args["spec"], args["selfreview"]), ["scripts/thing.py"])
                self.assertEqual(failures, [])

    def test_a_real_placeholder_next_to_operators_still_fails_and_is_named(self) -> None:
        standards = "lo <= 3 and <performer, tier[, model]>, build-tier -- no findings"
        failures = check_review_gate.check(body(standards, REAL_SPEC, REAL_SELF_REVIEW), ["scripts/thing.py"])
        self.assertEqual(len(failures), 1)
        self.assertIn("`<performer, tier[, model]>`", failures[0])

    def test_a_self_review_placeholder_is_named(self) -> None:
        failures = check_review_gate.check(body(REAL_STANDARDS, REAL_SPEC, "<parts covered; found/addressed>"), ["scripts/thing.py"])
        self.assertIn("`<parts covered; found/addressed>`", failures[0])

    def test_a_long_placeholder_is_shortened_in_the_message(self) -> None:
        standards = "<" + "word " * 30 + "end>"
        failures = check_review_gate.check(body(standards, REAL_SPEC, REAL_SELF_REVIEW), ["scripts/thing.py"])
        self.assertIn("...`", failures[0])

    def test_prose_that_only_one_side_of_the_pattern_excludes_passes(self) -> None:
        for text in ("a < b and c>d", "lo <= 3 and hi>7", "x <b and c > d", "lo <= 3 and hi >= 7"):
            with self.subTest(text=text):
                self.assertIsNone(check_review_gate.PLACEHOLDER_RE.search(text))

    def test_the_span_taken_for_a_placeholder_stops_at_the_first_bracket_pair(self) -> None:
        for text, shown in (("<a <b c>", "`<b c>`"), ("x <a> b>", "`<a>`"), ("<a <>", "`<>`"), ("<a>>", "`<a>`")):
            with self.subTest(text=text):
                self.assertIn(shown, check_review_gate.placeholder_note(text))

    def test_a_span_of_exactly_sixty_characters_is_not_shortened(self) -> None:
        span = "<" + "w" * 58 + ">"
        self.assertIn(f"`{span}`", check_review_gate.placeholder_note(span))
        self.assertIn("...`", check_review_gate.placeholder_note("<" + "w" * 59 + ">"))

    def test_a_missing_entry_adds_no_placeholder_note(self) -> None:
        failures = check_review_gate.check(body("", REAL_SPEC, REAL_SELF_REVIEW), ["scripts/thing.py"])
        self.assertNotIn("reads as an unfilled", failures[0])


class NonUrlBracketFailsClosedByDesign(unittest.TestCase):
    """A real entry that cites a non-URL bracketed term (e.g. a literal tag
    name) still fails -- a deliberate trade-off: a real entry can always
    reword or quote it instead, which is far cheaper than letting a
    half-filled placeholder read as real (see field_is_real's docstring)."""

    def test_a_non_url_bracket_in_otherwise_real_prose_still_fails(self) -> None:
        standards = (
            "clean sub-agent, build-tier -- checked that user input containing "
            "<script> tags is escaped before render; no findings"
        )
        failures = check_review_gate.check(body(standards, REAL_SPEC, REAL_SELF_REVIEW), ["scripts/thing.py"])
        self.assertEqual(len(failures), 1)
        self.assertIn("Standards", failures[0])

    def test_a_half_filled_placeholder_with_real_words_added_still_fails(self) -> None:
        """The regression a word-count heuristic would have let through:
        the template's own placeholder left in place, with a few genuine
        words tacked on around it."""
        standards = "<performer, tier[, model]>, build-tier -- no findings"
        failures = check_review_gate.check(body(standards, REAL_SPEC, REAL_SELF_REVIEW), ["scripts/thing.py"])
        self.assertEqual(len(failures), 1)
        self.assertIn("Standards", failures[0])


class SingleWordColonLineInSelfReviewDoesNotTruncate(unittest.TestCase):
    """Self-review's trailer-stop only matches a hyphenated trailer key
    (`Co-Authored-By:`), not an ordinary single-word line such as a
    self-review checklist note, so a multi-line self-review entry isn't cut
    short partway through."""

    def test_a_single_word_colon_line_inside_self_review_does_not_truncate(self) -> None:
        selfreview = (
            "build-tier (builder's own) --\n"
            "Reuse: extended the existing helper instead of writing a new one.\n"
            "No stale citations found."
        )
        failures = check_review_gate.check(body(REAL_STANDARDS, REAL_SPEC, selfreview), ["scripts/thing.py"])
        self.assertEqual(failures, [])

    def test_a_hyphenated_colon_line_inside_self_review_does_not_truncate(self) -> None:
        """An earlier version stopped the self-review capture at the
        *first* hyphenated `Key: value` line, mistaking a self-review entry's
        own hyphenated label (`Fast-path:`) for a commit-style trailer and
        silently dropping everything after it. `failures == []` alone
        wouldn't catch a regression here -- the truncated capture can still
        happen to look real -- so this asserts the full retained text
        directly, the same way the module's own trailer-stripping is unit
        tested below."""
        selfreview = "build-tier --\nFast-path: used the existing helper.\nNo other findings."
        failures = check_review_gate.check(body(REAL_STANDARDS, REAL_SPEC, selfreview), ["scripts/thing.py"])
        self.assertEqual(failures, [])

        segment = body(REAL_STANDARDS, REAL_SPEC, selfreview)
        match = check_review_gate.REVIEW_FIELD_RE.search(segment)
        retained = check_review_gate._strip_trailing_trailer_block(match["selfreview"])
        self.assertEqual(retained, selfreview)


class StripTrailingTrailerBlock(unittest.TestCase):
    """Unit tests for _strip_trailing_trailer_block in isolation, since
    `check()`'s `failures == []` can't distinguish a correctly retained
    self-review entry from a truncated one that happens to still look real."""

    def test_strips_a_single_trailing_trailer_line(self) -> None:
        text = "build-tier -- no findings.\nCo-Authored-By: Agent <noreply@example.invalid>"
        self.assertEqual(
            check_review_gate._strip_trailing_trailer_block(text), "build-tier -- no findings."
        )

    def test_strips_multiple_contiguous_trailing_trailer_lines(self) -> None:
        text = (
            "build-tier -- no findings.\n"
            "Co-Authored-By: Agent <noreply@example.invalid>\n"
            "Claude-Session: https://example.invalid/session/abc"
        )
        self.assertEqual(
            check_review_gate._strip_trailing_trailer_block(text), "build-tier -- no findings."
        )

    def test_keeps_a_hyphenated_label_line_followed_by_prose(self) -> None:
        text = "build-tier --\nFast-path: used the existing helper.\nNo other findings."
        self.assertEqual(check_review_gate._strip_trailing_trailer_block(text), text)

    def test_keeps_text_with_no_trailing_trailer_at_all(self) -> None:
        text = "build-tier (builder's own) -- covered all parts; no findings"
        self.assertEqual(check_review_gate._strip_trailing_trailer_block(text), text)

    def test_keeps_a_non_trailer_hyphenated_label_even_as_the_last_line(self) -> None:
        """A self-review entry's own hyphenated label can legitimately be
        its last line, with nothing after it -- only a known trailer key
        (the `-by` family, Claude-Session, etc.) is ever stripped, not any
        hyphenated `Key:` shape, so this doesn't collide with that case."""
        text = "build-tier --\nFast-path: used the existing helper."
        self.assertEqual(check_review_gate._strip_trailing_trailer_block(text), text)


class MultiLineLightGateReason(unittest.TestCase):
    def test_a_line_wrapped_light_gate_reason_is_still_recognized(self) -> None:
        wrapped = "n/a (light gate: prose-only doc edit,\nno rule touched)"
        failures = check_review_gate.check(body(wrapped, wrapped, REAL_SELF_REVIEW), ["docs/design/widget.md"])
        self.assertEqual(failures, [])


class MainCli(unittest.TestCase):
    def test_main_reads_files_and_returns_exit_code(self, tmp_path: Path | None = None) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            body_path = Path(tmp) / "body.txt"
            files_path = Path(tmp) / "files.txt"
            body_path.write_text(body(REAL_STANDARDS, REAL_SPEC, REAL_SELF_REVIEW), encoding="utf-8")
            files_path.write_text("scripts/thing.py\n", encoding="utf-8")
            self.assertEqual(check_review_gate.main([str(body_path), str(files_path)]), 0)

    def test_main_fails_closed_on_a_bad_review_field(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            body_path = Path(tmp) / "body.txt"
            files_path = Path(tmp) / "files.txt"
            body_path.write_text("no review field here", encoding="utf-8")
            files_path.write_text("scripts/thing.py\n", encoding="utf-8")
            self.assertEqual(check_review_gate.main([str(body_path), str(files_path)]), 1)

    def test_main_requires_two_or_three_arguments(self) -> None:
        self.assertEqual(check_review_gate.main([]), 2)
        self.assertEqual(check_review_gate.main(["one"]), 2)

SHAPED_SELF = (
    "builder's own, build-tier -- 1 guards: neutered each rule in `check_limits`, all red; "
    "2 dependents: grepped `max_rows`, three sites checked; 3 old behaviour: n/a, no default changed; "
    "4 class: n/a, not a fix; 5 reuse: the existing formatter reused; "
    "triggers met: none; not triggered: the rest."
)
SWITCH_ON = check_review_gate.SELF_REVIEW_SHAPE_REQUIRED_FROM
DAY_BEFORE = date.fromordinal(SWITCH_ON.toordinal() - 1)


def shape_failures(selfreview: str, today: date = SWITCH_ON, standards: str = REAL_STANDARDS, spec: str = REAL_SPEC) -> list[str]:
    return check_review_gate.check(body(standards, spec, selfreview), ["scripts/thing.py"], today=today)


def without_clause(text: str, label: str, following: str) -> str:
    start = text.index(label)
    return text[:start] + text[text.index(following) :]


class SelfReviewShapeSwitchOn(unittest.TestCase):
    """From the switch-on date a real Self-review entry carries one labelled clause per core item
    and a `triggers met:` clause; before it, free prose still passes."""

    def test_a_complete_entry_passes_on_either_side_of_the_date(self) -> None:
        for today in (DAY_BEFORE, SWITCH_ON):
            with self.subTest(today=today):
                self.assertEqual(shape_failures(SHAPED_SELF, today), [])

    def test_free_prose_passes_the_day_before_and_fails_on_the_day(self) -> None:
        self.assertEqual(shape_failures(REAL_SELF_REVIEW, DAY_BEFORE), [])
        failures = shape_failures(REAL_SELF_REVIEW, SWITCH_ON)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("isn't one clause per core item", failures[0])
        self.assertIn(SWITCH_ON.isoformat(), failures[0])

    def test_the_default_date_is_the_real_current_date(self) -> None:
        with mock.patch.object(check_review_gate, "_today", return_value=SWITCH_ON):
            failures = check_review_gate.check(body(REAL_STANDARDS, REAL_SPEC, REAL_SELF_REVIEW), ["scripts/thing.py"])
        self.assertEqual(len(failures), 1, failures)

    def test_each_missing_label_fails_and_is_named(self) -> None:
        labels = ("1 guards", "2 dependents", "3 old behaviour", "4 class", "5 reuse", "triggers met")
        following = ("2 dependents", "3 old behaviour", "4 class", "5 reuse", "triggers met", "triggers met")
        for label, after in zip(labels, following):
            with self.subTest(label=label):
                text = without_clause(SHAPED_SELF, label, after) if label != "triggers met" else SHAPED_SELF[: SHAPED_SELF.index("triggers met")]
                failures = shape_failures(text)
                self.assertEqual(len(failures), 1, failures)
                self.assertIn(f"`{label}:` is missing", failures[0])

    def test_an_empty_clause_fails_for_each_label(self) -> None:
        for label in ("1 guards", "2 dependents", "3 old behaviour", "4 class", "5 reuse", "triggers met"):
            with self.subTest(label=label):
                text = SHAPED_SELF.replace(f"{label}:", f"{label}: ;", 1)
                text = text.replace(f"{label}: ; ", f"{label}: ;")
                start = text.index(f"{label}: ;")
                nxt = [i for i in (text.find(f"{other}:", start + 1) for other in ("1 guards", "2 dependents", "3 old behaviour", "4 class", "5 reuse", "triggers met")) if i != -1]
                text = text[: start + len(label) + 1] + (" " + text[min(nxt) :] if nxt else "")
                failures = shape_failures(text)
                self.assertEqual(len(failures), 1, failures)
                self.assertIn(f"`{label}:` is empty", failures[0])

    def test_a_clause_of_one_trim_character_is_empty(self) -> None:
        """Each character the clause trim strips is one that alone leaves a clause empty; dropping
        any one from the trim set lets that clause through as if it said something."""
        for char in (" ", "\t", "\n", ".", "-", "\u2013", "\u2014"):
            for tail in (";", " ;", ""):
                with self.subTest(char=repr(char), tail=tail):
                    clause = f"{char}{tail}" if tail else char
                    text = SHAPED_SELF.replace(
                        "1 guards: neutered each rule in `check_limits`, all red;", f"1 guards:{clause}"
                    ).replace("2 dependents:", " 2 dependents:", 1)
                    failures = shape_failures(text)
                    self.assertEqual(len(failures), 1, failures)
                    self.assertIn("`1 guards:` is empty", failures[0])

    def test_a_bare_n_a_fails_and_an_n_a_with_a_reason_passes(self) -> None:
        for bare in ("n/a;", "N/A;", "na;", "n/a.;", "n/a!;", "n/a ?!;"):
            with self.subTest(bare=bare):
                failures = shape_failures(SHAPED_SELF.replace("n/a, not a fix;", bare))
                self.assertEqual(len(failures), 1, failures)
                self.assertIn("`4 class:` is a bare n/a with no reason", failures[0])
        self.assertEqual(shape_failures(SHAPED_SELF.replace("n/a, not a fix;", "n/a (not a fix);")), [])

    def test_markdown_dressing_does_not_hide_a_bare_n_a_or_an_empty_clause(self) -> None:
        """Every dressed form of a clause that says nothing fails, in each of the six clauses."""
        originals = {
            "1 guards": "neutered each rule in `check_limits`, all red;",
            "2 dependents": "grepped `max_rows`, three sites checked;",
            "3 old behaviour": "n/a, no default changed;",
            "4 class": "n/a, not a fix;",
            "5 reuse": "the existing formatter reused;",
            "triggers met": "none; not triggered: the rest.",
        }
        dressed = {
            "**{label}:** n/a": "is a bare n/a with no reason",
            "**{label}:** ;": "is empty",
            "`{label}:` n/a": "is a bare n/a with no reason",
            "{label}: `n/a`": "is a bare n/a with no reason",
            "{label}: *n/a*": "is a bare n/a with no reason",
            "{label}: _n/a_": "is a bare n/a with no reason",
            '{label}: ""': "is empty",
            "{label}: '' ;": "is empty",
            "**{label}**: n/a": "is a bare n/a with no reason",
        }
        for label, original in originals.items():
            for template, message in dressed.items():
                with self.subTest(label=label, dressed=template):
                    text = SHAPED_SELF.replace(f"{label}: {original}", template.format(label=label) + (" not triggered: x." if label == "triggers met" else ";"))
                    failures = shape_failures(text)
                    self.assertEqual(len(failures), 1, failures)
                    self.assertIn(f"`{label}:` {message}", failures[0])

    def test_a_dressed_clause_that_gives_a_reason_still_passes(self) -> None:
        text = SHAPED_SELF.replace("4 class: n/a, not a fix;", "**4 class:** *n/a*, not a fix;")
        self.assertEqual(shape_failures(text), [])

    def test_a_dressed_light_gate_reason_that_says_nothing_is_not_a_light_gate_exemption(self) -> None:
        for reason in ("**)", "``", '""', "**"):
            with self.subTest(reason=reason):
                self.assertFalse(check_review_gate.field_is_light_gate_na(f"n/a (light gate: {reason.rstrip(')')})"))
        self.assertTrue(check_review_gate.field_is_light_gate_na("n/a (light gate: **prose-only doc edit**)"))

    def test_a_dressed_n_a_is_not_a_real_review_entry(self) -> None:
        for text in ("**n/a**", "`n/a`", "*N/A*", '""', "**"):
            with self.subTest(text=text):
                self.assertFalse(check_review_gate.field_is_real(text))

    def test_a_bare_n_a_in_the_last_clause_fails(self) -> None:
        failures = shape_failures(SHAPED_SELF.replace("triggers met: none; not triggered: the rest.", "triggers met: n/a."))
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`triggers met:` is a bare n/a with no reason", failures[0])

    def test_the_template_suffix_does_not_fill_an_empty_or_bare_n_a_triggers_met(self) -> None:
        base = "triggers met: none; not triggered: the rest."
        cases = (
            ("triggers met: ; not triggered: the rest.", "`triggers met:` is empty"),
            ("triggers met: n/a; not triggered: the rest.", "`triggers met:` is a bare n/a with no reason"),
            ("triggers met: N/A.; not triggered: the rest.", "`triggers met:` is a bare n/a with no reason"),
        )
        for replacement, message in cases:
            with self.subTest(replacement=replacement):
                failures = shape_failures(SHAPED_SELF.replace(base, replacement))
                self.assertEqual(len(failures), 1, failures)
                self.assertIn(message, failures[0])

    def test_an_earlier_clause_emptied_by_the_marker_fails(self) -> None:
        failures = shape_failures(SHAPED_SELF.replace("5 reuse: the existing formatter reused;", "5 reuse: ; not triggered: x;"))
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`5 reuse:` is empty", failures[0])

    def test_the_marker_needs_its_colon_and_a_word_boundary_and_ignores_case_and_accepts_a_hyphen(self) -> None:
        base = "triggers met: none; not triggered: the rest."
        uncut = (
            "triggers met: n/a not triggered the rest.",
            "triggers met: n/a-not triggered: the rest.",
            "triggers met: n/a_not triggered: the rest.",
            "triggers met: n/anot triggered: the rest.",
        )
        for replacement in uncut:
            with self.subTest(replacement=replacement):
                self.assertEqual(shape_failures(SHAPED_SELF.replace(base, replacement)), [])
        cut = ("triggers met: n/a; NOT TRIGGERED: the rest.", "triggers met: n/a; not-triggered: the rest.")
        for replacement in cut:
            with self.subTest(replacement=replacement):
                failures = shape_failures(SHAPED_SELF.replace(base, replacement))
                self.assertEqual(len(failures), 1, failures)
                self.assertIn("`triggers met:` is a bare n/a with no reason", failures[0])

    def test_every_problem_is_listed_in_the_one_failure(self) -> None:
        failures = shape_failures("builder's own, build-tier -- 1 guards: ; 2 dependents: n/a")
        self.assertEqual(len(failures), 1, failures)
        for fragment in ("`1 guards:` is empty", "`2 dependents:` is a bare n/a", "`3 old behaviour:` is missing", "`5 reuse:` is missing", "`triggers met:` is missing"):
            self.assertIn(fragment, failures[0])

    def test_the_american_spelling_and_any_case_or_spacing_of_a_label_count(self) -> None:
        text = SHAPED_SELF.replace("3 old behaviour:", "3  OLD behavior :").replace("2 dependents:", "2 Dependents:")
        self.assertEqual(shape_failures(text), [])

    def test_a_double_space_inside_every_label_counts(self) -> None:
        """Each label's whitespace is `\\s+`, not a single space: a valid entry written with two
        spaces still counts, for every label."""
        text = (
            SHAPED_SELF.replace("1 guards:", "1  guards:")
            .replace("2 dependents:", "2  dependents:")
            .replace("3 old behaviour:", "3  old  behaviour:")
            .replace("4 class:", "4  class:")
            .replace("5 reuse:", "5  reuse:")
            .replace("triggers met:", "triggers  met:")
        )
        self.assertEqual(shape_failures(text), [])

    def test_the_shape_switches_on_the_documented_date(self) -> None:
        """The other tests read the date from the constant, so moving the constant would leave them
        green; the threat model states this date literally."""
        self.assertEqual(SWITCH_ON, date(2026, 12, 6))

    def test_a_label_glued_to_another_word_does_not_count(self) -> None:
        failures = shape_failures(SHAPED_SELF.replace("5 reuse:", "x5 reuse:"))
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`5 reuse:` is missing", failures[0])

    def test_a_label_glued_to_a_hyphenated_word_does_not_count(self) -> None:
        failures = shape_failures(SHAPED_SELF.replace("5 reuse:", "x-5 reuse:"))
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`5 reuse:` is missing", failures[0])

    def test_the_first_occurrence_of_a_label_is_the_one_that_counts(self) -> None:
        text = SHAPED_SELF + " (earlier note, 4 class: covered the sibling case)"
        self.assertEqual(shape_failures(text), [])
        failures = shape_failures(SHAPED_SELF.replace("4 class: n/a, not a fix;", "4 class: n/a;") + " 4 class: covered")
        self.assertEqual(len(failures), 1, failures)

    def test_the_light_gate_still_needs_the_shape(self) -> None:
        failures = check_review_gate.check(
            body(LIGHT_NA, LIGHT_NA, REAL_SELF_REVIEW), ["docs/design/widget.md"], today=SWITCH_ON
        )
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("isn't one clause per core item", failures[0])
        self.assertEqual(
            check_review_gate.check(body(LIGHT_NA, LIGHT_NA, SHAPED_SELF), ["docs/design/widget.md"], today=SWITCH_ON), []
        )

    def test_a_placeholder_self_review_gets_only_the_placeholder_failure(self) -> None:
        failures = shape_failures("<parts covered; found/addressed>")
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("missing or a placeholder", failures[0])

    def test_the_labels_name_the_skills_core_items(self) -> None:
        self.assertEqual(
            [label for label, _ in check_review_gate.SELF_REVIEW_LABELS],
            ["1 guards", "2 dependents", "3 old behaviour", "4 class", "5 reuse", "triggers met"],
        )


CONTEXT_ON = check_review_gate.SELF_REVIEW_CONTEXT_REQUIRED_FROM
CONTEXT_DAY_BEFORE = date.fromordinal(CONTEXT_ON.toordinal() - 1)


def one_context(slot: str) -> str:
    """SHAPED_SELF with its performer slot replaced by `slot`."""
    return SHAPED_SELF.replace("builder's own, build-tier", slot, 1)


class SelfReviewNamesOneContext(unittest.TestCase):
    """From `SELF_REVIEW_CONTEXT_REQUIRED_FROM` a Self-review slot records one context, never both."""

    def test_the_context_rule_switches_on_the_documented_date(self) -> None:
        """The other tests read the date from the constant, so moving the constant would leave them
        green; the threat model states this date literally."""
        self.assertEqual(CONTEXT_ON, date(2026, 12, 13))

    BOTH = (
        "builder's own, build-tier, clean-context",
        "builder's own, build-tier, not clean-context",
        "sub-agent abc of this thread, build-tier, builder's own, clean-context",
    )

    def test_each_slot_naming_both_contexts_fails_on_the_date(self) -> None:
        for slot in self.BOTH:
            with self.subTest(slot=slot):
                failures = shape_failures(one_context(slot), CONTEXT_ON)
                self.assertEqual(len(failures), 1, failures)
                self.assertIn("records both a builder's own review and a clean-context one", failures[0])
                self.assertIn(CONTEXT_ON.isoformat(), failures[0])

    def test_each_slot_naming_both_contexts_passes_the_day_before(self) -> None:
        for slot in self.BOTH:
            with self.subTest(slot=slot):
                self.assertEqual(shape_failures(one_context(slot), CONTEXT_DAY_BEFORE), [])

    def test_a_builders_own_slot_alone_passes_on_the_date(self) -> None:
        self.assertEqual(shape_failures(SHAPED_SELF, CONTEXT_ON), [])

    def test_a_clean_context_slot_alone_passes_on_the_date(self) -> None:
        text = one_context("sub-agent abc of this thread, review-tier, clean-context")
        self.assertEqual(shape_failures(text, CONTEXT_ON), [])

    def test_clean_context_in_the_findings_after_the_slot_is_not_the_slot(self) -> None:
        text = SHAPED_SELF.replace("-- 1 guards:", "-- found nothing, the Spec run was clean-context; 1 guards:", 1)
        self.assertEqual(shape_failures(text, CONTEXT_ON), [])

    def test_the_default_date_is_the_real_current_date(self) -> None:
        with mock.patch.object(check_review_gate, "_today", return_value=CONTEXT_ON):
            failures = check_review_gate.check(body(REAL_STANDARDS, REAL_SPEC, one_context(self.BOTH[0])), ["scripts/thing.py"])
        self.assertEqual(len(failures), 1, failures)

    def test_the_cli_exits_one_on_a_slot_naming_both(self) -> None:
        cli = SelfReviewShapeCli()
        self.assertEqual(cli._run(one_context(self.BOTH[0]), CONTEXT_ON.isoformat()), 1)
        self.assertEqual(cli._run(one_context(self.BOTH[0]), CONTEXT_DAY_BEFORE.isoformat()), 0)


class SelfReviewShapeCli(unittest.TestCase):
    def _run(self, selfreview: str, *extra: str) -> int:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            body_path = Path(tmp) / "body.txt"
            files_path = Path(tmp) / "files.txt"
            body_path.write_text(body(REAL_STANDARDS, REAL_SPEC, selfreview), encoding="utf-8")
            files_path.write_text("scripts/thing.py\n", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                return check_review_gate.main([str(body_path), str(files_path), *extra])

    def test_a_third_argument_sets_the_date(self) -> None:
        self.assertEqual(self._run(REAL_SELF_REVIEW, DAY_BEFORE.isoformat()), 0)
        self.assertEqual(self._run(REAL_SELF_REVIEW, SWITCH_ON.isoformat()), 1)
        self.assertEqual(self._run(SHAPED_SELF, SWITCH_ON.isoformat()), 0)

    def test_a_malformed_date_is_a_usage_error(self) -> None:
        self.assertEqual(self._run(SHAPED_SELF, "next-week"), 2)

    def test_more_than_three_positional_arguments_is_a_usage_error(self) -> None:
        self.assertEqual(self._run(SHAPED_SELF, "2026-12-06", "extra"), 2)


TIERS_TEXT = (
    "That is the newest Alpha for design-tier and review-tier, "
    "Beta for build-tier, and Gamma for mechanical-tier, referred to by alias.\n"
)
MODELS = check_review_gate.parse_tier_models(TIERS_TEXT)
CODE = ["scripts/thing.py"]
SESSION = "https://example.invalid/session"


def entry(agent_id: str, tier: str | None, model: str | None, tail: str = "no findings") -> str:
    """A clean-context performer slot, then ` -- ` and the findings."""
    parts = [f"sub-agent {agent_id} of {SESSION}"]
    if tier:
        parts.append(tier)
    if model:
        parts.append(model)
    parts.append("clean-context")
    return f"{', '.join(parts)} -- {tail}"


GOOD_STANDARDS = entry("a1b2", "review-tier", "Alpha 5.5")
GOOD_SPEC = entry("c3d4", "review-tier", "Alpha 5.5")
GOOD_SELF = "builder's own, build-tier, Beta 5.5 -- covered all parts; no findings"


def run(standards: str = GOOD_STANDARDS, spec: str = GOOD_SPEC, selfreview: str = GOOD_SELF, models=MODELS) -> list[str]:
    return check_review_gate.check(body(standards, spec, selfreview), CODE, models)


class CorrectlyFilledEntriesPass(unittest.TestCase):
    def test_a_filled_entry_set_passes(self) -> None:
        self.assertEqual(run(), [])

    def test_build_tier_beside_any_model_is_never_model_checked(self) -> None:
        for model in ("Alpha 5.5", "Beta 5.5", "Gamma 5.5", "SomeOtherModel 3"):
            with self.subTest(model=model):
                self.assertEqual(run(standards=entry("a1b2", "build-tier", model)), [])

    def test_an_unknown_model_beside_a_strong_tier_passes(self) -> None:
        self.assertEqual(run(standards=entry("a1b2", "design-tier", "SomeOtherModel 3")), [])

    def test_a_model_named_only_in_the_findings_is_not_read(self) -> None:
        self.assertEqual(run(standards=entry("a1b2", "review-tier", "Alpha 5.5", tail="Beta 5.5 was the old default")), [])

    def test_the_pr_template_example_entry_parses(self) -> None:
        self.assertRegex(render_pr_template(), check_review_gate.REVIEW_FIELD_RE)
        self.assertRegex(render_pr_template(multi=True), check_review_gate.REVIEW_FIELD_RE)


class TierIsRequiredOnEveryAxis(unittest.TestCase):
    def test_missing_tier_on_standards(self) -> None:
        failures = run(standards=entry("a1b2", None, "Alpha 5.5"))
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("Standards names no tier", failures[0])

    def test_missing_tier_on_spec(self) -> None:
        failures = run(spec=entry("c3d4", None, "Alpha 5.5"))
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("Spec names no tier", failures[0])

    def test_missing_tier_on_self_review(self) -> None:
        failures = run(selfreview="builder's own, Beta 5.5 -- covered all parts; no findings")
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("Self-review names no tier", failures[0])

    def test_a_tier_named_only_in_the_findings_is_not_in_the_performer_slot(self) -> None:
        failures = run(standards=entry("a1b2", None, "Alpha 5.5", tail="was review-tier"))
        self.assertEqual(len(failures), 1, failures)

    def test_a_tier_word_that_is_not_a_whole_token_does_not_count(self) -> None:
        for slot in ("review-tier-equivalent", "tier build"):
            with self.subTest(slot=slot):
                failures = run(standards=entry("a1b2", slot, None))
                self.assertEqual(len(failures), 1, failures)

    def test_each_separator_ends_the_performer_slot_on_its_own(self) -> None:
        """Guard: red if any one separator stops ending the slot, which would read a tier named
        after it (the findings) as the performer's."""
        cases = [(" -- ", "review-tier"), (" - ", "review-tier"), (" \u2013 ", "review-tier"),
                 (" \u2014 ", "review-tier"), ("; ", "review-tier"), (": ", "review-tier"),
                 (". ", "review-tier")]
        for separator, tail in cases:
            with self.subTest(separator=separator):
                text = f"sub-agent a1b2 of {SESSION}, clean-context{separator}{tail}"
                failure = check_review_gate.tier_failure("Standards", text, MODELS)
                self.assertIsNotNone(failure)
                self.assertIn("names no tier", failure)

    def test_the_documented_dash_separated_record_shape_passes(self) -> None:
        """Guard: the shape `.forge/process-and-evidence.md` documents puts the tier after the
        performer's own dash; red if the slot ends at the first dash again (a false red on it)."""
        for separator in (" -- ", " - ", " \u2013 ", " \u2014 "):
            with self.subTest(separator=separator):
                text = separator.join([f"sub-agent a1b2 of {SESSION}", "review-tier", "Alpha 5.5", "clean-context", "no findings"])
                self.assertIsNone(check_review_gate.tier_failure("Standards", text, MODELS))

    def test_a_model_label_with_a_bracketed_or_parenthesised_suffix_stays_in_the_slot(self) -> None:
        """Guard: red if such a model field ends the slot, which skips the tier/model comparison
        (a build-tier model after a review-tier claim would pass) or hides the tier after it."""
        for model in ("Beta 5.5 [long]", "Beta 5.5 (1M)"):
            with self.subTest(model=model):
                text = f"sub-agent a1b2 of {SESSION} \u2014 review-tier \u2014 {model} \u2014 clean-context \u2014 no findings"
                failure = check_review_gate.tier_failure("Standards", text, MODELS)
                self.assertIsNotNone(failure)
                self.assertIn("beside a beta model", failure)
        text = f"sub-agent a1b2 of {SESSION} \u2014 Alpha 5.5 (1M) \u2014 review-tier \u2014 clean-context \u2014 no findings"
        self.assertIsNone(check_review_gate.tier_failure("Standards", text, MODELS))

    def test_a_dash_model_field_with_no_version_is_still_model_checked(self) -> None:
        """Guard: red if a mapped family named without a version ends the slot, which skips the
        tier/model comparison that the comma form makes."""
        text = f"sub-agent a1b2 of {SESSION} \u2014 review-tier \u2014 Beta \u2014 clean-context \u2014 no findings"
        failure = check_review_gate.tier_failure("Standards", text, MODELS)
        self.assertIsNotNone(failure)
        self.assertIn("beside a beta model", failure)

    def test_findings_after_the_context_tag_never_join_the_slot(self) -> None:
        """Guard: red if the slot keeps absorbing tag-shaped fields after the context tag, which
        would let a tier named in the findings count as the performer's."""
        text = f"sub-agent a1b2 of {SESSION} \u2014 clean-context \u2014 Round 2 \u2014 review-tier \u2014 ok"
        failure = check_review_gate.tier_failure("Standards", text, MODELS)
        self.assertIsNotNone(failure)
        self.assertIn("names no tier", failure)

    def test_a_pathological_dash_field_is_answered_in_linear_time(self) -> None:
        """Guard: red if a field pattern backtracks super-linearly; the slot patterns are linear on the
        bounded slot (threat model, B10)."""
        for filler in ("a" + "-1" * 20000 + "!x", "a " + "a1-" * 20000 + " x", "a" * 30 + "!", "a" * 50000 + "!"):
            text = f"sub-agent a1b2 of {SESSION}, clean-context \u2014 {filler}"
            started = time.monotonic()
            check_review_gate.tier_failure("Standards", text, MODELS)
            self.assertLess(time.monotonic() - started, 1.0)

    def test_the_comma_shape_ends_the_slot_at_its_own_context_tag(self) -> None:
        """Guard: red if findings after the comma-form context tag can join the slot, which would
        let a tier or a stronger model named there stand for the performer's."""
        for tail in ("review-tier", "Alpha 5.5", "Round 2 \u2014 Alpha"):
            with self.subTest(tail=tail):
                text = f"sub-agent a1b2 of {SESSION}, clean-context \u2014 {tail} \u2014 ok"
                failure = check_review_gate.tier_failure("Standards", text, MODELS)
                self.assertIsNotNone(failure)
                self.assertIn("names no tier", failure)
        text = f"sub-agent a1b2 of {SESSION}, review-tier, Beta 5.5, clean-context \u2014 Alpha 5.5 \u2014 ok"
        self.assertIn("beside a beta model", check_review_gate.tier_failure("Standards", text, MODELS))

    def test_a_hyphenated_model_id_in_the_dash_shape_is_model_checked(self) -> None:
        """Guard: red if the dash shape matches a family more strictly than the comma shape, which
        lets a model reported by its ID skip the tier/model comparison."""
        for model in ("beta-5-5", "Beta-5.5"):
            with self.subTest(model=model):
                text = f"sub-agent a1b2 of {SESSION} \u2014 review-tier \u2014 {model} \u2014 clean-context \u2014 ok"
                self.assertIn("beside a beta model", check_review_gate.tier_failure("Standards", text, MODELS))

    def test_only_one_model_field_is_read_so_a_findings_model_cannot_dilute_it(self) -> None:
        """Guard: red if a second model field joins the slot, since one matching family clears the claim."""
        text = f"sub-agent a1b2 of {SESSION} \u2014 review-tier \u2014 Beta 5.5 \u2014 Alpha 5.5 \u2014 ok"
        self.assertIn("beside a beta model", check_review_gate.tier_failure("Standards", text, MODELS))

    def test_a_model_in_the_first_field_is_not_diluted_by_a_model_named_in_the_findings(self) -> None:
        """Guard: red if a first-field model no longer counts as the slot's one model field."""
        for tail in (
            "Alpha 5.5 \u2014 clean-context",
            "Alpha output agreed \u2014 clean-context run",
            "Alpha re-checked: clean-context, no findings",
        ):
            with self.subTest(tail=tail):
                text = f"sub-agent a1b2 of {SESSION}, review-tier, Beta 5.5 \u2014 {tail}"
                self.assertIn("beside a beta model", check_review_gate.tier_failure("Standards", text, MODELS))
        text = "builder thread, review-tier, Beta 5.5 \u2014 Alpha's note fixed; no findings"
        self.assertIn("beside a beta model", check_review_gate.tier_failure("Self-review", text, MODELS))

    def test_an_unmapped_model_with_a_suffix_stays_in_the_slot_before_the_tier(self) -> None:
        """Guard: red if the model shape drops its bracketed suffix, which would end the slot
        before a tier that follows it."""
        for model in ("Delta 5.5 (1M)", "Delta 5.5 [long]"):
            with self.subTest(model=model):
                text = f"sub-agent a1b2 of {SESSION} \u2014 {model} \u2014 review-tier \u2014 clean-context \u2014 ok"
                self.assertIsNone(check_review_gate.tier_failure("Standards", text, MODELS))

    def test_the_documented_shape_is_still_model_checked(self) -> None:
        """Guard: red if the slot stops at the tier, so a model named after it is never compared."""
        text = f"sub-agent a1b2 of {SESSION} \u2014 review-tier \u2014 Beta 5.5 \u2014 clean-context \u2014 no findings"
        failure = check_review_gate.tier_failure("Standards", text, MODELS)
        self.assertIsNotNone(failure)
        self.assertIn("claims review-tier beside a beta model", failure)

    def test_a_tier_word_glued_to_a_preceding_word_or_hyphen_does_not_count(self) -> None:
        """Guard: red if the `TIER_RE` lookbehind is dropped."""
        for slot in ("prereview-tier", "non-review-tier", "sub_build-tier"):
            with self.subTest(slot=slot):
                failures = run(standards=entry("a1b2", slot, None))
                self.assertEqual(len(failures), 1, failures)

    def test_every_tier_word_with_a_space_or_hyphen_counts(self) -> None:
        for tier in ("design-tier", "review tier", "build-tier", "Mechanical-Tier"):
            with self.subTest(tier=tier):
                self.assertEqual(run(standards=entry("a1b2", tier, None)), [])

    def test_light_gate_entries_are_never_tier_checked(self) -> None:
        failures = check_review_gate.check(
            body(LIGHT_NA, LIGHT_NA, GOOD_SELF), ["docs/guide.md"], MODELS
        )
        self.assertEqual(failures, [])


class StrongTierNeedsAMatchingModel(unittest.TestCase):
    def test_every_strong_tier_beside_a_build_or_mechanical_family_fails(self) -> None:
        for tier in ("review-tier", "design-tier"):
            for model in ("Beta 5.5", "Gamma 5.5"):
                with self.subTest(tier=tier, model=model):
                    failures = run(standards=entry("a1b2", tier, model))
                    self.assertEqual(len(failures), 1, failures)
                    self.assertIn("Standards claims", failures[0])
                    self.assertIn(tier.split("-")[0], failures[0])

    def test_the_same_mismatch_on_spec_and_self_review_fails(self) -> None:
        self.assertIn("Spec claims", run(spec=entry("c3d4", "design-tier", "Beta 5.5"))[0])
        failures = run(selfreview="builder's own, review-tier, Gamma 5.5 -- covered all parts; no findings")
        self.assertIn("Self-review claims", failures[0])

    def test_model_id_formats_are_all_recognised(self) -> None:
        for model in ("vendor-beta-4-5", "Beta5.5", "BETA", "`vendor-gamma-5-5`", "vendor.beta-4"):
            with self.subTest(model=model):
                failures = run(standards=entry("a1b2", "review-tier", model))
                self.assertEqual(len(failures), 1, failures)

    def test_the_mapping_is_read_from_the_tiers_text_not_hard_coded(self) -> None:
        remapped = check_review_gate.parse_tier_models("Alpha for design-tier, Beta for build-tier and review-tier.")
        self.assertEqual(
            run(standards=entry("a1b2", "review-tier", "Beta 5.5"), spec=entry("c3d4", "build-tier", None), models=remapped), []
        )
        self.assertEqual(len(run(standards=entry("a1b2", "design-tier", "Beta 5.5"), spec=entry("c3d4", "build-tier", None), models=remapped)), 1)


class FullGateSelfReviewIsNotMechanicalTier(unittest.TestCase):
    AFTER = date(2027, 1, 3)
    MARK = "mechanical-tier performer"

    def graded(self, selfreview: str, paths: list[str] = CODE, today: date = AFTER) -> str:
        return " ".join(check_review_gate.check(body(GOOD_STANDARDS, GOOD_SPEC, selfreview), paths, MODELS, today))

    def test_a_mechanical_tier_word_fails_on_a_full_gate_pr(self) -> None:
        self.assertIn(self.MARK, self.graded("builder's own, mechanical-tier -- covered all parts; no findings"))

    def test_a_mechanical_only_family_fails_beside_a_build_tier_claim(self) -> None:
        self.assertIn(self.MARK, self.graded("builder's own, build-tier, Gamma 5.5 -- covered all parts; no findings"))

    def test_a_family_name_with_regex_metacharacters_is_matched_literally(self) -> None:
        models = check_review_gate.parse_tier_models("Acme-2.0 for mechanical-tier, Beta for build-tier.")
        own = "builder's own, build-tier, {} -- covered all parts; no findings"
        flagged = check_review_gate.check(body(GOOD_STANDARDS, GOOD_SPEC, own.format("acme-2.0")), CODE, models, self.AFTER)
        clear = check_review_gate.check(body(GOOD_STANDARDS, GOOD_SPEC, own.format("acme-2x0")), CODE, models, self.AFTER)
        self.assertIn(self.MARK, " ".join(flagged))
        self.assertNotIn(self.MARK, " ".join(clear))

    def test_a_model_without_a_tier_or_family_and_a_missing_tiers_file_are_not_flagged(self) -> None:
        self.assertNotIn(self.MARK, self.graded("builder's own, build-tier, Delta 5.5 -- covered all parts; no findings"))
        self.assertNotIn(
            self.MARK,
            " ".join(check_review_gate.check(body(GOOD_STANDARDS, GOOD_SPEC, GOOD_SELF), CODE, {}, self.AFTER)),
        )

    def test_only_a_slot_that_is_mechanical_alone_is_flagged(self) -> None:
        models = check_review_gate.parse_tier_models("Gamma for mechanical-tier, Beta for build-tier, Dual for build-tier and mechanical-tier.")

        def flag(text: str) -> str | None:
            return check_review_gate.tier_failure("Self-review", text, models, True)

        self.assertIsNotNone(flag("builder's own, build-tier, Gamma 5.5 -- x"))
        self.assertIsNone(flag("builder's own, build-tier, Gamma 5.5 and Beta 5.5 -- x"))
        self.assertIsNone(flag("builder's own, build-tier, Dual 5.5 -- x"))

    def test_a_slot_naming_another_tier_beside_mechanical_is_not_flagged(self) -> None:
        self.assertNotIn(self.MARK, self.graded("builder's own, build-tier and mechanical-tier -- covered all parts; no findings"))

    def test_no_tiers_mapping_still_grades_the_tier_word(self) -> None:
        self.assertIsNone(check_review_gate.tier_failure("Self-review", GOOD_SELF, None, True))
        self.assertIn(self.MARK, check_review_gate.tier_failure("Self-review", "builder's own, mechanical-tier -- x", None, True))

    def test_build_tier_is_not_flagged(self) -> None:
        self.assertNotIn(self.MARK, self.graded(GOOD_SELF))
        self.assertNotIn(self.MARK, self.graded("builder's own, build-tier, Beta 5.5 -- covered all parts; no findings"))

    def test_only_the_self_review_entry_is_graded(self) -> None:
        for slot in (entry("a1b2", "mechanical-tier", "Gamma 5.5"), entry("a1b2", "build-tier", "Gamma 5.5")):
            with self.subTest(slot=slot):
                failures = check_review_gate.check(body(slot, GOOD_SPEC, GOOD_SELF), CODE, MODELS, self.AFTER)
                self.assertNotIn(self.MARK, " ".join(failures))

    def test_the_light_gate_and_dates_before_switch_on_are_not_graded(self) -> None:
        own = "builder's own, mechanical-tier -- covered all parts; no findings"
        self.assertNotIn(self.MARK, self.graded(own, today=date(2027, 1, 2)))
        failures = check_review_gate.check(body(LIGHT_NA, LIGHT_NA, own), ["docs/notes.md"], MODELS, self.AFTER)
        self.assertNotIn(self.MARK, " ".join(failures))


class FamilyNamesAreLiteral(unittest.TestCase):
    def test_a_family_name_with_regex_metacharacters_is_matched_literally(self) -> None:
        models = check_review_gate.parse_tier_models("Acme-2.0 for build-tier.")
        self.assertEqual(len(run(standards=entry("a1b2", "review-tier", "acme-2.0"), models=models)), 1)
        self.assertEqual(run(standards=entry("a1b2", "review-tier", "acme-2x0"), models=models), [])


class OneSubAgentPerAxis(unittest.TestCase):
    def test_the_same_id_for_each_pair_of_axes_fails(self) -> None:
        std, spec, own = "a1b2", "c3d4", "e5f6"
        cases = {
            ("Standards", "Spec"): (std, std, own),
            ("Standards", "Self-review"): (std, spec, std),
            ("Spec", "Self-review"): (std, spec, spec),
        }
        for (first, second), (i1, i2, i3) in cases.items():
            with self.subTest(pair=(first, second)):
                failures = run(
                    standards=entry(i1, "review-tier", None),
                    spec=entry(i2, "review-tier", None),
                    selfreview=entry(i3, "build-tier", None),
                )
                self.assertEqual(len(failures), 1, failures)
                self.assertIn(f"{first} and {second} name the same sub-agent", failures[0])

    def test_case_and_backticks_do_not_hide_a_shared_id(self) -> None:
        failures = run(
            standards=entry("A1B2", "review-tier", None),
            spec=f"sub-agent `a1b2` of {SESSION}, review-tier, clean-context -- no findings",
        )
        self.assertEqual(len(failures), 1, failures)

    def test_a_second_id_in_a_slot_is_read(self) -> None:
        two = f"sub-agent c3d4 of {SESSION}, sub-agent a1b2 of {SESSION}, review-tier, clean-context -- no findings"
        failures = run(standards=entry("a1b2", "review-tier", None), spec=two)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("(a1b2)", failures[0])

    def test_an_underscore_wrapped_id_is_the_same_id(self) -> None:
        wrapped = f"sub-agent _a1b2_ of {SESSION}, review-tier, clean-context -- no findings"
        failures = run(standards=entry("a1b2", "review-tier", None), spec=wrapped)
        self.assertEqual(len(failures), 1, failures)
        self.assertEqual(check_review_gate.sub_agent_ids(wrapped), {"a1b2"})

    def test_id_shapes_the_reader_accepts_and_rejects(self) -> None:
        read = check_review_gate.sub_agent_ids
        self.assertEqual(read("sub-agent **a1b2** of x"), {"a1b2"})
        self.assertEqual(read("sub-agent a1.b-2 of x"), {"a1.b-2"})
        self.assertEqual(read("sub-agent Ab9z of x"), {"ab9z"})
        self.assertEqual(read("sub-agent `*a1b2*` of x"), {"a1b2"})
        self.assertEqual(read("sub-agent _a1b2_ of x"), {"a1b2"})
        self.assertEqual(read("sub-agent ab.c1 of x"), {"ab.c1"})
        self.assertEqual(read("sub-agent 1abc of x"), {"1abc"})
        self.assertEqual(read("sub-agent a1b2 often"), set())
        self.assertEqual(read("sub-agent a1b2 of"), {"a1b2"})
        self.assertEqual(read("sub-agent a1b2"), set())

    def test_a_pair_sharing_two_ids_gives_one_failure_naming_both_sorted(self) -> None:
        both = f"sub-agent c3d4 of {SESSION}, sub-agent a1b2 of {SESSION}, review-tier, clean-context -- ok"
        failures = run(standards=both, spec=both)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("(a1b2, c3d4)", failures[0])

    def test_three_entries_naming_one_id_give_three_failures(self) -> None:
        failures = run(
            standards=entry("a1b2", "review-tier", None),
            spec=entry("a1b2", "review-tier", None),
            selfreview=entry("a1b2", "build-tier", None),
        )
        self.assertEqual(len(failures), 3, failures)

    def test_distinct_ids_and_id_less_performers_pass(self) -> None:
        id_less = "sub-agent of this session, review-tier, clean-context -- no findings"
        no_digit = "sub-agent instance of the thread, review-tier, clean-context -- no findings"
        self.assertEqual(run(standards=id_less, spec=id_less), [])
        self.assertEqual(run(standards=no_digit, spec=no_digit), [])

    def test_an_id_mentioned_only_in_the_findings_is_not_read(self) -> None:
        self.assertEqual(
            run(standards=entry("a1b2", "review-tier", None, tail="sub-agent c3d4 of elsewhere agreed")), []
        )


class ModelTiersFileFailsClosed(unittest.TestCase):
    def test_a_missing_file_gives_one_load_failure_and_keeps_the_other_checks(self) -> None:
        failures = self._with_tiers_path(Path("/nonexistent/model-tiers.md"))
        self.assertTrue(any("could not read any model family" in f for f in failures), failures)
        self.assertTrue(any("Standards names no tier" in f for f in failures), failures)

    def test_a_file_with_no_family_phrase_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "model-tiers.md"
            path.write_text("# Tiers\n\n| tier | model |\n|---|---|\n| build | Sonnet |\n", encoding="utf-8")
            failures = self._with_tiers_path(path)
        self.assertTrue(any("could not read any model family" in f for f in failures), failures)

    def _with_tiers_path(self, path: Path) -> list[str]:
        original = check_review_gate.DEFAULT_MODEL_TIERS
        check_review_gate.DEFAULT_MODEL_TIERS = path
        try:
            return check_review_gate.check(body(entry("a1b2", None, None), GOOD_SPEC, GOOD_SELF), CODE)
        finally:
            check_review_gate.DEFAULT_MODEL_TIERS = original

    def test_the_real_tiers_file_names_every_tier_and_its_strong_families_reject_a_lower_claim(self) -> None:
        models = check_review_gate.load_tier_models(check_review_gate.DEFAULT_MODEL_TIERS)
        named = set().union(*models.values())
        self.assertEqual(named, set(check_review_gate.TIER_NAMES))
        for family, tiers in models.items():
            if "review" not in tiers:
                self.assertEqual(len(run(standards=entry("a1b2", "review-tier", family), models=models)), 1, family)

    def test_main_fails_closed_when_the_model_tiers_file_cannot_be_read(self) -> None:
        """Guard: red if `main` skips the tier/model check (`models = None`) on an unreadable file."""
        with tempfile.TemporaryDirectory() as tmp:
            body_file, files_file = Path(tmp) / "body.txt", Path(tmp) / "files.txt"
            body_file.write_text(body(GOOD_STANDARDS, GOOD_SPEC, GOOD_SELF), encoding="utf-8")
            files_file.write_text("scripts/thing.py\n", encoding="utf-8")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = check_review_gate.main(
                    [str(body_file), str(files_file), "--model-tiers", str(Path(tmp) / "missing.md")]
                )
        self.assertEqual(code, 1)
        self.assertIn("could not read any model family", stderr.getvalue())

    def test_main_accepts_a_model_tiers_option_and_refuses_an_unknown_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tiers = Path(tmp) / "tiers.md"
            tiers.write_text(TIERS_TEXT, encoding="utf-8")
            body_file, files_file = Path(tmp) / "body.txt", Path(tmp) / "files.txt"
            body_file.write_text(body(GOOD_STANDARDS, GOOD_SPEC, GOOD_SELF), encoding="utf-8")
            files_file.write_text("scripts/thing.py\n", encoding="utf-8")
            self.assertEqual(check_review_gate.main([str(body_file), str(files_file), "--model-tiers", str(tiers)]), 0)
            self.assertEqual(check_review_gate.main([str(body_file), str(files_file), "--bogus", str(tiers)]), 2)


class SlotWalkRulesEachHaveAGuard(unittest.TestCase):
    """Each rule of the performer-slot walk goes red here when it is removed."""

    def test_a_field_that_only_starts_with_a_tier_is_prose_not_a_tier_field(self) -> None:
        """Red if the tier/context pattern loses its end anchor."""
        self.assertEqual(check_review_gate.performer_slot("worker one -- review-tier wording is fine"), "worker one")

    def test_a_field_that_only_starts_like_a_model_is_prose_not_a_model_field(self) -> None:
        """Red if the model pattern loses its end anchor."""
        slot = check_review_gate.performer_slot("worker one -- build-tier -- Widget 2 found nothing")
        self.assertEqual(slot, "worker one build-tier")

    def test_an_unrecognised_field_ends_the_slot_before_a_later_tier_field(self) -> None:
        """Red if an unrecognised field is skipped over instead of ending the slot."""
        self.assertEqual(check_review_gate.performer_slot("worker one -- some notes here -- review-tier"), "worker one")

    def test_a_builders_own_tag_in_the_first_field_ends_the_slot(self) -> None:
        """Red if `builder's own` stops counting as a context tag."""
        slot = check_review_gate.performer_slot("builder's own, build-tier -- review-tier")
        self.assertEqual(slot, "builder's own, build-tier")

    def test_a_clean_sub_agent_tag_in_the_first_field_ends_the_slot(self) -> None:
        """Red if `clean sub-agent` stops counting as a context tag."""
        slot = check_review_gate.performer_slot("clean sub-agent, build-tier -- review-tier")
        self.assertEqual(slot, "clean sub-agent, build-tier")


class SlotShapesThatCarryAMismatch(unittest.TestCase):
    """Record shapes the performer slot must still read, so a tier/model mismatch in them fails."""

    ID = f"sub-agent a1b2 of {SESSION}"

    def _standards(self, text: str) -> list[str]:
        return run(standards=text)

    def test_an_unrecognised_field_before_the_model_does_not_hide_it(self) -> None:
        failures = self._standards(f"{self.ID} -- review-tier -- Some Tool -- Beta 5.5 -- clean-context -- no findings")
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("Standards claims", failures[0])

    def test_a_second_tier_field_is_read_too(self) -> None:
        failures = self._standards(f"{self.ID} -- build-tier -- review-tier -- Beta 5.5 -- clean-context -- no findings")
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("Standards claims", failures[0])

    def test_a_bare_model_field_right_after_the_context_tag_is_read(self) -> None:
        failures = self._standards(f"{self.ID} -- review-tier -- clean-context -- Beta 5.5 -- no findings")
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("Standards claims", failures[0])

    def test_a_bare_model_field_after_a_comma_form_context_tag_is_read(self) -> None:
        failures = self._standards(f"{self.ID}, review-tier, clean-context -- Beta 5.5 -- no findings")
        self.assertEqual(len(failures), 1, failures)

    def test_findings_after_the_context_tag_that_only_start_like_a_model_are_not_read(self) -> None:
        self.assertEqual(run(standards=f"{self.ID}, review-tier, Alpha 5.5, clean-context -- Beta 5.5 was the old default"), [])

    def test_a_field_that_only_mentions_a_family_in_passing_is_not_the_model(self) -> None:
        self.assertEqual(run(standards=f"{self.ID} -- review-tier -- see Beta notes -- clean-context -- no findings"), [])

    def test_a_context_tag_beyond_the_fifth_field_does_not_close_the_slot(self) -> None:
        """Red if the window in `_context_index` grows past five fields."""
        slot = check_review_gate.performer_slot("worker one -- review-tier -- aa bb -- cc dd -- ee ff -- clean-context")
        self.assertEqual(slot, "worker one review-tier")

    def test_a_context_tag_in_the_fifth_field_closes_the_slot(self) -> None:
        """Red if the window in `_context_index` shrinks below five fields."""
        slot = check_review_gate.performer_slot("worker one -- review-tier -- aa bb -- cc dd -- clean-context -- findings")
        self.assertEqual(slot, "worker one review-tier aa bb cc dd clean-context")

    def test_the_prose_between_slot_fields_does_not_hide_a_later_tier_when_no_context_follows(self) -> None:
        self.assertEqual(check_review_gate.performer_slot("worker one -- some notes here -- review-tier"), "worker one")


class MultiWordModelNames(unittest.TestCase):
    """A model name of several words is the model, so a tier it cannot serve fails beside it."""

    ID = f"sub-agent a1b2 of {SESSION}"

    def _fails(self, text: str) -> None:
        failures = run(standards=text)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("Standards claims", failures[0])

    def test_a_vendor_prefixed_name_in_the_dash_form_is_the_model(self) -> None:
        self._fails(f"{self.ID} -- review-tier -- Vendor Gamma 4.6 -- clean-context -- no findings")

    def test_a_bracketed_suffix_after_a_vendor_prefixed_name_is_still_the_model(self) -> None:
        self._fails(f"{self.ID} -- review-tier -- Vendor Gamma 4.6 (1M) -- clean-context -- no findings")

    def test_a_labelled_vendor_prefixed_name_is_the_model(self) -> None:
        self._fails(f"{self.ID} -- review-tier -- model: Vendor Gamma 4.6 -- clean-context -- no findings")

    def test_a_vendor_prefixed_name_after_a_tool_field_is_the_model(self) -> None:
        self._fails(f"{self.ID} -- review-tier -- Some Tool -- Vendor Gamma 4.6 -- clean-context -- no findings")

    def test_a_vendor_prefixed_name_in_the_comma_form_is_the_model(self) -> None:
        self._fails(f"{self.ID}, review-tier, Vendor Gamma 4.6, clean-context -- no findings")

    def test_a_name_of_four_words_before_the_version_is_the_model(self) -> None:
        """Red if the word cap in `SLOT_MODEL_NAME_RE` shrinks below four."""
        self._fails(f"{self.ID} -- review-tier -- Big Vendor Gamma Pro 4.6 -- clean-context -- no findings")

    def test_a_field_of_five_words_before_a_version_is_prose_not_a_name(self) -> None:
        """Red if the word cap in `SLOT_MODEL_NAME_RE` is removed."""
        self.assertEqual(run(standards=f"{self.ID} -- review-tier -- Big Vendor Gamma Pro Max 4.6 -- clean-context -- no findings"), [])

    def test_prose_that_mentions_a_family_and_ends_in_a_number_fails_safe(self) -> None:
        """Pins the trade-off: such a field is read as the model, so it can fail a record, never pass one."""
        self._fails(f"{self.ID} -- review-tier -- see Gamma notes round 2 -- clean-context -- no findings")

    def test_a_family_followed_by_prose_and_a_number_is_not_the_model(self) -> None:
        """Red if the version no longer has to end the field."""
        self.assertEqual(run(standards=f"{self.ID} -- review-tier -- Gamma reviewed 3 files -- clean-context -- no findings"), [])


class EverySlotRuleGoesRedWhenRemoved(unittest.TestCase):
    """One guard per rule the performer-slot walk and the tier check carry.

    Each test fails with its rule removed, checked by mutating the rule, not by reading it.
    """

    ID = f"sub-agent a1b2 of {SESSION}"

    def _fails(self, text: str, expected: str = "Standards claims") -> None:
        failures = run(standards=text)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn(expected, failures[0])

    def test_tier_and_context_fields_ignore_letter_case(self) -> None:
        self._fails(f"{self.ID} -- Review-Tier -- Gamma 5.5 -- Clean-Context -- no findings")

    def test_a_capitalised_model_label_before_a_multi_word_name_is_stripped(self) -> None:
        self._fails(f"{self.ID} -- review-tier -- Model: Vendor Gamma 4.6 -- clean-context -- no findings")

    def test_a_capitalised_model_label_is_not_counted_as_a_word_of_the_name(self) -> None:
        self._fails(f"{self.ID} -- review-tier -- Model: Beta notes -- clean-context -- no findings")

    def test_a_model_after_a_comma_in_the_performer_field_counts_as_the_model_already_read(self) -> None:
        self.assertEqual(run(standards=f"{self.ID}, Widget 2 -- review-tier -- Gamma 5.5 -- clean-context -- no findings"), [])

    def test_an_i_e_abbreviation_before_the_tier_is_not_a_full_stop(self) -> None:
        self.assertEqual(run(standards=f"{self.ID} (i.e. the lead), review-tier, Alpha 5.5, clean-context -- no findings"), [])

    def test_the_separator_rules_ignore_letter_case(self) -> None:
        for text in (
            f"{self.ID} -- Model: Alpha 5.5 -- review-tier -- clean-context -- no findings",
            f"{self.ID} (E.g. the lead), review-tier, Alpha 5.5, clean-context -- no findings",
        ):
            with self.subTest(text=text):
                self.assertEqual(run(standards=text), [])

    def _tier_claim_fails(self, text: str) -> None:
        """Asks the tier check alone, since these records carry no `clean-context` word for `run`."""
        failure = check_review_gate.tier_failure("Standards", text, MODELS)
        self.assertIsNotNone(failure)
        self.assertIn("Standards claims", failure)

    def test_a_builders_own_field_in_the_dash_form_is_a_context_tag(self) -> None:
        self._tier_claim_fails("builder thread -- review-tier -- builder's own -- Gamma 5.5 -- no findings")

    def test_a_bare_clean_field_is_a_context_tag(self) -> None:
        self._tier_claim_fails(f"{self.ID} -- review-tier -- clean -- Gamma 5.5 -- no findings")

    def test_a_bracketed_suffix_on_a_bare_model_field_after_the_tag_is_read(self) -> None:
        self._fails(f"{self.ID} -- review-tier -- clean-context -- Gamma 5.5 (1M) -- no findings")

    def test_a_first_field_that_is_only_clean_is_not_the_context_tag_of_a_closed_slot(self) -> None:
        self._tier_claim_fails("clean -- review-tier -- Gamma 5.5 -- no findings")

    def test_a_family_named_by_the_performer_field_counts_as_the_model_already_read(self) -> None:
        self._fails(f"sub-agent a1b2 of {SESSION} running Gamma -- review-tier -- Alpha 5.5 -- clean-context -- no findings")

    def test_a_model_pattern_in_the_performer_field_counts_as_the_model_already_read(self) -> None:
        self.assertEqual(run(standards=f"Widget 2 -- review-tier -- Gamma 5.5 -- clean-context -- no findings"), [])

    def test_a_second_model_field_before_the_context_tag_is_not_read(self) -> None:
        self._fails(f"{self.ID} -- review-tier -- Gamma 5.5 -- Alpha 5.5 -- clean-context -- no findings")

    def test_a_field_of_two_words_naming_a_family_is_the_model(self) -> None:
        self._fails(f"{self.ID} -- review-tier -- Gamma notes -- clean-context -- no findings")

    def test_the_closed_slot_includes_the_context_tag(self) -> None:
        slot = check_review_gate.performer_slot("worker one -- review-tier -- Alpha 5.5 -- clean-context -- findings")
        self.assertEqual(slot, "worker one review-tier Alpha 5.5 clean-context")

    def test_a_tier_one_family_serves_is_enough_when_the_slot_names_two_families(self) -> None:
        self.assertEqual(run(standards=f"sub-agent a1b2 of {SESSION} (Gamma and Alpha), review-tier, clean-context -- no findings"), [])


class SlotSeparatorsInsideTheRecord(unittest.TestCase):
    """A label or abbreviation before the tier is not the separator that starts the findings."""

    ID = f"sub-agent a1b2 of {SESSION}"

    def test_a_model_label_before_the_tier_is_part_of_the_slot(self) -> None:
        self.assertEqual(run(standards=f"{self.ID} -- model: Alpha 5.5 -- review-tier -- clean-context -- no findings"), [])

    def test_an_e_g_abbreviation_before_the_tier_is_not_a_full_stop(self) -> None:
        self.assertEqual(run(standards=f"{self.ID} (e.g. the lead), review-tier, Alpha 5.5, clean-context -- no findings"), [])


if __name__ == "__main__":
    unittest.main()
