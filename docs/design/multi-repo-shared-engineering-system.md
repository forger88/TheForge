# Multi-repo projects: one shared engineering-management system

**Status:** implemented, reconciled against main @ e96fce4.
**Tracking issue:** "Multi-repo consumers need a single point of truth for policy, skills and instructions". It records:
- the use cases and constraints (stage 2, owner-confirmed);
- the high-level design, the owner's choice that donations land as one auto-merged PR per companion, and the import-loading verdict (stage 3, stage 5 prototype);
- the approved behaviour wording FR-001 to FR-012, with FR-010 as reworded (stage 4).

This repository keeps a feature's requirements on its tracking issue, so that issue is the requirement record. FR-numbers below are local to this feature.
**Decision records:** ADR-0019 and ADR-0018. **Process statement:** SDLC-124.

This document is written for the agents that build the slices. Each slice section is that slice's contract.

## Goal

A project made of several repositories keeps its engineering-management system in one place: the forge rules, skills, shared principles and pipeline tailoring.

- One repo, the **primary repo**, is the project's only TheForge consumer.
- Every other repo, a **companion repo**, reads that system from the primary repo's checkout.
- A change to the system is reviewed once, in the primary repo, and takes effect in every companion at once.
- Each repo keeps its own trackers, epics, releases, context, ADRs and quality thresholds.

The mode is opt-in. A single-repo project is generated exactly as before.

## Out of scope

- Changing how a companion does its own configuration management or QA. Its trackers, releases, Main Health and post-merge review stay its own.
- A cluster-level repo for cross-cutting concerns. TheForge imposes none.
- Harnesses that can't run a session-start hook or read a file by path. The fallback in slice 3 covers harnesses that skip imports, not ones that can't run hooks.
- Composing harness project instructions from several repos. ADR-0012 retired that, and nothing here brings it back.

## Terms

The glossary entries land in `CONTEXT.md` in this PR: **Primary repo**, **Companion repo**, **Referenced material**, **Donated file** and **Push-initialise**. This document uses them as defined there.

- **Push-once file**: a file the primary repo writes into a companion only at push-initialise. After that the companion owns it, and nothing compares it byte for byte. These are the seed `CLAUDE.md` and `forge-values.yml`.
- **Lead repo**: unchanged. It is the forge consumer whose `.forge/coordinator-core.md` the coordinator loads. A companion is never a lead.
- **Per-repo answers**: the Copier answers whose value differs between the repos of one project:
  - `repo_owner` and `repo_name`;
  - the tracker refs: `pmr_ref`, `arch_ref`, `ideas_ref`, `hanging_ref` and `lfs_ref`;
  - the commands: `setup_command`, `test_command` and `lint_command`;
  - the thresholds: `coverage_floor`, `max_module_lines` and `max_function_code_lines`;
  - the local full suite: `local_full_suite_script`, `local_full_suite_publish_var` and `lfs_status_context`.
- **Project-wide answers**: `project_name`, `owner_timezone`, `max_build_threads` and `working_folder`.
- **Value-bearing shared files**: the 14 forge-owned files that render a per-repo answer today. Seven are under `template/.forge/`:
  - `feature-pipeline.md.jinja`
  - `coordinator-core.md.jinja`
  - `code-shape-rules.md.jinja`
  - `tickets-and-branches.md.jinja`
  - `ci-and-checks.md.jinja`
  - `post-merge-review.md.jinja`
  - `process-and-evidence.md.jinja`

  Seven are `SKILL.md.jinja` files under `template/.agents/skills/`: `feature-pipeline`, `release-notes`, `build-thread-brief`, `queue-sweep`, `triage`, `post-merge-review` and `watch-main-ci`.

## Invariants every slice keeps

1. **I1. A single-repo render doesn't change.** With `repo_mode: single`, every rendered file is byte-identical to the render of the commit this feature branched from, apart from files listed in "Data and configuration" that are new in every mode, the reader `scripts/forge_values.py`, the deleted `repo-facts.md`, the `repo_mode: single` line slice 2 adds to the answers file, and the few shipped files slice 1 had to change (`scripts/test_single_mode_render_unchanged.py` lists them) (FR-002).
2. **I2. Referenced material is never copied into a companion.** No slice writes `.forge/`, `.agents/skills/`, `docs/principles.md`, a shared reference doc (the SDLC document, the process map, the shared `docs/agents/` policy docs, the documentation-build and release-process docs) or the shared doc tooling under `docs/tools/` into a companion (FR-004).
3. **I3. Donated files are byte-identical.** A companion's copy of every listed path in `.forge/donated-files.txt` equals the primary repo's, byte for byte, at every merge to the companion's `main` (FR-007).
4. **I4. A companion fails closed without its primary repo.** Any companion-mode code that can't resolve, verify or read the primary checkout stops with a non-zero exit and a first output line beginning `FORGE PRIMARY CHECK FAILED:`. It never falls back to a local copy or a default policy (FR-008).
5. **I5. No direct writes to a companion's `main`.** Donation lands through a branch and a PR per companion (and a second, withdrawal PR where the companion holds a withdrawn path), merged by `donate.py` once the byte-identity check passes (owner decision).
6. **I6. Standard library only.** Every new script runs under `python3` with nothing installed, like the other guard scripts.
7. **I7. One mode signal.** Every script tells single, primary and companion apart only through `forge_values.role()`.
8. **I8. Forge rule files stay one sentence per line.**

## Module map

