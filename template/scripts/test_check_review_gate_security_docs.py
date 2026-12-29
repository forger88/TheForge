"""Guard tests for the `Security docs:` check: how a PR deals with the threat-model rows it matches."""

from __future__ import annotations

import re
import sys
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402

ON = check_review_gate.SECURITY_DOCS_REQUIRED_FROM
FIELDS = [("Evidence", "<cmd>"), ("Security docs", "<one of the shapes>"), ("Review", "<who>")]
MODELS = {"opus": {"review", "design"}, "sonnet": {"build"}, "haiku": {"mechanical"}}
REVIEW = (
    "Review: Standards: sub-agent s1 of this thread, build-tier, clean-context — ok. Spec: sub-agent s2 of this thread, "
    "build-tier, clean-context — ok. Self-review: this thread, build-tier, builder's own — 1 guards: n/a, none; triggers met: none.\n"
)
DELTA = "delta — sub-agent d1 of this thread — design-tier — claude-opus-5-5 — rows T1, T2"


def failures(value: str | None = "none matched", paths: list[str] | None = None, matched: set[str] | None = None, today: date = ON) -> list[str]:
    body = "Evidence: x\n\n" + (f"Security docs: {value}\n\n" if value is not None else "") + REVIEW
    return check_review_gate.security_docs_failures(body, FIELDS, paths or ["scripts/a.py"], matched, MODELS, today)


class WhenItApplies(unittest.TestCase):
    def test_the_check_switches_on_the_documented_date(self) -> None:
        self.assertEqual(ON, date(2026, 12, 20))

    def test_off_the_day_before(self) -> None:
        self.assertEqual(failures(None, today=ON - timedelta(days=1)), [])

    def test_a_template_without_the_field_skips_it(self) -> None:
        """Guard: red if the check ran against a template that has no such field."""
        self.assertEqual(check_review_gate.security_docs_failures("x", [("Evidence", "<c>")], [], set(), MODELS, ON), [])

    def test_a_missing_field_fails(self) -> None:
        """Guard: red if a missing field passed."""
        self.assertEqual(len(failures(None)), 1)

    def test_a_placeholder_field_fails(self) -> None:
        self.assertEqual(len(failures("<one of the shapes>")), 1)

    def test_an_unknown_shape_fails(self) -> None:
        """Guard: red if any free text were accepted."""
        self.assertIn("must open with", failures("all fine")[0])


class RowIdShape(unittest.TestCase):
    """Guard: red if the row-ID pattern lost a letter count, a digit count or the suffix."""

    def test_the_shapes_it_reads(self) -> None:
        found = check_review_gate.THREAT_ROW_ID_RE.findall("ABC123 T12 B6 T1a X9b")
        self.assertEqual(found, ["ABC123", "T12", "B6", "T1a", "X9b"])

    def test_the_shapes_it_leaves(self) -> None:
        self.assertEqual(check_review_gate.THREAT_ROW_ID_RE.findall("ABCD1 T1ab t1"), [])


    def test_hyphenated_ids_are_found_and_requirement_style_ids_left(self) -> None:
        """Guard: red if the gate's regex lost the hyphenated branch or stopped requiring a segment."""
        found = check_review_gate.THREAT_ROW_ID_RE.findall("T-API-7 T-DB-4a REQ-001 SHA-256 T3")
        self.assertEqual(found, ["T-API-7", "T-DB-4a", "T3"])

    def test_the_gate_and_the_matcher_read_the_same_ids(self) -> None:
        """Guard: red if either module copied its own ID literal again."""
        sample = "T1 T3a B11 ABC1 T-API-7 T-AUTH-12a T-DB-4 REQ-001 SHA-256 UTF-8 T1xyz T-API-7xyz"
        import threat_model_match

        pattern = re.compile(rf"\b{threat_model_match.ROW_ID}\b")
        self.assertEqual(check_review_gate.THREAT_ROW_ID_RE.findall(sample), pattern.findall(sample))
        self.assertEqual(check_review_gate.THREAT_ROW_ID_RE.pattern, pattern.pattern)

    def test_a_long_run_of_segments_is_scanned_in_linear_time(self) -> None:
        """Guard: red if the segment count cap were removed from the shared pattern."""
        import time

        start = time.monotonic()
        check_review_gate.THREAT_ROW_ID_RE.findall("T" + "-A" * 20000 + "x")
        self.assertLess(time.monotonic() - start, 1.0)

    def test_a_hyphenated_row_matched_by_identifier_fails_none_matched_and_passes_when_named(self) -> None:
        """Guard: red if the matcher and the gate disagreed on hyphenated IDs end to end."""
        import threat_model_match

        rows = threat_model_match.parse_rows("| T-API-7 | `check_thing` |\n")
        matched = threat_model_match.match_rows(rows, ["scripts/a.py"], "+def check_thing():\n")
        self.assertEqual(matched, {"T-API-7"})
        self.assertIn("says none matched", failures("none matched", matched=matched)[0])
        self.assertEqual(failures("rows T-API-7 matched — still true: unchanged", matched=matched), [])


