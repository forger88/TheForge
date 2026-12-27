"""Slice 3 of the multi-repo feature: what a companion repo can run from the donated files alone (FR-007, FR-008, FR-009).

Renders a multi project for two different repos, checks that every donated file is byte-identical across them, and builds
a companion from the donated files to check that every ungated hook's script is among them (open item 2 of the design).
"""

import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import test_single_mode_render_unchanged as support

REPO = support.REPO
sys.path.insert(0, str(REPO / "template" / "scripts"))
import check_forge_entrypoint  # noqa: E402
import forge_values  # noqa: E402

# The hooks whose scripts only the primary repo holds; a companion skips each through `primary-only`.
PRIMARY_ONLY_HOOKS = {
    "coordinator-core",
    "coordinator-core-rotated",
    "one-sentence-per-line",
    "forge-overrides-log",
    "skills-lock",
    "guard-script-tests",
}
OTHER_REPO = (
    "repo_owner=other-own",
    "repo_name=other-repo",
    "post_merge_review_tracker=9",
    "deferred_ideas_epic=8",
    "hanging_epic=7",
    "arch_findings_epic=6",
    "local_full_suite_evidence_tracker=5",
    "setup_command=make other-setup",
    "test_command=make other-test",
    "lint_command=make other-lint",
    "coverage_floor=61",
    "max_module_lines=777",
    "max_function_code_lines=77",
    "local_full_suite_script=scripts/other-lfs.sh",
    "local_full_suite_publish_var=OTHER_PUBLISH",
)
HOOK_ID = re.compile(r"^      - id: (\S+)$", re.M)
SCRIPT = re.compile(r"python3 (scripts/\S+?)(?:\s|$)")


def hooks(config: str) -> dict[str, str]:
    """Hook id -> its entry line, from the rendered pre-commit config."""
    found: dict[str, str] = {}
    starts = list(HOOK_ID.finditer(config))
    for index, start in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(config)
        entry = re.search(r"^        entry: (.*)$", config[start.end():end], re.M)
        found[start.group(1)] = entry.group(1).strip() if entry else ""
    return found


