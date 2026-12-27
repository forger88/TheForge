"""Guard tests for release_internal_count.py.

Every test builds its own throwaway git repository and notes file; none reads
this repository's history or the network (`--bodies`, or a fake `gh` on PATH for
the online path, stands in for `gh api`).
Standalone: python3 scripts/test_release_internal_count.py
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_internal_count as count  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

NOTES = """# Release notes

## v2.0.0 (2026-01-02)

### Enhancements

- A new thing (#1).
- Another thing, built in a PR whose ticket is cited (#4).

Plus 9 internal changes.

## v1.0.0 (2025-3-01)

- An old thing (#5).

Plus 1 internal change.
"""


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
        check=True,
        capture_output=True,
        env=clean_git_env(),
    )


class Sections(unittest.TestCase):
    def test_the_section_is_cut_at_the_next_heading_and_drops_its_own_count_line(self) -> None:
        section = count.release_section(NOTES, "2.0.0")
        self.assertIn("(#1)", section)
        self.assertNotIn("(#5)", section)
        self.assertNotIn("Plus 9", section)

    def test_the_last_section_runs_to_the_end(self) -> None:
        self.assertIn("(#5)", count.release_section(NOTES, "1.0.0"))

    def test_a_missing_version_stops_the_run(self) -> None:
        with self.assertRaises(SystemExit):
            count.release_section(NOTES, "9.9.9")

    def test_a_version_is_matched_whole_not_as_a_prefix(self) -> None:
        with self.assertRaises(SystemExit):
            count.release_section(NOTES, "2.0")

    def test_the_dots_of_a_version_match_only_dots(self) -> None:
        notes = "## v2a0a0\n\n- Wrong section (#7).\n\n## v2.0.0\n\n- Right section (#8).\n"
        section = count.release_section(notes, "2.0.0")
        self.assertIn("(#8)", section)
        self.assertNotIn("(#7)", section)

    def test_the_count_line_is_dropped_singular_or_plural_with_or_without_a_period(self) -> None:
        for line in ("Plus 1 internal change.", "Plus 4 internal changes.", "Plus 4 internal changes", "Plus 4 internal changes.  "):
            with self.subTest(line=line):
                section = count.release_section(f"## v2.0.0\n\n- A thing (#1).\n\n{line}\n", "2.0.0")
                self.assertNotIn("Plus", section)

    def test_prose_that_only_starts_or_contains_a_count_line_is_kept(self) -> None:
        for line in ("Plus 4 internal changes were made.", "We note Plus 4 internal changes."):
            with self.subTest(line=line):
                self.assertIn(line, count.release_section(f"## v2.0.0\n\n{line}\n", "2.0.0"))


class Counting(unittest.TestCase):
    def test_a_pr_cited_by_its_own_number_is_not_internal(self) -> None:
        self.assertFalse(count.is_internal(1, "", {1}))

    def test_a_pr_whose_ticket_is_cited_is_not_internal(self) -> None:
        self.assertFalse(count.is_internal(2, "Ticket: Closes #4", {4}))

    def test_a_refs_line_counts_as_well_as_closes_and_a_ticket_line(self) -> None:
        for line in ("Ticket: Refs #4, #8", "Closes #4", "Refs #4", "closes #4"):
            with self.subTest(line=line):
                self.assertFalse(count.is_internal(2, f"Before: x\n\n{line}\n", {4}))

    def test_an_issue_number_in_prose_is_not_a_ticket_reference(self) -> None:
        self.assertTrue(count.is_internal(2, "How: see #4 for background.\n", {4}))

    def test_an_uncited_pr_and_ticket_are_internal(self) -> None:
        self.assertTrue(count.is_internal(3, "Ticket: Closes #6", {1, 4}))

    def test_a_pr_with_no_body_is_internal_unless_cited(self) -> None:
        self.assertEqual(count.internal_prs([1, 3], {}, {1}), [3])

    def test_a_ticket_keyword_mid_line_or_as_a_prefix_of_a_word_is_not_a_ticket_line(self) -> None:
        for body in ("It would be wrong to say Closes #4 here.", "Closest to #4 in spirit.", "Refsomething #4"):
            with self.subTest(body=body):
                self.assertTrue(count.is_internal(2, body, {4}))

    def test_any_one_of_several_ticket_numbers_is_enough(self) -> None:
        self.assertFalse(count.is_internal(3, "Ticket: Refs #6, #4", {4}))


class Mapping(unittest.TestCase):
    def test_the_lookup_decides_and_a_subject_suffix_is_ignored_when_it_is_given(self) -> None:
        commits = [("a", "Do a thing (#5)"), ("b", "No number here"), ("c", "Also none")]
        prs, unmapped = count.map_commits(commits, lambda sha: {"a": 6, "b": 7}.get(sha))
        self.assertEqual(prs, [6, 7])
        self.assertEqual(unmapped, ["Also none"])

    def test_offline_the_subject_suffix_is_used(self) -> None:
        prs, unmapped = count.map_commits([("a", "Do a thing (#5)"), ("b", "None")], None)
        self.assertEqual((prs, unmapped), ([5], ["None"]))

    def test_trailing_whitespace_after_the_suffix_is_tolerated(self) -> None:
        prs, _ = count.map_commits([("a", "Do a thing (#5)  ")], None)
        self.assertEqual(prs, [5])

    def test_a_number_in_the_middle_of_a_subject_is_not_a_suffix(self) -> None:
        prs, unmapped = count.map_commits([("a", "Fix (#5) properly")], None)
        self.assertEqual((prs, unmapped), ([], ["Fix (#5) properly"]))


class GitLog(unittest.TestCase):
    def test_only_first_parent_commits_are_listed_across_a_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _git(root, "init", "-q", "-b", "main")
            for name, branch in (("base", None), ("side one", "side"), ("side two", "side")):
                if branch and name == "side one":
                    _git(root, "checkout", "-q", "-b", "side")
                (root / "f.txt").write_text(name)
                _git(root, "add", "-A")
                _git(root, "commit", "-q", "-m", name)
                if name == "base":
                    _git(root, "tag", "v1")
            _git(root, "checkout", "-q", "main")
            _git(root, "merge", "-q", "--no-ff", "-m", "Merge side (#2)", "side")
            subjects = [subject for _, subject in count.first_parent_commits(root, "v1", "main")]
        self.assertEqual(subjects, ["Merge side (#2)"])

    def test_a_failed_git_log_stops_the_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _git(root, "init", "-q", "-b", "main")
            with self.assertRaises(SystemExit) as caught:
                count.first_parent_commits(root, "no-such-tag", "main")
        self.assertIn("git log", str(caught.exception))


# A fake `gh` for the online path: `FAKE_SHA_PR` maps a commit sha to its merged PR number,
# `FAKE_BODIES` maps a PR number to its body, `FAKE_GH_LOG` records each request, and
# `FAKE_FAIL` names a request substring that exits non-zero.
_FAKE_GH = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys

    args = sys.argv[1:]
    path = args[1]
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
        log.write(path + "\\n")
    if os.environ.get("FAKE_NONJSON") and os.environ["FAKE_NONJSON"] in path:
        print("<html>rate limited</html>")
        sys.exit(0)
    if os.environ.get("FAKE_FAIL") and os.environ["FAKE_FAIL"] in path:
        print("fake gh: simulated failure", file=sys.stderr)
        sys.exit(1)
    prs = json.loads(os.environ.get("FAKE_SHA_PR", "{}"))
    bodies = json.loads(os.environ.get("FAKE_BODIES", "{}"))
    parts = path.split("/")
    if "commits" in parts and path.endswith("/pulls"):
        sha = parts[parts.index("commits") + 1]
        numbers = prs.get(sha) or []
        numbers = numbers if isinstance(numbers, list) else [numbers]
        print(json.dumps([{"number": n, "merged_at": "2026-01-01T00:00:00Z", "merge_commit_sha": sha} for n in numbers]))
    elif "commits" in parts:
        print(json.dumps({"sha": parts[parts.index("commits") + 1]}))
    elif "pulls" in parts:
        print(bodies.get(parts[-1], ""))
    else:
        sys.exit(2)
    """
)


class OnlinePath(unittest.TestCase):
    """The default mode: pull requests are found through `gh`, and a fake `gh` stands in for the network."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _git(self.root, "init", "-q", "-b", "main")
        self.shas: dict[str, str] = {}
        for name in ("base", "Cited thing", "Internal tidy"):
            (self.root / "f.txt").write_text(name)
            _git(self.root, "add", "-A")
            _git(self.root, "commit", "-q", "-m", name)
            self.shas[name] = subprocess.run(
                ["git", "-C", str(self.root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True, env=clean_git_env()
            ).stdout.strip()
            if name == "base":
                _git(self.root, "tag", "v1")
        (self.root / "notes.md").write_text(NOTES)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(_FAKE_GH, encoding="utf-8")
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.log = self.root / "gh.log"
        self.env = {
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_GH_LOG": str(self.log),
            "FAKE_SHA_PR": json.dumps({self.shas["Cited thing"]: 1, self.shas["Internal tidy"]: 3}),
            "FAKE_BODIES": json.dumps({"1": "Ticket: Closes #9", "3": "Ticket: Closes #6"}),
        }

    def run_main(self, *extra: str, **env: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        cwd = Path.cwd()
        try:
            os.chdir(self.root)
            with mock.patch.dict(os.environ, {**self.env, **env}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = count.main(["--from", "v1", "--to", "main", "--version", "2.0.0", "--notes", "notes.md", *extra])
        finally:
            os.chdir(cwd)
        return code, out.getvalue(), err.getvalue()

    def requests(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines()

    def test_prs_are_found_through_the_commit_lookup_and_their_bodies_read(self) -> None:
        code, out, err = self.run_main("--repo", "acme/widgets")
        self.assertEqual(code, 0, err)
        self.assertIn("reading pull requests from acme/widgets\n", err)
        self.assertIn("2 pull requests in v1..main; 1 cited in the v2.0.0 section", out)
        self.assertIn("Plus 1 internal change.", out)
        self.assertIn("repos/acme/widgets/pulls/1", self.requests())
        self.assertIn("repos/acme/widgets/pulls/3", self.requests())

    def test_the_repository_defaults_from_the_origin_remote(self) -> None:
        _git(self.root, "remote", "add", "origin", "https://github.com/acme/widgets.git")
        _, _, err = self.run_main()
        self.assertIn("reading pull requests from acme/widgets\n", err)

    def test_an_ssh_remote_is_understood_too(self) -> None:
        _git(self.root, "remote", "add", "origin", "git@github.com:acme/widgets.git")
        _, _, err = self.run_main()
        self.assertIn("reading pull requests from acme/widgets\n", err)

    def test_a_remote_named_github_is_understood_too(self) -> None:
        _git(self.root, "remote", "add", "github", "https://github.com/acme/widgets.git")
        _, _, err = self.run_main()
        self.assertIn("reading pull requests from acme/widgets\n", err)

    def test_the_first_of_several_matching_prs_is_the_commits_pr(self) -> None:
        shas = json.dumps({self.shas["Cited thing"]: [1, 7], self.shas["Internal tidy"]: 3})
        self.run_main("--repo", "acme/widgets", FAKE_SHA_PR=shas)
        self.assertIn("repos/acme/widgets/pulls/1", self.requests())
        self.assertNotIn("repos/acme/widgets/pulls/7", self.requests())

    def test_no_github_remote_asks_for_the_repo_flag(self) -> None:
        _git(self.root, "remote", "add", "origin", "https://example.org/acme/widgets.git")
        with self.assertRaises(SystemExit) as caught:
            self.run_main()
        self.assertIn("--repo owner/name", str(caught.exception))

    def test_a_commit_with_no_merged_pr_is_unmapped(self) -> None:
        _, _, err = self.run_main("--repo", "acme/widgets", FAKE_SHA_PR=json.dumps({self.shas["Cited thing"]: 1}))
        self.assertIn("unmapped (no PR number, not counted): Internal tidy", err)

    def test_a_failed_pr_lookup_stops_the_run(self) -> None:
        with self.assertRaises(SystemExit) as caught:
            self.run_main("--repo", "acme/widgets", FAKE_FAIL="/commits/")
        self.assertIn("could not look up the pull request", str(caught.exception))

    def test_a_gh_reply_that_is_not_json_stops_the_run_cleanly(self) -> None:
        with self.assertRaises(SystemExit) as caught:
            self.run_main("--repo", "acme/widgets", FAKE_NONJSON="/commits/")
        self.assertIn("could not look up the pull request", str(caught.exception))

    def test_a_remote_whose_name_merely_ends_in_origin_is_not_the_origin(self) -> None:
        _git(self.root, "remote", "add", "myorigin", "https://github.com/acme/widgets.git")
        with self.assertRaises(SystemExit):
            self.run_main()

    def test_a_failed_body_read_stops_the_run(self) -> None:
        with self.assertRaises(SystemExit) as caught:
            self.run_main("--repo", "acme/widgets", FAKE_FAIL="/pulls/")
        self.assertIn("could not read PR #", str(caught.exception))


class EndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _git(self.root, "init", "-q", "-b", "main")
        for name in ("base", "Cited thing (#1)", "Ticket cited (#2)", "Internal tidy (#3)", "Direct commit"):
            (self.root / "f.txt").write_text(name)
            _git(self.root, "add", "-A")
            _git(self.root, "commit", "-q", "-m", name)
            if name == "base":
                _git(self.root, "tag", "v1")
        (self.root / "notes.md").write_text(NOTES)
        (self.root / "bodies.json").write_text(
            json.dumps({"1": "Ticket: Closes #9", "2": "Ticket: Closes #4", "3": "Ticket: Closes #6"})
        )

    def run_main(self) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        cwd = Path.cwd()
        try:
            os.chdir(self.root)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = count.main(
                    ["--from", "v1", "--to", "main", "--version", "2.0.0", "--notes", "notes.md", "--bodies", "bodies.json"]
                )
        finally:
            os.chdir(cwd)
        return code, out.getvalue(), err.getvalue()

    def test_the_range_is_counted_and_an_unmapped_commit_is_listed_not_counted(self) -> None:
        code, out, err = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("Plus 1 internal change.", out)
        self.assertIn("3 pull requests in v1..main; 2 cited in the v2.0.0 section", out)
        self.assertIn("unmapped (no PR number, not counted): Direct commit", err)

    def test_a_pr_with_no_body_is_called_out(self) -> None:
        (self.root / "bodies.json").write_text(json.dumps({"1": "", "2": ""}))
        _, out, err = self.run_main()
        self.assertIn("no body for #3", err)
        self.assertIn("Plus 2 internal changes.", out)

    def test_the_start_commit_itself_is_outside_the_range(self) -> None:
        commits = count.first_parent_commits(self.root, "v1", "main")
        self.assertEqual([s for _, s in commits][0], "Cited thing (#1)")
        self.assertEqual(len(commits), 4)


if __name__ == "__main__":
    unittest.main()