class FieldReading(unittest.TestCase):
    def test_a_missing_field_is_reported_as_missing(self) -> None:
        """Guard: red if the unfilled test were dropped, so a missing field fell through to the shape message."""
        self.assertIn("missing or still", failures(None)[0])

    def test_a_placeholder_is_reported_as_a_placeholder(self) -> None:
        self.assertIn("missing or still", failures("<one of the shapes>")[0])

    def test_the_template_field_check_leaves_the_field_to_this_check(self) -> None:
        """Guard: red if `Security docs` left SPECIALISED_FIELDS, so the template check reported it before the switch-on date."""
        out = check_review_gate.template_field_failures("Evidence: x\n", FIELDS)
        self.assertFalse(any("Security docs" in f for f in out))

    def test_a_row_id_is_not_read_inside_a_longer_word(self) -> None:
        """Guard: red if either word boundary of the row ID pattern were dropped."""
        self.assertEqual(len(failures("rows xT1 matched \u2014 still true: x", matched={"T1"})), 1)
        self.assertEqual(len(failures("rows T1ab matched \u2014 still true: x", matched={"T1a"})), 1)

    def test_a_review_less_body_still_grades_a_delta(self) -> None:
        """Guard: red if a body with no Review field crashed the performer comparison."""
        body = f"Evidence: x\n\nSecurity docs: {DELTA}\n"
        self.assertEqual(check_review_gate.security_docs_failures(body, FIELDS, ["scripts/a.py"], {"T1", "T2"}, MODELS, ON), [])


class Shapes(unittest.TestCase):
    def test_none_matched_passes_when_nothing_matched(self) -> None:
        self.assertEqual(failures("none matched", matched=set()), [])

    def test_none_matched_with_matches_fails(self) -> None:
        """Guard: red if `none matched` were accepted with matched rows."""
        out = failures("none matched", matched={"T1"})
        self.assertEqual(len(out), 1)
        self.assertIn("says none matched", out[0])

    def test_rows_still_true_passes_when_every_row_is_named(self) -> None:
        self.assertEqual(failures("rows T1, T2 matched — still true: both unchanged", matched={"T1", "T2"}), [])

    def test_a_row_left_unnamed_fails(self) -> None:
        """Guard: red if the named rows were not compared to the matched rows."""
        out = failures("rows T1 matched — still true: unchanged", matched={"T1", "T2"})
        self.assertEqual(len(out), 1)
        self.assertIn("T2", out[0])

    def test_an_unmade_match_skips_the_row_rules(self) -> None:
        self.assertEqual(failures("none matched", matched=None), [])

    def test_a_lettered_row_id_is_read_whole(self) -> None:
        """Guard: red if `T44a` were read as `T44`."""
        self.assertEqual(len(failures("rows T44 matched — still true: x", matched={"T44a"})), 1)

    def test_a_citation_correction_names_its_rows(self) -> None:
        self.assertEqual(failures("citation correction — rows T1", matched={"T1"}), [])

    def test_a_design_exit_names_its_rows(self) -> None:
        self.assertEqual(failures("design-exit — pass p1 — rows T1", matched={"T1"}), [])


