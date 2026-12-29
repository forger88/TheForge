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

import atexit
import contextlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import clean_git_env  # noqa: E402
from jinja_paths import render_pr_template  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "scripts" / "check_review_gate_premerge.sh"
CHECKER = ROOT / "scripts" / "check_review_gate.py"
LANE_CHECKER = ROOT / "scripts" / "check_review_gate_lane.py"
OVERRIDES_SCRIPTS = ("check_forge_overrides_log.py", "_git_subprocess.py", "bootstrap.py", "forge_values.py")
TIERS = ROOT / ".forge" / "model-tiers.md"
_TEMPLATE_DIR = tempfile.TemporaryDirectory()
atexit.register(_TEMPLATE_DIR.cleanup)
REAL_TEMPLATE = Path(_TEMPLATE_DIR.name) / "pull_request_template.md"
REAL_TEMPLATE.write_text(render_pr_template(), encoding="utf-8")
# Tests outside PrTemplateReachesTheChecker serve a template holding only the Review: line, so they
# grade only that field; PrTemplateReachesTheChecker serves the real one.
REVIEW_ONLY_TEMPLATE_TEXT = "Review: Standards: <a> Spec: <b> Self-review: <c>\n"

REAL_STANDARDS = "sub-agent a1b2 of local session s1, build-tier, clean-context -- no findings"
REAL_SPEC = "sub-agent c3d4 of local session s1, build-tier, clean-context -- matches issue #1, no findings"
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
    if os.environ.get("FAKE_GH_LOG"):
        with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
            log.write(path + "\\n")
    if "/contents/" in path:
        print(f"fake gh: unexpected contents-API call {path!r}", file=sys.stderr)
        sys.exit(1)

    original = os.environ.get("FAKE_ORIGINAL_NUMBER", "")
    if original and path.split("?")[0].endswith(f"/pulls/{original}/files"):
        print(os.environ.get("FAKE_ORIGINAL_FILES", ""))
    elif original and path.split("?")[0].endswith(f"/pulls/{original}"):
        print(os.environ["FAKE_ORIGINAL_JSON"])
    elif path.split("?")[0].endswith("/files") and any("changes" in flag for flag in flags):
        print(os.environ.get("FAKE_PR_CHANGES", ""))
    elif path.split("?")[0].endswith("/files"):
        files = [name for name in os.environ.get("FAKE_PR_FILES", "").splitlines() if name]
        if "--paginate" not in flags:
            files = files[:1]
        for name in files:
            print(name)
    elif "/pulls?head=" in path:
        print(os.environ.get("FAKE_PR_NUMBER", ""))
    elif "/pulls/" in path:
        listed = [name for name in os.environ.get("FAKE_PR_FILES", "").splitlines() if name]
        head_repo_name = os.environ.get("FAKE_PR_HEAD_REPO", os.environ.get("FAKE_PR_BASE_REPO", "acme/project"))
        head_repo = None if head_repo_name == "null" else {"full_name": head_repo_name}
        payload = {
            "body": os.environ.get("FAKE_PR_BODY"),
            "head": {"sha": os.environ.get("FAKE_PR_HEAD_SHA", "deadbeef"), "ref": os.environ.get("FAKE_PR_HEAD_REF", "add-export-retry"), "repo": head_repo},
            "base": {"repo": {"full_name": os.environ.get("FAKE_PR_BASE_REPO", "acme/project")}},
            "changed_files": int(os.environ.get("FAKE_CHANGED_FILES", len(listed))),
            "mergeable_state": os.environ.get("FAKE_MERGEABLE_STATE", "clean"),
        }
        # FAKE_MERGEABLE_SEQ ("null,null,true") is consumed one entry per PR fetch, the last repeating, as the
        # real endpoint reports null until GitHub has computed the merge ref; a counter file carries it across calls.
        seq = os.environ.get("FAKE_MERGEABLE_SEQ", "true").split(",")
        counter = os.environ.get("FAKE_SEQ_FILE")
        taken = 0
        if counter:
            if os.path.exists(counter):
                with open(counter, encoding="utf-8") as handle:
                    taken = int(handle.read() or 0)
            with open(counter, "w", encoding="utf-8") as handle:
                handle.write(str(taken + 1))
        payload["mergeable"] = json.loads(seq[min(taken, len(seq) - 1)])
        print(json.dumps(payload))
    elif "/pulls?state=closed" in path:
        # Honours sort, direction and per_page as the real endpoint does (sort defaults to created; direction
        # to descending for created and ascending otherwise), so a wrong or dropped ordering parameter
        # changes which closed PRs the script sees.
        query = dict(pair.split("=", 1) for pair in path.split("?", 1)[1].split("&"))
        prs = json.loads(os.environ.get("FAKE_CLOSED_PRS", "[]"))
        sort = query.get("sort", "created")
        key = {"updated": "updated_at", "created": "created_at"}[sort]
        direction = query.get("direction", "desc" if sort == "created" else "asc")
        prs.sort(key=lambda pr: pr.get(key, ""), reverse=direction == "desc")
        print(json.dumps(prs[: int(query.get("per_page", 30))]))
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
    if not (seed / ".copier-answers.yml").exists():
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
    empty: tuple[str, ...] = (), logged_divergence: bool = False, main_files: dict[str, str] | None = None,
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
        "scripts/check_review_gate_lane.py": LANE_CHECKER,
        ".forge/model-tiers.md": tiers,
        ".github/pull_request_template.md": template,
        **{f"scripts/{name}": ROOT / "scripts" / name for name in OVERRIDES_SCRIPTS},
    }
    for path, text in (main_files or {}).items():
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(text, encoding="utf-8")
    for path, source in served.items():
        if path in omit or path in (main_files or {}):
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
    extra_env: dict[str, str] | None = None, timeout: float | None = None,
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
    return subprocess.run(argv, cwd=repo, env=env, capture_output=True, text=True, timeout=timeout)


class SharedPassingFixturesOutliveEverySwitchOnDate(unittest.TestCase):
    """The shared passing body must go red here the day a switch-on date would fail it, not on that day."""

    def test_the_passing_body_grades_clean_after_every_required_from_date(self) -> None:
        import check_review_gate

        dates = self._required_from_dates(check_review_gate)
        self.assertTrue(dates)
        after = max(dates) + timedelta(days=1)
        self.assertEqual(check_review_gate.check(PASSING_BODY, ["scripts/thing.py"], today=after), [])

    def test_the_passing_body_grades_clean_through_main_after_every_required_from_date(self) -> None:
        # The premerge wrapper grades through `main()`, which runs rules outside `check()`.
        # Served the review-only template as the suite does, so only a `main()` rule that fires on that shape is caught.
        import check_review_gate

        after = max(self._required_from_dates(check_review_gate)) + timedelta(days=1)
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            body, paths = tmp / "body.md", tmp / "paths.txt"
            body.write_text(PASSING_BODY, encoding="utf-8")
            paths.write_text("scripts/thing.py\n", encoding="utf-8")
            template = tmp / "template.md"
            template.write_text(REVIEW_ONLY_TEMPLATE_TEXT, encoding="utf-8")
            argv = [str(body), str(paths), after.isoformat(), "--model-tiers", str(TIERS), "--pr-template", str(template)]
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = check_review_gate.main(argv)
        self.assertEqual((code, stderr.getvalue()), (0, ""))

    def test_every_module_level_date_constant_is_named_required_from(self) -> None:
        # A date constant under another name would escape the two tests above.
        import check_review_gate

        stray = [k for k, v in vars(check_review_gate).items() if isinstance(v, date) and not k.endswith("_REQUIRED_FROM")]
        self.assertEqual(stray, [])

    @staticmethod
    def _required_from_dates(module: object) -> list[date]:
        return [v for k, v in vars(module).items() if k.endswith("_REQUIRED_FROM") and isinstance(v, date)]


