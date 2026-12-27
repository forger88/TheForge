"""Guard tests for check_integrator_steps.py, run standalone:
python3 scripts/test_check_integrator_steps.py
"""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_integrator_steps as guard  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True, env=clean_git_env())


def _tag(repo: Path, name: str, epoch: int, rev: str = "HEAD") -> None:
    """An annotated tag whose tagger date is `epoch`, so `--as-of` has a fixed date to compare."""
    env = {**clean_git_env(), "GIT_COMMITTER_DATE": f"{epoch} +0000"}
    subprocess.run(
        ["git", "tag", "-a", "-m", name, name, rev], cwd=repo, check=True, capture_output=True, text=True, env=env
    )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


RELEASE_NOTES_V1 = """\
# Release notes

## v1.0.0 (2026-01-01)

A first release.

### Enhancements

None.

### Bug fixes

None.

### Known issues

None.

### For integrators

**Breaking changes: none**

- Create the `example` label before the next commit. (#1)
- Rename the `OLD_VAR` environment variable to `NEW_VAR`. (#2)

Plus 0 internal changes.
"""

RELEASE_NOTES_V2 = (
    RELEASE_NOTES_V1
    + """
## v2.0.0 (2026-02-01)

A second release.

### Enhancements

None.

### Bug fixes

None.

### Known issues

None.

### For integrators

**Breaking changes: none**

- Accept the new `widget_mode` Copier question. (#3)

Plus 0 internal changes.
"""
)

SIDECAR_V2 = """\
{
  "version": "2.0.0",
  "items": [
    {"id": "3", "breaking": false, "summary": "Accept the new widget_mode Copier question."}
  ]
}
"""

RELEASE_NOTES_V3 = """\
# Release notes

## v3.0.0 (2026-03-01)

A third release.

### Enhancements

None.

### Bug fixes

None.

### Known issues

None.

### For integrators

**Breaking changes:**

- A breaking change to the widget API. (#4)
- Another breaking change. (#5)

- A plain bullet citing three issues at once. (#6, #7, #8)

Plus 0 internal changes.
"""


class RepoFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "test@example.com")
        _git(self.repo, "config", "user.name", "Test")

    def commit(self, message: str) -> str:
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", message)
        result = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            env=clean_git_env(),
        )
        return result.stdout.strip()


