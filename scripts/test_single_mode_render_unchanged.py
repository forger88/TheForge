"""A single-mode render is unchanged by the value mechanism (invariant I1, ADR-0018).

Renders the working tree and the merge base with the same answers and diffs the two renders. A change to
the mechanism may differ only in the files slice 1 added, deleted or had to change; any other change may
differ only in the rendered files its own template edits explain.
"""

import filecmp
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from _git_subprocess import clean_git_env

REPO = Path(__file__).resolve().parent.parent
ANSWERS = [
    "project_name=Acme",
    "repo_owner=acme-own",
    "repo_name=acme-repo",
    "post_merge_review_tracker=4711",
    "deferred_ideas_epic=4712",
    "hanging_epic=4713",
    "arch_findings_epic=4714",
    "local_full_suite_evidence_tracker=4715",
    "setup_command=make setup-x",
    "test_command=make test-x",
    "lint_command=make lint-x",
    "coverage_floor=87",
    "max_module_lines=1234",
    "max_function_code_lines=234",
    "local_full_suite_script=scripts/lfs-x.sh",
    "local_full_suite_publish_var=LFS_X_PUBLISH",
]
# Added by slice 1, or removed by it as dead; nothing else may differ in a single-mode render.
ALLOWED_ONLY_IN_NEW = {"forge-values.yml", "scripts/forge_values.py"}
ALLOWED_ONLY_IN_BASE = {".agents/skills/coordinator/repo-facts.md"}
# The value macro, which every shared file calls; a change to it is held to the strict form below.
# `copier.yml` and the values-file template are not in it: they explain no single-mode rendered file.
MECHANISM = {"template/.forge/_macros.jinja"}
# Shipped files slice 1 itself had to change: the two guard tests that read a rule sentence now accept the
# multi-mode pointer, and the skills lock records the triage template's new hash.
ALLOWED_CHANGED = {"scripts/test_check_module_size.py", "scripts/test_coverage_floor_answer.py", "skills-lock.json"}
# The core's two marker words roll when a section it cites changes; nothing else in it may differ.
CORE = ".forge/coordinator-core.md"
MARKER_LINES = ("Mid-file check word:", "END OF COORDINATOR CORE")
# `_commit` and `_src_path` name the template the render was made from, which differ by construction; `repo_mode` is
# stored once the question is asked, and its default is the single mode being compared; `ci_mode` is stored the same way,
# and its default renders what the base did.
IGNORED_ANSWER_KEYS = ("_commit:", "_src_path:", "repo_mode:", "ci_mode:")


def _clean_env() -> dict[str, str]:
    env = clean_git_env()
    env["GITHUB_TOKEN"] = ""
    return env


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=Render", "-c", "user.email=noreply@anthropic.com", *args],
        cwd=cwd, env=_clean_env(), capture_output=True, text=True, check=True,
    )
    return result.stdout


def snapshot_working_tree(dest: Path) -> None:
    """Copies the tracked and untracked-but-not-ignored files, as they are on disk, into `dest`."""
    names = _git(REPO, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    for name in filter(None, names):
        src = REPO / name
        if src.is_file() and not src.is_symlink():
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / name)


def snapshot_ref(ref: str, dest: Path) -> None:
    archive = subprocess.run(["git", "archive", ref], cwd=REPO, env=_clean_env(), capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(dest)], input=archive.stdout, check=True)


def render(source: Path, dest: Path, extra: tuple[str, ...] = ()) -> None:
    """Copier renders from a committed repo, so commit the snapshot first."""
    _git(source, "init", "-q")
    _git(source, "add", "-A")
    _git(source, "commit", "-q", "-m", "snapshot")
    render_again(source, dest, extra)


def render_again(source: Path, dest: Path, extra: tuple[str, ...] = ()) -> None:
    """Renders a source that `render` already committed, for a second mode."""
    args = ["copier", "copy", "--trust", "--defaults", "--skip-tasks", "--vcs-ref", "HEAD"]
    for answer in (*ANSWERS, *extra):
        args += ["-d", answer]
    subprocess.run([*args, str(source), str(dest)], env=_clean_env(), capture_output=True, text=True, check=True)


def merge_base(repo: Path = REPO) -> str | None:
    """The commit the working tree is compared with: `origin/main` itself while it is being merged in (the
    merge commit's pre-commit run, where HEAD is still the old tip), else the merge base of HEAD and it."""
    try:
        target = _git(repo, "rev-parse", "origin/main").strip()
        merging = subprocess.run(
            ["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=repo, env=_clean_env(), capture_output=True, text=True,
        ).stdout.strip()
        if merging == target:
            return target
        return _git(repo, "merge-base", "HEAD", "origin/main").strip()
    except subprocess.CalledProcessError:
        return None


def _files(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts}


def _without_marker_lines(path: Path) -> list[str]:
    return [line for line in path.read_text().splitlines() if not line.startswith(MARKER_LINES)]


def _answers_without_commit(path: Path) -> list[str]:
    return [line for line in path.read_text().splitlines() if not line.startswith(IGNORED_ANSWER_KEYS)]


def _tree_files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts}


