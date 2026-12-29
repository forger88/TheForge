#!/usr/bin/env python3
"""Local-mode dependency-audit guard (`.forge/ci-and-checks.md`, "local" text; `watch-main-ci`, Routine 2).

A project whose `ci_mode` answer is `local` runs no dependency-audit workflow, so its project-owned local
full-suite script is the only place the audit can run. This reads that script (the `local_full_suite_script`
value in `forge-values.yml`) and passes only when it names the `dependency-audit` step as a whole token, or
carries the omission line `dependency-audit: omitted — <reason>` (the dash is optional) with a non-empty reason, which is printed.
It reads a step name, never a tool name, so it holds for any stack; it cannot tell what the step runs.
An absent script passes with a note (an open gap `watch-main-ci` already records); a values file or key
that is absent fails, never a silent pass.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forge_values  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_KEY = "local_full_suite_script"
# Defined in prose once, in `watch-main-ci`'s Routine 2; change both together.
STEP_NAME = "dependency-audit"
_STEP_RE = re.compile(rf"(?<![\w./-]){re.escape(STEP_NAME)}(?![\w./-])")
_OMISSION_RE = re.compile(rf"(?<![\w./-]){re.escape(STEP_NAME)}:\s*omitted[\s—–-]*(.*)")


def check(root: Path | None = None) -> tuple[int, list[str]]:
    """(exit code, output lines) for the repo at `root`, default this repo."""
    root = ROOT if root is None else root
    try:
        values = forge_values.read_values(root, required=True)
    except FileNotFoundError:
        return 1, [f"check_local_audit_step: {forge_values.VALUES_FILE} is missing, so the local full-suite script is unknown"]
    name = values.get(SCRIPT_KEY, "")
    if not name:
        return 1, [f"check_local_audit_step: {forge_values.VALUES_FILE} has no {SCRIPT_KEY} value"]
    script = root / name
    if not script.is_file():
        return 0, [f"check_local_audit_step: {name} does not exist yet; nothing to check (watch-main-ci, Routine 2, records the gap)"]
    text = script.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        omitted = _OMISSION_RE.search(line)
        if omitted:
            reason = omitted.group(1).strip()
            if reason:
                return 0, [f"check_local_audit_step: {name} omits the {STEP_NAME} step: {reason}"]
            return 1, [f"check_local_audit_step: {name} omits the {STEP_NAME} step without a reason; write `{STEP_NAME}: omitted — <reason>`"]
    if _STEP_RE.search(text):
        return 0, []
    return 1, [
        f"check_local_audit_step: {name} has no `{STEP_NAME}` step. This project runs no audit workflow (ci_mode is local), "
        f"so add a step named `{STEP_NAME}` that audits the pinned dependencies, or a line `{STEP_NAME}: omitted — <reason>`; "
        "see .forge/ci-and-checks.md."
    ]


def main() -> int:
    code, lines = check()
    for line in lines:
        print(line, file=sys.stdout if code == 0 else sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
