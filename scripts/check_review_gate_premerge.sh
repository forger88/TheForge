#!/usr/bin/env bash
# The fetch-and-run step `implement-with-merge` step 3's "Immediately
# before merging" bullet names, written once here instead of assembled
# fresh by every merger (`.forge/review-gate.md`).
#
# Fetches the PR's current body and its full changed-file list from the
# paginated "list pull request files" endpoint -- never `gh pr diff
# --name-only`, which truncates on a large diff and could silently drop
# a disqualifying file, letting a light-gate claim through unchecked
# instead of failing the check -- together with `origin/main`'s own copy
# of scripts/check_review_gate.py (never the PR branch's copy, which a
# weakened check could have edited). Runs the check against them, and
# prints the head SHA to pin the merge to. Fails closed on a file list
# that is not the PR's whole changed-file list (the endpoint caps at 3000
# files), an empty list, or a fetch that fails or returns nothing.
#
# It also runs `origin/main`'s own copy of scripts/check_forge_overrides_log.py (and the two
# modules it imports) against the PR head's commits, so an unlogged edit to a forge-owned file
# stops the merge even where no pre-commit hook ran. The head is graded by its exact SHA, the
# one the merge is pinned to: taken from the local object store when present, else fetched once
# from `refs/pull/<n>/head`, never `FETCH_HEAD` or the local checkout. A head that cannot be
# obtained, or an overrides state that cannot be verified, stops the merge.
# A third check fails a Standards or Spec sub-agent id that also names a Standards or Spec performer on
# one of the CROSS_PR_HORIZON most recently updated closed PRs: a sub-agent that reviewed another PR is not clean-context
# (`.forge/review-gate.md`, "A clean-context review needs a sub-agent that really ran"). A failed
# list fetch, an unparseable list, or a checker on `origin/main` without the mode stops the merge.
# A PR whose body carries `Lane: small-fix of #<n>` is also graded by `origin/main`'s own copy of
# scripts/check_review_gate_lane.py against the merged PR it names: its age, its footprint, its changed-line
# count, and that each `resumed` reviewer performed that axis on the original or an earlier PR in the chain
# (SDLC-125; `.forge/review-gate.md`, "The small-fix lane"). The original is also read into the earlier-PR
# directory, so the cross-PR check above can exempt those `resumed` ids. A lane claim with no lane script on
# `main`, or an original or line count that cannot be read, stops the merge.
# A `Security docs:` check reads the threat-model rows the PR matches by path and by changed identifier, from `origin/main`'s
# own matcher and threat model (`.forge/review-gate.md`, "A mechanical check backs up the gate choice").
# The checks run every time and each prints its own result line; the threat-model match runs only when main carries the matcher and the model.
#
# In a companion repo (the role read from `main`'s forge-values.yml, never the PR head) this donated copy
# skips the overrides step, which only the primary holds, and prints that it did. The primary checkout is
# resolved and verified by `check_donated_files.py --print-primary`; its `main` is then fetched once, and the
# tiers file, the donated list and the donation comparison all read that one fetched commit (never its working
# tree). A fourth check then compares every file of a `forge-donation/` PR with that commit through
# `check_donated_files.py --compare-at` (`.forge/review-gate.md`, "A donation pull request in a companion repo").
#
# Before any grading it waits (PREMERGE_MERGEABLE_WAIT, default 120 s) for GitHub to compute the PR's mergeable state and
# stops with a merge-origin/main instruction when the branch is behind or conflicting.
#
# A fifth check runs `scripts/guard_rules.py` (`origin/main`'s own copy, never the PR branch's) against
# every guard script the PR changes, in a throwaway worktree checked out at the PR's own head SHA, with
# `--base` set to the same merge base the gate check above grades against. It refuses the merge if a
# changed-line rule stays green, or if the run cannot be made. Feature-detected on `guard_rules.py`
# existing on `origin/main`: a repo with no such file (every generated project today) skips this check
# and prints that it did (`.forge/review-gate.md`, "A guard-script change runs guard_rules.py before merge").
#
# A sixth check runs the forge-sync PR checks (trust record, SDLC wording hold, integrator steps) through `origin/main`'s own
# scripts/check_forge_sync_pr.py when the PR changes `.copier-answers.yml`; feature-detected on that driver existing on `origin/main`
# (`.agents/skills/forge-sync/SKILL.md`, "Review and merge").
#
# Run it from `origin/main`'s own copy, never the PR branch's, which the PR
# could have weakened; the full command is in `implement-with-merge` step 3.
# It reads `origin/main`'s files with `git show` and makes no contents-API
# call; only the PR's JSON and file list come from `gh api`, and those fail closed.
#
# Usage: check_review_gate_premerge.sh [PR_NUMBER]
#        check_review_gate_premerge.sh --draft BODY_FILE
# With no PR_NUMBER, checks the current branch's open PR against `origin`.
#
# `--draft BODY_FILE` grades a body not yet on a PR, so a builder finds the gate's verdict before opening the PR,
# not after. Only the input block differs: the body is BODY_FILE, the head is the current `HEAD` and its branch,
# and the changed-file list is `git diff --name-only <merge-base> HEAD`. Every other check, and every read of
# `origin/main`'s own copies, runs as in PR mode. It refuses a dirty working tree (an uncommitted file would be
# graded as absent), a detached `HEAD` and an empty file list, and takes no PR number. A clearing draft run is
# not the pre-merge check: it prints no head SHA to pin a merge to, and step 3 still runs against the opened PR.
set -euo pipefail
# A relative body path is the caller's, so it is made absolute before the `cd` below moves to the repository root.
if [ "${1:-}" = "--draft" ] && [ -n "${2:-}" ] && [ "${2#/}" = "$2" ] && [ "$2" != "--draft" ]; then
  set -- "$1" "$PWD/$2"
