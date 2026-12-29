# Decisions log

Decisions that produced **no shipped code** and would otherwise exist only as a closed issue: a finding considered and declined, or an idea named but not yet designed.
Shipped-feature design lands in `docs/adr/` and `docs/design/` instead (`.forge/decisions-log.md`).

Closing an issue as `wontfix` or not planned, when it carries a real finding or proposal (not a duplicate, an invalid report or routine housekeeping), adds an entry here in the same PR or commit that closes it (SDLC-088).
Group sibling findings closed together into one entry.
This is a record, so entries narrate what was considered and why it was not done; newest entries go at the bottom.

## Entry shape

```md
### <Short title> (issue "<tracking issue title>")

**Considered:** <what was proposed or found, in a sentence or two>

**Declined because:** <the reason, citing an ADR or principle where one applies>

**Date:** <YYYY-MM-DD>
```

## Entries

### Script and guard-test the entrypoint migration (issue "Open design question: should the entrypoint migration be scripted and guard-tested, not hand-performed prose?")

**Considered:** the forge sync hardening feature's stage 8 architecture pass found that `forge-sync`'s "Entrypoint migration" is safety-critical yet hand-performed prose, checked only afterwards by `check_forge_entrypoint.py` on its result, and asked whether to replace it with a scripted, guard-tested migration function run inside the reviewed sync PR.

**Declined because:** the migration applies only to projects generated before `.forge/entrypoint.md` existed, a small set of pilot projects; every later project is expected to get the entrypoint line at generation (the owner was "almost certain"), so a migration script would be permanent, potentially fragile code for a one-off step that careful review of each pilot's sync PR already covers. The owner: "We don't need to carry potentially fragile scripting for the migration. The pilot repos can just get careful review. This is therefore won't fix."
This decision predates `.forge/code-shape-rules.md`'s "A safety-critical process step needs a tested mechanism, not just reviewed prose", which the same architecture pass prompted; the migration has not been re-decided under it.

**Date:** 2026-10-30

### Keep the entrypoint migration as a recorded departure from the tested-mechanism principle (issue "Does the \"won't fix\" on scripting the entrypoint migration stand under the new tested-mechanism principle?")

**Considered:** whether the won't-fix above still stands now that `.forge/code-shape-rules.md`'s "A safety-critical process step needs a tested mechanism, not just reviewed prose" (Default) has landed, since the entrypoint migration — a step that could delete the wrong lines — is exactly what that principle targets. Two options were put to the owner: confirm the won't-fix as a recorded departure from the Default, or reopen the migration question and script it with guard tests.

**Declined because:** the migration only ever runs against a small set of pilot projects generated before `.forge/entrypoint.md` existed, so careful review of each one's sync PR stays proportionate to the risk; scripting it would add permanent, fragile code for a step that runs only a handful of times. The owner confirmed this as the intended departure: "Option 1 is correct."

**Date:** 2026-11-01

### Leave the merge pin and the merge-time self-scan unfixed (issue "Merge-time scan residual gaps: unenforced head pin, self-scan from the PR's own branch, token in argv, encoding blind spots")

**Considered:** two residual gaps in `check-merge-text.sh`: nothing enforces the head-sha pin it tells the merger to use (a push after the final head re-check lands unscanned content, detected only afterwards by `--verify-merged --head-sha`), and the scan and every guard it runs execute from the merger's own checkout, so a merge run from the PR's own branch scans it with its own possibly weakened scripts. The other two gaps in the issue (token in `curl` argv, denylist encodings, locale folding and swallowed `grep` errors) were fixed.

**Declined because:** the owner decided against fixing them: "Gaps 1 and 2 are won't fix." They are recorded as accepted risks in `docs/security/threat-model.md` §10.

**Date:** 2026-11-01

### Accept the watch-main-ci mechanics narrowing (issue "Decide whether watch-main-ci should accommodate a stand-in with different mechanics (no lock, a different baseline file), not just different names")

**Considered:** whether a project's local full-suite stand-in should also be free to differ in *mechanics* (its own lock/`--is-running` convention, a differently-shaped baseline file and comparison rule) now that the script's name and publish switch are parameterized, or whether the mechanics stay a fixed forge contract and a project whose stand-in genuinely works differently keeps a local, mechanics-only override.

**Declined because:** the lock and baseline rules are what make Routine 2's overlap rule and skip check work; the feature that parameterized the script's naming had already excluded changing the mechanics, and generalising them now would be a separate, more invasive feature for a case with one known instance so far. Owner chose "1" on decision card 18, 2026-11-08 (accept the narrowing: mechanics stay a forge contract; a divergent project either converges or keeps a mechanics-only override). Owner's words: "Q18 1"

