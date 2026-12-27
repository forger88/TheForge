#!/usr/bin/env python3
"""Print a release's "Plus N internal changes" count from the commit range, so the
drafter never derives it by subtraction (`release-notes` skill, step 3).

Usage: python3 scripts/release_internal_count.py --from <tag> --to <rev> --version <X.Y.Z>
           [--notes docs/release-notes.md] [--repo owner/name] [--bodies FILE]

Every first-parent commit in `<from>..<to>` is mapped to its pull request by the
pull request GitHub records as having merged it (`detect_pr_for_commit.classify_commit`, never
by parsing a title); under `--bodies` the run is offline and the `(#N)` a squash subject ends
with stands in for that lookup. A pull request is non-internal when its own
number, or an issue on its body's `Ticket:`, `Closes` or `Refs` line, is
cited as `#N` in the release's section of the notes; every other pull request is
internal. A first-parent commit that maps to no pull request is listed as unmapped and
is not counted: decide it by hand.

Pull request bodies come from `gh api` unless `--bodies` names a JSON file of
`{"<pr number>": "<body>"}`, which also makes a run offline and repeatable.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import run_git  # noqa: E402
from detect_pr_for_commit import ToolError, classify_commit  # noqa: E402

GIT_TIMEOUT = 60
_PR_RE = re.compile(r"\(#(\d+)\)\s*$")
_TICKET_RE = re.compile(r"^(?:Ticket:|Closes\b|Refs\b)(.*)$", re.MULTILINE | re.IGNORECASE)
_REF_RE = re.compile(r"#(\d+)")
_COUNT_LINE_RE = re.compile(r"^Plus \d+ internal changes?\.?\s*$", re.MULTILINE)


def first_parent_commits(repo: Path, start: str, end: str) -> list[tuple[str, str]]:
    """(sha, subject) of the first-parent commits in `start..end`, oldest first."""
    result = run_git(
        ["git", "-C", str(repo), "log", "--first-parent", "--reverse", "--format=%H %s", f"{start}..{end}"],
        GIT_TIMEOUT,
    )
    if result.returncode != 0:
        raise SystemExit(f"git log {start}..{end} failed: {result.stderr.strip()}")
    commits = []
    for line in result.stdout.splitlines():
        sha, _, subject = line.partition(" ")
        commits.append((sha, subject))
    return commits


def map_commits(
    commits: list[tuple[str, str]], lookup: Callable[[str], int | None] | None
) -> tuple[list[int], list[str]]:
    """(pull request numbers in commit order, subjects that map to none). `lookup(sha)` is
    the authority; with no lookup (an offline run) the subject's `(#N)` suffix is used."""
    prs: list[int] = []
    unmapped: list[str] = []
    for sha, subject in commits:
        if lookup is not None:
            number = lookup(sha)
        else:
            match = _PR_RE.search(subject)
            number = int(match.group(1)) if match else None
        if number is None:
            unmapped.append(subject)
        else:
            prs.append(number)
    return prs, unmapped


def release_section(notes_text: str, version: str) -> str:
    """The `## v<version>` section of the notes, minus its own "Plus N internal changes" line."""
    heading = re.search(rf"^## v{re.escape(version)}(?=\s|$).*$", notes_text, re.MULTILINE)
    if heading is None:
        raise SystemExit(f"no '## v{version}' section in the notes")
    following = re.search(r"^## ", notes_text[heading.end() :], re.MULTILINE)
    end = heading.end() + following.start() if following else len(notes_text)
    return _COUNT_LINE_RE.sub("", notes_text[heading.start() : end])


def cited_numbers(section: str) -> set[int]:
    return {int(n) for n in _REF_RE.findall(section)}


def ticket_numbers(body: str) -> set[int]:
    """Issue numbers on the body's `Ticket:`, `Closes` or `Refs` lines."""
    return {int(n) for line in _TICKET_RE.findall(body) for n in _REF_RE.findall(line)}


def is_internal(pr: int, body: str, cited: set[int]) -> bool:
    """Non-internal when the PR or an issue on its Ticket line is cited in the section."""
    return not ({pr} | ticket_numbers(body)) & cited


def internal_prs(prs: list[int], bodies: dict[int, str], cited: set[int]) -> list[int]:
    return [pr for pr in prs if is_internal(pr, bodies.get(pr, ""), cited)]


def _fetch_body(repo: str, pr: int) -> str:
    result = subprocess.run(
        ["gh", "api", f"repos/{repo}/pulls/{pr}", "--jq", ".body // \"\""],
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT,
    )
    if result.returncode != 0:
        raise SystemExit(f"could not read PR #{pr}: {result.stderr.strip()}")
    return result.stdout


def _commit_pr(repo: str, sha: str) -> int | None:
    try:
        numbers = classify_commit(repo, sha).pr_numbers
    except (subprocess.CalledProcessError, ToolError) as exc:
        raise SystemExit(f"could not look up the pull request for {sha[:10]}: {exc}") from exc
    return numbers[0] if numbers else None


def _default_repo(repo_dir: Path) -> str:
    result = run_git(["git", "-C", str(repo_dir), "remote", "-v"], GIT_TIMEOUT)
    match = re.search(r"^(?:origin|github)\s+\S*github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?\s", result.stdout, re.MULTILINE)
    if match is None:
        raise SystemExit("cannot work out the GitHub repository; pass --repo owner/name")
    return match.group(1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="start", required=True, help="exclusive start of the range, usually the previous tag")
    parser.add_argument("--to", dest="end", default="HEAD", help="inclusive end of the range")
    parser.add_argument("--version", required=True, help="release version whose section of the notes is read, e.g. 0.4.1")
    parser.add_argument("--notes", type=Path, default=Path("docs/release-notes.md"))
    parser.add_argument("--repo", help="owner/name, for reading PR bodies; default: from the git remotes")
    parser.add_argument("--bodies", type=Path, help="JSON file of {pr number: body}, used instead of `gh api`")
    args = parser.parse_args(argv)

    repo_dir = Path.cwd()
    repo = args.repo or (None if args.bodies else _default_repo(repo_dir))
    commits = first_parent_commits(repo_dir, args.start, args.end)
    prs, unmapped = map_commits(commits, None if args.bodies else lambda sha: _commit_pr(repo, sha))
    cited = cited_numbers(release_section(args.notes.read_text(encoding="utf-8"), args.version))
    if args.bodies:
        bodies = {int(k): v for k, v in json.loads(args.bodies.read_text(encoding="utf-8")).items()}
    else:
        print(f"reading pull requests from {repo}", file=sys.stderr)
        bodies = {pr: _fetch_body(repo, pr) for pr in prs}
    internal = internal_prs(prs, bodies, cited)
    for pr in prs:
        if pr not in bodies:
            print(f"no body for #{pr}: counted as internal unless cited", file=sys.stderr)
    for subject in unmapped:
        print(f"unmapped (no PR number, not counted): {subject}", file=sys.stderr)
    print(f"{len(prs)} pull requests in {args.start}..{args.end}; {len(prs) - len(internal)} cited in the v{args.version} section")
    print(f"Plus {len(internal)} internal change{'' if len(internal) == 1 else 's'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