class ShapeIsReadAfterTrimmingAndFolding(unittest.TestCase):
    def test_a_capitalised_shape_is_read(self) -> None:
        """Guard: red if the shape were compared without lower-casing, so `None matched` or `Rows T1 ...` was rejected."""
        self.assertEqual(failures("None matched", matched=set()), [])
        self.assertEqual(failures("Rows T1 matched \u2014 still true: x", matched={"T1"}), [])
        self.assertEqual(failures("DELTA \u2014 sub-agent d1 of this thread \u2014 design-tier \u2014 claude-opus-5-5 \u2014 rows T1", matched={"T1"}), [])

    def test_markdown_dressing_around_the_shape_is_trimmed(self) -> None:
        """Guard: red if the value were not trimmed of dressing and spaces, so a backticked or bold shape was rejected."""
        for value in ("`none matched`", "**none matched**", "_none matched_", "  none matched", "`None matched` ", "  `none matched`", "` none matched `"):
            with self.subTest(value=value):
                self.assertEqual(failures(value, matched=set()), [])
        self.assertEqual(failures("**Rows T1 matched** \u2014 still true: x", matched={"T1"}), [])

    def test_dressing_inside_the_shape_is_not_trimmed(self) -> None:
        """Guard: red if the trim reached inside the value, so a shape broken by dressing read as the shape."""
        self.assertTrue(failures("none` matched", matched=set()))


class SecurityDocChanges(unittest.TestCase):
    def test_a_changed_security_doc_needs_an_edit_shape(self) -> None:
        """Guard: red if a security-doc edit passed with `none matched`."""
        out = failures("none matched", paths=["docs/security/threat-model.md"])
        self.assertEqual(len(out), 1)
        self.assertIn("docs/security/", out[0])

    def test_each_edit_shape_is_allowed_with_a_changed_security_doc(self) -> None:
        paths = ["docs/security/threat-model.md"]
        for value in (DELTA, "citation correction — rows T1", "design-exit — pass p1 — rows T1", DELTA.replace("delta", "fold").replace(" — rows T1, T2", "")):
            with self.subTest(value=value):
                self.assertEqual(failures(value, paths=paths, matched=set()), [])