| Module | New or touched | Its one job | Named hook | Slice |
|---|---|---|---|---|
| `template/scripts/forge_values.py` | new | Read this repo's `forge-values.yml`, and report its role, its primary root, the donated paths and the registered companions | `read_values`, `role`, `primary_root(root, values_root=None)`, `donated_paths`, `registered_companions`, `check_mode_switch` | 1 (first two), 2 (the rest) |
| `template/forge-values.yml.jinja` | new | This repo's per-repo values, rendered from its answers | read by `forge_values.read_values` | 1 |
| `template/.forge/_macros.jinja` | new | The `repo_value(name)` macro | imported by every value-bearing shared file | 1 |
| The 14 value-bearing shared files (Terms) | touched | Each per-repo answer goes through `repo_value` | the macro call sites | 1 |
| `forge-manifest.json` | touched | Track the added and deleted forge-owned files | entries; slices 1 and 2 leave it for the next self-sync (ADR-0009), which also removes the root `repo-facts.md` | self-sync |
| `template/.agents/skills/coordinator/repo-facts.md.jinja` | deleted | Dead since ADR-0012 | none | 1 |
| `copier.yml` | touched | `repo_mode`: hidden (`when: false`, default `single`) in slice 1, asked in slice 2; `_exclude` for `_macros.jinja`; slice 2 also asks it, adds the update-time refusal task and leaves the multi-only files to conditional filenames | `repo_mode` | 1, 2 |
| `template/{% if repo_mode == 'multi' %}forge-companions.json{% endif %}` | new | The registry | read by `donate.py` | 2 |
| `template/.forge/{% if repo_mode == 'multi' %}donated-files.txt{% endif %}.jinja` | new, multi only | The donated set, one path per line | read by `forge_values.donated_paths` | 2 |
| `template/.forge/{% if repo_mode == 'multi' %}companion{% endif %}/CLAUDE.md.seed` and `forge-values.yml.seed` | new, multi only | Push-once seed templates, copied verbatim by Copier and filled by `donate.py init` from a registry row | `donate.render_seed` | 2 |
| `template/scripts/check_donated_files.py` | new | Compare a companion's donated files with the primary's | `check(root, session_start, values_root=None)`, `differences(companion, primary, paths)`, `differences_at`, `verified_primary`, `primary_problem`, `bring_up_to_date`, `fallback_line`; `main` | 3 |
| `template/scripts/check_forge_entrypoint.py` | touched | Companion mode: accept the external entrypoint import and require no local `.forge/` | `problems` gains a `role` branch | 3 |
| `template/.claude/hooks/session-start.sh` | touched | Companion mode: fast-forward and verify the primary, print the fallback line | calls `check_donated_files.py --session-start` | 3 |
| `template/.pre-commit-config.yaml.jinja` | touched | `donated-files` hook; primary-only hooks gated by role | hook entries | 3 |
| `template/scripts/check_module_size.py.jinja`, `template/.github/workflows/tests.yml.jinja` | touched | Read thresholds and commands from `forge-values.yml` in multi mode, so they can be donated byte-identical | `forge_values.read_values` | 3 |
| `template/scripts/donate.py` (multi only) | new | `init`, `push` and `check` | `main`; `push_one(companion) -> Outcome` | 4 |
| `template/.github/pull_request_template.md` renamed to `.md.jinja`, `template/scripts/check_review_gate.py` | touched | The `Policy:` line (multi only) and its shape check | `POLICY_RE`, field list | 5 |
| `template/.forge/never-default.md` | touched | The precedence paragraph | one paragraph | 6 |
| `template/.agents/skills/{watch-main-ci,implement-with-merge,feature-pipeline,to-tickets,coordinator,release-notes,forge-sync}/…`, `template/instructing-agents.md`, `template/docs/agents/coordinator-core-snippet.md.jinja` (the root copies follow at the next self-sync, ADR-0009), `template/.forge/coordinator-core.md.jinja` | touched | Process text for the new duties | the sections slice 6 names | 6 |
| `docs/security/threat-model.md` | touched | The rows in "Threat-model delta" below | rows | each row's owning slice |

## Shared idioms

