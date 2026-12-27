"""Tests for `check_known_issues.py`: a Known issues bullet must cite an open issue; an ADR or decisions-log mention is not a citation."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_known_issues as guard  # noqa: E402


def _h(text: str) -> str:
    """Fixtures write `@N` so no issue-style reference sits in this file."""
    return text.replace("@", "#")


NOTES = _h(textwrap.dedent(
    """\
    # Release notes

    ## v2.0.0 (2026-01-02)

    ### Known issues

    - An open limitation a user may see. (@11)
    - A second open limitation. (@11)
      A continuation line that mentions no number.
    - A third open limitation. (@11)

    ### For integrators

    **Breaking changes: none**

    - Mentions @99 outside Known issues. (@99)

    Plus 3 internal changes.

    ## v1.0.0 (2025-01-01)

    ### Known issues

    - An old limitation. (@7)
    """
))


def _states(**by_number: str) -> Callable[[int], str]:
    return lambda number: by_number[f"n{number}"]


class Bullets(unittest.TestCase):
    def test_only_the_versions_known_issues_subsection_is_read(self) -> None:
        bullets = guard.known_issues_bullets(NOTES, "2.0.0")
        self.assertEqual(len(bullets), 3)
        self.assertTrue(bullets[0].startswith("- An open limitation"))
        self.assertIn("A continuation line", bullets[1])
        self.assertFalse(any(_h("@99") in b or _h("@7") in b for b in bullets))

    def test_a_version_without_a_known_issues_subsection_has_no_bullets(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Bug fixes\n\n- Fixed. (@5)\n")
        self.assertEqual(guard.known_issues_bullets(notes, "3.0.0"), [])

    def test_a_missing_version_exits(self) -> None:
        with self.assertRaises(SystemExit):
            guard.known_issues_bullets(NOTES, "9.9.9")

    def test_a_blank_line_ends_a_bullet_and_a_following_paragraph_citing_an_issue_is_its_own_item(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\n- One. (@1)\n\nA paragraph about @2.\n\n- Two. (@3)\n")
        bullets = guard.known_issues_bullets(notes, "3.0.0")
        self.assertEqual([" ".join(b.split()) for b in bullets], [_h("- One. (@1)"), _h("A paragraph about @2."), _h("- Two. (@3)")])

    def test_a_hash_hash_inside_bullet_text_does_not_end_the_subsection(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\n- Uses a ## marker mid-line. (@1)\n- Later bullet. (@2)\n")
        self.assertEqual(len(guard.known_issues_bullets(notes, "3.0.0")), 2)

    def test_hashes_without_a_space_do_not_end_the_subsection(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\n- One. (@1)\n\n##tag line\n\n- Two. (@2)\n")
        self.assertEqual(len(guard.known_issues_bullets(notes, "3.0.0")), 2)

    def test_the_known_issues_heading_must_start_a_line_and_stand_alone(self) -> None:
        notes = _h(
            "## v3.0.0 (2026-02-02)\n\n### Bug fixes\n\n- Fixed (@5), see ### Known issues\n\n"
            "### Known issues and more\n\n- Not it. (@6)\n\n### Known issues\n\n- Real. (@1)\n"
        )
        self.assertEqual([b.strip() for b in guard.known_issues_bullets(notes, "3.0.0")], [_h("- Real. (@1)")])

    def test_a_dash_inside_a_paragraph_is_not_a_bullet_but_the_paragraph_is_still_read(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\n- One. (@1)\n\nA paragraph - with a dash (@2).\n\n-dash without a space (@3)\n\n--- (@4)\n")
        items = guard.known_issues_bullets(notes, "3.0.0")
        self.assertEqual(len(items), 4)
        self.assertEqual(items[0].strip(), _h("- One. (@1)"))

    def test_every_markdown_bullet_marker_and_numbered_items_are_bullets(self) -> None:
        for marker in ("-", "*", "+", "1.", "2)", "10."):
            notes = _h(f"## v3.0.0 (2026-02-02)\n\n### Known issues\n\n{marker} Item citing a closed issue (@5)\n")
            with self.subTest(marker=marker):
                self.assertEqual(len(guard.known_issues_bullets(notes, "3.0.0")), 1)

    def test_a_star_bullet_citing_a_closed_issue_is_a_finding(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\n* Star bullet (@5)\n")
        self.assertEqual(len(guard.findings(guard.known_issues_bullets(notes, "3.0.0"), lambda _n: "closed")), 2)

    def test_near_miss_headings_and_bullets_are_still_read(self) -> None:
        for heading in ("### Known issues:", "###  Known issues", " ### Known issues", "### KNOWN ISSUES"):
            for bullet in ("  - Closed one (@5)", "-\tClosed one (@5)"):
                notes = _h(f"## v3.0.0 (2026-02-02)\n\n{heading}\n\n{bullet}\n")
                with self.subTest(heading=heading, bullet=bullet):
                    self.assertEqual(len(guard.known_issues_bullets(notes, "3.0.0")), 1)

    def test_a_level_four_or_singular_heading_is_still_the_subsection(self) -> None:
        for heading in ("#### Known issues", "### Known issue", "##### Known issue:"):
            notes = _h(f"## v3.0.0 (2026-02-02)\n\n{heading}\n\n- Closed one (@5)\n")
            with self.subTest(heading=heading):
                self.assertEqual(len(guard.known_issues_bullets(notes, "3.0.0")), 1)

    def test_a_known_issues_heading_the_check_cannot_read_raises_instead_of_reading_nothing(self) -> None:
        for heading in (
            "# Known issues", "###Known issues", "### Known issues (none)",
            "#### Known issue (none)", "### Knownissues", "  ##### Known issues (none)", "###### Known issues (none)", "###\tKnown issues (none)",
        ):
            notes = _h(f"## v3.0.0 (2026-02-02)\n\n{heading}\n\n- Closed one (@5)\n")
            with self.subTest(heading=heading), self.assertRaises(ValueError):
                guard.known_issues_bullets(notes, "3.0.0")

    def test_a_heading_that_only_starts_with_the_words_is_not_a_known_issues_heading(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issuestuff\n\n- Closed one (@5)\n")
        self.assertEqual(guard.known_issues_bullets(notes, "3.0.0"), [])

    def test_a_heading_indented_four_spaces_is_a_code_block_not_a_heading(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n    ### Known issues (none)\n\n- Closed one (@5)\n")
        self.assertEqual(guard.known_issues_bullets(notes, "3.0.0"), [])

    def test_an_indented_bullet_or_a_paragraph_citing_an_issue_is_read(self) -> None:
        for body in ("    - Closed one (@5)", "Issue @5 still happens in some cases."):
            notes = _h(f"## v3.0.0 (2026-02-02)\n\n### Known issues\n\n- Open one (@4)\n\n{body}\n")
            with self.subTest(body=body):
                bullets = guard.known_issues_bullets(notes, "3.0.0")
                self.assertEqual(len(bullets), 2)
                problems = guard.findings(bullets, lambda n: "open" if n == 4 else "closed")
                self.assertTrue(any(_h("@5 is closed") in problem for problem in problems), problems)
                self.assertFalse(any(_h("@4") in problem for problem in problems), problems)

    def test_a_paragraph_citing_an_issue_before_the_first_bullet_is_read(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\nIssue @5 still happens.\n\n- Open one (@4)\n")
        self.assertEqual([" ".join(b.split()) for b in guard.known_issues_bullets(notes, "3.0.0")], [_h("Issue @5 still happens."), _h("- Open one (@4)")])

    def test_a_paragraph_citing_no_issue_is_not_a_bullet(self) -> None:
        notes = "## v3.0.0 (2026-02-02)\n\n### Known issues\n\nThese are the known limits.\n\n- One (ADR-0001)\n"
        self.assertEqual(len(guard.known_issues_bullets(notes, "3.0.0")), 1)

    def test_a_continuation_line_starting_with_emphasis_belongs_to_the_bullet(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\n- One\n*emphasis* continues (@5)\n")
        self.assertEqual(len(guard.known_issues_bullets(notes, "3.0.0")), 1)
        self.assertIn("continues", guard.known_issues_bullets(notes, "3.0.0")[0])

    def test_a_marker_without_a_following_space_is_not_a_bullet(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\n- One. (@1)\n\n*emphasis* (@2)\n\n**bold** (@3)\n\n1.5 ratio (@4)\n")
        items = guard.known_issues_bullets(notes, "3.0.0")
        self.assertEqual(len(items), 4)
        self.assertEqual(items[0].strip(), _h("- One. (@1)"))

    def test_a_next_bullet_of_another_marker_ends_the_bullet(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\n- One. (@1)\n* Two. (@2)\n3. Three. (@3)\n")
        self.assertEqual(len(guard.known_issues_bullets(notes, "3.0.0")), 3)

    def test_the_heading_is_matched_case_insensitively(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known Issues\n\n- Closed one (@5)\n")
        self.assertEqual(len(guard.known_issues_bullets(notes, "3.0.0")), 1)

    def test_a_line_starting_with_a_hash_ends_the_bullet(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\n- One. (@1)\n@42 not a continuation\n")
        bullets = guard.known_issues_bullets(notes, "3.0.0")
        self.assertEqual([b.strip() for b in bullets], [_h("- One. (@1)"), _h("@42 not a continuation")])

    def test_every_continuation_line_belongs_to_the_bullet(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues\n\n- One\n  continues\n  and ends (@7)\n")
        bullets = guard.known_issues_bullets(notes, "3.0.0")
        self.assertEqual(" ".join(bullets[0].split()), _h("- One continues and ends (@7)"))

    def test_a_heading_with_trailing_whitespace_is_still_the_heading(self) -> None:
        notes = _h("## v3.0.0 (2026-02-02)\n\n### Known issues  \n\n- One. (@1)\n")
        self.assertEqual(len(guard.known_issues_bullets(notes, "3.0.0")), 1)

    def _read(self, heading: str, body: str) -> list[str]:
        return guard.known_issues_bullets(_h(f"## v3.0.0 (2026-02-02)\n\n{heading}\n\n{body}\n"), "3.0.0")

    def test_the_heading_tolerates_runs_of_spaces_between_its_words(self) -> None:
        self.assertEqual(len(self._read("### Known   issues", "- Closed one (@5)")), 1)

    def test_the_heading_tolerates_spaces_before_its_colon(self) -> None:
        self.assertEqual(len(self._read("### Known issues  :", "- Closed one (@5)")), 1)

    def test_the_heading_tolerates_spaces_after_its_colon(self) -> None:
        self.assertEqual(len(self._read("### Known issues:   ", "- Closed one (@5)")), 1)

    def test_a_next_bullet_indented_up_to_three_spaces_still_starts_a_new_bullet(self) -> None:
        for indent in ("", " ", "  ", "   "):
            with self.subTest(indent=len(indent)):
                self.assertEqual(len(self._read("### Known issues", f"- One. (@1)\n{indent}- Two. (@2)")), 2)

    def test_a_next_bullet_with_any_marker_starts_a_new_bullet(self) -> None:
        for marker in ("-", "*", "+", "1.", "2)"):
            for gap in (" ", "\t"):
                with self.subTest(marker=marker, gap=gap):
                    self.assertEqual(len(self._read("### Known issues", f"- One. (@1)\n{marker}{gap}Two. (@2)")), 2)

    def test_a_single_hash_line_does_not_end_the_subsection(self) -> None:
        self.assertEqual(len(self._read("### Known issues", "- One. (@1)\n\n# not a heading\n\n- Two. (@2)")), 2)

    def test_an_uncited_bullet_next_to_a_cited_one_is_still_a_finding(self) -> None:
        bullets = self._read("### Known issues", "- Cited. (@1)\n  - Uncited, indented two spaces.")
        self.assertEqual(len(guard.findings(bullets, lambda _n: "open")), 1)


class Findings(unittest.TestCase):
    def test_bullets_citing_an_open_issue_are_clean(self) -> None:
        bullets = guard.known_issues_bullets(NOTES, "2.0.0")
        self.assertEqual(guard.findings(bullets, _states(n11="open")), [])

    def test_a_closed_issue_is_a_finding_naming_it(self) -> None:
        out = guard.findings([_h("- Limit. (@11)")], _states(n11="closed"))
        self.assertEqual(len(out), 2, out)
        self.assertIn(_h("@11 is closed"), out[0])

    def test_a_bullet_citing_nothing_is_a_finding(self) -> None:
        out = guard.findings(["- A limit with no citation."], _states())
        self.assertEqual(len(out), 1)
        self.assertIn("no open issue is cited", out[0])

    def test_a_closed_issue_beside_an_adr_is_a_finding_for_the_issue_and_for_the_missing_open_one(self) -> None:
        out = guard.findings([_h("- Limit, see ADR-0042. (@11)")], _states(n11="closed"))
        self.assertEqual(len(out), 2, out)
        self.assertIn(_h("@11 is closed"), out[0])

    def test_an_open_issue_beside_a_closed_one_leaves_only_the_closed_one_flagged(self) -> None:
        out = guard.findings([_h("- Limit. (@11, @12)")], _states(n11="open", n12="closed"))
        self.assertEqual(len(out), 1)
        self.assertIn(_h("@12 is closed"), out[0])

    def test_the_finding_summary_is_one_line_cut_at_eighty_characters(self) -> None:
        bullet = _h("- (@11) first line of a bullet\n  that wraps   and has  odd spacing ") + "x" * 80
        out = guard.findings([bullet], _states(n11="closed"))
        summary = " ".join(bullet.split())[:80]
        self.assertEqual(len(summary), 80)
        self.assertEqual(out[0], _h(f"@11 is closed, but a Known issues bullet cites it: {summary!r}"))
        self.assertIn("first line of a bullet that wraps and has odd spacing ", out[0])

    def test_the_no_citation_finding_quotes_the_summary(self) -> None:
        out = guard.findings(["- A limit\n  with no citation."], _states())
        self.assertEqual(out, ["no open issue is cited: '- A limit with no citation.'"])

    def test_an_adr_or_decisions_log_mention_is_not_a_citation(self) -> None:
        for text in ("see ADR-0042", "see adr-0042", "see the decisions log", "see the Decisions-Log entry"):
            with self.subTest(text=text):
                self.assertEqual(len(guard.findings([f"- Limit, {text}."], _states())), 1)

    def test_any_state_other_than_open_is_a_finding(self) -> None:
        for state in ("closed", "merged", ""):
            with self.subTest(state=state):
                out = guard.findings([_h("- Limit. (@11)")], _states(n11=state))
                self.assertEqual(len(out), 2, out)
                self.assertIn(_h(f"@11 is {state}"), out[0])


class Main(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.notes = self.root / "notes.md"
        self.notes.write_text(NOTES, encoding="utf-8")

    def run_main(self, states: dict[str, str] | None, *extra: str) -> tuple[int, str]:
        argv = ["--version", "2.0.0", "--notes", str(self.notes), *extra]
        if states is not None:
            path = self.root / "states.json"
            path.write_text(json.dumps(states), encoding="utf-8")
            argv += ["--states", str(path)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = guard.main(argv)
        return code, out.getvalue()

    def test_a_clean_section_prints_ok_and_exits_0(self) -> None:
        code, out = self.run_main({"11": "open"})
        self.assertEqual(code, 0)
        self.assertIn("KNOWN ISSUES CHECK: OK (3 bullets)", out)

    def test_a_closed_issue_prints_stop_and_exits_1(self) -> None:
        code, out = self.run_main({"11": "closed"})
        self.assertEqual(code, 1)
        self.assertIn(_h("@11 is closed"), out)
        self.assertIn("KNOWN ISSUES CHECK: STOP", out)

    def test_a_cited_issue_missing_from_the_states_file_exits(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as raised:
            self.run_main({})
        self.assertEqual(raised.exception.code, 2)
        self.assertIn(_h("no state for @11"), err.getvalue())

    def test_the_online_path_reads_each_state_through_gh(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="open\n", stderr="")

        with mock.patch.object(guard.subprocess, "run", fake_run):
            code, _ = self.run_main(None, "--repo", "acme/widgets")
        self.assertEqual(code, 0)
        self.assertEqual({tuple(call) for call in calls}, {("gh", "api", "repos/acme/widgets/issues/11", "--jq", ".state")})

    def test_a_failed_gh_call_exits_with_its_message(self) -> None:
        def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="HTTP 404\n")

        err = io.StringIO()
        with mock.patch.object(guard.subprocess, "run", fake_run), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as raised:
            self.run_main(None, "--repo", "acme/widgets")
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(err.getvalue(), _h("could not read issue @11: HTTP 404\n"))

    def test_a_missing_gh_or_a_timeout_exits_2_not_with_a_traceback(self) -> None:
        for error in (FileNotFoundError("gh"), subprocess.TimeoutExpired(["gh"], 60)):

            def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
                raise error

            with self.subTest(error=type(error).__name__):
                err = io.StringIO()
                with mock.patch.object(guard.subprocess, "run", fake_run), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as raised:
                    self.run_main(None, "--repo", "acme/widgets")
                self.assertEqual(raised.exception.code, 2)
                self.assertIn(_h("could not read issue @11"), err.getvalue())

    def test_the_gh_call_carries_a_timeout_and_captures_output(self) -> None:
        seen: dict[str, object] = {}

        def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            seen.update(kwargs)
            return subprocess.CompletedProcess(cmd, 0, stdout="open\n", stderr="")

        with mock.patch.object(guard.subprocess, "run", fake_run):
            self.run_main(None, "--repo", "acme/widgets")
        self.assertEqual(seen["timeout"], guard.GH_TIMEOUT)
        self.assertIs(seen["capture_output"], True)
        self.assertIs(seen["text"], True)
        self.assertGreater(guard.GH_TIMEOUT, 0)

    def test_the_stop_line_counts_findings_with_the_right_plural(self) -> None:
        self.notes.write_text("## v2.0.0 (2026-01-02)\n\n### Known issues\n\n- Cites nothing.\n", encoding="utf-8")
        self.assertIn("STOP (1 finding)\n", self.run_main({})[1])
        # a closed issue is a finding, and so is its bullet citing no open issue
        self.notes.write_text(_h("## v2.0.0 (2026-01-02)\n\n### Known issues\n\n- One. (@1)\n"), encoding="utf-8")
        self.assertIn("STOP (2 findings)\n", self.run_main({"1": "closed"})[1])

    def test_the_ok_line_uses_the_singular_for_one_bullet(self) -> None:
        self.notes.write_text(_h("## v2.0.0 (2026-01-02)\n\n### Known issues\n\n- One. (@1)\n"), encoding="utf-8")
        self.assertIn("OK (1 bullet)", self.run_main({"1": "open"})[1])

    def test_the_notes_default_is_docs_release_notes(self) -> None:
        (self.root / "docs").mkdir()
        (self.root / "docs" / "release-notes.md").write_text(NOTES, encoding="utf-8")
        states = self.root / "states.json"
        states.write_text(json.dumps({"11": "open"}), encoding="utf-8")
        previous = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = guard.main(["--version", "2.0.0", "--states", str(states)])
        self.assertEqual(code, 0, out.getvalue())

    def _exit_2(self, argv: list[str]) -> str:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as raised:
            guard.main(argv)
        self.assertEqual(raised.exception.code, 2)
        return err.getvalue()

    def test_a_missing_notes_file_exits_2_with_its_message(self) -> None:
        missing = self.root / "absent.md"
        message = self._exit_2(["--version", "2.0.0", "--notes", str(missing), "--states", str(self.root / "s.json")])
        self.assertIn("could not read the notes", message)

    def test_a_notes_file_that_is_not_utf8_exits_2(self) -> None:
        self.notes.write_bytes(b"\xff\xfe\x00")
        self.assertIn("could not read the notes", self._exit_2(["--version", "2.0.0", "--notes", str(self.notes), "--states", str(self.root / "s.json")]))

    def test_a_missing_version_section_exits_2_with_its_message(self) -> None:
        message = self._exit_2(["--version", "9.9.9", "--notes", str(self.notes), "--states", str(self.root / "s.json")])
        self.assertIn("no '## v9.9.9' section in the notes", message)

    def test_unreadable_states_files_exit_2(self) -> None:
        states = self.root / "s.json"
        cases = {"bad json": "{not json", "non-integer key": '{"abc": "open"}', "not an object": "[1, 2]"}
        for name, text in cases.items():
            states.write_text(text, encoding="utf-8")
            with self.subTest(case=name):
                message = self._exit_2(["--version", "2.0.0", "--notes", str(self.notes), "--states", str(states)])
                self.assertIn("could not read the states file", message)

    def test_a_missing_states_file_exits_2(self) -> None:
        message = self._exit_2(["--version", "2.0.0", "--notes", str(self.notes), "--states", str(self.root / "nope.json")])
        self.assertIn("could not read the states file", message)

    def test_an_unknown_repository_exits_2(self) -> None:
        with mock.patch.object(guard, "_default_repo", side_effect=SystemExit("cannot work out the GitHub repository")):
            message = self._exit_2(["--version", "2.0.0", "--notes", str(self.notes)])
        self.assertIn("cannot work out the GitHub repository", message)
        with mock.patch.object(guard, "_default_repo", side_effect=subprocess.TimeoutExpired(["git"], 1)):
            message = self._exit_2(["--version", "2.0.0", "--notes", str(self.notes)])
        self.assertIn("could not work out the GitHub repository", message)

    def test_running_the_script_exits_with_main_status(self) -> None:
        states = self.root / "states.json"
        states.write_text(json.dumps({"11": "closed"}), encoding="utf-8")
        script = Path(guard.__file__)
        result = subprocess.run(
            [sys.executable, str(script), "--version", "2.0.0", "--notes", str(self.notes), "--states", str(states)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("KNOWN ISSUES CHECK: STOP", result.stdout)


if __name__ == "__main__":
    unittest.main()
