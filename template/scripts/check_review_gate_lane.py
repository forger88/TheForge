#!/usr/bin/env python3
"""The small-fix lane's mechanical conditions (SDLC-125; .forge/review-gate.md, "The small-fix lane").

Run by `check_review_gate_premerge.sh` for a PR whose body carries a `Lane: small-fix of #<n>` line, from
`origin/main`'s own copy. It checks conditions 1 to 3 of the lane against the original PR it names (merged
within LANE_MAX_AGE_DAYS; every changed file inside the original's footprint; at most LANE_MAX_LINES changed
lines outside tests) and that each `resumed` review entry names an id that performed that axis on the original
PR or an earlier lane PR in its chain, and not on every LANE_FRESH_EVERY-th one. The review-entry shape and the
cross-PR reuse exemption live in `check_review_gate.py`, which owns the `Review:` field.

Usage: check_review_gate_lane.py --lane BODY FILES CHANGES ORIGINAL_JSON ORIGINAL_FILES EARLIER_DIR [TODAY]
       check_review_gate_lane.py --lane-original BODY_FILE
CHANGES holds `<changed lines>\\t<path>` per line; ORIGINAL_JSON is the original PR's `merged_at` and `body`.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import check_review_gate as gate

LANE_MAX_LINES = 80  # changed lines outside test files
LANE_MAX_AGE_DAYS = 14  # how recently the fixed change merged
TEST_EXTENSIONS = r"(?:py|sh|js|mjs|cjs|ts|tsx|jsx|go)"  # the source languages the repo's own tests are written in
TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?/|test_[^/.]+\." + TEST_EXTENSIONS + r"$|[^/]*_test\." + TEST_EXTENSIONS + r"$|[^/]*\.(?:test|spec)\." + TEST_EXTENSIONS + r"$)"
)
NOT_TEST_ROOTS = (".github/", ".claude/")  # workflows and hooks run with credentials, so a test-shaped name there is never a test
ALWAYS_ALLOWED = ("docs/forge-overrides.md",)
THREAT_MODEL = "docs/security/threat-model.md"
USAGE = (
    "usage: check_review_gate_lane.py --lane BODY FILES CHANGES ORIGINAL_JSON ORIGINAL_FILES EARLIER_DIR [TODAY]\n"
    "       check_review_gate_lane.py --lane-original BODY_FILE"
)


def is_test_path(path: str) -> bool:
    """True for a test source file or a file under a test directory, outside the workflow and hook directories (SDLC-125)."""
    return TEST_PATH_RE.search(path) is not None and not _footprint_key(path).startswith(NOT_TEST_ROOTS)


def _footprint_key(path: str) -> str:
    """A path with its template prefix and `.jinja` suffix removed, so a root file and its template twin match."""
    path = path.removeprefix("template/")
    return path.removesuffix(".jinja")


def _stem(key: str) -> str:
    """A footprint key's module stem, from its rendered file name."""
    return Path(gate.rendered_file_name(Path(key).name)).stem


def _is_test_for(path: str, stems: set[str]) -> bool:
    """A test source file named for one of the original's modules: `test_<stem>.<ext>`, `<stem>_test.<ext>`, `<stem>.test.<ext>` or `<stem>.spec.<ext>`."""
    name = Path(path).name
    named = any(
        re.fullmatch(rf"(?:test_{re.escape(stem)}|{re.escape(stem)}(?:_test|\.test|\.spec))\.{TEST_EXTENSIONS}", name) for stem in stems
    )
    return named and is_test_path(path)


def _named_rows(body: str) -> set[str]:
    """Threat-model row ids the body's `Security docs:` paragraph names."""
    field = gate.HTML_COMMENT_RE.sub("", body).partition("Security docs:")[2].split("\n\n")[0]
    return set(gate.THREAT_ROW_ID_RE.findall(field))


def lane_footprint_failures(paths: list[str], original_files: list[str], original_body: str, body: str = "") -> list[str]:
    """Every changed file must be one the original PR changed (or its twin), a test named for one of them, the overrides
    log, or the threat model when this PR's `Security docs:` line names only rows the original's named (SDLC-125)."""
    keys = {_footprint_key(path) for path in original_files}
    stems = {_stem(key) for key in keys if len(_stem(key)) >= 3}
    original_rows, own_rows = _named_rows(original_body), _named_rows(body)
    failures = []
    for path in paths:
        if _footprint_key(path) in keys or path in ALWAYS_ALLOWED or _is_test_for(path, stems):
            continue
        if path == THREAT_MODEL and own_rows and own_rows <= original_rows:
            continue
        failures.append(f"Lane: {path} is outside the original PR's footprint (SDLC-125; .forge/review-gate.md, \"The small-fix lane\").")
    return failures


