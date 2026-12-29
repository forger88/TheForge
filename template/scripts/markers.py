#!/usr/bin/env python3
"""Move the four marker branches (`green`, `reviewed`, `review-clean`, `clean-green`) forward, and decide where each may go.

Usage: python3 scripts/markers.py <subcommand> [args]
  push <marker> <sha>             plain, never-forced push of one marker
  window                          first-parent shas in `reviewed..origin/main`, oldest first
  lag                             each marker's commits-behind-head, or `none` if it doesn't exist; works in a fresh clone
  suite-target                    the sha the next scheduled full suite should test; exit 1 = skip this firing
  advance-review-clean            move `review-clean` as far as the findings allow
  screenshots-current [--commit <sha>]
                                  SCREENSHOTS-CURRENT, or the token naming why committed screenshots may be stale;
                                  exit 1 = release preparation must wait (needs the `screenshot_refresh_command` answer);
                                  with --commit, a report that does not cover that commit is SCREENSHOTS-STALE
  advance-clean-green [--release-prep]
                                  move `clean-green` to the newest passed commit at or behind `review-clean`
  record-fix-by-owner <issue> --card <id> --choice <label> --date <date> --reason <already-fixed|stale|decided>
                                  on a closed `post-merge-finding` ticket resolved with no fixing PR (already
                                  fixed, stale, or decided), post the trusted `post-merge-fix` comment against
                                  `origin/main`'s tip, quoting the owner's decision-card choice and the reason category as an audit record
  record-decided-via <issue> --via <n>[,<n>]...
                                  on a decided `needs-decision` finding with no closing PR of its own, post
                                  the trusted `post-merge-decided-via` comment naming the follow-up tickets
                                  that implemented the decision
  close-covered-passes            close each open `Post-merge review pass for <feature>` ticket whose blocking
                                  slices all landed at or before `reviewed`, and tick item 8 on its tracker

A marker is a branch moved only forward by an ordinary push, so an ancestry check and a
refusal to force are the whole safety argument: a wrong move ships unreviewed or untested
code (SDLC-120 to SDLC-122). Everything that decides a target is a pure function over
`order`, `origin/main`'s first-parent commits oldest first, where a commit's position
stands in for ancestry. The git and `gh api` calls sit in `push_marker` and the CLI.

Exit codes: 0 done or nothing to do; 1 skip (`suite-target` only); 2 usage, git or `gh`
error, a shallow clone, a marker that cannot be placed, or a refused or failed push.
"""

from __future__ import annotations

import dataclasses
import fnmatch
import json
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import run_git  # noqa: E402
from bootstrap import parse_answers  # noqa: E402