**Date:** 2026-11-08

### Don't adopt graphify for codebase navigation (issue "Record in the decisions log that graphify was considered and rejected")

**Considered:** adopting graphify (the `graphifyy` package), a tool that builds a knowledge graph of a repository for coding agents, as a skill, hook or optional tool, to give agents caller and impact lookups in a large codebase for self-review's "every other caller" check and the post-merge review's cross-PR checks.

**Declined because:** its strict-mode hooks deny Read and Grep until the agent has queried the graph, which works against review steps that depend on reading the real diff and grepping every caller, and its install writes hooks and instruction text into `.claude/` and `CLAUDE.md`, which the threat model treats as executable content and as instruction text agents obey.
Some of its modes also send document content to external LLM providers or a hosted MCP endpoint.
A type-aware language server, such as pyright for Python, answers the caller question more precisely through find-references, and a project that already type-checks with one needs no new tool for it; graphify links calls by name rather than by type.
The owner: "Sounds like graphify would hurt more than it helps. The strict mode, and data being sent to other servers, are a hard no. Availability of pyright as a better alternative is compelling."

**Date:** 2026-11-21

### Leave a renamed disqualifying file's old path ungraded by the review gate (issue "Review-gate path check ignores a renamed file's old path")

**Considered:** every caller of the review-gate path check passes only a changed file's new name, so a PR that renames a protected doc to an unprotected path would be graded as light-gate eligible; the proposed fix was to pass the previous name as well, with a guard test, and to update the threat model's wording to match.

**Declined because:** the owner decided it is not worth defending: "Close [it] as won't fix. If someone does that, they deserve to be unprotected. Because that is a silly, incompetent thing for someone to do." A PR that renames a protected doc to dodge the gate is not a case the gate is meant to defend against, and the post-merge review still sees the diff.

**Date:** 2026-11-22

### Close the post-merge polish tickets without doing them (issues "Guard-test residue after a merged PR: rules still removable with tests green", "Wording fixes in shipped rule and skill files after two merged PRs", "Follow-ups to a merged PR: stale-.pyc note, old same-shape card wording, checklist count", "Process records and a guard gap on three merged PRs")

**Considered:** four review-sourced tickets of small follow-ups: guard tests that stay green when a rule is removed (a narrowed sentence-break set, a branch-name guard, a missing-file fallback, a path-ordering case on Windows), wording nits in shipped rule and skill files (a garbled glossary sentence, a duplicated sentence, two Could-level rewordings, leftover wording about a principle question across several rule and skill files), a stale-bytecode note for the guard-removal procedure plus a stale checklist count, and process records and a guard gap on already-merged PRs (retroactive edits to PR bodies and record lines, one guard that checks only one of three sites, and hand-edited root copies of forge files with no override-log entry).

**Declined because:** the owner closed them as not planned, in one batch, together with the entries that follow. These are completeness items with no demonstrated failure behind them: the branch-name removal would only make its guard stricter, the wording changes are cosmetic with no behaviour or gate effect, and the rest is process polish and a paper trail, so none was worth a build slot against real work.

**Date:** 2026-11-22

### Don't add a name check to the commit-identity rule (issue "Owner-login Co-authored-by trailer and session-title branch on two merged PRs")

**Considered:** a commit carried the bot email under an owner-login name in its `Co-authored-by:` trailer, which the identity check lets through because it checks addresses, and a session-title branch name got past a hook; the proposal was to check the name half of an identity as well.

**Declined because:** the owner closed it as not planned. The hook-not-running cause of the branch-name miss was fixed separately, and a name-half identity check is not worth the added rule.

**Date:** 2026-11-22

### Keep rejecting a self-performed review that cites the light gate (issue "Back-port: review-gate checker rejects a self-performed review that cites the light gate")

**Considered:** a downstream project asked the checker to accept a self-performed review whose `Review:` line cites the light gate.

**Declined because:** the owner closed it as not planned. Accepting it would loosen a Never-level rule, the checker is right, and the PR body that tripped it had been filled in wrongly.

**Date:** 2026-11-22

### Keep one project's performer-shape date out of the forge (issue "Back-port: configurable performer-shape rule for clean-context review entries, instead of a project edit to review-gate.md")

**Considered:** a configurable rule in the forge-owned review gate for a date from which a clean-context entry must open with a performer shape.

**Declined because:** the owner closed it as not planned. A downstream project's own rule belongs in that project's own `CLAUDE.md`, not as configuration in a forge-owned file, and the forge need not carry a generic knob for one project's convention.

**Date:** 2026-11-22