def lane_size_failures(paths: list[str], changes: dict[str, int]) -> list[str]:
    missing = [path for path in paths if path not in changes]
    if missing:
        return [f"Lane: the changed-line count of {', '.join(missing)} is unknown, so the {LANE_MAX_LINES}-line cap cannot be checked."]
    total = sum(changes[path] for path in paths if not is_test_path(path))
    if total > LANE_MAX_LINES:
        return [f"Lane: {total} changed lines outside test files exceed the lane's {LANE_MAX_LINES}-line cap (SDLC-125)."]
    return []


def lane_age_failures(merged_at: str | None, today: date) -> list[str]:
    if not merged_at:
        return ["Lane: the original PR has not merged, so there is no merged change to fix (SDLC-125)."]
    try:
        merged = date.fromisoformat(merged_at[:10])
    except ValueError:
        return [f"Lane: the original PR's merge date {merged_at!r} cannot be read."]
    if (today - merged).days > LANE_MAX_AGE_DAYS:
        return [f"Lane: the original PR merged {(today - merged).days} days ago, past the lane's {LANE_MAX_AGE_DAYS}-day limit (SDLC-125)."]
    return []


def lane_review_failures(body: str, earlier: dict[int, str]) -> list[str]:
    """A `resumed` entry needs an id that performed that axis on the original or its chain, and not on a fresh round."""
    chain = gate.lane_chain(body, earlier)
    allowed = gate.lane_resumable_ids(body, earlier)
    failures = []
    for axis, slot in gate.axis_slots(body).items():
        if not gate.RESUMED_RE.search(slot):
            continue
        if gate.lane_round_is_fresh(chain):
            failures.append(f"Lane: this is lane PR {len(chain) + 1} in its chain; {axis} must be a fresh clean-context reviewer, not `resumed` (SDLC-125).")
        ids = gate.sub_agent_ids(slot)
        stray = sorted(ids - allowed[axis]) if ids else ["(no sub-agent id)"]
        if stray:
            failures.append(f"Lane: {axis} `resumed` by {', '.join(stray)}, who did not perform {axis} on the original PR or an earlier lane PR in its chain.")
    return failures


def lane_failures(body: str, paths: list[str], changes: dict[str, int], original: dict, original_files: list[str], earlier: dict[int, str], today: date) -> list[str]:
    """Every failure a `Lane:` PR has against the lane's conditions 1 to 3 and its review record."""
    number = gate.lane_original(body)
    if number is None:
        return []
    original_body = str(original.get("body", ""))
    failures = lane_age_failures(original.get("merged_at"), today)
    if gate.lane_original(original_body) is not None:
        failures.append(f"Lane: PR #{number} is itself a lane PR; name the original change it fixes (SDLC-125).")
    failures += lane_footprint_failures(paths, original_files, original_body, body)
    failures += lane_size_failures(paths, changes)
    return failures + lane_review_failures(body, earlier)


def lane_original_main(argv: list[str]) -> int:
    """`--lane-original BODY_FILE`: print the original PR number a `Lane:` line names, or nothing."""
    if len(argv) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    number = gate.lane_original(Path(argv[0]).read_text(encoding="utf-8", errors="replace"))
    if number is not None:
        print(number)
    return 0


def lane_main(argv: list[str]) -> int:
    """`--lane BODY FILES CHANGES ORIGINAL_JSON ORIGINAL_FILES EARLIER_DIR [TODAY]`; CHANGES is `<lines>\\t<path>` per line."""
    if len(argv) not in (6, 7):
        print(USAGE, file=sys.stderr)
        return 2
    try:
        today = date.fromisoformat(argv[6]) if len(argv) == 7 else datetime.now(timezone.utc).date()
        body = Path(argv[0]).read_text(encoding="utf-8", errors="replace")
        paths = [line.strip() for line in Path(argv[1]).read_text(encoding="utf-8").splitlines() if line.strip()]
        changes = {}
        for line in Path(argv[2]).read_text(encoding="utf-8").splitlines():
            count, _, path = line.partition("\t")
            if count.isdecimal():
                changes[path] = int(count)
        original = json.loads(Path(argv[3]).read_text(encoding="utf-8"))
        original_files = [line.strip() for line in Path(argv[4]).read_text(encoding="utf-8").splitlines() if line.strip()]
        earlier = gate.read_earlier(Path(argv[5]))
    except (OSError, ValueError) as exc:
        print(f"lane check could not read its input ({exc}); failing closed.", file=sys.stderr)
        return 1
    failures = lane_failures(body, paths, changes, original, original_files, earlier, today)
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if failures else 0


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--lane":
        return lane_main(argv[1:])
    if argv and argv[0] == "--lane-original":
        return lane_original_main(argv[1:])
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
