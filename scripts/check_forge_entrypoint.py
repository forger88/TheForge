#!/usr/bin/env python3
"""Forge-entrypoint guard (CLAUDE.md, "This project's own rules"; a generated
CLAUDE.md carries no forge rule text of its own beyond the one import line
this guard checks for).

A generated project's `CLAUDE.md` carries no forge-authored rule text beyond
one line, `@.forge/entrypoint.md`; `.forge/entrypoint.md` itself carries the
framing sentences, every always-loaded import, and the reference-files
sentence. Claude Code resolves an `@` import relative to the file containing
it, so `CLAUDE.md` (at the root) writes `@.forge/entrypoint.md` while the
entrypoint (inside `.forge/`) writes a bare sibling name, `@review-gate.md`;
`@.forge/review-gate.md` there would resolve to `.forge/.forge/review-gate.md`
and silently drop. This guards that shape: losing the entrypoint line, or
writing an import that does not resolve, would silently disable every forge
rule, including this review gate itself.

Where `AGENTS.md` exists, it must also stay a thin shell: no `##`-or-deeper
heading, at most AGENTS_MAX_WORDS words, and no 30+-char line duplicated from
`CLAUDE.md` or any `.forge/*` file -- the condensed restatement that shape
rules out belongs in `CLAUDE.md` (or the forge-owned file it imports), read
once, not copied into a second file that then drifts from it.

The load canary guards the harness-side half: `.forge/`'s last import ends with an
`End of forge rules -- codeword: <WORD>.` line, one import between the first and last carries a
`Forge rules mid-check word: <WORD>.` line, each word appears once across `CLAUDE.md`, `AGENTS.md`
and `.forge/`, and both seeds name the two labels (`CLAUDE.md` above its import line), so an agent
that cannot find the lines in what loaded knows the rules did not.

Two hooks run this script:

- Consumer side (`forge-entrypoint`), against a generated project's own
  `CLAUDE.md`, `AGENTS.md` and `.forge/*.md`.
- Root side (`forge-entrypoint-template`, `--root template --template`),
  against this repository's own `template/CLAUDE.md.jinja`,
  `template/AGENTS.md.jinja` and `template/.forge/*`, with the `.jinja`
  suffix stripped when matching a name against an import or reference.

Usage: python3 scripts/check_forge_entrypoint.py [--root DIR] [--template]
"""

from __future__ import annotations

import argparse
import os
import posixpath
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forge_values  # noqa: E402
from forge_values import word_length_problems  # noqa: E402

ROOT_IMPORT_RE = re.compile(r"^@(\.forge/[\w.-]+\.md)\s*$")
ENTRYPOINT_IMPORT_RE = re.compile(r"^@([\w.-]+\.md)\s*$")
ANY_IMPORT_RE = re.compile(r"^@\S+\s*$")
REFERENCE_RE = re.compile(r"`(\.forge/[\w.-]+\.md)`")

CLAUDE_NAME = "CLAUDE.md"
AGENTS_NAME = "AGENTS.md"
ENTRYPOINT_NAME = ".forge/entrypoint.md"
AGENTS_HEADING_RE = re.compile(r"^#{2,}\s", re.M)
AGENTS_MAX_WORDS = 300
MIN_SHARED_LINE_LEN = 30
# The load canary: two labelled lines in the imported rule files, mirroring the coordinator core's
# codeword and mid-file word, which `CLAUDE.md` and `AGENTS.md` ask every agent to state.
MID_LABEL = "Forge rules mid-check word:"
END_LABEL = "End of forge rules — codeword:"
_WORD = r"([A-Z]+(?: [A-Z]+)?)"
MID_MARKER_RE = re.compile(rf"^{re.escape(MID_LABEL)} {_WORD}\.$")
END_MARKER_RE = re.compile(rf"^{re.escape(END_LABEL)} {_WORD}\.$")


def resolve_import(importing: str, target: str) -> str:
    """Repo-relative path the harness loads for `@target` written in `importing`
    (itself repo-relative): imports resolve against the importing file's own
    directory, never the repo root."""
    return posixpath.normpath(posixpath.join(posixpath.dirname(importing), target))


def entrypoint_targets(text: str) -> tuple[list[str], list[str]]:
    """Returns (imports, references) for a root-level file (`CLAUDE.md`,
    `AGENTS.md`): the `@.forge/<x>.md` lines, and the backticked
    `.forge/<x>.md` occurrences on every other line."""
    imports: list[str] = []
    references: list[str] = []
    for line in text.splitlines():
        match = ROOT_IMPORT_RE.match(line)
        if match:
            imports.append(match.group(1))
            continue
        references.extend(REFERENCE_RE.findall(line))
    return imports, references