class TestCollect(RepoFixture):
    def test_no_releases_in_range_is_empty(self) -> None:
        _write(self.repo / "docs/release-notes.md", "# Release notes\n")
        base = self.commit("base")
        self.assertEqual(guard.collect(self.repo, base, base), [])

    def test_fallback_parses_bullets_with_issue_numbers(self) -> None:
        _write(self.repo / "README.md", "placeholder\n")
        base = self.commit("base")
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        self.commit("v1")
        _git(self.repo, "tag", "v1.0.0")
        items = guard.collect(self.repo, base, "v1.0.0")
        self.assertEqual([item.id for item in items], ["1", "2"])
        self.assertEqual(items[0].version, "1.0.0")
        self.assertIn("example", items[0].summary)

    def test_sidecar_is_preferred_over_fallback(self) -> None:
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        self.commit("base")
        _git(self.repo, "tag", "v1.0.0")
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V2)
        _write(self.repo / "docs/release-notes/2.0.0.integrator-steps.json", SIDECAR_V2)
        self.commit("v2")
        _git(self.repo, "tag", "v2.0.0")
        items = guard.collect(self.repo, "v1.0.0", "v2.0.0")
        self.assertEqual([item.id for item in items], ["3"])
        self.assertEqual(items[0].summary, "Accept the new widget_mode Copier question.")

    def test_range_spans_multiple_releases_oldest_first(self) -> None:
        _write(self.repo / "README.md", "placeholder\n")
        base = self.commit("base")
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        self.commit("v1")
        _git(self.repo, "tag", "v1.0.0")
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V2)
        self.commit("v2")
        _git(self.repo, "tag", "v2.0.0")
        items = guard.collect(self.repo, base, "v2.0.0")
        self.assertEqual([item.id for item in items], ["1", "2", "3"])

    def test_sidecar_breaking_and_refs_are_read(self) -> None:
        _write(self.repo / "README.md", "placeholder\n")
        base = self.commit("base")
        _write(self.repo / "docs/release-notes.md", "# Release notes\n")
        _write(
            self.repo / "docs/release-notes/1.0.0.integrator-steps.json",
            '{"version": "1.0.0", "items": [{"id": "40", "breaking": true, '
            '"summary": "Breaking thing.", "refs": ["41", "42"]}]}',
        )
        self.commit("v1")
        _git(self.repo, "tag", "v1.0.0")
        items = guard.collect(self.repo, base, "v1.0.0")
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0].breaking)
        self.assertEqual(items[0].refs, ("41", "42"))

    def test_malformed_sidecar_raises(self) -> None:
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        base = self.commit("base")
        _write(self.repo / "docs/release-notes/1.0.0.integrator-steps.json", "{not json")
        self.commit("bad sidecar")
        _git(self.repo, "tag", "v1.0.0")
        with self.assertRaises(guard.IntegratorStepsError):
            guard.collect(self.repo, base, "v1.0.0")

    def test_released_sidecar_repeating_an_id_keeps_both_items(self) -> None:
        # A tag is immutable, so a repeated id in a sidecar already released must not block a sync.
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        base = self.commit("base")
        _write(
            self.repo / "docs/release-notes/1.0.0.integrator-steps.json",
            '{"version": "1.0.0", "items": [{"id": "9", "summary": "One."}, {"id": "9", "summary": "Two."}]}',
        )
        self.commit("dup sidecar")
        _git(self.repo, "tag", "v1.0.0")
        items = guard.collect(self.repo, base, "v1.0.0")
        self.assertEqual([(item.id, item.summary) for item in items], [("9", "One."), ("9", "Two.")])

    def test_an_id_already_listed_by_an_earlier_release_is_dropped_from_a_later_one(self) -> None:
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        base = self.commit("base")
        _write(
            self.repo / "docs/release-notes/1.0.0.integrator-steps.json",
            '{"version": "1.0.0", "items": [{"id": "9", "summary": "Earlier."}]}',
        )
        self.commit("v1 sidecar")
        _git(self.repo, "tag", "v1.0.0")
        _write(
            self.repo / "docs/release-notes/2.0.0.integrator-steps.json",
            '{"version": "2.0.0", "items": [{"id": "9", "summary": "Later."}, {"id": "3", "summary": "New."}]}',
        )
        self.commit("v2 sidecar")
        _git(self.repo, "tag", "v2.0.0")
        items = guard.collect(self.repo, base, "v2.0.0")
        self.assertEqual([(item.id, item.summary) for item in items], [("9", "Earlier."), ("3", "New.")])

    def test_notes_only_release_keeps_two_bullets_citing_one_ticket(self) -> None:
        _write(self.repo / "README.md", "placeholder\n")
        base = self.commit("base")
        notes = RELEASE_NOTES_V3.replace("- Another breaking change. (#5)", "- Another breaking change. (#4)")
        _write(self.repo / "docs/release-notes.md", notes)
        self.commit("v3 repeated ticket")
        _git(self.repo, "tag", "v3.0.0")
        items = guard.collect(self.repo, base, "v3.0.0")
        self.assertEqual([item.id for item in items][:2], ["4", "4"])
        self.assertEqual(len({item.summary for item in items}), len(items))

    def test_fallback_handles_multi_ref_bullets_and_breaking_section(self) -> None:
        _write(self.repo / "README.md", "placeholder\n")
        base = self.commit("base")
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V3)
        self.commit("v3")
        _git(self.repo, "tag", "v3.0.0")
        items = guard.collect(self.repo, base, "v3.0.0")
        self.assertEqual([item.id for item in items], ["4", "5", "6"])
        self.assertTrue(items[0].breaking)
        self.assertTrue(items[1].breaking)
        self.assertFalse(items[2].breaking)
        self.assertEqual(items[2].refs, ("7", "8"))

    def test_unresolvable_revision_raises(self) -> None:
        _write(self.repo / "docs/release-notes.md", "# Release notes\n")
        self.commit("base")
        with self.assertRaises(guard.IntegratorStepsError):
            guard.collect(self.repo, "not-a-real-rev", "HEAD")


