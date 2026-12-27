"""Guard tests for the rule-list check: a PR claiming guards needs a `Rule list (before fix):` on `Evidence:` (tdd skill, "Guard-removal verification")."""

from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402

ON = check_review_gate.RULE_LIST_REQUIRED_FROM
FIELDS = [("Evidence", "<the command that went red then green>"), ("Tests", "<scoped test commands>")]
GUARDS = "Self-review: builder's own, build-tier; 1 guards: neutered each of the two rules, all red; 2 dependents: n/a, none; triggers met: none."
NO_GUARDS = "Self-review: builder's own, build-tier; 1 guards: n/a, no guard touched; 2 dependents: n/a, none; triggers met: none."
GOOD = "Evidence: ran it.\nRule list (before fix):\nscripts/x.py anchor ^ → red: test_anchor\nscripts/x.py bound < → red: test_bound\n\nTests: x\n"


def failures(body: str = GOOD, selfreview: str | None = GUARDS, today: date = ON) -> list[str]:
    return check_review_gate.rule_list_failures(body, FIELDS, selfreview, today)


class SwitchOn(unittest.TestCase):
    def test_the_check_switches_on_the_documented_date(self) -> None:
        """The other tests read the date from the constant, so moving it would leave them green; the review-gate rule states it literally."""
        self.assertEqual(ON, date(2026, 12, 20))

    def test_off_the_day_before(self) -> None:
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", today=ON - timedelta(days=1)), [])

    def test_on_from_the_date(self) -> None:
        self.assertEqual(len(failures("Evidence: ran it.\n\nTests: x\n")), 1)


class WhenItApplies(unittest.TestCase):
    def test_a_guards_claim_with_no_block_fails(self) -> None:
        """Guard: red if the missing-block failure were dropped."""
        out = failures("Evidence: ran it.\n\nTests: x\n")
        self.assertEqual(len(out), 1)
        self.assertIn("no `Rule list (before fix):` block", out[0])

    def test_a_guards_claim_with_a_well_formed_block_passes(self) -> None:
        self.assertEqual(failures(), [])

    def test_a_guards_na_with_a_reason_needs_no_block(self) -> None:
        """Guard: red if an `n/a` guards clause were graded like a claim."""
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", NO_GUARDS), [])

    def test_a_markdown_dressed_na_needs_no_block(self) -> None:
        sr = NO_GUARDS.replace("1 guards: n/a", "1 guards: **n/a**")
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", sr), [])

    def test_an_entry_beginning_na_but_not_the_word_still_claims_a_guard(self) -> None:
        """Guard: red if the `\\b` after `n/a` were dropped, so `nationwide` counted as n/a."""
        sr = GUARDS.replace("1 guards: neutered", "1 guards: n/ahead neutered")
        self.assertEqual(len(failures("Evidence: ran it.\n\nTests: x\n", sr)), 1)

    def test_no_self_review_entry_is_not_this_checks_failure(self) -> None:
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", None), [])

    def test_a_placeholder_self_review_is_not_this_checks_failure(self) -> None:
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", "<performer>"), [])

    def test_a_self_review_with_no_guards_clause_is_left_to_the_shape_check(self) -> None:
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", "Self-review: builder's own, build-tier; triggers met: none."), [])

    def test_an_unfilled_evidence_field_is_left_to_the_template_check(self) -> None:
        """Guard: red if the unfilled-placeholder test were dropped, double-reporting a placeholder."""
        self.assertEqual(failures("Evidence: <the command that went red then green>\n\nTests: x\n"), [])

    def test_a_body_with_no_evidence_field_is_left_to_the_template_check(self) -> None:
        self.assertEqual(failures("Tests: x\n"), [])

    def test_a_template_without_an_evidence_field_is_left_alone(self) -> None:
        self.assertEqual(check_review_gate.rule_list_failures("Evidence: x\n", [("Tests", "<t>")], GUARDS, ON), [])

    def test_na_is_matched_in_any_case(self) -> None:
        """Guard: red if `re.IGNORECASE` were dropped from the n/a match."""
        sr = NO_GUARDS.replace("1 guards: n/a", "1 guards: N/A")
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", sr), [])

    def test_a_not_real_self_review_is_not_graded_even_when_it_has_a_guards_clause(self) -> None:
        """Guard: red if the `field_is_real` gate were dropped."""
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", "<performer>; 1 guards: neutered the rule, red"), [])
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", "n/a (light gate: docs); 1 guards: neutered the rule, red"), [])

    def test_comment_hidden_text_is_not_a_guards_claim_or_a_block(self) -> None:
        """Guard: red if `_strip_comments` were dropped."""
        body = "Evidence: ran it. <!--\nRule list (before fix):\na \u2192 red: t1\n-->\n\nTests: x\n"
        self.assertEqual(len(failures(body)), 1)

    def test_a_template_with_no_evidence_field_is_left_alone_even_when_the_body_has_one(self) -> None:
        """Guard: red if the `\"Evidence\" not in placeholders` early return were dropped (a KeyError instead)."""
        self.assertEqual(check_review_gate.rule_list_failures("Evidence: x\n\nTests: y\n", [("Tests", "<t>")], GUARDS, ON), [])


