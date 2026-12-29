"""Guard tests for the donation exemption (.forge/review-gate.md, "A donation pull request in a companion repo")."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402

BODY = (
    "Ticket: n/a\n\nPolicy: acme/primary@abc1234\n\n"
    f"Review: {check_review_gate.DONATION_REVIEW}\n"
)
PATHS = ["scripts/guard.py", ".forge/review-gate.md"]
BRANCH = check_review_gate.DONATION_BRANCH_PREFIX + "0123456789ab"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def donation(body: str = BODY, paths: list[str] | None = None, **kw: object) -> list[str]:
    context: dict[str, object] = {"role": "companion", "head_ref": BRANCH, "donated": list(PATHS)}
    context.update(kw)
    return check_review_gate.check(body, PATHS if paths is None else paths, **context)  # type: ignore[arg-type]


class DonationShape(unittest.TestCase):
    def test_the_full_shape_passes(self) -> None:
        self.assertEqual(donation(), [])

    def test_single_and_primary_roles_are_refused(self) -> None:
        for role in ("single", "primary", None):
            with self.subTest(role=role):
                self.assertEqual(len(donation(role=role)), 1)
                self.assertIn("companion role", donation(role=role)[0])

    def test_a_missing_or_wrong_head_ref_is_refused(self) -> None:
        for ref in (None, "", "main", "feature/forge-donation/x", "forge-donations/x", "FORGE-DONATION/x"):
            with self.subTest(ref=ref):
                failures = donation(head_ref=ref)
                self.assertEqual(len(failures), 1)
                self.assertIn("forge-donation/", failures[0])

    def test_a_path_off_the_list_is_named(self) -> None:
        failures = donation(paths=[*PATHS, "src/app.py"])
        self.assertEqual(len(failures), 1)
        self.assertIn("src/app.py", failures[0])

    def test_every_off_list_path_is_named(self) -> None:
        self.assertEqual(len(donation(paths=["a.py", "b.py"])), 2)

    def test_an_empty_file_list_is_refused(self) -> None:
        self.assertEqual(len(donation(paths=[])), 1)

    def test_an_unreadable_list_is_refused(self) -> None:
        failures = donation(donated=None)
        self.assertEqual(len(failures), 1)
        self.assertIn("could not be read", failures[0])

    def test_a_donation_with_no_reason_is_graded_normally(self) -> None:
        for line in ("Review: donation;", "Review: donation; ", "Review: donation"):
            with self.subTest(line=line):
                self.assertFalse(check_review_gate.is_donation_review(f"{line}\n"))

    def test_a_donation_line_inside_a_comment_is_graded_normally(self) -> None:
        body = f"<!-- Review: {check_review_gate.DONATION_REVIEW} -->\nReview: Standards: x Spec: y Self-review: z\n"
        self.assertFalse(check_review_gate.is_donation_review(body))
        self.assertFalse(check_review_gate.is_donation_review(f"<!--\nReview: {check_review_gate.DONATION_REVIEW}\n-->\n"))

    def test_a_later_standards_field_wins(self) -> None:
        body = BODY + "\nReview: Standards: s Spec: p Self-review: r\n"
        self.assertFalse(check_review_gate.is_donation_review(body))
        self.assertTrue(any("Standards" in f or "clean" in f for f in donation(body)))

    def test_a_review_mention_inside_a_line_does_not_count_as_a_review_line(self) -> None:
        self.assertTrue(check_review_gate.is_donation_review(BODY + "\nsee Review: Standards: x for the format\n"))

    def test_a_donation_phrase_inside_a_standards_line_is_not_a_donation(self) -> None:
        body = "Review: Standards: x -- see Review: donation; y\n"
        self.assertFalse(check_review_gate.is_donation_review(body))

    def test_a_lowercase_review_label_after_a_donation_line_wins(self) -> None:
        body = BODY + "\nreview: Standards: s Spec: p Self-review: r\n"
        self.assertFalse(check_review_gate.is_donation_review(body))

    def test_any_non_empty_reason_is_accepted_by_the_full_check(self) -> None:
        body = BODY.replace(check_review_gate.DONATION_REVIEW, "donation; any other reason")
        self.assertEqual(donation(body), [])

    def test_the_donation_keyword_is_case_insensitive(self) -> None:
        for line in ("Review: Donation; reason", "review: DONATION; reason"):
            with self.subTest(line=line):
                self.assertTrue(check_review_gate.is_donation_review(f"{line}\n"))

    def test_the_failure_text_names_an_unknown_role_and_a_missing_ref(self) -> None:
        self.assertIn("an unknown role", donation(role=None)[0])
        self.assertIn("'none'", donation(head_ref=None)[0])

    def test_a_later_donation_line_wins_over_an_earlier_field(self) -> None:
        body = "Review: Standards: s Spec: p Self-review: r\n\n" + BODY
        self.assertTrue(check_review_gate.is_donation_review(body))

    def test_a_context_free_check_fails_a_donation_body_closed(self) -> None:
        self.assertGreaterEqual(len(check_review_gate.check(BODY, PATHS)), 1)

    def test_a_non_donation_body_ignores_the_context(self) -> None:
        self.assertTrue(check_review_gate.check("Ticket: n/a\n", PATHS, role="companion", head_ref=BRANCH, donated=PATHS))


class DonationThroughMain(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        _write(self.tmp / "template.md", "Ticket: <n>\n")
        _write(self.tmp / "files.txt", "\n".join(PATHS) + "\n")
        _write(self.tmp / "tiers.md", "Opus for design-tier and review-tier, Sonnet for build-tier, and Haiku for mechanical-tier.\n")
        _write(self.tmp / "list.txt", "# donated\n" + "\n".join(PATHS) + "\n")
        self.values = self.tmp / "values"
        _write(self.values / "forge-values.yml", "role: 'companion'\nprimary_path: '../primary'\n")
        _write(self.tmp / "body.txt", BODY)

    def run_main(self, *extra: str, files: str = "files.txt") -> tuple[int, str]:
        err = io.StringIO()
        base = [
            str(self.tmp / "body.txt"), str(self.tmp / files),
            "--pr-template", str(self.tmp / "template.md"), "--model-tiers", str(self.tmp / "tiers.md"),
            "--values-root", str(self.values),
        ]
        with contextlib.redirect_stderr(err):
            code = check_review_gate.main([*base, *extra])
        return code, err.getvalue()

    def test_the_full_shape_passes(self) -> None:
        code, err = self.run_main("--head-ref", BRANCH, "--donated-list", str(self.tmp / "list.txt"))
        self.assertEqual((code, err), (0, ""))

    def test_no_head_ref_fails(self) -> None:
        code, err = self.run_main("--donated-list", str(self.tmp / "list.txt"))
        self.assertEqual(code, 1)
        self.assertIn("forge-donation/", err)

    def test_a_path_off_the_list_fails(self) -> None:
        _write(self.tmp / "other.txt", "src/app.py\n")
        code, err = self.run_main("--head-ref", BRANCH, "--donated-list", str(self.tmp / "list.txt"), files="other.txt")
        self.assertEqual(code, 1)
        self.assertIn("src/app.py", err)

    def test_a_withdrawn_path_passes_and_an_unlisted_one_still_fails(self) -> None:
        gone = ".github/workflows/lint.yml"
        _write(self.tmp / "list.txt", "\n".join(PATHS) + f"\n!{gone}\n")
        for files, expected in ((gone, 0), (f"{gone}\nother.txt", 1)):
            with self.subTest(files=files):
                _write(self.tmp / "gone.txt", files + "\n")
                code, err = self.run_main("--head-ref", BRANCH, "--donated-list", str(self.tmp / "list.txt"), files="gone.txt")
                self.assertEqual(code, expected, err)
                if expected:
                    self.assertIn("other.txt", err)

    def test_a_path_the_list_does_not_withdraw_fails(self) -> None:
        _write(self.tmp / "gone.txt", ".github/workflows/lint.yml\n")
        code, err = self.run_main("--head-ref", BRANCH, "--donated-list", str(self.tmp / "list.txt"), files="gone.txt")
        self.assertEqual(code, 1, err)

    def test_an_unreadable_list_fails(self) -> None:
        code, err = self.run_main("--head-ref", BRANCH, "--donated-list", str(self.tmp / "absent.txt"))
        self.assertEqual(code, 1)
        self.assertIn("could not read the primary's donated-files list (", err)

    def test_a_malformed_list_fails(self) -> None:
        _write(self.tmp / "bad.txt", "../escape\n")
        code, err = self.run_main("--head-ref", BRANCH, "--donated-list", str(self.tmp / "bad.txt"))
        self.assertEqual(code, 1)
        self.assertIn("could not read the primary's donated-files list (", err)
        self.assertIn("parent segment", err)

    def test_the_list_defaults_to_the_primarys(self) -> None:
        _write(self.tmp / "primary" / ".forge" / "donated-files.txt", "\n".join(PATHS) + "\n")
        code, err = self.run_main("--head-ref", BRANCH)
        self.assertEqual((code, err), (0, ""))

    def test_the_primary_role_is_refused_through_main(self) -> None:
        _write(self.values / "forge-values.yml", "role: 'primary'\n")
        code, err = self.run_main("--head-ref", BRANCH, "--donated-list", str(self.tmp / "absent.txt"))
        self.assertEqual(code, 1)
        self.assertIn("companion role", err)
        self.assertNotIn("could not read the primary", err)

    def test_the_options_need_values(self) -> None:
        for option in ("--head-ref", "--donated-list"):
            with self.subTest(option=option), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(check_review_gate.main(["b", "f", option]), 2)


if __name__ == "__main__":
    unittest.main()