@unittest.skipIf(shutil.which("copier") is None, "copier is not installed")
class CompanionFromDonatedFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        tmp = Path(cls._tmp.name)
        (tmp / "src").mkdir()
        support.snapshot_working_tree(tmp / "src")
        support.render(tmp / "src", tmp / "primary", ("repo_mode=multi",))
        support.render_again(tmp / "src", tmp / "other", ("repo_mode=multi", *OTHER_REPO))
        support.render_again(tmp / "src", tmp / "single")
        cls.primary, cls.other, cls.single = tmp / "primary", tmp / "other", tmp / "single"
        cls.donated = forge_values.donated_paths(cls.primary)
        cls.tmp = tmp

    def test_every_donated_file_renders_byte_identically_for_every_repo(self) -> None:
        differing = [p for p in self.donated if (self.primary / p).read_bytes() != (self.other / p).read_bytes()]
        self.assertEqual(differing, [], "a donated file that renders a per-repo value cannot be byte-identical in a companion")

    def test_the_per_repo_values_still_differ_in_the_values_files(self) -> None:
        self.assertNotEqual(
            forge_values.read_values(self.primary)["max_module_lines"], forge_values.read_values(self.other)["max_module_lines"]
        )

    def test_every_ungated_hook_runs_a_donated_script_and_the_gated_ones_are_exactly_the_primary_only_set(self) -> None:
        found = hooks((self.primary / ".pre-commit-config.yaml").read_text())
        gated = {name for name, entry in found.items() if entry.startswith("python3 scripts/forge_values.py primary-only ")}
        self.assertEqual(gated, PRIMARY_ONLY_HOOKS)
        for name, entry in found.items():
            command = entry.removeprefix("python3 scripts/forge_values.py primary-only ")
            scripts = SCRIPT.findall(command) or ([command] if command.startswith("scripts/") else [])
            if not scripts:
                self.assertEqual(command, '"true"', f"{name}: unrecognised entry {entry!r}")
            for script in scripts:
                if name in gated:
                    self.assertNotIn(script, self.donated, f"{name}: a gated hook's script is donated, so it needs no gate")
                else:
                    self.assertIn(script, self.donated, f"{name}: a companion could not run {script}")

    def test_the_donated_files_hook_is_always_run_and_offline(self) -> None:
        config = (self.primary / ".pre-commit-config.yaml").read_text()
        block = config.split("- id: donated-files", 1)[1].split("- id:", 1)[0]
        self.assertIn("entry: python3 scripts/check_donated_files.py\n", block)
        self.assertIn("always_run: true", block)
        self.assertNotIn("--session-start", block)

    def test_a_single_render_holds_none_of_the_companion_machinery_in_its_hooks_or_workflow(self) -> None:
        config = (self.single / ".pre-commit-config.yaml").read_text()
        self.assertNotIn("primary-only", config)
        self.assertNotIn("donated-files", config)
        self.assertNotIn("forge_values.py get", (self.single / ".github/workflows/tests.yml").read_text())

    def test_the_donated_workflow_and_guard_read_per_repo_values_from_the_values_file(self) -> None:
        workflow = (self.primary / ".github/workflows/tests.yml").read_text()
        self.assertIn("""run: 'cmd=$(python3 scripts/forge_values.py get setup_command) && bash -c "$cmd"'""", workflow)
        self.assertIn("""run: 'cmd=$(python3 scripts/forge_values.py get test_command) && bash -c "$cmd"'""", workflow)
        self.assertNotIn("make setup-x", workflow)

    def test_the_donated_test_step_runs_the_repos_own_command_and_fails_when_it_has_none(self) -> None:
        step = re.search(r"^        run: '(cmd=\$\(python3 scripts/forge_values.py get test_command\) && bash -c \"\$cmd\")'$", (self.primary / ".github/workflows/tests.yml").read_text(), re.M)
        self.assertIsNotNone(step)
        has = self._companion("role: 'companion'\ntest_command: 'echo suite-ran'\n")
        ran = self._run(has, "bash", "-eo", "pipefail", "-c", step.group(1))
        self.assertEqual((ran.returncode, ran.stdout.strip()), (0, "suite-ran"), ran.stderr)
        for values in ("role: 'companion'\n", "role: 'companion'\ntest_command: ''\n"):
            ran = self._run(self._companion(values), "bash", "-eo", "pipefail", "-c", step.group(1))
            self.assertNotEqual(ran.returncode, 0, values)

    def _companion(self, values: str) -> Path:
        base = self.tmp / f"cmp-{len(list(self.tmp.glob('cmp-*')))}"
        base.mkdir()
        companion = base / "companion"
        for path in self.donated:
            (companion / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.primary / path, companion / path)
        (companion / "forge-values.yml").write_text(values)
        support._git(companion, "init", "-q")
        return companion

    def _run(self, companion: Path, *args: str) -> subprocess.CompletedProcess[str]:
        env = {**support._clean_env(), "FORGE_PRIMARY_ROOT": str(self.primary)}
        return subprocess.run(args, cwd=companion, env=env, capture_output=True, text=True)

    def _seeded_companion(self) -> Path:
        """A companion built the way `donate.py init` builds one: the real seeds filled with the primary's values."""
        spec = importlib.util.spec_from_file_location("seeded_donate", self.primary / "scripts" / "donate.py")
        assert spec and spec.loader
        donate = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = donate
        self.addCleanup(sys.modules.pop, spec.name)
        spec.loader.exec_module(donate)
        values = {**forge_values.read_values(self.primary), "repo_owner": "acme-own", "repo_name": "comp", "primary_repo": "acme-own/acme-repo", "primary_path": "../primary"}
        companion = self.tmp / "seeded-companion"
        if not (self.primary / ".git").exists():
            for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "primary")):
                support._git(self.primary, *args)
        sha = support._git(self.primary, "rev-parse", "HEAD").strip()
        for target, text in donate.seed_texts(self.primary, values, sha).items():
            (companion / target).parent.mkdir(parents=True, exist_ok=True)
            (companion / target).write_text(text, encoding="utf-8")
        return companion

    def test_a_companion_built_from_the_real_seeds_passes_its_own_entrypoint_guard(self) -> None:
        self.assertEqual(check_forge_entrypoint.problems(self._seeded_companion(), False), [])

    def test_a_companion_reads_its_own_caps_from_its_values_file(self) -> None:
        companion = self._companion("role: 'companion'\nmax_module_lines: '321'\nmax_function_code_lines: '32'\n")
        result = self._run(companion, sys.executable, "-c", "import sys; sys.path.insert(0, 'scripts'); import check_module_size as c; print(c.MAX_MODULE_LINES, c.MAX_FUNCTION_CODE_LINES)")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "321 32"), result.stderr)

    def test_the_primary_guard_reads_the_primarys_own_caps(self) -> None:
        result = subprocess.run(
            [sys.executable, "-c", "import sys; sys.path.insert(0, 'scripts'); import check_module_size as c; print(c.MAX_MODULE_LINES)"],
            cwd=self.primary, env=support._clean_env(), capture_output=True, text=True,
        )
        self.assertEqual(result.stdout.strip(), "1234", result.stderr)

    def test_a_companion_skips_a_gated_hook_whose_script_it_does_not_hold(self) -> None:
        companion = self._companion("role: 'companion'\n")
        self.assertFalse((companion / "scripts" / "check_skills_lock.py").exists())
        skipped = self._run(companion, sys.executable, "scripts/forge_values.py", "primary-only", "python3", "scripts/check_skills_lock.py")
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        run_anyway = self._run(companion, "python3", "scripts/check_skills_lock.py")
        self.assertNotEqual(run_anyway.returncode, 0)

    def test_a_companion_whose_primary_has_another_origin_stops_at_the_donated_files_hook(self) -> None:
        companion = self._companion("role: 'companion'\nprimary_repo: 'acme-own/acme-repo'\nprimary_path: '../primary'\n")
        primary = self.tmp / "git-primary"
        shutil.copytree(self.primary, primary)
        support._git(primary, "init", "-q")
        support._git(primary, "remote", "add", "origin", "https://github.com/someone/else.git")
        env = {**support._clean_env(), "FORGE_PRIMARY_ROOT": str(primary)}
        result = subprocess.run([sys.executable, "scripts/check_donated_files.py"], cwd=companion, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("FORGE PRIMARY CHECK FAILED:"), result.stdout)
        self.assertIn("not the registered primary acme-own/acme-repo", result.stdout)


if __name__ == "__main__":
    unittest.main()
