#!/usr/bin/env python3
"""List, and optionally neuter one at a time, the rules of a Python guard script of the kinds below.

A builder runs this before opening a PR that changes a guard script under
`template/scripts/` or `scripts/`. It enumerates each rule on the lines the diff
changed, turns that rule off in a throwaway git worktree, runs only the guard's own
tests, and reports which rules show red. A rule that stays green is a rule no test
needs, so the PR's `Evidence:` line cannot honestly claim it is covered.

Contract: the builder's checkout is never modified (a clean tree is required, and
every neutered file is written only inside the throwaway worktree); the baseline
(the unparse round trip, nothing neutered) must pass first; `red` means a test failed
after the neutered module still imported. The throwaway copy is `ast.unparse` output, so comments and formatting are gone there. A rule the helper cannot neuter safely is
reported `manual`, never skipped.

Exit codes: 0 every rule red (manual items still need a hand result on `Evidence:`)
or `--list`; 1 a rule is green or timed out; 2 refused (dirty tree, baseline not
green, no git repository, a target outside the repository, bad usage).
"""

from __future__ import annotations

import argparse
import ast
import dataclasses
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TypeGuard

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_env import clean_git_env  # noqa: E402

KINDS_HELP = """\
Rule kinds, for each node on a changed line:
  test       an `if`, `elif`, `while` or conditional-expression test becomes False;
             an `assert` test becomes True (the check is off)
  operand    one operand of an `and`/`or` is dropped
  element    one element of a tuple, list, set or dict literal is dropped
  except     one statement of an `except` body becomes `pass`
  alt        one alternative of a regex `|` group is dropped
  anchor     one regex anchor (^ $ \\A \\Z \\b \\B) is dropped
  lookaround one regex lookaround group is dropped
  member     one member of a regex character class (two or more) is dropped
A regex is a string constant passed as the first or `pattern=` argument to re.compile,
search, match, fullmatch, sub, subn, split, findall or finditer, or a module-level name
assigned such a constant. Anything that cannot be handled safely is listed `manual`.
Not enumerated, so neuter by hand: `.strip()` character sets, quantifiers, comparisons,
module constants a test imports, and patterns built from tuples."""

RE_FUNCS = frozenset({"compile", "search", "match", "fullmatch", "sub", "subn", "split", "findall", "finditer"})
VERBOSE_NAMES = frozenset({"X", "VERBOSE"})
ANCHOR_ESCAPES = frozenset("AZbB")
DEFAULT_TIMEOUT = 300
GIT_TIMEOUT = 60
SCRIPT_DIRS = ("template/scripts", "scripts")


@dataclasses.dataclass(frozen=True)
class Rule:
    """One neuterable rule; `walk` indexes the node in `ast.walk` order, `sub` the part of it."""

    line: int
    kind: str
    desc: str
    walk: int
    sub: int = 0
    pattern: str = ""
    manual: str = ""
    span: tuple[int, int] = dataclasses.field(kw_only=True)  # first and last line of the node that governs scope


class Refused(Exception):
    """The run cannot proceed; exit 2."""


# --- regex scanner ---------------------------------------------------------------------------


@dataclasses.dataclass
class _Frame:
    start: int
    content: int
    lookaround: bool
    bars: list[int] = dataclasses.field(default_factory=list)


def _class_members(p: str, i: int) -> tuple[list[tuple[int, int]], int]:
    """Member spans of the character class opening at p[i] == '[', and the index past its ']'."""
    j = i + 1
    if j < len(p) and p[j] == "^":
        j += 1
    members: list[tuple[int, int]] = []
    first = True

    def one(k: int) -> int:
        if p[k] != "\\":
            return k + 1
        # Escapes longer than two characters (\x, \u, \U, \N{}, octal) are one member.
        for lead, width in (("x", 2), ("u", 4), ("U", 8)):
            if p.startswith(lead, k + 1):
                return min(k + 2 + width, len(p))
        if p.startswith("N{", k + 1) and "}" in p[k:]:
            return p.index("}", k) + 1
        octal = re.match(r"[0-7]{1,3}", p[k + 1 :])
        return k + 1 + (len(octal.group()) if octal else 1)

    while j < len(p) and (p[j] != "]" or first):
        first = False
        end = one(j)
        if end < len(p) - 1 and p[end] == "-" and p[end + 1] != "]":
            end = one(end + 1)
        members.append((j, end))
        j = end
    return members, j + 1


