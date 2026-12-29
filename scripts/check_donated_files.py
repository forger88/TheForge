#!/usr/bin/env python3
"""Companion-mode primary check (TheForge's ADR-0019): a companion repo reads its engineering-management
system from the primary repo's checkout, and its donated files must equal the primary's byte for byte.

Interface contract:
- `python3 scripts/check_donated_files.py [--root DIR] [--session-start] [--values-root DIR] [--print-primary]`, or
  `... --compare-at REV --primary-rev REV --paths-from FILE` for the commit-reading form below.
- In single or primary role it exits 0 and prints nothing, so one donated pre-commit hook and one session-start hook
  serve every role.
- In companion role it resolves the primary (`forge_values.primary_root`), requires a git checkout whose `origin` names
  `primary_repo` and whose own role is `primary`, then compares every donated path with `filecmp` and by git file mode, and refuses a symlink on either side.
- Every failure prints `FORGE PRIMARY CHECK FAILED: <reason>` as the first output line, all on stdout, and exits 1.
- `--session-start` first brings the primary up to date: only when it is clean and on `main`, and only by
  `git fetch origin main` then `git merge --ff-only FETCH_HEAD`. It then always prints the fallback line, so an agent
  whose harness dropped the external import still learns where the rules are. The pre-commit hook never uses it, because
  a hook makes no network call (.forge/ci-and-checks.md).
- `--values-root DIR` reads `primary_path`, `primary_repo` and the role from DIR's `forge-values.yml` instead of
  `--root`'s, so a merge gate can take them from `main` and never from the PR head. `--print-primary` prints the
  verified primary checkout's path and exits 0, or prints the failure line and exits 1; it checks the role too.
- `--compare-at REV` compares each path in `--paths-from FILE` (one per line) as committed at `REV` in `--root` with the
  same path at `--primary-rev` in the verified primary, by blob id and file mode with replace objects off, never by
  working-tree content. It fails closed outside the companion role. The caller picks the revisions; this module owns
  how each side is read and compared.
- A path the primary withdraws (a `!` line in its donated list) must be absent: `differences` fails one present in the
  companion, `differences_at` one present at either revision, and `--donated-list FILE` supplies that list's text to
  `--compare-at` so its withdrawn set comes from the caller's trusted copy, never the companion's PR head.
"""

from __future__ import annotations

import argparse
import filecmp
import os
import re
import stat
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forge_values  # noqa: E402
from _git_subprocess import display_url, looks_like_flag, run_git  # noqa: E402

FAILED = "FORGE PRIMARY CHECK FAILED:"
GIT_TIMEOUT = 120
LS_TREE_RECORD = re.compile(r"^(\d+) (\w+) ([0-9a-f]+)\t(.*)$", re.DOTALL)


def repo_slug(url: str) -> str:
    """Any host and local paths are accepted, unlike `markers.parse_repo`. `owner/name`, lower-cased, from the last two path parts of an https, ssh or scp-style remote URL; `""` when
    there are fewer than two."""
    parts = [part for part in re.split(r"[/:]", url.strip()) if part]
    if len(parts) < 2:
        return ""
    return f"{parts[-2]}/{parts[-1].removesuffix('.git')}".lower()


def _git(primary: Path, *args: str, timeout: int = GIT_TIMEOUT) -> tuple[int, str]:
    result = run_git(["git", "-C", str(primary), *args], timeout)
    return result.returncode, (result.stdout + result.stderr).strip()


def primary_problem(primary: Path, expected_repo: str) -> str | None:
    """Why `primary` is not the registered primary checkout, or None when it is."""
    if not primary.is_dir():
        return f"the primary checkout {primary} is missing"
    problem = forge_values.repo_ref_problem(expected_repo) if expected_repo else None
    if problem:
        return f"primary_repo {expected_repo!r} in {forge_values.VALUES_FILE} is not owner/name: {problem}"
    code, origin = _git(primary, "remote", "get-url", "origin")
    if code != 0:
        return f"{primary} is not a git checkout with an origin remote"
    if not expected_repo or repo_slug(origin) != expected_repo.lower():
        return f"{primary} has origin {display_url(origin)}, which is not the registered primary {expected_repo or '(primary_repo is unset)'}"
    try:
        primary_role = forge_values.role(primary)
    except ValueError as err:
        return f"{primary}: {err}"
    if primary_role != "primary":
        return f"{primary} has role {primary_role!r} in {forge_values.VALUES_FILE}, not 'primary'"
    return None


def bring_up_to_date(primary: Path) -> str | None:
    """Fast-forwards a clean `main` checkout of the primary to `origin/main`; the reason it cannot, else None."""
    code, branch = _git(primary, "rev-parse", "--abbrev-ref", "HEAD")
    if code != 0 or branch != "main":
        return f"the primary checkout {primary} is on {branch!r}, not 'main'"
    code, status = _git(primary, "status", "--porcelain")
    if code != 0 or status:
        return f"the primary checkout {primary} has uncommitted changes"
    code, out = _git(primary, "fetch", "origin", "main")
    if code != 0:
        return f"git fetch origin main failed in {primary}: {out}"
    code, out = _git(primary, "merge", "--ff-only", "FETCH_HEAD")
    if code != 0:
        return f"{primary} cannot be fast-forwarded to origin/main: {out}"
    return None