fi
cd "$(git rev-parse --show-toplevel)"

# Every read of main goes through the fully qualified remote-tracking ref with replace objects off:
# the short name `origin/main` resolves to a local tag or branch of that name first, and a replace
# ref swaps the tree behind a commit, either of which would grade the PR with a checker main never had.
MAIN_REF=refs/remotes/origin/main
git_main() { git --no-replace-objects "$@"; }

# How many recent closed PRs the cross-PR check reads; reuse further back is left to the post-merge review.
CROSS_PR_HORIZON=20

REPO="$(git remote get-url origin | sed -E 's#^(https://[^/]+/|git@[^:]+:)##; s/\.git$//')"

draft_body=""
pr_number=""
stop_msg="do not merge"
if [ "${1:-}" = "--draft" ]; then
  # Exactly `--draft BODY_FILE`: a PR number, a second `--draft` or a missing file name is a usage error.
  if [ "$#" -ne 2 ] || [ -z "$2" ] || [ "$2" = "--draft" ]; then
    echo "usage: check_review_gate_premerge.sh [PR_NUMBER] | --draft BODY_FILE" >&2
    exit 2
  fi
  draft_body="$2"
  stop_msg="fix before opening the PR"
else
  for arg in "$@"; do
    if [ "$arg" = "--draft" ]; then
      echo "check_review_gate_premerge: --draft takes a body file and no PR number" >&2
      exit 2
    fi
  done
  pr_number="${1:-}"
fi
if [ -z "$draft_body" ] && [ -z "$pr_number" ]; then
  owner="${REPO%%/*}"
  branch="$(git rev-parse --abbrev-ref HEAD)"
  # REST only (`gh api`), never `gh pr list`/`gh pr view`: some sandboxes'
  # `gh` refuses GraphQL, which those subcommands use internally for
  # `--json`/filtered output.
  pr_number="$(gh api "repos/$REPO/pulls?head=$owner:$branch&state=open" --jq '.[0].number // empty')"
fi

if [ -z "$draft_body" ] && [ -z "$pr_number" ]; then
  echo "check_review_gate_premerge: no PR number given, and no open PR found for the current branch" >&2
  exit 1
fi
# The number goes into API paths; anything but digits could reach another endpoint.
if [ -z "$draft_body" ] && ! [[ $pr_number =~ ^[0-9]+$ ]]; then
  echo "check_review_gate_premerge: PR number must be digits only: $pr_number" >&2
  exit 2
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

if [ -n "$draft_body" ]; then
  # The body file lives outside the worktree (a `mktemp` path), so an untracked file here is real work graded as absent.
  if [ ! -s "$draft_body" ]; then
    echo "check_review_gate_premerge: the draft body file '$draft_body' is missing or empty; $stop_msg." >&2
    exit 1
  fi
  if [ -n "$(git status --porcelain)" ]; then
    echo "check_review_gate_premerge: the working tree has uncommitted or untracked files; commit first (a draft is graded against HEAD) and keep the body file outside the worktree; $stop_msg." >&2
    exit 1
  fi
  cp -- "$draft_body" "$tmp/pr_body.txt"
  head_sha="$(git rev-parse --verify 'HEAD^{commit}')" \
    || { echo "check_review_gate_premerge: no HEAD commit; $stop_msg." >&2; exit 1; }
  head_ref="$(git rev-parse --abbrev-ref HEAD)"
  if [ "$head_ref" = HEAD ]; then
    echo "check_review_gate_premerge: HEAD is detached; check out the branch the PR will open from; $stop_msg." >&2
    exit 1
  fi
  donation_ref="$head_ref"
  draft_base="$(git_main merge-base "$MAIN_REF" "$head_sha")" \
    || { echo "check_review_gate_premerge: no merge base between origin/main and HEAD; $stop_msg." >&2; exit 1; }
  git_main diff --name-only "$draft_base" "$head_sha" > "$tmp/pr_files.txt" \
    || { echo "check_review_gate_premerge: could not list the files changed since the merge base; $stop_msg." >&2; exit 1; }
  expected_files="$(grep -c . "$tmp/pr_files.txt" || true)"
else
# One request for both the body and the head SHA, so they describe the
# same fetch (never two separate round-trips that could straddle a push).
pr_json="$(gh api "repos/$REPO/pulls/$pr_number")" \
  || { echo "check_review_gate_premerge: could not fetch PR #$pr_number; $stop_msg." >&2; exit 1; }

