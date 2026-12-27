"""Guard tests for check_forge_entrypoint.py.

Every test builds its own fixture directory and never reads this
repository's `template/`. This test no longer ships to consumers:
it runs only here, and directly against `template/scripts/` via
`template-scripts-tests`. The real template is checked by the root
`forge-entrypoint-template` hook instead (run directly: `python3
scripts/check_forge_entrypoint.py --root template --template`).

Standalone: python3 scripts/test_check_forge_entrypoint.py
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_forge_entrypoint  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "check_forge_entrypoint.py"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


SAFETY_NET = (
    "## Forge rules load check (Never)\n\n"
    "State the words on the lines labelled `Forge rules mid-check word:` and `End of forge rules — codeword:`.\n\n"
)
MID_LINE = "Forge rules mid-check word: COPPER WREN."
END_LINE = "End of forge rules — codeword: SALT HARBOUR."


def _write_compliant_fixture(root: Path) -> None:
    """The same fully-compliant consumer-shaped tree `CompliantFixture` builds,
    factored out so the subprocess test in `HookRefusesMissingLine` can build
    it too and then remove only the one line it's isolating."""
    _write(
        root / "CLAUDE.md",
        "# Working on example\n\nSee instructing-agents.md.\n\n" + SAFETY_NET + "@.forge/entrypoint.md\n\n## This project's own rules\n",
    )
    _write(
        root / "AGENTS.md",
        "Read .forge/entrypoint.md and every file it imports.\nState the words labelled `Forge rules mid-check word:` and `End of forge rules — codeword:`.\n",
    )
    _write(
        root / ".forge" / "entrypoint.md",
        "Framing sentence.\n\n@review-gate.md\n\n@mid-rule.md\n\n@last-rule.md\n\nSee also `.forge/model-tiers.md`.\n",
    )
    _write(root / ".forge" / "review-gate.md", "The review gate rule.\n")
    _write(root / ".forge" / "mid-rule.md", f"A middle rule.\n{MID_LINE}\n")
    _write(root / ".forge" / "last-rule.md", f"The last rule.\n\n{END_LINE}\n")
    _write(root / ".forge" / "model-tiers.md", "Tier reference material.\n")


