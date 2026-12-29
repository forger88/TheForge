# The review gate is self-review (Never)

The merge gate is the builder's own review of the diff, proportionate to the change.
No review by another thread or a human is required before merge; the post-merge review is the independent second review (`.forge/post-merge-review.md`).
A sub-agent a parent thread starts on a builder's behalf, when the builder has no sub-agent tool of its own, stands in for the builder's own sub-agent and is not a review by another thread ("A builder with no sub-agent tool asks its parent for the review," below).

## Full gate and light gate

The **full gate**, the default, is `/code-review`'s **Standards** and **Spec** axes, each run by a clean-context sub-agent the builder starts and each reading the actual diff, followed by the mandatory self-review step (`.forge/self-review.md`).
It always applies to a change to code, tests, scripts, a requirement or spec, an agent instruction or skill, or text carried in the project settings (the coordinator-core snippet).
This always includes any edit to the requirements specification file, status lines and summaries included.
That file needing no owner approval for a non-wording edit (`.forge/requirements-driven-changes.md`) settles the approval question, never the review-gate question.

The **light gate** is the self-review step alone, only for a change meeting every one of these conditions: a prose-only doc edit, changing no rule, requirement or behaviour, and touching no text carried in the project settings (the coordinator-core snippet).
A change that does not clearly meet every light-gate condition, including one that seems to meet some conditions of each gate, gets the full gate.
A changed file that `scripts/check_review_gate.py`'s `is_light_gate_eligible` rejects is never a prose-only doc edit for this purpose, whatever the edit inside it reads like; `DISQUALIFYING_DOC_PATTERNS` in that script is the one list of which paths these are, never restated in prose here.
The gate is chosen by running that check against the PR's changed-file list, not by judging the edit's content.
A pattern in that list that looks wrong is fixed by its own full-gate PR to the list, never argued past when choosing the gate for an unrelated change.

`.agents/skills/build-thread-brief/SKILL.md`, "Review gate", is the one copy of this split, kept current there.

## An exemption must be quotable, or it does not exist

An exemption from Standards/Spec review or the mandatory self-review step applies only if this exact file states it, in those words; a thread that cannot quote the sentence granting one does not have it, whatever tier, SDLC statement or prior practice it cites.
The full and light gates are the only two paths, apart from the small-fix lane's resumed review ("The small-fix lane" below) and the one donation exemption for a change reviewed once in the primary repo ("A donation pull request in a companion repo" below), and nothing else shortcuts either axis.

## A mechanical check backs up the gate choice, never the other way round

