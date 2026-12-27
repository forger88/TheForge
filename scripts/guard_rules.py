#!/usr/bin/env python3
"""List, and optionally neuter one at a time, the rules of a Python guard script of the kinds below.

A builder runs this before opening a PR that changes a guard script under
`template/scripts/` or `scripts/`. It enumerates each rule on the lines the diff
changed, turns that rule off in a throwaway git worktree, runs only the guard's own
tests (the covering test classes first, a green confirmed at module scope), and reports which rules show red. A rule that stays green is a rule no test
needs, so the PR's `Evidence:` line cannot honestly claim it is covered.

Contract: the builder's checkout is never modified (a clean tree is required, and
every neutered file is written only inside the throwaway worktree); the baseline
(the unparse round trip, nothing neutered) must pass first; `red` means a test failed
after the neutered module still imported. The throwaway copy is `ast.unparse` output, so comments and formatting are gone there. A rule the helper cannot neuter safely is
reported `manual`, never skipped.

Cache: `--cache-dir DIR` keeps, per run key, the rules already shown red, so a later run of this same copy
on the same head, merge base and tests reuses them instead of neutering again; only `red` is ever stored,
and a rule whose enclosing code is unchanged since an earlier run is replayed by rerunning the one test
that failed then (the hint index; `--no-hints` turns that off). Both stores live inside the git common dir
or entirely outside the checkout, never in the tree under test.

Exit codes: 0 every rule red (manual items still need a hand result on `Evidence:`,
which `check_review_gate_premerge.sh`'s pre-merge run now enforces) or `--list`; 1 a
rule is green or timed out; 2 refused (dirty tree, baseline not green, no git
repository, a target outside the repository, bad usage).
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import dataclasses
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TypeGuard

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_env import clean_git_env  # noqa: E402

# Hazard: check_review_gate_premerge.sh fetches _git_subprocess.py in its overrides-checker block
# (non-companion roles), not beside guard_rules.py; if that fetch stops, this import fails and the
# merge is refused rather than running PR-head tests unscrubbed.
from _git_subprocess import hermetic_git_env  # noqa: E402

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
  bound      one `<`, `<=`, `>` or `>=` becomes its neighbour (`<` <-> `<=`, `>` <-> `>=`)
  strip      one character of a literal `.strip`/`.lstrip`/`.rstrip` argument is dropped
A regex is a string constant passed as the first or `pattern=` argument to re.compile,
search, match, fullmatch, sub, subn, split, findall or finditer, or a module-level name
assigned such a constant. Anything that cannot be handled safely is listed `manual`.
Listed `manual`, so neuter by hand: each regex quantifier (`+ * ? {m,n}`), each module-level
int, float, str or bytes literal constant (a regex pattern is covered by its own rules), and each `.strip` argument that is not a string literal.
With `--evidence FILE`, each `manual` rule needs a line in FILE naming `<file>:<line>` and
`-> red: <test id>` (the arrow may be `\u2192`); an unpaired one exits 1.
Not enumerated, so neuter by hand: patterns built from tuples."""

RE_FUNCS = frozenset({"compile", "search", "match", "fullmatch", "sub", "subn", "split", "findall", "finditer"})
VERBOSE_NAMES = frozenset({"X", "VERBOSE"})
ANCHOR_ESCAPES = frozenset("AZbB")
DEFAULT_TIMEOUT = 300
GIT_TIMEOUT = 60
SCRIPT_DIRS = ("template/scripts", "scripts")
STRIP_METHODS = frozenset({"strip", "lstrip", "rstrip"})
BOUND_SWAP: dict[type, type] = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt}
BOUND_SYMBOL = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
QUANT_BRACE_RE = re.compile(r"\{(?:\d+(?:,\d*)?|,\d+)\}")
RED_PAIR_RE = re.compile(r"(?:\u2192|->)\s*red\s*:\s*[`*_]*(?P<test>[^\s`*_,;]+)", re.IGNORECASE)
# Hazard: mirrors check_review_gate.py's RULE_ENTRY_RED_RE and RULE_ENTRY_PLACEHOLDER_IDS (that checker ships to
# every project, this helper does not); change both together.
PLACEHOLDER_TEST_IDS = frozenset({"n/a", "na", "none", "tbd", "todo", "-", "?"})
CACHE_FORMAT = 1
HINT_FORMAT = 1
TOOL_FILES = ("guard_rules.py", "_git_env.py", "_git_subprocess.py")
FAIL_ID_RE = re.compile(r"^(?:FAIL|ERROR): \w+ \(([\w.]+)\)", re.M)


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


