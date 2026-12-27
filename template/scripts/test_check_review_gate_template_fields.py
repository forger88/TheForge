"""Guard tests for check_review_gate.py's PR-template field check, run standalone:
python3 scripts/test_check_review_gate_template_fields.py

Each guard goes red when the control it names is removed or neutered.
"""

from __future__ import annotations

import atexit
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402
import jinja_paths  # noqa: E402
from jinja_paths import render_pr_template  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
# This repository ships the template as a `.jinja` source, whose single and multi-repo renders differ by one field.
_RENDERED = tempfile.TemporaryDirectory()
atexit.register(_RENDERED.cleanup)
SINGLE_TEMPLATE = Path(_RENDERED.name) / "single.md"
MULTI_TEMPLATE = Path(_RENDERED.name) / "multi.md"
SINGLE_TEMPLATE.write_text(render_pr_template(), encoding="utf-8")
MULTI_TEMPLATE.write_text(render_pr_template(multi=True), encoding="utf-8")
REAL_TEMPLATES = [
    SINGLE_TEMPLATE,
    MULTI_TEMPLATE,
    *(
        path
        for path in (
            # Run from this repository's template/ source, the root's own render sits one level up.
            ROOT.parent / ".github" / "pull_request_template.md" if ROOT.name == "template" else ROOT / ".none",
        )
        if path.exists()
    ),
]

# The fields every shipped template carries, in order; a project may add its own beside them.
BASE_FIELDS = [
    "Before", "After", "How", "Ticket", "Requirements", "Process", "Release note",
    "Evidence", "Tests", "Guides", "Door", "Review",
]  # fmt: skip

SMALL_TEMPLATE = """\
<!-- Sets up the layout. Before: not a field, the line starts with a comment. -->

Before: <what a reader sees today>

After: <what a reader sees with this change>

<one sentence on what the change does>

Process: <the policy statement it traces to, or `n/a`>

Door: <one-way or two-way>. Blast radius: <one word>

Review: Standards: <a> Spec: <b> Self-review: <c>
"""

SMALL_BODY = """\
Before: invoices exported one at a time.

After: invoices export in a batch.

Process: n/a

Door: two-way. Blast radius: the export job.

Review: Standards: clean sub-agent. Spec: clean sub-agent. Self-review: builder's own.
"""


def small_fields() -> list[tuple[str, str]]:
    return check_review_gate.parse_template_fields(SMALL_TEMPLATE)


def failures_for(body: str, template: str = SMALL_TEMPLATE) -> list[str]:
    return check_review_gate.template_field_failures(body, check_review_gate.parse_template_fields(template))


def without_field(body: str, label: str) -> str:
    """The body with the paragraph that starts `label:` removed."""
    kept = [p for p in body.split("\n\n") if not p.lower().startswith(label.lower() + ":")]
    assert len(kept) == len(body.split("\n\n")) - 1, label
    return "\n\n".join(kept)


def run_main(body: str, template_path: Path | None) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        body_path, files_path = Path(tmp) / "body.txt", Path(tmp) / "files.txt"
        body_path.write_text(body, encoding="utf-8")
        files_path.write_text("docs/guide.md\n", encoding="utf-8")
        argv = [str(body_path), str(files_path), "2026-01-01"]
        if template_path is not None:
            argv += ["--pr-template", str(template_path)]
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = check_review_gate.main(argv)
        return code, stderr.getvalue()


class ParsedFields(unittest.TestCase):
    def test_the_small_template_parses_in_order_and_skips_comment_and_prose_lines(self) -> None:
        self.assertEqual([label for label, _ in small_fields()], ["Before", "After", "Process", "Door", "Review"])

    def test_a_label_at_the_start_of_a_comment_line_is_not_a_field(self) -> None:
        """Red with comment-stripping removed from parse_template_fields."""
        template = "<!--\nHidden: not a field\n-->\n\nTicket: <n>\n"
        self.assertEqual([label for label, _ in check_review_gate.parse_template_fields(template)], ["Ticket"])

    def test_a_line_starting_lower_case_is_not_a_field(self) -> None:
        """Red with the label's first-letter rule loosened."""
        template = "Ticket: <n>\n\nnote: some prose\n"
        self.assertEqual([label for label, _ in check_review_gate.parse_template_fields(template)], ["Ticket"])

    def test_labels_may_hold_digits_slashes_hyphens_and_spaces_and_end_a_line_or_precede_a_tab(self) -> None:
        """Red with any label character class member, the tab, or the end-of-line alternative removed."""
        template = "Plan B2: <x>\n\nCI/CD: <x>\n\nRoll-back: <x>\n\nBare:\n\nTab:\t<x>\n\nSee:https://example.test\n"
        labels = [label for label, _ in check_review_gate.parse_template_fields(template)]
        self.assertEqual(labels, ["Plan B2", "CI/CD", "Roll-back", "Bare", "Tab"])  # `See:https...` has no space after the colon, so it is prose

    def test_each_real_template_keeps_the_base_fields_in_order(self) -> None:
        self.assertTrue(REAL_TEMPLATES, "no PR template found to check")
        for path in REAL_TEMPLATES:
            labels = [label for label, _ in check_review_gate.parse_template_fields(path.read_text(encoding="utf-8"))]
            positions = [labels.index(field) for field in BASE_FIELDS]
            self.assertEqual(positions, sorted(positions), f"{path}: {labels}")
            self.assertLessEqual(set(labels) - set(BASE_FIELDS), {"Neutrality", "Policy", "Security docs", "Lane"}, f"{path}: {labels}")


