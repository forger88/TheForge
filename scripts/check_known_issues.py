#!/usr/bin/env python3
"""Flag a release's Known issues bullet that cites a closed issue or cites nothing (`release-notes` skill, steps 6, 7 and 9).

Usage: python3 scripts/check_known_issues.py --version X.Y.Z [--notes docs/release-notes.md]
           [--repo owner/name] [--states FILE]

Reads the `### Known issues` subsection (level three to six, singular allowed) of the `## vX.Y.Z` section; a paragraph there
that cites `#N` is checked like a bullet, and a heading that reads as Known issues but is not that subsection exits 2. Each bullet must cite an open
issue (`#N`), because a known issue with no open ticket is never pursued; an ADR or decisions-log mention is not a citation.
A bullet (`-`, `*`, `+` or numbered) citing a closed issue, or citing no open issue, is a finding. The state of each `#N` comes from
`gh api` unless `--states` names a JSON file of `{"<issue number>": "open" | "closed"}`, which also
makes the run offline and repeatable.

Run it once the section is written and again just before the tag hand-over, since an issue can
close in between. Exits 0 when clean, 1 on any finding, 2 when an input cannot be read (the notes, the version's section or its
Known issues heading, the states file, the repository or an issue state).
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
from release_internal_count import _default_repo, release_section  # noqa: E402

GH_TIMEOUT = 60
_HEADING_RE = re.compile(r"^#{2,}\s", re.MULTILINE)
_KNOWN_ISSUES_RE = re.compile(r"^ {0,3}#{3,6} +Known +issues? *:? *$", re.MULTILINE | re.IGNORECASE)
_ANY_KNOWN_ISSUES_HEADING_RE = re.compile(r"^ {0,3}#{1,6}[ \t]*known\s*issues?\b.*$", re.MULTILINE | re.IGNORECASE)
_BULLET_RE = re.compile(r"^ {0,3}(?:[-*+]|\d+[.)])[ \t].*(?:\n(?! {0,3}(?:[-*+]|\d+[.)])[ \t]|#)[ \t]*\S.*)*", re.MULTILINE)
_ISSUE_RE = re.compile(r"#(\d+)")


def known_issues_bullets(notes_text: str, version: str) -> list[str]:
    """The version's Known issues bullets, each with its continuation lines, and any other paragraph there that cites an issue.

    A heading that reads as Known issues but is not the recognised one raises ValueError, so it cannot hide a subsection.
    """
    section = release_section(notes_text, version)
    heading = _KNOWN_ISSUES_RE.search(section)
    if heading is None:
        stray = _ANY_KNOWN_ISSUES_HEADING_RE.search(section)
        if stray is not None:
            raise ValueError(f"an unrecognised Known issues heading: {stray.group(0).strip()!r}")
        return []
    rest = section[heading.end() :]
    following = _HEADING_RE.search(rest)
    body = rest[: following.start()] if following else rest
    items: list[str] = []
    covered = 0
    for match in _BULLET_RE.finditer(body):
        items.extend(_issue_citing_paragraphs(body[covered : match.start()]))
        items.append(match.group(0))
        covered = match.end()
    items.extend(_issue_citing_paragraphs(body[covered:]))
    return items


def _issue_citing_paragraphs(text: str) -> list[str]:
    """Blank-line-separated paragraphs outside any bullet (an indented bullet, plain prose) that cite `#N`."""
    return [paragraph.strip() for paragraph in re.split(r"\n[ \t]*\n", text) if _ISSUE_RE.search(paragraph)]


def findings(bullets: list[str], state_of: Callable[[int], str]) -> list[str]:
    """One line per bullet that cites a closed issue or no open issue."""
    problems: list[str] = []
    for bullet in bullets:
        summary = " ".join(bullet.split())[:80]
        numbers = [int(n) for n in _ISSUE_RE.findall(bullet)]
        states = {number: state_of(number) for number in numbers}
        for number, state in states.items():
            if state != "open":
                problems.append(f"#{number} is {state}, but a Known issues bullet cites it: {summary!r}")
        if not any(state == "open" for state in states.values()):
            problems.append(f"no open issue is cited: {summary!r}")
    return problems


def _unreadable(message: str) -> SystemExit:
    """Exit 2, apart from exit 1 (a finding), so a caller can tell "could not check" from "checked and wrong"."""
    print(message, file=sys.stderr)
    return SystemExit(2)


def _gh_state(repo: str, number: int) -> str:
    try:
        result = subprocess.run(
            ["gh", "api", f"repos/{repo}/issues/{number}", "--jq", ".state"],
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise _unreadable(f"could not read issue #{number}: {error}") from error
    if result.returncode != 0:
        raise _unreadable(f"could not read issue #{number}: {result.stderr.strip()}")
    return result.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True, help="release version whose section of the notes is read, e.g. 0.4.1")
    parser.add_argument("--notes", type=Path, default=Path("docs/release-notes.md"))
    parser.add_argument("--repo", help="owner/name, for reading issue states; default: from the git remotes")
    parser.add_argument("--states", type=Path, help="JSON file of {issue number: state}, used instead of `gh api`")
    args = parser.parse_args(argv)

    try:
        bullets = known_issues_bullets(args.notes.read_text(encoding="utf-8"), args.version)
    except (OSError, ValueError) as error:
        raise _unreadable(f"could not read the notes {args.notes}: {error}") from error
    except SystemExit as error:  # release_section exits with a message when the version has no section
        raise _unreadable(str(error.code)) from error
    if args.states:
        try:
            known = {int(k): v for k, v in json.loads(args.states.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, AttributeError) as error:
            raise _unreadable(f"could not read the states file {args.states}: {error}") from error

        def state_of(number: int) -> str:
            if number not in known:
                raise _unreadable(f"no state for #{number} in {args.states}")
            return known[number]
    else:
        try:
            repo = args.repo or _default_repo(Path.cwd())
        except SystemExit as error:
            raise _unreadable(str(error.code)) from error
        except subprocess.SubprocessError as error:
            raise _unreadable(f"could not work out the GitHub repository: {error}") from error

        def state_of(number: int) -> str:
            return _gh_state(repo, number)

    problems = findings(bullets, state_of)
    for problem in problems:
        print(problem)
    if problems:
        print(f"KNOWN ISSUES CHECK: STOP ({len(problems)} finding{'' if len(problems) == 1 else 's'})")
        return 1
    print(f"KNOWN ISSUES CHECK: OK ({len(bullets)} bullet{'' if len(bullets) == 1 else 's'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