def forge_entrypoint_targets(text: str) -> tuple[list[str], list[str], list[str]]:
    """Returns (imports, references, bad_lines) for `.forge/entrypoint.md`:
    imports as the repo-relative paths the harness resolves them to, and any
    `@` line that is not a bare sibling name."""
    imports: list[str] = []
    references: list[str] = []
    bad: list[str] = []
    for line in text.splitlines():
        match = ENTRYPOINT_IMPORT_RE.match(line)
        if match:
            imports.append(resolve_import(ENTRYPOINT_NAME, match.group(1)))
        elif ANY_IMPORT_RE.match(line):
            bad.append(line.strip())
        else:
            references.extend(REFERENCE_RE.findall(line))
    return imports, references, bad


def _read(root: Path, name: str, template: bool) -> str | None:
    """`name` is a path like "CLAUDE.md" or ".forge/entrypoint.md". In
    template mode, also tries the `.jinja`-suffixed sibling, since a
    forge-owned file ships under `template/` either as-is (like
    `.forge/entrypoint.md`) or with a `.jinja` suffix stripped at render
    time (like `CLAUDE.md.jinja` or `.forge/orchestration.md.jinja`)."""
    candidates = [root / name]
    if template:
        candidates.append(root / f"{name}.jinja")
    for candidate in candidates:
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    return None


def _forge_file_names(root: Path, template: bool) -> list[str]:
    """Every `.forge/<name>.md` this tree ships, with a template-mode
    `.jinja` suffix stripped so it matches the name an import or reference
    uses."""
    forge_dir = root / ".forge"
    if not forge_dir.is_dir():
        return []
    names: list[str] = []
    for entry in sorted(forge_dir.iterdir()):
        if not entry.is_file():
            continue
        name = entry.name
        if template and name.endswith(".jinja"):
            name = name[: -len(".jinja")]
        if name.endswith(".md"):
            names.append(f".forge/{name}")
    return names


def _forge_texts(root: Path) -> dict[str, str]:
    """Every file directly under `.forge/`, by name, read as text. Shared by
    every check below that needs the forge-owned files' own content rather
    than just their names (`_forge_file_names` covers that narrower need)."""
    forge_dir = root / ".forge"
    if not forge_dir.is_dir():
        return {}
    return {
        entry.name: entry.read_text(encoding="utf-8")
        for entry in sorted(forge_dir.iterdir())
        if entry.is_file()
    }


def _long_lines(text: str) -> set[str]:
    """Every line of `text`, stripped, at least MIN_SHARED_LINE_LEN chars --
    short enough lines (a heading, a single word) collide too often to mean
    real duplication."""
    return {line.strip() for line in text.splitlines() if len(line.strip()) >= MIN_SHARED_LINE_LEN}


def _shared_long_lines(a_text: str, b_texts: dict[str, str]) -> list[tuple[str, str]]:
    """Returns (source name, line) pairs: every long line in `a_text` that
    also appears verbatim in one of `b_texts` (name -> text), sorted for a
    deterministic report. Shared by the CLAUDE.md.jinja-vs-.forge check and
    the AGENTS.md-vs-CLAUDE.md/.forge check below, so both read the same
    "this rule text lives in exactly one place" rule the same way."""
    a_lines = _long_lines(a_text)
    if not a_lines:
        return []
    shared: list[tuple[str, str]] = []
    for name, text in sorted(b_texts.items()):
        for line in sorted(a_lines & _long_lines(text)):
            shared.append((name, line))
    return shared


def _marker_lines(text: str, pattern: re.Pattern[str]) -> list[str]:
    return [m.group(1) for line in text.splitlines() if (m := pattern.match(line.strip()))]


def _safety_net_problems(name: str, text: str | None, above_import: bool) -> list[str]:
    """`name` must name both canary labels; `CLAUDE.md` must also do so above its entrypoint import
    line, so the instruction survives a harness that drops everything the import would load."""
    if text is None:
        return []
    lines = text.splitlines()
    if above_import:
        index = next((i for i, line in enumerate(lines) if ANY_IMPORT_RE.match(line)), len(lines))
        scope, where = "\n".join(lines[:index]), " above its import line"
    else:
        scope, where = text, ""
    return [
        f"{name} does not name the load-check label '{label}'{where}; paste the forge rules load check section from a fresh render"
        for label in (MID_LABEL, END_LABEL)
        if label not in scope
    ]


