#!/usr/bin/env python3
"""Run the guard tests that cover the scripts a commit changes, or the whole suite.

`pre-commit` hands this hook the changed files it triggers on (`pass_filenames: true`, `require_serial: true`).
Scoping is allowed only when every changed script is named by some test, and every file outside the scripts directory is a data or prose file (not `.py` or `.sh`, not a render input under `template/`, `copier.yml` or `.copier-answers.yml`, not a templated script) that some test names.
A file outside the scripts directory is named by its base name with a trailing `.jinja` removed, or for a skill's `SKILL.md` by its skill directory name.
Anything else, a deletion anywhere in the repository, staged or between a `--from-ref`/`--to-ref` pair (a hook never receives deleted files, and its trigger reaches paths outside the scripts directory) and any error while mapping, runs the full suite: a wrongly narrow run is the risk, a wide one is only slow.
The map is static and read-only (file contents are matched, never imported).
A pass on exactly the same tree content is reused in a commit-hook or ref-range run, never in `--all-files` (see `cache_readable`).
Usage: select_guard_tests.py -s DIR -p PATTERN -- FILES...  (`-p` is used only when the full suite runs; a scoped run passes each test file's name)
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import clean_git_env, looks_like_flag  # noqa: E402

RUNNER = Path(__file__).resolve().parent / "run_guard_tests.py"
# Files whose change can alter how every test runs, or this selection itself; the selector's own test selects itself like any test.
ALWAYS_FULL = frozenset({"run_guard_tests.py", "select_guard_tests.py"})
# Outside the scripts directory only prose and data files are mapped by name: a test imports a script by its stem, so a script's file name would under-select.
UNMAPPED_SUFFIXES = frozenset({".py", ".sh"})
# Render inputs: tests that render the template read these without naming them, so a change to one runs the full suite.
RENDER_INPUT_FILES = frozenset({"copier.yml", ".copier-answers.yml"})
RENDER_INPUT_DIR = "template"
# A test that enumerates the scripts directory at run time names no script, yet breaks when one changes.
DYNAMIC_CALL = re.compile(r"\b(glob|rglob|iterdir|listdir|walk)\(")
DYNAMIC_IMPORT = re.compile(r"\b(import_module|__import__)\(")
# Tests that scan every script a hook runs without listing the scripts directory or naming a script, so no text match can choose them.
WHOLE_TREE_SCANNERS = frozenset({"test_hooks_make_no_network_call.py"})
# `run_guard_tests.py` exits 5 when discovery finds no tests.
NO_TESTS = 5
PASS_RECORD_MAX_AGE_DAYS = 14


def _is_test(name: str) -> bool:
    return name.startswith("test_") and name.endswith(".py")


def _stem_pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"\b{re.escape(Path(name).stem)}\b")


def _is_mapped_by_name(path: PurePosixPath) -> bool:
    """True for a prose or data file outside the scripts directory that is not a render input or a templated script."""
    name = path.name.removesuffix(".jinja")
    if "{%" in path.as_posix() or path.name in RENDER_INPUT_FILES or path.parts[:1] == (RENDER_INPUT_DIR,):
        return False
    return PurePosixPath(name).suffix not in UNMAPPED_SUFFIXES


def _name_pattern(path: PurePosixPath) -> re.Pattern[str]:
    """The text a test uses to name a file outside the scripts directory: its base name, or a skill's directory name."""
    name = path.name.removesuffix(".jinja")
    token = path.parent.name if name == "SKILL.md" else name
    # Hyphens, dots and word characters bound the name on the left so `x.md` does not match inside `ax.md`.
    return re.compile(rf"(?<![A-Za-z0-9_.-]){re.escape(token)}(?![A-Za-z0-9_-])")


def _enumerates_directory(text: str, directory: str) -> bool:
    """True when a line holds a directory-listing call and the directory's name, on that line or the line before."""
    lines = text.splitlines()
    # Letters and digits bound the name, so a constant such as `_SCRIPTS_DIR` counts but `myscripts` does not.
    word = re.compile(rf"(?<![A-Za-z0-9]){re.escape(directory)}(?![A-Za-z0-9])", re.I)
    for number, line in enumerate(lines):
        if DYNAMIC_CALL.search(line) and any(word.search(near) for near in lines[max(0, number - 1) : number + 1]):
            return True
    return False


def _closure(seed: set[str], pool: list[str], texts: dict[str, str]) -> set[str]:
    """The seed plus every pool file naming a member of the growing set, to a fixed point."""
    members = set(seed)
    grew = True
    while grew:
        grew = False
        for other in sorted(set(pool) - members):
            if any(_stem_pattern(member).search(texts[other]) for member in members):
                members.add(other)
                grew = True
    return members


