# Main Health: operating patterns

The Main Health thread watches `main` so no merged regression goes unnoticed for long.
Its procedure is `.agents/skills/watch-main-ci/SKILL.md`; this file states what it watches, how often, and when it escalates.

## What it watches

- **The scheduled CI pass.** CI workflows run on manual dispatch only, to save CI minutes, except `review-gate-check.yml`, which runs on every pull request because it reads only the PR's body and changed-file list, and the thread dispatches the full pass on `main` on a fixed schedule (twice a day by default), only when something has merged since the last pass.
  A project whose `ci_mode` answer is `local` has no scheduled CI pass (`.forge/ci-and-checks.md`).
- **A local full-suite stand-in.** Between scheduled CI passes (or throughout, where the project runs none) `main` has no CI signal, so the thread runs the full suite locally on its own schedule and records the result as a comment on the local full-suite evidence tracker, plus per-check and aggregate commit statuses wherever the token may write them (some sandboxed GitHub proxies refuse; the tracker comment is the record every environment can produce).
  This works around unaffordable CI minutes: if CI gets cheap enough, dispatch it more often and shrink the stand-in.
- **The post-merge review pass** (`.forge/post-merge-review.md`), which it orchestrates and delegates to review-tier sub-agents.
- **The queue sweep** (`.agents/skills/queue-sweep/SKILL.md`), a daily report-only check for work that fell between threads.

## A verified branch

A `green` branch tracks the newest commit a full pass has verified, moving only forward, by an ordinary non-force push, after a clean pass.
Anyone needing a verified point to pin to rather than a red `main` uses `green`, and a release tags `clean-green`'s tip (SDLC-111).

## Escalation

- **Clean-green lag.** On every Routine 1 and Routine 2 firing, check how far `clean-green` sits behind `origin/main`'s head (`python3 scripts/markers.py lag`, which fetches `origin/main` itself and never counts against a bare local marker ref; read its `clean-green: <n> commits behind head` line). Once that distance exceeds 100 commits, warn the owner directly that a feature-merge freeze may be needed until the markers catch up; this is advisory only, since only the owner decides to freeze merges (`.forge/process-and-evidence.md`, "Releases"). Repeat the warning on each firing while the distance stays over 100, and stop once it drops back at or under 100.
- A red `main` is reported on the PR that caused it, with the failing check, the actual error, and whether the failure is inside that PR's own diff.
- The report is also surfaced directly to whoever is watching the thread, because a broken `main` outranks most background work.
- The thread never pushes to `main` directly; a fix it is confident in goes through a small PR, and otherwise the report is the deliverable.
- **An unscheduled local full-suite run follows a red-main fix.** Once the fix for a red `main` (a scheduled-CI failure or a local-full-suite failure) merges, the thread runs the local full-suite stand-in (`.agents/skills/watch-main-ci/SKILL.md`, "Routine 2") against that merge right away, rather than waiting for Routine 2's own schedule; it resumes the normal schedule once that unscheduled run is green. This stands beside, not instead of, the one-re-run allowance for infrastructural noise below.
- **The trigger is the coordinator.** Nothing about the thread's own schedule or about watching `main`'s head tells it a fix has merged: the moment the coordinator sees a build thread report finishing a ticket filed for a red-main fix (the front-of-queue Must/Should/main-red policy already tracks these tickets as they're handed out), it messages this thread, naming the merge commit, and that message is what fires the unscheduled run above.
- If that unscheduled run is itself red, report it the same way any other red `main` is reported above, and do not fall back to the scheduled cadence: once a further fix for it merges, the coordinator messages this thread again, naming that merge, and that message is what fires this same unscheduled run again, right away; this repeats until a run against the fix is green.
- A failure that looks infrastructural (a run that billed nothing and produced no logs) gets one re-run, and no more.
- A timeout is a failure to profile, not a limit to raise; raising one needs the owner's explicit sign-off each time.
- A dependency-audit failure is a finding, not a flake: it gets a version-bump ticket or a reasoned, tracked exception, never a re-run.
- Before investigating a failure, the thread builds one local command that goes red on it (`.forge/bug-fixing.md`).

## Patterns worth recording

The thread keeps a project-owned, append-only notes file of patterns that recur across rotations (a class of bug the post-merge review keeps catching, a flake that turns out real, a gate whose trigger is narrower than what it enforces); a one-off finding goes in a run's archive comment instead.
When a note leads to a stronger self-review check, file the ticket and link it from the note.

Three patterns recur in most projects.
Review sub-agents and a local full-suite run never share a worktree, because one agent's guard-removal probe or checkout can corrupt another's run.
A guard test that cannot fail tends to appear late in long build sessions, which is why build threads re-read the test-driven development skill's guard-removal section at the start of every ticket.
A fresh sandbox usually lacks the pinned document-build tools, so the document-consistency and render checks fail there for an environmental reason; the thread installs the pinned versions once, into a user-owned directory, with checksum verification, before treating such a failure as a finding.

This project's own post-merge review has now caught the same misclassification four times running (#670, #674, #678, #687): a change that ships shared process, scaffolding or configuration lands `release:internal` even though a downstream repository must act on it after syncing.
Each run narrowed the sweep's own definition of what counts, and the fourth run found that the third run's fix (#685, which added `self-review`'s "Sync impact" module) had itself swept only the SDLC document's own path for its category 8, not the category as the checklist actually words it, and missed a hit against the checklist's own introduction (#685/#678) and a guard-script change it never re-checked (#622/#597).
A category-8-shaped PR search by file path, run once at fix time, tends to miss the fix's own diff and any guard-script change outside the paths that round happened to list; a sweep against the checklist's current wording, re-run over the full range each time rather than only the new PRs since the last pass, is what actually closes the class.

## Rotation

The thread is long-running, because its environment is the most expensive to rebuild, and rotates at a pass boundary, not on a fixed count.
Its handover note carries only mutable state (heads, marker commits, schedule ids, known failures); any procedure note or lesson lands in the repo first.
