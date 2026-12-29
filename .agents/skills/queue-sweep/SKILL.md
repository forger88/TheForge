---
name: queue-sweep
description: "The queue-sweep procedure for forger88/TheForgeStaging: a report-only check for work that never got queued (stage 8 Strong findings, post-merge review Must/Should bundles, feature-pipeline checklist drift, unlabelled issues, un-handed-out ready tickets, overdue hanging items, orchestration-rule drift, process changes that cite no SDLC statement, open needs-decision tickets, an empty-looking queue, an overdue scheduled pass, a stale coordinator boot receipt, a parent issue near its sub-issue cap). Use when asked to run a queue sweep, before cutting a release, or when told to check for un-queued work."
disable-model-invocation: true
---

# Queue sweep

**This is report-only: a run changes no labels, issues, comments or files in the repo.
It reports gaps to the owner and the coordinator, who decide what to queue (SDLC-023), including check 5's own gap: a ticket that's neither handed out nor queued.**

Run the sweep in a mechanical-tier sub-agent, whatever tier the calling thread runs on; the parent thread reads only the returned report.
This skill is the authorisation for spawning that sub-agent (SDLC-010).

Every stage of this repo's pipeline (`.forge/feature-pipeline.md`, `post-merge-review` and the triage labels) writes a record the next one points at (a triage comment, a run log row, a checklist tick, a label), and each is a small, separate action that can be skipped without anything downstream failing loudly.
A stage 8 Strong finding is called out but never ticketed; a post-merge review Must survives in an archive comment with no finding ticket; a checklist item is ticked by hand ahead of the state it describes; an issue sits with no label at all.
This sweep catches that class of gap; it never fixes anything itself.

## Cadence

Run it as the first step of cutting a release, before the release notes are drafted for real (`.forge/process-and-evidence.md`, "Releases").
The coordinator runs check 4 alone on its own timer tick (`.forge/coordinator-core.md`, "Tickets with no state label"), and acts on a hit by triage; the sweep itself stays report-only.
The Main Health thread also runs it on a standing schedule: see `.agents/skills/watch-main-ci/SKILL.md`'s Routine 1 for the cadence (the first daily firing of the existing trigger) and its "Per-repo values" table for where reports land.

## Report format