MARKERS = ("reviewed", "review-clean", "green", "clean-green")
# A marker may not pass the one it is bounded by (SDLC-120 to SDLC-122).
BOUNDED_BY = {"review-clean": "reviewed", "clean-green": "review-clean"}
TRUSTED = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
GIT_TIMEOUT = 120
FINDING_LABEL = "post-merge-finding"
PASS_LABEL = "main-health"
PASS_TITLE_PREFIX = "Post-merge review pass for "
ARCHIVE_RE = re.compile(r"<!-- post-merge-review-archive reviewed=([0-9a-f]{40}) ")
# A list line's bullet, quote marks and checkbox; the `Blocked by` pattern then allows bold or italic marks (`**Blocked by:**`).
LIST_PREFIX_RE = re.compile(r"[ \t]*(?:>[ \t]*)*(?:(?:[-*+]|\d+[.)])[ \t]*)?(?:\[[ xX]\][ \t]*)?")
BLOCKED_BY_LINE_RE = re.compile(r"[*_]*Blocked by(.*)", re.IGNORECASE)
# `(?![^\W\d])`, not `\b`: a digit after `by` (`blocked by5`) is still the label, so its references are read.
BLOCKED_BY_MENTION_RE = re.compile(r"\bBlocked by(?![^\W\d])(.*)", re.IGNORECASE)
# Groups: the leading whitespace, the quote run, the hashes, the text.
HEADING_RE = re.compile(r"([ \t]*)((?:>[ \t]*)*)(#{1,6})\s(.*)")
BLOCKED_BY_HEADING_RE = re.compile(r"[*_]*Blocked by[*_:\s]*(?:\([^)]*\)[*_:\s]*)?", re.IGNORECASE)
PASS_ERRORS = (RuntimeError, ValueError, KeyError, subprocess.SubprocessError)  # one ticket failing never stops the sweep
ISSUE_URL_RE = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)")
ISSUE_REF_RE = re.compile(r"(?<![\w/])((?:[\w.-]+/[\w.-]+)?)#(\d+)")
NOTE_LABEL_PATTERN = r"\b(?i:slice|part|stage|phase|step)s?\s+\d+(?:\s*-\s*\d+)?\b"  # `part 4`, `parts 2-3`
BLOCKER_NOTE_RE = re.compile(rf"({ISSUE_URL_RE.pattern}|{ISSUE_REF_RE.pattern})\s*\((?:[^()\d#]|\b[A-Za-z]\d+\b|{NOTE_LABEL_PATTERN})*\)")  # `#<n> (part 4)`: a note is dropped only when every digit is labelled or in a one-letter id, so any other digit stays unread and fails closed
RULE_LINE_RE = re.compile(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*")  # a thematic break ends the list; a footer after it is not list content

FINDING_RE = re.compile(r"<!-- post-merge-finding severity=(must|should) against=([0-9a-f]{7,40}) -->")
FIX_RE = re.compile(r"<!-- post-merge-fix sha=([0-9a-f]{7,40}) -->")
DECIDED_VIA_RE = re.compile(r"<!-- post-merge-decided-via issues=([0-9,\s]+) -->")
DUPLICATE_OF_RE = re.compile(r"<!-- post-merge-duplicate-of #(\d+) -->")
CLOSE_RE = re.compile(r"(?<![\w/#])(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+((?:[\w.-]+/[\w.-]+)?#\d+|https://github\.com/[\w.-]+/[\w.-]+/issues/\d+)", re.IGNORECASE)
EVIDENCE_RE = re.compile(r"<!-- local-full-suite-evidence sha=([0-9a-f]{40}) finished=\S+ aggregate=(pass|fail) -->")
SCREENSHOTS_RE = re.compile(r"<!-- local-full-suite-screenshots sha=([0-9a-f]{40}) changed=(\d+) -->")
REFRESH_BRANCH_PREFIX = "refresh-screenshots-"
# A finding closed for one of these reasons records no fix: nothing was changed to fix it.
# `build_finding` also stops a not-planned one blocking; a duplicate-closed finding is settled by `resolve_duplicates`.
NEVER_BLOCKING_CLOSE_REASONS = frozenset({"not_planned", "duplicate"})
DUPLICATE_CLOSE_REASON = "duplicate"
OWNER_FIX_REASONS = frozenset({"already-fixed", "stale", "decided"})
LEGACY_WATERMARK_RE = re.compile(r"\*\*Watermark:\*\*\s*`?([0-9a-f]{7,40})")


@dataclasses.dataclass(frozen=True)
class Finding:
    number: int
    severity: Literal["must", "should"]
    against: str  # oldest commit the finding was raised against
    open: bool
    not_planned: bool
    labels: frozenset[str]
    fix: str | None  # closing commit, or None
    waived: bool = False  # closed with a trusted owner-waiver comment, so no fix is owed
    duplicate: bool = False  # a finding closed as a duplicate: it blocks until `resolve_duplicates` settles it
    duplicate_of: int | None = None  # the original that closed duplicate names, if a trusted comment names one


def is_parked(labels: frozenset[str] | set[str]) -> bool:
    """A Should is parked by `hanging` or any `deferred-` label (SDLC-121)."""
    return any(label == "hanging" or label.startswith("deferred-") for label in labels)


def blocks(finding: Finding) -> bool:
    """A Must always blocks; a Should blocks unless parked; one closed as not planned, or waived, never does.

    A duplicate-closed finding keeps blocking until `resolve_duplicates` finds its original covers it.
    """
    if finding.not_planned or finding.waived:
        return False
    return finding.severity == "must" or not is_parked(finding.labels)


def review_clean_target(
    order: list[str], reviewed: str, current: str | None, findings: list[Finding]
) -> str | None:
    """The newest commit at or behind `reviewed` with no blocking finding left unfixed at or behind it.

    None when that is not strictly ahead of `current`: the marker never moves backward.
    A finding whose `against` is not on `order` raises ValueError.
    """
    index = {sha: i for i, sha in enumerate(order)}
    for finding in findings:
        if finding.against not in index:
            raise ValueError(f"finding #{finding.number} is raised against {finding.against}, which is not on main")
    reach = index[reviewed]
    while True:
        violators = [
            f for f in findings
            if blocks(f) and index[f.against] <= reach
            and (f.fix not in index or index[f.fix] > reach)
        ]
        if not violators:
            break
        reach = min(index[f.against] for f in violators) - 1
    floor = index[current] if current is not None else -1
    return order[reach] if reach > floor else None


def suite_target(
    main_head: str, review_clean: str | None, results: dict[str, Literal["pass", "fail"]]
) -> str | None:
    """`review_clean` while it has no result, else `main_head` until it has a pass, else None (skip)."""
    if review_clean is not None and review_clean not in results:
        return review_clean
    if results.get(main_head) != "pass":
        return main_head
    return None


def carry_allowed(changed: list[str], patterns: list[str]) -> bool:
    """SDLC-123: every changed file matches the allowlist; an empty change list never qualifies."""
    return bool(changed) and all(any(fnmatch.fnmatchcase(path, pat) for pat in patterns) for path in changed)


def clean_green_target(
    order: list[str],
    review_clean: str,
    current: str | None,
    passed: set[str],
    carry_diff: list[str] | None,
    patterns: list[str],
) -> tuple[str, str | None] | None:
    """`(sha, carried_from)`: the newest passed commit in `(current, review_clean]`.

    Under release prep only (`carry_diff` is not None), `review_clean` itself also qualifies when
    the files changed since the last passed commit before it are all on the allowlist.
    """
    index = {sha: i for i, sha in enumerate(order)}
    top = index[review_clean]
    floor = index[current] if current is not None else -1
    if top <= floor:
        return None
    if review_clean in passed:
        return review_clean, None
    before = [index[s] for s in passed if s in index and index[s] < top]
    if carry_diff is not None and before and carry_allowed(carry_diff, patterns):
        return review_clean, order[max(before)]
    behind = [index[s] for s in passed if s in index and floor < index[s] <= top]
    return (order[max(behind)], None) if behind else None


def trusted(association: str | None) -> bool:
    return association in TRUSTED


# --- git and gh ---------------------------------------------------------------------------


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return run_git(["git", *args], GIT_TIMEOUT)


def must_git(*args: str) -> str:
    result = git(*args)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout.strip()


def remote_marker(marker: str) -> str | None:
    out = must_git("ls-remote", "origin", f"refs/heads/{marker}")
    return out.split()[0] if out else None


def have(sha: str) -> bool:
    return git("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0


def marker_lag(marker: str) -> int | None:
    """Commits `origin/main`'s head sits ahead of `marker`, or None when that marker branch doesn't exist.

    Reads the marker's sha straight from the remote (`remote_marker`, an `ls-remote`), never
    from a local `<marker>` ref: a normal clone's fetch refspec only ever populates
    `origin/<marker>`, so counting against a bare `<marker>` name fails with an
    ambiguous-argument error even right after `git fetch origin main`.
    """
    sha = remote_marker(marker)
    if sha is None:
        return None
    if not have(sha):
        git("fetch", "origin", f"refs/heads/{marker}")
    return int(must_git("rev-list", "--count", f"{sha}..origin/main"))


def cmd_lag() -> int:
    git("fetch", "origin", "main")
    for marker in MARKERS:
        count = marker_lag(marker)
        print(f"{marker}: none" if count is None else f"{marker}: {count} commits behind head")
    return 0


def is_ancestor(older: str, newer: str) -> bool:
    return git("merge-base", "--is-ancestor", older, newer).returncode == 0


def refused(stderr: str) -> bool:
    """A remote declining the update on its own terms, not a script bug.

    Git phrases a non-fast-forward rejection as "(fetch first)" when this clone never fetched the
    commit the marker points at, so both phrasings count.
    """
    return any(text in stderr for text in ("GH007", "private email address", "non-fast-forward", "fetch first"))


def push_marker(marker: str, sha: str) -> tuple[str, int]:
    """(log token, exit code) for one plain push; never `--force`."""
    tag = marker.upper()
    if marker not in MARKERS:
        raise ValueError(f"unknown marker {marker}")
    fetched = git("fetch", "origin", "main")
    if fetched.returncode != 0:
        return f"{tag}-PUSH-FETCH-FAILED {sha}: {fetched.stderr.strip()}", 2
    full = must_git("rev-parse", "--verify", f"{sha}^{{commit}}")
    if not is_ancestor(full, "origin/main"):
        return f"{tag}-PUSH-SKIPPED-STALE {full}", 0
    current = remote_marker(marker)
    if current is not None:
        if not have(current):
            git("fetch", "origin", f"refs/heads/{marker}")
        if not have(current) or not is_ancestor(current, full):
            if have(current) and is_ancestor(full, current):
                return f"{tag}-PUSH-SKIPPED-STALE {full}", 0
            return f"{tag}-PUSH-REFUSED {full}", 2
        if current == full:
            return f"{tag}-PUSH-SKIPPED-STALE {full}", 0
    bound = BOUNDED_BY.get(marker)
    if bound is not None:
        limit = remote_marker(bound)
        if limit is not None and not have(limit):
            git("fetch", "origin", f"refs/heads/{bound}")
        if limit is None or not have(limit) or not is_ancestor(full, limit):
            return f"{tag}-PUSH-REFUSED {full}: past {bound}", 2
    pushed = git("push", "origin", f"{full}:refs/heads/{marker}")
    if pushed.returncode == 0:
        return f"{tag}-PUSH-OK {full}", 0
    if refused(pushed.stderr):
        return f"{tag}-PUSH-REFUSED {full}", 2
    return f"{tag}-PUSH-FAILED {full}: {pushed.stderr.strip()}", 2


def order_of_main() -> list[str]:
    if must_git("rev-parse", "--is-shallow-repository") == "true":
        raise RuntimeError("shallow clone: ancestry needs full first-parent history; run `git fetch --unshallow`")
    return must_git("rev-list", "--first-parent", "--reverse", "origin/main").split()


def parse_repo(url: str) -> str:
    """`owner/repo` from an https or ssh GitHub remote URL."""
    match = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url)
    if not match:
        raise RuntimeError(f"cannot read owner/repo from origin's URL {url!r}")
    return match.group(1)


def repo_slug() -> str:
    return parse_repo(must_git("remote", "get-url", "origin"))


def window_after(order: list[str], base: str | None) -> list[str]:
    """The commits after `base` on `order`; all of them when `base` is None or not on it."""
    return order[order.index(base) + 1 :] if base in order else list(order)


def changed_files(base: str, tip: str) -> list[str]:
    """Every path changed between two commits; renames are not collapsed, so a moved file lists both paths."""
    return must_git("diff", "--name-only", "--no-renames", base, tip).splitlines()


def answer(key: str) -> str:
    """A digits-only answer from `.copier-answers.yml`, read as `bootstrap.parse_answers` reads every pin."""
    value = parse_answers((Path(__file__).resolve().parent.parent / ".copier-answers.yml").read_text(encoding="utf-8")).get(key, "")
    if not value.isdigit():
        raise RuntimeError(f"{key} is not a number in .copier-answers.yml")
    return value


def text_answer(key: str) -> str:
    """A string answer from `.copier-answers.yml`, empty when the key is absent or unset."""
    return parse_answers((Path(__file__).resolve().parent.parent / ".copier-answers.yml").read_text(encoding="utf-8")).get(key, "").strip()


def gh_json(path: str, *, paginate: bool = False):
    args = ["gh", "api", *(["--paginate", "--slurp"] if paginate else []), path]
    result = subprocess.run(args, capture_output=True, text=True, timeout=GIT_TIMEOUT)
    if result.returncode != 0:
        raise RuntimeError(f"gh api {path}: {result.stderr.strip()}")
    data = json.loads(result.stdout)
    return [item for page in data for item in page] if paginate else data


def evidence_results(comments: list[dict]) -> dict[str, Literal["pass", "fail"]]:
    """Per sha, `pass` if any trusted evidence comment passed, else `fail`."""
    results: dict[str, Literal["pass", "fail"]] = {}
    for comment in comments:
        if not trusted(comment.get("author_association")):
            continue
        for sha, aggregate in EVIDENCE_RE.findall(comment.get("body") or ""):
            if aggregate == "pass" or sha not in results:
                results[sha] = aggregate  # type: ignore[assignment]
    return results


def screenshots_verdict(command: str, comments: list[dict], open_prs: list[dict], repo: str) -> tuple[str, int]:
    """Whether the newest trusted full-run report says committed screenshots are current.

    `command` is the `screenshot_refresh_command` answer: empty means the project captures none.
    The newest trusted comment carrying an evidence marker is the most recent full-run report;
    an untrusted author's comment is ignored, as for `evidence_results`.
    Only a refresh PR whose head branch lives in `repo` itself counts, so a fork cannot stop release prep.
    """
    if not command:
        return "SCREENSHOTS-NOT-CAPTURED", 0
    bodies = [c.get("body") or "" for c in comments if trusted(c.get("author_association"))]
    newest = [body for body in bodies if EVIDENCE_RE.search(body)]
    found = SCREENSHOTS_RE.search(newest[-1]) if newest else None
    if found is None:
        return "SCREENSHOTS-UNKNOWN", 1
    sha, changed = found.group(1), int(found.group(2))
    if changed > 0:
        return f"SCREENSHOTS-CHANGED {changed} sha={sha}", 1
    for pr in open_prs:
        head = pr.get("head") or {}
        if str(head.get("ref", "")).startswith(REFRESH_BRANCH_PREFIX) and (head.get("repo") or {}).get("full_name") == repo:
            return f"SCREENSHOTS-REFRESH-OPEN #{pr.get('number')}", 1
    return f"SCREENSHOTS-CURRENT sha={sha}", 0


def screenshots_cover(order: list[str], report_sha: str, commit: str, changed: list[str], patterns: list[str]) -> bool:
    """True when the full run behind a screenshots report covers `commit`: the same commit, or an earlier one on `order` with only allowlisted files changed since (SDLC-123).

    A sha missing from `order` covers nothing, so an unknown commit or a report from another history fails closed.
    """
    index = {sha: i for i, sha in enumerate(order)}
    if report_sha not in index or commit not in index or index[report_sha] > index[commit]:
        return False
    return report_sha == commit or carry_allowed(changed, patterns)


def _card_id(text: str) -> str:
    """The token after `decision card` (skipping an `id`), or empty when there is none."""
    return next((word for word in text.partition("decision card")[2].split() if word != "id"), "")


REFUSAL_WORDS = frozenset({"not", "no", "never", "pending", "rejected", "reject", "declined", "decline", "refuse", "refused", "cannot", "unless", "until", "maybe", "revoked", "withdrawn", "reversed", "if", "without", "over", "instead", "yet"})


def _keep(text: str) -> str:
    """The text with every character but a letter, an apostrophe or `?` replaced by a space."""
    return "".join(ch if ch.isalpha() or ch in "'?" else " " for ch in text)


def _tokens(words: list[str]) -> list[str]:
    """The words split at anything but a letter, an apostrophe or `?`, so punctuation never joins a word to its neighbour."""
    return _keep(" ".join(words)).split()


RUN_LIMIT = 16  # glued characters a run may reach: past the longest refusal word, so a long punctuated word costs linear time


def _runs(words: list[str]) -> Iterator[str]:
    """Every contiguous run of a whitespace word's pieces (split at punctuation) glued into one token, up to RUN_LIMIT characters."""
    for word in " ".join(words).split():
        pieces = _keep(word).split()
        for start in range(len(pieces)):
            glued = ""
            for piece in pieces[start:]:
                glued += piece
                yield glued
                if len(glued) > RUN_LIMIT:
                    break


def _refused(words: list[str]) -> bool:
    """True when any word negates, defers or conditions what the comment says, or asks a question; every contiguous run of a word's pieces is read glued, and an apostrophe inside a word is read as absent too."""
    for token in _runs(words):
        if token.strip("'").endswith("n't") or "?" in token:
            return True
        if any(piece in REFUSAL_WORDS for piece in [*token.split("'"), token.replace("'", "")]):
            return True
    return False


def is_waiver(comment: dict) -> bool:
    """A comment saying the owner chose an option that accepts a waiver, or that a waiver was accepted on a decision card id.

    Fails closed: any refusal word before the choice (three words), in the option or after it, or anywhere in the card form, is not a waiver.
    The option must hold the whole words accept(ed) and waive(d)/waiver. The card id must hold a letter and a digit, so a bare date is not one. The caller has checked the author.
    """
    text = " " + (comment.get("body") or "").lower().replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'").replace("\u2018", "'")
    start = text.find(" chose ")
    while start != -1:
        before, after = text[:start], text[start + len(" chose "):].lstrip()
        option = after[1:].split('"')[0] if after.startswith('"') else ""
        named = _tokens([option])
        if {"accept", "accepted"} & set(named) and {"waive", "waived", "waiver"} & set(named) and not _refused(before.split()[-3:] + after.split()):
            return True
        start = text.find(" chose ", start + 1)
    words = text.split()
    card = _card_id(text)
    said = " " + " ".join(words) + " "
    affirmed = any(f" {phrase} " in said for phrase in ("waiver accepted", "accepted waiver", "waiver was accepted", "waiver has been accepted"))
    return affirmed and not _refused(words) and any(c.isalpha() for c in card) and any(c.isdigit() for c in card)


def build_finding(
    issue: dict, comments: list[dict], closed_commit: str | None, order: list[str], reopened_at: str | None = None
) -> Finding | None:
    """One Finding from a labelled issue, its trusted markers and its closing commit.

    A labelled issue with no trusted, well-formed marker raises: it cannot be placed, and skipping it
    would let `review-clean` pass an open Must. A fix comment counts only on a closed issue, only when the last close carries no commit, and only
    when posted after the last reopen (`reopened_at`); the newest such comment wins. A waiver comment counts
    on a closed issue posted after the last reopen, whatever the close carried.
    """
    index = {sha: i for i, sha in enumerate(order)}
    marks: list[tuple[str, str]] = []
    if trusted(issue.get("author_association")):
        marks += FINDING_RE.findall(issue.get("body") or "")
    fix = closed_commit
    waived = False
    for comment in comments:
        if not trusted(comment.get("author_association")):
            continue
        body = comment.get("body") or ""
        marks += FINDING_RE.findall(body)
        fixed = FIX_RE.search(body)
        after_reopen = reopened_at is None or (comment.get("created_at") or "") > reopened_at
        if fixed and closed_commit is None and issue.get("state") == "closed" and after_reopen:
            fix = fixed.group(1)  # a comment from before the last reopen named a fix that was not enough
        if is_waiver(comment) and issue.get("state") == "closed" and after_reopen:
            waived = True
    if not marks:
        raise ValueError(f"finding #{issue['number']} carries no trusted, well-formed finding marker")
    resolved = [(sev, must_git("rev-parse", "--verify", f"{ref}^{{commit}}")) for sev, ref in marks]
    for _, sha in resolved:
        if sha not in index:
            raise ValueError(f"finding #{issue['number']} is raised against {sha}, which is not on main")
    if fix is not None:
        fix = must_git("rev-parse", "--verify", f"{fix}^{{commit}}")
    severity: Literal["must", "should"] = "must" if any(sev == "must" for sev, _ in resolved) else "should"
    closed = issue.get("state") == "closed"
    reason = issue.get("state_reason")
    # A duplicate-closed finding, Must or Should, is not "never blocking": it waits on its original (`resolve_duplicates`).
    never_blocks = reason == "not_planned"
    return Finding(
        number=issue["number"],
        severity=severity,
        against=min((sha for _, sha in resolved), key=index.__getitem__),
        open=not closed,
        not_planned=closed and never_blocks,
        labels=frozenset(label["name"] for label in issue.get("labels", [])),
        fix=fix,
        waived=waived,
        duplicate=closed and reason == DUPLICATE_CLOSE_REASON,
        duplicate_of=duplicate_original(issue, comments),
    )


def duplicate_original(issue: dict, comments: list[dict]) -> int | None:
    """The original a duplicate-closed finding names, by the newest trusted `post-merge-duplicate-of` comment."""
    if issue.get("state") != "closed" or issue.get("state_reason") != DUPLICATE_CLOSE_REASON:
        return None
    named = [
        int(number)
        for comment in comments
        if trusted(comment.get("author_association"))
        for number in DUPLICATE_OF_RE.findall(comment.get("body") or "")
    ]
    return named[-1] if named else None


def resolve_duplicates(findings: list[Finding], order: list[str]) -> list[Finding]:
    """Settle each duplicate-closed finding against its named original; one the original does not cover keeps blocking.

    Fails closed (SDLC-121). The original covers the duplicate when it is a finding that is closed with a fix
    that lands after the duplicate's own `against` (the duplicate takes that fix), or that itself still blocks from a commit at or behind it.
    A duplicate with a fix of its own keeps it and is never settled here. An unnamed, missing or non-finding original, an original whose fix
    is at or before the duplicate's `against`, or one that blocks nothing (not planned, waived, parked), covers nothing, so the duplicate blocks.
    """
    index = {sha: i for i, sha in enumerate(order)}
    by_number = {f.number: f for f in findings if f is not None}
    settled: dict[int, Finding] = {}
    reach: dict[int, int] = {}  # a settled duplicate's effective `against` index, for a duplicate of a duplicate
    for _ in range(len(findings) + 1):
        for f in findings:
            original = by_number.get(f.duplicate_of) if f is not None else None
            if original is None or f.fix is not None:  # a duplicate's own fix clears it by its own closing commit
                continue
            original = settled.get(original.number, original)
            # A duplicate that is still unsettled blocks only itself; it never covers another, or a cycle would settle.
            covers = original.number in reach or (blocks(original) and not original.duplicate)
            if original.fix is not None:
                if original.fix in index and index[original.fix] > index[f.against]:  # an earlier fix did not stop this duplicate's commit
                    settled[f.number] = dataclasses.replace(f, fix=original.fix)
            elif covers and reach.get(original.number, index[original.against]) <= index[f.against]:
                reach[f.number] = reach.get(original.number, index[original.against])
                settled[f.number] = dataclasses.replace(f, not_planned=True)
    return [f if f is None else settled.get(f.number, f) for f in findings]


def closing_commit(events: list[dict]) -> str | None:
    """The commit of the LAST `closed` event, or None if there is none or a later `reopened` leaves it stale.

    Hazard: an earlier closing commit is a fix that was reopened as not enough, so it must never stand in
    for the last close; a last close with no commit (a manual close) leaves the fix to a trusted comment.
    A `reopened` event after the last close means the issue is open again right now, so that stale close's
    commit is not a fix either; `follow_up_fix` and `read_findings` rely on this.
    """
    closes = [e for e in events if e.get("event") == "closed"]
    if not closes:
        return None
    last_close = closes[-1]
    reopened_after = any(
        e.get("event") == "reopened" and (e.get("created_at") or "") > (last_close.get("created_at") or "")
        for e in events
    )
    if reopened_after:
        return None
    return last_close.get("commit_id")


def decided_via_issues(comments: list[dict], reopened_at: str | None) -> list[int]:
    """Follow-up issue numbers from the newest trusted `decided-via` comment after the last reopen.

    A `needs-decision` finding is resolved by separate follow-up tickets that implement the decision,
    never by a PR that closes the decision ticket itself, so `build_finding`'s own fix detection always
    leaves it with no fix; this is the fallback `read_findings` tries once that happens.
    """
    newest: tuple[str, list[int]] | None = None
    for comment in comments:
        if not trusted(comment.get("author_association")):
            continue
        found = DECIDED_VIA_RE.search(comment.get("body") or "")
        if not found:
            continue
        created_at = comment.get("created_at") or ""
        if reopened_at is not None and created_at <= reopened_at:
            continue  # a comment from before the last reopen named follow-ups that were not enough
        if newest is None or created_at > newest[0]:
            newest = (created_at, [int(n) for n in found.group(1).split(",") if n.strip()])
    return newest[1] if newest else []


def decided_via_fix(issue_numbers: list[int], closing_commits: dict[int, str | None], order: list[str]) -> str | None:
    """The newest (highest-indexed) named follow-up's closing commit, once every named follow-up has one on `order`.

    A follow-up with no closing commit, still open, reopened after its last close, or closed off `order`
    leaves the whole decision unresolved (None), so `blocked_unfixed` keeps logging it: under "any one
    resolves it", `review-clean` could advance past a decision only partly implemented. The escape hatch
    for a stalled or superseded follow-up is a fresh `post-merge-decided-via` comment naming only the
    follow-ups that actually did the work (`record_decided_via`); `decided_via_issues` always reads the
    newest trusted one.
    """
    if not issue_numbers:
        return None
    index = {sha: i for i, sha in enumerate(order)}
    shas = [closing_commits.get(n) for n in issue_numbers]
    if any(sha not in index for sha in shas):
        return None
    return max(shas, key=index.__getitem__)


def closing_refs(text: str, repo: str) -> set[int]:
    """Issue numbers of this repository that `text` names after a GitHub closing keyword.

    Another repository's reference, a bare `#N` with no keyword and a keyword glued to a word are not read:
    an issue left unmatched gets no fix record and keeps blocking `review-clean`.
    """
    found: set[int] = set()
    for ref in CLOSE_RE.findall(text or ""):
        if ref.startswith("https://"):
            owner_repo, _, number = ref[len("https://github.com/") :].partition("/issues/")
        else:
            owner_repo, _, number = ref.rpartition("#")
        if owner_repo in ("", repo):
            found.add(int(number))
    return found


TICKET_LINE_RE = re.compile(r"^[ \t]*Ticket:(.*)$", re.MULTILINE)


def ticket_line_refs(body: str, repo: str) -> set[int]:
    """Issue numbers of this repository that the PR body's first `Ticket:` line closes, by `closing_refs`.

    A PR with no `Ticket:` line closes none; a closing keyword elsewhere in the body does not count.
    """
    found = TICKET_LINE_RE.search(body or "")
    return closing_refs(found.group(1), repo) if found else set()


def fix_record_decision(
    pr: dict,
    default_branch: str,
    order: list[str],
    issue: dict,
    events: list[dict],
    comments: list[dict],
    *,
    ticket_refs: set[int],
    require_finding: bool = True,
) -> tuple[str, str | None]:
    """`(log token, sha to record or None)` for one ticket a merged PR may have fixed.

    GitHub's `closed` event carries no commit when a PR's closing keyword closes the issue, so `advance-review-clean`
    derives the fix from the PR and caches it as a trusted comment (TheForge's ADR-0017, decision 4). Every refusal leaves the ticket blocking
    `review-clean`. The order of the checks is part of the contract.
    `ticket_refs` is what the PR's `Ticket:` line closes; a ticket it does not name is refused.
    `require_finding=False` skips only the finding-label check, for a decided-via follow-up, which carries no label.
    """
    number = issue["number"]
    sha = pr.get("merge_commit_sha") or ""
    if not pr.get("merged") or (pr.get("base") or {}).get("ref") != default_branch:
        return f"FIX-REFUSED #{number}: PR is not merged to {default_branch}", None
    if sha not in order:
        return f"FIX-REFUSED #{number}: fix commit not on main", None
    if not trusted(pr.get("author_association")):
        return f"FIX-REFUSED #{number}: PR author is not trusted; the coordinator or owner records the fix", None
    if require_finding and FINDING_LABEL not in {label["name"] for label in issue.get("labels", [])}:
        return f"FIX-SKIPPED-NOT-FINDING #{number}", None
    if issue.get("state") == "closed" and issue.get("state_reason") in NEVER_BLOCKING_CLOSE_REASONS:
        return f"FIX-SKIPPED-NOT-PLANNED #{number}", None
    if number not in ticket_refs:
        return f"FIX-REFUSED #{number}: closing keyword is not on the PR's Ticket: line", None
    if issue.get("state") != "closed":
        return f"FIX-REFUSED #{number}: not closed", None
    merged_at = pr.get("merged_at") or ""
    created_at = issue.get("created_at") or ""
    if not created_at or created_at >= merged_at:
        return f"FIX-REFUSED #{number}: the ticket was filed after the PR merged, so the PR did not fix it", None
    closes = [e.get("created_at") or "" for e in events if e.get("event") == "closed"]
    if not closes or max(closes) < merged_at:
        return f"FIX-REFUSED #{number}: last closed before the PR merged", None
    reopens = [e.get("created_at") or "" for e in events if e.get("event") == "reopened"]
    if reopens and max(reopens) >= merged_at:
        return f"FIX-REFUSED #{number}: reopened after the PR merged, so this fix was not enough", None
    reopened_at = max(reopens) if reopens else ""
    for comment in comments:
        found = FIX_RE.search(comment.get("body") or "")
        if found and trusted(comment.get("author_association")) and found.group(1) == sha and (comment.get("created_at") or "") > reopened_at:
            return f"FIX-SKIPPED-PRESENT #{number}", None
    return f"FIX-RECORDED #{number} {sha}", sha


def derive_fix(
    repo: str,
    order: list[str],
    default_branch: str,
    issue: dict,
    events: list[dict],
    comments: list[dict],
    *,
    require_finding: bool = True,
) -> str | None:
    """The newest merged PR's commit that both its `Ticket:` line and its own squash message close this issue.

    Invariant: a `Ticket:`-line claim counts only once its own squash commit message agrees (TheForge's ADR-0017),
    checked by reusing `fix_record_decision`.
    `cross-referenced` events are Timeline-API-only (the Events API this module otherwise reads never emits them), so this
    fetches the issue's timeline itself rather than reusing the `events` parameter, which stays for `fix_record_decision`'s
    own closed/reopened checks.
    """
    timeline = gh_json(f"repos/{repo}/issues/{issue['number']}/timeline?per_page=100", paginate=True)
    candidates: list[tuple[str, str]] = []
    for event in timeline:
        if event.get("event") != "cross-referenced":
            continue
        source_issue = (event.get("source") or {}).get("issue") or {}
        pr_number = source_issue.get("number")
        if pr_number is None or "pull_request" not in source_issue:
            continue
        # A cross-referenced source can be an issue or PR in a different repo (its `repository_url` then names that
        # repo, not `repo`); skip it, since fetching `repos/{repo}/pulls/{pr_number}` regardless would read this
        # repo's own, differently-numbered PR instead.
        if not (source_issue.get("repository_url") or "").endswith(f"/repos/{repo}"):
            continue
        pr = gh_json(f"repos/{repo}/pulls/{pr_number}")
        # `None` and `pr.get(...)`'s real shape are both never in `order` (a list of 40-hex shas), so this
        # skips before `must_git` is ever asked to read a sha that may not even be a commit, never falling
        # back to `""` the way `fix_record_decision`'s own identical check does.
        sha = pr.get("merge_commit_sha")
        if sha not in order:
            continue
        message = must_git("log", "-1", "--format=%B", sha)
        ticket_refs = ticket_line_refs(pr.get("body"), repo) & closing_refs(message, repo)
        _, fix = fix_record_decision(
            pr, default_branch, order, issue, events, comments, ticket_refs=ticket_refs, require_finding=require_finding
        )
        if fix is not None:
            candidates.append((pr.get("merged_at"), fix))
    if not candidates:
        return None
    return max(candidates, key=lambda pair: pair[0])[1]


def follow_up_fix(repo: str, order: list[str], default_branch: str, number: int) -> str | None:
    """The commit that closed decided-via follow-up `number`: its last `closed` event's commit, else the merged PR `derive_fix` finds.

    Contract: returns a commit only when the follow-up's last close stands; `decided_via_fix` still rejects one
    off `order`. Posts nothing: a follow-up is not a finding ticket, so it gets no `post-merge-fix` comment.
    """
    issue = gh_json(f"repos/{repo}/issues/{number}")
    events = gh_json(f"repos/{repo}/issues/{number}/events?per_page=100", paginate=True)
    closed = closing_commit(events)
    if closed is not None:
        return closed
    # `[]` for comments: a cached fix comment must never hide a derived fix here.
    return derive_fix(repo, order, default_branch, issue, events, [], require_finding=False)


def fix_record_decision_by_owner(issue: dict, card: str, choice: str, date: str, reason: str) -> tuple[str, str | None]:
    """`(log token, text to quote in the fix comment)` for a finding resolved with no fixing PR.

    The owner's decision-card id, chosen option and date stand in for a commit, quoted in
    the comment as an audit record (nothing checks the card). Every refusal leaves the finding blocking `review-clean`; a ticket closed as
    not planned or a duplicate is skipped with nothing recorded here (a duplicate-closed finding still waits on its original).
    """
    number = issue["number"]
    if FINDING_LABEL not in {label["name"] for label in issue.get("labels", [])}:
        return f"FIX-REFUSED #{number}: not a {FINDING_LABEL} ticket", None
    if issue.get("state") != "closed":
        return f"FIX-REFUSED #{number}: not closed", None
    if issue.get("state_reason") in NEVER_BLOCKING_CLOSE_REASONS:
        return f"FIX-SKIPPED-NOT-PLANNED #{number}", None
    if not card.strip() or not choice.strip() or not date.strip():
        return f"FIX-REFUSED #{number}: card, choice and date are all required", None
    if reason not in OWNER_FIX_REASONS:
        return f"FIX-REFUSED #{number}: reason must be one of {', '.join(sorted(OWNER_FIX_REASONS))}", None
    return f"FIX-RECORDED-BY-OWNER #{number}", f'Owner chose "{choice}" on decision card {card}, {date}. Reason: {reason}.'


FIX_NOTE_NO_COMMIT = "No commit closed this finding; recorded against the current `origin/main` tip."
FIX_NOTE_ALREADY_FIXED = "A change on `main` already fixed this finding without claiming it; recorded against the current `origin/main` tip."


def record_fix_by_owner(repo: str, issue_number: int, card: str, choice: str, date: str, reason: str) -> int:
    """Post the trusted fix comment on a finding the owner resolved on a decision card, anchored to `origin/main`'s tip.

    Contract: runs only once the owner has chosen on a decision card, whose choice it quotes; nothing checks the card.
    """
    git("fetch", "origin", "main")
    order = order_of_main()
    issue = gh_json(f"repos/{repo}/issues/{issue_number}")
    token, quote = fix_record_decision_by_owner(issue, card, choice, date, reason)
    print(token, file=sys.stderr)
    if quote is None:
        return 0 if token.startswith("FIX-SKIPPED") else 2
    note = FIX_NOTE_ALREADY_FIXED if reason == "already-fixed" else FIX_NOTE_NO_COMMIT
    body = f"<!-- post-merge-fix sha={order[-1]} -->\n{quote} {note}"
    posted = gh_write(f"repos/{repo}/issues/{issue_number}/comments", "POST", body=body)
    if posted.returncode != 0:
        print(f"FIX-RECORD-FAILED #{issue_number}: {posted.stderr.strip()}", file=sys.stderr)
        return 2
    return 0


def record_decided_via(repo: str, issue_number: int, via: list[int]) -> int:
    """Post the trusted `post-merge-decided-via` comment naming the follow-ups that resolved a decided finding.

    For a `needs-decision` finding with no PR of its own to close it: this may be posted before every
    named follow-up has closed, since `decided_via_fix` only reads the comment, never the state at post
    time. The finding resolves only once all of them are closed with fixes on `main`; a stalled or
    superseded follow-up is handled by posting a new comment naming only the follow-ups that did the work.
    """
    body = f"<!-- post-merge-decided-via issues={','.join(str(n) for n in via)} -->"
    posted = subprocess.run(
        ["gh", "api", "--silent", f"repos/{repo}/issues/{issue_number}/comments", "-f", f"body={body}"],
        capture_output=True, text=True, timeout=GIT_TIMEOUT,
    )
    if posted.returncode != 0:
        print(f"DECIDED-VIA-RECORD-FAILED #{issue_number}: {posted.stderr.strip()}", file=sys.stderr)
        return 2
    print(f"DECIDED-VIA-RECORDED #{issue_number} via {','.join(str(n) for n in via)}", file=sys.stderr)
    return 0


@dataclasses.dataclass(frozen=True)
class Blocker:
    number: int
    same_repo: bool
    closed: bool
    fix: str | None  # the commit that closed it, from `follow_up_fix`; None when none is known


def pass_coverage(order: list[str], reviewed: str | None, blockers: list[Blocker]) -> tuple[Literal["covered", "open", "manual"], str]:
    """Whether a feature's pass ticket is already covered by `reviewed`: `covered` only when every blocker's fix is at or behind it.

    Fails closed: anything this cannot judge from `order` alone (no marker, no blockers, a blocker in another repo,
    a close with no fix commit, a fix off `order`) is `manual`, never `covered`. `open` is the normal wait.
    """
    index = {sha: i for i, sha in enumerate(order)}
    if reviewed not in index:
        return "manual", "`reviewed` is missing or not on main"
    if not blockers:
        return "manual", "the ticket lists no blockers"
    for blocker in blockers:
        if not blocker.same_repo:
            return "manual", f"blocker #{blocker.number} is in another repo"
    if any(not b.closed for b in blockers):
        return "open", "a blocker is still open"
    for blocker in blockers:
        if blocker.fix not in index:
            return "manual", f"blocker #{blocker.number} is closed with no fix commit on main"
    if any(index[b.fix] > index[reviewed] for b in blockers if b.fix):
        return "open", "a blocker's fix is after `reviewed`"
    return "covered", ""


def tick_item_8(body: str, note: str) -> str | None:
    """Tick `8. Post-merge review pass` inside `## Feature pipeline` only, appending ` (<note>)`; no other line changes.

    Returns None when the section or the unticked item is missing, and `body` unchanged when it is already ticked.
    """
    lines = body.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if line.rstrip() == "## Feature pipeline"), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    for i in range(start + 1, end):
        if re.match(r"- \[[xX]\] 8\. Post-merge review pass", lines[i]):
            return body
    for i in range(start + 1, end):
        found = re.match(r"- \[ \]( 8\. Post-merge review pass.*?)(\r?\n?)$", lines[i])
        if found:
            lines[i] = f"- [x]{found.group(1)} ({note}){found.group(2)}"
            return "".join(lines)
    return None


