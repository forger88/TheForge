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
# Both checks run every time and each prints its own result line.
#
# Run it from `origin/main`'s own copy, never the PR branch's, which the PR
# could have weakened; the full command is in `implement-with-merge` step 3.
# It reads `origin/main`'s files with `git show` and makes no contents-API
# call; only the PR's JSON and file list come from `gh api`, and those fail closed.
#
# Usage: check_review_gate_premerge.sh [PR_NUMBER]
# With no PR_NUMBER, checks the current branch's open PR against `origin`.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

# Every read of main goes through the fully qualified remote-tracking ref with replace objects off:
# the short name `origin/main` resolves to a local tag or branch of that name first, and a replace
# ref swaps the tree behind a commit, either of which would grade the PR with a checker main never had.
MAIN_REF=refs/remotes/origin/main
git_main() { git --no-replace-objects "$@"; }

REPO="$(git remote get-url origin | sed -E 's#^(https://[^/]+/|git@[^:]+:)##; s/\.git$//')"

pr_number="${1:-}"
if [ -z "$pr_number" ]; then
  owner="${REPO%%/*}"
  branch="$(git rev-parse --abbrev-ref HEAD)"
  # REST only (`gh api`), never `gh pr list`/`gh pr view`: some sandboxes'
  # `gh` refuses GraphQL, which those subcommands use internally for
  # `--json`/filtered output.
  pr_number="$(gh api "repos/$REPO/pulls?head=$owner:$branch&state=open" --jq '.[0].number // empty')"
fi

if [ -z "$pr_number" ]; then
  echo "check_review_gate_premerge: no PR number given, and no open PR found for the current branch" >&2
  exit 1
fi
# The number goes into API paths; anything but digits could reach another endpoint.
if ! [[ $pr_number =~ ^[0-9]+$ ]]; then
  echo "check_review_gate_premerge: PR number must be digits only: $pr_number" >&2
  exit 2
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# One request for both the body and the head SHA, so they describe the
# same fetch (never two separate round-trips that could straddle a push).
pr_json="$(gh api "repos/$REPO/pulls/$pr_number")" \
  || { echo "check_review_gate_premerge: could not fetch PR #$pr_number; do not merge." >&2; exit 1; }
printf '%s' "$pr_json" | python3 -c 'import json, sys; sys.stdout.write(json.load(sys.stdin)["body"] or "")' > "$tmp/pr_body.txt"
head_sha="$(printf '%s' "$pr_json" | python3 -c 'import json, sys; print(json.load(sys.stdin)["head"]["sha"])')"

# The SHA reaches git arguments below, so it must be a full hex SHA and nothing else.
if ! [[ $head_sha =~ ^[0-9a-f]{40}$ ]]; then
  echo "check_review_gate_premerge: the PR reports no usable head SHA ('$head_sha'); do not merge." >&2
  exit 1
fi

expected_files="$(printf '%s' "$pr_json" | python3 -c 'import json, sys; print(json.load(sys.stdin)["changed_files"])')"
if ! [[ $expected_files =~ ^[0-9]+$ ]]; then
  echo "check_review_gate_premerge: the PR reports no usable changed_files count ('$expected_files'); do not merge." >&2
  exit 1
fi

# The files endpoint stops at 3000 files; a list shorter than the PR's own count is a silent
# truncation, and a disqualifying file past the cap would be graded as absent.
gh api "repos/$REPO/pulls/$pr_number/files" --paginate --jq '.[].filename' > "$tmp/pr_files.txt" \
  || { echo "check_review_gate_premerge: could not fetch the PR's changed-file list; do not merge." >&2; exit 1; }
fetched_files="$(grep -c . "$tmp/pr_files.txt" || true)"
if [ "$fetched_files" -eq 0 ] || [ "$fetched_files" -ne "$expected_files" ]; then
  echo "check_review_gate_premerge: fetched $fetched_files changed files but the PR reports $expected_files; refusing to grade a partial or empty list." >&2
  exit 1
fi

# One file from `origin/main`, never the PR branch, read from the ref already in this clone (no
# contents-API call, which caps at 1 MB inline and needs the network). An empty checker file is a
# `python3` run that passes, so a missing or empty file must stop here.
fetch_from_main() {
  local path="$1" out="$2"
  git_main show "$MAIN_REF:$path" > "$out" \
    || { echo "check_review_gate_premerge: could not read $path from origin/main; do not merge." >&2; exit 1; }
  if [ ! -s "$out" ]; then
    echo "check_review_gate_premerge: $path from origin/main came back empty; do not merge." >&2
    exit 1
  fi
}
fetch_from_main scripts/check_review_gate.py "$tmp/check_review_gate.py"
# The tier-to-model mapping comes from main too, so a PR can't reword it to bless its own entries.
fetch_from_main .forge/model-tiers.md "$tmp/model-tiers.md"
# So is the PR template whose fields the body must carry, so a PR can't drop a field from it to excuse its own body.
fetch_from_main .github/pull_request_template.md "$tmp/pull_request_template.md"

# The overrides checker and the two modules it imports come from main, never the PR branch.
fetch_from_main scripts/check_forge_overrides_log.py "$tmp/check_forge_overrides_log.py"
fetch_from_main scripts/_git_subprocess.py "$tmp/_git_subprocess.py"
fetch_from_main scripts/bootstrap.py "$tmp/bootstrap.py"

# Grade the PR head itself. Local when the merger built the branch here, else one bounded fetch of
# GitHub's PR ref; there is no stale ref to fall back to, so failing either way is a stop.
if ! git cat-file -e "$head_sha^{commit}" 2>/dev/null; then
  git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=10 fetch --quiet origin "refs/pull/$pr_number/head" 2>/dev/null || true
  if ! git cat-file -e "$head_sha^{commit}" 2>/dev/null; then
    echo "check_review_gate_premerge: could not obtain PR head $head_sha; do not merge." >&2
    exit 1
  fi
fi
merge_base="$(git_main merge-base "$MAIN_REF" "$head_sha")" \
  || { echo "check_review_gate_premerge: no merge base between origin/main and $head_sha; do not merge." >&2; exit 1; }

echo "check_review_gate_premerge: graded against origin/main @ $(git_main rev-parse --short "$MAIN_REF") ($(git_main log -1 --format=%ci "$MAIN_REF"))"
echo "check_review_gate_premerge: PR #$pr_number, head SHA $head_sha"

gate_status=0
python3 "$tmp/check_review_gate.py" "$tmp/pr_body.txt" "$tmp/pr_files.txt" --model-tiers "$tmp/model-tiers.md" --pr-template "$tmp/pull_request_template.md" || gate_status=$?
# Exit 1 is a violation and exit 2 an overrides state the checker cannot read; both stop the merge.
overrides_status=0
python3 "$tmp/check_forge_overrides_log.py" check --range "$merge_base..$head_sha" || overrides_status=$?

if [ "$gate_status" -ne 0 ]; then
  echo "check_review_gate_premerge: review gate check failed against head SHA $head_sha; do not merge." >&2
fi
if [ "$overrides_status" -ne 0 ]; then
  echo "check_review_gate_premerge: forge-overrides-log check failed against head SHA $head_sha; do not merge." >&2
fi
if [ "$gate_status" -eq 0 ] && [ "$overrides_status" -eq 0 ]; then
  echo "check_review_gate_premerge: review gate clears and the forge-overrides-log check passes. Pin the merge to head SHA $head_sha."
  exit 0
fi
exit 1