class TestLateRelease(RepoFixture):
    """A release tagged after a sync, on a commit that sync already held."""

    def _late_tagged(self) -> tuple[str, str]:
        """v1.0.0 on the first commit; `old` (what Copier records) is the second; v2.0.0 is tagged on
        `old` afterwards; the third commit is `new`. Returns (old as `git describe` writes it, new)."""
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        self.commit("v1")
        _git(self.repo, "tag", "v1.0.0")
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V2)
        old_sha = self.commit("v2 notes")
        described = subprocess.run(
            ["git", "-C", str(self.repo), "describe", "--tags", "--always", old_sha],
            capture_output=True,
            text=True,
            check=True,
            env=clean_git_env(),
        ).stdout.strip()
        _git(self.repo, "tag", "v2.0.0", old_sha)
        _write(self.repo / "README.md", "later\n")
        return described, self.commit("later")

    def test_a_release_tagged_after_the_sync_on_an_already_held_commit_is_listed(self) -> None:
        old, new = self._late_tagged()
        self.assertRegex(old, r"^v1\.0\.0-1-g[0-9a-f]+$")
        items = guard.collect(self.repo, old, new)
        self.assertEqual([(item.id, item.version) for item in items], [("3", "2.0.0")])

    def test_the_frontier_tag_and_older_tags_are_not_listed_again(self) -> None:
        old, new = self._late_tagged()
        self.assertNotIn("1.0.0", [item.version for item in guard.collect(self.repo, old, new)])

    def test_an_exact_tag_name_as_old_lists_the_late_tag_too(self) -> None:
        _, new = self._late_tagged()
        self.assertEqual([item.id for item in guard.collect(self.repo, "v1.0.0", new)], ["3"])

    def test_a_bare_hex_old_has_no_frontier_so_every_tag_in_new_is_listed(self) -> None:
        _, new = self._late_tagged()
        old_sha = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "--short", "v2.0.0"],
            capture_output=True,
            text=True,
            check=True,
            env=clean_git_env(),
        ).stdout.strip()
        self.assertEqual(sorted(item.id for item in guard.collect(self.repo, old_sha, new)), ["1", "2", "3"])

    def test_a_frontier_tag_missing_from_the_clone_falls_back_with_a_warning(self) -> None:
        _, new = self._late_tagged()
        sha = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "--short", "v2.0.0"],
            capture_output=True,
            text=True,
            check=True,
            env=clean_git_env(),
        ).stdout.strip()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            tags = guard._release_tags_in_range(self.repo, f"v9.9.9-4-g{sha}", new)
        self.assertIn("v9.9.9", err.getvalue())
        self.assertEqual(tags, [], "the fallback bound is old itself, so nothing at or below it is listed")

    def test_the_frontier_reaches_git_only_as_a_refs_tags_argument(self) -> None:
        old, new = self._late_tagged()
        calls: list[list[str]] = []
        real = guard.run_git

        def spy(cmd: list[str], timeout: int):  # type: ignore[no-untyped-def]
            calls.append(cmd)
            return real(cmd, timeout)

        guard.run_git = spy
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                guard._frontier(self.repo, old)
                for odd in ("--evil-3-gabcdef1", "a b-3-gabcdef1"):
                    guard._frontier(self.repo, odd)
        finally:
            guard.run_git = real
        self.assertTrue(calls)
        self.assertFalse([c for c in calls if any("evil" in arg or "a b" in arg for arg in c)], calls)
        for cmd in calls:
            self.assertTrue(any(arg.startswith("refs/tags/") for arg in cmd), cmd)
        self.assertEqual(guard._frontier(self.repo, old), "refs/tags/v1.0.0")

    def test_a_describe_string_with_trailing_text_is_not_a_frontier(self) -> None:
        old, _ = self._late_tagged()
        self.assertEqual(guard._frontier(self.repo, old), "refs/tags/v1.0.0")
        for odd in (f"{old}-extra", f"{old}z"):
            with self.subTest(old=odd), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(guard._frontier(self.repo, odd), odd)

    def test_only_a_seven_to_forty_digit_hex_string_is_a_bare_sha(self) -> None:
        for old in ("abcdef1", "a" * 40):
            with self.subTest(old=old):
                self.assertIsNone(guard._frontier(self.repo, old))
        for old in ("abcdef", "a" * 41, "abc1234-x", "abc1234z"):
            with self.subTest(old=old):
                self.assertEqual(guard._frontier(self.repo, old), old)

    def test_a_describe_string_needs_digits_between_the_dashes(self) -> None:
        self._late_tagged()
        _git(self.repo, "tag", "v1")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(guard._frontier(self.repo, "v1--gabc1234"), "v1--gabc1234")
            self.assertEqual(guard._frontier(self.repo, "v1-x-gabc1234"), "v1-x-gabc1234")
            self.assertEqual(guard._frontier(self.repo, "v1-2-gabc1234"), "refs/tags/v1")

    def test_tag_names_with_every_allowed_character_are_found(self) -> None:
        self._late_tagged()
        for name in ("A0_B+b/c-d.e", "9z"):
            _git(self.repo, "tag", name)
            with self.subTest(tag=name):
                self.assertTrue(guard._tag_exists(self.repo, name))
        for name in ("-lead", "has space", "_lead", "nope"):
            with self.subTest(tag=name):
                self.assertFalse(guard._tag_exists(self.repo, name))

    def test_a_hex_looking_tag_name_as_old_is_the_frontier_not_a_bare_sha(self) -> None:
        _, new = self._late_tagged()
        _git(self.repo, "tag", "abcdef1", "v2.0.0")
        self.assertEqual(guard.collect(self.repo, "abcdef1", new), [])

    def test_a_failed_tag_listing_raises(self) -> None:
        _, new = self._late_tagged()
        real = guard.run_git

        def failing(which: str):  # type: ignore[no-untyped-def]
            def spy(cmd: list[str], timeout: int):  # type: ignore[no-untyped-def]
                result = real(cmd, timeout)
                if cmd[3:5] == ["tag", which]:
                    result.returncode = 1
                return result

            return spy

        for which in ("--merged", "--no-merged"):
            guard.run_git = failing(which)
            try:
                with self.subTest(listing=which), self.assertRaises(guard.IntegratorStepsError):
                    guard._release_tags_in_range(self.repo, "v1.0.0", new)
            finally:
                guard.run_git = real

    def test_pr_body_mode_fails_while_the_late_release_item_is_unaddressed(self) -> None:
        old, new = self._late_tagged()
        body = Path(self.tmp.name) / "body.txt"
        body.write_text("Integrator steps: none.\n")
        args = ["--template", str(self.repo), "--old", old, "--new", new, "--pr-body", str(body)]
        self.assertEqual(guard.main(args), 1)
        body.write_text("Integrator steps: #3 done.\n")
        self.assertEqual(guard.main(args), 0)