class UnreadableBlockers(RuntimeError):
    """A `Blocked by` list the body parser cannot read whole; the ticket is reported, never closed."""


def scan_blocker_refs(scope: str, repo: str) -> list[tuple[str, int]]:
    """Every `#N`, `owner/name#N` or issue URL in `scope`, after dropping a note whose digits are all labelled; raises when it holds none or leaves a number unread."""
    cleaned = BLOCKER_NOTE_RE.sub(lambda m: m.group(1) + " ", scope)
    refs = [(slug, int(num)) for slug, num in ISSUE_URL_RE.findall(cleaned)]
    rest = ISSUE_URL_RE.sub(" ", cleaned)
    refs.extend((slug or repo, int(num)) for slug, num in ISSUE_REF_RE.findall(rest))
    if not refs or re.search(r"\d", ISSUE_REF_RE.sub(" ", rest)):
        raise UnreadableBlockers(f"cannot read the `Blocked by` line {scope.strip()!r}")
    return refs


def names_reference(text: str) -> bool:
    """True when `text` carries an issue URL, a `#<n>` reference or an upper-case `ID-<n>` form."""
    return bool(ISSUE_URL_RE.search(text) or ISSUE_REF_RE.search(text) or re.search(r"[A-Z]-\d", text))


def body_blockers(body: str, repo: str) -> list[tuple[str, int]]:
    """Blockers a body lists under a `Blocked by` heading or on `Blocked by` lines, fail-closed on anything unreadable."""
    refs: list[tuple[str, int]] = []
    list_level = 0
    continued = False
    last_level = 0  # level of the latest heading of any kind; a bare `Blocked by` line's list takes it
    bare_since: int | None = None  # refs held when a `Blocked by` line that names nothing opened its list
    after_rule = False  # a rule ended an open list; a reference below it is not read, so it raises

    def end_bare() -> None:
        if bare_since == len(refs):
            raise UnreadableBlockers("a `Blocked by` line with no list under it")

    for line in body.splitlines():
        heading = HEADING_RE.match(line)
        if heading:
            lead, quotes, hashes, rest = heading.groups()
            level, text = len(hashes), rest.strip()
            last_level = level
            if list_level and level > list_level:
                raise UnreadableBlockers(f"a heading inside the `Blocked by` list: {line.strip()!r}")
            end_bare()
            bare_since = None
            after_rule = False
            is_list = BLOCKED_BY_HEADING_RE.fullmatch(text) is not None
            named = BLOCKED_BY_LINE_RE.match(text)
            if named and (ISSUE_URL_RE.search(named.group(1)) or ISSUE_REF_RE.search(named.group(1))):
                raise UnreadableBlockers(f"a heading that names its own `Blocked by` references: {line.strip()!r}")
            if named and not is_list and re.search(r"\d", named.group(1)):
                raise UnreadableBlockers(f"a `Blocked by` heading with an unread number: {line.strip()!r}")
            # One space after the last `>` is the quote marker's own; anything else, or any lead, indents the heading.
            indented = bool(lead) or (bool(quotes) and quotes.rsplit(">", 1)[1] not in ("", " "))
            if (list_level or continued) and not is_list and indented:
                raise UnreadableBlockers(f"an indented heading inside the `Blocked by` list: {line.strip()!r}")
            list_level = level if is_list else 0
            continued = False
            continue
        if RULE_LINE_RE.fullmatch(line):
            end_bare()
            after_rule = after_rule or bool(list_level or continued)
            list_level, continued = 0, False
            continue
        if not line.strip():
            continued = False
            continue
        content = line[LIST_PREFIX_RE.match(line).end():]
        inline = BLOCKED_BY_LINE_RE.match(content)
        if inline and not inline.group(1).strip(" \t:*_"):
            end_bare()
            list_level, continued, bare_since = last_level or 2, False, len(refs)
            continue
        if inline:
            end_bare()
            bare_since = None
            scope, continued = inline.group(1), True
        elif list_level or continued:
            scope = content
        else:
            if after_rule and names_reference(line):
                raise UnreadableBlockers(f"a reference below the rule that ended the `Blocked by` list: {line.strip()!r}")
            mention = BLOCKED_BY_MENTION_RE.search(line)
            if mention and (ISSUE_URL_RE.search(mention.group(1)) or ISSUE_REF_RE.search(mention.group(1))):
                raise UnreadableBlockers(f"a `Blocked by` inside a sentence: {line.strip()!r}")
            continue
        refs.extend(scan_blocker_refs(scope, repo))
    end_bare()
    return refs


