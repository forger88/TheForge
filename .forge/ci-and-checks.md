# CI, checks and the lint gate

## Don't manually trigger CI runs

Do not manually trigger or re-run CI workflows (a manual dispatch, a re-run of a failed run) unless the owner explicitly says to.
CI minutes are expensive, and the Main Health thread already watches `main` and reports a red build.
Every check workflow under `.github/workflows/` is triggered by manual dispatch only, except `review-gate-check.yml`, which runs on every pull request because it reads only the PR's body and changed-file list.

Two exceptions belong to the Main Health thread alone, and cover no other agent and no extra run:

- **The scheduled full pass.** The owner's standing schedule has it dispatch every check workflow on `main` (twice a day by default), only if something has merged since the last pass.
- **A single re-run** when a failure looks infrastructural or possibly flaky.

The gap between passes has no real-CI signal, so `scripts/local-full-suite.sh` is this project's own local stand-in for it: project-owned, not generated, and its purpose, schedule and evidence format (`watch-main-ci`'s Routine 2) are a stage 0 task, not something left for Main Health to notice is missing.
When the stand-in's name or publish switch differs from the defaults, stage 0 sets the `local_full_suite_script`/`local_full_suite_publish_var` answers the same way as `coverage_floor` below (`copier update --trust --defaults --skip-tasks --vcs-ref <_commit> --data local_full_suite_script=<path> --data local_full_suite_publish_var=<VAR>`), rather than hand-editing `watch-main-ci`'s table row.
A change of answer that leaves `_commit` where it is also rebuilds the manifest, with `python3 scripts/bootstrap.py --refresh-manifest` under a `### `forge-manifest.json`` entry in `docs/forge-overrides.md`, because the overrides-log check fails a manifest that records other answers.

The project's CI mode is the owner's decision, set at stage 0 and changed the same way: `copier update --trust --defaults --skip-tasks --vcs-ref <_commit> --data ci_mode=<actions|local>`, with the manifest rebuild above.

## A ticket's own checks (Default)

An implementation ticket's standing merge gate: run the test files near the change, keep coverage of the touched modules from dropping, clear the review gate (`.forge/review-gate.md`), and self-merge.
Never write a ticket's "done" criteria as "dispatch CI", "link a green run", "run the full suite", or "wait on a review beyond the standing gate": those spend CI minutes or human time budgeted only for Main Health's scheduled passes and the standing review gate.
A specific brief or the owner can ask for a real CI run or extra review on a specific ticket when the work genuinely needs it, such as a migration only a real database can validate, but only explicitly on that ticket.
`to-tickets` and `triage` phrase checks as "run the tests near the change; coverage of touched modules must not drop".

## The coverage floor is part of finishing a PR

The main test suite has a coverage floor (92%, the `coverage_floor` answer in `.copier-answers.yml`, which stage 0 sets from a measured baseline), enforced by the suite's own configuration whenever the full suite runs.
The floor only ratchets up: raising it needs no approval, lowering it needs the owner's.
A change to the floor changes the suite's configuration and that answer in the same PR (`copier update --trust --defaults --skip-tasks --vcs-ref <_commit> --data coverage_floor=<n>`, with `_commit` from `.copier-answers.yml` so the TheForge version does not move).
A change of answer that leaves `_commit` where it is also rebuilds the manifest, with `python3 scripts/bootstrap.py --refresh-manifest` under a `### `forge-manifest.json`` entry in `docs/forge-overrides.md`, because the overrides-log check fails a manifest that records other answers.
`scripts/test_coverage_floor_answer.py` holds this sentence's percentage equal to the answer, as `scripts/test_check_module_size.py` holds the size caps; the suite's configuration file is stage 0's choice and not in the template, so keeping that third value in step stays a PR-process duty, not a mechanical check.
`--defaults` is required non-interactively: without it Copier re-asks every other question and, with no TTY, dies with `EOFError`; with it, every other answer keeps its value from `.copier-answers.yml`.
The full suite runs on Main Health's schedule, not per PR, so a PR protects coverage locally: one that adds code with real decisions (branches, error handling, retries, state transitions) tests those paths itself and checks coverage of the modules it touched before merging.
A coverage regression on `main` is a gate outage for everyone else's PRs, not a minor clean-up.

## Lint is enforced by the pre-commit hook, not CI

The git pre-commit hook (`.pre-commit-config.yaml`) is the real lint gate.
Install it once per clone with `pre-commit install --install-hooks` (the session-start hook does this where the harness runs it), and check it is installed (`test -f "$(git rev-parse --git-path hooks/pre-commit)"`, which also works in a linked worktree, where `.git` is a file) before assuming it ran.
Never commit with `--no-verify` to get past it: fix what it flags.

A hook makes no network call (Default): one that compares against the default branch reads the `origin/main` ref already in the clone (`git show origin/main:<path>`), and skips with a one-line note when that ref is absent.
A script a hook runs may make network calls only in a subcommand the hook never invokes.
Guard this with a test that scans every local hook's script for the network shapes (a `git fetch`, `clone`, `ls-remote` or `pull`, a `gh api` call, an HTTP client call) and fails on one.
Every guard-test entry runs through `scripts/run_guard_tests.py`, which points git at a throwaway config so a test whose git call strays onto a real remote fails within seconds, offline, instead of hanging on a credential prompt.

The project's own commands, set at stage 0:

- setup: `pip install pre-commit==4.3.0 && pre-commit install --install-hooks`
- full test suite: `python3 scripts/run_guard_tests.py -s scripts -p 'test_*.py' && python3 scripts/run_guard_tests.py -s template/scripts -p 'test_*.py'`
- lint and format check: `pre-commit run --all-files`

## Committed screenshots are regenerated by Main Health (Default)

A project that commits generated screenshots sets the `screenshot_refresh_command` answer to the command that regenerates them, and leaves it empty otherwise, which keeps this rule inert.
Main Health runs that command after a full local run, refreshes the screenshots through one ordinary PR when any changed, and release prep refuses to continue while they are stale (`.agents/skills/watch-main-ci/SKILL.md`, "Refreshing screenshots"; `.agents/skills/release-notes/SKILL.md`, step 0c).
A PR that changes what users see still updates the user guide and whatever defines its screenshots in the same PR, but never runs the refresh command or hand-edits a committed screenshot.
The project's own local full-suite script must write the `local-full-suite-screenshots` marker line into its evidence comment, or release prep stops at `SCREENSHOTS-UNKNOWN`.
Set the answer with `copier update --trust --defaults --skip-tasks --vcs-ref <_commit> --data screenshot_refresh_command='<command>'`, with `_commit` from `.copier-answers.yml` so the TheForge version does not move.
A change of answer that leaves `_commit` where it is also rebuilds the manifest, with `python3 scripts/bootstrap.py --refresh-manifest` under a `### `forge-manifest.json`` entry in `docs/forge-overrides.md`, because the overrides-log check fails a manifest that records other answers.

## Operational constants

`docs/agents/operational-constants.md` inventories the project's limits, intervals and tuning values, saying which are deploy-time configuration and which are deliberately hardcoded invariants; a PR that adds or changes one updates it in the same PR.

## Deployment configuration lives in the repo (Never)

The project's deployment and environment configuration (configuration defaults and templates, images, the devcontainer, workflows) lives in this repo.
No agent changes a running deployment's configuration in place; any change is a ticketed PR to the repo's own file, redeployed from there.