class MergeableStateIsAwaited(unittest.TestCase):
    """Dropping the poll, the stale refusal or the timeout must go red here."""

    def _run(self, seq: str, *, state: str = "clean", wait: str = "2", interval: str = "1") -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            return _run(
                repo, bin_dir, body=PASSING_BODY, files=["docs/guide.md"],
                extra_env={
                    "FAKE_MERGEABLE_SEQ": seq, "FAKE_MERGEABLE_STATE": state, "FAKE_SEQ_FILE": str(tmp / "seq.count"),
                    "PREMERGE_MERGEABLE_WAIT": wait, "PREMERGE_MERGEABLE_INTERVAL": interval,
                },
                timeout=30,
            )

    def test_a_clean_mergeable_pr_does_not_wait(self) -> None:
        result = self._run("true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("waiting", result.stderr)

    def test_a_merge_ref_still_being_computed_is_awaited_then_clears(self) -> None:
        result = self._run("null,null,true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr.count("waiting 1s"), 2, result.stderr)

    def test_a_merge_ref_never_computed_stops_with_an_instruction_after_the_wait(self) -> None:
        result = self._run("null", wait="2")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("still reports", result.stderr)
        self.assertIn("re-run", result.stderr)

    def test_a_conflicting_pr_stops_at_once_telling_the_merger_to_merge_main(self) -> None:
        result = self._run("false", state="dirty")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("merge origin/main into the branch", result.stderr)
        self.assertNotIn("waiting", result.stderr)

    def test_a_behind_pr_stops_even_when_github_calls_it_mergeable(self) -> None:
        result = self._run("true", state="behind")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("behind or conflicts", result.stderr)

    def test_a_non_numeric_wait_fails_closed(self) -> None:
        result = self._run("true", wait="soon")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("whole seconds", result.stderr)

    def test_a_zero_or_non_numeric_interval_fails_closed(self) -> None:
        for interval in ("0", "soon", "-1", "1.5"):
            result = self._run("true", interval=interval)
            self.assertNotEqual(result.returncode, 0, interval)
            self.assertIn("whole seconds", result.stderr, interval)


class AnyHeadBranchName(unittest.TestCase):
    """Reinstating a shape call, the reuse comparison or the empty-name refusal on the head branch must go red here."""

    def _run(self, head_ref: str, closed: list[dict]) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            return _run(
                repo, bin_dir, body=PASSING_BODY, files=["docs/guide.md"],
                extra_env={"FAKE_PR_HEAD_REF": head_ref, "FAKE_CLOSED_PRS": json.dumps(closed)},
            )

    def test_any_head_branch_name_clears(self) -> None:
        for name in ("claude/project-thread-abc123", "claude/setup-skills-x7k2qp", "add-export-retry-x7k2qp", "session/notes"):
            with self.subTest(name=name):
                result = self._run(name, [])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("head branch", result.stderr)

    def test_a_head_branch_a_merged_pr_already_used_clears(self) -> None:
        closed = [{"number": 3, "body": "", "merged_at": "2026-01-01T00:00:00Z", "head": {"ref": "claude/project-thread-abc123"}}]
        result = self._run("claude/project-thread-abc123", closed)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("already used", result.stderr)

    def test_an_empty_head_branch_name_clears(self) -> None:
        result = self._run("", [])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_main_without_a_branch_checker_still_clears(self) -> None:
        # `main` may carry no scripts/check_branch_name.sh; the gate must not read it, or every merge stops.
        result = self._run("add-export-retry", [])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_failed_closed_pr_fetch_still_blocks_the_merge_on_the_cross_pr_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            result = _run(
                repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"],
                extra_env={"FAKE_FAIL_ON": "state=closed"},
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cross-PR sub-agent reuse check failed", result.stderr)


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


class RoleReachesTheChecker(unittest.TestCase):
    """Dropping the role read from `origin/main` or the `--values-root` pass must go red here."""

    def _served(self, role: str) -> dict[str, str]:
        return {
            "forge-values.yml": f"role: '{role}'\n",
            "scripts/forge_values.py": (ROOT / "scripts" / "forge_values.py").read_text(encoding="utf-8"),
        }

    def _run_with(self, role: str | None, body: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, main_files=None if role is None else self._served(role))
            return _run(repo, _make_fake_gh(tmp), body=body, files=["docs/guide.md"])

    def test_a_primary_body_without_a_policy_line_is_caught_with_the_fetched_role(self) -> None:
        result = self._run_with("primary", PASSING_BODY)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("`Policy:` must read", result.stderr)

    def test_a_primary_body_with_a_policy_line_passes(self) -> None:
        result = self._run_with("primary", "Policy: acme/primary@abc1234\n\n" + PASSING_BODY)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_repo_with_no_values_file_on_main_needs_no_policy(self) -> None:
        result = self._run_with(None, PASSING_BODY)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_main_with_no_reader_and_no_values_file_still_merges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            older_checker = "import sys\nsys.exit(0)\n"  # a main from before the checker imported forge_values
            repo = _repo_with_origin(
                tmp, omit=("scripts/forge_values.py",), main_files={"scripts/check_forge_overrides_log.py": older_checker},
            )
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_values_file_on_main_without_the_reader_stops_the_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, main_files={"forge-values.yml": "role: 'primary'\n"}, omit=("scripts/forge_values.py",))
            result = _run(repo, _make_fake_gh(tmp), body="Policy: acme/primary@abc1234\n\n" + PASSING_BODY, files=["docs/guide.md"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("scripts/forge_values.py", result.stderr)


class RoleIsReadFromMainNotTheBranch(unittest.TestCase):
    """The values file, its reader and the overrides checker's reader come from `origin/main`, never the PR's working tree.

    Each test plants a hostile copy in the branch's working tree; swapping the matching `fetch_from_main`
    for a copy from the tree makes that test go red.
    """

    PRIMARY_MAIN = {"forge-values.yml": "role: 'primary'\n", "scripts/forge_values.py": (ROOT / "scripts" / "forge_values.py").read_text(encoding="utf-8")}

    def _graded(self, main_files: dict[str, str] | None, plant: dict[str, str], body: str = PASSING_BODY) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, main_files=main_files)
            for path, text in plant.items():
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text(text, encoding="utf-8")
            return _run(repo, _make_fake_gh(tmp), body=body, files=["docs/guide.md"])

    def test_a_branch_values_file_cannot_switch_a_primary_repo_to_single(self) -> None:
        result = self._graded(self.PRIMARY_MAIN, {"forge-values.yml": "role: 'single'\n"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("`Policy:` must read", result.stderr)

    def test_a_branch_reader_cannot_report_a_primary_repo_as_single(self) -> None:
        hostile = "def role(root):\n    return 'single'\n"
        result = self._graded(self.PRIMARY_MAIN, {"scripts/forge_values.py": hostile})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("`Policy:` must read", result.stderr)

    def test_a_branch_reader_cannot_stand_in_for_the_overrides_checkers_import(self) -> None:
        """No values file on main, so only the late conditional fetch supplies the reader."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            _commit_edit(repo)
            (repo / "scripts").mkdir(exist_ok=True)
            (repo / "scripts" / "forge_values.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("forge-overrides-log check failed", result.stderr)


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


class SmallFixLaneReachesTheWrapper(unittest.TestCase):
    """Dropping the lane call, the original-PR fetch, the changed-line counts or the fold into the decision goes red."""

    SESSION = "https://example.invalid/session"
    ORIGINAL_BODY = (
        "Ticket: Closes #1\n\n"
        f"Review: Standards: sub-agent ccc3 of {SESSION}, build-tier, clean-context -- ok. "
        f"Spec: sub-agent ddd4 of {SESSION}, build-tier, clean-context -- ok. Self-review: {REAL_SELF_REVIEW}."
    )

    def _body(self, standards_id: str = "ccc3", spec_id: str = "ddd4", lane: bool = True) -> str:
        return (
            ("Lane: small-fix of #5\n\n" if lane else "")
            + "Ticket: Closes #1\n\n"
            + f"Review: Standards: sub-agent {standards_id} of {self.SESSION}, build-tier, resumed -- no findings. "
            + f"Spec: sub-agent {spec_id} of {self.SESSION}, build-tier, resumed -- no findings. "
            + f"Self-review: {REAL_SELF_REVIEW}."
        )

    def _run(self, *, body: str | None = None, lines: int = 3, merged_at: str = "2999-01-01T00:00:00Z", omit_lane: bool = False, closed: list[dict] | None = None):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, omit=("scripts/check_review_gate_lane.py",) if omit_lane else ())
            bin_dir = _make_fake_gh(tmp)
            original = {"number": 5, "merged_at": merged_at, "body": self.ORIGINAL_BODY}
            extra = {
                "FAKE_CLOSED_PRS": json.dumps(closed if closed is not None else [{"number": 5, "body": self.ORIGINAL_BODY}]),
                "FAKE_ORIGINAL_NUMBER": "5",
                "FAKE_ORIGINAL_JSON": json.dumps(original),
                "FAKE_ORIGINAL_FILES": "docs/guide.md",
                "FAKE_PR_CHANGES": f"{lines}\tdocs/guide.md",
            }
            return _run(repo, bin_dir, body=body or self._body(), files=["docs/guide.md"], extra_env=extra)

    def test_a_lane_pr_inside_the_conditions_clears_and_its_resumed_reviewers_are_not_reuse(self) -> None:
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_same_ids_without_a_lane_field_are_reuse(self) -> None:
        result = self._run(body=self._body(lane=False))
        self.assertNotEqual(result.returncode, 0)

    def test_a_lane_script_that_crashes_on_the_original_lookup_blocks_the_merge(self) -> None:
        crashing = "import sys\nsys.exit(3)\n"
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, main_files={"scripts/check_review_gate_lane.py": crashing})
            bin_dir = _make_fake_gh(tmp)
            extra = {
                "FAKE_CLOSED_PRS": json.dumps([{"number": 5, "body": self.ORIGINAL_BODY}]),
                "FAKE_ORIGINAL_NUMBER": "5",
                "FAKE_ORIGINAL_JSON": json.dumps({"number": 5, "merged_at": "2999-01-01T00:00:00Z", "body": self.ORIGINAL_BODY}),
                "FAKE_ORIGINAL_FILES": "docs/guide.md",
                "FAKE_PR_CHANGES": "3\tdocs/guide.md",
            }
            result = _run(repo, bin_dir, body=self._body("new1", "new2"), files=["docs/guide.md"], extra_env=extra)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("small-fix lane check failed", result.stderr)

    def test_an_oversize_lane_pr_blocks_the_merge(self) -> None:
        result = self._run(lines=500)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("small-fix lane check failed", result.stderr)

    def test_a_reviewer_who_did_not_review_the_original_blocks_the_merge(self) -> None:
        result = self._run(body=self._body("new1", "ddd4"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("small-fix lane check failed", result.stderr)

    def _chain(self, fillers: int) -> list[dict]:
        """Two earlier lane PRs older than `fillers` unrelated closed PRs, so the 20-PR window cannot see them."""
        lane_body = self._body("ccc3", "ddd4").replace("sub-agent ccc3", "sub-agent eee5").replace("sub-agent ddd4", "sub-agent fff6")
        chain = [{"number": n, "body": lane_body, "merged_at": "2999-01-02T00:00:00Z", "updated_at": f"2999-01-0{n}T00:00:00Z"} for n in (3, 4)]
        noise = [{"number": 100 + i, "body": None, "updated_at": f"2999-02-{i % 28 + 1:02d}T{i // 28:02d}:00:00Z"} for i in range(fillers)]
        return [{"number": 5, "body": self.ORIGINAL_BODY, "merged_at": "2999-01-01T00:00:00Z", "updated_at": "2999-01-01T00:00:00Z"}] + chain + noise

    def test_a_third_lane_pr_is_fresh_even_when_its_chain_is_outside_the_cross_pr_window(self) -> None:
        result = self._run(closed=self._chain(30))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("fresh clean-context reviewer", result.stderr)

    def test_lane_prs_that_never_merged_are_not_chain_rounds(self) -> None:
        closed = self._chain(30)
        for pr in closed:
            if pr["number"] in (3, 4):
                pr["merged_at"] = None
        result = self._run(closed=closed)
        self.assertNotIn("fresh clean-context reviewer", result.stderr)

    def test_a_chain_list_that_stops_short_of_the_original_merge_fails_closed(self) -> None:
        result = self._run(closed=self._chain(120), merged_at="2998-01-01T00:00:00Z")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot be counted", result.stderr)

    def test_a_stale_original_blocks_the_merge(self) -> None:
        result = self._run(merged_at="2020-01-01T00:00:00Z")
        self.assertNotEqual(result.returncode, 0)

    def test_a_main_without_the_lane_script_blocks_a_lane_pr(self) -> None:
        result = self._run(omit_lane=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("carries no scripts/check_review_gate_lane.py", result.stderr)


class CrossPrReuseReachesTheWrapper(unittest.TestCase):
    """Dropping the closed-PR fetch, the `--cross-pr` call or its fold into the final decision must go red here."""

    SESSION = "https://example.invalid/session"

    def _body(self, standards_id: str, spec_id: str) -> str:
        return (
            "Ticket: Closes #1\n\n"
            f"Review: Standards: sub-agent {standards_id} of {self.SESSION}, build-tier, clean-context -- no findings. "
            f"Spec: sub-agent {spec_id} of {self.SESSION}, build-tier, clean-context -- no findings. "
            f"Self-review: {REAL_SELF_REVIEW}."
        )

    def _run(self, closed: list[dict], *, fail_on: str | None = None, files: tuple[str, ...] = ("docs/guide.md",)):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            extra = {"FAKE_CLOSED_PRS": json.dumps(closed)}
            if fail_on:
                extra["FAKE_FAIL_ON"] = fail_on
            return _run(repo, bin_dir, body=self._body("aaa1", "bbb2"), files=list(files), extra_env=extra)

    def test_a_sub_agent_that_reviewed_a_recent_closed_pr_blocks_the_merge(self) -> None:
        result = self._run([{"number": 3, "body": self._body("zzz9", "aaa1")}])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PR #3", result.stderr)
        self.assertIn("cross-PR sub-agent reuse check failed", result.stderr)

    def test_a_closed_pr_with_fresh_ids_and_a_null_body_passes(self) -> None:
        result = self._run([{"number": 3, "body": self._body("ccc3", "ddd4")}, {"number": 4, "body": None}])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no sub-agent is reused across PRs", result.stdout)

    def test_this_prs_own_number_in_the_list_is_ignored(self) -> None:
        result = self._run([{"number": 7, "body": self._body("aaa1", "bbb2")}])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_failed_closed_pr_fetch_blocks_the_merge(self) -> None:
        result = self._run([], fail_on="state=closed")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cross-PR sub-agent reuse check failed", result.stderr)

    def test_an_unparseable_closed_pr_list_blocks_the_merge_and_says_so(self) -> None:
        for served in ("not json", '{"message": "Bad credentials"}'):
            with self.subTest(served=served), tempfile.TemporaryDirectory() as tmp_str:
                tmp = Path(tmp_str)
                repo = _repo_with_origin(tmp)
                bin_dir = _make_fake_gh(tmp)
                result = _run(
                    repo, bin_dir, body=self._body("aaa1", "bbb2"), files=["docs/guide.md"],
                    extra_env={"FAKE_CLOSED_PRS": served},
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("could not list or read the recent closed PRs", result.stderr)

    def test_a_main_checker_without_the_cross_pr_mode_blocks_the_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            old_checker = tmp / "old_checker.py"
            old_checker.write_text("import sys\nsys.exit(2 if '--cross-pr' in sys.argv else 0)\n", encoding="utf-8")
            repo = _repo_with_origin(tmp, checker=old_checker)
            bin_dir = _make_fake_gh(tmp)
            result = _run(
                repo, bin_dir, body=self._body("aaa1", "bbb2"), files=["docs/guide.md"],
                extra_env={"FAKE_CLOSED_PRS": "[]"},
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cross-PR sub-agent reuse check failed", result.stderr)

    def test_the_cross_pr_check_still_runs_when_the_gate_check_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            result = _run(
                repo, bin_dir, body=self._body("aaa1", "bbb2").replace(REAL_SELF_REVIEW, "n/a"), files=["docs/guide.md"],
                extra_env={"FAKE_CLOSED_PRS": json.dumps([{"number": 3, "body": self._body("zzz9", "aaa1")}])},
            )
        self.assertIn("review gate check failed", result.stderr)
        self.assertIn("cross-PR sub-agent reuse check failed", result.stderr)

    def test_the_closed_list_is_requested_at_the_named_horizon(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            log = tmp / "gh.log"
            _run(repo, bin_dir, body=self._body("aaa1", "bbb2"), files=["docs/guide.md"], extra_env={"FAKE_GH_LOG": str(log)})
            requests = [line for line in log.read_text(encoding="utf-8").splitlines() if "state=closed" in line]
        self.assertEqual(len(requests), 1)
        self.assertIn("per_page=20", requests[0])

    def test_the_closed_list_is_the_most_recently_updated_whatever_the_creation_order(self) -> None:
        # The reusing PR is the most recently updated and created in the middle: twenty PRs were created
        # before it and twenty after, all updated earlier, so created-ascending, created-descending,
        # updated-ascending, or both ordering parameters dropped each fill the horizon with others.
        reuser = {"number": 3, "created_at": "2026-06-21", "updated_at": "2026-12-31", "body": self._body("zzz9", "aaa1")}
        others = [
            {"number": 100 + n, "created_at": f"2026-06-{n + 1:02d}" if n < 20 else f"2026-07-{n - 19:02d}",
             "updated_at": f"2026-08-{n % 28 + 1:02d}", "body": self._body(f"f{n:03d}", f"g{n:03d}")}
            for n in range(40)
        ]
        result = self._run([reuser, *others])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PR #3", result.stderr)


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


# A no-op stand-in for the real guard_rules.py: these tests exercise `check_review_gate.py`'s own
# feature-detect of a sibling `guard_rules.py`, not the mutation engine itself (covered by
# scripts/test_guard_rules.py), so this only needs to print the one summary line both checks look
# for and exit 0.
_STUB_GUARD_RULES = (
    "#!/usr/bin/env python3\n"
    "import sys\n"
    'print("guard-rules @ abc1234 (base def5678): 0 rules on changed lines: 0 red, 0 green, 0 manual; '
    'command: python3 scripts/guard_rules.py")\n'
    "sys.exit(0)\n"
)
_GUARD_RULES_EVIDENCE_TEMPLATE = "Evidence: <e>\n\nReview: Standards: <a> Spec: <b> Self-review: <c>\n"
_GUARD_RULES_REVIEW = "Review: Standards: sub-agent a1 of this thread, build-tier, clean-context -- no findings. Spec: sub-agent b2 of this thread, build-tier, clean-context -- no findings. Self-review: " + REAL_SELF_REVIEW


class GuardRulesEvidenceCheckReachesTheChecker(unittest.TestCase):
    """The `guard_rules.py` fetch must land in `$tmp` before `check_review_gate.py` runs, not only
    before the later mutation-run block: `check_review_gate.py`'s own Evidence-summary check feature-
    detects a sibling `guard_rules.py` by its presence next to itself at call time, so fetching it only
    later always left that detection seeing nothing, no matter what a guard-script PR's `Evidence:`
    line carried."""

    def _run(self, *, evidence: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            template = tmp / "guard-rules-template.md"
            template.write_text(_GUARD_RULES_EVIDENCE_TEMPLATE, encoding="utf-8")
            repo = _repo_with_origin(
                tmp,
                template=template,
                main_files={"scripts/guard_rules.py": _STUB_GUARD_RULES, "scripts/_git_env.py": "# stub, unused by the no-op guard_rules.py above\n", "scripts/run_guard_tests.py": "# stub\n"},
            )
            bin_dir = _make_fake_gh(tmp)
            body = f"Ticket: Closes #1\n\nEvidence: {evidence}\n\n{_GUARD_RULES_REVIEW}\n"
            return _run(repo, bin_dir, body=body, files=["scripts/example_guard.py"])

    def test_a_changed_guard_script_with_no_guard_rules_summary_blocks_the_merge(self) -> None:
        """Guard: red if the fetch-order bug recurs, since the checker would then see no sibling `guard_rules.py` and silently skip the Evidence check, letting this PR's missing summary through with exit 0."""
        result = self._run(evidence="ran the test suite, it passed.")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("no `guard_rules.py` summary line", result.stderr)

    def test_a_changed_guard_script_with_the_real_summary_line_passes(self) -> None:
        result = self._run(
            evidence="guard-rules @ abc1234 (base def5678): scripts/example_guard.py 1 rule on changed lines: 1 red, 0 green, 0 manual; command: python3 scripts/guard_rules.py"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_feature_detect_reads_origin_main_not_the_prs_own_checkout(self) -> None:
        """Guard: red if the feature-detect is changed to a local `[ -f scripts/guard_rules.py ]` check
        (the PR branch's own copy) instead of reading `$MAIN_REF`: a PR branch that deletes
        `guard_rules.py` from its own tree must not thereby escape the Evidence-summary check that
        `origin/main` still calls for."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            template = tmp / "guard-rules-template.md"
            template.write_text(_GUARD_RULES_EVIDENCE_TEMPLATE, encoding="utf-8")
            repo = _repo_with_origin(
                tmp,
                template=template,
                main_files={"scripts/guard_rules.py": _STUB_GUARD_RULES, "scripts/_git_env.py": "# stub, unused by the no-op guard_rules.py above\n", "scripts/run_guard_tests.py": "# stub\n"},
            )
            (repo / "scripts" / "guard_rules.py").unlink()
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "this PR branch drops its own guard_rules.py copy")
            bin_dir = _make_fake_gh(tmp)
            body = f"Ticket: Closes #1\n\nEvidence: ran the test suite, it passed.\n\n{_GUARD_RULES_REVIEW}\n"
            result = _run(repo, bin_dir, body=body, files=["scripts/example_guard.py"])
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("no `guard_rules.py` summary line", result.stderr)


class ClosingKeywordCheckReachesTheMergeGrade(unittest.TestCase):
    """The wrapper runs main's own `check_pr_closing_keywords.py` on the PR body, with main's own standing-tracker answers."""

    CHECKER = (ROOT / "scripts" / "check_pr_closing_keywords.py").read_text(encoding="utf-8")

    def _run(self, body: str, *, main_files: dict[str, str] | None = None, branch_edit: tuple[str, str] | None = None) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, main_files=main_files if main_files is not None else {"scripts/check_pr_closing_keywords.py": self.CHECKER})
            if branch_edit:
                (repo / branch_edit[0]).write_text(branch_edit[1], encoding="utf-8")
                _git(repo, "add", "-A")
                _git(repo, "commit", "-q", "-m", "branch edit")
            return _run(repo, _make_fake_gh(tmp), body=body, files=["docs/guide.md"])

    def test_a_keyword_outside_the_ticket_line_blocks_the_merge(self) -> None:
        """Guard: red if the wrapper stops running the checker or ignores its status."""
        result = self._run(PASSING_BODY + "\n\nThis does not close #5.\n")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("closing-keyword check failed", result.stderr)

    def test_a_clean_body_passes(self) -> None:
        result = self._run(PASSING_BODY)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_standing_tracker_in_mains_answers_blocks_a_closing_ticket_line(self) -> None:
        """Guard: red if the answers file is not handed to the checker."""
        files = {"scripts/check_pr_closing_keywords.py": self.CHECKER, ".copier-answers.yml": "_commit: v1\n_src_path: x\npost_merge_review_tracker: '6'\n"}
        body = PASSING_BODY.replace("Closes #1", "Closes #6")
        self.assertNotEqual(self._run(body, main_files=files).returncode, 0)

    def test_answers_blanked_on_the_pr_branch_do_not_excuse_a_closing_ticket_line(self) -> None:
        """Guard: red if the standing-tracker answers are read from the PR head instead of origin/main."""
        files = {"scripts/check_pr_closing_keywords.py": self.CHECKER, ".copier-answers.yml": "_commit: v1\n_src_path: x\npost_merge_review_tracker: '6'\n"}
        body = PASSING_BODY.replace("Closes #1", "Closes #6")
        result = self._run(
            body,
            main_files=files,
            branch_edit=(".copier-answers.yml", "_commit: v1\n_src_path: x\npost_merge_review_tracker: ''\n"),
        )
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("closing-keyword check failed", result.stderr)

    def test_a_main_with_no_checker_skips_the_check(self) -> None:
        result = self._run(PASSING_BODY + "\n\nThis does not close #5.\n", main_files={})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("closing-keyword check does not apply", result.stdout)

    def test_a_weakened_checker_on_the_pr_branch_does_not_excuse_the_body(self) -> None:
        """Guard: red if the checker is read from the PR head instead of origin/main."""
        result = self._run(
            PASSING_BODY + "\n\nThis does not close #5.\n",
            branch_edit=("scripts/check_pr_closing_keywords.py", "import sys\nsys.exit(0)\n"),
        )
        self.assertNotEqual(result.returncode, 0, result.stdout)


_MATCH_MODEL = "| T1 | B1 | Tampering | a thing | `scripts/example_tool.py`; `read_the_thing` | c | t | r |\n"


class SecurityDocsMatchReachesTheChecker(unittest.TestCase):
    """The wrapper hands the checker the rows matched by path and by changed identifier, from main's own matcher and model."""

    def _run(self, *, model: str = _MATCH_MODEL, files: list[str] | None = None, branch_edit: tuple[str, str] | None = None) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp,
                main_files={
                    "scripts/threat_model_match.py": (ROOT / "scripts" / "threat_model_match.py").read_text(encoding="utf-8"),
                    "docs/security/threat-model.md": model,
                },
            )
            if branch_edit:
                (repo / "scripts").mkdir(exist_ok=True)
                (repo / branch_edit[0]).write_text(branch_edit[1], encoding="utf-8")
                _git(repo, "add", "-A")
                _git(repo, "commit", "-q", "-m", "branch edit")
            bin_dir = _make_fake_gh(tmp)
            return _run(repo, bin_dir, body=PASSING_BODY, files=files or ["docs/guide.md"])

    def test_a_changed_path_a_row_names_is_reported(self) -> None:
        """Guard: red if the path-level match did not reach the output."""
        result = self._run(files=["scripts/example_tool.py"])
        self.assertIn("threat-model rows matched: T1", result.stdout)

    def test_a_changed_identifier_a_row_names_is_reported(self) -> None:
        """Guard: red if the diff was not read for the identifier-level match."""
        result = self._run(branch_edit=("scripts/other.py", "read_the_thing()\n"))
        self.assertIn("threat-model rows matched: T1", result.stdout)

    def test_an_unrelated_change_reports_no_rows(self) -> None:
        result = self._run()
        self.assertIn("threat-model rows matched: \n", result.stdout + "\n")

    def test_the_branchs_own_threat_model_is_not_the_one_matched(self) -> None:
        """Guard: red if the model were read from the PR head, letting a PR delete a row it matches."""
        result = self._run(files=["scripts/example_tool.py"], branch_edit=("docs/security/threat-model.md", ""))
        self.assertIn("threat-model rows matched: T1", result.stdout)

    def test_a_main_without_the_matcher_skips_the_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"])
        self.assertIn("Security docs: match does not apply here", result.stdout)


_ALWAYS_PASSES_CHECKER = "import sys\nsys.exit(0)\n"
_SECURITY_DOCS_TEMPLATE = "Security docs: <one of the shapes>\n\nReview: Standards: <a> Spec: <b> Self-review: <c>\n"
_ALWAYS_FAILS = "import sys\nsys.exit(1)\n"
_FAILING_DIFF_GIT = textwrap.dedent(
    """\
    #!/bin/sh
    for arg in "$@"; do
      if [ "$arg" = diff ]; then exit 1; fi
    done
    exec /usr/bin/git "$@"
    """
)


class SecurityDocsRowsAreGradedAtTheMerge(unittest.TestCase):
    """The checker grades `Security docs:` against the rows the wrapper hands it, and a failed match or diff stops the merge.

    The checker's rule is dated, so each test serves a copy of it switched on; the PR's only
    match is by changed identifier, which only the wrapper's own diff-based hand-off can supply.
    """

    SECURITY_DOCS = "Security docs: none matched\n\n"

    def _run(self, *, matcher: str | None = None, failing_diff: bool = False, security_docs: str | None = None) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            source = CHECKER.read_text(encoding="utf-8")
            switched_on = source.replace("SECURITY_DOCS_REQUIRED_FROM = date(2026, 12, 20)", "SECURITY_DOCS_REQUIRED_FROM = date(2000, 1, 1)")
            self.assertNotEqual(source, switched_on, "the checker's switch-on date line moved; update this test")
            checker = tmp / "check_review_gate.py"
            checker.write_text(switched_on, encoding="utf-8")
            template = tmp / "security-docs-template.md"
            template.write_text(_SECURITY_DOCS_TEMPLATE, encoding="utf-8")
            repo = _repo_with_origin(
                tmp,
                checker=checker,
                template=template,
                main_files={
                    "scripts/threat_model_match.py": matcher if matcher is not None else (ROOT / "scripts" / "threat_model_match.py").read_text(encoding="utf-8"),
                    "docs/security/threat-model.md": _MATCH_MODEL,
                },
            )
            (repo / "scripts").mkdir(exist_ok=True)
            (repo / "scripts" / "other.py").write_text("read_the_thing()\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "branch edit")
            bin_dir = _make_fake_gh(tmp)
            if failing_diff:
                git = bin_dir / "git"
                git.write_text(_FAILING_DIFF_GIT, encoding="utf-8")
                git.chmod(git.stat().st_mode | stat.S_IEXEC)
            body = PASSING_BODY.replace("Review:", (security_docs or self.SECURITY_DOCS) + "Review:", 1)
            return _run(repo, bin_dir, body=body, files=["scripts/other.py"])

    def test_a_row_the_diff_matches_is_graded_against_a_none_matched_field(self) -> None:
        """Guard: red if the wrapper stopped passing the checker `--threat-model` and `--matched-rows`, so rows were never graded."""
        result = self._run()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("says none matched", result.stdout + result.stderr)

    def test_a_field_that_names_the_matched_row_passes(self) -> None:
        """Control: the same PR with a truthful field clears, so the red cases above and below are the rows' doing."""
        result = self._run(security_docs="Security docs: rows T1 matched \u2014 still true: T1 reads the same\n\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_failing_matcher_stops_the_merge(self) -> None:
        """Guard: red if a crashed matcher left an empty rows file and `none matched` passed."""
        result = self._run(matcher=_ALWAYS_FAILS)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("the threat-model match failed; do not merge", result.stderr)

    def test_a_failing_diff_stops_the_merge(self) -> None:
        """Guard: red if a failed diff left the matcher an empty diff, so an identifier-only match was lost."""
        result = self._run(failing_diff=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("could not diff the PR head against its merge base for the threat-model match; do not merge", result.stderr)


def _advance_main(tmp: Path, repo: Path, files: dict[str, str]) -> None:
    """Commit `files` on `origin/main` after the branch point, so the branch no longer sits at main's tip."""
    seed = tmp / "seed"
    for path, text in files.items():
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(text, encoding="utf-8")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-q", "-m", "main moves on")
    _git(seed, "push", "-q", str(tmp / "origin.git"), "main")
    _git(repo, "fetch", "-q", "origin", "main")


class MergeBaseConsumersIgnoreMainOnlyChanges(unittest.TestCase):
    """Both `merge_base` consumers in the wrapper that run in `--draft` too read the PR's own change, not main's later ones."""

    def test_a_main_only_change_a_row_names_is_not_matched_against_the_pr(self) -> None:
        """Guard: red if the threat-model matcher's diff reads main's tip, so a main-only change matches a row against this PR."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp,
                main_files={
                    "scripts/threat_model_match.py": (ROOT / "scripts" / "threat_model_match.py").read_text(encoding="utf-8"),
                    "docs/security/threat-model.md": _MATCH_MODEL,
                    "scripts/example_tool.py": "x = 1\n",
                },
            )
            _advance_main(tmp, repo, {"scripts/example_tool.py": "read_the_thing()\n"})
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"])
        self.assertIn("threat-model rows matched: \n", result.stdout + "\n")
        self.assertNotIn("threat-model rows matched: T1", result.stdout)

    def test_a_forge_file_main_changed_after_the_branch_point_is_not_the_prs_change(self) -> None:
        """Guard: red if the overrides-log range starts at main's tip, so main's later edit to a logged file reads as the PR's unlogged change."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, logged_divergence=True)
            _advance_main(tmp, repo, {FORGE_FILE: "ours again\n"})
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["README.md"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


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

    def test_a_branch_git_helper_cannot_stand_in_for_the_overrides_checkers_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            _commit_edit(repo)
            (repo / "scripts" / "_git_subprocess.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"])
        self.assertEqual(result.returncode, 1, result.stdout)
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


class CoverageBaselineReachesTheChecker(unittest.TestCase):
    """Dropping the baseline fetch from `origin/main` must go red here: the `Tests:` field is graded against main's baseline."""

    TEMPLATE = "Tests: <t>\n\nReview: Standards: <a> Spec: <b> Self-review: <c>\n"
    BASELINE = json.dumps({"modules": {"tools/cli.py": 90}})

    def _run_with(
        self, main_files: dict[str, str] | None, tests: str, branch_files: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            template = tmp / "tests-template.md"
            template.write_text(self.TEMPLATE, encoding="utf-8")
            # A checker copy switched on in the past, so the case does not depend on today's date.
            checker = tmp / "checker.py"
            checker.write_text(
                re.sub(r"^GOVERNED_FIELDS_REQUIRED_FROM = .*$", "GOVERNED_FIELDS_REQUIRED_FROM = date(2000, 1, 1)", CHECKER.read_text(encoding="utf-8"), flags=re.MULTILINE),
                encoding="utf-8",
            )
            repo = _repo_with_origin(tmp, template=template, checker=checker, main_files=main_files)
            for path, text in (branch_files or {}).items():
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text(text, encoding="utf-8")
            if branch_files:
                _git(repo, "add", "-A")
                _git(repo, "commit", "-q", "-m", "branch copies")
            body = f"Tests: {tests}\n\n" + PASSING_BODY.split("\n\n", 1)[1]
            return _run(repo, _make_fake_gh(tmp), body=body, files=["tools/cli.py"])

    def _served(self) -> dict[str, str]:
        return {
            "scripts/coverage_baseline.json": self.BASELINE,
            "scripts/check_coverage_baseline.py": (ROOT / "scripts" / "check_coverage_baseline.py").read_text(encoding="utf-8"),
        }

    def test_a_listed_module_missing_from_the_tests_field_stops_the_merge(self) -> None:
        result = self._run_with(self._served(), "pytest: 3 passed")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("tools/cli.py: baseline <pct>", result.stderr)

    def test_an_entry_for_the_module_passes(self) -> None:
        result = self._run_with(self._served(), "tools/cli.py: baseline 90% \u2192 branch 91%")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_repo_with_no_baseline_on_main_still_passes(self) -> None:
        result = self._run_with(None, "pytest: 3 passed")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_branch_baseline_that_drops_the_module_does_not_excuse_the_tests_field(self) -> None:
        """Guard: red if `coverage_baseline.json` is read from the working tree."""
        result = self._run_with(self._served(), "pytest: 3 passed", {"scripts/coverage_baseline.json": json.dumps({"modules": {}})})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("tools/cli.py: baseline <pct>", result.stderr)

    def test_a_baseline_on_main_without_its_script_stops_the_merge(self) -> None:
        served = self._served()
        del served["scripts/check_coverage_baseline.py"]
        result = self._run_with(served, "tools/cli.py: baseline 90% \u2192 branch 91%")
        self.assertNotEqual(result.returncode, 0)


class BranchCopiesOfGradedInputsAreIgnored(unittest.TestCase):
    """The coverage baseline, PR template and model tiers are read from `origin/main`: the PR branch's own copy must not decide."""

    def _commit_on_branch(self, repo: Path, files: dict[str, str]) -> None:
        for path, text in files.items():
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(text, encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "branch copies")

    def test_a_branch_template_with_an_extra_field_does_not_fail_a_body_main_accepts(self) -> None:
        """Guard: red if the PR template is read from the working tree."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            self._commit_on_branch(repo, {".github/pull_request_template.md": "Zzz: <required only on this branch>\n\n" + REVIEW_ONLY_TEMPLATE_TEXT})
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_branch_tiers_file_with_no_families_does_not_break_a_body_main_accepts(self) -> None:
        """Guard: red if the model-tier mapping is read from the working tree."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            self._commit_on_branch(repo, {".forge/model-tiers.md": "No model families are named here.\n"})
            result = _run(repo, _make_fake_gh(tmp), body=PASSING_BODY, files=["docs/guide.md"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("could not read any model family", result.stderr)


DONATION_BODY = "Policy: acme/primary@abc1234\n\nReview: donation; reviewed once in the primary repo (SDLC-124)\n"
DONATION_REF = "forge-donation/0123456789ab"
GUARD = "scripts/guard.py"
GATE_DOC = ".forge/review-gate.md"


def _primary_checkout(tmp: Path, *, donated: tuple[str, ...] = (GUARD, GATE_DOC), files: dict[str, str] | None = None) -> Path:
    """A primary repo at tmp/primary whose origin names acme/primary, with tiers, donated list and files on origin/main."""
    bare = tmp / "acme" / "primary.git"
    bare.parent.mkdir()
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], env=clean_git_env(), check=True)
    primary = tmp / "primary"
    primary.mkdir()
    _git(primary, "init", "-q", "-b", "main")
    _git(primary, "config", "user.email", "test@example.com")
    _git(primary, "config", "user.name", "Test")
    _git(primary, "remote", "add", "origin", str(bare))
    contents = {
        "forge-values.yml": "role: 'primary'\n",
        ".forge/model-tiers.md": TIERS.read_text(encoding="utf-8"),
        ".forge/donated-files.txt": "".join(f"{path}\n" for path in donated),
        GUARD: "guard v1\n",
        GATE_DOC: "gate doc v1\n",
        **(files or {}),
    }
    for path, text in contents.items():
        (primary / path).parent.mkdir(parents=True, exist_ok=True)
        (primary / path).write_text(text, encoding="utf-8")
    _git(primary, "add", "-A")
    _git(primary, "commit", "-q", "-m", "primary")
    _git(primary, "push", "-q", "origin", "main")
    _git(primary, "fetch", "-q", "origin", "main")
    return primary


def _plant_replace(primary: Path, path: str, text: str) -> None:
    """Replace the blob of `path` on the primary's origin/main with `text`, so a read that honours replace refs sees it."""
    env = clean_git_env()
    real = subprocess.run(["git", "rev-parse", f"origin/main:{path}"], cwd=primary, env=env, check=True, capture_output=True, text=True).stdout.strip()
    fake = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=primary, env=env, check=True, capture_output=True, text=True, input=text).stdout.strip()
    _git(primary, "replace", real, fake)


class CompanionRole(unittest.TestCase):
    """The companion pre-merge gate (ADR-0019): no overrides step, tiers and list from the primary's origin/main, donation byte check."""

    VALUES = "role: 'companion'\nprimary_repo: 'acme/primary'\nprimary_path: '../primary'\n"
    TIERS_PATH = ".forge/model-tiers.md"
    LIST_PATH = ".forge/donated-files.txt"

    def _run(
        self, *, body: str = DONATION_BODY, files: list[str] | None = None, head: dict[str, str | None] | None = None,
        primary_files: dict[str, str] | None = None, donated: tuple[str, ...] = (GUARD, GATE_DOC), head_ref: str = DONATION_REF,
        values: str | None = None, with_primary: bool = True, primary_edit=None, later_head_edit: dict[str, str] | None = None,
        head_repo: str | None = None,
    ) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str).resolve()
            if with_primary:
                primary = _primary_checkout(tmp, donated=donated, files=primary_files)
                if primary_edit:
                    primary_edit(primary)
            repo = _repo_with_origin(
                tmp, omit=("scripts/check_forge_overrides_log.py", "scripts/bootstrap.py", ".forge/model-tiers.md"),
                main_files={
                    "forge-values.yml": values or self.VALUES,
                    "scripts/check_donated_files.py": (ROOT / "scripts" / "check_donated_files.py").read_text(encoding="utf-8"),
                },
            )
            for path, text in (head or {GUARD: "guard v1\n", GATE_DOC: "gate doc v1\n"}).items():
                if text is None:
                    continue
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text(text, encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "donate")
            pr_head = _sha(repo)
            for path, text in (later_head_edit or {}).items():
                (repo / path).write_text(text, encoding="utf-8")
                _git(repo, "commit", "-q", "-am", "later work in the merger's checkout")
            return _run(
                repo, _make_fake_gh(tmp), body=body, files=[GUARD, GATE_DOC] if files is None else files,
                head_sha=pr_head, extra_env={"FAKE_PR_HEAD_REF": head_ref, **({"FAKE_PR_HEAD_REPO": head_repo} if head_repo else {})},
            )

    WITHDRAWN = ".github/workflows/lint.yml"

    def test_a_withdrawal_that_removes_the_withdrawn_file_passes(self) -> None:
        result = self._run(donated=(GUARD, GATE_DOC, f"!{self.WITHDRAWN}"), files=[self.WITHDRAWN])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("every withdrawn file is absent", result.stdout)

    def test_a_withdrawal_pr_whose_head_still_holds_the_withdrawn_file_is_refused(self) -> None:
        head = {GUARD: "guard v1\n", GATE_DOC: "gate doc v1\n", self.WITHDRAWN: "old\n"}
        result = self._run(donated=(GUARD, GATE_DOC, f"!{self.WITHDRAWN}"), files=[self.WITHDRAWN], head=head)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("withdrawn by the primary, still present", result.stderr)

    def test_a_file_that_is_neither_donated_nor_withdrawn_is_still_refused(self) -> None:
        result = self._run(donated=(GUARD, GATE_DOC, f"!{self.WITHDRAWN}"), files=["src/app.py"])
        self.assertNotEqual(result.returncode, 0)

    def test_an_identical_donation_passes_without_the_overrides_step(self) -> None:
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("overrides-log check is primary-only", result.stdout)
        self.assertIn("every donation file equals the primary's origin/main copy", result.stdout)

    def _donation_with_planted(self, path: str, text: str) -> subprocess.CompletedProcess:
        return self._run(head={GUARD: "guard v1\n", GATE_DOC: "gate doc v1\n", path: text})

    def test_a_branch_copy_of_the_primary_locating_checker_is_ignored(self) -> None:
        result = self._donation_with_planted("scripts/check_donated_files.py", "import sys\nsys.exit(1)\n")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_branch_copy_of_the_git_helper_is_ignored_by_the_companion_checker(self) -> None:
        result = self._donation_with_planted("scripts/_git_subprocess.py", "raise SystemExit(1)\n")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_tiers_and_list_come_from_the_primarys_origin_main_not_its_working_tree(self) -> None:
        def dirty(primary: Path) -> None:
            (primary / ".forge" / "donated-files.txt").write_text("", encoding="utf-8")
            (primary / ".forge" / "model-tiers.md").write_text("", encoding="utf-8")
            (primary / GUARD).write_text("working tree edit\n", encoding="utf-8")

        result = self._run(primary_edit=dirty)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_head_side_is_the_pr_head_commit_not_the_mergers_checkout(self) -> None:
        result = self._run(later_head_edit={GUARD: "guard v9\n"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("every donation file equals the primary's origin/main copy", result.stdout)

    def test_the_primary_side_is_its_origin_main_not_its_checked_out_branch(self) -> None:
        def move_branch(primary: Path) -> None:
            (primary / GUARD).write_text("unpushed local edit\n", encoding="utf-8")
            _git(primary, "commit", "-q", "-am", "local work, never pushed")

        result = self._run(primary_edit=move_branch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("every donation file equals the primary's origin/main copy", result.stdout)

    def _commit_on_primary(self, primary: Path, path: str, text: str | None, *, push: bool) -> None:
        target = primary / path
        if text is None:
            _git(primary, "rm", "-q", path)
        else:
            target.write_text(text, encoding="utf-8")
            _git(primary, "add", path)
        _git(primary, "commit", "-q", "-m", f"edit {path}")
        if push:
            _git(primary, "push", "-q", "origin", "main")
            _git(primary, "fetch", "-q", "origin", "main")

    def test_the_tiers_and_list_come_from_origin_main_not_a_local_commit_on_the_primarys_branch(self) -> None:
        for path, text in ((self.TIERS_PATH, "no families here\n"), (self.LIST_PATH, "other.py\n")):
            with self.subTest(path=path):
                result = self._run(primary_edit=lambda primary: self._commit_on_primary(primary, path, text, push=False))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("every donation file equals the primary's origin/main copy", result.stdout)

    def test_a_replace_ref_on_the_donated_list_or_tiers_is_not_honoured(self) -> None:
        for path, swapped in ((self.LIST_PATH, "other.py\n"), (self.TIERS_PATH, "no families here\n")):
            with self.subTest(path=path):
                result = self._run(primary_edit=lambda primary: _plant_replace(primary, path, swapped))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("every donation file equals the primary's origin/main copy", result.stdout)

    def test_a_graded_file_missing_from_the_primarys_origin_main_stops_the_merge_naming_the_read(self) -> None:
        for path in (self.TIERS_PATH, self.LIST_PATH):
            with self.subTest(path=path):
                result = self._run(primary_edit=lambda primary: self._commit_on_primary(primary, path, None, push=True))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"could not read {path} from the primary's origin/main", result.stderr)

    def test_an_empty_graded_file_on_the_primarys_origin_main_stops_the_merge_naming_it(self) -> None:
        for path in (self.TIERS_PATH, self.LIST_PATH):
            with self.subTest(path=path):
                result = self._run(primary_edit=lambda primary: self._commit_on_primary(primary, path, "", push=True))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"{path} from the primary's origin/main came back empty", result.stderr)

    def test_a_one_byte_difference_blocks_the_merge_and_is_named(self) -> None:
        result = self._run(head={GUARD: "guard v2\n", GATE_DOC: "gate doc v1\n"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"  {GUARD}\n", result.stderr)
        self.assertNotIn(f"  {GATE_DOC}", result.stderr)
        self.assertIn("donation byte check failed", result.stderr)

    def _advance_primary_origin(self, primary: Path) -> None:
        """Push a new GUARD to the primary's bare origin from a second clone, leaving the primary's own origin/main ref stale."""
        other = primary.parent / "other-clone"
        subprocess.run(["git", "clone", "-q", str(primary.parent / "acme" / "primary.git"), str(other)], env=clean_git_env(), check=True, capture_output=True)
        _git(other, "config", "user.email", "test@example.com")
        _git(other, "config", "user.name", "Test")
        (other / GUARD).write_text("guard v2\n", encoding="utf-8")
        _git(other, "commit", "-q", "-am", "advance")
        _git(other, "push", "-q", "origin", "main")

    def test_a_stale_local_primary_ref_is_fetched_first_so_an_older_donation_fails(self) -> None:
        result = self._run(primary_edit=self._advance_primary_origin)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"  {GUARD}\n", result.stderr)

    def test_a_donation_equal_to_the_advanced_primary_passes_after_the_fetch(self) -> None:
        result = self._run(primary_edit=self._advance_primary_origin, head={GUARD: "guard v2\n", GATE_DOC: "gate doc v1\n"})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_an_unreachable_primary_origin_stops_the_merge(self) -> None:
        def break_origin(primary: Path) -> None:
            shutil.rmtree(primary.parent / "acme" / "primary.git")

        result = self._run(primary_edit=break_origin)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not fetch the primary's main", result.stderr)

    def test_a_file_off_the_donated_list_is_refused_by_the_checker(self) -> None:
        result = self._run(donated=(GUARD,))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"{GATE_DOC} is not on the primary's donated-files list", result.stderr)

    def test_a_donation_body_on_a_non_donation_branch_is_refused(self) -> None:
        result = self._run(head_ref="add-export-retry")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("forge-donation/", result.stderr)

    def test_a_donation_from_a_fork_is_refused_though_its_branch_is_named_for_one(self) -> None:
        result = self._run(head_repo="stranger/project")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("forge-donation/", result.stderr)

    def test_a_donation_whose_head_repository_is_gone_is_refused(self) -> None:
        result = self._run(head_repo="null")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("forge-donation/", result.stderr)

    def test_a_fork_branch_with_a_session_shaped_name_is_not_a_donation(self) -> None:
        result = self._run(
            body="Policy: acme/primary@abc1234\n\n" + PASSING_BODY, files=["docs/guide.md"], head={"docs/guide.md": "x\n"},
            head_ref="claude/setup-skills-x7k2qp", head_repo="stranger/project",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("donation", result.stdout)

    def test_a_missing_primary_stops_the_merge(self) -> None:
        result = self._run(with_primary=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not verify the primary repo checkout", result.stderr)

    def test_a_primary_with_the_wrong_origin_stops_the_merge(self) -> None:
        result = self._run(values=self.VALUES.replace("acme/primary", "acme/other"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not verify the primary repo checkout", result.stderr)

    def test_the_primary_is_located_from_mains_values_not_the_pr_head(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str).resolve()
            _primary_checkout(tmp)
            repo = _repo_with_origin(
                tmp, omit=("scripts/check_forge_overrides_log.py", "scripts/bootstrap.py", ".forge/model-tiers.md"),
                main_files={"forge-values.yml": self.VALUES, "scripts/check_donated_files.py": (ROOT / "scripts" / "check_donated_files.py").read_text(encoding="utf-8")},
            )
            (repo / "forge-values.yml").write_text("role: 'companion'\nprimary_repo: 'acme/primary'\nprimary_path: '../nowhere'\n", encoding="utf-8")
            for path, text in ((GUARD, "guard v1\n"), (GATE_DOC, "gate doc v1\n")):
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text(text, encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "donate")
            result = _run(repo, _make_fake_gh(tmp), body=DONATION_BODY, files=[GUARD, GATE_DOC], extra_env={"FAKE_PR_HEAD_REF": DONATION_REF})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_non_donation_pr_in_a_companion_gets_no_byte_check(self) -> None:
        result = self._run(body="Policy: acme/primary@abc1234\n\n" + PASSING_BODY, files=["docs/guide.md"], head={"docs/guide.md": "x\n"}, head_ref="add-export-retry")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("donation file", result.stdout + result.stderr)


class PrimaryRoleRunsTheOverridesStep(unittest.TestCase):
    def test_a_donation_body_in_the_primary_role_is_refused_and_overrides_still_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, main_files={"forge-values.yml": "role: 'primary'\n", "scripts/forge_values.py": (ROOT / "scripts" / "forge_values.py").read_text(encoding="utf-8")})
            result = _run(repo, _make_fake_gh(tmp), body=DONATION_BODY, files=["docs/guide.md"], extra_env={"FAKE_PR_HEAD_REF": DONATION_REF})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("companion role", result.stderr)
        self.assertNotIn("primary-only", result.stdout)

    def test_a_normal_pr_on_a_donation_shaped_branch_in_the_primary_role_gets_no_byte_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp, main_files={"forge-values.yml": "role: 'primary'\n", "scripts/forge_values.py": (ROOT / "scripts" / "forge_values.py").read_text(encoding="utf-8")})
            result = _run(repo, _make_fake_gh(tmp), body="Policy: acme/primary@abc1234\n\n" + PASSING_BODY, files=["docs/guide.md"], extra_env={"FAKE_PR_HEAD_REF": DONATION_REF})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("every donation file equals the primary's origin/main copy", result.stdout)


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

    def test_every_local_module_the_gate_checker_reaches_is_fetched_from_main(self) -> None:
        """Guard: red if the gate checker gains a sibling import or file load the wrapper does not fetch."""
        script = CHECK.read_text(encoding="utf-8")
        text = CHECKER.read_text(encoding="utf-8")
        reached = {name for name in re.findall(r"^\s*import\s+(\w+)", text, re.MULTILINE) if (ROOT / "scripts" / f"{name}.py").exists()}
        reached |= set(re.findall(r"""scripts_dir / ["'](\w+)\.py["']""", text))
        self.assertIn("forge_values", reached)
        self.assertIn("check_coverage_baseline", reached)
        for name in reached:
            self.assertIn(f"fetch_from_main scripts/{name}.py", script)


# A stand-in for the real `scripts/guard_rules.py`: exits 1 if a `TRIGGER_RED` marker file sits in its
# cwd (the worktree the wrapper checks out at the PR head), else 0, and always records its own argv and
# cwd so a test can confirm `--base` and the worktree location without re-testing guard_rules.py's own
# rule logic (covered by scripts/test_guard_rules.py).
_FAKE_GUARD_RULES = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import os
    import sys
    from pathlib import Path

    log = os.environ.get("FAKE_GUARD_RULES_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            argv = sys.argv[1:]
            evidence = Path(argv[argv.index("--evidence") + 1]).read_text(encoding="utf-8") if "--evidence" in argv else "<none>"
            handle.write(f"argv={' '.join(argv)} cwd={os.getcwd()} evidence={evidence!r}\\n")
    sys.exit(1 if Path("TRIGGER_RED").exists() else 0)
    """
)


_RUNNER_PROBE_GUARD_RULES = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import os
    import sys
    from pathlib import Path

    log = os.environ.get("FAKE_GUARD_RULES_LOG")
    if log:
        Path(log).write_text((Path(__file__).resolve().parent / "run_guard_tests.py").read_text(encoding="utf-8"), encoding="utf-8")
    sys.exit(0)
    """
)




_FAILING_WORKTREE_GIT = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import os
    import sys

    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "worktree" and args[1] == "add":
        print("fake git: simulated worktree add failure", file=sys.stderr)
        sys.exit(1)
    os.execv("/usr/bin/git", ["git", *args])
    """
)


def _make_failing_worktree_git(bin_dir: Path) -> None:
    """A `git` ahead of the real one on PATH whose `worktree add` always fails; every other
    subcommand runs the real git, via `os.execv`."""
    spy = bin_dir / "git"
    spy.write_text(_FAILING_WORKTREE_GIT, encoding="utf-8")
    spy.chmod(spy.stat().st_mode | stat.S_IEXEC)


class GuardRulesPreMergeRun(unittest.TestCase):
    """Dropping the invocation, running it against the PR branch's own copy instead of origin/main's,
    or not failing closed on its exit code must go red here."""

    def test_a_pr_with_no_guard_rules_py_on_main_passes_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no scripts/guard_rules.py on origin/main", result.stdout)

    def test_a_clean_guard_rules_run_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp, main_files={"scripts/guard_rules.py": _FAKE_GUARD_RULES, "scripts/_git_env.py": "# stand-in\n", "scripts/run_guard_tests.py": "# stand-in\n"}
            )
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("review gate clears", result.stdout)

    def test_a_green_changed_line_rule_refuses_the_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp, main_files={"scripts/guard_rules.py": _FAKE_GUARD_RULES, "scripts/_git_env.py": "# stand-in\n", "scripts/run_guard_tests.py": "# stand-in\n"}
            )
            (repo / "TRIGGER_RED").write_text("x\n", encoding="utf-8")
            _git(repo, "add", "TRIGGER_RED")
            _git(repo, "commit", "-q", "-m", "trigger")
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("guard_rules.py pre-merge run failed", result.stderr)

    def test_runs_from_origin_mains_copy_not_the_pr_branchs(self) -> None:
        """A PR branch that weakens guard_rules.py to always pass must not be trusted."""
        weakened = "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n"
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp, main_files={"scripts/guard_rules.py": _FAKE_GUARD_RULES, "scripts/_git_env.py": "# stand-in\n", "scripts/run_guard_tests.py": "# stand-in\n"}
            )
            (repo / "TRIGGER_RED").write_text("x\n", encoding="utf-8")
            (repo / "scripts").mkdir(exist_ok=True)
            (repo / "scripts" / "guard_rules.py").write_text(weakened, encoding="utf-8")
            _git(repo, "add", "TRIGGER_RED", "scripts/guard_rules.py")
            _git(repo, "commit", "-q", "-m", "weaken")
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("guard_rules.py pre-merge run failed", result.stderr)

    def test_the_runner_beside_guard_rules_is_mains_copy_not_the_pr_branchs(self) -> None:
        """Guard: red if the runner guard_rules.py runs its module-scope tests with came from the PR head."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp,
                main_files={
                    "scripts/guard_rules.py": _RUNNER_PROBE_GUARD_RULES,
                    "scripts/_git_env.py": "# stand-in\n",
                    "scripts/run_guard_tests.py": "# main's runner\n",
                },
            )
            (repo / "scripts").mkdir(exist_ok=True)
            (repo / "scripts" / "run_guard_tests.py").write_text("# the PR head's runner\n", encoding="utf-8")
            _git(repo, "add", "scripts/run_guard_tests.py")
            _git(repo, "commit", "-q", "-m", "replace the runner")
            bin_dir = _make_fake_gh(tmp)
            log = tmp / "runner.log"
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"], extra_env={"FAKE_GUARD_RULES_LOG": str(log)})
            seen = log.read_text(encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen, "# main's runner\n")

    def test_the_pr_body_is_passed_as_the_evidence_file(self) -> None:
        """Guard: red if the wrapper stopped passing `--evidence <PR body>` to the helper."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp, main_files={"scripts/guard_rules.py": _FAKE_GUARD_RULES, "scripts/_git_env.py": "# stand-in\n", "scripts/run_guard_tests.py": "# stand-in\n"}
            )
            bin_dir = _make_fake_gh(tmp)
            log = tmp / "guard_rules.log"
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"], extra_env={"FAKE_GUARD_RULES_LOG": str(log)})
            log_text = log.read_text(encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--evidence ", log_text)
        self.assertIn(repr(PASSING_BODY)[1:40], log_text)

    def test_the_cache_dir_passed_is_under_the_merger_checkouts_git_dir(self) -> None:
        """Guard: red if `--cache-dir` is dropped, or points into the head worktree that holds PR-head code."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp, main_files={"scripts/guard_rules.py": _FAKE_GUARD_RULES, "scripts/_git_env.py": "# stand-in\n", "scripts/run_guard_tests.py": "# stand-in\n"}
            )
            bin_dir = _make_fake_gh(tmp)
            log = tmp / "guard_rules.log"
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"], extra_env={"FAKE_GUARD_RULES_LOG": str(log)})
            log_text = log.read_text(encoding="utf-8")
            expected = (repo.resolve() / ".git" / "guard-rules-cache").as_posix()
            cwd = log_text.split(" cwd=")[1].split(" evidence=")[0]
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(log_text, re.escape(f"--cache-dir {expected}") + r"(\s|$)")  # the whole name, not a prefix of it
        self.assertFalse(expected.startswith(cwd))

    def test_the_base_passed_is_the_merge_base_with_origin_main(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp, main_files={"scripts/guard_rules.py": _FAKE_GUARD_RULES, "scripts/_git_env.py": "# stand-in\n", "scripts/run_guard_tests.py": "# stand-in\n"}
            )
            bin_dir = _make_fake_gh(tmp)
            log = tmp / "guard_rules.log"
            merge_base = subprocess.run(
                ["git", "merge-base", "origin/main", "HEAD"], cwd=repo, env=clean_git_env(), check=True, capture_output=True, text=True
            ).stdout.strip()
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"], extra_env={"FAKE_GUARD_RULES_LOG": str(log)})
            log_text = log.read_text(encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"--base {merge_base}", log_text)

    def test_the_worktree_is_checked_out_at_the_pr_head_not_the_mergers_own_later_local_head(self) -> None:
        """Guard: red if the `$head_sha` worktree target in the `git worktree add` call were changed
        to `HEAD` -- the merger's own checkout can move past the PR's head (here, by a further local
        commit) while the PR's own head stays clean."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp, main_files={"scripts/guard_rules.py": _FAKE_GUARD_RULES, "scripts/_git_env.py": "# stand-in\n", "scripts/run_guard_tests.py": "# stand-in\n"}
            )
            pr_head_sha = _sha(repo)
            # A further local commit, moving the merger's own local HEAD past the PR's head; the real
            # script must still check out `pr_head_sha`'s own tree, which carries no TRIGGER_RED.
            (repo / "TRIGGER_RED").write_text("x\n", encoding="utf-8")
            _git(repo, "add", "TRIGGER_RED")
            _git(repo, "commit", "-q", "-m", "a later local commit, not part of the PR")
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"], head_sha=pr_head_sha)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("review gate clears", result.stdout)

    def test_a_worktree_creation_failure_refuses_the_merge(self) -> None:
        """Guard: red if the worktree-failure branch's `guard_rules_status=1` were changed to `0`,
        failing the merge open instead of closed."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(
                tmp, main_files={"scripts/guard_rules.py": _FAKE_GUARD_RULES, "scripts/_git_env.py": "# stand-in\n", "scripts/run_guard_tests.py": "# stand-in\n"}
            )
            bin_dir = _make_fake_gh(tmp)
            _make_failing_worktree_git(bin_dir)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not create a worktree", result.stderr)

    def test_the_feature_detect_reads_origin_mains_copy_not_a_local_only_one(self) -> None:
        """Guard: red if the feature-detect were changed to check the PR checkout's own copy instead
        of `origin/main`'s -- a PR that merely adds a local-only `scripts/guard_rules.py` (never
        pushed to origin) must not trigger the pre-merge run."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)  # no main_files: origin/main has no scripts/guard_rules.py
            (repo / "scripts").mkdir(exist_ok=True)
            (repo / "scripts" / "guard_rules.py").write_text(_FAKE_GUARD_RULES, encoding="utf-8")
            (repo / "TRIGGER_RED").write_text("x\n", encoding="utf-8")
            _git(repo, "add", "scripts/guard_rules.py", "TRIGGER_RED")
            _git(repo, "commit", "-q", "-m", "a local-only guard_rules.py, never pushed to origin")
            bin_dir = _make_fake_gh(tmp)
            result = _run(repo, bin_dir, body=PASSING_BODY, files=["backend/thing.py"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no scripts/guard_rules.py on origin/main", result.stdout)


LIGHT_GATE_BODY = (
    "Ticket: Closes #1\n\nReview: Standards: n/a (light gate: prose-only doc edit). Spec: n/a (light gate: prose-only doc edit). "
    "Self-review: build-tier -- 1 guards: n/a, no guard changed; 2 dependents: n/a, none touched; 3 old behaviour: n/a, unchanged; "
    "4 class: n/a, not a fix; 5 reuse: n/a, nothing new; triggers met: none; not triggered: the rest."
)


def _run_draft(repo: Path, bin_dir: Path, *args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "FAKE_CLOSED_PRS": "[]", **(extra_env or {})}
    return subprocess.run([str(CHECK), *args], cwd=repo, env=env, capture_output=True, text=True)


def _draft(body: str, *, tmp: Path, name: str = "body.txt") -> Path:
    path = tmp / name
    path.write_text(body, encoding="utf-8")
    return path


class DraftModeIsNotAMergeClearance(unittest.TestCase):
    """`--draft BODY_FILE` grades a body before any PR exists, and its verdict is never read as the merge clearance."""

    def _setup(self, tmp: Path) -> tuple[Path, Path]:
        return _repo_with_origin(tmp), _make_fake_gh(tmp)

    def test_a_passing_draft_clears_without_a_pin_the_merge_line(self) -> None:
        """Guard: red if a draft run printed the merge clearance's `Pin the merge to head SHA` line."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            result = _run_draft(repo, bin_dir, "--draft", str(_draft(PASSING_BODY, tmp=tmp)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("the draft body clears against HEAD", result.stdout)
        self.assertIn("DRAFT body for the branch 'work' at HEAD", result.stdout)
        self.assertIn("no PR is open yet", result.stdout)
        self.assertIn("not the pre-merge check", result.stdout)
        self.assertNotIn("Pin the merge", result.stdout)

    def test_a_relative_body_path_is_the_callers_not_the_repository_roots(self) -> None:
        """Guard: red if the `cd` to the repository root were allowed to re-base a relative body path."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            (repo / "sub").mkdir()
            _draft(PASSING_BODY, tmp=tmp)
            env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "FAKE_CLOSED_PRS": "[]"}
            result = subprocess.run([str(CHECK), "--draft", "../../body.txt"], cwd=repo / "sub", env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_failing_draft_says_fix_before_opening_not_do_not_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            result = _run_draft(repo, bin_dir, "--draft", str(_draft(FAILING_BODY, tmp=tmp)))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("fix before opening the PR", result.stderr)
        self.assertNotIn("do not merge", result.stderr)

    def test_pr_mode_still_says_do_not_merge_and_pin(self) -> None:
        """Guard: red if the PR-mode wording changed with the draft mode's."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            ok = _run(repo, bin_dir, body=PASSING_BODY, files=["docs/guide.md"])
            bad = _run(repo, bin_dir, body=FAILING_BODY, files=["docs/guide.md"])
        self.assertIn("Pin the merge to head SHA", ok.stdout)
        self.assertIn("do not merge", bad.stderr)

    def test_the_draft_makes_no_pull_request_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            log = tmp / "gh.log"
            _run_draft(repo, bin_dir, "--draft", str(_draft(PASSING_BODY, tmp=tmp)), extra_env={"FAKE_GH_LOG": str(log)})
            calls = log.read_text(encoding="utf-8") if log.exists() else ""
        self.assertNotIn("/files", calls)
        self.assertNotRegex(calls, r"/pulls/\d")

    def test_the_draft_makes_no_open_pull_request_lookup(self) -> None:
        """Guard: red if the draft run looked up the branch's open PR, which does not exist yet and graded nothing."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            log = tmp / "gh.log"
            _run_draft(repo, bin_dir, "--draft", str(_draft(PASSING_BODY, tmp=tmp)), extra_env={"FAKE_GH_LOG": str(log)})
            calls = log.read_text(encoding="utf-8") if log.exists() else ""
        self.assertNotIn("pulls?head=", calls)
        self.assertNotIn("state=open", calls)

    def test_an_uncommitted_file_is_refused_not_graded_as_absent(self) -> None:
        """Guard: red if a dirty tree were graded against HEAD."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            (repo / "untracked.txt").write_text("x\n", encoding="utf-8")
            result = _run_draft(repo, bin_dir, "--draft", str(_draft(PASSING_BODY, tmp=tmp)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("commit first", result.stderr)

    def test_a_modified_tracked_file_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            (repo / "README.md").write_text("changed again\n", encoding="utf-8")
            result = _run_draft(repo, bin_dir, "--draft", str(_draft(PASSING_BODY, tmp=tmp)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("commit first", result.stderr)

    def test_a_missing_or_empty_body_file_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            missing = _run_draft(repo, bin_dir, "--draft", str(tmp / "nope.txt"))
            empty = _run_draft(repo, bin_dir, "--draft", str(_draft("", tmp=tmp, name="empty.txt")))
        self.assertEqual(missing.returncode, 1)
        self.assertEqual(empty.returncode, 1)
        self.assertIn("missing or empty", missing.stderr)
        self.assertIn("missing or empty", empty.stderr)

    def test_a_detached_head_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            _git(repo, "checkout", "-q", "--detach")
            result = _run_draft(repo, bin_dir, "--draft", str(_draft(PASSING_BODY, tmp=tmp)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("detached", result.stderr)

    def test_a_branch_with_no_change_from_main_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            _git(repo, "reset", "-q", "--hard", "origin/main")
            result = _run_draft(repo, bin_dir, "--draft", str(_draft(PASSING_BODY, tmp=tmp)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("no file differs", result.stderr)

    def test_usage_errors_exit_two(self) -> None:
        """Guard: red if a PR number or a second `--draft` were accepted beside the draft file."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, bin_dir = self._setup(tmp)
            body = str(_draft(PASSING_BODY, tmp=tmp))
            cases = [("--draft",), ("--draft", body, "7"), ("--draft", "--draft"), ("7", "--draft", body), ("--draft", "")]
            codes = [_run_draft(repo, bin_dir, *case).returncode for case in cases]
        self.assertEqual(codes, [2] * len(cases))


class DraftModeGradesWithMainsCopies(unittest.TestCase):
    """The draft run reads the checker, template and tiers from `origin/main`, and the file list from the branch's own diff."""

    def test_a_weakened_checker_on_the_branch_does_not_clear_a_failing_draft(self) -> None:
        """Guard: red if the draft run graded with the branch's checker instead of main's."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            (repo / "scripts").mkdir(exist_ok=True)
            (repo / "scripts" / "check_review_gate.py").write_text(_ALWAYS_PASSES_CHECKER, encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "weaken")
            result = _run_draft(repo, _make_fake_gh(tmp), "--draft", str(_draft(FAILING_BODY, tmp=tmp)))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("review gate check failed", result.stderr)

    def test_the_branchs_own_changed_files_decide_the_gate(self) -> None:
        """Guard: red if the file list were not the branch's diff against the merge base."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            (repo / "CLAUDE.md").write_text("rule\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "claude")
            result = _run_draft(repo, _make_fake_gh(tmp), "--draft", str(_draft(LIGHT_GATE_BODY, tmp=tmp)))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a prose-only doc", result.stderr)

    def test_a_main_that_moved_ahead_of_the_branch_does_not_change_its_file_list(self) -> None:
        """Guard: red if the file list were the diff against main's tip, not the merge base, so main's own new files graded the branch."""
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            seed = tmp / "seed"
            (seed / "CLAUDE.md").write_text("rule\n", encoding="utf-8")
            _git(seed, "add", "-A")
            _git(seed, "commit", "-q", "-m", "main moves ahead")
            _git(seed, "push", "-q", str(tmp / "origin.git"), "main")
            _git(repo, "fetch", "-q", "origin", "main")
            result = _run_draft(repo, _make_fake_gh(tmp), "--draft", str(_draft(LIGHT_GATE_BODY, tmp=tmp)))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_prose_only_branch_clears_the_light_gate_in_draft(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            result = _run_draft(repo, _make_fake_gh(tmp), "--draft", str(_draft(LIGHT_GATE_BODY, tmp=tmp)))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_session_shaped_branch_clears_in_draft_too(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = _repo_with_origin(tmp)
            _git(repo, "checkout", "-q", "-b", "claude/setup-skills-x7k2qp")
            result = _run_draft(repo, _make_fake_gh(tmp), "--draft", str(_draft(PASSING_BODY, tmp=tmp)))
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