| Concern | The one module and helper | Slices that meet it |
|---|---|---|
| Reading per-repo values | `forge_values.read_values(root, required=False) -> dict[str, str]`, which has its own small quote-aware reader; with `required=True` a missing file raises `FileNotFoundError`, and otherwise it returns `{}` | 1, 3, 4, 5 |
| Telling single, primary and companion apart | `forge_values.role(root) -> Literal["single", "primary", "companion"]`: the `role` key, `single` when the file or key is absent; any other value raises `ValueError`; `forge_values.py role` is its CLI face for a workflow | 1, 3, 4, 5 and the donated review-gate workflow |
| Telling whether a string is an `owner/name` repository reference | `forge_values.repo_ref_problem(value) -> str \| None`: the reason it is not one, or None. Each part is ASCII letters, digits, `_`, `.` or `-`; neither starts with `.` or `-`; `..` appears nowhere. The CLI form is `get-repo KEY` (a validated value) | 3, 4, 5 and the donated review-gate workflow |
| Locating the primary checkout | `forge_values.primary_root(root, values_root=None) -> Path`: `FORGE_PRIMARY_ROOT` if set, else `primary_path` resolved against the repo's main working tree (`git rev-parse --git-common-dir`'s parent, so a linked or harness worktree resolves as its main tree), falling back to `root` outside a git checkout | 2, 3, 4 |
| The donated set | `forge_values.donated_paths(primary_root) -> list[str]` and `withdrawn_paths(primary_root) -> list[str]`, both read through `parse_donated_list` from `.forge/donated-files.txt` (a `!<path>` line withdraws a path), refusing absolute paths and `..` | 2, 3, 4 |
| Comparing donated files | `check_donated_files.check(root, session_start) -> list[str]`, built on `differences(companion, primary, paths, withdrawn=())` for working trees (a symlink on either side, git file mode from `lstat`, then bytes; a withdrawn path must be absent); `differences_at(companion, companion_rev, primary, primary_rev, paths, withdrawn=())` for commits, comparing blob id and mode with replace objects off (`--compare-at`, the pre-merge donation check, and `donate.py`'s pre-merge recheck) | 3, 4 |
| Running git | `_git_subprocess.run_git`; a repository reference taken from a file passes `forge_values.repo_ref_problem` first (which refuses a part led by `-`), and `--` precedes the URL | 3, 4 |
| Calling GitHub | `bootstrap.GitHub` (REST over `urllib`, fixed `API` host) | 4 |
| Rendering a per-repo value into shared text | the `repo_value` macro | 1 |

## Module tests (codebase-design)

- **Deletion test.**
  - `forge_values.py`: without it, four callers would each re-parse the values file, and I7 would have no single home. Kept.
  - `check_donated_files.py`: the pre-commit hook, the session-start hook and `donate.py` all need the same comparison. Kept.
  - `donate.py`: nothing else writes to companions. Kept.
  - The registry: `donate.py` and Main Health both read it. Kept.
- **Adapters.** The design adds no protocol or adapter. `bootstrap.GitHub` is reused as is.

## Data and configuration

**`repo_mode`** is a Copier question: `single` (the default) or `multi`. Slice 1 adds it hidden (`when: false`), so tests can pass `--data repo_mode=multi`. Slice 2 makes it asked on `copier copy` and changeable on `copier update`. `multi` renders `forge-companions.json`, `scripts/donate.py`, the seed templates and the macro's pointer form. The template renders `role: 'primary'` into `forge-values.yml` when `repo_mode` is `multi`, and `forge-companions.json`, `.forge/donated-files.txt` and `.forge/companion/` exist only in a multi render, so a single render gains nothing beyond slice 1's files, apart from the `repo_mode: single` line that asking the question adds to its answers file.

**`forge-values.yml`** is rendered in every mode and every repo. It is flat `key: 'value'` lines that `forge_values.read_values` reads (single-quoted, `''` for a quote):

```yaml
role: 'single'            # single | primary | companion
repo_owner: '...'
repo_name: '...'
pmr_ref: '#<n>'           # and arch_ref, ideas_ref, hanging_ref, lfs_ref
setup_command: '...'      # and test_command, lint_command
coverage_floor: '...'
max_module_lines: '...'   # and max_function_code_lines
local_full_suite_script: '...'
local_full_suite_publish_var: '...'
lfs_status_context: '...'
# companion only:
primary_repo: 'owner/name'
primary_path: '../name'
```

In single mode the file exists, but nothing reads it at run time, because single-mode text keeps its literals (I1). It is new in every mode, which is the one allowed exception to I1. Project-wide answers (`owner_timezone`, `max_build_threads`, `working_folder`, `project_name`) never appear in it.

**`forge-companions.json`**, in the primary repo only, is the registry:

```json
{"companions": [{"repo": "owner/name", "path": "../name", "active": true}]}
```

`path` is relative to the primary checkout. `active` decides whether that companion's Main Health runs, since Main Health runs only for repos under active development (stage 2).

**`.forge/donated-files.txt`** holds one repo-relative path per line, with comments starting `#`; a line `!<path>` withdraws a path the primary no longer donates, so a companion's copy is deleted in its own pull request. Initial set:
- `.github/pull_request_template.md`
- `.pre-commit-config.yaml`
- every guard script a donated hook calls, plus `forge_values.py`, `_git_subprocess.py` and `bootstrap.py` (for `parse_answers`);
- `.claude/settings.json`, `.claude/hooks/session-start.sh`, `.claude/hooks/worktree_setup_gate.py`;
- `.github/workflows/tests.yml`, `.github/workflows/review-gate-check.yml`, `.github/workflows/lint.yml`.

Slice 2 settles the exact list from the render, and slice 3's test checks it against the hooks.

Both files are seeded (`template/.forge/forge-overrides.md`, "Seeded files"): a project edits them as data, so registering a companion or adjusting the donated set is not an unlogged override, while a template change still arrives by three-way merge. The donated list is the one seeded file that enables a guard, so dropping a path that upstream's list names needs a log entry for `.forge/donated-files.txt` naming it in backticks; `check_forge_overrides_log.donated_shrink` enforces this against the `donated` list the manifest records from upstream's render. `scripts/test_multi_repo_render.py` registers a companion and edits the donated list, then runs the overrides-log check.

**`FORGE_PRIMARY_ROOT`** is an optional environment variable that overrides `primary_path` for one developer. It is never committed. In CI, `review-gate-check.yml` sets it to a second checkout of `primary_repo` at `main` (a private primary needs the `PRIMARY_READ_TOKEN` repo secret).

## Build versus buy

| New module | Considered | Decision |
|---|---|---|
| `forge_values.py` | PyYAML | Rejected: I6. The file is flat by design, so a 20-line quote-aware reader covers it; `bootstrap.parse_answers` does not undo the quote doubling the template writes. |
| `forge-companions.json` | YAML | JSON, because `json` is in the standard library and the registry is nested. |
| `donate.py` | PyGithub or GitPython; a GitHub Action in each companion that pulls from the primary | Rejected. The libraries break I6. A pull-side Action lets each companion choose when to update, which stage 2 ruled out. `bootstrap.GitHub` and `_git_subprocess` already cover the REST and git calls. |
| `check_donated_files.py` | `filecmp.cmp(shallow=False)`, plus `lstat` file type and exec bit | Chosen. It compares byte for byte from the standard library, so nothing is hand-rolled; a symlink on either side and an exec-bit drift are refused as `differences_at` refuses them. |
| Rule loading in a companion | Parent-directory `CLAUDE.md`, symlinks, `--add-dir`, submodules | Rejected at stage 2 (ADR-0019). The import plus a fallback line is the mechanism. |

## Slice 1: per-repo values leave shared text

**Purpose.** FR-002 and FR-010. Shared forge text must read correctly in any repo, and single mode must not change.

**Requirement IDs.** FR-002, FR-010.

**Files.** `template/scripts/forge_values.py` and its test, `template/forge-values.yml.jinja`, `template/.forge/_macros.jinja`, the 14 value-bearing shared files (seven under `.forge/`, seven skills; `orchestration` and the coordinator skill carry no per-repo answer), `copier.yml` (the hidden `repo_mode`, plus `_exclude` for `_macros.jinja`), `forge-manifest.json`, the deleted `repo-facts.md.jinja`.

**Blocked by.** Nothing.

**Interface.**
- `repo_value(name)` renders `{{ name's value }}` when `repo_mode != 'multi'`. Otherwise it renders the pointer `<key in forge-values.yml>` for the answer's `forge-values.yml` key, from one table in the macro file (a tracker answer such as `post_merge_review_tracker` maps to its `pmr_ref` key). Every per-repo answer has an entry, and a name outside the table fails the render. The raw tracker answers go through the macro too, so a bare tracker number cannot return to shared text. A file imports the macro with `{% from 'template/.forge/_macros.jinja' import repo_value with context -%}`, because Copier's search path is the template repository's root.
- `read_values(root: Path, required: bool = False) -> dict[str, str]` returns `{}` for an absent file and raises `FileNotFoundError` only when `required` is true. It reads the file's own `key: value` lines with a small quote-aware reader (single-quoted with `''`, double-quoted or bare), not `bootstrap.parse_answers`, which would not undo the quote doubling the template writes.
- `role(root) -> Literal["single", "primary", "companion"]` returns `single` when the file or key is absent, and raises `ValueError` for any other value.

**Behaviour.** `repo_mode` is hidden and defaults to `single`, so every call site renders its literal in a normal render.

**Tested through.** Three checks:
- `scripts/test_single_mode_render_unchanged.py` renders the template at `HEAD` and at the merge base with the same answers, then diffs them, allowing only `forge-values.yml`, its reader `scripts/forge_values.py` (both new in slice 1) and the deleted `repo-facts.md`; the answers file's `_commit` and `_src_path` lines are ignored, since they name the template each render came from. Four shipped files also change by necessity: the two shipped guard tests that read a rule sentence accept the multi-mode pointer, the template skills lock records the triage template's new hash, and the coordinator core's two marker words roll (the test checks that nothing else in the core differs).
- `scripts/test_multi_mode_pointers.py` renders with `--data repo_mode=multi` and asserts that no per-repo answer value (sentinel answers that occur nowhere else) appears anywhere under `.forge/` or `.agents/` in the render, that every pointer a shared template asks for is rendered, that every table key is used, and that a name outside the table fails the render.
- `test_forge_values.py` covers absent file, absent key, quoting and an unknown role.

**Guard tests that must go red.** Put a bare `{{ pmr_ref }}` back in any value-bearing shared file: `test_multi_mode_pointers.py` goes red. Make the macro render a pointer in single mode: `test_single_mode_render_unchanged.py` goes red.

**Security.** None. It adds no new input path, and values come from the reviewed answers file.

**UI.** None.

## Slice 2: mode question, registry, manifest and seeds

**Purpose.** FR-001, FR-003 (data half), FR-009.

**Files.** `copier.yml`, the registry template, `template/.forge/donated-files.txt`, the two seed templates, `template/forge-values.yml.jinja` (the role), `forge_values.py` (`primary_root`, `donated_paths`, `registered_companions`, `check_mode_switch`), their tests, and the root-only `scripts/test_multi_repo_render.py`.

**Blocked by.** Slice 1.

**Behaviour.**
- `repo_mode: multi` renders the registry with an empty `companions` list, sets `role: primary`, and renders the seed templates under `.forge/companion/`.
- The seed `CLAUDE.md` holds:
  - the `# Working on <companion name>` heading;
  - the import `@{{ primary_path }}/.forge/entrypoint.md`;
  - the path-resolution rule: "`.forge/`, `.agents/skills/`, `docs/principles.md` and the feature-pipeline tailoring resolve in the primary repo at `{{ primary_path }}`, and so do these shared reference docs: the ten paths the seed names, and the shared doc tooling under `docs/tools/`; every other path resolves in this repo";
  - one sentence: a session-start line beginning `FORGE PRIMARY CHECK FAILED:` is a hard stop;
  - an empty "This repo's own rules" section.
- Changing `repo_mode` from `multi` to `single` while the registry lists any companion fails the update, with a message telling the owner to retire the companions first. A `_tasks` entry runs `python3 scripts/forge_values.py check-mode-switch` on an update to `single`, and Copier then exits non-zero after it has applied the render, so the owner discards the update's changes before trying again.
- `copier update --skip-tasks`, which `forge-sync` uses, skips that task. Slice 6 changes `forge-sync` to run `python3 scripts/forge_values.py check-mode-switch` itself after the update whenever the answers file then records `repo_mode: single`, so the refusal holds on that path too.

**Tested through.**
- A multi render, asserting the files, the role and the seed's import line.
- `test_forge_values.py`: `primary_root` with and without `FORGE_PRIMARY_ROOT`, and `donated_paths` refusing `..`, absolute paths and blank lines.

**Guard test that must go red.** Remove the `..` refusal in `donated_paths`: `test_donated_paths_refuses_parent_segments` goes red.

**Built as.** Four points differ from the first draft of this section:
- The role comes from the template, not from `bootstrap.py`, which runs only on `copy`; `bootstrap.py` is untouched.
- The registry, the donated list and the seed folder have filenames that render empty in single mode, so Copier skips them. I1 gains one exception: the answers file of a single render records `repo_mode: single`, because the question is now asked.
- The seeds are named `CLAUDE.md.seed` and `forge-values.yml.seed`, with no `.jinja` suffix, because Copier would otherwise fill their `{{ key }}` placeholders at the primary's render. `donate.render_seed` fills them by plain substitution (doubling single quotes in a value written into the single-quoted `forge-values.yml`), which keeps `donate.py` standard-library only (I6): `repo_owner`, `repo_name` and `primary_path` from the registry row (`primary_path` being the sibling default `../<primary repo name>` unless the row says otherwise, which is where FR-009's default lives), `primary_repo` from the primary's own `repo_owner/repo_name`, and every other key from the primary's own values as a starting point.
- `CLAUDE.md.seed` carries the forge rules load check section above its import, because `check_forge_entrypoint.companion_problems` requires both canary labels there; `scripts/test_multi_repo_companion.py` runs the real seed through that guard.
- The donated list is the first draft from the render: every shipped hook, workflow and guard script a companion needs. Slice 3's test checks it against the hooks and may shrink it.