class Performer(unittest.TestCase):
    def test_a_delta_by_a_design_tier_sub_agent_passes(self) -> None:
        self.assertEqual(failures(DELTA, matched={"T1"}), [])

    def test_a_delta_with_a_build_tier_performer_fails(self) -> None:
        """Guard: red if the design-tier requirement were dropped."""
        out = failures(DELTA.replace("design-tier — claude-opus-5-5", "build-tier — claude-sonnet-5-5"), matched={"T1"})
        self.assertTrue(any("design-tier" in f for f in out))

    def test_a_delta_with_no_tier_fails(self) -> None:
        self.assertTrue(failures("delta — sub-agent d1 of this thread — rows T1", matched={"T1"}))

    def test_a_design_tier_claim_on_a_build_model_fails(self) -> None:
        """Guard: red if the model-to-tier comparison were dropped."""
        out = failures(DELTA.replace("claude-opus-5-5", "claude-haiku-5-5"), matched={"T1"})
        self.assertTrue(out)

    def test_a_delta_reusing_a_review_axis_id_fails(self) -> None:
        """Guard: red if the performer could also be a Standards, Spec or Self-review performer."""
        out = failures(DELTA.replace("d1", "s1"), matched={"T1"})
        self.assertTrue(any("same sub-agent" in f for f in out))

    def test_a_fold_with_a_build_tier_performer_fails(self) -> None:
        """Guard: red if `fold` were left out of the performer-tier rule."""
        out = failures("fold \u2014 sub-agent d1 of this thread \u2014 build-tier \u2014 claude-sonnet-5-5", matched=set())
        self.assertTrue(any("design-tier" in f for f in out))

    def test_a_hyphen_or_en_dash_separator_reads_the_performer(self) -> None:
        """Guard: red if either dash were dropped from the field separator."""
        for dash in ("-", "\u2013"):
            with self.subTest(dash=dash):
                self.assertEqual(failures(DELTA.replace("\u2014", dash), matched={"T1"}), [])

    def test_a_delta_or_fold_without_a_sub_agent_id_fails(self) -> None:
        """Guard: red if the performer slot need not name `sub-agent <id>`, so the builder could credit itself."""
        tier = "design-tier \u2014 claude-opus-5-5"
        cases = {
            "this thread": f"this thread \u2014 {tier}",
            "the owner": f"the owner \u2014 {tier}",
            "a model but no id": f"sub-agent of this thread \u2014 {tier}",
            "an id-less design-tier claim": "design-tier \u2014 claude-opus-5-5",
        }
        for shape, rows in (("delta", " \u2014 rows T1, T2"), ("fold", "")):
            for label, performer in cases.items():
                with self.subTest(shape=shape, performer=label):
                    out = failures(f"{shape} \u2014 {performer}{rows}", paths=["docs/security/threat-model.md"], matched={"T1"})
                    self.assertTrue(any("sub-agent <id>" in f for f in out), out)

    def test_a_later_sub_agent_id_does_not_stand_in_for_the_performer(self) -> None:
        """Guard: red if the id check read past the performer slot (or the whole field), so prose after it could name an id."""
        tier = "design-tier \u2014 claude-opus-5-5"
        for shape, performer in (("delta", "this thread"), ("delta", "the owner"), ("fold", "this thread"), ("fold", "the owner")):
            with self.subTest(shape=shape, performer=performer):
                rows = " \u2014 rows T1, drafted with sub-agent a1b2 of this thread" if shape == "delta" else " \u2014 reviewed by sub-agent a1b2 of this thread"
                out = failures(f"{shape} \u2014 {performer} \u2014 {tier}{rows}", paths=["docs/security/threat-model.md"], matched={"T1"})
                self.assertTrue(any("sub-agent <id>" in f for f in out), out)

    def test_a_later_design_tier_mention_does_not_lift_a_build_tier_performer(self) -> None:
        """Guard: red if the design-tier check read past the performer slot (or the whole field), so prose after it could claim the tier."""
        build = "sub-agent b2c3 of this thread \u2014 build-tier \u2014 claude-sonnet-5-5"
        for shape, tail in (("delta", " \u2014 rows T1, checked against the design-tier design comment"), ("fold", " \u2014 folded after the design-tier pass")):
            with self.subTest(shape=shape):
                out = failures(f"{shape} \u2014 {build}{tail}", paths=["docs/security/threat-model.md"], matched={"T1"})
                self.assertTrue(any("must name a design-tier sub-agent" in f for f in out), out)

    def test_prose_after_a_slot_does_not_trip_the_shared_performer_check(self) -> None:
        """Guard: red if the shared-performer comparison read past either slot, so prose naming another id refused a distinct performer."""
        delta = DELTA + ", cross-checked with sub-agent s1 of this thread"
        self.assertEqual(failures(delta, matched={"T1"}), [])
        body = (
            f"Evidence: x\n\nSecurity docs: {DELTA}\n\n"
            "Review: Standards: sub-agent s1 of this thread, build-tier, clean-context \u2014 ok, cross-checked with sub-agent d1 of this thread. "
            "Spec: sub-agent s2 of this thread, build-tier, clean-context \u2014 ok. "
            "Self-review: this thread, build-tier, builder's own \u2014 1 guards: n/a, none; triggers met: none.\n"
        )
        self.assertEqual(check_review_gate.security_docs_failures(body, FIELDS, ["scripts/a.py"], {"T1", "T2"}, MODELS, ON), [])

    def test_the_design_tier_claim_is_read_without_regard_to_case(self) -> None:
        """Guard: red if the design-tier check compared the tier word case-sensitively, so `Design-tier` was rejected."""
        for tier in ("Design-tier", "DESIGN-TIER", "Design tier"):
            for shape, rows in (("delta", " \u2014 rows T1"), ("fold", "")):
                with self.subTest(tier=tier, shape=shape):
                    value = f"{shape} \u2014 sub-agent d1 of this thread \u2014 {tier} \u2014 claude-opus-5-5{rows}"
                    self.assertEqual(failures(value, paths=["docs/security/threat-model.md"], matched={"T1"}), [])

    def test_a_fold_needs_no_rows(self) -> None:
        self.assertEqual(failures("fold — sub-agent d1 of this thread — design-tier — claude-opus-5-5", paths=["docs/security/threat-model.md"], matched={"T1"}), [])


