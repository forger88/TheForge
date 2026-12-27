"""Guard tests for scripts/check_render_gate.py: the deletion decision and the doc-tool skip list.

Standalone, standard-library-only: python3 scripts/test_check_render_gate.py
"""

from __future__ import annotations

import atexit
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_render_gate  # noqa: E402

CONFIG_TEXT = """repos:
  - repo: local
    hooks:
      - id: other
        files: ^never$
      - id: check-render
        files: {pattern}
        always_run: false
"""
PATTERN = r"^(copier\.yml|template/.*)$"


def _clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PRE_COMMIT"))}
    env.update(extra)
    return env


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo, env=env or _clean_env(), check=True, capture_output=True,
    )


class Repo:
    def __init__(self, pattern: str = PATTERN) -> None:
        self.path = Path(tempfile.mkdtemp())
        atexit.register(shutil.rmtree, self.path, ignore_errors=True)
        _git(self.path, "init", "-q")
        self.write(".pre-commit-config.yaml", CONFIG_TEXT.format(pattern=pattern))
        self.write("template/a.txt", "a")
        self.write("template/b.txt", "b")
        self.write("docs/c.txt", "c")
        self.write("docs/d.txt", "d")
        _git(self.path, "add", "-A")
        _git(self.path, "commit", "-q", "-m", "base")

    def write(self, name: str, text: str) -> None:
        target = self.path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def stage_delete(self, name: str) -> None:
        _git(self.path, "rm", "-q", name)

    def stage_edit(self, name: str) -> None:
        self.write(name, "edited")
        _git(self.path, "add", name)

    def gone(self, env: dict[str, str] | None = None) -> list[str]:
        return check_render_gate.deleted_trigger_paths(self.path, env if env is not None else _clean_env())


