"""The donated review-gate-check workflow reaches the primary repo's checkout in the companion role (ADR-0019)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / "template/.github/workflows/review-gate-check.yml"
FORGE_VALUES = ROOT / "template/scripts/forge_values.py"
CHECKOUT_SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"


def steps() -> dict[str, dict]:
    doc = yaml.safe_load(WORKFLOW.read_text())
    return {s.get("id") or s.get("name") or s["uses"]: s for s in doc["jobs"]["check"]["steps"]}


class PrimaryCheckoutStep(unittest.TestCase):
    def test_the_second_checkout_is_pinned_conditional_and_keeps_no_credential(self) -> None:
        step = steps()["Check out the primary repo's main"]
        self.assertTrue(step["uses"].startswith(f"actions/checkout@{CHECKOUT_SHA}"))
        self.assertEqual(step["if"], "steps.primary.outputs.repo != ''")
        self.assertEqual(step["with"]["ref"], "main")
        self.assertIs(step["with"]["persist-credentials"], False)
        self.assertEqual(step["with"]["token"], "${{ secrets.PRIMARY_READ_TOKEN || github.token }}")

    def test_the_second_checkout_reads_the_named_primary_repo_into_the_directory_the_checker_is_pointed_at(self) -> None:
        # Guard: red if `repository` names anything but the base-derived primary (a PR-chosen
        # repo would be graded against itself, T53b), or `path` drifts from the exported root
        # (`.` would overwrite the base checkout).
        step = steps()["Check out the primary repo's main"]
        self.assertEqual(step["with"]["repository"], "${{ steps.primary.outputs.repo }}")
        exported = re.search(r"FORGE_PRIMARY_ROOT=\$GITHUB_WORKSPACE/(\S+?)\"", steps()["Point the checker at the primary checkout"]["run"])
        self.assertIsNotNone(exported)
        self.assertEqual(step["with"]["path"], exported.group(1))
        self.assertNotIn(step["with"]["path"], ("", ".", "./"))

    def test_the_second_checkout_sets_exactly_the_pinned_inputs(self) -> None:
        # Guard: red if a new input (a second `repository`-like override, `fetch-depth`, ...) is added unpinned.
        step = steps()["Check out the primary repo's main"]
        self.assertEqual(set(step["with"]), {"repository", "ref", "path", "token", "persist-credentials"})

    def test_the_checker_is_pointed_at_that_checkout(self) -> None:
        step = steps()["Point the checker at the primary checkout"]
        self.assertIn("FORGE_PRIMARY_ROOT=$GITHUB_WORKSPACE/.primary-checkout", step["run"])
        self.assertEqual(step["if"], "steps.primary.outputs.repo != ''")

    def test_the_primary_checkout_precedes_the_checker_and_the_first_checkout_stays_on_base(self) -> None:
        order = [s.get("id") or s.get("name") or s["uses"] for s in yaml.safe_load(WORKFLOW.read_text())["jobs"]["check"]["steps"]]
        self.assertLess(order.index("Point the checker at the primary checkout"), order.index("Write the PR body and changed-file list"))
        first = yaml.safe_load(WORKFLOW.read_text())["jobs"]["check"]["steps"][0]
        self.assertEqual(first["with"]["ref"], "${{ github.event.pull_request.base.sha }}")


class WorkflowTrigger(unittest.TestCase):
    """T53: a fork PR gets no secrets on a plain `pull_request` trigger; `pull_request_target` would hand it the primary read tokens."""

    def _on(self) -> dict:
        doc = yaml.safe_load(WORKFLOW.read_text())
        # PyYAML reads the bare key `on` as the boolean True.
        return doc["on"] if "on" in doc else doc[True]

    def test_the_workflow_triggers_on_pull_request_alone(self) -> None:
        # Guard: red if `pull_request_target` (or any second trigger) replaces or joins `pull_request`.
        self.assertEqual(set(self._on()), {"pull_request"})


class NamePrimaryStep(unittest.TestCase):
    def run_step(self, values: str | None) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            scripts.mkdir()
            (scripts / "forge_values.py").write_bytes(FORGE_VALUES.read_bytes())
            if values is not None:
                (Path(tmp) / "forge-values.yml").write_text(values)
            out = Path(tmp) / "out"
            env = {**os.environ, "GITHUB_OUTPUT": str(out)}
            result = subprocess.run(
                ["bash", "-e", "-c", steps()["primary"]["run"]], cwd=tmp, env=env, capture_output=True, text=True, check=False
            )
            result.stdout = out.read_text() if out.exists() else ""
            return result

    def test_a_companion_names_its_primary(self) -> None:
        result = self.run_step("role: 'companion'\nprimary_repo: 'acme/primary'\n")
        self.assertEqual((result.returncode, result.stdout), (0, "repo=acme/primary\n"))

    def test_a_single_repo_and_a_missing_values_file_skip(self) -> None:
        for values in (None, "role: 'single'\n", "role: 'primary'\nprimary_repo: 'acme/x'\n"):
            result = self.run_step(values)
            self.assertEqual((result.returncode, result.stdout), (0, ""), values)

    def test_a_companion_with_no_or_malformed_primary_repo_fails_closed(self) -> None:
        for repo in ("", "primary", "a/b/c", "a/b;rm", "/b", "../x", "a/..", ".x/y", "a/", "a/.b", "a..b/c", "-x/y", "x/-y"):
            result = self.run_step(f"role: 'companion'\nprimary_repo: '{repo}'\n")
            self.assertNotEqual(result.returncode, 0, repo)
            self.assertEqual(result.stdout, "", repo)

    def test_the_step_reads_role_and_repo_through_forge_values_with_no_case_or_swallowed_failure(self) -> None:
        run = steps()["primary"]["run"]
        self.assertIn("forge_values.py role", run)
        self.assertIn("forge_values.py get-repo primary_repo", run)
        for banned in ("get role", "|| true", "case "):
            self.assertNotIn(banned, run)

    def test_an_unknown_role_fails_closed_rather_than_skipping(self) -> None:
        # Guard: red if the role read swallows its failure (`|| true`) and an unreadable role reads as a skip.
        result = self.run_step("role: 'comapnion'\nprimary_repo: 'acme/primary'\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


class HeadRefStep(unittest.TestCase):
    NAME = "Check the PR body's template fields, and its Review: field against the review gate"

    def test_the_head_ref_is_set_in_env_only_for_a_same_repo_head(self) -> None:
        step = steps()[self.NAME]
        expr = step["env"]["HEAD_REF"]
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", expr)
        self.assertIn("github.event.pull_request.head.ref", expr)
        self.assertTrue(expr.rstrip(" }").endswith("|| ''"), expr)

    def test_the_ref_is_never_interpolated_into_the_script(self) -> None:
        run = steps()[self.NAME]["run"]
        self.assertNotIn("${{", run)
        self.assertIn('--head-ref "$HEAD_REF"', run)

    def test_the_checker_receives_the_ref_as_one_argument(self) -> None:
        run = steps()[self.NAME]["run"]
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            scripts.mkdir()
            (scripts / "check_review_gate.py").write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n")
            for ref in ("forge-donation/abc", "", "x; touch pwned"):
                result = subprocess.run(["bash", "-e", "-c", run], cwd=tmp, env={**os.environ, "HEAD_REF": ref}, capture_output=True, text=True, check=False)
                self.assertEqual(result.stdout.strip(), f'["/tmp/pr_body.txt", "/tmp/pr_files.txt", "--head-ref", {__import__("json").dumps(ref)}, "--diff", "/tmp/pr.diff"]')
            self.assertFalse((Path(tmp) / "pwned").exists())


class DiffFetchStep(unittest.TestCase):
    """The fetch step hands the checker the PR's unified diff, or an empty file when the API refuses it."""

    NAME = "Write the PR body and changed-file list"
    DIFF = "+++ b/scripts/a.py\n+    _guarded_write(x)\n"
    # The stub answers `pulls/<n>` with the diff only when asked for the diff media type, like the real API.
    GH = r'''#!/bin/bash
echo "$*" >> "$STUB_LOG"
case "$*" in
  "pr view"*) echo body ;;
  *"/files"*) echo scripts/a.py ;;
  *"repos/o/r/pulls/7 -H Accept: application/vnd.github.diff"*)
    [ "$STUB_DIFF" = refuse ] && exit 1
    [ "$STUB_DIFF" = partial ] && { printf 'partial-body'; exit 1; }
    printf '%s' "$STUB_DIFF" ;;
  *) echo "unexpected gh call: $*" >&2; exit 1 ;;
esac
'''

    def _run(self, diff: str) -> tuple[subprocess.CompletedProcess[str], Path, str]:
        run = steps()[self.NAME]["run"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bin").mkdir()
            (root / "bin" / "gh").write_text(self.GH)
            (root / "bin" / "gh").chmod(0o755)
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "STUB_LOG": str(root / "log"), "STUB_DIFF": diff,
                   "REPO": "o/r", "PR_NUMBER": "7", "GH_TOKEN": "x"}
            result = subprocess.run(["bash", "-e", "-c", run.replace("/tmp/", f"{tmp}/")], env=env, capture_output=True, text=True, check=False)
            return result, root, (root / "pr.diff").read_text() if (root / "pr.diff").exists() else ""

    def test_the_diff_is_fetched_from_the_pull_endpoint_with_the_diff_media_type_into_pr_diff(self) -> None:
        # Guard: red if the Accept header, the endpoint or the redirect target changes (a JSON body or an empty file would match fewer threat-model rows silently).
        result, _, diff = self._run(self.DIFF)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(diff, self.DIFF)

    def test_a_refused_diff_leaves_an_empty_file_and_a_warning_and_the_step_still_succeeds(self) -> None:
        # Guard: red if the `||` fallback is removed, so a very large diff fails the whole check instead of degrading to a path-only match.
        result, _, diff = self._run("refuse")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(diff, "")
        self.assertIn("could not fetch the PR diff", result.stderr)

    def test_the_changed_file_list_still_comes_from_the_paginated_files_endpoint(self) -> None:
        # Guard: red if the file listing moves to the diff endpoint, which truncates on a large diff and would drop a disqualifying file.
        run = steps()[self.NAME]["run"]
        self.assertIn('gh api "repos/$REPO/pulls/$PR_NUMBER/files" --paginate --jq \'.[].filename\' > /tmp/pr_files.txt', run)
        self.assertIn('gh pr view "$PR_NUMBER" --json body -q .body > /tmp/pr_body.txt', run)

    def test_a_fetch_that_fails_after_a_partial_body_leaves_an_empty_file(self) -> None:
        # Guard: red if the `||` fallback stops truncating pr.diff, so a half-written diff reaches the checker.
        result, _, diff = self._run("partial")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(diff, "")


if __name__ == "__main__":
    sys.exit(unittest.main())
