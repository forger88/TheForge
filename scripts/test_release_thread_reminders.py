"""Guards the one-line reminders the release-notes and implement-with-merge skills carry at the step where
a release thread has slipped: a clean tree before a branch, no session link in a pushed commit message,
and full history before counting. Run standalone: python3 scripts/test_release_thread_reminders.py
"""

import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RELEASE_NOTES = [
    REPO / ".agents/skills/release-notes/SKILL.md",
    REPO / "template/.agents/skills/release-notes/SKILL.md.jinja",
]
IMPLEMENT = [
    REPO / ".agents/skills/implement-with-merge/SKILL.md",
    REPO / "template/.agents/skills/implement-with-merge/SKILL.md",
]
CLEAN_TREE = "`git status --short` must print nothing"
RESCUE = "reword a commit while it is still local"
CARRIES_DIRTY = "`git checkout -b` carries a dirty tree into the new branch"
SESSION_LINK = "read the new commits' messages (`git log origin/main..HEAD --format=%B`)"
FULL_HISTORY = "`git rev-parse --is-shallow-repository` must say `false` first"


def _text(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


class Reminders(unittest.TestCase):
    def test_release_notes_has_all_three(self) -> None:
        for path in RELEASE_NOTES:
            text = _text(path)
            with self.subTest(path=path.name):
                self.assertIn(CLEAN_TREE, text)
                self.assertIn(CARRIES_DIRTY, text)
                self.assertIn(SESSION_LINK, text)
                self.assertIn(RESCUE, text)
                self.assertIn(FULL_HISTORY, text)
                self.assertIn("run `git fetch --unshallow origin` if it says `true`", text)

    def test_implement_with_merge_has_the_tree_and_link_reminders(self) -> None:
        for path in IMPLEMENT:
            text = _text(path)
            with self.subTest(path=path.name):
                self.assertIn(CLEAN_TREE, text)
                self.assertIn(CARRIES_DIRTY, text)
                self.assertIn(SESSION_LINK, text)

    def test_the_count_reminder_sits_at_the_internal_count_step(self) -> None:
        for path in RELEASE_NOTES:
            text = _text(path)
            with self.subTest(path=path.name):
                count = text.index("release_internal_count.py --from")
                reminder = text.index(FULL_HISTORY)
                self.assertLess(count, reminder)
                # the reminder follows the count command within the same step
                self.assertLess(reminder - count, 900)

    def test_the_link_reminder_precedes_the_push(self) -> None:
        for path in RELEASE_NOTES + IMPLEMENT:
            text = _text(path)
            with self.subTest(path=path.name):
                self.assertIn("Before pushing, " + SESSION_LINK, text)


if __name__ == "__main__":
    unittest.main()