def _group_prefix(p: str, i: int) -> tuple[int, bool, bool]:
    """(content start, is lookaround, is a standalone flag group) for the group at p[i]."""
    if p.startswith("(?", i):
        rest = p[i + 2 : i + 5]
        if rest[:1] in ("=", "!") or rest[:2] in ("<=", "<!"):
            return i + 2 + (1 if rest[0] in "=!" else 2), True, False
        close, colon, angle = p.find(")", i), p.find(":", i), p.find(">", i)
        if close == -1:
            return len(p), False, True
        if rest[:2] == "P<" and angle != -1:
            return angle + 1, False, False
        if rest[:1] == "(":  # conditional group: the yes|no alternatives start after the condition
            return close + 1, False, False
        if colon != -1 and colon < close:
            return colon + 1, False, False
        return close + 1, False, True
    return i + 1, False, False


def regex_rules(p: str) -> tuple[list[tuple[str, str, str]], str]:
    """(kind, description, neutered pattern) for each rule of `p`, and a manual reason or ''."""
    if re.search(r"\(\?[a-zA-Z]*x", p):
        return [], "verbose pattern"
    spans: list[tuple[str, str, int, int]] = []
    frames = [_Frame(0, 0, False)]
    i = 0
    while i < len(p):
        c = p[i]
        if c == "\\":
            if p[i + 1 : i + 2] in ANCHOR_ESCAPES:
                spans.append(("anchor", f"anchor {p[i : i + 2]}", i, i + 2))
            i += 2
        elif c == "[":
            members, i2 = _class_members(p, i)
            if len(members) >= 2:
                spans += [("member", f"class member {p[a:b]!r}", a, b) for a, b in members]
            i = i2
        elif c in "^$":
            spans.append(("anchor", f"anchor {c}", i, i + 1))
            i += 1
        elif c == "(":
            content, look, flags_only = _group_prefix(p, i)
            if flags_only:
                i = content
                continue
            frames.append(_Frame(i, content, look))
            i = content
        elif c == "|":
            frames[-1].bars.append(i)
            i += 1
        elif c == ")" and len(frames) > 1:
            frame = frames.pop()
            if frame.lookaround:
                spans.append(("lookaround", f"lookaround {p[frame.start : i + 1]}", frame.start, i + 1))
            _alternatives(p, frame, i, spans)
            i += 1
        else:
            i += 1
    _alternatives(p, frames[0], len(p), spans)
    out = []
    for kind, desc, a, b in spans:
        out.append((kind, desc, p[:a] + p[b:]))
    return out, ""


def _alternatives(p: str, frame: _Frame, end: int, spans: list[tuple[str, str, int, int]]) -> None:
    if not frame.bars:
        return
    cuts = [frame.content - 1, *frame.bars, end]
    for n in range(len(cuts) - 1):
        a, b = cuts[n] + 1, cuts[n + 1]
        text = p[a:b]
        if n < len(cuts) - 2:
            spans.append(("alt", f"alternative {text!r}", a, b + 1))
        else:
            spans.append(("alt", f"alternative {text!r}", a - 1, b))


# --- python rule enumeration ----------------------------------------------------------------


def _span(node: ast.AST) -> tuple[int, int]:
    first = getattr(node, "lineno", 0)
    return first, getattr(node, "end_lineno", first)


def _in_scope(span: tuple[int, int], lines: set[int] | None) -> bool:
    return lines is None or any(span[0] <= ln <= span[1] for ln in lines)


def _short(text: str, n: int = 40) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _is_re_call(node: ast.AST) -> TypeGuard[ast.Call]:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "re"
        and node.func.attr in RE_FUNCS
    )


def _verbose_flag(call: ast.Call) -> bool:
    for arg in [*call.args[1:], *(k.value for k in call.keywords)]:
        for sub in ast.walk(arg):
            name = sub.attr if isinstance(sub, ast.Attribute) else sub.id if isinstance(sub, ast.Name) else ""
            if name in VERBOSE_NAMES:
                return True
    return False


def _pattern_nodes(nodes: list[ast.AST]) -> tuple[dict[int, ast.Constant], list[tuple[ast.Call, str]]]:
    """Regex string constants keyed by walk index, and calls whose pattern is computed or verbose."""
    index = {id(n): i for i, n in enumerate(nodes)}
    consts: dict[str, ast.expr] = {}
    for node in nodes:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    consts[tgt.id] = node.value
    found: dict[int, ast.Constant] = {}
    manual: list[tuple[ast.Call, str]] = []
    for node in nodes:
        if not _is_re_call(node):
            continue
        arg = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "pattern"), None)
        if isinstance(arg, ast.Name) and arg.id in consts:
            arg = consts[arg.id]
        if _verbose_flag(node):
            manual.append((node, "verbose pattern"))
        elif isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            found[index[id(arg)]] = arg
        else:
            manual.append((node, "computed or f-string pattern"))
    return found, manual


