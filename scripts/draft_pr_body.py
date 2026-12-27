#!/usr/bin/env python3
"""Draft a PR body from the repo's own PR template, filling only what the review gate itself computes.

Usage: draft_pr_body.py [--base REF] [--out FILE] [--fix-of PR [--fix-of-body FILE]]

Reads the working tree's `.github/pull_request_template.md` and the changes between the merge base with
REF (default `refs/remotes/origin/main`) and HEAD, and writes every template field in template order.
Makes no network call, except that `--fix-of PR` (a small-fix-lane PR, SDLC-125) reads that merged PR's body
with `gh api` unless `--fix-of-body FILE` supplies it. The builder fills the rest, then grades the file with
`check_review_gate_premerge.sh --draft BODY_FILE` before opening the PR (`implement-with-merge` step 2).

Invariant: a value the checker reads as filled is written only for `Process: n/a` and
`Security docs: none matched`, each decided by the gate's own functions; everything needing the
builder's judgement keeps a `<...>` placeholder span, which the checker rejects. Hint lines are HTML
comments, which the checker strips, so a hint can never satisfy a field.

The one extension is `--fix-of`: it also writes the `Lane:` line and carries over, from the merged PR it
fixes, the `Requirements:`, `Process:`, `Guides:` and `Door:` values it filled and a `Security docs:` value
whose rows still cover every row the fix matches, and writes `Release note: none`. The builder confirms
each carried value still holds; `Neutrality:` keeps its placeholder, with the original's value as a hint.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import check_review_gate as gate
import threat_model_match
from _git_subprocess import run_git

GIT_TIMEOUT = 60
MODEL_PATH = Path(gate.SECURITY_DOCS_PREFIX) / "threat-model.md"
TEMPLATE_PATH = Path(".github") / "pull_request_template.md"


def _git(root: Path, *args: str) -> str:
    done = run_git(["git", "--no-replace-objects", "-C", str(root), *args], GIT_TIMEOUT)
    if done.returncode != 0:
        raise ValueError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def changes(root: Path, base_ref: str) -> tuple[list[str], str]:
    """Paths changed, and the diff, between the merge base with `base_ref` and HEAD."""
    base = _git(root, "merge-base", base_ref, "HEAD").strip()
    paths = [line for line in _git(root, "diff", "--name-only", base, "HEAD").splitlines() if line]
    if not paths:
        raise ValueError(f"no file differs between {base_ref} and HEAD; commit the work first")
    return paths, _git(root, "diff", base, "HEAD")


def _hint(text: str) -> str:
    return f"<!-- {text} -->\n"


def process_field(label: str, placeholder: str, paths: list[str]) -> str:
    governed = [path for path in paths if any(p.search(path) for p in gate.PROCESS_GOVERNED_PATTERNS)]
    if not governed:
        return f"{label}: n/a"
    return _hint(f"governed paths changed: {', '.join(governed)}") + f"{label}: {placeholder}"


def tests_field(label: str, placeholder: str, paths: list[str], scripts_dir: Path) -> str:
    modules = gate.load_coverage_modules(scripts_dir)
    listed = [(path, modules[path]) for path in paths if path in modules]
    if not listed:
        return f"{label}: {placeholder}"
    baseline = json.loads((scripts_dir / "coverage_baseline.json").read_text(encoding="utf-8"))["modules"]
    lines = [f"{key}: baseline {baseline[key]} → branch <pct>" for _, key in listed]
    return f"{label}: {placeholder}\n" + "\n".join(lines)


def security_field(label: str, placeholder: str, paths: list[str], diff: str, model: Path) -> str:
    if not model.is_file():
        return f"{label}: {placeholder}"
    matched = sorted(threat_model_match.match_rows(threat_model_match.parse_rows(model.read_text(encoding="utf-8")), paths, diff))
    in_docs = [path for path in paths if path.startswith(gate.SECURITY_DOCS_PREFIX)]
    if not matched and not in_docs:
        return f"{label}: none matched"
    notes = []
    if matched:
        notes.append(f"rows matched: {', '.join(matched)}")
    if in_docs:
        notes.append(f"{', '.join(in_docs)} changed: the shape must be delta, citation correction, design-exit or fold")
    return _hint("; ".join(notes)) + f"{label}: {placeholder}"


def review_field(label: str, placeholder: str, paths: list[str]) -> str:
    light, first = gate.is_light_gate_eligible(paths)
    notes = ["light gate is possible" if light else f"full gate applies, first disqualifying path: {first}"]
    guards = gate.guard_rules_targets(paths)
    if guards:
        notes.append(
            f"guard scripts changed ({', '.join(guards)}): Evidence needs the guard_rules.py summary line "
            "and a `Rule list (before fix):` block"
        )
    return _hint("; ".join(notes)) + f"{label}: {placeholder}"


CARRIED_FIELDS = ("Requirements", "Process", "Guides", "Door")
GH_TIMEOUT = 60


def fetch_pr_body(number: int) -> str:
    """The body of merged PR `number` in this repository, read with `gh api`."""
    done = subprocess.run(
        ["gh", "api", f"repos/:owner/:repo/pulls/{number}", "--jq", ".body // \"\""],
        capture_output=True, text=True, timeout=GH_TIMEOUT, check=False,
    )
    if done.returncode != 0:
        raise ValueError(f"could not read PR #{number} with gh api: {done.stderr.strip()}")
    return done.stdout


def lane_field(label: str, placeholder: str, number: int, original: str, fields: list[tuple[str, str]], matched: set[str], in_docs: bool) -> str | None:
    """The value a lane PR carries over from `original` for `label`, or None when the field is not carried."""
    if label == "Lane":
        return f"{label}: small-fix of #{number}"
    if label == "Release note":
        return f"{label}: none"
    value = gate.field_value(original, label, fields)
    filled = not gate.is_unfilled(value, placeholder)
    if label in CARRIED_FIELDS:
        return f"{label}: {value}" if filled else None
    if label == "Neutrality" and value:
        return _hint(f"original PR's value: {value}") + f"{label}: {placeholder}"
    if label == "Security docs" and filled and not in_docs:
        carried = set(gate.THREAT_ROW_ID_RE.findall(value))
        if re.match(r"(?:none matched|rows\b.*still true)", value, re.IGNORECASE | re.DOTALL) and matched <= carried:
            return f"{label}: {value}"
    return None


def build_body(root: Path, base_ref: str, scripts_dir: Path | None = None, fix_of: tuple[int, str] | None = None) -> str:
    fields = gate.load_pr_template_fields(root / TEMPLATE_PATH)
    paths, diff = changes(root, base_ref)
    scripts_dir = scripts_dir or Path(__file__).resolve().parent
    parts = []
    matched: set[str] = set()
    in_docs = any(path.startswith(gate.SECURITY_DOCS_PREFIX) for path in paths)
    model = root / MODEL_PATH
    if model.is_file():
        matched = set(threat_model_match.match_rows(threat_model_match.parse_rows(model.read_text(encoding="utf-8")), paths, diff))
    for label, placeholder in fields:
        carried = lane_field(label, placeholder, fix_of[0], fix_of[1], fields, matched, in_docs) if fix_of else None
        if carried is not None:
            parts.append(carried)
        elif label == "Process":
            parts.append(process_field(label, placeholder, paths))
        elif label == "Tests":
            parts.append(tests_field(label, placeholder, paths, scripts_dir))
        elif label == "Security docs":
            parts.append(security_field(label, placeholder, paths, diff, root / MODEL_PATH))
        elif label == "Review":
            parts.append(review_field(label, placeholder, paths))
        else:
            parts.append(f"{label}: {placeholder}")
    return "\n\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="refs/remotes/origin/main")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--fix-of", type=int, metavar="PR", help="the merged PR this small-fix-lane PR fixes")
    parser.add_argument("--fix-of-body", type=Path, metavar="FILE", help="that PR's body, instead of reading it with gh api")
    args = parser.parse_args(argv)
    if args.fix_of_body and not args.fix_of:
        parser.error("--fix-of-body needs --fix-of")
    root = Path(_git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
    try:
        fix_of = None
        if args.fix_of:
            original = args.fix_of_body.read_text(encoding="utf-8") if args.fix_of_body else fetch_pr_body(args.fix_of)
            fix_of = (args.fix_of, original)
        body = build_body(root, args.base, fix_of=fix_of)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"draft_pr_body: {exc}", file=sys.stderr)
        return 1
    if args.out:
        args.out.write_text(body, encoding="utf-8")
    else:
        sys.stdout.write(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