T1 = 1_700_000_000
T2 = 1_700_003_000


class TestAsOf(RepoFixture):
    """`--as-of` drops a tag created after the graded sync merged, from either source of drift."""

    def _two_releases(self) -> tuple[str, str]:
        """base; v1.0.0 (T1) on the commit with its notes; v2.0.0 (T2) on the next. Returns (base, v2 sha)."""
        _write(self.repo / "README.md", "placeholder\n")
        base = self.commit("base")
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        self.commit("v1")
        _tag(self.repo, "v1.0.0", T1)
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V2)
        new = self.commit("v2")
        _tag(self.repo, "v2.0.0", T2)
        return base, new

    def _ids(self, old: str, new: str, as_of: int | None) -> list[str]:
        return [item.id for item in guard.collect(self.repo, old, new, as_of)]

    def test_a_tag_created_after_as_of_is_dropped_from_the_current_range(self) -> None:
        base, new = self._two_releases()
        self.assertEqual(self._ids(base, new, None), ["1", "2", "3"])
        self.assertEqual(self._ids(base, new, T1 + 1000), ["1", "2"])

    def test_a_late_tag_on_an_already_held_commit_is_dropped_too(self) -> None:
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        self.commit("v1")
        _tag(self.repo, "v1.0.0", T1)
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V2)
        old_sha = self.commit("v2 notes")
        old = subprocess.run(
            ["git", "-C", str(self.repo), "describe", "--tags", "--always", old_sha],
            capture_output=True,
            text=True,
            check=True,
            env=clean_git_env(),
        ).stdout.strip()
        _tag(self.repo, "v2.0.0", T2, old_sha)
        _write(self.repo / "README.md", "later\n")
        new = self.commit("later")
        self.assertEqual(self._ids(old, new, T1 + 1000), [])
        self.assertEqual(self._ids(old, new, T2 + 1000), ["3"])

    def test_the_boundary_is_inclusive(self) -> None:
        base, new = self._two_releases()
        self.assertEqual(self._ids(base, new, T2), ["1", "2", "3"])
        self.assertEqual(self._ids(base, new, T2 - 1), ["1", "2"])

    def test_main_passes_while_the_only_unanswered_release_is_after_as_of(self) -> None:
        base, _ = self._two_releases()
        body = Path(self.tmp.name) / "body.txt"
        body.write_text("Integrator steps: #1 done, #2 done.\n")
        args = ["--template", str(self.repo), "--old", base, "--new", "v2.0.0", "--pr-body", str(body)]
        self.assertEqual(guard.main(args), 1)
        self.assertEqual(guard.main([*args, "--as-of", str(T1 + 1000)]), 0)
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(guard.main([*args, "--as-of", "soon"]), 2)

    def test_a_tag_with_no_creation_date_or_an_unreadable_listing_fails_closed(self) -> None:
        base, new = self._two_releases()
        real = guard.run_git

        def broken(kind: str):  # type: ignore[no-untyped-def]
            def spy(cmd: list[str], timeout: int):  # type: ignore[no-untyped-def]
                result = real(cmd, timeout)
                if "for-each-ref" in cmd:
                    if kind == "exit":
                        result.returncode = 1
                    else:
                        result.stdout = ""
                return result

            return spy

        for kind in ("exit", "empty"):
            guard.run_git = broken(kind)
            try:
                with self.subTest(kind=kind), self.assertRaises(guard.IntegratorStepsError):
                    guard.collect(self.repo, base, new, T1 + 1000)
            finally:
                guard.run_git = real

    def test_a_non_tag_ref_named_like_a_tag_does_not_hide_the_tag_date(self) -> None:
        base, new = self._two_releases()
        _git(self.repo, "update-ref", "refs/zzz/v2.0.0", base)
        self.assertEqual(self._ids(base, new, T2 + 1000), ["1", "2", "3"])

    def test_an_unreadable_creation_date_fails_closed(self) -> None:
        base, new = self._two_releases()
        real = guard.run_git

        def spy(cmd: list[str], timeout: int):  # type: ignore[no-untyped-def]
            result = real(cmd, timeout)
            if "for-each-ref" in cmd:
                result.stdout = "v1.0.0 x\nv2.0.0 y\n"
            return result

        guard.run_git = spy
        try:
            with self.assertRaises(guard.IntegratorStepsError):
                guard.collect(self.repo, base, new, T1)
        finally:
            guard.run_git = real

    def test_no_pre_merge_caller_passes_as_of(self) -> None:
        root = Path(__file__).resolve().parent.parent
        callers = [root / "scripts" / "check-merge-text.sh", root / ".github" / "workflows" / "review-gate-check.yml"]
        present = [path for path in callers if path.is_file()]
        if not present:
            self.skipTest("no pre-merge caller of check_integrator_steps.py in this tree")
        invocations = 0
        for path in present:
            # Join backslash continuations so a flag on a later line of the command is seen.
            text = path.read_text(encoding="utf-8").replace("\\\n", " ")
            for line in text.splitlines():
                if "check_integrator_steps.py" in line and "--template" in line:
                    invocations += 1
                    self.assertNotIn("--as-of", line, f"{path.name}: {line.strip()}")
        self.assertGreater(invocations, 0, "a pre-merge caller is present but no invocation was found")


