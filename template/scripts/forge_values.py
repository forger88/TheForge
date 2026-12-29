#!/usr/bin/env python3
"""Reads this repo's own values from `forge-values.yml` (TheForge's ADR-0018), standard library only.

Interface contract:
- `read_values(root, required=False)` returns the file's `key: value` pairs, `{}` when the file is
  absent, and raises `FileNotFoundError` for an absent file only when `required` is true.
- `primary_root(root, values_root=None)` is the primary repo's checkout: `FORGE_PRIMARY_ROOT` when it is set and not
  empty, else `primary_path` resolved against the main working tree of the repo `root` belongs to (a linked
  worktree, a `prototype/<name>` checkout or a harness worktree resolves as its main tree would), with `primary_path`
  read from `values_root` (default `root`); with neither it raises `ValueError`.
- `main_working_tree(root)` is that main working tree, or `root` itself when git cannot name one (no git, a git older than 2.31, a detached git dir).
- `donated_paths(primary)` reads `.forge/donated-files.txt` under the primary checkout and returns its paths in
  order; an absolute path, a `..` segment, a blank line or a duplicate raises `ValueError`, and an absent file
  raises `FileNotFoundError`, so a caller never falls back to a default set.
- `parse_donated(text)` is the validation `donated_paths` applies, on a list's text rather than a file; it returns the donated paths only.
- `parse_donated_list(text)` is the one validator for a list's text and returns `(donated, withdrawn)`: a `!<path>` line
  withdraws a path (no companion may carry it) and gets every check a listed path gets; a path both listed and withdrawn raises `ValueError`.
- `withdrawn_paths(primary)` reads the withdrawn paths from the same file as `donated_paths`.
- `registered_companions(root)` is the registry's `companions` list, `[]` when the registry file is absent.
- `role(root)` is `single` when the file or its `role` key is absent, otherwise `single`, `primary`
  or `companion`; any other value raises `ValueError`, so a typo never reads as a mode.
- `repo_ref_problem(value)` is the one rule for an `owner/name` repository reference: None when it is accepted, else
  the first reason it is not. Each part is ASCII letters, digits, `_`, `.` or `-`, neither part starts with `.` or `-`,
  and `..` appears nowhere.
- `python3 scripts/forge_values.py get-repo KEY` prints KEY's value when `repo_ref_problem` accepts it, else exits 1
  with the reason on stderr (also exit 1 when absent or empty), so a donated workflow validates a reference without
  its own pattern.
- `python3 scripts/forge_values.py role` prints `role()`'s result, and exits 1 with the message on stderr (nothing on
  stdout, no traceback) when the role is unknown or the file unreadable.
- `python3 scripts/forge_values.py get KEY` prints this repo's value for KEY (exit 1 when absent or empty, so a command read from it never runs as nothing), so a donated workflow
  reads a per-repo command without rendering it.
- `python3 scripts/forge_values.py primary-only CMD...` runs CMD and returns its exit code, except in companion role,
  where it exits 0 without running it: a donated pre-commit hook whose script only the primary holds.
- `python3 scripts/forge_values.py check-mode-switch` is the multi-to-single refusal (see `check_mode_switch`).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Literal, cast

VALUES_FILE = "forge-values.yml"
REGISTRY_FILE = "forge-companions.json"
DONATED_FILE = ".forge/donated-files.txt"
PRIMARY_ROOT_ENV = "FORGE_PRIMARY_ROOT"
ROLES = ("single", "primary", "companion")
# The shape of a marker word, shared by the coordinator core's words and the forge rules load canary's.
WORD_MIN_CHARS = 8
WORD_MAX_CHARS = 13
_REPO_PART_RE = re.compile(r"[A-Za-z0-9_.-]+")
_LINE_RE = re.compile(r"^([A-Za-z_]\w*):[ \t]*(.*?)[ \t]*$")


def word_length_problems(label: str, word: str) -> list[str]:
    """One or two words, 8 to 13 characters in total (the space counts)."""
    if WORD_MIN_CHARS <= len(word) <= WORD_MAX_CHARS:
        return []
    return [f"has {label} {word!r} of {len(word)} characters; it must be {WORD_MIN_CHARS} to {WORD_MAX_CHARS} in total"]


def _unquote(raw: str) -> str:
    """A single-quoted value (`''` is one quote), a double-quoted one, or a bare one."""
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        return raw[1:-1].replace("''", "'")
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        return raw[1:-1]
    return raw


def read_values(root: Path, required: bool = False) -> dict[str, str]:
    path = Path(root) / VALUES_FILE
    if not path.is_file():
        if required:
            raise FileNotFoundError(path)
        return {}
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        match = _LINE_RE.match(line)
        if match:
            values[match.group(1)] = _unquote(match.group(2))
    return values


def role(root: Path) -> Literal["single", "primary", "companion"]:
    value = read_values(root).get("role", "single")
    if value not in ROLES:
        raise ValueError(f"{VALUES_FILE}: role must be one of {', '.join(ROLES)}, not {value!r}")
    return cast(Literal["single", "primary", "companion"], value)


def repo_ref_problem(value: str) -> str | None:
    """Why `value` is not an `owner/name` repository reference, or None when it is."""
    owner, _, name = value.partition("/")
    if not owner or not name or "/" in name:
        return "must be owner/name"
    if not (_REPO_PART_RE.fullmatch(owner) and _REPO_PART_RE.fullmatch(name)):
        return "a part has a character outside A-Z, a-z, 0-9, '_', '.' and '-'"
    if owner[0] in ".-" or name[0] in ".-":
        return "a part starts with '.' or '-'"
    if ".." in value:
        return "contains '..'"
    return None


def main_working_tree(root: Path) -> Path:
    """The main working tree of the repo `root` belongs to; `root` itself when git cannot say or the common dir is not `<tree>/.git`."""
    from _git_subprocess import clean_git_env

    try:
        out = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, timeout=30, env=clean_git_env(),
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return Path(root)
    common = Path(out) if out else None
    return common.parent if common is not None and common.name == ".git" else Path(root)


def primary_root(root: Path, values_root: Path | None = None) -> Path:
    override = os.environ.get(PRIMARY_ROOT_ENV, "")
    if override:
        return Path(override).resolve()
    path = read_values(root if values_root is None else values_root).get("primary_path", "")
    if not path:
        raise ValueError(f"{VALUES_FILE} has no primary_path and {PRIMARY_ROOT_ENV} is not set")
    return (main_working_tree(Path(root)) / path).resolve()


def donated_paths(primary: Path) -> list[str]:
    return parse_donated((Path(primary) / DONATED_FILE).read_text())


def withdrawn_paths(primary: Path) -> list[str]:
    return parse_donated_list((Path(primary) / DONATED_FILE).read_text())[1]


def parse_donated(text: str) -> list[str]:
    """The donated paths in a list's text; the callers that only need that set (the overrides-log manifest) keep their meaning."""
    return parse_donated_list(text)[0]


