# The post-merge review pass

This file's instructions are duplicated, pithily, into `coordinator-core.md` for a harness that cannot load this file directly.
TheForge's coordinator-core ADR records why that file exists and what must survive every edit to it.
A change here updates `.forge/coordinator-core.md` in the same change.
TheForge's `lock` check fails until the core section citing this one is re-read and the lock refreshed.

The post-merge review is this project's second review and its only independent one: higher-tier reviewers, never the builder, re-review every PR merged to `main` since the `reviewed` marker branch.
They look for what a per-PR review structurally cannot see: cross-PR interactions, migrations, resource exhaustion that only shows under real execution, and guard tests that cannot fail.

The procedure is `.agents/skills/post-merge-review/SKILL.md`; this file states the rules around it.

## The tracker

The post-merge review tracker #60 is a standing issue holding the run log (SDLC-095).
The review's watermark is the `reviewed` marker branch, and four marker branches in all say how far reviewing and testing have got (SDLC-120 to SDLC-122; `.agents/skills/post-merge-review/SKILL.md`, "The markers").
No agent posts a note when a PR merges: the window is every first-parent commit after `reviewed`.
Its body holds only a pointer to the procedure and the run log index.
Each run's detail goes in its own archive comment, never the body.
The tracker never closes, and no PR or commit message may put a closing keyword next to its number (`.forge/tickets-and-branches.md`, "Closing keywords").

## Cadence

A pass runs after roughly every 10 PRs merged to `main`, and at least every 2 to 3 days of active development, whichever comes first.
The Main Health thread runs it on its own scheduled routine (`.agents/skills/watch-main-ci/SKILL.md`), skipping a firing when `reviewed` already equals `origin/main`.
A feature's post-merge review pass ticket, filed at pipeline stage 6, also triggers a pass once the feature's terminal slices have merged; the standing cadence is a safety net under those tickets, not a substitute.

## Who runs it

The Main Health thread orchestrates the pass at build-tier.
Review-tier sub-agents do the reviewing, one per subsystem batch plus one for the window's merge-written text, each in its own private worktree.
Each sub-agent reports the model it actually ran on, and the run's archive comment records every batch's performer and tier.
The pass is file-only: it opens issues, never fix PRs.

## The security axis

