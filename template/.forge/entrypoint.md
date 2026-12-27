The process rules this project shares with every TheForge project live in the `.forge/` files imported below.
The procedures they point at live under `.agents/skills/`.
Put this project's own rules in `CLAUDE.md`, after these imports, never inside a `.forge/` file (`.forge/forge-overrides.md`).
This file is forge-owned and synced like every other `.forge/` file: `CLAUDE.md` must keep its `@.forge/entrypoint.md` line, and the `forge-entrypoint` hook refuses a commit that drops it.

Two lines in the imported files show the rules loaded whole: one labelled `Forge rules mid-check word:` partway through them, and the last line of the last one, labelled `End of forge rules — codeword:`.
The load check in `CLAUDE.md` and `AGENTS.md` asks every agent to state both words in its first message, and to shout when it cannot.

@never-default.md
@tickets-and-branches.md
@feature-pipeline.md
@review-gate.md
@self-review.md
@post-merge-review.md
@code-shape-rules.md
@ci-and-checks.md
@orchestration.md
@process-and-evidence.md
@requirements-driven-changes.md
@bug-fixing.md
@prototypes.md
@docs-describe-current-state.md
@decisions-log.md
@agent-skills-and-reference.md
@forge-overrides.md

Reference files the rules point into, read when they apply rather than on every turn: `.forge/coordinator-core.md` (the coordinator's own pithy rule copy, loaded only by the coordinator), `.forge/model-tiers.md`, `.forge/main-health-patterns.md`, `.forge/review-architecture-rationale.md`, `.forge/lessons-template.md`.
