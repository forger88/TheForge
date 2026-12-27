"""Guard: every tracker-doc section a skill names exists in the doc a project is generated with.

A skill names one as: the tracker doc's "<Heading>" section (straight quotes).

Run standalone: python3 template/scripts/test_tracker_doc_sections.py
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRACKER_DOC = ROOT / "docs" / "agents" / "issue-tracker.md.jinja"
SKILLS = ROOT / ".agents" / "skills"
# A skill names a section like: the tracker doc's "Wayfinding operations" section
SECTION_REF_RE = re.compile(r"tracker doc's \"([^\"]+)\" section")
WAYFINDING_OPERATIONS = ("Map", "Child ticket", "Blocking", "Frontier query", "Claim", "Resolve")


def _headings(text: str) -> set[str]:
    return {line[3:].strip() for line in text.splitlines() if line.startswith("## ")}


def _wayfinding_section(text: str) -> str:
    start = text.index("## Wayfinding operations")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else len(text)]


def _missing_operations(text: str) -> list[str]:
    section = _wayfinding_section(text)
    return [operation for operation in WAYFINDING_OPERATIONS if f"- **{operation}**" not in section]


def _referenced_sections(text: str) -> list[str]:
    return [match[1] for match in SECTION_REF_RE.finditer(text)]


def _skill_references(skills: Path) -> list[tuple[Path, str]]:
    references = [
        (path, heading)
        for path in sorted(skills.rglob("SKILL.md*"))
        for heading in _referenced_sections(path.read_text(encoding="utf-8"))
    ]
    if not references:
        raise ValueError("found no skill that names a tracker-doc section; the pattern may be stale")
    return references


class TrackerDocSections(unittest.TestCase):
    def test_every_section_a_skill_looks_up_is_in_the_tracker_doc(self) -> None:
        headings = _headings(TRACKER_DOC.read_text(encoding="utf-8"))
        for path, heading in _skill_references(SKILLS):
            with self.subTest(skill=path.parent.name, section=heading):
                self.assertIn(heading, headings)

    def test_the_wayfinding_section_covers_the_six_operations(self) -> None:
        self.assertEqual(_missing_operations(TRACKER_DOC.read_text(encoding="utf-8")), [])


SIX_OPERATIONS = ("Map", "Child ticket", "Blocking", "Frontier query", "Claim", "Resolve")


def _doc(operations: tuple[str, ...], after: str = "") -> str:
    bullets = "".join(f"- **{operation}**: x\n" for operation in operations)
    return f"## Intro\n\n## Wayfinding operations\n\n{bullets}{after}"


class TrackerDocFixtures(unittest.TestCase):
    """Own data for each rule, so none depends on the live tracker doc."""

    def test_the_six_operations_are_the_expected_ones(self) -> None:
        self.assertEqual(WAYFINDING_OPERATIONS, SIX_OPERATIONS)

    def test_a_complete_section_passes(self) -> None:
        self.assertEqual(_missing_operations(_doc(SIX_OPERATIONS)), [])

    def test_each_missing_operation_fails_alone(self) -> None:
        for operation in SIX_OPERATIONS:
            with self.subTest(operation=operation):
                present = tuple(o for o in SIX_OPERATIONS if o != operation)
                self.assertEqual(_missing_operations(_doc(present)), [operation])

    def test_an_operation_listed_under_the_next_heading_does_not_count(self) -> None:
        text = _doc(SIX_OPERATIONS[1:], after="\n## Other\n\n- **Map**: x\n")
        self.assertEqual(_missing_operations(text), ["Map"])

    def test_only_level_two_headings_count(self) -> None:
        text = "# Title\n## Real\n### Wayfinding operations\n#### Deep\n##Tight\n"
        self.assertEqual(_headings(text), {"Real"})

    def test_a_heading_is_trimmed(self) -> None:
        self.assertEqual(_headings("##  Spaced out  \n"), {"Spaced out"})

    def test_an_operation_in_prose_without_its_bullet_is_missing(self) -> None:
        text = _doc(SIX_OPERATIONS[1:], after="\nThe Map is built elsewhere.\n")
        self.assertEqual(_missing_operations(text), ["Map"])

    def test_a_bullet_of_another_operation_does_not_cover_a_longer_name(self) -> None:
        text = _doc(("Map extra",) + SIX_OPERATIONS[1:])
        self.assertEqual(_missing_operations(text), ["Map"])

    def test_the_last_section_of_a_doc_runs_to_its_end(self) -> None:
        text = "## Wayfinding operations\n\n" + "".join(f"- **{o}**: x\n" for o in SIX_OPERATIONS[:-1]) + "- **Resolve**"
        self.assertEqual(_missing_operations(text), [])

    def test_a_level_three_heading_does_not_end_the_section(self) -> None:
        text = _doc(SIX_OPERATIONS[:3], after="\n### Detail\n\n- **Frontier query**: x\n- **Claim**: x\n- **Resolve**: x\n")
        self.assertEqual(_missing_operations(text), [])

    def test_a_bold_operation_without_its_bullet_dash_is_missing(self) -> None:
        text = _doc(SIX_OPERATIONS[1:], after="\n**Map**: described as a paragraph.\n")
        self.assertEqual(_missing_operations(text), ["Map"])

    def test_the_section_is_found_only_by_its_heading_not_by_the_words(self) -> None:
        text = "## Intro\n\nSee Wayfinding operations below.\n\n" + "".join(f"- **{o}**: x\n" for o in SIX_OPERATIONS)
        with self.assertRaises(ValueError):
            _missing_operations(text)

    def test_a_missing_wayfinding_section_is_an_error_not_an_empty_one(self) -> None:
        with self.assertRaises(ValueError):
            _missing_operations("## Intro\n\n- **Map**: x\n")

    def test_a_section_reference_is_read_from_the_skill_phrasing(self) -> None:
        text = 'see the tracker doc\'s "Wayfinding operations" section and the tracker doc\'s "Queue" section'
        self.assertEqual(_referenced_sections(text), ["Wayfinding operations", "Queue"])
        self.assertEqual(_referenced_sections("the tracker doc has a Queue section"), [])

    def test_a_section_reference_stops_at_the_closing_quote_and_needs_the_word_section(self) -> None:
        text = 'the tracker doc\'s "A" section, and later "B" appears; the tracker doc\'s "C" heading'
        self.assertEqual(_referenced_sections(text), ["A"])

    def test_skill_references_come_from_every_skill_file_and_only_those(self) -> None:
        ref = 'the tracker doc\'s "Queue" section'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("a/SKILL.md", "b/SKILL.md.jinja", "c/other.md"):
                (root / name).parent.mkdir(parents=True)
                (root / name).write_text(ref, encoding="utf-8")
            found = [path.parent.name for path, _ in _skill_references(root)]
        self.assertEqual(found, ["a", "b"])

    def test_no_skill_reference_at_all_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a").mkdir()
            (Path(tmp) / "a" / "SKILL.md").write_text("no reference here", encoding="utf-8")
            with self.assertRaises(ValueError):
                _skill_references(Path(tmp))


if __name__ == "__main__":
    unittest.main()