### Don't make the process map extensible from its YAML (issue "process_map.py: let a project extend layers, completeness globs and the graph image from process-map.yaml")

**Considered:** letting a project extend the process map's layers, completeness globs and graph image from `process-map.yaml`.

**Declined because:** the owner closed it as not planned. It is extensibility for one project's needs, for which a wrapper or fork is workable; it is a feature request, not a forge defect.

**Date:** 2026-11-22

### Close a back-port ticket whose gaps the shipped checks already cover (issue "Back-port: review-gate and guard gaps from a post-merge review run")

**Considered:** a downstream post-merge review's findings, offered for back-porting: a review-tier claim beside a Sonnet-class model and one reviewer recorded for several axes, a light gate claimed for a principles-document change, and partial-version specs passing an exact-version pin check.

**Declined because:** the owner asked to verify then close it, and the verification found each already handled: the tier and shared-performer checks cover the first, the disqualifying-path list already holds the principles document, and the shipped pin guard has no exact-version rule for the third (each project writes its own); the one related generic gap, a download piped into an interpreter, was filed and built separately. The remaining items were downstream-only.

**Date:** 2026-11-22

### Don't make the light-gate path check read a renamed file's old path (issue "Review-gate path check ignores a renamed file's old path")

**Considered:** having the review gate's light-gate path check also read a renamed file's old path, so renaming a disqualifying file to a non-disqualified path could not pass as light-gate eligible.

**Declined because:** the owner closed it as won't fix, saying it "was overly cautious and is something an owner should catch other ways (not the responsibility of the forge)".

**Date:** 2026-11-29

### Qualify the remaining `origin/main` trust reads (issue "Read main through the qualified remote-tracking ref in the remaining origin/main trust reads")

**Considered:** three reads of `main` still go through the short name `origin/main`, which a local branch, tag or replace ref can shadow: the merge-base lookup in `check_forge_overrides_log.py`, the baseline-growth check's `git show` in `check_coverage_baseline.py`, and the `implement-with-merge` step that pipes `check_review_gate_premerge.sh` from `origin/main`. The finding proposed qualifying each as `refs/remotes/origin/main`, with a shadow test per read, the same change the premerge script itself already received.

**Declined because:** the owner accepted the shadowing risk under the existing framing that these gates are a barrier for unthinking agents, not malicious ones: two of the three reads fail soft or are advisory (the coverage growth check skips when the ref is unreachable). No code change.

**Date:** 2026-11-30

### Ship stage-0 guidance, not an npm manifest check (issue "Back-port: pin check reads every package.json and its overrides")

**Considered:** back-porting a downstream fix by shipping a generic npm manifest check in the template, one that reads every `package.json` and its `overrides`.

**Declined because:** the shipped `check_pins.py` is stack-neutral and has only the pipe-to-interpreter check; stage 0 writes each project's manifest checks, so the downstream gap was in that project's own code. The owner chose guidance only: the pinned-dependencies rule and the `check_pins.py` docstring now say a project's manifest check reads every manifest and every `overrides`-style pin map.

**Date:** 2026-11-30

### Don't add a stronger fix for the recurring unstripped harness attribution block (issue "Repeat offender class recurs: merged PR bodies (...) still carry the unstripped harness attribution/identity block")

