"""Guard tests for the guard_rules.py Evidence-summary check (`.forge/review-gate.md`, "A guard-script change runs guard_rules.py before merge")."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402

FIELDS = [("Evidence", "<the command that went red then green>"), ("Tests", "<scoped test commands>")]
SUMMARY = "guard-rules @ abc1234 (base def5678): scripts/check_pins.py 3 rules on changed lines: 3 red, 0 green, 0 manual; command: python3 scripts/guard_rules.py"


class GuardRulesSummaryRegex(unittest.TestCase):
    """Isolates each construct of `GUARD_RULES_SUMMARY_RE` against the real regex, so a mutant
    weakening any one of them goes red here instead of staying green against only the
    full-summary-string tests below."""

    def test_the_first_sha_rejects_a_non_hex_character(self) -> None:
        """Guard: red if the first sha's class widened from `[0-9a-f]` to `\\S`."""
        self.assertIsNone(check_review_gate.GUARD_RULES_SUMMARY_RE.search("guard-rules @ !abc (base abcd1234): x"))

    def test_the_first_sha_needs_at_least_four_characters(self) -> None:
        """Guard: red if the first sha's `{4,40}` lower bound dropped to `{1,40}`."""
        self.assertIsNone(check_review_gate.GUARD_RULES_SUMMARY_RE.search("guard-rules @ ab (base abcd1234): x"))

    def test_the_first_sha_has_an_upper_bound_of_forty_characters(self) -> None:
        """Guard: red if the first sha's `{4,40}` upper bound dropped (quantifier changed to `+`)."""
        text = f"guard-rules @ {'a' * 45} (base abcd1234): x"
        self.assertIsNone(check_review_gate.GUARD_RULES_SUMMARY_RE.search(text))

    def test_the_first_sha_rejects_an_underscore(self) -> None:
        """Guard: red if the first sha's class widened from `[0-9a-f]` to `\\w` (quantifier unchanged)."""
        self.assertIsNone(check_review_gate.GUARD_RULES_SUMMARY_RE.search("guard-rules @ ab_d (base abcd1234): x"))

    def test_allows_zero_whitespace_before_the_base_parenthesis(self) -> None:
        """Guard: red if the `\\s*` before `(base` tightened to a single literal space."""
        self.assertIsNotNone(check_review_gate.GUARD_RULES_SUMMARY_RE.search("guard-rules @ abcd1234(base 12345678): x"))

    def test_requires_the_literal_base_parenthesis(self) -> None:
        """Guard: red if `\\s*\\(base [0-9a-f]{4,40}\\)` were replaced wholesale by `.*`."""
        self.assertIsNone(check_review_gate.GUARD_RULES_SUMMARY_RE.search("guard-rules @ abcd1234 no parens here: x"))

    def test_the_base_sha_has_an_upper_bound_of_forty_characters(self) -> None:
        """Guard: red if the base sha's `{4,40}` upper bound dropped (quantifier changed to `+`)."""
        text = f"guard-rules @ abcd1234 (base {'a' * 45}): x"
        self.assertIsNone(check_review_gate.GUARD_RULES_SUMMARY_RE.search(text))

    def test_the_base_sha_rejects_a_non_hex_character(self) -> None:
        """Guard: red if the base sha's class widened from `[0-9a-f]` to `\\S` (quantifier unchanged)."""
        self.assertIsNone(check_review_gate.GUARD_RULES_SUMMARY_RE.search("guard-rules @ abcd1234 (base !bcd): x"))

    def test_the_trailing_colon_is_required(self) -> None:
        """Guard: red if the trailing `\\s*:` were dropped entirely, so nothing is required after `(base ...)`."""
        self.assertIsNone(check_review_gate.GUARD_RULES_SUMMARY_RE.search("guard-rules @ abcd1234 (base 12345678) and that's it"))

    def test_the_trailing_colon_allows_whitespace_before_it(self) -> None:
        """Guard: red if the trailing `\\s*:` were tightened to a bare `:` (no whitespace allowed first)."""
        self.assertIsNotNone(check_review_gate.GUARD_RULES_SUMMARY_RE.search("guard-rules @ abcd1234 (base 12345678)  : x"))


