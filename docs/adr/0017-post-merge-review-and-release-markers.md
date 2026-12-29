# ADR-0017: The post-merge review and the release are tracked by four marker branches

**Status:** accepted; supersedes the pending-note backstop in ADR-0010 (ADR-0010's other decisions stand unchanged) (amended 2026-12-12: decision 4's fix is now derived at `advance-review-clean` time rather than posted by the merger at merge time, with the trusted comment kept as a cache -- see "Amendment" below)

## Context

The post-merge review needs a record of how far it has got, and a release needs to know which commit is reviewed, clean and tested.
A line in a tracker issue's body, fed by one "pending note" comment per merged change, is a weak home for that record:

- the line is mutable text with no single-writer guarantee, so it can be overwritten or read stale;
- nothing ties it to the repository's own history, so two runs can cover the same window;
- its input depends on every merger remembering to post a note;
- its advance does not depend on what the review found.

Nothing marks a commit as reviewed, clean and tested at once, so a release gate has to assemble that fact by hand.

## Decision

Four marker branches, each moved only forward by an ordinary push, never a forced one:

| Marker | Points at |
|---|---|
| `green` | the newest commit whose full suite passed |
| `reviewed` | the newest commit up to which the post-merge review covered every commit |
| `review-clean` | the newest commit at or behind `reviewed` whose every Must finding, and every Should finding not parked, is fixed at or behind it |
| `clean-green` | a commit `review-clean` has reached that also passed the full suite |

The order is `clean-green` at or behind `review-clean`, at or behind `reviewed`, at or behind `main`; `green` is at or behind `main`.
A release tags `clean-green`'s tip.
The owner approved the wording of the statements that say this; they are quoted here as approved.
The owner has since approved (2026-12-05) a rewording of SDLC-095, SDLC-110, SDLC-111 and SDLC-120 to SDLC-123 that states these outcomes as the reviewed, review-clean and clean-green points and leaves the branch names, the ordinary-push rule and the allowlist to this ADR and the procedures; `docs/software-development-lifecycle.md` holds the current text, and the quotes below are the wording this decision was made against.

- **SDLC-095**: The post-merge review tracker holds a log entry for every run, naming the commit the run reviewed up to and the findings it filed. The review's watermark is the `reviewed` marker (SDLC-120), not a line on the tracker.
- **SDLC-110**: `green` is the newest commit whose full suite passed, insulating anyone who needs a tested commit from the red periods SDLC-052 and SDLC-059 accept as the cost of merge throughput. It says nothing about review.
- **SDLC-111**: A release tags `clean-green`'s tip, once `clean-green` has reached every change the release is meant to ship, its release notes included.
- **SDLC-120**: A `reviewed` marker branch exists. It points at the newest commit on `main` up to which the post-merge review has covered every commit. It advances only after a review run that covered its whole window, and only forward, by an ordinary push, never a forced one.
- **SDLC-121**: A `review-clean` marker branch exists. It points at the newest commit, at or behind `reviewed`, such that every Must finding, and every Should finding not parked, raised against the commits up to it is fixed by a commit at or behind it. It moves only forward, by an ordinary push, never a forced one.
- **SDLC-122**: A `clean-green` marker branch exists. It points at a commit `review-clean` has reached that has also passed the full suite, by its own run or under SDLC-123. It moves only forward, by an ordinary push, never a forced one. It is the pin-point for anyone who needs the newest commit that is both reviewed clean and tested.
- **SDLC-123**: `clean-green` may advance to a commit without a new full-suite run only when every file changed since the last commit that passed the full suite is on a short, recorded allowlist of files that cannot affect the full suite's result and whose own checks run before merge. The post-merge review still reviews every such change.

Ten decisions fix how the markers work:

1. **One helper moves every marker.**
   `scripts/markers.py` is stdlib-only, with the `git` and `gh api` subprocesses.
   Four refs share one push, ancestry and log contract, and a wrong move ships unreviewed code, so it is a tested mechanism, not prose.
2. **`green` advances on any passing full run that is on `main` and ahead of `green`**, not only on `main`'s head.
   The suite alternates targets, so a head-only rule would leave `green` behind a newer passed commit and let `clean-green` pass it.
3. **Findings are found by a `post-merge-finding` label and a body marker**, not as sub-issues of the tracker.
4. **A finding's fix commit is its issue's last `closed` event commit when the close carries one (a direct push to `main`), else the newest trusted `post-merge-fix` comment** (amended below: now derived, with the comment kept as a cache), which checks the closing PR merged to `main`, by a trusted author, with its merge commit on first-parent `main`, after the last reopen; a person closing by hand takes the same comment.
   A closing keyword on the closing-keyword path records a fix only when the same number is closed on the PR's `Ticket:` line, and a closed-but-unrecorded finding is recorded against a PR a person names, by Main Health running `record-fix --issue`.
   Only the last `closed` event counts: a finding reopened because its first fix was not enough is fixed by the last close, never by the earlier closing commit, and a last close with no commit takes the newest trusted fix comment posted after the last reopen, and with none leaves it blocking.
   A finding closed as not planned counts as resolved.
5. **`review-clean` counts the findings the post-merge review files.**
   Findings from the architecture pass and a builder's out-of-scope gaps carry no commit they were raised against and are out of scope.
   Parked means a `hanging` label or a label starting `deferred-`.
   A parked Must still blocks, because the statement exempts only Shoulds.
6. **Pending notes are retired.**
   The review window is the first-parent log from `reviewed` to `origin/main`.
   A cross-check nobody is required to feed checks nothing.
7. **A missing marker means "none yet".**
   Each is created by its first advance; `reviewed`'s first advance reads the tracker's old watermark line once.
