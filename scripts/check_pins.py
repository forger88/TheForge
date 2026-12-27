#!/usr/bin/env python3
"""Pinned-dependency guard (.forge/code-shape-rules.md, "Pinned dependencies").

Ships with one check, a download piped into an interpreter in a Dockerfile
`RUN` or a workflow `run:` step. Stage 0 adds to CHECKS the checks that fail on
any dependency the project consumes at a floating version: a manifest line that
is not an exact version, a missing lock file, an image reference without an
`@sha256:` digest (devcontainer, workflow container or service, Dockerfile
`FROM`), a workflow `uses:` or pre-commit `rev:` not at a full commit SHA, and
an install pinned to no version. Pinned installs (`pip install pkg==X`,
`apt-get install pkg=X`) are not inspected here.
A project's manifest check reads every manifest the project lists and every
`overrides`-style pin map, nested entries included.
The pipe check does not see `bash <(curl ...)`, `sh -c "$(curl ...)"`, or a pipe whose interpreter
takes `-c` (stdin is then data), and it reads every line of a Dockerfile or workflow, not only `RUN` and `run:`.

SHIPPED_CHECKS is the check this file ships with: a notice prints until CHECKS
holds a check outside it.

The pre-commit hook runs it on every commit, never behind a file filter: a
commit that only deletes a lock file passes no file a filter could match.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIPPED_DIRS = {".git", ".claude", "node_modules", ".venv", "venv", "__pycache__"}

# A download piped, directly or through other filters, into a shell or Python
# interpreter, optionally via sudo, runs whatever the server sends at build time.
PIPE_TO_INTERPRETER_RE = re.compile(
    r"\b(?:curl|wget)\b.*?(?<!\|)\|(?!\|)\s*"
    r"(?:sudo\s+(?:-\S+(?:\s+\w+)?\s+)*)?(?:env\s+(?:\w+=\S*\s+)*)?(?:\S*/)?"
    r"(?:sh|bash|zsh|dash|python[\d.]*)(?![\w-])(?!\s+-c\b)"
)


def _joined_lines(path: Path) -> list[tuple[int, str]]:
    """(first line number, command) pairs with backslash continuations joined and comment lines dropped."""
    joined: list[tuple[int, str]] = []
    pending: str | None = None
    start = 0
    for number, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        line = raw.strip()
        if pending is None and line.startswith("#"):
            continue
        if pending is None:
            start = number
        current = (pending or "") + line
        if current.endswith("\\"):
            pending = current[:-1] + " "
            continue
        pending = None
        joined.append((start, current))
    if pending is not None:
        joined.append((start, pending))
    return joined


def _pipeline_files(root: Path) -> list[Path]:
    """Dockerfiles and workflow files under root, skipping vendored and VCS directories."""
    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or SKIPPED_DIRS & set(path.relative_to(root).parts):
            continue
        in_workflows = ".github/workflows" in path.relative_to(root).as_posix() and ".y" in path.name
        if path.name.startswith("Dockerfile") or in_workflows:
            files.append(path)
    return files


def check_no_pipe_to_interpreter_installs(root: Path = ROOT) -> list[str]:
    """Findings for every Dockerfile or workflow line that pipes a download into an interpreter."""
    findings = []
    for path in _pipeline_files(root):
        for number, command in _joined_lines(path):
            if PIPE_TO_INTERPRETER_RE.search(command):
                findings.append(
                    f"{path.relative_to(root).as_posix()}:{number}: a download is piped into an "
                    f"interpreter; fetch a pinned release and verify its digest instead"
                )
    return findings


SHIPPED_CHECKS: list[Callable[[], list[str]]] = [check_no_pipe_to_interpreter_installs]
# stage 0: add further checks; each returns a list of "<file>: <what is unpinned>" lines.
CHECKS: list[Callable[[], list[str]]] = list(SHIPPED_CHECKS)


def main() -> int:
    if not CHECKS:
        print("check_pins: NOT RUNNING: no pin checks configured yet; add them at stage 0.")
        return 0
    if all(check in SHIPPED_CHECKS for check in CHECKS):
        print("check_pins: floating-version checks not configured yet; only the shipped pipe-to-interpreter check runs. Add them at stage 0.")
    errors = [line for check in CHECKS for line in check()]
    for line in errors:
        print(line, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