class TestCheckPrBody(unittest.TestCase):
    def test_empty_item_list_always_passes(self) -> None:
        self.assertEqual(guard._check_pr_body("anything at all", []), [])

    def test_missing_marker_fails_when_items_exist(self) -> None:
        item = guard.Item(id="3", version="2.0.0", summary="Do the thing.")
        failures = guard._check_pr_body("no marker here", [item])
        self.assertEqual(len(failures), 1)
        self.assertIn("Integrator steps", failures[0])

    def test_item_addressed_after_marker_passes(self) -> None:
        item = guard.Item(id="3", version="2.0.0", summary="Do the thing.")
        body = "Integrator steps: #3 handled by updating config.\n"
        self.assertEqual(guard._check_pr_body(body, [item]), [])

    def test_item_mentioned_before_marker_only_still_fails(self) -> None:
        item = guard.Item(id="3", version="2.0.0", summary="Do the thing.")
        body = "See #3 above.\n\nIntegrator steps: nothing here.\n"
        failures = guard._check_pr_body(body, [item])
        self.assertEqual(len(failures), 1)
        self.assertIn("#3", failures[0])

    def test_two_items_one_missing(self) -> None:
        items = [
            guard.Item(id="3", version="2.0.0", summary="A."),
            guard.Item(id="4", version="2.0.0", summary="B."),
        ]
        body = "Integrator steps: #3 done.\n"
        failures = guard._check_pr_body(body, items)
        self.assertEqual(len(failures), 1)
        self.assertIn("#4", failures[0])