def symlinked_component(base: Path, relative: str) -> str | None:
    """The first symlinked component of `relative` under `base`, relative to `base`; None when there is none."""
    current = base
    for part in Path(relative).parts:
        current = current / part
        if current.is_symlink():
            return current.relative_to(base).as_posix()
    return None


def _git_mode(path: Path) -> str:
    """`100755` when the owner exec bit is set, else `100644`; ignores `core.fileMode` and umask. Callers refuse symlinks first."""
    return "100755" if os.lstat(path).st_mode & stat.S_IXUSR else "100644"


def withdrawn_present(companion: Path, withdrawn: Sequence[str]) -> list[str]:
    """Each withdrawn path that exists in the companion's working tree, a dangling symlink included."""
    return [f"{path} (withdrawn by the primary, still present)" for path in withdrawn if os.path.lexists(companion / path)]


def differences(companion: Path, primary: Path, paths: list[str], withdrawn: Sequence[str] = ()) -> list[str]:
    """Each donated path absent on either side, a symlink on either side, differing in git file mode or not byte-identical, and each withdrawn path still present."""
    differing: list[str] = []
    for path in paths:
        theirs, ours = primary / path, companion / path
        if symlinked_component(primary, path):
            differing.append(f"{path} (a symlink in the primary)")
        elif not theirs.is_file():
            differing.append(f"{path} (absent from the primary)")
        elif symlinked_component(companion, path):
            differing.append(f"{path} (a symlink in this repo)")
        elif not ours.is_file():
            differing.append(f"{path} (absent from this repo)")
        elif _git_mode(theirs) != _git_mode(ours) or not filecmp.cmp(theirs, ours, shallow=False):
            differing.append(path)
    return differing + withdrawn_present(companion, withdrawn)


def _rev_parse(repo: Path, *args: str) -> str:
    result = run_git(["git", "-C", str(repo), "--no-replace-objects", "rev-parse", *args], GIT_TIMEOUT)
    if result.returncode != 0:
        raise ValueError(f"git rev-parse {' '.join(args[:-1])} failed in {repo}: {(result.stdout + result.stderr).strip()}")
    return result.stdout.strip()


def tree_entries(repo: Path, sha: str, paths: list[str]) -> dict[str, tuple[str, str]]:
    """`path -> (mode, blob id)` for each of `paths` that is a blob at `sha`; a missing path, a directory and a gitlink are left out."""
    result = run_git(
        ["git", "-C", str(repo), "--no-replace-objects", "--literal-pathspecs", "ls-tree", "-z", "--full-tree", sha, "--", *paths],
        GIT_TIMEOUT,
    )
    if result.returncode != 0:
        raise ValueError(f"git ls-tree failed in {repo}: {(result.stdout + result.stderr).strip()}")
    entries: dict[str, tuple[str, str]] = {}
    for record in result.stdout.split("\0"):
        match = LS_TREE_RECORD.match(record)
        if match and match.group(2) == "blob":
            entries[match.group(4)] = (match.group(1), match.group(3))
    return entries


def differences_at(
    companion: Path, companion_rev: str, primary: Path, primary_rev: str, paths: list[str], withdrawn: Sequence[str] = (),
) -> list[str]:
    """`differences` for two commits: each path whose blob id or mode differs between `companion_rev` and `primary_rev`, or is absent from either.

    A path in `withdrawn` passes only when it is absent at both revisions; present at either is reported. A withdrawn path
    in `paths` (a withdrawal pull request lists the files it deletes) is judged only by that rule.

    Blob ids, not contents, are compared (equal ids in one object format mean equal bytes), so a CRLF file, a symlink and
    an exec-bit change are each seen. Raises `ValueError` for a flag-shaped or unresolvable rev, mixed object formats, or a git failure.
    """
    if looks_like_flag(companion_rev) or looks_like_flag(primary_rev):
        raise ValueError("a revision may not start with '-'")
    try:
        companion_sha = _rev_parse(companion, "--verify", "--end-of-options", f"{companion_rev}^{{commit}}")
        primary_sha = _rev_parse(primary, "--verify", "--end-of-options", f"{primary_rev}^{{commit}}")
        if _rev_parse(companion, "--show-object-format") != _rev_parse(primary, "--show-object-format"):
            raise ValueError("the companion and the primary use different git object formats")
        paths = [path for path in paths if path not in withdrawn]
        ours, theirs = tree_entries(companion, companion_sha, paths), tree_entries(primary, primary_sha, paths)
        gone_ours = tree_entries(companion, companion_sha, list(withdrawn)) if withdrawn else {}
        gone_theirs = tree_entries(primary, primary_sha, list(withdrawn)) if withdrawn else {}
    except UnicodeDecodeError as err:
        raise ValueError(f"git output was not valid text: {err}") from err
    differing: list[str] = []
    for path in paths:
        if path not in theirs:
            differing.append(f"{path} (absent from the primary)")
        elif path not in ours:
            differing.append(f"{path} (absent from this repo)")
        elif ours[path] != theirs[path]:
            differing.append(path)
    differing += [f"{path} (withdrawn by the primary, still present)" for path in withdrawn if path in gone_ours or path in gone_theirs]
    return differing