**Also tested through.** `scripts/test_multi_repo_render.py` renders both modes and updates a multi render to `single` with and without a registered companion, and to `multi` again with one.

**Security.** It adds the data T-b and T-c rely on. Threat-model rows land in slices 3 and 4.

**UI.** None.

## Slice 3: companion mode in the guards and at session start

**Purpose.** FR-004, FR-007, FR-008, FR-009.

**Files.**
- `template/scripts/check_donated_files.py` and its test;
- `check_forge_entrypoint.py` and its test;
- `template/.claude/hooks/session-start.sh`;
- `template/.pre-commit-config.yaml.jinja` (a `donated-files` hook with `always_run: true`). In companion role, the role gate skips the primary-only hooks: `forge-drift`, `skills-lock`, the sync-duplicates, sync-trust and SDLC-wording checks, `coordinator-core`, `coordinator-core-rotated` and `forge-overrides-log`. A test lists them, and slice 3 settles the exact hook ids from the render;
- every donated guard or workflow that renders a per-repo answer today. That is `check_module_size.py.jinja`, `tests.yml.jinja` and `.pre-commit-config.yaml.jinja`, and slice 3 re-checks the render for others. In multi mode each reads its value from `forge-values.yml`;
- `docs/security/threat-model.md` (B14, T-b, T-e).

