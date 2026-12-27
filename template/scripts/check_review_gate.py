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
    check_review_gate.py BODY_FILE FILES_FILE [TODAY] [--model-tiers FILE] [--pr-template FILE] [--values-root DIR]
                         [--head-ref REF] [--donated-list FILE] [--threat-model FILE] [--matched-rows FILE] [--diff FILE]
    check_review_gate.py --cross-pr BODY_FILE EARLIER_DIR

BODY_FILE holds the PR's body text. FILES_FILE lists every path the PR
changes, one per line. TODAY is an ISO date (YYYY-MM-DD) that stands in for
the current UTC date, so a rule with a switch-on date can be tested on either
side of it. FILE defaults to the `.forge/model-tiers.md` in
the parent of this script's directory, or, in a companion repo (which holds no `.forge/`), the primary repo's. Every accepted entry must name its
performer's tier, and a design- or review-tier claim must not sit beside a
model family that file maps to other tiers only (SDLC-098). Exits 1 with a
message naming exactly what's missing when the `Review:` field doesn't clear the gate its changed files require;
exits 0 otherwise.

Every field of the PR template (FILE after `--pr-template`, defaulting to the
`.github/pull_request_template.md` in the parent of this script's directory) must be present in
the body and filled in: a field that is missing, blank or still the template's own placeholder
fails. Any filled value passes, `n/a` and `none` included, since the template's own prose says
when those are allowed. `Review:` is left to the gate check above.

A repo whose `forge-values.yml` (under DIR after `--values-root`, defaulting to the parent of this
script's directory) has role `primary` or `companion` also needs a `Policy: <owner>/<name>@<sha>` line
in the body (SDLC-124); the single role, and a repo with no values file, need none.

A body whose last `Review:` line reads `Review: donation; <reason>` is graded as a donation pull request
instead (`.forge/review-gate.md`, "A donation pull request in a companion repo"): it passes the `Review:`
check only when the role is `companion`, REF (`--head-ref`, the PR's head branch, empty for a fork) starts
`forge-donation/`, and every path in FILES_FILE is on the primary's donated list (FILE after `--donated-list`,
defaulting to the primary's `.forge/donated-files.txt`). It judges that shape, never file contents.

`--cross-pr` fails when a Standards or Spec sub-agent id in BODY_FILE's `Review:` field also appears
in the Standards or Spec slot of an earlier PR: EARLIER_DIR holds one `<pr number>.body` file per
earlier PR (other files are ignored, a non-numeric stem exits 2, an unreadable input exits 1, an
empty directory passes). A sub-agent that has reviewed one PR is not clean-context for the next,
however new the ticket is to it (`.forge/review-gate.md`, "A clean-context review needs a
sub-agent that really ran"). It grades only that reuse; the field's shape is the normal mode's.

A consuming project adopting this guard through `forge-sync` may need its
own "Process changes follow the lifecycle doc" check first: enabling a new
required PR check can itself be an engineering-management-effect policy
change under that project's own rules, separate from whether the rule this
guard enforces is already in force there. Check that project's own rule
before wiring the workflow live, not just before merging the sync.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from collections.abc import Iterable
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import forge_values
except ImportError:  # a repo with no values file never needs it; `repo_role` fails closed for one that has the file
    forge_values = None

try:
    import threat_model_match
except ImportError:  # a repo without the matcher skips the `Security docs:` check
    threat_model_match = None

DONATION_BRANCH_PREFIX = "forge-donation/"
DONATION_REVIEW = "donation; reviewed once in the primary repo (SDLC-124)"
DONATION_REVIEW_RE = re.compile(r"Review:\s*donation;\s*\S", re.IGNORECASE)
_REVIEW_LINE_RE = re.compile(r"^Review:.*", re.IGNORECASE | re.MULTILINE)
DONATION_RULE = '.forge/review-gate.md, "A donation pull request in a companion repo"'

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
    re.compile(r"^docs/security/"),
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
#
# A comparison operator in prose (`lo <= 3`, `hi >= 7`, `a < b and c > d`) is not a
# placeholder: a real `<...>` span opens on a non-space, non-`=` character and closes
# on a non-space one. `x<y and z>w`, with no spaces, still reads as one.
PLACEHOLDER_RE = re.compile(r"<(?![=\s]|\w+://)(?:[^<>]*[^<>\s])?>")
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

# The small-fix lane (SDLC-125; .forge/review-gate.md, "The small-fix lane"); `check_review_gate_lane.py` holds the rest of its rules and numbers.
LANE_FRESH_EVERY = 3  # every third lane PR in a chain is reviewed by fresh, not resumed, reviewers
LANE_LINE_RE = re.compile(r"^[ \t]*Lane:[ \t]*small-fix of #(?P<n>\d+)\b", re.IGNORECASE | re.MULTILINE)
UNMERGED_MARK = "<!-- closed without merging -->\n"  # the pre-merge run prefixes an earlier closed PR that never merged
RESUMED_RE = re.compile(r"(?<![\w-])resumed(?![\w-])", re.IGNORECASE)
OPTIONAL_FIELDS = frozenset({"Lane"})  # a body without one is fine; one left as the placeholder is not

# A real Self-review entry must carry one labelled clause per core item of
# `.agents/skills/self-review/SKILL.md` and a `triggers met:` clause, so a partial run cannot read
# as a complete one. The date is a grace period for consumers that have not yet synced the record shape.
SELF_REVIEW_SHAPE_REQUIRED_FROM = date(2026, 12, 6)
# A clean-context Standards or Spec entry names its performer as `sub-agent <id> of <session>`, not only the
# keyword: a keyword alone can be forged by an unrelated sentence. Nothing reads the session part. Same
# grace-period reason.
CLEAN_CONTEXT_IDENTITY_REQUIRED_FROM = date(2026, 12, 27)
# A Self-review entry records one context, builder's own or clean-context, never both; same grace-period reason.
SELF_REVIEW_CONTEXT_REQUIRED_FROM = date(2026, 12, 13)
GOVERNED_FIELDS_REQUIRED_FROM = date(2026, 12, 13)
# Hazard: mirrors the PR template's `Process:` placeholder list; change both together
# (test_check_review_gate_governed_fields.ProcessPatternsMatchTheTemplate).
PROCESS_GOVERNED_PATTERNS = (
    re.compile(r"(?:^|/)CLAUDE\.md$"),
    re.compile(r"(?:^|/)\.forge/"),
    re.compile(r"(?:^|/)\.agents/skills/"),
    re.compile(r"(?:^|/)docs/agents/"),
    re.compile(r"(?:^|/)docs/software-development-lifecycle\.md$"),
)
SDLC_ID_RE = re.compile(r"SDLC-\d+")
COVERAGE_NUMBER = r"\d{1,3}(?:\.\d{1,4})?%?"
# `guard_rules.py`'s own `SCRIPT_DIRS`; duplicated rather than imported, since that module runs git
# commands at import-adjacent call sites this checker never wants to trigger from a PR-body check.
GUARD_SCRIPT_DIRS = ("template/scripts", "scripts")
# `guard_rules.py`'s `summary()` always starts a line this shape; a hand-typed claim with no sha
# pair never matches, so `Evidence:` has to carry the tool's own output, not a paraphrase of it.
GUARD_RULES_SUMMARY_RE = re.compile(r"guard-rules @ [0-9a-f]{4,40}\s*\(base [0-9a-f]{4,40}\)\s*:")
# From this date a PR whose Self-review `1 guards:` clause claims a guard must carry a rule list on
# `Evidence:`; a grace period for consumers that have not yet synced the rule-list shape.
RULE_LIST_REQUIRED_FROM = date(2026, 12, 20)
RULE_LIST_HEADER_RE = re.compile(r"^[ \t]*[-*]?[ \t]*[*_`]*Rule list \(before fix\):[*_`]*", re.IGNORECASE | re.MULTILINE)
# `<file> <rule> -> red: <test id>`: the arrow is `\u2192` or `->`, and the test id is a real token.
RULE_ENTRY_RED_RE = re.compile(r"(?:\u2192|->)\s*red\s*:\s*[`*_]*(?P<test>[^\s`*_,;]+)", re.IGNORECASE)
RULE_ENTRY_PLACEHOLDER_IDS = frozenset({"n/a", "na", "none", "tbd", "todo", "-", "?"})
# From this date a Standards entry for a PR that claims a guard must record the neutering result as
# `guards: <n> neutered, <r> red; green: <none, or each rule as "<file> <rule> — equivalent: <inputs>">`,
# with `checked: <rule> | <rule> | ...;` before `green:` when the reviewer sampled the builder's rule list.
GUARD_RESULT_REQUIRED_FROM = date(2026, 12, 20)
GUARD_RESULT_RE = re.compile(r"guards: (?P<n>\d+) neutered, (?P<r>\d+) red;(?: checked: (?P<checked>[^;]*);)? green:(?P<green>.*)", re.DOTALL)
# A sampled Standards review re-neuters every `manual` or `(added after fix)` entry, then at least
# SAMPLE_MIN of the rest, or all of them when SAMPLE_ALL_UP_TO or fewer remain.
SAMPLE_MIN = 2
SAMPLE_ALL_UP_TO = 3
SAMPLE_MUST_RE = re.compile(r"\bmanual\b|\(added after fix\)", re.IGNORECASE)
GREEN_EQUIVALENT = "equivalent:"
# From this date a PR body carries a `Security docs:` field of one of these shapes, graded against the
# threat-model rows the change matches (`threat_model_match.py`).
SECURITY_DOCS_REQUIRED_FROM = date(2026, 12, 20)
SECURITY_DOCS_SHAPES = ("none matched", "rows", "delta", "citation correction", "design-exit", "fold")
SECURITY_DOCS_EDIT_SHAPES = frozenset({"delta", "citation correction", "design-exit", "fold"})
SECURITY_DOCS_PREFIX = "docs/security/"
DEFAULT_THREAT_MODEL = Path(__file__).resolve().parent.parent / SECURITY_DOCS_PREFIX / "threat-model.md"
THREAT_ROW_ID_RE = re.compile(r"\b[A-Z]{1,3}\d+[a-z]?\b")
SELF_REVIEW_LABELS = (
    ("1 guards", r"1\s+guards"),
    ("2 dependents", r"2\s+dependents"),
    ("3 old behaviour", r"3\s+old\s+behaviou?r"),
    ("4 class", r"4\s+class"),
    ("5 reuse", r"5\s+reuse"),
    ("triggers met", r"triggers\s+met"),
)
_LABEL_ALTERNATIVES = "|".join(f"(?P<l{i}>{pattern})" for i, (_, pattern) in enumerate(SELF_REVIEW_LABELS))
# Markdown dressing (emphasis, code, quotes) around a label or its value never makes a clause say something.
DRESSING = "*_`\"'"
SELF_REVIEW_LABEL_RE = re.compile(r"(?<![\w-])(?P<label>" + _LABEL_ALTERNATIVES + r")[" + re.escape(DRESSING) + r"]*\s*:", re.IGNORECASE)
# The PR template's own `; not triggered: ...` suffix is not a label; without this cut it reads as clause text.
NOT_TRIGGERED_RE = re.compile(r"(?<![\w-])not[\s-]+triggered\s*:", re.IGNORECASE)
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
    r"sub-agent\s+[`*_]{0,2}(?=[\w.-]{0,63}\d)([A-Za-z0-9][\w.-]{1,63})[`*]{0,2}\s+of\b", re.IGNORECASE
)
# The id grammar SUB_AGENT_ID_RE itself uses: optional markdown wrapper characters, a digit
# somewhere in the id (the lookahead), then the id's word characters.
_CITED_ID_CORE = r"[`*_]{0,2}(?=[\w.-]{0,63}\d)([A-Za-z0-9][\w.-]{1,63})[`*]{0,2}"
_CITED_VERBS = r"(?:found|flagged|raised|identified|ran|reported|caught)"
# A different citation shape from SUB_AGENT_ID_RE's performer-slot form: prose that credits a
# superseded sub-agent, named with or without parentheses, markdown wrapper characters or a
# trailing tier note, with having actually reviewed and found something (e.g. "a Standards
# sub-agent (<id>) flagged a stale example", "sub-agent <id> raised a naming clash", "sub-agent
# (<id>, build-tier) had reported a gap", "subagent `<id>` caught a stale example"). Requiring
# the trailing (or leading "had") verb keeps this from matching an unrelated parenthetical after
# "sub-agent" (a model or tier note, or the ordinary "sub-agent <id> of <session>" shape
# SUB_AGENT_ID_RE already owns).
CITED_REVIEWER_ID_RE = re.compile(
    rf"sub-?agent\s*\(?\s*{_CITED_ID_CORE}(?:\s*,\s*[^()]{{0,40}})?\)?\s+(?:had\s+)?{_CITED_VERBS}\b",
    re.IGNORECASE,
)
# The passive-voice twin of CITED_REVIEWER_ID_RE: "<verb> by ... sub-agent (<id>)" (e.g. "a stale
# example flagged by a superseded Standards sub-agent (<id>)"). The active pattern's word order
# (id before verb) can't be reused here, since the verb comes first.
CITED_REVIEWER_ID_PASSIVE_RE = re.compile(
    rf"{_CITED_VERBS}\b\s+by\s+[\w\s]{{0,60}}?sub-?agent\s*\(?\s*{_CITED_ID_CORE}",
    re.IGNORECASE,
)
DEFAULT_MODEL_TIERS = Path(__file__).resolve().parent.parent / ".forge" / "model-tiers.md"
DEFAULT_PR_TEMPLATE = Path(__file__).resolve().parent.parent / ".github" / "pull_request_template.md"
# SDLC-124: in a multi-repo project every PR names the primary repo commit it was reviewed under.
POLICY_RE = re.compile(r"^Policy:\s*(?P<repo>[^\s@]+)@[0-9a-f]{7,40}\b", re.MULTILINE)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
# Anchored and linear: the label is bounded, so a hostile body or template cannot make it backtrack.
TEMPLATE_FIELD_RE = re.compile(r"^(?P<label>[A-Z][A-Za-z0-9 /-]{0,40}?):(?:[ \t]|$)", re.MULTILINE)
# `Review:` is graded in full by `check()`; reporting it here too would double every miss.
SPECIALISED_FIELDS = frozenset({"Review", "Security docs"})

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
    stripped = text.strip().lstrip(DRESSING).strip()
    if not stripped:
        return False
    if PLACEHOLDER_RE.search(stripped):
        return False
    return not NA_RE.match(stripped)


def placeholder_note(text: str) -> str:
    """What the check took for an unfilled placeholder in `text`, or `` when it found none."""
    match = PLACEHOLDER_RE.search(text)
    if match is None:
        return ""
    shown = " ".join(match.group(0).split())
    if len(shown) > 60:
        shown = shown[:57] + "..."
    return (
        f" The text `{shown}` reads as an unfilled template placeholder; fill it in, or reword it "
        f"(a comparison operator is written in words, or with spaces around it)."
    )


def field_is_light_gate_na(text: str) -> bool:
    match = LIGHT_GATE_RE.match(text.strip())
    if not match:
        return False
    reason = match["reason"].strip().strip(DRESSING).strip()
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
    """One failure per pair of entries whose slots share any sub-agent id, naming every shared id."""
    seen = [(label, sub_agent_ids(slot)) for label, slot in slots]
    failures = []
    for i, (first, first_ids) in enumerate(seen):
        for second, second_ids in seen[i + 1 :]:
            shared = sorted(first_ids & second_ids)
            if shared:
                failures.append(
                    f"Review: {first} and {second} name the same sub-agent ({', '.join(shared)}) as performer; "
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


def self_review_clauses(text: str) -> dict[str, str]:
    """The labelled clauses of a Self-review entry by label. The first occurrence of each label counts;
    a clause runs to the next label or to a `not triggered:` marker."""
    matches = list(SELF_REVIEW_LABEL_RE.finditer(text))
    clauses: dict[str, str] = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        index = next(n for n in range(len(SELF_REVIEW_LABELS)) if match.group(f"l{n}"))
        raw = text[match.end() : end]
        cut = NOT_TRIGGERED_RE.search(raw)
        if cut:
            raw = raw[: cut.start()]
        clauses.setdefault(SELF_REVIEW_LABELS[index][0], raw.strip(" \t\n;.-\u2013\u2014" + DRESSING))
    return clauses


def self_review_shape_failures(text: str) -> list[str]:
    """What is wrong with a Self-review entry's clause shape: a missing label, an empty clause, or
    an `n/a` with no reason."""
    clauses = self_review_clauses(text)
    problems: list[str] = []
    for label, _ in SELF_REVIEW_LABELS:
        if label not in clauses:
            problems.append(f"`{label}:` is missing")
        elif not clauses[label]:
            problems.append(f"`{label}:` is empty")
        elif BARE_NA_RE.match(clauses[label]):
            problems.append(f"`{label}:` is a bare n/a with no reason")
    return problems


def self_review_context_failures(text: str, tier_models: dict[str, set[str]] | None = None) -> list[str]:
    """One message when the Self-review performer slot records both `builder's own` and a clean-context tag, negated or not."""
    slot = performer_slot(text, tier_models)
    if BUILDERS_OWN_RE.search(slot) and CLEAN_CONTEXT_RE.search(slot):
        return [
            "Review: Self-review records both a builder's own review and a clean-context one; record exactly one "
            f"(from {SELF_REVIEW_CONTEXT_REQUIRED_FROM.isoformat()}; .forge/process-and-evidence.md, \"Evidence: where each record lives\"; SDLC-098)."
        ]
    return []


def review_entries(body: str) -> tuple[str, str, str] | None:
    """The Standards, Spec and Self-review entries of the body's LAST line-starting `Review:` field,
    or None when it has no complete field. Shared by `check()` and the cross-PR mode so both read a
    body the same way."""
    starts = list(REVIEW_LINE_START_RE.finditer(body))
    if not starts:
        return None
    match = REVIEW_FIELD_RE.search(body[starts[-1].start() :])
    if not match:
        return None
    return match["standards"], match["spec"], _strip_trailing_trailer_block(match["selfreview"])


def sub_agent_ids(slot: str) -> set[str]:
    """Every sub-agent id a performer slot names, lower-cased (a slot may name more than one)."""
    return {match[1].lower().rstrip("_") for match in SUB_AGENT_ID_RE.finditer(slot)}


def cited_reviewer_ids(text: str) -> set[str]:
    """Every id cited anywhere in `text` as a superseded sub-agent that actually reviewed and
    found something, in either CITED_REVIEWER_ID_RE's active shape or
    CITED_REVIEWER_ID_PASSIVE_RE's passive shape, lower-cased. Distinct from sub_agent_ids: this
    reads whole review-entry prose, not just a performer slot, because a superseded reviewer's id
    can appear only there (e.g. "a Standards sub-agent (<id>) flagged a stale example")."""
    ids = {match[1].lower().rstrip("_") for match in CITED_REVIEWER_ID_RE.finditer(text)}
    ids |= {match[1].lower().rstrip("_") for match in CITED_REVIEWER_ID_PASSIVE_RE.finditer(text)}
    return ids


def axis_ids(body: str) -> set[str]:
    """The sub-agent ids in the body's Standards and Spec performer slots; Self-review is left out.
    A body with no parseable `Review:` field names none, because `check()` owns the field's shape."""
    entries = review_entries(body)
    if entries is None:
        return set()
    return sub_agent_ids(performer_slot(entries[0])) | sub_agent_ids(performer_slot(entries[1]))


def lane_original(body: str) -> int | None:
    """The merged PR a `Lane: small-fix of #<n>` line (HTML comments stripped) says this PR fixes, or None."""
    match = LANE_LINE_RE.search(_strip_comments(body))
    return int(match["n"]) if match else None


def is_resumed(entry: str) -> bool:
    """True when `resumed` is one of the comma or dash fields of the entry's leading record, where a context tag sits."""
    head = SLOT_END_RE.split(entry, maxsplit=1)[0]
    return any(RESUMED_RE.fullmatch(part.strip()) for field in SLOT_DASH_RE.split(head)[:5] for part in field.split(","))


def axis_slots(body: str) -> dict[str, str]:
    """Each axis's performer slot, with `resumed` appended when the entry carries that tag."""
    entries = review_entries(body)
    if entries is None:
        return {}
    return {
        axis: performer_slot(entry) + (" resumed" if is_resumed(entry) else "")
        for axis, entry in zip(("Standards", "Spec"), entries)
    }


def lane_chain(body: str, earlier: dict[int, str]) -> list[int]:
    """The other closed PRs in `earlier` that name the same original as this lane PR, by number."""
    original = lane_original(body)
    return [] if original is None else sorted(
        n for n, text in earlier.items() if not text.startswith(UNMERGED_MARK) and lane_original(text) == original
    )


def lane_round_is_fresh(chain: list[int]) -> bool:
    """True when this lane PR is every LANE_FRESH_EVERY-th in its chain, so its reviewers are fresh."""
    return (len(chain) + 1) % LANE_FRESH_EVERY == 0


def lane_resumable_ids(body: str, earlier: dict[int, str]) -> dict[str, set[str]]:
    """Per axis, the sub-agent ids that performed it on the original PR or an earlier lane PR in this chain."""
    original = lane_original(body)
    sources = [earlier[n] for n in ([original] if original in earlier else []) + lane_chain(body, earlier)]
    ids: dict[str, set[str]] = {"Standards": set(), "Spec": set()}
    for text in sources:
        for axis, slot in axis_slots(text).items():
            ids[axis] |= sub_agent_ids(slot)
    return ids


def _exempt_ids(body: str, earlier: dict[int, str], number: int) -> set[str]:
    """Ids a lane PR may share with earlier PR `number`: it is the original or in the chain, the id is recorded
    `resumed` on an axis, performed that same axis there, and this is not a fresh round."""
    chain = lane_chain(body, earlier)
    if lane_round_is_fresh(chain) or (number != lane_original(body) and number not in chain):
        return set()
    theirs = axis_slots(earlier[number])
    return {
        ident
        for axis, slot in axis_slots(body).items()
        if RESUMED_RE.search(slot)
        for ident in sub_agent_ids(slot) & sub_agent_ids(theirs.get(axis, ""))
    }


def reused_performer_failures(body: str, earlier: dict[int, str]) -> list[str]:
    """One failure per earlier PR whose Standards or Spec sub-agent ids intersect this body's: a
    sub-agent that has reviewed another PR is not clean-context for this one. A lane PR's `resumed`
    ids are exempt where they performed the same axis on its original or an earlier PR in its chain."""
    mine = axis_ids(body)
    failures = []
    for number in sorted(earlier):
        shared = sorted((mine - _exempt_ids(body, earlier, number)) & axis_ids(earlier[number]))
        if shared:
            failures.append(
                f"Review: {', '.join(shared)} named a Standards or Spec performer on PR #{number} too; "
                f"a clean-context sub-agent is started for one PR alone and never reused across PRs "
                f"(SDLC-098; .forge/review-gate.md, \"A clean-context review needs a sub-agent that really ran\")."
            )
    return failures


def is_donation_review(body: str) -> bool:
    """True when the body's last line-starting `Review:` line (HTML comments stripped) is `Review: donation; <reason>`."""
    lines = _REVIEW_LINE_RE.findall(_strip_comments(body))
    return bool(lines) and DONATION_REVIEW_RE.match(lines[-1]) is not None


def donation_failures(paths: list[str], role: str | None, head_ref: str | None, donated: list[str] | None) -> list[str]:
    """One failure per unmet condition of the donation shape; a donation is judged on shape, never file contents."""
    failures = []
    if role != "companion":
        failures.append(f"Review: a donation line is accepted only in the companion role, not {role or 'an unknown role'} ({DONATION_RULE}).")
    if not head_ref or not head_ref.startswith(DONATION_BRANCH_PREFIX):
        failures.append(f"Review: a donation line needs a same-repo head branch starting `{DONATION_BRANCH_PREFIX}`, not {head_ref or 'none'!r} ({DONATION_RULE}).")
    if donated is None:
        failures.append(f"Review: the primary's donated-files list could not be read, so no file can be shown to be donated ({DONATION_RULE}).")
    elif not paths:
        failures.append(f"Review: a donation line needs at least one changed file, and the file list is empty ({DONATION_RULE}).")
    else:
        failures.extend(
            f"Review: {path} is not on the primary's donated-files list, so this is not a donation ({DONATION_RULE})."
            for path in paths
            if path not in donated
        )
    return failures


def identity_failure(label: str, text: str, lane_resumed: bool, today: date, tier_models: dict[str, set[str]] | None) -> str:
    """The failure for a clean-context entry that names no performer, or an empty string when it names one or is not yet due."""
    if today < CLEAN_CONTEXT_IDENTITY_REQUIRED_FROM or lane_resumed or sub_agent_ids(performer_slot(text, tier_models)):
        return ""
    return (
        f"Review: {label} names a clean context but not its performer as `sub-agent <id> of <session>` "
        f"in the performer slot (from {CLEAN_CONTEXT_IDENTITY_REQUIRED_FROM.isoformat()}; "
        f".forge/review-gate.md, \"A clean-context review needs a sub-agent that really ran\"; SDLC-098)."
    )


def check(
    body: str,
    paths: list[str],
    tier_models: dict[str, set[str]] | None = None,
    today: date | None = None,
    *,
    role: str | None = None,
    head_ref: str | None = None,
    donated: list[str] | None = None,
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
    if is_donation_review(body):
        return donation_failures(paths, role, head_ref, donated)
    entries = review_entries(body)
    if entries is None:
        return [
            "Review: field missing, or missing one of its Standards:/Spec:/Self-review: "
            "entries (the PR template's `Review:` line has all three)."
        ]
    standards, spec, selfreview = entries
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
        failures.append(
            "Review: Self-review entry is missing or a placeholder (self-review is never exempt)."
            + placeholder_note(selfreview)
        )

    for label, text in (("Standards", standards), ("Spec", spec)):
        if BUILDERS_OWN_RE.search(text):
            failures.append(
                f"Review: {label} was the builder's own review; the full gate needs a "
                f"clean-context sub-agent for it (.forge/review-gate.md, \"A clean-context "
                f"review needs a sub-agent that really ran\")."
            )
            continue
        if field_is_real(text):
            slot_names_sub_agent = bool(sub_agent_ids(performer_slot(text, tier_models)))
            if not slot_names_sub_agent and denies_clean_context(text):
                failures.append(
                    f"Review: {label} denies a clean-context review (a negation sits before "
                    f'"clean context"/"clean sub-agent" in the same clause); an axis that admits '
                    f"no clean-context review ran doesn't clear the full gate "
                    f'(.forge/review-gate.md, "A clean-context review needs a sub-agent that really ran").'
                )
                continue
            awaiting = AWAITING_RE.search(text) and not slot_names_sub_agent
            resumed = is_resumed(text)
            if awaiting or not (CLEAN_CONTEXT_RE.search(text.strip()) or (resumed and lane_original(body) is not None)):
                failures.append(
                    f"Review: {label} doesn't record a clean-context review that has run (record the "
                    f"reviewer's performer, tier and `clean-context` once it has); an axis still awaiting "
                    f"its review, or reviewed only in chat, doesn't clear the full gate "
                    f"(.forge/review-gate.md, \"A builder with no sub-agent tool asks its parent for the review\"). "
                    f"`resumed` clears it only on a PR whose `Lane:` field names the merged change it fixes (SDLC-125)."
                )
            elif failure := identity_failure(label, text, resumed and lane_original(body) is not None, today, tier_models):
                failures.append(failure)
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
            f"this axis." + placeholder_note(text)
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
        if today >= SELF_REVIEW_CONTEXT_REQUIRED_FROM:
            failures.extend(self_review_context_failures(selfreview, tier_models))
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
    boundary = _field_boundary(fields)
    failures: list[str] = []
    for label, placeholder in fields:
        if label in SPECIALISED_FIELDS:
            continue
        value = _field_value(text, label, boundary)
        if value is None and label in OPTIONAL_FIELDS:
            continue
        if value is None:
            failures.append(f"PR body: `{label}:` field missing (the PR template has it; SDLC-041).")
        elif _is_unfilled(value, placeholder):
            failures.append(f"PR body: `{label}:` field is empty or still the template's placeholder.")
    return failures


def field_value(body: str, label: str, fields: list[tuple[str, str]]) -> str | None:
    """The body's `label:` field value (comments removed, up to the next template field), or None when it has no such line."""
    return _field_value(_strip_comments(body), label, _field_boundary(fields))


def _field_boundary(fields: list[tuple[str, str]]) -> re.Pattern[str]:
    labels = [label for label, _ in fields]
    return re.compile(
        r"^[ \t]*(?:" + "|".join(re.escape(label) for label in labels) + r")[ \t]*:", re.IGNORECASE | re.MULTILINE
    )


def _field_value(text: str, label: str, boundary: re.Pattern[str]) -> str | None:
    """The body's first line-starting `label:` value, up to the next template field, or None when there is no such line."""
    start = re.search(r"^[ \t]*" + re.escape(label) + r"[ \t]*:", text, re.IGNORECASE | re.MULTILINE)
    if not start:
        return None
    following = boundary.search(text, start.end())
    return text[start.end() : following.start() if following else len(text)].strip()


def _is_unfilled(value: str | None, placeholder: str) -> bool:
    """Missing, blank, the template's placeholder once `<...>` spans are removed, or still holding one of its `<...>` spans.

    `not value` is true for both `None` and `""`, so a caller never needs its own `value is None` check first.
    """
    template_spans = set(PLACEHOLDER_RE.findall(placeholder))
    return not value or _scaffold(value) == _scaffold(placeholder) or any(span in value for span in template_spans)


is_unfilled = _is_unfilled  # the draft script grades its own fields by the same rule


def load_coverage_modules(scripts_dir: Path) -> dict[str, str]:
    """Repo-relative path -> baseline key, for every module the coverage-baseline file lists.

    No baseline file gives {}. A baseline that exists but cannot be read, or a MODULE_ROOT outside the
    repo, raises ValueError (fail closed). `scripts_dir` holds `check_coverage_baseline.py` and its baseline,
    which the pre-merge wrapper fetches from `main` beside this script.
    """
    checker = scripts_dir / "check_coverage_baseline.py"
    if not checker.is_file():
        if (scripts_dir / "coverage_baseline.json").is_file():
            raise ValueError("coverage_baseline.json is present but check_coverage_baseline.py is not")
        return {}
    try:
        spec = importlib.util.spec_from_file_location("check_coverage_baseline_of_main", checker)
        if spec is None or spec.loader is None:
            raise ImportError("check_coverage_baseline.py is missing")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        prefix = Path(module.MODULE_ROOT).resolve().relative_to(Path(module.__file__).resolve().parent.parent)
        if not Path(module.BASELINE).is_file():
            return {}
        keys = json.loads(Path(module.BASELINE).read_text(encoding="utf-8"))["modules"]
        if not isinstance(keys, dict):
            raise TypeError("`modules` is not an object")
    except (OSError, ImportError, SyntaxError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"the coverage baseline cannot be read ({exc})") from exc
    return {(prefix / key).as_posix(): key for key in keys}


def _plain(value: str) -> str:
    """The value with markdown dressing trimmed from its ends only: dressing characters inside a module name are the name."""
    return value.strip().strip(DRESSING).strip()


def governed_field_failures(
    body: str, fields: list[tuple[str, str]], paths: list[str], coverage_modules: dict[str, str], today: date
) -> list[str]:
    """`Process:` and `Tests:` entries that do not account for the governed files the PR changes.

    Grades only a field the template check found filled, so a missing or placeholder field is reported once.
    Form only: whether a `none` or a coverage figure is true stays a review judgement. Off before
    GOVERNED_FIELDS_REQUIRED_FROM.
    """
    if today < GOVERNED_FIELDS_REQUIRED_FROM:
        return []
    text = _strip_comments(body)
    boundary = _field_boundary(fields)
    placeholders = dict(fields)
    values: dict[str, str] = {}
    for label in ("Process", "Tests"):
        value = _field_value(text, label, boundary) if label in placeholders else None
        if value is not None and not _is_unfilled(value, placeholders[label]):
            values[label] = value
    failures: list[str] = []
    process = values.get("Process")
    governed = next((path for path in paths if any(p.search(path) for p in PROCESS_GOVERNED_PATTERNS)), None)
    if process is not None and governed and not (SDLC_ID_RE.search(process) or re.match(r"none\b", _plain(process), re.IGNORECASE)):
        failures.append(
            f"PR body: `Process:` must name the `SDLC-` statement(s) this change traces to, or `none` when it introduces no "
            f"policy, because the PR changes {governed} (.forge/process-and-evidence.md, \"Process changes follow the lifecycle doc\")."
        )
    tests = values.get("Tests")
    if tests is not None:
        for path in paths:
            key = coverage_modules.get(path)
            if key is None:
                continue
            name = "|".join(re.escape(n) for n in dict.fromkeys((key, path)))
            entry = re.compile(
                r"(?<![\w./-])(?:" + name + r")[\s:`*_]{0,8}baseline\s+" + COVERAGE_NUMBER + r"\s*(?:\u2192|->)\s*branch\s+(?:"
                + COVERAGE_NUMBER + r"|removed)",
                re.IGNORECASE,
            )
            if not entry.search(tests):
                failures.append(
                    f"PR body: `Tests:` has no `{key}: baseline <pct> \u2192 branch <pct>` entry for {path}, a module in the "
                    f"coverage baseline this PR changes (implement-with-merge step 2; SDLC-100)."
                )
    return failures


def guard_rules_targets(paths: list[str]) -> list[str]:
    """Guard scripts among `paths`: the filter `guard_rules.py`'s own `default_targets` applies."""
    targets = []
    for path in paths:
        p = Path(path)
        if path.endswith(".py") and str(p.parent) in GUARD_SCRIPT_DIRS and not p.name.startswith("test_"):
            targets.append(path)
    return targets


def guard_rules_evidence_failures(body: str, fields: list[tuple[str, str]], paths: list[str], scripts_dir: Path) -> list[str]:
    """`Evidence:` must carry `guard_rules.py`'s own one-line summary when the PR changes a guard script.

    Feature-detected on `guard_rules.py` sitting beside this checker: the helper is root-only in
    TheForgeStaging today and ships to no consuming project, so this stays a no-op everywhere else
    (`.forge/review-gate.md`, "A guard-script change runs guard_rules.py before merge").
    Grades only a field the template check found filled, as `governed_field_failures` does.
    """
    if not (scripts_dir / "guard_rules.py").is_file():
        return []
    targets = guard_rules_targets(paths)
    if not targets:
        return []
    placeholders = dict(fields)
    if "Evidence" not in placeholders:
        return []
    text = _strip_comments(body)
    value = _field_value(text, "Evidence", _field_boundary(fields))
    if _is_unfilled(value, placeholders["Evidence"]) or not GUARD_RULES_SUMMARY_RE.search(value):
        changed = ", ".join(targets)
        return [
            f"PR body: `Evidence:` has no `guard_rules.py` summary line (\"guard-rules @ <sha> (base <sha>): ...\") "
            f"for the changed guard script(s) {changed}; run `python3 scripts/guard_rules.py` and paste its last "
            f"line (.forge/review-gate.md, \"A guard-script change runs guard_rules.py before merge\")."
        ]
    return []


def rule_list_entries(evidence: str) -> list[str] | None:
    """The entry lines of `Evidence:`'s `Rule list (before fix):` block (the lines after the header, up to the
    first blank line, markdown bullets removed), or None when there is no header."""
    header = RULE_LIST_HEADER_RE.search(evidence)
    if header is None:
        return None
    entries: list[str] = []
    for index, line in enumerate(evidence[header.end() :].split("\n")):
        if not line.strip():
            if index == 0:
                continue
            break
        entries.append(re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip())
    return entries


def rule_list_failures(body: str, fields: list[tuple[str, str]], selfreview: str | None, today: date) -> list[str]:
    """A PR claiming guards in its Self-review `1 guards:` clause needs a well-formed `Rule list (before fix):` on `Evidence:`.

    Shape only: that the list was written before the fix, and is complete, stays a review judgement
    (.forge/review-gate.md, "A mechanical check backs up the gate choice"). Grades only a filled Evidence
    field and a Self-review entry whose `1 guards:` clause exists, as the other field checks do.
    """
    if today < RULE_LIST_REQUIRED_FROM or selfreview is None or not field_is_real(selfreview):
        return []
    guards = self_review_clauses(selfreview).get("1 guards")
    if not guards or re.match(r"\W*n/?a\b", guards, re.IGNORECASE):
        return []
    placeholders = dict(fields)
    if "Evidence" not in placeholders:
        return []
    value = _field_value(_strip_comments(body), "Evidence", _field_boundary(fields))
    if _is_unfilled(value, placeholders["Evidence"]):
        return []
    entries = rule_list_entries(str(value))
    rule = "(tdd skill, \"Guard-removal verification\"; .forge/review-gate.md, \"A mechanical check backs up the gate choice\")"
    if not entries:
        return [
            "PR body: the Self-review `1 guards:` clause names a guard, but `Evidence:` has no `Rule list (before fix):` block "
            f"with at least one entry, one line per rule as `<file> <rule> \u2192 red: <test id>`, ended by a blank line {rule}."
        ]
    bad = [e for e in entries if not (m := RULE_ENTRY_RED_RE.search(e)) or m["test"].lower() in RULE_ENTRY_PLACEHOLDER_IDS]
    if bad:
        return [
            f"PR body: `Evidence:`'s `Rule list (before fix):` has {len(bad)} of {len(entries)} entries without "
            f"`\u2192 red: <test id>` (first: {_short_entry(bad[0])}); a rule that never went red is not on the list {rule}."
        ]
    return []


def sample_floor(entries: list[str]) -> int:
    """The fewest rules a sampling Standards reviewer re-neuters for a rule list of `entries`."""
    must = sum(1 for entry in entries if SAMPLE_MUST_RE.search(entry))
    rest = len(entries) - must
    return must + (rest if rest <= SAMPLE_ALL_UP_TO else SAMPLE_MIN)


def checked_rule_failures(listed: list[str], named: list[str]) -> list[str]:
    """Why the `checked:` items of a sampled Standards entry do not name rules of the builder's `Rule list`.

    An item names an entry when it appears, as whole words and without regard to case, in the entry's rule text
    (the part before its `\u2192`). Each item must name exactly one entry, no two items may name the same entry,
    and every `SAMPLE_MUST_RE` entry must be named, so a sample cannot be padded with duplicates or invented
    rules or skip the entries a reviewer must re-neuter.
    """
    texts = [re.split(r"\u2192|->", entry)[0] for entry in listed]
    failures: list[str] = []
    hit: dict[int, str] = {}
    for item in named:
        word = item.strip().strip("`*_ ").lower()
        pattern = re.compile(r"(?<!\w)" + re.escape(word) + r"(?!\w)")
        found = [i for i, text in enumerate(texts) if pattern.search(text.lower())]
        if len(found) != 1:
            kind = "names no entry of" if not found else "names more than one entry of"
            failures.append(f"Review: the Standards entry's `checked:` item {_short_entry(item.strip())} {kind} `Rule list (before fix):`.")
        elif found[0] in hit:
            failures.append(f"Review: the Standards entry's `checked:` names the rule {_short_entry(listed[found[0]])} twice.")
        else:
            hit[found[0]] = word
    for i, entry in enumerate(listed):
        if SAMPLE_MUST_RE.search(entry) and i not in hit:
            failures.append(f"Review: the Standards entry's `checked:` leaves out {_short_entry(entry)}, a `manual` or `(added after fix)` rule it must re-neuter.")
    return failures


def guard_result_failures(body: str, fields: list[tuple[str, str]], today: date) -> list[str]:
    """A PR claiming guards needs the Standards entry to record `guards: <n> neutered, <r> red; green: ...`.

    Without a `checked: <rule> | ...;` sub-clause `n` must cover the whole rule list (a full re-neuter); with
    one, its items must number `n`, `n` must reach `sample_floor` of the list, and the items must name distinct
    entries of the list including every `manual` or `(added after fix)` one (`checked_rule_failures`).
    Shape only: that each rule was really neutered alone, that the sample was the reviewer's own pick and that
    a failed sample was followed by a full re-run stay the Standards reviewer's work and the merger's. Grades only a
    real Standards entry (the light gate's `n/a` is exempt) of a PR that claims a guard, through a rule list
    or a Self-review `1 guards:` clause, exactly as `rule_list_failures` reads a claim.
    """
    entries = review_entries(body)
    if today < GUARD_RESULT_REQUIRED_FROM or entries is None or not field_is_real(entries[0]):
        return []
    evidence = _field_value(_strip_comments(body), "Evidence", _field_boundary(fields))
    listed = rule_list_entries(str(evidence))
    if listed is None and not rule_list_failures(body, fields, entries[2], today):
        return []
    rule = "(.forge/review-gate.md, \"A mechanical check backs up the gate choice\")"
    match = GUARD_RESULT_RE.search(entries[0])
    if match is None:
        return [
            "Review: the Standards entry has no `guards: <n> neutered, <r> red; green: <none, or each rule as "
            f"\"<file> <rule> \u2014 equivalent: <inputs checked>\">` clause, though the PR claims a guard {rule}."
        ]
    total, red = int(match["n"]), int(match["r"])
    green = match["green"].strip(" *").lower()
    whys = green.split(GREEN_EQUIVALENT)[1:]
    failures: list[str] = []
    if match["checked"] is None:
        if listed is not None and total < len(listed):
            failures.append(f"Review: the Standards entry says {total} neutered but `Rule list (before fix):` lists {len(listed)} {rule}.")
    else:
        named = [item for item in match["checked"].split("|") if item.strip()]
        if len(named) != total:
            failures.append(f"Review: the Standards entry says {total} neutered but its `checked:` names {len(named)} rules {rule}.")
        if listed is not None and total < sample_floor(listed):
            failures.append(f"Review: the Standards entry sampled {total} of the {len(listed)} listed rules; the floor is {sample_floor(listed)} {rule}.")
        if listed is not None:
            failures.extend(checked_rule_failures(listed, named))
    if not whys and not green.startswith("none"):
        failures.append(f"Review: the Standards entry's `green:` is neither `none` nor a list of rules with `equivalent: <inputs checked>` {rule}.")
    if not all(why.split(";")[0].strip() for why in whys):
        failures.append(f"Review: a green rule in the Standards entry has an `equivalent:` naming no inputs checked {rule}.")
    if red != total - len(whys):
        failures.append(f"Review: the Standards entry says {red} red of {total} neutered with {len(whys)} green; a rule not red must be listed green {rule}.")
    return failures


def security_docs_failures(
    body: str,
    fields: list[tuple[str, str]],
    paths: list[str],
    matched: set[str] | None,
    models: dict[str, set[str]] | None,
    today: date,
) -> list[str]:
    """The `Security docs:` field must say how the PR dealt with the threat-model rows it matches.

    Shape and bookkeeping only: that a `still true` clause is true stays the Spec axis's judgement.
    `matched` is None when the matching could not be made; the row rules are then skipped.
    """
    placeholders = dict(fields)
    if today < SECURITY_DOCS_REQUIRED_FROM or "Security docs" not in placeholders:
        return []
    rule = "(.agents/skills/security-docs/SKILL.md, \"Mode: delta\"; .forge/review-gate.md, \"A mechanical check backs up the gate choice\")"
    value = _field_value(_strip_comments(body), "Security docs", _field_boundary(fields))
    if _is_unfilled(value, placeholders["Security docs"]):
        return [f"PR body: `Security docs:` field is missing or still the template's placeholder {rule}."]
    plain = _plain(str(value)).lower()
    shape = next((name for name in SECURITY_DOCS_SHAPES if plain.startswith(name)), None)
    if shape is None:
        return [f"PR body: `Security docs:` must open with one of {', '.join(SECURITY_DOCS_SHAPES)} {rule}."]
    failures: list[str] = []
    if any(path.startswith(SECURITY_DOCS_PREFIX) for path in paths) and shape not in SECURITY_DOCS_EDIT_SHAPES:
        failures.append(f"PR body: `Security docs:` is `{shape}` but the PR changes a file under {SECURITY_DOCS_PREFIX}; it must be delta, citation correction, design-exit or fold {rule}.")
    named = set(THREAT_ROW_ID_RE.findall(str(value)))
    if matched and shape == "none matched":
        failures.append(f"PR body: `Security docs:` says none matched, but the change matches threat-model rows {', '.join(sorted(matched))} {rule}.")
    elif matched and shape != "fold" and not matched <= named:
        failures.append(f"PR body: `Security docs:` does not name matched threat-model rows {', '.join(sorted(matched - named))} {rule}.")
    if shape in ("delta", "fold"):
        performer = " \u2014 ".join(re.split(r"\s[\u2014\u2013-]\s", str(value))[1:])
        slot = performer_slot(performer, models)
        if "design" not in [m.group(1).lower() for m in TIER_RE.finditer(slot)]:
            failures.append(f"PR body: `Security docs:` {shape} must name a design-tier sub-agent as performer {rule}.")
        else:
            tier_problem = tier_failure("Security docs", performer, models)
            failures += [tier_problem] if tier_problem else []
        if not sub_agent_ids(slot):
            failures.append(f"PR body: `Security docs:` {shape} must name its performer as `sub-agent <id> of ...`, with the id the harness reported, never this thread or the owner {rule}.")
        entries = review_entries(body)
        for other in entries or ():
            failures += shared_performer_failures([("Security docs", slot), ("a Review entry", performer_slot(other, models))])
    return failures


def matched_threat_rows(paths: list[str], model_path: Path, rows_path: Path | None, diff: str = "") -> set[str] | None:
    """Row IDs the change matches: the pre-merge wrapper's file when given, else a match by changed path and, with `diff`, changed identifier; None when no model can be read."""
    if rows_path is not None:
        return {line.strip() for line in rows_path.read_text(encoding="utf-8").splitlines() if line.strip()}
    if not model_path.is_file():
        return None
    return threat_model_match.match_rows(threat_model_match.parse_rows(model_path.read_text(encoding="utf-8")), paths, diff)


def _short_entry(entry: str, limit: int = 60) -> str:
    return repr(entry if len(entry) <= limit else entry[: limit - 1] + "\u2026")


def repo_role(values_root: Path) -> str:
    """This repo's role (`single`, `primary` or `companion`), read from `forge-values.yml` under `values_root`.

    No values file is the single role. A values file that cannot be read fails closed, so a project that
    shipped without the reader never grades as single by accident."""
    if not (values_root / "forge-values.yml").is_file():
        return "single"
    if forge_values is None:
        raise ValueError("forge-values.yml is present but scripts/forge_values.py could not be imported")
    return forge_values.role(values_root)


def policy_failures(body: str, role: str) -> list[str]:
    """The primary and companion roles require a `Policy: owner/name@<sha>` line; the single role needs none."""
    if role == "single":
        return []
    if forge_values is None:
        return [f"PR body: the `Policy:` reference cannot be checked in the {role} role: scripts/forge_values.py could not be imported."]
    reasons = []
    for match in POLICY_RE.finditer(_strip_comments(body)):
        problem = forge_values.repo_ref_problem(match.group("repo"))
        if problem is None:
            return []
        reasons.append(f"{match.group('repo')!r} {problem}")
    detail = f" ({'; '.join(reasons)})" if reasons else ""
    return [
        f"PR body: `Policy:` must read `Policy: <owner>/<name>@<sha>`, the primary repo commit this PR was "
        f"reviewed under, in the {role} role (SDLC-124){detail}."
    ]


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


USAGE = (
    "usage: check_review_gate.py BODY_FILE FILES_FILE [TODAY] [--model-tiers FILE] [--pr-template FILE] "
    "[--values-root DIR] [--head-ref REF] [--donated-list FILE] [--threat-model FILE] [--matched-rows FILE] [--diff FILE]\n"
    "       check_review_gate.py --cross-pr BODY_FILE EARLIER_DIR"
)


def read_earlier(earlier_dir: Path) -> dict[int, str]:
    """The `<pr number>.body` files in `earlier_dir`, by number. Raises OSError, and ValueError on a badly named file."""
    earlier: dict[int, str] = {}
    for path in sorted(earlier_dir.iterdir()):
        if path.suffix != ".body":
            continue
        if not path.stem.isdecimal():
            raise ValueError(f"earlier-PR file name must be <pr number>.body: {path.name!r}")
        earlier[int(path.stem)] = path.read_text(encoding="utf-8", errors="replace")
    return earlier


def cross_pr_main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(USAGE, file=sys.stderr)
        return 2
    body_path, earlier_dir = Path(argv[0]), Path(argv[1])
    try:
        body = body_path.read_text(encoding="utf-8", errors="replace")
        earlier = read_earlier(earlier_dir)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"cross-PR check could not read its input ({exc}); failing closed.", file=sys.stderr)
        return 1
    failures = reused_performer_failures(body, earlier)
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if failures else 0


def read_diff_file(path: Path | None) -> str | None:
    """The `--diff` file's text ("" when none was given); None, after saying so, when it cannot be read."""
    if path is None:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"could not read the diff file ({exc}); failing closed.", file=sys.stderr)
    return None


def take_threat_options(argv: list[str]) -> tuple[list[str], Path, Path | None, Path | None] | None:
    """`argv` without `--threat-model FILE`, `--matched-rows FILE` and `--diff FILE`, and those three paths (the model defaults to the repo's own).

    Returns None when an option has no value."""
    rest: list[str] = []
    taken: dict[str, Path] = {"--threat-model": DEFAULT_THREAT_MODEL}
    args = iter(argv)
    for arg in args:
        if arg not in ("--threat-model", "--matched-rows", "--diff"):
            rest.append(arg)
        elif (value := next(args, None)) is None:
            return None
        else:
            taken[arg] = Path(value)
    return rest, taken["--threat-model"], taken.get("--matched-rows"), taken.get("--diff")


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--cross-pr":
        return cross_pr_main(argv[1:])
    positional: list[str] = []
    tiers_path: Path | None = None
    template_path = DEFAULT_PR_TEMPLATE
    values_root = Path(__file__).resolve().parent.parent
    head_ref: str | None = None
    donated_list: Path | None = None
    if (taken := take_threat_options(argv)) is None:
        print(USAGE, file=sys.stderr)
        return 2
    argv, threat_model_path, matched_rows_path, diff_path = taken
    args = iter(argv)
    for arg in args:
        if arg in ("--model-tiers", "--pr-template", "--values-root", "--head-ref", "--donated-list"):
            value = next(args, None)
            if value is None:
                print(USAGE, file=sys.stderr)
                return 2
            if arg == "--model-tiers":
                tiers_path = Path(value)
            elif arg == "--values-root":
                values_root = Path(value)
            elif arg == "--head-ref":
                head_ref = value
            elif arg == "--donated-list":
                donated_list = Path(value)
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
    if (diff_text := read_diff_file(diff_path)) is None:
        return 1

    failures: list[str] = []
    models: dict[str, set[str]] | None = None
    try:
        role = repo_role(values_root)
    except (OSError, ValueError) as exc:
        role = None
        failures.append(f"PR body: could not read this repo's role from forge-values.yml ({exc}); the Policy: check needs it.")
    if tiers_path is None and role == "companion":
        # A companion holds no `.forge/`, so its gate grades against the primary's tiers file.
        try:
            tiers_path = forge_values.primary_root(values_root) / ".forge" / "model-tiers.md"
        except (OSError, ValueError) as exc:
            failures.append(f"Review: could not find the primary repo's model-tiers file for this companion ({exc}).")
    if tiers_path is not None:
        try:
            models = load_tier_models(tiers_path)
        except (OSError, ValueError) as exc:
            failures.append(load_failure(exc))
            models = {}
    try:
        fields = load_pr_template_fields(template_path)
    except (OSError, ValueError) as exc:
        failures.append(template_load_failure(exc))
    else:
        failures += template_field_failures(body, fields)
        on = today or _today()
        try:
            coverage_modules = load_coverage_modules(Path(__file__).resolve().parent) if on >= GOVERNED_FIELDS_REQUIRED_FROM else {}
        except ValueError as exc:
            failures.append(f"PR body: could not check the `Tests:` field against the coverage baseline: {exc}.")
            coverage_modules = {}
        failures += governed_field_failures(body, fields, paths, coverage_modules, on)
        failures += guard_rules_evidence_failures(body, fields, paths, Path(__file__).resolve().parent)
        entries = review_entries(body)
        failures += rule_list_failures(body, fields, entries[2] if entries else None, on)
        failures += guard_result_failures(body, fields, on)
        if threat_model_match is not None:
            failures += security_docs_failures(body, fields, paths, matched_threat_rows(paths, threat_model_path, matched_rows_path, diff_text), models, on)
    if role is not None:
        failures += policy_failures(body, role)
    donated: list[str] | None = None
    if role == "companion" and is_donation_review(body):
        try:
            if donated_list is None:
                donated_list = forge_values.primary_root(values_root) / forge_values.DONATED_FILE
            donated = forge_values.parse_donated(donated_list.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            failures.append(f"Review: could not read the primary's donated-files list ({exc}) ({DONATION_RULE}).")
    failures += check(body, paths, models, today, role=role, head_ref=head_ref, donated=donated)
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
