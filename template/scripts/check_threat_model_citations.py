#!/usr/bin/env python3
"""Fail on a citation of a threat-model ID (`T<n>`, `G<n>`, `A<n>`, with an
optional letter suffix such as `T16a`) that `docs/security/threat-model.md` no
longer defines, and on a removed row's number being reused.

Usage: python3 scripts/check_threat_model_citations.py

A row defines an ID when its first table cell is that ID. A citation with a letter
suffix (`T16a`) must match a defined ID exactly; one without (`T16`) is live while
any row of that number is defined, suffixed or not. `scripts/
threat_model_retired_ids.json` holds the numbers the model can no longer say:
every number from 1 up to the highest seen is either live or retired, so
removing a row forces its number into the ledger and a number is never reused.
`known_stale` is a shrink-only allowlist of `{"path", "id"}` citations that
were already stale when the guard landed; new content never gets an entry.

Only an ID next to a "threat model" mention counts as a citation, so a bare
token such as a test label `G1` does not. Record documents (archive, ADRs,
the decisions log, release notes) narrate history and are skipped.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forge_values  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
THREAT_MODEL = "docs/security/threat-model.md"
LEDGER = Path(__file__).with_name("threat_model_retired_ids.json")
FAMILIES = ("T", "G", "A")

EXCLUDED_PREFIXES = (
    "docs/archive/",
    "docs/adr/",
    "docs/decisions-log.md",
    "docs/release-notes",
)
# This guard, its ledger and its tests quote stale citations as examples. Matched by
# basename, not path, so TheForge's `template/scripts/` copies are skipped too.
EXCLUDED_NAMES = ("check_threat_model_citations.py", "test_check_threat_model_citations.py", "threat_model_retired_ids.json")

_ID = r"[TGA]\d+[a-z]?"
_ID_LIST = rf"{_ID}(?:\s*(?:/|,|and)\s*{_ID})*"
# Whitespace that may span a line break into a comment or docstring continuation.
_GAP = r"[\s#*/]*"
_TM = r"threat[- ]model"
# `threat-model T9/T13`, "threat-model.md`'s T4, T5", "threat-model §10 G14".
PREFIX_RE = re.compile(
    rf"{_TM}(?:\.md)?[`']*(?:'s)?[,:]?{_GAP}(?:rows?\s+)?(?:§\s*\d+\s*[,:]?{_GAP})?({_ID_LIST})\b",
    re.IGNORECASE,
)
# `T9 (threat-model §10`, "G99, `docs/security/threat-model.md`".
SUFFIX_RE = re.compile(rf"\b({_ID_LIST})[,(`\s#*/]*(?:docs/security/)?{_TM}", re.IGNORECASE)
_TOKEN_RE = re.compile(rf"\b{_ID}\b")
_ROW_RE = re.compile(rf"^\|\s*({_ID})\s*\|", re.MULTILINE)


def live_ids(threat_model_text: str) -> set[str]:
    """IDs the model defines; raises ValueError on a duplicate definition."""
    ids = _ROW_RE.findall(threat_model_text)
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate ID definition in the threat model")
    return set(ids)


def citations(text: str) -> list[tuple[int, str]]:
    """(1-based line number, ID) for every ID cited next to a threat-model mention."""
    found: set[tuple[int, str]] = set()
    for regex in (PREFIX_RE, SUFFIX_RE):
        for match in regex.finditer(text):
            line = text.count("\n", 0, match.start(1)) + 1
            found.update((line, token) for token in _TOKEN_RE.findall(match.group(1)))
    return sorted(found)


def _number(token: str) -> int:
    return int(re.sub(r"\D", "", token))


def _ledger(path: Path) -> tuple[dict[str, set[int]], list[dict[str, str]]]:
    if not path.is_file():
        return {f: set() for f in FAMILIES}, []
    data = json.loads(path.read_text(encoding="utf-8"))
    return {f: {int(n) for n in data.get(f, [])} for f in FAMILIES}, list(data.get("known_stale", []))


def _tracked_files(repo_root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], capture_output=True, text=True, check=True, env=clean_git_env(), cwd=repo_root
    ).stdout
    return [p for p in out.splitlines() if not p.startswith(EXCLUDED_PREFIXES) and Path(p).name not in EXCLUDED_NAMES]


def _numbering_findings(live: set[str], retired: dict[str, set[int]]) -> list[str]:
    findings: list[str] = []
    for family in FAMILIES:
        live_numbers = {_number(t) for t in live if t[0] == family}
        for number in sorted(live_numbers & retired[family]):
            findings.append(f"{family}{number} is live in the threat model and in the retired ledger")
        known = live_numbers | retired[family]
        for number in range(1, max(known, default=0) + 1):
            if number not in known:
                findings.append(
                    f"{family}{number} is neither defined in the threat model nor in {LEDGER.name}; "
                    "a removed row's number is never reused"
                )
    return findings


def check(repo_root: Path = REPO_ROOT, files: list[str] | None = None, ledger_path: Path = LEDGER) -> list[str]:
    """Every finding, one line each; empty when clean."""
    model_path = repo_root / THREAT_MODEL
    if not model_path.is_file():
        # A companion repo owes no threat model of its own; its citations have nothing to resolve against.
        try:
            if forge_values.role(repo_root) == "companion":
                return []
        except ValueError:
            pass
        return [f"{THREAT_MODEL} is missing; cannot verify any threat-model citation"]
    try:
        live = live_ids(model_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [f"{THREAT_MODEL}: {exc}"]
    retired, known_stale = _ledger(ledger_path)
    findings = _numbering_findings(live, retired)
    live_numbers = {(t[0], _number(t)) for t in live}
    tolerated = {(entry["path"], entry["id"]) for entry in known_stale}
    matched: set[tuple[str, str]] = set()
    for name in files if files is not None else _tracked_files(repo_root):
        path = repo_root / name
        if not path.is_file() or name == THREAT_MODEL:
            continue
        for line, token in citations(path.read_text(encoding="utf-8", errors="replace")):
            if token in live or (token[-1].isdigit() and (token[0], _number(token)) in live_numbers):
                continue
            if (name, token) in tolerated:
                matched.add((name, token))
                continue
            findings.append(f"{name}:{line}: cites {token}, which {THREAT_MODEL} does not define")
    for path_name, token in sorted(tolerated - matched):
        findings.append(f"known_stale entry {path_name} {token} no longer matches a stale citation; remove it")
    return findings


def main() -> int:
    findings = check()
    for finding in findings:
        print(finding)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