def _simple_rules(node: ast.AST, w: int) -> list[Rule]:
    rules: list[Rule] = []
    line = getattr(node, "lineno", 0)
    if isinstance(node, (ast.If, ast.While, ast.IfExp)):
        kw = type(node).__name__.lower()
        rules.append(Rule(node.test.lineno, "test", f"{kw} test `{_short(ast.unparse(node.test))}` -> False", w, span=_span(node.test)))
    elif isinstance(node, ast.Assert):
        rules.append(Rule(line, "test", f"assert `{_short(ast.unparse(node.test))}` -> True", w, span=_span(node.test)))
    elif isinstance(node, ast.BoolOp):
        for n, v in enumerate(node.values):
            op = "and" if isinstance(node.op, ast.And) else "or"
            rules.append(Rule(v.lineno, "operand", f"drop {op} operand `{_short(ast.unparse(v))}`", w, n, span=_span(node)))
    elif isinstance(node, ast.ExceptHandler):
        for n, stmt in enumerate(node.body):
            rules.append(Rule(stmt.lineno, "except", f"except body `{_short(ast.unparse(stmt))}` -> pass", w, n, span=_span(node)))
    return rules


def _element_rules(node: ast.AST, w: int) -> list[Rule]:
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and not isinstance(getattr(node, "ctx", None), ast.Store):
        return [Rule(e.lineno, "element", f"drop element `{_short(ast.unparse(e))}`", w, n, span=_span(node)) for n, e in enumerate(node.elts)]
    if isinstance(node, ast.Dict):
        return [
            Rule(k.lineno, "element", f"drop key `{_short(ast.unparse(k))}`", w, n, span=_span(node))
            for n, k in enumerate(node.keys)
            if k is not None
        ]
    return []


def _annotation_ids(nodes: list[ast.AST]) -> set[int]:
    """Node ids inside a type annotation: never rules, since annotations are not evaluated by the guard."""
    roots = []
    for node in nodes:
        if isinstance(node, (ast.AnnAssign, ast.arg)) and node.annotation is not None:
            roots.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
            roots.append(node.returns)
    return {id(n) for root in roots for n in ast.walk(root)}


def enumerate_rules(source: str, lines: set[int] | None) -> list[Rule]:
    """Every rule of `source` whose governing node overlaps `lines` (None: all); a changed element pulls in its siblings."""
    nodes = list(ast.walk(ast.parse(source)))
    typing = _annotation_ids(nodes)
    rules: list[Rule] = []
    for w, node in enumerate(nodes):
        if id(node) not in typing:
            rules += [r for r in [*_simple_rules(node, w), *_element_rules(node, w)] if _in_scope(r.span, lines)]
    found, manual = _pattern_nodes(nodes)
    for w, const in found.items():
        span = _span(const)
        if not _in_scope(span, lines):
            continue
        pats, why = regex_rules(str(const.value))
        if why:
            rules.append(Rule(const.lineno, "manual", "regex constant", w, manual=why, span=span))
        for n, (kind, desc, neutered) in enumerate(pats):
            try:
                re.compile(neutered)
            except re.error:
                rules.append(Rule(const.lineno, kind, desc, w, n, manual="neutered pattern does not compile", span=span))
            else:
                rules.append(Rule(const.lineno, kind, desc, w, n, pattern=neutered, span=span))
    for call, why in manual:
        if _in_scope(_span(call), lines):
            rules.append(Rule(call.lineno, "manual", _short(ast.unparse(call)), -1, manual=why, span=_span(call)))
    return sorted(rules, key=lambda r: (r.line, r.walk))


# --- neutering -------------------------------------------------------------------------------


def _neuter_node(node: ast.AST, rule: Rule) -> None:
    if rule.kind == "test":
        node.test = ast.Constant(isinstance(node, ast.Assert))  # type: ignore[attr-defined]
    elif rule.kind == "operand":
        node.values.pop(rule.sub)  # type: ignore[attr-defined]
    elif rule.kind == "except":
        node.body[rule.sub] = ast.Pass()  # type: ignore[attr-defined]
    elif isinstance(node, ast.Dict):
        node.keys.pop(rule.sub)
        node.values.pop(rule.sub)
    elif rule.kind == "element":
        node.elts.pop(rule.sub)  # type: ignore[attr-defined]
    else:
        node.value = rule.pattern  # type: ignore[attr-defined]


