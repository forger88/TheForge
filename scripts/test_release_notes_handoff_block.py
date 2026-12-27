"""Guards the release-notes skill's hand-off rules: one-script-block pastes, the pre-tag check, verbatim tag cleanup, and the internal-count script."""

import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILLS = [
    REPO / ".agents/skills/release-notes/SKILL.md",
    REPO / "template/.agents/skills/release-notes/SKILL.md.jinja",
]


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


class HandoffBlockRule(unittest.TestCase):
    def test_each_skill_copy_requires_a_one_script_block_paste(self) -> None:
        for path in SKILLS:
            text = _flat(path)
            with self.subTest(path=path.name):
                self.assertIn("written to run as pasted, as multi-line input, in the owner's shell", text)
                self.assertIn("wrap each block in one script block, `& { ... }`", text)
                self.assertIn("end the block at the check and give the next block separately", text)
                self.assertIn("never inside double quotes", text)
                self.assertIn("check `$LASTEXITCODE` and `throw` on a non-zero value", text)

    def test_the_worked_example_wraps_and_checks(self) -> None:
        for path in SKILLS:
            text = path.read_text(encoding="utf-8")
            with self.subTest(path=path.name):
                self.assertIn("& {\n     $ErrorActionPreference = 'Stop'", text)
                self.assertIn("if ($LASTEXITCODE -ne 0) { throw 'git push failed' }", text)

    def test_the_posix_and_line_by_line_rules_are_kept(self) -> None:
        for path in SKILLS:
            text = _flat(path)
            with self.subTest(path=path.name):
                self.assertIn("For a POSIX shell, run the block in a subshell, `( set -e; ... )`", text)
                self.assertIn("A pasted block runs line by line, so a `throw` in the middle does not stop the lines after it.", text)

    def test_the_tag_command_keeps_verbatim_cleanup_in_the_bullet_and_the_example(self) -> None:
        for path in SKILLS:
            text = _flat(path)
            with self.subTest(path=path.name):
                self.assertIn("`git tag -a --cleanup=verbatim -F <file> vX.Y.Z <sha>`", text)
                self.assertIn("and `--cleanup=verbatim` keeps its `#` headings", text)
                self.assertIn("git tag -a --cleanup=verbatim -F tag-message.txt vX.Y.Z SHA", text)

    def test_the_worked_example_checks_the_tag_kept_its_headings(self) -> None:
        for path in SKILLS:
            text = path.read_text(encoding="utf-8")
            with self.subTest(path=path.name):
                self.assertIn(
                    "if (-not (git cat-file tag vX.Y.Z | Select-String -Pattern '^#' -Quiet)) { throw 'the tag lost its headings' }",
                    text,
                )

    def test_the_pre_tag_check_is_a_block_and_a_bullet(self) -> None:
        for path in SKILLS:
            text = path.read_text(encoding="utf-8")
            flat = " ".join(text.split())
            with self.subTest(path=path.name):
                self.assertIn(
                    "python3 scripts/check_release_tag.py --version X.Y.Z --commit SHA --message-file tag-message.txt\n"
                    "     if ($LASTEXITCODE -ne 0) { throw 'pre-tag check stopped' }",
                    text,
                )
                self.assertIn("the pre-tag check, as its own block immediately before the tag command: `python3 scripts/check_release_tag.py --version X.Y.Z --commit <sha> --message-file <file>`", flat)
                self.assertLess(
                    text.index("check_release_tag.py --version X.Y.Z --commit SHA"),
                    text.index("git tag -a --cleanup=verbatim -F tag-message.txt"),
                )
                self.assertLess(
                    text.index("git tag -a --cleanup=verbatim -F tag-message.txt"),
                    text.index("Select-String -Pattern '^#' -Quiet"),
                )
                self.assertIn("with `<sha>` the full sha, never a branch or tag name that can move", flat)
                self.assertIn("the tag command runs only after it prints `PRE-TAG CHECK: OK`", flat)

    def test_step_three_takes_the_internal_count_from_the_script(self) -> None:
        for path in SKILLS:
            text = _flat(path)
            with self.subTest(path=path.name):
                self.assertIn("Take N from `python3 scripts/release_internal_count.py --from <previous tag> --to origin/main --version <X.Y.Z>`", text)
                self.assertIn("never by subtracting from the range's size", text)


class KnownIssuesAndMergeTextRules(unittest.TestCase):
    def test_the_known_issues_check_runs_after_writing_and_before_the_tag_handover(self) -> None:
        for path in SKILLS:
            text = _flat(path)
            with self.subTest(path=path.name):
                self.assertIn("After writing, run `python3 scripts/check_known_issues.py --version X.Y.Z`", text)
                self.assertIn("First re-run `python3 scripts/check_known_issues.py --version X.Y.Z` against the merged notes", text)

    def test_the_merge_text_is_exact_and_scanned(self) -> None:
        for path in SKILLS:
            text = _flat(path)
            with self.subTest(path=path.name):
                self.assertIn("the title is the PR title with ` (#<PR number>)` appended", text)
                self.assertIn("never the platform's default message", text)
                self.assertIn("Hand the person the exact merge command with the PR link, since the person merges; whoever merges runs these scans.", text)

    def test_only_the_root_skill_names_this_repositorys_merge_text_script(self) -> None:
        root_text = _flat(SKILLS[0])
        self.assertIn("`scripts/check-merge-text.sh <PR number> --message-file <file>` before merging", root_text)
        self.assertIn("`--verify-merged`, the same `--message-file` and the `--head-sha` it printed", root_text)
        template_text = _flat(SKILLS[1])
        self.assertNotIn("check-merge-text", template_text)
        self.assertIn("where the project has a merge-text scan", template_text)

    def test_what_moves_the_tagged_commit_lands_before_the_notes_are_written(self) -> None:
        for path in SKILLS:
            text = _flat(path)
            with self.subTest(path=path.name):
                self.assertIn("**Gate ordering.** Everything that can still move the commit to be tagged lands before step 7 writes the section", text)
                self.assertIn("re-running steps 2 to 7 over the new range", text)


if __name__ == "__main__":
    unittest.main()