class PolicyFieldIsMultiRepoOnly(unittest.TestCase):
    def labels(self, path: Path) -> list[str]:
        return [label for label, _ in check_review_gate.parse_template_fields(path.read_text(encoding="utf-8"))]

    def test_only_the_multi_repo_render_has_a_policy_field_and_it_follows_process(self) -> None:
        self.assertNotIn("Policy", self.labels(SINGLE_TEMPLATE))
        multi = self.labels(MULTI_TEMPLATE)
        self.assertEqual(multi.index("Policy"), multi.index("Process") + 1)

    def test_the_two_renders_differ_by_that_field_alone(self) -> None:
        multi = [label for label in self.labels(MULTI_TEMPLATE) if label != "Policy"]
        self.assertEqual(multi, self.labels(SINGLE_TEMPLATE))

    def test_a_multi_repo_body_without_a_policy_field_fails_the_template_check(self) -> None:
        fields = check_review_gate.load_pr_template_fields(MULTI_TEMPLATE)
        body = "\n\n".join(f"{label}: a real value." for label, _ in fields if label != "Policy")
        self.assertEqual(
            check_review_gate.template_field_failures(body, fields),
            ["PR body: `Policy:` field missing (the PR template has it; SDLC-041)."],
        )


class EachRealTemplateFieldIsRequired(unittest.TestCase):
    def _complete_body(self, fields: list[tuple[str, str]]) -> str:
        paragraphs = [f"{label}: a real value for {label.lower()}." for label, _ in fields]
        return "\n\n".join(paragraphs)

    def test_removing_any_field_in_turn_fails_naming_it(self) -> None:
        for path in REAL_TEMPLATES:
            fields = check_review_gate.load_pr_template_fields(path)
            body = self._complete_body(fields)
            self.assertEqual(check_review_gate.template_field_failures(body, fields), [], path)
            for label, _ in fields:
                if label in check_review_gate.SPECIALISED_FIELDS or label in check_review_gate.OPTIONAL_FIELDS:
                    continue
                failures = check_review_gate.template_field_failures(without_field(body, label), fields)
                self.assertEqual(len(failures), 1, (path, label, failures))
                self.assertIn(f"`{label}:` field missing", failures[0])


