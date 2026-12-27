---
name: self-review
description: "Mandatory self-review step run after /code-review's Standards and Spec axes finish, on every PR in this repo. A five-item core, run on every PR and ranked by consequence (every guard can fail, everything that depends on what changed, old behaviour still holds, a fix covers its class, reuse over recreation), plus triggered modules the builder selects from a trigger table by the diff's shape: gate scope and guard position, concurrency and lifecycle, a predictable path under a shared writable directory, security delta, domain glossary, paired files, scope generalization, governed artefacts, sync impact, and on the light gate comments."
disable-model-invocation: true
---

# Self-review: five core checks on every PR, plus the triggered modules the diff's shape calls for

**This is its own mandatory step, run after `/code-review`'s Standards and Spec axes finish, on every PR, with nothing that relaxes it.**
Nothing in `/code-review` (the Standards axis's conventions and smell-baseline check, or the Spec axis's acceptance-criteria check) narrows, satisfies or substitutes for it: both axes can come back clean and this step still finds a break, because it checks every *other* place that already depends on what the diff touches.
`implement-with-merge` runs it as its own step right after `/code-review` returns, and the PR's `Review:` line records who did it, at which tier, and what it covered.
`.forge/review-architecture-rationale.md` says why it stays a separate pass.

Treat the diff as a suspect that probably breaks something it never mentions, rather than giving it the benefit of the doubt.
This is the posture `code-review`'s Spec axis takes toward silent requirement breaks, and "fix the class of bug, not just the flagged line" (`.forge/review-gate.md`) run before the fact.

**Its list grows only where it must**: when the post-merge review (`post-merge-review`) finds a repeat offender, it first checks whether a core item or module below already covers it, and adds a new module only for a pattern none covers (`.forge/post-merge-review.md`, "A repeat offender becomes a self-review pattern").

## The core: every PR, in this order

The first item is the one most often missed, so it comes first.

1. **Every guard can fail.** For every guard, check, validation, exemption, threshold or fallback the diff adds, changes or moves, list its rules from the guard's own code: one line per branch, condition, anchor, list entry and fail-closed path, not from the tests or the ticket. Compare that list with the PR's recorded `Rule list (before fix):` and cite the record for each rule on it; neuter alone, run its covering test class (`tdd`'s "Guard-removal verification"), see red and restore only the rules the record lacks, adding each to the record marked `(added after fix)`. Also construct each distinct way the guarded invariant can be violated and show the guard fires. Every rule the diff itself adds counts, each removed alone: one mutation of the fix stands in for none of them (`tdd`'s "Guard-removal verification" lists the shapes a rule hides in). Record each rule and its result on the PR's `Evidence:` line; a rule with no red result is a Must before merge.
2. **Everything that depends on what changed.** Name what the diff changes the meaning of: a function's behaviour, a data shape, a name, path, heading or number, and any fact a sentence states. Grep the whole repo, docs, skills, `.forge/`, the threat model and tests included, for every other caller, builder, reader or sentence that relies on it, check each by name, and fix it in this PR. A sentence that says something always or never holds names the check that enforces it, and that check exists on this branch. Files listed under "Paired files" below are read on `main` and reconciled.
3. **Old behaviour still holds.** For every cap, threshold, branch or default the diff adds or changes, test the case it was written for and the case where the existing behaviour was already right and must stay unchanged.
   A premise the ticket or finding supplies (an anchor time, a count, a name) is checked against the code or live system, never trusted from the ticket's text.
   A fix whose own `Evidence:` or `Tests:` line marks its central assertion unverified is a Should: verify it before merge, or record the risk on the PR and use a non-closing `Ticket:` word, never `Closes`.
