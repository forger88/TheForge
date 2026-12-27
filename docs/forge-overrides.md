# Forge overrides

Every local edit to a forge-owned file is recorded here, in the same PR as the edit (`.forge/forge-overrides.md`).
A forge-owned file is any file TheForge ships outside the project-owned and seeded lists `.forge/forge-overrides.md` names: that covers `.forge/`, the skills under `.agents/skills/`, `instructing-agents.md`, `scripts/project_init_checklist.md`, the generated reference docs under `docs/agents/`, and the guard-bearing configuration (`scripts/*.py`, `.pre-commit-config.yaml`, the workflows, `.devcontainer/devcontainer.json` and `.claude/`).
Edits to a seeded file (the baselines, allowlists and other data files `.forge/forge-overrides.md` lists under "Seeded files") are not logged here.
`forge-sync` reads this file before every `copier update`, so a conflict on a logged file is expected and resolved in the project's favour unless upstream now covers the same need.
An unlogged edit to a forge-owned file is a review finding.

This file is project-owned: TheForge created it once and a sync never touches it.

## Entry shape

```md
### <path of the forge-owned file>

**Changed:** <which sentences or section, and to what>

**Why:** <the project need, citing the ticket>

**Upstream candidate:** <yes, rewritten generically | yes — proposed as <ticket link or "drafted in <sync PR link>">, <date> | no, project-specific | no — declined by owner, <date>>
```

Remove an entry once the change has gone upstream and come back through `forge-sync`, or once the local edit is reverted.

## Overrides

### `scripts/check_branch_name.sh`

**Changed:** deleted, with its hook and the pre-merge call to it.

**Why:** the owner removed the branch-name constraint entirely (ticket 1644); root mirrors the template edit made in the same PR.

**Upstream candidate:** already upstream (the template is edited in the same PR); remove this entry at the next self-sync.

### `scripts/test_check_branch_name.py`

**Changed:** deleted with the script it tested.

**Why:** the owner removed the branch-name constraint entirely (ticket 1644); root mirrors the template edit made in the same PR.

**Upstream candidate:** already upstream (the template is edited in the same PR); remove this entry at the next self-sync.

### `scripts/test_root_review_gate_matches_template.py`

**Changed:** `check_branch_name.sh` leaves `MIRRORED_GATE_SCRIPTS`.

**Why:** the owner removed the branch-name constraint entirely (ticket 1644); root mirrors the template edit made in the same PR.

**Upstream candidate:** already upstream (the template is edited in the same PR); remove this entry at the next self-sync.

### `scripts/local-full-suite.sh`

**Changed:** `check-branch-name` leaves `SKIP_ALWAYS`.

**Why:** the owner removed the branch-name constraint entirely (ticket 1644); root mirrors the template edit made in the same PR.

**Upstream candidate:** already upstream (the template is edited in the same PR); remove this entry at the next self-sync.

### `coordinator-core.lock.json`

**Changed:** refreshed for the re-read core.

**Why:** the owner removed the branch-name constraint entirely (ticket 1644); root mirrors the template edit made in the same PR.

**Upstream candidate:** already upstream (the template is edited in the same PR); remove this entry at the next self-sync.

### `.github/pull_request_template.md` — the Self-review performer reads `this thread`, ahead of the render

**Changed:** the `Self-review:` placeholder names its performer as `this thread, or sub-agent <id> of this thread` where the render has `<session>` wording, per this repository's `CLAUDE.md` (the performer on a `Review:` line is never a session link here), and the header comment names the root-only `Neutrality:` line.

**Why:** `scripts/check-merge-text.sh` refuses a harness session link in PR text.

**Upstream candidate:** no, project-specific.

### `.pre-commit-config.yaml`

**Changed:** the `no-issue-refs` and `denylist` hooks' `exclude:` patterns gained rendered-path exclusions. First landed (self-retrofit part 1, slice 3) as exact paths: `.copier-answers.yml`, `.forge/`, `.agents/skills/`. Widened (self-retrofit part 2, slice 4), once rendering the rest of the forge content surfaced more rendered paths carrying the same real-tracker-number and real-owner-account shape than slice 3 alone had landed, to: `NOTICE.md` (carries the real `repo_owner` answer); every direct markdown file under `docs/agents/` except `lessons.md` and `operational-constants.md` (both project-owned and hand-maintained, never forge-generated — this also replaced the exact matches with the general pattern); and `scripts/project_init_checklist.md` (forge-generated, same scope this file's own header already names as forge-owned).

**Why:** TheForge's own self-retrofit renders these at root; `.copier-answers.yml`/`NOTICE.md` name the owner account and the rendered `.forge/`/`docs/agents/`/`scripts/project_init_checklist.md` files carry real tracker numbers through the `*_ref` variables, which the two hooks would otherwise reject. The patterns name only the rendered paths, never a directory forge-source itself lives in, so `template/` stays scanned and `denylist-not-shipped-render` still checks the render (threat-model T4).

**Upstream candidate:** no, project-specific. This file is never copied into a generated project; `template/.pre-commit-config.yaml.jinja` is TheForge's shipped consumer config, and it already carries the analogous shape for a consumer's own rendered forge paths.

**Also (re-merged after the self-sync onto 7d2f73e):** the root file again differs from the render only by the deleted hook below.

**Also:** the `check-branch-name` hook and the `guard-script-tests` pattern's `check_branch_name` alternative are deleted (ticket 1644; `template/.pre-commit-config.yaml.jinja` is edited in the same PR).


### `.pre-commit-config.yaml` — `docs/release-notes.md` warn-only issue refs

**Changed:** `no-issue-refs`'s `exclude:` gained `^docs/release-notes\.md$`, and a new hook, `no-issue-refs-release-notes`, scans that one path with `scripts/check-no-issue-refs.sh --warn` instead. `denylist` is untouched; it still runs on `docs/release-notes.md` in its normal failing mode.

**Why:** the owner's committed release-notes document (CLAUDE.md, "Tagging a release of this repository") legitimately cites this repository's own merged PR numbers by design — its entries cite the PRs they describe, the same content the tag message always carried — so the strict `no-issue-refs` hook would fail on every release-notes edit. The tagging procedure already treated the tag's own notes file this way (`--warn`, never failing) before release notes were a committed file; this carries the same warn-only treatment over to the committed path.

**Upstream candidate:** no, project-specific. `no-issue-refs` and its commit-msg counterpart are TheForge-staging-only hooks (project-neutrality has no equivalent for a generated project), so `template/.pre-commit-config.yaml.jinja` has no matching hook to widen.

