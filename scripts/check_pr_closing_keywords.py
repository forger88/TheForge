#!/usr/bin/env python3
"""Pre-merge guard: a PR body closes an issue only through its `Ticket:` line.

GitHub closes an issue when a closing keyword sits directly before a reference, and it reads no
negation, quoting or bold, so "Not closed: #7" closes #7. This flags every keyword-adjacent
reference outside the leading `Closes|Fixes|Resolves|Refs #N[, #M]` form of a `Ticket:` line,
anything after that form on the same line, and a closing keyword before a standing tracker on it.

Usage: check_pr_closing_keywords.py BODY_FILE [--answers FILE]
BODY_FILE holds the PR body. FILE is the project's `.copier-answers.yml`, which names the standing
tracker numbers (`STANDING_TRACKER_KEYS`). Exit 1 names each hit; exit 2 is a usage or read error.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# GitHub's documented keywords and reference forms (docs.github.com, "Linking a pull request to an issue").
KEYWORD = r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)"
REFERENCE = r"(?:https?://github\.com/[\w.-]+/[\w.-]+/issues/\d+|[\w.-]+/[\w.-]+#\d+|#\d+)"
# Emphasis (`**Closes:** #5`) and a colon with no space (`Fixes:#5`) are matched too, since the scanner reads raw text.
# The separator is atomic, written as a lookahead plus a backreference since Python 3.10 has no possessive quantifier:
# `_` is also a reference character, so a backtracking separator re-reads a long `_` run from every split.
# `_` before a keyword is not a word boundary (`_closes #7_`): the scanner may read it as emphasis, so it fails safe.
# The hyphen is not exempt: how GitHub reads "auto-closes #5" is unverified, so it fails safe.
PATTERN = re.compile(rf"(?<![^\W_]){KEYWORD}(?=([*_:\s]*))\1{REFERENCE}", re.IGNORECASE)
# Hazard: the answer names `copier.yml` declares for the standing trackers; a new tracker needs a name here.
STANDING_TRACKER_KEYS = (
    "post_merge_review_tracker",
    "deferred_ideas_epic",
    "hanging_epic",
    "arch_findings_epic",
    "local_full_suite_evidence_tracker",
)
_REF = r"(?:[\w.-]+/[\w.-]+)?#\d+"
SEGMENT = r"(?:(closes|fixes|resolves|refs)\s+(" + _REF + r"(?:\s*,\s*" + _REF + r")*))"
TICKET_LINE = re.compile(rf"^\s*Ticket:\s*(?P<allowed>(?:{SEGMENT})(?:\s*[;,.]\s*(?:{SEGMENT}))*)?", re.IGNORECASE)
SEGMENT_AT = re.compile(SEGMENT, re.IGNORECASE)


def standing_trackers(answers: str) -> frozenset[int]:
    """The standing tracker numbers `answers` (a `.copier-answers.yml` text) records; an unfilled one is skipped."""
    found = (re.search(rf"^{key}:\s*['\"]?(\d+)['\"]?\s*$", answers, re.MULTILINE) for key in STANDING_TRACKER_KEYS)
    return frozenset(int(match.group(1)) for match in found if match)


def _ticket_line_hits(line: str, number: int, match: re.Match[str], standing: frozenset[int]) -> list[tuple[int, str]]:
    allowed = match.group("allowed") or ""
    hits = [
        (number, segment.group(0))
        for segment in SEGMENT_AT.finditer(allowed)
        if segment.group(1).lower() != "refs" and any(int(ref) in standing for ref in re.findall(r"#(\d+)", segment.group(2)))
    ]
    hits.extend((number, found.group(0)) for found in PATTERN.finditer(line[match.end():]))
    return hits


def violations(body: str, standing: frozenset[int] = frozenset()) -> list[tuple[int, str]]:
    """(line number, matched text) for each keyword-adjacent reference the `Ticket:` line's leading form does not cover."""
    hits: list[tuple[int, str]] = []
    for number, line in enumerate(body.splitlines(), start=1):
        ticket = TICKET_LINE.match(line)
        if ticket:
            hits.extend(_ticket_line_hits(line, number, ticket, standing))
        else:
            hits.extend((number, found.group(0)) for found in PATTERN.finditer(line))
    return hits


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 4) or (len(argv) == 4 and argv[2] != "--answers"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        body = Path(argv[1]).read_text(encoding="utf-8", errors="replace")
        answers = Path(argv[3]).read_text(encoding="utf-8", errors="replace") if len(argv) == 4 else ""
    except OSError as exc:
        print(f"check_pr_closing_keywords: cannot read an input ({exc})", file=sys.stderr)
        return 2
    hits = violations(body, standing_trackers(answers))
    for number, text in hits:
        print(f"PR body line {number}: `{text}` closes the issue on merge; close only through the `Ticket:` line, and break the adjacency elsewhere")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