def neuter(source: str, rule: Rule | None) -> str:
    """`source` with `rule` turned off (None: the unparse round trip alone)."""
    tree = ast.parse(source)
    if rule is not None:
        _neuter_node(list(ast.walk(tree))[rule.walk], rule)
    return ast.unparse(ast.fix_missing_locations(tree)) + "\n"


# --- git and test running --------------------------------------------------------------------


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *args], cwd=cwd, env=clean_git_env(), capture_output=True, text=True, timeout=GIT_TIMEOUT, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refused(f"git {' '.join(args)} failed: {exc}") from exc


def changed_lines(root: Path, base: str, file: str) -> set[int]:
    out = _git(["diff", "-U0", f"{base}...HEAD", "--", file], root).stdout
    lines: set[int] = set()
    for m in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", out, re.M):
        start, count = int(m.group(1)), int(m.group(2) or 1)
        lines.update(range(start, start + count))
    return lines


def default_targets(root: Path, base: str) -> list[str]:
    out = _git(["diff", "--name-only", "--diff-filter=AM", f"{base}...HEAD"], root)
    if out.returncode != 0:
        raise Refused(f"cannot diff against {base}: {out.stderr.strip()}")
    names = []
    for name in out.stdout.split():
        path = Path(name)
        if name.endswith(".py") and str(path.parent) in SCRIPT_DIRS and not path.name.startswith("test_"):
            names.append(name)
    return names


def mirror_of(root: Path, file: str) -> str | None:
    path = Path(file)
    if str(path.parent) != "scripts":
        return None
    twin = root / "template" / "scripts" / path.name
    if twin.is_file() and twin.read_bytes() == (root / file).read_bytes():
        return f"template/scripts/{path.name}"
    return None


def find_tests(directory: Path, stem: str) -> list[str]:
    word = re.compile(rf"\b{re.escape(stem)}\b")
    return sorted(
        t.stem
        for t in directory.glob("test_*.py")
        if t.stem != f"test_{stem}" and word.search(t.read_text(encoding="utf-8"))
    ) + ([f"test_{stem}"] if (directory / f"test_{stem}.py").is_file() else [])


