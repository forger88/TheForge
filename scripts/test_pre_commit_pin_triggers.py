"""Guards that an edit to a file a root or template test pins fires a hook that runs that test.

A pinned file no hook triggers on is edited with no test run, so a deleted pinned sentence or a
weakened check passes pre-commit. Run standalone: python3 scripts/test_pre_commit_pin_triggers.py
"""

import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _trigger(hook_id: str) -> re.Pattern[str]:
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    hooks = [h for repo in config["repos"] for h in repo["hooks"] if h["id"] == hook_id]
    assert len(hooks) == 1, hook_id
    return re.compile(hooks[0]["files"])


class RootCopiesMatchTheTemplateTheirTestsRun(unittest.TestCase):
    """The template tests import the template copy, so the root copy is tested only while it is identical."""

    def test_each_root_script_is_byte_identical_to_its_template_copy(self) -> None:
        for name in ("check_known_issues.py", "release_internal_count.py"):
            with self.subTest(script=name):
                self.assertEqual((ROOT / "scripts" / name).read_bytes(), (ROOT / "template" / "scripts" / name).read_bytes())


class PinnedFilesFireTheirTests(unittest.TestCase):
    def test_each_implement_with_merge_skill_fires_the_root_guard_tests(self) -> None:
        # scripts/test_release_thread_reminders.py pins both copies.
        trigger = _trigger("guard-script-tests")
        for path in (
            ".agents/skills/implement-with-merge/SKILL.md",
            "template/.agents/skills/implement-with-merge/SKILL.md",
        ):
            with self.subTest(path=path):
                self.assertRegex(path, trigger)

    def test_the_root_known_issues_and_internal_count_scripts_fire_the_template_tests(self) -> None:
        # Their only tests are template/scripts/test_check_known_issues.py and test_release_internal_count.py.
        trigger = _trigger("template-scripts-tests")
        for path in ("scripts/check_known_issues.py", "scripts/release_internal_count.py"):
            with self.subTest(path=path):
                self.assertRegex(path, trigger)

    def test_a_template_only_edit_to_the_known_issues_and_internal_count_scripts_fires_the_identity_test(self) -> None:
        # The identity test above lives in scripts/ and runs only under `guard-script-tests`.
        trigger = _trigger("guard-script-tests")
        for path in ("template/scripts/check_known_issues.py", "template/scripts/release_internal_count.py"):
            with self.subTest(path=path):
                self.assertRegex(path, trigger)

    def test_each_multi_repo_feature_file_fires_both_guard_test_hooks(self) -> None:
        # test_donate, test_session_start_hook and scripts/test_multi_repo_* pin these; a name that is a Jinja conditional
        # does not end in `.py` or `.sh`, so the extension patterns alone never match it.
        paths = (
            "template/scripts/{% if repo_mode == 'multi' %}donate.py{% endif %}",
            "template/.claude/hooks/session-start.sh",
            "template/.forge/{% if repo_mode == 'multi' %}companion{% endif %}/CLAUDE.md.seed",
            "template/.forge/{% if repo_mode == 'multi' %}companion{% endif %}/forge-values.yml.seed",
            "template/.forge/{% if repo_mode == 'multi' %}companion{% endif %}/lessons.md.seed",
            "template/.forge/{% if repo_mode == 'multi' %}companion{% endif %}/operational-constants.md.seed",
            "template/.forge/{% if repo_mode == 'multi' %}companion{% endif %}/testing-tools.md.seed",
            "template/.forge/{% if repo_mode == 'multi' %}companion{% endif %}/requirement-coverage.md.seed",
            "template/.forge/{% if repo_mode == 'multi' %}donated-files.txt{% endif %}.jinja",
            "template/{% if repo_mode == 'multi' %}forge-companions.json{% endif %}",
            "template/.github/workflows/tests.yml.jinja",
            "template/.github/workflows/lint.yml",
            "template/.github/workflows/documentation.yml",
            "template/.github/workflows/dependency-audit.yml",
            "template/.github/pull_request_template.md.jinja",
            "template/scripts/check_module_size.py.jinja",
            "template/.forge/review-gate.md",
            "template/instructing-agents.md.jinja",
        )
        for hook_id in ("guard-script-tests", "template-scripts-tests"):
            for path in paths:
                with self.subTest(hook=hook_id, path=path):
                    self.assertRegex(path, _trigger(hook_id))

    def test_each_shared_reference_doc_template_fires_the_root_guard_tests(self) -> None:
        # test_multi_mode_pointers and test_multi_repo_render pin these docs, whose names match no other pattern.
        for path in (
            "template/docs/agents/triage-labels.md.jinja",
            "template/docs/agents/issue-tracker.md.jinja",
            "template/docs/agents/coordinator-core-snippet.md.jinja",
            "template/docs/agents/build-thread-setup.md.jinja",
            "template/docs/agents/domain.md",
            "template/docs/development/documentation-build.md.jinja",
        ):
            with self.subTest(path=path):
                self.assertRegex(path, _trigger("guard-script-tests"))

    def test_the_triggers_are_not_catch_alls(self) -> None:
        self.assertNotRegex(".agents/skills/other-skill/SKILL.md", _trigger("guard-script-tests"))
        self.assertNotRegex("scripts/check_other.py", _trigger("template-scripts-tests"))


class TemplateScriptsTestsRunScoped(unittest.TestCase):
    """The template hook runs only the tests naming a changed script, widening to the full suite on anything unmapped."""

    @staticmethod
    def _hook() -> dict[str, object]:
        config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
        return next(h for repo in config["repos"] for h in repo["hooks"] if h["id"] == "template-scripts-tests")

    def test_the_entry_runs_the_template_selector_on_the_template_scripts(self) -> None:
        entry = str(self._hook()["entry"])
        self.assertTrue(entry.startswith("python3 template/scripts/select_guard_tests.py -s template/scripts "), entry)
        self.assertTrue(entry.endswith(" --"), entry)

    def test_the_hook_receives_the_staged_files_serially(self) -> None:
        self.assertIs(self._hook()["pass_filenames"], True)
        self.assertIs(self._hook()["require_serial"], True)

    def test_the_selector_and_the_hook_wiring_fire_the_hook(self) -> None:
        trigger = _trigger("template-scripts-tests")
        for path in (".pre-commit-config.yaml", "template/scripts/select_guard_tests.py"):
            with self.subTest(path=path):
                self.assertRegex(path, trigger)


if __name__ == "__main__":
    unittest.main()