### `.pre-commit-config.yaml` — TheForge meta-guard hooks

**Changed:** self-retrofit part 2 (slice 4) renders this repository's own `.pre-commit-config.yaml.jinja` at root, the same way any consumer gets it, and merges it with every hook this repository already had before that render (the meta-guard hooks that govern `template/` as forge-source, listed under the "TheForge's own meta-guard hooks" heading in the merged file). Two id collisions came out of the merge, both renamed on the pre-existing (template-scoped) side to keep both hooks distinct and both active (I3): `one-sentence-per-line` → `one-sentence-per-line-template` (scans `template/.forge/*.md(.jinja)?`; the rendered `one-sentence-per-line` now scans root `.forge/*.md`), and `skills-lock` → `skills-lock-template` (`--template` flag, scans `template/skills-lock.json`; the rendered `skills-lock` now scans root `.agents/skills/` and root `skills-lock.json`). `forge-entrypoint-template` already had a distinct id from the rendered `forge-entrypoint` before this slice, so it needed no rename.

**Open item O1 (double-scanning), resolved:** checked whether any hook on either side now scans the same file as a hook on the other side. None does: every meta-guard hook's `files:`/`entry:` scope is `template/`-rooted (or, for the two renamed ones, explicitly re-scoped to stay that way), and every rendered consumer hook's scope is root-rooted, disjoint from `template/`. The two renamed hooks keep their original file scope unchanged; only their ids moved, so no hook newly scans a file it didn't already scan, and no file is now scanned twice by two hooks claiming to do the same check.

**Why:** TheForge rendering its own consumer template end-to-end is this self-governance feature's whole point; landing the collision without the renames would have silently disabled one of two genuinely different checks that happened to share an id, which is exactly the I3 invariant this slice exists to protect.

**Upstream candidate:** no, project-specific. The rename only exists because this one repository runs both the forge-source hooks and a rendered copy of its own consumer hooks side by side; no generated project has that collision, so `template/.pre-commit-config.yaml.jinja` needs no equivalent change.

### `.pre-commit-config.yaml` — `coordinator-core-template` hook

**Changed:** added `coordinator-core-template`, a meta-guard hook alongside the rendered `coordinator-core` hook, checking `template/.forge/coordinator-core.md.jinja`'s own shape the same way `coordinator-core` checks the rendered root copy. It never comes from a template render (no generated project has a `template/` to check), so each sync's merge conflicts on it the same way the other meta-guard hooks above do; this entry retroactively logs it, found unlogged during a later sync.

**Why:** same as "TheForge meta-guard hooks" above — this repo runs both the forge-source hook and the rendered consumer hook side by side.

**Upstream candidate:** no, project-specific, same reason as "TheForge meta-guard hooks" above.

### `.pre-commit-config.yaml` — `coordinator-core-lock` hook

