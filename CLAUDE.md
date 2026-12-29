# Working on TheForge

This file governs work on TheForge itself: the template repository.
It is never copied into a generated project; `template/CLAUDE.md` is what a generated project gets.

## Forge rules load check (Never)

In your first message of a session (a sub-agent: its first report), state in one line the two words from your loaded instructions on the lines labelled `Forge rules mid-check word:` and `End of forge rules — codeword:`.
If you cannot find both lines in your loaded instructions, other than here, the forge rules did not load, whatever the harness is and whatever it says about imports.
Then open that message with `FORGE RULES DID NOT LOAD` and name the missing line, send the same shout to the coordinator where one exists, and read `.forge/entrypoint.md` and every file it lists by hand so the work can go on.
Repeat the shout's first line in every later reply until the owner says the load is fixed.
Never guess the words, and never read them from the files in order to state them as if loaded.

@.forge/entrypoint.md

## This project's own rules

### Agent commit identity (Never)

Every commit an agent makes to this repository is authored and committed under the agentic harness's own non-personal bot identity (the generic address or account it provides for this purpose), never under a personal address.
A squash merge is then authored by the hosting platform under the merging account's own no-reply alias and committed by the platform's own no-reply identity; that is acceptable, since it is the platform's mechanism, not a personal address anyone chose.
A real personal address is never acceptable in a commit author, a commit committer, or a `Co-authored-by:` trailer, on a head commit or on the squash commit.
Keep the account's email-privacy setting on (both "Keep my email addresses private" and "Block command line pushes that expose my email"); with it on, the host can refuse a push whose tip commit carries a non-anonymised author, and squash-merges under the account's no-reply alias.
`scripts/check-merge-text.sh` (via `scripts/check-commit-identities.sh`) checks every head commit's author, committer and `Co-authored-by:` trailer against this before a merge.
The squash commit's own author, written by the platform at merge time, is the one identity no pre-merge check can see, which is why that shape is the one explicitly accepted above; `scripts/check-merge-text.sh <pr-number> --verify-merged` checks it, with the landed message, after the merge.
Fix a violation forward with a new commit, never by rewriting history already on the default branch.

This is stricter than the forge-rendered seed every other consuming project starts from (bot identity, platform squash shape): it names the exact platform mechanism this repository relies on, so it is kept here as a project-owned rule.

### Artefacts this project adds to the artefact map (Default)

Each row maps this repository's test files to the skill that governs them.

| Artefact | Governing skill | Form rules |
|---|---|---|
| `scripts/test_*.py`, `template/scripts/test_*.py`, `template/docs/tools/tests/test_*.py` | `tdd` | `tests.md` |

### TheForge stays project-neutral (Never)

TheForge is public, and its whole value is that any company can adopt it unchanged.
Its content is distilled from real projects that use this process, which is exactly how project-specific material leaks in.

TheForge never contains, anywhere in the repository (file contents, file names, directory names, commit messages, PR text):

- product names or host-system names from a source or consuming project;
- repository paths from a source project's layout;
- issue or PR numbers from any project, including TheForge's own, in shipped content;
- a source project's domain-model vocabulary, module or class names, or configuration keys;
- worked examples still shaped like the incident they came from, even with the names changed;
- people's names, other than the upstream credits (Matt Pocock, `impeccable`'s authors, and Dex Horthy / HumanLayer for the `show-me` skill reproduced inside `pr`) in `THIRD_PARTY.md`, `template/.agents/skills/THIRD_PARTY.md`, the licence files, `template/NOTICE.md`, and a credited skill's own attribution file or frontmatter source-note (for example `template/.agents/skills/pr/CREDITS.md`).

Where a rule's rationale benefits from an example, invent a fresh, clearly generic one (a caching layer, an invoice export, a rate limiter), and never reword a real incident.
The human directing the agents is "the owner" or "the user", never a named person.

Every change goes through three checks before it is pushed or merged, including an upstream-first refinement back-ported from a consuming project:

1. **A mechanical scan.** The pre-commit hooks in `.pre-commit-config.yaml` run `scripts/check-no-issue-refs.sh` (an `#NNN`-style reference pattern) and `scripts/check-denylist.sh` (a case-insensitive grep against a denylist; `scripts/denylist-path.sh` says which).
   `scripts/check_no_forge_ids.py` (the `no-forge-ids` hook) adds a third scan over what `template/` ships: a TheForge ADR number, or in a script a requirement ID, cited without saying it is TheForge's, which a generated project would read as its own.
   The default is `.theforge-denylist`, this private staging repository's own committed list of the owner's standing terms (name, email addresses, other projects' names); `$THEFORGE_DENYLIST_FILE` or `~/.theforge-denylist`, when set, unions with that default for the one scan rather than replacing it, so a maintainer back-porting from a real project checks that project's terms alongside the owner's (see "Running the contamination scan" below).
   `.theforge-denylist` itself must never ship under `template/` into a generated project, because a public list of what to hide would itself be a leak: `scripts/check-denylist-not-shipped.sh` (an always-run pre-commit hook checking the static tree) and the `denylist-not-shipped-render` hook (`scripts/test_denylist_not_shipped.py`, scoped to changes under `template/`, `copier.yml` or the denylist scripts, since a full render is slower than a filesystem scan) guard that. `scripts/publish_snapshot.py` also drops every `.theforge-denylist*` file from a public snapshot, and `scripts/test_publish_snapshot.py` goes red if it stops.
   `.copier-answers.yml`, `.forge/` and `.agents/skills/` are excluded from `no-issue-refs` and `denylist`, since the retrofit that gave this repository its own root `CLAUDE.md` import renders those paths from `template/` with real tracker numbers and the owner account (see `docs/forge-overrides.md`); `template/` itself, which produced them, stays scanned.
   `docs/release-notes.md` is different: its entries cite this repository's own merged PR numbers by design, as a release tag's message always has, so `no-issue-refs` runs on it in `--warn` mode only, while `denylist` still runs in its normal failing mode, since a release line should never need a denylisted term.
2. **A read-through by a fresh, context-free reviewing agent.** Start a sub-agent with no history of the source project and no briefing beyond this rule, give it the diff, and ask it to list every term or example that looks oddly specific.
   On a small-fix lane PR (`.forge/review-gate.md`, "The small-fix lane") it is given the fix's diff only, and the targeted pass runs only when the fix adds or rewords an example or fixture; write fresh generic fixtures from the start.
   The reviewer raises any oddly specific term, number, path or example as a finding rather than waving it through, and the change does not merge until each finding is resolved or explained.
   The PR's `Neutrality:` line names that reader as `sub-agent <id> of this thread`, an id that is not also a Standards, Spec or Self-review performer on the `Review:` line, and `scripts/check_neutrality_record.py` (run by `scripts/check-merge-text.sh`) fails a merge whose line does not.
   It cannot tell that the named reader really ran or saw nothing beyond this rule, nor that a reworded example also got its targeted pass; the merger and the post-merge review's neutrality axis own those.
   **A reworded, replaced or back-ported example in shipped text (anything under `template/`, or a root file that renders from it) gets a second, targeted pass on that example by name, not folded into the general pass.**
   The targeted pass uses a separate fresh sub-agent, not the context-free reader above: it is given the reworded text together with the source incident or ticket it came from, and asked whether anything from that source still survives in the reworded version.
   The context-free reader never sees the source, so the first read stays blind to it.
   The PR's `Neutrality:` line records the targeted result for each such example, separately from the general read-through's own result: a clean general pass is not evidence the targeted pass ran.
   That record, and any other PR text or commit message (an `Evidence:` grep, a class list), names the source by reference (its ticket, report and finding), never by quoting the source or any fragment of it.
   A grep for the source's fragments reads them from a file kept outside every repository (`grep -f <file>`), never spelled inline.
   That same file is set as `THEFORGE_DENYLIST_FILE` for the PR's `scripts/check-merge-text.sh` run, where it unions with the committed `.theforge-denylist`, so the scan refuses PR text, a commit message or a merge message that repeats a fragment.
   This step exists because rewording or back-porting an example has repeatedly passed the general read-through while still carrying detail from its source.
3. **A merge-text scan.** Before merging, run `scripts/check-merge-text.sh <pr-number>` and merge with exactly the message it checked.
   Run the scan with `--write-message <file>` and merge with exactly that file: its first line is `commit_title` and everything from line 3 on is `commit_message`, never a hand copy of the printed text.
   The script writes the file only once every check has passed, and removes any older file at that path first, so a failed run leaves nothing to merge with.
   When merging with a hand-written message, or with the hosting platform's own default (its commit-list message, say) rather than this script's title-plus-body guess, write that exact message to a file and re-run the scan with `--message-file <file>` first: a message the script never saw was never checked.
   After merging, run `scripts/check-merge-text.sh <pr-number> --verify-merged` with the same `--message-file` (the `--write-message` file, or your own) and the `--head-sha` the scan printed: it fails unless the squash commit on the base branch carries exactly the scanned message (one trailing plain harness footer aside) and only no-reply identities.
   On a failure, fix forward (never rewrite history on the default branch) and post a comment on the PR and on the post-merge review tracker naming the mismatch, never quoting a denylist hit.
   The pre-commit hooks scan file contents and commit messages, but the squash message is written on the hosting platform at merge time and is never a file.
   The script tries the REST API with a bearer token first and falls back to `gh api` only when that fails, so a sandbox whose `gh auth status` reports invalid (but whose token still works) keeps this check; when *neither* path can produce a scan, the merge does not proceed on a manual approximation: fix the blocker (an invalid or missing token, a network block) or escalate it, and re-run the script before merging.
   Issue "scripts/check-merge-text.sh can't run in some cloud sandboxes (gh auth invalid)" records two merges that went ahead this way, one on a hand-checked guess and one with no scan until after the fact; the second found a real leak a pre-merge run would have caught.

ADR-0003 records why it takes all three checks: the mechanical scan catches the shapes a regex and a denylist can check without context, the reader catches what neither can, and the merge-text scan catches what no pre-commit hook ever sees, the PR's own title and body and the message actually written at merge time.

### This repository's own threat model (Default)

`docs/security/threat-model.md` is TheForge's own STRIDE threat model (assets, trust boundaries, threats, controls, known gaps and accepted risks), written with the template's own `template/.agents/skills/security-docs/SKILL.md` (bootstrap mode, at design-tier) and kept current with that skill's reconcile mode.
A PR that touches `template/scripts/bootstrap.py`, `copier.yml`'s `_tasks` or any other unsafe Copier feature, a root guard script, `.pre-commit-config.yaml`, `.theforge-denylist-allow`, `.theforge-denylist`, `template/.claude/`, `template/.github/workflows/`, the `forge-sync` skill, or a control rule in this file updates that document in the same PR, as its own "Keeping this document current" section says.

### Review gate for this repository's own PRs (Default)

`.forge/review-gate.md` (imported above) carries the full/light gate split, the mandatory self-review step, the MoSCoW triage table, the mechanical `review-gate-check`, and "skills are used, never substituted" for this repository's own PRs, the same as for `template/`.
Three things stay project-owned, since they are specific to this repository:

- **A neutrality miss is always a Must.** This repository's neutrality checks above have no analog in a generated project, so this grading rule lives here, not in the imported file.
- **The performer on a `Review:` line is never a session link.** `.forge/review-gate.md`, `implement-with-merge` and `code-review` name `sub-agent <id> of <session link>`; here write `sub-agent <id> of this thread`, or the thread's name, because `scripts/check-merge-text.sh` refuses a harness session link in the PR text (`docs/forge-overrides.md` lists the departure).
- **Repeat offender, this repository only:** before merging, strip any harness-injected attribution or identity block from the PR body (a comment naming the requester, a link to a private project thread, or similar) and run `scripts/check-merge-text.sh <pr-number>` on the merge message you intend to use, per "TheForge stays project-neutral" check 3 above. This addition doesn't belong in `.agents/skills/self-review/SKILL.md`, which ships verbatim into every generated project, where naming this repository's own script would itself be a neutrality leak.

### This clone needs a `forger88/TheForge` or `forger88/TheForgeStaging` remote

`scripts/check-not-raw-clone.sh`, wired into `.pre-commit-config.yaml`, refuses any commit into a tree that has `copier.yml` and `template/` at its root but no remote naming `forger88/TheForge` or the private staging repository `forger88/TheForgeStaging` (ADR-0004): the signature of a raw clone or "Use this template" copy used as a project instead of generated via `copier copy`.
Working from a fork, add an `upstream` remote pointing at `https://github.com/forger88/TheForge.git` or `https://github.com/forger88/TheForgeStaging.git` so the hook recognises a legitimate TheForge clone.

### This repository's own post-merge review (Default)

`.forge/post-merge-review.md` and the rendered `.agents/skills/post-merge-review/SKILL.md` carry the tracker's body shape, the batching and worktree-per-subsystem procedure, the MoSCoW triage, and the marker branches (ADR-0017) for this repository too, as for a generated project.
What stays project-owned, because it is specific to running that process on TheForge's own root, which holds the template source as well as the render:

- **Render-checking.** Wherever a finding needs checking against rendered output, not just the template source, each reviewing worktree renders with `copier copy --trust --defaults --skip-tasks --vcs-ref HEAD --data-file .copier-answers.yml . <worktree>/render-check` (`--vcs-ref HEAD`, not the default, or Copier checks out the latest tag over the working tree once one exists).
- **The neutrality axis.** Every reviewer's brief names it explicitly, alongside the security axis, since a brief that leaves it implied gets a review that skips it; a neutrality miss is graded a Must (as above).
- **An extra cadence trigger.** A pass also runs before each snapshot of this repository's files into the public TheForge repository, the point where an unreviewed merge costs the most, on top of the imported file's standing ~10-PR/2-3-day cadence. The cadence's owner is the Main Health TheForge thread (ADR-0010).
- **Health routine until CI exists.** This repository's root is a self-sync render of its own template (ADR-0009), but it has no CI for Main Health TheForge to watch, so each time the post-merge review routine fires, Main Health TheForge runs `FORGE_CHECK_RENDER_REQUIRE_DOC_TOOLS=1 pre-commit run --all-files` on `main`'s head (which includes `check-render`, and the variable makes a missing doc tool a failure there instead of a skip) and reports a red result the way a consumer's Main Health reports red CI. There is no pending-note backstop: the `reviewed` marker is the window's start (ADR-0017).
- **Where this repository still differs from what it ships.** It has no requirements specification of its own yet, so a review here checks a diff against `CLAUDE.md` and the ADRs instead, until the stage 0 follow-up gives it one. (It has no numbered SDLC document yet either, a separate open gap tracked for that follow-up, not this exception. This retrofit's `ensure_trackers` run created the "Deferred architecture findings" epic (`arch_findings_epic` in `.copier-answers.yml`) that `.forge/post-merge-review.md` names, so a missing architecture-findings epic is no longer an exception either.)

### Tagging a release of this repository (Default)

Unlike a generated project, where `.forge/process-and-evidence.md`'s "Releases" rule reserves tagging to the owner, **an agent is allowed to tag and push a release here.**
This is a recorded owner waiver of that imported rule, kept here so nobody "fixes" it back: the owner will not create releases of this repository by hand, and with no tags, every consumer's `forge-sync` syncs to `HEAD`, so every merge ships to every consumer on its next sync with no point where a batch of changes has been declared reviewed and good.

There is no GitHub Release object, since Copier reads only git tags.
Unlike the generic consumer procedure this section otherwise mirrors, release notes here are a committed file, `docs/release-notes.md`, not drafted fresh into a tag message each time (owner decision, 2026-10-31): the owner needs to be able to read and review notes on `main` as they're written, ahead of any tag.
The annotated tag's message is a copy of that release's section, not a separate draft.

**When to tag:** the tag goes on `clean-green`'s tip, once `clean-green` has reached the commit that carries the release-notes PR's merge under the release freeze (`.agents/skills/release-notes/SKILL.md`, step 9; SDLC-111), `FORGE_CHECK_RENDER_REQUIRE_DOC_TOOLS=1 scripts/check-render.sh` passes on that commit, and `python3 scripts/check_integrator_history.py --version X.Y.Z --commit <commit>` prints `INTEGRATOR HISTORY CHECK: OK`.
`clean-green` is a `review-clean` commit that has also passed the full suite, by its own run or under SDLC-123, through `scripts/clean_green_allowlist.txt` (SDLC-122), and `review-clean` has no open Must or Should finding, so no further review run or full-suite run is asked for before tagging; `scripts/check_release_tag.py` (check 7) stops a commit that is not `clean-green`'s tip or whose markers are out of order.

**How:**

1. `git fetch origin main --tags`, and check out that commit.
2. Pick the version: `vMAJOR.MINOR.PATCH` (Copier sorts tags as PEP 440, so no other shape works). Bump MINOR when consumers must act on the update (a new Copier question, a new standing tracker, a renamed file), PATCH otherwise. Stay on `0.x` until the owner says otherwise.
3. Draft the release's section with `.agents/skills/release-notes/SKILL.md`, which owns the section shape (Enhancements/Bug fixes/Known issues/For integrators, the breaking-changes line, past-tense bug wording) and the known-issues sourcing; don't rederive any of that here, and don't draft from a bare `git log` listing instead of running the skill.
   Land the draft into `docs/release-notes.md` in its own PR, replacing any earlier draft of that version.
   Before merging that PR, run `scripts/check-denylist.sh` and `scripts/check-no-issue-refs.sh --warn` over the section: the standard pre-commit run already treats `docs/release-notes.md` as warn-only for issue/PR numbers ("TheForge stays project-neutral" above), but the denylist check still runs in its normal failing mode and needs a clean pass.
4. Once that PR is merged, copy its exact section text as the tag message.
   Run `python3 scripts/check_integrator_history.py --version X.Y.Z --commit <commit>` once step 3's notes PR has merged, so the release's own sidecar is final, and before step 5's request; on a STOP, don't tag: fix the script or the sidecar on `main` (allowed under the release freeze) and restart from step 1.
   It runs the released `check_integrator_steps.py` over every pair of release tags plus the new one, because a sidecar that script can't read breaks every sync crossing its tag and a published tag can't be edited.
5. Ask the owner by name for explicit authorization to push this specific tag, naming the exact tag and version, and record their quoted reply (on the ticket or thread where the release was requested) before proceeding. There is no standing approval: this is required every time.
   Run `python3 scripts/check_release_tag.py --version X.Y.Z --commit <full sha> --message-file <notes-file>` once before asking, and have the request name the commit sha, the `main` tip sha the check printed and the section's sha256; a STOP on check 7 is expected on this first run when `clean-green` has not reached the commit yet (a STOP on check 3 under the freeze means something merged past it), and the tip sha, commit list and sha256 it prints are what the owner is shown.
6. Run the check again immediately before tagging, with `--accept-behind <the tip the owner saw>` and the same notes file, and tag only on `PRE-TAG CHECK: OK`; on a STOP, don't tag, and go back to step 1 for a moved commit or step 3 for changed notes, then ask again.
   Then `git tag -a --cleanup=verbatim -F <notes-file> vX.Y.Z <commit>`, then check `git cat-file tag vX.Y.Z | grep -c '^#'` is non-zero before `git push origin vX.Y.Z`.
   Git's default cleanup strips every line starting with `#` from a tag message, which would delete every heading in the section; `--cleanup=verbatim` keeps them, and the check proves it did.
7. Add the tag to the post-merge review run's archive comment.

**A real constraint:** the harness's own permission classifier can deny `git push <tag>` outright (as a "Modify Shared Resources" action), a harness-level safety gate rather than a network or git-proxy limit.
No GitHub tooling available to an agent session can push an annotated tag as a fallback (`create_branch` only creates `refs/heads/*`; there is no `create_tag`/`create_ref`).
So don't assume step 6's push will succeed: try it, and if it's denied, stop and hand the exact tag name, the chosen version and the notes file's contents to the owner rather than guessing around the denial.
Hand the commands over in the pasted-block form `.agents/skills/release-notes/SKILL.md`, step 9, gives: one script block per command group, ending at any check the owner must judge (step 6's `grep -c` check is a bash command, so give its PowerShell equivalent, `Select-String -Pattern '^#' -Quiet`, inside the tag block after the tag command and before the push, as the skill's worked example does).
This environment-specific blocker (`environment.permissions`-style guidance covers this kind of case) may need a session-configuration change, not a procedure change, to unblock agent tagging as the owner intends.
Open gap: once the owner identifies a workaround or a configuration fix, this section is updated to describe it.

This repository's tags won't carry over to the planned fresh public repository; this procedure has to keep working in whichever repository consumers end up syncing from after that migration.

### Who counts as the "user" in this repository's own release notes (Default)

`.agents/skills/release-notes/SKILL.md` writes for a generated project whose real end users are distinct from whoever adopts or operates it.
TheForge has no such split: its shipped deliverable *is* the skills, `.forge/*` rules and guard scripts a downstream repository's own agents follow, so the downstream repository owner who runs `forge-sync` is both this project's "user" (experiencing what those agents do, day to day) and its "integrator" (taking the sync-time actions "For integrators" lists).
For this repository's own `docs/release-notes.md`, "user" means that downstream owner, never an end user of whatever the downstream project builds.

A change to a shipped skill, `.forge/*` file or guard script is Enhancement-worthy whenever it changes what the downstream owner's agents do, check or benefit from (a more reliable coordinator reload, a review axis that no longer skips silently, a skill that stops drifting from its own template), even when nothing at sync time requires the owner to act.
A PR's `Requirements: none (internal)` is about requirement-traceability for this repository's own tickets and says nothing about release-notes user-visibility, so `release-notes` step 3's "Everything else is internal... agent skills..." default does not apply here on that basis alone.
Judge each row by whether the downstream owner would notice or benefit from it, the same user-visibility test the skill applies to a generated project's own users; a row stays internal only when it is genuinely invisible to that owner (a wording tidy with no behaviour change, a root-only file that never ships, this repository's own process housekeeping).

This repository's user-facing areas, for `release-notes`'s "Section shape" grouping: Review and merge gate; Coordinator and orchestration; Feature pipeline and tickets; Release process; Security and threat model; Toolchain and guards.

**Why:** an early release draft shipped a blank Enhancements section although its range held over a dozen `template/`-shipped changes a downstream owner directly benefits from: with no definition of "user" for a project shaped like this one, the drafting agent fell back to "no new UI capability" and put every internally-ticketed skill change in the internal bucket.

The two Enhancements headings the skill's "Section shape" orders by are, here: "Changes the project owner will notice" (what the downstream owner, as the human driving a forge-enabled project, needs to know to do their job: a new coordinator routine such as the timer tick triaging unlabelled tickets, a check that now fails their commits or PRs, a renamed field they write) first, then "Changes that improve agents' autonomous work" (better self-review, design checks, guard internals), each grouped by the areas above.
Behaviour that binds only agents acting under the forge's instructions says "agents", never "anyone": the downstream owner reads "anyone" as including themselves.

### Contributing to `template/`

- **Forge-owned rule files** live under `template/.forge/`, one topic per file, one sentence per line, so a consuming project's `copier update` conflicts on the sentence that changed rather than a re-wrapped paragraph.
  `template/scripts/check_one_sentence_per_line.py` checks it, and runs here as a pre-commit hook too.
- **Skills** live under `template/.agents/skills/<name>/SKILL.md`.
  A skill adapted from upstream keeps its one-line source note under the frontmatter and its row in `template/.agents/skills/THIRD_PARTY.md`.
- **Project-owned seeds** (`CLAUDE.md`, `CONTEXT.md`, `docs/principles.md`, `docs/decisions-log.md`, `docs/agents/lessons.md`, `docs/agents/operational-constants.md`, `docs/forge-overrides.md`, the threat model and requirements skeletons) are listed under `_skip_if_exists` in `copier.yml`, so `copier update` never overwrites a project's own content; a new project-owned file joins that list in the same change.
- **Templating.** Only files that need a Copier variable carry the `.jinja` suffix, and inside one, a literal `{{` or `{%` must be wrapped in `{% raw %}`.
  Standing tracker numbers are filled after generation, so text refers to them through the computed `*_ref` variables in `copier.yml`, never a literal number.
- **Root forge-owned files are self-sync renders.**
  A root file that renders from `template/` (every file `forge-manifest.json` lists, for example `.forge/`, all of `.agents/skills/`, the rendered `scripts/`, `.pre-commit-config.yaml`, `.github/`, `.claude/`, `docs/agents/` and `docs/tools/`) normally changes only through a deliberate self-sync (ADR-0009), never automatic on merge; an edit to `template/` alone leaves root on the older text until then.
  A hand edit to such a root file fails `forge-overrides-log` unless `docs/forge-overrides.md` has an entry for it, so log the edit there in the same change or leave root alone.
  `scripts/test_root_review_gate_matches_template.py` also requires the root gate scripts to match `template/scripts/` byte for byte, so a gate-script edit reaches both copies and gets an overrides entry.
- **Check a change renders.** Run `scripts/check-render.sh` before every push that touches `template/` or `copier.yml`: it renders the template, stages the render as a project's first commit would, then runs the render's own guard-script tests and pre-commit hooks against it, so a broken guard is caught here instead of shipped to every consumer who runs `copier copy` next.
  For a quick manual look instead, run `copier copy --trust --defaults --skip-tasks --vcs-ref HEAD --data-file .copier-answers.yml . /tmp/forge-render-check` from a clean checkout and read what you changed (`--vcs-ref HEAD`, not the default, or Copier checks out the latest tag over the working tree once one exists).
- **Run the guard-rule helper on a guard script change.** A change to a Python guard script under `template/scripts/` or a root-only one under `scripts/` runs `python3 scripts/guard_rules.py` before the PR opens.
  While drafting and fixing greens, `--draft` grades the uncommitted working files (its output is not evidence), so each recheck needs no commit.
  The run whose summary goes on `Evidence:` is without `--draft`, on the commit, with the graded script and its directory's test files committed, and no other uncommitted guard script in either scripts directory.
  Its output is a floor under self-review's guard check, not the guard's whole rule list: it does not enumerate `.strip()` character sets, quantifiers, comparisons, module constants a test imports, or patterns built from tuples, so the builder neuters those by hand and records them.
  A green line is a Must, each `manual` line is neutered by hand and recorded too, and the one-line summary goes on `Evidence:`.
  `python3 scripts/guard_rules.py --help` lists the rule kinds.
  By default it runs each rule's covering test classes first and confirms a green at module scope; `--tests test_x.Class` pins an explicit list, used verbatim, for a hand-neutering loop.
  Running the helper by hand before the PR opens is no longer the only enforcement: `scripts/check_review_gate_premerge.sh` also runs `guard_rules.py` itself, from `origin/main`'s own copy, against a guard-script PR's head SHA, and refuses the merge on a green changed-line rule or on an `Evidence:` line that does not carry the helper's own summary (`.forge/review-gate.md`, "A guard-script change runs guard_rules.py before merge").
- **Credit third-party material** in `THIRD_PARTY.md` and `template/.agents/skills/THIRD_PARTY.md`, with its licence text alongside, in the same change that adds it.
- **`template/docs/principles.md` needs the owner's approval too.** SDLC-068's owner approval of a principle's exact wording applies to this file exactly as to this repository's own `docs/principles.md`, because it *is* a downstream project's `docs/principles.md` before Copier variable substitution: a wording seeded here lands verbatim in every generated project with no further review gate (owner decision, 2026-11-08). This is in addition to the ordinary review gate and the back-porting steps below.

### Back-porting from a consuming project (upstream first)

A refinement a consuming project makes to a forge-owned file should come back here first, then flow out to every project through `forge-sync`.
Before opening the change:

1. rewrite it generically, as if no consuming project existed;
2. put that project's own terms in your local denylist file and run the hooks (`pre-commit run --all-files`);
3. run check 2 above (the fresh-reviewer read-through, plus the targeted pass for any reworded example);
4. once the upstream change has synced back, remove the matching entry from the consuming project's `docs/forge-overrides.md`.

### Running the contamination scan

```bash
pre-commit install --install-hooks                                   # once per clone
pre-commit run --all-files                                           # before every push
```

This scans against this repository's own committed `.theforge-denylist` by default, so the owner's standing terms need no setup.
A maintainer back-porting from a real project also sets `THEFORGE_DENYLIST_FILE` to a session-local file naming that project's terms, kept outside every repository; it unions with the committed default, so the owner's terms stay checked during the one run that most needs both (ADR-0005 amended from "replaces" to "unions").

```bash
export THEFORGE_DENYLIST_FILE=/path/outside/the/repo/denylist.txt   # one term per line
pre-commit run --all-files
```

With none of the three denylist locations present, the denylist hook fails rather than skipping when the checkout is this private repository (`forger88/TheForgeStaging`, detected by its git remote), since this repository always commits its own: a missing committed file here means it was deleted or renamed, not that nothing needs checking.
A checkout with no reason to carry this repository's denylist (a contributor working on the public `TheForge` template, say) still skips with a note and exits cleanly.
An explicit but wrong `THEFORGE_DENYLIST_FILE` (a typo, a stale path) always fails, in either checkout: it is a misconfiguration, never "nothing to check."