# GitHub's merge ref lags a moved `main` (about 60 s to 3 min), so `mergeable` is null until it is
# computed. Poll the one PR object (body, head SHA and state stay from one fetch) up to
# PREMERGE_MERGEABLE_WAIT seconds, then stop with a plain instruction instead of failing opaquely later.
mergeable_wait="${PREMERGE_MERGEABLE_WAIT:-120}"
mergeable_interval="${PREMERGE_MERGEABLE_INTERVAL:-10}"
if ! [[ $mergeable_wait =~ ^[0-9]+$ && $mergeable_interval =~ ^[1-9][0-9]*$ ]]; then
  echo "check_review_gate_premerge: PREMERGE_MERGEABLE_WAIT and PREMERGE_MERGEABLE_INTERVAL must be whole seconds; $stop_msg." >&2
  exit 1
fi
mergeable_waited=0
while :; do
  mergeable_verdict="$(printf '%s' "$pr_json" | python3 -c '
import json, sys
pr = json.load(sys.stdin)
if pr.get("mergeable") is False or pr.get("mergeable_state") in ("dirty", "behind"):
    print("stale")
elif pr.get("mergeable") is True:
    print("ok")
else:
    print("unknown")
')" || { echo "check_review_gate_premerge: could not read the PR's mergeable state; $stop_msg." >&2; exit 1; }
  [ "$mergeable_verdict" = ok ] && break
  if [ "$mergeable_verdict" = stale ]; then
    echo "check_review_gate_premerge: PR #$pr_number is behind or conflicts with main; merge origin/main into the branch (never rebase or force-push), push, and re-run." >&2
    exit 1
  fi
  if [ "$mergeable_waited" -ge "$mergeable_wait" ]; then
    echo "check_review_gate_premerge: GitHub still reports PR #$pr_number's mergeable state as unknown after ${mergeable_wait}s; merge origin/main into the branch if main has moved, push, and re-run." >&2
    exit 1
  fi
  echo "check_review_gate_premerge: GitHub has not computed PR #$pr_number's merge ref yet; waiting ${mergeable_interval}s (${mergeable_waited}/${mergeable_wait}s)." >&2
  sleep "$mergeable_interval"
  mergeable_waited=$((mergeable_waited + mergeable_interval))
  pr_json="$(gh api "repos/$REPO/pulls/$pr_number")" \
    || { echo "check_review_gate_premerge: could not re-fetch PR #$pr_number; $stop_msg." >&2; exit 1; }
done
printf '%s' "$pr_json" | python3 -c 'import json, sys; sys.stdout.write(json.load(sys.stdin)["body"] or "")' > "$tmp/pr_body.txt"
head_sha="$(printf '%s' "$pr_json" | python3 -c 'import json, sys; print(json.load(sys.stdin)["head"]["sha"])')"
head_ref="$(printf '%s' "$pr_json" | python3 -c 'import json, sys; print(json.load(sys.stdin)["head"].get("ref") or "")')"
# The donation exemption needs a same-repo head branch, as in review-gate-check.yml; a fork's branch name never earns it.
donation_ref="$(printf '%s' "$pr_json" | python3 -c 'import json, sys; pr = json.load(sys.stdin); head = (pr["head"].get("repo") or {}).get("full_name"); base = (pr["base"].get("repo") or {}).get("full_name"); print(pr["head"].get("ref") or "" if head and head == base else "")')"
fi

# The SHA reaches git arguments below, so it must be a full hex SHA and nothing else.
if ! [[ $head_sha =~ ^[0-9a-f]{40}$ ]]; then
  echo "check_review_gate_premerge: the PR reports no usable head SHA ('$head_sha'); $stop_msg." >&2
  exit 1
fi

if [ -n "$draft_body" ]; then
  if [ "$expected_files" -eq 0 ]; then
    echo "check_review_gate_premerge: no file differs from the merge base with origin/main; $stop_msg." >&2
    exit 1
  fi
else
  expected_files="$(printf '%s' "$pr_json" | python3 -c 'import json, sys; print(json.load(sys.stdin)["changed_files"])')"
  if ! [[ $expected_files =~ ^[0-9]+$ ]]; then
    echo "check_review_gate_premerge: the PR reports no usable changed_files count ('$expected_files'); $stop_msg." >&2
    exit 1
  fi

  # The files endpoint stops at 3000 files; a list shorter than the PR's own count is a silent
  # truncation, and a disqualifying file past the cap would be graded as absent.
  gh api "repos/$REPO/pulls/$pr_number/files" --paginate --jq '.[].filename' > "$tmp/pr_files.txt" \
    || { echo "check_review_gate_premerge: could not fetch the PR's changed-file list; $stop_msg." >&2; exit 1; }
  fetched_files="$(grep -c . "$tmp/pr_files.txt" || true)"
  if [ "$fetched_files" -eq 0 ] || [ "$fetched_files" -ne "$expected_files" ]; then
    echo "check_review_gate_premerge: fetched $fetched_files changed files but the PR reports $expected_files; refusing to grade a partial or empty list." >&2
    exit 1
  fi
fi

