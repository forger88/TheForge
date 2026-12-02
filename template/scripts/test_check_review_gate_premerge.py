"""Guard tests for check_review_gate_premerge.sh.

A fake `gh` on PATH stands in for the real CLI, so these tests need no
network access or authentication: it serves canned PR body/files/head-sha
JSON instead of a real PR's. The script reads the checker and its inputs
from `origin/main` in a temporary clone with `git show`, so it exercises
the real checker end to end.

Standalone, standard-library-only:

    python3 scripts/test_check_review_gate_premerge.py
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import clean_git_env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "scripts" / "check_review_gate_premerge.sh"
CHECKER = ROOT / "scripts" / "check_review_gate.py"
OVERRIDES_SCRIPTS = ("check_forge_overrides_log.py", "_git_subprocess.py", "bootstrap.py")
TIERS = ROOT / ".forge" / "model-tiers.md"
REAL_TEMPLATE = ROOT / ".github" / "pull_request_template.md"
# Tests outside PrTemplateReachesTheChecker serve a template holding only the Review: line, so they
# grade only that field; PrTemplateReachesTheChecker serves the real one.
REVIEW_ONLY_TEMPLATE_TEXT = "Review: Standards: <a> Spec: <b> Self-review: <c>\n"

REAL_STANDARDS = "clean sub-agent, build-tier -- no findings"
REAL_SPEC = "clean sub-agent, build-tier -- matches issue #1, no findings"
REAL_SELF_REVIEW = (
    "build-tier (builder's own) -- "
    "1 guards: n/a, no guard changed; 2 dependents: n/a, none touched; 3 old behaviour: n/a, unchanged; 4 class: n/a, not a fix; 5 reuse: n/a, nothing new; triggers met: none; not triggered: the rest."
)

PASSING_BODY = (
    "Ticket: Closes #1\n\n"
    f"Review: Standards: {REAL_STANDARDS}. Spec: {REAL_SPEC}. Self-review: {REAL_SELF_REVIEW}."
)
FAILING_BODY = "Ticket: Closes #1\n\nReview: Standards: <performer, tier[, model]>. Spec: n/a. Self-review: n/a."

# A fake `gh` dispatching on the endpoint path (argv after "api"), ignoring
# --jq (it already returns the filtered shape that flag would produce), but
# enforcing the two invariants the script exists for, so weakening either in
# the script under test goes red here instead of passing silently:
#   - a contents-API call is an error (the checker and its inputs come from the
#     local `origin/main` ref);
#   - the files-list fetch must pass `--paginate`; without it, this fake
#     mimics a truncating single-page endpoint by returning only the first
#     file, the exact failure mode this script exists to close.
# Reads the PR body, files and head SHA it serves from env vars so each test
# can vary them without touching the script under test.
_FAKE_GH = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json
    import os
    import sys

    args = sys.argv[1:]
    assert args and args[0] == "api", args
    path = args[1]
    flags = args[2:]

    # FAKE_FAIL_ON names an endpoint substring whose request exits non-zero, as an
    # unreachable API does. Any contents request is an error: the script reads `origin/main`'s
    # files with `git show`, never the contents API.
    if os.environ.get("FAKE_FAIL_ON") and os.environ["FAKE_FAIL_ON"] in path:
        print(f"fake gh: simulated failure on {path!r}", file=sys.stderr)
        sys.exit(1)
    if "/contents/" in path:
        print(f"fake gh: unexpected contents-API call {path!r}", file=sys.stderr)
        sys.exit(1)

    if path.split("?")[0].endswith("/files"):
        files = [name for name in os.environ.get("FAKE_PR_FILES", "").splitlines() if name]
        if "--paginate" not in flags:
            files = files[:1]
        for name in files:
            print(name)
    elif "/pulls?head=" in path:
        print(os.environ.get("FAKE_PR_NUMBER", ""))
    elif "/pulls/" in path:
        listed = [name for name in os.environ.get("FAKE_PR_FILES", "").splitlines() if name]
        payload = {
            "body": os.environ.get("FAKE_PR_BODY"),
            "head": {"sha": os.environ.get("FAKE_PR_HEAD_SHA", "deadbeef")},
            "changed_files": int(os.environ.get("FAKE_CHANGED_FILES", len(listed))),
        }
        print(json.dumps(payload))
    else:
        print(f"fake gh: unrecognised path {path!r}", file=sys.stderr)
        sys.exit(1)
    """
)