`scripts/check_review_gate.py`, run by the always-on `review-gate-check` PR check, reads a PR's body and changed-file list, fails a body that lacks or leaves unfilled any field of `.github/pull_request_template.md`, and fails unless the `Review:` field clears the gate those files require.
From the date set in the script, it also fails a `Process:` entry that is neither a numbered `SDLC-` statement nor `none` on a PR that changes a path the template's `Process:` field names, and a `Tests:` entry that lacks a `<module>: baseline <pct> → branch <pct>` entry for a changed module the coverage baseline lists, so an `n/a` cannot stand in for either.
It recognizes only the full-gate and light-gate shapes above, the small-fix lane's `resumed` shape and the donation shape below, so a `Review:` line citing any other exemption fails unless it independently satisfies one of them, and an invented exemption fails closed without being anticipated by name.
It judges a donation's shape (role, branch, file list), never its file contents, which `donate.py` and the companion pre-merge script compare byte for byte (a withdrawn path is checked for absence instead).
It fails any Standards or Spec entry containing `builder's own` or `no sub-agent tool`, the wording below for an axis the builder reviewed itself, so that axis cannot clear the full gate; a real sub-agent's entry never uses either phrase, even to negate it.
It also fails a Standards or Spec entry, other than the light gate's `n/a`, that does not record `clean-context` (or `clean sub-agent`), so an axis reviewed only in chat cannot clear the full gate.
From 2026-12-27 it also fails a clean-context Standards or Spec entry whose performer slot does not name `sub-agent <id> of <session>`, so the keyword alone, or an unrelated sentence that happens to contain it, cannot read as a recorded reviewer; nothing reads the session part, a slot naming several sub-agents names each as `sub-agent <id> of <session>`, and a `resumed` entry on a lane PR is held to the lane rules instead.
On a PR with a `Lane:` line it also accepts `resumed` in place of `clean-context`, and the pre-merge wrapper exempts a `resumed` id from the cross-PR reuse check for that axis only on the original PR or its lane chain, and not on a fresh round.
It fails such an entry that has `awaiting`, `not yet run` or `yet to (be) run` anywhere in it, unless its performer slot already names a sub-agent by id, so an axis still waiting for its reviewer cannot clear the full gate.
From the date set in the script, it also fails a Self-review entry that lacks a `1 guards:`, `2 dependents:`, `3 old behaviour:`, `4 class:`, `5 reuse:` or `triggers met:` clause, or that gives an empty clause or an `n/a` with no reason, so a partial self-review cannot read as a complete one.
From the date set in the script, it also fails a Self-review entry whose performer slot records both `builder's own` and `clean-context`, so a builder's own review cannot read as a clean-context one.
From the date set in the script, it also fails a PR whose Self-review `1 guards:` clause names a guard while `Evidence:` has no `Rule list (before fix):` block, or has an entry in it without `→ red:` and a test id, so a guard change cannot merge without its rule list.
From the date set in the script, it also fails a PR that claims a guard, through a `Rule list (before fix):` block or a Self-review `1 guards:` clause that is not `n/a`, when the Standards entry has no `guards: <n> neutered, <r> red; green: ...` clause, when `n` is below the rule list's entries, or when `r` is not `n` minus the green rules, each green rule needing `equivalent:` and the inputs checked.
A clause with a `checked: <rule> | <rule>;` sub-clause before `green:` records a sampled Standards review instead: the items must number `n`, and `n` must reach the sample floor, every entry marked `manual` or `(added after fix)` plus at least 2 of the rest (all of them when 3 or fewer).
Each item must name exactly one entry of the rule list, as whole words in its rule text, no two items may name the same entry, and every `manual` or `(added after fix)` entry must be named.
The check cannot tell that the sample was the reviewer's own pick, nor that a failed sample was followed by the builder's full re-run and a fresh reviewer's full re-neuter; those stay the merger's and the post-merge review's.
From the date set in the script, it also fails a PR whose `Security docs:` field is missing, is `none matched` while `scripts/threat_model_match.py` matches threat-model rows by changed path or identifier, leaves a matched row unnamed (a `fold` names none), is not a delta, citation correction, design-exit or fold when the PR changes a file under `docs/security/`, or names a delta or fold performer that is not a design-tier sub-agent distinct from the Standards, Spec and Self-review performers.
It fails one without such an id that denies a clean-context review through a negation (`no`, `not`, `without`, `never`, an `n't` word and similar) within four words before the phrase and in the same clause.
Known residuals: an entry that mentions the phrase without negating it still passes, as does a negation placed after the phrase or outside that vocabulary.
A performer slot that names a sub-agent by id exempts its entry from both the waiting-words check and the denial check, so `not yet run` after an id passes.
It also fails an accepted Standards, Spec or Self-review entry whose performer slot names no tier, or claims design-tier or review-tier beside a model family that `.forge/model-tiers.md` maps only to other tiers, or names any one sub-agent id in the performer slots of two of the three entries, reading every id in a slot; it reads the mapping from `.forge/model-tiers.md` and fails closed when that file names no family.
From the date set in the script, it also fails a full-gate PR whose Self-review performer slot names mechanical-tier and no other tier, or names only a model family that file maps to mechanical-tier alone, because the mandatory self-review runs at build-tier or above (`.forge/orchestration.md`, "Capability tiers").
It cannot tell whether a recorded review really ran; that is the merger's check below, and the post-merge review's.
The pre-merge wrapper, `scripts/check_review_gate_premerge.sh`, also fails a Standards or Spec sub-agent id that names a Standards or Spec performer on one of the 20 most recently updated closed PRs (its `CROSS_PR_HORIZON`), so a sub-agent reused across PRs cannot read as clean-context.
Reuse beyond that horizon, or an id reworded between PRs, is seen only by the post-merge review.
It exists because real self-merges have cited review-gate wording that didn't hold up, from a drafting-time misjudgment about which gate applied or whether an exemption existed, not an ambiguous rule.
It backs up the builder's gate choice rather than redefining it: this file's rule is what the check implements, and a check *looser* than this rule is the bug.
Where the check is *stricter* than a builder's reading of this file, the full gate applies until a PR changes the check's own list (`A change that does not clearly meet every light-gate condition ... gets the full gate` above).
The merger runs `origin/main`'s own copy of this check against the PR's current body and full changed-file list before merging, per `implement-with-merge` step 3 — the authoritative text of that procedure.
`scripts/check_review_gate_premerge.sh [PR_NUMBER]`, run from `origin/main`'s copy (the full command is in `implement-with-merge` step 3), reads the PR from GitHub and the checker and its inputs from the local `origin/main` ref, and prints the commit it graded against and the head SHA to pin the merge to.
It also runs `origin/main`'s own forge-overrides-log check against the PR head, so an unlogged edit to a forge-owned file stops the merge even where no pre-commit hook ran.
A failed fetch of `origin/main` warns and grades against the existing ref, and a missing ref stops the merge.
A merger who assembles the body and changed-file list by hand instead risks a truncated listing, such as a diff-based name list, silently dropping a disqualifying file.