4. **A fix covers its class.** When the diff fixes a finding or claims to close a class or complete a sweep, list the members from the source that defines them (the code that handles the cases, or the list, schema or specification), not from the finding's examples, name each one checked on `Evidence:`, and check each against the fix. A count is not a list. If this adds a member after Spec ran, run a fresh Spec sub-agent on the updated text.
5. **Reuse over recreation.** Before keeping new logic, check whether something already in the codebase does it, and reuse or extend that; a parallel version is a finding even if it agrees today.
   A copy of a predicate, mapping or rule another module already owns is a parallel version too, even when a comment beside it names the original ("the same definition as X"): call the owner, or move the rule there and call it, unless the site states why a second copy must stay.
   - List every mapping between two names for one thing (one record's field names to another's), every fallback or default rule, and every text form the diff writes; for each, name the existing helper it calls or now becomes, or give the one-line reason a second copy stays at the site.
     The same mapping written at a second call site in the same diff is a miss even when no helper exists yet: make one.
     Record the list on the `5 reuse:` clause.
     Example shape: a currency rounding rule is written once in a report and again in an export in the same diff, although a helper in another module already owns it; the list shows two copies of one rule and a bypassed owner.

   When the PR builds a slice of a design doc, or touches any module that doc's shared-idioms table or module map governs, also check the diff against the doc's shared-idioms table (`.forge/feature-pipeline.md`, stage 5) and invariants, and record the rows checked, and that each call site of a row's helper goes through it, on the `5 reuse:` clause; a doc with no table (a single-slice design) records `n/a` with that reason:
   - List the table's rows, and the doc's invariants, whose concern the diff touches.
   - For each row, find every call site in the diff that meets the row's concern, not only the sites next to the row's named helper, and confirm each one calls the helper. A shell script line or a workflow step is a call site: one that parses, validates, compares or reads what the row's helper owns, instead of calling it, is a miss unless the site gives a one-line reason. A site that never mentions the helper but derives a looser or narrower version of the same predicate, lookup or key is a common miss. Route each through the helper, or give it a one-line reason at the site, as `docs/principles.md`, "Don't repeat yourself", allows. For an invariant, check the diff keeps it.
   - For each call to a row's helper, confirm it is fed the input the row names, or, where the row names none, the same input as the row's other call sites. A call fed an input scoped more narrowly than another consumer of the same value needs is a miss, as in `improve-codebase-architecture`'s shared-idiom check, which would otherwise find it only after the merge.
   - Treat the row's rule restated in another form or unit (a byte size restated as a row count, a retry count restated as a deadline) as a re-solution, even when it agrees today: call the helper, or give a one-line reason at the site.
   - Name any concern the diff solves that another slice also solves with no row naming it. That slice does not solve it locally: per stage 7 it goes back to stage 5 to add the row first, so record on the clause that this was done, or why the concern is not shared.
   - Grep the diff for a local re-implementation of each helper a touched row names: an inline comparison, sort key, filter or derivation written at any site instead of calling the helper, and a caller that discards the helper's ordering and sorts again with its own key.
     Example shape: a scheduler re-sorts the queue a shared helper returned using its own priority key, and a retry loop restates the helper's backoff formula inline.
   - Read a hazard note such as "keep these two copies of the logic in step" as evidence of a duplicate, never as the reason the second copy stays: reuse the helper, or state at the site why the copy must differ.

`.agents/skills/tdd/SKILL.md`'s "Guard-removal verification" states the procedure item 1 runs.
A claim over a sweep with no authoritative list to enumerate names each member checked, and its stated scope visibly matches the class it claims.
A grep for a renamed or deleted thing includes `CLAUDE.md`, and a match inside a worked-example quote or a code comment still counts.
Where a diff is a fix, items 1 and 4 apply together: revert the fix and confirm its guard test goes red, and for a new hook, middleware or helper it introduces, grep for every other consumer that could reach it on a different path.

On a small-fix lane PR (`.forge/review-gate.md`, "The small-fix lane") each core item is scoped to the fix, since the original change had its own self-review, and a trigger the fix does not touch reads `n/a (unchanged since the original PR)`.

## Triggers: which modules this diff meets

Write down which triggers the diff meets before running the modules, so a module not run is a recorded decision, not a silent skip: the `Self-review:` entry names the modules run and says the rest were not triggered.
The entry carries one labelled clause per core item (`1 guards:` to `5 reuse:`, each with its evidence, or `n/a` and a reason) and a `triggers met:` clause, which the review-gate check enforces from its switch-on date.