**Blocked by.** Slice 2.

**Interface.** `check_donated_files.py [--root DIR] [--session-start] [--values-root DIR] [--print-primary]` (`--values-root` reads the role and primary from another tree's `forge-values.yml`, so a merge gate takes them from `main`; `--print-primary` prints the verified primary's path; the `--compare-at` form is under Shared idioms):
- In single or primary role it exits 0 and prints nothing.
- In companion role it resolves the primary and checks that its `origin` URL names `primary_repo` (`_git_subprocess.endpoints_match`). It then compares every donated path and exits 1, listing each differing path.
- With `--session-start` it first fast-forwards the primary. That happens only when the primary is clean and on `main`, and only with `git fetch origin main` then `git merge --ff-only`. Every failure prints the `FORGE PRIMARY CHECK FAILED: <reason>` line.

**Entrypoint guard, companion role.**
- `CLAUDE.md` must hold exactly one import whose target, resolved against `CLAUDE.md`'s folder, is `primary_root/.forge/entrypoint.md`.
- `.forge/` must hold no files.
- `CLAUDE.md` carries both load-check canary labels above the import, as `CLAUDE.md.seed` does (see the seed bullet under slice 2).
- The primary's entrypoint is checked with the existing `problems` logic.

**Session start, companion role.** The hook runs `check_donated_files.py --session-start`. It then always prints: "Forge rules for this repo live in `<primary_path>/.forge/entrypoint.md`; if they are not already in your context, read that file and every file it imports before any other work." The stage 5 verdict showed that an external import is dropped silently in a session without approval, so this line is required. The hook exits non-zero on a failed check, never zero.

**Built as.** Nine points differ from the first draft of this section:
- `check_donated_files.py` ships in every mode, like `forge_values.py`, and is on the donated list. It compares owner and name only: `primary_problem` also requires the primary's own role to be `primary`, and `repo_slug` ignores the URL's host, so `_git_subprocess.endpoints_match`, which matches commit endpoints, is not used. T46 records the host as a residual.
- The role gate is `forge_values.py primary-only CMD...`, which a multi render prefixes to each primary-only hook's entry; a companion skips the command and a single render has no prefix. The gated ids are `coordinator-core`, `coordinator-core-rotated`, `one-sentence-per-line`, `forge-overrides-log`, `skills-lock` and `guard-script-tests`. `one-sentence-per-line` and `guard-script-tests` were not in the first draft's gated set. The latter is gated because a companion holds none of the guard tests, so `run_guard_tests.py` finds none and fails; it left the donated list with it. `forge-drift` and the sync and wording checks are not pre-commit hooks in the render, so they need no gate. `scripts/test_multi_repo_companion.py` holds the gated set, and that every other hook's script is donated (open item 2).
- `check_threat_model_citations.py` returns clean for a companion with no threat model, because a companion owes none. It still checks one that has a model.
- `forge_values.py get KEY` lets the donated `tests.yml` read each repo's own commands; its comment and `check_module_size.py`'s caps read the values file in a multi render, so every donated file renders byte-identically for any repo (`test_multi_repo_companion.py` renders two repos and compares).
- `--session-start` prints the fallback line itself, and names `FORGE_PRIMARY_ROOT` when that is set; the hook only runs it, and exits 1 when the check fails.
- The two shipped guard tests that read a rule sentence now compare the values file with the answers file in a multi render, instead of skipping.
- `differences_at(companion, companion_rev, primary, primary_rev, paths)` is the commit-reading form the pre-merge donation check calls through `--compare-at`; it compares blob id and mode, so a symlink or exec-bit difference the bash loop missed is refused, and the wrapper fetches the primary's `main` first.
- `differences(companion, primary, paths)` takes the donated paths, read once by `check`, instead of the two-argument form the module map names; `check` is called by `main` and the hooks, and `donate.py` runs `differences_at` on the clone's `HEAD` against the primary's reviewed commit, and reads every donated file and seed from that commit, never the working tree (see Built as, slice 4).
- Every companion-role failure leads with `FORGE PRIMARY CHECK FAILED:`, on stdout: the entrypoint guard prints its first companion error that way, and the session-start hook fails closed when a companion lacks `check_donated_files.py`. A donated `tests.yml` step fails when `get` finds no value, rather than running an empty command.
- The slice writes B14, T46 and T47 in its own PR, as this section says; the `security-docs` terminal-slice procedure would fold them after the last slice instead.