def select(changed: list[str], scripts_dir: Path) -> tuple[list[str] | None, str]:
    """Return (test file names, reason), or (None, reason) meaning run the full suite."""
    if not changed:
        return None, "no changed files"
    names: list[str] = []
    outside: list[PurePosixPath] = []
    for raw in changed:
        path = PurePosixPath(raw)
        if path.parent != PurePosixPath(scripts_dir.as_posix()):
            if not _is_mapped_by_name(path):
                return None, f"{raw} is not directly under {scripts_dir.as_posix()}"
            outside.append(path)
            continue
        if path.name.startswith("_") or path.name in ALWAYS_FULL:
            return None, f"{path.name} is shared by every test"
        names.append(path.name)
    texts = {p.name: p.read_text(encoding="utf-8") for p in sorted(scripts_dir.iterdir()) if p.is_file()}
    missing = [name for name in names if name not in texts]
    if missing:
        return None, f"{missing[0]} is not in {scripts_dir.as_posix()}"
    tests = sorted(name for name in texts if _is_test(name))
    sources = sorted(name for name in texts if not _is_test(name))
    # A test importing a shared helper from a changed test module breaks when that module changes; the pool is tests only, since the runner exits 5 on a non-test file.
    chosen = _closure({name for name in names if _is_test(name)}, tests, texts)
    for changed_source in (name for name in names if not _is_test(name)):
        closure = _closure({changed_source}, sources, texts)
        covering = {t for t in tests if any(_stem_pattern(member).search(texts[t]) for member in closure)}
        if not covering:
            return None, f"{changed_source} is named by no test"
        chosen |= covering
    for path in outside:
        pattern = _name_pattern(path)
        covering = {t for t in tests if pattern.search(texts[t])}
        if not covering:
            return None, f"{path.as_posix()} is named by no test"
        chosen |= covering
    chosen |= {t for t in tests if t in WHOLE_TREE_SCANNERS or DYNAMIC_IMPORT.search(texts[t]) or _enumerates_directory(texts[t], scripts_dir.name)}
    return sorted(chosen), "static name map"


def _deleted(*diff_args: str, keep: tuple[str, ...] = ()) -> list[str]:
    """Deleted paths from one `git diff`; `check=True` is load-bearing: a failed lookup must raise so `main` widens to the full suite."""
    done = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "--diff-filter=D", "-z", *diff_args],
        capture_output=True, text=True, check=True, env=clean_git_env(keep),
    )
    return [name for name in done.stdout.split("\0") if name]


def staged_deletions() -> list[str]:
    """Paths the commit in progress deletes, a rename's old name included; `pre-commit` never hands deleted files to a hook."""
    # `git commit -a` and `git commit <path>` point the hook at a temporary index; stripping GIT_INDEX_FILE would read the real one and miss the deletion.
    return _deleted("--cached", keep=("GIT_INDEX_FILE",))


def ref_deletions() -> list[str]:
    """Paths deleted from the merge base of `PRE_COMMIT_FROM_REF` and `PRE_COMMIT_TO_REF`; nothing is read unless both are set."""
    start, end = os.environ.get("PRE_COMMIT_FROM_REF"), os.environ.get("PRE_COMMIT_TO_REF")
    if not start or not end:
        return []
    # A `-`-leading value would be parsed by git as an option (`--output=` writes a file, `-S` narrows the diff silently); raising widens the run.
    if looks_like_flag(start) or looks_like_flag(end):
        raise ValueError("a ref in PRE_COMMIT_FROM_REF or PRE_COMMIT_TO_REF starts with '-'")
    return _deleted(f"{start}...{end}", "--")


def _run(args: list[str]) -> int:
    return subprocess.run([sys.executable, str(RUNNER), *args], check=False).returncode


def cache_readable(env: dict[str, str]) -> bool:
    """True only in a commit-hook run or a ref-range run; `--all-files` and every other shape run the tests."""
    return "GIT_INDEX_FILE" in env or ("PRE_COMMIT_FROM_REF" in env and "PRE_COMMIT_TO_REF" in env)


def _git(*args: str, env: dict[str, str] | None = None, cwd: str | None = None) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True, env=env or clean_git_env(), cwd=cwd).stdout.strip()


