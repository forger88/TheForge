"""Executable guard for queue-sweep check 15: a parent issue at or near the host's
sub-issue cap is reported, and a pull request or a parent with headroom is not.

Extracts the real jq program (`CAP_FILTER`) from the skill and runs the real `jq`
binary on fixtures shaped like the issues API, so the threshold is checked as
behaviour rather than as text.

Run standalone: python3 template/scripts/test_queue_sweep_subissue_cap.py
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jinja_paths import rendered_or_jinja  # noqa: E402

QUEUE_SWEEP = rendered_or_jinja(".agents", "skills", "queue-sweep", "SKILL.md")


def _section() -> str:
    text = QUEUE_SWEEP.read_text(encoding="utf-8")
    match = re.search(r"^### 15\. .*?(?=^## |^### 16\. |\Z)", text, re.DOTALL | re.MULTILINE)
    if match is None:
        raise AssertionError("queue-sweep has no `### 15.` section -- has its shape changed?")
    return match.group(0)


def _extract_jq_program() -> str:
    match = re.search(r"^CAP_FILTER='([^']+)'", _section(), re.MULTILINE)
    if match is None:
        raise AssertionError("check 15's CAP_FILTER assignment was not found -- has its shape changed?")
    return match.group(1)


def _issue(number: int, total: int, completed: int, *, pull_request: bool = False) -> dict:
    row = {
        "number": number,
        "title": f"parent {number}",
        "sub_issues_summary": {"total": total, "completed": completed, "percent_completed": 0},
    }
    if pull_request:
        row["pull_request"] = {"url": "x"}
    return row


FIXTURE = [
    _issue(1, 10, 2),
    _issue(2, 89, 80),
    _issue(3, 90, 30),
    _issue(4, 99, 90),
    _issue(5, 100, 100),
    _issue(6, 99, 0, pull_request=True),
]


def _run_jq(program: str, issues: list[dict]) -> list[dict]:
    proc = subprocess.run(
        ["jq", "-c", f".[] | {program}"],
        input=json.dumps(issues),
        capture_output=True,
        text=True,
        check=True,
    )
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


@unittest.skipUnless(shutil.which("jq"), "jq is not installed in this environment")
class SubIssueCapFilter(unittest.TestCase):
    def test_only_parents_at_90_or_more_come_out(self) -> None:
        rows = _run_jq(_extract_jq_program(), FIXTURE)
        self.assertEqual([row["number"] for row in rows], [3, 4, 5], rows)

    def test_a_pull_request_row_is_never_reported(self) -> None:
        rows = _run_jq(_extract_jq_program(), FIXTURE)
        self.assertNotIn(6, [row["number"] for row in rows])

    def test_open_is_total_minus_completed(self) -> None:
        rows = {row["number"]: row for row in _run_jq(_extract_jq_program(), FIXTURE)}
        self.assertEqual((rows[3]["total"], rows[3]["open"]), (90, 60))
        self.assertEqual((rows[5]["total"], rows[5]["open"]), (100, 0))


class SubIssueCapSection(unittest.TestCase):
    def test_archive_and_tracker_exclusions_are_named(self) -> None:
        section = _section()
        self.assertIn("$PMR", section)
        self.assertIn("Post-merge review archive", section)

    def test_the_grades_are_named(self) -> None:
        section = _section()
        self.assertRegex(section, r"\*\*Full\*\*.*100.*Must")
        self.assertRegex(section, r"\*\*Near full\*\*.*90.*Should")


if __name__ == "__main__":
    sys.exit(unittest.main())
