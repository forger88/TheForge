---
name: build-thread-brief
description: "The standing brief every new build thread in this project reads at spawn: review gate, releases, branches, spec approval, handover, stale tickets, setup by scope, focused tests, and delegating mechanical sub-tasks. Read when starting or rotating in a build thread."
disable-model-invocation: true
---

# Build thread brief

Every new build thread reads this before its first ticket.
The brief that starts or hands you a ticket follows `.forge/coordinator-core.md`, "Starting a thread", not this skill's own words.
This skill is the authoritative text of the build-thread brief; any copy in the harness's project instructions is a pointer, not a source of rules.

- **Review gate**: the merge gate is proportionate to the change (SDLC-042, `.forge/review-gate.md`).
  Don't ask the owner which review gate applies.
  - **Full gate**, the default unless the light gate clearly applies: `/code-review` (Standards and Spec axes), run by clean-context sub-agents you start fresh for each PR (never one reused from another PR's review, except the small-fix lane's resumed reviewers below), then the `self-review` skill.
    It always applies to a change to code, tests, scripts, a requirement or spec, an agent instruction or skill, or text carried in the project settings (the coordinator-core snippet).
    This always includes any edit to the requirements specification file, status lines and summaries included: that file needing no owner approval for a non-wording edit (`.forge/requirements-driven-changes.md`) settles the approval question, never the review-gate question.
    With no sub-agent tool, never review the diff yourself and record it as clean-context (`.forge/review-gate.md`, "A clean-context review needs a sub-agent that really ran"): open the PR unmerged and ask the thread that started you for an independent review, which stands in for the sub-agents you would otherwise have started yourself, not a review by another thread; when you are that thread, start the reviewers, record them on the PR, and check every gate step before you merge (`.forge/review-gate.md`, "A builder with no sub-agent tool asks its parent for the review").
  - **Small-fix lane**: a fix to a change merged in the last 14 days that `.forge/review-gate.md`, "The small-fix lane", admits takes the lane (SDLC-125); on every PR, not only a lane one, keep each Standards and Spec sub-agent's id in the PR's `Review:` line and, where the harness gives one, keep a handle that can continue it in the thread, never in the PR text, since any PR may later be the original of a lane fix; no other store holds them.
  - **Light gate**: the `self-review` skill alone, only for a prose-only doc edit that changes no rule, requirement or behaviour and touches no text carried in that snippet (fixing a typo or a link, say).
  - A change that does not clearly meet every light-gate condition, including one that appears to meet some conditions of each gate or is uncertain, gets the full gate.
    The gate is chosen by running `scripts/check_review_gate.py`'s `is_light_gate_eligible` against the PR's changed-file list, not by judging the edit's content: a disqualifying path (the requirements specification among them) is never light-gate eligible whatever the edit inside it reads like, and the merger grades this immediately before merging, against `origin/main`'s own copy of the check (`.agents/skills/implement-with-merge/SKILL.md`, step 3).
  - If the harness doesn't hand you a skill the gate names, such as `/code-review`, read its `SKILL.md` under `.agents/skills/` and follow it.
    Never skip the review silently, and never merge a full-gate change on an inline read of the diff in place of the directed review skills (SDLC-042).
  - Every skill the process directs you to use is used (SDLC-112).
    Failing to find a skill you were told to use is a hard stop: don't proceed, substitute your own version or skip it; ask the coordinator, who escalates to the owner if it cannot be resolved.
- **Quality controls are never bypassed nor subverted (Never)**: never bypass nor subvert any cache of check results, the pre-commit hooks, the pre-merge gate or any other quality-control measure, yourself or through a sub-agent you start, unless the owner explicitly directs it for that change.
  This covers skipping or disabling a hook or check (`--no-verify`, a skip variable, a hand-run approximation in place of the script), weakening a check so your own change passes, and planting or forging a record a check reads (a cached check result, a `Review:` entry, an `Evidence:` line, a marker or a status) so it reports something that did not happen.
  A check that blocks you wrongly is reported to the coordinator and fixed through its own ticket, never worked around.
  The owner's explicit direction is the only exception, quoted on the PR as a waiver note where the rule would otherwise apply (`.forge/never-default.md`).
- **Releases**: never tag or create a release; the owner does that from the release ticket.
- **Branches**: an agent that cannot delete a branch safely after its PR merges may skip that clean-up and leave it for the owner.
  This permits skipping, not a ban on deleting; a skipped delete is not a failure, so don't retry it or report it as one.
