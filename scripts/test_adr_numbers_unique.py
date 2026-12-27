"""Guard test: every ADR number under docs/adr/ names one decision.

Run standalone:
    python3 scripts/test_adr_numbers_unique.py
"""

from __future__ import annotations

import re
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

ADR_DIR = Path(__file__).resolve().parent.parent / "docs" / "adr"
NUMBER_RE = re.compile(r"^(\d{4})-.*\.md$")
COMPANION_RE = re.compile(r"\.research(?:-[a-z0-9-]+)?\.md$")


def decisions(adr_dir: Path) -> dict[str, list[str]]:
    """Map each ADR number to its decision files, leaving out findings files that sit beside a decision."""
    by_number: dict[str, list[str]] = defaultdict(list)
    for path in sorted(adr_dir.glob("*.md")):
        match = NUMBER_RE.match(path.name)
        if match and not COMPANION_RE.search(path.name):
            by_number[match.group(1)].append(path.name)
    return by_number


def shared_numbers(adr_dir: Path) -> dict[str, list[str]]:
    """The ADR numbers that more than one decision file carries."""
    return {number: names for number, names in decisions(adr_dir).items() if len(names) > 1}


class AdrNumbers(unittest.TestCase):
    def test_the_adr_directory_is_found_and_holds_decisions(self) -> None:
        self.assertTrue(ADR_DIR.is_dir(), f"{ADR_DIR} is missing, so the check would read nothing")
        self.assertTrue(decisions(ADR_DIR), "no numbered ADR found; the file pattern or directory is wrong")

    def test_each_number_names_one_decision(self) -> None:
        self.assertEqual(shared_numbers(ADR_DIR), {}, "two ADR files share a number; renumber the later one")

    def test_the_check_sees_a_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("0001-a.md", "0001-b.md", "0001-b.research.md", "0002-c.md"):
                (Path(tmp) / name).write_text("x", encoding="utf-8")
            self.assertEqual(shared_numbers(Path(tmp)), {"0001": ["0001-a.md", "0001-b.md"]})

    def test_a_companion_with_a_topic_suffix_is_not_a_decision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("0001-a.md", "0001-b.md", "0001-b.research-prior-art.md", "0003-d.md", "0003-d.research-x1.md"):
                (Path(tmp) / name).write_text("x", encoding="utf-8")
            self.assertEqual(shared_numbers(Path(tmp)), {"0001": ["0001-a.md", "0001-b.md"]})

    def test_only_a_dot_research_suffix_makes_a_companion(self) -> None:
        """Guard: red if the suffix loses its leading dot or its end anchor; a decision named for research would drop out of the duplicate check."""
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("0007-a.md", "0007-user-research.md", "0008-a.md", "0008-b.research.md.md"):
                (Path(tmp) / name).write_text("x", encoding="utf-8")
            self.assertEqual(shared_numbers(Path(tmp)), {"0007": ["0007-a.md", "0007-user-research.md"], "0008": ["0008-a.md", "0008-b.research.md.md"]})


if __name__ == "__main__":
    unittest.main()