**Guard tests that must go red.**
- Drop the `origin` check: `test_wrong_origin_fails` goes red.
- Turn the byte compare into a size compare: `test_same_size_different_bytes_fails` goes red.
- Let the entrypoint guard accept a local `.forge/` in companion role: `test_companion_with_local_forge_fails` goes red.
- Remove the fallback line: `test_session_start_prints_fallback` goes red.

**Security.** It writes B14, T-b and T-e (see "Threat-model delta"). No runbook: a failed primary check is a loud operational stop, not a security incident.

**UI.** None.

## Slice 4: `donate.py`

**Purpose.** FR-003, FR-005, FR-006.

**Files.** `template/scripts/donate.py` (rendered only in multi mode) and its test, `docs/security/threat-model.md` (B13, T-c, T-d, T-g), `template/instructing-agents.md` (the companion setup paragraph below).

**Blocked by.** Slices 2 and 3. The PR it opens relies on slice 3's check.

**Interface.** `python3 scripts/donate.py init <owner/name> --ticket N [--path P]`, `push --ticket N` and `check`.

- **`init`:**
  - refuses a repo already in the registry;
  - adds the registry row;
  - renders the six seeds for that repo (`CLAUDE.md`, `forge-values.yml` and the four per-repo `docs/agents/` docs), with `primary_path` computed as the primary checkout's path relative to the companion's `P`;
  - donates the seeds and the donated set as one PR, using the `push_one` path below;
  - commits the registry row on a new branch `register-companion-<name>` of the primary, cut from the clean `main` and leaving `main` untouched, for the caller to push and open through its normal PR;
- prints the companion setup note, which `instructing-agents.md` also carries. A developer working inside a companion approves its external imports once, through the harness's own prompt or settings toggle. The alternative is to start sessions from the folder that holds the sibling checkouts, where the import is not external. `donate.py` never edits a developer's harness settings itself, because pre-approving external imports on someone's behalf would switch off the harness's own guard against imported text (see the research file beside ADR-0019).
- **`push`**, for each registry row, `push_one`:
  1. clone the companion into a temporary directory, with a token from the environment, through `_git_subprocess.authenticated_url`;
  2. if every donated file already matches and no withdrawn path is present, record `unchanged` and stop;
  3. when a donated file differs, create the branch `forge-donation/<primary short sha>`, copy only the manifest's paths, and commit under the harness's non-personal bot identity with a message naming the primary commit and the ticket;
  4. push the branch and open a PR whose body carries the PR template's fields: `Ticket:` points at the primary-repo ticket, `Policy:` at the primary commit, and `Review:` records "donation; reviewed once in the primary repo (SDLC-124)";
  5. wait for the `donated-files` check by running `check_donated_files.py` against the clone (the companion has no CI to wait on);
  6. merge with squash;
  7. when a withdrawn path is still present, fetch the companion's `main`, remove exactly those paths (each through `inside`) on `forge-donation/<sha>-withdraw`, open and merge a second PR the same way, only after the copy PR has merged;
  8. record `merged`, or `failed: <reason>`.

  An exception in one companion is caught and recorded, and the loop goes on. After the loop it prints one line per companion, and exits 1 if any row failed (FR-006).
- **`check`** is read-only. It runs step 2 for every row and prints `differs` or `matches`.

**Constraints.**
- It writes only paths from `donated_paths` or the six seeds, and only to repos in the registry.
- It never pushes to `main`.
- It never prints the token.
- It deletes the temporary clone in `finally`.

**Tested through.** A fake `GitHub` and a local bare repo standing in for a companion:
- a two-companion run where the first fails at clone and the second merges, asserting exit 1 and both lines;
- an unchanged companion, asserting no PR;
- a manifest naming `../x`, asserting refusal before any write.

**Guard tests that must go red.**
- Remove the per-companion `try`: the two-companion test goes red.
- Remove the path filter: `test_writes_only_manifest_paths` goes red.
- Push to `main` instead of a branch: `test_never_pushes_main` goes red.

**Security.** It writes B13, T-c, T-d and T-g. No runbook, for the same reason as slice 3.

**UI.** None.