8. **The allowlist for advancing `clean-green` without a suite run is a seeded data file.**
   A path qualifies only if every full-suite step that reads it is a file-local check that already ran on the change before merge.
   The helper uses it only during release preparation, because the shortcut only matters when a release is waiting on a notes-only change, and elsewhere a normal suite run is cheap enough that carrying the rule is not worth it.
   It is seeded data, not forge-owned, so a project edits it as part of normal work; widening it is a reviewed change to a recorded file, and its header states the entry rule.
9. **The release freeze is a coordinator hold**, a rule in the coordinator core and a step in the release-notes skill, not a statement and not a platform setting.
10. **The "last verified" file is retired.**
    The evidence tracker's markers already record each commit's result, and the suite's target choice reads them.

The suite's target is the tip of `review-clean` when that commit has no result yet, otherwise `main`'s head, so each marker's commit gets tested without a run per merge.

## The release procedure

1. Pre-freeze gates pass: the queue sweep has run, each gap it reported is decided, and the threat model is reconciled.
2. The coordinator freezes merges to `main`.
3. The release-notes change merges last, so the frozen head carries its own notes.
4. Out-of-schedule review runs continue until `review-clean` reaches the frozen head.
5. `clean-green` advances to it, by a suite run or, for a notes-only change, under the allowlist.
6. The tag goes on `clean-green`'s tip, and a pre-tag check refuses any commit that is not that tip or that sits past `review-clean` or `reviewed`.
7. The freeze lifts.

## Considered options

- **Keep the tracker line and add checks.** Rejected: it keeps the overwrite and concurrency failures, and a check cannot tell which of two writers is right.
- **A library for git and the host's API.** Rejected: guard scripts are stdlib-only, and a pinned dependency would reach every consuming project.
- **Keep pending notes as an optional cross-check.** Rejected: nothing requires an agent to post one, so it would check nothing.
- **Resolve the closing PR from the issue timeline when reading.** Adopted in part by the amendment below, once a cross-check made the ambiguity tractable: the host's REST events still carry no link from a close to the PR that caused it (`closed` has no commit, and `cross-referenced` also lists merged PRs that only mention the issue, not just the one that closed it), and the one field that would (`ClosedEvent.closer`) is still GraphQL-only, which the sessions that run the helper cannot call. What changed is that a candidate is accepted only when the same ticket number is closed on both its own `Ticket:` line and its immutable squash commit message, which is enough to tell a genuine closer from a PR that merely mentions the issue, for the one case (a `Ticket:`-line-claimed PR) this ADR needs.
- **Link findings as tracker sub-issues.** Rejected: the host caps how many sub-issues a tracker can hold, so a long-lived tracker cannot keep linking them.

## Consequences

- The markers have no server-side protection: anyone who can push to the repository can move them.
  The threat model records this beside the accepted risk for `green`, and the pre-tag check is the control that sits before a release.
- A release can wait on `review-clean`, so Should findings need prioritising for it to keep up.
- Every consuming project gains four statements, three rewordings and a helper script on its next sync.

## Amendment (2026-12-12)

Decision 4's fix was originally posted by the merger, by hand, right after the merge (`implement-with-merge` step 3's `record-fix <PR>`).
A research pass (2026-12-12) found that step reliably skipped in practice, across several real merges that each had a correct `Ticket:` line, a trusted author and a clean merge-then-close: `record-fix` would have recorded the fix every time it was run, but the step itself was only ever run by hand, and relying on a human merger to remember a bullet after every merge is not a tested mechanism.

The fix is now derived, not posted: `scripts/markers.py`'s `advance-review-clean` walks a closed, still-unfixed finding's merged-PR timeline itself (`derive_fix`), accepting a candidate PR only when the same ticket number closes on both the PR's own `Ticket:` line and its immutable squash commit message (the second check exists because a PR body can be edited after merge, so the `Ticket:` line alone is not enough proof).
A PR whose `Ticket:` line does not claim the finding is never derived; a person still names it with `record-fix --issue`, exactly as decision 4 already provided for a closed-but-unrecorded finding.
The derived result is cached as the same trusted `<!-- post-merge-fix sha=... -->` comment decision 4 always used, so a later run reads the cache before re-deriving, and `review-clean`'s own rule for what counts as a fix is unchanged: a PR's merger no longer has a manual step to forget, and `.agents/skills/watch-main-ci/SKILL.md`'s own tick now runs `advance-review-clean` on every firing, not only inside a full review pass, so a derivable fix unblocks `review-clean` with no new merge needed to trigger one.

## Amendment (2026-12-27)

Decision 4's trusted `post-merge-fix` comment also has a person-attested writer for a finding resolved with no fixing PR at all.
`markers.py record-fix-by-owner` posts the same marker against `origin/main`'s tip, quoting the owner's decision card, chosen option, date and a reason category (`already-fixed`, `stale` or `decided`), and refuses an open ticket, a non-finding ticket, or any missing value.
The reader is unchanged: a fix comment counts only from a trusted author, on a closed ticket whose last close carries no commit, after the last reopen.
The card is an audit record, not a mechanical control; the trust rests on the commenting account, as for every other fix comment.

## Amendment (2026-12-27, record-fix retired)

`markers.py record-fix` and its `--issue` route are removed, and `implement-with-merge` step 3 and the post-merge-review skill no longer name them (owner decision on the tracking ticket, 2026-12-27: "Narrow to removal").
The fix is derived from the closing PR (the 2026-12-12 amendment above), so the command had no remaining job except naming a PR whose `Ticket:` line did not claim a finding it closed.
That case is now resolved by the owner on a decision card and recorded with `record-fix-by-owner` (reason `already-fixed`), the same route as a finding resolved with no fixing PR; decision 4's "a person names the PR" clause no longer applies.
