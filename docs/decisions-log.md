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
