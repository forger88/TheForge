#!/usr/bin/env python3
"""Forge overrides-log guard (`.forge/forge-overrides.md`, "Editing a forge-owned file").

Forge-owned means listed in `forge-manifest.json` (git blobs of upstream's render at `_commit`),
not matched by path. `check` is offline: it fails (exit 1) on an unlogged divergence from that
render, a changed file whose log entry did not change, or a manifest that moves without `_commit`
or without the answers it was rendered from (a render's other input).
It exits 2 on any state it cannot verify, never a pass.
`build <render-dir>` writes the manifest from a render the caller made, and never runs Copier itself.
The seeded-file list comes from upstream's render, recorded in the manifest at `build`, never from the commit being judged: a commit that
added a forge-owned path to its own list would otherwise exempt it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import (  # noqa: E402
    copier_yml_at,
    display_url,
    looks_like_flag,
    normalise_endpoint,
    run_git,
    source_url,
)
from bootstrap import parse_answers  # noqa: E402

MANIFEST = "forge-manifest.json"
LOG = "docs/forge-overrides.md"
RULES = ".forge/forge-overrides.md"
ANSWERS = ".copier-answers.yml"
TIMEOUT = 60
CLONE_TIMEOUT = 300

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_BACKTICKED_RE = re.compile(r"`([^`]+)`")
_SEEDED_ITEM_RE = re.compile(r"^- `([^`]+)`")
_SKIP_ITEM_RE = re.compile(r"""^\s+-\s+["']?(.+?)["']?\s*(?:#.*)?$""")


class Unverifiable(Exception):
    """A state the check cannot read; main() turns it into exit 2."""


def _git(root: Path, *args: str) -> str:
    result = run_git(["git", "-C", str(root), *args], TIMEOUT)
    if result.returncode != 0:
        raise Unverifiable(f"git {args[0]} failed: {result.stderr.strip() or result.returncode}")
    return result.stdout


def _git_or_none(root: Path, *args: str) -> str | None:
    result = run_git(["git", "-C", str(root), *args], TIMEOUT)
    return result.stdout if result.returncode == 0 else None


def blobs(root: Path, rev: str | None) -> dict[str, str]:
    """path -> blob id at `rev`, or in the index when `rev` is None."""
    if rev is None:
        out = _git(root, "ls-files", "-s", "-z")
        return {rec.split("\t", 1)[1]: rec.split()[1] for rec in out.split("\0") if rec}
    out = _git(root, "ls-tree", "-r", "-z", "--end-of-options", rev)
    return {rec.split("\t", 1)[1]: rec.split()[2] for rec in out.split("\0") if rec}


def read_text(root: Path, rev: str | None, path: str) -> str | None:
    spec = f":{path}" if rev is None else f"{rev}:{path}"
    return _git_or_none(root, "show", "--end-of-options", spec)


def entry_paths(log_text: str) -> dict[str, tuple[int, int]]:
    """path -> (first, last) line number of its `###` entry, read only after the `## Overrides`
    heading so the fenced entry-shape example is never an entry."""
    lines = log_text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "## Overrides"), None)
    if start is None:
        return {}
    stop = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    lines = lines[:stop]
    boundaries = [i for i in range(start + 1, len(lines)) if lines[i].startswith("#")]
    entries: dict[str, tuple[int, int]] = {}
    for i in boundaries:
        if not lines[i].startswith("### "):
            continue
        following = [b for b in boundaries if b > i]
        last = following[0] if following else len(lines)
        for path in _BACKTICKED_RE.findall(lines[i]):
            entries[path] = (i + 1, last)
    return entries


def unbackticked_heading(log_text: str, path: str) -> int | None:
    """Line number of a `### ` heading that contains `path` without backticks, which the check
    does not count as an entry, or None."""
    for number, line in enumerate(log_text.splitlines(), start=1):
        if line.startswith("### ") and re.search(rf"(?<![\w./-]){re.escape(path)}(?![\w./-])", line) and f"`{path}`" not in line:
            return number
    return None


def seeded_paths(rules_text: str) -> set[str]:
    """The backticked bullets under `## Seeded files` in `.forge/forge-overrides.md`."""
    lines = rules_text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "## Seeded files"), None)
    if start is None:
        raise Unverifiable(f"{RULES} has no '## Seeded files' section")
    found: set[str] = set()
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        match = _SEEDED_ITEM_RE.match(line)
        if match:
            found.add(match.group(1))
    return found


def divergent(manifest_files: dict[str, str], target: dict[str, str], seeded: set[str]) -> set[str]:
    return {p for p, blob in manifest_files.items() if p not in seeded and target.get(p) != blob}