| The diff... | Run |
|---|---|
| widens what a gate enforces, adds a file to a gate's set, or moves or reorders a guard | Gate scope and guard position |
| touches connections, pools, background tasks, sockets, locks, slots or claims, per-session cached state, or adds an await between a user's action and its effect | Concurrency and lifecycle |
| creates or opens a file, directory, lock or socket at a predictable path under a directory other accounts can write | Shared writable path |
| edits a file under `docs/security/`, is for a ticket carrying a design-exit Security part, a design-doc slice carrying a Threat-model delta, or touches an identifier (a constant, function, config key or test name) an existing `docs/security/threat-model.md` row names | Security delta |
| names a domain concept `CONTEXT.md` would define | Domain glossary |
| touches one file of a pair listed below, or a pair the project names | Paired files |
| turns a one-off owner instruction into standing skill or instruction wording | Scope generalization |
| is on the light gate and touches a path the artefact map lists, or on the full gate touches a mapped file the Standards axis missed | Governed artefacts |
| is on the light gate and adds or rewrites a comment or docstring | Comments (light gate only) |
| is about to be recorded `release:internal` or `Release note: none` in a shipped process, template or library | Sync impact |

## Gate scope and guard position (triggered)

1. **A gate runs on what it enforces.** When the diff widens what a gate enforces (a pre-commit hook's config, a lint or type-checker include list, a CI job's path filter, a guard test's allowlist) or adds a file to the set a gate covers: check that the gate still *runs* on everything it now enforces.
   The trigger scope must be a superset of the enforcement scope, and the config file that defines the enforcement scope must itself be inside the trigger scope.
   A gate that cannot run on the file it would fail on is not a gate.
2. **A moved guard still protects.** When the diff moves or reorders an existing guard (a permission or membership check, a validation, an early return, a lock, or a step whose position in a sequence matters), even as part of an unrelated refactor: identify the scenario the original position protected against, and re-run it against the new position.
   A test that already covers it counts only if it goes red when you put the guard back in a wrong position.
   If no hazard note (`.forge/code-shape-rules.md`, "Code comments say what the code can't", kind 3) marks the ordering, add one at the guard's new position.

## Concurrency and lifecycle (triggered)

Many post-merge review findings are concurrency or lifecycle bugs no local or CI check reaches (a pool force-closed on teardown, a cached list of connected users gone stale, a lookup failure aborting a fire-and-forget path, a slot or lock leaked on an exit path); this is a review checklist, not a test harness.

Run it, in addition to the core, whenever the diff touches connections, pools, background tasks, sockets, locks, slots or claims, or per-session or per-connection cached state, or adds an await between a user's action and its effect in a client (a confirmation, a request):

1. **Teardown:** for each connection, pool, task or subscription the diff creates, what it does on shutdown, cancellation and error, and who closes it.
2. **Fire-and-forget failure:** does a failing lookup or exception in a background path abort work it shouldn't, or vanish silently?
3. **Stale cached state:** state cached per connection or per session that a membership, permission or ownership change can make stale; who invalidates it?
4. **Release on every exit:** each slot, claim, lock or counter the diff takes is released on every path out (return, raise, cancel, timeout).
5. **Ordering under concurrency:** two requests interleaving at each `await` the diff adds.
6. **Operation state across an identity switch:** for each such await, what happens if the user, account, workspace or other identity the operation started in changes while it's pending?
   The pending step must be cancelled, or its result dropped, never applied to the new context.
7. **A pending action's single owner and real reset:** for a pending action that keeps the context it started in, or an async check of "is this still current" against an id the user can switch, check two things.
   First, the action's captured context, its "is this still relevant" check and its clear-or-cancel-on-change logic each live in exactly one place, never copied per call site or per control that triggers or displays it.
   Second, where "cleared when the context changes" is the stated behaviour (a design doc, a comment or a principle), the state is actually reset, not merely hidden behind a visibility check over state that is still live underneath.

## Shared writable path (triggered)

For every file, directory, lock or socket the diff creates or opens at a predictable path under a directory other accounts can write (`/tmp`, `/var/tmp`, a shared cache), check that it lives in a directory the code creates with mode 700 and refuses when that directory is a symlink, owned by another user or writable by others, and that a file inside it is refused when it is a symlink.
A predictable path there lets another account pre-create it, hold its lock, or plant a symlink that a privileged write follows.

## Security delta (triggered)

Run this whenever the PR edits a file under `docs/security/`, the ticket's Structure guidance carries a **Security** part (`implement-with-merge` step 0a), the design doc's slice carries a **Threat-model delta** section (`.forge/feature-pipeline.md`, stage 5), or the diff touches an identifier (a constant, function, config key or test name) an existing `docs/security/threat-model.md` row already names.
Detecting that third case takes one mechanical step, run on every PR whether or not the ticket or design doc carries either of the other two: grep `docs/security/threat-model.md` for every identifier the diff touches; a match fires this module even with no Security part or Threat-model delta, because the diff may have moved behaviour a row already describes out from under it.
The three land their doc edit, or finding, at different points:

- **A design-exit Structure guidance's Security part** (step 0a): its security-doc delta is a closing step of *this* PR.
- **A design-doc slice's Threat-model delta**: only the follow-up PR the terminal-slice merge triggers (`implement-with-merge` step 3) folds it into `docs/security/threat-model.md`, never a direct write to `main`, because whether this slice is terminal and every other terminal slice merged is unknowable before the merge; a slice PR, terminal or not, carries its delta only in the design doc's section, so don't flag the threat model as missing from it.
- **An identifier match with no Security part or Threat-model delta**: check the matched row's description against the diff's new behaviour.
  A mismatch is this module's own finding, with no provenance in a ticket or design doc; fix it in this PR through `security-docs`' delta mode, its build-PR caller, by a design-tier sub-agent, rather than editing the prose inline, since nothing in this PR's scope established what the row should now say.
  Record each matched row on the PR's `Security docs:` field either way, as still true or as edited (`scripts/threat_model_match.py` lists the matches by path and by changed identifier).
  A matched row that is still true is recorded as `still true` on `Security docs:` and needs no design-tier sub-agent; only a row the diff makes untrue, or a design-exit Security part, needs `security-docs`' delta mode.
  Adding a new guard-test citation to a matched row is not a citation correction (that section covers only stale citations), so it stays at delta mode, whether or not the PR is test-only.

1. **On a design-exit ticket's PR only (never a slice PR), each security doc the delta names is edited in this PR**; a missing edit is a finding, as severe as a missing design-doc status line.
2. **Every named control's guard test goes red with the control removed.**
   For each control listed, remove or neuter it, re-run its guard test, confirm red, and restore it; don't credit a test because it reads plausibly.
   This applies to every PR introducing the control, whether or not it updates the threat model; record the controls verified on the `Evidence:` line.
3. **"Security: none" is checked, not trusted.**
   If the Structure guidance or slice says "Security: none", re-read its one-line reason against the diff as actually built; a ticket whose scope grew during implementation can leave a stale "none" behind.
4. **A security-doc hunk names the pass it transcribes.**
   When the PR edits `docs/security/threat-model.md` or another file under `docs/security/`, the `Self-review:` entry's `triggers met:` clause records `security-doc hunks transcribe <source>; extras: <none, or each hunk beyond it>`.
   The `<source>` is the design-exit pass id from the ticket's Structure guidance record line, or the design-tier sub-agent that wrote the hunk (a delta on this build PR, a terminal-slice fold, a reconcile PR, or a small-fix lane delta), or `citation correction` for a hunk inside `security-docs`' "Citation corrections (no mode)".
   The post-merge review looks for that source in the PR's `Security docs:` field and in this clause.
   An extra is a hunk the source does not name: say why it is accurate against the code, and flag it for design-tier sign-off or a `security-docs` reconcile pass.
   A hunk left with no source that the post-merge review finds is graded a Must there, even when accurate (`post-merge-review`, Security axis).
   A security-doc hunk with no source and no extras entry is a finding.
5. **A build-tier thread never originates a control or threat-row change.**
   Naming this module as met is not the step: a hunk that changes a control, a threat or gap row, an accepted set (such as the file extensions an upload check allows) or the mechanism a row cites needs a design-tier `<source>` that wrote its content.
   Where no design-tier pass has written it yet, send it to a design-tier sub-agent running `security-docs` before the first edit to `docs/security/`, and its id becomes the hunk's `<source>`.
   Where one already has (a design-exit pass id, or a terminal-slice fold or reconcile sub-agent, as in items 1 and 4), the build-tier thread may make the edit by transcribing that content and names that pass as `<source>`; it starts no second sub-agent.
   Only a hunk inside `security-docs`' "Citation corrections (no mode)" needs no design-tier source, and then names itself `citation correction`.
   A control or threat-row hunk written at build-tier with no design-tier source is a Must at the post-merge review, even when the wording is accurate.

## Domain glossary (triggered)

Run this whenever the diff's issue, PR body, code, comments or test names use a domain concept: a noun `CONTEXT.md` would define, not a purely technical one.
It makes sure a vocabulary collision or gap (`docs/agents/domain.md`) is surfaced, not left an unwritten note.

1. **The term matches the glossary.** For every domain concept the diff names, check it against `CONTEXT.md`'s definition and the `_Avoid_` synonyms it rules out.
   A mismatch is a finding: either the diff drifts to a synonym the glossary already rejected, or it uses the glossary's term to mean something else.
2. **A concept missing from the glossary is surfaced, not assumed.** Don't silently coin or skip a domain concept `CONTEXT.md` lacks: name it in the PR body or this self-review's `Review:` entry (`docs/agents/domain.md`, "Use the glossary's vocabulary"), so a reviewer or `/domain-modeling` decides whether it is a real gap or invented language.

## Paired files (triggered)

Two files describing the same rule, list or contract drift apart the moment one is edited alone, and neither `/code-review` axis notices, since each reads the diff against a document, not against the pair's other half.

Run this whenever the diff touches one file of a pair below, or a pair the project names in a project-owned doc (such as its `CLAUDE.md` project section).
Paths are as a generated project has them; in TheForge itself they carry the `template/` prefix and, for a `.jinja` source, that suffix (`.agents/skills/coordinator/SKILL.md` is `template/.agents/skills/coordinator/SKILL.md.jinja` there).

- `.forge/coordinator-core.md` ↔ `.agents/skills/queue-sweep/SKILL.md`: both describe the default-queue rule and must list the same hold reasons.
- `instructing-agents.md` ↔ `scripts/project_init_checklist.md`: `instructing-agents.md` points at the checklist file as the one copy of the project-initiation list; a change to either must keep that pointer accurate.
- `.forge/self-review.md` ↔ this file: the condensed file's core list and its trigger list must name exactly the core items and modules this file actually has, in the same order, with no action inlined into the condensed bullet that isn't also here.
- `.forge/agent-skills-and-reference.md`'s artefact-map table ↔ `.agents/skills/code-review/SKILL.md` step 3, this file's "Governed artefacts" module and `.agents/skills/post-merge-review/SKILL.md`'s "Governed artefacts" grading rule: all four must describe the same mechanism and, between them, cover a project's own `CLAUDE.md`-added rows too.
- `.agents/skills/requirements-spec/SKILL.md`'s "Evidence" bullet ↔ `scripts/check_requirements_evidence.py`: the skill's shape rules (the bold label, the comma-separated backticked paths, file level only) and the checker's actual parsing must describe the same shape.

1. **Read the other file as it stands on `main`, not from memory.** A pair drifts exactly because someone trusted what the other file used to say.
2. **Reconcile it in the same PR.** Update the other file's half of the shared rule, list or pointer to match, or confirm in the PR body that no change is needed and why.
3. **A pair with no update needed still gets a line on the PR's `Evidence:` or self-review entry** naming which file was checked and that it still agrees, so the check is a recorded fact, not an assumed one.

This list names only pairs TheForge ships; a project names its own in a project-owned doc (`.forge/forge-overrides.md`, "Project rules go in project-owned files"), never here, where a forge sync would overwrite them.

## Scope generalization (triggered)

Run this whenever the diff turns one of the owner's specific, one-off instructions into standing skill or instruction wording usable by future tickets, rather than applying that instruction only to the ticket it was given for (`.forge/tickets-and-branches.md`, "A scope check-in before generalizing an instruction").

1. **Decide which this diff is.** For each new or reworded rule in a skill, `CLAUDE.md` or a `.forge/` file, decide whether it applies an already-standing rule or generalizes a one-ticket owner instruction into a new one; on any doubt, treat it as the latter.
2. **Check the ticket's `Request-trace:` covers the generalization, not just the instance.** A genuine one-off request does not cover a standing rule (SDLC-014's scope clause); the generalization needs its own request before it merges.
3. **Confirm the owner's plain yes/no check-in is recorded** on the ticket or PR body, in the owner's own words, answering "do you want this process change folded into the repository's instruction set?" or similar: a scope confirmation, not a wording-approval quote.
4. A diff that generalizes an instruction with no recorded check-in is a finding: it does not merge until the owner has answered, or the generalization is narrowed back to the one ticket it was asked for.

