"""Guard tests for check_neutrality_record.py. Standalone: python3 scripts/test_check_neutrality_record.py

Each test names the rule it pins and goes red when that rule is removed alone.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_neutrality_record as guard  # noqa: E402
from check_review_gate import DEFAULT_PR_TEMPLATE, load_pr_template_fields  # noqa: E402

FIELDS = load_pr_template_fields(DEFAULT_PR_TEMPLATE)
REVIEW = (
    "Review: Standards: sub-agent std1 of this thread, review-tier, clean-context — fine. "
    "Spec: sub-agent spec2 of this thread, review-tier, clean-context — fine. "
    "Self-review: sub-agent self3 of this thread, build-tier, clean-context — 1 guards: x; 2 dependents: x; "
    "3 old behaviour: x; 4 class: x; 5 reuse: x; triggers met: none; not triggered: the rest."
)


def body(neutrality: str) -> str:
    return f"Ticket: x\n\nNeutrality: {neutrality}\n\nDoor: two-way. Blast radius: tests.\n\n{REVIEW}\n"


class NeutralityRecord(unittest.TestCase):
    def test_a_distinct_reader_id_passes(self) -> None:
        """Guard: red if a reader that is not a review performer is rejected."""
        self.assertEqual(guard.neutrality_failures(body("hooks passed; read by sub-agent rdr9 of this thread, none raised"), FIELDS), [])

    def test_a_field_with_no_reader_fails(self) -> None:
        """Guard: red if a hook-only Neutrality line passes."""
        self.assertIn("names no fresh reader", " ".join(guard.neutrality_failures(body("hooks passed, none raised"), FIELDS)))

    def test_a_reader_that_is_a_review_performer_fails(self) -> None:
        """Guard: red if the reader id may repeat the Standards, Spec or Self-review id."""
        for reviewer in ("std1", "spec2", "self3"):
            with self.subTest(reviewer=reviewer):
                found = guard.neutrality_failures(body(f"read by sub-agent {reviewer} of this thread, none raised"), FIELDS)
                self.assertIn("only review performers", " ".join(found))

    def test_one_distinct_reader_among_review_ids_passes(self) -> None:
        """Guard: red if every id named must be distinct, not just one."""
        text = "read by sub-agent std1 of this thread and sub-agent rdr9 of this thread"
        self.assertEqual(guard.neutrality_failures(body(text), FIELDS), [])

    def test_a_reader_id_cited_in_findings_text_is_not_a_review_performer(self) -> None:
        """Guard: red if ids are read from a whole review entry rather than its performer slot."""
        text = body("read by sub-agent rdr9 of this thread").replace("— fine. Spec", "— re-run after sub-agent rdr9 of this thread. Spec", 1)
        self.assertIn("rdr9", text.split("Review:")[1])
        self.assertEqual(guard.neutrality_failures(text, FIELDS), [])

    def test_a_reader_id_cited_as_a_superseded_performer_fails(self) -> None:
        """Guard: red if an id that review prose credits with actually having reviewed and found
        something -- not just mentioned -- is not caught, even though it names no performer slot."""
        text = body("read by sub-agent rdr9 of this thread").replace(
            "— fine. Spec", "— a Standards sub-agent (rdr9) flagged a stale example. Spec", 1
        )
        found = guard.neutrality_failures(text, FIELDS)
        self.assertIn("only review performers (rdr9)", " ".join(found))

    def test_a_bare_parenthetical_id_with_no_review_verb_does_not_count(self) -> None:
        """Guard: red if a parenthetical after "sub-agent" that names no review verb (a model or
        tier note, not a citation of a superseded reviewer) is wrongly read as a performer."""
        text = body("read by sub-agent rdr9 of this thread").replace(
            "— fine. Spec", "— sub-agent (rdr9), review-tier, clean-context. Spec", 1
        )
        self.assertEqual(guard.neutrality_failures(text, FIELDS), [])

    def test_a_reader_named_only_inside_an_html_comment_fails(self) -> None:
        """Guard: red if a comment-hidden reader counts."""
        found = guard.neutrality_failures(body("hooks passed <!-- sub-agent rdr9 of this thread -->"), FIELDS)
        self.assertIn("names no fresh reader", " ".join(found))

    def test_readers_that_are_exactly_the_performers_fail(self) -> None:
        """Guard: red if the reader-subset test is strict (`<`), letting a Neutrality line that names exactly the review performers pass."""
        text = body("read by sub-agent std1 of this thread and sub-agent spec2 of this thread").replace("Self-review: sub-agent self3 of this thread, build-tier, clean-context", "Self-review: builder's own, build-tier", 1)
        self.assertNotIn("self3", text)
        self.assertIn("(spec2, std1); the reader must be a separate sub-agent", " ".join(guard.neutrality_failures(text, FIELDS)))

    def test_a_missing_field_fails(self) -> None:
        """Guard: red if a body with no Neutrality field passes."""
        self.assertIn("field missing", " ".join(guard.neutrality_failures(f"Door: two-way.\n\n{REVIEW}\n", FIELDS)))


    def test_a_body_with_no_review_field_still_passes_on_a_reader(self) -> None:
        """Guard: red if a body with no `Review:` field crashes instead of passing a distinct reader."""
        text = "Ticket: x\n\nNeutrality: read by sub-agent rdr9 of this thread\n\nDoor: two-way.\n"
        self.assertEqual(guard.neutrality_failures(text, FIELDS), [])


class Cli(unittest.TestCase):
    def run_cli(self, text: str) -> int:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "body"
            path.write_text(text, encoding="utf-8")
            return subprocess.run([sys.executable, str(Path(guard.__file__)), str(path)], capture_output=True, check=False).returncode

    def test_exit_codes(self) -> None:
        """Guard: red if a failure exits 0 or an unreadable body is not 2."""
        self.assertEqual(self.run_cli(body("read by sub-agent rdr9 of this thread")), 0)
        self.assertEqual(self.run_cli(body("hooks passed")), 1)
        self.assertEqual(subprocess.run([sys.executable, str(Path(guard.__file__)), "/nonexistent/body"], capture_output=True, check=False).returncode, 2)
        self.assertEqual(subprocess.run([sys.executable, str(Path(guard.__file__))], capture_output=True, check=False).returncode, 2)

    def test_a_failure_is_printed_to_stdout(self) -> None:
        """Guard: red if the CLI exits 1 without saying why."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "body"
            path.write_text(body("hooks passed"), encoding="utf-8")
            result = self.run_args(str(path))
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"names no fresh reader", result.stdout)

    def test_both_usage_exits_print_the_usage_to_stderr(self) -> None:
        """Guard: red if a usage exit (no body argument, or a dangling `--pr-template`) returns 2 without saying how to call the script."""
        for args in ((), ("--pr-template",)):
            with self.subTest(args=args):
                result = self.run_args(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"Usage: python3 scripts/check_neutrality_record.py", result.stderr)

    def test_a_body_with_a_non_utf8_byte_is_still_graded(self) -> None:
        """Guard: red if the body is read strictly, so one stray byte makes the whole check exit 2 instead of grading it."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "body"
            path.write_bytes(b"\xff" + body("read by sub-agent rdr9 of this thread").encode("utf-8"))
            self.assertEqual(self.run_args(str(path)).returncode, 0)

    def run_args(self, *args: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run([sys.executable, str(Path(guard.__file__)), *args], capture_output=True, check=False)

    def test_pr_template_option_selects_the_template(self) -> None:
        """Guard: red if `--pr-template` is ignored or a dangling option is accepted."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "body").write_text(body("read by sub-agent rdr9 of this thread"), encoding="utf-8")
            (base / "empty.md").write_text("no fields here\n", encoding="utf-8")
            result = self.run_args("--pr-template", str(base / "empty.md"), str(base / "body"))
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"check_neutrality_record:", result.stderr)
            self.assertIn(b"no `Label:` field", result.stderr)
            self.assertEqual(self.run_args(str(base / "body"), "--pr-template").returncode, 2)
            self.assertEqual(self.run_args("--pr-template", str(DEFAULT_PR_TEMPLATE), str(base / "body")).returncode, 0)


if __name__ == "__main__":
    unittest.main()
