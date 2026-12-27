#!/usr/bin/env python3
"""List, link and detach the sub-issues of a parent that may continue in a linked parent near GitHub's sub-issue cap.

Usage: python3 scripts/standing_parent.py <subcommand> [args]
  chain <n>                       the parent and its continuations, oldest first, one number per line
  children <n> [--state open|closed|all]
                                  every member across the chain as JSON lines {number,title,state,labels,created_at,closed_at}
  link <n> <child>                make <child> a sub-issue of the chain's tail, opening a continuation first when the tail is nearly full
  detach <n> <child>              remove <child> from whichever link of the chain holds it; exit 2 when none does

A continuation is discovered, never stored: a sub-issue of the full parent that carries the `epic`
label and whose first non-blank body line is `Continuation of #<parent>`. The `epic` label and the
marker naming the immediate parent are both required, so an ordinary ticket quoting the line is
not followed. The continuation links themselves are not members; the parent's other sub-issues are.

Exit codes: 0 done or nothing to do; 2 usage, `gh` failure, a loop or fork in the chain, or a tail
already at the cap with no continuation.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bootstrap import STANDING  # noqa: E402
from markers import repo_slug  # noqa: E402

# GitHub allows 100 sub-issues per parent; a link takes one slot, so the writer continues at CAP - 1.
CAP = 100
GH_TIMEOUT = 120
MARKER_RE = re.compile(r"^Continuation of #(\d+)\b")
TITLE_SUFFIX_RE = re.compile(r" \(\d+\)$")
Sub = dict


def continuation_parent(body: str | None) -> int | None:
    """The parent a body's first non-blank line names, else None."""
    for line in (body or "").splitlines():
        if line.strip():
            match = MARKER_RE.match(line.strip())
            return int(match.group(1)) if match else None
    return None


def labels_of(issue: Sub) -> list[str]:
    return [label["name"] if isinstance(label, dict) else label for label in issue.get("labels", [])]


def next_link(parent: int, subs: list[Sub]) -> int | None:
    """The one `epic` sub-issue whose marker names `parent`; two raise, since the chain would fork."""
    found = [s["number"] for s in subs if "epic" in labels_of(s) and continuation_parent(s.get("body")) == parent]
    if len(found) > 1:
        raise RuntimeError(f"#{parent} has more than one continuation: {sorted(found)}")
    return found[0] if found else None


def resolve_chain(start: int, fetch_subs: Callable[[int], list[Sub]]) -> list[int]:
    """The chain from `start` to its tail; a loop raises."""
    chain = [start]
    while (nxt := next_link(chain[-1], fetch_subs(chain[-1]))) is not None:
        if nxt in chain:
            raise RuntimeError(f"continuation loop at #{nxt}: {chain + [nxt]}")
        chain.append(nxt)
    return chain


def members(chain: list[int], subs_by_parent: dict[int, list[Sub]], state: str = "all") -> list[Sub]:
    """Every sub-issue held across the chain, minus the links themselves, deduplicated, filtered by state."""
    links, seen, out = set(chain[1:]), set(), []
    for parent in chain:
        for sub in subs_by_parent[parent]:
            if sub["number"] in links or sub["number"] in seen:
                continue
            seen.add(sub["number"])
            if state == "all" or sub.get("state") == state:
                out.append(sub)
    return out


def needs_continuation(total: int) -> bool:
    return total >= CAP - 1


def continuation_title(original_title: str, k: int) -> str:
    return f"{TITLE_SUFFIX_RE.sub('', original_title)} ({k})"


def continuation_body(original: int, standing_sentence: str | None) -> str:
    """The marker line, a pointer to the original, and the original's standing sentence when it has one."""
    lines = [f"Continuation of #{original}", "", f"Same purpose and rules as #{original}; see it for the full text."]
    return "\n".join(lines + (["", standing_sentence] if standing_sentence else [])) + "\n"