class CompliantFixture(unittest.TestCase):
    """Builds a minimal but fully compliant consumer-shaped fixture: an entrypoint
    importing one rule file and referencing one more, each present."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _write_compliant_fixture(self.root)

    def problems(self, template: bool = False) -> list[str]:
        return check_forge_entrypoint.problems(self.root, template)


class CompliantProjectPasses(CompliantFixture):
    def test_the_both_sides_compliant_fixture_has_no_problems(self) -> None:
        self.assertEqual(self.problems(), [], "a check that over-fires on a correct fixture goes red here")


class MissingEntrypointLine(CompliantFixture):
    def test_claude_md_without_the_entrypoint_line_fails(self) -> None:
        _write(self.root / "CLAUDE.md", "# Working on example\n\nNo entrypoint import here.\n")
        self.assertTrue(any("CLAUDE.md" in p and "@.forge/entrypoint.md" in p for p in self.problems()))


class AgentsDoesNotNameEntrypoint(CompliantFixture):
    def test_agents_md_without_the_path_fails(self) -> None:
        _write(self.root / "AGENTS.md", "Read CLAUDE.md and its imports.\n")
        self.assertTrue(any("AGENTS.md" in p for p in self.problems()))


class DoubleImport(CompliantFixture):
    def test_claude_md_importing_a_file_the_entrypoint_already_imports_fails(self) -> None:
        _write(
            self.root / "CLAUDE.md",
            "@.forge/entrypoint.md\n\n@.forge/review-gate.md\n",
        )
        self.assertTrue(any("double load" in p for p in self.problems()))


class DanglingImport(CompliantFixture):
    def test_an_entrypoint_import_naming_a_missing_file_fails(self) -> None:
        _write(
            self.root / ".forge" / "entrypoint.md",
            "@review-gate.md\n\n@does-not-exist.md\n",
        )
        self.assertTrue(any("does-not-exist.md" in p and "does not exist" in p for p in self.problems()))


class UncoveredForgeFile(CompliantFixture):
    def test_an_extra_forge_file_the_entrypoint_never_names_fails(self) -> None:
        _write(self.root / ".forge" / "new-rule.md", "An orphaned rule file.\n")
        self.assertTrue(any("new-rule.md" in p and "not imported or referenced" in p for p in self.problems()))


class MissingEntrypointFile(CompliantFixture):
    def test_no_forge_entrypoint_md_at_all_fails(self) -> None:
        (self.root / ".forge" / "entrypoint.md").unlink()
        problems = self.problems()
        self.assertTrue(any(".forge/entrypoint.md is missing" in p for p in problems))


class RootRelativeEntrypointImportFails(CompliantFixture):
    def test_a_forge_prefixed_entrypoint_import_fails_with_the_hint_even_when_the_file_exists(self) -> None:
        _write(self.root / ".forge" / "entrypoint.md", "@.forge/review-gate.md\n\nSee also `.forge/model-tiers.md`.\n")
        problems = self.problems()
        self.assertTrue(any("not a sibling import" in p and "relative to the importing file" in p for p in problems))


class SlashOrDotSlashEntrypointImportFails(CompliantFixture):
    def test_dot_slash_home_and_absolute_shapes_all_fail(self) -> None:
        for bad in ("@./review-gate.md", "@~/review-gate.md", "@/abs/review-gate.md", "@sub/review-gate.md"):
            with self.subTest(bad=bad):
                _write(self.root / ".forge" / "entrypoint.md", f"{bad}\n\nSee also `.forge/model-tiers.md`.\n")
                self.assertTrue(any("not a sibling import" in p for p in self.problems()))


class DoubleImportAcrossShapes(CompliantFixture):
    def test_claude_md_root_relative_and_entrypoint_sibling_resolve_to_the_same_file(self) -> None:
        _write(self.root / "CLAUDE.md", "@.forge/entrypoint.md\n\n@.forge/review-gate.md\n")
        self.assertTrue(any("double load" in p and "review-gate.md" in p for p in self.problems()))


class ImportLineAnchorsAndDots(CompliantFixture):
    """Pins the anchors and the dot class member of the import patterns."""

    def _entrypoint(self, body: str) -> list[str]:
        _write(self.root / ".forge" / "entrypoint.md", body + "\n\n@mid-rule.md\n@last-rule.md\n\nSee also `.forge/model-tiers.md`.\n")
        return self.problems()

    def test_a_dotted_sibling_name_is_a_valid_import(self) -> None:
        _write(self.root / ".forge" / "my.rule.md", "A dotted rule file.\n")
        self.assertEqual(self._entrypoint("@review-gate.md\n@my.rule.md"), [])

    def test_a_mid_line_at_mention_is_prose_not_an_import(self) -> None:
        problems = self._entrypoint("See @review-gate.md here.")
        self.assertTrue(any("review-gate.md" in p and "not imported or referenced" in p for p in problems))
        self.assertFalse(any("not a sibling import" in p for p in problems))

    def test_trailing_words_after_an_import_make_it_prose(self) -> None:
        problems = self._entrypoint("@review-gate.md and more words")
        self.assertTrue(any("review-gate.md" in p and "not imported or referenced" in p for p in problems))
        self.assertFalse(any("not a sibling import" in p for p in problems))

    def test_trailing_words_after_a_non_sibling_shape_are_prose_too(self) -> None:
        problems = self._entrypoint("@review-gate.md\n@./other.md and more words\nWe use @./x.md inline.")
        self.assertFalse(any("not a sibling import" in p for p in problems))

    def test_claude_md_root_import_needs_the_dotted_forge_path_at_line_start(self) -> None:
        _write(self.root / ".forge" / "my.rule.md", "A dotted rule file.\n")
        _write(self.root / ".forge" / "entrypoint.md", "@review-gate.md\n@my.rule.md\n")
        _write(self.root / "CLAUDE.md", "@.forge/entrypoint.md\n\n@.forge/my.rule.md\n")
        self.assertTrue(any("double load" in p and "my.rule.md" in p for p in self.problems()))
        _write(self.root / "CLAUDE.md", "@.forge/entrypoint.md\n\nSee @.forge/my.rule.md here\n@.forge/my.rule.md extra\n")
        self.assertFalse(any("double load" in p for p in self.problems()))


class TrailingWhitespaceAndHints(CompliantFixture):
    """Pins the trailing-whitespace allowance of each import pattern and both hint messages."""

    def _entrypoint(self, body: str) -> list[str]:
        _write(self.root / ".forge" / "entrypoint.md", body + "\n\n@mid-rule.md\n@last-rule.md\n\nSee also `.forge/model-tiers.md`.\n")
        return self.problems()

    def test_trailing_spaces_do_not_hide_a_non_sibling_import_from_the_shape_check(self) -> None:
        for bad in ("@./review-gate.md   ", "@.forge/review-gate.md\t"):
            with self.subTest(bad=bad):
                self.assertTrue(any("not a sibling import" in p for p in self._entrypoint(bad)))

    def test_trailing_spaces_after_a_sibling_import_are_still_an_import(self) -> None:
        self.assertEqual(self._entrypoint("@review-gate.md   "), [])
        self.assertEqual(self._entrypoint("@review-gate.md\t"), [])

    def test_trailing_spaces_after_the_claude_md_entrypoint_import_are_still_an_import(self) -> None:
        _write(self.root / "CLAUDE.md", SAFETY_NET + "@.forge/entrypoint.md   \n")
        self.assertEqual(self.problems(), [])

    def test_a_non_forge_bad_import_gets_the_bare_sibling_hint(self) -> None:
        problems = self._entrypoint("@./review-gate.md")
        self.assertTrue(any("write a bare sibling name, '@<name>.md'" in p for p in problems), problems)
        self.assertFalse(any("relative to the importing file" in p for p in problems), problems)

    def test_a_forge_prefixed_bad_import_gets_the_relative_resolution_hint(self) -> None:
        problems = self._entrypoint("@.forge/review-gate.md")
        self.assertTrue(any("imports resolve relative to the importing file, so write '@<name>.md'" in p for p in problems), problems)
        self.assertFalse(any("write a bare sibling name" in p for p in problems), problems)


class ResolveImport(unittest.TestCase):
    def test_a_sibling_name_resolves_inside_forge_and_a_root_file_resolves_at_the_root(self) -> None:
        self.assertEqual(check_forge_entrypoint.resolve_import(".forge/entrypoint.md", "x.md"), ".forge/x.md")
        self.assertEqual(check_forge_entrypoint.resolve_import("CLAUDE.md", ".forge/entrypoint.md"), ".forge/entrypoint.md")


class TemplateModeStripsJinja(unittest.TestCase):
    """In --template mode, a rule file shipped as `<name>.md.jinja` is matched
    against an import or reference that names it without the suffix."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _write(self.root / "CLAUDE.md.jinja", "# Working on {{ project_name }}\n\n" + SAFETY_NET + "@.forge/entrypoint.md\n")
        _write(
            self.root / "AGENTS.md.jinja",
            "Read .forge/entrypoint.md and every file it imports.\nState the words labelled `Forge rules mid-check word:` and `End of forge rules — codeword:`.\n",
        )
        _write(
            self.root / ".forge" / "entrypoint.md",
            "Framing sentence.\n\n@first-rule.md\n@orchestration.md\n@last-rule.md\n",
        )
        _write(self.root / ".forge" / "first-rule.md", "A first rule.\n")
        _write(self.root / ".forge" / "last-rule.md", f"A last rule.\n{END_LINE}\n")
        # Shipped with a .jinja suffix, named without it in the entrypoint's import.
        _write(self.root / ".forge" / "orchestration.md.jinja", "{{ project_name }}'s orchestration rules.\n" + MID_LINE + "\n")

    def test_the_jinja_suffixed_file_is_matched_by_its_stripped_name(self) -> None:
        self.assertEqual(check_forge_entrypoint.problems(self.root, True), [])

    def test_without_template_mode_the_same_fixture_reports_the_suffix_as_missing(self) -> None:
        """The guard-removal case for the suffix strip: turning template mode off
        must make the same fixture fail, confirming the strip is what made it pass."""
        problems = check_forge_entrypoint.problems(self.root, False)
        self.assertTrue(any("orchestration.md" in p for p in problems))