def changed_sources(base_src: Path, new_src: Path) -> set[str]:
    """The template files and `copier.yml` that differ between the two snapshots."""
    base, new = _tree_files(base_src), _tree_files(new_src)
    return {n for n in base.keys() | new.keys() if (n.startswith("template/") or n == "copier.yml") and base.get(n) != new.get(n)}


def rendered_name(source: str) -> str:
    return source.removeprefix("template/").removesuffix(".jinja")


@unittest.skipIf(shutil.which("copier") is None, "copier is not installed")
class SingleModeRenderUnchanged(unittest.TestCase):
    """A single-mode render changes only where the template change explains it.

    A change to the value macro is held to the strict form, which is slice 1's own invariant: nothing but the allowed files differs from the merge
    base. Make such a change alone, because it holds every other rendered file to the merge base.
    """

    def test_a_single_mode_render_changes_only_where_the_template_did(self) -> None:
        base_ref = merge_base()
        if base_ref is None:
            self.skipTest("no origin/main to take a merge base from")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for name in ("base-src", "new-src", "base", "new"):
                (tmp_path / name).mkdir()
            snapshot_ref(base_ref, tmp_path / "base-src")
            snapshot_working_tree(tmp_path / "new-src")
            sources = changed_sources(tmp_path / "base-src", tmp_path / "new-src")
            render(tmp_path / "base-src", tmp_path / "base" / "out")
            render(tmp_path / "new-src", tmp_path / "new" / "out")
            base, new = tmp_path / "base" / "out", tmp_path / "new" / "out"
            base_files, new_files = _files(base), _files(new)
            if sources & MECHANISM:
                allowed_new, allowed_base, allowed_changed = ALLOWED_ONLY_IN_NEW, ALLOWED_ONLY_IN_BASE, ALLOWED_CHANGED
            else:
                explained = {rendered_name(n) for n in sources}
                allowed_new = allowed_base = allowed_changed = explained
            self.assertEqual(new_files - base_files - allowed_new, set(), "files only in the new render")
            self.assertEqual(base_files - new_files - allowed_base, set(), "files only in the base render")
            changed = [
                name for name in sorted(base_files & new_files)
                if name not in allowed_changed | {".copier-answers.yml", CORE}
                and not filecmp.cmp(base / name, new / name, shallow=False)
            ]
            self.assertEqual(changed, [], "files whose single-mode render changed")
            if sources & MECHANISM:
                self.assertEqual(_without_marker_lines(base / CORE), _without_marker_lines(new / CORE))
            self.assertEqual(
                _answers_without_commit(base / ".copier-answers.yml"),
                _answers_without_commit(new / ".copier-answers.yml"),
            )


class MergeBase(unittest.TestCase):
    """`merge_base` compares a merge of `origin/main` against `origin/main` itself, not the old fork point."""

    def _repo_behind_main(self, tmp: Path) -> tuple[Path, str, str]:
        origin, work = tmp / "origin.git", tmp / "work"
        _git(tmp, "init", "-q", "--bare", "-b", "main", str(origin))
        _git(tmp, "clone", "-q", str(origin), str(work))
        (work / "a.txt").write_text("a\n")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "fork point")
        fork = _git(work, "rev-parse", "HEAD").strip()
        _git(work, "push", "-q", "origin", "HEAD:main")
        _git(work, "checkout", "-q", "-b", "feature")
        (work / "b.txt").write_text("b\n")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "branch work")
        _git(work, "checkout", "-q", "main")
        (work / "c.txt").write_text("c\n")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "main moves on")
        _git(work, "push", "-q", "origin", "main")
        _git(work, "fetch", "-q", "origin")
        _git(work, "checkout", "-q", "feature")
        return work, fork, _git(work, "rev-parse", "origin/main").strip()

    def test_mid_merge_of_origin_main_compares_with_origin_main(self) -> None:
        """Guard: red if the MERGE_HEAD case is dropped; a correct merge would fail on main's own changes."""
        with tempfile.TemporaryDirectory() as tmp:
            work, fork, main_tip = self._repo_behind_main(Path(tmp))
            self.assertEqual(merge_base(work), fork)
            _git(work, "merge", "--no-commit", "--no-ff", "origin/main")
            self.assertEqual(merge_base(work), main_tip)

    def test_mid_merge_of_another_branch_keeps_the_merge_base(self) -> None:
        """Guard: red if any merge in progress is taken for a merge of `origin/main`."""
        with tempfile.TemporaryDirectory() as tmp:
            work, fork, _ = self._repo_behind_main(Path(tmp))
            _git(work, "branch", "other", fork)
            (work / "d.txt").write_text("d\n")
            _git(work, "checkout", "-q", "other")
            _git(work, "add", "-A")
            _git(work, "commit", "-q", "-m", "other work")
            _git(work, "checkout", "-q", "feature")
            _git(work, "merge", "--no-commit", "--no-ff", "other")
            self.assertEqual(merge_base(work), fork)


if __name__ == "__main__":
    unittest.main()