# One file from `origin/main`, never the PR branch, read from the ref already in this clone (no
# contents-API call, which caps at 1 MB inline and needs the network). An empty checker file is a
# `python3` run that passes, so a missing or empty file must stop here.
fetch_from_main() {
  local path="$1" out="$2"
  git_main show "$MAIN_REF:$path" > "$out" \
    || { echo "check_review_gate_premerge: could not read $path from origin/main; $stop_msg." >&2; exit 1; }
  if [ ! -s "$out" ]; then
    echo "check_review_gate_premerge: $path from origin/main came back empty; $stop_msg." >&2
    exit 1
  fi
}
fetch_from_main scripts/check_review_gate.py "$tmp/check_review_gate.py"
# The small-fix lane's checks (SDLC-125) are main's own copy too, and exist only once main carries them.
has_lane_script=0
if git_main cat-file -e "$MAIN_REF:scripts/check_review_gate_lane.py" 2>/dev/null; then
  has_lane_script=1
  fetch_from_main scripts/check_review_gate_lane.py "$tmp/check_review_gate_lane.py"
fi
# So is the PR template whose fields the body must carry, so a PR can't drop a field from it to excuse its own body.
fetch_from_main .github/pull_request_template.md "$tmp/pull_request_template.md"
# So is the repo's role, which decides whether the body needs a `Policy:` line, so a PR can't switch its own repo to the
# single role to excuse a missing one. A repo with no values file on main is a single-role repo.
if git_main cat-file -e "$MAIN_REF:forge-values.yml" 2>/dev/null; then
  fetch_from_main forge-values.yml "$tmp/forge-values.yml"
  fetch_from_main scripts/forge_values.py "$tmp/forge_values.py"
fi

# The role decides which checks run, so it too is read from main's copy of the values file.
role=single
if [ -e "$tmp/forge-values.yml" ]; then
  role="$(python3 -c 'import pathlib, sys; sys.path.insert(0, sys.argv[1]); import forge_values; print(forge_values.role(pathlib.Path(sys.argv[1])))' "$tmp")" \
    || { echo "check_review_gate_premerge: could not read this repo's role from main's forge-values.yml; $stop_msg." >&2; exit 1; }
fi

tiers_file="$tmp/model-tiers.md"
if [ "$role" = companion ]; then
  # A companion holds no `.forge/`: the primary's checkout supplies the tiers and the donated list, read from its
  # own `origin/main` ref. The primary's location and identity come from main's values file, never the PR head.
  fetch_from_main scripts/check_donated_files.py "$tmp/check_donated_files.py"
  fetch_from_main scripts/_git_subprocess.py "$tmp/_git_subprocess.py"
  primary_out="$(python3 "$tmp/check_donated_files.py" --root "$PWD" --values-root "$tmp" --print-primary)" \
    || { echo "$primary_out" >&2; echo "check_review_gate_premerge: could not verify the primary repo checkout; $stop_msg." >&2; exit 1; }
  primary="$primary_out"
  # Fetch the primary's main first: a stale local ref lets a donation equal to an older primary version pass. This is a
  # pre-merge script that already calls `gh api`, not a hook, so the no-network hook rule (.forge/ci-and-checks.md) does not apply.
  git -C "$primary" -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=10 fetch --quiet origin "+refs/heads/main:$MAIN_REF" \
    || { echo "check_review_gate_premerge: could not fetch the primary's main; $stop_msg." >&2; exit 1; }
  primary_sha="$(git_main -C "$primary" rev-parse --verify "$MAIN_REF^{commit}")" \
    || { echo "check_review_gate_premerge: the primary has no origin/main after the fetch; $stop_msg." >&2; exit 1; }
  fetch_from_primary_main() {
    local path="$1" out="$2"
    git_main -C "$primary" show "$primary_sha:$path" > "$out" \
      || { echo "check_review_gate_premerge: could not read $path from the primary's origin/main; $stop_msg." >&2; exit 1; }
    if [ ! -s "$out" ]; then
      echo "check_review_gate_premerge: $path from the primary's origin/main came back empty; $stop_msg." >&2
      exit 1
    fi
  }
  fetch_from_primary_main .forge/model-tiers.md "$tmp/model-tiers.md"
  fetch_from_primary_main .forge/donated-files.txt "$tmp/donated-files.txt"
  echo "check_review_gate_premerge: companion role; graded against the primary's origin/main @ $(git_main -C "$primary" rev-parse --short "$primary_sha")"
else
  # The tier-to-model mapping comes from main too, so a PR can't reword it to bless its own entries.
  fetch_from_main .forge/model-tiers.md "$tmp/model-tiers.md"
fi

# The coverage baseline and the script that locates its modules decide which changed files the `Tests:` field must account
# for, so they come from main too: a PR can't delete its own module's entry to excuse its body. A repo with no baseline has none.
if git_main cat-file -e "$MAIN_REF:scripts/coverage_baseline.json" 2>/dev/null; then
  fetch_from_main scripts/coverage_baseline.json "$tmp/coverage_baseline.json"
  fetch_from_main scripts/check_coverage_baseline.py "$tmp/check_coverage_baseline.py"
fi