## Governed artefacts (triggered)

Run this whenever the diff touches a path the artefact map lists (`.forge/agent-skills-and-reference.md`, "Artefacts and the skills that govern them") and the PR is on the light gate, which has no Standards axis to check it (SDLC-119).
On the full gate the Standards axis already checks it: confirm its `Review:` entry names each mapped file, and run this checklist only for a mapped file it missed.

1. **Read the governing skill's form rules on this branch**, the sections the map row names, not from memory.
2. **Check every changed line of each mapped file against them**, and against the file's own Conventions section if it has one; a Conventions line that contradicts the skill is itself a finding.
   For a hunk in `docs/security/threat-model.md` claimed as a citation correction, check it against `security-docs`' "Citation corrections (no mode)" section; a hunk outside that definition is a Must.
3. **Fix any break in this PR** before it merges.
4. **Record it**: the self-review entry on the `Review:` line names each mapped file and its governing skill.

## Comments (triggered, light gate only)

On the full gate the Standards axis already holds new comments to the comment rule; this module runs only on a light-gate PR, which has no Standards axis.
For every comment or docstring the diff adds or rewrites: check it against the four kinds in `.forge/code-shape-rules.md` (invariant, guard reason, hazard note, interface contract).
Cut any that fits none, and cut narrative history down to a hazard note's one clause, or move it to the commit or PR.