def fallback_line(root: Path) -> str:
    try:
        path = str(forge_values.primary_root(root))
    except ValueError:
        path = forge_values.read_values(root).get("primary_path", "<primary_path>")
    return (
        f"Forge rules for this repo live in {path}/.forge/entrypoint.md; if they are not already in your context, "
        "read that file and every file it imports before any other work."
    )


def verified_primary(root: Path, values_root: Path | None = None, session_start: bool = False) -> Path:
    """The primary checkout, verified as the registered primary; raises `ValueError` with the failure reason."""
    values_root = root if values_root is None else values_root
    primary = forge_values.primary_root(root, values_root)
    problem = primary_problem(primary, forge_values.read_values(values_root).get("primary_repo", ""))
    if problem is None and session_start:
        problem = bring_up_to_date(primary)
    if problem is not None:
        raise ValueError(problem)
    return primary


def check(root: Path, session_start: bool, values_root: Path | None = None) -> list[str]:
    """Output lines for a failed check (first line `FORGE PRIMARY CHECK FAILED: ...`), `[]` when it passed."""
    try:
        primary = verified_primary(root, values_root, session_start)
    except ValueError as err:
        return [f"{FAILED} {err}"]
    try:
        paths = forge_values.donated_paths(primary)
        withdrawn = forge_values.withdrawn_paths(primary)
    except (OSError, ValueError) as err:
        return [f"{FAILED} the primary's donated list is unreadable: {err}"]
    try:
        differing = differences(root, primary, paths, withdrawn)
    except OSError as err:
        return [f"{FAILED} a donated file could not be read: {err}"]
    if differing:
        return [f"{FAILED} {len(differing)} donated file(s) differ from the primary's {primary}:", *(f"  {name}" for name in differing)]
    return []


def compare_at(root: Path, values_root: Path, revision: str, primary_rev: str, paths_file: Path, donated_list: Path | None = None) -> list[str]:
    """Output lines for `--compare-at`: `[]` when every listed path is identical in both commits and every withdrawn path is absent from both."""
    try:
        primary = verified_primary(root, values_root)
        paths = [line for line in paths_file.read_text(encoding="utf-8").splitlines() if line]
        withdrawn = forge_values.parse_donated_list(donated_list.read_text(encoding="utf-8"))[1] if donated_list is not None else []
        differing = differences_at(root, revision, primary, primary_rev, paths, withdrawn)
    except (OSError, ValueError) as err:
        return [f"{FAILED} {err}"]
    if differing:
        return [f"{FAILED} {len(differing)} donated file(s) differ from the primary's {primary_rev[:12]}:", *(f"  {name}" for name in differing)]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--session-start", action="store_true")
    parser.add_argument("--values-root", type=Path, default=None)
    parser.add_argument("--print-primary", action="store_true")
    parser.add_argument("--compare-at", metavar="REV", default=None)
    parser.add_argument("--primary-rev", metavar="REV", default=None)
    parser.add_argument("--paths-from", type=Path, default=None)
    parser.add_argument("--donated-list", type=Path, default=None)
    args = parser.parse_args(argv)
    compare_flags = (args.compare_at, args.primary_rev, args.paths_from)
    if any(flag is not None for flag in compare_flags) and any(flag is None for flag in compare_flags):
        parser.error("--compare-at, --primary-rev and --paths-from go together")
    values_root = args.values_root or args.root
    try:
        role = forge_values.role(values_root)
    except ValueError as err:
        print(f"{FAILED} {err}")
        return 1
    if args.compare_at is not None and role != "companion":
        print(f"{FAILED} --compare-at needs the companion role, not {role!r}")
        return 1
    if role != "companion":
        return 0
    if args.compare_at is not None:
        lines = compare_at(args.root, values_root, args.compare_at, args.primary_rev, args.paths_from, args.donated_list)
        for line in lines:
            print(line)
        return 1 if lines else 0
    if args.print_primary:
        try:
            print(verified_primary(args.root, values_root))
        except ValueError as err:
            print(f"{FAILED} {err}")
            return 1
        return 0
    lines = check(args.root, args.session_start, values_root)
    for line in lines:
        print(line)
    if args.session_start:
        print(fallback_line(args.root))
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main())