@dataclasses.dataclass(frozen=True)
class Sandbox:
    """The scrubbed environment `_run` gives a neutered module's import and tests;
    built once per `run()` call, under its own `mkdtemp`, and threaded through
    `report_file` and `run_rule` unchanged."""

    home: Path
    git_config_dir: Path


# Passed through only when set; everything else (a model-provider key, a proxy
# variable such as HTTPS_PROXY, GH_ENTERPRISE_TOKEN, XDG_CONFIG_HOME) is dropped.
SANDBOX_ALLOWED_ENV = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "SYSTEMROOT")


def sandbox_env(home: Path, git_config_dir: Path) -> dict[str, str]:
    """An allow-listed environment for running a neutered module's import and unit
    tests: built from scratch, never `os.environ` with names removed, so a credential
    this list did not anticipate is dropped by default rather than denied by name."""
    env = {name: os.environ[name] for name in SANDBOX_ALLOWED_ENV if name in os.environ}
    env["HOME"] = str(home)
    env.update(hermetic_git_env(git_config_dir))
    return env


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
    after_quantifier = False
    while i < len(p):
        c = p[i]
        lazy_marker, after_quantifier = after_quantifier, False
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
        elif c in "+*?" and not (c == "?" and lazy_marker):
            spans.append(("quant", f"quantifier {c}", i, i + 1))
            after_quantifier = True
            i += 1
        elif brace := QUANT_BRACE_RE.match(p, i):
            spans.append(("quant", f"quantifier {brace.group()}", i, brace.end()))
            after_quantifier = True
            i = brace.end()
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
    elif isinstance(node, ast.Compare):
        for n, op in enumerate(node.ops):
            if type(op) in BOUND_SWAP:
                swapped = BOUND_SYMBOL[BOUND_SWAP[type(op)]]
                desc = f"`{_short(ast.unparse(node))}`: {BOUND_SYMBOL[type(op)]} -> {swapped}"
                rules.append(Rule(node.lineno, "bound", desc, w, n, span=_span(node)))
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in STRIP_METHODS and node.args:
        arg = node.args[0]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            for n, ch in enumerate(arg.value):
                rules.append(Rule(node.lineno, "strip", f"`.{node.func.attr}` drops character {ch!r}", w, n, span=_span(node)))
        else:
            rules.append(Rule(node.lineno, "manual", f"`.{node.func.attr}` computed argument", w, manual="computed strip set", span=_span(node)))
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
            if kind == "quant":
                rules.append(Rule(const.lineno, "quant", desc, w, n, manual="quantifier: neuter by hand", span=span))
                continue
            try:
                re.compile(neutered)
            except re.error:
                rules.append(Rule(const.lineno, kind, desc, w, n, manual="neutered pattern does not compile", span=span))
            else:
                rules.append(Rule(const.lineno, kind, desc, w, n, pattern=neutered, span=span))
    pattern_ids = {id(const) for const in found.values()}
    for stmt in nodes[0].body:
        value = stmt.value if isinstance(stmt, (ast.Assign, ast.AnnAssign)) else None
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target] if isinstance(stmt, ast.AnnAssign) else []
        literal = isinstance(value, ast.Constant) and isinstance(value.value, (int, float, str, bytes)) and not isinstance(value.value, bool)
        if literal and id(value) not in pattern_ids and len(targets) == 1 and isinstance(targets[0], ast.Name) and _in_scope(_span(stmt), lines):
            name = targets[0].id
            rules.append(Rule(stmt.lineno, "constant", f"module constant {name}", -1, manual="module constant: neuter by hand", span=_span(stmt)))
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
    elif rule.kind == "bound":
        node.ops[rule.sub] = BOUND_SWAP[type(node.ops[rule.sub])]()  # type: ignore[attr-defined]
    elif rule.kind == "strip":
        chars = node.args[0].value  # type: ignore[attr-defined]
        node.args[0] = ast.Constant(chars[: rule.sub] + chars[rule.sub + 1 :])  # type: ignore[attr-defined]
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


