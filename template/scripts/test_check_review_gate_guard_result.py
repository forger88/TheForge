"""Guard tests for the guard-result check: a Standards entry records `guards: <n> neutered, <r> red; green: ...` when a PR claims guards."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402

ON = check_review_gate.GUARD_RESULT_REQUIRED_FROM
FIELDS = [("Evidence", "<the command that went red then green>"), ("Tests", "<scoped test commands>"), ("Review", "<who>")]
GUARDS = "Self-review: builder's own, build-tier; 1 guards: neutered each rule, all red; 2 dependents: n/a, none; triggers met: none."
NO_GUARDS = "Self-review: builder's own, build-tier; 1 guards: n/a, no guard touched; 2 dependents: n/a, none; triggers met: none."
LIST = "Evidence: ran it.\nRule list (before fix):\nscripts/x.py anchor \u2192 red: test_anchor\nscripts/x.py bound \u2192 red: test_bound\n\nTests: x\n"
PLAIN = "Evidence: ran it.\n\nTests: x\n"
STD = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 2 red; green: none. No Must."


def failures(standards: str | None = STD, body: str = LIST, selfreview: str | None = GUARDS, today: date = ON) -> list[str]:
    review = ""
    if standards is not None:
        review = f"Review: Standards: {standards} Spec: sub-agent b2 of this thread, build-tier, clean-context \u2014 ok. {selfreview}\n"
    return check_review_gate.guard_result_failures(body + review, FIELDS, today)


class GuardResult(unittest.TestCase):
    def test_the_check_switches_on_the_documented_date(self) -> None:
        self.assertEqual(ON, date(2026, 12, 20))

    def test_off_the_day_before(self) -> None:
        self.assertEqual(failures("sub-agent a1 of this thread, build-tier, clean-context \u2014 none.", today=ON - timedelta(days=1)), [])

    def test_a_complete_clause_passes(self) -> None:
        self.assertEqual(failures(), [])

    def test_a_missing_clause_fails(self) -> None:
        """Guard: red if the missing-clause failure were dropped."""
        out = failures("sub-agent a1 of this thread, build-tier, clean-context \u2014 no Must.")
        self.assertEqual(len(out), 1)
        self.assertIn("no `guards:", out[0])

    def test_a_claim_without_a_rule_list_still_needs_the_clause(self) -> None:
        self.assertEqual(len(failures("sub-agent a1 of this thread, build-tier, clean-context \u2014 no Must.", PLAIN)), 1)

    def test_no_claim_and_no_list_needs_no_clause(self) -> None:
        self.assertEqual(failures("sub-agent a1 of this thread, build-tier, clean-context \u2014 no Must.", PLAIN, NO_GUARDS), [])

    def test_the_light_gate_is_exempt(self) -> None:
        self.assertEqual(failures("n/a (light gate: prose only)."), [])

    def test_fewer_neutered_than_listed_fails(self) -> None:
        """Guard: red if the count against the rule list were dropped."""
        out = failures("sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 1 neutered, 1 red; green: none.")
        self.assertEqual(len(out), 1)
        self.assertIn("lists 2", out[0])

    def test_red_not_matching_the_greens_fails(self) -> None:
        """Guard: red if the red-versus-green arithmetic were dropped."""
        out = failures("sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 1 red; green: none.")
        self.assertEqual(len(out), 1)
        self.assertIn("must be listed green", out[0])

    def test_a_listed_equivalent_balances_the_count(self) -> None:
        std = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 1 red; green: scripts/x.py bound \u2014 equivalent: checked n=0 and n=1, same result."
        self.assertEqual(failures(std), [])

    def test_a_green_rule_without_equivalent_fails(self) -> None:
        """Guard: red if a bare green list were accepted."""
        out = failures("sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 1 red; green: scripts/x.py bound.")
        self.assertTrue(any("neither `none`" in f for f in out))

    def test_an_equivalent_with_no_words_fails(self) -> None:
        """Guard: red if an empty `equivalent:` were accepted."""
        out = failures("sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 1 red; green: scripts/x.py bound \u2014 equivalent: ;.")
        self.assertTrue(any("naming no inputs" in f for f in out))

    def test_no_review_field_is_not_this_checks_failure(self) -> None:
        """Guard: red if the missing-field early return were dropped."""
        self.assertEqual(failures(None), [])

    def test_a_guard_claim_alone_without_a_rule_list_not_needed_when_standards_entry_complete(self) -> None:
        self.assertEqual(failures(STD, PLAIN, GUARDS), [])

    def test_a_rule_list_alone_with_na_guards_still_needs_the_clause(self) -> None:
        """Guard: red if a rule list no longer counted as a claim on its own."""
        out = failures("sub-agent a1 of this thread, build-tier, clean-context \u2014 no Must.", LIST, NO_GUARDS)
        self.assertEqual(len(out), 1)

    def test_a_markdown_dressed_none_is_accepted(self) -> None:
        std = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 2 red; green: **none**."
        self.assertEqual(failures(std), [])

    def test_a_two_green_list_balances_two_fewer_red(self) -> None:
        std = (
            "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 0 red; green: a.py x \u2014 equivalent: n=0 and n=1; "
            "b.py y \u2014 equivalent: both inputs."
        )
        self.assertEqual(failures(std), [])

    def test_two_digit_counts_are_read_whole(self) -> None:
        """Guard: red if either count read only one digit."""
        rl = "Evidence: ran it.\nRule list (before fix):\n" + "".join(f"s.py r{i} \u2192 red: test_{i}\n" for i in range(12)) + "\nTests: x\n"
        ok = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 12 neutered, 12 red; green: none."
        self.assertEqual(failures(ok, rl), [])

    def test_a_clause_with_no_neutered_count_is_missing(self) -> None:
        self.assertEqual(len(failures("sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: red; green: none.")), 1)


class GreenListShapes(unittest.TestCase):
    def test_a_green_list_wrapped_over_lines_counts_every_entry(self) -> None:
        """Guard: red if `.` stopped matching a newline, so a wrapped list lost its later entries."""
        standards = (
            "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 0 red; green: scripts/x.py anchor "
            "\u2014 equivalent: the inputs checked;\nscripts/x.py bound \u2014 equivalent: the other inputs."
        )
        self.assertEqual(failures(standards), [])

    def test_a_stray_equivalent_on_a_later_line_unbalances_the_count(self) -> None:
        """Guard: red if the later lines were ignored, so a body the whole entry rejects were accepted."""
        standards = (
            "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 2 red; green: none.\n"
            "scripts/x.py bound \u2014 equivalent: a stray."
        )
        self.assertEqual(len(failures(standards)), 1)

    def test_a_capitalised_none_is_accepted(self) -> None:
        """Guard: red if the green part were compared without lower-casing."""
        standards = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 2 red; green: None."
        self.assertEqual(failures(standards), [])

    def test_a_capitalised_equivalent_is_read(self) -> None:
        """Guard: red if `Equivalent:` were not matched case-insensitively."""
        standards = (
            "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 1 red; green: scripts/x.py anchor "
            "\u2014 Equivalent: the inputs checked."
        )
        self.assertEqual(failures(standards), [])


class SampledRecord(unittest.TestCase):
    """A `checked:` sub-clause records a sampled re-neuter; its count must reach `sample_floor` of the rule list."""

    @staticmethod
    def listing(*entries: str) -> str:
        lines = "".join(f"scripts/x.py {entry} \u2192 red: test_{i}\n" for i, entry in enumerate(entries))
        return "Evidence: ran it.\nRule list (before fix):\n" + lines + "\nTests: x\n"

    @staticmethod
    def sampled(names: list[str], body: str) -> list[str]:
        std = f"sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: {len(names)} neutered, {len(names)} red; checked: {' | '.join(names)}; green: none."
        return failures(std, body)

    def test_the_documented_floor_values(self) -> None:
        self.assertEqual((check_review_gate.SAMPLE_MIN, check_review_gate.SAMPLE_ALL_UP_TO), (2, 3))

    def test_five_plain_entries_need_two_checked(self) -> None:
        """Guard: red if the sample floor of 2 were removed or lowered."""
        body = self.listing("a", "b", "c", "d", "e")
        self.assertEqual(len(self.sampled(["a"], body)), 1)
        self.assertEqual(self.sampled(["a", "b"], body), [])

    def test_three_or_fewer_plain_entries_are_all_checked(self) -> None:
        """Guard: red if the all-of-them cut-off at 3 were removed or moved."""
        body = self.listing("a", "b", "c")
        self.assertEqual(len(self.sampled(["a", "b"], body)), 1)
        self.assertEqual(self.sampled(["a", "b", "c"], body), [])

    def test_four_plain_entries_need_only_two(self) -> None:
        """Guard: red if the cut-off treated 4 remaining entries as all-of-them."""
        self.assertEqual(self.sampled(["a", "b"], self.listing("a", "b", "c", "d")), [])

    def test_a_manual_entry_is_always_checked(self) -> None:
        """Guard: red if a `manual` entry stopped adding to the floor."""
        body = self.listing("a", "b", "c", "d", "m manual")
        self.assertEqual(len(self.sampled(["a", "b"], body)), 2)
        self.assertEqual(self.sampled(["a", "b", "m"], body), [])

    def test_an_entry_added_after_the_fix_is_always_checked(self) -> None:
        """Guard: red if the `(added after fix)` marker stopped adding to the floor."""
        body = self.listing("a", "b", "c", "d", "n (added after fix)")
        self.assertEqual(len(self.sampled(["a", "b"], body)), 2)
        self.assertEqual(self.sampled(["a", "b", "n"], body), [])

    def test_the_markers_are_read_without_regard_to_case(self) -> None:
        """Guard: red if the marker match were case-sensitive."""
        body = self.listing("a", "b", "c", "d", "m MANUAL")
        self.assertEqual(len(self.sampled(["a", "b"], body)), 2)

    def test_a_manual_entry_left_out_of_checked_is_named(self) -> None:
        """Guard: red if `checked_rule_failures` stopped requiring every `manual` entry to be named."""
        body = self.listing("a", "b", "c", "d", "m manual", "n manual", "e")
        out = self.sampled(["a", "b", "c", "d"], body)
        self.assertEqual(len(out), 2)
        self.assertTrue(all("must re-neuter" in f for f in out))

    def test_duplicate_checked_items_are_refused(self) -> None:
        """Guard: red if a rule could be counted twice toward the sample."""
        out = self.sampled(["a", "a", "a", "a"], self.listing("a", "b", "c", "d", "e", "f", "g"))
        self.assertEqual(len([f for f in out if "twice" in f]), 3)

    def test_checked_items_not_on_the_rule_list_are_refused(self) -> None:
        """Guard: red if an item that names no listed rule still counted."""
        out = self.sampled(["zz", "yy", "xx", "ww"], self.listing("a", "b", "c", "d", "e", "f", "g"))
        self.assertEqual(len([f for f in out if "names no entry" in f]), 4)

    def test_an_item_naming_two_entries_is_refused(self) -> None:
        """Guard: red if an ambiguous item were credited to some entry."""
        body = "Evidence: ran it.\nRule list (before fix):\nscripts/x.py a \u2192 red: t0\nscripts/y.py a \u2192 red: t1\nscripts/x.py b \u2192 red: t2\n\nTests: x\n"
        out = self.sampled(["a", "b", "x.py"], body)
        self.assertTrue(any("more than one entry" in f for f in out))

    def test_items_are_matched_without_regard_to_case_and_backticks(self) -> None:
        """Guard: red if the item match were case-sensitive or read the backticks."""
        self.assertEqual(self.sampled(["`A`", "B"], self.listing("a", "b", "c", "d")), [])

    def test_a_whole_rule_text_names_its_entry(self) -> None:
        """Guard: red if an item holding the entry's full rule text stopped matching."""
        self.assertEqual(self.sampled(["scripts/x.py a", "scripts/x.py b"], self.listing("a", "b", "c", "d")), [])

    def test_an_item_naming_only_the_test_id_names_no_entry(self) -> None:
        """Guard: red if the rule text were not cut at the arrow, or if either arrow spelling stopped cutting it."""
        for arrow in ("\u2192", "->"):
            lines = "".join(f"scripts/x.py {n} {arrow} red: test_{n}\n" for n in "abcd")
            body = "Evidence: ran it.\nRule list (before fix):\n" + lines + "\nTests: x\n"
            out = self.sampled(["a", "test_b"], body)
            self.assertEqual(len([f for f in out if "names no entry" in f]), 1, arrow)

    def test_items_are_read_without_markdown_emphasis_or_padding(self) -> None:
        """Guard: red if `*`, `_`, a space or a backtick stopped being stripped from an item's edges."""
        for item in ("*a*", "_a_", "` a `", "**a**", "__a__"):
            self.assertEqual(self.sampled([item, "b"], self.listing("a", "b", "c", "d")), [], item)

    def test_an_item_matches_whole_words_only(self) -> None:
        """Guard: red if either word boundary of the item match were dropped."""
        self.assertEqual(len(self.sampled(["a", "b"], self.listing("ab", "ba", "c", "d"))), 2)
        self.assertEqual(len(self.sampled(["a", "b"], self.listing("a", "ba", "c", "d"))), 1)
        self.assertEqual(len(self.sampled(["a", "b"], self.listing("ab", "b", "c", "d"))), 1)

    def test_a_word_merely_containing_manual_is_not_a_manual_entry(self) -> None:
        """Guard: red if either word boundary of the `manual` marker were dropped."""
        body = self.listing("a", "b", "c", "d", "x manually", "y nonmanual")
        self.assertEqual(self.sampled(["a", "b"], body), [])

    def test_a_sampled_record_without_a_rule_list_does_not_crash(self) -> None:
        """Guard: red if the floor were computed from a missing rule list."""
        std = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 2 red; checked: a | b; green: none."
        self.assertEqual(failures(std, PLAIN, GUARDS), [])

    def test_the_checked_count_must_equal_the_neutered_count(self) -> None:
        """Guard: red if the equality between `n` and the `checked:` items were dropped."""
        std = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 3 neutered, 3 red; checked: a | b; green: none."
        out = failures(std, self.listing("a", "b", "c", "d", "e"))
        self.assertEqual(len(out), 1)
        self.assertIn("names 2", out[0])

    def test_a_checked_list_longer_than_the_neutered_count_is_refused(self) -> None:
        """Guard: red if `n` could understate the `checked:` list, hiding a rule that stayed green."""
        std = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 4 neutered, 4 red; checked: a | b | c | d | e; green: none."
        out = failures(std, self.listing("a", "b", "c", "d", "e"))
        self.assertEqual(len(out), 1)
        self.assertIn("names 5", out[0])

    def test_empty_items_do_not_count(self) -> None:
        """Guard: red if an empty `|` item counted as a checked rule."""
        std = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 2 red; checked: a | | b | ; green: none."
        self.assertEqual(failures(std, self.listing("a", "b", "c", "d", "e")), [])

    def test_without_checked_the_whole_list_is_still_required(self) -> None:
        """Guard: red if dropping `checked:` let a short count pass."""
        std = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 2 red; green: none."
        self.assertEqual(len(failures(std, self.listing("a", "b", "c", "d", "e"))), 1)

    def test_a_full_count_with_checked_passes(self) -> None:
        self.assertEqual(self.sampled(["a", "b", "c", "d", "e"], self.listing("a", "b", "c", "d", "e")), [])

    def test_a_sampled_record_still_balances_red_against_green(self) -> None:
        """Guard: red if the arithmetic were skipped once `checked:` was present."""
        std = "sub-agent a1 of this thread, build-tier, clean-context \u2014 guards: 2 neutered, 1 red; checked: a | b; green: none."
        out = failures(std, self.listing("a", "b", "c", "d", "e"))
        self.assertTrue(any("must be listed green" in f for f in out))