class MissingAndUnfilled(unittest.TestCase):
    def test_a_complete_body_passes(self) -> None:
        self.assertEqual(failures_for(SMALL_BODY), [])

    def test_missing_field_fails(self) -> None:
        failures = failures_for(without_field(SMALL_BODY, "Process"))
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Process:` field missing", failures[0])

    def test_labels_match_case_insensitively(self) -> None:
        self.assertEqual(failures_for(SMALL_BODY.replace("Process:", "process:")), [])

    def test_a_label_quoted_mid_line_does_not_count_as_the_field(self) -> None:
        body = without_field(SMALL_BODY, "Process") + "\n\nSee the Process: line of the template."
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Process:` field missing", failures[0])

    def test_a_blank_field_fails(self) -> None:
        failures = failures_for(SMALL_BODY.replace("Process: n/a", "Process:"))
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Process:` field is empty or still the template's placeholder", failures[0])

    def test_a_blank_field_whose_placeholder_has_prose_fails(self) -> None:
        """Red with the blank check removed: Door's placeholder keeps `. Blast radius:` after its spans go."""
        body = SMALL_BODY.replace("Door: two-way. Blast radius: the export job.", "Door:")
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Door:` field is empty or still the template's placeholder", failures[0])

    def test_a_value_that_is_only_a_different_angle_span_fails(self) -> None:
        """Red with the scaffold comparison removed: the span is not the template's own, so only the scaffold sees it."""
        failures = failures_for(SMALL_BODY.replace("Process: n/a", "Process: <my own words go here>"))
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Process:` field is empty or still the template's placeholder", failures[0])

    def test_placeholder_value_fails(self) -> None:
        """Red with the scaffold comparison removed."""
        body = SMALL_BODY.replace("Process: n/a", "Process: <the policy statement it traces to, or `n/a`>")
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Process:` field is empty or still the template's placeholder", failures[0])

    def test_door_scaffold_unfilled_fails(self) -> None:
        """The scaffold of the template's Door line (`<..>. Blast radius: <..>`) is the whole value."""
        body = SMALL_BODY.replace(
            "Door: two-way. Blast radius: the export job.", "Door: <one-way or two-way>. Blast radius: <one word>"
        )
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Door:` field is empty or still the template's placeholder", failures[0])

    def test_a_half_filled_field_keeping_a_template_span_fails(self) -> None:
        """Red with the verbatim-span check removed: the scaffold alone differs from the template's."""
        body = SMALL_BODY.replace(
            "Door: two-way. Blast radius: the export job.", "Door: <one-way or two-way>. Blast radius: the export job."
        )
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Door:` field is empty or still the template's placeholder", failures[0])

    def test_a_real_value_with_its_own_angle_span_passes(self) -> None:
        self.assertEqual(failures_for(SMALL_BODY.replace("Process: n/a", "Process: bumps <NAME> handling")), [])

    def test_a_multi_line_value_counts_until_the_next_field(self) -> None:
        body = SMALL_BODY.replace("Process: n/a", "Process:\nthe rate limiter's statement,\nwrapped over lines")
        self.assertEqual(failures_for(body), [])


class FieldLineShape(unittest.TestCase):
    def test_an_indented_field_line_counts_as_the_field(self) -> None:
        """Red with the leading `[ \\t]*` removed from the field-start pattern."""
        self.assertEqual(failures_for(SMALL_BODY.replace("Process: n/a", "  Process: n/a")), [])

    def test_a_space_before_the_colon_still_counts_as_the_field(self) -> None:
        """Red with the `[ \\t]*` before the colon removed from the field-start pattern."""
        self.assertEqual(failures_for(SMALL_BODY.replace("Process: n/a", "Process : n/a")), [])

    def test_a_lower_case_next_label_ends_the_previous_value(self) -> None:
        """Red with IGNORECASE removed from the boundary pattern: `door:` would be Process's value."""
        body = SMALL_BODY.replace("Process: n/a", "Process:").replace("Door:", "door:")
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Process:` field is empty or still the template's placeholder", failures[0])

    def test_an_indented_next_label_ends_the_previous_value(self) -> None:
        """Red with the leading `[ \\t]*` removed from the boundary pattern."""
        body = SMALL_BODY.replace("Process: n/a", "Process:").replace("Door:", "  Door:")
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Process:` field is empty or still the template's placeholder", failures[0])

    def test_a_space_before_the_next_labels_colon_still_ends_the_previous_value(self) -> None:
        """Red with the `[ \\t]*` before the colon removed from the boundary pattern."""
        body = SMALL_BODY.replace("Process: n/a", "Process:").replace("Door:", "Door :")
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Process:` field is empty or still the template's placeholder", failures[0])


class PlaceholderComparison(unittest.TestCase):
    def test_whitespace_differences_do_not_make_the_scaffold_a_real_value(self) -> None:
        """Red with the whitespace normalisation removed from `_scaffold`: the value's own spans
        differ from the template's, so only the normalised scaffold comparison sees it."""
        body = SMALL_BODY.replace(
            "Door: two-way. Blast radius: the export job.", "Door: <my pick>.  Blast   radius:\n<other>"
        )
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Door:` field is empty or still the template's placeholder", failures[0])

    def test_the_unlabelled_placeholder_sentence_belongs_to_the_field_before_it(self) -> None:
        """Red with a template value cut at its own line end: After's placeholder would lose the sentence."""
        after = dict(small_fields())["After"]
        self.assertIn("<one sentence on what the change does>", after)
        body = SMALL_BODY.replace(
            "After: invoices export in a batch.", "After: <one sentence on what the change does> and more words."
        )
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`After:` field is empty or still the template's placeholder", failures[0])


class NaAndNoneArePassing(unittest.TestCase):
    def test_na_and_none_values_pass(self) -> None:
        for value in ("n/a", "none", "none (internal)"):
            self.assertEqual(failures_for(SMALL_BODY.replace("Process: n/a", f"Process: {value}")), [], value)