def changed_lines(root: Path, base: str, file: str, old: str | None = None) -> set[int]:
    """Lines `file` changed since `base`. With `old` (a rename's pre-image), diffs both
    paths with rename detection so git pairs them; diffing the new path alone would
    report every line of a renamed file as added, neutering every pre-existing rule."""
    paths = [old, file] if old else [file]
    out = _git(["diff", "-U0", "-M", f"{base}...HEAD", "--", *paths], root).stdout
    lines: set[int] = set()
    for m in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", out, re.M):
        start, count = int(m.group(1)), int(m.group(2) or 1)
        lines.update(range(start, start + count))
    return lines


def default_targets(root: Path, base: str) -> list[tuple[str, str | None]]:
    """(new path, old path or None) for each changed, added or renamed guard script;
    the old path lets `changed_lines` pair a rename instead of reporting it as all-new."""
    out = _git(["diff", "--name-status", "-M", "--diff-filter=AMR", f"{base}...HEAD"], root)
    if out.returncode != 0:
        raise Refused(f"cannot diff against {base}: {out.stderr.strip()}")
    targets: list[tuple[str, str | None]] = []
    for line in out.stdout.splitlines():
        status, *names = line.split("\t")
        old, new = (names[0], names[1]) if status.startswith("R") else (None, names[0])
        path = Path(new)
        if new.endswith(".py") and str(path.parent) in SCRIPT_DIRS and not path.name.startswith("test_"):
            targets.append((new, old))
    return targets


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