def _make_fake_gh(tmp: Path) -> Path:
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(_FAKE_GH, encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    return bin_dir


_SPY_GIT = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import os
    import sys

    with open(os.environ["GIT_SPY_LOG"], "a", encoding="utf-8") as log:
        log.write(" ".join(sys.argv[1:]) + "\\n")
    os.execv("/usr/bin/git", ["git", *sys.argv[1:]])
    """
)


def _make_git_spy(bin_dir: Path) -> None:
    """A `git` ahead of the real one on PATH that logs each call's arguments, then runs the real git."""
    spy = bin_dir / "git"
    spy.write_text(_SPY_GIT, encoding="utf-8")
    spy.chmod(spy.stat().st_mode | stat.S_IEXEC)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, env=clean_git_env(), check=True, capture_output=True)


FORGE_FILE = ".forge/rule.md"
OVERRIDES_LOG_HEAD = "# Forge overrides\n\n## Overrides\n\n"


def _write_forge_project(seed: Path) -> None:
    """The minimum the overrides checker reads on `main`: a manifest naming one forge-owned file, the answers
    it was rendered from, the rules (with a seeded list) and an empty overrides log."""
    (seed / FORGE_FILE).parent.mkdir(parents=True, exist_ok=True)
    (seed / FORGE_FILE).write_text("upstream\n", encoding="utf-8")
    blob = subprocess.run(
        ["git", "hash-object", str(seed / FORGE_FILE)], env=clean_git_env(), check=True, capture_output=True, text=True
    ).stdout.strip()
    (seed / "forge-manifest.json").write_text(json.dumps({"_commit": "v1", "files": {FORGE_FILE: blob}, "seeded": []}), encoding="utf-8")
    (seed / ".copier-answers.yml").write_text("_commit: v1\n_src_path: x\n", encoding="utf-8")
    (seed / ".forge" / "forge-overrides.md").write_text("# Rules\n\n## Seeded files\n\n- `scripts/baseline.json`\n", encoding="utf-8")
    (seed / "docs").mkdir(exist_ok=True)
    (seed / "docs" / "forge-overrides.md").write_text(OVERRIDES_LOG_HEAD, encoding="utf-8")


