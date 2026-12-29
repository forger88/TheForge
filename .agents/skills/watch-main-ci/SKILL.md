---
name: watch-main-ci
description: "The full Main Health routine for this repo: the post-merge review pass, the local full-suite stand-in check, their shared setup, reading the scheduled CI pass (where the project runs one), and the rotation/handover protocol between Main Health threads. Use when asked to watch, monitor, or babysit main's CI health, or when running or handing over the Main Health thread."
disable-model-invocation: true
---

# Main Health

## Per-repo values

The procedure below reads these values instead of naming files directly; when the project's own setup differs, change a row here and record it in `docs/forge-overrides.md`.

| Value | This repo |
|---|---|
| Repo | `forger88/TheForgeStaging` |
| Post-merge review tracker issue | #60 |
| Local full-suite evidence tracker issue | #344 |
| Post-merge review procedure | `.agents/skills/post-merge-review/SKILL.md` |
| Queue-sweep procedure | `.agents/skills/queue-sweep/SKILL.md` |
| Forge drift check | `scripts/check_forge_drift.py` |
| Build-thread setup recipe | `docs/agents/build-thread-setup.md` |
| Local full-suite script | `scripts/local-full-suite.sh` (project-owned; not generated, see "Routine 2"; the `local_full_suite_script` answer) |
| Local full-suite publish switch | `LOCAL_FULL_SUITE_PUBLISH` (the `local_full_suite_publish_var` answer) |
| Screenshot refresh command | none: this project captures no committed screenshots (the `screenshot_refresh_command` answer is empty) |
| Shared setup command | `pip install pre-commit==4.3.0 && pre-commit install --install-hooks` |
| Full test suite command | `python3 scripts/run_guard_tests.py -s scripts -p 'test_*.py' && python3 scripts/run_guard_tests.py -s template/scripts -p 'test_*.py'` |
| Dispatched CI workflows (scheduled pass) | every check workflow under `.github/workflows/`; list them here by name once stage 0 settles them |
| Working folder for mutable state | the harness's shared project folder |
| Held sync ticket's trusted author | `forger88`, correct only when this repo is owned by a user, since a GitHub issue is always authored by a user account, never an organisation. If `forger88` names an organisation, change this row to the account Main Health and `forge-sync` authenticate and post as, and record the override in `docs/forge-overrides.md` |

The two local full-suite rows change through their own answers (`.forge/ci-and-checks.md` names the `copier update` command), not by editing the row; only the script's name, its publish switch, and the status-context prefix derived from the script's basename vary per project this way.
Routine 2's mechanics are a fixed forge contract, not a per-project answer: the exclusive lock with `--is-running` and its overlap exit code, the `SKIP` list, both markers, and the target `scripts/markers.py suite-target` names.
A project whose stand-in genuinely works differently (no lock, a differently-shaped baseline file, and the like) either converges its script on this contract or keeps a mechanics-only entry in `docs/forge-overrides.md`.

This is the complete routine for the Main Health thread: reading CI, the two scheduled checks that stand in for it, their shared setup, which tier runs which part, and how one thread hands off to the next.
It lives in the repo, not only in project instructions or a working file, so it survives losing either; read this file first on every rotation rather than relying on an earlier thread's memory of it.
`.forge/main-health-patterns.md` says what this thread watches and when it escalates; this file says how.

### Several repos in one project

In a multi-repo project, each repo's Main Health thread runs these routines for its own repo.
Only the primary repo's Main Health runs the forge drift check above, which files the held sync ticket; `forge-sync` itself runs only in the primary, and never in this thread.
On every Routine 1 firing, whether or not the review window is empty, the primary's Main Health also runs `python3 scripts/donate.py check`, from a clean local `main` fast-forwarded to `origin/main`, because `donate.py` refuses any other checkout.
When any companion reports `differs`, it runs `python3 scripts/donate.py push --ticket <n>` from the same checkout, with `<n>` the ticket of the primary PR that last changed a donated path, or a ticket it files for the donation when it finds none, and reports each companion's result line.
A failed run is a Must in the report, since a differing companion stops its own sessions and commits.
A companion's Main Health runs only while its row in the primary's `forge-companions.json` says `active: true`; the primary's stays active.

## Why two routines exist

This repo runs no CI on push to `main`, and on pull requests only `review-gate-check.yml`: every other check workflow under `.github/workflows/` is manual-dispatch only, to keep CI minutes down (`.forge/ci-and-checks.md`, "Don't manually trigger CI runs").
The full check pass is dispatched on `main` on the owner's schedule (twice a day by default), only when something has merged since the last pass, so between dispatches a regression on `main` has no CI signal at all.

