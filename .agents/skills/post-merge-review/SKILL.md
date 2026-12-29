---
name: post-merge-review
description: "The post-merge re-review procedure for forger88/TheForgeStaging: re-reviewing every merged PR at review-tier from the `reviewed` marker branch forward. Use when running a post-merge review pass, or when told to re-review recently merged PRs."
disable-model-invocation: true
---

# Post-merge review

This is the project's second review: a re-review, at review-tier (`.forge/orchestration.md`; `.forge/model-tiers.md` for the model), of every PR merged to `main`.
It catches what a per-PR diff review structurally can't see: cross-PR, migration and resource-exhaustion-under-execution bugs that show only across several merged PRs.

**The post-merge review tracker #60** holds the run log (SDLC-095): one archive comment per run, naming the commit it reviewed up to and the findings it filed.
The review's watermark is the `reviewed` marker branch (SDLC-120), not a line on the tracker, and each run's findings are issues labelled `post-merge-finding`.
This file is the single source of truth for the procedure; don't copy it into the issue body, where size limits and edits lose it.

**This is file-only**: a run opens issues and never opens fix PRs.

## The markers

Four branches, each moved only forward by `scripts/markers.py` with an ordinary push (SDLC-110, SDLC-120 to SDLC-122):

- `reviewed`: the newest commit on `main` up to which a run covered every commit.
- `review-clean`: the newest commit at or behind `reviewed` with no open Must, and no open Should that is not parked, raised against it.
  A closed `needs-decision` finding the owner decided, with separate follow-up tickets and no PR of its own, stops blocking once a trusted `<!-- post-merge-decided-via issues=A,B -->` comment names those follow-ups and every one is closed with its fix on `main`.
  Main Health posts that comment with `record-decided-via` (step 9).
- `green`: the newest commit whose full suite passed (`.agents/skills/watch-main-ci/SKILL.md`).
- `clean-green`: a `review-clean` commit whose own suite passed.

A missing marker means none yet; until `reviewed` first exists, `markers.py window` reads the tracker's old `**Watermark:**` line, so that line stays in the body until then.
There is no per-PR note: the window is every first-parent commit after `reviewed` (`python3 scripts/markers.py window`).

**Trust a finding or fix marker only when its issue body or comment has `author_association` `OWNER`, `MEMBER` or `COLLABORATOR`.**
On a public repository anyone can comment, so an untrusted marker could hide a finding or claim a fix; `markers.py` filters the same way and fails closed on a labelled issue with no trusted marker.

## Grading rules

- **Grade against the project's real scale and tenancy, never the demo's.** Never downgrade an authorization, isolation or cross-tenant finding because "only one tenant exists today" or "it looks fine for one user"; grade it against what the requirements say the system must support.
- **For any test asserting a security guard, permission check or other invariant (new or pre-existing), check that it actually fails when the guard is removed or neutered.**
  Verify it directly (comment out the guard, re-run, confirm red, restore it) rather than judging it plausible; a guard test that can't fail this way is a Must finding.
  When the guard is made of several rules (a skip list, an exemption list, a threshold, a fallback path) sharing one test file, check every rule the file claims to cover, not just one: neuter each rule on its own, drawn from the guard's own code rather than guessed from the test file's intent, and confirm a test goes red each time before restoring it.
  One red mutation proves only the rule it removed; crediting the whole file from it is itself the Must finding (`.agents/skills/tdd/SKILL.md`, "Guard-removal verification").
  A regular-expression mutant that changes no real input's result is a Could, a one-line note in the run's archive comment with no ticket; one that changes the result for any real input stays a Must (`.agents/skills/code-review/SKILL.md`, "Triaging findings (MoSCoW)", which defines a real input).