def _commit_edit(repo: Path, path: str = FORGE_FILE, text: str = "edited\n", log_entry: bool = False) -> str:
    """Commit an edit to a forge-owned file on the work branch, optionally with its overrides-log entry; returns the SHA."""
    (repo / path).write_text(text, encoding="utf-8")
    if log_entry:
        with (repo / "docs" / "forge-overrides.md").open("a", encoding="utf-8") as log:
            log.write(f"### `{path}`\n\n**Changed:** kept ours\n\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "edit")
    return _sha(repo)


def _sha(repo: Path, ref: str = "HEAD") -> str:
    return subprocess.run(
        ["git", "rev-parse", ref], cwd=repo, env=clean_git_env(), check=True, capture_output=True, text=True
    ).stdout.strip()


def _repo_with_origin(
    tmp: Path, *, tiers: Path = TIERS, template: Path | None = None, checker: Path = CHECKER, omit: tuple[str, ...] = (),
    empty: tuple[str, ...] = (), logged_divergence: bool = False,
) -> Path:
    """A clone whose `origin/main` holds the checker, the tier mapping and the PR template.

    `origin` is a local bare repository, so the script's `git show origin/main:...` reads a real
    ref without any network call. `omit` leaves a path off `main`; `empty` commits it with no content.
    """
    if template is None:
        template = tmp / "review-only-template.md"
        template.write_text(REVIEW_ONLY_TEMPLATE_TEXT, encoding="utf-8")
    bare = tmp / "origin.git"
    seed = tmp / "seed"
    repo = tmp / "repo"
    for directory in (seed, repo):
        directory.mkdir()
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], env=clean_git_env(), check=True)
    _git(seed, "init", "-q", "-b", "main")
    _git(repo, "init", "-q", "-b", "work")
    for cfg in (seed, repo):
        _git(cfg, "config", "user.email", "test@example.com")
        _git(cfg, "config", "user.name", "Test")
    served = {
        "scripts/check_review_gate.py": checker,
        ".forge/model-tiers.md": tiers,
        ".github/pull_request_template.md": template,
        **{f"scripts/{name}": ROOT / "scripts" / name for name in OVERRIDES_SCRIPTS},
    }
    for path, source in served.items():
        if path in omit:
            continue
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text("" if path in empty else source.read_text(encoding="utf-8"), encoding="utf-8")
    (seed / "README.md").write_text("x\n", encoding="utf-8")
    _write_forge_project(seed)
    if logged_divergence:
        (seed / FORGE_FILE).write_text("ours\n", encoding="utf-8")
        with (seed / "docs" / "forge-overrides.md").open("a", encoding="utf-8") as log:
            log.write(f"### `{FORGE_FILE}`\n\n**Changed:** kept ours\n\n")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-q", "-m", "init")
    _git(seed, "push", "-q", str(bare), "main")
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "fetch", "-q", "origin", "main")
    _git(repo, "checkout", "-q", "-B", "work", "origin/main")
    (repo / "README.md").write_text("branch\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "branch")
    return repo


def _run(
    repo: Path, bin_dir: Path, *, body: str, files: list[str], head_sha: str | None = None, pr_number: str | None = "7",
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    if head_sha is None:
        head_sha = _sha(repo)
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "FAKE_PR_BODY": body,
        "FAKE_PR_FILES": "\n".join(files),
        "FAKE_PR_HEAD_SHA": head_sha,
        **(extra_env or {}),
    }
    argv = [str(CHECK)]
    if pr_number is not None:
        argv.append(pr_number)
    else:
        env["FAKE_PR_NUMBER"] = ""
    return subprocess.run(argv, cwd=repo, env=env, capture_output=True, text=True)


class ModelTiersReachTheChecker(unittest.TestCase):
    """Dropping the tiers read from `origin/main` or the `--model-tiers` pass must go red here."""

    BODY = (
        "Ticket: Closes #1\n\nReview: Standards: sub-agent a1b2 of s, review-tier, Beta 5.5, clean-context -- no findings. "
        "Spec: sub-agent c3d4 of s, review-tier, Alpha 5.5, clean-context -- no findings. "
        "Self-review: builder's own, build-tier -- 1 guards: n/a, no guard changed; 2 dependents: n/a, none touched; 3 old behaviour: n/a, unchanged; 4 class: n/a, not a fix; 5 reuse: n/a, nothing new; triggers met: none; not triggered: the rest."
    )

    def test_a_tier_model_mismatch_is_caught_with_the_fetched_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            synthetic = tmp / "model-tiers.md"
            synthetic.write_text("Alpha for design-tier and review-tier, Beta for build-tier.\n", encoding="utf-8")
            repo = _repo_with_origin(tmp, tiers=synthetic)
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=self.BODY, files=["backend/thing.py"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Standards claims review-tier", result.stderr)
        self.assertNotIn("could not read any model family", result.stderr)


class PrTemplateReachesTheChecker(unittest.TestCase):
    """Dropping the template read from `origin/main` or the `--pr-template` pass must go red here.

    Without the pass the checker, run from a temp directory, would look for a default template
    beside that directory and fail with "could not read any field", not name the missing field.
    """

    def test_a_body_missing_a_template_field_is_caught_with_the_fetched_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, template=REAL_TEMPLATE)
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["docs/guide.md"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("`Before:` field missing", result.stderr)
        self.assertNotIn("could not read any field", result.stderr)


class UnreadableModelTiersFailClosed(unittest.TestCase):
    """The pre-merge path: a tiers file with no readable family must block the merge, not skip the check."""

    def test_a_tiers_file_with_no_family_phrase_blocks_the_merge(self) -> None:
        """The wrapper runs the checker from a temp directory, so a checker that skipped the tier check
        would fall back to the `.forge/model-tiers.md` beside that directory; a readable one is
        planted there so only the checker's own handling of the fetched file can block the merge."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            empty = tmp / "model-tiers.md"
            empty.write_text("No mapping sentence here.\n", encoding="utf-8")
            repo = _repo_with_origin(tmp, tiers=empty)
            bin_dir = _make_fake_gh(tmp)
            scratch_root = tmp / "scratch"
            (scratch_root / ".forge").mkdir(parents=True)
            (scratch_root / ".forge" / "model-tiers.md").write_text(TIERS.read_text(encoding="utf-8"), encoding="utf-8")
            result = _run(
                repo, bin_dir, body=ModelTiersReachTheChecker.BODY, files=["backend/thing.py"],
                extra_env={"TMPDIR": str(scratch_root)},
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not read any model family", result.stderr)


class ChecksAgainstTheRealChecker(unittest.TestCase):
    """The guard test: dropping the paginated-files fetch, the `git show` of
    check_review_gate.py from origin/main, or the head-SHA print must go red here."""

    def test_passing_review_field_and_only_md_files_exits_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["docs/guide.md"])
            head = _sha(repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(head, result.stdout)
        self.assertIn("review gate clears", result.stdout)

    def test_placeholder_review_field_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=FAILING_BODY, files=["backend/thing.py"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Review:", result.stderr)

    def test_a_disqualifying_doc_path_blocks_the_light_gate(self) -> None:
        light_gate_body = "Ticket: Closes #1\n\nReview: Standards: n/a (light gate: prose-only doc edit). Spec: n/a (light gate: prose-only doc edit). Self-review: build-tier -- 1 guards: n/a, no guard changed; 2 dependents: n/a, none touched; 3 old behaviour: n/a, unchanged; 4 class: n/a, not a fix; 5 reuse: n/a, nothing new; triggers met: none; not triggered: the rest."
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            # CLAUDE.md is a disqualifying path even though it's a .md file.
            # It's listed second, not first: the fake gh's --paginate guard
            # (see _FAKE_GH) truncates to the first file when the script
            # drops --paginate, so this only catches a dropped flag because
            # the disqualifying path isn't the one truncation would keep
            # (the exact failure mode this script exists to close).
            result = _run(repo, bin_dir, body=light_gate_body, files=["docs/other.md", "CLAUDE.md"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a prose-only doc", result.stderr)

    def test_no_pr_number_given_and_none_found_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["docs/guide.md"], pr_number=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no open PR found", result.stderr)


class FetchFailuresFailClosed(unittest.TestCase):
    """Each fetch the gate depends on stops the merge when it fails or comes back unusable.

    The messages are asserted, not only the exit code: a second defence (the checker itself
    failing on empty input) would otherwise keep the exit non-zero with a guard removed.
    """

    def _run(self, repo_kwargs: dict[str, object] | None = None, **kwargs: object) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, **(repo_kwargs or {}))  # type: ignore[arg-type]
            bin_dir = _make_fake_gh(tmp)
            return _run(repo, bin_dir, body=PASSING_BODY, files=["docs/guide.md"], **kwargs)  # type: ignore[arg-type]

    def test_a_file_list_shorter_than_the_prs_changed_files_count_is_refused(self) -> None:
        result = self._run(extra_env={"FAKE_CHANGED_FILES": "3001"})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("but the PR reports 3001", result.stderr)

    def test_a_file_list_longer_than_the_prs_changed_files_count_is_refused(self) -> None:
        result = self._run(extra_env={"FAKE_CHANGED_FILES": "0"})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("but the PR reports 0", result.stderr)

    def test_an_empty_file_list_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=[], extra_env={"FAKE_CHANGED_FILES": "0"})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("partial or empty list", result.stderr)

    def test_an_unreadable_changed_files_count_is_refused(self) -> None:
        result = self._run(extra_env={"FAKE_CHANGED_FILES": "-1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no usable changed_files count", result.stderr)

    def test_a_failed_files_fetch_is_refused(self) -> None:
        result = self._run(extra_env={"FAKE_FAIL_ON": "/files"})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("could not fetch the PR's changed-file list", result.stderr)

    def test_a_path_missing_from_origin_main_is_refused(self) -> None:
        for path in ("scripts/check_review_gate.py", ".forge/model-tiers.md", ".github/pull_request_template.md"):
            with self.subTest(path=path):
                result = self._run(repo_kwargs={"omit": (path,)})
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(f"could not read {path} from origin/main", result.stderr)

    def test_an_empty_checker_on_origin_main_is_refused(self) -> None:
        """An empty checker file is a `python3` run that exits 0, so the gate would clear."""
        result = self._run(repo_kwargs={"empty": ("scripts/check_review_gate.py",)})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("scripts/check_review_gate.py from origin/main came back empty", result.stderr)

    def test_a_failed_pr_fetch_is_refused(self) -> None:
        result = self._run(extra_env={"FAKE_FAIL_ON": "/pulls/7"})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("could not fetch PR #7", result.stderr)

    def test_a_non_digit_pr_number_is_refused_before_any_fetch(self) -> None:
        result = self._run(pr_number="7/../../x")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("digits only", result.stderr)


class GradesAgainstOriginMainNotTheBranch(unittest.TestCase):
    """A PR branch that weakens its own copy of the checker must not clear the gate."""

    def test_a_weakened_branch_checker_does_not_clear_a_failing_body(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            (repo / "scripts").mkdir(exist_ok=True)
            (repo / "scripts" / "check_review_gate.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "weaken")
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=FAILING_BODY, files=["backend/thing.py"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Review:", result.stderr)


class MainIsReadThroughTheQualifiedRefWithReplaceObjectsOff(unittest.TestCase):
    """A local branch, tag or replace ref must not choose what the gate grades with or against."""

    def _grade_with_weakened_branch(self, shadow) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            real_main = _sha(repo, "refs/remotes/origin/main")
            (repo / "scripts").mkdir(exist_ok=True)
            (repo / "scripts" / "check_review_gate.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "weaken")
            weakened = _sha(repo)
            shadow(repo, real_main, weakened)
            return _run(repo, _make_fake_gh(tmp), body=FAILING_BODY, files=["docs/guide.md"], head_sha=weakened)

    def _assert_graded_by_the_real_checker(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("Review:", result.stderr)

    def test_a_local_branch_named_origin_main_is_not_trusted(self) -> None:
        """Red with the short name `origin/main` in `fetch_from_main`, the merge base or the printed ref."""
        self._assert_graded_by_the_real_checker(
            self._grade_with_weakened_branch(lambda repo, _real, weak: _git(repo, "branch", "origin/main", weak))
        )

    def test_a_tag_named_origin_main_is_not_trusted(self) -> None:
        """Red with the short name `origin/main` in `fetch_from_main`, the merge base or the printed ref."""
        self._assert_graded_by_the_real_checker(
            self._grade_with_weakened_branch(lambda repo, _real, weak: _git(repo, "tag", "origin/main", weak))
        )

    def test_a_replace_ref_for_main_is_not_trusted(self) -> None:
        """Red with `--no-replace-objects` removed from the `git_main` helper."""
        self._assert_graded_by_the_real_checker(
            self._grade_with_weakened_branch(lambda repo, real, weak: _git(repo, "replace", real, weak))
        )

    def test_a_shadowing_branch_does_not_change_the_printed_commit(self) -> None:
        """Red with the printed ref read through the short name."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            real_short = subprocess.run(
                ["git", "rev-parse", "--short", "refs/remotes/origin/main"], cwd=repo, env=clean_git_env(), capture_output=True,
                text=True, check=True,
            ).stdout.strip()
            _git(repo, "branch", "origin/main", "HEAD")
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"])
        self.assertIn(f"graded against origin/main @ {real_short}", result.stdout)

    def test_a_shadowing_branch_does_not_choose_the_merge_base(self) -> None:
        """Red with the merge base taken through the short name: a branch on an unrelated root leaves no merge base."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            head = _sha(repo)
            _git(repo, "checkout", "-q", "--orphan", "unrelated")
            (repo / "README.md").write_text("unrelated\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "unrelated")
            _git(repo, "branch", "origin/main", "HEAD")
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"], head_sha=head)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("no merge base", result.stderr)


class NoContentsApiCall(unittest.TestCase):
    """The checker and its inputs come from the local ref; the fake `gh` fails any contents request."""

    def test_the_gate_clears_with_no_contents_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["docs/guide.md"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("contents-API", result.stderr)


class PrintsTheGradedRef(unittest.TestCase):
    def test_the_origin_main_commit_graded_against_is_printed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            short = subprocess.run(
                ["git", "rev-parse", "--short", "origin/main"], cwd=repo, env=clean_git_env(), capture_output=True, text=True, check=True
            ).stdout.strip()
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["docs/guide.md"])
        self.assertIn(f"graded against origin/main @ {short}", result.stdout)


class OverridesCheckRunsAtMergeTime(unittest.TestCase):
    """The forge-overrides-log check runs against the PR head, from `origin/main`'s copies.

    Each test goes red with its control removed: the check call, the exit-2 stop, main's checker,
    the head fetch, the head-SHA validation, or reporting both failures in one run.
    """

    def _graded(self, make_head, *, body: str = PASSING_BODY, tweak=None, head_sha: str | None = None) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            sha = make_head(repo, tmp)
            if tweak is not None:
                tweak(repo)
            return _run(repo, _make_fake_gh(tmp), body=body, files=["docs/guide.md"], head_sha=head_sha or sha)

    def test_an_unlogged_edit_to_a_forge_owned_file_blocks_the_merge(self) -> None:
        result = self._graded(lambda repo, _tmp: _commit_edit(repo))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL", result.stderr)
        self.assertIn("forge-overrides-log check failed", result.stderr)

    def test_a_logged_edit_passes(self) -> None:
        result = self._graded(lambda repo, _tmp: _commit_edit(repo, log_entry=True))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("forge-overrides-log check passes", result.stdout)

    def test_a_change_to_a_logged_file_must_touch_its_entry_judged_from_the_merge_base(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, logged_divergence=True)
            _commit_edit(repo, text="ours again\n")
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("its entry", result.stderr)

    def test_a_head_with_no_manifest_blocks_the_merge_as_unverifiable(self) -> None:
        def make_head(repo: Path, _tmp: Path) -> str:
            (repo / "forge-manifest.json").unlink()
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "drop manifest")
            return _sha(repo)

        result = self._graded(make_head)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("cannot verify", result.stderr)

    def test_a_branch_that_weakens_the_overrides_checker_is_still_graded_by_main_copy(self) -> None:
        def make_head(repo: Path, _tmp: Path) -> str:
            (repo / "scripts" / "check_forge_overrides_log.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
            return _commit_edit(repo)

        result = self._graded(make_head)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL", result.stderr)

    def test_the_pr_head_is_graded_not_the_local_checkout_and_is_fetched_when_absent(self) -> None:
        def make_head(repo: Path, tmp: Path) -> str:
            other = tmp / "other"
            _git(tmp, "clone", "-q", str(tmp / "origin.git"), str(other))
            for key, value in (("user.email", "test@example.com"), ("user.name", "Test")):
                _git(other, "config", key, value)
            sha = _commit_edit(other)
            _git(other, "push", "-q", "origin", "HEAD:refs/pull/7/head")
            return sha

        result = self._graded(make_head)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL", result.stderr)

    def test_a_head_that_cannot_be_obtained_stops_the_merge(self) -> None:
        """Red with the `exit 1` after "could not obtain PR head" removed: the run would go on to fail at the merge base."""
        result = self._graded(lambda _repo, _tmp: "1" * 40)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("could not obtain PR head", result.stderr)
        self.assertNotIn("no merge base", result.stderr)
        self.assertNotIn("clears", result.stdout)

    def test_a_head_with_no_merge_base_stops_the_merge_before_any_check_runs(self) -> None:
        """Red with the merge-base failure's `exit 1` removed: the checks would run with an empty base."""

        def make_head(repo: Path, _tmp: Path) -> str:
            _git(repo, "checkout", "-q", "--orphan", "unrelated")
            (repo / "README.md").write_text("unrelated\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "unrelated")
            return _sha(repo)

        result = self._graded(make_head)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("no merge base", result.stderr)
        self.assertNotIn("graded against", result.stdout)
        self.assertNotIn("forge-overrides-log check", result.stderr)

    def test_a_head_sha_that_is_not_full_hex_is_refused_before_any_git_use(self) -> None:
        """Red with the hex check's `exit 1` or either regex anchor removed: the value would reach a git argument."""
        for bad in ("cafef00d", "--upload-pack=x", "G" * 40, "x" + "a" * 40, "a" * 40 + "x"):
            with self.subTest(sha=bad), tempfile.TemporaryDirectory() as tmp_str:
                tmp = Path(tmp_str)
                repo = _repo_with_origin(tmp)
                bin_dir = _make_fake_gh(tmp)
                _make_git_spy(bin_dir)
                log = tmp / "git-calls.log"
                result = _run(
                    repo, bin_dir, body=PASSING_BODY, files=["docs/guide.md"], head_sha=bad, extra_env={"GIT_SPY_LOG": str(log)}
                )
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("no usable head SHA", result.stderr)
                self.assertNotIn(bad, log.read_text(encoding="utf-8"))

    def test_both_failures_are_reported_in_one_run(self) -> None:
        result = self._graded(lambda repo, _tmp: _commit_edit(repo), body=FAILING_BODY)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("review gate check failed", result.stderr)
        self.assertIn("forge-overrides-log check failed", result.stderr)


class CheckerImportsAreAllFetched(unittest.TestCase):
    """A sibling module the overrides checker imports must be read from `main` too, or every merge dies on an ImportError."""

    def test_every_local_module_the_checker_reaches_is_fetched_from_main(self) -> None:
        script = CHECK.read_text(encoding="utf-8")
        reached, pending = set(), {"check_forge_overrides_log"}
        while pending:
            name = pending.pop()
            reached.add(name)
            text = (ROOT / "scripts" / f"{name}.py").read_text(encoding="utf-8")
            for found in re.findall(r"^(?:from|import)\s+(\w+)", text, re.MULTILINE):
                if (ROOT / "scripts" / f"{found}.py").exists() and found not in reached:
                    pending.add(found)
        self.assertEqual({f"{name}.py" for name in reached}, set(OVERRIDES_SCRIPTS))
        for name in reached:
            self.assertIn(f"fetch_from_main scripts/{name}.py", script)


if __name__ == "__main__":
    unittest.main()
