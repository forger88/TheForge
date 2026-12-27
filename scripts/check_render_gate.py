#!/usr/bin/env python3
"""Decisions the `check-render` pre-commit hooks make before and during a render (root only; stdlib only).

`deletions`: run the render when a commit deletes or renames away a path `check-render` triggers on, which
pre-commit never hands a hook. `missing-doc-tools DIR`: list the doc toolchain commands absent from the host.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / ".pre-commit-config.yaml"
RENDER = ROOT / "scripts" / "check-render.sh"
RENDER_HOOK_ID = "check-render"
# Mirrors check_document_consistency.main()'s fallback when a manifest names no toolchain.
DEFAULT_DOC_TOOLS = ("pandoc", "d2")
EXTRA_DOC_TOOLS = ("fc-match",)


def hook_block(config_text: str, hook_id: str) -> str:
    """The body of a local-repo `- id: <hook_id>` block, up to the next `- id:` or EOF."""
    match = re.search(rf"- id:\s*{re.escape(hook_id)}\s*\n((?:(?!\s*- id:).*\n)*)", config_text)
    if match is None:
        raise ValueError(f"no hook with id {hook_id!r}")
    return match.group(1)


def hook_field(block: str, name: str) -> str | None:
    match = re.search(rf"^\s*{name}:\s*(.+)$", block, re.M)
    return match.group(1).strip() if match else None


def trigger_pattern(config_text: str) -> re.Pattern[str]:
    """`check-render`'s own `files:` value, so the trigger is written once, in the config."""
    value = hook_field(hook_block(config_text, RENDER_HOOK_ID), "files")
    if value is None:
        raise ValueError(f"hook {RENDER_HOOK_ID!r} has no files: trigger")
    return re.compile(value)


def _changed_paths(root: Path, env: dict[str, str]) -> list[str]:
    """Paths the commit in progress changes, renames shown as a delete plus an add; the hook's inherited GIT_* stays intact."""
    from_ref, to_ref = env.get("PRE_COMMIT_FROM_REF"), env.get("PRE_COMMIT_TO_REF")
    spec = [f"{from_ref}...{to_ref}"] if from_ref and to_ref else ["--cached"]
    done = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "-z", *spec],
        cwd=root, env=env, capture_output=True, text=True, check=True,
    )
    return [name for name in done.stdout.split("\0") if name]


def deleted_trigger_paths(root: Path, env: dict[str, str]) -> list[str]:
    """Trigger paths this commit removes when no trigger path survives; a surviving one is already passed to `check-render`."""
    pattern = trigger_pattern((root / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    matching = [path for path in _changed_paths(root, env) if pattern.search(path)]
    if any((root / path).exists() for path in matching):
        return []
    return [path for path in matching if not (root / path).exists()]


def missing_doc_tools(render_root: Path, which=shutil.which) -> list[str]:
    """Doc toolchain commands (the render's manifest, plus `fc-match`) that `which` cannot find; absence only."""
    names = list(DEFAULT_DOC_TOOLS)
    manifest = render_root / "docs" / "tools" / "document-build.json"
    if manifest.is_file():
        toolchain = json.loads(manifest.read_text(encoding="utf-8")).get("toolchain")
        if toolchain:
            names = [entry["command"] for entry in toolchain.values() if isinstance(entry, dict) and "command" in entry]
    return [name for name in [*names, *EXTRA_DOC_TOOLS] if which(name) is None]


def main(argv: list[str]) -> int:
    if argv[:1] == ["deletions"]:
        try:
            gone = deleted_trigger_paths(ROOT, dict(os.environ))
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            if isinstance(error, ValueError):
                print(f"check_render_gate: {error}", file=sys.stderr)
                return 1
            print(f"check_render_gate: cannot read the diff ({type(error).__name__}); rendering", flush=True)
            gone = ["unknown"]
        if not gone:
            return 0
        print(f"check_render_gate: {gone[0]} is gone from the trigger paths; rendering", flush=True)
        return subprocess.run([str(RENDER)], check=False).returncode
    if len(argv) == 2 and argv[0] == "missing-doc-tools":
        print("\n".join(missing_doc_tools(Path(argv[1]))))
        return 0
    print("usage: check_render_gate.py deletions | missing-doc-tools RENDER_DIR", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