class DeletionDecision(unittest.TestCase):
    def test_a_staged_deletion_of_a_trigger_path_is_gone(self) -> None:
        repo = Repo()
        repo.stage_delete("template/a.txt")
        self.assertEqual(repo.gone(), ["template/a.txt"])

    def test_a_surviving_trigger_edit_means_check_render_already_runs(self) -> None:
        repo = Repo()
        repo.stage_delete("template/a.txt")
        repo.stage_edit("template/b.txt")
        self.assertEqual(repo.gone(), [])

    def test_a_deletion_outside_the_trigger_is_ignored(self) -> None:
        repo = Repo()
        repo.stage_delete("docs/c.txt")
        self.assertEqual(repo.gone(), [])

    def test_a_rename_out_of_the_trigger_is_a_deletion(self) -> None:
        repo = Repo()
        _git(repo.path, "mv", "template/a.txt", "docs/a.txt")
        self.assertEqual(repo.gone(), ["template/a.txt"])

    def test_a_rename_into_the_trigger_counts_as_a_surviving_edit(self) -> None:
        repo = Repo()
        repo.stage_delete("template/a.txt")
        _git(repo.path, "mv", "docs/c.txt", "template/c.txt")
        self.assertEqual(repo.gone(), [])

    def test_nothing_staged_is_nothing_gone(self) -> None:
        self.assertEqual(Repo().gone(), [])

    def test_a_deletion_seen_only_through_the_hook_refs_is_gone(self) -> None:
        repo = Repo()
        repo.stage_delete("template/a.txt")
        _git(repo.path, "commit", "-q", "-m", "delete")
        env = _clean_env(PRE_COMMIT_FROM_REF="HEAD~1", PRE_COMMIT_TO_REF="HEAD")
        self.assertEqual(repo.gone(env), ["template/a.txt"])

    def test_one_hook_ref_alone_falls_back_to_the_staged_diff(self) -> None:
        for name in ("PRE_COMMIT_FROM_REF", "PRE_COMMIT_TO_REF"):
            with self.subTest(ref=name):
                repo = Repo()
                repo.stage_delete("template/a.txt")
                self.assertEqual(repo.gone(_clean_env(**{name: "HEAD"})), ["template/a.txt"])

    def test_the_decision_reads_the_configured_pattern(self) -> None:
        repo = Repo(pattern=r"^docs/.*$")
        repo.stage_delete("template/a.txt")
        self.assertEqual(repo.gone(), [])
        repo.stage_delete("docs/c.txt")
        self.assertEqual(repo.gone(), ["docs/c.txt"])

    def test_the_pattern_is_searched_not_anchored_by_the_script(self) -> None:
        repo = Repo(pattern=r"docs/")
        repo.write("x/docs/e.txt", "e")
        _git(repo.path, "add", "-A")
        _git(repo.path, "commit", "-q", "-m", "e")
        repo.stage_delete("x/docs/e.txt")
        self.assertEqual(repo.gone(), ["x/docs/e.txt"])

    def test_the_pattern_is_case_sensitive(self) -> None:
        repo = Repo(pattern=r"^docs/")
        repo.write("Docs/e.txt", "e")
        _git(repo.path, "add", "-A")
        _git(repo.path, "commit", "-q", "-m", "e")
        repo.stage_delete("Docs/e.txt")
        self.assertEqual(repo.gone(), [])

    def test_a_config_without_the_hook_is_an_error(self) -> None:
        repo = Repo()
        repo.write(".pre-commit-config.yaml", "repos: []\n")
        with self.assertRaises(ValueError):
            repo.gone()

    def test_a_config_whose_hook_has_no_trigger_is_an_error(self) -> None:
        repo = Repo()
        repo.write(".pre-commit-config.yaml", "      - id: check-render\n        always_run: true\n")
        with self.assertRaises(ValueError):
            repo.gone()

    def test_a_hook_block_stops_at_the_next_hook(self) -> None:
        """Guard: red if the block boundary is removed, so a later hook's trigger is read instead of raising."""
        repo = Repo()
        repo.write(".pre-commit-config.yaml", "      - id: check-render\n        always_run: true\n      - id: later\n        files: ^x$\n")
        with self.assertRaises(ValueError):
            repo.gone()

    def test_a_git_failure_raises_so_main_renders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".pre-commit-config.yaml").write_text(CONFIG_TEXT.format(pattern=PATTERN))
            with self.assertRaises(subprocess.CalledProcessError):
                check_render_gate.deleted_trigger_paths(Path(tmp), _clean_env(GIT_CEILING_DIRECTORIES=str(Path(tmp).parent)))

    def test_a_temporary_index_in_the_environment_is_honoured(self) -> None:
        repo = Repo()
        index = repo.path / "tmp-index"
        env = _clean_env(GIT_INDEX_FILE=str(index))
        _git(repo.path, "read-tree", "HEAD", env=env)
        _git(repo.path, "rm", "-q", "--cached", "template/a.txt", env=env)
        (repo.path / "template" / "a.txt").unlink()
        self.assertEqual(repo.gone(env), ["template/a.txt"])

    def test_the_committed_pattern_covers_what_a_render_depends_on(self) -> None:
        pattern = check_render_gate.trigger_pattern((ROOT / ".pre-commit-config.yaml").read_text())
        for path in ("template/scripts/x.py", "copier.yml", ".pre-commit-config.yaml", "scripts/check-render.sh", "scripts/check_render_gate.py"):
            self.assertTrue(pattern.search(path), path)
        for path in ("docs/adr/0001-x.md", "scripts/markers.py"):
            self.assertFalse(pattern.search(path), path)