class MainReachesTheCheck(unittest.TestCase):
    def _main(self, body: str, today: date) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            (tmpdir / "body.md").write_text(body, encoding="utf-8")
            (tmpdir / "files.txt").write_text("scripts/a.py\n", encoding="utf-8")
            (tmpdir / "tpl.md").write_text("Evidence: <cmd>\n\nReview: Standards: <a> Spec: <b> Self-review: <c>\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = check_review_gate.main([str(tmpdir / "body.md"), str(tmpdir / "files.txt"), today.isoformat(), "--pr-template", str(tmpdir / "tpl.md")])
        return code, err.getvalue()

    def _body(self) -> str:
        standards = "sub-agent a1 of this thread, build-tier, clean-context \u2014 no clause here."
        return LIST + f"Review: Standards: {standards} Spec: sub-agent b2 of this thread, build-tier, clean-context \u2014 ok. {GUARDS}\n"

    def test_a_guard_claim_without_the_clause_fails_main(self) -> None:
        """Guard: red if main never ran the guard-result check."""
        code, err = self._main(self._body(), ON)
        self.assertEqual(code, 1)
        self.assertIn("the Standards entry has no `guards:", err)

    def test_the_same_body_passes_the_check_the_day_before(self) -> None:
        _, err = self._main(self._body(), ON - timedelta(days=1))
        self.assertNotIn("the Standards entry has no `guards:", err)


if __name__ == "__main__":
    unittest.main()
