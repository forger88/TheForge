# Release notes

> **Ticket numbers.** A number written after a `#` in these notes refers to a ticket or pull request in TheForgeStaging, a private repository, so it can't be opened from here.

This repository's committed release-notes document (owner decision,
2026-10-31). Each release gets its own section here, drafted with the `release-notes`
skill (Enhancements, Bug fixes, Known issues and For integrators, with
`release:internal` PRs left out); the annotated tag `main` is cut from carries the same
notes as its tag message, per `CLAUDE.md`'s "Tagging a release of this
repository."

## v0.6.0 (2026-12-29)

This release makes a freshly initialised project easier to understand and to run without GitHub Actions, adds a design-and-check step for non-trivial user interfaces to the feature pipeline, makes the post-merge review more reliable, and has Main Health close a feature's post-merge review pass ticket itself. After syncing, a project is asked one new setup question, `ci_mode`, whose default keeps today's behaviour; no change breaks an existing project.

### Enhancements

#### Changes the project owner will notice

##### Feature pipeline and tickets

- A non-trivial user-interface change now gets a UI design of the whole surface made with `impeccable` at stage 5 (or the design-exit pass on the direct path), a mock-up put to the owner for acceptance, a check of the running surface before merge, and a rendered `critique` at the stage 8 architecture pass; a new lifecycle statement, SDLC-126, records that UI changes are designed against the whole surface. (#1496)

##### Release process

- The project's setup now asks whether it uses scheduled GitHub Actions passes or relies on the local full-suite run alone, through a new `ci_mode` answer (`actions` by default, or `local`), and the CI rules, the Main Health skill, the shipped workflows and the setup checklist follow the answer; the pull-request check workflow `review-gate-check` stays in both modes. (#1888)
- A project's `scripts/bootstrap.py` now saves what each run did, warnings included, to `docs/bootstrap-report.md` for the owner to commit, and the README tells an agent that runs the setup for the owner to pass Copier's whole output back and walk the setup checklist with them. (#1887)

##### Post-merge review and markers

- A Should finding closed as a duplicate now holds `review-clean` back until its original finding is fixed, as a Must already did. (#1829)
- Main Health can record a closed post-merge finding that was resolved without a fixing pull request (already fixed, stale or decided), quoting the owner's decision card choice, with the new `markers.py record-fix-by-owner` command. (#1450)
- A feature's post-merge review pass ticket now closes itself, and ticks its item on the feature tracker, once a routine run has covered the feature's slices; the closer reads the usual shapes of a `Blocked by` list (a note after a reference, a `---` footer, a deeper heading), keeps the ticket open while a cross-repo or unreadable blocker is listed, and reports a ticket it cannot read for a person instead of closing it. (#1560)

##### Coordinator and orchestration

- The coordinator's routine now triages a ticket that has no state label on every timer tick, and the timer keeps ticking while a ticket waits for triage. (#1649, #1837)

##### Review and merge gate

- The merge-time check on a pull request now also fails a full-gate change whose self-review was done at mechanical tier, from 3 January 2027. (#1512)
- A mechanical-tier builder on a full-gate change now hands the self-review to a build-tier sub-agent instead of being unable to clear the gate. (#1825)
- The closing-keyword rule now covers every commit on the branch of a partial-fix pull request, and the build brief says a coverage baseline that was not lowered is not a coverage record. (#791, #864)
- The pre-merge wrapper now runs the forge-sync trust-record, SDLC-wording-hold and integrator-steps checks on a sync pull request and refuses the merge when one fails, so a project with no CI credits no longer merges a sync pull request unchecked. (#1934)

##### Toolchain and guards

- The coverage-baseline check now rejects an entry for a tool the project has not configured; it stays inert until a project adds a row. (#801)

### Bug fixes

#### Toolchain and guards

- The session-start hook's check for the commit hook did not work in a linked worktree. (#726)
- Main Health's guidance never named the green-push outcomes `GREEN-PUSH-OK` and `GREEN-PUSH-FETCH-FAILED`, so a failed fetch could be read as a script bug or a stuck ref and answered with a force-push. (#1900)
- Setup text and skill wording listed a TheForge project's triage labels instead of reading them from the project. (#681)
- `scripts/standing_parent.py link` stopped at a parent already holding exactly 100 sub-issues without saying how to continue. (#1769)
- The review-gate check's threat-model matcher missed rows whose IDs contain hyphens (for example `T-EXAMPLE-1`), so `Security docs: none matched` could pass when a row applied. (#1930)
- The documentation workflow's checkout persisted the git credential in the runner's git configuration. (#1936)
- The document-consistency check skipped a requirement row whose table had a Notes column or whose ID was in backticks; it now reads rows by table header, so a synced project may see new findings. (#1865)
- The commit hook and the document build fetched a remote D2 image over the network; both now refuse one. (#1866)
- The guard-test runner let a test module's `sys.path` edit change where the next pattern's test modules were imported from, and its pass cache stored a pass for the tree the run started on even when files changed during the run, so untested content could later count as passed. (#1839, #1823)

#### Multi-repo projects

- A companion repository kept a file after its primary stopped donating it, including the `lint.yml` and `tests.yml` workflows after the project switched to `ci_mode` `local`; a donation now withdraws such files through a reviewable pull request. (#1913)

#### Review and merge gate

- The setup checklist told every new project to fix `review-gate-check.yml` as if it broke the manual-dispatch-only rule, although that workflow deliberately runs on pull requests. (#1889)

### Known issues

- A sync pull request head that keeps the base's `_commit` line and adds a duplicate `_commit` key below it in another YAML spelling (quoted, a space before the colon, a `!!str` tag, a `? _commit` explicit key, or an anchored key) reads as "not a sync" to the sync-check driver, so none of the three sync checks run for it; it needs write access to a head that is then merged, and the owner has accepted the risk as one to revisit. (#1961)
- The multi-repo mode is unit tested but has not been run end to end on a real project. (#1304)
- It is not verified that an agent reads the primary repository's rules when a harness drops a companion's external `@` import, so such an agent may work without them. (#1781)
- Mermaid rendering still needs a Chromium installed on the machine, and the Mermaid and pandoc document builds can still fetch a remote image before the refusal runs. (#468, #1881, #1872)
- A harness that does not resolve `@` imports may load only `.forge/entrypoint.md` and not the rule files it imports, so an agent in it can follow the framing without the rules; `AGENTS.md` tells it to open each imported file by hand. (#86)
- This repository's root copies of shipped guard scripts are byte-compared with their template sources for the merge-gate scripts and a few others, but a logged hand edit to most other root copies is not tested, so a weakening edit that is logged passes every hook. (#606)
- A crafted pull request body can make the pre-merge review-gate check's pattern for the `Review:` field backtrack for about ten seconds per run. (#819)
- Nothing mechanical stops a pull request that skipped `pre-commit` before merge. (#925)
- The worktree setup script installs the commit hook with whichever `pre-commit` is first on the path, which may not be the version the project pins. (#812)
- The manifest that lets the overrides-log check exempt logged edits to Forge-owned files can be rebuilt in a commit that also makes a cosmetic change to the Copier answers file, which would exempt an edit that was never logged; moving the manifest without a changed `_commit` now also needs a manifest entry in the overrides log. (#889)
- A generated project's pull requests may edit files the Forge owns without the matching overrides-log entry only where both the commit hook and the pre-merge wrapper are skipped, and the next sync then silently reverts the edit or conflicts on it. (#792)
- A new guard test added by a feature, rather than by a fix, is not required to be shown failing with its guard removed. (#789)
- The reference file the Forge ships for the Main Health thread lacks one lesson about re-running a full sweep after a path-based search. (#718)
- Whether the example branch name used in the shipped branch-naming text is generic enough is undecided. (#724)
- In this repository, the check of a squash-merged commit's message runs after the merge, so it can only detect a landed message that differs from the scanned one. (#539)
- A commit made without the document toolchain skips the render's document-consistency step, and the render gate's changed-path reader passes `PRE_COMMIT_FROM_REF` and `PRE_COMMIT_TO_REF` to git without an option separator. (#1666, #1739)
- In this repository, the platform's merge commit on the public repository's `main` is never scanned, and the publish branch is public before its pull request is reviewed. (#1047, #1037)
- Nothing server-side protects the `reviewed`, `review-clean`, `green` and `clean-green` marker branches. (#1083)
- A project whose own full test suite never runs its guard tests has no full run behind the scoped commit-time guard-test hook, so a weakened guard is not caught mechanically where the covering test does not name the changed file. (#1790)
- Smaller multi-repo gaps: the `Policy:` line's sha is not verified, a donation reuses a branch and an open pull request without checking their base or body, a companion's visibility is not compared with the primary's before donating, and donation inputs are read without refusing a symlink. (#1783, #1321)
- 27 architecture findings, some listed above, are deferred rather than scheduled (epic #343): they cover guard helpers that miss a deleted or renamed guard script, the no-network scan missing a timeout wrapper with a separate flag argument, hooks left unlogged at the root, and the worktree setup script's own git calls honouring replace objects. (#343)

### For integrators

**Breaking changes: none**

- `copier update` now asks a `ci_mode` question; the default `actions` leaves a project's render unchanged, and `local` removes the `tests.yml`, `lint.yml`, `documentation.yml` and `dependency-audit.yml` workflows and, in a multi-repo primary, their donated-list lines, and keeps `review-gate-check.yml`; change it later with `copier update --trust --defaults --skip-tasks --vcs-ref <_commit> --data ci_mode=<actions|local>` plus a `forge-manifest.json` entry in `docs/forge-overrides.md`. (#1888)
- A bootstrap run now appends a dated section to `docs/bootstrap-report.md` with the GitHub token redacted; commit the file. (#1887)
- A project that sets `ci_mode` to `local` must make its local full-suite script name a `dependency-audit` step, or carry a `dependency-audit: omitted — <reason>` line, or its commits fail the new `local-audit-step` hook; projects on the default `actions` mode are unaffected. (#1908)
- The `markers.py record-fix` subcommand is removed: a finding's fix is now derived from its closing pull request, and `record-fix-by-owner` remains for a finding resolved without one. (#1199)
- The review-gate check fails a full-gate pull request whose Self-review performer slot names mechanical tier only, from 3 January 2027; record a build-tier or higher performer. (#1512)
- `scripts/standing_parent.py link` and `detach` now accept a child written `owner/name#N`. (#1414)
- The companion setup text now recommends a narrow fine-grained token for `scripts/donate.py`. (#1782)
- The document-consistency check reads requirement rows by table header and refuses a remote D2 image; after syncing, run `pre-commit run --all-files` once, since a synced project may see new findings. (#1865, #1866)
- Main Health's new pass-ticket closer reports `FEATURE-PASS-MANUAL` for a pass ticket whose `Blocked by` list it cannot read, and ticks the feature's post-merge review item when it closes one. (#1856, #1560)
- A project may add a coverage-baseline row for a tool; the new check rejects a row for a tool the project has not configured. (#801)
- A consumer's review-gate check now matches threat-model rows with hyphenated IDs (for example `T-EXAMPLE-1`), so a pull request there that changes code such a row cites can newly fail `Security docs: none matched` and must name the row. (#1930)
- The documentation workflow's checkout no longer persists the git credential; a project that carries a logged override of it can drop the entry on its next sync. (#1936)
- On the sync pull request that first brings `scripts/check_forge_sync_pr.py` (the sync to v0.6.0), the driver is not yet on the base, so the three sync checks do not run for that pull request; before merging it, run by hand from the synced branch, against the old and new answers files, lifecycle documents and the pull request body, `check_forge_sync_trust_record.py <body> <old-answers> <new-answers>`, `check_sdlc_wording_hold.py <body> <old-answers> <new-answers> <old-doc> <new-doc> <upstream-old-doc> <upstream-new-doc>` and `check_integrator_steps.py --template <clone of _src_path> --old <old _commit> --new <new _commit> --pr-body <body>`; every later sync is checked automatically. (#1955)

Plus 44 internal changes.

## v0.5.0 (2026-12-27)

This release lets one project span several repositories that share a single set of Forge rules, fixes the always-loaded rule files never actually loading in agent sessions, and makes merging, releasing and the commit-time checks safer and faster. After syncing, expect these changes to how you run your project. `copier update` asks a new `repo_mode` question (answer `single` for a project of one repository). Agents now state two verification words from the loaded rule files in their first message and shout `FORGE RULES DID NOT LOAD` when they cannot find them, and the `forge-entrypoint` hook fails until you add that load check to `CLAUDE.md` and `AGENTS.md`. The post-merge review (a second review of every merged pull request, run by Main Health, the thread that watches `main`) now moves four marker branches (`reviewed`, `review-clean`, `green` and `clean-green`) in place of pending notes on its tracker, and a release is tagged on the tip of `clean-green` while merging to `main` is frozen. The check agents run on a pull request just before merging it grades more fields of the pull request description, each from a stated date (13 December, 20 December and 27 December). Any branch name is accepted. The commit-time guard tests run only the tests that cover what a commit changed, in parallel, and reuse an earlier pass over identical content. The multi-repo mode has been unit tested but not tested on a real project (see Known issues).

### Enhancements

#### Changes the project owner will notice

##### Multi-repo projects

- A project can now be split across several repositories that share one engineering-management system: a primary repository holds the shared rules and skills, and companion repositories receive them by donation pull request with `scripts/donate.py`; the project answers a new `repo_mode` question to turn the mode on. (#1)
- A companion repository's agents now resolve the lifecycle document, process map, shared reference docs and doc tooling in the primary, and a companion is set up with its own lessons, operational-constants, testing and requirement-coverage docs, and, through `scripts/bootstrap.py`, its own triage labels and standing trackers. (#1313, #1314, #1347)
- Every pull request to a multi-repo project's primary or companion repository must now carry a `Policy: <owner>/<name>@<sha>` line naming the primary commit (Forge rule set) that governed it, which the pull request template provides. (#1119)
- A multi-repo project's agents now have process text for companion repositories: layer precedence, donating shared files after a merge or sync, cross-repo feature slices, companion release records, and a companion never being the lead repository. (#1120)
- A companion repository's review gate now accepts a donation pull request, reads the primary's rules and tier mapping in CI with a read-only `PRIMARY_READ_TOKEN` secret, and refuses a fork pull request that claims the donation shape. (#1186, #1214)
- Donation refuses a symlinked or `.git` destination, a symlink or file-mode drift at a donated path, and a repository reference holding `..` or a leading `.` or `-`. (#1329, #1327, #1306)

##### Review and merge gate

- Agents in a Forge project now state two verification words from the loaded rule files in their first message and shout `FORGE RULES DID NOT LOAD` when they cannot find them, and the coordinator relays the shout to you. (#1149)
- Any branch name is now accepted, a harness-assigned one included; the pre-commit branch-name hook is removed. (#1644)
- The check agents run on a pull request before merging now fails a `Process:` entry of `n/a` on a change to a rule, skill or process document and a `Tests:` entry that omits a changed baseline module's coverage (from 13 December), a missing or wrong `Security docs:` line and a guard claim without its neutering record (from 20 December), and a clean-context review entry that does not name its performer as `sub-agent <id> of <session>` (from 27 December). (#1209, #1501, #1500, #1473)
- A small fix to a change merged in the last 14 days can take the small-fix lane, which resumes the original pull request's Standards review (a conventions check) and Spec review (a does-it-match-the-ticket check) sub-agents on the fix and scopes each review item to it, marked by a `Lane:` line in the pull request description. (#1592)
- A Standards or Spec sub-agent is now started fresh for each pull request, and the pre-merge check fails one that also reviewed a recent pull request. (#948)
- The lifecycle document now lets small selected hunks of a prototype be copied into an ordinary change, and the prototypes rule says the same. (#1474)
- Build threads are told never to bypass or subvert the check-result cache, hooks, pre-merge gate or other quality controls without your explicit direction. (#1628)

##### Post-merge review and markers

- The post-merge review now records how far reviewing and testing have got on four marker branches (`reviewed`, `review-clean`, `green`, `clean-green`) and no longer keeps pending notes on its tracker, and a release tags the tip of `clean-green`. (#1078)
- A finding closed on your recorded waiver no longer holds `review-clean` back, a decided finding resolves only once every named follow-up is fixed on `main`, and a Must closed as a duplicate keeps blocking until its original is fixed or still blocking. (#1561, #1382, #1717)
- `advance-review-clean` now works out a closed finding's fix from its merging pull request, so a thread skipping a merge-time record step cannot leave a finding looking unfixed. (#1449)
- The post-merge review grades an unsourced below-tier rewrite of a security-doc control a Must, and accepts a correctly sourced one. (#1498, #1645)
- A finding that touches a Forge-owned file is now fixed in the project that found it, with a logged override and a back-port ticket, and no longer waits on upstream work by default. (#1346)

##### Release process

- A pre-tag check now runs before the tag command and stops a tag on a stale commit or carrying notes that differ from what you approved; it refuses a symbolic `--commit` or `--approved-ref`, so pass a full sha. (#1051, #1091)
- A release's "Plus N internal changes" count now comes from `scripts/release_internal_count.py`, not from subtraction. (#1052)
- Release hand-off command blocks are written so a pasted block stops at its first failure. (#1050)
- Every open accepted-risk ticket is listed as a known issue unless you graded it a permanent scope boundary, and a Known issues bullet must cite an open issue. (#1029, #1014)
- A project that commits generated screenshots can set `screenshot_refresh_command` so Main Health regenerates them through one pull request after a full run, and release prep refuses to continue while they are stale or reported against an older commit. (#1564)
- `forge-sync` now merges a sync pull request on its own review gate and reports afterwards instead of pausing for your go-ahead, and it lists a release tagged on a commit your last sync already contained. (#1471, #910)

##### Coordinator and orchestration

- The timer thread's per-tick message now asks the coordinator to reload its core and lists queued and in-flight tickets, reports marker lag, and asks a build or Main Health thread that has gone quiet mid-work to check itself, its sub-threads and its runs. (#1064, #1398, #1627)
- The coordinator can hand one build thread a batch of up to three same-class tickets built as one pull request, with a split-out rule for a stalled ticket, and gives a small-fix lane fix to the thread that built the original change. (#1540, #1592)
- A ticket for a Must or Should post-merge finding or a red-`main` fix now goes to the immediate front of its repository's build queue, and Main Health runs its local full suite as soon as a red-`main` fix merges. (#1399)
- Build threads and Main Health now report rotation due, a build-time breakdown and any major impediment, each with the reason. (#1607, #1617)
- A project can opt in to a standing open questions thread that puts every open `needs-decision` ticket, and any other owner question the coordinator routes to it (such as a stage 3 product question or another owner decision), to you as an explained decision card and records each answer on the ticket. (#1002)
- A parent issue that fills toward GitHub's 100 sub-issue cap now continues in a linked "Continuation of #<parent>" epic, the coordinator and the queue sweep read and file through it, and the queue sweep reports a parent at or near the cap. (#1286)

##### Feature pipeline and tickets

- A generated project's `docs/agents/issue-tracker.md` now has the "Wayfinding operations" section the `wayfinder` skill looks up. (#1010)
- A new `interactive-ui-refinement-session` skill refines a running user interface live with you and lands the result through the normal gates. (#1729)

##### Security and threat model

- The companion setup text now states that the read-only primary token's scope is the only limit on what a leak exposes, and a new `threat-model-citations` pre-commit hook fails a citation of a threat-model ID the model does not define. (#1366, #846)
- The guides now state two accepted limits: nothing server-side protects `main` and release tags, and the coordinator reload proof is self-reported. (#1342)

##### Toolchain and guards

- The commit-time guard-test hook now runs only the tests that cover the scripts a commit changes, runs the whole suite when it cannot tell or on any staged deletion, and reuses a pass over identical content instead of running it again. (#1620, #1682, #1727)
- Guard tests now run in parallel worker processes by default (`--jobs` or `GUARD_TEST_JOBS` sets the count). (#1708)
- A generated project gets `scripts/hook_timings.py`, which ranks its pre-commit hooks by time and reports the time spent outside them. (#1637)

#### Changes that improve agents' autonomous work

##### Review and merge gate

- Self-review now checks a slice pull request against the design doc's shared-idioms table, walks every call site, input and restated rule of a table row, greps for local copies of a shared helper's logic, and lists each mapping, fallback rule and text form a diff writes. (#1011, #1257, #1312, #1569, #1523)
- Self-review now makes agents record which design-exit pass each security-doc hunk transcribes, verify premises a ticket supplies, and send a control or threat-row edit to a design-tier agent first. (#1252, #1254, #1469)
- The Standards review now records how many guards it neutered and how many went red and may sample the builder's list, each check runs the covering test class first, and a changed guard must list each rule and its red test before the fix. (#1500, #1539, #1567, #1487)
- The Spec review now also reports a design doc, ADR or security-doc statement that the pull request's own diff makes untrue. (#1000)
- Builders now run the pre-commit hooks over their touched files before review starts, can grade a drafted pull request body with `check_review_gate_premerge.sh --draft` before opening it, show that a design doc's downstream-claim check can fail, and always pass an explicit squash title and message when merging. (#1544, #1542, #1522, #1614)
- A sub-agent or review thread given no session link can record an honest `local session <session id>` performer on a pull request's `Review:` line. (#1420)

##### Coordinator and orchestration

- Release and build threads are reminded, at the step where it matters, to start a branch from a clean tree, to read commit messages for text the project keeps out of public history before pushing, and to count from full history. (#1054)

##### Toolchain and guards

- The overrides-log check now fails a commit whose `forge-manifest.json` records answers other than the committed `.copier-answers.yml`, and a manifest rebuild that leaves `_commit` unchanged needs a logged entry; a donated-files list that shrank below upstream's is flagged. (#1723, #1207, #1196)

### Bug fixes

#### Review and merge gate

- Agents in a Forge project never loaded the always-loaded `.forge/` rule files at session start, because the entrypoint's imports resolved to paths that do not exist. (#1061)
- A credential belonging to the merging session was handed to pull-request code run by the merge-time `guard_rules.py` check, and a renamed-and-edited guard script was skipped by it. (#1490)
- The queue sweep and triage reported and relabelled a feature pipeline tracker for lacking a state label, although its `epic` label is its state label. (#1563)
- The overrides-log check passed an unlogged edit to a Forge-owned file committed with `git commit -a` or `git commit <path>`. (#1111)
- A Self-review clause that was empty or a bare `n/a`, including one dressed in markdown emphasis, code or quotes, passed the shape check. (#1114, #1208)
- The light gate admitted a `docs/security/` file other than the threat model. (#1409)
- The pull request gate mistook comparison operators in a `Review:` entry for an unfilled placeholder. (#1608)

#### Toolchain and guards

- A later release tag could change an earlier sync's integrator-steps verdict, because the check counted release tags as they exist now. (#839)
- Guard tests failed inside a commit hook because of leaked git variables. (#1148)
- The guard-test pre-commit hook hung after `Passed` when a test left a child process or non-daemon thread running. (#1611)

### Known issues

- The multi-repo mode is unit tested but has not been run end to end on a real project. (#1304)
- It is not verified that an agent reads the primary repository's rules when a harness drops a companion's external `@` import, so such an agent may work without them; the session-start fallback line is only known to be printed. (#1781)
- Nothing checks or advises on how widely the token that `scripts/donate.py` pushes and merges with can write, so a broad token lets a bug or tampered copy write wherever it can. (#1782)
- Mermaid rendering still needs a Chromium installed on the machine. (#468)
- A harness that does not resolve `@` imports may load only `.forge/entrypoint.md` and not the rule files it imports, so an agent in it can follow the framing without the rules; `AGENTS.md` tells it to open each imported file by hand. (#86)
- This repository's root copies of shipped guard scripts are not tested against their template sources, so a hand edit that weakens a root copy passes every hook; only the review gate and the next self-sync would catch it. (#606)
- A crafted pull request body can make the pre-merge review-gate check's pattern for the `Review:` field backtrack for about ten seconds per run, bounded by GitHub's body size limit. (#819)
- Nothing mechanical stops a pull request that skipped `pre-commit` before merge: the review-gate check does not read the `Tests:` field. (#925)
- The worktree setup script installs the commit hook with whichever `pre-commit` is first on the path, which may not be the version the project pins. (#812)
- The manifest that lets the overrides-log check exempt logged edits to Forge-owned files can be rebuilt in a commit that also makes a cosmetic change to the Copier answers file, which would exempt an edit that was never logged. (#889)
- A generated project's pull requests may edit files the Forge owns without adding the matching entry to the overrides log, and the next sync then silently reverts the edit or conflicts on it; the self-review checklist does not yet ask for the entry. (#792)
- A new guard test added by a feature, rather than by a fix, is not required to be shown failing with its guard removed. (#789)
- The reference file the Forge ships for the Main Health thread lacks one lesson about re-running a full sweep after a path-based search,  (#718)
- Whether the example branch name used in the shipped branch-naming text is generic enough is undecided. (#724)
- In this repository, the check of a squash-merged commit's message runs after the merge, so it can only detect a landed message that differs from the scanned one and cannot stop the merge. (#539)
- A commit made without the document toolchain skips the render's document-consistency step, and the render gate's changed-path reader passes `PRE_COMMIT_FROM_REF` and `PRE_COMMIT_TO_REF` to git without an option separator. (#1666, #1739)
- In this repository, the platform's merge commit on the public repository's `main` is never scanned, and the publish branch is public before its pull request is reviewed. (#1047, #1037)
- A project whose own full test suite never runs its guard tests has no full run behind the scoped commit-time guard-test hook, so a weakened guard, or a broken rule or config file, is not caught mechanically where the covering test does not name the changed file. (#1790)
- Smaller multi-repo gaps: the `Policy:` line's sha is not verified, a donation reuses a branch and an open pull request without checking their base or body, a companion's visibility is not compared with the primary's before donating, and donation inputs are read without refusing a symlink. (#1783, #1321)
- `scripts/standing_parent.py link` cannot open a continuation when a parent already holds exactly 100 sub-issues. (#1769)
- 20 further architecture findings are deferred rather than scheduled (epic #343): they cover hooks and history comments left unlogged at the root, the no-network scan missing a timeout wrapper with a separate flag argument, and the worktree setup script's own git calls honouring replace objects. (#343)

### For integrators

**Breaking changes: none**

- Reword `AGENTS.md` step 2 to name the entrypoint's `@<name>.md` lines (the new seed's wording), and if you hand-edited `.forge/entrypoint.md`, re-check that override against the new import shape; the old imports resolved to paths that do not exist. (#1061)
- A new `threat-model-citations` pre-commit hook fails a citation of a threat-model ID the model does not define; after syncing, run it once and move any numbers your model skipped into `scripts/threat_model_retired_ids.json`. (#846)
- Add an "Artefacts this project adds to the artefact map (Default)" subsection to your `CLAUDE.md` and map your test-file glob(s) to `tdd` and `tests.md`; new projects get it from the seed, existing ones do not. (#797)
- After syncing, paste the new "Forge rules load check" section into `CLAUDE.md` above its `@.forge/entrypoint.md` line and the matching two lines into `AGENTS.md`; the `forge-entrypoint` hook fails until you do, and `forge-sync`'s "Load check migration" lists the steps. (#1149)
- A project gains `scripts/markers.py`, the seeded `scripts/clean_green_allowlist.txt` and `green`'s new advance rule on its next sync; the post-merge review tracker loses its pending notes and body watermark, so label open findings `post-merge-finding` and run the first marker push once when migrating; the release procedure tags `clean-green`'s tip under a merge freeze, and `scripts/check_release_tag.py` gains a marker check. (#1078)
- A project that keeps its own copy of the lifecycle document replaces SDLC-095, SDLC-110 and SDLC-111, adds SDLC-120 to SDLC-123 in their reworded outcome form, adds SDLC-124 with its exception clauses on SDLC-104 and SDLC-106, adds SDLC-125 and the SDLC-042 addition for the small-fix lane, and takes the rewordings of SDLC-036 and SDLC-040; `forge-sync` holds the sync pull request at these changes until you approve the new wording (SDLC-117). (#1200)
- The hold step's `check_held_sdlc_prose.py` now also prints every synced line that cites a held SDLC ID, so such lines are reverted and listed under "Dependent lines held". (#1198)
- A fix is recorded for a finding ticket only when the pull request's `Ticket:` line closes it, and Main Health records a closed-but-unrecorded finding against a pull request a person names. (#1176)
- A manifest rebuild that leaves `_commit` unchanged (`bootstrap.py --refresh-manifest` after a recopy, or a `copier update --data` re-answer) must be committed with a `forge-manifest.json` entry in `docs/forge-overrides.md`; the overrides-log check now fails it otherwise. (#1207)
- The overrides-log check now fails a commit whose `forge-manifest.json` records answers other than the committed `.copier-answers.yml`, on a sync as well as between syncs; rebuild it with `python3 scripts/bootstrap.py --refresh-manifest`, or the `forge-sync` "Check the result" step 1 after a sync, and `build` now refuses a render made from other answers. (#1723)
- A Self-review entry in a pull request's `Review:` field that records both `builder's own` and `clean-context` fails the review-gate check from 2026-12-13; record exactly one context. (#1267)
- The review-gate check fails a pull request body from fixed dates: a missing or wrong `Security docs:` line and a guard claim without its neutering record from 2026-12-20, and a clean-context review entry that does not name `sub-agent <id> of <session>` from 2026-12-27; a pull request template synced earlier lacks the `Security docs:` field, so sync before those dates. (#1501)
- `copier update` now asks a `repo_mode` question; answer `single` (the default) for a project of one repository, and a single-repo project also gains an inert `check_donated_files.py` and a silent session-start hook that runs it. (#1116)
- A multi-repo primary repository can register companion repositories and donate its shared files to them by pull request with `scripts/donate.py`, and the donated list in `.forge/donated-files.txt` is checked against upstream's: a shrunk list is flagged unless the dropped path has a logged entry. (#1118)
- In a multi-repo project, every pull request to the primary or a companion repository now needs a `Policy: <owner>/<name>@<sha>` line, which the pull request template provides, and a repository reference holding `..` or a leading `.` or `-` is refused. (#1119)
- A companion of a private primary repository adds a `PRIMARY_READ_TOKEN` repository secret (read-only on the primary) so its `review-gate-check` workflow can read the primary's rules; without it that check fails. (#1214)
- A project with a companion repository checks that its `PRIMARY_READ_TOKEN` secret is a fine-grained token with read-only contents access to the primary repository alone, and replaces it if not. (#1366)
- A multi-repo donation now refuses a symlinked or `.git` destination in a companion clone. (#1329)
- An existing multi-repo project's companion `CLAUDE.md` was generated before this change, so its path-resolution sentence does not yet name `docs/tools/`; hand-add the clause ", and the shared doc tooling under `docs/tools/`" to that sentence in each companion's `CLAUDE.md`, since the seed is push-once and project-owned after `donate.py init`. (#1413)
- A parent that fills toward GitHub's 100 sub-issue cap now continues in a linked "Continuation of #<parent>" epic; list, link and detach a parent's sub-issues through `python3 scripts/standing_parent.py`, which the shipped skills now do. (#1286)
- When a sync brings in the small-fix lane, check the project's own rules and review-gate scripts for one that refuses a resumed reviewer, and add the lane exemption where one exists; a sync never changes a project-owned file. (#1593)
- `forge-sync` deletes `scripts/check_branch_name.sh` and its test and drops the `check-branch-name` hook; a companion repository keeps an inert orphan copy of the script, and a project-owned departure from the branch rule becomes redundant. (#1644)
- A project that commits screenshots sets the answer with `copier update --trust --defaults --skip-tasks --vcs-ref <_commit> --data screenshot_refresh_command='<command>'` and makes its local full-suite script write the `local-full-suite-screenshots` marker line into its evidence comment; a project rule that has build threads regenerate screenshots per ticket is retired. (#1564)
- Guard-test runs now execute in parallel worker processes by default (`--jobs` or `GUARD_TEST_JOBS` sets the count, `1` keeps the serial path), and a scoped run passes all chosen files to one runner call. (#1708)
- A project's own seeded threat model keeps the old section 10 sentence about scope-boundary accepted risks (the file is never overwritten by a sync), so replace it by hand; also re-paste the coordinator-core snippet if the project instructions carry it. (#1014)

Plus 224 internal changes.

## v0.4.1 (2026-12-02)

This release adds the changes that were merged after the commit v0.4.0 was tagged from, and carries the corrected v0.4.0 notes below. It changes how agents are told to reuse existing helpers, how shared helpers are designed, who may correct the threat model, and how release notes and accepted risks are handled. Sync to v0.4.1, not v0.4.0.

### Enhancements

#### Changes the project owner will notice

##### Release process

- A risk you accept as a permanent boundary of the system's scope is no longer listed as a known issue, while a risk you accept but may revisit still is. (#1014)

#### Changes that improve agents' autonomous work

##### Self-review and review

- Builders are now told to look for an existing helper before writing one, and the Standards review (one of the two independent reviews before a merge) checks new code for a second version of an existing helper. (#1004)
- Builders may now make a pure citation or line-number correction to the threat model themselves, without a separate design-tier run of the `security-docs` skill; any change to a security claim still needs that run. (#1007)

##### Release process

- Release notes that agents draft now explain each change by its effect on you, spell out every check, process and stage they mention, use no bold, and put what you need to know ahead of agent-only improvements. (#1013)

##### Feature design

- A multi-slice design's shared-idioms table now also names the input each shared helper takes, and the design-exit check and the stage 8 architecture pass flag a slice that feeds a helper a different input. (#1003)

### Known issues

No change from the v0.4.0 notes, with one addition for projects already on v0.4.0: when you synced to v0.4.0, one integrator step was dropped from the list, so check by hand that `.forge/model-tiers.md` keeps its `<Model family> for <tier>-tier` phrase, because the review-gate tier check reads it and refuses the entry when it is missing. (#1033)

### For integrators

**Breaking changes: none**

- After syncing, `docs/software-development-lifecycle.md` carries a reworded SDLC-078: a risk you accept as a permanent boundary of the system's scope is no longer a known issue, while an accepted risk you may revisit still is; `forge-sync` holds the sync PR at this point until you approve the new wording (SDLC-117), but expect that hold, it is not a sync failure. (#1014)

Plus 12 internal changes.

## v0.4.0 (2026-12-01)

The v0.4.0 tag and its GitHub Release were first published from an earlier commit with an earlier draft of these notes, which left out some changes and described others poorly. These are the corrected notes for the changes in v0.4.0; the few changes merged after the tagged commit are listed under v0.4.1.

This release makes the checks agents must pass before merging a pull request harder to get around, makes agents' reviews of their own work more thorough and easier for you to audit, and has the coordinator triage unlabelled tickets on its own. After syncing, four changes affect how you run your project. The coordinator now looks for open tickets with no state label on its 30-minute timer tick and sends each one to triage, so a ticket you file without a label is picked up instead of sitting unnoticed. `Serves:` is retired as a name for the ticket field that links a ticket to the request it serves, so open tickets that still use it need rewriting to `Request-trace:` (a breaking change; see For integrators). Any commit or merge that edits a file the forge owns (a `.forge/` rule, a shipped skill, script or template) now fails unless that local change is logged in `docs/forge-overrides.md`. And the check agents run on a pull request just before merging it now fails a PR description with a field of your PR template missing or left as placeholder text, and a review record that names no model tier, claims a higher tier than its model, or admits that no independent review ran. The rest of the release improves the quality of agents' autonomous work: self-review becomes five ranked checks recorded one clause each, feature designs follow the requirement wording you approved, and several guard scripts are harder to fool.

### Enhancements

#### Changes the project owner will notice

##### Coordinator and orchestration

- The coordinator now checks for open tickets with no state label at the start of each session and on each 30-minute timer tick that finds work in flight or queued, labels each one `needs-triage` straight away and sends it to a triage thread when one can be started, so a ticket filed without a label gets classified instead of sitting unnoticed. (#991, #995)
- When agents take a state-label decision from a ticket comment, they now count only a comment written by you or another owner, member or collaborator of the repository, and they read the issue's body and every comment before choosing. (#991, #995)
- The two words the coordinator quotes to prove it has reloaded its core instructions (the end-of-file codeword and the mid-file check word) are now short, common words, so they are quicker to check. (#931)

##### Feature pipeline and tickets

- `Serves:` is now a retired name for the ticket field that links a ticket to the request it serves: the queue sweep (the routine check for unqueued and mislabelled tickets) lists any open ticket still using it, and the coordinator rewrites it to `Request-trace:` before queuing or handing the ticket out; open tickets need the new name. (#895)
- Before agents build any ticket, including one that never went through the feature pipeline's design stages, they now check it against the requirements specification and record the result on the ticket's `Requirements:` line; when nothing traces the behaviour, the build stops until a requirements change you approve has merged, and when only an ADR, design document or recorded decision traces it, the build goes ahead and the proposed requirement wording comes to you as a `needs-decision` ticket. (#911)
- Stage 5 of the feature pipeline (the detailed design document) now follows the requirement wording you approved at stage 4 (requirements approval) wherever it differs from the high-level design reached at stage 3, so the design that gets built matches the requirements you approved. (#918)
- A feature built as a single ticket straight from stage 3, skipping stage 5, now has its stage 3 design amended before the build starts when the requirement wording you approved at stage 4 differs from it. (#924)

##### Pull requests and the merge gate

- The check agents run on a pull request just before merging it (the pre-merge review-gate check) now fails a PR description that leaves out a field of your PR template, or leaves one as the template's placeholder text, including fields your project added. (#935)
- Each review recorded on a PR's `Review:` line must now name the model tier that performed it (design-, review-, build- or mechanical-tier); the pre-merge review-gate check rejects a missing tier, a design- or review-tier claim beside a lower-tier model, and one reviewer recorded as two of the independent reviews. (#803)
- An agent's self-review record on a PR now has one labelled clause for each of its five core checks plus one naming the extra checks the change triggered, so you can see which checks ran; the pre-merge review-gate check enforces this from 2026-12-06. (#849)
- The pre-merge review-gate check now also fails a PR that edits a forge-owned file without logging it in `docs/forge-overrides.md`, so the merge stops even when the agent's sandbox never ran the commit hooks. (#922)

##### Toolchain and guards

- A commit that edits a forge-owned file (a `.forge/` rule, a shipped skill, script or template) now fails unless the edit is logged in `docs/forge-overrides.md`, so every local departure from what the forge ships is recorded. (#807)
- A new commit hook fails a GitHub Actions workflow file that is not valid YAML, which GitHub would otherwise skip without running and without reporting it. (#844)
- The pin guard (the commit hook that checks dependencies are pinned to exact versions) now rejects a download piped straight into an interpreter, such as `curl ... | sh`, in a Dockerfile or workflow step, and says on every commit that this is the only check it runs until your project adds its floating-version checks. (#806, #878)
- Guard-script tests, which a commit hook runs, now run under a throwaway git config, so a test that reaches for a real remote fails within seconds instead of hanging the commit on a credential prompt, and a new rule says a commit hook makes no network call. (#951)

##### Security and threat model

- The script agents use to set up a worktree for each ticket now runs without a permission prompt only when it is identical to the reviewed copy on `origin/main`, so an unreviewed change to it on a branch prompts you before it runs; a local branch, tag or replace ref can no longer fake that match. (#942, #977)

#### Changes that improve agents' autonomous work

##### Self-review and review

- Self-review (the check an agent runs on its own pull request after the two independent reviews) is now five ranked core checks plus extra checks triggered by what the change touches, replacing about 54 equally weighted checks restated in several places. (#848)
- Self-review now treats a copied predicate, mapping or rule as a second version to replace with a call to the original, even when a comment beside the copy names the original. (#933)
- Self-review now checks that a pending action's captured context, its "is this still relevant" check and its clear-on-change logic live in one place, and that a stated "cleared when the context changes" really resets the state. (#793)
- When an agent's fix adds rules to a guard script, it must now show each added rule going red when that rule alone is removed, and the `tdd` and `self-review` skills list the shapes such rules hide in. (#902)
- The shipped `tdd` guidance now says that removing a changed guard's rules one at a time is guard-removal verification, which agents do as routine, not mutation testing, which needs your go-ahead, so agents no longer stop to ask you before doing it. (#850)
- The pre-merge review-gate check now reads its checker, tier mapping and PR template from the local copy of `main` after one best-effort fetch, instead of three GitHub API calls, and prints the commit it graded against; if that fetch fails, it warns and grades against the local copy, which may be stale, while a missing copy still stops the merge; it reads `main` through the full remote-tracking name with replace objects off, so a local branch, tag or replace ref cannot choose the rules a PR is graded with. (#951, #979)

##### Feature design

- A multi-slice design's shared-idioms table (stage 5's list of concerns every build slice must solve the same way) now also names any classification, mapping or derived fact an existing module already owns; the design-exit check and the stage 8 architecture pass flag a slice that re-derives one. (#934)
- Stage 5 design documents now say how each claimed effect on a later slice (for example, that a record an early slice creates will appear in a later slice's report) is checked, at the earliest slice able to check it, and the stage 8 architecture pass flags any claim still unchecked. (#952)
- The stage 0 guidance for the pin guard now says a project's own manifest check must read every package manifest the project lists and every `overrides`-style pin map, nested entries included; the shipped guard still adds no manifest check. (#961)

### Bug fixes

#### Security and threat model

- The check that holds a sync for your approval of changed SDLC statements passed a sync that had silently rewritten a statement already matching upstream's new wording, and its mode that compares your project's statements before and after a sync did not exit 1 on a locally changed statement. (#729)

#### Review and merge gate

- The pre-merge review-gate check could pass a pull request when GitHub returned a truncated changed-file list or a fetch failed or came back empty, and the wrapper script itself ran from the PR's own branch rather than from `main`. (#765)
- The pre-merge review-gate check accepted a review entry stating that no independent (clean-context) review had run, and one saying the review was still awaited anywhere but at the start of the entry. (#783, #796)
- Agents dispatched review sub-agents without naming a model, so the sub-agents ran on the session's default, lower-tier model while the review record claimed review-tier. (#926)
- The check that lists a release's integrator steps and confirms a sync PR's description addresses each one passed a description that addressed none of them, because it matched step ids as substrings, mid-sentence or after the section. (#795)
- The review record's evidence section named the context word `clean` where the checker requires `clean-context`. (#832)

#### Feature pipeline and tickets

- The shipped decisions-log rule said newest entries go first while the shipped decisions log said newest go at the bottom, so agents got conflicting instructions. (#879)

#### Toolchain and guards

- A new worktree could be reported ready with the pre-commit hook missing, so a ticket could be built with the lint gate silently off. (#811)
- `release-notes` and `queue-sweep` read a PR number from a squash commit's subject, which a custom squash title can replace or omit, so the lookup could fail or read the wrong PR. (#790)
- A few shipped skills and rule files lost their meaning when their wording was shortened for v0.3.0: the skill for adopting the forge in an existing project told agents to pin it to a commit of `main` instead of the latest release tag, a queue-sweep example named concrete models instead of tiers, and a coordinator-core rule said tickets are "never queued" where its source said they never match the default-queue rule. (#757)

### Known issues

- A project spread over several repositories has no single point of truth for policy, skills and instructions. (#1)
- Mermaid rendering still needs a Chromium installed on the machine. (#468)
- The integrator-steps check counts release tags as they exist now, so a later release can change an earlier sync's verdict. (#839)
- Three architecture findings are deferred rather than scheduled (epic #343): logging three unlogged root-only hooks and dropping stale root test copies, the no-network scan missing a timeout wrapper that takes a separate flag argument, and the worktree setup script's own git calls still honouring replace objects. (#897, #971, #982)
- A harness that does not resolve `@` imports may load only `.forge/entrypoint.md` and not the rule files it imports, so an agent in it can follow the framing without the rules; `AGENTS.md` tells it to open each imported file by hand. (#86)
- This repository's root copies of shipped guard scripts are not tested against their template sources, so a hand edit that weakens a root copy passes every hook; only the review gate and the next self-sync would catch it. (#606)
- Whether the example branch name used in the shipped branch-naming rules and their check's test is generic enough is undecided; it may be too close to a real example. (#724)
- A crafted pull request body can make the pre-merge review-gate check's pattern for the `Review:` field backtrack for about ten seconds per run, bounded by GitHub's body size limit. (#819)
- Nothing mechanical stops a pull request that skipped `pre-commit` before merge: the review-gate check does not read the `Tests:` field. (#925)
- The worktree setup script installs the commit hook with whichever `pre-commit` is first on the path, which may not be the version the project pins. (#812)
- The manifest that lets the overrides-log check exempt logged edits to forge-owned files can be rebuilt in a commit that also makes a cosmetic change to the Copier answers file, which would exempt an edit that was never logged. (#889)
- A generated project's pull requests may edit files the forge owns (skills, rule files, guard scripts) without adding the matching entry to the overrides log in the same pull request, and the next sync then silently reverts the edit or conflicts on it; the self-review checklist does not yet ask for the entry. (#792)
- A new guard test added by a feature, rather than by a fix, is not required to be shown failing with its guard removed, so a test that still passes without its guard can get through review. (#789)
- The reference file the forge ships for the Main Health thread (the agent that watches the main branch and its CI) lacks one lesson: a search by file path made once when a fix is merged misses hits outside the paths it listed, and re-running a full sweep against the current wording is what closes the class. The owner has accepted that the file does not say so, so a Main Health thread working from it is not told this. (#718)
- In this repository, the check of a squash-merged commit's message (`scripts/check-merge-text.sh --verify-merged`) runs after the merge, so it can only detect that the landed message differs from the one scanned; it cannot stop the merge, nothing makes the merger run it, and a mismatch can only be fixed forward. The owner has accepted this, and it has recurred in practice. (#539)
- In this repository, a merged pull request body can still carry the attribution block the agent tooling injects, which names the person who requested the work and links a private project thread, because stripping it before merge is a rule, and nothing makes the merger run the check that would catch it. (#521)

### For integrators

**Breaking changes:**

- After syncing, `Serves:` is a retired name for a ticket's request-trace field: a ticket recording its request under `Serves:` (as a `Serves:` line, `**Serves:**` or a `## Serves` heading) no longer counts as having a `Request-trace:` line. Rewrite every open ticket to `Request-trace:` (same value, name only) and stop writing the old name; until you do, `queue-sweep` check 4 lists each such ticket, and the coordinator must rewrite one before queuing or handing it out. Closed tickets need no edit. (#895)
- After syncing, a PR's `Review:` entry whose performer slot names no tier fails the review-gate check: add a tier (design-, review-, build- or mechanical-tier) to each entry in open PRs and in your own PR template; and check that `.forge/model-tiers.md` keeps its `<Model family> for <tier>-tier` phrase, because the tier check reads it and fails closed. (#803)
- After syncing, `worktree_setup.py` exits 3, not 2, when a worktree's hook could not be installed, and prints no `ready` line; a wrapper that read exit 2 as ready needs updating. (#811)
- From 2026-12-06 a PR's `Self-review:` entry must carry the six labelled clauses, or the review-gate check fails it. A project that restates the free-prose entry in its own PR template or `CLAUDE.md` should update it before then. (#849)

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

Plus 52 internal changes.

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