**A guard-script change runs `guard_rules.py` before merge (root-only, not shipped in `template/`).**
`guard_rules.py` stays root-only in this repository, so this paragraph describes a capability `.forge/review-gate.md`'s own template copy does not carry and never will while that stays true (`docs/forge-overrides.md`).
When a PR changes a Python guard script under `template/scripts/` or root-only `scripts/`, `scripts/check_review_gate_premerge.sh` fetches `origin/main`'s own copy of `guard_rules.py` (never the PR branch's, which a weakened change could have edited), checks out a throwaway worktree at the PR's exact head SHA, and runs it there with `--base` set to the same merge base the rest of the gate grades against.
A changed-line rule that stays green, or a run the wrapper cannot make (no worktree, no fetch), refuses the merge the same way a failing `check_review_gate.py` run does.
`check_review_gate.py` itself also fails, feature-detected on `guard_rules.py` sitting beside it, a guard-script PR whose `Evidence:` line does not carry the helper's own one-line summary (the `"guard-rules @ <sha> (base <sha>): ..."` shape `guard_rules.py --list` and a real run both print), so running the helper by hand before opening the PR, per `CLAUDE.md`'s "Run the guard-rule helper on a guard script change", still produces the one text both checks look for.
The helper's `--evidence` option, which `scripts/check_review_gate_premerge.sh` passes the PR body, also refuses the merge when a rule it can only list (a regex quantifier, a module-level literal constant, a computed `.strip` argument) has no `<file>:<line> → red: <test id>` entry on `Evidence:`.
This run stays the mechanical floor whatever sample the Standards reviewer took: it covers every rule of a guard-script PR.
It reuses a rule only when an earlier run of the same `guard_rules.py` copy already showed it red on the same head, merge base and tests, a record kept under the merger checkout's git directory and never in the head worktree.
A record is an unsigned local file whose key every input of is computable from the repository, so PR-head code that runs at one head can plant records for a later head that was never graded, and the first gate run on that head then reads them as red.
The owner accepted that exposure, which needs code written on purpose to plant false records, and the cache is sound with honest inputs (`docs/security/threat-model.md`, T44a and the section 10 row for the merge-time `guard_rules.py` run).
At a new head it replays a rule by rerunning the one test that failed for it before, and counts it red only when that test passes unneutered and fails with the rule neutered.
A rule is identified for that replay by its enclosing function's code, not its line number, so an unrelated edit keeps it and an edit to its own function does not.
A green, a timeout and a manual rule are never reused.


## A donation pull request in a companion repo

