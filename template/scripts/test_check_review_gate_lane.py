"""Tests for the small-fix lane (SDLC-125): `check_review_gate.py`'s `resumed` context and cross-PR exemption, and
`check_review_gate_lane.py`'s footprint, size, age and reviewer conditions. Each rule goes red when it is removed."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate as gate  # noqa: E402
import check_review_gate_lane as lane  # noqa: E402
from test_check_review_gate import REAL_SELF_REVIEW, body  # noqa: E402

SESSION = "https://example.invalid/session"
TODAY = date(2026, 12, 19)
BEFORE = date(2026, 11, 1)  # before the Self-review shape rule switches on, so the entries stay free prose


def entry(ident: str, context: str = "clean-context") -> str:
    return f"sub-agent {ident} of {SESSION}, build-tier, {context} -- no findings"


def pr(standards: str, spec: str, lane_of: int | None = None, extra: str = "") -> str:
    text = body(entry(standards, "clean-context" if lane_of is None else "resumed"), entry(spec, "clean-context" if lane_of is None else "resumed"), REAL_SELF_REVIEW)
    prefix = f"Lane: small-fix of #{lane_of}\n\n" if lane_of is not None else ""
    return prefix + text + extra


class LaneField(unittest.TestCase):
    def test_a_closed_pr_that_never_merged_is_not_a_chain_round(self) -> None:
        mine = pr("aaa1", "bbb2", lane_of=5)
        earlier = {8: pr("ccc3", "ddd4", lane_of=5), 9: "<!-- closed without merging -->\n" + pr("eee5", "fff6", lane_of=5)}
        self.assertEqual(gate.lane_chain(mine, earlier), [8])

    def test_named_rows_reads_a_hyphenated_id(self) -> None:
        """Guard: red if the lane's row reader stopped following the gate's ID pattern."""
        self.assertEqual(lane._named_rows("Security docs: rows T-API-7, T3a matched — still true\n\nEvidence: x"), {"T-API-7", "T3a"})

    def test_lane_original_reads_every_digit(self) -> None:
        self.assertEqual(gate.lane_original(f"Lane: small-fix of #{1234}\n"), 1234)

    def test_a_test_file_name_must_end_its_module_stem_at_a_dot(self) -> None:
        self.assertTrue(lane._is_test_for("a/foo_test.py", {"foo"}))
        self.assertFalse(lane._is_test_for("a/foo_testing.py", {"foo"}))

    def test_the_dotted_test_and_spec_names_and_a_literal_stem_count(self) -> None:
        self.assertTrue(lane._is_test_for("a/foo.test.ts", {"foo"}))
        self.assertTrue(lane._is_test_for("a/foo.spec.ts", {"foo"}))
        self.assertFalse(lane._is_test_for("a/fooXtest.py", {"foo"}))
        self.assertFalse(lane._is_test_for("a/test_aXb.py", {"a.b"}))
        self.assertFalse(lane._is_test_for("a/aXb_test.py", {"a.b"}))

    def test_an_extension_must_match_whole_not_as_a_prefix(self) -> None:
        """Red if `re.fullmatch` becomes `re.match`: `py` and `js` would match the start of `pyc` and `json`."""
        self.assertFalse(lane._is_test_for("tests/test_foo.json", {"foo"}))
        self.assertFalse(lane._is_test_for("tests/test_foo.pyc", {"foo"}))
        self.assertFalse(lane._is_test_for("tests/foo.test.json", {"foo"}))

    def test_lane_original_reads_the_number(self) -> None:
        self.assertEqual(gate.lane_original("Lane: small-fix of #9\n\nReview: x"), 9)

    def test_lane_original_ignores_n_a_and_html_comments(self) -> None:
        self.assertIsNone(gate.lane_original("Lane: n/a\n"))
        self.assertIsNone(gate.lane_original("<!-- Lane: small-fix of #9 -->\n"))

    def test_lane_is_optional_in_the_template_check_but_an_unfilled_one_fails(self) -> None:
        fields = [("Ticket", "<x>"), ("Lane", "<n/a or small-fix>")]
        self.assertEqual(gate.template_field_failures("Ticket: Closes #1", fields), [])
        self.assertEqual(len(gate.template_field_failures("Ticket: Closes #1\n\nLane: <n/a or small-fix>", fields)), 1)


class ResumedContext(unittest.TestCase):
    def test_axis_slots_marks_a_resumed_tag_set_off_by_dashes(self) -> None:
        dashed = "sub-agent aaa1 of s, build-tier -- resumed -- no findings"
        with mock.patch.object(gate, "review_entries", return_value=(dashed, dashed)):
            slots = gate.axis_slots("ignored")
        self.assertTrue(all(gate.RESUMED_RE.search(slot) for slot in slots.values()))
        self.assertNotIn("findings", slots["Standards"])

    def test_axis_slots_names_both_axes_and_marks_resumed(self) -> None:
        slots = gate.axis_slots(pr("aaa1", "bbb2", lane_of=5))
        self.assertEqual(list(slots), ["Standards", "Spec"])
        self.assertIn("aaa1", slots["Standards"])
        self.assertIn("bbb2", slots["Spec"])
        self.assertTrue(all(gate.RESUMED_RE.search(slot) for slot in slots.values()))
        fresh = gate.axis_slots(pr("aaa1", "bbb2"))
        self.assertFalse(any(gate.RESUMED_RE.search(slot) for slot in fresh.values()))

    def test_resumed_clears_the_axes_only_on_a_lane_pr(self) -> None:
        lane_pr = pr("aaa1", "bbb2", lane_of=5)
        plain = lane_pr.replace("Lane: small-fix of #5\n\n", "")
        self.assertEqual(gate.check(lane_pr, ["scripts/thing.py"], today=BEFORE), [])
        failures = gate.check(plain, ["scripts/thing.py"], today=BEFORE)
        self.assertTrue(failures)
        self.assertIn("resumed", " ".join(failures))

    def test_a_non_resumed_non_clean_entry_still_fails_on_a_lane_pr(self) -> None:
        text = "Lane: small-fix of #5\n\n" + body("sub-agent aaa1 of s, build-tier -- ok", entry("bbb2"), REAL_SELF_REVIEW)
        self.assertTrue(gate.check(text, ["scripts/thing.py"], today=BEFORE))


class CrossPrExemption(unittest.TestCase):
    def original(self) -> str:
        return pr("ccc3", "ddd4")

    def test_a_resumed_id_that_did_the_same_axis_on_the_original_is_exempt(self) -> None:
        self.assertEqual(gate.reused_performer_failures(pr("ccc3", "ddd4", lane_of=5), {5: self.original()}), [])

    def test_the_same_ids_without_a_lane_field_fail(self) -> None:
        plain = pr("ccc3", "ddd4")
        self.assertEqual(len(gate.reused_performer_failures(plain, {5: self.original()})), 1)

    def test_an_id_that_did_the_other_axis_is_not_exempt(self) -> None:
        swapped = pr("ddd4", "ccc3", lane_of=5)
        self.assertTrue(gate.reused_performer_failures(swapped, {5: self.original()}))

    def test_an_id_recorded_clean_context_on_a_lane_pr_is_not_exempt(self) -> None:
        text = "Lane: small-fix of #5\n\n" + body(entry("ccc3"), entry("ddd4"), REAL_SELF_REVIEW)
        self.assertTrue(gate.reused_performer_failures(text, {5: self.original()}))

    def test_an_id_reused_on_an_unrelated_pr_still_fails(self) -> None:
        self.assertTrue(gate.reused_performer_failures(pr("ccc3", "ddd4", lane_of=5), {5: self.original(), 9: pr("ccc3", "zzz9")}))

    def test_every_third_lane_pr_is_a_fresh_round(self) -> None:
        self.assertFalse(gate.lane_round_is_fresh([]))
        self.assertFalse(gate.lane_round_is_fresh([6]))
        self.assertTrue(gate.lane_round_is_fresh([6, 7]))
        earlier = {5: self.original(), 6: pr("ccc3", "ddd4", lane_of=5), 7: pr("ccc3", "ddd4", lane_of=5)}
        self.assertTrue(gate.reused_performer_failures(pr("ccc3", "ddd4", lane_of=5), earlier))


class LaneConditions(unittest.TestCase):
    def test_footprint_accepts_the_original_files_their_twin_tests_and_the_overrides_log(self) -> None:
        original = ["template/scripts/thing.py", "docs/x.md"]
        paths = ["scripts/thing.py", "scripts/test_thing.py", "docs/forge-overrides.md"]
        self.assertEqual(lane.lane_footprint_failures(paths, original, ""), [])

    def test_a_templated_name_original_admits_its_test(self) -> None:
        """Guard: red if the test-stem were read from the raw templated name, refusing the original's own test."""
        original = ["template/scripts/{% if flag == 'on' %}thing.py{% endif %}"]
        self.assertEqual(lane.lane_footprint_failures(["scripts/test_thing.py"], original, ""), [])

    def test_footprint_rejects_a_file_the_original_did_not_touch(self) -> None:
        self.assertEqual(len(lane.lane_footprint_failures(["scripts/other.py"], ["scripts/thing.py"], "")), 1)

    def test_a_test_for_another_module_is_outside_the_footprint(self) -> None:
        self.assertEqual(len(lane.lane_footprint_failures(["scripts/test_other.py"], ["scripts/thing.py"], "")), 1)

    def test_the_threat_model_needs_rows_this_pr_names_inside_the_originals(self) -> None:
        path = "docs/security/threat-model.md"
        named = "Security docs: rows T12 matched, still true"
        none_named = "Security docs: none matched"
        self.assertEqual(len(lane.lane_footprint_failures([path], ["scripts/thing.py"], none_named, named)), 1)
        self.assertEqual(lane.lane_footprint_failures([path], ["scripts/thing.py"], named, named), [])
        self.assertEqual(len(lane.lane_footprint_failures([path], ["scripts/thing.py"], named, "Security docs: rows T12 and T13 matched")), 1)
        self.assertEqual(len(lane.lane_footprint_failures([path], ["scripts/thing.py"], named, none_named)), 1)

    def test_a_test_must_be_named_for_an_original_module_not_merely_contain_its_stem(self) -> None:
        self.assertEqual(len(lane.lane_footprint_failures(["scripts/test_check_review_gate.py"], ["scripts/check.py"], "")), 1)
        self.assertEqual(lane.lane_footprint_failures(["scripts/test_check.py", "web/check_test.ts"], ["scripts/check.py"], ""), [])
        self.assertEqual(len(lane.lane_footprint_failures(["scripts/test_ab.py"], ["scripts/ab.py"], "")), 1)  # stems under three characters never match

    def test_a_resumed_entry_with_no_sub_agent_id_fails(self) -> None:
        text = "Lane: small-fix of #5\n\n" + body("builder, build-tier, resumed -- ok", entry("ddd4", "resumed"), REAL_SELF_REVIEW)
        self.assertTrue(lane.lane_review_failures(text, {5: pr("ccc3", "ddd4")}))

    def test_size_counts_lines_outside_tests_only(self) -> None:
        changes = {"a.py": 80, "test_a.py": 500}
        self.assertEqual(lane.lane_size_failures(["a.py", "test_a.py"], changes), [])
        self.assertEqual(len(lane.lane_size_failures(["a.py", "test_a.py"], {"a.py": 81, "test_a.py": 1})), 1)

    def test_size_fails_closed_on_an_unknown_count(self) -> None:
        self.assertEqual(len(lane.lane_size_failures(["a.py"], {})), 1)

    def test_a_binary_or_malformed_count_is_unknown_and_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            inputs = Cli().inputs(Path(raw))
            Path(inputs[2]).write_text("-\tscripts/thing.py\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(lane.main(["--lane"] + inputs), 1)
            self.assertIn("unknown", err.getvalue())

    def test_age_limit_and_unmerged(self) -> None:
        self.assertEqual(lane.lane_age_failures("2026-12-05T00:00:00Z", TODAY), [])
        self.assertEqual(len(lane.lane_age_failures("2026-12-04T00:00:00Z", TODAY)), 1)
        self.assertEqual(len(lane.lane_age_failures(None, TODAY)), 1)
        self.assertEqual(len(lane.lane_age_failures("garbage", TODAY)), 1)

    def test_a_resumed_id_must_have_done_that_axis_on_the_original(self) -> None:
        earlier = {5: pr("ccc3", "ddd4")}
        self.assertEqual(lane.lane_review_failures(pr("ccc3", "ddd4", lane_of=5), earlier), [])
        self.assertEqual(len(lane.lane_review_failures(pr("ddd4", "ccc3", lane_of=5), earlier)), 2)
        self.assertEqual(len(lane.lane_review_failures(pr("new1", "ddd4", lane_of=5), earlier)), 1)

    def test_a_fresh_round_may_not_resume(self) -> None:
        earlier = {5: pr("ccc3", "ddd4"), 6: pr("ccc3", "ddd4", lane_of=5), 7: pr("ccc3", "ddd4", lane_of=5)}
        self.assertEqual(len(lane.lane_review_failures(pr("ccc3", "ddd4", lane_of=5), earlier)), 2)

    def test_an_original_that_is_itself_a_lane_pr_fails(self) -> None:
        original = {"merged_at": "2026-12-18T00:00:00Z", "body": "Lane: small-fix of #2\n"}
        result = lane.lane_failures(pr("ccc3", "ddd4", lane_of=5), ["a.py"], {"a.py": 1}, original, ["a.py"], {5: original["body"]}, TODAY)
        self.assertTrue(any("itself a lane PR" in item for item in result))

    def test_a_non_lane_body_has_no_lane_failures(self) -> None:
        self.assertEqual(lane.lane_failures(pr("a1", "b2"), ["z.py"], {}, {}, [], {}, TODAY), [])


class Cli(unittest.TestCase):
    def run_main(self, argv: list[str]) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = lane.main(argv)
        return code, err.getvalue()

    def inputs(self, tmp: Path, lines: int = 3) -> list[str]:
        original = pr("ccc3", "ddd4")
        (tmp / "earlier").mkdir()
        (tmp / "earlier" / "5.body").write_text(original, encoding="utf-8")
        files = {
            "body": pr("ccc3", "ddd4", lane_of=5),
            "files": "scripts/thing.py\n",
            "changes": f"{lines}\tscripts/thing.py\n",
            "orig.json": json.dumps({"merged_at": "2026-12-18T00:00:00Z", "body": original}),
            "orig_files": "scripts/thing.py\n",
        }
        for name, text in files.items():
            (tmp / name).write_text(text, encoding="utf-8")
        return [str(tmp / n) for n in ("body", "files", "changes", "orig.json", "orig_files", "earlier")] + [TODAY.isoformat()]

    def test_a_clean_lane_pr_passes_and_an_oversize_one_fails(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            self.assertEqual(self.run_main(["--lane"] + self.inputs(Path(raw)))[0], 0)
        with tempfile.TemporaryDirectory() as raw:
            code, err = self.run_main(["--lane"] + self.inputs(Path(raw), lines=500))
            self.assertEqual(code, 1)
            self.assertIn("line cap", err)

    def test_unreadable_input_fails_closed(self) -> None:
        self.assertEqual(self.run_main(["--lane", "/nope", "/nope", "/nope", "/nope", "/nope", "/nope"])[0], 1)

    def test_lane_original_prints_the_number(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "body"
            path.write_text("Lane: small-fix of #8\n", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(lane.main(["--lane-original", str(path)]), 0)
            self.assertEqual(out.getvalue().strip(), "8")

    def test_bad_usage_exits_two(self) -> None:
        self.assertEqual(self.run_main([])[0], 2)
        self.assertEqual(self.run_main(["--lane"])[0], 2)


class LaneRegexes(unittest.TestCase):
    def test_the_lane_line_is_anchored_spaced_and_ends_at_the_number(self) -> None:
        self.assertIsNone(gate.lane_original("see Lane: small-fix of #5"))
        self.assertIsNone(gate.lane_original("Lane: small-fix of #5x"))
        self.assertEqual(gate.lane_original(" \t Lane:\t small-fix of #5"), 5)
        self.assertEqual(gate.lane_original("Lane:small-fix of #5"), 5)

    def test_the_lane_line_and_the_resumed_tag_ignore_case(self) -> None:
        self.assertEqual(gate.lane_original("lane: Small-Fix of #5"), 5)
        self.assertTrue(gate.RESUMED_RE.search("build-tier, Resumed -- ok"))
        self.assertTrue(gate.is_resumed("sub-agent a1 of s, build-tier, RESUMED -- ok"))

    def test_a_lane_line_inside_a_multi_line_html_comment_is_not_a_lane(self) -> None:
        commented = "Summary\n<!--\nLane: small-fix of #5\n-->\nTests: ok"
        self.assertIsNone(gate.lane_original(commented))
        self.assertEqual(gate.lane_original(commented + "\nLane: small-fix of #7"), 7)

    def test_the_lane_line_is_read_in_any_letter_case(self) -> None:
        for text in ("lane: small-fix of #5", "LANE: SMALL-FIX OF #5", "Lane: Small-Fix of #5"):
            self.assertEqual(gate.lane_original(text), 5, text)

    def test_a_resumed_word_after_the_performer_slot_is_not_the_context_tag(self) -> None:
        self.assertFalse(gate.is_resumed("sub-agent a1 of s, build-tier, clean-context; ok, resumed"))
        self.assertTrue(gate.is_resumed("sub-agent a1 of s, build-tier, resumed; ok"))

    def test_resumed_is_matched_as_a_whole_word_only(self) -> None:
        for text in ("unresumed", "resumed-x", "x-resumed", "resumedly"):
            self.assertIsNone(gate.RESUMED_RE.search(text), text)
        self.assertTrue(gate.RESUMED_RE.search("build-tier, resumed -- ok"))

    def test_a_resumed_context_ends_the_performer_slot(self) -> None:
        self.assertIn("resumed", gate.performer_slot("sub-agent a1 of s, build-tier, resumed -- found nothing"))
        self.assertNotIn("found", gate.performer_slot("sub-agent a1 of s, build-tier, resumed -- found nothing"))

    def test_is_resumed_reads_the_leading_fields_only(self) -> None:
        for text in ("sub-agent a1 of s, build-tier, resumed -- ok", "sub-agent a1 of s -- build-tier -- resumed -- ok", "sub-agent a1 of s, resumed"):
            self.assertTrue(gate.is_resumed(text), text)
        for text in ("sub-agent a1 of s, build-tier, clean-context; checked the fix, resumed",
                     "sub-agent a1 of s, build-tier, clean-context. Found two things, resumed",
                     "sub-agent a1 of s, build-tier, clean-context -- resumed work found", "sub-agent a1 of s, build-tier; resumed", "sub-agent a1 of s, build-tier -- a -- b -- c -- d -- resumed"):
            self.assertFalse(gate.is_resumed(text), text)

    def test_test_paths(self) -> None:
        for path in ("tests/x.py", "a/test/x.py", "a/foo.test.ts", "a/foo.spec.ts", "a/foo_test.go", "a/test_x.py", "test_x.py"):
            self.assertTrue(lane.is_test_path(path), path)
        for path in ("latest.py", "contest_x.py", "a/attest/x.py", "a/foo_testing.go", "a/footest.ts", "a/x.py", "a/test_dir/y.py", "a/x_test.d/y.py", "a/x.test.d/y.py", "a/x.spec.d/y.py"):
            self.assertFalse(lane.is_test_path(path), path)

    def test_every_listed_source_extension_counts_for_each_test_name_shape(self) -> None:
        for ext in ("py", "sh", "js", "mjs", "cjs", "ts", "tsx", "jsx", "go"):
            for path in (f"a/test_x.{ext}", f"a/x_test.{ext}", f"a/x.test.{ext}", f"a/x.spec.{ext}"):
                self.assertTrue(lane.is_test_path(path), path)
        self.assertFalse(lane.is_test_path("a/test_x.rs"))

    def test_each_test_name_shape_is_anchored_and_keeps_its_quantifier(self) -> None:
        for path in ("a/test_x.py.bak", "a/x_test.py.bak", "a/x.test.ts.bak", "a/x.spec.ts.bak", "a/test_.py"):
            self.assertFalse(lane.is_test_path(path), path)
        for path in ("a/_test.py", "a/.test.ts", "a/.spec.ts"):
            self.assertTrue(lane.is_test_path(path), path)

    def test_a_test_shaped_name_in_a_workflow_hook_or_non_source_file_is_not_a_test(self) -> None:
        for path in (
            ".github/workflows/test_check_review_gate.yml",
            "template/.claude/hooks/test_check_review_gate.sh",
            ".claude/hooks/test_check_review_gate.py",
            ".github/tests/x.py",
            "template/scripts/test_check_review_gate.helpers.py",
            "scripts/test_check_review_gate.md",
        ):
            self.assertFalse(lane.is_test_path(path), path)
        self.assertTrue(lane.is_test_path("template/scripts/test_check_review_gate.py"))

    def test_a_misnamed_large_file_neither_joins_the_footprint_nor_escapes_the_size_cap(self) -> None:
        original = ["template/scripts/check_review_gate.py"]
        for path in (".github/workflows/test_check_review_gate.yml", "template/.claude/hooks/test_check_review_gate.sh", "template/scripts/test_check_review_gate.helpers.py"):
            self.assertEqual(len(lane.lane_footprint_failures([path], original, "")), 1, path)
        self.assertEqual(len(lane.lane_size_failures([".claude/hooks/test_x.sh"], {".claude/hooks/test_x.sh": 5000})), 1)
        self.assertEqual(lane.lane_size_failures(["scripts/test_x.py"], {"scripts/test_x.py": 5000}), [])

    def test_a_three_character_stem_counts(self) -> None:
        self.assertEqual(lane.lane_footprint_failures(["scripts/test_abc.py"], ["scripts/abc.py"], ""), [])

    def test_the_threat_model_allowance_never_covers_another_file(self) -> None:
        named = "Security docs: rows T12 matched, still true"
        self.assertEqual(len(lane.lane_footprint_failures(["scripts/other.py"], ["scripts/thing.py"], named, named)), 1)


class ChainAndExemption(unittest.TestCase):
    def test_an_earlier_lane_pr_in_the_chain_exempts_its_resumed_ids_on_the_second_round(self) -> None:
        earlier = {5: pr("ccc3", "ddd4"), 6: pr("ccc3", "ddd4", lane_of=5)}
        self.assertEqual(gate.reused_performer_failures(pr("ccc3", "ddd4", lane_of=5), earlier), [])

    def test_a_non_lane_body_has_no_chain(self) -> None:
        self.assertEqual(gate.lane_chain(pr("a1", "b2"), {5: pr("c3", "d4"), 6: pr("e5", "f6")}), [])

    def test_resumed_wording_without_a_lane_field_exempts_nothing(self) -> None:
        plain = body(entry("ccc3", "resumed"), entry("ddd4", "resumed"), REAL_SELF_REVIEW)
        self.assertEqual(len(gate.reused_performer_failures(plain, {5: pr("ccc3", "ddd4")})), 1)

    def test_a_clean_context_entry_on_a_fresh_round_is_not_a_resume_failure(self) -> None:
        earlier = {5: pr("ccc3", "ddd4"), 6: pr("ccc3", "ddd4", lane_of=5), 7: pr("ccc3", "ddd4", lane_of=5)}
        fresh = "Lane: small-fix of #5\n\n" + body(entry("new1"), entry("new2"), REAL_SELF_REVIEW)
        self.assertEqual(lane.lane_review_failures(fresh, earlier), [])

    def test_an_original_body_of_null_is_read_as_empty(self) -> None:
        original = {"merged_at": "2026-12-18T00:00:00Z", "body": None}
        self.assertEqual(lane.lane_failures(pr("ccc3", "ddd4", lane_of=5), ["a.py"], {"a.py": 1}, original, ["a.py"], {5: pr("ccc3", "ddd4")}, TODAY), [])


class RunAsScript(unittest.TestCase):
    def test_the_file_runs_its_main_when_executed(self) -> None:
        import subprocess
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "body"
            path.write_text("Lane: small-fix of #8\n", encoding="utf-8")
            done = subprocess.run([sys.executable, str(Path(lane.__file__)), "--lane-original", str(path)], capture_output=True, text=True, cwd=Path(lane.__file__).parent)
            self.assertEqual((done.returncode, done.stdout.strip()), (0, "8"))


class MoreCli(Cli):
    def test_lane_original_takes_exactly_one_argument(self) -> None:
        self.assertEqual(self.run_main(["--lane-original"])[0], 2)
        self.assertEqual(self.run_main(["--lane-original", "a", "b"])[0], 2)

    def test_an_unknown_mode_is_a_usage_error_that_prints_the_usage(self) -> None:
        code, err = self.run_main(["--bogus", "x"])
        self.assertEqual(code, 2)
        self.assertIn("usage", err)
        self.assertIn("--lane-original BODY_FILE", err)

    def test_the_date_defaults_to_today_and_a_bad_date_fails_closed_with_a_message(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            inputs = self.inputs(Path(raw))
            Path(inputs[3]).write_text(json.dumps({"merged_at": "2020-01-01T00:00:00Z", "body": pr("ccc3", "ddd4")}), encoding="utf-8")
            code, err = self.run_main(["--lane"] + inputs[:6])
            self.assertEqual(code, 1)  # the original merged in 2020, so the real today is far past the age limit
            self.assertIn("days ago", err)
            code, err = self.run_main(["--lane"] + inputs[:6] + ["not-a-date"])
            self.assertEqual(code, 1)
            self.assertIn("could not read its input", err)

    def test_a_clean_lane_check_prints_no_failure(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, err = self.run_main(["--lane"] + self.inputs(Path(raw)))
            self.assertEqual((code, err), (0, ""))


if __name__ == "__main__":
    unittest.main()
