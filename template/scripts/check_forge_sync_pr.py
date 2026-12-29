#!/usr/bin/env python3
"""Run the three forge-sync PR checks on one PR's fetched inputs.

`check_forge_sync_trust_record.py`, `check_sdlc_wording_hold.py` and `check_integrator_steps.py --pr-body` all
trigger on a changed `_commit` in `.copier-answers.yml`.
Every runner (the pre-merge wrapper, the merge scan, `review-gate-check.yml`) fetches the same five files and calls
this driver, so the orchestration lives once (`docs/principles.md`, "Don't repeat yourself").

Usage: check_forge_sync_pr.py --body FILE --old-answers FILE --new-answers FILE --old-sdlc FILE --new-sdlc FILE
A file the base or head does not have is passed as an empty file.
Exit 0: clean, or not a sync (`_commit` missing from the base answers file, or equal; no clone is made).
Exit 1: any check failed, the upstream could not be read, or the base has a `_commit` the head answers file lacks or spells unreadably.
Exit 2: usage.

`_src_path` is read from the old (base) answers file only: a sync PR's own head file is attacker-controlled.
Each checker runs from the file beside this driver, so the directory a caller put the driver in decides which copies run.
Nothing from the clone is imported or executed; it is read with `git show`.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bootstrap  # noqa: E402
from _git_subprocess import authenticated_url, display_url, looks_like_flag, run_git, source_url  # noqa: E402

CLONE_TIMEOUT = 300
SHOW_TIMEOUT = 60
LIFECYCLE_DOC = "template/docs/software-development-lifecycle.md"
TRUST_RECORD = "forge-sync trust record"
SDLC_HOLD = "SDLC wording hold"
INTEGRATOR_STEPS = "integrator steps"
NOT_A_SYNC = "check_forge_sync_pr: not a sync (_commit unchanged or missing); nothing to check"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _run_checker(name: str, script: str, args: list[str]) -> bool:
    """Run the sibling `script` as a subprocess; print one result line. A missing script fails closed."""
    path = HERE / script
    if not path.is_file():
        print(f"check_forge_sync_pr: {name} FAILED: {script} is not beside this driver", file=sys.stderr)
        return False
    result = subprocess.run([sys.executable, str(path), *args], check=False)
    ok = result.returncode == 0
    print(f"check_forge_sync_pr: {name} {'ok' if ok else 'FAILED'}", file=None if ok else sys.stderr, flush=True)
    return ok


def _git_show(clone: str, commit: str, path: str) -> str:
    """`path` at `commit`, or empty when it is absent at a commit that resolved."""
    result = run_git(["git", "-C", clone, "show", "--end-of-options", f"{commit}:{path}"], SHOW_TIMEOUT)
    return result.stdout if result.returncode == 0 else ""


def _clone_upstream(src_path: str, old_commit: str, new_commit: str, into: str) -> str | None:
    """Clone `_src_path` into `into` and verify both commits resolve; an error message, or None when ready."""
    url = source_url(src_path)
    token = os.environ.get("UPSTREAM_SRC_READ_TOKEN", "")
    try:
        cloned = run_git(["git", "clone", "--quiet", "--", authenticated_url(url, token), into], CLONE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return f"timed out cloning {display_url(url)}"
    if cloned.returncode != 0:
        return f"could not clone {display_url(url)}"
    for commit in (old_commit, new_commit):
        found = run_git(["git", "-C", into, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{commit}^{{commit}}"], SHOW_TIMEOUT)
        if found.returncode != 0:
            return f"_commit {commit} does not resolve in {display_url(url)}"
    return None


def _clone_dependent_checks(args: argparse.Namespace, src_path: str, old_commit: str, new_commit: str) -> bool:
    """The SDLC hold and integrator-steps checks, which read the upstream clone."""
    with tempfile.TemporaryDirectory() as tmp:
        clone = str(Path(tmp) / "upstream-clone")
        error = _clone_upstream(src_path, old_commit, new_commit, clone)
        if error:
            print(f"check_forge_sync_pr: {SDLC_HOLD} FAILED: {error}", file=sys.stderr)
            print(f"check_forge_sync_pr: {INTEGRATOR_STEPS} FAILED: {error}", file=sys.stderr)
            return False
        old_doc, new_doc = Path(tmp) / "sdlc_upstream_old.md", Path(tmp) / "sdlc_upstream_new.md"
        old_doc.write_text(_git_show(clone, old_commit, LIFECYCLE_DOC), encoding="utf-8")
        new_doc.write_text(_git_show(clone, new_commit, LIFECYCLE_DOC), encoding="utf-8")
        hold = _run_checker(
            SDLC_HOLD,
            "check_sdlc_wording_hold.py",
            [str(args.body), str(args.old_answers), str(args.new_answers), str(args.old_sdlc), str(args.new_sdlc), str(old_doc), str(new_doc)],
        )
        steps = _run_checker(
            INTEGRATOR_STEPS,
            "check_integrator_steps.py",
            ["--template", clone, "--old", old_commit, "--new", new_commit, "--pr-body", str(args.body)],
        )
        return hold and steps


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], add_help=False)
    for flag in ("body", "old-answers", "new-answers", "old-sdlc", "new-sdlc"):
        parser.add_argument(f"--{flag}", type=Path, required=True)
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2

    old_answers = bootstrap.parse_answers(_read(args.old_answers))
    new_answers = bootstrap.parse_answers(_read(args.new_answers))
    old_commit, new_commit = old_answers.get("_commit", ""), new_answers.get("_commit", "")
    if old_commit and not new_commit:
        # A head whose pin is deleted or spelled so `parse_answers` cannot read it must not read as "not a sync".
        print(f"check_forge_sync_pr: the head answers file has no readable _commit though the base has {old_commit}; refusing", file=sys.stderr)
        return 1
    if not old_commit or old_commit == new_commit:
        print(NOT_A_SYNC)
        return 0

    trust = _run_checker(TRUST_RECORD, "check_forge_sync_trust_record.py", [str(args.body), str(args.old_answers), str(args.new_answers)])

    src_path = old_answers.get("_src_path", "")
    problem = ""
    if not src_path:
        problem = ".copier-answers.yml has no _src_path in the base answers; cannot verify the SDLC hold"
    elif looks_like_flag(old_commit) or looks_like_flag(new_commit):
        problem = f"_commit begins with '-': {old_commit} .. {new_commit}"
    if problem:
        for name in (SDLC_HOLD, INTEGRATOR_STEPS):
            print(f"check_forge_sync_pr: {name} FAILED: {problem}", file=sys.stderr)
        return 1

    upstream = _clone_dependent_checks(args, src_path, old_commit, new_commit)
    return 0 if trust and upstream else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