def tree_id() -> str:
    """Git tree of the working tree as the hook sees it (tracked and untracked, not ignored), written through a temporary copy of the index so the commit's own index is untouched."""
    top = _git("rev-parse", "--show-toplevel")
    source = _git("rev-parse", "--git-path", "index", cwd=top)
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "index"
        stamp = os.stat(Path(top, source))
        shutil.copyfile(Path(top, source), scratch)
        # Hazard: git trusts an entry whose stat matches unless the entry's mtime is not older than the index file's, so the copy keeps the source's stamp from before the copy; a fresh mtime hides same-size edits.
        # An OSError here propagates: an empty index would omit tracked-but-ignored files, and `open_cache` runs the tests without a cache on any error.
        os.utime(scratch, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        env = {**clean_git_env(), "GIT_INDEX_FILE": str(scratch)}
        _git("add", "-A", env=env, cwd=top)
        return _git("write-tree", env=env, cwd=top)


def pass_key(tree: str, scripts_dir: str, target: str, today: str) -> dict[str, object]:
    """Every input a stored pass depends on; `target` is a test file name, or `full:<pattern>`."""
    return {
        "format": 1, "tree": tree, "scripts_dir": scripts_dir, "target": target,
        "python": sys.version, "executable": sys.executable, "date": today,
    }


class PassCache:
    """Passes only, under the git common directory; like `guard_rules.py`'s red cache, an unsigned local file keyed by content (T56a)."""

    def __init__(self, directory: Path, tree: str, scripts_dir: str, today: str, readable: bool) -> None:
        self.directory, self.tree, self.scripts_dir, self.today = directory, tree, scripts_dir, today
        self.readable = readable

    def _path(self, target: str) -> tuple[Path, dict[str, object]]:
        key = pass_key(self.tree, self.scripts_dir, target, self.today)
        return self.directory / (hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest() + ".json"), key

    def has(self, target: str) -> bool:
        if not self.readable:
            return False
        path, key = self._path(target)
        with contextlib.suppress(OSError, ValueError):
            data = json.loads(path.read_text(encoding="utf-8"))
            return isinstance(data, dict) and data.get("key") == key and data.get("pass") is True
        return False

    def store(self, *targets: str) -> None:
        """Record a pass for each target, only when the tree is still the one `self.tree` named before the run."""
        # Hazard: a file still changed at the end of the run must not leave a pass for a tree the tests never all saw; an edit undone inside the window is invisible here.
        try:
            unchanged = tree_id() == self.tree
        except Exception:  # noqa: BLE001 - an unreadable tree stores nothing
            unchanged = False
        if not unchanged:
            print("guard-script-tests: the tree changed during the run; not storing a pass", flush=True)
            return
        for target in targets:
            path, key = self._path(target)
            with contextlib.suppress(OSError):
                self.directory.mkdir(parents=True, exist_ok=True)
                fd, tmp = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump({"key": key, "pass": True}, handle, sort_keys=True)
                os.replace(tmp, path)
        with contextlib.suppress(OSError):
            cutoff = time.time() - PASS_RECORD_MAX_AGE_DAYS * 86400
            for old in self.directory.glob("*.json"):
                if old.stat().st_mtime < cutoff:
                    old.unlink(missing_ok=True)


def open_cache(directory: Path, env: dict[str, str]) -> PassCache | None:
    """The pass cache for this run, or None (run the tests as without a cache) on any error."""
    try:
        top = _git("rev-parse", "--show-toplevel")
        common = Path(top) / _git("rev-parse", "--git-common-dir", cwd=top)
        today = datetime.now(timezone.utc).date().isoformat()
        return PassCache(common / "guard-tests-pass-cache", tree_id(), str(directory), today, cache_readable(env))
    except Exception as error:  # noqa: BLE001 - any cache failure runs the tests as without a cache
        print(f"guard-script-tests: pass cache unavailable ({type(error).__name__}); running the tests", flush=True)
    return None


def _pattern(runner_args: list[str]) -> str:
    return runner_args[runner_args.index("-p") + 1] if "-p" in runner_args else ""


def main(argv: list[str]) -> int:
    if "--" not in argv:
        print("select_guard_tests: expected `-s DIR -p PATTERN -- FILES...`", file=sys.stderr)
        return 2
    split = argv.index("--")
    runner_args, files = argv[:split], argv[split + 1 :]
    try:
        directory = Path(runner_args[runner_args.index("-s") + 1])
        deleted = [*staged_deletions(), *ref_deletions()]
        chosen, reason = (None, f"{deleted[0]} is deleted") if deleted else select(files, directory)
    except Exception as error:  # noqa: BLE001 - any mapper failure must widen to the full suite
        chosen, reason = None, f"selection failed: {type(error).__name__}"
    cache = open_cache(directory, dict(os.environ)) if "-s" in runner_args else None
    full = f"full:{_pattern(runner_args)}"
    if chosen is None:
        print(f"guard-script-tests: full suite ({reason})", flush=True)
        if cache is not None and cache.has(full):
            print(f"guard-script-tests: reused a full-suite pass on this tree ({cache.tree[:12]})", flush=True)
            return 0
        code = _run(runner_args)
        if cache is not None and code == 0:
            cache.store(full)
        return code
    print(f"guard-script-tests: scoped to {len(chosen)} files ({', '.join(chosen)})", flush=True)
    # Read before any test of this run executes, so a test cannot plant a pass this run then reads.
    reused = [name for name in chosen if cache is not None and (cache.has(full) or cache.has(name))]
    if reused:
        print(f"guard-script-tests: reused a pass on this tree for {len(reused)} of {len(chosen)} files", flush=True)
    todo = [n for n in chosen if n not in reused]
    if not todo:
        return 0
    # One runner call, so the remaining files run in parallel; the runner fails a file that discovers no tests.
    code = _run(["-s", str(directory), *(arg for name in todo for arg in ("-p", name))])
    if code != 0:
        print(f"guard-script-tests: scoped run exited {code}" + (" (found no tests)" if code == NO_TESTS else ""))
        return 1
    if cache is not None:
        cache.store(*todo)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
