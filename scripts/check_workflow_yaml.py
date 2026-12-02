#!/usr/bin/env python3
"""Workflow-file YAML guard: every `.github/workflows/*.y*ml` must parse.

GitHub silently skips a workflow file that is not valid YAML (an unquoted `name:` value containing
`: `, say): the workflow never runs and nothing reports it.

Usage: `check_workflow_yaml.py [file ...]`. With no arguments it checks every workflow file under
`.github/workflows/`. Exit 0 when every file parses, 1 naming each file and line that does not,
2 when PyYAML is missing or a named file cannot be read (fail closed: never a silent pass).
"""

from __future__ import annotations

import sys
from pathlib import Path


def parse_error(path: Path) -> str | None:
    """None when `path` parses as YAML, else `path:line: problem`; PyYAML is imported lazily."""
    import yaml

    try:
        list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        problem = getattr(exc, "problem", None) or str(exc)
        where = f"{path}:{mark.line + 1}" if mark is not None else str(path)
        return f"{where}: {problem}"
    return None


def workflow_files(root: Path) -> list[Path]:
    workflows = root / ".github" / "workflows"
    return sorted([*workflows.glob("*.yml"), *workflows.glob("*.yaml")])


def main(argv: list[str]) -> int:
    try:
        import yaml  # noqa: F401
    except ImportError:
        print("check_workflow_yaml: PyYAML is not installed; cannot check workflow files", file=sys.stderr)
        return 2
    paths = [Path(a) for a in argv] or workflow_files(Path.cwd())
    failures: list[str] = []
    for path in paths:
        try:
            error = parse_error(path)
        except OSError as exc:
            print(f"check_workflow_yaml: cannot read {path}: {exc}", file=sys.stderr)
            return 2
        if error:
            failures.append(error)
    for failure in failures:
        print(f"invalid YAML, GitHub would skip this workflow: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
