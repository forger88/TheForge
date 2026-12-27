"""Guard tests for check_release_tag.py, run standalone:
python3 scripts/test_check_release_tag.py
"""

from __future__ import annotations

import hashlib
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_release_tag as guard  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *IDENTITY, *args], cwd=repo, check=True, capture_output=True, text=True, env=clean_git_env()
    )
    return result.stdout.strip()


def _notes(body: str, version: str = "1.0.0") -> str:
    return f"# Release notes\n\n## v{version} (2026-01-01)\n\n{body}\n\n### Known issues\n\nNone.\n\n## v0.9.0 (2025-12-01)\n\nOlder.\n"


def _section(body: str, version: str = "1.0.0") -> str:
    return f"## v{version} (2026-01-01)\n\n{body}\n\n### Known issues\n\nNone."


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.remote = root / "remote.git"
        self.work = root / "work"
        self.other = root / "other"
        subprocess.run(
            ["git", "init", "--bare", "-b", "main", str(self.remote)], check=True, capture_output=True, env=clean_git_env()
        )
        subprocess.run(["git", "clone", "-q", str(self.remote), str(self.work)], check=True, capture_output=True, env=clean_git_env())
        _git(self.work, "checkout", "-q", "-B", "main")
        self.first = self.commit(self.work, _notes("First draft."))
        _git(self.work, "push", "-q", "origin", "main")
        self.set_markers(self.first, self.first, self.first)
        self.message = root / "message.txt"
        self.message.write_text(_section("First draft."), encoding="utf-8")

    def set_markers(self, clean_green: str | None, review_clean: str | None, reviewed: str | None) -> None:
        """Point each marker branch on the remote at a commit, or delete it when None."""
        for name, sha in (("clean-green", clean_green), ("review-clean", review_clean), ("reviewed", reviewed)):
            if sha is None:
                subprocess.run(
                    ["git", "-C", str(self.remote), "update-ref", "-d", f"refs/heads/{name}"], check=True, env=clean_git_env()
                )
            else:
                _git(self.work, "push", "-q", "--force", "origin", f"{sha}:refs/heads/{name}")

    def commit(self, repo: Path, notes: str, sidecar: str | None = None) -> str:
        notes_path = repo / "docs" / "release-notes.md"
        notes_path.parent.mkdir(parents=True, exist_ok=True)
        notes_path.write_text(notes, encoding="utf-8")
        if sidecar is not None:
            (repo / "docs" / "release-notes" / "1.0.0.integrator-steps.json").parent.mkdir(parents=True, exist_ok=True)
            (repo / "docs" / "release-notes" / "1.0.0.integrator-steps.json").write_text(sidecar, encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "change")
        return _git(repo, "rev-parse", "HEAD")

    def advance_remote(self, notes: str, sidecar: str | None = None) -> str:
        """A second clone pushes a commit to the remote; `work` has not fetched it."""
        if not self.other.exists():
            subprocess.run(
                ["git", "clone", "-q", str(self.remote), str(self.other)], check=True, capture_output=True, env=clean_git_env()
            )
        _git(self.other, "pull", "-q", "origin", "main")
        sha = self.commit(self.other, notes, sidecar)
        _git(self.other, "push", "-q", "origin", "main")
        return sha

    def run_check(self, commit: str | None = None, **opts: str) -> tuple[int, str, str]:
        argv = [
            "--repo", str(self.work),
            "--version", "1.0.0",
            "--commit", commit or self.first,
            "--message-file", str(opts.pop("message_file", self.message)),
        ]
        for name, value in opts.items():
            argv += [f"--{name.replace('_', '-')}", value]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = guard.main(argv)
        return code, out.getvalue(), err.getvalue()


