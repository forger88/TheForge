#!/usr/bin/env python3
"""Run the release's own `check_integrator_steps.py` over every pair of
published release tags, before the new tag is cut.

A consumer's `forge-sync` runs `check_integrator_steps.py` against tagged
sidecars; a sidecar that script rejects makes every sync crossing that tag
exit 2, and a published tag cannot be edited. This check runs the script as
it will be tagged, on every range a consumer could sync across, so that
class is caught while it can still be fixed on `main`.

Usage:
    check_integrator_history.py --version X.Y.Z --commit REV [--repo DIR]

Root-only: a generated project's tags carry no sidecars. Reads the local
clone's tags (the tagging procedure fetches them first), makes a throwaway
local clone of DIR (default: the current directory) detached at REV with a
temporary `vX.Y.Z` tag, and runs that clone's `check_integrator_steps.py`
over every pair (OLD, NEW) where OLD is a root commit or a release tag and
NEW a release tag or the new one, OLD a strict ancestor of NEW.

That script exits 1 when a range has steps to walk, which is normal, so a
pair passes on exit 0 or 1 with its `Integrator steps:` summary on stdout;
any other exit, a crash (a traceback also exits 1, but prints no summary), a
timeout or a signal fails it.

It runs only the script as tagged at the new release; a consumer's merge gate
runs the older copy its base branch holds, which this check does not run.

Prints `INTEGRATOR HISTORY CHECK: OK (<n> pairs)` and exits 0, or one line
per failing pair then `INTEGRATOR HISTORY CHECK: STOP` and exits 1. Exits 2
when `vX.Y.Z` already exists, REV does not resolve, there are no release
tags, DIR is a shallow clone (its root commit is then only the shallow
boundary and most pairs would be skipped silently), or REV has no
`scripts/check_integrator_steps.py`.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import clean_git_env, looks_like_flag, run_git  # noqa: E402

GIT_TIMEOUT = 60
STEPS_TIMEOUT = 120
RELEASE_TAG_RE = re.compile(r"v\d+\.\d+\.\d+")
VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
STEPS_SCRIPT = "scripts/check_integrator_steps.py"


class HistoryError(ValueError):
    """A precondition failed (exit 2), as opposed to a pair the script rejects (exit 1)."""


def _git(repo: Path, *args: str) -> str:
    result = run_git(["git", "-C", str(repo), *args], GIT_TIMEOUT)
    if result.returncode != 0:
        raise HistoryError(f"git {' '.join(args)} failed in {repo}: {result.stderr.strip()}")
    return result.stdout


def _is_ancestor(repo: Path, old: str, new: str) -> bool:
    if _git(repo, "rev-parse", f"{old}^{{commit}}") == _git(repo, "rev-parse", f"{new}^{{commit}}"):
        return False
    cmd = ["git", "-C", str(repo), "merge-base", "--is-ancestor", old, new]
    return run_git(cmd, GIT_TIMEOUT).returncode == 0


def release_tags(repo: Path) -> list[str]:
    tags = [t for t in _git(repo, "tag", "-l").split() if RELEASE_TAG_RE.fullmatch(t)]
    return sorted(tags, key=lambda t: tuple(int(n) for n in t[1:].split(".")))


def _run_pair(clone: Path, old: str, new: str) -> str | None:
    """None when the pair passes, else a one-line reason."""
    cmd = [sys.executable, str(clone / STEPS_SCRIPT), "--template", str(clone), "--old", old, "--new", new]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=STEPS_TIMEOUT, env=clean_git_env(), cwd=clone
        )
    except subprocess.TimeoutExpired:
        return "timed out"
    if result.returncode in (0, 1) and result.stdout.startswith("Integrator steps:"):
        return None
    lines = result.stderr.strip().splitlines()
    reason = lines[-1] if lines else "(no stderr)"
    return f"exit {result.returncode}: {reason}"


def check(repo: Path, version: str, commit: str) -> tuple[list[str], int, list[str]]:
    """(failure lines, pairs checked, tags checked)."""
    new_tag = f"v{version}"
    tags = release_tags(repo)
    if _git(repo, "rev-parse", "--is-shallow-repository").strip() == "true":
        raise HistoryError(f"{repo} is a shallow clone; run `git fetch --unshallow` first")
    if new_tag in tags:
        raise HistoryError(f"{new_tag} already exists; it is being released, so it must not")
    if not tags:
        raise HistoryError(f"no vMAJOR.MINOR.PATCH release tags in {repo}")
    sha = _git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{commit}^{{commit}}").strip()
    if not sha:
        raise HistoryError(f"{commit!r} is not a commit in {repo}")
    with tempfile.TemporaryDirectory() as tmp:
        clone = Path(tmp) / "clone"
        cloned = run_git(["git", "clone", "--quiet", "--no-checkout", "--", str(repo), str(clone)], GIT_TIMEOUT)
        if cloned.returncode != 0:
            raise HistoryError(f"could not clone {repo}: {cloned.stderr.strip()}")
        _git(clone, "checkout", "--quiet", "--detach", sha)
        if not (clone / STEPS_SCRIPT).is_file():
            raise HistoryError(f"{commit!r} has no {STEPS_SCRIPT}")
        _git(clone, "tag", new_tag, sha)
        roots = _git(clone, "rev-list", "--max-parents=0", sha).split()
        olds = roots + tags
        news = tags + [new_tag]
        failures: list[str] = []
        pairs = 0
        for old in olds:
            for new in news:
                if not _is_ancestor(clone, old, new):
                    continue
                pairs += 1
                reason = _run_pair(clone, old, new)
                if reason:
                    failures.append(f"{old}..{new}: {reason}")
    return failures, pairs, tags


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], add_help=False)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--repo", type=Path, default=Path("."))
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2
    if not VERSION_RE.fullmatch(args.version) or looks_like_flag(args.commit):
        print("error: --version must be X.Y.Z and --commit must not begin with '-'", file=sys.stderr)
        return 2
    try:
        failures, pairs, tags = check(args.repo, args.version, args.commit)
    except (HistoryError, subprocess.TimeoutExpired) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Release tags checked: {', '.join(tags)}, plus v{args.version}")
    for line in failures:
        print(line)
    if failures:
        print("INTEGRATOR HISTORY CHECK: STOP")
        return 1
    print(f"INTEGRATOR HISTORY CHECK: OK ({pairs} pairs)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