Every pass also reviews every surviving line through STRIDE (spoofing, tampering, repudiation, information disclosure, denial of service, elevation of privilege) against `docs/security/threat-model.md` and the other security docs, asking whether it added attack surface, weakened a control a security doc names, made a security-doc statement untrue, or skipped its design's security part.
The reviewer finds gaps and does not fill them.
When the code is the problem, the finding is graded like any other; when only a security doc is out of date, it is a Should, unless the hunk rewrote a control, threat or gap row, an accepted set or a cited mechanism below design-tier with no design-tier source, which is a Must (`.agents/skills/post-merge-review/SKILL.md`, Security axis), and a Should's ticket points at `security-docs`' reconcile mode, except that a finding which is only a stale citation, with the cited thing unchanged, may instead be ticketed as a build-tier citation correction (`security-docs`' "Citation corrections (no mode)" section).
Each reviewer's brief names the security axis explicitly, because a brief that leaves it implied gets a review that skips security.

Some text reaches `main` without being a line in a file's diff: a PR's title and body, and the commit messages a squash or merge writes.
The security axis covers this merge-written text for every PR in the window, asking whether any of it disclosed something it shouldn't, or put a closing keyword next to the wrong issue or PR.
Such a finding is graded like any other; fixing text already on `main` (editing a PR body, a history rewrite) is the project's own call, outside this file-only pass.

## Governed artefacts

For every file in its batch that the artefact map (`.forge/agent-skills-and-reference.md`) lists, each reviewer's brief names the governing skill, and the reviewer checks the surviving lines against it and against the file's own Conventions section where it has one (SDLC-119).
A brief that leaves it implied gets a review that skips it.
A surviving line in `docs/security/threat-model.md` that its PR claimed as a citation correction is checked against `security-docs`' "Citation corrections (no mode)" section.
A line outside that definition is a Must, since it is a design-tier edit made below tier.

## Findings

Findings are classified Must, Should, Could or Won't (`.agents/skills/code-review/SKILL.md`, "Triaging findings (MoSCoW)").
Must and Should findings are fixed; Could and Won't are one-liners in the run's archive comment, with no ticket.
Each Must gets its own ticket, so it never waits inside a bundle behind lower-severity work.
Should findings are grouped by file or feature area into one ticket per theme.
Every finding ticket is labelled `post-merge-finding` and carries a body marker naming its severity and the commit it was raised against, so `review-clean` can tell what blocks it; Must and Should tickets go ahead of feature work.
A finding that is a genuine open design question, with no fix sketch, goes to the owner as its own `needs-decision` ticket, and the owner decides whether it is addressed or parked as a `deferred-arch-finding` under the architecture-findings epic #343 (SDLC-039).
When two or more filed findings share a shape, the run asks the owner "is there a principle here?".

## A finding is fixed where it was found (Default)

A finding is fixed in the project that found it.
When the fix touches a forge-owned file, it lands as a logged override (`.forge/forge-overrides.md`) and an upstream back-port ticket is filed alongside it; the finding's own ticket never takes a "blocked by" edge on upstream work by default.
A finding with no live effect in the project, such as a rule about database migrations surviving in a project with no database, is graded Could, not Should.
The finding's ticket may wait on upstream only when a local fix is infeasible, or when a sync already scheduled would supersede the fix within days, and only on the owner's recorded choice.
The decision card for that choice says that waiting keeps `review-clean` where it is, because an open unparked Should blocks it.

## A repeat offender becomes a self-review pattern

When a run finds a kind of defect earlier runs already found, the same follow-up that files the findings first checks whether a core item or module of the self-review checklist (`.agents/skills/self-review/SKILL.md`) already covers it.
If one does, the miss was in execution: the follow-up sharpens that item's wording or record, or proposes a mechanical guard, and adds the new shape as an example under that item.
Only a pattern no item covers becomes a new module or a sub-bullet of a core item; the core stays at five items.

## Marker discipline

A run advances `reviewed` only over a window it covered whole, `review-clean` only past commits whose Must findings, and Should findings not parked, are fixed, and `clean-green` only to a `review-clean` commit whose suite passed.
A finding's fix is derived, not posted by hand: `advance-review-clean` finds it from the closing PR's own `Ticket:` line and squash commit message the moment it runs, whether that is inside this pass's step 9 or on any other tick of Main Health's own schedule (TheForge's ADR-0017), caching the result as a trusted comment so a later run never re-derives it.
A closed finding the owner waived needs no fix: a comment from a trusted author (`OWNER`, `MEMBER` or `COLLABORATOR`), posted after the last reopen, that quotes the accepted waiver option the owner chose, or says a waiver was accepted on a decision card id, stops it blocking, with no record step and no extra ticket.
A Must, or a Should not parked, closed as a duplicate keeps blocking until a trusted comment `<!-- post-merge-duplicate-of #<n> -->` names its original, and then only when that original is a finding closed with a fix on `main` that lands after the duplicate's own commit, which the duplicate takes (a duplicate with a fix of its own keeps it), or one that itself still blocks from a commit at or behind the duplicate's own.
An unnamed, non-finding, parked or closed-without-a-fix-and-not-blocking original covers nothing, so the duplicate keeps holding `review-clean`; a Should closed as not planned never blocks, and a Should closed as a duplicate follows the same rule as a Must.
A run that did not cover its whole window pushes no marker, and still appends a run log row, marked partial, so the gap stays visible.

## Mutation sampling

Every fifth pass may also sample a few modules with a mutation-testing tool to find tests that kill no mutants: an audit, never a gate, run only with the owner's explicit go-ahead on that pass.
