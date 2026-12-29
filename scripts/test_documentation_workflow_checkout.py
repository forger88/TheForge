"""The documentation workflow's checkout keeps no credential on disk (it uses no secret and pushes nothing)."""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / "template/.github/workflows/documentation.yml"


def checkout_steps() -> list[dict]:
    doc = yaml.safe_load(WORKFLOW.read_text())
    return [s for s in doc["jobs"]["build"]["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")]


class DocumentationCheckout(unittest.TestCase):
    def test_every_checkout_sets_persist_credentials_false(self) -> None:
        # Guard: red if the checkout drops `persist-credentials: false`, leaving the token in .git/config.
        steps = checkout_steps()
        self.assertEqual(len(steps), 1)
        for step in steps:
            self.assertIs(step.get("with", {}).get("persist-credentials"), False)


if __name__ == "__main__":
    unittest.main()
