# Self-review is its own mandatory step (Never)

Every PR gets a self-review after `/code-review`'s Standards and Spec axes finish, checking what neither axis is scoped to: every other place in the codebase that already depends on what the diff touches.
It runs on every PR, after `/code-review` on the full gate and alone on the light gate (`.forge/review-gate.md`), and nothing relaxes it.
`implement-with-merge` runs it mechanically as its own step right after `/code-review` returns, and the PR's `Review:` line records who did it, at which tier, and what it covered.

The procedure, the wording of each check and the triggered modules live in `.agents/skills/self-review/SKILL.md`, the one copy of the list; read it before the first self-review on a PR, as with `.agents/skills/code-review/SKILL.md` for the MoSCoW table.

## Why it is separate

Standards and Spec compare a diff against a document (the repo's conventions, or the ticket and requirements), and both can come back clean while the diff breaks an existing path it never mentions.
Self-review asks a structurally different question: what else in the repo depends on what this diff touched?
`.forge/review-architecture-rationale.md` explains why the passes are not combined.

## The core

Five checks run on every PR, in this order, most consequential first:

1. **Every guard can fail.**
2. **Everything that depends on what changed.**
3. **Old behaviour still holds.**
4. **A fix covers its class.**
5. **Reuse over recreation.**

Treat the diff as a suspect, not innocent until proven otherwise: this is "fix the class of bug, not just the flagged line" (`.forge/review-gate.md`) run before the fact.

## Triggered modules

The skill opens with a trigger table; the builder writes down which triggers the diff meets, runs those modules, and names the rest as not triggered on the `Self-review:` entry.
That entry carries one labelled clause per core item and a `triggers met:` clause, which the review-gate check enforces from its switch-on date.
On a small-fix lane PR (`.forge/review-gate.md`, "The small-fix lane") each core item is scoped to the fix, since the original change already had its own self-review.
The modules are:

- **Gate scope and guard position**, when the diff widens what a gate enforces, adds a file to a gate's set, or moves or reorders a guard.
- **Concurrency and lifecycle**, when the diff touches connections, pools, background tasks, sockets, locks, slots or claims, cached per-session state, or adds an await between a user's action and its effect.
- **Shared writable path**, when the diff creates a predictable path under a directory other accounts can write.
- **Security delta**, when the diff edits a file under `docs/security/`, the ticket carries a design-exit Security part or the design-doc slice a threat-model delta, or the diff touches an identifier an existing threat-model row names.
- **Domain glossary**, when the diff names a domain concept `CONTEXT.md` would define.
- **Paired files**, when the diff touches one file of a pair the skill names, or one a project names in its own project-owned doc.
- **Scope generalization**, when the diff turns a one-off owner instruction into standing skill or instruction wording for future tickets.
- **Governed artefacts**, when the diff touches a path the artefact map lists, on the light gate, or on the full gate for a mapped file the Standards axis missed.
- **Comments**, on the light gate only, for every comment the diff adds.
- **Sync impact**, before a diff is recorded `release:internal` or `Release note: none`.

## The list grows only where it must

When the post-merge review finds a repeat offender, it first checks whether a core item or module already covers it, and sharpens that item's wording or record, or proposes a mechanical guard, when one does (`.forge/post-merge-review.md`, "A repeat offender becomes a self-review pattern").
Only a pattern no item covers becomes a new module or a sub-bullet of a core item; the core stays at five items.