def listed_blockers(issue: dict, repo: str) -> list[tuple[str, int]]:
    """`(repo, number)` blockers of `issue`: the native dependency list united with a trusted author's body list."""
    api = gh_json(f"repos/{repo}/issues/{issue['number']}/dependencies/blocked_by?per_page=100", paginate=True)
    refs = [(item["repository_url"].split("/repos/")[-1], item["number"]) for item in api]
    if trusted(issue.get("author_association")):
        refs.extend(body_blockers(issue.get("body") or "", repo))
    return list(dict.fromkeys(refs))


def archive_after(order: list[str], comments: list[dict], fix_index: int) -> dict | None:
    """The earliest trusted archive comment whose `reviewed` sha sits at or after `fix_index`."""
    index = {sha: i for i, sha in enumerate(order)}
    found = []
    for comment in comments:
        match = ARCHIVE_RE.search(comment.get("body") or "")
        if match and trusted(comment.get("author_association")) and index.get(match.group(1), -1) >= fix_index:
            found.append((index[match.group(1)], comment))
    return min(found, key=lambda pair: pair[0])[1] if found else None


def gh_write(path: str, method: str, **fields: str) -> subprocess.CompletedProcess[str]:
    args = ["gh", "api", "--silent", "-X", method, path] + [part for key, value in fields.items() for part in ("-f", f"{key}={value}")]
    return subprocess.run(args, capture_output=True, text=True, timeout=GIT_TIMEOUT)