class EntryShape(unittest.TestCase):
    def body(self, *lines: str) -> str:
        return "Evidence: ran it.\nRule list (before fix):\n" + "\n".join(lines) + "\n\nTests: x\n"

    def test_an_entry_without_red_fails(self) -> None:
        """Guard: red if an entry lacking `→ red:` were accepted."""
        out = failures(self.body("scripts/x.py anchor ^ → red: test_a", "scripts/x.py bound < → green: test_b"))
        self.assertEqual(len(out), 1)
        self.assertIn("1 of 2 entries", out[0])

    def test_an_entry_with_no_arrow_fails(self) -> None:
        self.assertEqual(len(failures(self.body("scripts/x.py anchor ^ red: test_a"))), 1)

    def test_an_ascii_arrow_is_accepted(self) -> None:
        """Guard: red if the `->` alternative of the arrow were dropped."""
        self.assertEqual(failures(self.body("scripts/x.py anchor ^ -> red: test_a")), [])

    def test_a_red_with_an_empty_test_id_fails(self) -> None:
        """Guard: red if the test id were allowed to be empty."""
        self.assertEqual(len(failures(self.body("scripts/x.py anchor ^ → red:"))), 1)

    def test_a_placeholder_test_id_fails(self) -> None:
        """Guard: red if the placeholder-id set stopped refusing `n/a`."""
        for token in ("n/a", "none", "tbd"):
            with self.subTest(token=token):
                self.assertEqual(len(failures(self.body(f"scripts/x.py anchor ^ → red: {token}"))), 1)

    def test_a_header_with_no_entries_fails(self) -> None:
        """Guard: red if an empty block were accepted."""
        self.assertEqual(len(failures("Evidence: ran it.\nRule list (before fix):\n\nTests: x\n")), 1)

    def test_bullets_and_numbering_are_stripped(self) -> None:
        self.assertEqual(failures(self.body("- scripts/x.py a → red: t1", "2. scripts/x.py b → red: t2", "* scripts/x.py c → red: t3")), [])

    def test_an_entry_on_the_header_line_counts(self) -> None:
        self.assertEqual(failures("Evidence: Rule list (before fix): scripts/x.py a → red: t1\n\nTests: x\n"), [])

    def test_the_block_ends_at_the_first_blank_line(self) -> None:
        """Guard: red if the block ran past the blank line, grading later prose as entries."""
        self.assertEqual(failures("Evidence: ran it.\nRule list (before fix):\nscripts/x.py a → red: t1\n\nthen some prose with no arrow\n\nTests: x\n"), [])

    def test_the_header_is_case_insensitive_and_may_be_dressed(self) -> None:
        self.assertEqual(failures("Evidence: ran it.\n**Rule list (before fix):**\nscripts/x.py a → red: t1\n\nTests: x\n"), [])

    def test_a_header_inside_a_sentence_is_not_a_header(self) -> None:
        """Guard: red if the header regex lost its line-start anchor."""
        self.assertEqual(len(failures("Evidence: I wrote a Rule list (before fix): scripts/x.py a → red: t1\n\nTests: x\n")), 1)

    def test_a_late_addition_marker_does_not_change_the_grade(self) -> None:
        self.assertEqual(failures(self.body("scripts/x.py a → red: t1 (added after fix)")), [])

    def test_html_comments_are_not_content(self) -> None:
        """Guard: red if comments were not stripped, letting a hidden block pass."""
        self.assertEqual(len(failures("Evidence: ran it. <!--\nRule list (before fix):\nscripts/x.py a → red: t1\n-->\n\nTests: x\n")), 1)

    def test_each_placeholder_test_id_is_refused(self) -> None:
        """Guard: red if any placeholder id were dropped from `RULE_ENTRY_PLACEHOLDER_IDS`, or the comparison lost `.lower()`."""
        for token in ("n/a", "N/A", "na", "NA", "none", "None", "tbd", "TBD", "todo", "TODO", "-", "?"):
            with self.subTest(token=token):
                self.assertEqual(len(failures(self.body(f"a \u2192 red: {token}"))), 1)

    def test_the_word_red_is_case_insensitive(self) -> None:
        """Guard: red if `re.IGNORECASE` were dropped from the red-pair regex."""
        self.assertEqual(failures(self.body("a \u2192 RED: t1")), [])

    def test_the_header_is_matched_in_any_case(self) -> None:
        """Guard: red if `re.IGNORECASE` were dropped from the header regex."""
        self.assertEqual(failures("Evidence: x\nRULE LIST (BEFORE FIX):\na \u2192 red: t1\n\nTests: x\n"), [])

    def test_spacing_around_the_arrow_red_and_colon_is_free(self) -> None:
        """Guard: red if any `\\s*` of the red-pair regex became a single required space."""
        for entry in ("a \u2192red:t1", "a \u2192  red  :  t1", "a \u2192 red :t1", "a\u2192red:t1", "a ->red: t1"):
            with self.subTest(entry=entry):
                self.assertEqual(failures(self.body(entry)), [])

    def test_a_test_id_may_follow_markdown_dressing_of_any_length(self) -> None:
        """Guard: red if the dressing class lost its quantifier."""
        self.assertEqual(failures(self.body("a \u2192 red: **`t1`**")), [])

    def test_bullet_and_number_prefixes_of_any_width_are_stripped(self) -> None:
        """Guard: red if a prefix quantifier in the bullet-stripping regex were removed."""
        entries = check_review_gate.rule_list_entries("Rule list (before fix):\n  -   a \u2192 red: t1\n10. b \u2192 red: t2\n12)  c \u2192 red: t3\n*d \u2192 red: t4\n")
        self.assertEqual(entries, ["a \u2192 red: t1", "b \u2192 red: t2", "c \u2192 red: t3", "d \u2192 red: t4"])

    def test_na_without_a_slash_is_na(self) -> None:
        """Guard: red if the optional slash of `n/?a` became required."""
        sr = NO_GUARDS.replace("1 guards: n/a", "1 guards: na")
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", sr), [])

    def test_leading_punctuation_before_na_is_ignored_in_any_amount(self) -> None:
        """Guard: red if the `\\W*` prefix lost its quantifier."""
        sr = NO_GUARDS.replace("1 guards: n/a", "1 guards: _*n/a")
        self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", sr), [])