def canary_problems(root: Path, template: bool, imports: list[str], claude_text: str | None, agents_text: str | None) -> list[str]:
    """The load canary: the last import ends with the end codeword, one import strictly between the first and
    last carries the mid word, each word appears once across the seeds and every `.forge/` file, and the
    seeds carry the safety-net labels."""
    errors: list[str] = []
    texts = {name: _read(root, name, template) or "" for name in imports}
    if len(imports) < 3:
        errors.append(f"{ENTRYPOINT_NAME} imports {len(imports)} files; the load canary needs at least three, so one can sit between the first and last")
    else:
        last_lines = [line.strip() for line in texts[imports[-1]].splitlines() if line.strip()]
        if not last_lines or not END_MARKER_RE.match(last_lines[-1]):
            errors.append(f"{imports[-1]}, the last import, must end with its own last line '{END_LABEL} <WORD>.'")
        mid_holders = [name for name in imports[1:-1] if _marker_lines(texts[name], MID_MARKER_RE)]
        if len(mid_holders) != 1:
            errors.append(f"exactly one import between the first and last must carry a '{MID_LABEL} <WORD>.' line; {len(mid_holders)} do")
    forge = _forge_texts(root)
    everything = list(forge.values()) + [t for t in (claude_text, agents_text) if t is not None]
    mids = [w for text in forge.values() for w in _marker_lines(text, MID_MARKER_RE)]
    ends = [w for text in forge.values() for w in _marker_lines(text, END_MARKER_RE)]
    if len(mids) > 1:
        errors.append(f"{len(mids)} '{MID_LABEL}' lines in .forge/; there must be one")
    if len(ends) > 1:
        errors.append(f"{len(ends)} '{END_LABEL}' lines in .forge/; there must be one")
    if mids and ends and mids[0] == ends[0]:
        errors.append("the load canary uses the same word for its mid-check word and its codeword")
    for label, words in (("mid-check word", mids), ("codeword", ends)):
        for word in words[:1]:
            errors.extend(f"the load canary {line}" for line in word_length_problems(label, word))
            uses = sum(text.count(word) for text in everything)
            if uses != 1:
                errors.append(f"the load canary {label} {word!r} appears {uses} times across CLAUDE.md, AGENTS.md and .forge/; it must appear once, on its own line")
    errors.extend(_safety_net_problems(CLAUDE_NAME, claude_text, True))
    errors.extend(_safety_net_problems(AGENTS_NAME, agents_text, False))
    return errors


def companion_problems(root: Path) -> list[str]:
    """A companion repo's rules live in the primary's checkout: one `CLAUDE.md` import of the primary's entrypoint,
    no `.forge/` files of its own, and the primary's own entrypoint intact (TheForge's ADR-0019)."""
    try:
        primary = forge_values.primary_root(root)
    except ValueError as err:
        return [str(err)]
    errors: list[str] = []
    claude_text = _read(root, CLAUDE_NAME, False)
    if claude_text is None:
        errors.append(f"{CLAUDE_NAME} is missing")
    else:
        imports = [line.strip()[1:] for line in claude_text.splitlines() if ANY_IMPORT_RE.match(line)]
        wanted = (primary / ENTRYPOINT_NAME).resolve()
        if len(imports) != 1:
            errors.append(f"{CLAUDE_NAME} must hold exactly one import, of {wanted}; it has {len(imports)}")
        # Resolved from the main working tree, which `primary_path` is relative to; a linked worktree sits elsewhere.
        elif Path(os.path.normpath(forge_values.main_working_tree(root).resolve() / imports[0])).resolve() != wanted:
            errors.append(f"{CLAUDE_NAME} imports '{imports[0]}', which is not the primary's {wanted}")
        errors.extend(_safety_net_problems(CLAUDE_NAME, claude_text, True))
    local = [p for p in (root / ".forge").rglob("*") if p.is_file()] if (root / ".forge").is_dir() else []
    for path in local:
        errors.append(f"{path.relative_to(root).as_posix()} exists, but a companion repo holds no .forge/ files; its rules are the primary's")
    if (primary / ENTRYPOINT_NAME).is_file():
        errors.extend(f"the primary's {line}" for line in problems(primary, False))
    else:
        errors.append(f"the primary checkout has no {ENTRYPOINT_NAME} at {primary}")
    return errors