def pass_blockers(repo: str, issue: dict, order: list[str], default_branch: str) -> list[Blocker]:
    result = []
    for slug, number in listed_blockers(issue, repo):
        if slug != repo:
            result.append(Blocker(number, False, False, None))
            continue
        closed = gh_json(f"repos/{repo}/issues/{number}").get("state") == "closed"
        result.append(Blocker(number, True, closed, follow_up_fix(repo, order, default_branch, number) if closed else None))
    return result


def close_covered_pass(repo: str, issue: dict, order: list[str], reviewed: str, default_branch: str) -> None:
    number = issue["number"]
    try:
        blockers = pass_blockers(repo, issue, order, default_branch)
    except UnreadableBlockers as exc:
        print(f"FEATURE-PASS-MANUAL #{number}: {exc}", file=sys.stderr)
        return
    verdict, reason = pass_coverage(order, reviewed, blockers)
    if verdict == "open":
        return
    parent = re.fullmatch(r".*/repos/(.+)/issues/(\d+)", issue.get("parent_issue_url") or "")
    tracker = parent.group(2) if parent and parent.group(1) == repo else ""
    if verdict == "manual" or not tracker:
        print(f"FEATURE-PASS-MANUAL #{number}: {reason or 'no parent tracker in this repo'}", file=sys.stderr)
        return
    tracker_issue = gh_json(f"repos/{repo}/issues/{tracker}")
    note = f"post-merge review pass #{number}, covered by `reviewed`"
    if tick_item_8(tracker_issue.get("body") or "", note) is None:
        print(f"FEATURE-PASS-MANUAL #{number}: tracker #{tracker} has no unticked item 8 under `## Feature pipeline`", file=sys.stderr)
        return
    index = {sha: i for i, sha in enumerate(order)}
    newest = max(index[b.fix] for b in blockers if b.fix)
    archive = archive_after(order, gh_json(f"repos/{repo}/issues/{answer('post_merge_review_tracker')}/comments?per_page=100", paginate=True), newest)
    cited = archive["html_url"] if archive else f"`reviewed` at {reviewed}"
    fixes = ", ".join(f"#{b.number} at {b.fix}" for b in blockers)
    comment = f"Closing: a routine post-merge review run already covered every blocking slice ({fixes}). Run record: {cited}."
    for path, fields in (("/comments", {"body": comment}), ("", {"state": "closed", "state_reason": "completed"})):
        step = gh_write(f"repos/{repo}/issues/{number}{path}", "POST" if path else "PATCH", **fields)
        if step.returncode != 0:
            print(f"FEATURE-PASS-MANUAL #{number}: {step.stderr.strip()}", file=sys.stderr)
            return
    # Re-read after the close so a body edited meanwhile is not overwritten with a stale copy.
    try:
        fresh = gh_json(f"repos/{repo}/issues/{tracker}").get("body") or ""
        ticked = tick_item_8(fresh, note)
        done = ticked is not None and (ticked == fresh or gh_write(f"repos/{repo}/issues/{tracker}", "PATCH", body=ticked).returncode == 0)
    except PASS_ERRORS:
        done = False
    if not done:
        print(f"FEATURE-PASS-TICK-FAILED #{tracker}", file=sys.stderr)
        return
    print(f"FEATURE-PASS-CLOSED #{number} tracker #{tracker}", file=sys.stderr)


