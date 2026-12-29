#!/usr/bin/env python3
"""Which rows of the threat model a change touches, by path or by identifier.

A row is a table row whose first cell opens with an ID (`T7`, `T-API-7`, `B11 Public API`); a
`### <ID> detail` heading and the bullets under it belong to that ID. Each backticked token in a
row is matched against the changed paths (a full path, a basename or a stem) and, with a diff,
against the identifiers on its added and removed lines. Matching is a detector, not a judge:
whether a matched row is still true stays a review judgement (`security-docs`, `self-review`).

Usage: threat_model_match.py --model FILE --files FILE [--diff FILE]
Prints one matched row ID per line, sorted. Standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# The one row-ID shape: a short capital prefix and a number (`T7`), or a prefix with hyphenated capital
# segments and a number (`T-API-7`), each with an optional lower-case sibling suffix (`T7a`).
# A segment must follow the prefix, so `REQ-001`, `SHA-256` and `Cache-size` are not IDs; segments are
# capped in length and count so scanning an attacker-influenced PR body stays linear.
ROW_ID = r"(?:[A-Z]{1,3}(?:-[A-Z][A-Z0-9]{0,7}){1,4}-|[A-Z]{1,3})\d+[a-z]?"
ROW_ID_RE = re.compile(ROW_ID + r"\b")
DETAIL_HEADING_RE = re.compile(rf"###\s+(?P<id>{ROW_ID})\b")
TOKEN_RE = re.compile(r"`([^`]+)`")
IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Paths under this prefix are the model's own home; a change there is graded by the field's shape, never matched to a row.
SECURITY_DOCS_PREFIX = "docs/security/"


def parse_rows(text: str) -> dict[str, set[str]]:
    """Row ID -> every backticked token of its table row and detail section."""
    rows: dict[str, set[str]] = {}
    detail: str | None = None
    for line in text.splitlines():
        heading = DETAIL_HEADING_RE.match(line)
        if heading:
            detail = heading["id"]
            rows.setdefault(detail, set())
        elif line.startswith("#"):
            detail = None
        if line.startswith("|"):
            first = line.strip().strip("|").split("|", 1)[0].strip()
            if ROW_ID_RE.match(first):
                rows.setdefault(ROW_ID_RE.match(first)[0], set()).update(TOKEN_RE.findall(line))
        elif detail is not None:
            rows[detail].update(TOKEN_RE.findall(line))
    return rows


def _is_identifier(token: str) -> bool:
    """A snake_case or CamelCase name: plain words like `main` would match every diff."""
    return "_" in token or (token != token.lower() and token != token.upper())


def changed_identifiers(diff: str) -> set[str]:
    """Identifiers on the diff's added and removed lines, file headers left out."""
    found: set[str] = set()
    for line in diff.splitlines():
        if line[:1] in "+-" and not line.startswith(("+++", "---")):
            found.update(IDENTIFIER_RE.findall(line[1:]))
    return found


# Hazard: mirrors check_review_gate.py's TEMPLATED_NAME_RE (this tool does not import the checker).
TEMPLATED_NAME_RE = re.compile(r"\{% if [^%]*%\}(?P<name>[^{}%]+)\{% endif %\}")


def match_rows(rows: dict[str, set[str]], paths: list[str], diff: str = "") -> set[str]:
    """IDs of rows holding a token equal to a changed path, basename or stem, or to a changed identifier."""
    names: set[str] = set()
    for path in paths:
        if path.startswith(SECURITY_DOCS_PREFIX):
            continue
        name = Path(path).name
        names.update((path, name, Path(name).stem))
        rendered = name.removesuffix(".jinja")
        m = TEMPLATED_NAME_RE.fullmatch(rendered)
        rendered = m["name"] if m else rendered
        names.update((rendered, Path(rendered).stem))
    identifiers = changed_identifiers(diff)
    matched = set()
    for row_id, tokens in rows.items():
        if any(token in names or (_is_identifier(token) and token in identifiers) for token in tokens):
            matched.add(row_id)
    return matched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--files", required=True, type=Path)
    parser.add_argument("--diff", type=Path)
    args = parser.parse_args(argv)
    rows = parse_rows(args.model.read_text(encoding="utf-8", errors="replace"))
    paths = [line.strip() for line in args.files.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    diff = args.diff.read_text(encoding="utf-8", errors="replace") if args.diff else ""
    for row_id in sorted(match_rows(rows, paths, diff)):
        print(row_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