**Built as.** Twelve points differ from the first draft of this section:
- The four per-repo `docs/agents/` docs (`lessons.md`, `operational-constants.md`, `testing-tools.md`, `requirement-coverage.md`) are push-once seeds beside the other two, each a byte copy of the shipped doc; the seed source is always the shipped file under `.forge/companion/`, never the primary's own copy, which holds the primary's content. `push_one` creates the seed's parent directory first, because a fresh companion has no `docs/agents/`.
- `bootstrap.py` is role-aware: in a companion it takes the repository and the recorded tracker numbers from `forge-values.yml` (`REF_KEYS` maps each tracker to its `*_ref` key), creates the companion's labels and trackers, writes each number back as `#<n>`, never touches `.copier-answers.yml`, and refuses `--from-copier` and `--refresh-manifest`. The values seed leaves the five `*_ref` keys empty, and `init` prints `BOOTSTRAP_NOTE` telling the developer to run it.
- The script's file name is the Jinja conditional `{% if repo_mode == 'multi' %}donate.py{% endif %}`, so only a multi render holds it, and `test_donate.py` loads it through a `SourceFileLoader`. `scripts/test_multi_repo_render.py` checks that a multi render's copy runs.
- The companion setup paragraph is the section "Adding a companion repository" of `template/instructing-agents.md`, renamed `.md.jinja` so only a multi render carries it (I1). It also says how to run `check` and `push`.
- A run refuses to start unless the primary checkout is a clean `main` of a primary-role repo, so only reviewed content is donated, and `push` and `init` need `GITHUB_TOKEN` (`check` does not).
- Step 5 runs `check_donated_files.differences_at` on the clone's `HEAD` against the primary's reviewed commit, not the full `check`, which resolves its primary from the companion's own values file. The primary's origin was never at stake there.
- `init` also refuses a companion that already holds one of its seed files or a path the donated list withdraws, before any pull request opens, and adds the registry row only after its pull request has merged, so an `init` that failed before that merge can simply be rerun (one that failed after it, while writing the registry row, prints the row to add by hand). `init` never runs the withdrawal step, and its refusal reads the companion's `main`, the branch the donation targets, not its default branch.
- `push` force-pushes only its own `forge-donation/<sha>` branch, so a rerun after a failed merge reuses the branch and any open pull request. `check` exits 0 for `differs` and 1 only for a companion it could not read.
- The pull request body's fields are the primary's own template fields, with `Ticket:`, `Policy:` and `Review:` filled as above and `n/a (donation from the primary repo)` elsewhere, so it passes the companion's template-field check. Its `Review:` line is `donation; reviewed once in the primary repo (SDLC-124)`, built from the constants `check_review_gate.py` defines (as is the branch prefix), which the checker accepts in the donation shape only; `push` still checks the byte identity itself before its merge, and the companion's donated pre-merge script checks it for any other merge.
- A companion holds no `.forge/`, so `check_review_gate.py` in the companion role reads the primary's `.forge/model-tiers.md`, found through `primary_path`. `check_review_gate.py` also accepts a donation's `Review: donation; ...` line, but only in the companion role, from a `forge-donation/` head branch (passed by the workflow only for a same-repo head), with every changed file on the primary's donated list, listed or withdrawn. `check_review_gate_premerge.sh` is donated: one role-aware script that, in a companion, skips the primary-only overrides step, reads the tiers and donated list from the primary's `origin/main` and byte-checks a donation's files against it and requires each withdrawn path to be absent.
- `init` and `push` refuse to run without `--ticket`, so every donation pull request's `Ticket:` points at the primary-repo ticket (ADR-0019: every merge is backed by a ticket and a pull request).
- The values seed copies the primary's own commands and caps as a starting point, so T-g's control ("seeds name only the primary repo and its relative path") is softened to that and recorded as T51's residual; its tracker references are empty, filled by the companion's own `bootstrap.py`.
- The path filter has two layers, the copy loop over the manifest and the `git add` pathspec, and each has its own guard test, so `test_writes_only_manifest_paths` alone is not the evidence for either.
- `active: false` does not stop a donation, since `active` only gates Main Health (slice 6). The seed comment that quoted `{{ key }}` was reworded, because the push-once renderer refuses an unknown placeholder. T-c, T-d and T-g are T49, T50 and T51.

## Slice 5: the `Policy:` line

**Purpose.** FR-011.

**Files.** `template/.github/pull_request_template.md.jinja` (the line, multi mode only), `template/scripts/check_review_gate.py` and its test.

**Blocked by.** Slices 1 and 2: `role`, and the multi-only render that `repo_mode` controls.

**Behaviour.**
- When `role` is `primary` or `companion`, the field check requires `Policy:`.
- `POLICY_RE = r"^Policy:\s*(?P<repo>[^\s@]+)@[0-9a-f]{7,40}\b"`, with the repository checked by `forge_values.repo_ref_problem`.
- In single role the line is absent, and its absence is not a failure.

**Guard test that must go red.** Two removals, each with its own red test. Drop the single-role short circuit in `policy_failures`: `test_single_role_needs_no_policy` goes red (it now fails for a missing `Policy:`). Make the check always pass: `test_companion_role_requires_policy` goes red (a body without `Policy:` now passes).

**Security.** It writes T-f.

**UI.** None.

**Built as.** Five points differ from the first draft of this section:
- `check_review_gate.py` gains `--values-root DIR`, defaulting to the parent of the script's directory, and reads the role through `forge_values.role`. A values file with no importable reader, or an unreadable one, fails the run rather than grading it as single.
- The role must not come from the PR head. `check_review_gate_premerge.sh` therefore fetches `forge-values.yml` and `scripts/forge_values.py` from `origin/main` into its scratch directory (only when `main` holds a values file) and passes `--values-root`; the workflow runs the checker from the base checkout, so the default root is already the base.
- `template/scripts/jinja_paths.py` gains `render_pr_template(multi=False)`, so the gate tests grade both the single and the multi render of the template.
- This repository is single, so its root copies of `check_review_gate.py` and `check_review_gate_premerge.sh` are byte copies of the template's, with an override entry, and the root PR template is unchanged.
- T-f is T48 in the threat model; the check is format-only (§8 records that the sha is not verified).

## Slice 6: process text

**Purpose.** FR-012, plus the duties ADR-0019 names. No new code.

**Files and changes.**
- **`template/.forge/never-default.md`:** one paragraph. The layers are forge, then the primary repo's project rules, then a companion's own `CLAUDE.md`. A narrower layer may add rules, and may override a broader layer's Default only as a recorded departure. It never overrides a Never.
- **`watch-main-ci`:**
  - only the primary runs the drift check and `forge-sync`;
  - the primary's Main Health runs `donate.py check`, then `push` when anything differs, on every firing;
  - a companion's Main Health runs only while its registry row says `active: true`.
- **`implement-with-merge`:** when a merged primary PR touched a donated path, run `donate.py push --ticket <ticket>` as a closing step and report its result line.
- **`forge-sync`:** after a sync PR merges in a multi-mode primary, run `donate.py push`. After its `copier update --skip-tasks`, which skips the multi-to-single refusal task, it also runs `python3 scripts/forge_values.py check-mode-switch` when the answers file then records `repo_mode: single` (slice 2).
- **`feature-pipeline` and `to-tickets`:**
  - a slice may be a ticket in another registered repo, linked as a sub-issue (GitHub allows cross-repo sub-issues);
  - its blocking edges are written as `owner/name#N`;
  - job (b) reads terminal-slice state across those repos;
  - each repo's own post-merge review covers its slices;
  - stage 8 is scoped to the touched files in whichever repo holds them.
