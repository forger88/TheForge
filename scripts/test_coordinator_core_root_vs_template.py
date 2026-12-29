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


class TriageTrigger(unittest.TestCase):
    """The core names a per-tick trigger for tickets already labelled `needs-triage`."""

    @staticmethod
    def _section(text: str) -> str:
        return text.split("## Tickets with no state label", 1)[1].split("\n## ", 1)[0]

    def test_both_cores_name_the_listing_and_the_triage_thread(self) -> None:
        for core in (ROOT_CORE, TEMPLATE_CORE):
            section = self._section(core.read_text(encoding="utf-8"))
            self.assertIn("Triage trigger:", section, core.name)
            self.assertIn("already labelled `needs-triage`", section, core.name)
            self.assertIn("on that same tick", section, core.name)
            self.assertIn("K needs-triage tickets found", section, core.name)
            self.assertNotIn("if a slot and tool allow", section, core.name)

    def test_the_source_doc_carries_the_rule_the_core_condenses(self) -> None:
        for doc in (
            REPO / "docs" / "agents" / "triage-labels.md",
            REPO / "template" / "docs" / "agents" / "triage-labels.md.jinja",
        ):
            self.assertIn("**Triage trigger.**", doc.read_text(encoding="utf-8"), doc.name)


class TimerArmsForTriage(unittest.TestCase):
    """The 30-minute timer arms and re-arms while a `needs-triage` ticket is open, so the triage trigger always has a next tick."""

    PHRASES = (
        "or any open ticket carries `needs-triage`, and no wake is pending",
        "or any ticket carries `queued`, `in-flight` or `needs-triage`, check every 30 minutes",
        "or queued or an open ticket carries `needs-triage`, so it stops by itself",
        "on labelling or learning of a `needs-triage` ticket, and at every session start",
    )

    def test_both_cores_arm_and_rearm_the_timer_for_needs_triage(self) -> None:
        for core in (ROOT_CORE, TEMPLATE_CORE):
            text = " ".join(core.read_text(encoding="utf-8").split())
            for phrase in self.PHRASES:
                self.assertIn(phrase, text, f"{core.name}: {phrase}")


if __name__ == "__main__":
    unittest.main()