# The overrides checker and the three modules it imports come from main, never the PR branch. A companion
# holds none of them (the step is primary-only).
if [ "$role" != companion ]; then
  fetch_from_main scripts/check_forge_overrides_log.py "$tmp/check_forge_overrides_log.py"
  fetch_from_main scripts/_git_subprocess.py "$tmp/_git_subprocess.py"
  fetch_from_main scripts/bootstrap.py "$tmp/bootstrap.py"
fi
# The overrides checker imports forge_values.py once main carries it (the values-file block above already fetched it
# for a repo with a values file); a main from before that has no such module and the checker no such import.
if [ ! -e "$tmp/forge_values.py" ] && git_main cat-file -e "$MAIN_REF:scripts/forge_values.py" 2>/dev/null; then
  fetch_from_main scripts/forge_values.py "$tmp/forge_values.py"
fi

# `guard_rules.py` is fetched here, before `check_review_gate.py` runs below, not beside its own
# pre-merge run further down: `check_review_gate.py`'s own Evidence-summary check feature-detects
# `guard_rules.py` by checking whether a file of that name sits beside it (`Path(__file__).resolve().parent`,
# i.e. this same `$tmp`), so fetching it only later always left that detection seeing nothing, no matter
# what a guard-script PR's `Evidence:` line carried.
has_guard_rules=0
if git_main cat-file -e "$MAIN_REF:scripts/guard_rules.py" 2>/dev/null; then
  has_guard_rules=1
  fetch_from_main scripts/guard_rules.py "$tmp/guard_rules.py"
  fetch_from_main scripts/_git_env.py "$tmp/_git_env.py"
  # guard_rules.py runs module-scope test sets through the runner beside it (parallel units), never the PR head's copy:
  # a head runner that always exits 1 would turn every neutered rule red. The runner imports _git_subprocess.py,
  # fetched in the overrides-checker block above; a missing file stops the merge, as for the others.
  fetch_from_main scripts/run_guard_tests.py "$tmp/run_guard_tests.py"
fi

# Grade the PR head itself. Local when the merger built the branch here, else one bounded fetch of
# GitHub's PR ref; there is no stale ref to fall back to, so failing either way is a stop.
if ! git cat-file -e "$head_sha^{commit}" 2>/dev/null; then
  git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=10 fetch --quiet origin "refs/pull/$pr_number/head" 2>/dev/null || true
  if ! git cat-file -e "$head_sha^{commit}" 2>/dev/null; then
    echo "check_review_gate_premerge: could not obtain PR head $head_sha; $stop_msg." >&2
    exit 1
  fi
fi
merge_base="$(git_main merge-base "$MAIN_REF" "$head_sha")" \
  || { echo "check_review_gate_premerge: no merge base between origin/main and $head_sha; $stop_msg." >&2; exit 1; }

echo "check_review_gate_premerge: graded against origin/main @ $(git_main rev-parse --short "$MAIN_REF") ($(git_main log -1 --format=%ci "$MAIN_REF"))"
if [ -n "$draft_body" ]; then
  echo "check_review_gate_premerge: DRAFT body for the branch '$head_ref' at HEAD $head_sha; no PR is open yet"
else
  echo "check_review_gate_premerge: PR #$pr_number, head SHA $head_sha"
fi

gate_status=0
gate_args=(--model-tiers "$tmp/model-tiers.md" --pr-template "$tmp/pull_request_template.md" --values-root "$tmp" --head-ref "$donation_ref")
if [ "$role" = companion ]; then
  gate_args+=(--donated-list "$tmp/donated-files.txt")
fi
# `Security docs:` row matching: main's own matcher and main's own threat model, never the PR head's, so a PR cannot
# edit a row out of the match it is graded by. The identifier-level match reads the PR's whole diff against the merge
# base; this one hands the checker the finished list, so it matches no more than the checker's own path-and-identifier match given `--diff`. A main with no matcher or no model skips the check.
if git_main cat-file -e "$MAIN_REF:scripts/threat_model_match.py" 2>/dev/null && git_main cat-file -e "$MAIN_REF:docs/security/threat-model.md" 2>/dev/null; then
  fetch_from_main scripts/threat_model_match.py "$tmp/threat_model_match.py"
  fetch_from_main docs/security/threat-model.md "$tmp/threat-model.md"
  git_main diff "$merge_base" "$head_sha" > "$tmp/pr.diff" \
    || { echo "check_review_gate_premerge: could not diff the PR head against its merge base for the threat-model match; $stop_msg." >&2; exit 1; }
  python3 "$tmp/threat_model_match.py" --model "$tmp/threat-model.md" --files "$tmp/pr_files.txt" --diff "$tmp/pr.diff" > "$tmp/matched_rows.txt" \
    || { echo "check_review_gate_premerge: the threat-model match failed; $stop_msg." >&2; exit 1; }
  gate_args+=(--threat-model "$tmp/threat-model.md" --matched-rows "$tmp/matched_rows.txt")
  echo "check_review_gate_premerge: threat-model rows matched: $(tr '\n' ' ' < "$tmp/matched_rows.txt")"
