# Forge overrides

Every local edit to a forge-owned file is recorded here, in the same PR as the edit (`.forge/forge-overrides.md`).
A forge-owned file is any file TheForge ships outside the project-owned and seeded lists in `.forge/forge-overrides.md`, which defines the term.
Edits to a seeded file (the baselines, allowlists and other data files that file lists under "Seeded files") are not logged here.
`forge-sync` reads this file before every `copier update`, so a conflict on a logged file is expected and resolved in the project's favour unless upstream now covers the same need.
An unlogged edit to a forge-owned file is a review finding.

This file is project-owned: TheForge created it once and a sync never touches it.

## Entry shape

```md
### `<repo-relative path of the forge-owned file>`

**Changed:** <which sentences or section, and to what>

**Why:** <the project need, citing the ticket>

**Upstream candidate:** <yes, rewritten generically | yes — proposed as <ticket link or "drafted in <sync PR link>">, <date> | no, project-specific | no — declined by owner, <date>>
```

Remove an entry once the change has gone upstream and come back through `forge-sync`, or once the local edit is reverted.

## Overrides

None yet.