A donation pull request is the one change that carries no Standards, Spec or Self-review entry: `donate.py` opens it to copy files the primary repo already reviewed under its own gate (SDLC-124).
Its `Review:` field reads `Review: donation; <reason>`, and `donate.py` writes the reason `reviewed once in the primary repo (SDLC-124)`.
The gate accepts any non-empty reason, because the role, branch, file list and byte comparison below bound the exemption, and the reason carries no weight in the grade.
The gate accepts a `Review:` field of that shape only when the repo's role is `companion`, the head branch starts `forge-donation/`, and every changed file is on the primary's `.forge/donated-files.txt`, either listed there or withdrawn by a `!<path>` line.
Before it merges, every listed changed file equals the primary's `origin/main` copy byte for byte, and every withdrawn file is absent from both repos.
`donate.py` checks this before its own merge (the copy pull request's check leaves the withdrawn files out, since only the later withdrawal removes them), and the companion's `scripts/check_review_gate_premerge.sh` checks it for any other merge.
`donate.py init`'s first PR, which also carries the companion's seed files, is not exempt, and neither is any PR carrying a file that is neither donated nor withdrawn.
A withdrawal is its own pull request, opened only after the copy pull request has merged, so the companion's own copy of the checkers, which it donated itself, already understands a deletion.
A build thread never writes the donation field.

## Skills are used, never substituted

If the harness does not hand you a skill named here, find it under `.agents/skills/` and read its `SKILL.md`.
Never skip a gate step silently, and never merge a full-gate change on an inline read of the diff in place of the directed review skills.
Every skill the process directs to be used is used.
Failing to find a skill you were told to use is a hard stop: do not proceed, substitute your own version, or skip it; ask the coordinator, who escalates to the owner if it cannot be resolved.

## A clean-context review needs a sub-agent that really ran

A clean-context sub-agent is one actually started for that axis, by the builder or on its behalf by the thread that started it, with the harness's sub-agent tool (an Agent or Task tool, or its equivalent), or a fresh thread started for that axis alone.
A builder with no such tool cannot run the full gate's Standards and Spec axes itself, a hard stop like a missing skill: it says so on the PR and hands the axes to the thread that started it (next section), never reviewing the diff itself in their place.
A `Review:` entry never calls an axis clean-context, or names a sub-agent for it, unless one was actually started for it.
A review the builder did itself is recorded as the builder's own (for example `builder's own, no sub-agent tool available`), and a full-gate PR whose axes did not run in real sub-agents does not merge until a session that can start them runs them.
A sub-agent is started for that axis on one PR alone: it is never reused, continued or handed a batch across PRs, even sibling PRs merged minutes apart, because a sub-agent that has reviewed one PR carries that review into the next.
The one exception is the small-fix lane, which resumes the original PR's reviewer on a fix to that PR ("The small-fix lane" below).

## The small-fix lane (Default)

A small fix to a recently merged change may take the small-fix lane (SDLC-125).
The PR carries a `Lane: small-fix of #<n>` line naming the original PR.
The fix qualifies only when every one of these holds:

- it fixes a finding or bug in the original PR, which merged within the last 14 days and is not itself a lane PR, or in an earlier lane PR in that chain, in which case `Lane:` still names the original;
- every changed file is one the original PR changed (or its template twin), a test named for one of those modules, `docs/forge-overrides.md`, or `docs/security/threat-model.md` with `Security docs:` rows that are a subset of the original's;
- at most 80 changed lines fall outside tests;
- it changes nothing on the owner's approval list (`.forge/process-and-evidence.md`), adds no hook, workflow, dependency, new guard script or new threat-model row, and is a two-way door;
- it is not light-gate eligible, since the light gate already covers such a change.

`scripts/check_review_gate_premerge.sh` checks the age, the lane-original, the footprint, the size and the `resumed` ids mechanically (`scripts/check_review_gate_lane.py`); that it fixes a finding or bug, the approval-list, hook, workflow, dependency and door conditions, and that the light gate does not already cover it are the builder's and the merger's judgement.
A lane fix is built by the thread that built the original change where that thread is still open, and the full gate still applies, scoped to the fix.
Each of Standards and Spec is run by the sub-agent that reviewed that axis on the original PR or an earlier lane PR in its chain, resumed with the finding ticket and the fix's diff only, and its entry records `resumed` with the id it carried there.
Where that sub-agent cannot be resumed, a fresh clean-context sub-agent reviews the fix and its interaction with the change, briefed with the finding ticket, the fix's diff, and the original PR's `Review:` and `Evidence:` lines, never the whole original change again.
Every third lane PR in a chain against one original takes fresh sub-agents that never saw the original, and the check refuses `resumed` on that round.
A `resumed` sub-agent is exempt from the cross-PR reuse check for its own axis, on the original PR and its lane chain only.
The Standards `guards:` clause covers only the rules the fix's changed lines add or touch, never the original PR's whole rule list.
Each self-review core item is scoped to the fix, and a trigger the fix does not touch reads `n/a (unchanged since the original PR)`.
Security rows carry over from the original PR; a row the fix makes untrue is updated by the original PR's delta performer resumed, or by a fresh design-tier sub-agent, briefed with that row and the fix only, and a row still true needs none.
A change that fails any condition takes the ordinary full gate.

## A builder with no sub-agent tool asks its parent for the review

A builder's parent is the thread that started it: the build thread that dispatched it as a sub-agent, or the coordinator that started it as a thread.
A builder that cannot start a clean-context sub-agent for an axis neither merges nor hands its PR on to be merged until that axis has run.
It opens its PR unmerged, writes each axis it could not run on the `Review:` line as `awaiting independent review, requested from <its parent>`, and asks its parent, in its hand-back or a message, for an independent review of that axis, naming the PR, the ticket or design-doc slice that is its spec, and the planned `Evidence:` list.
The parent starts one clean-context reviewer per axis, per PR (a fresh sub-agent, or where it has no sub-agent tool a fresh one-off thread), briefed with that axis's prompt from `.agents/skills/code-review/SKILL.md` and no history of the build.
The parent never reviews the diff itself in a reviewer's place, and never merges, or lets anyone merge, before those reviews have run.
A parent that cannot start a reviewer asks its own parent the same way; the coordinator, at the top, escalates to the owner.
These parent-started sub-agents stand in for the builder's own: they satisfy the merge gate the same way a builder's own clean-context sub-agents would, and no review by another thread beyond them is required before merge.
Must and Should findings are fixed before merge, by the builder if still reachable, otherwise by the parent or a build-tier sub-agent it starts, and the mandatory self-review then runs on the final diff, after the axes (`.forge/self-review.md`).
Each review is recorded on the PR's `Review:` line before merge: its performer (`sub-agent <id> of <session>`, or the review thread's own `<session>`), its tier, `clean-context`, what it found and how each finding was addressed.
A review recorded only in chat, a progress post or the merge message does not count.
Whoever merges a PR another thread or sub-agent built, a parent included, owns its gate: before merging, it re-reads the current `Review:` line, confirms Standards, Spec and self-review each record a review that actually ran, runs any missing step rather than merging past it, and runs `scripts/check_review_gate_premerge.sh` from `origin/main`'s copy, which grades the PR's current body and changed-file list.
A thread handing builds to sub-agents with no sub-agent tool briefs each to stop after its tests and hand back for review, rather than finding the gap at merge time.