def changed_lines(root: Path, base: str | None, rev: str | None, path: str) -> set[int]:
    """Line numbers of `path` in the target that the span added or changed (a pure deletion counts
    as the line after it). With no base, every line is new."""
    if base is None:
        text = read_text(root, rev, path) or ""
        return set(range(1, len(text.splitlines()) + 2))
    args = ["diff", "--cached", "-U0", "--no-color", base] if rev is None else ["diff", "-U0", "--no-color", base, rev]
    out = _git(root, *args, "--", path)
    lines: set[int] = set()
    for line in out.splitlines():
        match = _HUNK_RE.match(line)
        if match:
            first, count = int(match.group(1)), int(match.group(2) if match.group(2) is not None else 1)
            lines.update(range(first, first + max(count, 1)))
    return lines


def resolve_span(root: Path, range_arg: str | None) -> tuple[str | None, str | None]:
    """(base rev or None for the empty tree, target rev or None for the index)."""
    if range_arg:
        base, sep, head = range_arg.partition("..")
        if not sep or not base or not head:
            raise Unverifiable(f"--range wants BASE..HEAD, got {range_arg!r}")
        return base, head
    if _git_or_none(root, "rev-parse", "--verify", "-q", "HEAD") is None:
        return None, None
    merge_base = _git_or_none(root, "merge-base", "HEAD", "origin/main")
    return (merge_base or "HEAD").strip(), None


def _commit_of(text: str | None) -> str | None:
    return parse_answers(text).get("_commit") if text else None


def _rebuilt_for_new_answers(root: Path, base: str | None, manifest: dict, target_blobs: dict[str, str]) -> bool:
    """True when the new manifest records the current answers file and the manifest it replaces
    recorded a different one (or none): a recopy that fills in tracker numbers changes every render
    that cites them while `_commit` stays put."""
    old_text = read_text(root, base, MANIFEST) if base else None
    if old_text is None:
        return False
    try:
        old = json.loads(old_text)
    except ValueError:
        return False
    if not isinstance(old, dict):
        return False
    recorded = manifest.get("answers")
    return recorded == target_blobs.get(ANSWERS) and recorded != old.get("answers")


def check(root: Path, range_arg: str | None = None) -> tuple[list[str], list[str]]:
    """(violations, warnings); raises Unverifiable."""
    base, target = resolve_span(root, range_arg)
    target_blobs = blobs(root, target)
    base_blobs = blobs(root, base) if base is not None else {}

    manifest_text = read_text(root, target, MANIFEST)
    if manifest_text is None:
        raise Unverifiable(f"no {MANIFEST}: render this project's _commit and run `python3 scripts/check_forge_overrides_log.py build <render dir>`")
    try:
        manifest = json.loads(manifest_text)
        manifest_commit, manifest_files = manifest["_commit"], manifest["files"]
        manifest_seeded = manifest.get("seeded")
        if not isinstance(manifest_commit, str) or not isinstance(manifest_files, dict):
            raise TypeError
        if manifest_seeded is not None and not (
            isinstance(manifest_seeded, list) and all(isinstance(item, str) for item in manifest_seeded)
        ):
            raise TypeError
    except (ValueError, KeyError, TypeError) as exc:
        raise Unverifiable(f"{MANIFEST} is malformed: {exc!r}") from exc
    commit = _commit_of(read_text(root, target, ANSWERS))
    if commit is None:
        raise Unverifiable(f"{ANSWERS} is missing or has no _commit")
    rules_text, log_text = read_text(root, target, RULES), read_text(root, target, LOG)
    if rules_text is None or log_text is None:
        raise Unverifiable(f"{RULES} or {LOG} is missing")

    violations: list[str] = []
    if manifest_commit != commit:
        violations.append(f"{MANIFEST} names _commit {manifest_commit!r} but {ANSWERS} says {commit!r}; rebuild it from a render of {commit}")
    if (
        base_blobs.get(MANIFEST) != target_blobs.get(MANIFEST)
        and _commit_of(read_text(root, base, ANSWERS) if base else None) == commit
        and not _rebuilt_for_new_answers(root, base, manifest, target_blobs)
    ):
        violations.append(f"{MANIFEST} changed but _commit did not; it moves only with _commit or with the {ANSWERS} it was rebuilt from")

    entries = entry_paths(log_text)
    warnings: list[str] = []
    if manifest_seeded is None:
        # A manifest built before it recorded the list: judged from the target as before, which
        # a commit can edit, until the next sync rebuilds the manifest.
        seeded = seeded_paths(rules_text)
        warnings.append(f"{MANIFEST} has no 'seeded' list, so the seeded files are read from {RULES} in the commit being judged; rebuild it at the next sync")
    else:
        seeded = set(manifest_seeded)
    diverged = divergent(manifest_files, target_blobs, seeded)
    log_changes: set[int] | None = None
    for path in sorted(diverged):
        if path not in entries:
            hint = unbackticked_heading(log_text, path)
            violations.append(
                f"{path} differs from upstream's render at {commit} but {LOG} has no entry naming it"
                + (f"; line {hint} names it without backticks, and an entry heading is `### ` plus the path in backticks" if hint else "")
            )
            continue
        if base_blobs.get(path) == target_blobs.get(path):
            continue
        log_changes = changed_lines(root, base, target, LOG) if log_changes is None else log_changes
        first, last = entries[path]
        if not any(first <= n <= last for n in log_changes):
            violations.append(f"{path} changed in this branch but its entry in {LOG} did not")
    warnings += [
        f"{LOG}: the entry for {path} can be removed, the file matches upstream's render"
        for path in sorted(set(entries) & set(manifest_files) - seeded)
        if target_blobs.get(path) == manifest_files[path]
    ]
    return violations, warnings


