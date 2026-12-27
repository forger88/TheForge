#!/usr/bin/env python3
"""Enumerate, or verify a sync PR's handling of, every "For integrators"
step a TheForge release in a synced `_commit` range asked a downstream
project to act on.

`forge-sync` ("Walk the integrator steps") runs this script against a full
clone of `.copier-answers.yml`'s `_src_path` (the same clone "Hold SDLC
wording changes for the owner" already needs) to find every release in
range and every "For integrators" bullet each one carries, so the
sync PR can address each one explicitly instead of leaving it for the
integrator to notice by reading `docs/release-notes.md` themselves.

A release that shipped a machine-readable sidecar
(`docs/release-notes/<version>.integrator-steps.json`, written by the
`release-notes` skill's step 7) is read from that file, `breaking`/`refs`
included. A release with no sidecar (one tagged before this check existed)
falls back to the release's own `docs/release-notes.md` section: every
bullet under its "For integrators" heading that ends `(#N)` or
`(#N, #M, ...)` becomes an item (the first id is `item.id`, the rest
`item.refs`), flagged `breaking` when it falls inside that section's
"**Breaking changes:**" run (never for "**Breaking changes: none**").

A release is in range when it is merged into NEW and not into OLD's frontier:
the tag OLD's `git describe` string names (`v1.2.0-5-gabc` -> `v1.2.0`), or OLD
itself when it is a tag; a bare-hex OLD has none, so every tag merged into NEW
is in range. This lists a release tagged after the previous sync on a commit it
already held. A missing frontier tag falls back to `--no-merged OLD` with a stderr warning.

The tags counted are the ones that exist when the check runs, so a pre-merge
caller never passes `--as-of`. A post-merge grader passes the graded PR's merge
time (Unix seconds), which is what the flag is for; only a tag created by then
counts, so a release tagged later cannot change that PR's verdict. An annotated tag's date is its tagger date, a
lightweight tag's is its commit's. The filter runs over the final set, after
the frontier difference.

Usage:
    check_integrator_steps.py --template DIR --old REV --new REV
    check_integrator_steps.py --template DIR --old REV --new REV --pr-body FILE
    either form also takes [--as-of EPOCH]

Both forms read `docs/release-notes.md` and
`docs/release-notes/*.integrator-steps.json` at repo root in DIR (an
existing clone of `_src_path`), never under a `template/` or other subdir
-- the release notes describe changes to TheForge itself, which is DIR's
own root, not the seed a generated project receives.

Without `--pr-body`: prints `Integrator steps: <old>..<new> N: <ids or
"none">`, then one `- #<id> (<version>)[ [breaking]]: <summary>` line per
item, oldest release first. Exits 1 when N > 0 (there is something to walk
the integrator through), 0 when the range introduced no release or no
release in range carries any "For integrators" item.

With `--pr-body FILE`: re-enumerates the same list, then checks that each
item's `#<id>` token (not a longer number, not a cross-repo reference)
appears inside an "Integrator steps" section of FILE's text: from a
case-insensitive marker line (optionally a heading or bold) to the next
Markdown heading. This script's own enumeration lines don't count as an
answer. Exits 1 and prints one line per item missing from
the PR body (or, when the list is non-empty and FILE has no "Integrator
steps" marker at all, one line saying so); exits 0 when every item is
addressed, including the trivial case of an empty list.

Exits 2 on a bad `--old`/`--new` revision, a `--pr-body` file that does
not exist, or a malformed sidecar (JSON that isn't an object with an
`items` list of objects each carrying a string `id` and `summary`).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import looks_like_flag, run_git  # noqa: E402

GIT_TIMEOUT = 60
RELEASE_NOTES = "docs/release-notes.md"
SIDECAR_DIR = "docs/release-notes"
VERSION_HEADING_RE = re.compile(r"^## v(?P<version>\d+\.\d+\.\d+)\b")
INTEGRATORS_HEADING_RE = re.compile(r"^### For integrators\s*$")
BREAKING_HEADING_RE = re.compile(r"^\*\*Breaking changes:?\s*(none)?\*\*\s*$", re.IGNORECASE)
SECTION_HEADING_RE = re.compile(r"^#{1,3} ")
# The trailing `(#N)` or `(#N, #M, ...)` a bullet ends with; group 1 is every
# `#<digits>` inside the parens, split out below -- a bullet citing more than
# one issue (this repo's own release notes do this) must not be silently
# dropped just because it carries more than one id.
BULLET_WITH_ID_RE = re.compile(r"^-\s.*\((?P<refs>#\d+(?:,\s*#\d+)*)\)\s*$")
ISSUE_NUMBER_RE = re.compile(r"#(\d+)")
# Line-anchored so a mid-sentence "integrator steps" never opens the section.
INTEGRATOR_STEPS_MARKER_RE = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]+|\*\*)?Integrator steps\b", re.IGNORECASE | re.MULTILINE
)
HEADING_LINE_RE = re.compile(r"^#{1,6}\s")
# `git describe --tags --always` output, which is what Copier records as `_commit`.
DESCRIBE_RE = re.compile(r"(?P<tag>.+)-\d+-g[0-9a-f]+")
HEX_RE = re.compile(r"[0-9a-f]{7,40}")
FRONTIER_TAG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+/-]*")


class IntegratorStepsError(ValueError):
    """A revision can't be resolved, or a sidecar is malformed."""


