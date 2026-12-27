#!/usr/bin/env python3
"""Check that TheForge's own shipped template/ files keep their dependency pins
(.forge/code-shape-rules.md, "Pinned dependencies").

template/scripts/check_pins.py ships one check until a consuming project's stage 0
adds the rest, and the render check (scripts/check-render.sh) only runs a
render's own pre-commit hooks -- so neither one checks that the devcontainer
image or workflow actions this repository ships to every consumer stay
pinned. This script is the one guard that does, scanning the template's own
source files directly rather than a render.

It also checks this repository's own development requirements
(requirements-dev.in / requirements-dev.txt): every line is an exact `==` pin,
copier is among them, and the compiled file locks the transitive dependencies.

Usage: check_template_pins.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEVCONTAINER = ROOT / "template" / ".devcontainer" / "devcontainer.json.jinja"
WORKFLOWS_DIR = ROOT / "template" / ".github" / "workflows"
# DIGEST_PIN's literal 64-hex-digit suffix can never match an unrendered
# `{{ ... }}` expression, so a future templated image value fails closed here.
IMAGE_LINE = re.compile(r'"image"\s*:\s*"([^"]+)"')
DIGEST_PIN = re.compile(r"@sha256:[0-9a-f]{64}$")
USES_LINE = re.compile(r"^\s*-?\s*uses:\s*(\S+)", re.M)
DEV_REQUIREMENTS = ROOT / "requirements-dev.txt"
DEV_REQUIREMENTS_IN = ROOT / "requirements-dev.in"
FULL_SHA_PIN = re.compile(r"@([0-9a-f]{40})(\s|$)")


def check_devcontainer() -> list[str]:
    if not DEVCONTAINER.is_file():
        return [f"{DEVCONTAINER}: file not found"]
    text = DEVCONTAINER.read_text(encoding="utf-8")
    match = IMAGE_LINE.search(text)
    if not match:
        return [f"{DEVCONTAINER}: no \"image\" line found"]
    image = match.group(1)
    if not DIGEST_PIN.search(image):
        return [f"{DEVCONTAINER}: image {image!r} is not pinned by @sha256: digest"]
    return []


def check_workflows() -> list[str]:
    if not WORKFLOWS_DIR.is_dir():
        return [f"{WORKFLOWS_DIR}: directory not found"]
    failures = []
    for path in sorted(WORKFLOWS_DIR.glob("*.yml*")):
        text = path.read_text(encoding="utf-8")
        for match in USES_LINE.finditer(text):
            ref = match.group(1)
            if "@" not in ref:
                failures.append(f"{path}: uses: {ref!r} has no @ref at all")
                continue
            if not FULL_SHA_PIN.search(ref + " "):
                failures.append(f"{path}: uses: {ref!r} is not pinned to a full 40-character commit SHA")
    return failures


def is_exact_pin(line: str) -> bool:
    """True for `name[extras]==version` with an optional `; marker`; false for ranges, wildcards and bare names."""
    name, _, version = line.split(";", 1)[0].strip().partition("==")
    return bool(name and version) and not any(ch in version for ch in "*<>=~!, ")


def _requirement_lines(path: Path) -> list[str]:
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split(" #", 1)[0].strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def check_dev_requirements() -> list[str]:
    """The compiled lock is all exact pins, holds copier, and contains every direct pin plus transitives."""
    failures = [f"{path}: file not found" for path in (DEV_REQUIREMENTS_IN, DEV_REQUIREMENTS) if not path.is_file()]
    direct = {line.lower() for line in _requirement_lines(DEV_REQUIREMENTS_IN)} if DEV_REQUIREMENTS_IN.is_file() else set()
    locked = [line.lower() for line in _requirement_lines(DEV_REQUIREMENTS)] if DEV_REQUIREMENTS.is_file() else []
    failures += [f"{DEV_REQUIREMENTS}: {line!r} is not an exact name==version pin" for line in locked if not is_exact_pin(line)]
    if not any(line.startswith("copier==") for line in locked):
        failures.append(f"{DEV_REQUIREMENTS}: no exact copier== pin found")
    failures += [f"{DEV_REQUIREMENTS}: {line!r} from the .in file is not in the compiled lock" for line in sorted(direct - set(locked))]
    if len(set(locked)) <= len(direct):
        failures.append(f"{DEV_REQUIREMENTS}: transitive dependencies are not locked")
    return failures


def main() -> int:
    failures = check_devcontainer() + check_workflows() + check_dev_requirements()
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
