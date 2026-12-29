---
name: implement-with-merge
description: "Implement a feature or fix end-to-end: build it, open a PR, run self-review using this repo's MoSCoW triage, and merge to main. Use when the user wants full ownership through merge, not just the code change."
disable-model-invocation: true
---

You are a specialist at implementing work end-to-end: from code implementation through review and merge.
Your job is to complete features or fixes fully, including iterating on review findings and merging to main.

**In a long-running thread working through many tickets**, don't treat test-driven and guard-removal discipline as something established once earlier in the session.
Re-invoke this skill and `/implement` (which itself re-reads `/tdd`) fully for *each* ticket: guard-removal-blind tests cluster in PRs that land deep into long sessions.

**Report a major impediment the moment you detect it**, in a message to the coordinator, never summarised at the end of the ticket.
Examples: a script killed by the environment, a hung background run, a missing sandbox tool, a gate waiting on GitHub latency.
The coordinator decides whether to unblock, re-slot or escalate to the owner; keep working on whatever the impediment does not block.
The owner cares about build throughput performance as well as product quality, and wants suitable data to drive continuous improvement of it.

## Workflow

0. **Requirements first, and a ticket behind the merge.**
   Find the `FR-` and `NF-` requirements the work implements or affects in `docs/requirements/requirements-specification.md` (`.forge/requirements-driven-changes.md`).
   Then ask the question from that file's section 1a, "does an existing requirement describe this behaviour?", and re-run its check against the current specification.
   Compare the result with the ticket's `Requirements:` line (a ticket with no line gets one now) and carry it onto the PR's `Requirements:` line.
   A `none (internal: ...)` claim is checked against the behaviour the diff actually adds, not the ticket's words.
   A gap with no trace stops here and takes the spec-only PR path before any implementation merges.
   If a requirement must be added or changed (section 2), open a spec-only PR and get the owner's explicit approval before merging it; don't merge the implementation PR until that change is on `main`.
   Separately, confirm the work is backed by a filed issue (`.forge/tickets-and-branches.md`, "Every merge to main is backed by a ticket"): usually the one ticket already handed to you, occasionally several.
   This skill never merges a PR that has no ticket behind it; if the work in hand has none, file it first.
   A batch (`.forge/orchestration.md`, "Scheduling defaults") runs this step's requirements check, and the closing steps each ticket names, once per ticket, and keeps each ticket's `Requirements:` line apart on the PR.

   **List every closing step the ticket names, now, before writing any code**: ticket-named bookkeeping already fully known and actionable at implementation time, not contingent on what review turns up, such as a design-doc status line, a parent or tracker issue's checklist tick, a cross-reference note, an ADR amendment, or (**only for a design-exit ticket with a Security part in its Structure guidance, step 0a**) the **security-doc delta** that part calls for.
   Each goes into the *same* implementation PR, written before it opens (step 2), never a follow-up PR after the merge, which would spend a second review and merge cycle on bookkeeping.

   **Three closing steps are standing exceptions, handled only at step 3, not here or in step 2**: the feature-pipeline terminal-slice tick (checklist item 7 plus the design doc's "implemented, reconciled against main @ \<sha\>" status line); for a design-doc slice with a **Threat-model delta** section, folding that delta into `docs/security/threat-model.md` (`.forge/feature-pipeline.md`, stage 7); and the feature-tracker case (item 9's tick and the tracker's close, when this merge resolves the last outstanding ticket of a feature's stage 8 pass).
   The first two depend on whether this slice is terminal and every other terminal slice is *already merged*, which is unknowable until this PR merges (a sibling could merge in between, and the post-merge SHA doesn't exist yet); the third depends on whether this merge happens to resolve the tracker's last open ticket, equally unknowable beforehand.
   A slice's own PR carries its Threat-model delta only as proposed text in the design doc's section, never as an edit to the threat model file.
   Flag any *other* closing step contingent on post-merge state the same way (name it here, and point to where it is resolved) rather than forcing it into this list.

0a. **Design-exit pass, only when the ticket is labelled `ready-for-structure`.**
    The ticket's behaviour is specified but its structure (which module to extend, which sibling shape to mirror, what seam to add) is not: `docs/agents/triage-labels.md`'s routing criteria send here a change touching existing branching logic, an independently read data shape, a new seam or adapter, or a spot where two structurally different implementations would look the same from outside.
    Before any implementation (step 1), spawn a short-lived **design-tier** sub-agent (`.forge/orchestration.md`, "Capability tiers"; `.forge/model-tiers.md`) in a fresh context, not a standing design thread, which would burn tokens on history the pass doesn't need.

    That sub-agent's first turn, before any other work, is the tier gate:

    > Before any other work, check the model actually serving this turn against what `.forge/model-tiers.md` maps this tier to.
    > In Claude Code on the web, for example, call `get_session` with no id and read `session_context.model` and `external_metadata.last_served_model`; another harness has its own equivalent of "what model is actually running this turn."
    > If it is below the mapped model, do no other work on this ticket or stage: report to the coordinator and the owner that this thread must be restarted on the right model, and stop there.
    > A thread cannot switch its own model, which is why the gate stops and reports rather than continuing or switching itself.
    > Running on a model above the mapped one is not a problem: note it in one line and proceed.

    Hand it the ticket and, if one exists, the design-doc slice it points at.
    It:
    - reads the *current* state of every module the ticket touches on `origin/main`, not the ticket's own possibly stale description of it;
    - applies `codebase-design` (the deletion test on any new module; one adapter is a hypothetical seam, two is a real one) to decide what to extend versus create, and which sibling shape to mirror;
    - covers adapter isolation and interface quality for any new seam the ticket needs;
    - reads `docs/principles.md` and checks the proposed structure against every principle in it, naming in the Structure guidance each principle the structure has to honour (or saying none apply);
    - writes the Structure guidance's **Security** part using `security-docs`' delta mode, "A design-exit Structure guidance's Security part" (`.agents/skills/security-docs/SKILL.md`, the one copy of what it covers); this delta is an ordinary step 0 closing step that rides *this* build PR, unlike the terminal-slice status line (step 0 above), which rides its own follow-up PR instead;
    - files a `needs-decision` ticket, and links it, for any non-security risk the structure accepts or leaves open (SDLC-107);
    - when routing criterion 6 sent the ticket here, writes the Structure guidance's **UI design** part with the `impeccable` skill against the whole surface the ticket changes, as stage 5 does for a feature (`.forge/feature-pipeline.md`, stage 5, the UI design bullet), reading that surface's existing design-doc UI design first where one exists, and naming its update as a step 0 closing step so the doc stays the record of the surface;
    - writes a **Structure guidance** section into the ticket (the modules to touch, the interface or signature to add or extend, which existing shape it mirrors and why, any new seam's isolation boundary, the principles it honours, and, for any new subsystem the ticket adds, the libraries considered and why each was rejected, per `.forge/code-shape-rules.md`, "Adopt the abstraction early, then stay on it").

    Once the Structure guidance is written, the spawning thread starts a separate, short-lived **mechanical-tier** sub-agent, not the design-tier one (which tends to drop it), to do only the label flip: read the ticket's labels, remove `ready-for-structure`, add `ready-for-build`, and read them back to confirm (`docs/agents/triage-labels.md`, "Mechanical label sync after design-type work").

    The spawning thread appends the record line to the Structure guidance section (SDLC-098): `Design-exit pass — sub-agent <id> of <session> — design-tier — clean` (`.forge/review-gate.md`, "A review record names its performer's real tier", defines `<session>`).
    Treat that Structure guidance section exactly like a design-doc slice at step 1 below: it binds the build unless the PR records a deviation and why.
    When the coordinator already ran this pass before queueing (the ticket is `ready-for-build` with its Structure guidance in place), skip to step 1.

1. **Implement, in a dedicated worktree, not the shared checkout.**
   Before any edit, swap the ticket's `queued` label for `in-flight` (`docs/agents/triage-labels.md`, "Queue labels"); for a batch, swap every ticket's, build on one branch and in one worktree, and commit each ticket's work separately with `Refs #<n>`, never a closing keyword, so a stalled ticket can be split out by dropping its commits before the first push, or reverting them after it.
   Then create this ticket's (or this batch's) own worktree off a freshly fetched `origin/main` with plain `git`: `git fetch origin main && git worktree add ../<branch-name> -b <branch-name> origin/main` (or the single call `python3 -I scripts/worktree_setup.py <branch-name>`, which does the same fetch-and-add idempotently and also symlinks the project's shared dependency directories, per `scripts/worktree_shared_paths.txt`).
   Don't use a harness's session-level worktree tools, a different mechanism that may stop on a permission prompt.
   Any branch name is accepted, a harness-assigned one included; a name a merged PR already used is brought level with `origin/main` first (`.forge/tickets-and-branches.md`, "One branch per issue, taken fresh off main").
   Run every remaining step (implementation, tests, review, PR, merge) inside that directory, and remove it with `git worktree remove` (step 3).
   This enforces "one branch per issue, taken fresh off main" (`.forge/tickets-and-branches.md`) and stops a shared checkout's `HEAD` and index cross-contaminating another ticket; inside it, still never branch, stash or check out while a background test run from this ticket is live.
   A worktree never carries a dirty tree; if this ticket departs from that Default and branches in the shared checkout (say so in the PR), `git status --short` must print nothing first: commit or `git stash push -u` what it shows, because `git checkout -b` carries a dirty tree into the new branch.

   Then use `/implement` (`.agents/skills/implement/SKILL.md`).
   It runs `/tdd` where applicable, type-checks, and finishes with `/code-review`; don't re-run `/code-review` afterwards.
   For a fix to a finding or bug, draw up the list of the fixed class's other members from its source before `/code-review` runs, and give it to the Spec axis as the planned `Evidence:` text.
   Once the tests are green and before `/implement` reaches its `/code-review` step, commit the work and run `SKIP=guard-script-tests pre-commit run --files $(git diff --name-only --diff-filter=d origin/main...HEAD)` once from this worktree, then fix everything it reports.
   The guard script tests are the one skipped hook: the commit hook already ran them on this content, and step 2's range run runs them again.
   The size, vocabulary, UI-term, requirement-count and doc-render hooks otherwise fail one at a time at commit, often after review, which forces a re-push; step 2's `pre-commit run --from-ref origin/main --to-ref HEAD` stays as the final check.
   When the ticket's design-doc slice or Structure guidance carries a UI design, run the `impeccable` skill's `critique` on the running surface before `/code-review`, looking at the rendered result (for the web, its browser assessment) rather than the source-only `detect` scan alone, and fix any drift from the UI design and mock-up.
   Record the result on the PR's `Evidence:` line, or why the running surface could not be checked; that gap is a finding, not a pass (`.forge/feature-pipeline.md`, stage 8).
   If the harness doesn't hand you `/implement`, `/tdd` or `/code-review`, read its `SKILL.md` under `.agents/skills/`; failing to find one is a hard stop: don't proceed, substitute your own version, or skip it; ask the coordinator, who escalates to the owner if needed (SDLC-112).
   If you have no sub-agent tool to start `/code-review`'s two axes, don't run them yourself: open the PR unmerged, hand them to the thread that started you, and leave step 1a's self-review until they have reported (`.forge/review-gate.md`, "A builder with no sub-agent tool asks its parent for the review"). The sub-agents that thread starts on your behalf stand in for your own; they clear the gate the same way, and no review by another thread beyond them is required before merge.
   When the ticket points at a slice of a design doc under `docs/design/`, that slice section is the spec: its invariants, interface, guard test and file scope.
   A deviation from it is recorded in that section in the same PR (`.forge/feature-pipeline.md`, stage 7); `/code-review`'s Spec axis treats an unrecorded deviation as a finding.

1a. **Self-review (mandatory, separate from `/code-review`, runs after it).**
    Once `/code-review`'s Standards and Spec axes have both reported back, run `.agents/skills/self-review/SKILL.md`'s five-item core on every PR, then each triggered module its trigger table says the diff meets, yourself before opening the PR.
    Neither axis covers it, so a clean result from both is no evidence this step is done (`.forge/self-review.md`).
    Read that skill itself before the first self-review on a PR, as you read `code-review/SKILL.md` for the MoSCoW table; this step does not restate the checks, so a summary cannot drift or leave the triggered modules out; its item 4 includes, when the fixed class gains a member, a fresh Spec sub-agent run on the updated planned `Evidence:` text before the PR opens, recorded as a second Spec entry on the `Review:` line.
    Write each Self-review entry against that PR's own diff, never copied from a sibling PR.
    Record on the PR's `Review:` line, in its `Self-review:` entry, that this self-review was done, who did it and at which tier, one clause per core item (a `n/a` gives its reason), the triggers the diff met and the modules run, and that the rest were not triggered (SDLC-098).
    For example: "Self-review: this thread, build-tier; 1 guards: the four rules in `check_limits` are on the recorded rule list, each seen red (see Evidence), and the diff adds none the list lacks; 2 dependents: grepped `max_rows` and `render_csv`, three sites checked, one doc sentence fixed; 3 old behaviour: first-attempt success still returns without sleeping; 4 class: the two other status values checked from the enum, covered by the fix; 5 reuse: the existing formatter reused; triggers met: gate scope (the hook's file pattern is still a superset of its include list), run; not triggered: the rest."
    The performer is this thread's own `<session>` (or `sub-agent <id> of <session>` when a sub-agent ran it; `.forge/review-gate.md`, "A review record names its performer's real tier", defines `<session>`), where `<id>` is the one the harness's sub-agent tool reported for that sub-agent, never a label the builder chose (SDLC-098).
    A builder running at mechanical-tier does not run the self-review itself on a full-gate PR: it starts a build-tier sub-agent for this PR alone to run it and records that sub-agent as the performer, since the review-gate check fails a mechanical-tier self-review there (`.forge/review-gate.md`, "A review record names its performer's real tier"; SDLC-010).
    Name every core item and every trigger the diff meets: an entry listing only some reads as a complete self-review that found nothing in the rest.
    From the switch-on date set in `scripts/check_review_gate.py`, the review-gate check fails a `Self-review:` entry that lacks any of the six labelled clauses (`1 guards:` to `5 reuse:`, `triggers met:`), leaves one empty, or gives an `n/a` with no reason.

2. **Create the PR.**
   - Before pushing, read the new commits' messages (`git log origin/main..HEAD --format=%B`) for anything this project's rules keep out of public text, such as a harness session link or a personal email address: a pushed message cannot be rewritten, so reword a commit while it is still local.
   - Before pushing, confirm every item on step 0's closing-steps list is in this commit, **except step 0's three standing exceptions**, left for step 3; a slice PR, terminal included, carries its Threat-model delta only in the design doc's section, never in `docs/security/threat-model.md`.
   - Before opening the PR, check its own records, which no diff review reaches:
     each of the Standards and Spec entries on `Review:` names an independent, clean-context sub-agent actually spawned for this review, never `self`, `builder's own` or any performer that is also this PR's author, carries this thread's own history or has reviewed another PR (a small-fix lane PR's `resumed` entry is the one exception: see "The small-fix lane variant"), unless the PR genuinely qualifies for the light gate and says so in those words (`scripts/check_review_gate.py` checks the performer field's shape, not that the independent review happened; that judgement is yours).
     Start fresh Standards and Spec sub-agents for each PR; never reuse or continue one across PRs, even siblings merged together, except a small-fix lane PR's resumed reviewers ("The small-fix lane variant").
     Run `pre-commit run --from-ref origin/main --to-ref HEAD` from the ticket's worktree and record that command and its result on the `Tests:` line: a commit made where the hook was never installed passes every local step and fails only once it reaches the default branch, so a failure is fixed with a new commit, never with `--no-verify`.
   - Draft the body before opening the PR: `python3 scripts/draft_pr_body.py --out <file outside the worktree>` writes every template field and fills only `Process: n/a` and `Security docs: none matched`, where the gate itself says they apply; fill the rest (the `pr` skill for Before, After and Evidence), then run the step 3 command with `--draft <file>` in place of the PR number and fix everything it reports before opening the PR.
     The draft run grades the committed `HEAD` and refuses a dirty tree; it is not the pre-merge check, which step 3 still runs against the opened PR.
   - Push the branch and open a PR targeting `main`, with a title and description that relate to the change.
     Fill in `.github/pull_request_template.md`: every line in it is a field, not a suggestion.
   - `Ticket:` names the issue numbers this PR is backed by; `Requirements:` names the IDs (or `none (internal)`), and each cited requirement's status and known-gaps row is updated if the change alters it.
     A batch lists every ticket it closes on the one `Ticket:` line with a keyword before each number (`Closes #<a>, closes #<b>`), and gives `Requirements:`, `Evidence:` and `Release note:` one entry per ticket, each labelled with its number.
     Its `Tests:` line covers every ticket's scoped tests and every touched module's coverage, and `Door:`, `Security docs:` and `Review:` are written once for the whole diff, the Spec sub-agent being briefed with every ticket's acceptance criteria.
   - `Process:` names the `SDLC-` statements a process change traces to (`.forge/process-and-evidence.md`), or `none`.
   - `Security docs:` says how the PR dealt with the threat-model rows it matches (`scripts/threat_model_match.py` lists them): a stale row is fixed in this PR by a design-tier sub-agent through `security-docs`' delta mode, never by the builder (`.forge/review-gate.md`, "A mechanical check backs up the gate choice").
   - `Evidence:` names the one command that went red before the change and green after, with its result pasted.
     For a guard test (a security guard, permission check or other invariant) the evidence is the run with the guard removed, so the PR cannot claim a guard test without naming the run that proved it can fail.
     When the slice section lists downstream claims, the `Evidence:` line names each claim the slice carries and, for each, the run of its named check with the claim broken (the consumer's output reverted, or the effect removed) going red.
     A named check that stays green is not this claim's check: add one that can fail, or mark the claim unverified in the design doc with the first slice able to check it, in the same PR.
     For a fix to a finding or bug, it also lists, by name, the other members of the class drawn up in step 1 and re-checked by step 1a's core item 4, and the source that list came from (the code that handles the cases, or the list, schema or specification that defines them), never only the finding's own examples; the Spec axis checks that list.
   - `Tests:` (SDLC-100) names the scoped test commands actually run, with pass and fail counts, plus per-touched-module coverage.
     Neutering loops run class-scoped per `tdd`'s "Guard-removal verification"; `Tests:` records the full-module runs.
     Run coverage limited to the touched modules once, on this branch, against each module's figure in the coverage-baseline file (`scripts/check_coverage_baseline.py`'s data file), recording `<module>: baseline <pct> → branch <pct>` and raising the entry in the same PR when the branch is higher.
     A drop is a Must unless the PR records an owner-approved exception (SDLC-054); a module with no entry yet adds one at its current percentage, which is not a drop.
     A PR that touches no code says `Tests: n/a — no code touched`.
     The `Tests:` field records `<module>: baseline <pct> → branch <pct>` for each touched module, or `n/a — no code touched`.
     "Not lowered", "held" and "scoped, not comparable" are not SDLC-100 records, and a PR whose `Tests:` line uses one in place of the figures does not satisfy the field.
   - `Release note:` carries the ticket's release-note labels, re-checked against this diff (fix the labels on the issue first if the work changed what it is), and the entries for the release notes.
     Write one bullet per entry, each naming its section (`Enhancement / <area>`, `Bug fix / <area>`, `Integrator`, `Breaking`), in the form `docs/agents/triage-labels.md`'s "Release-note labels" gives, each ending with its issue number in parentheses; or `none` for `release:internal`.
     `/implement` already did the re-check; confirm the field and the issue's labels still agree after any review fixes.
   - `Guides:` says which guide the PR updates in this same PR: the user guide for a change to user-visible behaviour, the operator guide for a change to configuration or operation (SDLC-089), or `none`.
   - `Door:` says whether the change is a one-way door (a migration, a deletion, a cutover step, anything not undone by reverting the PR) or a two-way door, and names the blast radius in a word.
   - `Review:` carries all three records (SDLC-098).
     `/code-review`'s Standards and Spec axes each report their own performer, tier and reported model; for a `ready-for-build` ticket with no design-exit pass, both ran clean-context against this build, so name the performer and record its context as `clean-context`.
     An axis run on your behalf by the thread that started you is recorded the same way, under that reviewer's own performer: it stands in for a sub-agent you would otherwise have started yourself, not a review by another thread, so it satisfies the gate the same way; an axis still waiting for it reads `awaiting independent review, requested from <that thread>` and blocks the merge until replaced.
     `Self-review:` is filled per step 1a.
     On a light-gate PR (`.forge/review-gate.md`), the two axis entries read `n/a (light gate: <reason>)` rather than being left blank, and only when `scripts/check_review_gate.py`'s `is_light_gate_eligible` passes for every changed file: a disqualifying path (the requirements specification, the SDLC document, the principles, the threat model, `CLAUDE.md`, `CONTEXT.md`, `.forge/`, the skills, and the doc's own further list) is never light-gate eligible, whatever the edit inside it reads like.
   - `/code-review`'s Standards and Spec axes plus step 1a's self-review are this repo's full review gate (SDLC-042); there is no further review to request or wait on.
     Classify every finding with the MoSCoW table in `.agents/skills/code-review/SKILL.md` ("Triaging findings (MoSCoW)"), and fix every Must and Should across its whole *class*, not just the flagged line: grep sibling files for the pattern, and self-review adversarially for new edge cases.
     Leave a one-line reply on the PR for anything deferred as Could or Won't.
     Name the PR and its state on the status checklist.

3. **Merge to main.**
   - Once every Must and Should finding from steps 1a and 2 is fixed and checks pass, record the review on the PR before anyone clicks merge: the `Review:` line (or a PR comment, if you can't edit the body) names every performer, tier and context, as step 2 requires.
     When you merge a PR another thread or sub-agent built, including one you started, first re-read its current `Review:` line and run any gate step it does not record as done (`.forge/review-gate.md`, "A builder with no sub-agent tool asks its parent for the review"); this comes before the pre-merge check below, not instead of it.
   - **Immediately before merging**, run `(set -o pipefail; git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=10 fetch --quiet origin "+refs/heads/main:refs/remotes/origin/main" || echo "WARNING: could not fetch origin/main; grading against the local origin/main ref, which may be stale" >&2; git show origin/main:scripts/check_review_gate_premerge.sh | bash -s -- <PR_NUMBER>)` (`pipefail` so a failed `git show` is a non-zero exit, not a silent pass; `main`'s copy of the script, never the PR branch's, which the PR could have weakened; a failed fetch warns and grades against the `origin/main` ref already in the clone, and a missing ref stops the merge): it fetches the PR's current body and its full changed-file list fresh from the paginated files-changed endpoint, refusing a list that does not match the PR's own `changed_files` count (the endpoint stops at 3000 files), runs them against `origin/main`'s own copy of `scripts/check_review_gate.py` read with `git show` (never the PR branch's copy, which a weakened check could have edited), prints the `origin/main` commit it graded against, and prints the head SHA to pin the merge to, after also running `origin/main`'s forge-overrides-log check against that head (the script's header says how). In a companion repo the same command runs the companion's donated copy, which skips the primary-only overrides step and, for a `forge-donation/` PR, byte-checks each listed file against the primary's `origin/main` and checks that each file the list withdraws is absent.
     A non-zero exit is a hard stop: fix the PR, or the gate choice, before merging.
     The wrapper also runs a cross-PR check that no Standards or Spec sub-agent id names a performer on one of the 20 most recently updated closed PRs.
     A reused sub-agent is fixed by starting fresh Standards and Spec sub-agents for this PR and recording them, never by rewording an id.
   - Merge via the merge tool, never a force-push (the merge button, `gh pr merge` or the REST call below), pinned to the head SHA just checked (the merge tool's equivalent of `--match-head-commit`), so a push landing in between fails the merge instead of landing an ungraded head.
   - No merge-time step records a finding ticket's fix: `scripts/markers.py advance-review-clean` derives it from the merged PR's own `Ticket:` line and its immutable squash commit message when `review-clean` is next computed, caching the result as the same `post-merge-fix` comment this step used to post by hand (TheForge's ADR-0017, decision 4).
     If a merged PR's `Ticket:` line does not claim a finding ticket it in fact closed, no derivation will find it: report that to the coordinator, so the owner can resolve it on a decision card (`.agents/skills/post-merge-review/SKILL.md`, step 9).
   - Always pass an explicit squash title and message to the merge tool, whether or not the project has a merge-text check (SDLC-044): the title is the PR title with ` (#<PR number>)` appended, and the message is the PR body, whose `Ticket:` line carries any closing keyword.
     A host whose squash default takes the branch's commit messages lands a one-commit PR whose commit says `Refs #<n>`, with no closing keyword, and `markers.py`'s `derive_fix` needs the `Ticket:` line and the squash message both to credit a fix to a finding ticket.
     With the GitHub CLI, `gh pr merge <PR_NUMBER> --squash --match-head-commit <head SHA> --subject "<title>" --body-file <message file>`; through the REST API, `gh api -X PUT repos/<owner>/<repo>/pulls/<PR_NUMBER>/merge -f merge_method=squash -f sha=<head SHA> -f commit_title="<title>" -F commit_message=@<message file>`.
     Write the message file from the PR body as it stands at the merge, and when the `Ticket:` line closes a ticket, check that its closing form (`Closes #<n>`, one per ticket in a batch) is in the file before merging; a PR that only partly addresses a ticket never gains a closing keyword here.
     When the project has a merge-text check, the title and message are exactly the ones it scanned: the host's default squash message (a commit list, say) is a message the check never saw.
   - Nothing edits the merged commit (or a squash merge's host-written commit) afterward: it is the historical record, so get the `Review:` line and the gate check right before merging, not after.
   - In a multi-repo primary, when the merged PR touched a path listed or withdrawn in `.forge/donated-files.txt`, or changed that list itself, run `python3 scripts/donate.py push --ticket <ticket>` as a closing step, from a clean local `main` fast-forwarded to the merged `origin/main` (`donate.py` refuses any other checkout), and report its per-companion result lines in the completion post.
     A non-zero exit means a companion's donation failed: say so in the completion post, since that companion's sessions stop until it lands.
   - **If the PR conflicts with `origin/main`:** merge `origin/main` into the branch (never rebase: rebasing needs a force-push, and this step allows none) and resolve by reading `.agents/skills/resolving-merge-conflicts/SKILL.md`.
     Its "automated checks" step means this ticket's scoped tests (`.forge/ci-and-checks.md`, "A ticket's own checks") plus the pre-commit hook (`.forge/ci-and-checks.md`, "Lint is enforced by the pre-commit hook, not CI"), never a full suite; re-run step 1's same scoped tests before merging.
   - Remove the ticket's `in-flight` label (it has left the queue), and check the issue is closed (for a batch, each ticket's, with one completion post for the batch).
   - Post the completion in your thread together with "Tell me or my follow-on thread what's next on the queue", so the coordinator is woken to hand out the next ticket (`.agents/skills/build-thread-brief/SKILL.md`, "Handover").
   - Put the rotation line in that post: "tickets merged so far N; context estimate ~P%; rotation due yes/no", where due is yes at 4 tickets merged or about 50% context, whichever comes first.
   - Put the build performance report in that post: real-clock minutes for pre-commit hooks, local test runs, guard-rule passes (where run), the pre-merge gate script, CI wait, review rounds (count and minutes) and the merge call, then total wall-clock minutes for the ticket and the longest step.
     Note each step's start time as you go, since an estimate made at the end is unreliable.
   - The owner cares about build throughput performance as well as product quality, and wants suitable data to drive continuous improvement of it.
   - Remove this ticket's worktree (`git worktree remove ../<branch-name>`, from outside it).
     You may delete the feature branch if you can safely; otherwise leave it for the owner. A skipped delete is not a failure: don't retry it or report it as one.
   - Confirm every step 0 closing step (other than its three exceptions, next two bullets) is in the merged PR; one missing is a finding to report (`.forge/review-gate.md`, "Fix the class of bug, not just the flagged line"), not something to patch by a follow-up PR as a matter of course.
   - **The terminal-slice case.**
     If the ticket points at a slice of a feature-pipeline design doc and the slice just merged is **terminal** (no other slice in the feature's graph blocks on it, the same definition `feature-pipeline`'s job (b) uses) **and every other terminal slice of the feature is already merged** (a feature with parallel branches can have more than one terminal slice; the first one to merge is not enough), then, right after this merge, open a **separate, small follow-up PR** through the ordinary branch-and-review path (a fresh worktree off the just-merged `origin/main`, ordinary local file edits committed with git, never a raw content-API write) that:
     - writes the design doc's "implemented, reconciled against main @ \<sha\>" status line (`.forge/feature-pipeline.md`, stage 7);
     - ticks checklist item 7 ("Build") on the feature's tracker issue (its `## Feature pipeline` section);
     - spawns a short-lived **design-tier** sub-agent (`security-docs` never runs below design-tier) to fold every slice's Threat-model delta across the whole feature, not just this slice's own, into `docs/security/threat-model.md` and any other security doc a delta names, using `security-docs`' delta mode, "Folding deltas at the terminal-slice merge".
       Before any other work, that sub-agent runs the tier gate:

       > Before any other work, check the model actually serving this turn against what `.forge/model-tiers.md` maps this tier to.
       > In Claude Code on the web, for example, call `get_session` with no id and read `session_context.model` and `external_metadata.last_served_model`; another harness has its own equivalent of "what model is actually running this turn."
       > If it is below the mapped model, do no other work on this ticket or stage: report to the coordinator and the owner that this thread must be restarted on the right model, and stop there.
       > A thread cannot switch its own model, which is why the gate stops and reports rather than continuing or switching itself.
       > Running on a model above the mapped one is not a problem: note it in one line and proceed.

     This follow-up PR is backed by the feature issue (no new ticket), clears the review gate (`.forge/review-gate.md`), and merges through the merge button: **never** a direct `main` write or a raw file-content API call, however mechanical the edit.
     It gets the full gate, because folding threat-model deltas adds threat and control rows, which the light gate does not cover.
     Before pushing, diff the design doc's old and new content with the "implemented, reconciled against main @ \<sha\>" line stripped from each side (matched by its text, not a line number), and refuse to proceed if anything else differs: this catches a bad payload that silently sends wrong content.
     From this point the architecture description, user guide and threat model carry the feature.
     For any ticket that isn't a feature's last terminal slice, this bullet is a no-op.
   - **The feature-tracker case.**
     If the ticket is a sub-issue of an open feature tracker (an issue with a `## Feature pipeline` section), re-read the tracker right after this merge.
     If item 9 is unticked and the stage 8 pass ticket and every Strong-finding and `needs-decision` ticket it filed are now resolved, tick item 9.
     Then, if every check in `.agents/skills/feature-pipeline/SKILL.md`, "Closing the tracker", holds, close the tracker with a comment naming any parked tickets it leaves open.
     These are issue edits, not repo changes, so they need no PR.
     For any other ticket this bullet is a no-op.

## The small-fix lane variant

A fix to a change merged in the last 14 days that `.forge/review-gate.md`, "The small-fix lane", admits (SDLC-125) takes this variant of steps 1 to 3.
Check the lane's eligibility test before building, and take the fix on the original builder thread where it is still open, so its Standards and Spec sub-agents can be resumed.
Build the fix, then have the reviewers read the uncommitted working-tree diff (`git diff origin/main`), fix what they find, and make one commit once the last fix is in, so the hooks run once.
After that commit, run the project's guard-rule helper once, where the project ships it, over the rules the fix's changed lines add or touch.
Open the PR with `python3 scripts/draft_pr_body.py --fix-of <original PR> --out <file>`, which writes the `Lane:` line and copies the original's fields; fill `Ticket:`, `Evidence:`, `Tests:` and `Review:`.
Brief a resumed sub-agent with the finding ticket and the fix's diff only, and record it as `resumed` with the id it carried on the original PR.
Brief a fresh sub-agent with the finding ticket, the fix's diff, and the original PR's `Review:` and `Evidence:` lines; it reviews the fix and its interaction with the change, not the whole original change.
Every third lane PR in a chain is reviewed afresh, by clean-context sub-agents.
SDLC-047 still holds: the one commit passes the hooks, and the pre-merge run from `main` stays.
The pre-merge script checks the lane's age, original, footprint, size and `resumed` ids; the approval-list, hook, workflow, dependency and door conditions stay your judgement and the merger's.
This variant adds the lane's reviewer briefs here rather than to the vendored `code-review` skill, and the PR body records that.

## Constraints

- DO NOT merge a PR that isn't backed by at least one ticket; file one first if none exists.
- DO NOT stop or hold a merge over a missing `Request-trace:` line; a ticket's traceability is the coordinator's queueing step to get right, not something a build thread re-derives or blocks on.
  A `Serves:` line counts as no `Request-trace:` line: note it in the PR and carry on, still never a merge block.
- DO NOT merge until all Must and Should findings from `/code-review` and self-review are fixed.
- DO NOT merge while the issue's release-note labels and the PR's `Release note:` field disagree with each other or with the diff, or while a bullet in the field has no issue number.
- DO NOT merge a change to the requirements themselves without the owner's explicit approval, and DO NOT merge a change that makes a Satisfied requirement untrue (`.forge/requirements-driven-changes.md`).
- DO NOT fix Could or Won't items; leave a one-line reply explaining the call instead.
- DO NOT point-fix only the flagged line; find and fix every sibling instance of the same pattern.
- DO NOT skip the self-review step before re-pushing.
- DO NOT treat a clean `/code-review` result (Standards and Spec both clear) as covering step 1a's full core and triggered-module sweep; it is a separate mandatory step, run every time.
- ONLY merge to main via the PR merge button.
- DO NOT leave draft PRs or stale worktrees.

## Output format

Once merged to main, confirm:

- PR URL
- Commit hash of the merge
- Worktree removed; branch deleted, or left in place for the owner to clean up
- Summary of what was implemented
- Any deferred Could or Won't items, with the reasoning left on the PR
