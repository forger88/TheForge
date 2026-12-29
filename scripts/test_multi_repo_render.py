"""Slice 2 of the multi-repo feature: what a multi render holds, and the multi-to-single switch (FR-001, FR-003, FR-009).

Renders the working tree in each mode, then updates a multi render back to single, with and without a registered companion.
"""

import json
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
import bootstrap  # noqa: E402
import forge_values  # noqa: E402

SEED_DIR = Path(".forge") / "companion"
IDENTITY_KEYS = ("primary_repo", "primary_path")


def _values_keys(path: Path) -> list[str]:
    return [line.split(":", 1)[0] for line in path.read_text().splitlines() if re.match(r"^[A-Za-z_]\w*:", line)]


@unittest.skipIf(shutil.which("copier") is None, "copier is not installed")
class MultiRepoRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        tmp = Path(cls._tmp.name)
        (tmp / "src").mkdir()
        support.snapshot_working_tree(tmp / "src")
        support.render(tmp / "src", tmp / "multi", ("repo_mode=multi",))
        cls.multi = tmp / "multi"
        # The same committed source renders again for single mode and for the update.
        support.render_again(tmp / "src", tmp / "single")
        cls.single = tmp / "single"
        cls.src = tmp / "src"

    def test_a_multi_render_holds_the_registry_the_primary_role_and_the_donated_list(self) -> None:
        self.assertEqual(json.loads((self.multi / "forge-companions.json").read_text()), {"companions": []})
        self.assertEqual(forge_values.role(self.multi), "primary")
        paths = forge_values.donated_paths(self.multi)
        self.assertGreater(len(paths), 10)
        self.assertEqual([p for p in paths if not (self.multi / p).is_file()], [], "donated paths missing from the render")

    def test_a_multi_render_holds_both_seeds_with_the_import_line(self) -> None:
        claude = (self.multi / SEED_DIR / "CLAUDE.md.seed").read_text()
        self.assertTrue(claude.startswith("# Working on {{ repo_name }}\n"))
        self.assertIn("\n@{{ primary_path }}/.forge/entrypoint.md\n", claude)
        self.assertIn(
            "`.forge/`, `.agents/skills/`, `docs/principles.md` and the feature-pipeline tailoring resolve in the primary repo "
            "at `{{ primary_path }}`, and so do these shared reference docs: ",
            claude,
        )
        self.assertIn("; every other path resolves in this repo.", claude)
        self.assertIn("`FORGE PRIMARY CHECK FAILED:`", claude)
        self.assertTrue(claude.rstrip().endswith("## This repo's own rules"))

    def test_no_shared_rule_cites_a_docs_path_absent_from_a_companion(self) -> None:
        # Guard: red if a rule or skill cites a docs path (any extension) that is not primary-resolved, donated or a companion's own product.
        claude = (self.multi / SEED_DIR / "CLAUDE.md.seed").read_text()
        sentence = next(line for line in claude.splitlines() if "shared reference docs:" in line)
        tokens = set(re.findall(r"`(docs/[\w./-]+)`", sentence))
        in_primary = {t for t in tokens if not t.endswith("/")}
        in_primary_prefixes = tuple(t for t in tokens if t.endswith("/"))
        donated = set(forge_values.donated_paths(self.multi))
        # Prefixes are deliberately coarse: everything under them is written by the companion itself.
        companion_products = ("docs/security/", "docs/requirements/", "docs/adr/", "docs/design/", "docs/decisions-log.md",
                              "docs/release-notes.md", "docs/forge-overrides.md")
        seeded = set(self._seed_targets().values())
        absent = []
        for tree in (".forge", ".agents/skills"):
            for path in sorted((self.multi / tree).rglob("*")):
                if not path.is_file() or path.is_relative_to(self.multi / SEED_DIR):
                    continue
                for cited in set(re.findall(r"(?<![\w/.-])(docs/[A-Za-z0-9_./-]*[A-Za-z0-9_-]\.[A-Za-z0-9]+)(?![\w-])", path.read_text(errors="ignore"))):
                    if "NNNN" in cited or cited in in_primary or cited.startswith(in_primary_prefixes) or cited in donated or cited in seeded:
                        continue
                    if not cited.startswith(companion_products):
                        absent.append(f"{path.relative_to(self.multi)} cites {cited}")
        self.assertEqual(absent, [])

    def test_the_companion_remedy_points_at_the_companion_and_names_the_pull_step(self) -> None:
        # Guard: red if the seed again sends every stop to the primary checkout, or either text drops the pull-or-merge step.
        claude = (self.multi / SEED_DIR / "CLAUDE.md.seed").read_text()
        guide = (self.multi / "instructing-agents.md").read_text()
        self.assertNotIn("until the primary checkout is fixed", claude)
        for text in (claude, guide):
            self.assertIn("pull or merge", text)
            self.assertIn("`donated-files` commit hook", text)
        self.assertIn("donated files differ", claude)

    def test_the_values_seed_names_a_companion_and_carries_every_key_of_the_values_file(self) -> None:
        seed = _values_keys(self.multi / SEED_DIR / "forge-values.yml.seed")
        own = _values_keys(self.multi / "forge-values.yml")
        self.assertEqual(sorted(seed), sorted([*own, *IDENTITY_KEYS]))
        self.assertIn("role: 'companion'", (self.multi / SEED_DIR / "forge-values.yml.seed").read_text())

    def test_the_values_seed_leaves_every_tracker_ref_empty_for_bootstrap_to_fill(self) -> None:
        # Guard: red if the seed again copies the primary's tracker numbers into a companion.
        seed = (self.multi / SEED_DIR / "forge-values.yml.seed").read_text()
        for key in bootstrap.REF_KEYS.values():
            self.assertIn(f"\n{key}: ''\n", seed, key)
            self.assertNotIn("{{ " + key + " }}", seed, key)

    def test_the_seeds_keep_their_placeholders_for_the_push_to_fill(self) -> None:
        for name in ("CLAUDE.md.seed", "forge-values.yml.seed"):
            self.assertIn("{{ ", (self.multi / SEED_DIR / name).read_text(), name)

    def _seed_targets(self) -> dict[str, str]:
        """Seed file name -> companion path, read from the rendered donate.py so no test restates the list."""
        code = "import json, donate; print(json.dumps(donate.SEEDS))"
        done = subprocess.run([sys.executable, "-c", code], cwd=self.multi / "scripts", capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_each_per_repo_doc_seed_equals_the_shipped_doc_byte_for_byte(self) -> None:
        # Guard: red if a docs/agents seed drifts from the shipped doc it copies, or a doc seed entry is dropped.
        docs = {name: target for name, target in self._seed_targets().items() if target.startswith("docs/agents/")}
        self.assertEqual(len(docs), 4)
        for name, target in docs.items():
            self.assertEqual((self.multi / SEED_DIR / name).read_bytes(), (self.multi / target).read_bytes(), name)

    def test_a_multi_render_holds_a_runnable_donate_script_and_a_single_render_none(self) -> None:
        self.assertTrue((self.multi / "scripts" / "donate.py").is_file())
        done = subprocess.run([sys.executable, "scripts/donate.py", "--help"], cwd=self.multi, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("init", done.stdout)
        self.assertFalse((self.single / "scripts" / "donate.py").exists())

    def test_only_a_multi_render_carries_the_companion_setup_section(self) -> None:
        heading = "## Adding a companion repository"
        self.assertIn(heading, (self.multi / "instructing-agents.md").read_text())
        self.assertIn("approves its external imports once", (self.multi / "instructing-agents.md").read_text())
        self.assertNotIn(heading, (self.single / "instructing-agents.md").read_text())

    def test_the_companion_setup_recommends_a_fine_grained_token_limited_to_the_companions(self) -> None:
        """Guard: red if the setup text stops steering the donation token to a narrow fine-grained one, or drops the no-reach-check warning."""
        text = (self.multi / "instructing-agents.md").read_text()
        section = text[text.index("## Adding a companion repository"):]
        self.assertIn("fine-grained personal access token limited to the companion repositories only", section)
        self.assertIn("Contents, Pull requests and Workflows set to read and write and nothing else", section)
        self.assertIn("nothing checks its reach", section.split("- **Register it.**")[0])

    def test_the_donate_script_is_not_on_the_donated_list(self) -> None:
        self.assertNotIn("scripts/donate.py", forge_values.donated_paths(self.multi))

    def test_the_pre_merge_script_is_donated_and_a_donation_body_passes_the_donated_checker(self) -> None:
        self.assertIn("scripts/check_review_gate_premerge.sh", forge_values.donated_paths(self.multi))
        sys.path.insert(0, str(self.multi / "scripts"))
        self.addCleanup(sys.path.remove, str(self.multi / "scripts"))
        import check_review_gate as render_checker

        fields = render_checker.load_pr_template_fields(self.multi / ".github" / "pull_request_template.md")
        known = {"Policy": "acme/primary@abc1234", "Review": render_checker.DONATION_REVIEW, "Security docs": "none matched"}
        body = "\n\n".join(f"{label}: {known.get(label, 'n/a (donation from the primary repo)')}" for label, _ in fields) + "\n"
        companion = Path(self._tmp.name) / "companion-values"
        companion.mkdir(exist_ok=True)
        (companion / "forge-values.yml").write_text("role: 'companion'\nprimary_path: '../multi'\n")
        (companion / "body.txt").write_text(body)
        (companion / "files.txt").write_text("scripts/check_review_gate.py\n")
        done = subprocess.run(
            [sys.executable, "scripts/check_review_gate.py", str(companion / "body.txt"), str(companion / "files.txt"),
             "--values-root", str(companion), "--head-ref", "forge-donation/0123456789ab"],
            cwd=self.multi, capture_output=True, text=True,
            env={**__import__("os").environ, "FORGE_PRIMARY_ROOT": str(self.multi)},
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_single_render_holds_none_of_the_multi_only_files(self) -> None:
        for path in ("forge-companions.json", ".forge/donated-files.txt", ".forge/companion"):
            self.assertFalse((self.single / path).exists(), path)
        self.assertEqual(forge_values.role(self.single), "single")

    def test_the_update_to_single_with_an_empty_registry_succeeds(self) -> None:
        project = self._project()
        result = self._update_to_single(project)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(forge_values.role(project), "single")

    def test_the_update_to_single_with_a_companion_fails_and_says_to_retire_it(self) -> None:
        project = self._project()
        (project / "forge-companions.json").write_text(json.dumps({"companions": [{"repo": "o/c", "path": "../c", "active": True}]}))
        support._git(project, "commit", "-qam", "register")
        result = self._update_to_single(project)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("retire the companions first", result.stderr + result.stdout)

    def test_registering_a_companion_is_not_an_unlogged_override_of_the_forge(self) -> None:
        project = self._project()
        script = [sys.executable, "scripts/check_forge_overrides_log.py"]
        env = support._clean_env()
        built = subprocess.run([*script, "build", str(self.multi), "--copier-yml", str(self.src / "copier.yml")], cwd=project, env=env, capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        support._git(project, "add", "-A")
        support._git(project, "commit", "-qm", "manifest")
        (project / "forge-companions.json").write_text(json.dumps({"companions": [{"repo": "o/c", "path": "../c", "active": True}]}))
        donated = project / ".forge" / "donated-files.txt"
        donated.write_text(donated.read_text() + "docs/extra.md\n")
        support._git(project, "add", "-A")
        checked = subprocess.run([*script, "check"], cwd=project, env=env, capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_dropping_a_donated_path_needs_a_log_entry_naming_it(self) -> None:
        project = self._project()
        script = [sys.executable, "scripts/check_forge_overrides_log.py"]
        env = support._clean_env()
        built = subprocess.run([*script, "build", str(self.multi), "--copier-yml", str(self.src / "copier.yml")], cwd=project, env=env, capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        support._git(project, "add", "-A")
        support._git(project, "commit", "-qm", "manifest")
        donated = project / ".forge" / "donated-files.txt"
        lines = donated.read_text().splitlines()
        dropped = next(line for line in lines if line and not line.startswith("#"))
        donated.write_text("\n".join(line for line in lines if line != dropped) + "\n")
        support._git(project, "add", "-A")
        refused = subprocess.run([*script, "check"], cwd=project, env=env, capture_output=True, text=True)
        self.assertEqual(refused.returncode, 1, refused.stderr)
        self.assertIn(f"no longer lists {dropped}", refused.stderr)
        log = project / "docs" / "forge-overrides.md"
        log.write_text(log.read_text() + f"\n### `.forge/donated-files.txt`\n\n**Changed:** dropped `{dropped}`.\n")
        support._git(project, "add", "-A")
        allowed = subprocess.run([*script, "check"], cwd=project, env=env, capture_output=True, text=True)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)

    def test_an_update_across_a_template_version_keeps_the_registered_companions(self) -> None:
        project = self._project()
        registry = json.dumps({"companions": [{"repo": "o/c", "path": "../c", "active": True}]})
        (project / "forge-companions.json").write_text(registry)
        support._git(project, "commit", "-qam", "register")
        # Copier does nothing when the template version has not moved, so the source gets a new commit first.
        newer = Path(tempfile.mkdtemp(dir=self._tmp.name))
        shutil.copytree(self.src, newer, dirs_exist_ok=True)
        support._git(newer, "commit", "-q", "--allow-empty", "-m", "next template version")
        answers = project / ".copier-answers.yml"
        answers.write_text(answers.read_text().replace(str(self.src), str(newer)))
        support._git(project, "commit", "-qam", "follow the newer source")
        result = subprocess.run(
            ["copier", "update", "--trust", "--defaults", "--vcs-ref", "HEAD"],
            cwd=project, env=support._clean_env(), capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Updating to template version", result.stdout + result.stderr)
        self.assertEqual((project / "forge-companions.json").read_text(), registry)

    def _project(self) -> Path:
        project = Path(tempfile.mkdtemp(dir=self._tmp.name))
        shutil.copytree(self.multi, project, dirs_exist_ok=True)
        support._git(project, "init", "-q")
        support._git(project, "add", "-A")
        support._git(project, "commit", "-qm", "init")
        return project

    def _update_to_single(self, project: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["copier", "update", "--trust", "--defaults", "--vcs-ref", "HEAD", "--data", "repo_mode=single"],
            cwd=project, env=support._clean_env(), capture_output=True, text=True,
        )


if __name__ == "__main__":
    unittest.main()
