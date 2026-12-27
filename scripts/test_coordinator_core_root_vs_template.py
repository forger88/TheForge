"""Root-only guards that compare TheForge's own coordinator core with the template's shipped one.

`template/scripts/test_check_coordinator_core.py` runs against `template/` (and ships to no project), where
the root core, the lock and a nested `template/` folder do not exist, so these checks live at the repository root.
Run standalone: python3 scripts/test_coordinator_core_root_vs_template.py
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_coordinator_core as ccc  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
ROOT_CORE = REPO / ".forge" / "coordinator-core.md"
TEMPLATE_CORE = REPO / "template" / ".forge" / "coordinator-core.md.jinja"


class RootVersusTemplate(unittest.TestCase):
    def test_shipped_template_core_carries_the_same_provenance_and_codeword(self) -> None:
        root_text = ROOT_CORE.read_text(encoding="utf-8")
        template_text = TEMPLATE_CORE.read_text(encoding="utf-8")

        def provenance(text: str) -> list[str]:
            return [ln for ln in text.splitlines() if ln.startswith(ccc.PROVENANCE_PREFIX)]

        self.assertTrue(provenance(root_text), "the root core carries no provenance lines")
        self.assertEqual(provenance(root_text), provenance(template_text))
        self.assertEqual(ccc.core_codeword(root_text), ccc.core_codeword(template_text))
        self.assertEqual(ccc._mid_word(root_text), ccc._mid_word(template_text))

    def test_committed_lock_matches_the_repository(self) -> None:
        lock = json.loads((REPO / "coordinator-core.lock.json").read_text(encoding="utf-8"))
        problems = ccc.lock_problems(ROOT_CORE.read_text(encoding="utf-8"), lock, REPO / "template")
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
