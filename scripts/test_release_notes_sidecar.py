"""Root-only guard: the newest release's `integrator-steps.json` sidecar lists one item per
"For integrators" bullet of that release's section in `docs/release-notes.md`.

A bullet with no item never reaches a consumer's sync checklist (the threat model's T42 control).

    python3 scripts/test_release_notes_sidecar.py
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_integrator_steps as guard  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NOTES = ROOT / "docs" / "release-notes.md"
# Only the newest release: earlier ones are tagged, so their sidecars can no longer change.
SIDECARS = sorted((ROOT / "docs" / "release-notes").glob("*.integrator-steps.json"), key=lambda p: tuple(map(int, p.name.split(".")[:3])))[-1:]


class TestSidecarMatchesNotes(unittest.TestCase):
    def test_newest_release_has_a_sidecar_item_per_integrator_bullet(self) -> None:
        self.assertTrue(SIDECARS, "no sidecars found")
        notes = NOTES.read_text(encoding="utf-8")
        for sidecar in SIDECARS:
            version = sidecar.name.removesuffix(".integrator-steps.json")
            with self.subTest(version=version):
                sidecar_ids = [item["id"] for item in json.loads(sidecar.read_text(encoding="utf-8"))["items"]]
                bullet_ids = [item.id for item in guard.items_from_notes(notes, version)]
                self.assertEqual(len(sidecar_ids), len(set(sidecar_ids)), "sidecar repeats an id")
                self.assertEqual(sorted(sidecar_ids), sorted(bullet_ids))


if __name__ == "__main__":
    unittest.main()
