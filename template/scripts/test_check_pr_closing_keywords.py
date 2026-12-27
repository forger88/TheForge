"""Guard tests for check_pr_closing_keywords.py: each goes red when the check it names is removed."""

import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_pr_closing_keywords as ck  # noqa: E402

STANDING = frozenset({6, 9})
SCRIPT = Path(ck.__file__).resolve()


class TheTicketLineMayClose(unittest.TestCase):
    def test_a_leading_closes_form_passes(self) -> None:
        self.assertEqual(ck.violations("Ticket: Closes #2"), [])

    def test_several_tickets_each_with_a_keyword_pass(self) -> None:
        self.assertEqual(ck.violations("Ticket: Closes #2, closes #3"), [])

    def test_refs_before_a_standing_tracker_passes(self) -> None:
        self.assertEqual(ck.violations("Ticket: Refs #6", STANDING), [])


class AKeywordAnywhereElseIsFlagged(unittest.TestCase):
    def test_a_negated_prose_close_is_flagged(self) -> None:
        self.assertEqual(ck.violations("This does not close #7."), [(1, "close #7")])

    def test_a_bold_keyword_is_flagged(self) -> None:
        self.assertEqual(len(ck.violations("**Closes:** #7")), 1)

    def test_a_colon_with_no_space_is_flagged(self) -> None:
        self.assertEqual(len(ck.violations("Fixes:#7")), 1)

    def test_a_qualified_and_a_url_reference_are_flagged(self) -> None:
        body = "resolved acme/widgets#7\nfix https://github.com/acme/widgets/issues/7"
        self.assertEqual([number for number, _ in ck.violations(body)], [1, 2])

    def test_a_closing_form_after_the_ticket_line_form_is_flagged(self) -> None:
        self.assertEqual(len(ck.violations("Ticket: Closes #2; also closes #3 later, fixes #4")), 2)

    def test_a_long_run_of_separator_marks_is_matched_in_linear_time(self) -> None:
        """Guard: red if the separator pattern turns quadratic again, which stalls the merge gate on a hostile body."""
        for mark in "*_:":
            with self.subTest(mark=mark):
                started = time.monotonic()
                self.assertEqual(ck.violations("close:" + mark * 60000), [])
                self.assertLess(time.monotonic() - started, 2.0)

    def test_underscore_emphasis_around_a_keyword_is_flagged(self) -> None:
        """Guard: red if an underscore before the keyword counts as a word character, which hides `_closes #7_`."""
        self.assertEqual(ck.violations("_closes #7_"), [(1, "closes #7")])
        self.assertEqual(ck.violations("__Closes:__ #7"), [(1, "Closes:__ #7")])

    def test_an_underscore_after_the_keyword_is_a_separator(self) -> None:
        self.assertEqual(len(ck.violations("closes_ #7")), 1)

    def test_a_ticket_line_not_at_the_start_of_a_line_is_not_the_ticket_line(self) -> None:
        """Guard: red if `Ticket:` is matched anywhere in a line, which would excuse prose that quotes the form."""
        self.assertEqual(len(ck.violations("see Ticket: Closes #2")), 1)

    def test_a_word_ending_in_a_keyword_is_not_flagged(self) -> None:
        self.assertEqual(ck.violations("the prefix #7 and a disclose #8"), [])


KEYWORD_SPELLINGS = ("close", "closes", "closed", "fix", "fixes", "fixed", "resolve", "resolves", "resolved")
TICKET_FORMS = ("closes", "fixes", "resolves", "refs")


class EveryKeywordSpellingIsFlagged(unittest.TestCase):
    def test_each_documented_spelling_is_flagged_whole(self) -> None:
        """Guard: red if any spelling is dropped from KEYWORD, since GitHub closes on all nine."""
        for spelling in KEYWORD_SPELLINGS:
            for text in (spelling, spelling.capitalize(), spelling.upper()):
                with self.subTest(text=text):
                    self.assertEqual(ck.violations(f"{text} #7"), [(1, f"{text} #7")])

    def test_a_keyword_with_a_hyphenated_owner_and_repo_is_flagged_whole(self) -> None:
        self.assertEqual(ck.violations("fixed my-org/my-repo#7"), [(1, "fixed my-org/my-repo#7")])
        url = "https://github.com/my-org/my-repo/issues/7"
        self.assertEqual(ck.violations(f"closed {url}"), [(1, f"closed {url}")])