class TestMain(RepoFixture):
    def test_enumerate_mode_exit_code_reflects_item_count(self) -> None:
        _write(self.repo / "docs/release-notes.md", "# Release notes\n")
        base = self.commit("base")
        self.assertEqual(guard.main(["--template", str(self.repo), "--old", base, "--new", base]), 0)

        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        self.commit("v1")
        _git(self.repo, "tag", "v1.0.0")
        self.assertEqual(guard.main(["--template", str(self.repo), "--old", base, "--new", "v1.0.0"]), 1)

    def test_rejects_flag_like_revision(self) -> None:
        self.assertEqual(guard.main(["--template", str(self.repo), "--old", "--evil", "--new", "HEAD"]), 2)

    def test_pr_body_mode_passes_with_all_items_addressed(self) -> None:
        _write(self.repo / "README.md", "placeholder\n")
        base = self.commit("base")
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        self.commit("v1")
        _git(self.repo, "tag", "v1.0.0")
        body_file = Path(self.tmp.name) / "body.txt"
        body_file.write_text("Integrator steps: #1 done, #2 done.\n")
        self.assertEqual(
            guard.main(
                [
                    "--template",
                    str(self.repo),
                    "--old",
                    base,
                    "--new",
                    "v1.0.0",
                    "--pr-body",
                    str(body_file),
                ]
            ),
            0,
        )

    def test_pr_body_mode_fails_on_missing_item(self) -> None:
        _write(self.repo / "README.md", "placeholder\n")
        base = self.commit("base")
        _write(self.repo / "docs/release-notes.md", RELEASE_NOTES_V1)
        self.commit("v1")
        _git(self.repo, "tag", "v1.0.0")
        body_file = Path(self.tmp.name) / "body.txt"
        body_file.write_text("Integrator steps: #1 done.\n")
        self.assertEqual(
            guard.main(
                [
                    "--template",
                    str(self.repo),
                    "--old",
                    base,
                    "--new",
                    "v1.0.0",
                    "--pr-body",
                    str(body_file),
                ]
            ),
            1,
        )

    def test_missing_pr_body_file_is_exit_2(self) -> None:
        _write(self.repo / "docs/release-notes.md", "# Release notes\n")
        base = self.commit("base")
        self.assertEqual(
            guard.main(
                [
                    "--template",
                    str(self.repo),
                    "--old",
                    base,
                    "--new",
                    base,
                    "--pr-body",
                    str(Path(self.tmp.name) / "nope.txt"),
                ]
            ),
            2,
        )

    def test_a_longer_number_with_the_id_as_prefix_does_not_address_it(self) -> None:
        item = guard.Item(id="5", version="2.0.0", summary="Do the thing.")
        failures = guard._check_pr_body(f"Integrator steps: #{item.id}0 handled.\n", [item])
        self.assertEqual(len(failures), 1)

    def test_a_cross_repo_reference_does_not_address_the_item(self) -> None:
        item = guard.Item(id="6", version="2.0.0", summary="Do the thing.")
        failures = guard._check_pr_body("### Integrator steps\n\nSee other-repo#6 for context.\n", [item])
        self.assertEqual(len(failures), 1)

    def test_a_reference_glued_to_a_path_or_a_dotted_or_dashed_name_does_not_address_the_item(self) -> None:
        """Each of `/`, `.` and `-` before the `#` marks a different reference (a path, a version
        or filename fragment, a hyphenated name), not this repository's item."""
        item = guard.Item(id="6", version="2.0.0", summary="Do the thing.")
        for glued in ("docs/#6", "v1.#6", "other-#6"):
            with self.subTest(glued=glued):
                body = f"### Integrator steps\n\nSee {glued} for context.\n"
                self.assertEqual(len(guard._check_pr_body(body, [item])), 1)

    def test_a_mid_sentence_mention_does_not_open_the_section(self) -> None:
        item = guard.Item(id="3", version="2.0.0", summary="Do the thing.")
        failures = guard._check_pr_body("There were no integrator steps needed, see #3.\n", [item])
        self.assertEqual(len(failures), 1)
        self.assertIn("no \"Integrator steps\" section", failures[0])

    def test_an_id_after_the_next_heading_does_not_count(self) -> None:
        item = guard.Item(id="3", version="2.0.0", summary="Do the thing.")
        body = "### Integrator steps\n\nNothing to do.\n\n### Other\n\n- #3 is mentioned here.\n"
        self.assertEqual(len(guard._check_pr_body(body, [item])), 1)

    def test_the_scripts_own_enumeration_pasted_verbatim_does_not_address_it(self) -> None:
        item = guard.Item(id="3", version="2.0.0", summary="Do the thing.")
        body = "### Integrator steps\n\n- #3 (2.0.0): Do the thing.\n"
        self.assertEqual(len(guard._check_pr_body(body, [item])), 1)

    def test_a_section_with_an_answer_per_item_and_a_following_heading_passes(self) -> None:
        items = [
            guard.Item(id="3", version="2.0.0", summary="A."),
            guard.Item(id="4", version="2.0.0", summary="B."),
        ]
        body = (
            "### Integrator steps\n\nIntegrator steps: 1.0.0..2.0.0 2: 3, 4\n"
            "- #3: done by adding the label.\n- #4: not applicable here.\n\n"
            "### Entrypoint import changes\n\nnone\n"
        )
        self.assertEqual(guard._check_pr_body(body, items), [])

    def test_a_heading_marker_opens_the_section(self) -> None:
        item = guard.Item(id="3", version="2.0.0", summary="Do the thing.")
        self.assertEqual(guard._check_pr_body("### Integrator steps\n\n- #3: done by doing it.\n", [item]), [])

    def test_a_bold_marker_opens_the_section(self) -> None:
        item = guard.Item(id="3", version="2.0.0", summary="Do the thing.")
        self.assertEqual(guard._check_pr_body("**Integrator steps**\n\n- #3: done by doing it.\n", [item]), [])


if __name__ == "__main__":
    unittest.main()