Write the report to `queue-sweep/<YYYY-MM-DD>-<shortsha>.md` in the working folder (the harness's shared project folder), using the date and `origin/main`'s short SHA at run time.
Post it in the running thread, and send it to the coordinator where the harness provides a way to message the coordinator.
**When run pre-release**, also post the report as a comment on the release ticket (SDLC-101): that comment, not the working-folder copy, is the durable record of the sweep outcome and the owner's per-gap decisions.
**A standing run** (the Main Health thread's own schedule) stays in the working folder only: it is not a scheduled assurance pass for SDLC-103, so it gets no hosting-platform record.

1. A header line: the UTC time and the owner's local time (UTC), the `origin/main` SHA this run read, and "nothing was changed."
2. One section per check below, **in order**, as a table: `#`, title, labels, gap, evidence (the query row or a comment link).
   A check with no gaps still gets its section, reading "none"; never omit a check because it found nothing.
3. **Not checkable this run**: each check (or part of a check) that couldn't run, and why, for example check 7 when the coordinator skill isn't on `origin/main`, or check 5 without the harness's thread-listing tools.
   Never report one of these as a drift finding.
4. **Suggested actions for the coordinator.**

## Query conventions

Queries are `gh api` REST calls, written in full with `per_page=100` and `--paginate` so no result is silently truncated to the platform's default page size.
Where only a hosting-platform MCP tool works (some sandboxes run `gh` with no working token), use its equivalent listing or read call; the query shape stays the same.
A REST issue listing includes pull requests; every query below either filters `.pull_request` directly or says to drop rows carrying it.
`--paginate` applies `--jq` to each page separately, so a filter that reduces the whole result (`last`, `length`, `first`) gives one answer per page: stream elements with `.[] | ...` and reduce outside jq instead.
Where a proxy or token refuses the next-page links `--paginate` follows, page explicitly with `&page=N` on the `repos/...` path until a page comes back with fewer than 100 entries.

**A semantic search tool is not a literal one.**
An MCP issue-search tool may rank by meaning, returning false positives for an exact `in:title` phrase or nothing for an `in:body` phrase that is provably present.
Cross-check any exact-phrase result from such a tool: on a zero result or any doubt, paginate the plain issue listing and filter titles and bodies for the literal substring in a script.

The shell variables below stand for this repo's values:

```
R=repos/forger88/TheForgeStaging
PMR=60
IDEAS=341
HANGING=342
ARCH=343
LFS=344
SP="python3 scripts/standing_parent.py"
```

`$SP children <n> [--state open|closed|all]` lists a parent's sub-issues across its continuation chain (`docs/agents/issue-tracker.md`, "Continuation parents"), so a parent that continued is read whole, not just its first page of members.

"Ready label" means `ready-for-build`, `ready-for-structure` or `ready-for-human`. `ready-for-feature-design` is a state role, but never a queueable ready label: see check 5.

The operational safety rules are `post-merge-review`'s (`.agents/skills/post-merge-review/SKILL.md`, "Operational safety rules").
This skill makes only read-only API calls, so most don't apply, but the no-paid-calls-without-an-explicit-ask rule still does if a check is dispatched to a sub-agent.

## The fifteen checks

### 1. Stage 8 Strong findings with no ticket

```
gh api -X GET search/issues --paginate -f per_page=100 \
  -f q='repo:forger88/TheForgeStaging is:issue in:title "Stage 8 architecture pass for"' \
  --jq '.items[] | {number, state, title}'
```

For each pass ticket that is **closed**:

- Find its feature issue: `gh api $R/issues/<n>/parent`.
- Read the feature's comments: `gh api --paginate "$R/issues/<feature>/comments?per_page=100"`.
- Take the comment whose body matches `^## Stage 8 architecture pass`.
- Within that comment, take the lines from the first line matching `^\*\*Strong` up to the next line matching `^\*\*`.
  Each `- ` bullet there is one Strong finding.

Report as gaps:

- (a) a closed pass ticket whose feature has no matching triage comment;
- (b) a Strong bullet with no issue reference;
- (c) a referenced issue that is open with no ready label (`gh api $R/issues/<N> --jq '[.labels[].name]'`);
- (d) any other issue the triage comment references that carries `needs-decision` (a Strong bullet's own issue is (e), never this clause), is open, is not labelled `hanging`, `deferred-accepted-risk`, `future` or `deferred-arch-finding`, and is not among the feature's sub-issues (`$SP children <feature> --state all`): the pass must file these as tracker sub-issues (`.forge/feature-pipeline.md`, stage 8).
  A closed issue is fine; a parked one is fine only once the owner's decision comment is on it (`.forge/feature-pipeline.md`, "A ticket is resolved when"): check with `gh api --paginate "$R/issues/<n>/comments?per_page=100" --jq '.[] | select(.author_association == "OWNER")'`, and treat no match as a gap, including a ticket a thread parked and detached on its own.
- (e) a Strong bullet's referenced issue that is open and labelled `hanging`, `deferred-accepted-risk`, `future` or `deferred-arch-finding`: a Strong finding is fixed or escalated, never parked (owner decision, 2026-11-02, #556), so this is a gap whatever decision comment is on it; (d)'s parking exemption and decision-comment check apply only to a `needs-decision` ticket, never to a Strong finding's own issue.

A referenced issue that is closed is fine: it was actioned.

### 2. Post-merge review Musts and Should bundles with no ticket

Read the tracker's body: `gh api $R/issues/$PMR --jq .body`.
Parse the table under its `## Run log` heading by splitting each row on `|`.
Take the Must, Should, Findings and Archive-link column positions from that table's own header row each run rather than hardcoding an index (the generated tracker starts with `Run | Window (merged) | PRs checked | Must | Should | Findings | Archive`; an older tracker's header reads `Sub-issues` for the Findings column).

Limit the rows to runs dated on or after the last release tag's date (`git log -1 --format=%cs $(git tag --sort=-v:refname | head -1)`).
When this check runs as the first step of a release, use every row since the tag before that one instead, so a run from before the prior tag isn't re-flagged as new.
With no tags yet, use every row.

For each row with Must + Should > 0:

- Let `refs` be the distinct issue numbers mentioned in the Findings column.
- The row is a gap if `refs` is empty, if `|refs| < Must` (not enough tickets for the Musts, which each need their own), or if `Should > 0` while `|refs| <= Must` (no separate Should bundle was ever filed; `post-merge-review` files Musts and Should bundles as separate tickets).
- For each issue in `refs`, it's a further gap if it is open with none of a ready label, `deferred-arch-finding`, or `needs-decision` (an out-of-scope or worth-exploring finding raised to the owner).
- For each issue in `refs` that is not a `needs-decision` or `deferred-arch-finding` ticket, it's a further gap if it lacks the `post-merge-finding` label (`gh api $R/issues/<n> --jq '[.labels[].name]'`), because `review-clean` finds findings by that label and an unlabelled one never blocks it.
- For a flagged row, open its archive comment (`gh api $R/issues/comments/<id>`, from the row's Archive link) and quote the Must and Should headings it names as evidence, so the owner sees what went unfiled without re-deriving it.

### 3. Feature-pipeline checklist drift and finished epics

```
gh api -X GET search/issues --paginate -f per_page=100 \
  -f q='repo:forger88/TheForgeStaging is:issue is:open in:body "## Feature pipeline"'
```

For each result:

- Parse lines matching `^- \[( |x)\] (\d)\. ` into item number and ticked state; keep any trailing annotation such as `(skipped — single-slice design)`.
- Get its sub-issues: `$SP children <n> --state all`.
- Split the sub-issues into pass tickets (titles starting `Post-merge review pass for` or `Stage 8 architecture pass for`) and build slices (everything else).

Report as a gap:

- item 6 ticked but no `Post-merge review pass for <feature>` ticket exists (check the sub-issues and a repo-wide exact-title search, since `feature-pipeline` job (b) creates and links the ticket in two steps that can land out of step);
- item 6 ticked, no `Stage 8 architecture pass for <feature>` ticket exists, and item 9 carries no single-slice-skip annotation;
- item 7 unticked while every build slice is closed with `state_reason: completed`;
- item 8 unticked while the post-merge review pass ticket is closed;
- item 9 unticked while the stage 8 ticket and every Strong-finding and `needs-decision` ticket it filed are resolved (closed, or a `needs-decision` ticket the owner parked, with an owner decision comment on it (check (d)'s command) and detached from the tracker so it no longer appears among the sub-issues);
- every item ticked and every sub-issue closed, but the feature issue itself is still open.

Separately, list open epics sitting at 100%:

```
gh api --paginate "$R/issues?labels=epic&state=open&per_page=100" \
  --jq '.[] | select(.pull_request|not) | select(.sub_issues_summary.percent_completed==100) | {number,title}'
```

Exclude the standing trackers `.forge/tickets-and-branches.md` names (`$PMR`, `$IDEAS`, `$HANGING`, `$ARCH`, `$LFS`), every entry `$SP chain` prints for each of them (a continuation of a standing tracker is itself standing), and any issue whose title starts `Post-merge review archive`; re-read that file each run rather than trusting this list, since that file owns it.

### 4. Open issues with no state label

```
gh api --paginate "$R/issues?state=open&per_page=100" \
  --jq '.[] | select(.pull_request|not) | {number, title, labels: [.labels[].name], body}'
```

State labels are the canonical list in `docs/agents/triage-labels.md` ("State labels"), including `needs-decision` and `wontfix`; the routing and queue labels (`queued`, `in-flight`, `main-health`) do not satisfy this check alone.
Whether a ticket is unlabelled depends only on its labels, so report it from the list alone.
Before recommending a label for it (advisory; the coordinator or a triage thread applies it), read its body and every comment (`gh api --paginate "$R/issues/<n>/comments?per_page=100"`), never the title alone: a decision recorded by the owner's account or an `OWNER`, `MEMBER` or `COLLABORATOR` author changes the right label, `needs-decision` above all.
Exempt from this check, by the rule in `docs/agents/triage-labels.md` ("State labels"):
- a feature pipeline tracker, an `epic` whose body has a line matching `^## Feature pipeline\s*$` (read from the `body` field this query already returns, and matched as a whole line, never as a substring), whose `epic` label is its state label;
- the standing trackers, every entry `$SP chain` prints for them, and any issue whose title starts `Post-merge review archive`, excluded as check 3 excludes them.
Report any other `epic` that has no state label, as any other ticket.
`release:*`, `bug`, `enhancement` and `breaking` are not state labels and don't satisfy this check on their own.

Report these lists:

- open issues with no state label at all;
- open issues carrying any label `docs/agents/triage-labels.md` lists as retired (expected to be empty; a hit means a migration missed an issue or something re-applied an old label);
- open issues whose body records the request under the retired name `Serves` (expected to be empty), matched line-anchored and case-sensitive as `^(#+ *Serves\b|\**Serves:)` (a `Serves:` line, `**Serves:**`, or a `## Serves` heading), never bare prose "serves"; a hit is a ticket a migration missed or an agent wrote with the old name, and the coordinator rewrites it to `Request-trace:` before queuing or handing it out.

### 5. Ready tickets not handed out and not in the queue

The ready set is open issues labelled `ready-for-build` or `ready-for-structure`:

```
gh api --paginate "$R/issues?labels=ready-for-build&state=open&per_page=100"
gh api --paginate "$R/issues?labels=ready-for-structure&state=open&per_page=100"
```

`ready-for-feature-design` is never part of this ready set: a feature tracker carrying it routes to a one-off stage 3 design thread, not the queue, so it is never flagged as "not queued" (`docs/agents/triage-labels.md`, "`ready-for-feature-design`"). Instead, list every open `ready-for-feature-design` tracker with no stage 3 design comment yet, with its age, under its own "awaiting stage 3" heading:

```
gh api --paginate "$R/issues?labels=ready-for-feature-design&state=open&per_page=100" \
  --jq '.[] | select(.pull_request|not) | {number, title, created_at}'
```

A tracker that already has a stage 3 design comment (one matching stage 3's shape in `.forge/feature-pipeline.md`: facts verified against `origin/main`, the architecture, the decisions, the security section) is a labelling gap, reported separately from the "awaiting stage 3" list: stage 3 has started but didn't remove the label. A tracker genuinely awaiting stage 3 is not a gap; like check 9's `needs-decision`/`needs-grilling` rows, this listing keeps it from sitting unnoticed between stages 2 and 3.

Drop:

- blocked tickets: `gh api $R/issues/<n> --jq .issue_dependencies_summary.blocked_by` greater than 0, or a `Blocked by:` line in the body naming an issue that's still open;
- the pass tickets check 3 already found still blocked.

A remaining ticket counts as handed out if any of these holds:

- (a) it has an assignee;
- (b) an open PR references it: `gh api -X GET search/issues -f q='repo:forger88/TheForgeStaging is:pr is:open <n> in:body'`, confirmed by a `Ticket: #<n>` or `Closes #<n>` line in the PR body (not just the number appearing incidentally);
- (c) it carries the `in-flight` label;
- (d) a build-slot thread (named `Build <slot> <repo>`, per the coordinator core's "Naming") is working, blocked or ready for review, and its latest status line or message names the ticket; list threads and read each one's current status with the harness's thread tools, since a slot thread's title doesn't carry the issue number.

"In the coordinator's queue" means the ticket carries the `queued` label, or its number appears in the newest coordinator message in the project chat that lists queued tickets (read with the harness's chat-reading tool, newest first, until that message is found).

Report the tickets that are neither handed out nor queued (SDLC-023) as gaps for the owner and the coordinator, like every other check here.
List each under "Suggested actions for the coordinator" as "queue now", since the coordinator's default-queue rule ("The label state machine") already says a ready ticket like this one should be queued without being asked; when the ticket is `needs-decision`, `hanging`, `deferred-accepted-risk`, `future` or `deferred-arch-finding`, carries an open `Blocked by:`, or the owner is on record holding it, say so instead.

Also list open review-pass tickets with no `main-health` label: a title starting `Post-merge review pass`, a title naming full-suite or CI-drift work, or a `Route: Main Health` line in the body.
Expected to be empty; a hit is a labelling gap, fixed by adding `main-health` (`docs/agents/triage-labels.md`, "`main-health`").

**If this harness has no thread-listing or chat-reading tools** (part (d) and the chat read both need them), report "Not checkable this run: queue not fully readable from this harness" instead of treating the residual list as gaps; don't count a ticket as un-queued just because this run couldn't see the queue.

### 6. Hanging-epic children past their revisit date

The population is the union of:

```
gh api --paginate "$R/issues?labels=hanging&state=open&per_page=100"
gh api --paginate "$R/issues?labels=deferred-accepted-risk&state=open&per_page=100"
$SP children $HANGING --state open
```

Report a membership mismatch either way (a child of the hanging epic with neither `hanging` nor `deferred-accepted-risk`, or either label on an issue that isn't a child of the epic) as its own list.

`docs/agents/triage-labels.md` sets `hanging`'s and `deferred-accepted-risk`'s revisit trigger as the hanging epic's revisit cadence plus any revisit date or condition recorded in the issue itself.
This skill reads that per-issue date from a one-line `Revisit: YYYY-MM-DD` (or `Revisit by:`/`Revisit on:`), with the pattern `(?im)^\**Revisit(?: by| on)?:?\**\s*(\d{4}-\d{2}-\d{2})`, taking the last match in the body, else in the comments, newest first.

Two result lists:

- **past revisit date**: a `Revisit:` date found, and it is before today (UTC);
- **no revisit date recorded**: no `Revisit:` line found anywhere; show the issue's free-text trigger if one is obviously present in the body, otherwise just the issue number and title.
  Don't substitute the epic's blanket cadence for a per-issue date: every child would read overdue at once, hiding which are genuinely due.

If `docs/agents/triage-labels.md` tightens the revisit trigger to a specific format, this `Revisit:` convention follows it.

### 7. Orchestration rules: coordinator skill vs. project settings

The coordinator reads its rules from `.forge/coordinator-core.md`, whose sections cite the source sections they condense. This check has three parts.

**(a) The core is whole and current with its sources.**

```
python3 scripts/check_coordinator_core.py shape
```

A non-zero exit is a gap: the core is over its size limit, missing its truncation guard, or missing its end marker. Quote the script's own report.
In TheForge's own repository only, also run TheForge's `lock` check, which compares each section's cited source sections with the root-only lock file; a consuming project has no lock and reports that part under "Not checkable this run". A failing `lock` check is a gap: a cited source section changed, or a citation broke, without the core being re-read and the lock refreshed.

**(b) The live project settings carry the current coordinator-core section.** Run this part only when this repository is the lead (the owner's `Lead repo:` line) or the only member; a non-lead member reports it under "Not checkable this run: covered by the lead repository's sweep." Write the harness's project instructions, as delivered in this thread's own context, verbatim to `settings.txt`, then:

```
python3 scripts/check_coordinator_core.py drift settings.txt
```

A non-zero exit is a gap, quoted from its report: the live text no longer contains the snippet (`docs/agents/coordinator-core-snippet.md`), or it exceeds the host's size limit. Report a member contradiction with no open `needs-decision` ticket for that member and section as a Should.

**(c) Session-start re-read, best effort.** This check can't verify whether long-running threads were told to re-read the current `CLAUDE.md`, skills and project instructions recently (`.forge/coordinator-core.md`, "Reuse, rotation and resolution"); when a thread's own transcript suggests it hasn't happened in a long time, note it as a Could-only observation, never a finding on its own.

This check does not run, and is reported under "Not checkable this run" rather than as drift, in either of these cases:

- `.forge/coordinator-core.md` isn't on `origin/main` yet, or `scripts/check_coordinator_core.py` doesn't exist yet;
- this run's thread can't see the project instructions at all, in which case the report asks the coordinator to run this one check instead.

### 8. Process changes that cite no SDLC statement

A process change is reviewed against `docs/software-development-lifecycle.md` (`.forge/process-and-evidence.md`, "Process changes follow the lifecycle doc"), and the PR's `Process:` line records that review; this check finds the PRs that skipped it.

```
git fetch origin main
git log <last-sweep-sha>..origin/main --format=%H -- CLAUDE.md .forge .agents/skills docs/agents
```

`<last-sweep-sha>` is the short SHA in the most recent report's file name under the report path; with no earlier report, use the commit that generated the repo.
Resolve each commit to its PR with `scripts/detect_pr_for_commit.py forger88/TheForgeStaging <sha>`, never by parsing its subject (a custom squash title can carry another number, or none), then fetch each PR's body (`gh api "$R/pulls/<n>" --jq .body`): the PR numbers are in the printed JSON's `pr_numbers`; exit 1 means a direct commit, which has no PR body to carry a `Process:` line and is itself a candidate; exit 3 is unresolved, so look the PR up by hand and never skip the commit; exit 2 is an error, so stop and fix it.
A PR is a candidate when its `Process:` line is absent, says `none` or `n/a`, or names statements the diff does not trace to.
Read its diff against the document's numbered statements.
Report it when the diff touches the subject of an `SDLC-` statement, or introduces or changes a policy with an engineering-management effect that no numbered statement justifies and directs, quoting the statement (or noting that none exists) and the hunk.
A process PR that does neither is not a gap.

Skip PRs that changed nothing but the lifecycle document itself; the owner's approval is its record.
Skip PRs whose only process change is a forge sync (`forge-sync`), whose record is the overrides log and the sync PR itself.
If the document isn't on `origin/main`, report the check under "Not checkable this run".

### 9. Open `needs-decision` and `needs-grilling` tickets

```
gh api --paginate "$R/issues?labels=needs-decision&state=open&per_page=100" \
  --jq '.[] | select(.pull_request|not) | {number, title, created_at}'
```

This is a listing, not a drift check like 1-8: `needs-decision` (`docs/agents/triage-labels.md`, "`needs-decision`") blocks a ticket whatever its other labels, and has no staleness threshold.
Report every result as its own row (`#`, title, labels, age in whole days since `created_at`, UTC, with the query itself as evidence) under its own "awaiting the owner" heading.
Feed that same list into progress reports under "anything awaiting the owner" (`.forge/coordinator-core.md`, "Progress reports", item 5).
An empty result still gets the heading, reading "none".

Run the same query and row shape for `needs-grilling` (`docs/agents/triage-labels.md`, "`needs-grilling`"), excluding a result that also carries `needs-decision`: the two can stack (`docs/agents/triage-labels.md`, "`needs-decision`"), and a ticket carrying both is hard-blocked on the owner, not open for a grilling thread:

```
gh api --paginate "$R/issues?labels=needs-grilling&state=open&per_page=100" \
  --jq '.[] | select(.pull_request|not) | select([.labels[].name] | index("needs-decision") | not) | {number, title, created_at}'
```

Report it under its own "awaiting a grill" heading, in the same shape; an empty result still gets the heading.
These tickets are work for a grilling thread, not "awaiting the owner", so feed them into progress reports under the queue-left section instead.
A ticket excluded here for also carrying `needs-decision` is not dropped: it appears in the `needs-decision` listing and stays "awaiting the owner" until the owner decides.

### 10. Queue empty only if nothing is queued and no feature epic is open with unowned work

The queue is empty only when both of these lists are empty.
Report each list as its own table with the query as evidence; an empty list reads "none".

**(a) Open tickets carrying a queue label.**

```
gh api --paginate "$R/issues?labels=queued&state=open&per_page=100" \
  --jq '.[] | select(.pull_request|not) | {number, title, created_at}'
gh api --paginate "$R/issues?labels=in-flight&state=open&per_page=100" \
  --jq '.[] | select(.pull_request|not) | {number, title, created_at}'
```

Report each row with its label.
An `in-flight` ticket whose PR has merged, or whose issue is closed, is a gap: the build thread did not drop its label.

**(b) Open feature epics with unowned open sub-issues.**
A sub-issue counts as owned when it carries `queued` or `in-flight`.
Get the open epics, dropping pull requests, the standing trackers check 3 excludes, and any epic whose first body line is `Continuation of #<parent>` (read through its parent's chain instead, never twice):

```
gh api --paginate "$R/issues?labels=epic&state=open&per_page=100" \
  --jq '.[] | select(.pull_request|not) | {number, title}'
```

For each epic that is a feature tracker, list its open sub-issues and keep the ones with neither queue label:

```
$SP children <epic> --state open \
  | jq -c 'select([.labels[]] | (index("queued") or index("in-flight")) | not) | {repo, number, title}'
```

Each row is a gap: the coordinator must re-read the epic, file or label the sub-issue, and keep the queue open until it is closed.

Also report the outcome in one line: "queue empty" only when (a) and (b) are both none; otherwise, say which list is non-empty.

### 11. Scheduled pass overdue (SDLC-103)

A scheduled pass that leaves no record is read as one that didn't run (`.forge/process-and-evidence.md`, the scheduled-passes table).
This check reads the two passes whose evidence is a hosting-platform record a query can check for staleness; the others in that table need no overdue check (a skipped mutation sample or standing-sweep firing correctly leaves nothing, and the scheduled CI dispatch's runs are already visible).

**(a) The review window.**

```
git fetch -q origin main
win=$(python3 scripts/markers.py window) || echo "window not checkable"
printf '%s\n' "$win" | head -n1
```

The first line is the oldest first-parent commit after the `reviewed` marker (all of `main`'s history when `reviewed` doesn't exist yet and the tracker's old `**Watermark:**` line gives no base).
Read that commit's time with `git log -1 --format=%cI <sha>`.
Flag a gap when it is more than 3 days old: commits have merged and no run has covered them for longer than the cadence allows.
No output means `reviewed` already equals `origin/main`, which is not a gap, however old the tracker's `updated_at` reads.
A failed `markers.py window` (exit 2) is "not checkable this run", never clean.

The marker itself can't be forged by a comment, but the archive comments this check reads in (c) can, so only an `OWNER`, `MEMBER` or `COLLABORATOR` comment counts there.

**(b) Local full-suite evidence tracker.**
Skip this part, reporting it under "Not checkable this run: no local full-suite script yet", while `scripts/local-full-suite.sh` is not on `origin/main`.

The canonical record is a comment on the local full-suite evidence tracker `$LFS`, never a commit status: some environments' GitHub proxy refuses commit-status writes outright, so reading only statuses would show those environments permanently overdue while the script runs cleanly.
A full run's comment carries a single-line marker `<!-- local-full-suite-evidence sha=<sha> finished=<ISO8601> aggregate=pass|fail -->`; a resumed or partial run posts none, so its absence between two full runs is not a gap.
A marker from any other commenter does not count: on a public repository anyone can post one, and trusting it would let an outside comment plant a false "this ran clean" record.

```
page=1
while :; do
  out=$(gh api "$R/issues/$LFS/comments?per_page=100&page=$page") || { echo API-FAILED; break; }
  printf '%s' "$out" | jq -c '.[] | select((.body | test("<!-- local-full-suite-evidence sha=")) and (.author_association == "OWNER" or .author_association == "MEMBER" or .author_association == "COLLABORATOR"))'
  n=$(printf '%s' "$out" | jq 'if type == "array" then length else "x" end')
  case $n in ''|*[!0-9]*) echo API-FAILED; break ;; esac
  [ "$n" -lt 100 ] && break
  page=$((page + 1))
done | tail -n1
```

Comments come back oldest first, so the last line is the newest marked comment; the loop pages explicitly for both reasons in "Query conventions".
A last line of `API-FAILED` means a call failed or returned something other than a list partway: report this part "not checkable" rather than reading an earlier page's marker as the newest evidence.
Prefer the marker's own `finished=` value to the comment's `created_at`, which records the API call, not necessarily when the run finished.
Parse `sha=`, `finished=` and `aggregate=` out of the marker line (pattern: `sha=(\S+) finished=(\S+) aggregate=(\S+)`); a comment missing any of the three is malformed, equivalent to no evidence for that run.
Compare `finished` to now, and `sha` to `origin/main`'s current head (`git rev-parse origin/main`, or `gh api "$R/commits/main" --jq .sha`).

Flag a gap when either:

- a marked comment was found, it is more than 24 hours old, **and** `main`'s head has moved since that comment's `sha` (a quiet period where `main` hasn't moved is not a gap: there is nothing new to re-verify); or
- no comment on the tracker carries the marker at all (not an API failure, so not "not checkable": an evidence tracker with no full-run evidence is itself the gap).

Where the environment allows commit-status writes, a `local-full-suite` aggregate status usually exists on the same commit too, but this check never reads or depends on it: the tracker comment alone is sufficient everywhere this routine runs.

**(c) The marker branches.**
Read the four markers: `git fetch -q origin main`, then for each marker `git ls-remote --exit-code origin refs/heads/<marker>` (a missing one reads "none yet") and, when it exists, `git fetch -q origin <marker>` and `git rev-parse --verify -q refs/remotes/origin/<marker>`.
Flag a gap when any of these hold:

- a marker that exists is not an ancestor of `origin/main`, or `green` is not (`git merge-base --is-ancestor`);
- `clean-green` is not at or behind `review-clean`, or `review-clean` is not at or behind `reviewed`;
- a marker moved without a run log row to explain it: `reviewed` differs from the `reviewed=` value of the latest marked archive comment, or `review-clean` differs from that comment's `review-clean=` value, or is ahead of `reviewed`.

Read the archive comments, paging explicitly rather than with `--paginate`, since some proxies refuse the next-page links it follows ("Query conventions" and part (b) above):

```
page=1
while :; do
  out=$(gh api "$R/issues/$PMR/comments?per_page=100&page=$page") || { echo API-FAILED; break; }
  printf '%s' "$out" | jq -c '.[] | select(.author_association == "OWNER" or .author_association == "MEMBER" or .author_association == "COLLABORATOR") |
    ((.body | capture("<!-- post-merge-review-archive reviewed=(?<r>[0-9a-f]{40}) review-clean=(?<c>[0-9a-f]{40}|none) covered=(?<v>[^ ]*) -->")) // {}) as $m |
    {created_at, reviewed: $m.r, review_clean: $m.c, covered: $m.v}'
  n=$(printf '%s' "$out" | jq 'if type == "array" then length else "x" end')
  case $n in ''|*[!0-9]*) echo API-FAILED; break ;; esac
  [ "$n" -lt 100 ] && break
  page=$((page + 1))
done
```

A marker from any other commenter does not count: on a public repository anyone can post one, and trusting it would let an outside comment forge a row for a marker move.
A comment with no marker is ignored, including a distinctly-marked note such as `watch-main-ci`'s Routine 2 missing-script note.
Comments come back oldest first; the last line with a non-null `reviewed` is the latest marked archive, and none yet is not a gap on its own.
A marker move with no archive comment is the failure this part exists to catch, so a gap here is always a Must: a hand push, or a run that pushed and never logged.

Report (a), (b) and (c) as their own rows, each reading "none" when clean.
A gap here is "not checkable this run" only when the API calls themselves fail (rate limit, no token); it is never silently skipped.

### 12. Stale coordinator boot receipt

The boot routine (`.forge/coordinator-core.md`, "Start-of-session self-check") has every coordinator session write a receipt carrying the `origin/main` sha it booted from, as its checklist's first line and appended to `the harness's shared project folder/coordinator/boot-log.md`. This check finds a receipt left behind by a later change to either file the boot routine reads.

In a project with several members, the one coordinator writes this receipt to the lead's working folder: run this check only in the lead's (or the only member's) sweep, gated like 7(b), and read `boot-log.md` from the lead's working folder (its `## Repo facts` row), not this repository's own.

```
tail -n1 the harness's shared project folder/coordinator/boot-log.md
```

Parse `<sha>` out of the line's `@ <sha>;` segment. If the file doesn't exist yet, or its last line doesn't match that shape, report "none yet", not a gap: nothing has booted since this check or the boot routine existed.

```
git fetch origin main
git diff --name-only <sha> origin/main -- .forge/coordinator-core.md .agents/skills/build-thread-brief/SKILL.md
```

A non-empty result is a gap: the coordinator core or the build-thread-brief skill changed on `origin/main` after the receipt's sha, so the receipt no longer reflects what the coordinator read. Flag it as a **Should**, never a Must: the next boot (the next compaction, or the coordinator's next session) picks up the change on its own, so a stale receipt is a staleness gap, not an unsafe one.

**Worked example.** `boot-log.md`'s last line reads `Booted from lead-repo @ a1b2c3d; design/review=<design-model>, build=<build-model>, mechanical=<mechanical-model>; timer armed: yes`. A later commit edits `.forge/coordinator-core.md`'s "Slots and the queue" section, so the `git diff --name-only` above returns `.forge/coordinator-core.md`: flag "boot receipt stale: coordinator core changed since `a1b2c3d`" as a Should. Had that commit touched only an unrelated file (say `docs/principles.md`), the diff would be empty and the receipt still current.

This check does not run, and is reported under "Not checkable this run" rather than as drift, when `.forge/coordinator-core.md`'s "## Start-of-session self-check" section isn't on `origin/main` yet, or when this run's thread can't read the project's shared files at all.

### 13. Post-merge review tracker body corrupted

The tracker's body (`post-merge-review`, "Keeping the tracker tidy") carries only the procedure pointer and the run log index; an archive record is always a comment, never a body edit. A stray body-write that sends an archive comment's text as the new body destroys the run log, and nothing else notices until the next pass is due.

```
gh api "$R/issues/$PMR" --jq '{body}'
```

Flag a gap when either:

- the body does not contain a `## Run log` heading; or
- the body contains an archive marker (`<!-- post-merge-review-archive`): it belongs only in a comment, so one in the body is the signature of this failure, not merely a side effect of a missing run log.

Either condition is a Must: the run log is this repo's durable record of the cadence's progress, and losing it silently is the "absence of evidence" failure SDLC-103 exists to catch, of the record itself. Restore the body from the latest run log entry's archive comment (the last-known-good source), then raise how the body-write happened as its own `needs-decision` finding, so the write path gets fixed, not only its symptom.

A gap here is "not checkable this run" only when the API call itself fails; it is never silently skipped.

### 14. `ready-for-structure` left on after its own design-exit pass is already done

A backstop for the mechanical label sync `docs/agents/triage-labels.md`'s "Mechanical label sync after design-type work" requires at `implement-with-merge` step 0a, catching a ticket where that step was skipped.

```
gh api --paginate "$R/issues?labels=ready-for-structure&state=open&per_page=100" \
  --jq '.[] | {number, title, body}'
```

Flag a result as a gap when its fetched body, or `gh api --paginate "$R/issues/<n>/comments" --jq '.[].body'`, contains a `Structure guidance` heading: the design-exit pass that should have flipped it to `ready-for-build` has already run (`implement-with-merge` step 0a writes the heading into either place).
Report it as a labelling gap, fixed by removing `ready-for-structure` and adding `ready-for-build`, never by re-running the design-exit pass.
A result with no `Structure guidance` heading is still genuinely waiting on its design-exit pass, so it is not a gap.
A feature's own tracker never carries `ready-for-structure`; check 5's "awaiting stage 3" listing is the equivalent backstop for `ready-for-feature-design`.

### 15. A parent issue near the host's sub-issue cap

The host caps the sub-issues one parent may hold (100 on GitHub), counting closed ones, and a link past the cap fails.
A parent that nears the cap continues in a linked parent (`.forge/tickets-and-branches.md`), which `scripts/standing_parent.py link` opens at 99; this check reports only what that practice leaves undone.
It is report-only like the rest and opens or re-points nothing.

Read every open epic, then each standing tracker that takes sub-issues by number (`$IDEAS`, `$HANGING`, `$ARCH`), since a standing tracker may lack the `epic` label, and drop duplicates by number:

```
CAP_FILTER='select(.pull_request|not) | select(.sub_issues_summary.total >= 90) | {number, title, total: .sub_issues_summary.total, open: (.sub_issues_summary.total - .sub_issues_summary.completed)}'
gh api --paginate "$R/issues?labels=epic&state=open&per_page=100" --jq ".[] | $CAP_FILTER"
gh api "$R/issues/<n>" --jq "$CAP_FILTER"
```

Exclude `$PMR` and any issue whose title starts `Post-merge review archive`: nothing is linked to them, so a full one is expected and not a gap.
Re-read the standing trackers from `.forge/tickets-and-branches.md` each run rather than trusting this list.

For each row, run `$SP chain <n>`.
A row whose chain has more than one entry, where `<n>` is not the last, is sharded and is not a gap: grade the last entry (the tail) by its own `total` instead.

Grade each parent or tail by `total`:

- **Full** (`total` at or above 100, and `$SP chain` ends at it, so no continuation exists): the next link fails. Must.
- **Near full** (90 to 99): ten or fewer links of headroom, so a daily sweep still sees it in time. Should.

Also report, as a Must, any open `epic` whose first body line is `Continuation of #<parent>` but which is not a sub-issue of that parent (`gh api "$R/issues/<n>" --jq .parent_issue_url` does not end in `/issues/<parent>`): an orphaned continuation is invisible to `$SP`, so the members it holds drop out of every listing.

Report `total` and `open` for each.
The suggested action goes in the report only: raise it to the owner, who has the coordinator run `$SP link` on the next child to open the continuation; where `open` is well below `total`, detaching closed sub-issues with `$SP detach` frees room at once.

A gap here is "not checkable this run" only when a listing call fails; it is never silently skipped.

## Not built, and why

- **No `docs/agents/` reference page.** It would fail the deletion test by repeating this file; every procedure in this family (`post-merge-review`, `watch-main-ci`) keeps its queries in the skill itself.
- **No script or runtime code.** Every check is an agent-run API read; a script would add a coverage obligation and a parser for hand-written prose that an agent reads better.
  If a dry run shows a check's parsing is unreliable by hand, file that as its own ticket rather than building a parser ad hoc.
- **No tracker issue of its own.** This skill keeps no state (no watermark: every run is a full sweep), and never posts to the tracker except a pre-release report on the release ticket.
- **It never edits `docs/agents/triage-labels.md`.** It only reads the labels defined there.
