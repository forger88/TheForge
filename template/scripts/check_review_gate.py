#!/usr/bin/env python3
"""Check a PR body carries every field of the PR template, and its `Review:` field against the review gate its changed files require.

(`.forge/review-gate.md`, "Full gate and light gate"; the template-field check is SDLC-041's
"the PR body follows the template".)

The self-review step this check backs up is the builder's own judgement call
about which gate applies and whether an exemption exists. That judgement is
exactly where real self-merges have gone wrong: one cited an invented
exemption to skip Standards/Spec review and self-review entirely, another
self-declared the light gate on a plain config-file change -- a non-doc file
the light gate (prose-only docs only) never covers. Both were drafting-time
misjudgments against rules that were already clear, which is why this check
has no allowlist of "valid" exemption phrases to keep in sync with the rules:
it recognizes exactly the full-gate and light-gate paths below, and a
`Review:` line citing anything else still has to independently satisfy one
of them.

Usage:
    check_review_gate.py BODY_FILE FILES_FILE [TODAY] [--model-tiers FILE] [--pr-template FILE]

BODY_FILE holds the PR's body text. FILES_FILE lists every path the PR
changes, one per line. TODAY is an ISO date (YYYY-MM-DD) that stands in for
the current UTC date, so a rule with a switch-on date can be tested on either
side of it. FILE defaults to the `.forge/model-tiers.md` in
the parent of this script's directory. Every accepted entry must name its
performer's tier, and a design- or review-tier claim must not sit beside a
model family that file maps to other tiers only (SDLC-098). Exits 1 with a
message naming exactly what's missing when the `Review:` field doesn't clear the gate its changed files require;
exits 0 otherwise.

Every field of the PR template (FILE after `--pr-template`, defaulting to the
`.github/pull_request_template.md` in the parent of this script's directory) must be present in
the body and filled in: a field that is missing, blank or still the template's own placeholder
fails. Any filled value passes, `n/a` and `none` included, since the template's own prose says
when those are allowed. `Review:` is left to the gate check above.

A consuming project adopting this guard through `forge-sync` may need its
own "Process changes follow the lifecycle doc" check first: enabling a new
required PR check can itself be an engineering-management-effect policy
change under that project's own rules, separate from whether the rule this
guard enforces is already in force there. Check that project's own rule
before wiring the workflow live, not just before merging the sync.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable
from datetime import date, datetime, timezone
from pathlib import Path

# A changed path disqualifies the light gate unless it ends in `.md` and
# matches none of these. This is the one place that decides which docs carry
# rules the light gate must not be allowed to skip past -- extend it at
# stage 0, or when a project adds another rule-bearing doc, in the same PR
# that adds the doc.
DISQUALIFYING_DOC_PATTERNS = [
    re.compile(r"(?:^|/)CLAUDE\.md$"),
    re.compile(r"(?:^|/)AGENTS\.md$"),
    re.compile(r"(?:^|/)CONTEXT\.md$"),
    re.compile(r"^docs/principles\.md$"),
    re.compile(r"^docs/decisions-log\.md$"),
    re.compile(r"^docs/software-development-lifecycle\.md$"),
    re.compile(r"^docs/requirements/requirements-specification\.md$"),
    re.compile(r"(?:^|/)\.agents/skills/"),
    re.compile(r"(?:^|/)\.forge/"),
    re.compile(r"^docs/agents/"),
    re.compile(r"^docs/security/threat-model\.md$"),
    re.compile(r"^docs/forge-overrides\.md$"),
    re.compile(r"(?:^|/)pull_request_template\.md$"),
]

# An unfilled template placeholder, e.g. `<performer, tier[, model]>`. Excludes
# a bracketed URL/autolink (`<https://...>`), which is real, filled-in content
# a field is allowed to cite (e.g. a self-review entry linking the PR thread
# it checked), not an unfilled placeholder.
#
# This stays deliberately strict rather than trying to allow every other
# legitimate non-URL bracket mention (a literal tag name, say): this check
# fails closed, and the cost of that -- a real entry has to avoid or quote
# a bare non-URL `<...>` span -- is far cheaper than the cost of the other
# direction, letting a half-filled field (the template's own placeholder
# left in place, with a few genuine words added around it) read as real.
# A word-count-after-stripping heuristic was tried and rejected for exactly
# that failure mode: `<tier>, build-tier` strips to "build-tier" alone,
# clearing a low word threshold while the actual placeholder never got
# filled in.
PLACEHOLDER_RE = re.compile(r"<(?!\w+://)[^<>]*>")
# The one sanctioned way to skip Standards/Spec: `n/a (light gate: <reason>)`.
# Self-review has no equivalent -- it is never exempt. DOTALL: the reason can
# wrap onto a second line, since the paragraph it's drawn from (REVIEW_FIELD_RE)
# is itself matched with DOTALL. The reason is captured, not just matched, so
# field_is_light_gate_na can reject it if it's itself an unfilled `<reason>`
# placeholder.
LIGHT_GATE_RE = re.compile(
    r"^\s*n/?a\s*\(\s*light\s+gate\s*:\s*(?P<reason>.+?)\)\s*$", re.IGNORECASE | re.DOTALL
)
NA_RE = re.compile(r"^\s*n/?a\b", re.IGNORECASE)
# .forge/review-gate.md: an axis the builder reviewed itself never clears the full gate.
BUILDERS_OWN_RE = re.compile(r"builder['\u2019]s own|no sub-agent tool", re.IGNORECASE)
# .forge/review-gate.md, "A builder with no sub-agent tool asks its parent for the review":
# an axis still waiting for its reviewer, or reviewed only in chat, carries no clean-context
# marker and must not clear the full gate either. A bare `\bclean\b` was rejected: it also
# matches a verdict like "clean, no findings" that says nothing about who reviewed it.
CLEAN_CONTEXT_RE = re.compile(r"clean[\s-]*context|clean\s+sub-?agent", re.IGNORECASE)
# Anywhere in the entry, not only first: "not yet run; clean-context review queued" carries the
# clean-context keyword it has not earned. An entry whose performer slot names a sub-agent by id is
# a recorded reviewer, so the words in its findings do not count (see `check`).
AWAITING_RE = re.compile(r"\b(?:awaiting|not\s+yet\s+run|yet\s+to\s+(?:be\s+)?run)\b", re.IGNORECASE)
# A negation in the same clause, within four words before a CLEAN_CONTEXT_RE match, denies the
# claim ("no clean-context reviewer could be started"); the clause boundary keeps a negated
# findings count earlier in the entry ("found no blockers; ...") from counting.
CLAUSE_BREAK_RE = re.compile(r"[.,;:!?()\[\]\n\u2013\u2014]|--|\s-\s")
NEGATION_WORDS = frozenset(
    {"no", "not", "without", "never", "non", "nor", "neither", "cannot", "unable", "lacking"}
)

# A real Self-review entry must carry one labelled clause per core item of
# `.agents/skills/self-review/SKILL.md` and a `triggers met:` clause, so a partial run cannot read
# as a complete one. The date is a grace period for consumers that have not yet synced the record shape.
SELF_REVIEW_SHAPE_REQUIRED_FROM = date(2026, 12, 6)
SELF_REVIEW_LABELS = (
    ("1 guards", r"1\s+guards"),
    ("2 dependents", r"2\s+dependents"),
    ("3 old behaviour", r"3\s+old\s+behaviou?r"),
    ("4 class", r"4\s+class"),
    ("5 reuse", r"5\s+reuse"),
    ("triggers met", r"triggers\s+met"),
)
_LABEL_ALTERNATIVES = "|".join(f"(?P<l{i}>{pattern})" for i, (_, pattern) in enumerate(SELF_REVIEW_LABELS))
SELF_REVIEW_LABEL_RE = re.compile(r"(?<![\w-])(?P<label>" + _LABEL_ALTERNATIVES + r")\s*:", re.IGNORECASE)
# A clause that is only `n/a` (plus punctuation) gives no reason.
BARE_NA_RE = re.compile(r"^n/?a\W*$", re.IGNORECASE)

TIER_NAMES = ("design", "review", "build", "mechanical")
STRONG_TIERS = ("design", "review")
TIER_RE = re.compile(r"(?<![\w-])(design|review|build|mechanical)[\s-]tier(?![\w-])", re.IGNORECASE)
# The performer slot is the entry's leading performer, tier, model and context fields, up to the
# separator that starts the findings; a tier or model named only after it describes something else.
# A dash only ends the slot when the field after it is not one of those leading fields, so the
# documented `<performer> -- <tier> -- <model> -- <context>` shape reads the same as the comma form.
# A colon after a `model` label and a full stop in `e.g.`/`i.e.` sit inside the record, not after it.
SLOT_END_RE = re.compile(r";|(?<!\bmodel):\s|(?<!\be\.g)(?<!\bi\.e)\.\s", re.IGNORECASE)
SLOT_DASH_RE = re.compile(r"\s(?:--|-|[\u2013\u2014])\s")
SLOT_TIER_OR_CONTEXT_RE = re.compile(
    r"^\W*(?:(?:design|review|build|mechanical)[\s-]tier|(?P<context>clean(?:[\s-]*context)?|builder['\u2019]?s\s+own))\W*$",
    re.IGNORECASE,
)
# A model field with no mapped family: a word, then a version, then at most one short bracketed
# suffix. The parts cannot match the same characters, so matching stays linear.
SLOT_MODEL_RE = re.compile(
    r"^\W*[A-Za-z][A-Za-z-]{0,30}\s+\d[\d.]{0,10}(?:\s*[\[(][^\])\n]{0,20}[\])])?\W*$"
)
# A longer name, such as `<vendor> <family> 4.6 (1M)`: up to four words, then the version last.
# Prose that only mentions a family has no version at its end; prose ending in a number reads as a
# name too, which can only fail a record, never pass one.
SLOT_MODEL_NAME_RE = re.compile(
    r"^\W*(?:[A-Za-z][\w-]{0,30}\s+){1,4}\d[\d.]{0,10}(?:\s*[\[(][^\])\n]{0,20}[\])])?\W*$"
)
# Hazard: reads the prose sentence in `.forge/model-tiers.md` ("<Family> for
# <tier>-tier and <tier>-tier, ..."). Rewording that sentence silently empties
# the mapping, which load_tier_models turns into a failure rather than a pass.
MODEL_TIER_PHRASE_RE = re.compile(
    r"(?<![\w.-])(?P<family>[A-Za-z][\w.-]*)\s+for\s+(?P<tiers>(?:(?:design|review|build|mechanical)[\s-]tier(?:\s*,\s*and\s+|\s*,\s*|\s+and\s+)?)+)",
    re.IGNORECASE,
)
SUB_AGENT_ID_RE = re.compile(
    r"sub-agent\s+[`*]{0,2}(?=[\w.-]{0,63}\d)([A-Za-z0-9][\w.-]{1,63})[`*]{0,2}\s+of\b", re.IGNORECASE
)
DEFAULT_MODEL_TIERS = Path(__file__).resolve().parent.parent / ".forge" / "model-tiers.md"
DEFAULT_PR_TEMPLATE = Path(__file__).resolve().parent.parent / ".github" / "pull_request_template.md"
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
# Anchored and linear: the label is bounded, so a hostile body or template cannot make it backtrack.
TEMPLATE_FIELD_RE = re.compile(r"^(?P<label>[A-Z][A-Za-z0-9 /-]{0,40}?):(?:[ \t]|$)", re.MULTILINE)
# `Review:` is graded in full by `check()`; reporting it here too would double every miss.
SPECIALISED_FIELDS = frozenset({"Review"})

# The template puts `Review:` at the start of its own line/paragraph, so a PR
# body that quotes the field's format elsewhere (to explain a departure, say)
# does so mid-sentence or indented, not as its own line-starting occurrence.
REVIEW_LINE_START_RE = re.compile(r"^Review:\s*Standards:", re.IGNORECASE | re.MULTILINE)
# Self-review's capture stops only at a blank line or end of string; a
# trailing trailer block is stripped afterwards by
# _strip_trailing_trailer_block, which a single-line lookahead here can't
# tell apart from a self-review entry's own hyphenated label line.
REVIEW_FIELD_RE = re.compile(
    r"Review:\s*Standards:\s*(?P<standards>.*?)\.\s*Spec:\s*(?P<spec>.*?)\.\s*Self-review:\s*(?P<selfreview>.*?)\s*\.?\s*(?=\n\s*\n|\Z)",
    re.IGNORECASE | re.DOTALL,
)
# Known commit-trailer keys only, not any hyphenated `Key:` shape: a
# self-review entry's own label (`Fast-path:`, `Reuse:`) never collides with
# one of these, including when such a label is the self-review's last line
# with nothing after it -- the ambiguity a generic hyphenated-word pattern
# would still have. `-by`/`-By` covers the common git-trailer family
# (Signed-off-by, Reviewed-by, Acked-by, Tested-by, Reported-by,
# Suggested-by, Co-authored-by) without naming each one.
_TRAILER_LINE_RE = re.compile(
    r"^(?:[\w-]*-by|Claude-Session|Change-Id|Fixes|Cc|Bug):\s", re.IGNORECASE
)


def _strip_trailing_trailer_block(text: str) -> str:
    """Strip a trailing, contiguous block of commit-trailer lines from the
    end of `text` (routinely appended after the template's last field with
    no separating blank line), leaving everything before the first
    non-trailer, non-blank line (scanning backward) untouched."""
    lines = text.split("\n")
    cut = len(lines)
    for i in range(len(lines) - 1, -1, -1):
        line = lines[i]
        if line.strip() == "":
            continue
        if _TRAILER_LINE_RE.match(line):
            cut = i
            continue
        break
    return "\n".join(lines[:cut]).rstrip()


def is_light_gate_eligible(paths: list[str]) -> tuple[bool, str | None]:
    """Every changed path must be a `.md` file outside the disqualifying list.

    Returns (True, None) when the whole change qualifies, or (False, path)
    naming the first disqualifying path found. Fails closed on an empty
    list: a PR always changes at least one file, so an empty list means the
    caller's own data is broken, not that there's nothing to disqualify it.
    """
    if not paths:
        return False, "<no changed files>"
    for path in paths:
        if not path.endswith(".md"):
            return False, path
        if any(pattern.search(path) for pattern in DISQUALIFYING_DOC_PATTERNS):
            return False, path
    return True, None


def field_is_real(text: str) -> bool:
    """A Standards/Spec/Self-review entry that actually says something.

    Rejects an empty field, an unfilled `<...>` placeholder, and anything
    starting with `n/a` (that path is field_is_light_gate_na's, not this
    one's -- an `n/a` that isn't the sanctioned light-gate phrase is neither
    real content nor a recognized exemption, so it fails both checks).
    """
    stripped = text.strip()
    if not stripped:
        return False
    if PLACEHOLDER_RE.search(stripped):
        return False
    return not NA_RE.match(stripped)


def field_is_light_gate_na(text: str) -> bool:
    match = LIGHT_GATE_RE.match(text.strip())
    if not match:
        return False
    reason = match["reason"].strip()
    return bool(reason) and not PLACEHOLDER_RE.search(reason)


def parse_tier_models(text: str) -> dict[str, set[str]]:
    """Map each lower-cased model family named in `text` to the tiers it serves."""
    models: dict[str, set[str]] = {}
    for match in MODEL_TIER_PHRASE_RE.finditer(text):
        tiers = {m.group(1).lower() for m in TIER_RE.finditer(match["tiers"])}
        models.setdefault(match["family"].lower(), set()).update(tiers)
    return models


def load_tier_models(path: Path) -> dict[str, set[str]]:
    """Raises OSError if unreadable and ValueError if no family can be read."""
    models = parse_tier_models(path.read_text(encoding="utf-8", errors="replace"))
    if not models:
        raise ValueError(f"no `<family> for <tier>-tier` phrase found in {path}")
    return models


CONTEXT_TAG_RE = re.compile(r"clean[\s-]*context|clean\s+sub-?agent|builder['\u2019]?s\s+own", re.IGNORECASE)


def _names_a_model(field: str) -> bool:
    """True for a field that is a model name, as opposed to prose that mentions a family."""
    return bool(SLOT_MODEL_NAME_RE.match(re.sub(r"^\W*model:", "", field, flags=re.IGNORECASE)))


def _field_kind(field: str, families: Iterable[str]) -> str | None:
    """`tier`, `context` or `model` for a leading performer-slot field, else None."""
    tag = SLOT_TIER_OR_CONTEXT_RE.match(field)
    if tag:
        return "context" if tag["context"] is not None else "tier"
    if SLOT_MODEL_RE.match(field) or any(re.search(re.escape(f), field, re.IGNORECASE) for f in families):
        return "model"
    return None


def _context_index(fields: list[str]) -> int | None:
    """Index of the first context-tag field among the four dash fields after the first, else None."""
    for i, field in enumerate(fields[1:5], start=1):
        tag = SLOT_TIER_OR_CONTEXT_RE.match(field)
        if tag and tag["context"] is not None:
            return i
    return None


def _has_model(text: str, families: Iterable[str]) -> bool:
    return any(re.search(re.escape(f), text, re.IGNORECASE) for f in families) or any(
        SLOT_MODEL_RE.match(part) for part in re.split(r",|\s[-\u2013\u2014]{1,2}\s", text)
    )


def _closed_slot(fields: list[str], end: int, families: Iterable[str]) -> str:
    """The fields up to the context tag at `end`, stopping before a second model field or a field
    that only mentions a family in passing.

    A bare model field right after the tag joins only when no model was read yet, so a model in the
    findings cannot dilute one already read.
    """
    slot = [fields[0]]
    has_model = _has_model(fields[0], families)
    for field in fields[1:end + 1]:
        kind = _field_kind(field, families)
        if kind == "model" and (has_model or (len(re.sub(r"^\W*model:", "", field, flags=re.IGNORECASE).split()) > 2 and not _names_a_model(field))):
            return " ".join(slot)
        has_model = has_model or kind == "model"
        slot.append(field)
    if end + 1 < len(fields) and not has_model and SLOT_MODEL_RE.match(fields[end + 1]):
        slot.append(fields[end + 1])
    return " ".join(slot)


def performer_slot(text: str, tier_models: dict[str, set[str]] | None = None) -> str:
    """The entry's leading performer, tier, model and context fields, up to the findings.

    A record that reaches its context tag is read whole, whatever the fields before it are, plus a
    bare model field right after it. Without one, one tier field and one model field are read and an
    unrecognised field ends the slot. A dash field naming a family `tier_models` maps counts as a
    model field even with no version.
    """
    head = SLOT_END_RE.split(text, maxsplit=1)[0]
    fields = SLOT_DASH_RE.split(head)
    if CONTEXT_TAG_RE.search(fields[0]):
        return _closed_slot(fields, 0, tier_models or ())
    end = _context_index(fields)
    if end is not None:
        return _closed_slot(fields, end, tier_models or ())
    slot = [fields[0]]
    seen: set[str] = set()
    if any(re.search(re.escape(f), fields[0], re.IGNORECASE) for f in (tier_models or ())):
        seen.add("model")
    for field in fields[1:]:
        kind = _field_kind(field, tier_models or ())
        if kind is None or kind in seen:
            break
        seen.add(kind)
        slot.append(field)
    return " ".join(slot)


def tier_failure(label: str, text: str, tier_models: dict[str, set[str]] | None) -> str | None:
    """None when the entry's performer slot names a tier its model can serve.

    Build- and mechanical-tier claims are never model-checked; an unknown
    model passes. `tier_models` None skips the model comparison only.
    """
    slot = performer_slot(text, tier_models)
    tiers = [m.group(1).lower() for m in TIER_RE.finditer(slot)]
    if not tiers:
        return (
            f"Review: {label} names no tier in its performer slot (its leading performer, tier, model and context fields): "
            f"record design-tier, review-tier, build-tier or mechanical-tier there, the tier its performer "
            f"actually ran at (SDLC-098; .forge/review-gate.md, \"A review record names its performer's real tier\")."
        )
    if tier_models is None:
        return None
    matched = [f for f in tier_models if re.search(re.escape(f), slot, re.IGNORECASE)]
    for tier in tiers:
        if tier in STRONG_TIERS and matched and not any(tier in tier_models[f] for f in matched):
            served = sorted({t for f in matched for t in tier_models[f]})
            return (
                f"Review: {label} claims {tier}-tier beside a {', '.join(sorted(matched))} model, which "
                f".forge/model-tiers.md maps to {'/'.join(served)}-tier only; record the tier the performer "
                f"actually ran at (SDLC-098; .forge/review-gate.md, \"A review record names its performer's real tier\")."
            )
    return None


def shared_performer_failures(slots: list[tuple[str, str]]) -> list[str]:
    """One failure per pair of entries naming the same sub-agent id."""
    seen: list[tuple[str, str]] = []
    for label, slot in slots:
        match = SUB_AGENT_ID_RE.search(slot)
        if match:
            seen.append((label, match[1].lower()))
    failures = []
    for i, (first, first_id) in enumerate(seen):
        for second, second_id in seen[i + 1 :]:
            if first_id == second_id:
                failures.append(
                    f"Review: {first} and {second} name the same sub-agent ({first_id}) as performer; "
                    f"Standards, Spec and Self-review are each performed by a different agent "
                    f"(SDLC-098; .forge/review-gate.md, \"A review record names its performer's real tier\")."
                )
    return failures


def denies_clean_context(text: str) -> bool:
    """True when a negation word sits within four words before a clean-context phrase, in the same
    clause ("no clean-context reviewer could be started")."""
    for match in CLEAN_CONTEXT_RE.finditer(text):
        clause = CLAUSE_BREAK_RE.split(text[: match.start()])[-1]
        for token in re.findall(r"[\w\u2019']+", clause)[-4:]:
            word = token.lower()
            if word in NEGATION_WORDS or word.endswith(("n't", "n\u2019t")):
                return True
    return False


def _today() -> date:
    return datetime.now(timezone.utc).date()


def self_review_shape_failures(text: str) -> list[str]:
    """What is wrong with a Self-review entry's clause shape: a missing label, an empty clause, or
    an `n/a` with no reason. The first occurrence of each label counts; a clause runs to the next label."""
    matches = list(SELF_REVIEW_LABEL_RE.finditer(text))
    clauses: dict[str, str] = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        index = next(n for n in range(len(SELF_REVIEW_LABELS)) if match.group(f"l{n}"))
        clauses.setdefault(SELF_REVIEW_LABELS[index][0], text[match.end() : end].strip(" \t\n;.-\u2013\u2014"))
    problems: list[str] = []
    for label, _ in SELF_REVIEW_LABELS:
        if label not in clauses:
            problems.append(f"`{label}:` is missing")
        elif not clauses[label]:
            problems.append(f"`{label}:` is empty")
        elif BARE_NA_RE.match(clauses[label]):
            problems.append(f"`{label}:` is a bare n/a with no reason")
    return problems


def check(
    body: str,
    paths: list[str],
    tier_models: dict[str, set[str]] | None = None,
    today: date | None = None,
) -> list[str]:
    """Every failure the Review: field has against the gate its files require.

    Uses the LAST line-starting `Review: Standards:` occurrence in the body,
    and bounds its capture to that paragraph (up to the next blank line or
    end of string). A PR body often has more text after the template's
    `Review:` line (a required attribution footer, for instance) and may
    quote the field's own format earlier for explanation -- matching the
    first occurrence greedily to end-of-string would swallow trailing
    content into Self-review, or lock onto a quoted example instead of the
    real field further down.

    `today` defaults to the real UTC date; a caller passes a fixed date to test a rule on
    either side of its switch-on date.
    """
    starts = list(REVIEW_LINE_START_RE.finditer(body))
    if not starts:
        return [
            "Review: field missing, or missing one of its Standards:/Spec:/Self-review: "
            "entries (the PR template's `Review:` line has all three)."
        ]
    segment = body[starts[-1].start() :]
    match = REVIEW_FIELD_RE.search(segment)
    if not match:
        return [
            "Review: field missing, or missing one of its Standards:/Spec:/Self-review: "
            "entries (the PR template's `Review:` line has all three)."
        ]

    standards, spec = match["standards"], match["spec"]
    selfreview = _strip_trailing_trailer_block(match["selfreview"])
    eligible, blocker = is_light_gate_eligible(paths)
    failures: list[str] = []
    accepted: list[tuple[str, str]] = []

    if today is None:
        today = _today()
    if tier_models is None:
        try:
            tier_models = load_tier_models(DEFAULT_MODEL_TIERS)
        except (OSError, ValueError) as exc:
            failures.append(load_failure(exc))

    if not field_is_real(selfreview):
        failures.append("Review: Self-review entry is missing or a placeholder (self-review is never exempt).")

    for label, text in (("Standards", standards), ("Spec", spec)):
        if BUILDERS_OWN_RE.search(text):
            failures.append(
                f"Review: {label} was the builder's own review; the full gate needs a "
                f"clean-context sub-agent for it (.forge/review-gate.md, \"A clean-context "
                f"review needs a sub-agent that really ran\")."
            )
            continue
        if field_is_real(text):
            slot_names_sub_agent = bool(SUB_AGENT_ID_RE.search(performer_slot(text, tier_models)))
            if not slot_names_sub_agent and denies_clean_context(text):
                failures.append(
                    f"Review: {label} denies a clean-context review (a negation sits before "
                    f'"clean context"/"clean sub-agent" in the same clause); an axis that admits '
                    f"no clean-context review ran doesn't clear the full gate "
                    f'(.forge/review-gate.md, "A clean-context review needs a sub-agent that really ran").'
                )
                continue
            awaiting = AWAITING_RE.search(text) and not slot_names_sub_agent
            if awaiting or not CLEAN_CONTEXT_RE.search(text.strip()):
                failures.append(
                    f"Review: {label} doesn't record a clean-context review that has run (record the "
                    f"reviewer's performer, tier and `clean-context` once it has); an axis still awaiting "
                    f"its review, or reviewed only in chat, doesn't clear the full gate "
                    f"(.forge/review-gate.md, \"A builder with no sub-agent tool asks its parent for the review\")."
                )
            else:
                accepted.append((label, text))
            continue
        if field_is_light_gate_na(text):
            if not eligible:
                failures.append(
                    f"Review: {label} claims the light gate (`n/a (light gate: ...)`), but "
                    f"`{blocker}` is not a prose-only doc eligible for it -- full gate required."
                )
            continue
        failures.append(
            f"Review: {label} entry is missing, a placeholder, or cites an exemption this check "
            f"doesn't recognize. Only a real entry, or `n/a (light gate: <reason>)` when every "
            f"changed file qualifies for the light gate, is accepted -- no other exemption skips "
            f"this axis."
        )

    if field_is_real(selfreview):
        accepted.append(("Self-review", selfreview))
        problems = self_review_shape_failures(selfreview) if today >= SELF_REVIEW_SHAPE_REQUIRED_FROM else []
        if problems:
            failures.append(
                f"Review: Self-review isn't one clause per core item ({'; '.join(problems)}); from "
                f"{SELF_REVIEW_SHAPE_REQUIRED_FROM.isoformat()} the entry carries `1 guards:`, `2 dependents:`, "
                f"`3 old behaviour:`, `4 class:`, `5 reuse:` and `triggers met:` clauses, each with its evidence "
                f"or `n/a` and a reason, so a partial run cannot read as complete "
                f"(.agents/skills/self-review/SKILL.md; SDLC-098)."
            )
    for label, text in accepted:
        failure = tier_failure(label, text, tier_models)
        if failure:
            failures.append(failure)
    failures.extend(shared_performer_failures([(label, performer_slot(text)) for label, text in accepted]))
    return failures


def _strip_comments(text: str) -> str:
    return HTML_COMMENT_RE.sub("", text)


def _scaffold(value: str) -> str:
    return " ".join(PLACEHOLDER_RE.sub("", value).split())


def parse_template_fields(template_text: str) -> list[tuple[str, str]]:
    """The template's fields in order, as (label, placeholder value).

    A field is a line starting `Label:`; its value runs to the next field line. A line starting
    `<` (the template's unlabelled one-sentence line) is not a field.
    """
    text = _strip_comments(template_text)
    matches = list(TEMPLATE_FIELD_RE.finditer(text))
    fields: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        fields.append((match["label"], text[match.end() : end].strip()))
    return fields


def load_pr_template_fields(path: Path) -> list[tuple[str, str]]:
    """Raises OSError if unreadable and ValueError if no field can be read."""
    fields = parse_template_fields(path.read_text(encoding="utf-8", errors="replace"))
    if not fields:
        raise ValueError(f"no `Label:` field found in {path}")
    return fields


def template_field_failures(body: str, fields: list[tuple[str, str]]) -> list[str]:
    """One message per template field the body lacks or leaves as the template's placeholder.

    Reads the body's first line-starting occurrence of each label, case-insensitively, with HTML
    comments removed (a field hidden in a comment is not filled). A value counts as unfilled when it
    is blank, equals the template's placeholder once `<...>` spans are removed, or still contains one
    of the template placeholder's own `<...>` spans verbatim. Any other value passes, `n/a` included.
    """
    text = _strip_comments(body)
    labels = [label for label, _ in fields]
    boundary = re.compile(
        r"^[ \t]*(?:" + "|".join(re.escape(label) for label in labels) + r")[ \t]*:", re.IGNORECASE | re.MULTILINE
    )
    failures: list[str] = []
    for label, placeholder in fields:
        if label in SPECIALISED_FIELDS:
            continue
        start = re.search(r"^[ \t]*" + re.escape(label) + r"[ \t]*:", text, re.IGNORECASE | re.MULTILINE)
        if not start:
            failures.append(f"PR body: `{label}:` field missing (the PR template has it; SDLC-041).")
            continue
        following = boundary.search(text, start.end())
        value = text[start.end() : following.start() if following else len(text)].strip()
        template_spans = set(PLACEHOLDER_RE.findall(placeholder))
        left_as_template = any(span in value for span in template_spans)
        if not value or _scaffold(value) == _scaffold(placeholder) or left_as_template:
            failures.append(f"PR body: `{label}:` field is empty or still the template's placeholder.")
    return failures


def template_load_failure(exc: Exception) -> str:
    return (
        f"PR body: could not read any field from the PR template ({exc}); the template-field check needs "
        f".github/pull_request_template.md."
    )


def load_failure(exc: Exception) -> str:
    return (
        f"Review: could not read any model family from the tiers file ({exc}); the tier/model check needs "
        f".forge/model-tiers.md's \"<Model family> for <tier>\" mapping."
    )


USAGE = "usage: check_review_gate.py BODY_FILE FILES_FILE [TODAY] [--model-tiers FILE] [--pr-template FILE]"


def main(argv: list[str]) -> int:
    positional: list[str] = []
    tiers_path: Path | None = None
    template_path = DEFAULT_PR_TEMPLATE
    args = iter(argv)
    for arg in args:
        if arg in ("--model-tiers", "--pr-template"):
            value = next(args, None)
            if value is None:
                print(USAGE, file=sys.stderr)
                return 2
            if arg == "--model-tiers":
                tiers_path = Path(value)
            else:
                template_path = Path(value)
        elif arg.startswith("--"):
            print(USAGE, file=sys.stderr)
            return 2
        else:
            positional.append(arg)
    if len(positional) not in (2, 3):
        print(USAGE, file=sys.stderr)
        return 2
    today: date | None = None
    if len(positional) == 3:
        try:
            today = date.fromisoformat(positional[2])
        except ValueError:
            print(f"TODAY must be an ISO date (YYYY-MM-DD): {positional[2]!r}", file=sys.stderr)
            return 2
    body = Path(positional[0]).read_text(encoding="utf-8", errors="replace")
    paths = [line.strip() for line in Path(positional[1]).read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]

    failures: list[str] = []
    models: dict[str, set[str]] | None = None
    if tiers_path is not None:
        try:
            models = load_tier_models(tiers_path)
        except (OSError, ValueError) as exc:
            failures.append(load_failure(exc))
            models = {}
    try:
        failures += template_field_failures(body, load_pr_template_fields(template_path))
    except (OSError, ValueError) as exc:
        failures.append(template_load_failure(exc))
    failures += check(body, paths, models, today)
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