class EveryTicketLineFormIsRead(unittest.TestCase):
    def test_each_leading_form_passes_when_no_tracker_is_standing(self) -> None:
        """Guard: red if a form is dropped from SEGMENT, which would flag a legitimate `Ticket:` line."""
        for form in TICKET_FORMS:
            for text in (form.capitalize(), form.upper()):
                with self.subTest(text=text):
                    self.assertEqual(ck.violations(f"Ticket: {text} #2"), [])

    def test_each_closing_form_before_a_standing_tracker_is_flagged(self) -> None:
        for form in TICKET_FORMS[:3]:
            with self.subTest(form=form):
                self.assertEqual(len(ck.violations(f"Ticket: {form} #6", STANDING)), 1)

    def test_a_three_ticket_batch_passes_and_names_a_standing_tracker_in_any_position(self) -> None:
        """Guard: red if the segment repeat is cut to two, which would flag the third ticket as stray prose."""
        self.assertEqual(ck.violations("Ticket: Closes #2, closes #3, closes #4"), [])
        self.assertEqual(len(ck.violations("Ticket: Closes #2, closes #3, closes #9", STANDING)), 1)

    def test_refs_leading_a_batch_keeps_the_closing_forms_after_it_allowed(self) -> None:
        """Guard: red if `refs` is dropped from SEGMENT, since only a batch led by it shows the difference."""
        self.assertEqual(ck.violations("Ticket: Refs #2, closes #3"), [])

    def test_a_semicolon_separated_batch_passes(self) -> None:
        """Guard: red if `;` is dropped from the segment separators, which would flag the second ticket as stray prose."""
        self.assertEqual(ck.violations("Ticket: Closes #2; closes #3"), [])
        self.assertEqual(len(ck.violations("Ticket: Closes #2; closes #9", STANDING)), 1)

    def test_each_separator_between_ticket_segments_passes_alone(self) -> None:
        """Guard: red if any of `;`, `,` or `.` is dropped from the segment separators; each is the only link between its two segments."""
        for separator in (";", ",", "."):
            with self.subTest(separator=separator):
                line = f"Ticket: Closes #2{separator} closes #3"
                self.assertEqual(ck.violations(line), [])
                self.assertEqual(len(ck.violations(line.replace("#3", "#9"), STANDING)), 1)

    def test_a_dotted_owner_and_repo_reference_passes_on_the_ticket_line(self) -> None:
        """Guard: red if `.` is dropped from either owner or repo part of the qualified reference."""
        self.assertEqual(ck.violations("Ticket: Closes my.org/my.repo#7"), [])
        self.assertEqual(len(ck.violations("Ticket: Closes my.org/my.repo#7", frozenset({7}))), 1)

    def test_whitespace_around_a_separator_is_optional(self) -> None:
        """Guard: red if either `\\s*` around the separator is dropped."""
        for line in ("Ticket: Closes #2;closes #3", "Ticket: Closes #2 ;closes #3", "Ticket: Closes #2 ; closes #3"):
            with self.subTest(line=line):
                self.assertEqual(ck.violations(line), [])

    def test_a_period_ended_batch_passes(self) -> None:
        self.assertEqual(ck.violations("Ticket: Closes #2. Closes #3."), [])

    def test_a_hyphenated_owner_repo_reference_passes_on_the_ticket_line(self) -> None:
        self.assertEqual(ck.violations("Ticket: Closes my-org/my-repo#7"), [])

    def test_a_keyword_that_is_not_a_leading_form_is_flagged(self) -> None:
        self.assertEqual(ck.violations("Ticket: Fix #2"), [(1, "Fix #2")])


class AStandingTrackerIsNeverClosedByTheTicketLine(unittest.TestCase):
    def test_closes_before_a_standing_tracker_is_flagged(self) -> None:
        self.assertEqual(len(ck.violations("Ticket: Closes #6", STANDING)), 1)

    def test_the_same_line_with_no_standing_set_passes(self) -> None:
        self.assertEqual(ck.violations("Ticket: Closes #6"), [])

    def test_a_batch_naming_a_standing_tracker_second_is_flagged(self) -> None:
        self.assertEqual(len(ck.violations("Ticket: Closes #2, closes #9", STANDING)), 1)


class ThePatternsCompileOnTheDocumentedMinimumPython(unittest.TestCase):
    def test_no_pattern_uses_a_possessive_quantifier_or_atomic_group(self) -> None:
        """Guard: red on a construct Python 3.10, the README minimum, rejects (it arrived in 3.11)."""
        for name in ("PATTERN", "TICKET_LINE", "SEGMENT_AT"):
            with self.subTest(pattern=name):
                source = getattr(ck, name).pattern
                self.assertIsNone(re.search(r"(?<!\\)(?:[*+?}]\+|\(\?>)", source), source)


class EveryHitNamesItsLineAndText(unittest.TestCase):
    def test_a_hit_outside_the_ticket_line_names_its_line_and_text(self) -> None:
        self.assertEqual(ck.violations("a\nb\nit closes #7"), [(3, "closes #7")])

    def test_a_hit_after_the_ticket_form_names_its_line_and_text(self) -> None:
        self.assertEqual(ck.violations("a\nb\nTicket: Closes #2 and fixes #4"), [(3, "fixes #4")])

    def test_a_standing_tracker_hit_names_its_line_and_text(self) -> None:
        self.assertEqual(ck.violations("a\nTicket: Closes #6", STANDING), [(2, "Closes #6")])

    def test_a_ticket_line_with_no_closing_form_still_scans_its_rest(self) -> None:
        self.assertEqual(ck.violations("Ticket: none, fixes #3"), [(1, "fixes #3")])


