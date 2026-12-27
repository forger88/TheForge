#!/usr/bin/env python3
"""Stop a release tag that is on the wrong commit or carries the wrong notes.

A published tag annotation cannot be edited, and a release hand-off can sit
for hours while `main` moves and the notes are rewritten. This script runs in
the owner's shell immediately before the tag command, so it fetches `main`
itself; a check made when the hand-off was drafted cannot see a later move.

Usage:
    check_release_tag.py --version X.Y.Z --commit SHA --message-file FILE
                         [--approved-ref SHA] [--accept-behind SHA]
                         [--remote NAME] [--repo DIR]

`--commit` is the full sha of the commit the tag will go on and `--approved-ref`
the full sha of a commit whose release-notes section is the one the owner
approved: a branch or tag name moves between runs, so a symbolic value could
name a commit the owner never saw (an annotated tag's own sha is accepted and
peeled). `--message-file` holds the annotation text the tag command will read
with `git tag -F`;
`--accept-behind` is the full sha of the fetched `main` tip the owner has seen
the intended commit behind; `--remote` defaults to `origin`.

It prints the intended commit, the fetched tip, the commits between them and
the section's sha256, then `PRE-TAG CHECK: OK` (exit 0) or `PRE-TAG CHECK:
STOP` and one block per failed check (exit 1). Each of these is a STOP:

1. The tag `vX.Y.Z` already exists locally or on the remote.
2. The intended commit is not an ancestor of the fetched tip.
3. The intended commit is behind the tip and `--accept-behind` is not the
   tip's full sha. A later merge changes the tip, so it re-stops the check.
4. The `## vX.Y.Z` section is missing on the intended commit, or differs from
   the tip's section or from `--approved-ref`'s. There is no override: the
   tagged tree carries its own notes, so the fix is a commit that carries the
   approved section.
5. The message file (UTF-8, CRLF read as LF, trailing whitespace dropped) is
   not byte-equal to the intended commit's section.
6. `docs/release-notes/<version>.integrator-steps.json` differs between the
   intended commit and the tip (absent on both is fine).
7. A marker branch (`clean-green`, `review-clean`, `reviewed`) is missing or
   cannot be fetched, the intended commit is not the fetched `clean-green`, or
   the order `clean-green` <= `review-clean` <= `reviewed` does not hold. A
   release is tagged only on a commit the post-merge review and a full suite
   have both passed, and the markers are the record of that.

The message file must be UTF-8 without a byte-order mark (a PowerShell
`Out-File` default is not).

Exits 2 on a `--commit` or `--approved-ref` that is not a full 40- or 64-digit hex sha, a bad revision, a version that does not look like `1.2.3`, a missing message file, or a git failure.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import clean_git_env, looks_like_flag  # noqa: E402
from check_integrator_steps import RELEASE_NOTES, VERSION_HEADING_RE  # noqa: E402

GIT_TIMEOUT = 60
FULL_SHA_RE = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
SIDECAR_TEMPLATE = "docs/release-notes/{version}.integrator-steps.json"


MARKERS = ("clean-green", "review-clean", "reviewed")

VERSION_RE = re.compile(r"\d+\.\d+\.\d+")


class ReleaseTagError(Exception):
    """A usage or git failure, as opposed to a failed check."""


def run_git(args: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    """Like `_git_subprocess.run_git`, but decoding git's output as UTF-8 whatever
    the platform's locale, so a section with non-ASCII text compares equal to a
    UTF-8 message file on Windows too. It leaves git's credential prompt on,
    because the owner runs this in their own shell and a fetch may need it."""
    env = clean_git_env()
    return subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env
    )


def _git(repo: Path, args: list[str]) -> str:
    result = run_git(["git", "-C", str(repo), *args], GIT_TIMEOUT)
    if result.returncode != 0:
        raise ReleaseTagError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _resolve(repo: Path, rev: str) -> str:
    result = run_git(
        ["git", "-C", str(repo), "rev-parse", f"{rev}^{{commit}}"],
        GIT_TIMEOUT,
    )
    if result.returncode != 0:
        raise ReleaseTagError(f"{rev!r} is not a commit in {repo}")
    return result.stdout.strip()


def _show(repo: Path, rev: str, path: str) -> str | None:
    result = run_git(["git", "-C", str(repo), "show", f"{rev}:{path}"], GIT_TIMEOUT)
    return result.stdout if result.returncode == 0 else None


def section_text(notes: str | None, version: str) -> str | None:
    """The `## v<version>` section: its heading to the line before the next
    `## ` heading, trailing blank lines dropped; None when absent."""
    if notes is None:
        return None
    lines = notes.replace("\r\n", "\n").split("\n")
    start = None
    for index, line in enumerate(lines):
        match = VERSION_HEADING_RE.match(line)
        if match and match["version"] == version:
            start = index
            break
    if start is None:
        return None
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].startswith("## "):
            end = index
            break
    return "\n".join(lines[start:end]).rstrip()


def _diff(old: str, new: str, old_name: str, new_name: str) -> str:
    return "\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(), old_name, new_name, lineterm=""))


def _is_ancestor(repo: Path, older: str, newer: str) -> bool:
    """True when `older` is `newer` or reachable from it."""
    return run_git(["git", "-C", str(repo), "merge-base", "--is-ancestor", older, newer], GIT_TIMEOUT).returncode == 0


def _fetch_marker(repo: Path, remote: str, name: str) -> str | None:
    """The fetched sha of a marker branch, or None when it is missing or the fetch fails (fail closed)."""
    fetched = run_git(
        ["git", "-C", str(repo), "fetch", "--no-tags", remote, f"+refs/heads/{name}:refs/remotes/{remote}/{name}"],
        GIT_TIMEOUT,
    )
    if fetched.returncode != 0:
        return None
    return _resolve(repo, f"refs/remotes/{remote}/{name}")


def _marker_failures(repo: Path, remote: str, intended: str) -> tuple[list[str], list[str]]:
    """Check 7: report lines and failure blocks for the marker branches."""
    refs = {name: _fetch_marker(repo, remote, name) for name in MARKERS}
    report = [f"{remote}/{name}: {refs[name] or 'missing'}" for name in MARKERS]
    missing = [name for name, sha in refs.items() if sha is None]
    if missing:
        return report, [f"check 7: marker branch(es) {', '.join(missing)} missing or not fetchable from {remote}; a release needs all of them."]
    failures = []
    if intended != refs["clean-green"]:
        failures.append(f"check 7: the intended commit is not {remote}/clean-green's tip ({refs['clean-green']}).")
    if not _is_ancestor(repo, refs["clean-green"], refs["review-clean"]):
        failures.append("check 7: clean-green is not at or behind review-clean.")
    if not _is_ancestor(repo, refs["review-clean"], refs["reviewed"]):
        failures.append("check 7: review-clean is not at or behind reviewed.")
    return report, failures


def _tag_exists(repo: Path, remote: str, tag: str) -> bool:
    if _git(repo, ["tag", "--list", tag]).strip():
        return True
    return bool(_git(repo, ["ls-remote", remote, f"refs/tags/{tag}"]).strip())


def run_checks(
    repo: Path,
    version: str,
    commit: str,
    message_file: Path,
    approved_ref: str | None,
    accept_behind: str | None,
    remote: str,
) -> tuple[list[str], list[str]]:
    """The report lines to print and the failure blocks (empty on OK)."""
    if not message_file.is_file():
        raise ReleaseTagError(f"{message_file} does not exist")
    message = message_file.read_bytes().decode("utf-8").replace("\r\n", "\n").rstrip()

    _git(repo, ["fetch", "--no-tags", remote, f"+refs/heads/main:refs/remotes/{remote}/main"])
    tip = _resolve(repo, f"refs/remotes/{remote}/main")
    intended = _resolve(repo, commit)
    approved = _resolve(repo, approved_ref) if approved_ref else None
    tag = f"v{version}"

    section = section_text(_show(repo, intended, RELEASE_NOTES), version)
    report = [f"intended commit: {intended}", f"{remote}/main tip:  {tip}"]
    failures: list[str] = []

    is_ancestor = run_git(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", intended, tip], GIT_TIMEOUT
    ).returncode == 0
    if is_ancestor and intended != tip:
        behind = _git(repo, ["log", "--oneline", f"{intended}..{tip}"]).splitlines()
        report.append(f"commits on {remote}/main after the intended commit: {len(behind)}")
        report.extend(f"  {line}" for line in behind)
    if section is not None:
        report.append(f"section sha256: {hashlib.sha256(section.encode('utf-8')).hexdigest()}")

    if _tag_exists(repo, remote, tag):
        failures.append(f"check 1: the tag {tag} already exists; a published annotation cannot be edited.")
    if not is_ancestor:
        failures.append(f"check 2: the intended commit is not an ancestor of {remote}/main's tip.")
    elif intended != tip and accept_behind != tip:
        failures.append(
            f"check 3: the intended commit is behind {remote}/main; "
            f"accept it by passing --accept-behind {tip} once the owner has seen the commits above."
        )

    if section is None:
        failures.append(f"check 4: the intended commit has no `## v{version}` section in {RELEASE_NOTES}.")
    else:
        for name, rev in (("the tip", tip), ("--approved-ref", approved)):
            if rev is None:
                continue
            other = section_text(_show(repo, rev, RELEASE_NOTES), version)
            if other != section:
                failures.append(
                    f"check 4: the section differs from {name}'s:\n"
                    + _diff(other or "", section, name, "intended commit")
                )
        if message != section:
            failures.append(
                "check 5: the message file is not byte-equal to the intended commit's section:\n"
                + _diff(section, message, "section", "message file")
            )

    sidecar = SIDECAR_TEMPLATE.format(version=version)
    if _show(repo, intended, sidecar) != _show(repo, tip, sidecar):
        failures.append(f"check 6: {sidecar} differs between the intended commit and the tip.")

    marker_report, marker_failures = _marker_failures(repo, remote, intended)
    report.extend(marker_report)
    failures.extend(marker_failures)
    return report, failures


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], add_help=False)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--message-file", type=Path, required=True)
    parser.add_argument("--approved-ref", default=None)
    parser.add_argument("--accept-behind", default=None)
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--repo", type=Path, default=Path("."))
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2

    for value in (args.commit, args.approved_ref, args.remote):
        if value is not None and looks_like_flag(value):
            print(f"error: value begins with '-'; refusing to pass it to git: {value!r}", file=sys.stderr)
            return 2

    for name, value in (("--commit", args.commit), ("--approved-ref", args.approved_ref)):
        if value is not None and not FULL_SHA_RE.fullmatch(value):
            print(f"error: {name} must be a full lowercase hex sha, not a name that can move: {value!r}", file=sys.stderr)
            return 2

    if not VERSION_RE.fullmatch(args.version):
        print(f"error: --version must look like 1.2.3, without a leading v: {args.version!r}", file=sys.stderr)
        return 2

    try:
        report, failures = run_checks(
            args.repo,
            args.version,
            args.commit,
            args.message_file,
            args.approved_ref,
            args.accept_behind,
            args.remote,
        )
    except (ReleaseTagError, UnicodeDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print("\n".join(report))
    if failures:
        print("PRE-TAG CHECK: STOP")
        print("\n".join(failures))
        return 1
    print("PRE-TAG CHECK: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