class GuardRulesTargets(unittest.TestCase):
    def test_a_root_or_template_scripts_py_file_is_a_target(self) -> None:
        self.assertEqual(
            check_review_gate.guard_rules_targets(["scripts/check_pins.py", "template/scripts/check_pins.py"]),
            ["scripts/check_pins.py", "template/scripts/check_pins.py"],
        )

    def test_a_test_file_is_never_a_target(self) -> None:
        """Guard: red if a test file were graded as the guard script it tests, doubling the Evidence demand."""
        self.assertEqual(check_review_gate.guard_rules_targets(["scripts/test_check_pins.py"]), [])

    def test_a_non_python_file_under_a_script_dir_is_not_a_target(self) -> None:
        self.assertEqual(check_review_gate.guard_rules_targets(["scripts/check_pins.sh"]), [])

    def test_a_python_file_outside_the_two_script_dirs_is_not_a_target(self) -> None:
        self.assertEqual(check_review_gate.guard_rules_targets(["docs/tools/process_map.py"]), [])

    def test_a_templated_name_script_is_a_target(self) -> None:
        """Guard: red if the selector matched `.py` on the raw file name, skipping a name wrapped in a Jinja conditional."""
        path = "template/scripts/{% if flag == 'on' %}tool.py{% endif %}"
        self.assertEqual(check_review_gate.guard_rules_targets([path]), [path])

    def test_a_python_jinja_template_is_a_target_but_a_jinja_test_file_is_not(self) -> None:
        """Guard: red if the selector read the raw `.py.jinja` name, so a changed templated guard script needed no summary."""
        path = "template/scripts/tool.py.jinja"
        self.assertEqual(check_review_gate.guard_rules_targets([path, "scripts/test_tool.py.jinja", "scripts/tool.sh.jinja"]), [path])
        wrapped = "template/scripts/{% if flag == 'on' %}tool.py{% endif %}.jinja"
        self.assertEqual(check_review_gate.guard_rules_targets([wrapped]), [wrapped])

    def test_a_templated_name_test_file_is_not_a_target(self) -> None:
        """Guard: red if the test-file exclusion read the raw templated name, so its `test_` prefix went unseen."""
        self.assertEqual(check_review_gate.guard_rules_targets(["scripts/{% if flag == 'on' %}test_tool.py{% endif %}"]), [])

    def test_a_name_that_is_not_one_wrapper_around_a_plain_name_is_left_unchanged(self) -> None:
        """Guard: red if the wrapper pattern accepted a brace or percent sign in the wrapped name, or a keyword that only starts with `if`."""
        for name in ("{% if x %}a{b.py{% endif %}", "{% if x %}a}b.py{% endif %}", "{% if x %}a%b.py{% endif %}", "{% iffy x %}a.py{% endif %}"):
            self.assertEqual(check_review_gate.rendered_file_name(name), name)

    def test_a_templated_name_that_renders_non_python_is_not_a_target(self) -> None:
        self.assertEqual(check_review_gate.guard_rules_targets(["scripts/{% if flag == 'on' %}tool.sh{% endif %}"]), [])

    def test_no_changed_files_is_no_targets(self) -> None:
        self.assertEqual(check_review_gate.guard_rules_targets([]), [])


