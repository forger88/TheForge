"""Guard test: every flow that writes or builds a ticket tells its agent to
check the change against the specification and record the answer.

Run standalone: python3 template/scripts/test_requirements_coverage_prompt.py

These are prose/jinja skill and rule files read by an agent, so there is no
runtime behaviour to exercise. Each test pins one sentence, joined with the
context phrase it must sit next to, so a later edit that drops the
instruction or moves it away from its context is caught mechanically.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jinja_paths import ROOT, rendered_or_jinja  # noqa: E402

RULE = rendered_or_jinja(".forge", "requirements-driven-changes.md")
TRIAGE = rendered_or_jinja(".agents", "skills", "triage", "SKILL.md")
AGENT_BRIEF = ROOT / ".agents" / "skills" / "triage" / "AGENT-BRIEF.md"
TO_TICKETS = ROOT / ".agents" / "skills" / "to-tickets" / "SKILL.md"
IMPLEMENT_WITH_MERGE = ROOT / ".agents" / "skills" / "implement-with-merge" / "SKILL.md"
FEATURE_PIPELINE = rendered_or_jinja(".forge", "feature-pipeline.md")


def _read(path: Path) -> str:
    """Whitespace-collapsed text, so a wrapped sentence still matches."""
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


class RequirementsCheckIsPrompted(unittest.TestCase):
    def test_rule_section_states_the_question_and_three_forms(self) -> None:
        text = _read(RULE)
        self.assertIn(
            '## 1a. Every ticket is checked against the specification before it is built '
            'Before a ticket that adds or changes behaviour gets a ready label, and again at '
            '`implement-with-merge` step 0, the agent asks "does an existing requirement '
            'describe this behaviour?".',
            text,
        )
        for form in (
            "- `Requirements: FR-NNN, NF-NNN`",
            "- `Requirements: none (internal: <why no requirement would describe this behaviour>)`",
            "- `Requirements: gap: <the behaviour>; proposed wording: \"<one shall statement>\"; "
            "trace meanwhile:",
        ):
            self.assertIn(form, text)

    def test_a_bare_none_internal_is_not_enough_for_behaviour_changes(self) -> None:
        self.assertIn(
            "a bare `none (internal)` not being enough for a ticket that adds or changes behaviour;",
            _read(RULE),
        )

    def test_untraced_gap_stops_the_build(self) -> None:
        self.assertIn(
            "A gap whose trace is `none` breaks the rule that every change traces to a "
            "requirement, an ADR, a design document or a recorded decision (SDLC-115) if it "
            "is built. So the build stops and takes section 2's spec-only PR path before any "
            "implementation merges.",
            _read(RULE),
        )

    def test_traced_gap_goes_to_owner_as_needs_decision_not_queued(self) -> None:
        self.assertIn(
            "A gap with a trace is built against that trace. Its proposed wording goes to the "
            "owner as its own ticket labelled `needs-decision`, linked from the ticket's "
            "`Requirements:` line, and is never queued (SDLC-116, SDLC-008). The agent never "
            "writes the wording into the specification itself.",
            _read(RULE),
        )

    def test_triage_step5_runs_the_check_before_the_brief(self) -> None:
        self.assertIn(
            "Before posting the brief, run the requirements check "
            "(`.forge/requirements-driven-changes.md`, section 1a) and put its `Requirements:` "
            "line in the brief.",
            _read(TRIAGE),
        )

    def test_agent_brief_template_has_requirements_field(self) -> None:
        self.assertIn(
            "**Requirements:** one of the three forms in `.forge/requirements-driven-changes.md`, "
            "section 1a",
            _read(AGENT_BRIEF),
        )

    def test_to_tickets_both_templates_have_requirements(self) -> None:
        text = _read(TO_TICKETS)
        self.assertIn(
            "**Requirements:** one of the three forms in `.forge/requirements-driven-changes.md`, "
            "section 1a. **Status:**",
            text,
        )
        self.assertIn(
            "## Requirements One of the three forms in `.forge/requirements-driven-changes.md`, "
            "section 1a. ## Acceptance criteria",
            text,
        )
        self.assertIn("Fill each ticket's `Requirements:` line by the check in", text)

    def test_implement_with_merge_step0_asks_and_stops(self) -> None:
        full = IMPLEMENT_WITH_MERGE.read_text(encoding="utf-8")
        start = full.index("0. **Requirements first")
        block = re.sub(r"\s+", " ", full[start : full.index("0a.", start)])
        self.assertIn(
            'ask the question from that file\'s section 1a, "does an existing requirement '
            'describe this behaviour?", and re-run its check against the current specification.',
            block,
        )
        self.assertIn("A gap with no trace stops here and takes the spec-only PR path", block)

    def test_feature_pipeline_noop_note_names_checked_ids(self) -> None:
        text = _read(FEATURE_PIPELINE)
        self.assertIn("and the requirement IDs it was checked against;", text)
        self.assertIn(
            "with a one-line note naming the requirement IDs the design was checked against",
            text,
        )


if __name__ == "__main__":
    unittest.main()
