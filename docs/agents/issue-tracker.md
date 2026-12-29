# Issue tracker: GitHub

Issues and specs for this repo live as GitHub issues on `forger88/TheForgeStaging`.
Use the `gh` CLI for all operations (or the hosting platform's MCP tools where `gh` has no working token).

Some agent harnesses refuse GitHub's GraphQL endpoint, which the `gh issue` and `gh pr` subcommands below use, so there those subcommands fail; use `gh api` REST routes or the MCP tools instead.
For example, `gh api repos/forger88/TheForgeStaging/issues/<number>` reads an issue, `.../issues/<number>/comments` its comments, `gh api --method POST repos/forger88/TheForgeStaging/issues -f title=... -F body=@<file>` creates one, `gh api --method POST repos/forger88/TheForgeStaging/issues/<number>/comments -F body=@<file>` comments on one, `gh api --method PATCH repos/forger88/TheForgeStaging/issues/<number> -f state=closed -f state_reason=completed` closes one, and `gh api "repos/forger88/TheForgeStaging/pulls?state=all"` lists PRs.

## Conventions

- **Create an issue**: `gh issue create --title "..." --body "..."`.
  Use a heredoc for multi-line bodies.
- **Read an issue**: `gh issue view <number> --comments`, filtering comments with `jq` and also fetching labels.
- **List issues**: `gh issue list --state open --json number,title,body,labels,comments --jq '[.[] | {number, title, body, labels: [.labels[].name], comments: [.comments[].body]}]'` with appropriate `--label` and `--state` filters.
- **Comment on an issue**: `gh issue comment <number> --body "..."`
- **Apply or remove labels**: `gh issue edit <number> --add-label "..."` / `--remove-label "..."`
- **Close**: `gh issue close <number> --comment "..."`, always with a reason (`--reason completed` or `--reason "not planned"`).
  Closing as not planned for a real finding or proposal also adds a `docs/decisions-log.md` entry in the same change (`.forge/decisions-log.md`).

Infer the repo from `git remote -v`; `gh` does this automatically when run inside a clone.

## Standing trackers

These issues are created once by `scripts/bootstrap.py` and are never closed, whatever their sub-issue or comment count reads (`.forge/tickets-and-branches.md`):

| Tracker | Issue | Holds |
|---|---|---|
| Post-merge review tracker | #60 | The run log: one archive comment per run (`.agents/skills/post-merge-review/SKILL.md`); the `reviewed` marker branch is the watermark |
| Deferred-ideas epic | #341 | `future` ideas the owner raised and deferred |
| Hanging epic | #342 | `hanging` (deliberately deferred gaps) and `deferred-accepted-risk` (owner-accepted risks) items |
| Architecture-findings epic | #343 | `deferred-arch-finding` items from review passes |
| Local full-suite evidence tracker | #344 | One comment per full local-suite run, each naming the commit it covered and the result of each check (`.agents/skills/watch-main-ci/SKILL.md`, Routine 2) |

## Sub-issues and blocking edges

- **Sub-issue**: link a child to its parent with `python3 scripts/standing_parent.py link <parent> <child>` (`<child>` is `N` or `owner/name#N`), which follows continuation parents (below) and resolves the child's database id itself.
  The underlying call is the sub-issues endpoint (`gh api --method POST repos/forger88/TheForgeStaging/issues/<parent>/sub_issues -F sub_issue_id=<child-db-id>`), where `<child-db-id>` is the child's numeric **database id** (`gh api repos/forger88/TheForgeStaging/issues/<n> --jq .id`), not its number.
- **Blocking**: use the platform's native issue dependencies (`gh api --method POST repos/forger88/TheForgeStaging/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`).
  `issue_dependencies_summary.blocked_by` reports open blockers only, which is the live gate.
  Where dependencies aren't available, fall back to a `Blocked by: #<n>, #<n>` line at the top of the child body.
  A ticket is unblocked when every blocker is closed.

## Continuation parents

GitHub holds at most 100 sub-issues under one parent, so a parent nearing the cap continues in a linked parent (`.forge/tickets-and-branches.md`).
A continuation is an `epic` sub-issue of the full parent whose first body line is `Continuation of #<parent>`.
It is titled `<original title> (<k>)`, counting the original as 1, carries the tail's labels, and its body names the original rather than copying it.
It is discovered from that line, never stored, so nothing else needs updating when one is opened.
Use `scripts/standing_parent.py` for every list, link and detach, always naming the original parent:

- `python3 scripts/standing_parent.py chain <n>` prints the parent and its continuations, oldest first.
- `python3 scripts/standing_parent.py children <n> [--state open|closed|all]` prints every member across the chain as JSON lines (`number`, `repo`, `title`, `state`, `labels`), where `repo` is the `owner/name` the member lives in, without the continuation links; the default state is `open`.
- `python3 scripts/standing_parent.py link <n> <child>`, where `<child>` is `N` for an issue of this repository or `owner/name#N` for one of another repository (the number after `#` has no leading zero), links the child into the chain's tail, opening a continuation first when the tail holds 99 sub-issues; it does nothing for a child already in the chain, matched on repository and number.
- `python3 scripts/standing_parent.py detach <n> <child>` removes the child (`N` or `owner/name#N`) from the link that holds it, and exits 2 when no link does.

The script exits 2 on a loop or fork in the chain, or a tail already at 100 with no continuation, and never guesses.
A tail that reached 100 with no continuation cannot open one, because the continuation is itself a sub-issue of the tail: detach one closed child with `detach`, then run `link` again, which opens the continuation at 99.
The standing trackers above continue the same way, and a continuation of one is never closed.

## Wayfinding operations

Used by `/wayfinder`.
The **map** is a single issue, and its **child** issues are the tickets.

- **Map**: a single issue labelled `wayfinder:map`, holding the Notes / Decisions-so-far / Fog body.
  `gh api --method POST repos/forger88/TheForgeStaging/issues -f title=... -f body=... -f 'labels[]=wayfinder:map'` creates the label on first use; `gh issue create --label wayfinder:map` fails until the label exists.
- **Child ticket**: an issue linked to the map as a sub-issue (see "Sub-issues and blocking edges").
  Where sub-issues aren't enabled, add the child to a task list in the map body and put `Part of #<map>` at the top of the child body.
  Labels: `wayfinder:<type>` (`research`, `prototype`, `grilling` or `task`).
  Once claimed, the ticket is assigned to the driving developer.
- **Blocking**: as in "Sub-issues and blocking edges": native issue dependencies, falling back to a `Blocked by:` line.
  A ticket is unblocked when every blocker is closed.
- **Frontier query**: list the map's open children in map order (`python3 scripts/standing_parent.py children <map>`, which follows continuation parents oldest link first, or the map body's task list), read each one's blockers and assignees (`gh api repos/forger88/TheForgeStaging/issues/<n> --jq '{blocked: .issue_dependencies_summary.blocked_by, assignees: [.assignees[].login]}'`), and drop any with an open blocker (`blocked > 0`, or an open issue on its `Blocked by:` line) or an assignee; the first in map order wins.
- **Claim**: `gh issue edit <number> --add-assignee @me` (or `gh api --method POST repos/forger88/TheForgeStaging/issues/<number>/assignees -f 'assignees[]=<login>'`), the session's first write.
- **Resolve**: `gh issue comment <number> --body "<answer>"`, then `gh issue close <number> --reason completed`, then append a context pointer (a one-line gist and a link) to the map's Decisions-so-far.

## Pull requests as a triage surface

**PRs as a request surface: no.**
_(Set to `yes` if this repo treats external PRs as feature requests; `/triage` reads this flag.)_

When set to `yes`, PRs run through the same labels and states as issues, using the `gh pr` equivalents:

- **Read a PR**: `gh pr view <number> --comments`, and `gh pr diff <number>` for the diff.
- **List external PRs for triage**: `gh pr list --state open --json number,title,body,labels,author,authorAssociation,comments`, then keep only `authorAssociation` of `CONTRIBUTOR`, `FIRST_TIME_CONTRIBUTOR` or `NONE` (drop `OWNER`, `MEMBER` and `COLLABORATOR`).
- **Comment, label or close**: `gh pr comment`, `gh pr edit --add-label`/`--remove-label`, `gh pr close`.

GitHub shares one number space across issues and PRs, so a bare `#<n>` may be either: resolve with `gh pr view <n>` and fall back to `gh issue view <n>`.

## When a skill says "publish to the issue tracker"

Create a GitHub issue.

## When a skill says "fetch the relevant ticket"

Run `gh issue view <number> --comments`.
