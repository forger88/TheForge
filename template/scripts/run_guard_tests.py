#!/usr/bin/env python3
"""Run `unittest discover` with git made hermetic.

Every guard-test entry (pre-commit hook, full-suite command) goes through
this runner so a test whose git call strays onto a real remote fails within
seconds instead of hanging on a credential prompt or passing only online.
Arguments are those of `unittest discover` (`-s DIR -p PATTERN [-t TOP]`); `-p` may repeat, and `--jobs N` (or `GUARD_TEST_JOBS`) sets the worker count.
By default the tests run in parallel: the parent discovers every test id, splits them into units (a module, or below a size threshold its classes or chunks of methods),
and runs each unit as a fresh runner process (`--ids FILE`) with its own hermetic git config and run tag.
The parent fails the run unless the units' test counts add up to the discovered count, so a sharding bug never reads as a smaller green run.
`-f` (failfast) stops each unit at its first failure and, in a parallel run, starts no further unit once one has failed.
Ctrl-C (SIGINT to the runner) starts no further unit, kills the running ones and exits 130.
`--jobs 1`, an active coverage tracer, or an argument the runner does not parse keeps the serial `unittest discover` path.
After the result is printed it kills what the tests left running and ends the process with `os._exit`.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import clean_git_env, hermetic_git_env  # noqa: E402


RUN_TAG = "GUARD_TEST_RUN_TAG"
PROC = Path("/proc")
UNIT_PREFIX = "GUARD_TEST_UNIT "
JOBS_ENV = "GUARD_TEST_JOBS"
MIN_UNIT_TESTS = 5  # each unit pays an interpreter start and a module import, about 0.3 s
UNITS_PER_JOB = 8
UNIT_TIMEOUT = 3600  # seconds; a hung unit fails the run instead of holding the hook


def _tagged_pids(tag: str, exclude: int | None = None) -> list[int]:
    """Pids of every process but `exclude` (default: this one) whose environment carries this run's tag, however far it has been re-parented."""
    exclude = os.getpid() if exclude is None else exclude
    marker = f"{RUN_TAG}={tag}".encode()
    pids: list[int] = []
    for entry in PROC.iterdir():
        with contextlib.suppress(OSError):  # the process may exit between the listing and the read
            if entry.name.isdigit() and marker in (entry / "environ").read_bytes().split(b"\0"):
                pids.append(int(entry.name))
    return [pid for pid in pids if pid != exclude]