**Changed:** added `coordinator-core-lock`, which runs `check_coordinator_core.py lock` against the root-only `coordinator-core.lock.json`. It never comes from a template render and is not in `template/.pre-commit-config.yaml.jinja`. Its `files:` filter lists every source file the core condenses, `.forge/tickets-and-branches.md` and, since [ticket 1429](https://github.com/forger88/TheForgeStaging/issues/1429), `.forge/main-health-patterns.md` included; `scripts/test_precommit_hook_coverage.py`'s `CoordinatorCoreLockFilesPatternCoversEveryCondensedSource` fails this pattern against every `Condenses:` source `coordinator-core.md` cites, so it widens whenever a new source is added.

**Why:** the lock hashes the `template/` text of the shared sources the coordinator core condenses, so it is a TheForge maintainer's guard; a consumer's rendered sources differ per project, so a shipped lock would churn. Consumers keep `shape`, `rotated`, `drift` and `notes`.

**Upstream candidate:** no, project-specific.

### `.pre-commit-config.yaml` — `template-scripts-tests` hook

**Changed:** added `template-scripts-tests`, running `python3 scripts/run_guard_tests.py -s template/scripts -p 'test_*.py'` (the hermetic runner; it ran plain `unittest discover` before). It never comes from a template render (no generated project has a `template/` to test) and is not in `template/.pre-commit-config.yaml.jinja`. Found unlogged during the 2026-11-07 sync to `2861902`, which also widened `guard-script-tests`'s own comment and trigger upstream: upstream's new `guard-script-tests` comment ("Most are tested once in TheForge itself; only the two rendered-state tests ... run here") is written for a consumer that has no `template/scripts/` to run those other tests against; this project does, via this hook, so it keeps its own comment on `guard-script-tests` explaining the split instead of taking upstream's.

**Why:** most of `template/scripts/test_*.py` stopped shipping to consumers (a later sync landed `copier.yml`'s `_exclude` list for this); this repository is the one place left that still has to run them, directly against the `template/scripts/` source they're written against, the same shape `template-doc-tools-tests` already uses for `docs/tools/tests/`.

**Upstream candidate:** no, project-specific, same reason as "TheForge meta-guard hooks" above: no other repository runs both a forge-source and a rendered copy of its own template side by side.

### `.pre-commit-config.yaml` — `workflow-yaml-template` hook

**Changed:** the forge-source `workflow-yaml` meta-guard hook, which checks `template/.github/workflows/`, is renamed `workflow-yaml-template` and re-scoped to `^template/` paths only, because the rendered consumer config now ships a `workflow-yaml` hook of the same id for the root workflows.

**Why:** the hook-id collision convention below: the two hooks check different files, and both must stay active.

**Upstream candidate:** no, project-specific, same reason as "TheForge meta-guard hooks" above.

### `.pre-commit-config.yaml` — forge-source/rendered-consumer hook-id collision convention

**Changed:** stated the convention the entries above each applied by hand, as its own documented rule: whenever a new forge-source meta-guard hook's id would collide with a rendered consumer hook of the same name (the id already present from rendering `template/.pre-commit-config.yaml.jinja` at root), rename the forge-source side `<id>-template` and keep both active. `scripts/test_precommit_hook_coverage.py`'s `NoHookIdCollidesAcrossForgeSourceAndRenderedConsumer` is the mechanical half of this entry: it fails on any `- id:` defined more than once in `.pre-commit-config.yaml`, which is what an un-renamed collision always produces in this one file (the rendered copy always carries every template id unchanged, so a forge-source hook sharing one without the suffix is a literal duplicate, not a second file to diff against). Its fifth application is `workflow-yaml-template` (entry above).

**Why:** four collisions happened by hand before this was written down anywhere (`one-sentence-per-line`, `skills-lock`, `forge-entrypoint-template` pre-existing, `coordinator-core-template`); the fourth shipped unrenamed for a time because nothing caught it before merge.

**Upstream candidate:** no, project-specific. TheForgeStaging is the only repository running both a forge-source and a rendered copy of its own template side by side; `template/.pre-commit-config.yaml.jinja` needs no equivalent.

### `.gitignore`

**Changed:** unioned with the forge-shipped `.gitignore` (self-retrofit part 2, slice 4). Every forge line landed; six root-only lines stayed on top of it: `*.swp` (not implied by any forge pattern) and five pre-commit-hook-coverage probe paths (`/scripts/.precommit_probe_scratch/`, `/probe_rendered_root.md`, `/docs/agents/probe_rendered.md`, `/.agents/probe_agents_sibling.md`, `/.forgex/`) that `scripts/test_precommit_hook_coverage.py` creates and cleans up as scratch fixtures.

**Why:** the probe paths are this repository's own guard-test fixtures (added in the slice landing the `.forge/` import and the skills together); nothing forge-shipped anticipates them, and dropping them would commit test scratch output on a run that doesn't clean up.

**Upstream candidate:** no, project-specific. `.gitignore` is a seeded file (`.forge/forge-overrides.md`'s "Seeded files" list), not a forge-owned one this file's header scope covers, but the design doc for this feature calls for logging a `.gitignore` union here when a root-only line survives it, so the entry is kept consistent with that rather than left unlogged.

### `.github/pull_request_template.md`

**Changed:** rendered the forge-shipped template at root (self-retrofit part 2, slice 4), keeping every section it ships (`Before:`/`After:`/`How:`/`Requirements:`/`Process:`/`Release note:`/`Evidence:`/`Tests:`/`Guides:`), and adding one override section the shipped template has no equivalent for: `Neutrality:`, placed just before `Door:`. `Requirements:` reads `none (internal)` until this repository has a requirements specification of its own (no stage 0 has run here yet); `Process:` already applies, since `CLAUDE.md` imports the forge entrypoint.

**Why:** every PR to this repository goes through the project-neutrality checks (`CLAUDE.md`, "TheForge stays project-neutral"), which record their mechanical-scan and fresh-reviewer results on the PR the same way `Tests:`/`Evidence:` record theirs; no consuming project has an equivalent check, so the shipped template carries no line for it.

**Upstream candidate:** no, project-specific. `template/.github/pull_request_template.md.jinja` needs no `Neutrality:` line, since project-neutrality is a TheForge-repository-only concern, not something a generated project's own PRs are reviewed against.

### `scripts/check_module_size.py`, `scripts/check_no_snapshots.py`

**Changed:** both scripts' vendored-path exclusion tuple (`VENDORED_PREFIXES` / `_VENDORED_PREFIXES`) gained `"template/"` alongside the existing `".agents/skills/"` entry. Found running the merged `.pre-commit-config.yaml` for the first time (self-retrofit part 2, slice 4): both scripts do a full `git ls-files` tree walk regardless of which files pre-commit's own trigger passed them, so once `module-size`/`no-snapshot-assertions` landed at root, that walk reached into `template/` and flagged a vendored third-party skill file (`template/.agents/skills/impeccable/scripts/live-browser.js`, over the module-size cap) and the `no-snapshot-assertions` checker's own byte-identical `template/` copy of itself (its `SELF` self-exclusion only resolves its own root-invoked path, not the separate `template/scripts/check_no_snapshots.py` file).

**Why:** `template/` is forge-source, not this project's own code — the same reason `.agents/skills/` (root, rendered) is already excluded — but no other consuming project has a `template/` directory at all, so this gap was invisible until this repository rendered and ran these hooks against itself.

**Upstream candidate:** no, project-specific. `template/scripts/check_module_size.py.jinja`/`template/scripts/check_no_snapshots.py` need no `template/` exclusion for any other consumer, since none of them has a `template/` directory.

### `.github/workflows/review-gate-check.yml`

**Changed:** deleted at root. The check it ran (`scripts/check_review_gate.py`, plus the lifecycle-wording and trust-record guards) runs in `scripts/check-merge-text.sh` at the merge instead. `.forge/review-gate.md`, `.agents/skills/forge-sync/SKILL.md` and `scripts/check_review_gate_local.sh` still describe the workflow as always-on; they are forge-owned and left unedited, so read them as "the merge-time check" here. `WorkflowPinsTheGuardCheckoutToBase` in `template/scripts/test_check_forge_sync_trust_record.py` (no root copy any more: it no longer syncs to a generated project; it runs here directly, via `template-scripts-tests`) skips when the workflow file is absent.

**Why:** the owner does not want Actions credits spent on CI; the workflow also never ran, because an unquoted `Review: ` in a step name made it invalid YAML. Restoring it is parked in a hanging ticket ("Re-enable review-gate-check as a CI workflow if the local merge-step check proves unreliable").

**Upstream candidate:** no, project-specific. The template's copy has the same YAML bug, tracked in the ticket "Fix invalid YAML in template review-gate-check workflow".

### `.agents/skills/build-thread-brief/SKILL.md`

**Changed:** the "post-merge review tracker is" line moves back under the Handover bullet it belongs to (also changed in `template/`; ticket 1617); added a "Forge-porting tickets" bullet: a ticket whose content ports material from a consuming project runs `CLAUDE.md`'s "Back-porting from a consuming project (upstream first)" steps 1-3 and "TheForge stays project-neutral"'s three checks, recording the result on the PR's `Neutrality:` field. The bullet's worked-example citation names two of this repository's own issue numbers, which `template/` does not carry. Re-checked at the self-sync to `v0.4.1-10-g3c88c30`: upstream's changes to this file merged cleanly alongside the bullet. Re-checked at the self-sync to `v0.4.1-105-g0d3112d`: the same. Also: the Handover bullet covers a batch (per-ticket labels, one completion post, split on a stall). [Ticket 1607](https://github.com/forger88/TheForgeStaging/issues/1607) adds three bullets (self-tracking and rotation, build performance report, impediments) and a reason bullet; the same change is already in `template/`.

**Why:** the ticket "Decide how a ticket that ports content into TheForge names its decontamination pass" (serving an open owner question an earlier forge-porting ticket carried, since answering it there would have blocked that ticket's own build): nothing made a build thread's brief name the back-porting procedure for a future forge-porting ticket, so a thread picking one up through the ordinary queue would run the standard mechanical scan against the committed denylist only, missing the source project's own terms. The owner chose the standard-brief-line option over a dedicated skill.

**Upstream candidate:** no, project-specific. Porting content *into* TheForge from a consuming project is a concept unique to this repository's own self-governance; no generated project has one.

### `.forge/main-health-patterns.md`

**Changed:** added a paragraph to "Patterns worth recording" naming this repository's own fourth recurrence of the same post-merge-review finding shape, with its merged-PR history. The paragraph cites this repository's own merged-PR history, which `template/` does not carry.

**Why:** `.forge/main-health-patterns.md`'s own header says this file states what the Main Health thread watches "for this project"; the fix ticket that introduced this paragraph named this exact path for recording the recurrence, and most of the paragraph cites this repository's own merged-PR history throughout, so it reads as this project's own experience, not generic guidance any consuming project could use unchanged. Its closing sentence is the exception — found on a second look at this log, prompted by the owner asking what else might have been wrongly kept local-only after the `forge-sync` skill's own candidate (above): the lesson that a category-shaped PR search by file path misses hits outside the paths it happened to list, and that a periodic full-range re-sweep is the fix, carries no real issue number and reads as a general Main Health lesson, the same shape as the three already-generic patterns listed just above it in this file.

**Upstream candidate (closing sentence only):** yes — proposed as [ticket 718](https://github.com/forger88/TheForgeStaging/issues/718), 2026-11-15. The rest of the paragraph stays `no, project-specific`.

### `.agents/skills/post-merge-review/SKILL.md`, `.agents/skills/queue-sweep/SKILL.md`, `.forge/model-tiers.md` — real-issue-number citations

**Since the self-sync to `v0.4.1-291-gcdcb1447` (ticket 1697):** the sync took upstream's other changes to this file; the difference this entry records is unchanged.

**Changed:** four sentences carry a parenthetical citation of one of this repository's own issue numbers (post-merge-review's step 4 tier gate, queue-sweep's finding (e), and model-tiers.md's self-report paragraph), where the `template/` mirror carries the same sentence generically, with no number. Each citation lands at root only, in the same PR that also updated the `template/` mirror generically — the PR that touched post-merge-review's paragraph says so in its own body ("The root file's version also cites the issue; the `template/` mirror omits that citation to stay neutral."). Found unlogged during the 2026-11-15 self-sync to v0.2.0: `copier update` raised the first two (post-merge-review, queue-sweep) as merge conflicts against the newly-released, still-generic `template/` wording, resolved by keeping the project's cited version unchanged (no net diff against the pre-sync file, since the resolution matches what was already there); the third (model-tiers.md) was never part of a conflict at all — upstream hadn't touched that sentence in this sync's range — and only surfaced because "Check the result"'s full render-diff compares root against a clean render regardless of what `copier update` itself touched. This entry retroactively logs all three the same way, so a later sync's conflict resolution keeps the citations instead of taking upstream's uncited version. The 2026-11-29 self-sync to `65f62b5` took upstream's new `queue-sweep` wording (the retired `Serves` check) and kept the cited sentence. Re-checked at the self-sync to `v0.4.1-10-g3c88c30`: upstream's changes to post-merge-review merged cleanly alongside the citations. The same file also carries the duplicate-closed Must rule ([ticket 1717](https://github.com/forger88/TheForgeStaging/issues/1717)) in root and `template/` alike, pending the next self-sync.

**Why:** these decision/behaviour citations are, like the rest of this repository's self-governing docs (see ".pre-commit-config.yaml" above and the render-path exclusions it documents), citing this project's own real tracker history; `template/`'s copy stays neutral per "TheForge stays project-neutral" (`CLAUDE.md`), so the two can never converge on their own.

**Upstream candidate:** no, project-specific. Each citation names a real issue number from this repository's own tracker; `template/`'s mirror has no equivalent repository to cite.

### `.pre-commit-config.yaml` — guard-test hooks run through the hermetic runner

**Changed:** the root-only `template-scripts-tests` and `template-doc-tools-tests` hooks, and the `guard-script-tests` hook's trigger, run `scripts/run_guard_tests.py`; that trigger is wider than the rendered one (it also fires on `copier.yml`, the template copies of the runner and the pre-merge script, and several `template/` skill and Jinja paths), and its comment cites the two root parity tests that exist only here.

**Why:** a guard test whose git call reaches a real remote hangs a hook on a credential prompt, so every `unittest discover` entry here goes through the runner, as the rendered `guard-script-tests` hook already does. The two hooks above never come from a template render, and the trigger names `template/` paths a consumer lacks.

**Upstream candidate:** no, project-specific.

### `.pre-commit-config.yaml` — sidecar-test trigger

**Changed:** root `guard-script-tests` also triggers on `docs/release-notes.md` and the release sidecars, because `scripts/test_release_notes_sidecar.py` is root-only. The `collect` and `release-notes` edits that shared this entry are now in the render, so they are not overrides any more.

**Why:** a notes-or-sidecar-only commit never ran the sidecar test.

**Upstream candidate:** no, project-specific.

### `CLAUDE.md` — the performer form on a `Review:` line

**Changed:** nothing in any of the three files; root `CLAUDE.md`'s "Review gate for this repository's own PRs" says that here the performer is `sub-agent <id> of this thread` (or the thread's name), never a harness session link, where all three files name `sub-agent <id> of <session link>`.

**Why:** `scripts/check-merge-text.sh` refuses a harness session link in a PR's title, body or merge message, so a builder following the imported form word for word is refused at merge.

**Upstream candidate:** no, project-specific: the refusal is a root-only guard.

### `.pre-commit-config.yaml` — `template-scripts-tests` trigger for the tracker-doc section guard

**Changed:** the `template-scripts-tests` hook's `files:` filter also matches `template/docs/agents/issue-tracker.md.jinja` and every `template/.agents/skills/<name>/SKILL.md` (or `.jinja`), so `template/scripts/test_tracker_doc_sections.py` runs on a commit that touches only the tracker doc or a skill.

**Why:** the guard reads those files and not a script, so the existing script-only trigger would skip it exactly when it matters.

**Upstream candidate:** no, project-specific: `template-scripts-tests` is a root-only hook, and the test it runs ships to no project.

### `.pre-commit-config.yaml` — `guard-script-tests` trigger for the coordinator-core root-versus-template tests

**Changed:** the `guard-script-tests` hook's `files:` pattern also matches the root coordinator core, the template's core source and the lock, so the root-only `scripts/test_coordinator_core_root_vs_template.py` runs when any of them changes.

**Why:** that test compares the two cores' provenance and codewords; without the trigger a change to either core would not run it before the default branch (the lock has its own hook too).

**Upstream candidate:** no, the comparison exists only in TheForge's own repository, where the template source lives beside its render.

### `.agents/skills/release-notes/SKILL.md` — the merge-text scan named by its root script

**Since the self-sync to `v0.4.1-291-gcdcb1447` (ticket 1697):** the sync took upstream's other changes to this file; the difference this entry records is unchanged.

**Changed:** the skill's step 8 names `scripts/check-merge-text.sh` for the merge-text scan, where the `template/` skill says "where the project has a merge-text scan". Re-checked at the self-sync to `v0.4.1-105-g0d3112d`, which kept this sentence over upstream's generic one.

**Why:** `scripts/check-merge-text.sh` is a root-only script, so this repository's release threads are told to run it by name.

**Upstream candidate:** no, project-specific: the script it names exists only at this repository's root.
**Also (ticket 1644):** the release-notes branch instruction reads "Cut a branch (`release-notes-vX-Y-Z`)", dropping "named for the change"; `template/.agents/skills/release-notes/SKILL.md.jinja` is edited in the same PR.


### `.pre-commit-config.yaml` — `guard-script-tests` trigger for the ADR number guard

**Changed:** the `guard-script-tests` hook also runs when a file directly under `docs/adr/` changes, so a commit that adds or renames an ADR runs `scripts/test_adr_numbers_unique.py` before it lands; a root-only addition with no `template/` counterpart, since a generated project ships no such test.

**Why:** two ADRs once took the same number from parallel branches, and the test is only useful if the commit that introduces the second one runs it.

**Upstream candidate:** no, this repository's own ADR guard.

### `.pre-commit-config.yaml` — `guard-script-tests` trigger for the value macro and the shared templates

**Changed:** the `guard-script-tests` hook's `files:` pattern gained the values-file template and every `.jinja` file under `template/.forge/` and `template/.agents/skills/`, so the multi-mode pointer test runs when the macro or any shared rule or skill template changes.

**Why:** a bare per-repo answer put back in a shared template is caught only by that test, which would otherwise run only on a change to `scripts/` or `copier.yml`.

**Upstream candidate:** no, project-specific: the hook is this repository's own, and `template/.pre-commit-config.yaml.jinja` carries the consumer's config.

### `.pre-commit-config.yaml` — pin-trigger hooks

**Changed:** `guard-script-tests`'s `files:` gained both `implement-with-merge` skill paths (root and template), which `scripts/test_release_thread_reminders.py` pins; `template-scripts-tests`'s `files:` gained `scripts/check_known_issues.py` and `scripts/release_internal_count.py`, whose only tests live under `template/scripts/`.

**Why:** an edit to a pinned file that no hook triggers on ran none of its tests, so a deleted pinned sentence or a root-only script edit passed pre-commit. `scripts/test_pre_commit_pin_triggers.py` holds the triggers.

**Upstream candidate:** no, project-specific. Both hooks are root-only meta-guards that never ship into a generated project.

### `.pre-commit-config.yaml` — `no-forge-ids` hook

**Changed:** a new TheForge-only meta-guard hook, `no-forge-ids`, runs `scripts/check_no_forge_ids.py` over staged files under `template/` (excluding what `copier.yml`'s `_exclude` leaves unshipped), failing on a TheForge ADR number, or in a non-markdown file a requirement ID, cited without saying it is TheForge's.

**Why:** shipped text that cites `ADR-0019` or `FR-007` bare names the generated project's own ADR or requirement; the earlier guard covered only requirement IDs in the donation script.

**Upstream candidate:** no, this repository's own meta-guard: a generated project has no TheForge source to keep neutral.

### `.pre-commit-config.yaml` — the guard-script-tests trigger covers the marker helper, ahead of the render

**Changed:** the `guard-script-tests` hook's `files:` pattern also matches `template/scripts/markers.py`, so a template-only edit to it runs the root parity check.

**Why:** `scripts/markers.py` joined the mirrored scripts in `scripts/test_root_review_gate_matches_template.py`, and a template-only edit must fire the hook that compares the copies.

**Upstream candidate:** no, this hook is root-only and never ships into a generated project.

### `.pre-commit-config.yaml` — the guard-script-tests trigger covers the Known issues scripts' template copies, ahead of the render

**Changed:** the `guard-script-tests` hook's `files:` pattern also matches `template/scripts/check_known_issues.py` and `template/scripts/release_internal_count.py`, so a template-only edit to either runs the root/template identity test.

**Why:** that identity test lives in `scripts/test_pre_commit_pin_triggers.py` and ran only on a change to `scripts/`, so a template-only edit passed its commit and failed the next unrelated one.

**Upstream candidate:** no, this hook is root-only and never ships into a generated project.

### `.pre-commit-config.yaml` — the guard-script-tests trigger covers the companion review-gate workflow, ahead of the render

**Changed:** the `guard-script-tests` hook's `files:` pattern also matches `template/.github/workflows/review-gate-check.yml` and `template/scripts/forge_values.py`, so a template-only edit to either runs `scripts/test_review_gate_check_primary.py`.

**Why:** that test lives under `scripts/` and ran only on a change there, so a template-only edit to the workflow it guards passed its commit unchecked.

**Upstream candidate:** no, this hook is root-only and never ships into a generated project.

### `.github/pull_request_template.md` — the `Neutrality:` line names its reader

**Changed:** the `Neutrality:` placeholder (the root-only section the first entry for this file describes) asks for the fresh context-free reader as `sub-agent <id> of this thread`, beside its read-through result. Also: the Standards placeholder's `guards:` clause carries `checked:`. Also: the `Ticket:` hint shows the several-tickets form `Closes #<a>, closes #<b>`.

**Why:** `scripts/check_neutrality_record.py`, run by `scripts/check-merge-text.sh`, fails a merge whose line names no such reader or only a Standards, Spec or Self-review performer.

**Upstream candidate:** no, `Neutrality:` exists only at this repository's root.

### `.pre-commit-config.yaml` — the values file excluded from the issue-reference and denylist scans

**Changed:** the `no-issue-refs` and `denylist` hooks' `exclude:` patterns gained `^forge-values\.yml$`.

**Why:** the self-sync renders `forge-values.yml` at root with this repository's real tracker numbers and owner account, which both hooks reject elsewhere; the pattern names only the rendered file, so `template/` stays scanned.

**Upstream candidate:** no, project-specific: a generated project's own renders are not scanned by these two hooks, which this repository alone carries.

### `.pre-commit-config.yaml` — the guard-test hooks also fire on the multi-repo feature's own files, ahead of the render

**Changed:** `guard-script-tests` and `template-scripts-tests` match the multi-only `donate.py`, the session-start hook directory, the multi-only seeds, donated list and registry, the tests workflow, the PR template, the module-size script, `review-gate.md`, `never-default.md` and `instructing-agents.md.jinja`, so a commit touching one of them runs the tests that pin it.

**Why:** the conditional file names end `{% endif %}` and the other files sit outside `scripts/`, so no extension pattern matched them and their tests ran only on Main Health's full pass.

**Upstream candidate:** yes, as a trigger-list change to the template's pre-commit config.

### `.pre-commit-config.yaml` — the guard-script-tests trigger covers the shared reference doc templates

**Changed:** the `guard-script-tests` hook's `files:` pattern also matches the six shared reference doc templates (`template/docs/agents/` triage-labels, issue-tracker, coordinator-core-snippet, build-thread-setup and domain, and `template/docs/development/documentation-build.md.jinja`), so an edit to one runs the root tests that pin them.

**Why:** `scripts/test_multi_mode_pointers.py` and `scripts/test_multi_repo_render.py` pin these docs, and their names match no other pattern in the trigger.

**Upstream candidate:** no, this hook is root-only and never ships into a generated project.

### `scripts/check_neutrality_record.py` — the superseded-reviewer check's own illustrative text replaced with an invented example, ahead of the render

**Changed:** the `cited_reviewer_ids` comment and docstring in `check_review_gate.py` (both the inline comment above `CITED_REVIEWER_ID_RE` and the function's own docstring), the matching docstring in `check_neutrality_record.py`, and the test fixtures in `template/scripts/test_check_review_gate_cross_pr.py` and `scripts/test_check_neutrality_record.py` all reworded their illustrative "sub-agent (<id>) <verb>" example from a near-verbatim reuse of a real earlier PR's incident sentence ("an earlier fresh Spec sub-agent (<id>) found a real Must") to an invented, clearly generic one ("a Standards sub-agent (<id>) flagged a stale example"); one spot also carried that real incident's actual sub-agent id, now replaced. The identical `check_review_gate.py` wording change lands in `template/scripts/check_review_gate.py` in the same commit; `scripts/check_neutrality_record.py` has no template counterpart.

**Why:** [ticket 1427](https://github.com/forger88/TheForgeStaging/issues/1427), a post-merge-review Must finding: the fixture and the shipped comment both reproduced real incident text, breaking "TheForge stays project-neutral" even though the finding's own fixture used a placeholder id — a reworded or back-ported example that still carries the source incident's shape is the same violation the rule names.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.

### `.pre-commit-config.yaml` — `coordinator-core-lock` hook's `files:` pattern widened for a new condensed source

**Changed:** the `coordinator-core-lock` hook's `files:` regex gained `main-health-patterns` as an alternative inside the `\.forge/(...)\.md(\.jinja)?` group, since `.forge/coordinator-core.md`'s "Slots and the queue" section now condenses `.forge/main-health-patterns.md` too (the entry above). `scripts/test_precommit_hook_coverage.py`'s `CoordinatorCoreLockFilesPatternCoversEveryCondensedSource` caught the gap as a real test failure before this change (the pattern must match every path the core's own `Condenses:` lines cite).

**Why:** [ticket 1429](https://github.com/forger88/TheForgeStaging/issues/1429): without this, editing `.forge/main-health-patterns.md` alone would no longer re-trigger the `coordinator-core-lock` check, so a later edit to that source could drift from the core's condensed section with no hook catching it.

**Upstream candidate:** no, project-specific, same reason as the hook's original entry above.

### `scripts/test_check_neutrality_record.py` — the cited-reviewer illustrative examples still carried a fragment of the real incident sentence, ahead of the render

**Changed:** the earlier invented replacement still echoed the source incident's own phrasing in three distinct ways across the surviving fixtures: a shared opening clause in two fixtures (`template/scripts/test_check_review_gate_cross_pr.py` and `scripts/test_check_neutrality_record.py`), a shared closing phrase repeated across fourteen more fixtures, and a passive-voice construction reconstructing the same idea in four further fixtures plus `check_review_gate.py`'s own `CITED_REVIEWER_ID_PASSIVE_RE` comment. Each of these now takes its own independent wording, chosen so no two of them, and nothing in this entry, share a recognisable phrase with the source incident or with each other: the opening-clause fixtures drop that clause outright, the repeated-phrase fixtures each take whichever verb that test actually exercises, and the passive fixtures and the passive-regex comment take a construction with no wording in common with the one it replaced. The identical `check_review_gate.py` wording change lands in `template/scripts/check_review_gate.py` in the same commit; `scripts/test_check_neutrality_record.py` has no template counterpart.

**Why:** [ticket 1435](https://github.com/forger88/TheForgeStaging/issues/1435), a post-merge-review Must finding (run 100, M3): read together, the surviving fixtures still reassembled the source incident sentence minus the id, the same violation of "TheForge stays project-neutral" an earlier pass (ticket 1427/1431/1432) had already been graded Must for. Two quotes of the source sentence in this file's own earlier override entries (above) are left for the owner to decide, since they are this file's own narrative record of that earlier finding, not a shipped fixture or comment.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.

### `CLAUDE.md`, `.forge/review-gate.md` — the guard-rule helper bullet and the review-gate backing-check section both note the new pre-merge enforcement, ahead of the render

**Changed:** `CLAUDE.md`'s "Run the guard-rule helper on a guard script change" bullet gains a sentence saying the by-hand run is no longer the only enforcement. `.forge/review-gate.md` gains a root-only paragraph, "A guard-script change runs `guard_rules.py` before merge (root-only, not shipped in `template/`)", describing the pre-merge step above; it is explicitly marked root-only because `guard_rules.py` itself stays root-only, so `template/.forge/review-gate.md` carries no equivalent paragraph and this is not a case the next self-sync will bring back. `CLAUDE.md` is project-owned (never synced), so it carries no override entry of its own; it is named here only because this entry covers the same ticket's documentation changes together. Also: `.forge/review-gate.md` describes the `checked:` sample floor and its residuals, and the root-only `guard_rules.py` paragraph says it stays the floor.

**Why:** [ticket 1446](https://github.com/forger88/TheForgeStaging/issues/1446): the ticket's own Structure guidance asked that both places say the check is now mechanical, not only a convention run by hand before the PR opens.

**Upstream candidate:** no, `guard_rules.py` itself has no upstream candidate (it stays root-only by design), so neither does the paragraph describing its pre-merge use.

**Since ticket 1597:** the root-only paragraph's last sentence now says which reds the merge-time run reuses (an earlier run of the same copy on the same head, merge base and tests, or a replay of the one failing test) instead of saying it re-runs every rule.

**Since the self-sync to `f7dcf08` (ticket 1551):** the root-only guard-rule paragraph in `.forge/review-gate.md` was restored after the sync took the render's text, which does not carry it; the render's other changes to that file came through.

**Also changed (ticket 1603):** `.forge/review-gate.md` gains one sentence under the sampled-review paragraph saying what `checked:` items must name (each names exactly one rule-list entry, no two name the same entry, every `manual` or `(added after fix)` entry is named), matching `checked_rule_failures` in `scripts/check_review_gate.py`. The same change is already in `template/.forge/review-gate.md`; the entry goes when the next self-sync brings the render back.
**Also (ticket 1644):** the sentence on the pre-merge branch-name and reused-branch checks is deleted; the template is edited in the same PR, so this goes at the next self-sync.


### `.pre-commit-config.yaml` — the guard-script-tests hook fires on `threat_model_match.py`, ahead of the render

**Changed:** the hook's `files` pattern for template scripts gains `threat_model_match`, beside `markers`.

**Why:** [ticket 1501](https://github.com/forger88/TheForgeStaging/issues/1501): the new matcher is a mirrored gate script, and the root-versus-template parity test requires a template-only edit to it to fire the hook.

**Upstream candidate:** no, the template ships no such hook pattern.

### `.pre-commit-config.yaml` — grade a drafted PR body before the PR opens, ahead of the render

**Changed:** `check_review_gate_premerge.sh` gains `--draft BODY_FILE`, which grades a body file against `HEAD` and the branch's own diff with `main`'s copies of every input and prints a draft verdict that is never the merge clearance; `draft_pr_body.py` (new) writes the template's fields, filling only `Process: n/a` and `Security docs: none matched` where the gate's own functions say they apply; step 2 of `implement-with-merge` gains one bullet naming both; the guard-script-tests hook's file pattern gains `draft_pr_body`. The two scripts are byte copies of the `template/` files, which carry the same change.

**Why:** [ticket 1542](https://github.com/forger88/TheForgeStaging/issues/1542), the owner's yes to filing the quick wins from the build-speed recommendations: the gate's verdict on a body arrived only after the PR was open, forcing an edit and a second run; this repository merges against the root copies, so it needs the change before the next self-sync.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.

### `.pre-commit-config.yaml` — the guard-script-tests trigger covers the small-fix lane checker, ahead of the render

**Changed:** the hook's `files` pattern for template scripts gains `check_review_gate_lane`, beside `check_review_gate`.

**Why:** [ticket 1592](https://github.com/forger88/TheForgeStaging/issues/1592): the lane checker is a mirrored gate script, and the root-versus-template parity test requires a template-only edit to it to fire the hook.

**Upstream candidate:** no, the template ships no such hook pattern.

### `.agents/skills/build-thread-brief/SKILL.md` — the never-bypass-nor-subvert rule, ahead of the render

**Changed:** gains the "Quality controls are never bypassed nor subverted (Never)" bullet after the review gate. The same bullet is already in `template/.agents/skills/build-thread-brief/SKILL.md.jinja`.

**Why:** [ticket 1628](https://github.com/forger88/TheForgeStaging/issues/1628): the owner's request that build threads neither bypass nor subvert quality controls without explicit direction; this repository merges against the root copy, which the next self-sync would otherwise bring.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.

### `.pre-commit-config.yaml` — the guard-script-tests hook runs the scoped selector, ahead of the render

**Changed:** the root `guard-script-tests` hook now runs `scripts/select_guard_tests.py` with the changed files (`pass_filenames: true`, `require_serial: true`), and its template-script trigger gains `select_guard_tests`. The entry matches `template/.pre-commit-config.yaml.jinja`; only the trigger differs, as before.

**Why:** [ticket 1620](https://github.com/forger88/TheForgeStaging/issues/1620): the whole guard-script suite took minutes per commit. The selector widens to the full suite on anything it cannot map.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.
**Also (ticket 1644):** the `check-branch-name` hook and the `guard-script-tests` pattern's `check_branch_name` alternative are deleted; `template/.pre-commit-config.yaml.jinja` is edited in the same PR.


### `.pre-commit-config.yaml` — check-render scoped by a files trigger, with a deletion companion, ahead of the render

**Changed:** the `check-render` hook runs on a `files:` trigger instead of `always_run`, and a new always-run `check-render-deletions` hook renders when a commit only deletes a trigger path. The trigger also names `scripts/check_render_gate.py` and its test, which the design did not list.

**Why:** [ticket 1565](https://github.com/forger88/TheForgeStaging/issues/1565): the render takes several minutes and ran on every commit; the owner asked to cut per-commit load.

**Upstream candidate:** no, a root-only meta-guard hook.

### `.forge/review-gate.md`, `.github/pull_request_template.md` — the performer rule reaches root, ahead of the render

**Changed:** root `.forge/review-gate.md` gains the sentence saying a clean-context Standards or Spec entry must name `sub-agent <id> of <session>` from 2026-12-27, and root `.github/pull_request_template.md`'s Standards and Spec placeholders name the performer as `sub-agent <id> of this thread` (this repository's wording; the render says `<session>`).

**Why:** [ticket 1716](https://github.com/forger88/TheForgeStaging/issues/1716): root `scripts/check_review_gate.py` already enforces the rule, but the root rule file and PR template still described the older shape.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.

### `.pre-commit-config.yaml` — the template-scripts-tests hook runs the scoped selector

**Changed:** `template-scripts-tests` runs `python3 template/scripts/select_guard_tests.py -s template/scripts -p 'test_*.py' --` with `pass_filenames: true` and `require_serial: true`, and its `files:` filter also matches `.pre-commit-config.yaml`. It ran the whole template suite for any change before.

**Why:** [ticket 1672](https://github.com/forger88/TheForgeStaging/issues/1672): a hook profile showed this hook was 44% of a commit's hook time. The selector widens to the full suite on a staged `.py` or `.sh` file outside `template/scripts/`, a render input, a staged file no test names, a deletion, and a change to the selector, the runner or a `_` helper; a change to this file selects the tests that name it.

**Upstream candidate:** no, project-specific, same reason as the entry for the hook's first version above: it is a root-only hook.

**Also (ticket 1644):** the root file's `check-branch-name` hook is deleted; see the `.pre-commit-config.yaml` entry above for the full list.

**Also (ticket 1726):** the comment above `template-scripts-tests` says which staged files still run the whole suite (`.py` or `.sh` files outside `template/scripts/`, render inputs and files no test names).

### `docs/agents/build-thread-setup.md` — the sandbox steps `check-render` needs

**Since the self-sync to `v0.4.1-291-gcdcb1447` (ticket 1697):** upstream added a `hook_timings.py` paragraph under the pre-commit hook bullet; the sync kept it above this bullet, and the bullet itself is unchanged.

**Changed:** the "Every ticket" list gained one bullet with the four steps a fresh cloud sandbox needs before this repository's `check-render` hook can pass (install `copier`, run `scripts/install-doc-build-tools.sh` with `~/.local/bin` on `PATH`, install `docs/tools/requirements.txt`, commit from a real clone with an `upstream` remote).

**Why:** [ticket 1610](https://github.com/forger88/TheForgeStaging/issues/1610): a build thread lost about 15 minutes finding them, and each failed commit attempt re-ran the whole hook set.

**Upstream candidate:** no, project-specific: `check-render`, the not-a-raw-clone hook and this repository's `upstream` remote exist only here, so the bullet would be wrong in a generated project.

### `.agents/skills/queue-sweep/SKILL.md` — a feature pipeline tracker's `epic` counts as its state label, ahead of the render

**Changed:** check 4's exemption is narrowed from every `epic` to a feature pipeline tracker (a line-anchored `## Feature pipeline` match), the standing trackers, their continuations and the post-merge review archives; any other `epic` with no state label is reported.

**Why:** [ticket 1563](https://github.com/forger88/TheForgeStaging/issues/1563): every feature pipeline tracker was reported by the no-state-label check and labelled `needs-triage`.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.

### `docs/agents/build-thread-setup.md` — copier installed from the pinned dev requirements

**Changed:** the sandbox setup step that said `pip install copier` now says `pip install -r requirements-dev.txt`, the exact copier pin and its locked transitive dependencies, and how to move the pin.

**Why:** [ticket 1710](https://github.com/forger88/TheForgeStaging/issues/1710): this repository's own renders and render tests must run on a recorded copier version (`.forge/code-shape-rules.md`, "Pinned dependencies"); `requirements-dev.txt` exists only here.

**Upstream candidate:** no, project-specific.

### `.pre-commit-config.yaml` — `template-pins` trigger covers the dev requirements

**Changed:** the root-only `template-pins` hook's `files:` filter also matches `requirements-dev.in` and `requirements-dev.txt`, which `scripts/check_template_pins.py` now checks for exact pins.

**Why:** [ticket 1710](https://github.com/forger88/TheForgeStaging/issues/1710): an edit that loosens the copier pin must fail the next commit that touches those files.

**Upstream candidate:** no, project-specific.

### `.forge/post-merge-review.md`, `.agents/skills/post-merge-review/SKILL.md`, `scripts/markers.py` — a duplicate-closed Must keeps blocking until its original covers it

**Changed:** the "Marker discipline" waiver paragraph gains two sentences, and `scripts/markers.py` gains `resolve_duplicates`, so a Must closed as a duplicate stops blocking `review-clean` only when a trusted `post-merge-duplicate-of` comment names an original that is closed with a fix or itself still blocks.

**Amended (ticket 1747):** `resolve_duplicates` also leaves a duplicate that has a fix of its own alone, and takes its original's fix only when that fix lands after the duplicate's own `against`; `scripts/markers.py` carries the same edit as `template/scripts/markers.py`. The rule sentence in the `.forge` file and the skill says the original's fix must land after the duplicate's own commit and that a duplicate's own fix is kept.

**Why:** [ticket 1717](https://github.com/forger88/TheForgeStaging/issues/1717), an owner decision on a post-merge Should finding: a duplicate close could silently release a Must whose original was a non-finding or closed without a fix.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.

### `.forge/tickets-and-branches.md`, `.forge/coordinator-core.md`, `coordinator-core.lock.json` — "Closing keywords" cites the mechanical check, ahead of the render

**Changed:** "Closing keywords" gains one sentence naming `scripts/check_pr_closing_keywords.py`; the coordinator core section that condenses it was re-read (the rule it condenses is unchanged, so its text stays), its codeword rolled and the lock refreshed.

**Why:** [ticket 1421](https://github.com/forger88/TheForgeStaging/issues/1421); root mirrors the template edit made in the same PR.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.

### `.pre-commit-config.yaml` — the guard-script-tests trigger covers `check_pr_closing_keywords.py`, ahead of the render

**Changed:** the `files:` alternation for `template/scripts/` names `check_pr_closing_keywords`, so a template-only edit runs the root parity check.

**Why:** [ticket 1421](https://github.com/forger88/TheForgeStaging/issues/1421): the script joined the mirrored scripts in `scripts/test_root_review_gate_matches_template.py`.

**Upstream candidate:** no, project-specific, the same reason as the entries above for this hook.

### `scripts/check_pr_closing_keywords.py` — the separator is possessive and `_` before a keyword is no word boundary, ahead of the render

**Changed:** the separator class is possessive (`[*_:\s]*+`) so a long `_` run is matched in linear time, and the keyword lookbehind is `(?<![^\W_])` so `_closes #7_` is flagged.

**Why:** [ticket 1793](https://github.com/forger88/TheForgeStaging/issues/1793); root mirrors the template edit made in the same PR.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.

### `scripts/check_pr_closing_keywords.py` — the separator is an atomic lookahead, not a possessive quantifier, ahead of the render

**Changed:** the reference separator `[*_:\s]*+` becomes `(?=([*_:\s]*))\1`, which is atomic on Python 3.10 too.

**Why:** [ticket 1805](https://github.com/forger88/TheForgeStaging/issues/1805): the possessive form needs Python 3.11 and the README minimum is 3.10; root mirrors the template edit made in the same PR.

**Upstream candidate:** no, the same change is already in `template/`; the entry goes when the next self-sync brings the render back.