def parse_donated_list(text: str) -> tuple[list[str], list[str]]:
    """`(donated, withdrawn)` from a donated-files list's text; the one validator the donation, the companion checks and the overrides-log check use."""
    donated: list[str] = []
    withdrawn: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            raise ValueError(f"{DONATED_FILE}:{number}: blank line")
        if line.startswith("#"):
            continue
        if line != line.strip():
            raise ValueError(f"{DONATED_FILE}:{number}: leading or trailing space")
        is_withdrawal = line.startswith("!")
        path = line[1:] if is_withdrawal else line
        if not path or path != path.strip():
            raise ValueError(f"{DONATED_FILE}:{number}: empty or spaced path after '!' in {line!r}")
        if path.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", path):
            raise ValueError(f"{DONATED_FILE}:{number}: absolute path {line!r}")
        if ".." in re.split(r"[/\\]", path):
            raise ValueError(f"{DONATED_FILE}:{number}: parent segment in {line!r}")
        if path in donated or path in withdrawn:
            raise ValueError(f"{DONATED_FILE}:{number}: {path!r} is listed twice, or both donated and withdrawn")
        (withdrawn if is_withdrawal else donated).append(path)
    return donated, withdrawn


def registered_companions(root: Path) -> list[dict[str, object]]:
    path = Path(root) / REGISTRY_FILE
    if not path.is_file():
        return []
    return list(json.loads(path.read_text()).get("companions", []))


def check_mode_switch(root: Path) -> str | None:
    """The refusal for a switch from multi to single while the registry lists a companion, else None."""
    companions = registered_companions(root)
    if not companions:
        return None
    return (
        f"repo_mode cannot change from multi to single while {REGISTRY_FILE} lists {len(companions)} companion repo(s): "
        f"retire the companions first, by removing each from {REGISTRY_FILE} once it no longer reads this repo, then discard the update's changes and update again."
    )


USAGE = "usage: forge_values.py check-mode-switch | get KEY | get-repo KEY | role | primary-only CMD..."


def _cli_role() -> str | None:
    """The role for a CLI command, or None after printing why it could not be read."""
    try:
        return role(Path.cwd())
    except (ValueError, OSError) as err:
        print(err, file=sys.stderr)
        return None


def main(argv: list[str]) -> int:
    if argv == ["check-mode-switch"]:
        refusal = check_mode_switch(Path.cwd())
        if refusal:
            print(refusal, file=sys.stderr)
            return 1
        return 0
    if len(argv) == 2 and argv[0] == "get":
        values = read_values(Path.cwd())
        if not values.get(argv[1]):
            print(f"{VALUES_FILE} has no value for {argv[1]}", file=sys.stderr)
            return 1
        print(values[argv[1]])
        return 0
    if len(argv) == 2 and argv[0] == "get-repo":
        value = read_values(Path.cwd()).get(argv[1], "")
        if not value:
            print(f"{VALUES_FILE} has no value for {argv[1]}", file=sys.stderr)
            return 1
        problem = repo_ref_problem(value)
        if problem:
            print(f"{VALUES_FILE}: {argv[1]} is not owner/name: {problem}", file=sys.stderr)
            return 1
        print(value)
        return 0
    if argv == ["role"]:
        current = _cli_role()
        if current is None:
            return 1
        print(current)
        return 0
    if len(argv) >= 2 and argv[0] == "primary-only":
        current = _cli_role()
        if current is None:
            return 1
        if current == "companion":
            return 0
        try:
            return subprocess.run(argv[1:]).returncode
        except OSError as err:
            print(f"primary-only: cannot run {argv[1]}: {err}", file=sys.stderr)
            return 127
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
