# TheForge

<One or two sentences on what this context is and why it exists; write it at stage 0 or stage 2, once the owner has described the domain.>

This file is the project's domain glossary and nothing else, in the shape `.agents/skills/domain-modeling/CONTEXT-FORMAT.md` sets: a term, a one- or two-sentence definition of what the term is, and an `_Avoid_:` line where a synonym needs ruling out.
No implementation detail, file paths, issue history, status notes or configuration keys belong here (`docs/agents/domain.md`).
Terms are settled into it as they come up, mostly during the stage 2 grilling interviews (SDLC-086).

## Language

**Open questions thread**:
The one standing thread where every outstanding owner question is explained and put to the owner as a decision.
_Avoid_: open design questions thread, decisions thread

**Open question**:
An owner decision awaiting an answer in the open questions thread, most often a ticket blocked on an owner decision.
_Avoid_: open design question

**Primary repo**:
The one repository in a multi-repo project that consumes TheForge and holds the project's shared engineering management system for its companions to use.
_Avoid_: policy repo, tier 2 repo, lead repo

**Companion repo**:
A repository in a multi-repo project that takes its engineering management system from the primary repo rather than from TheForge directly.
_Avoid_: tier 3 repo, secondary repo

**Referenced material**:
Shared engineering-management content that a companion reads in place from the primary repo and never copies.

**Donated file**:
A file the primary repo pushes into each companion because the tool that reads it only looks inside the repo; it is kept identical to the primary repo's copy.
_Avoid_: synced file, vendored file

**Withdrawn path**:
A path the primary repo no longer donates and names on a `!` line of its donated list, so that no companion may carry it; donation deletes it from a companion that still holds it.

**Push-initialise**:
To register a companion with the primary repo and push its donated files and seed `CLAUDE.md` for the first time.