@dataclass(frozen=True)
class Item:
    id: str
    version: str
    summary: str
    breaking: bool = False
    refs: tuple[str, ...] = ()


def _require_commit(template: Path, rev: str) -> None:
    result = run_git(
        ["git", "-C", str(template), "rev-parse", "--verify", "--quiet", "--end-of-options", f"{rev}^{{commit}}"],
        GIT_TIMEOUT,
    )
    if result.returncode != 0:
        raise IntegratorStepsError(f"{rev!r} is not a commit in {template}")


def _show(template: Path, rev: str, path: str) -> str | None:
    result = run_git(["git", "-C", str(template), "show", "--end-of-options", f"{rev}:{path}"], GIT_TIMEOUT)
    return result.stdout if result.returncode == 0 else None


def _tag_exists(template: Path, tag: str) -> bool:
    if not FRONTIER_TAG_RE.fullmatch(tag):
        return False
    # show-ref matches the ref exactly; rev-parse would also resolve a `<tag>-<n>-g<sha>` describe string.
    cmd = ["git", "-C", str(template), "show-ref", "--verify", "--end-of-options", f"refs/tags/{tag}"]
    result = run_git(cmd, GIT_TIMEOUT)
    return result.returncode == 0


def _frontier(template: Path, old: str) -> str | None:
    """The bound for `--no-merged`: `refs/tags/<tag>` for the frontier tag, `old` itself when the
    frontier tag is not in the clone or `old` names no tag, and `None` for a bare-hex `old` (no
    frontier: every tag merged into the new revision is in range). Only a `refs/tags/` name or the
    caller-validated `old` reaches git; `tag --no-merged` takes no `--end-of-options`."""
    if _tag_exists(template, old):
        return f"refs/tags/{old}"
    described = DESCRIBE_RE.fullmatch(old)
    if described:
        tag = described["tag"]
        if _tag_exists(template, tag):
            return f"refs/tags/{tag}"
        print(f"warning: frontier tag {tag!r} named by {old!r} is not in {template}; using {old!r} as the bound", file=sys.stderr)
        return old
    return None if HEX_RE.fullmatch(old) else old