class EveryReferenceShapeIsFullyRead(unittest.TestCase):
    NUM = "1" + "2"

    def test_a_multi_digit_number_is_a_whole_reference(self) -> None:
        self.assertEqual(ck.violations("closes #" + self.NUM), [(1, "closes #" + self.NUM)])
        self.assertEqual(ck.violations("Ticket: Closes #" + self.NUM, frozenset({int(self.NUM)})), [(1, "Closes #" + self.NUM)])

    def test_a_keyword_with_no_separator_is_flagged(self) -> None:
        self.assertEqual(ck.violations("closes#7"), [(1, "closes#7")])

    def test_an_owner_repo_reference_is_flagged_whole(self) -> None:
        self.assertEqual(ck.violations("fixes acme/widgets#7"), [(1, "fixes acme/widgets#7")])

    def test_an_issue_url_is_flagged_whole(self) -> None:
        url = "https://github.com/acme/widgets/issues/" + self.NUM
        self.assertEqual(ck.violations("resolves " + url), [(1, "resolves " + url)])

    def test_an_owner_repo_reference_on_the_ticket_line_is_allowed(self) -> None:
        self.assertEqual(ck.violations("Ticket: Closes acme/widgets#7"), [])

    def test_a_standing_answer_with_a_multi_digit_number_is_read_whole(self) -> None:
        self.assertEqual(ck.standing_trackers("hanging_epic: " + self.NUM + "\n"), frozenset({int(self.NUM)}))

    def test_an_answer_with_trailing_whitespace_is_read(self) -> None:
        self.assertEqual(ck.standing_trackers("hanging_epic: 7 \r\n"), frozenset({7}))

    def test_a_key_with_a_prefix_is_not_read(self) -> None:
        self.assertEqual(ck.standing_trackers("x_hanging_epic: 7\n"), frozenset())

    def test_an_answer_with_trailing_text_is_not_read(self) -> None:
        self.assertEqual(ck.standing_trackers("hanging_epic: 7 extra\n"), frozenset())

    def test_a_standing_tracker_inside_a_multi_digit_batch_is_flagged(self) -> None:
        self.assertEqual(ck.violations("Ticket: Closes #1, #" + self.NUM, frozenset({int(self.NUM)})), [(1, "Closes #1, #" + self.NUM)])


class StandingTrackersComeFromTheAnswers(unittest.TestCase):
    def test_quoted_and_bare_numbers_are_read(self) -> None:
        answers = "hanging_epic: '8'\npost_merge_review_tracker: 6\nunrelated: 9\n"
        self.assertEqual(ck.standing_trackers(answers), frozenset({8, 6}))

    def test_each_named_answer_is_read(self) -> None:
        names = (
            "post_merge_review_tracker",
            "deferred_ideas_epic",
            "hanging_epic",
            "arch_findings_epic",
            "local_full_suite_evidence_tracker",
        )
        for number, key in enumerate(names, start=1):
            with self.subTest(key=key):
                self.assertEqual(ck.standing_trackers(f"{key}: '{number}'\n"), frozenset({number}))

    def test_an_unfilled_tracker_is_skipped(self) -> None:
        self.assertEqual(ck.standing_trackers("hanging_epic: ''\n"), frozenset())


class TheCommandLine(unittest.TestCase):
    def run_script(self, body: str, answers: str | None = None) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            body_file = Path(tmp) / "body.txt"
            body_file.write_text(body, encoding="utf-8")
            args = [sys.executable, str(SCRIPT), str(body_file)]
            if answers is not None:
                answers_file = Path(tmp) / "answers.yml"
                answers_file.write_text(answers, encoding="utf-8")
                args += ["--answers", str(answers_file)]
            return subprocess.run(args, capture_output=True, text=True, check=False)

    def test_a_clean_body_exits_zero(self) -> None:
        self.assertEqual(self.run_script("Ticket: Closes #2\n").returncode, 0)

    def test_a_hit_exits_one_and_names_the_line(self) -> None:
        result = self.run_script("fine\nnot closed: #7 but close #7\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("line 2", result.stdout)

    def test_the_answers_file_makes_a_standing_tracker_a_hit(self) -> None:
        self.assertEqual(self.run_script("Ticket: Closes #6\n", "post_merge_review_tracker: '6'\n").returncode, 1)

    def test_an_unreadable_body_exits_two(self) -> None:
        self.assertEqual(subprocess.run([sys.executable, str(SCRIPT), "/nonexistent/body"], capture_output=True, check=False).returncode, 2)

    def test_an_unreadable_body_says_so_on_stderr(self) -> None:
        result = subprocess.run([sys.executable, str(SCRIPT), "/nonexistent/body"], capture_output=True, text=True, check=False)
        self.assertIn("cannot read an input", result.stderr)

    def test_a_misspelled_answers_flag_exits_two(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            body = Path(tmp) / "body.txt"
            body.write_text("Ticket: Closes #2\n", encoding="utf-8")
            result = subprocess.run([sys.executable, str(SCRIPT), str(body), "--answer", str(body)], capture_output=True, check=False)
        self.assertEqual(result.returncode, 2)

    def test_a_bad_argument_list_exits_two(self) -> None:
        self.assertEqual(subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, check=False).returncode, 2)


if __name__ == "__main__":
    unittest.main()
