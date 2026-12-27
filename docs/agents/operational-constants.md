# Operational constants

An inventory of the project's limits, intervals and tuning values (byte caps, rate limits, timeouts, retry counts, page sizes, budgets), split into what is deploy-time configuration and what is a deliberately hardcoded invariant.
A PR that adds or changes such a value updates this file in the same PR (`.forge/ci-and-checks.md`, "Operational constants").

## Why this file exists

A limit scattered as a literal across the code is invisible to the operator who has to tune it and to the reviewer who has to check both sides of it (`self-review` core item 3).
One inventory makes every value findable, says which ones an operator may change, and records the invariants that tie values together so an override can't silently break them.

## Configurable

Every value here has a typed configuration field, one committed default in the project's default configuration file, and (where the project supports them) an environment-variable override.
The default lives in exactly one place; code never carries a second fallback default of its own.

| Config path | Environment override | Default | What it bounds, and any invariant tying it to another value |
|---|---|---|---|
| `<section>.<key>` (example: `exports.max_rows`) | `<ENV_NAME>` (example: `EXPORTS_MAX_ROWS`) | `<value>` (example: `50000`) | One sentence on what it bounds and where it is enforced (example: rows per export file; the export writer stops and reports truncation above it). |

Where two values must hold a relation (one at most another, one fitting inside a transport limit set elsewhere), the configuration loader refuses to start when an override breaks it, and the row above says so.
Where a value must be mirrored somewhere the loader can't reach (a client-side copy, a container start command, a reverse proxy's body limit), the row names the mirror, and the drift risk is listed under "Known gaps" below.

## Hardcoded

Values that are protocol or domain invariants rather than tuning knobs, with the reason each stays out of configuration.

| Constant | Where | Value | Why it is not configurable |
|---|---|---|---|
| `<NAME>` (example: `INVOICE_NUMBER_WIDTH`) | `<module>` | `<value>` (example: `10`) | One sentence (example: fixed by the external format partners parse). |
| `BOUND_SECONDS` | `template/scripts/test_run_guard_tests.py` | `5` | The bound a stray network call in a guard test must fail within; a test-only tuning value, not shipped behaviour. |
| `MIN_UNIT_TESTS` | `scripts/run_guard_tests.py` (root and `template/`) | `5` | The smallest value the per-unit test limit can take (a unit may still hold fewer); each unit pays an interpreter start and a module import, so smaller units cost more than they save. |
| `UNITS_PER_JOB` | the same two scripts | `8` | Units planned per worker, so a slow unit rebalances across workers instead of leaving one idle. |
| `UNIT_TIMEOUT` | the same two scripts | `3600` seconds | How long one unit may run before it fails the run, so a hung test cannot hold a hook for ever. |
| `GUARD_TEST_JOBS` / `--jobs` | the same two scripts | `os.cpu_count()` | The number of concurrent test processes; `1` keeps the serial path. Unset, it is one per core. |
| `PASS_RECORD_MAX_AGE_DAYS` | `scripts/select_guard_tests.py` (root and `template/`) | `14` | Age after which a stored guard-test pass record is pruned, bounding the cache directory; a stored pass is also keyed to its UTC date, so a record is never reused on another day. |
| `http.lowSpeedTime` (with `http.lowSpeedLimit=1000`) | `implement-with-merge` step 3's fetch of `origin/main` | `10` | Abandons a stalled fetch after ten seconds so the merge step falls back to the local `origin/main` ref; mirrored in the command text, not read from configuration. |
| `PREMERGE_MERGEABLE_WAIT` (environment override of the same name) | `scripts/check_review_gate_premerge.sh`, `template/scripts/check_review_gate_premerge.sh` | `120` seconds | How long the pre-merge check waits for GitHub to compute the PR's mergeable state before stopping with an instruction; an environment default in the script, not read from configuration. |
| `PREMERGE_MERGEABLE_INTERVAL` (environment override of the same name) | the same two scripts | `10` seconds | The pause between those polls; must be a positive whole number of seconds, so a zero cannot spin without sleeping. |
| `CROSS_PR_HORIZON` | `scripts/check_review_gate_premerge.sh`, `template/scripts/check_review_gate_premerge.sh` | `20` | How many of the most recently updated closed PRs the pre-merge check reads when it looks for a reused Standards or Spec sub-agent id; a reuse beyond it is seen only by the post-merge review. |
| Lane chain page size | the same two scripts | `100` | How many closed PRs the pre-merge check reads when it walks a small-fix lane chain back to its original; a chain longer than the page is not followed. |
| `LANE_MAX_LINES` | `template/scripts/check_review_gate_lane.py` | `80` | Changed lines outside test files a small-fix lane PR may carry before it takes the ordinary full gate. |
| `LANE_MAX_AGE_DAYS` | `template/scripts/check_review_gate_lane.py` | `14` | How recently the original change must have merged for a small-fix lane PR to name it. |
| `FIX_POLL_SECONDS` (with `record_fix`'s `wait=30.0`) | `template/scripts/markers.py` | `3` and `30` | How often, and for how long, `record-fix` waits for the host to close a ticket after its PR merges; tuning values in the script, not read from configuration. |
| Clean-green merge-freeze warning threshold | `.forge/main-health-patterns.md`, "Escalation" | `100` commits behind `origin/main`'s head | How far `clean-green` may lag before Main Health warns the owner a feature-merge freeze may be needed; a backstop figure in the rule's own prose, not read from configuration. |
| Front-of-queue drift figure | `.forge/orchestration.md`, "Scheduling defaults"; `.forge/coordinator-core.md`, "Slots and the queue" | `50` commits behind `origin/main`'s head | The approximate lag past which `review-clean`/`green` grows steadily harder to recover without the owner stepping in; cited as the reason Must/Should/main-red fixes get front-of-queue priority, not itself a threshold any check enforces. |

## Known gaps

Each mirrored value an override can drift from, and each limit not yet enforced where it should be, with a tracking issue.

None yet.