- **Concurrency and lifecycle checklist.** Whenever a surviving line touches connections, pools, background tasks, sockets, locks, slots or claims, or per-session or per-connection cached state, run `.agents/skills/self-review/SKILL.md`'s "Concurrency and lifecycle (triggered)" against the surviving lines; its item 6 applies to every pending operation those lines add, not only a client await.
- **Governed artefacts.** A surviving line in a file the artefact map lists (`.forge/agent-skills-and-reference.md`, "Artefacts and the skills that govern them") is checked against that file's governing skill, and its own Conventions section where it has one, as the self-review does (SDLC-119); a Conventions line contradicting the skill is a finding, and a break in form alone is a Should, never a Must, since nothing is broken.
  A surviving line in `docs/security/threat-model.md` that its PR claimed as a citation correction is checked against `security-docs`' "Citation corrections (no mode)" section; a line outside that definition is a Must, since it is a design-tier edit made below tier.
- Everything else follows the MoSCoW definitions in `.agents/skills/code-review/SKILL.md`.

## Security axis

Each pass also reviews every surviving line through STRIDE (Spoofing, Tampering, Repudiation, Information disclosure, Denial of service, Elevation of privilege), against `docs/security/threat-model.md` and every other doc under `docs/security/`, alongside the grading rules above.
For every surviving line, ask:

- did it add attack surface (a new endpoint, tool, input path, external call, stored data or secret)?
- did it weaken a control one of those docs names?
- did it make a statement in one of those docs untrue?
- did it skip the Security part of its design-exit Structure guidance or its design-doc slice's threat-model delta?

**The reviewer finds gaps and doesn't fill them.** Findings use the same MoSCoW triage and themed-bundle filing rules as every other finding (step 6); a Must about a security control still gets its own ticket, never folded into a bundle.
Distinguish three shapes of finding:

- The **code** is the problem (a weakened or missing control, new attack surface the threat model doesn't cover, a skipped Security part): grade and file it like any other finding.
- A **security doc** is the one out of date (the code is fine, but a doc's statement about it no longer holds) and the third shape below does not apply: file it as a **Should** (nothing is broken) whose ticket points at `.agents/skills/security-docs/SKILL.md`'s reconcile mode.
  A finding that is only a stale citation, with the cited thing unchanged, may instead be ticketed as a build-tier citation correction (`security-docs`' "Citation corrections (no mode)" section).
  The pass never edits the doc itself, the same as it never edits code; bundle it with the run's other Should findings.
- A **below-tier rewrite** is a surviving `docs/security/` hunk that changes a control, a threat or gap row, an accepted set or a cited mechanism and has no legitimate source.
  Look for the source in the merged PR's `Security docs:` field and in its Self-review `triggers met:` clause (`security-doc hunks transcribe <source>`).
  A legitimate source is one of these: the design-exit pass id from the ticket's Structure guidance; the design-tier sub-agent that wrote the hunk as a delta on a build PR (`security-docs`' delta mode); the design-tier fold or reconcile sub-agent; the delta performer on a small-fix lane PR (the original PR's performer resumed, or a fresh design-tier sub-agent); or `citation correction`.
  A hunk with none of these is a **Must**, even when its wording is accurate against the code.
  This overrides the Should rule above for that hunk, as `security-docs` says a below-tier edit of that kind is out of bounds.
  The ticket points at `security-docs`' reconcile mode so a design-tier sub-agent re-derives it, and the Must gets its own ticket, never a bundle.

Name this axis explicitly in each review sub-agent's brief (step 4); a brief that omits it gets a review that skips security entirely.
Record in the run's archive comment (step 7) which `docs/security/` files were checked.
The archive comment also notes each small-fix lane PR in the window (`Lane:` line) and the original it fixed; a `resumed` reviewer is graded like any other on the fix.

**Merge-written text is in scope too.** A PR's title and description, the commit messages a squash or merge writes, and each commit's author/committer identity never appear in any file's diff, so step 3 never sees them.
For every PR in the window, read its title and body and, for its landed commits, each message and identity (`git log --format='%H%n%an <%ae>%n%cn <%ce>%n%B%n---' <window>`; the `---` line separates commits, since `%B` can contain blank lines), and ask: did any of it disclose something that shouldn't be public (a personal address or name on an author/committer line, not only in a message body), or put a closing keyword next to the wrong issue or PR reference?
Grade a finding here like any other; fixing text already on `main` (editing a PR body, a history rewrite) is the project's call, and this pass only files it.

## Cadence

Run a pass after roughly every 10 PRs merged to `main`, and at least every 2-3 days of active development, whichever comes first.
The Main Health thread runs this on its own routine (`.agents/skills/watch-main-ci/SKILL.md`, Routine 1), skipping a firing when `reviewed` already equals `origin/main`, plus on request near the end of a feature pipeline or remediation epic, and whenever a feature's `Post-merge review pass for <feature>` ticket is unblocked.
A routine run whose window already covered every terminal slice of a feature closes that feature's pass ticket instead (step 10), so no separate pass runs for it.
Every 5th pass (run number divisible by 5) also runs step 5a's tautological-test sample, behind its own owner gate.

**Find the window**

```
python3 scripts/markers.py window
```

It prints the first-parent commits after `reviewed`, oldest first.

## Procedure

The pass reviews files on current `main`, not PRs, so nothing gets reviewed twice and nothing dead gets reviewed:

1. Run `python3 scripts/markers.py window` for the commits to review (the same as first-parent `git log <window>`), where `<window>` is `origin/<window>` once `reviewed` exists (`git fetch origin main reviewed`), and `<first>^..origin/main` before then, with `<first>` the window's first line.
   **Resolve each commit in that window to its PR with `scripts/detect_pr_for_commit.py forger88/TheForgeStaging <sha>`, never by parsing its title or message** (a custom squash title with no `(#N)` suffix would read as a bypass).
   It runs the `merge_commit_sha` lookup (`gh api repos/forger88/TheForgeStaging/commits/<sha>/pulls`) and exits 1, flagged, only when no PR matches *and* the committer isn't GitHub's own merge identity (`GitHub <noreply@github.com>`/`web-flow`).
   A flagged commit is a real direct-to-main bypass: file it as its own `needs-decision` finding, never folded silently into this run's window.
   Re-review **every** PR in the window; this pass exists for cross-PR bugs a per-PR review can't see.
2. Build the file set: for every PR in the window, list the files it touched, and take the union across all of them, deduplicated.
   This is the review surface for this run; nothing outside it gets touched.
3. For each file in that set, run `git blame origin/main` on it and keep only the lines whose blamed commit belongs to one of this run's PRs (cross-reference the commit against `git log origin/main --format='%h %P %s'` for the PR's merge or squash commit).
   These are the **surviving lines**, the only ones any in-window PR still contributes to that file today; lines a later, out-of-window commit has since replaced are superseded and never reviewed.
   - In a shallow clone, `git fetch --unshallow` first; a shallow boundary grafts some merge commits as parentless roots and drops their blame entirely.
   - If a file has zero surviving lines for every in-window PR that touched it, record that in the archive comment (step 7) instead of reviewing it.
   - A two-parent merge commit's own file-change set is `git diff <parent1> <parent2> --name-only`, not `git show`, and blame on a line it brought in may attribute to one of the merged branch's own commits, which still counts as in-window.
   - Squash-merged commit subjects may carry the ticket number rather than the PR number; resolve a squash commit to its PR via the API, the same lookup step 1 uses, rather than trusting the number in the subject.
4. Batch by subsystem (each top-level source area, tests, infrastructure, docs), not by PR order, so each reviewer keeps one coherent area of context.
   Run one research-only reviewer per batch, dispatched in parallel where the harness can, at review-tier; the coordinating thread running the pass stays at build-tier.
   Every dispatch passes the tier's model explicitly (`.forge/model-tiers.md`, "Dispatching a sub-agent"); a dispatch that names none runs on the session default.
   A batch that is purely mechanical (docs-only, small verbatim extractions) can instead be dispatched at mechanical-tier; substantive batches default to review-tier.
   - Each review sub-agent **must report which model it actually ran on**; don't trust a tier alias silently.
     It also writes its report incrementally to the working folder (the harness's shared project folder) as it goes, so a restart mid-batch doesn't lose the work.
   - Every review-tier reviewer's brief opens with this tier gate, the first thing the sub-agent does, before any batch content.
     It is this skill's own version of `.forge/orchestration.md`'s "Tier gate", because `get_session` with no id reports the orchestrating session's model, not a sub-agent's (owner decision, #557); a mechanical-tier batch, dispatched at that tier on purpose, carries no gate:

     > Before any other work, state the model actually serving this turn, read from your own system prompt, and check it against what `.forge/model-tiers.md` maps this tier to.
     > This self-report is the check and the recorded evidence; `get_session` with no id reports the orchestrating session's model, not yours, so don't use it to decide whether to proceed. If you call it anyway and it disagrees with your self-report, note the mismatch in your report without acting on it.
     > If your self-reported model is below the mapped model, do no other work on this ticket or stage: report to the coordinator and the owner that this thread must be restarted on the right model, and stop there.
     > A thread cannot switch its own model, which is why the gate stops and reports rather than continuing or switching itself.
     > Running on a model above the mapped one is not a problem: note it in one line and proceed.
   - Give each reviewer: its batch's file list; each file's surviving-line ranges and which PRs contributed each range; the contributing PRs' unresolved review threads for those ranges, to verify independently rather than trust; the MoSCoW definitions, the grading rules and the security axis above, naming the security axis explicitly; for each file in its batch that the artefact map lists, its governing skill and the form-rule sections the row names, naming this check explicitly; an instruction to review each file exactly once, covering every surviving line and crediting each finding to the PRs whose lines it falls in; an instruction to confirm every finding is still present on current `origin/main`, cite file and line, and include a repro where feasible; and an instruction not to post anything or edit any code.
   - If no sub-agent dispatch is available, don't silently substitute a single-session partial pass: the archive comment says exactly which files and subsystems were covered and which were left, and step 9 pushes nothing.
   - **Merge-written text is its own batch**, since it isn't file-scoped and splitting it would review it several times over: one review-tier reviewer gets every in-window PR's title and body plus `git log --format='%H%n%an <%ae>%n%cn <%ce>%n%B%n---' <window>`, the security axis's merge-written-text question, naming author and committer identity explicitly, not only the message body, and the same MoSCoW and grading rules.
   - **Dispatch each batch against its own private worktree**, never the thread's shared checkout, whenever a local full-suite run or another batch might be running there.
   - **The window can grow mid-run.** Before filing or advancing `reviewed`, re-fetch and compare the window with what every batch actually covered.
     Either check a small, well-understood gap directly, or leave substantial newly merged PRs for the next pass; either way, never advance `reviewed` past a PR no batch covered.
     When a finding might already be fixed by a newly merged PR, re-verify against the live `origin/main` tip before filing.
5. Before filing, spot-check every Must and a sample of Shoulds against the code.
   When `main` is red, run the one test that covers the finding by itself before briefing reviewers on it; a single test run in isolation can implicate a different test than a fuller run does.

5a. **Tautological-test sample (every 5th pass).** Runs only when this pass's run number is a multiple of 5; otherwise the archive comment says "5a: not due".
    This step never gates or delays `reviewed`, and a declined or partial sample doesn't make the pass partial.

    1. **Select the sample.** List the test files added or modified in the window (`git diff --name-only --diff-filter=AM <window>` filtered to the project's test directories).
       Map each changed test file to the production module it covers (by naming convention, or by running that test file alone under coverage and taking the module with the most covered lines).
       Rank modules by test lines changed in the window and take **up to 3 modules**, including at least one per language when the window changed tests in more than one.
       An empty diff means "5a: no tests changed in window".
    2. **Owner gate.** Never run a mutation tool without checking with the owner first, every time (`.agents/skills/tdd/tests.md`).
       Before installing or running anything, put one decision card to the owner naming the modules, the sampled test files, the tool and version (`docs/agents/testing-tools.md`), and the time cap, with options "Run it" and "Skip this pass".
       Continue steps 6-9 without waiting.
       An answer of "Run it" before the next pass runs steps 3-5 below as an addendum; no answer by the next due pass means the sample lapses ("5a: no owner answer").
       Never run without a yes on *that pass's* card.
    3. **Run it** in a private worktree off `origin/main`, against a private throwaway database or fixture store created for this run and dropped afterwards, never a shared one.
       Check no local full-suite run is in progress, and don't start while step 4's reviewers are still running.
       Use the project's pinned mutation tool for each language, limited to the sampled module and its sampled tests.
       Bound each module to 20 minutes of wall clock and the whole sample to 60; a module that hits the cap is reported with partial counts and "timed out", not retried.
       If the tool cannot run the sampled tests cleanly, do 3 hand mutations for that module (mutate, run the one test, revert) and file one Should naming the test file; don't debug tooling inside a review pass.
       That fallback is still this owner-gated, module-wide sample, not the per-guard guard-removal check build threads do every ticket (`.agents/skills/tdd/SKILL.md`).
    4. **Decide what is a finding.** A sampled test that covers at least one mutant and kills none is a finding.
       Two tests at the same seam that kill exactly the same mutants are *candidates* for duplication, never a deletion order; keep the clearer one unless the other encodes a past regression.
       Surviving mutants no sampled test covers are coverage gaps, not findings; record only the count.
    5. **File and record.** Findings are Should by default, bundled by module area under step 6; a surviving test that claims to cover a security guard or invariant is a Must with its own ticket.
       The ticket carries the mutation evidence; the fix ticket rewrites or deletes the tests, never this step.
       Add a "5a sample" block to the archive comment: modules, tool and version, mutants generated, killed, survived and timed out per module, wall time, and findings with ticket links.

6. File the findings, bundled by theme rather than one ticket per finding:
   - **Must findings each get their own ticket**, kept apart from any bundle, so they stay fast to pick up, and every Must and Should ticket goes ahead of feature work (`.forge/orchestration.md`).
   - **Should findings are grouped by file or feature area into one ticket per theme for this run.** A theme is whatever natural grouping the run's batches produced; don't split a theme just to keep tickets small.
   - **A genuine open design question with no fix sketch gets its own `needs-decision` ticket for the owner**, instead of a bundle or a Could one-liner; the owner decides whether it is addressed or parked as a `deferred-arch-finding` under the architecture-findings epic #343 (`.forge/post-merge-review.md`, SDLC-039).
   - **If an open finding ticket already covers the same feature area, add the new findings to it as a comment** instead of opening a new ticket; the comment carries its own marker (below), since a ticket's severity is the highest marker on it.
   - Otherwise, create a new issue per Must or per theme, labelled `post-merge-finding` and `ready-for-build` or `ready-for-structure` per `docs/agents/triage-labels.md`'s routing criteria (on any doubt, `ready-for-structure`). Do not link it as a sub-issue of the tracker.
   - **Every finding ticket's body opens with `<!-- post-merge-finding severity=<must|should> against=<sha> -->`**, `against` being the oldest commit in the window the finding was raised against, so `review-clean` can tell what blocks it.
     Step 5a's findings and the merge-written-text batch's findings count too; a stage 8 finding or a builder's out-of-scope gap carries no such marker and is outside `review-clean`.
     A parked Should (`hanging` or a `deferred-` label) stops blocking; a parked Must still blocks.
     GitHub records no commit when a PR's closing keyword closes a ticket, so `advance-review-clean` derives the fix from the merged PR's own `Ticket:` line and its immutable squash commit message the next time it runs (TheForge's ADR-0017, decision 4), caching it as the same comment; a ticket whose merged PR's `Ticket:` line does not claim it is never derived, and is resolved by the owner on a decision card (step 9).
     The comment `<!-- post-merge-fix sha=<sha> -->` from a trusted author is what `review-clean` reads, and a closing commit on the `closed` event (a direct push to `main`) still counts.
     A closed finding the owner waived needs no fix: a comment from a trusted author (`OWNER`, `MEMBER` or `COLLABORATOR`), posted after the last reopen, that quotes the accepted waiver option the owner chose, or says a waiver was accepted on a decision card id, stops it blocking, with no record step and no extra ticket.
     A Must, or a Should not parked, closed as a duplicate keeps blocking until a trusted comment `<!-- post-merge-duplicate-of #<n> -->` names its original, and then only when that original is a finding closed with a fix on `main` that lands after the duplicate's own commit, which the duplicate takes (a duplicate with a fix of its own keeps it), or one that itself still blocks from a commit at or behind the duplicate's own.
     An unnamed, non-finding, parked or closed-without-a-fix-and-not-blocking original covers nothing, so the duplicate keeps holding `review-clean`; a Should closed as not planned never blocks, and a Should closed as a duplicate follows the same rule as a Must.
   - Every Must or Should ticket asks for the fix PR's `Evidence:` line to list by name the other members of the finding's class it checked, and the source that list came from (the code that handles the cases, or the list, schema or specification that defines them), not only the examples the ticket names.
   - **Check each finding for a forge-owned file** (`.forge/forge-overrides.md`): if its fix touches one, the ticket asks for a local fix, a logged override entry and an upstream back-port ticket filed alongside, with no "blocked by" edge on the upstream work (`.forge/post-merge-review.md`, "A finding is fixed where it was found").
     A finding with no live effect in the project is graded Could, not Should.
     A ticket waits on upstream only as that section allows, and its decision card says that waiting keeps `review-clean` where it is.
   - Could and Won't findings never get their own ticket; they go only in this run's archive comment as one-liners.
   - **Two or more filed findings with the same shape** (the same kind of mistake, wherever it sits): as well as filing them, name the skill whose instructions could carry a rule against that shape (the skill that wrote, reviewed or merged the code the shape recurred in), and put one decision card per shape to the owner naming that skill: "Strengthen `<skill>`" against "No, the tickets cover it".
     Put a principle forward instead, with the same card shape, only when no skill can plausibly carry the rule — the shape isn't about following a procedure a skill directs, but a standing fact about the codebase or domain itself — and say why on the card.
     If `docs/principles.md` already has a principle the shape breaks, ask instead whether that principle's enforcement should be tightened, the same as before.
     A yes to "Strengthen" is queued as a `ready-for-build` ticket whose build edits that skill's own file; a yes to "Add it as a principle" is queued the same way through `domain-modeling`. This procedure never edits a skill file or `docs/principles.md` itself.
7. After step 9's pushes, post one comment on the tracker #60 for the run, so it records what the markers actually reached: the per-PR verdicts (its verdict and which finding ticket it fed), the Could and Won't list, any same-shape card from step 6 with the owner's answer once given, which `docs/security/` files the security axis checked, and a **Reviewers** block.
   The Reviewers block has one row per batch, naming the subsystem (or "merge-written text" for that batch), the sub-agent's id, its tier, and the model it reported running on; this is the only place that detail lives, never the issue body.
   Lead the comment with the marker `<!-- post-merge-review-archive reviewed=<sha> review-clean=<sha|none> covered=<PR number>,<PR number>,... -->` with full 40-character shas, naming the commit `reviewed` reaches, what `review-clean` reached, and every PR with a verdict in this run.
   `queue-sweep` reads it to tell an archive comment from any other tracker comment (such as `watch-main-ci` Routine 2's missing-script note) and to check each marker against its logged row.
   Save any repro script written to confirm a finding in the working folder (the harness's shared project folder), under a per-run directory.
8. Comment once on each merged PR that has Must or Should findings, pointing to its finding ticket.
9. Advance the markers, in this order, each with the helper and never by hand:
   `python3 scripts/markers.py push reviewed <sha>` with the newest commit of the window (the run covered all of it), then `python3 scripts/markers.py advance-review-clean`, then `python3 scripts/markers.py advance-clean-green`.
   Append one row to the **run log** table in the tracker's body linking to this run's archive comment.
   **A run that did not cover its whole window pushes no marker**; it still appends its run log row, marked partial, so the gap is visible.
   A refused or failed push is reported to the owner, who recovers it (`.agents/skills/watch-main-ci/SKILL.md`, "Recovery when a marker push is refused").
   Each `REVIEW-CLEAN-BLOCKED #<n>` line these commands log goes into the run's archive comment (step 7) and into the report to the owner, which asks how each ticket was resolved.
   When a blocked ticket is a `needs-decision` finding that the owner decided and separate follow-up tickets implemented, a person names those follow-ups.
   Main Health then runs `python3 scripts/markers.py record-decided-via <n> --via <a>[,<b>...]` from a checkout of freshly fetched `origin/main`, then `advance-review-clean` and `advance-clean-green` again, and reports the outcome tokens.
   The finding resolves only once every named follow-up is closed with its fix on `main`, by a commit or by a merged PR whose `Ticket:` line and squash message both close it; a stalled or superseded follow-up is handled by posting a new decided-via comment naming only the follow-ups that actually did the work.
   When a blocked finding was resolved with no fixing PR at all (already fixed, stale, or decided without a PR), or by a PR whose `Ticket:` line did not claim it (`already-fixed`), and none of the routes above or the waiver and duplicate comments fit, the owner's decision card is the evidence instead.
   Main Health first puts the finding and its resolution to the owner on a decision card, and runs the command only once the owner has chosen.
   It then runs `python3 scripts/markers.py record-fix-by-owner <n> --card <card id> --choice "<chosen option>" --date <date> --reason <already-fixed|stale|decided>` from a checkout of freshly fetched `origin/main`, then `advance-review-clean` and `advance-clean-green` again, and reports the outcome tokens, including `FIX-RECORD-FAILED`.
   It posts the trusted fix comment against `origin/main`'s tip, quoting the card, option, date and reason, and refuses without all of them, on a ticket that is open, or on one that is not a finding; a hand-written fix comment is self-certification and is never posted instead.
   Because the comment names the tip, `review-clean` moves past that finding only once `reviewed` has reached that tip, so the advance right after often moves nothing.
   A person here is the owner speaking in Main Health's thread, or a comment on the ticket from an `OWNER`, `MEMBER` or `COLLABORATOR` account.
   Main Health never picks the PR or follow-ups itself, even when a PR's title or `Ticket:` line names the ticket, because the person's naming replaces the closing-keyword evidence the merge did not leave.
   A `FIX-REFUSED` or `DECIDED-VIA-RECORD-FAILED` is reported back to the person verbatim and the ticket keeps blocking.
   This sub-step applies whenever a blocked line appears, in a scheduled run or at a person's ask, not only once per run.
10. Run `python3 scripts/markers.py close-covered-passes` once step 7's archive comment and step 9's marker pushes are done.
   It closes each open `Post-merge review pass for <feature>` ticket whose blocking slices all landed at or before `reviewed`, comments with the run record, and ticks checklist item 8 on the feature's tracker.
   Report each `FEATURE-PASS-CLOSED` line in the run's report.
   Treat each `FEATURE-PASS-MANUAL` or `FEATURE-PASS-TICK-FAILED` line as an item for the owner, the same way as `REVIEW-CLEAN-BLOCKED`, because the helper could not judge the ticket or finish the tick.

## A repeat offender becomes a self-review pattern

When a run finds the same kind of defect earlier runs already found, the follow-up that files the findings first checks whether a core item or module of `self-review`'s checklist already covers it.
If one does, the miss was in execution: sharpen that item's wording or record, or propose a mechanical guard, and add the new shape as an example under that item, so the builder's own review catches it next time.
Only a pattern no item covers becomes a new module or a sub-bullet of a core item; the core stays at five items.
When a pattern recurs across rotations of the Main Health thread, it is also noted in the project's Main Health patterns notes (`.forge/main-health-patterns.md`).

## Keeping the tracker tidy

The tracker's body carries only the procedure pointer and the run log index; each run's detail goes in its archive comment, and findings are labelled issues, so never add a per-PR or per-finding table to the body.

## Operational safety rules

These apply to every review sub-agent this procedure dispatches, and to the coordinating thread itself:

- **Never `pkill -f` or `pgrep -f`.** A pattern match can catch another session's process on a shared machine.
- **Shared services may be started, never stopped.** Other sessions may depend on a database or service staying up.
- **Never mutate a shared development or test database by hand** (drop, truncate, or edit rows); use a private throwaway one for anything destructive.
- **No paid external API calls (model providers, paid services) without the owner's explicit, per-run ask.**
- **Don't run review sub-agents concurrently with a local full-suite run**; the combined load causes timeouts that look like failures (`.agents/skills/watch-main-ci/SKILL.md`, "Overlap rule").
- **A step 5a mutation run is test load**: it follows the overlap rule, uses its own throwaway data, and never runs without the owner's yes on that pass's card.