class MainEntryPoint(unittest.TestCase):
    """`main` repointed at a throwaway repo and a stub render, so nothing real renders."""

    def _run(self, argv: list[str], root: Path, env: dict[str, str] | None = None) -> tuple[int, str, Path]:
        marker = root / "rendered.marker"
        stub = root / "stub-render.sh"
        stub.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 7\n")
        stub.chmod(0o755)
        out = io.StringIO()
        with mock.patch.object(check_render_gate, "ROOT", root), mock.patch.object(check_render_gate, "RENDER", stub), \
                mock.patch.dict(os.environ, env if env is not None else _clean_env(), clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = check_render_gate.main(argv)
        return code, out.getvalue(), marker

    def test_a_gone_trigger_path_renders_and_returns_the_renders_exit_code(self) -> None:
        repo = Repo()
        repo.stage_delete("template/a.txt")
        code, output, marker = self._run(["deletions"], repo.path)
        self.assertEqual(code, 7)
        self.assertTrue(marker.exists())
        self.assertIn("template/a.txt is gone", output)

    def test_nothing_gone_does_not_render(self) -> None:
        repo = Repo()
        code, _output, marker = self._run(["deletions"], repo.path)
        self.assertEqual(code, 0)
        self.assertFalse(marker.exists())

    def test_a_config_without_the_hook_exits_one_without_rendering(self) -> None:
        repo = Repo()
        repo.write(".pre-commit-config.yaml", "repos: []\n")
        code, output, marker = self._run(["deletions"], repo.path)
        self.assertEqual(code, 1)
        self.assertFalse(marker.exists())
        self.assertIn("check_render_gate:", output)

    def test_an_unreadable_diff_renders(self) -> None:
        root = Path(tempfile.mkdtemp())
        atexit.register(shutil.rmtree, root, ignore_errors=True)
        (root / ".pre-commit-config.yaml").write_text(CONFIG_TEXT.format(pattern=PATTERN))
        code, output, marker = self._run(["deletions"], root, _clean_env(GIT_CEILING_DIRECTORIES=str(root.parent)))
        self.assertEqual(code, 7)
        self.assertTrue(marker.exists())
        self.assertIn("cannot read the diff", output)

    def test_an_unreadable_config_renders(self) -> None:
        root = Path(tempfile.mkdtemp())
        atexit.register(shutil.rmtree, root, ignore_errors=True)
        code, output, marker = self._run(["deletions"], root)
        self.assertEqual(code, 7)
        self.assertTrue(marker.exists())
        self.assertIn("cannot read the diff", output)

    def test_missing_doc_tools_prints_one_name_per_line(self) -> None:
        root = Path(tempfile.mkdtemp())
        atexit.register(shutil.rmtree, root, ignore_errors=True)
        with mock.patch.object(check_render_gate, "missing_doc_tools", return_value=["d2", "weasyprint"]):
            code, output, _marker = self._run(["missing-doc-tools", str(root)], root)
        self.assertEqual((code, output), (0, "d2\nweasyprint\n"))

    def test_any_other_argument_list_is_a_usage_error(self) -> None:
        root = Path(tempfile.mkdtemp())
        atexit.register(shutil.rmtree, root, ignore_errors=True)
        for argv in ([], ["bogus"], ["missing-doc-tools"], ["bogus", "x"], ["missing-doc-tools", "a", "b"]):
            with self.subTest(argv=argv):
                code, output, _marker = self._run(argv, root)
                self.assertEqual(code, 2)
                self.assertIn("usage:", output)

    def test_running_the_script_exits_with_main_status(self) -> None:
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_render_gate.py")], capture_output=True, text=True, env=_clean_env())
        self.assertEqual(done.returncode, 2)


class MissingDocTools(unittest.TestCase):
    def _which(self, present: set[str]):
        return lambda name: f"/bin/{name}" if name in present else None

    def _manifest(self, tmp: str, commands: list[str]) -> Path:
        root = Path(tmp)
        (root / "docs" / "tools").mkdir(parents=True)
        toolchain = {c: {"command": c, "version": "1"} for c in commands}
        toolchain["font"] = {"family": "x"}
        (root / "docs" / "tools" / "document-build.json").write_text(json.dumps({"toolchain": toolchain}))
        return root

    def test_all_present_lists_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._manifest(tmp, ["pandoc", "d2"])
            self.assertEqual(check_render_gate.missing_doc_tools(root, self._which({"pandoc", "d2", "fc-match"})), [])

    def test_one_absent_command_is_named(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._manifest(tmp, ["pandoc", "d2"])
            self.assertEqual(check_render_gate.missing_doc_tools(root, self._which({"pandoc", "fc-match"})), ["d2"])

    def test_a_manifest_command_is_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._manifest(tmp, ["pandoc", "weasyprint"])
            self.assertEqual(check_render_gate.missing_doc_tools(root, self._which({"pandoc", "fc-match"})), ["weasyprint"])

    def test_fc_match_is_checked_even_with_a_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._manifest(tmp, ["pandoc", "d2"])
            self.assertEqual(check_render_gate.missing_doc_tools(root, self._which({"pandoc", "d2"})), ["fc-match"])

    def test_a_non_dict_toolchain_entry_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._manifest(tmp, ["pandoc"])
            path = root / "docs" / "tools" / "document-build.json"
            data = json.loads(path.read_text())
            data["toolchain"]["note"] = "the command to run"
            path.write_text(json.dumps(data))
            self.assertEqual(check_render_gate.missing_doc_tools(root, self._which({"pandoc", "fc-match"})), [])

    def test_no_manifest_falls_back_to_pandoc_and_d2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(check_render_gate.missing_doc_tools(Path(tmp), self._which({"fc-match"})), ["pandoc", "d2"])


if __name__ == "__main__":
    sys.exit(unittest.main())