def gh(*args: str):
    result = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=GH_TIMEOUT)
    if result.returncode != 0:
        raise RuntimeError(f"gh api {' '.join(args)}: {result.stderr.strip()}")
    return json.loads(result.stdout) if result.stdout.strip() else None


def fetch_subs(slug: str, parent: int) -> list[Sub]:
    pages = gh("--paginate", "--slurp", f"repos/{slug}/issues/{parent}/sub_issues?per_page=100")
    return [item for page in pages for item in page]


def standing_sentence(body: str | None) -> str | None:
    return STANDING if STANDING in (body or "") else None


def open_continuation(slug: str, chain: list[int]) -> int:
    original, tail = gh(f"repos/{slug}/issues/{chain[0]}"), gh(f"repos/{slug}/issues/{chain[-1]}")
    args = ["-X", "POST", f"repos/{slug}/issues", "-f", f"title={continuation_title(original['title'], len(chain) + 1)}",
            "-f", f"body={continuation_body(chain[0], standing_sentence(original.get('body')))}"]
    for name in labels_of(tail):
        args += ["-f", f"labels[]={name}"]
    created = gh(*args)
    gh("-X", "POST", f"repos/{slug}/issues/{chain[-1]}/sub_issues", "-F", f"sub_issue_id={created['id']}")
    return created["number"]


def load(slug: str, start: int) -> tuple[list[int], dict[int, list[Sub]]]:
    cache: dict[int, list[Sub]] = {}

    def fetch(n: int) -> list[Sub]:
        cache[n] = fetch_subs(slug, n)
        return cache[n]

    return resolve_chain(start, fetch), cache


def cmd_children(slug: str, start: int, state: str) -> int:
    chain, cache = load(slug, start)
    for sub in members(chain, cache, state):
        print(json.dumps({"number": sub["number"], "title": sub["title"], "state": sub["state"], "labels": labels_of(sub),
                          "created_at": sub.get("created_at"), "closed_at": sub.get("closed_at")}))
    return 0


def cmd_link(slug: str, start: int, child: int) -> int:
    chain, cache = load(slug, start)
    if any(s["number"] == child for s in members(chain, cache)):
        return 0
    if len(cache[chain[-1]]) >= CAP:
        raise RuntimeError(f"#{chain[-1]} holds {CAP} sub-issues and has no continuation")
    if needs_continuation(len(cache[chain[-1]])):
        chain.append(open_continuation(slug, chain))
    child_id = gh(f"repos/{slug}/issues/{child}")["id"]
    gh("-X", "POST", f"repos/{slug}/issues/{chain[-1]}/sub_issues", "-F", f"sub_issue_id={child_id}")
    return 0


def cmd_detach(slug: str, start: int, child: int) -> int:
    chain, cache = load(slug, start)
    holder = next((p for p in chain if any(s["number"] == child for s in cache[p])), None)
    if holder is None:
        raise RuntimeError(f"no link of the chain from #{start} holds #{child}")
    child_id = gh(f"repos/{slug}/issues/{child}")["id"]
    gh("-X", "DELETE", f"repos/{slug}/issues/{holder}/sub_issue", "-F", f"sub_issue_id={child_id}")
    return 0


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 2 and argv[0] == "chain" and argv[1].isdigit():
            print("\n".join(str(n) for n in load(repo_slug(), int(argv[1]))[0]))
            return 0
        if len(argv) in (2, 4) and argv[0] == "children" and argv[1].isdigit():
            state = argv[3] if len(argv) == 4 and argv[2] == "--state" else "open"
            if (len(argv) == 2 or argv[2] == "--state") and state in ("open", "closed", "all"):
                return cmd_children(repo_slug(), int(argv[1]), state)
        if len(argv) == 3 and argv[1].isdigit() and argv[2].isdigit() and argv[0] in ("link", "detach"):
            return (cmd_link if argv[0] == "link" else cmd_detach)(repo_slug(), int(argv[1]), int(argv[2]))
    except (RuntimeError, ValueError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"standing_parent: {exc}", file=sys.stderr)
        return 2
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