## Sync impact (triggered)

Run this whenever the diff is about to be recorded `release:internal` or `Release note: none` in a project shipping process, scaffolding or configuration other repositories pull in on their own schedule (a template, a shared library, a platform, an SDK): a change a downstream repository must act on after updating is `release:integrator` (`docs/agents/triage-labels.md`, "Release-note labels").

Check the diff against all eight categories, not only the one the ticket names, recording on the `Evidence:` line the source searched for each and what was found:

1. **A shipped guard or hook that now reads or checks a file the downstream repository owns or seeds itself** (new enforcement over content the update never rewrites still lands on its next commit).
2. **A new or changed setup-time question** the project's own generator or init step asks. Exclude a derived value nobody is ever asked to answer.
3. **A new label or tracker** a shipped bootstrap or setup step creates.
4. **A new secret, variable or permission** a shipped workflow or settings file reads.
5. **A renamed or deleted shipped file.**
6. **A re-paste snippet** whose content or instructions changed.
7. **Shipped text that now depends on content only a new project's own seed carries**, so the citation or reference dangles for a downstream repository that never gets the seed.
8. **Shipped process or governance wording** that changes what a downstream repository's own review gate requires.

A finding in any category gets at least a `release:integrator` note; one that breaks a downstream repository's next commit without action also gets `breaking`. A category with no finding still gets a line on the `Evidence:` entry naming what was searched and that nothing was found.