def problems(root: Path, template: bool) -> list[str]:
    try:
        repo_role = forge_values.role(root)
    except ValueError as err:
        return [str(err)]
    if repo_role == "companion" and not template:
        return companion_problems(root)
    errors: list[str] = []

    entrypoint_text = _read(root, ENTRYPOINT_NAME, template)
    if entrypoint_text is None:
        errors.append(f"{ENTRYPOINT_NAME} is missing")
    entrypoint_imports, entrypoint_refs, bad_imports = (
        forge_entrypoint_targets(entrypoint_text) if entrypoint_text else ([], [], [])
    )
    for bad in bad_imports:
        hint = (
            "imports resolve relative to the importing file, so write '@<name>.md'"
            if bad.startswith("@.forge/")
            else "write a bare sibling name, '@<name>.md'"
        )
        errors.append(f"{ENTRYPOINT_NAME} has '{bad}', which is not a sibling import; {hint}")

    claude_text = _read(root, CLAUDE_NAME, template)
    if claude_text is None:
        errors.append(f"{CLAUDE_NAME} is missing")
    else:
        claude_imports, _ = entrypoint_targets(claude_text)
        if ENTRYPOINT_NAME not in claude_imports:
            errors.append(f"{CLAUDE_NAME} has no line exactly '@{ENTRYPOINT_NAME}'")
        for imp in claude_imports:
            if imp != ENTRYPOINT_NAME and imp in entrypoint_imports:
                errors.append(f"{CLAUDE_NAME} has '@{imp}', which {ENTRYPOINT_NAME} already imports (double load)")

    agents_text = _read(root, AGENTS_NAME, template)
    if agents_text is not None:
        if ".forge/entrypoint.md" not in agents_text:
            errors.append(f"{AGENTS_NAME} exists but does not mention '.forge/entrypoint.md'")
        agents_imports, _ = entrypoint_targets(agents_text)
        for imp in agents_imports:
            if imp != ENTRYPOINT_NAME and imp in entrypoint_imports:
                errors.append(f"{AGENTS_NAME} has '@{imp}', which {ENTRYPOINT_NAME} already imports (double load)")
        if AGENTS_HEADING_RE.search(agents_text):
            errors.append(f"{AGENTS_NAME} has a '##'-or-deeper heading; keep it a flat shell with no sub-headings")
        word_count = len(agents_text.split())
        if word_count > AGENTS_MAX_WORDS:
            errors.append(f"{AGENTS_NAME} is {word_count} words, over the {AGENTS_MAX_WORDS}-word shell cap")
        duplicate_sources: dict[str, str] = dict(_forge_texts(root))
        if claude_text is not None:
            duplicate_sources[CLAUDE_NAME] = claude_text
        for name, shared in _shared_long_lines(agents_text, duplicate_sources):
            errors.append(f"{AGENTS_NAME} carries rule text also in {name}: {shared!r}")

    for target in entrypoint_imports + entrypoint_refs:
        if _read(root, target, template) is None:
            errors.append(f"{ENTRYPOINT_NAME} names '{target}', which does not exist")

    covered = set(entrypoint_imports) | set(entrypoint_refs)
    for forge_name in _forge_file_names(root, template):
        if forge_name != ENTRYPOINT_NAME and forge_name not in covered:
            errors.append(f"{forge_name} is not imported or referenced by {ENTRYPOINT_NAME}")

    if entrypoint_text is not None:
        errors.extend(canary_problems(root, template, [i for i in entrypoint_imports if _read(root, i, template) is not None], claude_text, agents_text))

    if template and claude_text is not None:
        for name, shared in _shared_long_lines(claude_text, _forge_texts(root)):
            errors.append(f"CLAUDE.md.jinja carries rule text also in {name}: {shared!r}")

    return errors


def _is_companion(root: Path) -> bool:
    try:
        return forge_values.role(root) == "companion"
    except ValueError:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--template", action="store_true")
    args = parser.parse_args(argv)

    errors = problems(args.root, args.template)
    if errors and not args.template and _is_companion(args.root):
        # A companion's failure leads with the same line as every other companion check, on stdout.
        print(f"FORGE PRIMARY CHECK FAILED: {errors[0]}")
        for line in errors[1:]:
            print(line)
        return 1
    for line in errors:
        print(line, file=sys.stderr)
    if errors:
        if args.template:
            print("Fix template/ directly -- these are TheForge's own files, not a generated project's.", file=sys.stderr)
        else:
            print("If this project predates the entrypoint, run forge-sync's 'Entrypoint migration' section.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