class MarkerChecks(Fixture):
    """Check 7: the intended commit is the fetched clean-green, and the marker order holds."""

    def second(self) -> str:
        (self.work / "unrelated.txt").write_text(f"{_git(self.work, 'rev-parse', 'HEAD')}\n", encoding="utf-8")
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-q", "-m", "unrelated change")
        _git(self.work, "push", "-q", "origin", "main")
        return _git(self.work, "rev-parse", "HEAD")

    def test_a_commit_that_is_not_clean_green_stops(self) -> None:
        later = self.second()
        self.set_markers(self.first, later, later)
        code, out, _ = self.run_check(commit=later)
        self.assertEqual(code, 1, out)
        self.assertIn("check 7: the intended commit is not origin/clean-green's tip", out)

    def test_each_missing_marker_stops(self) -> None:
        for missing in range(3):
            with self.subTest(missing=missing):
                shas: list[str | None] = [self.first, self.first, self.first]
                shas[missing] = None
                self.set_markers(*shas)
                code, out, _ = self.run_check()
                self.assertEqual(code, 1, out)
                self.assertIn("check 7: marker branch(es)", out)
        self.set_markers(self.first, self.first, self.first)

    def test_clean_green_ahead_of_review_clean_stops(self) -> None:
        later = self.second()
        self.set_markers(later, self.first, later)
        code, out, _ = self.run_check(commit=later)
        self.assertEqual(code, 1, out)
        self.assertIn("check 7: clean-green is not at or behind review-clean", out)

    def test_review_clean_ahead_of_reviewed_stops(self) -> None:
        later = self.second()
        self.set_markers(self.first, later, self.first)
        code, out, _ = self.run_check(accept_behind=later)
        self.assertEqual(code, 1, out)
        self.assertIn("check 7: review-clean is not at or behind reviewed", out)

    def test_markers_in_order_with_the_intended_commit_at_clean_green_is_ok(self) -> None:
        later = self.second()
        self.set_markers(self.first, self.first, later)
        code, out, _ = self.run_check(accept_behind=later)
        self.assertEqual(code, 0, out)
        self.assertIn("origin/clean-green: " + self.first, out)

    def test_a_marker_the_remote_no_longer_has_is_not_read_from_a_stale_local_ref(self) -> None:
        self.run_check()
        self.set_markers(self.first, self.first, None)
        code, out, _ = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertIn("origin/reviewed: missing", out)

    def move_markers_from_a_second_clone(self, sha: str) -> None:
        """Force every marker to `sha` from the second clone, so `work`'s tracking refs go stale."""
        for name in ("clean-green", "review-clean", "reviewed"):
            _git(self.other, "push", "-q", "--force", "origin", f"{sha}:refs/heads/{name}")

    def test_a_marker_moved_on_the_remote_is_read_from_a_fresh_fetch_not_a_stale_local_ref(self) -> None:
        """Guard: red if the marker fetch names no destination ref, so a clean-green moved on the remote still reads as the old tip."""
        _git(self.work, "config", "--unset-all", "remote.origin.fetch")  # no opportunistic update: only the explicit destination moves the ref
        self.assertEqual(self.run_check()[0], 0)
        later = self.advance_remote(_notes("Second draft."))
        self.move_markers_from_a_second_clone(later)
        self.assertEqual(_git(self.work, "rev-parse", "refs/remotes/origin/clean-green"), self.first)
        code, out, _ = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertIn(f"origin/clean-green: {later}", out)
        self.assertIn("check 7: the intended commit is not origin/clean-green's tip", out)

    def test_a_marker_force_moved_to_a_non_descendant_is_still_fetched(self) -> None:
        """Guard: red if the marker refspec loses its `+`, so a marker force-moved off the old tip reads as missing instead of its new value."""
        _git(self.work, "config", "--unset-all", "remote.origin.fetch")
        old = self.advance_remote(_notes("Second draft."))
        self.move_markers_from_a_second_clone(old)
        _git(self.work, "fetch", "-q", "origin", "main")
        self.run_check(commit=old)
        self.assertEqual(_git(self.work, "rev-parse", "refs/remotes/origin/clean-green"), old)
        _git(self.other, "reset", "-q", "--hard", self.first)
        sibling = self.commit(self.other, _notes("Rewritten draft."))
        _git(self.other, "push", "-q", "origin", f"{sibling}:refs/heads/side")
        _git(self.work, "fetch", "-q", "origin", "side")
        self.move_markers_from_a_second_clone(sibling)
        code, out, err = self.run_check(commit=sibling, accept_behind=sibling)
        self.assertIn(f"origin/clean-green: {sibling}", out, err)
        self.assertNotIn("missing", out)


