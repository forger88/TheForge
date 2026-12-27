# Research: how the agent harness loads `@` imports from a sibling repository

Informs ADR-0019's rule-loading decision and the multi-repo design's slice 3.

## Question

Can a companion repository's `CLAUDE.md` load the primary repository's forge rules through an `@` import that points at a sibling checkout? Does that hold in interactive, headless and cloud sessions?

## Sources

- Claude Code's memory documentation, "Import additional files" (https://code.claude.com/docs/en/memory), read 2026-12-04.
- The CLAUDE.md loader in the Claude Code build installed in an agent sandbox (v2.1.337), read 2026-12-05. There was no signed-in session to test live, so the loader's own code was read instead.

## Findings

1. **Relative paths resolve against the file that contains them.** The loader resolves each `@path` against the directory of the including file, as the documentation says. A chain from a companion's `CLAUDE.md` to the primary entrypoint to each rule file therefore resolves inside the primary checkout, once the entrypoint's own imports are written relative to its own folder.
2. **Nesting stops at depth 5.** The loader counts depth from 0, which is the documentation's "four hops". The chain above is depth 2.
3. **Imports from outside the working directory need approval.** An import that resolves outside the session's working directory loads only when that project's stored external-import approval is true in the harness's user configuration. An interactive session's one-time dialog sets the approval, and so does a settings toggle. Without it the import is dropped with no message. That includes a headless (`-p`) start, where no dialog can appear.
4. **The working directory itself is in bounds.** An import resolving under the working directory is never external. A session started in the folder that holds the sibling checkouts loads a companion's sibling import with no approval. At least one cloud harness starts sessions that way.

## What the design takes from this

- The import is the primary mechanism, and a session-start fallback line is required, because a skipped import produces no message (finding 3).
- The design documents the one-time approval and the parent-folder alternative (finding 4). It doesn't automate the approval: setting it on a developer's behalf would switch off the harness's own guard against imported text.
- These facts are from one loader version. Slice 3 re-reads the documentation before it merges.