class GuardRulesEvidenceFailures(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.scripts = Path(tmp.name)

    def put_helper(self) -> None:
        (self.scripts / "guard_rules.py").write_text("# stand-in\n", encoding="utf-8")

    def test_no_helper_present_is_a_no_op_even_with_a_changed_guard_script_and_no_evidence(self) -> None:
        """Guard: red if a consuming project with no guard_rules.py were failed for a summary it has no tool to produce."""
        failures = check_review_gate.guard_rules_evidence_failures("Evidence: n/a\n", FIELDS, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(failures, [])

    def test_helper_present_but_no_changed_guard_script_is_a_no_op(self) -> None:
        self.put_helper()
        failures = check_review_gate.guard_rules_evidence_failures("Evidence: n/a\n", FIELDS, ["docs/tools/process_map.py"], self.scripts)
        self.assertEqual(failures, [])

    def test_a_template_with_no_evidence_field_at_all_is_a_no_op(self) -> None:
        """Guard: red if a template whose field list never declares `Evidence` were graded against one anyway."""
        self.put_helper()
        fields = [("Tests", "<scoped test commands>")]
        failures = check_review_gate.guard_rules_evidence_failures("Tests: pytest: 3 passed\n", fields, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(failures, [])

    def test_a_changed_guard_script_with_no_evidence_field_fails(self) -> None:
        self.put_helper()
        failures = check_review_gate.guard_rules_evidence_failures("Tests: pytest: 3 passed\n", FIELDS, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(len(failures), 1)
        self.assertIn("scripts/check_pins.py", failures[0])

    def test_the_failure_message_text_is_exact(self) -> None:
        """Guard: red if the message text were reworded freely -- only the changed-script path list is
        asserted elsewhere, so a reword with no test pinning the exact wording would stay green."""
        self.put_helper()
        failures = check_review_gate.guard_rules_evidence_failures("Tests: pytest: 3 passed\n", FIELDS, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(
            failures,
            [
                'PR body: `Evidence:` has no `guard_rules.py` summary line ("guard-rules @ <sha> (base <sha>): ...") '
                "for the changed guard script(s) scripts/check_pins.py; run `python3 scripts/guard_rules.py` and paste its last "
                'line (.forge/review-gate.md, "A guard-script change runs guard_rules.py before merge").'
            ],
        )

    def test_evidence_with_the_summary_but_also_the_bare_placeholder_span_still_fails(self) -> None:
        """Guard: red if the unfilled-placeholder-span check were dropped, letting a bare span ride along with a real summary."""
        self.put_helper()
        body = f"Evidence: {FIELDS[0][1]} {SUMMARY}\n"
        failures = check_review_gate.guard_rules_evidence_failures(body, FIELDS, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(len(failures), 1)

    def test_a_changed_guard_script_with_the_template_placeholder_still_in_evidence_fails(self) -> None:
        self.put_helper()
        body = f"Evidence: {FIELDS[0][1]}\n"
        failures = check_review_gate.guard_rules_evidence_failures(body, FIELDS, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(len(failures), 1)

    def test_a_changed_guard_script_with_evidence_text_but_no_guard_rules_summary_line_fails(self) -> None:
        """Guard: red if an unrelated red/green claim in Evidence were mistaken for the helper's own output."""
        self.put_helper()
        body = "Evidence: ran the test suite, it passed.\n"
        failures = check_review_gate.guard_rules_evidence_failures(body, FIELDS, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(len(failures), 1)

    def test_a_changed_guard_script_with_the_real_summary_line_passes(self) -> None:
        self.put_helper()
        body = f"Evidence: {SUMMARY}\n"
        failures = check_review_gate.guard_rules_evidence_failures(body, FIELDS, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(failures, [])

    def test_the_summary_line_passes_among_other_evidence_prose(self) -> None:
        self.put_helper()
        body = f"Evidence: also ran the dead-code guard, clean. {SUMMARY}\n"
        failures = check_review_gate.guard_rules_evidence_failures(body, FIELDS, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(failures, [])

    def test_a_summary_line_for_a_different_tool_name_does_not_match(self) -> None:
        """Guard: red if the regex matched any `@ <sha> (base <sha>):` shape rather than requiring the literal `guard-rules` word."""
        self.put_helper()
        body = "Evidence: other-tool @ abc1234 (base def5678): 1 red\n"
        failures = check_review_gate.guard_rules_evidence_failures(body, FIELDS, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(len(failures), 1)

    def test_a_full_forty_character_sha_is_accepted_for_both_shas(self) -> None:
        """Guard: red if either sha's upper bound narrowed from `{4,40}` to `{4,39}`, which would
        refuse a full 40-character hex sha -- the length git's own `rev-parse` can print and this
        helper is not guaranteed to abbreviate."""
        self.put_helper()
        full_sha = "a" * 40
        other_full_sha = "b" * 40
        body = f"Evidence: guard-rules @ {full_sha} (base {other_full_sha}): 1 red\n"
        failures = check_review_gate.guard_rules_evidence_failures(body, FIELDS, ["scripts/check_pins.py"], self.scripts)
        self.assertEqual(failures, [])


class MainWiresTheCheckIn(unittest.TestCase):
    """`main()`'s own wiring: it must call `guard_rules_evidence_failures` and surface what it returns.

    `guard_rules_evidence_failures` is itself feature-detected on a real sibling `guard_rules.py`
    (covered directly above); mocking it here, as `MainRunsTheCheck` does for `load_coverage_modules`
    in the governed-fields tests, checks the wiring without needing a real sibling file next to
    whichever copy of this module the test happens to import.
    """

    # A passing Review field, otherwise unrelated to this check, so the rest of the gate doesn't
    # mask what `guard_rules_evidence_failures` itself contributed to `main()`'s result.
    REVIEW = (
        "Review: Standards: sub-agent a1b2c3 of this thread, build-tier, clean-context, no findings.\n"
        "Spec: sub-agent d4e5f6 of this thread, build-tier, clean-context, no findings.\n"
        "Self-review: builder's own, build-tier; 1 guards: n/a, no guard touched; 2 dependents: n/a, nothing depends on this; "
        "3 old behaviour: n/a, unchanged; 4 class: n/a, not a fix; 5 reuse: n/a, nothing to reuse; triggers met: none.\n"
    )

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "template.md").write_text("Evidence: <e>\n\nTests: <t>\n\nReview: Standards: <perf>\nSpec: <perf>\nSelf-review: <perf>\n", encoding="utf-8")

    def run_main(self, body: str, paths: list[str]) -> tuple[int, str]:
        (self.tmp / "body.txt").write_text(body + self.REVIEW, encoding="utf-8")
        (self.tmp / "files.txt").write_text("\n".join(paths) + "\n", encoding="utf-8")
        argv = [str(self.tmp / "body.txt"), str(self.tmp / "files.txt"), "--pr-template", str(self.tmp / "template.md"), "--values-root", str(self.tmp)]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = check_review_gate.main(argv)
        return code, err.getvalue()

    def test_a_reported_guard_rules_failure_fails_through_main(self) -> None:
        """Guard: red if `main()` never calls the check."""
        with mock.patch.object(check_review_gate, "guard_rules_evidence_failures", return_value=["PR body: no guard-rules summary for scripts/check_pins.py."]):
            code, err = self.run_main("Evidence: ran it, passed\n\nTests: x\n\n", ["scripts/check_pins.py"])
        self.assertIn("no guard-rules summary", err)
        self.assertEqual(code, 1)

    def test_a_clean_result_leaves_main_unaffected(self) -> None:
        with mock.patch.object(check_review_gate, "guard_rules_evidence_failures", return_value=[]):
            code, err = self.run_main("Evidence: ran it, passed\n\nTests: x\n\n", ["scripts/check_pins.py"])
        self.assertEqual(err, "")
        self.assertEqual(code, 0)

    def test_scripts_dir_passed_is_the_modules_own_directory(self) -> None:
        """Guard: red if `main()`'s `scripts_dir` argument were computed any other way than the
        checked module's own directory -- for example a hardcoded or unrelated path, which would
        make the real sibling-file feature-detect check the wrong directory."""
        captured: dict[str, Path] = {}

        def fake(body: str, fields: list[tuple[str, str]], paths: list[str], scripts_dir: Path) -> list[str]:
            captured["scripts_dir"] = scripts_dir
            return []

        with mock.patch.object(check_review_gate, "guard_rules_evidence_failures", side_effect=fake):
            self.run_main("Evidence: ran it, passed\n\nTests: x\n\n", ["scripts/check_pins.py"])
        self.assertEqual(captured["scripts_dir"], Path(check_review_gate.__file__).resolve().parent)


if __name__ == "__main__":
    unittest.main()
