"""Guard test: the `ci_mode` answer drives the workflow set, the donated list and the CI rule text together.

`local` leaves out the four manual-dispatch check workflows and keeps `review-gate-check.yml`; `actions` (the default)
renders all five. A `local` render's rules name the dependency audit as a local full-suite step and carry no scheduled-pass text.

Standalone: python3 scripts/test_ci_mode_answer.py
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import forge_values
import test_single_mode_render_unchanged as support

DISPATCHED = ("tests.yml", "lint.yml", "documentation.yml", "dependency-audit.yml")
KEPT = "review-gate-check.yml"
WORKFLOWS = Path(".github") / "workflows"
CI_RULES = Path(".forge") / "ci-and-checks.md"
WATCH_SKILL = Path(".agents") / "skills" / "watch-main-ci" / "SKILL.md"
SCHEDULED_PASS_TEXT = (
    "The scheduled full pass.",
    "When the owner's scheduled full-pass routine fires real CI workflows",
    "Re-check the dispatched-workflow list in",
)


def _names(project: Path) -> set[str]:
    return {p.name for p in (project / WORKFLOWS).iterdir()}


@unittest.skipIf(shutil.which("copier") is None, "copier is not installed")
class CiModeRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        tmp = Path(cls._tmp.name)
        (tmp / "src").mkdir()
        support.snapshot_working_tree(tmp / "src")
        support.render(tmp / "src", tmp / "default")
        cls.src = tmp / "src"
        cls.default = tmp / "default"
        support.render_again(cls.src, tmp / "actions", ("ci_mode=actions",))
        cls.actions = tmp / "actions"
        support.render_again(cls.src, tmp / "local", ("ci_mode=local",))
        cls.local = tmp / "local"
        support.render_again(cls.src, tmp / "local-multi", ("ci_mode=local", "repo_mode=multi"))
        cls.local_multi = tmp / "local-multi"
        support.render_again(cls.src, tmp / "actions-multi", ("repo_mode=multi",))
        cls.actions_multi = tmp / "actions-multi"

    def test_a_local_render_has_no_dispatched_workflow_and_keeps_the_pull_request_check(self) -> None:
        names = _names(self.local)
        self.assertEqual([n for n in DISPATCHED if n in names], [])
        self.assertIn(KEPT, names)

    def test_the_default_and_an_explicit_actions_render_have_all_five_workflows(self) -> None:
        for project in (self.default, self.actions):
            with self.subTest(project=project.name):
                self.assertEqual(_names(project), {*DISPATCHED, KEPT})

    def test_a_local_multi_render_withdraws_both_dropped_workflows_and_keeps_the_pull_request_check(self) -> None:
        donated = forge_values.donated_paths(self.local_multi)
        withdrawn = forge_values.withdrawn_paths(self.local_multi)
        self.assertEqual(sorted(withdrawn), [".github/workflows/lint.yml", ".github/workflows/tests.yml"])
        self.assertIn(f".github/workflows/{KEPT}", donated)
        self.assertEqual([p for p in donated if not (self.local_multi / p).is_file()], [])
        self.assertEqual([p for p in withdrawn if (self.local_multi / p).exists()], [])

    def test_an_actions_multi_render_still_donates_both_workflows_and_withdraws_nothing(self) -> None:
        donated = forge_values.donated_paths(self.actions_multi)
        self.assertIn(".github/workflows/lint.yml", donated)
        self.assertIn(".github/workflows/tests.yml", donated)
        self.assertEqual(forge_values.withdrawn_paths(self.actions_multi), [])

    def test_every_conditional_entry_is_withdrawn_exactly_when_it_is_not_donated(self) -> None:
        """Keeps each conditional entry's `else` branch: a path donated in one mode is, in the other, withdrawn or still held by the primary (so never withdrawn)."""
        local = forge_values.donated_paths(self.local_multi), forge_values.withdrawn_paths(self.local_multi)
        actions = forge_values.donated_paths(self.actions_multi), forge_values.withdrawn_paths(self.actions_multi)
        for donated, withdrawn in (local, actions):
            self.assertEqual(set(donated) & set(withdrawn), set())
        for here, there, there_root in ((local, actions, self.actions_multi), (actions, local, self.local_multi)):
            for path in (set(here[0]) | set(here[1])) - (set(there[0]) | set(there[1])):
                self.assertTrue((there_root / path).is_file(), f"{path} is neither donated nor withdrawn in the other mode, and the primary does not hold it there")

    def test_the_local_audit_step_hook_renders_only_in_local_mode(self) -> None:
        config = Path(".pre-commit-config.yaml")
        self.assertIn("id: local-audit-step", (self.local / config).read_text())
        hook = (self.local / config).read_text().split("id: local-audit-step", 1)[1].split("- id:", 1)[0]
        self.assertIn("always_run: true", hook)
        self.assertNotIn("local-audit-step", (self.actions / config).read_text())
        self.assertNotIn("local-audit-step", (self.default / config).read_text())

    def test_a_local_multi_render_donates_the_audit_step_script_and_an_actions_one_does_not(self) -> None:
        script = "scripts/check_local_audit_step.py"
        local = (self.local_multi / ".forge" / "donated-files.txt").read_text().splitlines()
        actions = (self.actions_multi / ".forge" / "donated-files.txt").read_text().splitlines()
        self.assertIn(script, local)
        self.assertNotIn(script, actions)

    def test_the_local_skill_names_the_audit_step_and_the_actions_skill_does_not(self) -> None:
        self.assertIn("`dependency-audit: omitted", (self.local / WATCH_SKILL).read_text())
        self.assertNotIn("dependency-audit: omitted", (self.actions / WATCH_SKILL).read_text())

    def test_the_local_rules_name_the_dependency_audit_and_carry_no_scheduled_pass_text(self) -> None:
        rules = (self.local / CI_RULES).read_text()
        self.assertIn("dependency audit", rules)
        self.assertIn("`ci_mode` answer is `local`", rules)
        skill = (self.local / WATCH_SKILL).read_text()
        for needle in SCHEDULED_PASS_TEXT:
            with self.subTest(needle=needle):
                self.assertNotIn(needle, rules + skill)
        self.assertNotIn("| Scheduled CI dispatch |", skill)

    def test_the_actions_rules_keep_the_scheduled_pass_text(self) -> None:
        rules = (self.actions / CI_RULES).read_text()
        skill = (self.actions / WATCH_SKILL).read_text()
        self.assertIn("The scheduled full pass.", rules)
        self.assertIn("## Reading the scheduled CI pass\n\nWhen the owner's scheduled full-pass routine", skill)
        self.assertIn("| Scheduled CI dispatch |", skill)
        self.assertIn("When the owner's scheduled full-pass routine fires real CI workflows", skill)
        self.assertNotIn("`ci_mode` answer is `local`", rules + skill)

    # (file, text only a local render carries, text only an actions render carries): one row per mode-dependent condition.
    MODE_TEXT = (
        (WATCH_SKILL, "| none: this project runs no scheduled CI pass", "| every check workflow under `.github/workflows/`; list them"),
        (WATCH_SKILL, "This repo runs no scheduled CI pass (its `ci_mode` answer is `local`)", "**Dispatching the real workflows is always the preferred signal.**"),
        (WATCH_SKILL, "run only Routine 1; this project then has no full-suite signal at all", "run only Routine 1 and the scheduled CI pass."),
        (WATCH_SKILL, "(twice daily by default), skipping", "interleaved with the dispatched-CI cadence"),
        (WATCH_SKILL, "Treat it like a dispatched-CI failure: find", 'Treat it like a dispatched-CI failure, using "Reading the scheduled CI pass" below'),
        (WATCH_SKILL, "so there is nothing to read; Routine 2's evidence comment", "**When a real CI run is available**"),
        (CI_RULES, "The one exception that remains belongs to the Main Health thread alone", "Two exceptions belong to the Main Health thread alone"),
        (CI_RULES, "is this project's only full-suite signal, not a stand-in for one", "is this project's own local stand-in for it"),
        (CI_RULES, "When the script's name or publish switch differs", "When the stand-in's name or publish switch differs"),
        (Path(".forge") / "feature-pipeline.md", "the project's only full-suite run", "the project's local stand-in for the gap between scheduled CI passes"),
        (Path("docs") / "development" / "documentation-build.md", "so there is no documentation workflow", "`.github/workflows/documentation.yml` runs the same build in CI"),
        (Path("scripts") / "project_init_checklist.md", "**The only workflow is `review-gate-check.yml`.**", "**Check workflows are manual-dispatch only.**"),
    )

    def test_every_mode_dependent_text_follows_the_answer(self) -> None:
        for relative, local_text, actions_text in self.MODE_TEXT:
            with self.subTest(file=str(relative), local=local_text[:40]):
                local, actions = (self.local / relative).read_text(), (self.actions / relative).read_text()
                self.assertIn(local_text, local)
                self.assertNotIn(local_text, actions)
                self.assertIn(actions_text, actions)
                self.assertNotIn(actions_text, local)

    def test_the_scheduled_ci_dispatch_row_exists_only_in_actions_mode(self) -> None:
        row = "| Scheduled CI dispatch |"
        self.assertIn(row, (self.actions / WATCH_SKILL).read_text())
        self.assertNotIn(row, (self.local / WATCH_SKILL).read_text())

    def test_no_render_breaks_a_markdown_table_with_a_blank_line_between_rows(self) -> None:
        for project in (self.local, self.actions):
            for path in sorted(project.rglob("*.md")):
                lines = path.read_text().splitlines()
                for index in range(1, len(lines) - 1):
                    if lines[index] == "" and lines[index - 1].startswith("|") and lines[index + 1].startswith("|"):
                        # Two tables may stand a line apart on purpose; a header separator row marks the second one.
                        if not lines[index + 2 : index + 3] or not set(lines[index + 2]) <= set("|-: "):
                            self.fail(f"{project.name}/{path.relative_to(project)}:{index + 1} splits a table")

    def test_an_update_to_local_deletes_the_four_workflows_and_keeps_the_pull_request_check(self) -> None:
        project = Path(tempfile.mkdtemp(dir=self._tmp.name))
        shutil.copytree(self.actions, project, dirs_exist_ok=True)
        for args in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "init")):
            support._git(project, *args)
        result = subprocess.run(
            ["copier", "update", "--trust", "--defaults", "--skip-tasks", "--vcs-ref", "HEAD", "--data", "ci_mode=local"],
            cwd=project, env=support._clean_env(), capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        names = _names(project)
        self.assertEqual([n for n in DISPATCHED if n in names], [])
        self.assertIn(KEPT, names)


if __name__ == "__main__":
    unittest.main()
