#!/usr/bin/env python3
"""Create this project's triage labels and standing trackers on GitHub, once.

Run by `copier copy --trust` after generation, or by hand at any time:

    GITHUB_TOKEN=<token> python3 scripts/bootstrap.py [--dry-run]

Idempotent: existing labels are updated in place, existing trackers are found by
exact title and reused, and tracker numbers already recorded in
`.copier-answers.yml` are verified rather than recreated.

In a companion repository (`forge-values.yml` says `role: 'companion'`) the repository comes from that file, the tracker
numbers are read from and written to its `*_ref` keys as `#<n>`, and `.copier-answers.yml` is never touched;
`--from-copier` and `--refresh-manifest` do not apply there.

Under `--from-copier` it also writes `forge-manifest.json` (upstream's render at `_commit`, the record
`check_forge_overrides_log.py` judges edits against) from a fresh `--skip-tasks` render, whatever
the token; any failure there is a printed warning with the manual remedy, never a non-zero exit.
Every run that reaches the project (not `--dry-run`) also appends what it printed, warnings included, to
`docs/bootstrap-report.md`, so the record survives a session that never showed the owner the output.
`--refresh-manifest` rewrites that manifest from a render of the current answers: run it after the
`copier recopy` that fills in the tracker numbers, whose renders differ from the first manifest's.

Security (threat: elevation of privilege): the token should be a fine-grained
personal access token limited to this one repository, with only Issues
read/write (and the Metadata read GitHub always adds). By default the script
refuses a classic or OAuth token, a fine-grained token that can see another
repository (public or private), an app installation token that can reach any
other repository, and any token that can read this repository's contents, its
Actions permissions settings, or its Actions secrets -- Issues-only access
never needs Contents, Administration or Secrets access, and those are the
three permission classes probed to tell them apart (Workflows access is not
probed on its own: GitHub never grants it without Contents, so the Contents
probe already catches it). A probe can also come back inconclusive rather
than clean: the Contents probe can't tell excess access from an empty
repository (which 404s on this endpoint regardless of permission) or from a
public repository (whose contents GitHub serves to any token); an
inconclusive probe is reported as a warning, never silently read as "no
excess". Pass --allow-broad-token to run anyway with a warning instead of a
refusal, for the rare case a narrower token genuinely cannot be issued (for
example, a CI identity that already has broader repository access for other
reasons). The script itself only reads the repository and reads or writes
labels and issues; it never touches code, settings, secrets or other
repositories.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forge_values  # noqa: E402
from _git_subprocess import clean_git_env, looks_like_flag  # noqa: E402

API = "https://api.github.com"
ANSWERS = Path(".copier-answers.yml")
VALUES = Path(forge_values.VALUES_FILE)
MANIFEST = Path("forge-manifest.json")
REPORT = Path("docs/bootstrap-report.md")
RENDER_TIMEOUT = 600

LABELS = {
    "needs-triage": ("d4c5f9", "Waiting for triage"),
    "needs-info": ("fbca04", "Waiting on the reporter for more information"),
    "needs-grilling": ("e99695", "Accepted as real work, but needs a grilling session first"),
    "ready-for-structure": ("0e8a16", "Specified; needs a design-exit pass before building"),
    "ready-for-feature-design": ("fef2c0", "Feature tracker: stage 2 grilling done, stage 3 design not started"),
    "ready-for-build": ("2cbe4e", "Specified and structure decided; ready to build"),
    "ready-for-human": ("1d76db", "Needs human implementation"),
    "wontfix": ("ffffff", "Will not be actioned"),
    "needs-decision": ("b60205", "Blocked until the owner decides an open question"),
    "bug": ("d73a4a", "Something is broken"),
    "enhancement": ("a2eeef", "New feature or improvement"),
    "epic": ("3e4b9e", "Parent issue whose sub-issues are the work"),
    "queued": ("c2e0c6", "Accepted by the coordinator, not yet started"),
    "in-flight": ("5319e7", "A build thread is working on it"),
    "main-health": ("006b75", "Work for the Main Health thread, not a build thread"),
    "release:user": ("bfdadc", "Release notes: a user would notice it"),
    "release:integrator": ("bfd4f2", "Release notes: an integrator or operator must know"),
    "release:internal": ("ededed", "Release notes: nobody outside the repo would notice"),
    "breaking": ("e11d21", "Integrators must act on upgrade"),
    "hanging": ("cccccc", "Agreed gap deliberately deferred to a later point (owner only)"),
    "deferred-accepted-risk": ("bfbfbf", "Known risk the owner decided to accept, not fix (owner only)"),
    "future": ("c5def5", "Owner-deferred idea awaiting a scoping pass"),
    "deferred-arch-finding": ("f9d0c4", "Review-pass finding parked on priority"),
    "post-merge-finding": ("fbca04", "Filed by a post-merge review run; blocks review-clean until fixed"),
}

STANDING = "This is a standing tracker: it keeps accepting sub-issues and is never closed, whatever its completion reads."
TRACKERS = {
    "post_merge_review_tracker": ("Post-merge review tracker", (
        "Holds the post-merge review's run log, one archive comment per run; the watermark is the `reviewed` marker branch, "
        "and findings are issues labelled `post-merge-finding`. The procedure is "
        "`.agents/skills/post-merge-review/SKILL.md`.\n\n" + STANDING + "\n\n"
        "## Run log\n\n"
        "| Run | Window (merged) | PRs checked | Must | Should | Findings | Archive |\n|---|---|---|---|---|---|---|\n")),
    "deferred_ideas_epic": ("Deferred ideas", (
        "Collects `future` ideas the owner raised and deferred. Starting the feature pipeline on one detaches it "
        "from this epic and removes `future` (`docs/agents/triage-labels.md`, \"Parking labels\").\n\n" + STANDING)),
    "hanging_epic": ("Hanging items", (
        "Collects `hanging` items (gaps deliberately deferred to a later point) and `deferred-accepted-risk` items "
        "(risks the owner decided to accept), each with the owner's recorded words and a `Revisit: YYYY-MM-DD` line "
        "where one applies. Revisit cadence: set by the owner.\n\n" + STANDING)),
    "arch_findings_epic": ("Deferred architecture findings", (
        "Collects `deferred-arch-finding` items from stage 8 architecture passes and post-merge review runs: "
        "review-sourced findings parked on priority, not owner ideas.\n\n" + STANDING)),
    "local_full_suite_evidence_tracker": ("Local full-suite evidence", (
        "Holds the local full-suite stand-in's evidence. Each full run with its publish switch on "
        "posts one comment here carrying a `<!-- local-full-suite-evidence sha=... finished=... aggregate=... -->` "
        "marker plus a per-step table; the newest such comment is the current status. This is the run's canonical "
        "evidence (SDLC-099) in every environment, including ones whose GitHub proxy refuses commit-status writes; "
        "a best-effort commit status is posted alongside it where that write is allowed. The procedure is "
        "`.agents/skills/watch-main-ci/SKILL.md`, Routine 2.\n\n" + STANDING)),
}

# The forge-values.yml key that holds each tracker's number in a companion repository.
REF_KEYS = {
    "post_merge_review_tracker": "pmr_ref",
    "deferred_ideas_epic": "ideas_ref",
    "hanging_epic": "hanging_ref",
    "arch_findings_epic": "arch_ref",
    "local_full_suite_evidence_tracker": "lfs_ref",
}


class GitHub:
    def __init__(self, token: str | None, repo: str, dry_run: bool) -> None:
        self.token, self.repo, self.dry_run = token, repo, dry_run

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[object, dict]:
        if self.dry_run and method != "GET":
            print(f"  [dry-run] {method} {path} {json.dumps(body) if body else ''}")
            return {"number": 0}, {}
        req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read() or b"null"), dict(resp.headers)

    def paged(self, path: str) -> list:
        items, page = [], 1
        while True:
            sep = "&" if "?" in path else "?"
            batch, _ = self.call("GET", f"{path}{sep}per_page=100&page={page}")
            items += batch
            if len(batch) < 100:
                return items
            page += 1


def parse_answers(text: str) -> dict[str, str]:
    """Parses a `.copier-answers.yml` file's own line shape (`key: value`,
    optionally quoted) without a YAML library, so every reader of a pin
    agrees on how one is read."""
    answers = {}
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z_]\w*):\s*(.*)$", line)
        if m:
            answers[m.group(1)] = m.group(2).strip().strip("'\"")
    return answers


def read_answers() -> dict[str, str]:
    return parse_answers(ANSWERS.read_text())


def write_answer(key: str, value: str, path: Path | None = None) -> None:
    path = path or ANSWERS
    text = path.read_text()
    line = f"{key}: '{value}'"
    pattern = re.compile(rf"^{key}:.*$", re.M)
    text = pattern.sub(line, text) if pattern.search(text) else text.rstrip("\n") + f"\n{line}\n"
    path.write_text(text)


class Refused(Exception):
    """Bootstrap must stop without creating anything (a too-broad token).

    Raised instead of calling sys.exit directly so main() can choose how to
    surface it: a non-zero exit for a human running the script by hand, or a
    printed warning and a clean exit when running as the Copier task, where a
    non-zero exit makes Copier delete the whole generated project (issue
    reported against this script: a refused token looked identical, from
    Copier's point of view, to the render itself having failed).
    """


def _http_error_message(err: urllib.error.HTTPError) -> str:
    """Best-effort message text from an HTTPError's JSON body; "" if it can't be read.

    A real urlopen() HTTPError carries the response body as its file object; tests
    construct one with no body (fp=None) for the common no-detail cases, so a read
    failure here is expected, not a bug to surface.
    """
    try:
        raw = err.read()
    except Exception:
        return ""
    if not raw:
        return ""
    try:
        return json.loads(raw).get("message", "")
    except (json.JSONDecodeError, AttributeError):
        return ""


def _excess_permissions(gh: GitHub, repo_is_public: bool) -> tuple[list[str], list[str]]:
    """Permission classes beyond Issues this token can reach: (excess, inconclusive).

    check_token's repository-reach checks say nothing about what the token can *do* on this one
    repository: a fine-grained token limited to this repository alone still passes them even when
    it also carries Contents, Administration or Secrets access. Each class is probed with one
    endpoint only that broader permission can read; Workflows is not probed on its own, since
    GitHub never grants it without Contents, which the Contents probe already catches.
    """
    excess: list[str] = []
    inconclusive: list[str] = []

    # Contents: GitHub serves a public repository's contents to any token regardless of
    # permission, so on a public repo this probe can't tell excess access from the
    # repository's own public readability.
    if repo_is_public:
        inconclusive.append("Contents (repository is public, so this can't be checked)")
    else:
        try:
            gh.call("GET", f"/repos/{gh.repo}/contents/")
            excess.append("Contents")
        except urllib.error.HTTPError as err:
            if err.code == 404 and "empty" in _http_error_message(err).lower():
                # An empty repository 404s on this probe regardless of permission, so it
                # can't tell a genuinely narrow token from one with real Contents access
                # the repo has no files to exercise yet -- the common case at the point
                # bootstrap actually calls this (repo creation time).
                inconclusive.append("Contents (repository is empty, so this can't be checked yet)")
            elif err.code not in (403, 404):
                excess.append("Contents")

    # Administration: reading the repository's Actions permissions settings needs
    # Administration: read, which Issues-only access never has, and the answer doesn't
    # depend on the repository having any content.
    try:
        gh.call("GET", f"/repos/{gh.repo}/actions/permissions")
        excess.append("Administration")
    except urllib.error.HTTPError as err:
        if err.code not in (403, 404):
            excess.append("Administration")

    # Secrets: listing (not reading the values of) the repository's Actions secrets
    # needs Secrets: read, which Issues-only access never has.
    try:
        gh.call("GET", f"/repos/{gh.repo}/actions/secrets")
        excess.append("Secrets")
    except urllib.error.HTTPError as err:
        if err.code not in (403, 404):
            excess.append("Secrets")

    return excess, inconclusive


def check_token(gh: GitHub, allow_broad: bool) -> None:
    """Refuse (or, with allow_broad, warn about) a token broader than Issues on this one repository.

    See the module docstring for the threat this guards against. allow_broad is the
    explicit, one-off opt-out for a token that cannot be narrowed further; the default
    stays a refusal so a broad token is never used by accident.
    """
    problems: list[str] = []
    token = gh.token or ""
    if not token.startswith(("github_pat_", "ghs_")):
        problems.append("this is not a fine-grained token limited to this repository (Issues: read and write only)")
    else:
        repo_info, headers = gh.call("GET", f"/repos/{gh.repo}")
        if any(k.lower() == "x-oauth-scopes" and v for k, v in headers.items()):
            problems.append("this token carries classic OAuth scopes; create a fine-grained token instead")
        if token.startswith("github_pat_"):
            # Any other repository counts, public ones included: "All repositories" access lets
            # the token write to every public repository the account owns, not just read them.
            visible = gh.paged("/user/repos")
            others = [r["full_name"] for r in visible if r["full_name"].lower() != gh.repo.lower()]
            if others:
                problems.append("this token can see other repositories; limit it to this repository only")
        else:
            # An installation token acts on every repository its installation covers, public ones included.
            reach, _ = gh.call("GET", "/installation/repositories?per_page=1")
            if reach.get("total_count", 0) > 1:
                problems.append("this app installation token can reach other repositories; limit the installation to this repository only")
        # Reach is only half the check: a token scoped to this repository alone can still carry
        # Contents, Administration or Secrets access that Issues-only access never needs.
        excess, inconclusive = _excess_permissions(gh, repo_is_public=not repo_info.get("private", True))
        if excess:
            problems.append(
                "this token can access " + ", ".join(excess) + ", which Issues-only access does not need; "
                "narrow its permissions to Issues (read and write) only"
            )
        if inconclusive:
            print("Warning: could not rule out excess permissions on " + "; ".join(inconclusive) + ".")
    if not problems:
        return
    message = "; ".join(problems) + "."
    if allow_broad:
        print(f"Warning: {message} Proceeding because --allow-broad-token was passed.")
    else:
        raise Refused(f"Refusing: {message} Pass --allow-broad-token to proceed anyway, or use a narrower token.")


def ensure_labels(gh: GitHub) -> None:
    existing = {lab["name"]: lab for lab in gh.paged(f"/repos/{gh.repo}/labels")} if gh.token else {}
    for name, (color, desc) in LABELS.items():
        current = existing.get(name)
        if current is None:
            gh.call("POST", f"/repos/{gh.repo}/labels", {"name": name, "color": color, "description": desc})
            print(f"  created label {name}")
        elif current.get("color") != color or (current.get("description") or "") != desc:
            gh.call("PATCH", f"/repos/{gh.repo}/labels/{name.replace(':', '%3A')}", {"color": color, "description": desc})
            print(f"  updated label {name}")
        else:
            print(f"  label {name} already present")


def ensure_trackers(gh: GitHub, answers: dict[str, str]) -> dict[str, str]:
    issues = gh.paged(f"/repos/{gh.repo}/issues?state=all&labels=epic") if gh.token else []
    by_title = {i["title"]: i for i in issues if "pull_request" not in i}
    numbers = {}
    for key, (title, body) in TRACKERS.items():
        recorded = answers.get(key, "")
        found = by_title.get(title)
        if recorded and found and str(found["number"]) == recorded:
            print(f"  {title}: #{recorded} already recorded")
            numbers[key] = recorded
            continue
        if found:
            print(f"  {title}: found existing #{found['number']}")
            numbers[key] = str(found["number"])
            continue
        created, _ = gh.call("POST", f"/repos/{gh.repo}/issues", {"title": title, "body": body, "labels": ["epic"]})
        numbers[key] = str(created["number"])
        print(f"  {title}: created #{numbers[key]}")
    return numbers


# The one shipped workflow that runs on pull requests by design (its own header gives the cost reason), and the
# only trigger it may carry; any other trigger there is reported like one in any other workflow.
ALWAYS_ON_WORKFLOWS = {"review-gate-check.yml": frozenset({"pull_request"})}
EXCEPTION_NOTE = ", bar review-gate-check.yml on pull_request"
_ON_KEY_RE = re.compile(r"""(['"]?)on\1\s*:\s*(.*)""")


def _event_names(text: str) -> set[str]:
    """Event names in a bare scalar, a flow list (`[push, pull_request]`) or a flow map (`{push: {branches: [main]}}`)."""
    text = text.strip()
    if text[:1] in "[{":
        text = text[1:-1]
    pieces, depth, piece = [], 0, ""
    for char in text:
        depth += char in "[{"
        depth -= char in "]}"
        if char == "," and depth == 0:
            pieces.append(piece)
            piece = ""
        else:
            piece += char
    pieces.append(piece)
    return {name for name in (p.split(":", 1)[0].strip().strip("'\"") for p in pieces) if name}


def workflow_triggers(text: str) -> set[str]:
    """The event names a workflow's top-level `on:` lists, in scalar, flow-list, flow-map, block-list or block-map form."""
    lines = [re.sub(r"(^|\s)#.*", "", line).rstrip() for line in text.splitlines()]
    for index, line in enumerate(lines):
        match = _ON_KEY_RE.fullmatch(line)
        if not match:
            continue
        inline = match.group(2).strip()
        if inline[:1] in ("[", "{"):
            # A flow list or map may run over several lines: read on until its brackets balance.
            for more in lines[index + 1 :]:
                if sum((c in "[{") - (c in "]}") for c in inline) <= 0:
                    break
                inline += " " + more.strip()
        if inline:
            return _event_names(inline)
        events, child_indent = set(), None
        for child in lines[index + 1 :]:
            if not child.strip():
                continue
            indent = len(child) - len(child.lstrip())
            if indent == 0 and not child.startswith("-"):
                break
            child_indent = indent if child_indent is None else child_indent
            if indent != child_indent:
                continue
            item = child.strip()
            events |= _event_names(item[1:] if item.startswith("-") else item.split(":", 1)[0])
        return events
    return set()


def manual_dispatch_only() -> list[str]:
    """Workflow files with a trigger other than workflow_dispatch, bar the one ALWAYS_ON_WORKFLOWS names for its file."""
    offenders = []
    for wf in sorted(Path(".github/workflows").glob("*.y*ml")):
        extra = workflow_triggers(wf.read_text()) - {"workflow_dispatch"} - ALWAYS_ON_WORKFLOWS.get(wf.name, frozenset())
        if extra:
            offenders.append(str(wf))
    return offenders


def print_checklist(repo: str, numbers: dict[str, str], dry_run: bool, companion: bool = False) -> None:
    # scripts/project_init_checklist.md is the one copy of the manual steps;
    # this reports only what this run actually did, which that static file can't know.
    mark = "[dry-run]" if dry_run else "[x]"
    offenders = manual_dispatch_only()
    print("\nWhat this run did:")
    print(f"  {mark} triage labels created or confirmed ({len(LABELS)})")
    for key, (title, _) in TRACKERS.items():
        print(f"  {mark} {title}: #{numbers.get(key, '?')} recorded in {VALUES if companion else ANSWERS}")
    print(f"  {'[ ]' if offenders else '[x]'} every workflow is manual-dispatch only{EXCEPTION_NOTE}" + (f": fix {', '.join(offenders)}" if offenders else ""))
    if not companion:
        print("  [ ] re-render with the tracker numbers: copier recopy --trust --skip-tasks --defaults --overwrite")
        print("  [ ] then refresh the overrides manifest: python3 scripts/bootstrap.py --refresh-manifest")
    print("\nFor the manual steps this script has no permission to do (repository settings,")
    print(f"harness follow-ups, stage 0), see scripts/project_init_checklist.md; this run is saved in {REPORT}.")


# A scheme, a Copier shortcut (`gh:`), `user@host:` or an absolute or home path; anything else is a
# relative local path.
_NOT_RELATIVE_SRC_RE = re.compile(r"^(/|~|[A-Za-z][\w+.-]*:|[\w.-]+@[\w.-]+:)")


def is_relative_src(src: str) -> bool:
    return not _NOT_RELATIVE_SRC_RE.match(src)


def write_initial_manifest(run=subprocess.run, overwrite: bool = False) -> bool:
    """Under `--from-copier` (or `--refresh-manifest`), write `forge-manifest.json` from a fresh `--skip-tasks` render of the
    same ref into a temporary directory (the generated tree may hold a retrofit target's own files,
    so it is never hashed). Overwrites a manifest only when `overwrite`. Any failure prints the manual
    remedy and returns False: a non-zero exit would make Copier delete the project, and the
    overrides-log hook already fails closed on a missing manifest."""
    if MANIFEST.exists() and not overwrite:
        return True
    answers = read_answers()
    commit, src = answers.get("_commit"), answers.get("_src_path")
    remedy = (
        "render the same ref with `copier copy --trust --defaults --skip-tasks --vcs-ref <_commit> "
        "--data-file .copier-answers.yml <_src_path> <dir>`, run `python3 scripts/check_forge_overrides_log.py "
        "build <dir>`, and commit forge-manifest.json"
    )
    if not commit or not src or looks_like_flag(commit) or looks_like_flag(src):
        print(f"Skipping forge-manifest.json: no usable _commit/_src_path in {ANSWERS}. To write it: {remedy}.")
        return False
    if is_relative_src(src):
        # The nested render runs from the new project, so a relative path would name a different
        # directory from the one the user trusted with --trust.
        print(f"Skipping forge-manifest.json: _src_path {src!r} is relative, and would resolve against this project. To write it: make it absolute in {ANSWERS}, then run `python3 scripts/bootstrap.py --refresh-manifest`.")
        return False
    env = clean_git_env()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            steps = (
                ["copier", "copy", "--trust", "--defaults", "--skip-tasks", "--vcs-ref", commit, "--data-file", str(ANSWERS), src, tmp],
                [sys.executable, "scripts/check_forge_overrides_log.py", "build", tmp],
            )
            for argv in steps:
                done = run(argv, capture_output=True, text=True, timeout=RENDER_TIMEOUT, env=env)
                if done.returncode != 0:
                    lines = (done.stderr or done.stdout).strip().splitlines()
                    raise OSError(lines[-1] if lines else argv[0])
    except (OSError, subprocess.SubprocessError) as err:
        print(f"Could not write forge-manifest.json ({err}). To write it: {remedy}.")
        return False
    print(f"Wrote {MANIFEST} from a fresh render of {commit}.")
    return True


def _target(args: argparse.Namespace) -> tuple[bool, str, dict[str, str]] | int:
    """The (companion, repo, recorded tracker numbers) this run works on, or the exit code when the run ends here."""
    try:
        companion = forge_values.role(VALUES.parent) == "companion"
    except ValueError as err:
        if args.from_copier:
            print(f"Skipping bootstrap: {err}")
            return 0
        sys.exit(str(err))
    if not companion:
        if not ANSWERS.exists():
            sys.exit(f"{ANSWERS} not found: run this from the generated project's root.")
        if args.refresh_manifest:
            return 0 if write_initial_manifest(overwrite=True) else 1
        if args.from_copier and not args.dry_run:
            write_initial_manifest()
        answers = read_answers()
        return False, args.repo or f"{answers.get('repo_owner')}/{answers.get('repo_name')}", answers
    if args.from_copier or args.refresh_manifest:
        sys.exit("--from-copier and --refresh-manifest do not apply in a companion repository: it has no copier answers or manifest.")
    values = forge_values.read_values(VALUES.parent, required=True)
    repo = args.repo or f"{values.get('repo_owner')}/{values.get('repo_name')}"
    if problem := forge_values.repo_ref_problem(repo):
        sys.exit(f"repository {repo!r}: {problem}")
    return True, repo, {key: values.get(ref, "").removeprefix("#") for key, ref in REF_KEYS.items()}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="show what would change; write nothing")
    parser.add_argument("--repo", help="owner/name; defaults to the answers file's repo_owner/repo_name")
    parser.add_argument(
        "--allow-broad-token",
        action="store_true",
        help="warn instead of refusing a too-broad GITHUB_TOKEN; off by default (see module docstring)",
    )
    parser.add_argument(
        "--from-copier",
        action="store_true",
        help=(
            "running as Copier's own post-copy task: print a refused token or a GitHub API "
            "error (for example a 404 because the repository does not exist yet) as a warning "
            "and exit 0, instead of exiting non-zero and making Copier delete the new project"
        ),
    )
    parser.add_argument(
        "--refresh-manifest",
        action="store_true",
        help="rewrite forge-manifest.json from a render of the current answers, then stop (after the recopy that records tracker numbers)",
    )
    return parser


def _run(args: argparse.Namespace) -> int:
    target = _target(args)
    if isinstance(target, int):
        return target
    companion, repo, answers = target
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    if not token and not args.dry_run:
        print("GITHUB_TOKEN is not set, so nothing was created on GitHub.")
        print("Create the repository, then run: GITHUB_TOKEN=<fine-grained token> python3 scripts/bootstrap.py")
        print_checklist(repo, {k: answers.get(k) or "?" for k in TRACKERS}, dry_run=True, companion=companion)
        return 0
    gh = GitHub(token, repo, args.dry_run)
    try:
        if not (token.isascii() and token.isprintable() and " " not in token):
            # An inner CR or newline makes http.client raise an error quoting the token, so refuse first and never quote it.
            raise Refused("GITHUB_TOKEN contains a space, control or non-ASCII character; copy the token again without them.")
        if token:
            check_token(gh, args.allow_broad_token)
        print(f"Labels on {repo}:")
        ensure_labels(gh)
        print("Standing trackers:")
        numbers = ensure_trackers(gh, answers)
    except (Refused, urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as err:
        # HTTPError is a URLError subclass, so it's checked first; the other branches
        # cover a request that never got a response, and one that wasn't valid JSON.
        if isinstance(err, urllib.error.HTTPError):
            hint = " (does the repository exist, and can the token see it?)" if err.code in (401, 403, 404) else ""
            message = f"GitHub API error {err.code} on {err.url}{hint}"
        elif isinstance(err, urllib.error.URLError):
            message = f"network error reaching {API}: {err.reason}"
        elif isinstance(err, (TimeoutError, OSError)):
            message = f"network error reaching {API}: {err}"
        elif isinstance(err, json.JSONDecodeError):
            message = f"GitHub API returned a response {API} couldn't parse as JSON: {err}"
        else:
            message = str(err)
        if args.from_copier:
            print(f"{message}\nSkipping bootstrap's GitHub steps; rerun later with: GITHUB_TOKEN=<token> python3 scripts/bootstrap.py")
            return 0
        sys.exit(message)
    if not args.dry_run:
        for key, number in numbers.items():
            if companion:
                write_answer(REF_KEYS[key], f"#{number}", VALUES)
            else:
                write_answer(key, number)
    print_checklist(repo, numbers, args.dry_run, companion)
    return 0


class _Tee(io.TextIOBase):
    """Writes to the real stream and keeps a copy, so the run report holds exactly what was printed."""

    def __init__(self, real, copy: io.StringIO) -> None:
        self._real, self._copy = real, copy

    def write(self, text: str) -> int:
        self._real.write(text)
        return self._copy.write(text)

    def flush(self) -> None:
        self._real.flush()


REPORT_HEADING = (
    "# Bootstrap run report\n\n"
    "Each run of `scripts/bootstrap.py` appends a section below: what it printed, warnings included.\n"
    "The steps it cannot do are listed in `scripts/project_init_checklist.md`.\n"
)


def save_report(output: str, code: int, note: str) -> None:
    """Append one dated section to REPORT, the token value redacted. A failed write is a warning and never changes the exit code (a
    non-zero exit under `--from-copier` makes Copier delete the project)."""
    raw = os.environ.get("GITHUB_TOKEN") or ""
    flags = " ".join(sys.argv[1:]) or "no flags"
    when = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    section = f"\n## {when} \u2014 bootstrap.py {flags}\n\nExit: {code}\n\n````text\n{output}{note}````\n"
    # The stripped value (which any raw occurrence contains) and the repr-escaped form an exception message quotes.
    for form in sorted({repr(raw)[1:-1], raw.strip()} if raw.strip() else (), key=len, reverse=True):
        section = section.replace(form, "<redacted>")
    try:
        fresh = not REPORT.exists()
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        with REPORT.open("a", encoding="utf-8", errors="backslashreplace") as report:
            report.write((REPORT_HEADING if fresh else "") + section)
    except OSError as err:
        print(f"Could not save this run's report to {REPORT} ({err}); the output above is the only record.")
        return
    print(f"Saved this run's report to {REPORT}; commit it.")


def main() -> int:
    args = _parser().parse_args()
    captured, code, note = io.StringIO(), 0, ""
    try:
        with contextlib.redirect_stdout(_Tee(sys.stdout, captured)):
            code = _run(args)
        return code
    except SystemExit as err:
        code = err.code if isinstance(err.code, int) else 0 if err.code is None else 1
        note = f"{err.code}\n" if isinstance(err.code, str) else ""
        raise
    except BaseException as err:  # an interrupt is no SystemExit
        code = 130 if isinstance(err, KeyboardInterrupt) else 1
        note = f"{type(err).__name__}: {err}\n"
        raise
    finally:
        if not args.dry_run and (ANSWERS.exists() or VALUES.exists()):
            save_report(captured.getvalue(), code, note)


if __name__ == "__main__":
    sys.exit(main())
