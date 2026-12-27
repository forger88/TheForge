# ADR-0018: In multi-repo mode, shared forge text carries no per-repo answer

**Status:** accepted

## Context

Forge rule files, skills and shared reference docs are rendered with each repo's own answers baked in: tracker numbers, the repo owner and name, commands and quality thresholds. In a multi-repo project, companions read the primary repo's copy (ADR-0019), so a baked-in value would give every companion the primary's trackers and commands.

## Decision

Every per-repo answer in shared text renders through one Jinja macro, `repo_value(name)`:
- in single-repo mode it renders the literal, as before, so a single-repo render stays byte-identical, apart from the new values file and its reader and the few shipped files that had to follow the change;
- in multi-repo mode it renders a pointer to that key in the reading repo's own `forge-values.yml`.

Every repo carries a `forge-values.yml`, and it is the only place per-repo values are read at run time. Donated scripts and workflows read thresholds and commands from it, so they can be byte-identical across repos. Project-wide answers stay literal.

## Considered options

- **Render a copy of the shared text for each repo.** Rejected because it brings back the copies the feature removes.
- **Normalise values out of rendered text afterwards.** Rejected because answer values collide with ordinary text. ADR-0011 already rejected this for the same reason.
- **Always render pointers, in single mode too.** Rejected because it changes every single-repo project for a feature they don't use.

## Consequences

- The retired Repo facts template (`repo-facts.md.jinja`) is deleted. `forge-values.yml` now does what it was meant to do.
- An agent in multi-repo mode does one extra lookup per per-repo value.
