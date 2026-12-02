#!/usr/bin/env python3
"""PreToolUse gate: approve `python3 -I scripts/worktree_setup.py` unprompted only for a reviewed copy.

Answers `allow` only when every file Python loads from `scripts/` (`CLOSURE`) matches the local
`refs/remotes/origin/main` blob (never fetched, read with replace objects off); any doubt answers
`ask`. With no static allow rule, a missing, crashing or timed-out gate falls back to the normal prompt.

Interface contract: stdin is the hook event JSON; stdout is a `hookSpecificOutput` decision, or
nothing when the command is not this script's.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

COMMAND_PREFIX = ("python3", "-I", "scripts/worktree_setup.py")
CLOSURE = ("scripts/worktree_setup.py", "scripts/_git_subprocess.py")
GIT_TIMEOUT = 5
# Fully qualified: a short `origin/main` resolves a local branch or tag of that name first.
REMOTE_MAIN = "refs/remotes/origin/main"
# A hook `allow` covers the whole command string, so only plain words and single spaces pass.
SIMPLE_COMMAND = re.compile(r"[A-Za-z0-9._/=:@%+,-]+( [A-Za-z0-9._/=:@%+,-]+)*")


class Ask(Exception):
    """The gate cannot vouch for this command; the harness prompts instead."""


def _git(top: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        result = subprocess.run(
            ["git", "--no-replace-objects", "-C", str(top), *args], capture_output=True, text=True, timeout=GIT_TIMEOUT, env=env
        )
    except subprocess.SubprocessError as error:
        raise Ask(f"git could not run: {error}") from error
    if result.returncode != 0:
        raise Ask(f"git {args[0]} failed")
    return result.stdout.strip()


def _common_dir(path: Path) -> Path:
    return Path(_git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()


def _check_clone(cwd: Path, project_dir: Path) -> None:
    if Path(_git(cwd, "rev-parse", "--show-toplevel")).resolve() != cwd.resolve():
        raise Ask("the working directory is not the top level of its clone")
    if _common_dir(cwd) != _common_dir(project_dir):
        raise Ask("the working directory is a different clone from this project")


def _check_no_redirection(top: Path) -> None:
    scripts = top / "scripts"
    if scripts.is_symlink() or not scripts.is_dir():
        raise Ask("scripts/ is not a real directory")
    for rel in CLOSURE:
        path = top / rel
        if path.is_symlink() or not path.is_file():
            raise Ask(f"{rel} is not a real file")
    stems = {Path(rel).stem for rel in CLOSURE}
    names = {Path(rel).name for rel in CLOSURE}
    for entry in scripts.iterdir():
        if entry.name not in names and any(entry.name == s or entry.name.startswith(s + ".") for s in stems):
            raise Ask(f"scripts/{entry.name} could shadow a reviewed module")


def _check_hashes(top: Path) -> None:
    for rel in CLOSURE:
        local = _git(top, "hash-object", "--no-filters", rel)
        if local != _git(top, "rev-parse", "--verify", "--quiet", f"{REMOTE_MAIN}:{rel}"):
            raise Ask(f"{rel} differs from origin/main")


def decide(event: dict, project_dir: str | None) -> tuple[str, str] | None:
    """`("allow" | "ask", reason)`, or None when this gate does not handle the command."""
    if event.get("tool_name") != "Bash":
        return None
    command = (event.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or tuple(command.split(" ")[:3]) != COMMAND_PREFIX:
        return None
    if not SIMPLE_COMMAND.fullmatch(command):
        return None
    try:
        if not project_dir or not isinstance(event.get("cwd"), str):
            raise Ask("no project or working directory to check")
        top = Path(event["cwd"])
        _check_clone(top, Path(project_dir))
        _check_no_redirection(top)
        _check_hashes(top)
    except (Ask, OSError, ValueError) as error:
        return "ask", f"worktree_setup.py is not confirmed as a reviewed copy: {error}"
    return "allow", "worktree_setup.py and its imports match origin/main"


def main() -> int:
    try:
        decision = decide(json.load(sys.stdin), os.environ.get("CLAUDE_PROJECT_DIR"))
    except Exception as error:  # fail closed on anything unforeseen
        decision = ("ask", f"worktree_setup gate failed: {error}")
    if decision is not None:
        verdict, reason = decision
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": verdict, "permissionDecisionReason": reason,
        }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
