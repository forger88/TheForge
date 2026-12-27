#!/usr/bin/env python3
"""Forge overrides-log guard (`.forge/forge-overrides.md`, "Editing a forge-owned file").

Forge-owned means listed in `forge-manifest.json` (git blobs of upstream's render at `_commit`),
not matched by path. `check` is offline: it fails (exit 1) on an unlogged divergence from that
render, a changed file whose log entry did not change, or a manifest that moves while `_commit`
stays put without a changed log entry of its own. While `_commit` is unchanged the span is judged against the
base's manifest, so a commit cannot approve its own edit by rewriting the manifest alongside it; a logged move
is judged against the new manifest, and every path it re-blesses is printed.
It exits 2 on any state it cannot verify, never a pass.
`build <render-dir>` writes the manifest from a render the caller made, and never runs Copier itself.
The seeded-file list comes from upstream's render, recorded in the manifest at `build`, never from the commit being judged: a commit that
added a forge-owned path to its own list would otherwise exempt it.
The same holds for the donated-files list, a seeded file that enables a guard: `build` records upstream's
list as `donated`, and `check` fails a commit whose list no longer names a path upstream's does, unless the log's
entry for the list names that path in backticks.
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
from forge_values import DONATED_FILE, parse_donated  # noqa: E402

MANIFEST = "forge-manifest.json"
LOG = "docs/forge-overrides.md"
RULES = ".forge/forge-overrides.md"
ANSWERS = ".copier-answers.yml"
TIMEOUT = 60
# Hazard: a read of "the index" must keep this variable. `git commit -a` and `git commit <path>` run the hook
# against a temporary index named by it, and the real `.git/index` does not yet hold the commit's changes.
INDEX_ENV = ("GIT_INDEX_FILE",)
CLONE_TIMEOUT = 300

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_BACKTICKED_RE = re.compile(r"`([^`]+)`")
_SEEDED_ITEM_RE = re.compile(r"^- `([^`]+)`")
_SKIP_ITEM_RE = re.compile(r"""^\s+-\s+["']?(.+?)["']?\s*(?:#.*)?$""")


STALE_ANSWERS = (
    f"{MANIFEST} records answers other than the current {ANSWERS}; rebuild it from the current answers "
    "(`python3 scripts/bootstrap.py --refresh-manifest` when _commit did not move, forge-sync's 'Check the result' step 1 when it did)"
)


class Unverifiable(Exception):
    """A state the check cannot read; main() turns it into exit 2."""


def _git(root: Path, *args: str, index: bool = False) -> str:
    result = run_git(["git", "-C", str(root), *args], TIMEOUT, INDEX_ENV if index else ())
    if result.returncode != 0:
        raise Unverifiable(f"git {args[0]} failed: {result.stderr.strip() or result.returncode}")
    return result.stdout


def _git_or_none(root: Path, *args: str, index: bool = False) -> str | None:
    result = run_git(["git", "-C", str(root), *args], TIMEOUT, INDEX_ENV if index else ())
    return result.stdout if result.returncode == 0 else None


def blobs(root: Path, rev: str | None) -> dict[str, str]:
    """path -> blob id at `rev`, or in the index when `rev` is None."""
    if rev is None:
        out = _git(root, "ls-files", "-s", "-z", index=True)
        return {rec.split("\t", 1)[1]: rec.split()[1] for rec in out.split("\0") if rec}
    out = _git(root, "ls-tree", "-r", "-z", "--end-of-options", rev)
    return {rec.split("\t", 1)[1]: rec.split()[2] for rec in out.split("\0") if rec}


def read_text(root: Path, rev: str | None, path: str) -> str | None:
    spec = f":{path}" if rev is None else f"{rev}:{path}"
    return _git_or_none(root, "show", "--end-of-options", spec, index=rev is None)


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
    out = _git(root, *args, "--", path, index=rev is None)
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


def _load_manifest(text: str, label: str) -> dict:
    """The validated manifest in `text`; raises Unverifiable naming `label` when it is malformed."""
    try:
        manifest = json.loads(text)
        commit, files = manifest["_commit"], manifest["files"]
        if not isinstance(commit, str) or not isinstance(files, dict):
            raise TypeError
        for key in ("seeded", "donated"):
            value = manifest.get(key)
            if value is not None and not (isinstance(value, list) and all(isinstance(item, str) for item in value)):
                raise TypeError
    except (ValueError, KeyError, TypeError) as exc:
        raise Unverifiable(f"{label} is malformed: {exc!r}") from exc
    return manifest


def _rebless(old: dict, new: dict) -> list[str]:
    """Every path whose trust record differs between two manifests, plus a note when a recorded list moved."""
    old_files, new_files = old["files"], new["files"]
    moved = sorted(p for p in old_files.keys() | new_files.keys() if old_files.get(p) != new_files.get(p))
    moved += [f"({key} list)" for key in ("seeded", "donated") if old.get(key) != new.get(key)]
    return moved


def check(root: Path, range_arg: str | None = None) -> tuple[list[str], list[str]]:
    """(violations, warnings); raises Unverifiable."""
    base, target = resolve_span(root, range_arg)
    target_blobs = blobs(root, target)
    base_blobs = blobs(root, base) if base is not None else {}

    manifest_text = read_text(root, target, MANIFEST)
    if manifest_text is None:
        raise Unverifiable(f"no {MANIFEST}: render this project's _commit and run `python3 scripts/check_forge_overrides_log.py build <render dir>`")
    manifest = _load_manifest(manifest_text, MANIFEST)
    commit = _commit_of(read_text(root, target, ANSWERS))
    if commit is None:
        raise Unverifiable(f"{ANSWERS} is missing or has no _commit")
    rules_text, log_text = read_text(root, target, RULES), read_text(root, target, LOG)
    if rules_text is None or log_text is None:
        raise Unverifiable(f"{RULES} or {LOG} is missing")

    violations: list[str] = []
    if manifest["_commit"] != commit:
        violations.append(f"{MANIFEST} names _commit {manifest['_commit']!r} but {ANSWERS} says {commit!r}; rebuild it from a render of {commit}")
    warnings: list[str] = []
    recorded_answers = manifest.get("answers")
    if recorded_answers is None:
        warnings.append(f"{MANIFEST} records no 'answers' blob, so a stale render cannot be detected; rebuild it at the next sync")
    elif recorded_answers != target_blobs.get(ANSWERS):
        violations.append(STALE_ANSWERS)
    entries = entry_paths(log_text)
    log_changes: set[int] | None = None

    def entry_changed(path: str) -> bool:
        """The log has an entry for `path` and this span added or changed a line of it."""
        nonlocal log_changes
        if path not in entries:
            return False
        log_changes = changed_lines(root, base, target, LOG) if log_changes is None else log_changes
        first, last = entries[path]
        return any(first <= n <= last for n in log_changes)

    judging = manifest
    same_commit = base is not None and _commit_of(read_text(root, base, ANSWERS)) == commit
    if same_commit and base_blobs.get(MANIFEST) != target_blobs.get(MANIFEST):
        # Hazard: the manifest is the trust record this check reads, so a commit that moves it while `_commit`
        # stays put is judged against the base's copy unless the log's own entry for it changed in the span.
        try:
            base_text = read_text(root, base, MANIFEST)
            previous = _load_manifest(base_text, f"{MANIFEST} at {base}") if base_text is not None else None
        except Unverifiable:
            previous = None
        if not entry_changed(MANIFEST):
            violations.append(
                f"{MANIFEST} changed but _commit did not; add or update a `### `{MANIFEST}`` entry in {LOG} saying what moved and why"
            )
            judging = previous or manifest
        else:
            if recorded_answers is None:
                violations.append(STALE_ANSWERS)
            if previous is None:
                warnings.append(f"{MANIFEST} moved under its {LOG} entry and the base's copy is unreadable, so every path in it is re-blessed")
            else:
                warnings.append(f"{MANIFEST} moved under its {LOG} entry; it re-blesses: {', '.join(_rebless(previous, manifest)) or 'nothing'}")
    manifest_files, manifest_seeded, manifest_donated = judging["files"], judging.get("seeded"), judging.get("donated")
    if manifest_seeded is None:
        # A manifest built before it recorded the list: judged from the target as before, which
        # a commit can edit, until the next sync rebuilds the manifest.
        seeded = seeded_paths(rules_text)
        warnings.append(f"{MANIFEST} has no 'seeded' list, so the seeded files are read from {RULES} in the commit being judged; rebuild it at the next sync")
    else:
        seeded = set(manifest_seeded)
    diverged = divergent(manifest_files, target_blobs, seeded)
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
        if not entry_changed(path):
            violations.append(f"{path} changed in this branch but its entry in {LOG} did not")
    warnings += [
        f"{LOG}: the entry for {path} can be removed, the file matches upstream's render"
        for path in sorted(set(entries) & set(manifest_files) - seeded)
        if target_blobs.get(path) == manifest_files[path]
    ]
    shrunk, shrink_warnings = donated_shrink(manifest_donated, read_text(root, target, DONATED_FILE), entries, log_text, commit)
    return violations + shrunk, warnings + shrink_warnings


def donated_shrink(
    manifest_donated: list[str] | None, donated_text: str | None, entries: dict[str, tuple[int, int]], log_text: str, commit: str
) -> tuple[list[str], list[str]]:
    """(violations, warnings) for a donated list that no longer names a path upstream's list names.

    Additions are never flagged: the list is seeded data. A dropped path needs the log's entry for the
    list to name it in backticks, so each later drop needs a fresh edit."""
    if manifest_donated is None:
        if donated_text is None:
            return [], []
        return [], [f"{MANIFEST} has no 'donated' list, so a dropped donated path cannot be checked until the next sync rebuilds it"]
    if not manifest_donated:
        return [], []
    try:
        kept = set(parse_donated(donated_text)) if donated_text is not None else set()
    except ValueError as exc:
        raise Unverifiable(f"{DONATED_FILE} cannot be read: {exc}") from exc
    dropped = sorted(set(manifest_donated) - kept)
    entry = entries.get(DONATED_FILE)
    named: set[str] = set()
    if entry is not None:
        named = set(_BACKTICKED_RE.findall("\n".join(log_text.splitlines()[entry[0] - 1 : entry[1]])))
    violations = [
        f"{DONATED_FILE} no longer lists {path}, which upstream's render at {commit} donates, and {LOG} has no {DONATED_FILE} entry naming it"
        for path in dropped
        if path not in named
    ]
    warnings = [f"{LOG}: the entry for {DONATED_FILE} can be removed, the list still names every path upstream's does"] if entry is not None and not dropped else []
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


def _question_lines(text: str) -> list[str]:
    """The answers file's lines minus the `_`-prefixed keys, which differ in a render of a dirty tree; continuation lines of a wrapped answer stay."""
    return [line for line in text.splitlines() if not re.match(r"_[a-z]\w*:", line)]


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
    render_answers = render_dir / ANSWERS
    if not render_answers.is_file():
        raise Unverifiable(f"the render has no {ANSWERS}, so it cannot be shown to come from the project's answers")
    if _question_lines(render_answers.read_text(encoding="utf-8")) != _question_lines(answers_path.read_text(encoding="utf-8")):
        raise Unverifiable(f"the render was made from other answers than {ANSWERS}; re-render after the final answers are in place")
    rules = render_dir / RULES
    if not rules.is_file():
        raise Unverifiable(f"the render has no {RULES}, so the seeded files cannot be recorded")
    donated_file = render_dir / DONATED_FILE
    try:
        donated = sorted(parse_donated(donated_file.read_text(encoding="utf-8"))) if donated_file.is_file() else []
    except ValueError as exc:
        raise Unverifiable(f"the render's {DONATED_FILE} cannot be read: {exc}") from exc
    return {
        "_commit": commit,
        "answers": git_blob_id(answers_path),
        "seeded": sorted(seeded_paths(rules.read_text(encoding="utf-8"))),
        "donated": donated,
        "files": dict(sorted(files.items())),
    }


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