def _reap_children(tag: str) -> None:
    """Kill what a test left running: a survivor holding the inherited pipes keeps the hook's caller waiting after the result is printed.

    Linux only (it reads `/proc`): elsewhere the runner behaves as before.
    """
    if not PROC.is_dir():
        return
    pids = _tagged_pids(tag)
    # The runner's parent and init never carry this run's tag: a match naming either means the match is broken, so kill nothing.
    if {os.getppid(), 1} & set(pids):
        return
    for pid in pids:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def _flatten(suite: unittest.TestSuite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from _flatten(test)
        else:
            yield test


def _discover(start: str, patterns: list[str], top: str | None) -> tuple[dict[str, tuple[str, str]], list[str], int]:
    """Every discovered test id mapped to its (module, class), the patterns that found nothing, and the modules that skipped themselves at import."""
    loader, found, empty, module_skips = unittest.TestLoader(), {}, [], 0
    for pattern in patterns:
        saved_path = list(sys.path)
        try:
            tests = list(_flatten(loader.discover(start, pattern, top)))
        finally:
            sys.path[:] = saved_path  # a test module's import-time sys.path edit must not decide where the next pattern's modules import from
        if not tests:
            empty.append(pattern)
        for test in tests:
            if type(test).__module__ == "unittest.loader" and type(test).__name__ == "ModuleSkipped":
                module_skips += 1  # the loader's stand-in for a module that raised SkipTest: no unit can load its id
            elif isinstance(test, unittest.loader._FailedTest):
                # An import error is a unit of its own: loading the module name reproduces it as one failing test.
                found[test._testMethodName] = (test._testMethodName, "")
            else:
                found[test.id()] = (type(test).__module__, type(test).__name__)
    return found, empty, module_skips


def plan_units(found: dict[str, tuple[str, str]], jobs: int) -> list[list[str]]:
    """Group test ids into units, largest first; a unit never spans modules and holds at most `limit` ids."""
    limit = max(MIN_UNIT_TESTS, -(-len(found) // (jobs * UNITS_PER_JOB)))
    modules: dict[str, dict[str, list[str]]] = {}
    for test_id, (module, cls) in found.items():
        modules.setdefault(module, {}).setdefault(cls, []).append(test_id)
    units: list[list[str]] = []
    for classes in modules.values():
        packed: list[str] = []
        for group in classes.values():
            for n in range(0, len(group), limit):
                chunk = group[n : n + limit]
                if len(packed) + len(chunk) > limit:
                    units.append(packed)
                    packed = []
                packed += chunk
        units.append(packed)
    return sorted(units, key=len, reverse=True)


def _label(ids: list[str]) -> str:
    """The class (or import-error module) a unit starts with."""
    return ids[0].rsplit(".", 1)[0]


def _run_unit(ids: list[str], start: str, top: str | None, scratch: Path, number: int, failfast: bool = False) -> dict:
    ids_file = scratch / f"unit-{number}.ids"
    ids_file.write_text("\n".join(ids), encoding="utf-8")
    command = [sys.executable, str(Path(__file__).resolve()), "-s", start, "--ids", str(ids_file), "--jobs", "1"] + (["-t", top] if top else []) + (["-f"] if failfast else [])
    began = time.monotonic()
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=UNIT_TIMEOUT, errors="replace")
    except subprocess.TimeoutExpired:
        return {"label": _label(ids), "report": None, "code": "timeout", "seconds": UNIT_TIMEOUT, "stdout": "", "output": f"unit timed out after {UNIT_TIMEOUT}s"}
    report = next((json.loads(line[len(UNIT_PREFIX):]) for line in reversed(done.stderr.splitlines()) if line.startswith(UNIT_PREFIX)), None)
    return {"label": _label(ids), "report": report, "code": done.returncode,
            "seconds": time.monotonic() - began, "stdout": done.stdout, "output": done.stderr}


def _interrupted(pool: concurrent.futures.ThreadPoolExecutor) -> int:
    """Ctrl-C: queued units never start and running ones are killed, so the run ends at once instead of draining the queue."""
    pool.shutdown(wait=False, cancel_futures=True)
    if tag := os.environ.get(RUN_TAG):
        _reap_children(tag)
    print("run_guard_tests: interrupted", file=sys.stderr, flush=True)
    return 130


def _run_parallel(opts: argparse.Namespace, jobs: int) -> int:
    began = time.monotonic()
    found, empty, module_skips = _discover(opts.start, opts.pattern, opts.top)
    if not found and not module_skips:
        return 5
    bad: list[str] = [f"pattern {p!r} found no tests" for p in empty]
    ran = failed = executed = skipped = skips = 0
    cancelled = False
    with tempfile.TemporaryDirectory(prefix="guard-units-") as scratch, concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        units = plan_units(found, jobs)
        futures = [pool.submit(_run_unit, ids, opts.start, opts.top, Path(scratch), n, opts.failfast) for n, ids in enumerate(units)]
        try:
            for future in futures:
                if future.cancelled():
                    cancelled = True
                    continue
                unit = future.result()
                report = unit["report"]
                ok = report is not None and unit["code"] == 0
                if report is None:
                    bad.append(f"{unit['label']}: unit ended without a result (exit {unit['code']})")
                else:
                    ran += report["run"] + report["skipped"]
                    executed += report["run"]
                    skipped += report["skipped"]
                    skips += report["skips"]
                failed += not ok
                if not ok and opts.failfast:
                    for pending in futures:
                        pending.cancel()  # a unit already running finishes; none further starts
                sys.stdout.write(unit["stdout"])  # what the tests themselves printed, as a serial run shows it
                if ok:
                    print(f"ok   {unit['label']} ({report['run']} tests, {unit['seconds']:.1f}s)", file=sys.stderr, flush=True)
                else:
                    print(f"FAIL {unit['label']} (exit {unit['code']})\n{unit['output']}", file=sys.stderr, flush=True)
        except KeyboardInterrupt:
            return _interrupted(pool)
    if ran != len(found) and not cancelled:
        bad.append(f"units ran {ran} tests but discovery found {len(found)}")
    for problem in bad:
        print(f"run_guard_tests: {problem}", file=sys.stderr)
    skips += module_skips
    print(f"Ran {executed} tests in {time.monotonic() - began:.1f}s across {len(units)} units, {failed} failing" + (f", {skips} skipped" if skips else ""), file=sys.stderr, flush=True)
    if failed or bad:
        return 1
    return 5 if executed + module_skips == 0 else 0


def _class_level_skips(result: unittest.TestResult, names: list[str]) -> int:
    """Tests a skipped `setUpClass` or `setUpModule` never ran: they are accounted for, as a serial run accounts for them as skipped."""
    count = 0
    for holder, _reason in result.skipped:
        scope = re.fullmatch(r"setUp(?:Class|Module) \((.+)\)", holder.id())
        if scope:
            count += sum(1 for name in names if name.startswith(scope.group(1) + "."))
    return count


def _run_ids(opts: argparse.Namespace) -> int:
    """One unit: run the named test ids, then print the machine-readable result line the parent counts."""
    sys.path.insert(0, os.path.abspath(opts.top or opts.start))
    names = Path(opts.ids).read_text(encoding="utf-8").split("\n")
    program = unittest.main(module=None, argv=["unittest", *(["-f"] if opts.failfast else []), *names], exit=False)
    result = program.result
    sys.stderr.flush()
    unrun = _class_level_skips(result, names)
    holders = sum(1 for test, _ in result.skipped if re.match(r"setUp(?:Class|Module) ", test.id()))
    # "skipped" is the tests a skipped fixture never ran; "skips" is every skip, for display only.
    print(UNIT_PREFIX + json.dumps({"run": result.testsRun, "skipped": unrun, "skips": len(result.skipped) - holders + unrun}), file=sys.stderr, flush=True)
    return 0 if result.wasSuccessful() else 1


def _run_serial(opts: argparse.Namespace, extra: list[str]) -> int:
    if len(opts.pattern) == 1:
        rebuilt = ["-s", opts.start, "-p", *opts.pattern, *(["-t", opts.top] if opts.top else []), *(["-f"] if opts.failfast else []), *extra]
        program = unittest.main(module=None, argv=["unittest", "discover", *rebuilt], exit=False)
        result = program.result
    else:
        loader, suite = unittest.TestLoader(), unittest.TestSuite()
        empty = []
        for pattern in opts.pattern:
            saved_path = list(sys.path)
            try:
                found = loader.discover(opts.start, pattern, opts.top)
            finally:
                sys.path[:] = saved_path  # same hazard as `_discover`
            if not any(True for _ in _flatten(found)):
                empty.append(pattern)
            suite.addTests(found)
        result = unittest.TextTestRunner(stream=sys.stderr, failfast=opts.failfast).run(suite)
        for pattern in empty:
            print(f"run_guard_tests: pattern {pattern!r} found no tests", file=sys.stderr)
        if empty:
            return 1
    return 1 if not result.wasSuccessful() else (5 if result.testsRun == 0 else 0)


def _parse(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("-s", "--start-directory", dest="start", default=".")
    parser.add_argument("-p", "--pattern", action="append", default=None)
    parser.add_argument("-t", "--top-level-directory", dest="top", default=None)
    parser.add_argument("--jobs", type=int, default=None)
    parser.add_argument("--ids", default=None)
    parser.add_argument("-f", "--failfast", action="store_true")
    opts, extra = parser.parse_known_args(argv)
    opts.pattern = opts.pattern or ["test*.py"]
    return opts, extra


def _jobs(opts: argparse.Namespace) -> int:
    if opts.jobs is not None:
        return max(1, opts.jobs)
    with contextlib.suppress(KeyError, ValueError):
        return max(1, int(os.environ[JOBS_ENV]))
    return os.cpu_count() or 1


def _tracing() -> bool:
    """A builder's `coverage run` measures only this process, so a traced run stays serial."""
    return sys.gettrace() is not None or "coverage" in sys.modules


def main(argv: list[str]) -> int:
    opts, extra = _parse(argv)
    jobs = _jobs(opts)
    # A commit hook's GIT_INDEX_FILE and kin redirect every test's own git call at the invoking repository,
    # and the identity variables git exports to it override the identity a test's own commit sets.
    cleaned = {k: v for k, v in clean_git_env().items() if not k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))}
    os.environ.clear()
    os.environ.update(cleaned)
    tag = uuid.uuid4().hex
    os.environ[RUN_TAG] = tag
    with tempfile.TemporaryDirectory(prefix="hermetic-git-") as config_dir:
        os.environ.update(hermetic_git_env(Path(config_dir)))
        if opts.ids:
            status = _run_ids(opts)
        elif jobs == 1 or extra or _tracing():
            status = _run_serial(opts, extra)
        else:
            status = _run_parallel(opts, jobs)
    sys.stdout.flush()
    sys.stderr.flush()
    _reap_children(tag)
    return status


if __name__ == "__main__":
    status = main(sys.argv[1:])
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(status)  # a test's non-daemon thread would otherwise keep the interpreter, and so the hook's caller, waiting after the result
