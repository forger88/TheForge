"""Guard tests for the `Policy:` line (SDLC-124): the primary and companion roles require it, the single role does not."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402

SCRIPT_DIR = Path(__file__).resolve().parent
GOOD = "Policy: acme/primary@abc1234"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class PolicyLine(unittest.TestCase):
    def test_single_role_needs_no_policy(self) -> None:
        self.assertEqual(check_review_gate.policy_failures("Ticket: Closes #1\n", "single"), [])

    def test_companion_role_requires_policy(self) -> None:
        failures = check_review_gate.policy_failures("Ticket: Closes #1\n", "companion")
        self.assertEqual(len(failures), 1)
        self.assertIn("companion role", failures[0])

    def test_primary_role_requires_policy(self) -> None:
        self.assertEqual(len(check_review_gate.policy_failures("Ticket: Closes #1\n", "primary")), 1)

    def test_a_well_formed_line_passes_in_both_roles(self) -> None:
        for role in ("primary", "companion"):
            for sha in ("abc1234", "a" * 40, "0123456789abcdef"):
                with self.subTest(role=role, sha=sha):
                    self.assertEqual(check_review_gate.policy_failures(f"Policy: acme/primary@{sha}\n", role), [])

    def test_a_malformed_line_fails(self) -> None:
        for line in (
            "Policy: acme/primary@abc123",  # six hex digits
            "Policy: acme/primary@ABC1234",  # upper case
            "Policy: acme/primary@abcdefg",  # not hex
            "Policy: acme-primary@abc1234",  # no owner/name
            "Policy: acme/primary",  # no commit
            "Policy: @abc1234",
            "Policy:",
            "Policy: <owner/name@sha>",  # the template's placeholder
            "Policy: acme/primary@abc1234zzz",  # trailing word characters
            "Policy: acme/primary@" + "a" * 41,  # one past the 40-digit bound
            "Policy: a<b>/primary@abc1234",  # a non-name character in the owner
            "Policy: acme/pri<x>mary@abc1234",  # a non-name character in the name
        ):
            with self.subTest(line=line):
                self.assertEqual(len(check_review_gate.policy_failures(line + "\n", "companion")), 1)

    def test_the_line_must_start_a_line_and_outside_a_comment(self) -> None:
        for body in (f"see {GOOD}\n", f"  {GOOD}\n", f"<!-- {GOOD} -->\n", f"<!--\n{GOOD}\n-->\n"):
            with self.subTest(body=body):
                self.assertEqual(len(check_review_gate.policy_failures(body, "primary")), 1)

    def test_the_line_may_sit_anywhere_in_the_body(self) -> None:
        self.assertEqual(check_review_gate.policy_failures(f"Before: x\n\n{GOOD}\n\nAfter: y\n", "primary"), [])

    def test_an_owner_and_name_may_hold_dots_and_hyphens(self) -> None:
        for slug in ("my-org.io/forge_repo-2", "acme/primary.git", "a.b/c"):
            with self.subTest(slug=slug):
                self.assertEqual(check_review_gate.policy_failures(f"Policy: {slug}@abc1234\n", "primary"), [])

    def test_a_traversal_or_leading_dot_or_dash_reference_fails_with_the_reason(self) -> None:
        for slug, reason in (("a/..", "starts with"), ("-x/y", "starts with"), ("a../b", "'..'"), ("a/b..c", "'..'")):
            with self.subTest(slug=slug):
                failures = check_review_gate.policy_failures(f"Policy: {slug}@abc1234\n", "primary")
                self.assertEqual(len(failures), 1)
                self.assertIn(reason, failures[0])

    def test_a_missing_reader_fails_closed_in_a_non_single_role(self) -> None:
        # Guard: red if policy_failures falls back to a pass when forge_values could not be imported.
        for role in ("primary", "companion"):
            with self.subTest(role=role), mock.patch.object(check_review_gate, "forge_values", None):
                failures = check_review_gate.policy_failures(f"{GOOD}\n", role)
                self.assertEqual(len(failures), 1)
                self.assertIn("could not be imported", failures[0])

    def test_a_non_ascii_reference_fails(self) -> None:
        self.assertEqual(len(check_review_gate.policy_failures("Policy: owné/r@abc1234\n", "primary")), 1)


class RepoRole(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_no_values_file_is_the_single_role(self) -> None:
        self.assertEqual(check_review_gate.repo_role(self.root), "single")

    def test_each_role_is_read_from_the_values_file(self) -> None:
        for role in ("single", "primary", "companion"):
            _write(self.root / "forge-values.yml", f"role: '{role}'\n")
            self.assertEqual(check_review_gate.repo_role(self.root), role)

    def test_no_values_file_is_single_even_without_the_reader(self) -> None:
        with mock.patch.object(check_review_gate, "forge_values", None):
            self.assertEqual(check_review_gate.repo_role(self.root), "single")

    def test_a_missing_reader_module_leaves_the_name_unset_not_unbound(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("crg_no_reader", SCRIPT_DIR / "check_review_gate.py")
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {"forge_values": None}):
            spec.loader.exec_module(module)
        self.assertIsNone(module.forge_values)

    def test_a_values_file_without_the_reader_fails_closed(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companion'\n")
        with mock.patch.object(check_review_gate, "forge_values", None), self.assertRaises(ValueError):
            check_review_gate.repo_role(self.root)

    def test_an_unknown_role_raises(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companon'\n")
        with self.assertRaises(ValueError):
            check_review_gate.repo_role(self.root)


class MainReadsTheRole(unittest.TestCase):
    """Each test drives `main()`, with a template of one unrelated field so only the role decides the outcome."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        _write(self.tmp / "template.md", "Ticket: <n>\n")
        _write(self.tmp / "files.txt", "docs/guide.md\n")
        self.values_root = self.tmp / "values"
        self.values_root.mkdir()

    def run_main(self, body: str, *extra: str) -> tuple[int, str]:
        _write(self.tmp / "body.txt", body)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = check_review_gate.main(
                [str(self.tmp / "body.txt"), str(self.tmp / "files.txt"), "--pr-template", str(self.tmp / "template.md"), *extra]
            )
        return code, err.getvalue()

    def set_role(self, role: str) -> None:
        _write(self.values_root / "forge-values.yml", f"role: '{role}'\n")

    def test_a_companion_body_without_a_policy_line_fails_through_main(self) -> None:
        self.set_role("companion")
        code, err = self.run_main("Ticket: Closes #1\n\nReview: n/a (light gate: prose)\n", "--values-root", str(self.values_root))
        self.assertEqual(code, 1)
        self.assertIn("`Policy:` must read", err)

    def test_a_companion_body_with_a_policy_line_passes_the_role_check(self) -> None:
        self.set_role("companion")
        _, err = self.run_main(f"Ticket: Closes #1\n\n{GOOD}\n", "--values-root", str(self.values_root))
        self.assertNotIn("Policy", err)

    def test_the_single_role_through_main_needs_no_policy(self) -> None:
        self.set_role("single")
        _, err = self.run_main("Ticket: Closes #1\n", "--values-root", str(self.values_root))
        self.assertNotIn("Policy", err)

    def test_an_unreadable_role_fails_the_run(self) -> None:
        self.set_role("companon")
        code, err = self.run_main(f"Ticket: Closes #1\n\n{GOOD}\n", "--values-root", str(self.values_root))
        self.assertEqual(code, 1)
        self.assertIn("could not read this repo's role", err)

    def test_an_unreadable_values_file_fails_the_run(self) -> None:
        self.set_role("companion")
        with mock.patch.object(check_review_gate.forge_values, "role", side_effect=OSError("denied")):
            code, err = self.run_main(f"Ticket: Closes #1\n\n{GOOD}\n", "--values-root", str(self.values_root))
        self.assertEqual(code, 1)
        self.assertIn("could not read this repo's role", err)

    def test_a_companion_with_no_primary_path_fails_the_run(self) -> None:
        self.set_role("companion")
        env = {k: v for k, v in os.environ.items() if k != check_review_gate.forge_values.PRIMARY_ROOT_ENV}
        with mock.patch.dict(os.environ, env, clear=True):
            code, err = self.run_main(f"Ticket: Closes #1\n\n{GOOD}\n", "--values-root", str(self.values_root))
        self.assertEqual(code, 1)
        self.assertIn("could not find the primary repo's model-tiers file", err)

    def test_the_values_root_option_needs_a_value(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check_review_gate.main(["b", "f", "--values-root"]), 2)

    def test_the_default_values_root_is_the_parent_of_the_scripts_directory(self) -> None:
        project = self.tmp / "project"
        (project / "scripts").mkdir(parents=True)
        for name in ("check_review_gate.py", "forge_values.py"):
            shutil.copy(SCRIPT_DIR / name, project / "scripts" / name)
        _write(project / "forge-values.yml", "role: 'primary'\n")
        _write(self.tmp / "body.txt", "Ticket: Closes #1\n")
        result = subprocess.run(
            [sys.executable, str(project / "scripts" / "check_review_gate.py"), str(self.tmp / "body.txt"), str(self.tmp / "files.txt"), "--pr-template", str(self.tmp / "template.md")],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("`Policy:` must read", result.stderr)


class CompanionReadsTheTiersFromThePrimary(unittest.TestCase):
    """A companion holds no `.forge/`, so the model-tiers file the gate grades against is the primary's (ADR-0019)."""

    FULL_GATE_BODY = (
        f"Ticket: Closes #1\n\n{GOOD}\n\n"
        "Review: Standards: clean sub-agent, build-tier -- no findings. Spec: clean sub-agent, build-tier -- no findings. "
        "Self-review: build-tier (builder's own) -- covered all parts; no findings.\n"
    )

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.companion, self.primary = self.tmp / "companion", self.tmp / "primary"
        _write(self.companion / "forge-values.yml", "role: 'companion'\nprimary_path: '../primary'\n")
        _write(self.primary / ".forge" / "model-tiers.md", (SCRIPT_DIR.parent / ".forge" / "model-tiers.md").read_text(encoding="utf-8"))
        _write(self.tmp / "template.md", "Ticket: <n>\n")
        _write(self.tmp / "files.txt", "scripts/thing.py\n")
        _write(self.tmp / "body.txt", self.FULL_GATE_BODY)

    def run_main(self) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(check_review_gate, "DEFAULT_MODEL_TIERS", self.companion / ".forge" / "model-tiers.md"):
            code = check_review_gate.main(
                [str(self.tmp / "body.txt"), str(self.tmp / "files.txt"), "2026-11-01", "--pr-template", str(self.tmp / "template.md"), "--values-root", str(self.companion)]
            )
        return code, err.getvalue()

    def test_a_companion_with_no_forge_directory_grades_against_the_primarys_tiers(self) -> None:
        """Guard: red if a companion's gate reads only its own `.forge/model-tiers.md`, which a companion never holds."""
        self.assertEqual(self.run_main(), (0, ""))

    def test_a_companion_whose_primary_has_no_tiers_file_fails_closed(self) -> None:
        """Guard: red if a missing primary tiers file passes the gate instead of failing it."""
        (self.primary / ".forge" / "model-tiers.md").unlink()
        code, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("model-tiers.md", err)

    def test_a_primary_role_repo_still_reads_its_own_tiers_file(self) -> None:
        """Guard: red if the primary redirect applies to any role but the companion's."""
        _write(self.companion / "forge-values.yml", "role: 'primary'\nprimary_path: '../primary'\n")
        code, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("model-tiers.md", err)


if __name__ == "__main__":
    unittest.main()