def _run(cmd: list[str], cwd: Path, timeout: int) -> str:
    """'pass', 'fail' or 'timeout' for `cmd`."""
    try:
        done = subprocess.run(cmd, cwd=cwd, env=clean_git_env(), capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return "timeout"
    return "pass" if done.returncode == 0 else "fail"


def repo_relative(root: Path, name: str) -> str:
    """`name` as a repo-relative posix path; refuses anything resolving outside `root`."""
    resolved = (root / name).resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        raise Refused(f"{name} is outside the repository at {root}") from None


def run_rule(work: Path, file: str, source: str, rule: Rule | None, tests: list[str], timeout: int) -> str:
    """'red', 'green', 'timeout' or 'manual: ...' for one neutered module; None rule is the baseline."""
    target = work / file
    # Hazard: this write must never leave `work`, or it neuters the builder's real checkout.
    if not target.resolve().is_relative_to(work.resolve()):
        raise Refused(f"{file} would be written outside the throwaway worktree")
    target.write_text(neuter(source, rule), encoding="utf-8")
    cwd = target.parent
    stem = target.stem
    # -B: a stale .pyc from the previous rule could pass for this one when sizes and mtimes match.
    imported = _run([sys.executable, "-B", "-c", f"import {stem}"], cwd, timeout)
    if imported != "pass":
        return "manual: neutered module does not import" if rule is not None else "baseline-fail"
    result = _run([sys.executable, "-B", "-m", "unittest", "-f", *tests], cwd, timeout)
    if rule is None:
        return "pass" if result == "pass" else "baseline-fail"
    return {"fail": "red", "pass": "green", "timeout": "timeout"}[result]


# --- driver ----------------------------------------------------------------------------------


@dataclasses.dataclass
class FileReport:
    """One file's per-rule lines, status counts, and `line N: reason` for each manual item."""

    file: str
    lines: list[str] = dataclasses.field(default_factory=list)
    counts: dict[str, int] = dataclasses.field(default_factory=lambda: {"red": 0, "green": 0, "timeout": 0, "manual": 0})
    manual: list[str] = dataclasses.field(default_factory=list)


def report_file(
    root: Path, work: Path | None, file: str, lines: set[int] | None, tests: list[str] | None, timeout: int
) -> FileReport:
    """Enumerate `file`'s rules; with a throwaway worktree `work`, also run each one."""
    source = (root / file).read_text(encoding="utf-8")
    rules = enumerate_rules(source, lines)
    report = FileReport(file)
    if work is None:
        report.lines = [f"{file}:{r.line} {r.kind} {r.desc}" + (f": manual: {r.manual}" if r.manual else "") for r in rules]
        return report
    chosen = tests or find_tests(root / Path(file).parent, Path(file).stem)
    if not chosen:
        raise Refused(f"no tests found for {file}; pass --tests")
    if run_rule(work, file, source, None, chosen, timeout) != "pass":
        raise Refused(f"baseline not green for {file} (the unparse round trip fails its own tests)")
    for rule in rules:
        status = f"manual: {rule.manual}" if rule.manual else run_rule(work, file, source, rule, chosen, timeout)
        report.counts[status.split(":")[0]] += 1
        if rule.manual:
            report.manual.append(f"line {rule.line}: {rule.manual}")
        report.lines.append(f"{file}:{rule.line} {rule.kind} {rule.desc}: {status}")
    return report


def summary(root: Path, base: str, report: FileReport, scope: str) -> str:
    """The one line a builder pastes onto `Evidence:`."""
    head = _git(["rev-parse", "--short", "HEAD"], root).stdout.strip()
    base_sha = _git(["rev-parse", "--short", base], root).stdout.strip() or base
    c = report.counts
    timeout = f", {c['timeout']} timeout" if c["timeout"] else ""
    extra = f" ({'; '.join(report.manual)})" if report.manual else ""
    return (
        f"guard-rules @ {head} (base {base_sha}): {report.file} {sum(c.values())} rules {scope}: "
        f"{c['red']} red, {c['green']} green{timeout}, {c['manual']} manual{extra}; "
        "command: python3 scripts/guard_rules.py"
    )


def _require_clean(root: Path, files: list[str]) -> None:
    dirs = sorted({str(Path(f).parent) for f in files})
    status = _git(["status", "--porcelain", "--", *dirs], root).stdout.strip()
    if status:
        raise Refused(f"working tree is not clean under {', '.join(dirs)}; commit or stash first:\n{status}")


def run(args: argparse.Namespace, root: Path) -> int:
    files = [repo_relative(root, f) for f in args.files] or default_targets(root, args.base)
    skipped: list[str] = []
    targets: list[str] = []
    for f in files:
        twin = mirror_of(root, f)
        if twin:
            skipped.append(f"{f}: mirror of {twin}")
        else:
            targets.append(f)
    if not args.list:
        _require_clean(root, targets)
    tmp = Path(tempfile.mkdtemp(prefix="guard-rules-"))
    work = tmp / "wt"
    reports: list[FileReport] = []
    try:
        if not args.list and targets:
            made = _git(["worktree", "add", "--detach", str(work), "HEAD"], root)
            if made.returncode != 0:
                raise Refused(f"cannot create the throwaway worktree: {made.stderr.strip()}")
        for f in targets:
            lines = None if args.all else changed_lines(root, args.base, f)
            reports.append(report_file(root, None if args.list else work, f, lines, args.tests, args.timeout))
    finally:
        if work.exists():
            _git(["worktree", "remove", "--force", str(work)], root)
        shutil.rmtree(tmp, ignore_errors=True)
        _git(["worktree", "prune"], root)
    return _print(root, args, reports, skipped)


def _print(root: Path, args: argparse.Namespace, reports: list[FileReport], skipped: list[str]) -> int:
    for note in skipped:
        print(f"skipped {note}")
    code = 0
    for report in reports:
        if report.lines:
            print("\n".join(report.lines))
        if args.list:
            continue
        print(summary(root, args.base, report, "in the file" if args.all else "on changed lines"))
        if report.counts["green"] or report.counts["timeout"]:
            code = 1
    return code


def parse(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=KINDS_HELP, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("files", nargs="*", help="guard scripts to check (default: changed ones vs --base)")
    ap.add_argument("--base", default="origin/main", help="revision the diff is taken against (default origin/main)")
    ap.add_argument("--all", action="store_true", help="every rule in the file, not only those on changed lines")
    ap.add_argument("--list", action="store_true", help="print the rules and exit 0; change nothing")
    ap.add_argument("--tests", nargs="+", help="test modules to run (default: tests naming the module)")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="seconds per test run (default 300)")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], env=clean_git_env(), capture_output=True, text=True, check=False
        )
        if top.returncode != 0:
            raise Refused("not inside a git repository")
        return run(args, Path(top.stdout.strip()))
    except Refused as exc:
        print(f"guard_rules: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