class HtmlCommentsDoNotCount(unittest.TestCase):
    def test_field_inside_html_comment_does_not_count(self) -> None:
        """Red with comment-stripping removed from template_field_failures."""
        body = without_field(SMALL_BODY, "Process") + "\n\n<!--\nProcess: n/a\n-->"
        failures = failures_for(body)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Process:` field missing", failures[0])

    def test_comments_are_stripped_non_greedily(self) -> None:
        """Red with the comment pattern made greedy: two comments would swallow the field between them."""
        self.assertEqual(failures_for("<!-- one -->\n\n" + SMALL_BODY + "\n\n<!-- two -->"), [])


class FieldValue(unittest.TestCase):
    """`field_value` is the public reader other guards use for one field's text."""

    def test_the_value_runs_to_the_next_field_and_ignores_comments(self) -> None:
        """Guard: red if the value swallows the next field, or reads text inside an HTML comment."""
        body = "Before: seen <!-- After: hidden -->\n\nAfter: later\n\nProcess: n/a\n"
        self.assertEqual(check_review_gate.field_value(body, "Before", small_fields()), "seen")
        self.assertEqual(check_review_gate.field_value(body, "After", small_fields()), "later")

    def test_a_missing_field_is_none(self) -> None:
        """Guard: red if a missing field reads as an empty string."""
        self.assertIsNone(check_review_gate.field_value("After: later\n", "Before", small_fields()))


class ReviewIsNotReportedTwice(unittest.TestCase):
    def test_review_field_not_double_reported(self) -> None:
        """Red with SPECIALISED_FIELDS emptied: the body would get a template message and check()'s."""
        body = without_field(SMALL_BODY, "Review")
        self.assertEqual(failures_for(body), [])
        code, stderr = run_main(body, self._template_file())
        self.assertEqual(code, 1)
        self.assertEqual(stderr.count("Review: field missing"), 1, stderr)
        self.assertNotIn("`Review:` field", stderr)

    def _template_file(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "template.md"
        path.write_text(SMALL_TEMPLATE, encoding="utf-8")
        return path


class ProjectAddedFieldsAreEnforced(unittest.TestCase):
    def test_project_added_field_is_enforced(self) -> None:
        template = SMALL_TEMPLATE + "\nRollback: <how to undo it>\n"
        failures = failures_for(SMALL_BODY, template)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("`Rollback:` field missing", failures[0])
        self.assertEqual(failures_for(SMALL_BODY + "\n\nRollback: revert the commit.", template), [])


class FailsClosedOnTheTemplate(unittest.TestCase):
    def test_unreadable_or_fieldless_template_fails_closed(self) -> None:
        """Red with the fail-closed branch in main() removed."""
        with tempfile.TemporaryDirectory() as tmp:
            fieldless = Path(tmp) / "fieldless.md"
            fieldless.write_text("Just prose, no field here.\n", encoding="utf-8")
            for path in (Path(tmp) / "missing.md", fieldless):
                code, stderr = run_main(SMALL_BODY, path)
                self.assertEqual(code, 1, path)
                self.assertIn("could not read any field from the PR template", stderr)

    def test_the_default_template_is_the_one_beside_the_scripts_directory(self) -> None:
        self.assertEqual(check_review_gate.DEFAULT_PR_TEMPLATE, ROOT / ".github" / "pull_request_template.md")

    def test_a_missing_option_value_is_a_usage_error(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check_review_gate.main(["body", "files", "--pr-template"]), 2)


class RenderPrTemplateFailsClosed(unittest.TestCase):
    def render(self, text: str, multi: bool) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pull_request_template.md.jinja"
            path.write_text(text, encoding="utf-8")
            with mock.patch.object(jinja_paths, "rendered_or_jinja", return_value=path):
                return render_pr_template(multi=multi)

    def test_a_construct_it_does_not_handle_is_an_error_in_either_mode(self) -> None:
        for construct in ("{% for x in y %}{% endfor %}", "{% if other %}x{% endif %}", "{{ value }}"):
            for multi in (False, True):
                with self.subTest(construct=construct, multi=multi), self.assertRaises(ValueError):
                    self.render(f"Before: x\n{construct}\n", multi)

    def test_only_the_multi_blocks_are_handled(self) -> None:
        text = "Before: x\n{% if repo_mode == 'multi' %}Ticket: y\n{% endif %}After: z\n"
        self.assertEqual(self.render(text, multi=True), "Before: x\nTicket: y\nAfter: z\n")
        self.assertEqual(self.render(text, multi=False), "Before: x\nAfter: z\n")


if __name__ == "__main__":
    unittest.main()