def cmd_close_covered_passes() -> int:
    repo = repo_slug()
    order = order_of_main()
    reviewed = remote_marker("reviewed")
    if reviewed is None:
        return 0
    default_branch = gh_json(f"repos/{repo}")["default_branch"]
    issues = gh_json(f"repos/{repo}/issues?labels={PASS_LABEL}&state=open&per_page=100", paginate=True)
    status = 0
    for issue in issues:
        if "pull_request" not in issue and (issue.get("title") or "").startswith(PASS_TITLE_PREFIX):
            try:
                close_covered_pass(repo, issue, order, reviewed, default_branch)
            except PASS_ERRORS as exc:
                print(f"FEATURE-PASS-MANUAL #{issue['number']}: {exc}", file=sys.stderr)
                status = 2
    return status


def blocked_unfixed(findings: list[Finding], order: list[str]) -> list[str]:
    """One log line per blocking finding that is closed but names no fix on main: the silent stall."""
    index = set(order)
    return [
        f"REVIEW-CLEAN-BLOCKED #{f.number} closed, no fix on main"
        for f in findings
        if blocks(f) and not f.open and f.fix not in index
    ]


def read_findings(repo: str, order: list[str]) -> list[Finding]:
    issues = gh_json(f"repos/{repo}/issues?labels={FINDING_LABEL}&state=all&per_page=100", paginate=True)
    default_branch: str | None = None  # fetched lazily, only once derivation is actually tried
    findings = []
    for issue in issues:
        if "pull_request" in issue:
            continue
        number = issue["number"]
        comments = gh_json(f"repos/{repo}/issues/{number}/comments?per_page=100", paginate=True)
        closed_commit = None
        reopened_at = None
        events: list[dict] = []
        if issue.get("state") == "closed":
            events = gh_json(f"repos/{repo}/issues/{number}/events?per_page=100", paginate=True)
            closed_commit = closing_commit(events)
            reopened = [e.get("created_at") for e in events if e.get("event") == "reopened" and e.get("created_at")]
            reopened_at = max(reopened) if reopened else None
        found = build_finding(issue, comments, closed_commit, order, reopened_at)
        # A trusted fix comment is read above, inside `build_finding`, before any derivation ever runs:
        # the comment is the cache, so a prior valid one always short-circuits re-deriving the fix.
        if found is not None and found.fix is None and not found.open:
            if default_branch is None:
                default_branch = gh_json(f"repos/{repo}")["default_branch"]
            via = decided_via_issues(comments, reopened_at)
            if via:
                closing_commits = {n: follow_up_fix(repo, order, default_branch, n) for n in via}
                fix = decided_via_fix(via, closing_commits, order)
                if fix is not None:
                    found = dataclasses.replace(found, fix=fix)
        if found is not None and found.fix is None and not found.open and not found.waived:
            derived = derive_fix(repo, order, default_branch, issue, events, comments)
            if derived is not None:
                found = dataclasses.replace(found, fix=derived)
                posted = subprocess.run(
                    ["gh", "api", "--silent", f"repos/{repo}/issues/{number}/comments", "-f", f"body=<!-- post-merge-fix sha={derived} -->"],
                    capture_output=True, text=True, timeout=GIT_TIMEOUT,
                )
                if posted.returncode != 0:
                    print(f"FIX-RECORD-FAILED #{number}: {posted.stderr.strip()}", file=sys.stderr)
        findings.append(found)
    return resolve_duplicates(findings, order)