- **`release-notes`:** a companion release's "For integrators" section records the primary commit in force at the tag (SDLC-124).
- **Lead and primary:** the coordinator skill's "Composing the project instructions" section, `coordinator-core.md.jinja`'s project-instructions bullet, the snippet and `instructing-agents.md` say that a companion is never the lead, and that a coordinator serving one multi-repo project leads from its primary repo.
- **Threat model:** write T-a and its §10 accepted-risk entry, quoting the owner's stage 2 words, plus the T13 note. Re-read the rows that slices 3 to 5 wrote.

**Blocked by.** Slice 4, whose `donate.py` commands the skills cite, and slice 5, whose `Policy:` line the skills cite.

**Tested through.** `check_forge_entrypoint` and `one-sentence-per-line` on the rule file, and the process-map hooks for the skills.

**Guard test.** None: this slice is prose, and the review gate checks it. FR-012 therefore has review-only coverage, as for any rule text.

**Security.** It writes T-a, as above.

**UI.** None.

**Built as.** Four points differ from the first draft of this section:
- The text is plain, not gated by `repo_mode`: each added passage opens "In a multi-repo project" or "In a multi-repo primary", so a single render's shared files change only by those sentences.
- `watch-main-ci` gains a section "Several repos in one project", and `forge-sync` runs `check-mode-switch` after `copier update` when the answers file records `repo_mode: single` (the command alone refuses whenever a companion is registered, so it is gated on the mode as the `_tasks` entry is), and `donate.py push` after the sync PR merges.
- The lead-and-primary sentence is in the coordinator skill, the core's project-instructions bullet, the snippet's source-repo step and `instructing-agents.md.jinja`; the template core's two marker words rolled, the root core got only the new words, and `coordinator-core.lock.json` was refreshed.
- T-a is T52 in the threat model; the rows of its sections 4, 9 and the T48 and T50 residuals that the text makes untrue were updated with it, and the two section 8 rows it closes were removed.

## Threat-model delta

Each row is written by the slice named against it, at design-tier, using `security-docs` delta mode.

| ID | Slice | Boundary, STRIDE | Threat | Controls | Residual |
|---|---|---|---|---|---|
| B13 Donation | 4 | new boundary | From the primary repo's Main Health or merging session to each companion. Donated files, seeds and PRs cross it, under a credential that can write to every companion | `donate.py`'s path and registry filters; PR-only writes | n/a |
| B14 Reference | 3 | new boundary | From the primary checkout into a companion session. Instruction text the agent follows, and hook scripts run on every commit and session start, cross it | Session-start origin check; byte-identity check | n/a |
| T-a | 6 | B14, Tampering | A bad merge to the primary repo takes effect in every companion at its next session, with no review in the companion | The primary repo's full review gate and post-merge review; `Policy:` line | Medium. Accepted in §10, by the owner's stage 2 decision that a change takes effect everywhere at once |
| T-b | 3 | B14, Spoofing | `primary_path` or `FORGE_PRIMARY_ROOT` points at another checkout, whose hooks and rules the companion then runs | The `origin` check against `primary_repo` | Low |
| T-c | 4 | B13, Elevation of privilege | `donate.py`, or its credential, writes outside the donated set or outside the registry | Manifest-only paths, refusing `..` and absolute paths; registry-only repos; never `main`; tests red with each control removed | Low |
| T-d | 4 | B13, Denial of service | A partly failed donation leaves some companions mismatched, and their sessions stop | Loud failure (FR-006); idempotent re-run; the Main Health backstop | Low |
| T-e | 3 | B14, Denial of service | An external import is skipped without approval, so a companion session runs without the forge rules | The fallback line on every session start; the documented one-time approval, or starting from the parent folder | Low, once both are in place |
| T-f | 5 | B13/B14, Repudiation | No one can tell which policy version governed a companion change or release | The `Policy:` line; release notes record the primary commit (SDLC-124) | Low |
| T-g | 4 | B13, Information disclosure | Donated or seed text carries the primary repo's private content into a more public companion | Only forge-generic files are donated; seeds name only the primary repo and its relative path; referenced material is never copied | Low |

## Test matrix

| Requirement | Slice | Test |
|---|---|---|
| FR-001 | 2 | multi render asserts the registry, the role and the seeds |
| FR-002 | 1 | `test_single_mode_render_unchanged.py` |
| FR-003 | 2, 4 | the `donate.py init` test against a bare repo |
| FR-004 | 3 | entrypoint guard companion tests; `test_session_start_prints_fallback` |
| FR-005 | 4 | the `push` test against bare repos |
| FR-006 | 4 | the two-companion failure test |
| FR-007 | 3 | the `donated-files` hook tests |
| FR-008 | 3 | session-start tests: missing, wrong origin, dirty, off `main`, differing file |
| FR-009 | 2 | `primary_root` tests |
| FR-010 | 1 | `test_multi_mode_pointers.py` |
| FR-011 | 5 | `check_review_gate` role tests |
| FR-012 | 6 | review |

## Open items the implementer must re-verify

1. The import-loading facts are in `docs/adr/0019-multi-repo-projects-share-one-engineering-management-system.research.md`, read from one version of the harness's loader. Before slice 3 merges, re-read the "Import additional files" section of the current Claude Code memory docs. If an external import now loads without approval in a headless session, the fallback line stays anyway, because it costs one line.
2. The exact donated list in slice 2 comes from the render: every hook entry's script must be in it, and slice 3's test checks that.
3. GitHub's cross-repo sub-issue support for slice 6. If the REST call refuses a cross-repo child, fall back to a task-list link in the tracker body and say so in that slice's PR.
4. Whether the companion has CI that runs `check_donated_files.py`. `donate.py` runs the check itself either way.
5. **Unverified:** whether an agent actually follows the fallback line and reads the entrypoint when the import was skipped. Slice 3's test only proves the line is printed. The first real push-initialise checks it: in a headless session started inside a fresh companion with no approval set, ask the agent to name a rule from `.forge/never-default.md`. Record the result on the tracking issue, and raise it as a finding if it fails.