def _created_by(template: Path, tags: set[str], as_of: int) -> set[str]:
    """The tags among `tags` created at or before `as_of` (Unix seconds); fails closed on a tag with no date."""
    listing = run_git(
        ["git", "-C", str(template), "for-each-ref", "--format=%(refname:strip=2) %(creatordate:unix)", "refs/tags"],
        GIT_TIMEOUT,
    )
    if listing.returncode != 0:
        raise IntegratorStepsError(f"could not read tag creation dates in {template}")
    dates = {name: date for name, _, date in (line.rpartition(" ") for line in listing.stdout.splitlines())}
    missing = sorted(tags - dates.keys())
    if missing:
        raise IntegratorStepsError(f"no creation date for tag {missing[0]!r} in {template}")
    try:
        return {tag for tag in tags if int(dates[tag]) <= as_of}
    except ValueError as exc:
        raise IntegratorStepsError(f"unreadable tag creation date in {template}: {exc}") from exc


def _release_tags_in_range(template: Path, old: str, new: str, as_of: int | None = None) -> list[str]:
    """Every tag merged into `new` and not into `old`'s frontier (see the module docstring) -- the
    releases a sync from `old` to `new` crosses, a late-tagged one included -- oldest first."""
    merged = run_git(["git", "-C", str(template), "tag", "--merged", new], GIT_TIMEOUT)
    frontier = _frontier(template, old)
    not_merged = None
    if frontier is not None:
        not_merged = run_git(["git", "-C", str(template), "tag", "--no-merged", frontier], GIT_TIMEOUT)
    if merged.returncode != 0 or (not_merged is not None and not_merged.returncode != 0):
        raise IntegratorStepsError(f"could not list tags in {template} merged into {new} / not merged into {frontier}")
    in_range = set(merged.stdout.split())
    if not_merged is not None:
        in_range &= set(not_merged.stdout.split())
    if not in_range:
        return []
    if as_of is not None:
        in_range = _created_by(template, in_range, as_of)

    def _sort_key(tag: str) -> tuple:
        result = run_git(["git", "-C", str(template), "log", "-1", "--format=%ct", "--end-of-options", tag], GIT_TIMEOUT)
        return (result.stdout.strip() or "0", tag)

    return sorted(in_range, key=_sort_key)


def _sidecar_items(template: Path, tag: str, version: str) -> list[Item] | None:
    raw = _show(template, tag, f"{SIDECAR_DIR}/{version}.integrator-steps.json")
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        items_raw = data["items"]
        items = [
            Item(
                id=str(item["id"]),
                version=version,
                summary=str(item["summary"]),
                breaking=bool(item.get("breaking", False)),
                refs=tuple(str(ref) for ref in item.get("refs", ())),
            )
            for item in items_raw
        ]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise IntegratorStepsError(f"{tag}:{SIDECAR_DIR}/{version}.integrator-steps.json is malformed: {exc}") from exc
    return items


def _fallback_items(template: Path, tag: str, version: str) -> list[Item]:
    notes = _show(template, tag, RELEASE_NOTES)
    if notes is None:
        return []
    return items_from_notes(notes, version)


def items_from_notes(notes: str, version: str) -> list[Item]:
    """Every "For integrators" bullet ending `(#N)` in `version`'s section of `notes`."""
    lines = notes.splitlines()
    in_version = False
    in_integrators = False
    breaking = False
    breaking_bullet_seen = False
    items: list[Item] = []
    for line in lines:
        version_match = VERSION_HEADING_RE.match(line)
        if version_match:
            in_version = version_match["version"] == version
            in_integrators = False
            continue
        if not in_version:
            continue
        if INTEGRATORS_HEADING_RE.match(line):
            in_integrators = True
            breaking = False
            breaking_bullet_seen = False
            continue
        if in_integrators and SECTION_HEADING_RE.match(line):
            in_integrators = False
            continue
        if not in_integrators:
            continue
        # "**Breaking changes:**" (no "none") starts a run of breaking
        # bullets; the section shape (`release-notes/SKILL.md.jinja`) puts
        # a blank line both before that run (the heading's own trailing
        # blank) and after it (before the plain bullets that follow), with
        # no heading of its own between the two bullet runs -- so the
        # *first* bullet seen after the heading starts the run, and the
        # first blank line seen *after that first bullet* ends it.
        if BREAKING_HEADING_RE.match(line):
            breaking = "none" not in line.lower()
            breaking_bullet_seen = False
            continue
        if not line.strip():
            if breaking_bullet_seen:
                breaking = False
            continue
        bullet_match = BULLET_WITH_ID_RE.match(line)
        if bullet_match:
            if breaking:
                breaking_bullet_seen = True
            refs = ISSUE_NUMBER_RE.findall(bullet_match["refs"])
            items.append(
                Item(
                    id=refs[0],
                    version=version,
                    summary=line[2:].strip(),
                    breaking=breaking,
                    refs=tuple(refs[1:]),
                )
            )
    return items


