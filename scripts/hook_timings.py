#!/usr/bin/env python3
"""Profile every pre-commit hook of one run: per-hook wall-clock time, ranked, with the time outside hooks.

Runs `pre-commit run --verbose` once and reads its own `- duration:` lines, so the hooks, stage and files are the ones a commit would use.
It is a profiler, not a per-commit step: it re-runs every hook, and a hook that rewrites files rewrites them here too, so run it in a throwaway worktree.
The report and the log hold only hook ids, statuses and timings, never a hook's output, because a hook such as a secret scanner prints the text it matched.
Usage: hook_timings.py [--from-ref REF --to-ref REF | --files PATH...] [--hook-stage STAGE] [--report PATH] [--log PATH] [--pre-commit CMD]
Exit status is pre-commit's own, so a failed hook is never read as a clean run.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import clean_git_env  # noqa: E402

STATUS_LINE = re.compile(r".+\.{3}(?:\(.*\))?(Passed|Failed|Skipped)")
HOOK_ID = re.compile(r"- hook id: (\S+)")
DURATION = re.compile(r"- duration: (\d+(?:\.\d+)?)s")
LOG_NAME = "forge-hook-timings.jsonl"


@dataclass(frozen=True)
class HookTiming:
    hook_id: str
    status: str
    seconds: float | None


def _record(lines: list[str], index: int) -> tuple[HookTiming, int] | None:
    """The record whose status line is `lines[index]`, with the index after its header lines, or None."""
    status = STATUS_LINE.fullmatch(lines[index])
    ident = HOOK_ID.fullmatch(lines[index + 1]) if index + 1 < len(lines) else None
    if status is None or ident is None:
        return None
    seconds: float | None = None
    index += 2
    while index < len(lines):
        duration = DURATION.fullmatch(lines[index])
        if duration is None:
            break
        seconds = float(duration.group(1))
        index += 1
    return HookTiming(ident.group(1), status.group(1), seconds), index


def parse_run_output(text: str) -> list[HookTiming]:
    """The hooks in `pre-commit run --verbose` output, in run order.

    A record is a status line directly followed by `- hook id:`, then its `- duration:` line.
    Anything after the header is the hook's own output and is never read, so a hook printing a fake duration or status line is not attributed.
    """
    lines = text.splitlines()
    timings: list[HookTiming] = []
    index = 0
    while index < len(lines):
        found = _record(lines, index)
        if found is None:
            index += 1
            continue
        timings.append(found[0])
        index = found[1]
    return timings


def ranked(timings: list[HookTiming]) -> list[HookTiming]:
    """Slowest first; a hook with no duration (skipped) goes last, in run order."""
    timed = sorted(((t.seconds, t) for t in timings if t.seconds is not None), key=lambda pair: pair[0], reverse=True)
    return [t for _, t in timed] + [t for t in timings if t.seconds is None]


def hook_seconds(timings: list[HookTiming]) -> float:
    return sum(t.seconds for t in timings if t.seconds is not None)


def overhead(timings: list[HookTiming], total_seconds: float) -> float:
    """Wall-clock time not inside any hook: environment setup, stashing and the diff after each hook."""
    return total_seconds - hook_seconds(timings)


def render_report(timings: list[HookTiming], total_seconds: float, meta: dict[str, str]) -> str:
    rows = ["| Rank | Hook id | Status | Seconds | Share of total |", "|---|---|---|---|---|"]
    for rank, timing in enumerate(ranked(timings), start=1):
        if timing.seconds is None:
            rows.append(f"| {rank} | {timing.hook_id} | {timing.status} | - | - |")
        else:
            share = 100 * timing.seconds / total_seconds if total_seconds else 0.0
            rows.append(f"| {rank} | {timing.hook_id} | {timing.status} | {timing.seconds:.2f} | {share:.1f}% |")
    header = [f"- {key}: {value}" for key, value in meta.items()]
    header += [
        f"- total wall-clock: {total_seconds:.2f}s",
        f"- sum of hook durations: {hook_seconds(timings):.2f}s",
        f"- overhead outside hooks: {overhead(timings, total_seconds):.2f}s",
    ]
    return "# Hook timings\n\n" + "\n".join(header) + "\n\n" + "\n".join(rows) + "\n"


def log_record(timings: list[HookTiming], total_seconds: float, meta: dict[str, str]) -> str:
    return json.dumps(
        {
            **meta,
            "total": round(total_seconds, 2),
            "overhead": round(overhead(timings, total_seconds), 2),
            "hooks": [{"id": t.hook_id, "status": t.status, "seconds": t.seconds} for t in ranked(timings)],
        },
        sort_keys=True,
    )


def _git(*args: str) -> str:
    done = subprocess.run(["git", *args], capture_output=True, text=True, check=False, env=clean_git_env())
    return done.stdout.strip() if done.returncode == 0 else ""


def default_log_path() -> Path:
    common = _git("rev-parse", "--git-common-dir")
    return Path(common).resolve() / LOG_NAME if common else Path(LOG_NAME)


def build_command(args: argparse.Namespace) -> list[str]:
    command = [*shlex.split(args.pre_commit), "run", "--verbose", "--color", "never", "--hook-stage", args.hook_stage]
    if args.from_ref:
        command += ["--from-ref", args.from_ref, "--to-ref", args.to_ref]
    elif args.files:
        command += ["--files", *args.files]
    return command


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-ref")
    parser.add_argument("--to-ref")
    parser.add_argument("--files", nargs="+")
    parser.add_argument("--hook-stage", default="pre-commit")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--pre-commit", default="pre-commit")
    args = parser.parse_args(argv)
    if bool(args.from_ref) != bool(args.to_ref):
        parser.error("--from-ref and --to-ref go together")
    return args


def run_meta(args: argparse.Namespace) -> dict[str, str]:
    return {
        "repo": Path(_git("rev-parse", "--show-toplevel")).resolve().name,
        "head": _git("rev-parse", "--short", "HEAD") or "unknown",
        "range": f"{args.from_ref}..{args.to_ref}" if args.from_ref else "staged or --files",
        "stage": args.hook_stage,
    }


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    started = time.monotonic()
    done = subprocess.run(build_command(args), capture_output=True, text=True, check=False)
    total = time.monotonic() - started
    timings = parse_run_output(done.stdout + "\n" + done.stderr)
    meta = run_meta(args)
    report = render_report(timings, total, meta)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    log = args.log or default_log_path()
    with log.open("a", encoding="utf-8") as handle:
        handle.write(log_record(timings, total, meta) + "\n")
    print(report)
    if done.returncode != 0:
        sys.stdout.write(done.stdout)
        sys.stderr.write(done.stderr)
    return done.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