**Considered:** closing the recurring leak of the harness attribution block (the owner's first name and a private project-thread link) in merged PR bodies and squash messages with a stronger control: a self-review checklist item, a scan of the live PR body in `scripts/check-merge-text.sh`, or both.

**Declined because:** the owner closed it as won't fix ("close as won't fix", 2026-12-05) and gave no further reason. The recorded basis is that the class was already an accepted risk under the threat model's T6 row (section 10), the leak is contained while this repository is private, and no public snapshot carries PR text.

**Date:** 2026-12-05

### Keep a scope-boundary accepted risk out of Known issues: no server-side protection for main or release tags (issue "No server-side protection for main or release tags")

**Considered:** keeping this accepted risk as an open `deferred-accepted-risk` ticket, listed in every release's Known issues.

**Declined because:** the owner graded it a scope boundary, not a revisitable risk (2026-12-01): "The two i wanted taken out, (ADR-0013) and [this issue] need to fall into the low grade." and "I can't protect the main branch without paying a chunk of cash to github, which i don't want to do." and "consumers don't need to see that noise." Its ticket closes `not_planned`, its accepted-risks row in the threat model carries the Tracking `Scope boundary`, and the decision lives here.

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: the coordinator-core reload proof's sha is self-reported (issue "needs-decision: the coordinator-core reload proof's origin/main sha is self-reported, not verified")

**Considered:** keeping this accepted risk as an open `deferred-accepted-risk` ticket, listed in every release's Known issues.

**Declined because:** the owner graded it a scope boundary (2026-12-01): "the reload proof design is as good as it is going to get. I will not be revisiting that design. And consumers don't need to see that noise." The same grade covers the mid-file check-word residual recorded in the coordinator-core ADR. Its ticket closes `not_planned`, its accepted-risks row carries the Tracking `Scope boundary`, and the decision lives here.

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: the overrides-log change rule runs only at merge (issue "Mechanical guard: edits to forge-owned files must be logged in docs/forge-overrides.md")

**Considered:** keeping this accepted risk (post-merge, only the overrides-log state rule runs, so a merge that skips the pre-merge command can land a repeat edit to an already-logged file without updating its entry) as a revisitable risk with an open `deferred-accepted-risk` ticket, listed in every release's Known issues.

**Declined because:** the owner graded every accepted risk on the grading list with no open accepted-risk ticket a scope boundary (2026-12-06): "if those 10 rows don't have open accepted risk tickets, then they need to be treated as risks that are accepted as scope boundary, not reportable as known issues." Its source issue is closed and no open ticket tracks this row, so its accepted-risks row in the threat model carries the Tracking `Scope boundary` and the decision lives here (issue "Decide: grade the remaining threat-model accepted risks (revisitable or scope boundary)").

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: the merge-time scan's unenforced head pin and self-scan (issue "Merge-time scan residual gaps: unenforced head pin, self-scan from the PR's own branch, token in argv, encoding blind spots")

**Considered:** keeping these two accepted risks (nothing enforces the head pin the merge-time scan prints, and a merge run from the PR's own branch scans with that branch's own scripts) as revisitable risks with an open `deferred-accepted-risk` ticket, listed in every release's Known issues.

**Declined because:** the owner graded every accepted risk on the grading list with no open accepted-risk ticket a scope boundary (2026-12-06): "if those 10 rows don't have open accepted risk tickets, then they need to be treated as risks that are accepted as scope boundary, not reportable as known issues." Their source issue is closed and no open ticket tracks them, so both accepted-risks rows in the threat model carry the Tracking `Scope boundary` and the decision lives here, beside "Leave the merge pin and the merge-time self-scan unfixed" above (issue "Decide: grade the remaining threat-model accepted risks (revisitable or scope boundary)").

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: the unstripped harness attribution block (issue "Repeat offender class recurs: merged PR bodies (...) still carry the unstripped harness attribution/identity block")

**Considered:** keeping this accepted risk (a merged PR body keeps the harness-injected attribution block when the merger doesn't strip it) as a revisitable risk with an open `deferred-accepted-risk` ticket, listed in every release's Known issues.

**Declined because:** the owner graded every accepted risk on the grading list with no open accepted-risk ticket a scope boundary (2026-12-06): "if those 10 rows don't have open accepted risk tickets, then they need to be treated as risks that are accepted as scope boundary, not reportable as known issues." Its issue is closed won't fix, so its accepted-risks row in the threat model carries the Tracking `Scope boundary` and the grade lives here, beside "Don't add a stronger fix for the recurring unstripped harness attribution block" above (issue "Decide: grade the remaining threat-model accepted risks (revisitable or scope boundary)").

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: the forge rules load canary's words can be grepped (issue "Detect forge rule files failing to load: tested canary words plus a safety net in the CLAUDE.md and AGENTS.md seeds")

**Considered:** keeping this accepted risk (the load canary's two words sit on fixed label lines, so an agent can grep them without the rules having loaded) as a revisitable risk with an open `deferred-accepted-risk` ticket, listed in every release's Known issues, as the owner's earlier words "safe enough until fixed properly" (2026-12-05) suggested.

**Declined because:** the owner graded every accepted risk on the grading list with no open accepted-risk ticket a scope boundary (2026-12-06), with that earlier reading put to them on the grading issue: "if those 10 rows don't have open accepted risk tickets, then they need to be treated as risks that are accepted as scope boundary, not reportable as known issues." Its source issue is closed and no open ticket tracks this row, so its accepted-risks row in the threat model carries the Tracking `Scope boundary` and the decision lives here (issue "Decide: grade the remaining threat-model accepted risks (revisitable or scope boundary)").

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: the publish path's four residual risks (issue "Publish TheForge as a fresh repository with no history")

**Considered:** keeping four accepted risks of the publish path (staging history naming consuming projects and the owner, public files naming the staging repository, a scan that matches only listed denylist terms, and unscanned pull requests and issues on the public repository) as revisitable risks with an open `deferred-accepted-risk` ticket, listed in every release's Known issues.

**Declined because:** the owner graded every accepted risk on the grading list with no open accepted-risk ticket a scope boundary (2026-12-06): "if those 10 rows don't have open accepted risk tickets, then they need to be treated as risks that are accepted as scope boundary, not reportable as known issues." Their source issue is closed and no open ticket tracks them, so all four accepted-risks rows in the threat model carry the Tracking `Scope boundary` and the decision lives here (issue "Decide: grade the remaining threat-model accepted risks (revisitable or scope boundary)").

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: the review-gate path check ignores a renamed file's old path (issue "Review-gate path check ignores a renamed file's old path")

**Considered:** keeping this accepted risk (a PR renaming a disqualifying doc to an unprotected path is graded light-gate eligible) as a revisitable risk with an open `deferred-accepted-risk` ticket, listed in every release's Known issues.

**Declined because:** the owner graded every accepted risk on the grading list with no open accepted-risk ticket a scope boundary (2026-12-06): "if those 10 rows don't have open accepted risk tickets, then they need to be treated as risks that are accepted as scope boundary, not reportable as known issues." Its issue is closed won't fix, so its accepted-risks row in the threat model carries the Tracking `Scope boundary` and the grade lives here, beside "Leave a renamed disqualifying file's old path ungraded by the review gate" and "Don't make the light-gate path check read a renamed file's old path" above, which declined the fix (issue "Decide: grade the remaining threat-model accepted risks (revisitable or scope boundary)").

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: a donation can be refused for a file-mode difference (issue "Donated-file checks: symlink and file-mode strictness")

**Considered:** keeping this accepted risk (a donation from a companion that does not track the exec bit can be refused at merge for a file-mode difference) as a revisitable risk with an open `deferred-accepted-risk` ticket, listed in every release's Known issues.

**Declined because:** the owner graded every accepted risk on the grading list with no open accepted-risk ticket a scope boundary (2026-12-06): "if those 10 rows don't have open accepted risk tickets, then they need to be treated as risks that are accepted as scope boundary, not reportable as known issues." Its source issue is closed and no open ticket tracks this row, so its accepted-risks row in the threat model carries the Tracking `Scope boundary` and the decision lives here (issue "Decide: grade the remaining threat-model accepted risks (revisitable or scope boundary)").

**Date:** 2026-12-06

### Don't build a boot-log audit of the coordinator-core reload sha (issue "Idea: a boot-log + periodic audit to catch an invented or stale coordinator-core reload sha")

**Considered:** a durable boot log the coordinator appends to on every reload, which Main Health or the queue sweep would check periodically for a sha that does not exist in `origin/main`'s history or is impossibly old for its timestamp. The idea was parked as the revisit trigger for the self-reported reload-proof sha risk, to be built if the freshness fix proved too weak.

**Declined because:** the owner graded that risk a scope boundary (2026-12-01): "the reload proof design is as good as it is going to get. I will not be revisiting that design." With no revisit, the idea's trigger is gone, and the owner chose to close it (2026-12-06, on the decision ticket named below). Its issue is closed not planned (issue "Decide: grade the remaining threat-model accepted risks (revisitable or scope boundary)").

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: nothing checks the reach of a companion's primary read token (issue "needs-decision: nothing checks the reach of a companion's PRIMARY_READ_TOKEN")

**Considered:** a mechanical check of a companion's `PRIMARY_READ_TOKEN` reach, either a probe step inside `review-gate-check.yml` or a setup-time check outside the workflow, or keeping the accepted risk as a revisitable one with an open `deferred-accepted-risk` ticket, listed in every release's Known issues.

**Declined because:** the owner chose "Accept risk, document it" on a decision card (2026-12-06): no mechanical check, and the setup text is to say the token's scope is the only limit and that it must be a read-only token for the primary alone. An in-workflow probe is bypassable by anyone who can push a branch, since they run their own edited workflow. The owner then graded it a scope boundary, choosing "Scope boundary" on a second decision card the same day ("Grade the unchecked PRIMARY_READ_TOKEN reach risk a scope boundary or revisitable?"), so it has no open accepted-risk ticket and is never a known issue. Its accepted-risks row in the threat model carries the Tracking `Scope boundary`; the issue is closed not planned, and the setup text is tracked on issue "Companion setup text: say PRIMARY_READ_TOKEN's scope is its only limit".

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: the merge gates trust the local `origin/main` ref (issue "Grade four ungraded threat-model accepted-risk rows")

**Considered:** keeping three accepted risks as revisitable, each with an open `deferred-accepted-risk` ticket and listed in every release's Known issues: the pre-merge gate grading against a possibly stale local `origin/main` when its fetch fails; the worktree gate and `check_review_gate_premerge.sh` trusting a local `refs/remotes/origin/main` that ordinary git commands can rewrite; and three reads of `main` through the short name `origin/main`, which a local branch, tag or replace ref can shadow.

**Declined because:** the owner graded the four accepted-risk rows that cited only a closed issue scope boundaries, choosing "All four scope boundary" on a decision card (2026-12-06; question: "Decide the grade for the four ungraded accepted-risk rows"), whose option read: "Each row gets a decisions-log entry (if missing) and Tracking reads Scope boundary; none in Known issues." All three rest on the same framing, that these gates are a barrier for careless agents, not malicious ones, and their source issues are closed, so their accepted-risks rows in the threat model carry the Tracking `Scope boundary` and the grade lives here.

**Date:** 2026-12-06

### Keep a scope-boundary accepted risk out of Known issues: consumers' copies of the coordinator core are not lock-checked (issue "Grade four ungraded threat-model accepted-risk rows")

**Considered:** keeping as a revisitable accepted risk, with an open `deferred-accepted-risk` ticket and a Known issues entry in every release, that a consuming project's copy of the coordinator core keeps the `shape`, `rotated`, `drift` and `notes` checks but not the lock check, since the lock hashes TheForge's `template/` sources and is not shipped.

**Declined because:** the owner graded the four accepted-risk rows that cited only a closed issue scope boundaries, choosing "All four scope boundary" on a decision card (2026-12-06; question: "Decide the grade for the four ungraded accepted-risk rows"), whose option read: "Each row gets a decisions-log entry (if missing) and Tracking reads Scope boundary; none in Known issues." The owner had already accepted it as a design choice, and its source issue is closed, so its accepted-risks row in the threat model carries the Tracking `Scope boundary` and the grade lives here.

**Date:** 2026-12-06

### Don't add a full-match filler check to `field_is_real` (issue "Back-port: check_review_gate's field_is_real accepts filler such as TBD, none or a lone dash")

**Considered:** back-porting a downstream project's fix for `check_review_gate.py`'s `field_is_real`, which rejects an empty field, an unfilled `<...>` placeholder and `n/a` but still reads filler such as `TBD`, `-`, `none`, `ok` or `done` as a real recorded entry. The back-port would add a full-match filler pattern after the strict placeholder check, with a guard test covering punctuation-only entries and one-word filler.

**Declined because:** the owner chose to drop the filler check (project thread, 2026-12-12): "Yes, drop the filler check. Including close of [this ticket] as won't-fix, with the reason you gave clearly recorded." The downstream project no longer needs its own filler check, because the Forge's review-gate checker already rejects filler through other checks (such as the clean-context performer shape), and keeping it would mean keeping a change in a Forge-owned file for no remaining gap.

**Date:** 2026-12-12

### Keep a scope-boundary accepted risk out of Known issues: the merge-time guard_rules run can read credential files by path (issue "guard_rules pre-merge run: PR-head code can still read credential files by absolute path")

**Considered:** keeping as a revisitable accepted risk, with an open `deferred-accepted-risk` ticket and a Known issues entry in every release, that the merge-time `guard_rules.py` run still executes PR-head code as the merger's OS user under `sandbox_env`'s allow-list environment, so it can read a credential file by absolute path (such as `gh`'s `hosts.yml` or a git credential store under the real home directory) or reach the network by other means, since the scrub removes the ambient credential, not filesystem or network access.

**Declined because:** the owner chose "B: Accept the risk" on a decision card (2026-12-13, recorded on the issue), then graded that acceptance a scope boundary on a further decision card the same day: the PR authors are this project's own agents, the Standards and Spec sub-agents have read the diff before this step, and an OS-level sandbox (`bwrap`, `unshare`) is out of proportion for a root-only helper and not portable across harnesses. The risk's threat-model row (T44a) carries the Tracking `Scope boundary` and the grade lives here.

**Date:** 2026-12-13

### Keep a scope-boundary accepted risk out of Known issues: the Security docs field can misstate a threat-model row (issue "Add a Security docs field that names the threat-model rows a PR matches")

**Considered:** keeping as a revisitable accepted risk, with an open `deferred-accepted-risk` ticket and a Known issues entry in every release, that the `Security docs:` field is graded by its shape and a detector, not a judge, so a false `still true`, `citation correction` or `design-exit` claim in the right shape passes and the matcher misses some rows (plain-word or non-path hyphenated names, and an edit inside a cited function that leaves its name off every changed line of an unnamed file).

**Declined because:** the owner chose "Accept as scope boundary" on a decision card (2026-12-14, recorded on the issue) in answer to "How do you grade threat-model risk T41d (Security docs line can misstate rows)?". The answer was a card press with no typed words, so this entry cites the card as the record. Whether a claim in the field is true stays with the Spec axis and the post-merge security axis. The risk's threat-model row (T41d) carries the Tracking `Scope boundary` and the grade lives here.

**Date:** 2026-12-14

### Keep the clean-context Standards and Spec reviewers on small PRs (issue "Record the declined proposal to drop clean-context reviewers for small PRs")

**Considered:** dropping the clean-context Standards and Spec reviewers for tests-only or one-row docs changes, to cut the time a build pays per PR, as one of the proposals pooled from three build threads' time-sink reports.

**Declined because:** the owner chose to keep the reviewers (project thread, 2026-12-14): "right, we keep the reviewers." Build threads on two repositories reported that these reviewers caught real Must findings, and on one of them they cost only 20 seconds to 2 minutes per PR. Most of the overhead those PRs pay comes from PR-body and hook failures found late, which separate speed-up tickets address.

**Date:** 2026-12-14

### Keep a scope-boundary accepted risk out of Known issues: a sampled Standards review rests on the builder's record for the unsampled rules (issue "Grade three threat-model accepted risks (revisitable or scope boundary)")

**Considered:** keeping as a revisitable accepted risk, with an open `deferred-accepted-risk` ticket and a Known issues entry in every release, that the Standards reviewer re-neuters only a sample of the builder's `Rule list (before fix):`, so the unsampled entries rest on the builder's record.

**Declined because:** the owner accepted the risk when the sampling was built ("I accept that risk. Let main health catch that.") and chose "Scope boundary" on decision card cmsg_01P1vAHRwzYHHs9QzS7roJMrHo7MexnYJVHzJeSfr9jLDB (Q16), 2026-12-26 (recorded on the grading issue). Every `manual` or `(added after fix)` entry is always in the sample, and the guard-script PR's merge-time `guard_rules.py` run and the post-merge review remain the independent nets. The risk's threat-model row (T41c) carries the Tracking `Scope boundary` and the grade lives here.

**Date:** 2026-12-26

### Keep a scope-boundary accepted risk out of Known issues: the guard-test pass cache can hold a planted record (issue "Grade three threat-model accepted risks (revisitable or scope boundary)")

**Considered:** keeping as a revisitable accepted risk, with an open `deferred-accepted-risk` ticket and a Known issues entry in every release, that code a guard-test hook runs can plant an unsigned pass record under `<git common dir>/guard-tests-pass-cache`, for the current tree or a later one it predicts, so a later commit-hook or ref-range run reports those tests passed without running them.

**Declined because:** the owner accepted the exposure, the same one already accepted for the merge-time `guard_rules.py` baseline cache ("Do the second half of D as well.", 2026-12-25 20:50Z), and chose "Scope boundary" on decision card cmsg_01P1vAHRwzYHHs9QzS7roJMrTw6fd4kiBSC1HtVJbhi4ub (Q17), 2026-12-26 (recorded on the grading issue). It needs code written on purpose to plant false records, the hook is not the merge gate, and the full-suite runs behind it never read the cache. The risk's threat-model row (T56a) carries the Tracking `Scope boundary` and the grade lives here.

**Date:** 2026-12-26

### Close the queue-sweep 11(a) merged-PRs-without-a-pending-note back-port as obsolete (issue "Back-port: queue-sweep 11(a) lists merged PRs that have no pending-review note")

**Considered:** extending `queue-sweep` check 11(a) to keep the merged-since-cutoff search's PR numbers and flag any PR merged more than an hour ago that is in no pending-review marker and no `covered` list, as a downstream project had done, so a merging agent that skipped the pending note would still show.

**Declined because:** the owner chose "Close as obsolete" on decision card cmsg_01P1vAHRwzYHHs9QzS7roJMr9E2Bcb3Qje4K2wpANsYLMN (Q39), 2026-12-27 (recorded on the issue). Pending notes were retired (ADR-0017; `.forge/post-merge-review.md`: no agent posts a note when a PR merges), and check 11(a) now reads the review window from `scripts/markers.py window`, so the described gap cannot arise.

**Date:** 2026-12-27

### Keep a scope-boundary accepted risk out of Known issues: nothing checks the reach of the token `donate.py` pushes and merges with (issue "Decide: donate.py token reach is advised but not checked (T49 residual)")

**Considered:** a check in `donate.py` of the reach of the `GITHUB_TOKEN` it pushes and merges with, like `bootstrap.py`'s `check_token`, so a token broader than the companion repositories would be caught before a bug or tampered copy of the script could write elsewhere with it.

**Declined because:** the owner chose "Accept, scope boundary" on decision card cmsg_01P1vAHRwzYHHs9QzS7roJMr8YV9RYeHkcrQDuasFyCTRj (Q44), 2026-12-28 (recorded on the issue). The control is the shipped setup text, which tells the owner to use a fine-grained token limited to the companion repositories and says nothing checks its reach. As a scope boundary it has no open accepted-risk ticket and is never a known issue. The risk's threat-model row (T49) carries the Tracking `Scope boundary` and the grade lives here.

**Date:** 2026-12-28

### Shelve coverage-based test selection for `guard_rules.py`, and the coverage-map residuals that came with it (issues "Select tests per guard rule from measured coverage" and "Coverage collector in guard_rules.py runs beside PR-head code and its map can be forged")

**Considered:** selecting the tests for each guard rule from a measured per-test coverage map, instead of by class name, so a neutered rule runs only the one or two tests that execute its line. The same design carried a reverse direction (re-mutating guard lines a changed test covers) behind a mechanical gate and a design-tier gate, and a rule for confirming a narrowed green at module scope. The build on its branch and a child-reporting prototype both measured no speed gain: nearly every guard test runs the tool in a child process, so measured coverage selects almost the whole module (5 rules took 1,203 s with child reporting and 1,192 s without). The accepted-risk follow-up (the coverage collector runs beside PR-head code, so its map can be forged) arose only from that build.

**Declined because:** the owner chose "Agreed" on 2026-12-28 to shelve it, and its measured benefit is nil. With nothing built on `main`, the forged-map residuals no longer arise, so that ticket closes with it. Both tickets close as not planned in the PR that adds this entry. Both tickets close as not planned in the PR that adds this entry. The declared-traceability idea (a test tag naming the check it guards, used only to find a red sooner, never to decide a green) is filed as its own ticket (the entry below). The policy-directed mutation question settled under the same ticket stands: mechanical mutation of every decision on changed lines is kept over a builder-picked handful, because mechanical mutation does not rest on the builder's judgement of what matters and also finds conditions no test needs (untested edge cases or dead code), and the sampled Standards review stays the judgement layer. The dirty-tree draft-run scope was split out earlier and is not part of this decision. The branch `claude/project-thread-uvgehq` stays for reference.

**Date:** 2026-12-28

### Drop declared test tags and a function-keyed hint store for `guard_rules.py` (issue "Select guard-rule tests from declared traceability tags in tests")

**Considered:** having each guard test declare in a docstring or comment the function it guards, so `guard_rules.py` tries those tests first and finds a red sooner, with a full-module run still deciding every green. A looser variant keyed the replay hints by (file, enclosing function) so an edit to a function would not discard them. The measurement covered 162 red rules across six guard scripts. Existing name-based selection already finds the red test's class for 33% of rules; declared tags would reach about 71% and the function-keyed hints about 73%, but most gate time sits in a few slow tests (one neutered regex alone took tens of seconds inside a 0.2 s module), and fast modules save a second or two per rule on a miss. The best case saves about 15% of one slow script's cold run.

**Declined because:** the owner chose "Drop both" on decision card cmsg_01P1vAHRwzYHHs9QzS7roJMrAfM9AGBXrPTipQbszCL5wc (Q47), 2026-12-28 (recorded on the issue). The gain is small and neither the tag convention, its lint and `tdd` change nor the hint-store change is worth building for it. The coverage collector and parallel neutering tickets are untouched. The ticket closes as not planned in the PR that adds this entry.

**Date:** 2026-12-28

### Keep a scope-boundary accepted risk out of Known issues: the owner-waiver check does not read who chose a quoted option (issue "Decide whether the owner-waiver check must read who chose and a list of options")

**Considered:** making `markers.py`'s `is_waiver` read who chose a quoted waiver option and whether it was one of several listed, so a trusted comment that only quotes a waiver option, or lists it beside others, would not clear a Must or un-parked Should finding (the T33b residual). The owner had already accepted the heuristic as it stands; the open question was whether that accepted risk is revisitable or a permanent limit.

**Declined because:** the owner chose "Scope boundary" on decision card cmsg_01P1vAHRwzYHHs9QzS7roJMrPoWRNJQgPDYCKBWABkXev9 (Q61), 2026-12-28 (recorded on issue "Owner to grade the accepted is_waiver heuristic: revisitable or scope boundary"); the option read: "Permanent limit: no ticket, never listed in release known issues; recorded in the decisions log." The check keeps the same trust model as a `post-merge-fix` comment: a trusted author's comment is believed. As a scope boundary it has no open accepted-risk ticket and is never a known issue. The risk's threat-model row (T33b) carries the Tracking `Scope boundary` and the grade lives here.

**Date:** 2026-12-28
