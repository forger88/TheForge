#!/usr/bin/env python3
"""Meta-guard: shipped text under `template/` never cites a TheForge ADR or requirement ID unqualified.

In a generated project an unqualified `ADR-0019` names that project's own ADR, so the citation must read
"TheForge's ADR-N" or "ADR-N in TheForge". Requirement IDs (FR-/NF-) are checked outside markdown only,
where shipped docs use them as examples. Root-only: it governs forge source, never a consumer.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ID_RE = re.compile(r"(?<![\w-])(ADR|FR|NF)-(\d+)\b")
QUALIFIED_BEFORE = "TheForge's "
QUALIFIED_AFTER = " in TheForge"
# Generic examples that name no TheForge decision; every pair must still occur (a slack entry fails the test).
ILLUSTRATIVE: dict[str, frozenset[str]] = {
    "template/.agents/skills/improve-codebase-architecture/SKILL.md": frozenset({"ADR-0007"}),
    "template/.agents/skills/setup-matt-pocock-skills/domain.md": frozenset({"ADR-0007"}),
    "template/docs/agents/domain.md": frozenset({"ADR-0004", "ADR-0007"}),
    "template/docs/tools/check_document_consistency.py": frozenset({"FR-001", "FR-099"}),
}


def is_markdown(path: str) -> bool:
    return path.endswith((".md", ".md.jinja", ".md.seed"))


def findings(path: str, text: str) -> list[str]:
    """`path:line: ID` for each unqualified TheForge ID in `path`'s `text` (path is repo-relative, `/`-separated)."""
    allowed = ILLUSTRATIVE.get(path, frozenset())
    found: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in ID_RE.finditer(line):
            kind, digits = match.groups()
            ident = f"{kind}-{digits}"
            if kind != "ADR" and is_markdown(path):
                continue
            if ident in allowed:
                continue
            if kind == "ADR" and (
                line[: match.start()].endswith(QUALIFIED_BEFORE) or line[match.end() :].startswith(QUALIFIED_AFTER)
            ):
                continue
            found.append(f"{path}:{number}: {ident}")
    return found


def main(argv: list[str]) -> int:
    failures: list[str] = []
    for name in argv:
        path = Path(name)
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        failures += findings(path.as_posix(), text)
    for failure in failures:
        print(failure, file=sys.stderr)
    if failures:
        print(
            "check_no_forge_ids: write \"TheForge's ADR-N\" or \"ADR-N in TheForge\", or drop the citation; "
            "a requirement ID in a script is dropped (a generated project has no TheForge requirements).",
            file=sys.stderr,
        )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