**Dispatching the real workflows is always the preferred signal.**
The local full-suite script (Routine 2) exists only because CI runners aren't affordable more often than the scheduled dispatch: it is a local stand-in for the missing signal, a workaround, not a replacement for real CI.
If CI becomes cheap enough to run more often (a plan change, a self-hosted runner), dispatch real CI more often and retire or shrink this script's role.
Nothing here changes the "Don't manually trigger CI runs" rule: this thread still never dispatches or re-runs a workflow outside that rule's two named exceptions.

The other routine, the **post-merge review pass**, is not a stand-in for anything.
It reviews what several merged PRs did *together*, catching a class of bug (cross-PR, migration, resource-exhaustion-under-execution) that even fully staffed per-PR CI and review wouldn't, so it runs on its own merit regardless of CI affordability.

## Shared setup: pay the environment cost once per thread

Both routines need the same environment: the project's dependencies, any local services the full suite needs (a database, a message broker, a browser for end-to-end tests), and the pre-commit hook.
Set it up once when the thread starts, not once per routine firing:

```
pip install pre-commit==4.3.0 && pre-commit install --install-hooks
```

Make the setup idempotent, so re-running it on a later firing just confirms everything is still there (`docs/agents/build-thread-setup.md` has the per-scope detail if something's missing).
Keep the thread's starting worktree rather than re-cloning or re-fetching into a fresh one per firing: both routines read `origin/main`, so `git fetch origin main` in place is enough.

## Operational safety rules

Both routines, and every review sub-agent either dispatches, follow `.agents/skills/post-merge-review/SKILL.md`'s "Operational safety rules"; read them before running either routine, not only before a post-merge review pass.

## Routine 1: the post-merge review pass

**Cadence**: every 4 hours, skipping the full review pass if the `reviewed` marker already equals `origin/main` (`git fetch origin main`, then `python3 scripts/markers.py window`: no output means they are equal).
Schedule it with the harness's recurring-trigger tool, bound to this session (for example cron `0 2,6,10,14,18,22 * * *`), and have the fired prompt check `reviewed` first: a no-op firing shouldn't run the setup or spin up reviewers.
The hours are offset from Routine 2's passes so the two seldom meet; when they do, Routine 2's overlap rule decides which yields.
Every 5th pass also includes `post-merge-review`'s step 5a (the tautological-test sample), which follows the overlap rule and never runs without the owner's yes on that pass's decision card.

**Every firing, skipped or not, also runs `python3 scripts/markers.py advance-review-clean`.**
`advance-review-clean` derives a closed finding ticket's fix from its merging PR's own `Ticket:` line and squash commit message (TheForge's ADR-0017, decision 4), so a derivable fix can unblock `review-clean` between two review passes with no new merge to trigger one; a skipped firing still tries this one cheap, API-and-git-only step before it does nothing else.
Report any `REVIEW-CLEAN-BLOCKED` line this cheap run logs the same way step 9 of a full pass does, and run `advance-clean-green` right after when `review-clean` moved.
Every firing also runs `python3 scripts/markers.py close-covered-passes`, so a feature's pass ticket filed or unblocked after the run that covered its slices still closes within one firing, and handles its `FEATURE-PASS-*` lines as step 10 of a full pass does.
When asked to run a feature's pass, run `close-covered-passes` first and run a scoped pass only if that ticket stays open.

**Procedure**: `.agents/skills/post-merge-review/SKILL.md` has the full procedure (the markers, the surviving-lines file set, batching by subsystem, the grading rules, the **security axis** (STRIDE against `docs/security/threat-model.md` and the rest of `docs/security/`, with no change to this cadence), the capability-tier split, filing and bundling, and the operational safety rules); read it before running a pass rather than relying on a summary here.
A finding ticket the markers report as closed but unrecorded (`REVIEW-CLEAN-BLOCKED`) is resolved by the routes in `post-merge-review`'s step 9: a follow-up a person names (`record-decided-via`), or the owner's decision card (`record-fix-by-owner`), or a waiver or duplicate comment.
The tracker issue #60 holds the run log (SDLC-095), never the procedure; the `reviewed` marker is the watermark (SDLC-120): an issue body has a size limit and is the wrong place for text that changes more often than the skill enforcing it.

**The same firing also runs `queue-sweep`** (`.agents/skills/queue-sweep/SKILL.md`): the first firing of each day (02:00 UTC in the example cron), so no separate trigger or state file picks which firing runs it.
Unlike the post-merge review pass, it runs every time that hour comes round, with no `reviewed` skip, since its gaps build up from comments and label changes as well as merges.
It is tracker API reads only, with no test load, so it needs no environment setup and the Routine 2 overlap rule doesn't apply; reports land in the working folder's `queue-sweep/`.

### Forge drift check

**The same first daily firing also runs the forge drift check** as its own step (`queue-sweep` doesn't call it).
It is API and git only, with no test load, so it needs no environment setup and stays outside the Routine 2 overlap rule.
`behind` counts only commits touching the upstream's template subdirectory or its Copier config file (`render_pathspec` in `check_forge_drift.py`), so a commit changing only this repository's own ADRs or design docs never moves it.
`behind` is counted against the ref a default sync would target (the `target=` field: the latest release tag, or HEAD when upstream has no tag); `unreleased=<n>`, shown only when tags exist, counts commits past that tag for information, never as drift.

1. Run `python3 scripts/check_forge_drift.py`.
2. **Exit 3 (`entrypoint=missing`):** report it to the owner immediately as a Must, "the forge rules are not loading", whatever the drift result and before the steps below.
3. **Behind (`behind=<n>` with `n > 0` on the result line, whatever the exit code, so a missing entrypoint doesn't suppress the ticket).**
   Look for an open issue whose title starts with `Sync forge-owned files to TheForge ` **and whose author is the held sync ticket's trusted author** (the per-repo value above): the one identity Main Health and `forge-sync` file or act on this ticket under, which another account can't forge whatever label or body it gives a look-alike.
   - If it carries `needs-decision`, retitle it to the new short upstream SHA and replace its body with the new result.
   - If it exists without `needs-decision`, the owner has released it and a sync is under way: leave it alone and only mention the drift in the report, since it is now the running sync's backing ticket.
   - If there is none from that author, create it: title `Sync forge-owned files to TheForge <short upstream sha>`, label `needs-decision` and only that, body the result line, the subject list (ending "…and N more" when `behind` exceeds the listed subjects), and the sentence "Held until the owner says to sync; then run `.agents/skills/forge-sync/SKILL.md` against this ticket."
     A title-matching issue from a different author is never retitled, never treated as released, and never counted as "none" above: it doesn't block filing or updating the real ticket; mention it once in the daily report as a possible forged look-alike.
   - Never label it `queued`, and never run `forge-sync`.
4. **Current (exit 0):** nothing to do.
5. **Unknown (exit 2):** mention the error once in the daily report; file nothing.

## Routine 2: the local full-suite stand-in check

**The script is project-owned and not generated.**
If the project has not yet written `scripts/local-full-suite.sh`, this routine is an open gap: record it on the post-merge review tracker #60 and run only Routine 1 and the scheduled CI pass.
Lead that note with its own marker, `<!-- local-full-suite-script-missing -->`, distinct from the archive-comment marker on the same tracker, so `queue-sweep` never mistakes it for one.
The script runs every check that can run in the agent's sandbox (lint, type checks, the pin guard, migrations, the full test suite with its coverage floor, end-to-end tests against local services) as named steps, and itself:

- derives its pre-commit-backed steps from `.pre-commit-config.yaml`'s own hook ids (one step per hook, skipping only ones meaningless on a checkout of `main`, such as a commit-message hook) rather than hand-copying a second list, so a hook added to the config also runs against `main` with no edit here;
- holds an exclusive lock for its whole run (for example `flock` on a file at one fixed path, inside a directory the script creates private to its user and refuses when another account owns it or could write to it), exits with a distinct code (75 by convention) if a second run starts, and offers `--is-running` (exit 0 means running);
- accepts a `SKIP` list of step names for a resumed or partial run;
- **on a full run (`SKIP` empty), and only when an explicit publish switch is set** (for example `LOCAL_FULL_SUITE_PUBLISH=1`), **posts one comment on the local full-suite evidence tracker #344**: a single-line marker `<!-- local-full-suite-evidence sha=<sha> finished=<ISO8601 UTC> aggregate=pass|fail -->` (`pass` only when every step passed) followed by a human-readable per-step table.
  This comment is the run's canonical evidence (SDLC-099) in every environment this routine targets, including a sandbox whose GitHub proxy refuses commit-status writes, and it must succeed: log `ISSUE-POST-FAILED` and treat it as a script bug, never as a reason to discard the run's actual result;
- **also attempts a commit status per step it ran** (`local-full-suite/<step>`, success or failure, a description like `PASS 312s`) plus one aggregate `local-full-suite` status, all on the run's HEAD sha, as a best-effort secondary record gated by the same publish switch.
  Some agent environments refuse commit-status writes outright; that refusal is expected there, not a bug: log `STATUS-POST-REFUSED` and carry on.
  A status post failing for any other reason logs `STATUS-POST-FAILED`, which *is* worth investigating, since the tracker comment already proves the run and its publish switch worked;
- on a fully clean run with publishing on, pushes `green` through `python3 scripts/markers.py push green <sha>`, which skips a sha that is not on `origin/main` or is at or behind `green` and logs `GREEN-PUSH-SKIPPED-STALE` (no failure: a clean result for a commit `green` already passed is not evidence to move it), and otherwise fast-forwards `refs/heads/green` with a plain non-force push, which needs only `git push`, not the statuses, and logs `GREEN-PUSH-OK` when the push lands.
  The helper fetches `origin main` before it decides anything; a failed fetch is logged as `GREEN-PUSH-FETCH-FAILED` and nothing is pushed, so `green` stays where it was (a network or remote problem reaching the remote before any push is attempted, not a script bug and not a stuck ref).
  The same tokens with another marker's name in front (`REVIEWED-PUSH-OK`, `REVIEW-CLEAN-PUSH-FETCH-FAILED` and so on) mean the same for that marker.
  A passing run on a commit behind `main`'s head still moves `green`, because the suite alternates targets (below).
  A rejection the remote makes because of the ref's own state (non-fast-forward) or a platform policy that applies regardless (such as GitHub's GH007 private-email-address block, where it applies) is logged as `GREEN-PUSH-REFUSED`, never a script bug: `green` is stuck and needs the recovery below, not a code fix.
  A rejection for bad or expired credentials (a principal with no write access, a token error) is logged as `GREEN-PUSH-FAILED`: an environment misconfiguration to fix, not a stuck ref.
  Any other push failure (a local git error, a network failure) is also `GREEN-PUSH-FAILED`, a script bug worth investigating.

- **when the screenshot refresh command above is set, also writes** the second marker line below into that same evidence comment, from a clean checkout of the run's sha, and never writes committed images itself: regenerating them is the refresh PR's job ("Refreshing screenshots" below).

**Refreshing screenshots (only when the screenshot refresh command above is set).**
A full run's evidence comment carries a second marker line, `<!-- local-full-suite-screenshots sha=<sha> changed=<n> -->`, where `<n>` is how many committed screenshot files the refresh command changed on a clean checkout of that sha.
When a published full run reports `changed>0`, this thread refreshes them before the next release prep, with no build slot:

1. Reuse the one open ticket titled "Refresh screenshots", or file it with `Requirements: none (internal)`.
2. If an open PR's head branch starts `refresh-screenshots-` and lives in this repository (never a fork's), check that branch out in a throwaway worktree, run the command, and push a new commit to it.
3. Otherwise, in a worktree on `origin/main`'s head, run the command; if `git status` is clean, do nothing; if not, create branch `refresh-screenshots-<short sha>`, commit, and open a PR that closes the ticket.
4. Drive that PR through the standing full gate and merge it like any other change.

`python3 scripts/markers.py screenshots-current` prints the verdict the release-notes skill gates on.
This follows Routine 2's overlap rule below like any other Main Health work.
The verdict reads the newest full run's report, so after the refresh PR merges it stays stopped until the next full run posts a report whose screenshots line says `changed=0`.

**Cadence**: on a schedule (twice daily by default, interleaved with the dispatched-CI cadence so the two signals alternate), skipping the firing when `python3 scripts/markers.py suite-target` exits 1, meaning `review-clean`'s tip already has a result and `main`'s head has passed.
The target is `review-clean`'s tip while it has no result yet, otherwise `origin/main`'s head (retried while it has no pass), so each marker's commit gets tested without a run per merge.
Schedule it with the harness's recurring-trigger tool, and have the fired prompt run `suite-target` first and pass its output as the sha to check out before running anything.

**An unscheduled firing follows a red-main fix.** Once the fix PR for a red `main` (a scheduled-CI failure or a local-full-suite failure) merges, run this routine against that merge right away, instead of waiting for the next scheduled firing (`.forge/main-health-patterns.md`, "Escalation").
The trigger is the coordinator: the moment it sees a build thread report finishing a ticket filed for a red-main fix (the front-of-queue Must/Should/main-red policy already tracks these tickets as they're handed out), it messages this thread, naming the merge commit, and that message is what fires the unscheduled run; this thread never infers a fix's merge from its own schedule or from watching `main`'s head move on its own.
If the unscheduled run is itself red, report it the same way any other red `main` is reported (`.forge/main-health-patterns.md`, "Escalation") and do not fall back to the scheduled cadence: once a further fix for it merges, the coordinator messages this thread again, naming that merge, and that message is what fires this same unscheduled run again, right away; keep doing so until a run against the fix is green.
Resume the normal schedule once that unscheduled run is green.
This unscheduled firing follows the overlap rule below like any other.

**Overlap rule**: the two routines never run at the same time, because the combined load makes timing-sensitive tests time out.
A full-suite firing that finds Routine 1's review sub-agents still running waits for their completion notifications before starting (no sleep or poll loop).
A Routine 1 firing that finds the full suite running is skipped; its `reviewed` check picks the same commits up at the next firing.
The script's own lock enforces the full-suite side, and a Routine 1 firing checks `scripts/local-full-suite.sh --is-running` before it starts.

**Running it**:

```
LOCAL_FULL_SUITE_PUBLISH=1 scripts/local-full-suite.sh <worktree> <log-dir>
```

The publish switch turns on the real tracker-comment and commit-status posts and the `green` push; after a run whose evidence comment posted, the routine also runs `python3 scripts/markers.py advance-clean-green`, which moves `clean-green` to the newest passed commit `review-clean` has reached; this routine's own invocation is the one place that sets it, and nothing else should, including a manual run you're using to debug the script itself.
The script in the repo is the canonical copy; don't keep a second copy in the working folder or anywhere else.

**Known measurement quirks**: keep the running list in the Main Health patterns notes file (`.forge/main-health-patterns.md`, "Patterns worth recording"), not here.
Two belong in every project's list from the start: run the full suite the same way real CI runs it (same parallelism, same environment variables), or a pass here doesn't mean a pass there; and don't run review sub-agents concurrently with a full-suite pass.

**A dependency-audit step failure is a finding, not a flake.**
An audit step (a full-tree vulnerability audit of the pinned dependencies) can go red with no merge behind it, because a new advisory was published against a pin already here; until cleared, it holds back the `green` push like any other failing step.
Don't re-run it, and don't spend the one allowed re-run on it: read the audit's output for the package and advisory, then either file a version-bump ticket (bug-first, since this is a live vulnerability) when a fix exists, or, when none does yet, add a reasoned, tracked entry to the project's advisory-ignore list through a normal ticket and PR under the same review gate.
Report it like any other red step.

**Every full run (`SKIP` empty) posts its own evidence (SDLC-099, SDLC-103)** to the local full-suite evidence tracker #344, with no separate action here.
A resumed or partial run (`SKIP` non-empty) attempts per-step commit statuses for the steps it reran but posts no tracker comment and no aggregate status: a run that didn't exercise every check has nothing to aggregate and is not the record `queue-sweep`'s overdue check looks for.
Treat an `ISSUE-POST-FAILED`, `STATUS-POST-FAILED` or `GREEN-PUSH-FAILED` log line as a script bug to investigate, never as a reason to treat the run's actual result as unproven, and never as a reason to force-push.
`STATUS-POST-REFUSED` (where the environment's GitHub proxy blocks commit-status writes; the tracker comment is the evidence there), `GREEN-PUSH-SKIPPED-STALE` (the sha is not ahead of `green`, or is not on `origin/main`) and `GREEN-PUSH-OK` (the push landed) need no action.
`GREEN-PUSH-FETCH-FAILED` needs no action either on its own, since the run's result stands and `green` is unchanged, not stuck; nothing retries the push, so `green` moves at the next passing run on a newer commit, or sooner by running `python3 scripts/markers.py push green <sha>` by hand once the network works.
The same line on several firings in a row is an environment problem (network or credentials) to report, never a reason to force-push.
`GREEN-PUSH-REFUSED` (and the same token for another marker, such as `REVIEWED-PUSH-REFUSED`) means that marker is stuck at its current value and no later push will fast-forward past it on its own: report it and follow "Recovery when a marker push is refused" below, rather than treating it as a script bug or retrying the push.

**Recovery when a marker push is refused.** A `<MARKER>-PUSH-REFUSED` line means the remote declined a plain non-force push, for one of two reasons: the marker's ref (`green`, `reviewed`, `review-clean` or `clean-green`) points somewhere that isn't an ancestor of the pushed sha (a true non-fast-forward, which this routine's refusal to force-push leaves permanently stuck, since no later `main` commit can fast-forward past it either), or a platform policy blocked the push regardless of ancestry (such as GitHub's GH007 private-email-address block, where it applies).
Report it to the owner rather than resolving it yourself: ask them to delete that ref in the GitHub web UI.
Once it's gone, recreate it through the REST API's create-ref call (`gh api repos/<owner>/<repo>/git/refs -f ref=refs/heads/<marker> -f sha=<sha>`), after confirming that sha is what the marker should hold: for `green`, a commit on `origin/main` whose run passed clean; for `reviewed`, the newest commit the last archive comment names; for `review-clean` and `clean-green`, the value the last archive comment or evidence comment names, and never past the marker that bounds it.
A REST ref update with `force=false` (`gh api --method PATCH repos/<owner>/<repo>/git/refs/heads/<marker> -f sha=<sha>`) is fast-forward-only, like the push that just failed, so it can replace the delete-and-recreate only for a policy-block refusal, not for a true non-fast-forward, whose ancestry problem fails the same way over any transport.
Where it applies and the environment's token and proxy allow a ref write (some agent proxies refuse ref writes, which is why the web-UI delete is the fallback that always works), it saves the delete step.

**On a clean pass**: the run's evidence comment already records it, and `suite-target` reads that, so there is no other state to update.
**On a failure**: the evidence comment records `aggregate=fail`, and at the next firing `suite-target` names `main`'s head as it then stands: the same commit again if `main` has not moved, or the newer head if it has; a failed `review-clean` tip is not re-run on its own.
Treat it like a dispatched-CI failure, using "Reading the scheduled CI pass" below: find the culprit commit and PR, rule out infrastructure noise, root-cause it, and report.

**When a real CI run is available**: a green dispatched run of the full check pass on `origin/main`'s current head is strictly stronger evidence than a local pass on the same commit.
After confirming the run is green, post the same evidence marker for that head on the tracker #344 so `suite-target` sees it, and fast-forward `green` with `python3 scripts/markers.py push green <head>`, since the dispatched workflow does neither.
This only says what to do with a green result once one lands; it changes nothing about *triggering* real CI.

## Reading the scheduled CI pass

When the owner's scheduled full-pass routine fires real CI workflows, read the result this way.

1. **List recent runs on `main`.**
   Re-check the dispatched-workflow list in "Per-repo values" against `.github/workflows/` itself, since it can grow.
   A lint workflow is manual-dispatch only and not part of the scheduled pass (the pre-commit hook is the real lint gate); workflows needing resources the sandbox lacks, or making paid external calls, are out of scope.
   For each in-scope workflow, get the most recent completed run on branch `main` (through the hosting platform's API or its MCP tools: workflow runs filtered to branch `main` and status `completed`, one per page), verifying the tool names against the live toolset at the start of a rotation, since they can be renamed.
   A workflow the last pass didn't dispatch may not have run recently; absence isn't failure, so check only ones that *have* a recent run.
2. **Any failed conclusion?**
   If every latest run succeeded, or nothing is new since the last check, stop here.
   - **2a. A timeout is a real failure to profile, not a limit to raise.**
     Profile first (find the hotspot, fix or justify it) before proposing a new limit.
     Raising a timeout without profiling needs the owner's explicit sign-off each time, and timing out again after one raise means profile again, not ask for more.
3. **Rule out infrastructure noise before treating it as a real break.**
   Check the run's billable time and whether its job logs have content: a run that billed about nothing with no logs is a runner-provisioning blip.
   For infrastructure noise, re-run the failed jobs once; if the re-run is still infrastructure-shaped, note it and stop.
4. **Find the commit and the PR that merged it.**
   The failing run's head SHA is the `main` commit to blame; get its message, or for a squash merge resolve it to its PR with `scripts/detect_pr_for_commit.py forger88/TheForgeStaging <sha>` (a `merge_commit_sha` lookup) rather than searching merged PRs by title or timestamp, which misses a custom squash title.
   - **4a. A red loop before a hypothesis.**
     Follow `diagnosing-bugs` Phase 1: one command, run locally, that goes red on the reported symptom, before any theory about the cause.
5. **Idempotency.**
   Before investigating further, check the culprit PR's comments for a marker containing this run's id (`<!-- watch-main-ci:run-<run_id> -->`); if present, stop.
6. **Investigate root cause.**
   Pull the failing job's logs (failed jobs only).
   Check whether the failure is inside the diff the culprit PR touched; a failure elsewhere is more likely pre-existing flakiness surfacing than something that PR broke.
   Re-run once before concluding "flaky" from a single unreproduced failure.
7. **Report.**
   Post one comment on the culprit PR: which check failed, the actual error, whether it's inside or outside that PR's own diff, and a proposed fix only if it's a small, confident, low-risk one-liner.
   Include the `<!-- watch-main-ci:run-<run_id> -->` marker.
   Never push directly to `main` to fix a break; open a small ticketed PR if you're confident in a fix, otherwise the report is the deliverable.
8. **Also surface it to whoever is watching this session directly**: a broken `main` outranks most things a background loop stays quiet about.

## State: what lives where, and why

| What | Where | Why there |
|---|---|---|
| This routine's procedure | `.agents/skills/watch-main-ci/SKILL.md` (this file) | Survives a rotation and survives losing the project instructions. |
| The local full-suite script | `scripts/local-full-suite.sh` | Code, not state, belongs in the repo. |
| A full-suite run's per-check results | A comment on the local full-suite evidence tracker #344 (the canonical record, `<!-- local-full-suite-evidence sha=... finished=... aggregate=... -->` plus a per-step table), plus best-effort commit statuses on the run's HEAD sha (`local-full-suite/<step>`, aggregate `local-full-suite`) wherever the environment allows posting them | Posted by the script itself (SDLC-099); the tracker comment is durable and world-readable in every environment this routine targets, including a sandbox whose GitHub proxy refuses commit-status writes, so it needs no separate working-folder file. |
| Whether committed screenshots are current | The `local-full-suite-screenshots` marker on the newest evidence comment, plus any open `refresh-screenshots-*` PR; read by `python3 scripts/markers.py screenshots-current` | The same comment already proves the run; no separate state. |
| Cross-rotation lessons and patterns | The Main Health patterns notes file named in `.forge/main-health-patterns.md` | Append-only, read on every rotation. |
| The post-merge review's run log | The tracker issue #60 | Already durable; don't duplicate it elsewhere. |
| The four marker branches | `refs/heads/green`, `reviewed`, `review-clean`, `clean-green` on the hosting platform | The state itself; `scripts/markers.py` is the only writer. |
| This rotation's `handover.md`, per-run repros | The working folder's `main-health/` directory | Mutable, rotation-scoped working state, fine to lose and rebuild (`handover.md` is rewritten every rotation). Never the only copy of a procedure or a lesson that should outlive a rotation. |
| Build-thread setup recipe | `docs/agents/build-thread-setup.md` | Code-adjacent reference, not mutable run state. |
| Post-merge review procedure | `.agents/skills/post-merge-review/SKILL.md` | Code-adjacent reference; the tracker holds the run log, never the procedure. |
| Queue-sweep procedure and reports | `.agents/skills/queue-sweep/SKILL.md` (procedure); the working folder's `queue-sweep/` directory (per-run reports from standing firings) | A standing firing's report is run-scoped output, fine to lose and regenerate on the next sweep. A pre-release firing's report also goes on the release ticket (SDLC-101), and that copy is durable. |
| Scheduled firings themselves | The harness's trigger list | Not file-based; recreated by the new thread at rotation (below), since a trigger can't be read out of the repo; only its *parameters* (cadence, skip logic, prompt) are documented here so they can be recreated correctly. |

### Scheduled passes and their evidence (SDLC-103)

This mirrors the table of the same name in `.forge/process-and-evidence.md`, kept here because this is the file a rotation reads for routine state; `queue-sweep` check 11 reads the two hosting-platform-record rows to decide whether a pass is overdue.

| Scheduled pass | Evidence when it runs | Absence check |
|---|---|---|
| Post-merge review pass | Archive comment (marked `<!-- post-merge-review-archive reviewed=... review-clean=... covered=... -->`), run log row on the tracker #60 | `queue-sweep` check 11(a): the oldest commit in the window after `reviewed` is more than 3 days old |
| 5a mutation sample | "5a: not due" or "no owner answer" in the archive comment | None; a skipped firing correctly leaves no record |
| Scheduled CI dispatch | CI runs on the hosting platform | None needed; the runs are the record |
| Local full-suite run (twice daily) | A marked comment on the local full-suite evidence tracker #344 (the canonical record); per-step and aggregate commit statuses too wherever the environment allows posting them | `queue-sweep` check 11(b): no marked comment on the tracker in the last 24 hours while `main`'s head has moved since the last one |
| Standing queue-sweep (daily) | None; not a scheduled assurance pass, and its reports stay in the working folder | None |
| Threat-model reconcile, pre-release | "Last reconciled @ `<sha>`" line in `docs/security/threat-model.md` | None |

## Starting this thread

Before anything else, arm both Routine 1's and Routine 2's triggers with the harness's recurring-trigger tool, bound to this session, using the cadence and skip logic above.
This applies identically to a brand-new Main Health thread and to one rotating in from a handover: don't wait for "Rotation and handover" below, or infer from its mention there that trigger creation is only a hand-off step.
A fresh trigger's id won't match any predecessor's; that is normal.

## Rotation and handover

**Default trigger**: the Main Health thread rotates at a pass boundary (after a completed post-merge review run or full-suite pass), not on a fixed run count or context percentage; the build-thread rotation rule in `.forge/coordinator-core.md` (4 tickets or about 50% context) doesn't apply here.
This is a **Default** (`.forge/never-default.md`): the coordinator or the owner can call for a different point when the work genuinely needs it (for example mid-investigation of a real break), and the thread then says so explicitly rather than silently drifting past it.
Rotating after several post-merge review runs per thread, rather than every run, is deliberate: a thread that has seen several can spot a pattern across them and turn it into a self-review recommendation.

**At each pass boundary, the Main Health thread ends its report with the same rotation line a build thread reports** (`.agents/skills/build-thread-brief/SKILL.md`, "Self-tracking and rotation"): "passes completed this rotation N; context estimate ~P%; rotation due yes/no".
A pass boundary is a completed post-merge review run or full-suite pass; the coordinator cannot see this thread's context use, so this line is how it knows when to rotate Main Health (`.forge/coordinator-core.md`, "Reuse, rotation and resolution").
It carries "rotation due yes" only when the Default trigger above has been met or the coordinator or owner has called for a rotation.

**`handover.md` carries state only.**
It is a rotation-scoped snapshot of mutable facts (heads, watermarks, trigger ids, known failures, open items), never where a procedure note, a lesson or anything meant to outlive this rotation is first written.
Such a note belongs in this skill, the Main Health patterns notes file, `.agents/skills/diagnosing-bugs/SKILL.md` or `CLAUDE.md`'s project-owned sections, whichever fits, **landed in the repo before the handover is written**.
A `handover.md` carrying a procedure note instead of (or as well as) a repo edit is not state-only, and the incoming thread treats that as a gap to close, not a quirk to tolerate.

**When you are the outgoing thread**:

1. Land every procedure note or lesson from this rotation in the repo first (a small ticketed doc or skill PR; `Requirements: none (internal)`), before step 2, so the handover file never becomes the only record of something meant to survive the rotation.
2. Write `handover.md` in the working folder's `main-health/` directory, replacing its previous contents, under these headings (kept the same so the next thread's read is mechanical):
   - **State at handover**: `origin/main` head, the four markers' commits and the last archive comment's run number.
   - **Routines**: the triggers' ids, cron expressions and skip conditions as actually configured, copied from the harness's trigger list, not recalled from memory.
     Note that the first daily firing of Routine 1's trigger also runs `queue-sweep`.
   - **Known failures and flakes**: anything currently red or flaky on `main`, with the tickets tracking each.
   - **In-flight and open items**: open `post-merge-finding` issues, any open decision the owner hasn't answered yet.
   - **Repo PRs landed this rotation**: a one-line list of step 1's PRs, so the incoming thread can verify they're on `main` rather than taking the claim on faith.
3. Tell the incoming thread (once it exists) to disable your triggers once it confirms its own are running; don't disable them first and leave a gap where neither thread is watching.

**When you are the incoming thread**:

1. Read this file, `.agents/skills/post-merge-review/SKILL.md`, the tracker issue #60's body, the Main Health patterns notes file, and the outgoing thread's `handover.md`, in that order.
2. **Check that the outgoing thread actually landed its procedure notes in the repo**, not just listed them in `handover.md`: diff the PRs it names against `origin/main`.
   If a note exists only in the handover file, land it in the repo yourself before relying on it, and treat the gap as a finding (`.forge/review-gate.md`, "Fix the class of bug, not just the flagged line"), not a one-off to quietly patch.
3. Set up the shared environment ("Shared setup" above).
4. Arm both routines' triggers per "Starting this thread" above, if you haven't already.
5. Run `python3 scripts/markers.py suite-target` and, if it names a commit, a fresh full-suite pass on it (once the script exists), rather than trusting a handover that may be stale.
6. Confirm the old thread's triggers are disabled once yours are confirmed running; ask the coordinator to do it if you can't reach the old thread directly.
7. Reply in this thread that you're live, with the marker state you inherited.

This routine is driven by the scheduled triggers above, bound to this session, not by an external interval wrapper around the thread.