def git_blob_id(path: Path) -> str:
    data = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def skip_if_exists(copier_yml: str) -> list[str]:
    """The block list under `_skip_if_exists:`; a flow-style value is refused, not guessed at."""
    lines = copier_yml.splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^_skip_if_exists:", line):
            if line.split(":", 1)[1].split("#")[0].strip():
                raise Unverifiable("copier.yml's _skip_if_exists is not a block list")
            items: list[str] = []
            for item in lines[i + 1 :]:
                match = _SKIP_ITEM_RE.match(item)
                if match:
                    items.append(match.group(1))
                elif item.strip() and not item.lstrip().startswith("#"):
                    break
            return items
    return []


def upstream_copier_yml(commit: str, src_path: str) -> str:
    """`copier.yml` at `commit` in a bare clone of `src_path`."""
    if looks_like_flag(commit) or looks_like_flag(src_path):
        raise Unverifiable("_commit or _src_path begins with '-'; refusing to treat it as a git argument")
    url = source_url(src_path)
    with tempfile.TemporaryDirectory() as tmp:
        cloned = run_git(["git", "clone", "--bare", "--filter=blob:none", "--quiet", "--", url, tmp], CLONE_TIMEOUT)
        if cloned.returncode != 0:
            raise Unverifiable(f"could not clone {display_url(url)}")
        text = copier_yml_at(tmp, normalise_endpoint(commit), TIMEOUT, run_git)
    if text is None:
        raise Unverifiable(f"no copier.yml at {commit} in {display_url(url)}")
    return text


def build(render_dir: Path, root: Path, copier_yml_file: Path | None = None) -> dict[str, object]:
    """`copier_yml_file` replaces the clone, for a render of a dirty working tree whose `_commit`
    names a commit that exists only in Copier's own temporary clone (`scripts/check-render.sh`)."""
    answers_path = root / ANSWERS
    if not answers_path.exists():
        raise Unverifiable(f"{answers_path} not found")
    answers = parse_answers(answers_path.read_text())
    commit, src_path = answers.get("_commit"), answers.get("_src_path")
    if not commit or (not src_path and copier_yml_file is None):
        raise Unverifiable(f"{ANSWERS} has no _commit or _src_path (is the template source a git repository?)")
    copier_yml = copier_yml_file.read_text(encoding="utf-8") if copier_yml_file else upstream_copier_yml(commit, src_path or "")
    excluded = {ANSWERS, MANIFEST, *skip_if_exists(copier_yml)}
    files: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(render_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in (".git", "__pycache__"))
        for name in sorted(filenames):
            full = Path(dirpath) / name
            rel = full.relative_to(render_dir).as_posix()
            if rel not in excluded:
                files[rel] = git_blob_id(full)
    rules = render_dir / RULES
    if not rules.is_file():
        raise Unverifiable(f"the render has no {RULES}, so the seeded files cannot be recorded")
    return {"_commit": commit, "answers": git_blob_id(answers_path), "seeded": sorted(seeded_paths(rules.read_text(encoding="utf-8"))), "files": dict(sorted(files.items()))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    check_parser = sub.add_parser("check", help="fail on an unlogged divergence from upstream's render")
    check_parser.add_argument("--range", dest="range_arg", help="BASE..HEAD, instead of merge-base to the index")
    build_parser = sub.add_parser("build", help="write forge-manifest.json from a render of _commit")
    build_parser.add_argument("render_dir", type=Path)
    build_parser.add_argument("--copier-yml", type=Path, help="read _skip_if_exists from this file instead of cloning _src_path at _commit")
    args = parser.parse_args(argv)
    root = Path.cwd()
    try:
        if args.command == "build":
            (root / MANIFEST).write_text(json.dumps(build(args.render_dir, root, args.copier_yml), indent=2) + "\n", encoding="utf-8")
            print(f"wrote {MANIFEST}")
            return 0
        violations, warnings = check(root, args.range_arg)
    except Unverifiable as exc:
        print(f"check_forge_overrides_log: cannot verify: {exc}", file=sys.stderr)
        return 2
    for line in warnings:
        print(f"check_forge_overrides_log: warning: {line}", file=sys.stderr)
    for line in violations:
        print(f"check_forge_overrides_log: FAIL: {line}", file=sys.stderr)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