class MainWiring(unittest.TestCase):
    def test_main_surfaces_the_failure(self) -> None:
        """Guard: red if `main()` never calls the check."""
        import contextlib
        import io
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "template.md").write_text("Evidence: <e>\n\nTests: <t>\n\nReview: Standards: <p>\nSpec: <p>\nSelf-review: <p>\n", encoding="utf-8")
            review = (
                "Review: Standards: sub-agent a1b2c3 of this thread, build-tier, clean-context, none.\n"
                "Spec: sub-agent d4e5f6 of this thread, build-tier, clean-context, none.\n"
                "Self-review: builder's own, build-tier; 1 guards: neutered the rule, red; 2 dependents: n/a, none; "
                "3 old behaviour: n/a, same; 4 class: n/a, no; 5 reuse: n/a, none; triggers met: none.\n"
            )
            (t / "body.txt").write_text("Evidence: ran it\n\nTests: x\n\n" + review, encoding="utf-8")
            (t / "files.txt").write_text("a.md\n", encoding="utf-8")
            argv = [str(t / "body.txt"), str(t / "files.txt"), ON.isoformat(), "--pr-template", str(t / "template.md"), "--values-root", str(t)]
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = check_review_gate.main(argv)
        self.assertEqual(code, 1)
        self.assertIn("Rule list (before fix)", err.getvalue())


class DressingAndEdges(unittest.TestCase):
    """Each character the header, entry and n/a patterns tolerate, alone."""

    def test_each_header_dressing_is_accepted(self) -> None:
        for head in (
            " Rule list (before fix):", "\tRule list (before fix):", "- Rule list (before fix):", "* Rule list (before fix):",
            "**Rule list (before fix):**", "_Rule list (before fix):_", "`Rule list (before fix):`", "  - **Rule list (before fix):**",
            "\t- Rule list (before fix):", "- \tRule list (before fix):",
        ):
            with self.subTest(head=head):
                self.assertEqual(failures(f"Evidence: x\n{head}\na \u2192 red: t1\n\nTests: x\n"), [])

    def test_each_wrapper_or_trailing_character_is_stripped_from_a_placeholder_id(self) -> None:
        for text in ("`n/a`", "*n/a*", "_n/a_", "n/a,", "n/a;", "n/a because"):
            with self.subTest(text=text):
                self.assertEqual(len(failures(f"Evidence: x\nRule list (before fix):\na \u2192 red: {text}\n\nTests: x\n")), 1)

    def test_a_guards_clause_that_opens_with_punctuation_before_na_is_still_na(self) -> None:
        for clause in ("n/a", "(n/a)", "na", "- n/a"):
            sr = f"Self-review: builder's own, build-tier; 1 guards: {clause}, nothing; 2 dependents: n/a, none; triggers met: none."
            with self.subTest(clause=clause):
                self.assertEqual(failures("Evidence: ran it.\n\nTests: x\n", sr), [])

    def test_an_entry_is_quoted_whole_up_to_sixty_characters_and_cut_after(self) -> None:
        self.assertEqual(check_review_gate._short_entry("x" * 60), repr("x" * 60))
        self.assertEqual(check_review_gate._short_entry("x" * 61), repr("x" * 59 + "\u2026"))



class WrappedIds(unittest.TestCase):
    def test_a_real_id_wrapped_in_each_marker_is_accepted(self) -> None:
        for text in ("`t1`", "*t1*", "_t1_"):
            with self.subTest(text=text):
                self.assertEqual(failures(f"Evidence: x\nRule list (before fix):\na \u2192 red: {text}\n\nTests: x\n"), [])


if __name__ == "__main__":
    unittest.main()