## A review record names its performer's real tier

Each `Review:` entry names its performer's tier in the performer slot, the entry's leading performer, tier, model and context fields, which end at a semicolon, a colon followed by a space (other than after `model`), a full stop followed by a space (other than in `e.g.` or `i.e.`), or a spaced dash (` -- `, ` - `, ` – ` or ` — `, the template's own) whose next field is not a tier, model or context tag, except that a record whose context tag falls within its first five dash fields is read whole up to the tag, including a second tier field, and the slot holds at most one model field.
A performer's `<session>` is the harness's link to the session where it gives one, else `local session <session id>`, the identifier the harness itself reports for the session as one token, never a label the builder chose; the check reads the sub-agent id, tier and model, never the session, so both forms are graded alike.
That tier is the one the performer actually ran at, by `.forge/model-tiers.md`'s mapping for the model it reports, never the tier of the thread that started it.
A sub-agent running on a build-tier model records build-tier, whatever tier the thread that launched it runs at.
Standards, Spec and the self-review each have their own performer, and one sub-agent never records two of them (SDLC-098).
A builder running at mechanical-tier on a full-gate PR hands the self-review to a build-tier sub-agent it starts for that PR alone, and records that sub-agent as the Self-review performer, because the self-review runs at build-tier or above and the review-gate check fails a mechanical-tier one (SDLC-010).

## Triage findings by MoSCoW

Classify every finding Must, Should, Could or Won't, using `.agents/skills/code-review/SKILL.md`, "Triaging findings (MoSCoW)".
Push fixes only for Must and Should; a Could or Won't gets a one-line reply on the PR explaining the call.
A Must about a guard or invariant is verified by showing its test goes red with the guard removed.
A deferred or out-of-scope gap gets an explicitly filed follow-up issue referenced in the PR body: a `needs-decision` ticket for the owner, or a `deferred-arch-finding` when weak, never a ticket queued for building on its own (SDLC-116).

The PR's description records what each axis and the self-review found and how each finding was addressed, and its `Review:` line who performed each review and at which tier.

## Fix the class of bug, not just the flagged line

Any finding (a review comment, a self-review, a test failure) that is an instance of a pattern is fixed everywhere the pattern occurs: grep the whole relevant tree, tests included, before calling the fix done.
A PR fixing a finding or bug lists the class's members from the authority that defines them (the code that handles the cases, or the list, schema or specification defining them), not only the finding's examples, and names each one checked on its `Evidence:` line with that source.
The builder draws the list up before the code review runs, so the Spec axis can check it; if self-review adds a member, a fresh Spec sub-agent checks the updated list before the PR opens.
Then re-read the fix, hunting for the same shape nearby and for the new edge case the fix itself introduces.

## Who merges

Whether a PR merges autonomously once it clears this gate depends on the skill invoked: `implement` builds and reviews and leaves the merge to a human, while `implement-with-merge` also merges.
