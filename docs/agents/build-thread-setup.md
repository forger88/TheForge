# Environment setup by ticket scope

The canonical recipe for setting up a build thread's environment, kept in the repo so it survives losing any working folder.
Every build thread's brief points here (`.agents/skills/build-thread-brief/SKILL.md`), and the Main Health thread's shared setup builds on it (`.agents/skills/watch-main-ci/SKILL.md`).
Don't keep a second copy anywhere else.
Fill in each scope at stage 0, once the stack is settled, and keep it checked against a passing full-suite run.

Run everything from a fresh `git worktree` cut from `origin/main` (`implement-with-merge` step 1).

## Every ticket

- Create the ticket's worktree with `python3 -I scripts/worktree_setup.py <branch-name>` (`implement-with-merge` step 1), which fetches `origin/main`, creates the worktree, and symlinks the installed, git-ignored dependency directories `scripts/worktree_shared_paths.txt` names, so the ticket starts without reinstalling them. Stage 0 fills that file in with this project's own shared-dependency paths. A ticket that changes a dependency pin passes `--no-shared-paths` and installs fresh in its own worktree instead of reusing the primary checkout's copy.
- The pre-commit hook is the one piece of setup every ticket needs, because it enforces the lint gate on whatever the commit touches: `pre-commit install --install-hooks`, after installing the pinned `pre-commit` from the project's dev requirements.
  Check it is installed with `test -f "$(git rev-parse --git-path hooks/pre-commit)"` (a bare `.git/hooks/pre-commit` path misses the hook in a linked worktree, where `.git` is a file); never commit with `--no-verify`. (`worktree_setup.py` installs a missing hook when `pre-commit` is on `PATH`, and otherwise exits non-zero without reporting the worktree ready.)
  To see where a commit's hook time goes, run `python3 scripts/hook_timings.py --from-ref <commit>^ --to-ref <commit>` in a throwaway worktree; it prints and can write a ranked per-hook report to attach to a merge report.
  It is for profiling, not a per-commit step, because it re-runs every hook.
- In a fresh cloud sandbox this repository's `check-render` hook needs four steps, and its failure messages name only the last one; do them once per sandbox, before the first commit, because every failed commit attempt re-runs the whole hook set.
  1. `pip install -r requirements-dev.txt`, which pins copier (and its locked transitive dependencies) at the exact version this repository's renders and render tests are checked against; never a bare `pip install copier`. A version move is its own ticketed PR: edit `requirements-dev.in`, then recompile with `uv pip compile --universal --python-version 3.12 requirements-dev.in -o requirements-dev.txt`.
  2. `bash scripts/install-doc-build-tools.sh`, which installs the pinned pandoc and d2 and needs Linux x86_64 with `dpkg-deb`.
     Then put `~/.local/bin` on `PATH`, and do not put a virtualenv's `bin` first, because its python lacks PyYAML and the guard tests then fail with import errors.
  3. `pip install -r docs/tools/requirements.txt` into the system python, which carries `vl_convert` and the pinned renderer.
  4. Commit from a clone that has an `upstream` remote naming `forger88/TheForgeStaging`, which the "not a raw clone" hook (`scripts/check-not-raw-clone.sh`) checks and tells you how to add.
     A build thread found that `check-render` failed when run from a `git worktree` because copier skipped `_commit`, and that a stray `template/scripts/__pycache__` file whose name contains a Jinja `{% if %}` broke the render (the ticket's report, not reproduced here), so if the render fails from a worktree, commit from the main clone and delete the stray file.
- Beyond the hook, **set up only what the ticket's own scope needs**.
  A plain prose-only doc edit (no script to run, no regenerated file, no test) needs nothing beyond the standing pre-commit hook.
  An edit to a document the `doc-consistency` hook's `files:` pattern in `.pre-commit-config.yaml` covers (once the project has run `doc-build-setup`) needs scope (d)'s document toolchain too, because that hook fails without it.
- The project's one-command setup is `pip install pre-commit==4.3.0 && pre-commit install --install-hooks`.
  Make it idempotent, quiet (short status lines, with full output written to a git-ignored log directory), and split by scope, so a build thread can install only what it needs.

## Scope (a): one component, no services

- What to install: (set at stage 0).
- Run only the test files near the change, with coverage limited to the touched modules, for example `pytest tests/test_<area>.py --cov=<package>.<module> --cov-report=term-missing`.
- Skip the full suite (`python3 scripts/run_guard_tests.py -s scripts -p 'test_*.py' && python3 scripts/run_guard_tests.py -s template/scripts -p 'test_*.py'`), integration suites and end-to-end tests unless the ticket says otherwise.

## Scope (b): needs local services (a database, a broker)

- What to start, and how: (set at stage 0).
- Shared services may be started, never stopped, and never mutated by hand (`.agents/skills/post-merge-review/SKILL.md`, "Operational safety rules").
- A destructive check (a schema mutation to prove a guard goes red) runs only against a private, throwaway instance (`.agents/skills/tdd/SKILL.md`, "Guard-removal verification").
- If a system package the service needs is missing from the container, install it, and say so in the PR rather than skipping the tests silently.

## Scope (c): end-to-end

- How to bring the stack up and down: (set at stage 0).
- Run only the spec files the change touches, and repeat one file several times to check for flakes rather than running the whole suite.
- Nothing in an end-to-end run may call a paid external service without the owner's explicit, per-run approval.

## Scope (d): generated docs

- What regenerates which built document, and the pinned tools it needs: (set at stage 0, if the project builds any documents).
  The tools are listed in `docs/development/documentation-build.md` and pinned by `docs/tools/document-build.json`'s `toolchain`; the `doc-consistency` hook needs them as well as the build.