class Plumbing(unittest.TestCase):
    def test_a_rows_file_wins_over_the_model(self) -> None:
        """Guard: red if the wrapper's matched-rows file were ignored."""
        with tempfile.TemporaryDirectory() as tmp:
            rows = Path(tmp) / "rows.txt"
            rows.write_text("T9\n\n", encoding="utf-8")
            self.assertEqual(check_review_gate.matched_threat_rows([], Path(tmp) / "none.md", rows), {"T9"})

    def test_the_model_is_matched_by_path_without_a_rows_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "m.md"
            model.write_text("| T1 | `scripts/a.py` |\n", encoding="utf-8")
            self.assertEqual(check_review_gate.matched_threat_rows(["scripts/a.py"], model, None), {"T1"})

    def test_an_unreadable_model_gives_no_match(self) -> None:
        """Guard: red if an unreadable model raised instead of skipping the row rules."""
        self.assertIsNone(check_review_gate.matched_threat_rows([], Path("/nonexistent/m.md"), None))

    def test_the_two_options_are_taken_out_of_argv(self) -> None:
        rest, model, rows, diff = check_review_gate.take_threat_options(["a", "--threat-model", "m.md", "b", "--matched-rows", "r.txt", "--diff", "d.diff"])
        self.assertEqual((rest, model, rows, diff), (["a", "b"], Path("m.md"), Path("r.txt"), Path("d.diff")))

    def test_the_defaults_apply_without_the_options(self) -> None:
        self.assertEqual(check_review_gate.take_threat_options(["a"]), (["a"], check_review_gate.DEFAULT_THREAT_MODEL, None, None))

    def test_an_option_with_no_value_is_an_error(self) -> None:
        self.assertIsNone(check_review_gate.take_threat_options(["--matched-rows"]))
        self.assertIsNone(check_review_gate.take_threat_options(["--threat-model"]))
        self.assertIsNone(check_review_gate.take_threat_options(["--diff"]))

    def test_the_model_is_matched_by_changed_identifier_when_a_diff_is_given(self) -> None:
        """Guard: red if the diff is not passed to the matcher, so a row named by an identifier only is missed (the rule says "by changed path or identifier")."""
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "m.md"
            model.write_text("| T1 | `scripts/a.py` |\n| T2 | `_guarded_write` |\n", encoding="utf-8")
            diff = "--- a/scripts/b.py\n+++ b/scripts/b.py\n-    _guarded_write(x)\n+    other(x)\n"
            self.assertEqual(check_review_gate.matched_threat_rows(["scripts/b.py"], model, None), set())
            self.assertEqual(check_review_gate.matched_threat_rows(["scripts/b.py"], model, None, diff), {"T2"})

    def test_the_usage_names_both_options(self) -> None:
        self.assertIn("--threat-model FILE", check_review_gate.USAGE)
        self.assertIn("--matched-rows FILE", check_review_gate.USAGE)
        self.assertIn("--diff FILE", check_review_gate.USAGE)


class WithoutTheMatcher(unittest.TestCase):
    def test_a_checker_beside_no_matcher_still_runs_and_skips_the_check(self) -> None:
        """Guard: red if a missing matcher module crashed the checker instead of skipping the field."""
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            shutil.copy(Path(check_review_gate.__file__), tmpdir / "check_review_gate.py")
            (tmpdir / "body.md").write_text("Evidence: x\n", encoding="utf-8")
            (tmpdir / "files.txt").write_text("scripts/a.py\n", encoding="utf-8")
            (tmpdir / "tpl.md").write_text("Evidence: <cmd>\n\nSecurity docs: <shape>\n", encoding="utf-8")
            done = subprocess.run(
                [sys.executable, str(tmpdir / "check_review_gate.py"), str(tmpdir / "body.md"), str(tmpdir / "files.txt"), ON.isoformat(), "--pr-template", str(tmpdir / "tpl.md")],
                capture_output=True, text=True, cwd=tmp,
            )
        self.assertNotIn("Traceback", done.stderr)
        self.assertNotIn("Security docs", done.stderr)


    def test_a_checker_beside_no_matcher_reads_no_row_ids(self) -> None:
        """Guard: red if the no-matcher fallback regex matched anything (the lane footprint read must fail closed)."""
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(Path(check_review_gate.__file__), Path(tmp) / "check_review_gate.py")
            done = subprocess.run(
                [sys.executable, "-c", "import check_review_gate as g; print(g.THREAT_ROW_ID_RE.findall('T1 T-API-7 word'))"],
                capture_output=True, text=True, cwd=tmp,
            )
        self.assertEqual(done.stdout.strip(), "[]", done.stderr)


