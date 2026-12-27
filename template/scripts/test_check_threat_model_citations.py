"""Guard tests for check_threat_model_citations.py.

Every test builds its own fixture directory and never reads this repository's
threat model. Standalone: python3 scripts/test_check_threat_model_citations.py
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_threat_model_citations as guard  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

MODEL = (
    "| ID | Boundary |\n|---|---|\n"
    "| T1 | B1 |\n| T2 | B1 |\n| T3a | B2 |\n| T3b | B2 |\n"
)


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.model_path = self.root / "docs" / "security" / "threat-model.md"
        self.write("docs/security/threat-model.md", MODEL)
        self.ledger = self.root / "ledger.json"

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def set_ledger(self, **fields: object) -> None:
        self.ledger.write_text(json.dumps(fields), encoding="utf-8")

    def findings(self, *files: str) -> list[str]:
        return guard.check(self.root, list(files), self.ledger)


class LiveCitations(Fixture):
    def test_a_citation_of_a_defined_row_is_clean(self) -> None:
        self.write("a.py", "# see docs/security/threat-model.md T2\n")
        self.assertEqual(self.findings("a.py"), [])

    def test_a_suffixed_row_is_cited_by_its_number_or_its_suffix(self) -> None:
        self.write("a.py", "# threat-model T3\n# threat-model T3a\n")
        self.assertEqual(self.findings("a.py"), [])


class StaleCitation(Fixture):
    def test_a_citation_of_an_undefined_row_fails(self) -> None:
        self.write("a.py", "# docs/security/threat-model.md T9\n")
        out = self.findings("a.py")
        self.assertTrue(any("a.py:1" in f and "T9" in f for f in out), out)

    def test_the_suffix_shape_fails_too(self) -> None:
        self.write("a.md", "T9 (threat-model section 10)\n")
        self.assertTrue(any("T9" in f for f in self.findings("a.md")))

    def test_a_suffixed_citation_of_a_sibling_the_model_does_not_define_fails(self) -> None:
        self.write("a.py", "# threat-model T3c\n# threat-model T2a\n")
        out = self.findings("a.py")
        self.assertTrue(any("a.py:1" in f and "T3c" in f for f in out), out)
        self.assertTrue(any("a.py:2" in f and "T2a" in f for f in out), out)

    def test_a_bare_token_with_no_threat_model_mention_is_not_a_citation(self) -> None:
        self.write("a.py", "label = 'T9'\n")
        self.assertEqual(self.findings("a.py"), [])

    def test_a_list_of_ids_checks_each(self) -> None:
        self.write("a.py", "# threat-model T1/T8, T9\n")
        out = self.findings("a.py")
        self.assertTrue(any("T8" in f for f in out) and any("T9" in f for f in out), out)
        self.assertFalse(any("T1 " in f for f in out), out)

    def test_a_section_marker_before_the_id_is_still_a_citation(self) -> None:
        self.write("a.py", "# threat-model section 10 G9\n# threat-model §10 G9\n")
        self.assertTrue(any("a.py:2" in f and "G9" in f for f in self.findings("a.py")))

    def test_the_word_row_before_the_id_is_still_a_citation(self) -> None:
        self.write("a.md", "See threat-model row T9 and threat-model rows T8.\n")
        out = self.findings("a.md")
        self.assertTrue(any("T9" in f for f in out) and any("T8" in f for f in out), out)

    def test_a_citation_spanning_a_line_break_is_found(self) -> None:
        self.write("a.py", "# docs/security/threat-model.md,\n# T9\n")
        self.assertTrue(any("T9" in f for f in self.findings("a.py")))


class RetiredLedger(Fixture):
    def test_a_gap_in_the_numbering_fails_until_the_number_is_retired(self) -> None:
        self.write("docs/security/threat-model.md", MODEL + "| T5 | B1 |\n")
        self.set_ledger(T=[])
        out = self.findings()
        self.assertTrue(any("T4" in f and "never reused" in f for f in out), out)
        self.set_ledger(T=[4])
        self.assertEqual(self.findings(), [])

    def test_a_live_number_in_the_ledger_fails(self) -> None:
        self.set_ledger(T=[2])
        self.assertTrue(any("T2 is live" in f for f in self.findings()))

    def test_a_missing_ledger_means_nothing_is_retired(self) -> None:
        self.assertEqual(self.findings(), [])


class KnownStale(Fixture):
    def test_a_listed_stale_citation_is_tolerated(self) -> None:
        self.write("a.py", "# threat-model T9\n")
        self.set_ledger(known_stale=[{"path": "a.py", "id": "T9"}])
        self.assertEqual(self.findings("a.py"), [])

    def test_an_entry_that_no_longer_matches_must_be_removed(self) -> None:
        self.write("a.py", "# threat-model T1\n")
        self.set_ledger(known_stale=[{"path": "a.py", "id": "T9"}])
        self.assertTrue(any("no longer matches" in f for f in self.findings("a.py")))


class ModelProblems(Fixture):
    def test_the_models_own_prose_is_not_scanned_as_a_citation(self) -> None:
        self.write("docs/security/threat-model.md", MODEL + "\nSee threat-model T9.\n")
        self.assertEqual(self.findings("docs/security/threat-model.md"), [])

    def test_a_missing_model_fails_closed(self) -> None:
        self.model_path.unlink()
        self.assertTrue(any("is missing" in f for f in self.findings()))

    def test_a_missing_model_is_accepted_in_a_companion_repo_only(self) -> None:
        self.model_path.unlink()
        self.write("forge-values.yml", "role: 'companion'\n")
        self.assertEqual(self.findings(), [])
        for role in ("single", "primary"):
            self.write("forge-values.yml", f"role: '{role}'\n")
            self.assertTrue(any("is missing" in f for f in self.findings()), role)

    def test_a_missing_model_with_an_unknown_role_still_fails_closed(self) -> None:
        self.model_path.unlink()
        self.write("forge-values.yml", "role: 'companon'\n")
        self.assertTrue(any("is missing" in f for f in self.findings()))

    def test_a_companion_with_a_model_is_still_checked(self) -> None:
        self.write("forge-values.yml", "role: 'companion'\n")
        self.write("a.py", "# threat-model T9\n")
        self.assertTrue(any("cites T9" in f for f in self.findings("a.py")))

    def test_a_duplicate_definition_fails(self) -> None:
        self.write("docs/security/threat-model.md", MODEL + "| T1 | B1 |\n")
        self.assertTrue(any("duplicate" in f for f in self.findings()))

    def test_an_empty_model_is_clean_until_something_cites_a_row(self) -> None:
        self.write("docs/security/threat-model.md", "| ID | Boundary |\n|---|---|\n")
        self.write("a.py", "# threat-model T1\n")
        self.assertEqual(self.findings(), [])
        self.assertTrue(self.findings("a.py"))


class TrackedFileSelection(Fixture):
    def test_records_and_the_guards_own_files_are_skipped_but_other_files_are_scanned(self) -> None:
        names = (
            "docs/adr/0001-x.md",
            "docs/archive/x.md",
            "docs/decisions-log.md",
            "docs/release-notes.md",
            "docs/release-notes/x.json",
            "scripts/check_threat_model_citations.py",
            "template/scripts/check_threat_model_citations.py",
            "template/scripts/test_check_threat_model_citations.py",
            "scripts/threat_model_retired_ids.json",
            "scripts/other.py",
        )
        for name in names:
            self.write(name, "x\n")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, env=clean_git_env())
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True, env=clean_git_env())
        self.assertEqual(
            [n for n in guard._tracked_files(self.root) if n not in ("docs/security/threat-model.md",)],
            ["scripts/other.py"],
        )


class CitationShapes(Fixture):
    """One fixture per way a citation may be written; each goes red if its rule is removed alone."""

    def assert_cites_stale(self, text: str, token: str = "T9") -> None:
        self.write("a.py", text)
        out = self.findings("a.py")
        self.assertTrue(any(token in f and "a.py" in f for f in out), (text, out))

    def test_the_words_may_be_separated_by_a_space(self) -> None:
        self.assert_cites_stale("# threat model T9\n")

    def test_the_prefix_shape_ignores_case(self) -> None:
        self.assert_cites_stale("# Threat-Model T9\n")

    def test_the_suffix_shape_ignores_case(self) -> None:
        self.assert_cites_stale("T9 THREAT-MODEL section 10\n")

    def test_an_a_family_id_is_a_citation(self) -> None:
        self.assert_cites_stale("# threat-model A9\n", "A9")

    def test_and_separates_a_list(self) -> None:
        self.assert_cites_stale("# threat-model T1 and T9\n")

    def test_a_star_comment_continuation_is_spanned(self) -> None:
        self.assert_cites_stale("/* threat-model,\n * T9 */\n")

    def test_a_slash_comment_continuation_is_spanned(self) -> None:
        self.assert_cites_stale("// threat-model,\n// T9\n")

    def test_a_backtick_after_the_file_name_is_allowed(self) -> None:
        self.assert_cites_stale("`docs/security/threat-model.md` T9\n")

    def test_a_possessive_after_the_name_is_allowed(self) -> None:
        self.assert_cites_stale("# threat-model's T9\n")

    def test_the_suffix_shape_allows_the_docs_path(self) -> None:
        self.assert_cites_stale("T9 docs/security/threat-model.md\n")

    def test_the_suffix_shape_allows_a_backtick(self) -> None:
        self.assert_cites_stale("T9`threat-model`\n")

    def test_the_suffix_shape_allows_a_comma(self) -> None:
        self.assert_cites_stale("T9,threat-model\n")


class RowDefinition(Fixture):
    def test_an_id_in_a_later_cell_does_not_define_a_row(self) -> None:
        self.write("docs/security/threat-model.md", MODEL + "| T4 | see | T9 | x |\n")
        self.write("a.py", "# threat-model T9\n")
        self.assertTrue(any("a.py:1" in f and "T9" in f for f in self.findings("a.py")))


class FileSelection(Fixture):
    def test_a_listed_file_that_is_not_on_disk_is_skipped(self) -> None:
        self.assertEqual(self.findings("gone.py"), [])


class MainExit(unittest.TestCase):
    def run_main(self, findings: list[str]) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(guard, "check", return_value=findings), contextlib.redirect_stdout(out):
            return guard.main(), out.getvalue()

    def test_a_finding_fails_the_gate_and_is_printed(self) -> None:
        self.assertEqual(self.run_main(["a.py:1: cites T9", "b.py:2: cites G9"]), (1, "a.py:1: cites T9\nb.py:2: cites G9\n"))

    def test_no_finding_passes_the_gate_silently(self) -> None:
        self.assertEqual(self.run_main([]), (0, ""))


if __name__ == "__main__":
    unittest.main()