class UncoveredJinjaForgeFile(unittest.TestCase):
    """Template mode only: an uncovered `.forge/<name>.md.jinja` file must be
    caught by check 5 under its stripped name, the same as a plain `.md` one.

    `_forge_file_names`'s `.jinja`-suffix strip is what lets a covered file
    like `orchestration.md.jinja` match the entrypoint's `.forge/orchestration.md`
    import; without that strip, every `.jinja`-suffixed file stops being
    treated as a `.md` file at all and silently drops out of this scan, so an
    orphaned one would pass unnoticed instead of being flagged."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _write(self.root / "CLAUDE.md.jinja", "# Working on {{ project_name }}\n\n@.forge/entrypoint.md\n")
        _write(self.root / "AGENTS.md.jinja", "Read .forge/entrypoint.md and every file it imports.\n")
        _write(
            self.root / ".forge" / "entrypoint.md",
            "Framing sentence.\n\n@orchestration.md\n",
        )
        _write(self.root / ".forge" / "orchestration.md.jinja", "{{ project_name }}'s orchestration rules.\n")
        # Covered by nothing in the entrypoint above -- the orphan this test checks for.
        _write(self.root / ".forge" / "orphan.md.jinja", "An unnamed rule file.\n")

    def test_an_uncovered_jinja_forge_file_fails_in_template_mode(self) -> None:
        problems = check_forge_entrypoint.problems(self.root, True)
        self.assertTrue(any("orphan.md" in p and "not imported or referenced" in p for p in problems))


class SeedCarriesNoForgeText(unittest.TestCase):
    """Template mode only: a CLAUDE.md.jinja line of 30+ characters that duplicates
    a line in a .forge/*.md file is forge-authored rule text that leaked into the
    project-owned seed."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.shared_line = "This sentence is forge-authored rule text, not project text.\n"
        _write(
            self.root / "CLAUDE.md.jinja",
            "# Working on {{ project_name }}\n\n@.forge/entrypoint.md\n\n" + self.shared_line,
        )
        _write(self.root / "AGENTS.md.jinja", "Read .forge/entrypoint.md and every file it imports.\n")
        _write(self.root / ".forge" / "entrypoint.md", "@never-default.md\n")
        _write(self.root / ".forge" / "never-default.md", self.shared_line)

    def test_a_duplicated_long_line_fails_in_template_mode(self) -> None:
        self.assertTrue(any("never-default.md" in p for p in check_forge_entrypoint.problems(self.root, True)))


class SeedCheckScopedToTemplateMode(unittest.TestCase):
    """Uses its own non-jinja fixture rather than `SeedCarriesNoForgeText`'s,
    so `claude_text` is genuinely non-None outside template mode instead of
    passing vacuously. Giving the fixture both a plain and a `.jinja`
    `CLAUDE.md` would have the plain file shadow the jinja one in `_read`'s
    own template-mode lookup, defeating `SeedCarriesNoForgeText` instead."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.shared_line = "This sentence is forge-authored rule text, not project text.\n"
        _write(
            self.root / "CLAUDE.md",
            "# Working on example\n\n@.forge/entrypoint.md\n\n" + self.shared_line,
        )
        _write(self.root / "AGENTS.md", "Read .forge/entrypoint.md and every file it imports.\n")
        _write(self.root / ".forge" / "entrypoint.md", "@never-default.md\n")
        _write(self.root / ".forge" / "never-default.md", self.shared_line)

    def test_the_duplicated_line_is_not_checked_outside_template_mode(self) -> None:
        problems = check_forge_entrypoint.problems(self.root, False)
        self.assertFalse(any("never-default.md" in p for p in problems))


class AgentsHasSubHeading(CompliantFixture):
    def test_a_heading_in_agents_md_fails(self) -> None:
        _write(
            self.root / "AGENTS.md",
            "Read .forge/entrypoint.md and every file it imports.\n\n## A sub-heading\n",
        )
        self.assertTrue(any("AGENTS.md" in p and "heading" in p for p in self.problems()))


class AgentsOverWordCap(CompliantFixture):
    def test_agents_md_past_the_word_cap_fails(self) -> None:
        body = " ".join(f"word{i}" for i in range(check_forge_entrypoint.AGENTS_MAX_WORDS + 1))
        _write(self.root / "AGENTS.md", f"Read .forge/entrypoint.md and every file it imports.\n\n{body}\n")
        self.assertTrue(any("AGENTS.md" in p and "word" in p for p in self.problems()))


class AgentsDuplicatesForgeText(CompliantFixture):
    def test_a_30_char_line_shared_with_claude_md_fails(self) -> None:
        shared_line = "This sentence is forge-authored rule text, not project text.\n"
        _write(
            self.root / "CLAUDE.md",
            "# Working on example\n\n@.forge/entrypoint.md\n\n" + shared_line,
        )
        _write(
            self.root / "AGENTS.md",
            "Read .forge/entrypoint.md and every file it imports.\n\n" + shared_line,
        )
        problems = self.problems()
        self.assertTrue(any("AGENTS.md" in p and "CLAUDE.md" in p for p in problems))

    def test_a_30_char_line_shared_with_a_forge_file_fails(self) -> None:
        shared_line = "This sentence is forge-authored rule text, not project text.\n"
        _write(self.root / "AGENTS.md", "Read .forge/entrypoint.md and every file it imports.\n\n" + shared_line)
        _write(self.root / ".forge" / "review-gate.md", "The review gate rule.\n\n" + shared_line)
        problems = self.problems()
        self.assertTrue(any("AGENTS.md" in p and "review-gate.md" in p for p in problems))


class CompliantWithTitleHeading(CompliantFixture):
    """An `AGENTS.md` whose only heading is its title line (a single `#`) must
    keep passing -- without this, a regex loosened to also match a bare `#`
    would have no unit test go red, only the root hook's own real file."""

    def test_a_single_h1_title_does_not_trip_the_heading_check(self) -> None:
        _write(
            self.root / "AGENTS.md",
            "# Agents working on example\n\nRead .forge/entrypoint.md and every file it imports.\n"
            "State the words labelled `Forge rules mid-check word:` and `End of forge rules — codeword:`.\n",
        )
        self.assertEqual(self.problems(), [])


class OverLongAgentsWithSubHeadings(unittest.TestCase):
    """A restated-rules shape -- several `##` bullet sections, well past the
    word cap -- confirms both the heading check and the word cap fire
    together on the kind of drift-prone restatement this feature guards
    against, using an invented example rather than this repository's own
    history."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _write_compliant_fixture(self.root)
        section = (
            "## A restated rule\n\n"
            "This paragraph stands in for a condensed restatement of a project rule, "
            "repeated here only to push the fixture past the word cap for this test, "
            "with enough padding words that the total comfortably clears three hundred. "
        )
        _write(
            self.root / "AGENTS.md",
            "# Agents working on example\n\n"
            "Read .forge/entrypoint.md and every file it imports.\n\n" + section * 15,
        )

    def test_the_restated_rules_shape_trips_the_heading_check(self) -> None:
        problems = check_forge_entrypoint.problems(self.root, False)
        self.assertTrue(any("AGENTS.md" in p and "heading" in p for p in problems))

    def test_the_restated_rules_shape_trips_the_word_cap(self) -> None:
        problems = check_forge_entrypoint.problems(self.root, False)
        self.assertTrue(any("AGENTS.md" in p and "word" in p for p in problems))


class HookRefusesMissingLine(unittest.TestCase):
    """Exercises the script as a subprocess, the shape the pre-commit hook runs
    it in, on a fixture missing the entrypoint line -- the non-zero exit the hook relies on."""

    def test_the_script_exits_non_zero_on_a_non_compliant_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Otherwise-fully-compliant fixture, minus only the one entrypoint
            # import line, so this isolates check 1 instead of also tripping
            # every other check (a missing .forge/ dir, AGENTS.md not naming
            # the entrypoint, and so on) the way an empty fixture would.
            _write_compliant_fixture(root)
            _write(root / "CLAUDE.md", "# Working on example\n\nNo entrypoint import here.\n")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root)],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Entrypoint migration", result.stderr)
            self.assertIn("CLAUDE.md", result.stderr)
            self.assertIn("@.forge/entrypoint.md", result.stderr)

    def test_the_root_template_hook_shape_reports_its_own_remedy_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "CLAUDE.md.jinja", "# Working on {{ project_name }}\n\nNo entrypoint import.\n")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(root), "--template"],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Fix template/ directly", result.stderr)


class LoadCanary(CompliantFixture):
    """Each canary rule goes red when its check is removed (CompliantFixture builds the passing shape)."""

    def has(self, *fragments: str) -> bool:
        return any(all(f in p for f in fragments) for p in self.problems())

    def forge(self, name: str, text: str) -> None:
        _write(self.root / ".forge" / name, text)

    def test_a_last_import_without_the_end_line_fails(self) -> None:
        self.forge("last-rule.md", "The last rule.\n")
        self.assertTrue(self.has("last-rule.md", "must end with"))

    def test_an_empty_last_import_fails_without_crashing(self) -> None:
        self.forge("last-rule.md", "")
        self.assertTrue(self.has("last-rule.md", "must end with"))

    def test_two_end_lines_fail(self) -> None:
        self.forge("model-tiers.md", f"Tier reference material.\n{END_LINE}\n")
        self.assertTrue(self.has("2 'End of forge rules — codeword:' lines"))

    def test_the_end_line_not_being_last_fails(self) -> None:
        self.forge("last-rule.md", f"{END_LINE}\nA rule after the codeword.\n")
        self.assertTrue(self.has("last-rule.md", "must end with"))

    def test_the_end_line_in_a_middle_file_leaves_the_last_import_without_one(self) -> None:
        self.forge("last-rule.md", "The last rule.\n")
        self.forge("mid-rule.md", f"A middle rule.\n{MID_LINE}\n{END_LINE}\n")
        self.assertTrue(self.has("last-rule.md", "must end with"))

    def test_no_import_carrying_the_mid_line_fails(self) -> None:
        self.forge("mid-rule.md", "A middle rule.\n")
        self.assertTrue(self.has("exactly one import between", "0 do"))

    def test_the_mid_line_in_the_first_import_fails(self) -> None:
        self.forge("mid-rule.md", "A middle rule.\n")
        self.forge("review-gate.md", f"The review gate rule.\n{MID_LINE}\n")
        self.assertTrue(self.has("exactly one import between", "0 do"))

    def test_the_mid_line_in_the_last_import_fails(self) -> None:
        self.forge("mid-rule.md", "A middle rule.\n")
        self.forge("last-rule.md", f"{MID_LINE}\n{END_LINE}\n")
        self.assertTrue(self.has("exactly one import between", "0 do"))

    def test_two_mid_lines_fail(self) -> None:
        self.forge("model-tiers.md", f"Tier reference material.\n{MID_LINE}\n")
        self.assertTrue(self.has("2 'Forge rules mid-check word:' lines"))

    def test_fewer_than_three_imports_fails(self) -> None:
        self.forge("entrypoint.md", "@review-gate.md\n@last-rule.md\n\nSee also `.forge/mid-rule.md` and `.forge/model-tiers.md`.\n")
        self.assertTrue(self.has("imports 2 files", "at least three"))

    # Each near-miss is one marker-line shape the regexes reject: a trailing-text, lowercase, mixed-case, three-word,
    # digit, double-space or missing-dot form of the real line.
    NEAR_MISS_SUFFIXES = {
        "trailing text": ("COPPER WREN. extra", "SALT HARBOUR. extra"),
        "lowercase word": ("copper wren.", "salt harbour."),
        "three words": ("COPPER WREN SKY.", "SALT HARBOUR SKY."),
        "digit": ("COPPER 2WREN.", "SALT 2HARBOUR."),
        "double space": ("COPPER  WREN.", "SALT  HARBOUR."),
        "missing dot": ("COPPER WREN", "SALT HARBOUR"),
        "mixed case, first word": ("Copper WREN.", "Salt HARBOUR."),
        "mixed case, second word": ("COPPER wren.", "SALT harbour."),
    }

    def test_a_near_miss_mid_line_is_not_a_mid_line(self) -> None:
        for name, (mid_word, _) in self.NEAR_MISS_SUFFIXES.items():
            with self.subTest(near_miss=name):
                self.forge("mid-rule.md", f"A middle rule.\nForge rules mid-check word: {mid_word}\n")
                self.assertTrue(self.has("exactly one import between", "0 do"))

    def test_a_near_miss_end_line_is_not_an_end_line(self) -> None:
        for name, (_, end_word) in self.NEAR_MISS_SUFFIXES.items():
            with self.subTest(near_miss=name):
                self.forge("last-rule.md", f"The last rule.\n\nEnd of forge rules \u2014 codeword: {end_word}\n")
                self.assertTrue(self.has("last-rule.md", "must end with"))

    def test_a_word_repeated_in_the_claude_seed_fails(self) -> None:
        _write(self.root / "CLAUDE.md", SAFETY_NET + "State COPPER WREN.\n\n@.forge/entrypoint.md\n")
        self.assertTrue(self.has("'COPPER WREN'", "2 times"))

    def test_a_word_repeated_in_the_agents_seed_fails(self) -> None:
        _write(
            self.root / "AGENTS.md",
            "Read .forge/entrypoint.md.\nThe `Forge rules mid-check word:` and `End of forge rules — codeword:` labels; SALT HARBOUR.\n",
        )
        self.assertTrue(self.has("'SALT HARBOUR'", "2 times"))

    def test_a_word_repeated_in_the_entrypoint_fails(self) -> None:
        self.forge("entrypoint.md", "Framing: COPPER WREN.\n\n@review-gate.md\n@mid-rule.md\n@last-rule.md\n\nSee also `.forge/model-tiers.md`.\n")
        self.assertTrue(self.has("'COPPER WREN'", "2 times"))

    def test_the_same_word_for_both_fails(self) -> None:
        self.forge("last-rule.md", "The last rule.\nEnd of forge rules — codeword: COPPER WREN.\n")
        self.assertTrue(self.has("same word"))

    def test_a_word_outside_the_length_bounds_fails(self) -> None:
        self.forge("mid-rule.md", "A middle rule.\nForge rules mid-check word: AMBER.\n")
        self.assertTrue(self.has("mid-check word 'AMBER'", "characters"))

    def test_a_claude_seed_without_the_labels_fails(self) -> None:
        _write(self.root / "CLAUDE.md", "# Working on example\n\n@.forge/entrypoint.md\n")
        self.assertTrue(self.has("CLAUDE.md does not name", "Forge rules mid-check word:"))
        self.assertTrue(self.has("CLAUDE.md does not name", "End of forge rules — codeword:"))

    def test_the_labels_only_below_the_import_line_fail(self) -> None:
        _write(self.root / "CLAUDE.md", "# Working on example\n\n@.forge/entrypoint.md\n\n" + SAFETY_NET)
        self.assertTrue(self.has("CLAUDE.md does not name", "above its import line"))

    def test_an_agents_seed_without_the_labels_fails(self) -> None:
        _write(self.root / "AGENTS.md", "Read .forge/entrypoint.md and every file it imports.\n")
        self.assertTrue(self.has("AGENTS.md does not name"))

    def test_a_companion_claude_without_the_labels_fails(self) -> None:
        base = self.root.parent
        companion = base / "companion-canary"
        self.addCleanup(shutil.rmtree, companion, ignore_errors=True)
        _write(self.root / "forge-values.yml", "role: 'primary'\n")
        _write(companion / "forge-values.yml", f"role: 'companion'\nprimary_path: '../{self.root.name}'\n")
        _write(companion / "CLAUDE.md", f"# Working on companion\n\n@../{self.root.name}/.forge/entrypoint.md\n")
        errors = check_forge_entrypoint.problems(companion, False)
        self.assertTrue(any("CLAUDE.md does not name" in e and "above its import line" in e for e in errors), errors)


REPO = Path(__file__).resolve().parent.parent.parent
HOP_LIMIT = 5
ANSWERS = [
    "project_name=Acme", "repo_owner=acme-own", "repo_name=acme-repo", "post_merge_review_tracker=4711",
    "deferred_ideas_epic=4712", "hanging_epic=4713", "arch_findings_epic=4714", "local_full_suite_evidence_tracker=4715",
    "setup_command=make setup-x", "test_command=make test-x", "lint_command=make lint-x", "coverage_floor=87",
    "max_module_lines=1234", "max_function_code_lines=234", "local_full_suite_script=scripts/lfs-x.sh",
    "local_full_suite_publish_var=LFS_X_PUBLISH",
]


def expand(root: Path, name: str = "CLAUDE.md", hops: int = 0) -> str:
    """The text Claude Code loads for `name`: each `@target` line replaced by the (recursively expanded) file it
    resolves to relative to the importing file, up to HOP_LIMIT hops; a target that resolves to no file is dropped."""
    out: list[str] = []
    for line in (root / name).read_text(encoding="utf-8").splitlines():
        match = check_forge_entrypoint.ANY_IMPORT_RE.match(line)
        if not match:
            out.append(line)
            continue
        target = check_forge_entrypoint.resolve_import(name, line.strip()[1:])
        if hops < HOP_LIMIT and (root / target).is_file():
            out.append(expand(root, target, hops + 1))
    return "\n".join(out)


@unittest.skipIf(shutil.which("copier") is None or shutil.which("git") is None, "copier or git is not installed")
class ExpandedLoadCarriesTheCanary(unittest.TestCase):
    """What a harness resolving `@` imports as documented would hand an agent, over a fresh render of the template."""

    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        base = Path(tmp.name)
        env = clean_git_env()
        env["GITHUB_TOKEN"] = ""
        git = ["git", "-c", "user.name=Render", "-c", "user.email=noreply@anthropic.com"]
        names = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=REPO, env=env, capture_output=True, text=True, check=True
        ).stdout.split("\0")
        source = base / "source"
        for name in filter(None, names):
            if (REPO / name).is_file() and not (REPO / name).is_symlink():
                (source / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(REPO / name, source / name)
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "snapshot"]):
            subprocess.run([*git, *args], cwd=source, env=env, capture_output=True, check=True)
        cls.rendered = base / "render"
        command = ["copier", "copy", "--trust", "--defaults", "--skip-tasks", "--vcs-ref", "HEAD"]
        for answer in ANSWERS:
            command += ["-d", answer]
        subprocess.run([*command, str(source), str(cls.rendered)], env=env, capture_output=True, text=True, check=True)
        forge = "\n".join(p.read_text(encoding="utf-8") for p in sorted((cls.rendered / ".forge").glob("*.md")))
        cls.mid = re.search(rf"^{re.escape(check_forge_entrypoint.MID_LABEL)} (.+)\.$", forge, re.M)
        cls.end = re.search(rf"^{re.escape(check_forge_entrypoint.END_LABEL)} (.+)\.$", forge, re.M)

    def test_the_render_passes_its_own_entrypoint_guard(self) -> None:
        self.assertEqual(check_forge_entrypoint.problems(self.rendered, False), [])

    def test_the_expanded_text_carries_the_labels_then_the_mid_word_then_the_end_word_once_each(self) -> None:
        text = expand(self.rendered)
        mid, end = self.mid.group(1), self.end.group(1)
        label_at = text.index(check_forge_entrypoint.MID_LABEL)
        self.assertLess(label_at, text.index(mid))
        self.assertLess(text.index(mid), text.index(end))
        self.assertEqual((text.count(mid), text.count(end)), (1, 1))
        self.assertLess(text.index(end), text.index("## This project's own rules"), "the codeword closes the imported rules, before the project's own")

    def test_the_pre_fix_root_relative_import_form_loads_neither_word(self) -> None:
        broken = self.rendered.parent / "broken"
        shutil.copytree(self.rendered, broken)
        entry = broken / ".forge" / "entrypoint.md"
        entry.write_text(re.sub(r"^@([\w.-]+\.md)$", r"@.forge/\1", entry.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")
        text = expand(broken)
        self.assertNotIn(self.mid.group(1), text)
        self.assertNotIn(self.end.group(1), text)
        self.assertIn(check_forge_entrypoint.MID_LABEL, text, "the safety net is still there to shout about it")


class CompanionRole(unittest.TestCase):
    """A companion's `CLAUDE.md` imports the primary's entrypoint and it holds no `.forge/` files (ADR-0019)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.primary, self.root = base / "primary", base / "companion"
        _write_compliant_fixture(self.primary)
        _write(self.primary / "forge-values.yml", "role: 'primary'\n")
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_path: '../primary'\n")
        self.write_claude("@../primary/.forge/entrypoint.md")
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("FORGE_PRIMARY_ROOT", None)

    def write_claude(self, imports: str) -> None:
        _write(self.root / "CLAUDE.md", f"# Working on companion\n\n{SAFETY_NET}{imports}\n\n## This repo's own rules\n")

    def problems(self) -> list[str]:
        return check_forge_entrypoint.problems(self.root, False)

    def test_a_compliant_companion_passes(self) -> None:
        self.assertEqual(self.problems(), [])

    def test_a_linked_worktree_that_is_not_a_sibling_passes(self) -> None:
        # Guard: red if the import resolves from the worktree's own directory, which sits elsewhere than the main tree.
        env = clean_git_env()
        for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "x")):
            subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args], cwd=self.root, env=env, check=True, capture_output=True)
        linked = self.root.parent / "far" / "wt"
        subprocess.run(["git", "worktree", "add", "-q", "-b", "prototype/deep", str(linked)], cwd=self.root, env=env, check=True, capture_output=True)
        self.assertEqual(check_forge_entrypoint.problems(linked, False), [])

    def test_a_companion_needs_no_local_import_of_forge_files(self) -> None:
        self.assertFalse((self.root / ".forge").exists())
        self.assertEqual(self.problems(), [])

    def test_companion_with_local_forge_fails(self) -> None:
        _write(self.root / ".forge" / "entrypoint.md", "Local rules.\n")
        self.assertTrue(any(".forge/entrypoint.md exists" in e for e in self.problems()), self.problems())

    def test_a_local_forge_file_below_the_folder_fails_too(self) -> None:
        _write(self.root / ".forge" / "sub" / "rule.md", "Local rules.\n")
        self.assertTrue(any("sub/rule.md exists" in e for e in self.problems()), self.problems())

    def test_the_old_single_repo_import_fails(self) -> None:
        self.write_claude("@.forge/entrypoint.md")
        self.assertTrue(any("not the primary's" in e for e in self.problems()), self.problems())

    def test_an_import_of_another_folder_fails(self) -> None:
        self.write_claude("@../elsewhere/.forge/entrypoint.md")
        self.assertTrue(any("not the primary's" in e for e in self.problems()), self.problems())

    def test_a_second_import_fails(self) -> None:
        self.write_claude("@../primary/.forge/entrypoint.md\n@../primary/.forge/review-gate.md")
        self.assertTrue(any("exactly one import" in e and "has 2" in e for e in self.problems()), self.problems())

    def test_no_import_fails(self) -> None:
        self.write_claude("No import here.")
        self.assertTrue(any("exactly one import" in e and "has 0" in e for e in self.problems()), self.problems())

    def test_the_template_flag_keeps_a_companion_root_on_the_template_path(self) -> None:
        # Guard: red if `not args.template` leaves the companion branch, which prints the primary-check line on stdout instead of the template message.
        result = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root), "--template"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("FORGE PRIMARY CHECK FAILED", result.stdout)
        self.assertEqual(result.stdout, "")
        self.assertIn("Fix template/ directly", result.stderr)

    def test_the_command_leads_with_the_primary_check_line_on_stdout(self) -> None:
        self.write_claude("No import here.")
        result = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("FORGE PRIMARY CHECK FAILED: "), result.stdout)
        self.assertNotIn("Entrypoint migration", result.stdout + result.stderr)

    def test_the_command_passes_a_compliant_companion_in_silence(self) -> None:
        """Guard: red if the companion branch of `main` runs with no errors (it would index an empty list and refuse every clean commit)."""
        result = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_a_missing_claude_md_fails(self) -> None:
        (self.root / "CLAUDE.md").unlink()
        self.assertIn("CLAUDE.md is missing", self.problems())

    def test_the_environment_override_moves_the_wanted_import(self) -> None:
        elsewhere = self.primary.parent / "relocated"
        self.primary.rename(elsewhere)
        os.environ["FORGE_PRIMARY_ROOT"] = str(elsewhere)
        self.write_claude("@../relocated/.forge/entrypoint.md")
        self.assertEqual(self.problems(), [])

    def test_the_primarys_own_entrypoint_is_checked_with_the_same_logic(self) -> None:
        _write(self.primary / ".forge" / "stray.md", "A rule the entrypoint does not import.\n")
        errors = self.problems()
        self.assertTrue(any(e.startswith("the primary's .forge/stray.md is not imported") for e in errors), errors)

    def test_a_primary_with_no_entrypoint_fails(self) -> None:
        (self.primary / ".forge" / "entrypoint.md").unlink()
        self.assertTrue(any("primary checkout has no .forge/entrypoint.md" in e for e in self.problems()), self.problems())

    def test_no_primary_path_fails(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companion'\n")
        self.assertTrue(any("no primary_path" in e for e in self.problems()), self.problems())

    def test_an_unknown_role_fails(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companon'\n")
        self.assertTrue(any("role must be one of" in e for e in self.problems()), self.problems())

    def test_the_template_check_ignores_the_companion_role(self) -> None:
        _write(self.root / "CLAUDE.md.jinja", "# x\n\n@.forge/entrypoint.md\n")
        self.assertTrue(any(".forge/entrypoint.md is missing" in e for e in check_forge_entrypoint.problems(self.root, True)))


if __name__ == "__main__":
    unittest.main()