def collect(template: Path, old: str, new: str, as_of: int | None = None) -> list[Item]:
    """Every "For integrators" item from every release in range (see the module docstring),
    oldest release first. An id already seen in an earlier release is dropped
    (first release wins); two items of one release are both kept."""
    _require_commit(template, old)
    _require_commit(template, new)
    items: list[Item] = []
    seen: set[str] = set()
    for tag in _release_tags_in_range(template, old, new, as_of):
        version = tag.lstrip("v")
        release_items = _sidecar_items(template, tag, version)
        if release_items is None:
            release_items = _fallback_items(template, tag, version)
        # Dedupe only against earlier releases: a notes-only release with two
        # bullets citing one ticket must keep both steps.
        items.extend(item for item in release_items if item.id not in seen)
        seen.update(item.id for item in release_items)
    return items


def _addressed_lines(body: str) -> list[str] | None:
    """Lines inside an "Integrator steps" section (marker line to the next
    non-marker Markdown heading, or end of body); None when no marker."""
    lines: list[str] = []
    found = False
    in_section = False
    for line in body.splitlines():
        if INTEGRATOR_STEPS_MARKER_RE.match(line):
            in_section = found = True
        elif HEADING_LINE_RE.match(line):
            in_section = False
        if in_section:
            lines.append(line)
    return lines if found else None


def _check_pr_body(body: str, items: list[Item]) -> list[str]:
    if not items:
        return []
    section = _addressed_lines(body)
    if section is None:
        return ['The PR body has no "Integrator steps" section, and this sync range carries integrator steps.']
    failures = []
    for item in items:
        escaped = re.escape(item.id)
        token = re.compile(rf"(?<![\w/.\-])#{escaped}(?!\d)")
        # The script's own enumeration line is not an answer to itself.
        enumeration = re.compile(rf"^\s*-\s+#{escaped}\s+\(\d+\.\d+\.\d+\)")
        if not any(token.search(line) and not enumeration.match(line) for line in section):
            failures.append(
                f'#{item.id} ({item.version}) is not addressed in the PR body\'s "Integrator steps" section: '
                f"{item.summary}"
            )
    return failures


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], add_help=False)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    parser.add_argument("--pr-body", type=Path, default=None)
    parser.add_argument("--as-of", type=int, default=None, metavar="EPOCH")
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2

    for value in (args.old, args.new):
        if looks_like_flag(value):
            print(f"error: revision begins with '-'; refusing to pass it to git: {value!r}", file=sys.stderr)
            return 2

    try:
        items = collect(args.template, args.old, args.new, args.as_of)
    except IntegratorStepsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.pr_body is not None:
        if not args.pr_body.is_file():
            print(f"error: {args.pr_body} does not exist", file=sys.stderr)
            return 2
        body = args.pr_body.read_text(encoding="utf-8", errors="replace")
        failures = _check_pr_body(body, items)
        for failure in failures:
            print(failure, file=sys.stderr)
        return 1 if failures else 0

    ids = ", ".join(item.id for item in items) or "none"
    print(f"Integrator steps: {args.old}..{args.new} {len(items)}: {ids}")
    for item in items:
        flag = " [breaking]" if item.breaking else ""
        print(f"- #{item.id} ({item.version}){flag}: {item.summary}")
    return 1 if items else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
