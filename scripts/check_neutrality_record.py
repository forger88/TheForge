#!/usr/bin/env python3
"""Fail a PR body whose `Neutrality:` field names no fresh context-free reader (CLAUDE.md, "TheForge stays project-neutral", check 2).

Usage: python3 scripts/check_neutrality_record.py BODY_FILE [--pr-template FILE]

The field must name a `sub-agent <id> of ...` reader whose id is not also a Standards, Spec or
Self-review performer slot on the `Review:` field, nor an id those fields' own prose cites as a
superseded sub-agent that actually reviewed and found something (e.g. "a Standards sub-agent
(<id>) flagged a stale example"): a reviewer briefed for the code review is not a reader with
"no briefing beyond this rule", whether it is the current performer slot's id or a superseded one
cited in the same field's text. Exits 0 when clean, 1 on a failure, 2 on unreadable input.

Residual: it cannot tell that the named reader really ran or saw nothing beyond the rule, or that a
reworded example also got its separate targeted pass; the merger and the post-merge neutrality axis own those.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_review_gate import (  # noqa: E402
    DEFAULT_PR_TEMPLATE,
    cited_reviewer_ids,
    field_value,
    load_pr_template_fields,
    performer_slot,
    review_entries,
    sub_agent_ids,
)

LABEL = "Neutrality"


def neutrality_failures(body: str, fields: list[tuple[str, str]]) -> list[str]:
    """One message per way the `Neutrality:` field fails to name a reader distinct from the review performers."""
    value = field_value(body, LABEL, fields)
    if value is None:
        return [f"PR body: `{LABEL}:` field missing."]
    readers = sub_agent_ids(value)
    if not readers:
        return [f"PR body: `{LABEL}:` names no fresh reader; write `sub-agent <id> of this thread` for the context-free read-through."]
    entries = review_entries(body)
    reviewers: set[str] = set()
    for entry in entries or ():
        reviewers |= sub_agent_ids(performer_slot(entry))
        reviewers |= cited_reviewer_ids(entry)
    if readers <= reviewers:
        return [f"PR body: `{LABEL}:` names only review performers ({', '.join(sorted(readers))}); the reader must be a separate sub-agent."]
    return []


def main(argv: list[str]) -> int:
    template = DEFAULT_PR_TEMPLATE
    args = list(argv)
    if "--pr-template" in args:
        index = args.index("--pr-template")
        if index + 1 >= len(args):
            print(__doc__, file=sys.stderr)
            return 2
        template = Path(args[index + 1])
        del args[index : index + 2]
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        body = Path(args[0]).read_text(encoding="utf-8", errors="replace")
        fields = load_pr_template_fields(template)
    except (OSError, ValueError) as error:
        print(f"check_neutrality_record: {error}", file=sys.stderr)
        return 2
    failures = neutrality_failures(body, fields)
    for failure in failures:
        print(failure)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