def read_allowlist(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def legacy_watermark(repo: str) -> str | None:
    body = gh_json(f"repos/{repo}/issues/{answer('post_merge_review_tracker')}").get("body") or ""
    found = LEGACY_WATERMARK_RE.search(body)
    return found.group(1) if found else None


def reviewed_base(repo: str, order: list[str]) -> str | None:
    """`reviewed`'s tip, else the legacy tracker watermark once, else None (the whole history)."""
    tip = remote_marker("reviewed")
    if tip is not None:
        return tip
    legacy = legacy_watermark(repo)
    return must_git("rev-parse", "--verify", f"{legacy}^{{commit}}") if legacy else None


def cmd_window() -> int:
    order = order_of_main()
    base = reviewed_base(repo_slug(), order)
    if base is not None and not have(base):
        git("fetch", "origin", "refs/heads/reviewed")
    print("\n".join(window_after(order, base)))
    return 0


def cmd_suite_target() -> int:
    repo = repo_slug()
    git("fetch", "origin", "main")
    comments = gh_json(
        f"repos/{repo}/issues/{answer('local_full_suite_evidence_tracker')}/comments?per_page=100", paginate=True
    )
    target = suite_target(
        must_git("rev-parse", "origin/main"), remote_marker("review-clean"), evidence_results(comments)
    )
    if target is None:
        return 1
    print(target)
    return 0


def cmd_screenshots_current(commit: str | None = None) -> int:
    repo = repo_slug()
    command = text_answer("screenshot_refresh_command")
    if not command:
        return log(screenshots_verdict(command, [], [], repo))
    comments = gh_json(f"repos/{repo}/issues/{answer('local_full_suite_evidence_tracker')}/comments?per_page=100", paginate=True)
    open_prs = gh_json(f"repos/{repo}/pulls?state=open&per_page=100", paginate=True)
    verdict = screenshots_verdict(command, comments, open_prs, repo)
    found = re.fullmatch(r"SCREENSHOTS-CURRENT sha=([0-9a-f]{40})", verdict[0])
    if commit is None or found is None:
        return log(verdict)
    order = order_of_main()
    report_sha = found.group(1)
    changed = changed_files(report_sha, commit) if report_sha in order and commit in order and have(report_sha) else []
    patterns = read_allowlist(Path(__file__).resolve().parent / "clean_green_allowlist.txt")
    if not screenshots_cover(order, report_sha, commit, changed, patterns):
        return log((f"SCREENSHOTS-STALE sha={report_sha} commit={commit}", 1))
    return log(verdict)


def log(token_code: tuple[str, int]) -> int:
    print(token_code[0], file=sys.stderr)
    return token_code[1]


def cmd_advance_review_clean() -> int:
    repo = repo_slug()
    order = order_of_main()
    reviewed = remote_marker("reviewed")
    if reviewed is None:
        print("REVIEW-CLEAN-PUSH-SKIPPED-STALE: `reviewed` does not exist yet", file=sys.stderr)
        return 0
    findings = read_findings(repo, order)
    for line in blocked_unfixed(findings, order):
        print(line, file=sys.stderr)
    target = review_clean_target(order, reviewed, remote_marker("review-clean"), findings)
    if target is None:
        print("REVIEW-CLEAN-PUSH-SKIPPED-STALE: no blocking-free commit ahead of the marker", file=sys.stderr)
        return 0
    return log(push_marker("review-clean", target))


def cmd_advance_clean_green(release_prep: bool) -> int:
    repo = repo_slug()
    order = order_of_main()
    review_clean = remote_marker("review-clean")
    if review_clean is None:
        print("CLEAN-GREEN-PUSH-SKIPPED-STALE: `review-clean` does not exist yet", file=sys.stderr)
        return 0
    evidence = answer("local_full_suite_evidence_tracker")
    results = evidence_results(gh_json(f"repos/{repo}/issues/{evidence}/comments?per_page=100", paginate=True))
    passed = {s for s, r in results.items() if r == "pass"}
    patterns = read_allowlist(Path(__file__).resolve().parent / "clean_green_allowlist.txt")
    index = {sha: i for i, sha in enumerate(order)}
    base = max((s for s in passed if s in index and index[s] < index.get(review_clean, -1)), key=index.get, default=None)
    carry_diff = None
    if release_prep and base is not None and review_clean not in results:
        carry_diff = changed_files(base, review_clean)
    chosen = clean_green_target(order, review_clean, remote_marker("clean-green"), passed, carry_diff, patterns)
    if chosen is None:
        print("CLEAN-GREEN-PUSH-SKIPPED-STALE: no passed commit ahead of the marker", file=sys.stderr)
        return 0
    sha, carried_from = chosen
    outcome = push_marker("clean-green", sha)
    if carried_from is None or outcome[1] != 0 or not outcome[0].split(" ")[0].endswith("PUSH-OK"):
        return log(outcome)
    files = changed_files(carried_from, sha)
    body = f"<!-- clean-green-carried sha={sha} from={carried_from} -->\nclean-green carried from `{carried_from}`; changed:\n" + "\n".join(
        f"- {path}" for path in files
    )
    posted = subprocess.run(
        ["gh", "api", "--silent", f"repos/{repo}/issues/{evidence}/comments", "-f", f"body={body}"],
        capture_output=True, text=True, timeout=GIT_TIMEOUT,
    )
    if posted.returncode != 0:
        print(f"CLEAN-GREEN-CARRY-RECORD-FAILED {sha}: {posted.stderr.strip()}", file=sys.stderr)
        return 2
    return log(outcome)


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 3 and argv[0] == "push":
            return log(push_marker(argv[1], argv[2]))
        if argv == ["window"]:
            return cmd_window()
        if argv == ["lag"]:
            return cmd_lag()
        if argv == ["suite-target"]:
            return cmd_suite_target()
        if argv == ["screenshots-current"]:
            return cmd_screenshots_current()
        if len(argv) == 3 and argv[0] == "screenshots-current" and argv[1] == "--commit" and re.fullmatch(r"[0-9a-f]{40}", argv[2]):
            return cmd_screenshots_current(argv[2])
        if argv == ["advance-review-clean"]:
            return cmd_advance_review_clean()
        if len(argv) == 10 and argv[0] == "record-fix-by-owner" and argv[1].isdigit():
            rest = argv[2:]
            flags = {rest[i]: rest[i + 1] for i in range(0, len(rest), 2)}
            if set(flags) == {"--card", "--choice", "--date", "--reason"}:
                return record_fix_by_owner(repo_slug(), int(argv[1]), flags["--card"], flags["--choice"], flags["--date"], flags["--reason"])
        if len(argv) == 4 and argv[0] == "record-decided-via" and argv[1].isdigit() and argv[2] == "--via":
            parts = argv[3].split(",")
            if parts and all(part.strip().isdigit() for part in parts):
                return record_decided_via(repo_slug(), int(argv[1]), [int(part) for part in parts])
        if argv == ["close-covered-passes"]:
            return cmd_close_covered_passes()
        if argv in (["advance-clean-green"], ["advance-clean-green", "--release-prep"]):
            return cmd_advance_clean_green(len(argv) == 2)
    except (RuntimeError, ValueError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"markers: {exc}", file=sys.stderr)
        return 2
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
