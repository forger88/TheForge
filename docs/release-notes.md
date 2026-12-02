# Release notes

> **Ticket numbers.** A number written after a `#` in these notes refers to a ticket or pull request in TheForgeStaging, a private repository, so it can't be opened from here.

This repository's committed release-notes document (owner decision,
2026-10-31). Each release gets its own section here, drafted with the `release-notes`
skill (Enhancements, Bug fixes, Known issues and For integrators, with
`release:internal` PRs left out); the annotated tag `main` is cut from carries the same
notes as its tag message, per `CLAUDE.md`'s "Tagging a release of this
repository."

## v0.4.0 (2026-12-01)

A guard-hardening and back-port release: the review gate now fails closed on a partial fetch, a negated clean-context claim and a PR body missing a template field, self-review is restructured into a ranked core with triggered modules, a hook now fails a commit that edits a forge-owned file without logging it, the pin guard rejects a download piped into an interpreter, a second hook rejects a workflow file that is not valid YAML, and a ticket's request-trace field is renamed from `Serves:` to `Request-trace:`.

### Enhancements

#### Review and merge gate

- The review-gate check now **requires each review record to name its performer's real tier**, rejects a design- or review-tier claim beside a lower-tier model, and rejects one sub-agent recorded for two entries. (#803)
- `self-review` now checks that **a pending action's captured context, relevance check and clear-on-change logic live in one place**, and that a stated "cleared on context change" is a real reset. (#793)
- The pre-merge review-gate check now **fails a PR body that is missing a field of the PR template, or leaves one as the template's placeholder**, project-added fields included. (#935)
- The pre-merge review-gate script **fails closed on a truncated or empty file list and on a failed or empty fetch**, and is run from `main`'s copy. (#765)
- The review-gate check **rejects a negated clean-context claim** and finds waiting words anywhere in a review entry. (#783, #796)
- `self-review` is now **a five-item ranked core plus triggered modules**, replacing the numbered nine parts and the repeat-offender section. (#848)
- A PR's `Self-review:` entry must now **carry six labelled clauses**, one per core item, or the review-gate check fails it; it is enforced from 2026-12-06. (#849)
- `self-review` now **flags a copied predicate, mapping or rule as a parallel version** even when a comment beside it names the original. (#933)
- A fix that adds rules now has to **show each added rule red when removed alone**, and the `tdd` and `self-review` skills name the shapes a rule hides in. (#902)
- The shipped `tdd` guidance now says that **turning off only the rules of a changed guard, one at a time, is guard-removal verification, not mutation testing**, so a downstream agent needs no check with the human to do it. (#850)
- The pre-merge gate now **reads its checker, tier mapping and PR template from the local `origin/main` ref after one best-effort fetch**, instead of three contents-API calls, and prints the commit it graded against. (#951)
- **Every sub-agent dispatch must now name its tier's model** explicitly, and the sub-agent's self-report confirms it. (#926)
- The pre-merge review-gate script now **also runs the `forge-overrides-log` check against the PR head**, so an unlogged edit to a forge-owned file stops the merge even where no pre-commit hook ran, and it **reads `main` through the fully qualified remote-tracking ref with replace objects off**, so a local branch, tag or replace ref cannot choose what a PR is graded with. (#922, #979)

#### Feature pipeline and tickets

- The shipped decisions-log rule now says **newest entries go at the bottom**, ending conflicting order instructions for downstream agents. (#879)
- A multi-slice design's shared-idioms table now **also names a classification, mapping or derived fact an existing module already owns**, and the design-exit and stage 8 checks verify them. (#934)
- **Stage 5 now says approved requirements govern** where they differ from the stage 3 design. (#918)
- A feature built as one ticket via the stage 3 discernment path now **amends its design before build** when the approved wording differs from it. (#924)
- **Every ticket is now checked against the requirements specification before it is built**, recording the result on a `Requirements:` line; behaviour no requirement or recorded decision covers stops at the spec-only PR path. (#911)
- A ticket's request-trace field is **renamed from `Serves:` to `Request-trace:`** in every shipped skill, rule and template. (#895)
- Stage 5 design docs now **name how each claimed downstream effect is checked**, at the earliest slice able to, and stage 8 flags any claim still unverified. (#952)

#### Coordinator and orchestration

- The coordinator core's codewords are now **short, common words**, enforced by its shape check. (#931)
- The coordinator now **runs a no-state-label check on every timer tick and sends each unlabelled ticket to triage**, with one canonical state-label list that includes `needs-decision` and `wontfix`; anyone choosing a state label must read the issue's body and every comment first, and only a comment by the owner or an `OWNER`, `MEMBER` or `COLLABORATOR` author counts as the owner's decision; the receipt records the check, and each hit is labelled `needs-triage` at once so a slow triage thread is not sent it twice. (#991, #995)

#### Security and threat model

- The worktree setup script now **runs without a prompt only when it matches the reviewed copy on `origin/main`**, and the gate that reads that reference can no longer be fooled by a local branch, tag or replace ref that shadows it. (#942, #977)

#### Toolchain and guards

- A hook now **fails a commit that edits a forge-owned file without logging it** in `docs/forge-overrides.md`. (#807)
- The pin guard **rejects a download piped into an interpreter** in a Dockerfile or workflow step, and says on every commit that only that check runs until the floating-version checks are added. (#806, #878)
- **Guard tests now run under a throwaway git config**, so a test that strays onto a real remote fails within seconds instead of hanging on a credential prompt, and a new Default rule says a hook makes no network call and tells you to guard it with a test. (#951)
- A `workflow-yaml` commit hook **fails a workflow file that is not valid YAML**, which GitHub would otherwise skip silently. (#844)
- The pinned-dependencies rule and the pin guard's docstring now say that a project's own **manifest check must read every manifest the project lists and every `overrides`-style pin map**, nested entries included; the shipped guard still adds no manifest check. (#947, #961)

### Bug fixes

#### Security and threat model

- The SDLC-hold check **passed a sync that had silently rewritten a statement already matching upstream's new wording**, and its account mode did not exit 1 on a locally changed statement. (#729)

#### Review and merge gate

- The integrator-steps check **passed a body that addressed none of its items** by matching ids as substrings, mid-sentence or after the section. (#795)
- The review record's evidence section **named the context word `clean` where the checker requires `clean-context`**. (#832)

#### Toolchain and guards

- A new worktree **could be reported ready with the pre-commit hook missing**, so a ticket could be built with the lint gate silently off. (#811)
- `release-notes` and `queue-sweep` **read a PR number from a squash commit's subject**, which a custom squash title can replace or omit, so the lookup could fail or read the wrong PR. (#790)
- A few shipped skills and rule files **had drifted in meaning during the pithiness pass**: the retrofit skill's pin, concrete model names in a queue-sweep example, and an absolute in the coordinator core. (#757)

### Known issues

- The coordinator-core reload proof's quoted `origin/main` sha is self-reported, not independently verified. (#668)
- A coordinator's reload proof can still be satisfied by a plain grep for the mid-file check word's fixed label; the owner accepted this as residual risk. (ADR-0013)
- Nothing server-side protects `main`, release tags or `green`; the review gate, neutrality checks and merge-text scan are rules a push credential can skip, and the owner accepted this as residual risk. (#74)
- A harness that does not follow `@`-imports recursively may load only `.forge/entrypoint.md` and miss the rule files it imports. (#86)
- A project spread over several repositories has no single point of truth for policy, skills and instructions. (#1)
- Mermaid rendering still needs a Chromium installed on the machine. (#468)
- The root copies of shipped guard scripts, including the three `check-merge-text.sh` runs at every merge, are tested only through their `template/scripts/` sources, not at root; the owner accepted this as residual risk. (#606)
- The example of a badly named branch in the shipped branch-naming rule may not be generic enough for shipped content; the owner accepted this as a known issue. (#724)
- The integrator-steps check counts release tags as they exist now, so a later release can change an earlier sync's verdict. (#839)
- The review-gate checker's `Review:` field regex can backtrack quadratically on a crafted PR body; the owner accepted this as residual risk. (#819)
- A PR that skipped `pre-commit` before merge is guarded only by the pre-merge script's `forge-overrides-log` check and the post-merge health routine; the owner accepted this as residual risk. (#925)
- The pre-merge and worktree gates trust the local `origin/main` ref as it stands, so a stale or deliberately rewritten ref grades against older rules, and three further reads of `main` go through the short name that a local branch or tag can shadow; the owner accepted both as residual risk. (decisions-log, "Qualify the remaining `origin/main` trust reads")
- `worktree_setup.py` installs the commit hook with whichever `pre-commit` is on PATH, pinned or not; the owner accepted this as residual risk. (#812)
- The overrides-log manifest can be rebuilt with any answers-file change, which can hide an unlogged edit; the owner accepted this as residual risk. (#889)
- One further architecture finding is deferred rather than scheduled (epic #343): logging three unlogged root-only hooks and dropping stale root test copies. (#897)

### For integrators

**Breaking changes:**

- After syncing, `Serves:` is a retired name for a ticket's request-trace field: a ticket recording its request under `Serves:` (as a `Serves:` line, `**Serves:**` or a `## Serves` heading) no longer counts as having a `Request-trace:` line. Rewrite every open ticket to `Request-trace:` (same value, name only) and stop writing the old name; until you do, `queue-sweep` check 4 lists each such ticket, and the coordinator must rewrite one before queuing or handing it out. Closed tickets need no edit. (#895)
- After syncing, a PR's `Review:` entry whose performer slot names no tier fails the review-gate check: add a tier (design-, review-, build- or mechanical-tier) to each entry in open PRs and in your own PR template. (#803)
- After syncing, `worktree_setup.py` exits 3, not 2, when a worktree's hook could not be installed, and prints no `ready` line; a wrapper that read exit 2 as ready needs updating. (#811)
- From 2026-12-06 a PR's `Self-review:` entry must carry the six labelled clauses, or the review-gate check fails it. A project that restates the free-prose entry in its own PR template or `CLAUDE.md` should update it before then. (#849)

- After syncing, check that `.forge/model-tiers.md` keeps its `<Model family> for <tier>-tier` phrase, because the tier check reads it and fails closed. (#803)
- After syncing, the first commit writes `forge-manifest.json`; log every divergence `forge-sync` reports in `docs/forge-overrides.md`, since the `forge-overrides-log` hook now fails a commit that edits a forge-owned file without an entry. (#807)
- After syncing, `forge-overrides-log` reads the seeded files from `forge-manifest.json`, so a manifest built before this change warns on every commit until the next `forge-sync` rebuilds it; an override entry counts only under a `### ` heading naming the file's repo-relative path in backticks. (#877)
- After syncing, a project that already follows the setup checklist should run `python3 scripts/bootstrap.py --refresh-manifest` after the `copier recopy` step and commit the recopied files with the rebuilt manifest; the manifest now records the answers file it was rendered from. (#876)
- After syncing, the self-review checklist is a five-item core plus triggered modules; the numbered "nine parts" and the repeat-offender section are gone, and the `Self-review:` entry on a PR's `Review:` line should name each core item and the triggers met. A project's own `CLAUDE.md` that restates "nine parts" or cites a numbered part should be updated. (#848)
- After syncing, an open PR whose body lacks a field of the PR template, or leaves one as the template's placeholder, fails the review-gate check until the field is filled in. (#935)
- After syncing, the worktree command is `python3 -I scripts/worktree_setup.py <branch>`, approved without a prompt only when the script matches `origin/main`; update any allow-list entry or wrapper that runs it another way. (#942)
- After syncing, confirm `python3 scripts/check_forge_overrides_log.py check` passes on `main` (the sync's own manifest rebuild normally ensures it); if it does not, run `python3 scripts/bootstrap.py --refresh-manifest`, or the pre-merge script stops every merge. (#922)
- A project's own manifest pin check must read every manifest it lists and every `overrides`-style pin map, nested entries included; the shipped guard adds no manifest check. (#947)
- After syncing, point your own guard-test hooks and full-suite command at `scripts/run_guard_tests.py` (`python3 scripts/run_guard_tests.py -s scripts -p 'test_*.py'`); a test that makes a real network call now fails fast and should use a local bare fixture. The merge command in `implement-with-merge` step 3 now fetches first and falls back to the local `origin/main` ref with a warning, so a stale ref can grade a merge against older rules. (#951)
- After syncing, re-paste the text between the markers in `docs/agents/coordinator-core-snippet.md` into the harness's project-instruction field again (`check_coordinator_core.py drift` fails until you do): the coordinator core's codewords are rolled and now short, common words, its sub-agent dispatch rule names the tier's model, it adds the no-state-label check, and its wording drifts are corrected. (#931, #832, #757, #926, #991, #995)

Plus 54 internal changes.

## v0.3.0 (2026-11-21)

A guard-hardening release: the review gate now always runs the full gate on a requirements-spec edit and fetches its pre-merge check in one step, self-review gained two more repeat-offender checks and a names-every-rule guard-removal procedure, a threat-model-staleness bug in security-docs' delta-fold mode is fixed, a Windows skills-lock hashing bug and two open CVEs in the doc-build toolchain are fixed, post-merge review now routes a genuine open design question to the owner instead of parking it directly, and `forge-sync` now reports a sync back to the owner in plain language. A large pithiness pass (#375) also tightened the wording of the core `.forge/` rule files, the coordinator core and most TheForge-written skills.

### Enhancements

#### Review and merge gate

- `self-review` now also checks that a PR's **`Review:` line names an independent, clean-context sub-agent** for Standards and Spec (never the builder itself, unless the PR genuinely qualifies for the light gate), and that a new or widened guard **fires on every distinct violation shape** it claims to cover, not just the one shape its originating fix targeted. (#713)
- A **completeness claim** in a sweep or review round ("all N", "every X") must now name each member actually checked, not just a total, with its stated scope visibly matching the class it claims to cover. (#703)
- **The pre-merge review-gate check now runs against what GitHub actually holds**, not a hand-assembled copy: one call to the new `check_review_gate_premerge.sh` fetches the PR's body and changed-file list and checks them with `main`'s own copy of the checker, then prints the head sha to pin the merge to, so a PR can no longer clear the light gate because a disqualifying file was left off a hand-built list (a few narrower gaps remain; see #765 below). (#735)
- The synced review-gate text now says explicitly that **a parent thread's sub-agents stand in for the builder's own** and are not "a review by another thread" — they satisfy the merge gate the same way a builder's own clean-context sub-agents would, closing an ambiguity in how the merge gate's sub-agent handoff was described. (#763)

#### Coordinator and orchestration

- `forge-sync` now **closes every sync by reporting it back to the owner** in plain language — what changed, current overrides, time/effort, conflicts, upstream candidates, what needs attention — instead of leaving the PR body as the only record. (#716)
- The coordinator-core reload proof now reports the **abbreviated `origin/main` sha** instead of the full 40-character hash. (#772)
- A build thread's slot being **freed is now itself the trigger to refill it**, instead of waiting for the next 30-minute tick — closing a gap where unblocked queue work could sit idle for hours. (#773)
- A coordinator that can't reach the coordinator core now **spawns a thread to fetch a copy** instead of just stopping, and double-checks it read the whole file before reporting a partial-copy loss. (#805)

#### Security and threat model

- A new project's threat model and the `security-docs` skill now **keep every register row to a few dense clauses** instead of letting a cell become a paragraph, splitting any extra detail into a per-threat list; existing threat models converge on that shape at their next reconcile. (#776)

#### Toolchain and guards

- **Four more shipped guards now have tests that fail if the guard stops working**: `check_pins`, `check_coverage_baseline`, `check_one_sentence_per_line` and `check_branch_name`, matching every other root neutrality guard; three of those new tests that couldn't fail for some of the rules they claimed to cover were fixed before release. (#534)
- **Guard-removal verification now checks every rule a guard test claims to cover**, not just one mutation of one rule. (#732)

### Bug fixes

#### Toolchain and guards

- `check_skills_lock.py`'s directory hash **could mismatch on a Windows checkout**, because its sort order was case-insensitive there. (#682)
- Two **open CVEs were present in the doc-build toolchain's pinned dependencies** (Pillow decoder/loader heap overflows; a Brotli decoder out-of-bounds write). (#708)

#### Security and threat model

- In `security-docs`' delta mode, a terminal-slice fold **could overwrite the threat model's "Last reconciled" line**, making a pre-release staleness check believe the whole document was current when only one feature's rows had actually been reconciled. (#711)

#### Review and merge gate

- A requirements-spec edit **could be merged on the light gate** instead of the full gate it always needs. (#712)
- Post-merge review **filed a genuine open design question directly as a deferred architecture finding** instead of flagging it to the owner as a `needs-decision` ticket. (#375)

### Known issues

- The coordinator-core reload proof's quoted `origin/main` sha is self-reported, not independently verified. (#668)
- A coordinator's reload proof can still be satisfied by a plain grep for the mid-file check word's fixed label; the owner accepted this as residual risk. (ADR-0013)
- A harness that does not follow `@`-imports recursively may load only `.forge/entrypoint.md` and miss the rule files it imports. (#86)
- A project spread over several repositories has no single point of truth for policy, skills and instructions. (#1)
- Mermaid rendering still needs a Chromium installed on the machine. (#468)
- The root copies of shipped guard scripts, including the three `check-merge-text.sh` runs at every merge, are tested only through their `template/scripts/` sources, not at root; the owner accepted this as residual risk. (#606)
- The shipped SDLC-wording-hold check never re-checks a statement already classed `current` before a sync against what the sync actually wrote, so a sync that silently rewrites such a statement's wording passes the hold check unnoticed. (#729)
- The review gate's light-gate path check only looks at a changed file's new path, so renaming a disqualifying file (the requirements spec, a `.forge/` file, a skill, `CLAUDE.md`, the threat model) to a non-disqualified path can pass as light-gate eligible. (#756)
- `check_review_gate_premerge.sh` doesn't yet check its fetched file list against the PR's own `changed_files` count, so a GitHub-side truncation (one that still leaves some files, just not all of them) can still pass; it fails open, not closed, if the fetched checker itself comes back empty (an empty `.py` file exits `0`, an empty file list is already caught — `is_light_gate_eligible` fails closed on it); and only the checker it fetches is pinned to `main`, not the wrapper script itself, which runs from the merger's own checkout. (#765)
- A few shipped skills and rule files drifted in meaning during the pithiness pass and are not yet corrected. (#757)
- The example of a badly named branch in the shipped branch-naming rule may not be generic enough for shipped content; the owner accepted this as a known issue. (#724)

### For integrators

**Breaking changes:**

- `template/scripts/check_review_gate.py` now fails any PR that claims the light gate for an edit to `docs/requirements/requirements-specification.md` — including a status-only edit. After syncing, any open PR that currently does this fails the check immediately; convert it to the full gate before relying on the check. (#712)

- After syncing, the pinned `pillow`/`brotli` versions in `docs/tools/requirements.txt` (and its `template/` mirror) move to `13.0.0`/`1.2.1`, closing two open CVEs; compatibility with this toolchain's only consumer, `weasyprint`, was verified end to end. No other action needed. (#708)
- After syncing, a guard-removal-capable test's `Evidence:` line must now name each rule the test claims to cover, with where the rule list came from, not just one red-then-green pair. (#732)
- After syncing, use `template/scripts/check_review_gate_premerge.sh [PR_NUMBER]` immediately before merging instead of assembling the PR body and changed-file list by hand; `implement-with-merge` step 3 now names it. It doesn't yet detect a GitHub-side truncated file list, fails open rather than closed if the fetched checker itself comes back empty, and only the checker — not the wrapper script you run — is pinned to `main` (#765); keep checking the PR's changed-file count by hand, and run the wrapper from a trusted checkout, until that's fixed. (#735)
- After syncing, `docs/software-development-lifecycle.md`'s SDLC-042 bullet and the adjacent §5 prose carry reworded text making explicit that a parent thread's sub-agents, started on a builder's behalf, stand in for the builder's own and are not "a review by another thread"; `forge-sync` holds the sync PR at this point until the project's own owner approves the new wording (SDLC-117), but expect that hold — it is not a sync failure. (#763)
- After syncing, re-paste the text between the markers in `docs/agents/coordinator-core-snippet.md` into the harness's project-instruction field again — the coordinator-core reload proof now reports the abbreviated `origin/main` sha instead of the full 40-character hash. (#772)
- After syncing, re-paste the updated coordinator-core snippet from `docs/agents/coordinator-core-snippet.md` into the harness's project instructions again (`check_coordinator_core.py drift` fails until you do) — it now tells a coordinator that can't reach the coordinator core to spawn a thread to fetch a copy, and to double-check it read the whole file before reporting a partial-copy loss. (#805)

Plus 27 internal changes.

## v0.2.0 (2026-11-15)

A process-hardening release: downstream repository owners get a review gate that no longer lets an axis run silently un-reviewed, a coordinator that can no longer be satisfied by a stale or cached instruction copy, a release-notes process corrected against its own mistakes, PRs generated to the template's own shape, the requirements specification checked against the skill that sets it, a tightened SDLC document, a one-call worktree setup, a more conversational stage 0 with three more seeded principles, and three shipped bugs fixed (two of them documented as known issues at v0.1.0); several accepted risks were also re-homed, re-verified or newly classified.

### Enhancements

#### Review and merge gate

- Added a **governed-artefact standard**: wherever a skill sets a document's or test's shape, that skill is now the standard the Standards review axis, self-review and post-merge review all check a change against, with a new artefact map wiring the requirements specification's Evidence paragraphs and other governed files into all three. (#652)
- A PR built by a thread with **no reviewer sub-agent available** now gets an independent review delegated to its parent instead of silently merging with one review axis unrun. (#644)
- The governed-artefact map now **resolves what used to be left open**: the PR body stays unmapped by design (the PR template and `check_review_gate.py`'s `Review:` check are its own standard), and a project can now declare its own test-file glob(s) under its `CLAUDE.md` so test files get standards coverage too. (#653)
- A post-merge-review pending note now **keeps its canonical marker verbatim**, with any extra context added as trailing prose instead of replacing the template, so `queue-sweep`'s and the skill's own matching no longer miss a reworded note. (#657)

#### Coordinator and orchestration

- The coordinator-core reload now **always re-fetches** `origin/main` instead of trusting an existing copy, and its reload proof carries the sha it actually fetched, closing the gap where a stale or invented copy could pass unnoticed. (#666)
- The `pr` skill now **fills the PR template's own fields** instead of offering a competing shape, so a PR's Before/After and Evidence read the same way across every PR. (#664)
- `release-notes` now **re-verifies every carried-forward known issue** against its cited ticket's current state before drafting, instead of copying a previous release's wording forward unchecked. (#650)

#### Release process

- `forge-sync` now **reads every release's "For integrators" items across the whole synced tag range** and pastes them into the sync PR as an explicit checklist to work through after the Copier sync, instead of leaving them to be found by reading `docs/release-notes.md` prose; a mechanical check fails the sync PR until each item is addressed. (#696)

#### Feature pipeline and tickets

- A multi-slice design doc now **names one shared idiom per cross-cutting concern** in a shared-idioms table before slicing (stage 5), and the stage 8 architecture pass **actually verifies each named idiom was used**, rather than re-solved per call site — closing the gap where the DRY principle claimed this check but no skill performed it. (#642)
- Stage 0 project inception now **talks the owner through what's happening and why**, instead of just asking its questions: an opening orientation, narration through each sub-step, and a walk-through of whatever principles `docs/principles.md` already seeds, with a reminder that the owner can change or add to them at stage 0 or later. (#390)
- A newly generated project's seeded `docs/principles.md` now starts with three more owner-approved principles — "Don't repeat yourself", a fail-closed existence-oracle check, and a check against doc/skill text drifting from the script it describes — instead of only "Efficient with model costs". (#592, #376, #544)
- The requirements-spec skill's drafting guidance now **states the effect-not-how principle explicitly**, with a worked contrast, so a drafted requirement states what changed rather than encoding the library or algorithm behind it. (#604)

#### Toolchain and guards

- Added **`worktree_setup.py`**: one call now does a ticket's whole per-project worktree setup (fetch, branch, shared git-ignored path symlinks, hook-installed check) that previously had to be done by hand every time. (#57)

### Bug fixes

#### Toolchain and guards

- Three shipped rule and skill files **spoke from TheForge's own viewpoint**, calling TheForge, or a project's own PR template, just "the template", which is ambiguous when read from inside a generated project. (#543)
- A generated project's root `AGENTS.md` **could drift into a second, undetected copy of `CLAUDE.md`'s rules**, with nothing checking for the shape at all. (#369)
- `check_no_snapshots.py` **false-positived on a TOML lock file** (`uv.lock`/`poetry.lock`/`pdm.lock`) whenever a banned package name appeared only inside another package's own `[package.extras]` metadata, never actually installed. (#599)

### Known issues

- The coordinator-core reload proof's quoted `origin/main` sha is self-reported, not independently verified; a coordinator or helper could in principle quote a sha it did not actually fetch. (#668)
- A coordinator's reload proof can still be satisfied by a plain grep for the mid-file check word's fixed label, so the proof does not guarantee a whole read; the owner accepted this as residual risk. (ADR-0013)
- Nothing server-side protects `main`, release tags or `green`; the review gate, neutrality checks and merge-text scan are rules a push credential can skip, and the owner accepted this as residual risk. (#74)
- The shipped guards `check_pins`, `check_coverage_baseline`, `check_one_sentence_per_line` and `check_branch_name` still have no test that goes red when the check is removed. (#534)
- A harness that does not follow `@`-imports recursively may load only `.forge/entrypoint.md` and miss the rule files it imports. (#86)
- A project spread over several repositories has no single point of truth for policy, skills and instructions. (#1)
- Mermaid rendering still needs a Chromium installed on the machine; lower-infrastructure rendering is not yet settled. (#468)
- On Windows, a mixed-case skill directory can hash differently from a Linux or macOS checkout, so a Windows checkout's computed skills-lock hash can disagree with the recorded one for the same skill directory. (#682)

### For integrators

**Breaking changes:**

- The `requirements-evidence` pre-commit hook (`check_requirements_evidence.py`) now runs `always_run` over `docs/requirements/requirements-specification.md`'s `**Evidence…:**` paragraphs, checking them against the shape `.agents/skills/requirements-spec/SKILL.md`'s "Evidence" section sets. That file is project-owned, so a sync never rewrites it, and the seeded `scripts/requirements_evidence_baseline.json` arrives empty: an existing project's older free-text Evidence paragraphs fail every commit immediately after syncing. Before the first commit after syncing, either rewrite the specification's Evidence paragraphs to the new shape or seed `scripts/requirements_evidence_baseline.json` with the current failures. (#652)
- `template/scripts/check_review_gate.py` now fails a `Review:` Standards or Spec entry (other than the light gate's `n/a`) that does not record `clean-context` (or `clean sub-agent`); `template/.github/workflows/review-gate-check.yml` runs this on every PR event. After syncing, any open PR, and any project-owned brief or template text that dictates the `Review:` wording in other words, fails this check immediately. Update every open PR's body and any such text before relying on the check. (#644)

- After syncing, re-paste the text between the markers in `docs/agents/coordinator-core-snippet.md` into the harness's project-instruction field again — the coordinator's reload proof now carries the fetched `origin/main` sha, the self-check always re-fetches rather than trusting an existing copy, and a timer/sibling/owner ping asking to confirm or reload now triggers the full check. (#666)
- After syncing, answer (or accept the defaults for) the new `local_full_suite_script` and `local_full_suite_publish_var` Copier questions, which let a project name its own local-full-suite stand-in script and publish-switch environment variable instead of the hard-coded `local-full-suite.sh`/`LOCAL_FULL_SUITE_PUBLISH` names; a project carrying a forge-override entry for this naming mismatch can retire it once this syncs. (#598)
- After syncing, create the `deferred-accepted-risk` label (the colour and description `scripts/bootstrap.py`'s `ensure_labels` gives it, since `forge-sync` only creates labels on first generation) and move any `hanging` item that actually records an accepted risk onto it; `hanging` itself now covers only a gap deliberately deferred to a later point in time. (#614)
- After syncing, create an `UPSTREAM_SRC_READ_TOKEN` repository secret (a read-only token scoped to the template source) if the project's own `_src_path` is private; the SDLC-wording-hold step in `review-gate-check.yml` reads it when cloning that source, and a sync PR's hold step fails closed in CI without it. (#619)
- After syncing, `check_forge_entrypoint.py` now also checks that `AGENTS.md`, where it exists, stays a thin shell (no `##`-or-deeper heading, 300-word cap, no 30+-character line duplicated from `CLAUDE.md`/`.forge/*`); a project whose own `AGENTS.md` has grown real content will need trimming before its next commit passes. (#369)
- After syncing, `docs/software-development-lifecycle.md` carries SDLC-119 (new) and a reworded SDLC-042; `forge-sync` holds the sync PR at this point until the project's own owner approves the new wording (SDLC-117), but expect that hold — it is not a sync failure. (#652, #653, #646)
- After syncing, `template/.forge/feature-pipeline.md.jinja` and `template/.agents/skills/improve-codebase-architecture/SKILL.md` cite `docs/principles.md`, "Don't repeat yourself" by heading; that principle is seeded only into a newly generated project, so an existing project gets the citation without the principle it points at. Adopt the cited wording (it needs the project's own owner's exact-wording approval, SDLC-068) or note where an equivalent principle already lives under a different heading. (#642, #648)
- After syncing, an SDLC sync PR (one where `.copier-answers.yml`'s `_commit` moves across a change to upstream's `docs/software-development-lifecycle.md`) must carry a `SDLC upstream changes: <old>..<new> held: ...; current: ...` field on the PR body; `check_sdlc_wording_hold.py` now re-derives what upstream actually changed and fails the hold-check without it. An open sync PR already underway when this syncs needs that field added. (#597)
- After syncing, `self-review`'s checklist runs a new "Sync-impact category checklist" before any diff is recorded `release:internal` or `Release note: none`, in a project that itself ships shared process, scaffolding or configuration other repositories pull in on their own schedule; it adds a review step, not a mechanical check. (#678)
- After syncing, list this project's shared, git-ignored dependency directories in `scripts/worktree_shared_paths.txt`; stage 0 fills it only for a newly generated project, so an existing project's copy arrives with comments only and `worktree_setup.py` symlinks nothing until the integrator fills it in. (#57)

Plus 21 internal changes.

## v0.1.0 (2026-11-08)

The first tagged release of TheForge: a Copier template that gives a new or existing repository an engineering process for software built mostly by AI agents under a human owner, and keeps that process current through `forge-sync`.

### Enhancements

#### Generating and adopting a project

- Added **project generation** with `copier copy --trust`: the full process behind a single `.forge/entrypoint.md` import, and a bootstrap step that creates the labels and five standing trackers using a narrowly scoped token and refuses an over-broad one. (#113, #32)
- Added **adoption into an existing repository**, with a retrofit skill, a precondition guard and a documented landing sequence. (#55, #165)
- Added **stage 0 project initiation** from one checklist: toolchain answers, a coverage floor the rules hold the project to, and offers of stack-specific skills and a documents-and-diagrams build. (#67, #40, #380)
- Added a generated **process map and skills index**, so every skill and reference doc is findable from one list. (#251)

#### Feature pipeline and tickets

- Added the **feature pipeline** from idea to architecture pass, with a checklist on each feature, `needs-grilling` as a ticket state, a split of design work into `ready-for-structure` and `ready-for-feature-design`, a stage 3 route that skips stages 5 and 8 for a single low-risk ticket, and checklist item 9 ticked only once its filed findings are resolved. (#478, #458, #394, #487)
- Added **release-note labels** on tickets and a `Release note:` field on PRs, with the `release-notes` skill as the only way notes are drafted. (#395)
- Added **capability tiers** (design, review, build, mechanical) with a tier gate on every design-tier and review-tier entry point, and a model-cost efficiency principle. (#282, #385)

#### Review and merge gates

- Added the **review gate**: Standards and Spec reviews by clean-context sub-agents, then a mandatory self-review that checks mutually dependent files and fix-the-class lists, and stops when no sub-agent tool exists. (#77, #279)
- Added a **mechanical review-gate check** of each PR's `Review:` field, run at the merge step. (#259, #503)
- Added a **closed list of changes that need the owner's approval** before merge: requirement, SDLC and principle wording, plus what a numbered statement requires. (#254, #255)
- Added **post-merge review** with a tracker of pending-review notes trusted only from authorized commenters, one canonical watermark line and a STRIDE security axis. (#36, #100)
- Added **pre-commit guards** for branch names, module and function size, dead code, snapshot tests, dependency pins and one-sentence-per-line rule files, each with tests that go red when the check is removed. (#26, #27, #28)

#### Staying current

- Added **`forge-sync`**: wraps `copier update`, resolves conflicts against `docs/forge-overrides.md`, holds synced SDLC wording for the owner's own PR, surfaces upstream candidates as owner decisions, and targets the latest release. (#54, #42, #89, #90)
- Added **sync supply-chain checks**: a render-and-diff check, a duplicate scan, a trust diff before `--trust` runs `copier.yml` changes, a mechanical check of the sync PR's trust record, and a drift check. (#114, #75, #337)
- Added a **skills lock** that fails when a vendored skill no longer matches its recorded hash. (#23, #172)

#### Coordination

- Added the **coordinator core**, a coordinator-only rule file loaded at session start from a project-instruction snippet, with a truncation guard, a codeword and mid-file proof of a whole read, codeword rotation, a drift check and a check that the owner's notes survive updates. (#381, #389, #550)
- Added **coordinator rules** for the default queue, thread resolution, build-thread slots and approval requests that name their closed-list item, and a rule that the owner's coordinator notes survive every project-instructions update. (#58, #416, #260)

#### Documents and diagrams

- Added a **unified document and diagram build**: manifest-driven, with Mermaid and D2 diagrams rendered by fence class, cross-document consistency checks, per-document diagram overrides, a pinned toolchain and a CI workflow. (#56)

### Bug fixes

None.

### Known issues

- Review, neutrality and merge-text checks are rules a push credential can skip: nothing server-side protects `main`, release tags or `green`, which the owner accepted. (#74)
- `check-merge-text.sh` can detect, but cannot prevent, a merged squash message that differs from the one it scanned, and nothing yet makes a merger run the check. (#539)
- The merge-time scan does not enforce the head pin it prints, so a push after the scan can land content the scan never saw. A merge run from the PR's own branch can also use weakened scripts. The owner accepted both risks: detection after the merge is the control. (#549)
- A coordinator's reload proof can be found with a plain grep of the mid-file check word, so the proof does not guarantee a whole read. The owner accepted this as residual risk. (#555)
- The raw-clone tripwire passes a raw copy of this repository's own current tree. (#533)
- The shipped guards `check_pins`, `check_coverage_baseline`, `check_one_sentence_per_line` and `check_branch_name` have no test that goes red when the check is removed. (#534)
- A harness that does not follow `@`-imports recursively may load only `.forge/entrypoint.md` and miss the rule files it imports. (#86)
- A project spread over several repositories has no single point of truth for policy, skills and instructions. (#1)
- A generated project keeps both a populated `AGENTS.md` and `CLAUDE.md`, which can drift apart. (#369)
- The review-gate check runs at the merge step only, with no CI workflow behind it. (#505)
- Mermaid rendering needs a Chromium installed on the machine; lower-infrastructure rendering is not yet settled. (#468)
- 1 further architecture finding is deferred rather than scheduled (epic #343): shipped rule and skill files that still say "the template" from TheForge's own viewpoint. (#543)

### For integrators

**Breaking changes:**

- Projects that synced from `main` before this release must, after syncing, paste the text between the markers in `docs/agents/coordinator-core-snippet.md` into the harness's project-instruction field, because sync cannot reach it, and again after any later sync that changes the snippet. The old condensed-copy generator and compose step, and the `copier.yml` task that ran it, are removed; drop any step that calls them. (#389, #512, #550)
- The `ready-for-design` label is retired in favour of `ready-for-structure` (ticket level, same meaning) and `ready-for-feature-design` (feature level). Relabel open tickets after syncing. (#478)
- A project with `mermaid` fenced content whose build let `mmdc` fetch its own Chromium now needs `CHROMIUM_EXECUTABLE_PATH` set to an installed Chromium or Chrome binary; otherwise that document's render is skipped with a logged error and the build reports failure. (#446)

- Added the environment variable `CHROMIUM_EXECUTABLE_PATH`, read by `doc-build-setup`'s Mermaid renderer. (#446)
- Generation and sync need Copier 9.6.0 or later and `--trust`, because the template runs one post-creation task and `forge-sync` reviews any `copier.yml` change before trusting it. (#75)
- With release tags in place, `copier copy` and `forge-sync` take the latest tag rather than whatever `main` holds. (#90)