else
  echo "check_review_gate_premerge: no scripts/threat_model_match.py or threat model on origin/main; the Security docs: match does not apply here."
fi
python3 "$tmp/check_review_gate.py" "$tmp/pr_body.txt" "$tmp/pr_files.txt" "${gate_args[@]}" || gate_status=$?
# Exit 1 is a violation and exit 2 an overrides state the checker cannot read; both stop the merge.
overrides_status=0
if [ "$role" = companion ]; then
  echo "check_review_gate_premerge: the forge-overrides-log check is primary-only and is not run in a companion repo."
else
  python3 "$tmp/check_forge_overrides_log.py" check --range "$merge_base..$head_sha" || overrides_status=$?
fi

# A donation PR's donated files must equal the primary's origin/main copy and its withdrawn files must be absent; the checker above judged only its shape. This script
# picks the revisions (the pinned PR head and the primary commit graded above); the module owns how they are read and compared.
donation_status=0
if [ "$role" = companion ] && [[ $head_ref == forge-donation/* ]]; then
  python3 "$tmp/check_donated_files.py" --root "$PWD" --values-root "$tmp" --compare-at "$head_sha" --primary-rev "$primary_sha" --paths-from "$tmp/pr_files.txt" --donated-list "$tmp/donated-files.txt" >&2 \
    || donation_status=1
  if [ "$donation_status" -eq 0 ]; then
    echo "check_review_gate_premerge: every donation file equals the primary's origin/main copy and every withdrawn file is absent."
  fi
fi

# Closed-but-unmerged PRs count on purpose: a sub-agent that reviewed an abandoned PR still carries
# that review. This PR's own number is left out, and a null body becomes an empty file.
cross_status=0
mkdir "$tmp/earlier"
if closed_json="$(gh api "repos/$REPO/pulls?state=closed&sort=updated&direction=desc&per_page=$CROSS_PR_HORIZON")"; then
  printf '%s' "$closed_json" | python3 -c '
import json, sys
own, out, UNMERGED_MARK = int(sys.argv[1]), sys.argv[2], sys.argv[3]
for pr in json.load(sys.stdin):
    number = int(pr["number"])
    if number != own:
        with open("%s/%d.body" % (out, number), "w", encoding="utf-8") as handle:
            handle.write(("" if pr.get("merged_at") else UNMERGED_MARK) + (pr["body"] or ""))
' "${pr_number:-0}" "$tmp/earlier" "$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import check_review_gate; print(check_review_gate.UNMERGED_MARK)' "$tmp")" || cross_status=1
else
  cross_status=1
fi
if [ "$cross_status" -ne 0 ]; then
  echo "check_review_gate_premerge: could not list or read the recent closed PRs for the cross-PR check." >&2
fi
# A `Lane: small-fix of #<n>` PR (SDLC-125) is graded against the merged PR it names: how recently it merged, its
# file footprint, the changed-line cap and the `resumed` reviewers' ids. That PR's body goes into the earlier-PR
# directory so the cross-PR check below can exempt its reviewers, and its fetch failing fails the lane check.
lane_status=0
lane_original=""
if [ "$has_lane_script" -eq 1 ]; then
  lane_original="$(python3 "$tmp/check_review_gate_lane.py" --lane-original "$tmp/pr_body.txt")" || lane_status=1
fi
if [ -n "$lane_original" ] && [ "$lane_status" -eq 0 ]; then
  if [ -n "$draft_body" ]; then
    git_main diff --numstat --no-renames "$merge_base" "$head_sha" | awk -F'\t' '{ if ($1 ~ /^[0-9]+$/ && $2 ~ /^[0-9]+$/) printf "%d\t%s\n", $1 + $2, $3; else printf "-\t%s\n", $3 }' > "$tmp/pr_changes.txt" || lane_status=1
  else
    gh api "repos/$REPO/pulls/$pr_number/files" --paginate --jq '.[] | "\(.changes)\t\(.filename)"' > "$tmp/pr_changes.txt" || lane_status=1
  fi
  if lane_pr_json="$(gh api "repos/$REPO/pulls/$lane_original")" \
    && gh api "repos/$REPO/pulls/$lane_original/files" --paginate --jq '.[].filename' > "$tmp/lane_original_files.txt"; then
    printf '%s' "$lane_pr_json" | python3 -c '
import json, sys
pr, out = json.load(sys.stdin), sys.argv[1]
with open(out + "/lane_original.json", "w", encoding="utf-8") as handle:
    json.dump({"merged_at": pr.get("merged_at"), "body": pr.get("body") or ""}, handle)
with open("%s/earlier/%d.body" % (out, pr["number"]), "w", encoding="utf-8") as handle:
    handle.write(pr.get("body") or "")
' "$tmp" || lane_status=1
  else
    lane_status=1
  fi
  # The 20-PR cross-PR window can miss earlier lane PRs of the same chain, which would reset the fresh-round count,
  # so the chain is read from the last 100 closed PRs; a list that does not reach back to the original's merge fails closed.
  if [ "$lane_status" -eq 0 ]; then
    chain_json="$(gh api "repos/$REPO/pulls?state=closed&sort=updated&direction=desc&per_page=100")" || lane_status=1
  fi
  if [ "$lane_status" -eq 0 ]; then
    printf '%s' "$chain_json" | python3 -c '
import json, sys
own, original, out = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
sys.path.insert(0, out)
import check_review_gate as gate
merged = json.load(open(out + "/lane_original.json", encoding="utf-8"))["merged_at"] or ""
prs = json.load(sys.stdin)
for pr in prs:
    number, body = int(pr["number"]), pr["body"] or ""
    if number != own and gate.lane_original(body) == original:
        with open("%s/earlier/%d.body" % (out, number), "w", encoding="utf-8") as handle:
            handle.write(("" if pr.get("merged_at") else gate.UNMERGED_MARK) + body)
if len(prs) >= 100 and merged and str(prs[-1].get("updated_at") or "") > merged:
    sys.exit("the last 100 closed PRs do not reach back to the original merge, so the lane chain cannot be counted")
' "${pr_number:-0}" "$lane_original" "$tmp" >&2 || lane_status=1
  fi
  if [ "$lane_status" -eq 0 ]; then
    python3 "$tmp/check_review_gate_lane.py" --lane "$tmp/pr_body.txt" "$tmp/pr_files.txt" "$tmp/pr_changes.txt" \
      "$tmp/lane_original.json" "$tmp/lane_original_files.txt" "$tmp/earlier" >&2 || lane_status=1
  else
    echo "check_review_gate_premerge: could not read PR #$lane_original or this PR's changed-line counts for the small-fix lane check." >&2
  fi
elif [ -z "$lane_original" ] && [ "$has_lane_script" -eq 0 ] && grep -Eqi '^[[:space:]]*Lane:[[:space:]]*small-fix of #' "$tmp/pr_body.txt"; then
  echo "check_review_gate_premerge: this PR claims the small-fix lane, but origin/main carries no scripts/check_review_gate_lane.py to grade it." >&2
  lane_status=1
fi
if [ "$cross_status" -eq 0 ]; then
  python3 "$tmp/check_review_gate.py" --cross-pr "$tmp/pr_body.txt" "$tmp/earlier" || cross_status=$?
fi

# `guard_rules.py` itself resolves `root` as its own cwd's toplevel (`main()`'s `git rev-parse
# --show-toplevel`) and checks out its internal throwaway worktree from that root's `HEAD`, so the
# outer worktree created here, at the PR's own head SHA, is what makes its "HEAD" the PR head rather
# than this checkout's. Running from `origin/main`'s own fetched copy (never the PR branch's, which a
# weakened change could have edited) is what makes a weakened rule or a hidden `manual` line unable to
# wave its own PR through. `$has_guard_rules` and the fetch into `$tmp` both already happened above,
# before `check_review_gate.py` ran, so its own feature-detect could see the file.
guard_rules_status=0
if [ "$has_guard_rules" -eq 1 ]; then
  guard_work="$(mktemp -d)"
  # The reds this run proves are kept under the merger checkout's git dir (never the head worktree, which holds PR-head code),
  # so a re-run of the gate for the same head, merge base and tests does not neuter every rule again.
  guard_cache="$(cd "$(git rev-parse --git-common-dir)" && pwd -P)/guard-rules-cache"
  if git worktree add --detach --quiet "$guard_work" "$head_sha" 2>/dev/null; then
    if ! (cd "$guard_work" && python3 "$tmp/guard_rules.py" --base "$merge_base" --evidence "$tmp/pr_body.txt" --cache-dir "$guard_cache") >&2; then
      guard_rules_status=1
    fi
    git worktree remove --force "$guard_work" 2>/dev/null || rm -rf "$guard_work"
  else
    rm -rf "$guard_work"
    echo "check_review_gate_premerge: could not create a worktree at head SHA $head_sha for the guard_rules.py pre-merge run; $stop_msg." >&2
    guard_rules_status=1
  fi
else
  echo "check_review_gate_premerge: no scripts/guard_rules.py on origin/main; the guard_rules.py pre-merge run does not apply here."
fi

# A closing keyword outside the `Ticket:` line closes its issue on merge, whatever the prose around it says
# (`.forge/tickets-and-branches.md`, "Closing keywords"). Main's own copy of the checker reads the PR body, with the
# standing tracker numbers from main's own answers file, so a PR cannot edit either to excuse itself.
closing_status=0
if git_main cat-file -e "$MAIN_REF:scripts/check_pr_closing_keywords.py" 2>/dev/null; then
  fetch_from_main scripts/check_pr_closing_keywords.py "$tmp/check_pr_closing_keywords.py"
  closing_args=()
  if git_main cat-file -e "$MAIN_REF:.copier-answers.yml" 2>/dev/null; then
    fetch_from_main .copier-answers.yml "$tmp/copier-answers.yml"
    closing_args=(--answers "$tmp/copier-answers.yml")
  fi
  python3 "$tmp/check_pr_closing_keywords.py" "$tmp/pr_body.txt" ${closing_args[@]+"${closing_args[@]}"} || closing_status=$?
else
  echo "check_review_gate_premerge: no scripts/check_pr_closing_keywords.py on origin/main; the closing-keyword check does not apply here."
fi

# A PR that moves `_commit` in `.copier-answers.yml` is a sync PR, and three checks read it: the trust-diff record, the SDLC wording
# hold and the integrator steps. Main's own driver runs all three, with main's own copies of them, against the base's and the head's
# answers and lifecycle doc; it clones the base's `_src_path` itself and fails closed when that cannot be read. The file list is a
# cheap pre-filter only: the driver decides from the answers files whether this is a sync (`.agents/skills/forge-sync/SKILL.md`).
sync_status=0
if git_main cat-file -e "$MAIN_REF:scripts/check_forge_sync_pr.py" 2>/dev/null; then
  if grep -qx '\.copier-answers\.yml' "$tmp/pr_files.txt"; then
    for sync_script in check_forge_sync_pr.py check_forge_sync_trust_record.py check_sdlc_wording_hold.py check_integrator_steps.py; do
      fetch_from_main "scripts/$sync_script" "$tmp/$sync_script"
    done
    for sync_dep in check_sdlc_wording_changes.py bootstrap.py _git_subprocess.py forge_values.py; do
      [ -e "$tmp/$sync_dep" ] || fetch_from_main "scripts/$sync_dep" "$tmp/$sync_dep"
    done
    sync_dir="$tmp/sync"
    mkdir -p "$sync_dir"
    sync_text() { git_main show "$1:$2" > "$3" 2>/dev/null || : > "$3"; }
    sync_text "$MAIN_REF" .copier-answers.yml "$sync_dir/old-answers"
    # A head without the answers file must not read as "not a sync", so the empty read of it is a refusal.
    if git_main show "$head_sha:.copier-answers.yml" > "$sync_dir/new-answers" 2>/dev/null; then :; else
      echo "check_review_gate_premerge: .copier-answers.yml is missing at head SHA $head_sha; the forge-sync PR checks cannot run." >&2
      : > "$sync_dir/new-answers"
      sync_status=1
    fi
    sync_text "$MAIN_REF" docs/software-development-lifecycle.md "$sync_dir/old-sdlc"
    sync_text "$head_sha" docs/software-development-lifecycle.md "$sync_dir/new-sdlc"
    python3 "$tmp/check_forge_sync_pr.py" --body "$tmp/pr_body.txt" --old-answers "$sync_dir/old-answers" --new-answers "$sync_dir/new-answers" \
      --old-sdlc "$sync_dir/old-sdlc" --new-sdlc "$sync_dir/new-sdlc" >&2 || sync_status=1
  else
    echo "check_review_gate_premerge: this PR does not change .copier-answers.yml; the forge-sync PR checks do not apply."
  fi
else
  echo "check_review_gate_premerge: no scripts/check_forge_sync_pr.py on origin/main; the forge-sync PR checks do not apply here."
fi

if [ "$gate_status" -ne 0 ]; then
  echo "check_review_gate_premerge: review gate check failed against head SHA $head_sha; $stop_msg." >&2
fi
if [ "$overrides_status" -ne 0 ]; then
  echo "check_review_gate_premerge: forge-overrides-log check failed against head SHA $head_sha; $stop_msg." >&2
fi
if [ "$cross_status" -ne 0 ]; then
  echo "check_review_gate_premerge: cross-PR sub-agent reuse check failed against head SHA $head_sha; $stop_msg." >&2
fi
if [ "$lane_status" -ne 0 ]; then
  echo "check_review_gate_premerge: small-fix lane check failed against head SHA $head_sha; $stop_msg." >&2
fi
if [ "$donation_status" -ne 0 ]; then
  echo "check_review_gate_premerge: donation byte check failed against head SHA $head_sha; $stop_msg." >&2
fi
if [ "$guard_rules_status" -ne 0 ]; then
  echo "check_review_gate_premerge: guard_rules.py pre-merge run failed against head SHA $head_sha; $stop_msg." >&2
fi
if [ "$closing_status" -ne 0 ]; then
  echo "check_review_gate_premerge: closing-keyword check failed against head SHA $head_sha; $stop_msg." >&2
fi
if [ "$sync_status" -ne 0 ]; then
  echo "check_review_gate_premerge: forge-sync PR checks failed against head SHA $head_sha; $stop_msg." >&2
fi
if [ "$gate_status" -eq 0 ] && [ "$overrides_status" -eq 0 ] && [ "$cross_status" -eq 0 ] && [ "$lane_status" -eq 0 ] && [ "$donation_status" -eq 0 ] && [ "$guard_rules_status" -eq 0 ] && [ "$closing_status" -eq 0 ] && [ "$sync_status" -eq 0 ]; then
  if [ -n "$draft_body" ]; then
    echo "check_review_gate_premerge: the draft body clears against HEAD $head_sha; this is not the pre-merge check, which still runs at implement-with-merge step 3 against the opened PR."
  else
    echo "check_review_gate_premerge: review gate clears, the forge-overrides-log check passes (or is primary-only), no sub-agent is reused across PRs, the guard_rules.py pre-merge run (or its absence) is clean. Pin the merge to head SHA $head_sha."
  fi
  exit 0
fi
exit 1