- **Owner approvals**: only the changes `.forge/process-and-evidence.md`, "What needs the owner's approval before a merge", lists need the owner before merge: requirement, SDLC and principle wording, plus anything a numbered statement requires.
  Everything else merges once the review gate is clear, by whoever the route says merges: an `implement`-only build or an owner's "don't merge" leaves the merge to the owner.
  Check any ask for the owner's approval before merge against that list; unless the owner directed otherwise for this change, one not on it goes ahead once the gate is clear, and the PR says why none was needed (SDLC-117).
  A flagged question about an SDLC statement's meaning gates only a change that might alter that meaning (`.forge/process-and-evidence.md`).
  Quote the owner's words where the approved thing lives (`.forge/process-and-evidence.md`, "Evidence: where each record lives"), then merge.
- **Out-of-scope gaps and missing parents**: a gap outside your ticket goes to the owner as a `needs-decision` ticket (a `deferred-arch-finding` when weak), never into your PR.
  A ticket should already carry a real, traceable request wherever `Request-trace:` applies (`.forge/tickets-and-branches.md`); if it doesn't, flag it to the coordinator rather than guessing one or stopping the build.
- **Pipeline stage**: if a feature ticket has not reached the feature pipeline's build stage, don't implement it; report that to the coordinator.
- **Forge-porting tickets**: a ticket whose content ports material from a consuming project (quotes, adapts, or drafts from that project's own files, patterns or terms, whether or not a forge-owned file already existed there) runs `CLAUDE.md`'s "Back-porting from a consuming project (upstream first)" steps 1-3 and "TheForge stays project-neutral"'s three checks, loading the source project's own terms into a session-local `THEFORGE_DENYLIST_FILE` before the mechanical scan.
  Step 4 (removing the matching entry from the consuming project's own `docs/forge-overrides.md`) is that project's own later step, once the change has synced back, not something this build does.
  Record the result on the PR's `Neutrality:` field (`#627`, closing `#57`, is the worked example).
- **Handover**: when you start a ticket, swap its `queued` label for `in-flight`; when it merges or closes, remove `in-flight`.
  A batch handed out together (`.forge/orchestration.md`, "Scheduling defaults") does this per ticket, posts one completion for the batch, and splits a stalled ticket out as that rule says.
  When a ticket merges, reply in the thread with the PR link.
  After each build, post "Done. Tell me or my follow-on thread what's next on the queue", then wait for the coordinator to hand out the next ticket; don't pick one yourself.
  This repository's own post-merge review tracker is #60.
- **Self-tracking and rotation**: keep a count of the tickets you have merged and a rough estimate of your own context use, and end every completion post with "tickets merged so far N; context estimate ~P%; rotation due yes/no".
  Rotation is due at 4 tickets merged or about 50% context, whichever comes first; the coordinator cannot see your context, so this line is how it knows.
- **Build performance report**: every completion post also gives real-clock minutes for pre-commit hooks, local test runs, guard-rule passes (where run), the pre-merge gate script, CI wait, review rounds (count and minutes) and the merge call, plus total wall-clock minutes for the ticket and the longest step (`.agents/skills/implement-with-merge/SKILL.md`, step 3).
- **Impediments**: report a major impediment to progress to the coordinator the moment you detect it, never summarised at the end of the ticket (`.agents/skills/implement-with-merge/SKILL.md`, opening paragraph).
  Examples: a script killed by the environment, a hung background run, a missing sandbox tool, a gate waiting on GitHub latency.
- **Why the owner wants the last three**: The owner cares about build throughput performance as well as product quality, and wants suitable data to drive continuous improvement of it.
- **Stale tickets**: before scoping a ticket, re-verify it against current `origin/main` in a fresh worktree; other merges often fix part of it.
- **Environment setup**: set up only what the ticket's scope needs, reading `docs/agents/build-thread-setup.md` before installing anything.
- **Tests**: focused tests only: the files and areas the change touches, guard tests, and files that reference what changed.
  The full suite (`python3 scripts/run_guard_tests.py -s scripts -p 'test_*.py' && python3 scripts/run_guard_tests.py -s template/scripts -p 'test_*.py'`) is Main Health's job; run it on a build thread only when genuinely needed, saying why in the status first.
  The `Tests:` field records `<module>: baseline <pct> → branch <pct>` for each touched module, or `n/a — no code touched`.
  "Not lowered", "held" and "scoped, not comparable" are not SDLC-100 records, and a PR whose `Tests:` line uses one in place of the figures does not satisfy the field.
- **Reuse before you write**: before adding a helper, renderer, writer, check, mapping or hand-built data shape, search the codebase for an existing one that serves the same concern and reuse or extend it; a deliberate second copy states its reason at the site (`docs/principles.md`, "Don't repeat yourself"), and `/code-review`'s Standards axis checks it.
- **Cost**: delegate mechanical sub-tasks (renames, stale-assertion sweeps, bulk find-and-fix, simple lookups) to mechanical-tier sub-agents.
  Do the substantive work and the self-review yourself, on build-tier.
- **Model**: pass the tier's model explicitly on every sub-agent dispatch, review sub-agents included (`.forge/model-tiers.md`, "Dispatching a sub-agent"); a dispatch that names none runs on the session default.