class PreTagChecks(Fixture):
    def test_matching_commit_message_and_tip_is_ok(self) -> None:
        code, out, _ = self.run_check()
        self.assertEqual(code, 0, out)
        self.assertIn("PRE-TAG CHECK: OK", out)
        self.assertIn("section sha256:", out)
        self.assertIn(f"intended commit: {self.first}", out)
        self.assertIn(f"origin/main tip:  {self.first}", out)
        self.assertNotIn("commits on origin/main after", out)

    def test_the_report_names_the_sha256_of_the_section_the_owner_approves(self) -> None:
        _, out, _ = self.run_check()
        digest = hashlib.sha256(_section("First draft.").encode("utf-8")).hexdigest()
        self.assertIn(f"section sha256: {digest}", out)

    def test_a_failed_check_prints_the_stop_verdict_and_never_the_ok_one(self) -> None:
        self.message.write_text(_section("An earlier draft."), encoding="utf-8")
        _, out, _ = self.run_check()
        self.assertIn("PRE-TAG CHECK: STOP", out)
        self.assertNotIn("PRE-TAG CHECK: OK", out)

    def test_an_annotated_tag_as_the_commit_resolves_to_the_commit_it_points_at(self) -> None:
        # Without the `^{commit}` peel the tag object's own sha is compared with the tip and
        # reported as "behind", though the tag points at the tip.
        _git(self.work, "tag", "-a", "-m", "draft", "draft-tag", self.first)
        code, out, _ = self.run_check(commit=_git(self.work, "rev-parse", "draft-tag"))
        self.assertEqual(code, 0, out)
        self.assertIn(f"intended commit: {self.first}", out)

    def test_check_1_existing_remote_tag_stops(self) -> None:
        _git(self.work, "tag", "-a", "v1.0.0", "-m", "x")
        _git(self.work, "push", "-q", "origin", "v1.0.0")
        _git(self.work, "tag", "-d", "v1.0.0")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("check 1", out)

    def test_check_1_remote_tag_outside_mains_history_stops(self) -> None:
        _git(self.work, "checkout", "-q", "-b", "side")
        side = self.commit(self.work, _notes("Side work."))
        _git(self.work, "tag", "-a", "v1.0.0", "-m", "x", side)
        _git(self.work, "push", "-q", "origin", "v1.0.0")
        _git(self.work, "tag", "-d", "v1.0.0")
        _git(self.work, "checkout", "-q", "main")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("check 1", out)

    def test_non_ascii_section_text_matches_a_utf8_message_file(self) -> None:
        body = "Caf\u00e9 \u2014 na\u00efve notes."
        commit = self.commit(self.work, _notes(body))
        _git(self.work, "push", "-q", "origin", "main")
        self.set_markers(commit, commit, commit)
        self.message.write_text(_section(body), encoding="utf-8")
        code, out, _ = self.run_check(commit=commit)
        self.assertEqual(code, 0, out)

    def test_a_version_with_anything_around_it_exits_2(self) -> None:
        for version in ("1.0.0x", "x1.0.0", "1.0"):
            with self.subTest(version=version), redirect_stderr(io.StringIO()):
                code = guard.main(
                    ["--repo", str(self.work), "--version", version, "--commit", self.first, "--message-file", str(self.message)]
                )
                self.assertEqual(code, 2)

    def test_the_check_does_not_import_the_remotes_tags_into_the_clone(self) -> None:
        self.advance_remote(_notes("First draft.") + "\nTail.\n")
        _git(self.other, "tag", "-a", "v0.9.0", "-m", "x", self.first)
        _git(self.other, "push", "-q", "origin", "v0.9.0")
        self.run_check()
        self.assertEqual(_git(self.work, "tag", "--list"), "")

    def test_version_with_a_leading_v_exits_2(self) -> None:
        err_buf = io.StringIO()
        with redirect_stderr(err_buf):
            code = guard.main(["--repo", str(self.work), "--version", "v1.0.0", "--commit", self.first, "--message-file", str(self.message)])
        self.assertEqual(code, 2)
        self.assertIn("without a leading v", err_buf.getvalue())

    def test_check_1_existing_local_tag_stops(self) -> None:
        _git(self.work, "tag", "v1.0.0")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("check 1", out)

    def test_check_2_commit_not_an_ancestor_stops(self) -> None:
        _git(self.work, "checkout", "-q", "-b", "side")
        side = self.commit(self.work, _notes("First draft.") + "\nExtra.\n")
        _git(self.work, "checkout", "-q", "main")
        code, out, _ = self.run_check(commit=side)
        self.assertEqual(code, 1)
        self.assertIn("check 2", out)
        self.assertNotIn("commits on origin/main after", out)

    def test_check_3_behind_without_acceptance_stops(self) -> None:
        self.advance_remote(_notes("First draft.") + "\nA later note.\n")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("check 3", out)
        self.assertIn("commits on origin/main after the intended commit: 1", out)
        self.assertEqual(out.count("\n  "), 1)

    def test_the_listed_commits_are_those_after_the_intended_commit_not_the_head_history(self) -> None:
        second = self.commit(self.work, _notes("First draft.") + "\nSecond.\n")
        _git(self.work, "push", "-q", "origin", "main")
        self.advance_remote(_notes("First draft.") + "\nSecond.\nThird.\n")
        code, out, _ = self.run_check(commit=second)
        self.assertEqual(code, 1)
        self.assertIn("commits on origin/main after the intended commit: 1", out)
        self.assertEqual(out.count("\n  "), 1)

    def test_check_3_behind_with_acceptance_of_the_tip_is_ok(self) -> None:
        tip = self.advance_remote(_notes("First draft.") + "\nA later note.\n")
        code, out, _ = self.run_check(accept_behind=tip)
        self.assertEqual(code, 0, out)

    def test_check_3_acceptance_of_an_older_tip_stops(self) -> None:
        old_tip = self.advance_remote(_notes("First draft.") + "\nOne.\n")
        self.advance_remote(_notes("First draft.") + "\nTwo.\n")
        code, out, _ = self.run_check(accept_behind=old_tip)
        self.assertEqual(code, 1)
        self.assertIn("check 3", out)

    def test_check_4_section_rewritten_on_the_tip_stops_even_when_behind_is_accepted(self) -> None:
        tip = self.advance_remote(_notes("Rewritten notes."))
        code, out, _ = self.run_check(accept_behind=tip)
        self.assertEqual(code, 1)
        self.assertIn("check 4", out)
        self.assertIn("-Rewritten notes.", out)

    def test_check_4_section_differs_from_the_approved_ref_stops(self) -> None:
        approved = self.commit(self.work, _notes("Approved wording."))
        _git(self.work, "push", "-q", "origin", "main")
        later = self.commit(self.work, _notes("Edited after approval."))
        _git(self.work, "push", "-q", "origin", "main")
        self.message.write_text(_section("Edited after approval."), encoding="utf-8")
        code, out, _ = self.run_check(commit=later, approved_ref=approved)
        self.assertEqual(code, 1)
        self.assertIn("--approved-ref", out)

    def test_check_4_missing_section_stops(self) -> None:
        bare = self.commit(self.work, "# Release notes\n")
        _git(self.work, "push", "-q", "origin", "main")
        code, out, _ = self.run_check(commit=bare)
        self.assertEqual(code, 1)
        self.assertIn("has no `## v1.0.0` section", out)

    def test_check_5_message_from_an_earlier_draft_stops(self) -> None:
        self.message.write_text(_section("An earlier draft."), encoding="utf-8")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("check 5", out)

    def test_check_5_message_with_headings_stripped_stops(self) -> None:
        stripped = "\n".join(line for line in _section("First draft.").splitlines() if not line.startswith("#"))
        self.message.write_text(stripped, encoding="utf-8")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("check 5", out)

    def test_check_5_crlf_message_file_passes(self) -> None:
        self.message.write_bytes(_section("First draft.").replace("\n", "\r\n").encode("utf-8") + b"\r\n")
        code, out, _ = self.run_check()
        self.assertEqual(code, 0, out)

    def test_check_6_sidecar_differing_from_the_tip_stops(self) -> None:
        tip = self.advance_remote(_notes("First draft."), sidecar='{"version": "1.0.0", "items": []}')
        code, out, _ = self.run_check(accept_behind=tip)
        self.assertEqual(code, 1)
        self.assertIn("check 6", out)

    def test_remote_moved_after_the_last_local_fetch_is_still_seen(self) -> None:
        _git(self.work, "fetch", "-q", "origin")
        self.advance_remote(_notes("First draft.") + "\nMoved.\n")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("check 3", out)

    def test_bad_revision_exits_2(self) -> None:
        code, _, err = self.run_check(commit="0" * 40)
        self.assertEqual(code, 2)
        self.assertIn("is not a commit", err)

    def test_a_symbolic_or_short_commit_exits_2_before_anything_is_checked(self) -> None:
        for value in ("origin/main", "HEAD", "draft-tag", self.first[:7], self.first.upper(), self.first + "0", "g" * 64, "g" * 40):
            with self.subTest(commit=value):
                code, out, err = self.run_check(commit=value)
                self.assertEqual(code, 2)
                self.assertIn("--commit must be a full lowercase hex sha", err)
                self.assertNotIn("PRE-TAG CHECK", out)

    def test_a_symbolic_or_short_approved_ref_exits_2(self) -> None:
        for value in ("origin/main", self.first[:7]):
            with self.subTest(approved_ref=value):
                code, _, err = self.run_check(approved_ref=value)
                self.assertEqual(code, 2)
                self.assertIn("--approved-ref must be a full lowercase hex sha", err)

    def test_a_moved_branch_cannot_stand_in_for_the_commit_the_owner_saw(self) -> None:
        self.advance_remote(_notes("A later draft."))
        code, out, _ = self.run_check(commit="origin/main")
        self.assertEqual(code, 2)
        self.assertNotIn("PRE-TAG CHECK: OK", out)

    def test_a_sixty_four_digit_sha_is_a_full_sha_and_reaches_git(self) -> None:
        for value in ("0123456789abcdef" * 4, "0123456789abcdef" * 2 + "0" * 8):
            with self.subTest(commit=value):
                code, _, err = self.run_check(commit=value)
                self.assertEqual(code, 2)
                self.assertIn("is not a commit", err)
                self.assertNotIn("must be a full", err)

    def test_missing_message_file_exits_2(self) -> None:
        code, _, err = self.run_check(message_file=str(self.message) + ".missing")
        self.assertEqual(code, 2)
        self.assertIn("does not exist", err)

    def test_flag_shaped_commit_exits_2(self) -> None:
        err_buf = io.StringIO()
        with redirect_stderr(err_buf):
            code = guard.main(
                ["--repo", str(self.work), "--version", "1.0.0", "--commit=--upload-pack=x", "--message-file", str(self.message)]
            )
        err = err_buf.getvalue()
        self.assertEqual(code, 2)
        self.assertIn("refusing to pass it to git", err)

    def test_a_different_tag_on_the_remote_does_not_stop(self) -> None:
        _git(self.work, "tag", "-a", "v0.9.0", "-m", "x")
        _git(self.work, "push", "-q", "origin", "v0.9.0")
        code, out, _ = self.run_check()
        self.assertEqual(code, 0, out)

    def test_a_narrowed_fetch_refspec_still_sees_the_moved_main(self) -> None:
        _git(self.work, "config", "remote.origin.fetch", "+refs/heads/other:refs/remotes/origin/other")
        self.advance_remote(_notes("First draft.") + "\nMoved.\n")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("check 3", out)

    def test_tip_without_the_section_stops_without_crashing(self) -> None:
        self.advance_remote("# Release notes\n")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("check 4", out)
        self.assertIn("the section differs from the tip's", out)

    def test_unreachable_remote_exits_2(self) -> None:
        code, _, err = self.run_check(remote="no-such-remote")
        self.assertEqual(code, 2)
        self.assertIn("failed", err)

    def test_message_file_that_is_not_utf8_exits_2(self) -> None:
        self.message.write_bytes(b"\xff\xfe not utf-8")
        code, _, err = self.run_check()
        self.assertEqual(code, 2)
        self.assertIn("error:", err)

    def test_flag_shaped_approved_ref_and_remote_exit_2(self) -> None:
        for flag in ("--approved-ref", "--remote"):
            with self.subTest(flag=flag):
                err_buf = io.StringIO()
                with redirect_stderr(err_buf):
                    code = guard.main(
                        ["--repo", str(self.work), "--version", "1.0.0", "--commit", self.first,
                         "--message-file", str(self.message), f"{flag}=--upload-pack=x"]
                    )
                self.assertEqual(code, 2)
                self.assertIn("refusing to pass it to git", err_buf.getvalue())

    def test_missing_arguments_exit_2(self) -> None:
        with redirect_stderr(io.StringIO()):
            self.assertEqual(guard.main([]), 2)

    def test_the_script_runs_as_a_command(self) -> None:
        result = subprocess.run(
            [sys.executable, str(Path(guard.__file__)), "--version", "1.0.0"],
            capture_output=True, text=True, env=clean_git_env(),
        )
        self.assertEqual(result.returncode, 2)


class SectionText(unittest.TestCase):
    def test_section_stops_at_the_next_second_level_heading(self) -> None:
        self.assertEqual(guard.section_text(_notes("Body."), "1.0.0"), _section("Body."))

    def test_no_notes_file_is_none(self) -> None:
        self.assertIsNone(guard.section_text(None, "1.0.0"))

    def test_crlf_notes_give_the_same_section_as_lf_notes(self) -> None:
        crlf = _notes("Body.").replace("\n", "\r\n")
        self.assertEqual(guard.section_text(crlf, "1.0.0"), _section("Body."))

    def test_missing_version_is_none(self) -> None:
        self.assertIsNone(guard.section_text(_notes("Body."), "2.0.0"))


if __name__ == "__main__":
    unittest.main()