class MainReachesTheCheck(unittest.TestCase):
    def _main(self, body: str, today: str) -> tuple[int, str]:
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            (tmpdir / "body.md").write_text(body, encoding="utf-8")
            (tmpdir / "files.txt").write_text("scripts/a.py\n", encoding="utf-8")
            (tmpdir / "tpl.md").write_text("Evidence: <cmd>\n\nSecurity docs: <shape>\n\nReview: Standards: <a> Spec: <b> Self-review: <c>\n", encoding="utf-8")
            (tmpdir / "none.txt").write_text("", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = check_review_gate.main([str(tmpdir / "body.md"), str(tmpdir / "files.txt"), today, "--pr-template", str(tmpdir / "tpl.md"), "--matched-rows", str(tmpdir / "none.txt")])
        return code, err.getvalue()

    def test_an_option_with_no_value_prints_the_usage_and_exits_2(self) -> None:
        """Guard: red if the missing-value error were swallowed."""
        import contextlib
        import io

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = check_review_gate.main(["body.md", "files.txt", "--matched-rows"])
        self.assertEqual(code, 2)
        self.assertIn("usage:", err.getvalue())

    def test_a_body_without_the_field_fails_main_from_the_switch_on_date(self) -> None:
        """Guard: red if main never ran the Security docs check."""
        _, err = self._main("Evidence: x\n\n" + REVIEW, ON.isoformat())
        self.assertIn("`Security docs:` field is missing", err)

    def test_the_same_body_passes_the_check_the_day_before(self) -> None:
        _, err = self._main("Evidence: x\n\n" + REVIEW, (ON - timedelta(days=1)).isoformat())
        self.assertNotIn("Security docs", err)


class DiffOption(unittest.TestCase):
    def _run(self, *extra: str, diff: bytes | None = None) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            for name in ("check_review_gate.py", "threat_model_match.py"):
                shutil.copy(Path(check_review_gate.__file__).parent / name, tmpdir / name)
            (tmpdir / "body.md").write_text("Security docs: none matched\n", encoding="utf-8")
            (tmpdir / "files.txt").write_text("scripts/b.py\n", encoding="utf-8")
            (tmpdir / "tpl.md").write_text("Security docs: <shape>\n", encoding="utf-8")
            (tmpdir / "m.md").write_text("| T2 | `_guarded_write` |\n", encoding="utf-8")
            (tmpdir / "d.diff").write_bytes(diff if diff is not None else b"+++ b/scripts/b.py\n-    _guarded_write(x)\n")
            done = subprocess.run(
                [sys.executable, str(tmpdir / "check_review_gate.py"), str(tmpdir / "body.md"), str(tmpdir / "files.txt"), ON.isoformat(),
                 "--pr-template", str(tmpdir / "tpl.md"), "--threat-model", str(tmpdir / "m.md"), *[a if a.startswith("--") else str(tmpdir / a) for a in extra]],
                capture_output=True, text=True, cwd=tmp,
            )
        return done

    def _run_diff(self, *extra: str) -> str:
        return self._run(*extra).stderr

    def test_a_diff_makes_the_end_to_end_check_match_by_identifier(self) -> None:
        """Guard: red if `main` reads the --diff file but never hands it to the matcher."""
        self.assertIn("T2", self._run_diff("--diff", "d.diff"))
        self.assertNotIn("T2", self._run_diff())

    def test_a_diff_with_a_stray_non_utf8_byte_still_matches_by_identifier(self) -> None:
        """Guard: red if `read_diff_file` decodes strictly, so one 0xE9 byte crashes the check with UnicodeDecodeError."""
        done = self._run("--diff", "d.diff", diff=b"+++ b/scripts/b.py\n+# caf\xe9\n-    _guarded_write(x)\n")
        self.assertNotIn("Traceback", done.stderr)
        self.assertNotIn("UnicodeDecodeError", done.stderr)
        self.assertIn("T2", done.stderr)

    def test_an_unreadable_diff_file_fails_closed(self) -> None:
        """Guard: red if a missing --diff file were read as no diff, so a path-only match passed silently."""
        done = self._run("--diff", "missing.diff")
        self.assertEqual(done.returncode, 1)
        self.assertIn("could not read the diff file", done.stderr)
        self.assertEqual(len(done.stderr.strip().splitlines()), 1, done.stderr)


if __name__ == "__main__":
    unittest.main()