@functools.lru_cache(maxsize=8)
def _definitions(source: str) -> tuple[ast.Module, tuple[ast.AST, ...]]:
    tree = ast.parse(source)
    defs = tuple(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
    return tree, defs


def rule_names(source: str, rule: Rule) -> set[str]:
    """Names a test would use to reach `rule`: its innermost enclosing def or class, else the names a module-level statement assigns."""
    tree, defs = _definitions(source)
    holders = [d for d in defs if rule.line in range(d.lineno, d.end_lineno + 1)]  # type: ignore[attr-defined]
    if holders:
        return {min(holders, key=lambda d: d.end_lineno - d.lineno).name}  # type: ignore[attr-defined]
    return {
        n.id
        for stmt in tree.body
        if rule.line in range(stmt.lineno, stmt.end_lineno + 1)  # type: ignore[attr-defined]
        for n in ast.walk(stmt)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    }


@functools.lru_cache(maxsize=64)
def _test_classes(directory: Path, module: str) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Each top-level class of test module `module` with the source of its `test_*` methods; parsed, never imported."""
    tree = ast.parse((directory / f"{module}.py").read_text(encoding="utf-8"))
    return tuple(
        (c.name, tuple(ast.unparse(m) for m in c.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test_")))
        for c in tree.body
        if isinstance(c, ast.ClassDef)
    )


def covering_classes(directory: Path, modules: list[str], names: set[str]) -> list[str]:
    """`module.Class` ids, in `modules` order, of top-level test classes with a `test_*` method whose source names one of `names`.

    Test files are parsed, never imported: they are PR-head code.
    """
    if not names:
        return []
    word = re.compile(r"\b(?:" + "|".join(re.escape(n) for n in sorted(names)) + r")\b")
    return [f"{module}.{name}" for module in modules for name, bodies in _test_classes(directory, module) if any(word.search(b) for b in bodies)]


class Verdict(str):
    """A status string that also carries the first failing test id of the run that produced it, when known."""

    test_id: str | None = None


def _verdict(text: str, test_id: str | None = None) -> Verdict:
    out = Verdict(text)
    out.test_id = test_id
    return out


def _run(cmd: list[str], cwd: Path, timeout: int, sandbox: Sandbox | None = None) -> Verdict:
    """'pass', 'fail' or 'timeout' for `cmd` (a `fail` carries the first failing test id): a neutered module's import and tests
    (PR-head code, under `sandbox`'s allow-listed environment when given), or this
    module's own trusted subprocess (`clean_git_env()`, the pre-sandbox default)."""
    env = sandbox_env(sandbox.home, sandbox.git_config_dir) if sandbox is not None else clean_git_env()
    try:
        done = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return _verdict("timeout")
    if done.returncode == 0:
        return _verdict("pass")
    found = FAIL_ID_RE.search(done.stderr.decode("utf-8", "replace") + done.stdout.decode("utf-8", "replace"))
    return _verdict("fail", found.group(1) if found else None)


def repo_relative(root: Path, name: str) -> str:
    """`name` as a repo-relative posix path; refuses anything resolving outside `root`."""
    resolved = (root / name).resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        raise Refused(f"{name} is outside the repository at {root}") from None


def run_rule(
    work: Path, file: str, source: str, rule: Rule | None, tests: list[str], timeout: int, sandbox: Sandbox | None = None
) -> str:
    """'red', 'green', 'timeout' or 'manual: ...' for one neutered module; None rule is the baseline.

    A `red` is a `Verdict` carrying the first failing test id.
    """
    target = work / file
    # Hazard: this write must never leave `work`, or it neuters the builder's real checkout.
    if not target.resolve().is_relative_to(work.resolve()):
        raise Refused(f"{file} would be written outside the throwaway worktree")
    target.write_text(neuter(source, rule), encoding="utf-8")
    cwd = target.parent
    stem = target.stem
    # -B: a stale .pyc from the previous rule could pass for this one when sizes and mtimes match.
    imported = _run([sys.executable, "-B", "-c", f"import {stem}"], cwd, timeout, sandbox)
    if imported != "pass":
        return "manual: neutered module does not import" if rule is not None else "baseline-fail"
    result = _run([sys.executable, "-B", "-m", "unittest", "-f", *tests], cwd, timeout, sandbox)
    if rule is None:
        return "pass" if result == "pass" else "baseline-fail"
    return _verdict({"fail": "red", "pass": "green", "timeout": "timeout"}[result], getattr(result, "test_id", None))


def run_scoped(
    work: Path,
    directory: Path,
    file: str,
    source: str,
    rule: Rule,
    chosen: list[str],
    baselines: dict[tuple[str, ...], bool],
    timeout: int,
    sandbox: Sandbox | None = None,
) -> str:
    """`run_rule`'s verdict, found over the covering test classes first.

    A red at class scope is red at module scope; a green or timeout is only reported from the module-scope rerun.
    No covering class, or a class set that fails unneutered, runs the module list as before.
    """
    ids = tuple(covering_classes(directory, chosen, rule_names(source, rule)))
    if not ids:
        return run_rule(work, file, source, rule, chosen, timeout, sandbox)
    if ids not in baselines:
        baselines[ids] = run_rule(work, file, source, None, list(ids), timeout, sandbox) == "pass"
    if not baselines[ids]:
        return run_rule(work, file, source, rule, chosen, timeout, sandbox)
    status = run_rule(work, file, source, rule, list(ids), timeout, sandbox)
    if status == "red":
        return status
    return run_rule(work, file, source, rule, chosen, timeout, sandbox)


def fastest_first(work: Path, file: str, tests: list[str], timeout: int, sandbox: Sandbox | None = None) -> list[str]:
    """`tests` ordered by each module's own baseline run time, fastest first; the set is unchanged.

    Every rule reruns `unittest -f` over this list, so a red rule stops at its first failing module:
    with the slowest module first, each rule pays for it.
    A module that does not pass alone has no usable time and goes last; ties keep their given order.
    """
    cwd = (work / file).parent
    timed: dict[str, float] = {}
    for name in tests:
        started = time.monotonic()
        passed = _run([sys.executable, "-B", "-m", "unittest", "-f", name], cwd, timeout, sandbox) == "pass"
        timed[name] = time.monotonic() - started if passed else float("inf")
    return sorted(tests, key=timed.__getitem__)


# --- red-only cache and replay hints ---------------------------------------------------------


def blob_sha(data: bytes) -> str:
    """The git blob sha of `data`, computed without git."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def tool_blobs() -> dict[str, str]:
    """Blob shas of the files this helper runs from, so a record never outlives a change to them."""
    here = Path(__file__).resolve().parent
    return {name: blob_sha((here / name).read_bytes()) for name in TOOL_FILES}


def cache_key(
    *,
    tool: dict[str, str],
    head: str,
    base: str,
    file: str,
    file_blob: str,
    lines: set[int] | None,
    tests: list[str],
    test_blobs: dict[str, str],
    python: str | None = None,
) -> dict[str, object]:
    """Everything a stored red depends on; `--timeout` is left out because it never changes a red."""
    return {
        "format": CACHE_FORMAT,
        "tool": dict(sorted(tool.items())),
        "head": head,
        "base": base,
        "file": file,
        "file_blob": file_blob,
        "lines": "all" if lines is None else sorted(lines),
        "tests": sorted(tests),
        "test_blobs": dict(sorted(test_blobs.items())),
        "python": sys.version if python is None else python,
    }


def rule_id(rule: Rule) -> str:
    return f"{rule.line}:{rule.kind}:{rule.walk}:{rule.sub}"


def _atomic_write(path: Path, payload: object) -> None:
    """Best-effort write: the stores only save time, so a failed write never fails the run."""
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True)
        os.replace(tmp, path)


def _load_json(path: Path) -> object:
    with contextlib.suppress(OSError, ValueError):
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def record_path(directory: Path, key: dict[str, object]) -> Path:
    return directory / (hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest() + ".json")


def load_reds(directory: Path, key: dict[str, object]) -> set[str]:
    """Ids of the rules recorded red under `key`; a missing, mismatched or malformed record is empty."""
    data = _load_json(record_path(directory, key))
    if not isinstance(data, dict) or data.get("key") != key or not isinstance(data.get("red"), list):
        return set()
    return {str(rid) for rid in data["red"]}


def store_red(directory: Path, key: dict[str, object], rid: str) -> None:
    reds = load_reds(directory, key) | {rid}
    _atomic_write(record_path(directory, key), {"key": key, "red": sorted(reds)})


def _holder_of(source: str, rule: Rule) -> tuple[str, ast.AST]:
    """The innermost def or class enclosing `rule` (named `Outer.inner`), else its top-level statement (`<module>`)."""
    tree, defs = _definitions(source)
    chain = [d for d in defs if rule.line in range(d.lineno, d.end_lineno + 1)]  # type: ignore[attr-defined]
    if chain:
        return ".".join(d.name for d in chain), chain[-1]  # type: ignore[attr-defined]
    return "<module>", next(s for s in tree.body if rule.line in range(s.lineno, s.end_lineno + 1))  # type: ignore[attr-defined]


def rule_fingerprint(source: str, rule: Rule, file: str) -> str:
    """Identifies `rule` by the code around it, not its line number, so it survives edits elsewhere in the file."""
    name, holder = _holder_of(source, rule)
    siblings = [r for r in enumerate_rules(source, None) if _holder_of(source, r)[1] is holder]
    parts = [file, name, ast.dump(holder, include_attributes=False), rule.kind, rule.desc, str(siblings.index(rule)), str(rule.sub)]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def hints_path(directory: Path, file: str) -> Path:
    return directory / (hashlib.sha256(file.encode()).hexdigest() + ".json")


def load_hints(directory: Path, file: str) -> dict[str, str]:
    """Fingerprint -> failing test id; a missing, mismatched or malformed record is empty."""
    data = _load_json(hints_path(directory, file))
    if not isinstance(data, dict) or data.get("format") != HINT_FORMAT or not isinstance(data.get("hints"), dict):
        return {}
    return {str(fingerprint): str(test_id) for fingerprint, test_id in data["hints"].items()}


def is_hinted_test_id(text: str, modules: set[str]) -> bool:
    """A dotted name inside one of the selected test `modules`, so a hint can never smuggle an option or a path into the test command."""
    names = "|".join(re.escape(m) for m in sorted(modules))
    return re.fullmatch(rf"(?:{names})(?:\.[^\W\d]\w*)*", text) is not None


def store_hints(directory: Path, file: str, hints: dict[str, str]) -> None:
    _atomic_write(hints_path(directory, file), {"format": HINT_FORMAT, "hints": hints})


@dataclasses.dataclass(frozen=True)
class Memo:
    """The stores a run uses (either may be None) and the identities its cache key is built from."""

    cache_dir: Path | None
    hints_dir: Path | None
    head: str
    base: str
    tool: dict[str, str]
    loaded: dict[str, tuple[dict[str, object], set[str]]] = dataclasses.field(default_factory=dict)


NO_MEMO = Memo(None, None, "", "", {})


def build_memo(args: argparse.Namespace, root: Path) -> Memo:
    """Validates `--cache-dir` and sets up the hint directory; refuses a cache inside the tree under test."""
    if args.list or (args.cache_dir is None and args.no_hints):
        return NO_MEMO
    common = _git(["rev-parse", "--git-common-dir"], root).stdout.strip()
    if not common:
        raise Refused("cannot find the git common directory")
    common_dir = (root / common).resolve()
    cache_dir = None
    if args.cache_dir is not None:
        cache_dir = Path(args.cache_dir)
        if not cache_dir.is_absolute():
            raise Refused(f"--cache-dir must be an absolute path, not {args.cache_dir}")
        resolved = cache_dir.resolve()
        if resolved.is_relative_to(root.resolve()) and not resolved.is_relative_to(common_dir):
            raise Refused(f"{cache_dir} is inside the checkout under test; use a path under the git directory or outside the checkout")
    base = _git(["rev-parse", args.base], root).stdout.strip()  # an unresolvable name is echoed back, which --all tolerates
    hints_dir = None if args.no_hints else common_dir / "guard-rules-hints"
    return Memo(cache_dir, hints_dir, _git(["rev-parse", "HEAD"], root).stdout.strip(), base, tool_blobs())


# --- driver ----------------------------------------------------------------------------------


@dataclasses.dataclass
class FileReport:
    """One file's per-rule lines, status counts, `line N: reason` for each manual item,
    and that item's bare line number (`manual_lines`), which `--evidence` pairs against red records."""

    file: str
    lines: list[str] = dataclasses.field(default_factory=list)
    counts: dict[str, int] = dataclasses.field(default_factory=lambda: {"red": 0, "green": 0, "timeout": 0, "manual": 0})
    manual: list[str] = dataclasses.field(default_factory=list)
    manual_lines: list[int] = dataclasses.field(default_factory=list)
    unpaired: list[int] | None = None  # None: no --evidence given; else the manual lines with no red pair
    notes: list[str] = dataclasses.field(default_factory=list)


def _cache_key_for(memo: Memo, root: Path, file: str, lines: set[int] | None, chosen: list[str]) -> dict[str, object]:
    directory = root / Path(file).parent
    blobs = {}
    for module in sorted({c.split(".")[0] for c in chosen}):
        path = directory / f"{module}.py"
        blobs[module] = blob_sha(path.read_bytes()) if path.is_file() else "missing"
    return cache_key(
        tool=memo.tool,
        head=memo.head,
        base=memo.base,
        file=file,
        file_blob=blob_sha((root / file).read_bytes()),
        lines=lines,
        tests=chosen,
        test_blobs=blobs,
    )


def _hit_note(file: str, memo: Memo, total: int, cached: int, replayed: int, full: int) -> str:
    ident = f"head {memo.head[:7]}, base {memo.base[:7]}, guard_rules {memo.tool['guard_rules.py'][:7]}"
    if replayed == 0 and full == 0:
        return f"guard_rules: {file}: {cached} of {total} rules red from an earlier run of this copy ({ident}); not re-neutered"
    return f"guard_rules: {file}: {cached} cached, {replayed} replayed, {full} full-run ({ident})"


def report_file(
    root: Path,
    work: Path | None,
    file: str,
    lines: set[int] | None,
    tests: list[str] | None,
    timeout: int,
    sandbox: Sandbox | None = None,
    memo: Memo = NO_MEMO,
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
    scoped = tests is None
    baselines: dict[tuple[str, ...], bool] = {}
    ordered: list[list[str]] = []

    def module_tests() -> list[str]:
        # The baseline and the timing runs are paid only by a rule that has to be neutered for real.
        if not ordered:
            if run_rule(work, file, source, None, chosen, timeout, sandbox) != "pass":
                raise Refused(f"baseline not green for {file} (the unparse round trip fails its own tests)")
            ordered.append(fastest_first(work, file, chosen, timeout, sandbox))
        return ordered[0]

    key: dict[str, object] = {}
    reds: set[str] = set()
    if memo.cache_dir is not None:
        key, reds = memo.loaded[file]  # filled by run() before any PR-head code ran
    hints = load_hints(memo.hints_dir, file) if memo.hints_dir is not None else {}
    modules = {c.split(".")[0] for c in chosen}
    unneutered: dict[str, bool] = {}
    tally = {"cached": 0, "replayed": 0, "full": 0}

    def replay(rule: Rule, fingerprint: str) -> bool:
        test_id = hints.get(fingerprint, "")
        if not is_hinted_test_id(test_id, modules):
            return False
        if test_id not in unneutered:
            unneutered[test_id] = run_rule(work, file, source, None, [test_id], timeout, sandbox) == "pass"
        return unneutered[test_id] and run_rule(work, file, source, rule, [test_id], timeout, sandbox) == "red"

    for rule in rules:
        rid = rule_id(rule)
        fingerprint = ""
        test_id: str | None = None
        if rule.manual:
            status = f"manual: {rule.manual}"
        elif rid in reds:
            status, tally["cached"] = "red (cached)", tally["cached"] + 1
        else:
            if memo.hints_dir is not None:
                fingerprint = rule_fingerprint(source, rule, file)
            if replay(rule, fingerprint):
                status, test_id, tally["replayed"] = "red (replayed)", hints[fingerprint], tally["replayed"] + 1
            else:
                tally["full"] += 1
                if scoped:
                    status = run_scoped(work, root / Path(file).parent, file, source, rule, module_tests(), baselines, timeout, sandbox)
                else:
                    status = run_rule(work, file, source, rule, module_tests(), timeout, sandbox)
                test_id = getattr(status, "test_id", None)
            if status.startswith("red"):
                if memo.cache_dir is not None:
                    store_red(memo.cache_dir, key, rid)
                if memo.hints_dir is not None and test_id:
                    hints[fingerprint] = test_id
                    store_hints(memo.hints_dir, file, hints)
        report.counts[status.split(":")[0].split(" (")[0]] += 1
        if rule.manual:
            report.manual.append(f"line {rule.line}: {rule.manual}")
            report.manual_lines.append(rule.line)
        report.lines.append(f"{file}:{rule.line} {rule.kind} {rule.desc}: {status}")
    if tally["cached"] + tally["replayed"]:
        report.notes.append(_hit_note(file, memo, sum(tally.values()), tally["cached"], tally["replayed"], tally["full"]))
    return report


def unpaired_manual(file: str, lines: list[int], evidence: str) -> list[int]:
    """The `lines` of `file` that no `<file>:<line> ... -> red: <test id>` entry in `evidence` accounts for."""
    entries = [
        text
        for text in evidence.splitlines()
        if (red := RED_PAIR_RE.search(text)) and red["test"].lower() not in PLACEHOLDER_TEST_IDS
    ]
    return sorted(
        {n for n in lines if not any(re.search(rf"(?<![\w./-]){re.escape(file)}:{n}(?!\d)", text) for text in entries)}
    )


def summary(root: Path, base: str, report: FileReport, scope: str) -> str:
    """The one line a builder pastes onto `Evidence:`."""
    head = _git(["rev-parse", "--short", "HEAD"], root).stdout.strip()
    base_sha = _git(["rev-parse", "--short", base], root).stdout.strip() or base
    c = report.counts
    timeout = f", {c['timeout']} timeout" if c["timeout"] else ""
    extra = f" ({'; '.join(report.manual)})" if report.manual else ""
    if report.unpaired is not None:
        extra += f", {len(report.manual_lines) - len(report.unpaired)} of {len(report.manual_lines)} manual paired"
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
    explicit = [repo_relative(root, f) for f in args.files]
    candidates = [(f, None) for f in explicit] if explicit else default_targets(root, args.base)
    skipped: list[str] = []
    targets: list[tuple[str, str | None]] = []
    for f, old in candidates:
        twin = mirror_of(root, f)
        if twin:
            skipped.append(f"{f}: mirror of {twin}")
        else:
            targets.append((f, old))
    if not args.list:
        _require_clean(root, [f for f, _ in targets])
    memo = build_memo(args, root) if targets else NO_MEMO
    tmp = Path(tempfile.mkdtemp(prefix="guard-rules-"))
    work = tmp / "wt"
    # Siblings of `work`, never inside it, since `work` holds PR-head files; `shutil.rmtree(tmp)`
    # below cleans up both along with the worktree.
    sandbox = Sandbox(home=tmp / "home", git_config_dir=tmp / "gitcfg")
    reports: list[FileReport] = []
    try:
        if not args.list and targets:
            sandbox.home.mkdir()
            sandbox.git_config_dir.mkdir()
            made = _git(["worktree", "add", "--detach", str(work), "HEAD"], root)
            if made.returncode != 0:
                raise Refused(f"cannot create the throwaway worktree: {made.stderr.strip()}")
        spans = {f: None if args.all else changed_lines(root, args.base, f, old) for f, old in targets}
        if memo.cache_dir is not None:
            # Read every target's records before any PR-head code runs, so code run for one target cannot plant records for another.
            for f, _ in targets:
                chosen = args.tests or find_tests(root / Path(f).parent, Path(f).stem)
                if chosen:
                    key = _cache_key_for(memo, root, f, spans[f], chosen)
                    memo.loaded[f] = (key, load_reds(memo.cache_dir, key))
        for f, old in targets:
            lines = spans[f]
            report = report_file(root, None if args.list else work, f, lines, args.tests, args.timeout, sandbox, memo)
            if args.evidence is not None:
                report.unpaired = unpaired_manual(f, report.manual_lines, args.evidence)
            reports.append(report)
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
        for note in report.notes:
            print(note)
        if report.lines:
            print("\n".join(report.lines))
        if args.list:
            continue
        print(summary(root, args.base, report, "in the file" if args.all else "on changed lines"))
        if report.counts["green"] or report.counts["timeout"]:
            code = 1
        for line in report.unpaired or []:
            print(f"{report.file}:{line} manual rule has no `{report.file}:{line} ... -> red: <test id>` entry on Evidence:")
            code = 1
    return code


def parse(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=KINDS_HELP, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("files", nargs="*", help="guard scripts to check (default: changed ones vs --base)")
    ap.add_argument("--base", default="origin/main", help="revision the diff is taken against (default origin/main)")
    ap.add_argument("--all", action="store_true", help="every rule in the file, not only those on changed lines")
    ap.add_argument("--list", action="store_true", help="print the rules and exit 0; change nothing")
    ap.add_argument("--evidence", metavar="FILE", help="PR body or Evidence text; each manual rule needs a `<file>:<line> -> red: <test id>` line in it")
    ap.add_argument("--tests", nargs="+", help="test modules to run (default: tests naming the module)")
    ap.add_argument("--cache-dir", metavar="DIR", help="absolute directory keeping rules already shown red, reused by later runs of this copy (default: off)")
    ap.add_argument("--no-hints", action="store_true", help="do not keep or use the replay hints under the git common directory")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="seconds per test run (default 300)")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    try:
        if args.evidence is not None:
            try:
                args.evidence = Path(args.evidence).read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                raise Refused(f"cannot read the --evidence file: {exc}") from exc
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
