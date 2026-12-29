# ADR-0019: A multi-repo project shares one engineering-management system through its primary repo

**Status:** accepted

## Context

A project can be split across several repositories, each wanting the same engineering process. Today each repo would be its own TheForge consumer, syncing on its own schedule, so the repos drift apart between syncs. Nothing tells an agent working in one of them where the authoritative rule lives. The owner wants the process in one place, with a change taking effect in every repo at once and never on a repo's own timing (SDLC-124).

## Decision

- **One consumer.** One repo, the primary repo, is the project's only TheForge consumer.
- **Three kinds of material.** Forge rules, skills, shared principles, pipeline tailoring, the shared reference docs (the SDLC document, the process map, the shared policy docs under `docs/agents/` and the two project-wide development docs, the documentation build and the release process) and the shared doc tooling under `docs/tools/` are referenced: companions read them from the primary checkout and never copy them. Files that a tool reads only from inside the repo are donated: the PR template, the pre-commit config and its scripts, CI callers and session hooks. Everything else is the companion's own product.
  *Amended 2026-12-06: the shared reference docs were added to the referenced list; the decision is unchanged in kind.*
  *Amended 2026-12-12: the shared doc tooling under `docs/tools/` was added to the referenced list; the decision is unchanged in kind.*
- **How donated files are kept identical.** Donated files are byte-identical to the primary's. They are pushed as one PR per companion, plus a separate withdrawal PR for any path the primary withdraws with a `!<path>` line and the companion still holds, each of which `donate.py` merges once the byte-identity check passes (owner decision). A failure on one companion doesn't stop the rest, but fails the run. A donation pull request carries no Standards, Spec or Self-review record: its `Review:` field reads `donation; reviewed once in the primary repo (SDLC-124)`, and the companion's `check_review_gate.py` accepts it only in the companion role, from a same-repo `forge-donation/` branch, when every changed file is on the primary's donated list, listed or withdrawn (`.forge/review-gate.md`, "A donation pull request in a companion repo"). That check judges the shape; the bytes are compared by `donate.py` before its merge and, for any other merge, by the donated `check_review_gate_premerge.sh`, which in a companion skips the primary-only overrides-log step and byte-compares each donation file with the primary's `origin/main`. A companion's own pull requests are graded against the primary's `.forge/model-tiers.md`, found through `primary_path`. In CI the companion's `review-gate-check` workflow checks out `primary_repo` at `main` as a second `actions/checkout` and sets `FORGE_PRIMARY_ROOT` to it, so the same grading runs on the runner. A private primary needs the optional repo secret `PRIMARY_READ_TOKEN`, a read-only token for the primary alone; without it the checkout fails and so does the check. The credential is not persisted and no code from the primary runs. The extra checkout runs on every companion pull request event and costs a few seconds of runner time.
- **How a companion reads the primary.** Companions read the primary at an up-to-date `main`, found through one configured path that defaults to the sibling folder. They fail loudly when it is missing, foreign, dirty, off `main`, or holds different donated files.
- **How a companion loads the rules.** A companion's `CLAUDE.md` imports the primary's entrypoint, and its session-start hook prints a fallback line naming that path. An import from outside the working folder is dropped silently without a one-time approval, so the fallback line is needed ([research](0019-multi-repo-projects-share-one-engineering-management-system.research.md)).
- **Precedence.** A narrower layer may add rules, and may override a broader Default as a recorded departure. It never overrides a Never.
- **Lead repo.** A companion is never the coordinator's lead repo, because it holds no coordinator core. This keeps ADR-0011's lead concept as ADR-0012 left it.

## Considered options

- **Pinned or vendored copies, or a sweep that queues a sync ticket.** Rejected because each lets a repo choose when it updates.
- **Loading instructions from a parent directory.** Rejected as specific to one harness.
- **Committed symlinks.** Rejected as awkward on Windows and hard to follow.
- **Git submodules.** Rejected because they pin a commit.
- **A monorepo.** Rejected because it removes the separate repos the project wants.
- **Pushing referenced material on every change.** Replaced by reading it in place.
- **A direct push to each companion's `main`.** Rejected by the owner in favour of a PR, keeping every merge backed by a ticket and a PR.

## Consequences

- A bad merge to the primary reaches every companion at its next session, with no review in the companion. The primary's review gate and post-merge review are the only gates, and the threat model records this as an accepted risk.
- SDLC-104 and SDLC-106 carry an exception for SDLC-124. Each companion PR records the primary commit in its `Policy:` line, and each companion release records it in its notes.
- A companion is down while its primary checkout is missing or stale. That is intended.
