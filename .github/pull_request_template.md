<!--
This is the forge-shipped template (template/.github/pull_request_template.md.jinja),
rendered here the same way a generated project gets it, with one override:
a `Neutrality:` line, for the project-neutrality checks every PR to this
repository goes through (CLAUDE.md, "TheForge stays project-neutral"),
which no consuming project needs. `Requirements:`/`Process:` apply here
too now that CLAUDE.md imports the forge entrypoint; `Requirements:`
reads `none (internal)` until this repository's own stage 0 gives it a
requirements specification to cite (docs/forge-overrides.md,
"`.github/pull_request_template.md`").
-->

Before: <what a reader sees on main today>

After: <what a reader sees with this change>

<one sentence on what the change does, when that is not obvious>

How: <a short paragraph>

Ticket: <issue number(s) this PR is backed by, e.g. `Closes #<n>`, `Closes #<a>, closes #<b>` for several tickets closed together, or `Refs #<n>, #<n>`; every PR merging to main needs at least one>

Requirements: <FR-/NF- IDs this change implements, restores or affects, or `none (internal)` until this repository has a requirements specification>

Process: <for a change to CLAUDE.md, a `.forge/` file, the harness project instructions, a skill, `docs/agents/` or the lifecycle doc: the numbered `SDLC-` statement(s) that justify and direct any policy it introduces or changes, plus any others it affects, or `none` only when it introduces no policy; for any other change, `n/a`>

Release note: <the ticket's release-note labels, re-checked against this diff; then one bullet per release-notes entry, each starting with `Enhancement / <area>:`, `Bug fix / <area>:`, `Integrator:` or `Breaking:` (several when the PR adds or fixes several things), or `none` for `release:internal`; each bullet ends with the issue number it traces to in parentheses, or the epic's number for a bullet that folds into a feature; see `docs/agents/triage-labels.md`, "Release-note labels">

Evidence: <the command that went red before the change and green after, pasted with its result; for a guard test, the run with the guard removed; for a fix to a finding or bug, the other members of its class this PR checked, by name, and the source that list came from (the code that handles the cases, or the list, schema or specification that defines them), not only the finding's own examples>

Tests: <the scoped test commands run, with pass/fail counts; coverage: `<module>: baseline <pct> → branch <pct>`, one entry per touched module, or `n/a — no code touched`>

Guides: <the user guide (user-visible change) and the operator guide (configuration or operational change) updated in this PR, or `none`>

Neutrality: <mechanical scan result (`pre-commit run --all-files`), naming whether the denylist hook scanned real terms or reported skipping (a reviewer can't tell "checked clean" from "checked nothing" otherwise), and the fresh context-free reader as `sub-agent <id> of this thread` (never a Standards, Spec or Self-review performer; `scripts/check_neutrality_record.py` checks it) with its read-through result (findings resolved or explained, or "none raised"), plus, for each reworded, replaced or back-ported example in shipped text, the separate source-briefed targeted pass result>

Security docs: <one of: none matched; rows [IDs] matched — still true: [a clause per row]; delta — sub-agent [id] of [session] — design-tier — [model] — rows [IDs]; citation correction — rows [IDs]; design-exit — [pass id] — rows [IDs]; fold — sub-agent [id] of [session] — design-tier — [model]>

Door: <one-way or two-way>. Blast radius: <one word, then a line if it needs one>

Lane: <`n/a`, or `small-fix of #NNN` (the merged PR this fixes) when this PR takes the small-fix lane (SDLC-125; `.forge/review-gate.md`, "The small-fix lane")>

Review: Standards: <performer as sub-agent <id> of this thread, tier[, model], clean-context> — <what the axis found and how it was addressed, or `n/a (light gate: <reason>)`; when the PR claims a guard, also `guards: <n> neutered, <r> red; checked: <the rules re-neutered from the builder's rule list, `|`-separated>; green: <none, or each rule as "<file> <rule> — equivalent: <inputs checked>">`>. Spec: <performer as sub-agent <id> of this thread, tier[, model], clean-context> — <same, against the design doc slice or the issue, or `n/a (light gate: <reason>)`>. Self-review: <performer (this thread, or sub-agent <id> of this thread), tier, and one context: builder's own or clean-context> — 1 guards: <evidence, or n/a and why>; 2 dependents: <evidence, or n/a and why>; 3 old behaviour: <evidence, or n/a and why>; 4 class: <evidence, or n/a and why>; 5 reuse: <evidence, or n/a and why>; triggers met: <the modules run>; not triggered: the rest.
