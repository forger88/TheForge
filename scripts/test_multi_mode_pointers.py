"""Slice 1 of the multi-repo feature: in multi mode no per-repo answer value is in shared text (ADR-0018).

Renders with `repo_mode=multi` and answers whose values appear nowhere else, then checks that none
of them is in the shared rule and skill text, and that every key a shared file asks for is rendered
there as its pointer.
"""

import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import test_single_mode_render_unchanged as support

sys.path.insert(0, str(support.REPO / "template" / "scripts"))
import bootstrap  # noqa: E402

REPO = support.REPO
MACROS = REPO / "template" / ".forge" / "_macros.jinja"
CALL_RE = re.compile(r"repo_value\('(\w+)'\)")
# Values chosen to occur nowhere else in shared text; matched as whole words.
SENTINELS = {
    "repo_owner": "zq-owner-sentinel",
    "repo_name": "zq-name-sentinel",
    "post_merge_review_tracker": "47110",
    "deferred_ideas_epic": "47120",
    "hanging_epic": "47130",
    "arch_findings_epic": "47140",
    "local_full_suite_evidence_tracker": "47150",
    "setup_command": "zq-setup-sentinel",
    "test_command": "zq-test-sentinel",
    "lint_command": "zq-lint-sentinel",
    "coverage_floor": "7311",
    "max_module_lines": "7312",
    "max_function_code_lines": "7313",
    "local_full_suite_script": "scripts/zq-lfs-sentinel.sh",
    "local_full_suite_publish_var": "ZQ_PUBLISH_SENTINEL",
}
# Answers the render computes from the others, so they are not passed with `-d`.
DERIVED = {"lfs_status_context": "zq-lfs-sentinel"}
SHARED_TREES = (".forge", ".agents", "docs/agents", "docs/development")


LITERAL_POINTER_RE = re.compile(r"<\w+ in forge-values\.yml>")


def pointer(key: str) -> str:
    return f"<{key} in forge-values.yml>"


def per_repo_keys() -> dict[str, str]:
    """The macro's own table of answer name to forge-values key."""
    table = MACROS.read_text().split("_per_repo = {", 1)[1].split("}", 1)[0]
    return dict(re.findall(r"'(\w+)':\s*'(\w+)'", table))


def shared_templates() -> list[Path]:
    return sorted(p for p in (REPO / "template").rglob("*.jinja") if p != MACROS and CALL_RE.search(p.read_text()))


def rendered_name(template: Path) -> str:
    return str(template.relative_to(REPO / "template")).removesuffix(".jinja")


@unittest.skipIf(shutil.which("copier") is None, "copier is not installed")
class MultiModePointers(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        tmp = Path(cls._tmp.name)
        (tmp / "src").mkdir()
        support.snapshot_working_tree(tmp / "src")
        (tmp / "single-src").mkdir()
        support.snapshot_working_tree(tmp / "single-src")
        support.render(tmp / "single-src", tmp / "single-out")
        cls.single_out = tmp / "single-out"
        extras = tuple(f"{k}={v}" for k, v in SENTINELS.items()) + ("repo_mode=multi",)
        # Later `-d` values win, so the sentinels replace the single-mode samples.
        support.render(tmp / "src", tmp / "out", extras)
        cls.out = tmp / "out"

    def test_no_per_repo_value_is_in_any_shared_file(self) -> None:
        hits = []
        for tree in SHARED_TREES:
            for path in sorted((self.out / tree).rglob("*")):
                if not path.is_file():
                    continue
                text = path.read_text(errors="ignore")
                for key, value in {**SENTINELS, **DERIVED}.items():
                    if re.search(rf"(?<![\w.-]){re.escape(value)}(?![\w-])", text):
                        hits.append(f"{path.relative_to(self.out)} holds {key}")
        self.assertEqual(hits, [])

    def test_every_pointer_a_shared_file_asks_for_is_rendered(self) -> None:
        table = per_repo_keys()
        missing = []
        for template in shared_templates():
            text = (self.out / rendered_name(template)).read_text()
            for call in sorted(set(CALL_RE.findall(template.read_text()))):
                if pointer(table[call]) not in text:
                    missing.append(f"{rendered_name(template)} lacks {pointer(table[call])}")
        self.assertEqual(missing, [])

    def test_no_shared_text_writes_a_pointer_by_hand(self) -> None:
        # Guard: red if a template carries a literal pointer, which is correct in multi mode and wrong in single mode;
        # only the macro writes one, and only in multi mode.
        hits = []
        for path in sorted((REPO / "template").rglob("*")):
            if path.is_file() and path != MACROS and not path.name.startswith("test_") and LITERAL_POINTER_RE.search(path.read_text(errors="ignore")):
                hits.append(str(path.relative_to(REPO)))
        self.assertEqual(hits, [])

    def test_the_single_mode_render_holds_no_pointer(self) -> None:
        # Guard: red if a pointer reaches the single-mode render, whose text is meant to hold the real values.
        hits = [
            str(path.relative_to(self.single_out))
            for path in sorted(self.single_out.rglob("*"))
            if path.is_file() and not path.name.startswith("test_") and LITERAL_POINTER_RE.search(path.read_text(errors="ignore"))
        ]
        self.assertEqual(hits, [])

    def test_every_key_in_the_table_is_used_by_some_shared_file(self) -> None:
        used = {call for template in shared_templates() for call in CALL_RE.findall(template.read_text())}
        self.assertEqual(sorted(set(per_repo_keys()) - used), [])

    def test_a_key_outside_the_table_fails_the_render(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            support.snapshot_working_tree(src)
            target = src / "template" / ".forge" / "ci-and-checks.md.jinja"
            target.write_text(target.read_text() + "{{ repo_value('not_a_key') }}\n")
            with self.assertRaises(support.subprocess.CalledProcessError) as raised:
                support.render(src, Path(tmp) / "out")
            self.assertIn("repo_value_key_not_in_the_table", raised.exception.stderr)

    def test_the_bootstrap_ref_keys_are_the_macros_tracker_rows(self) -> None:
        # Guard: red if bootstrap's tracker-to-ref map drifts from the macro's table, so a number would be written where nothing reads it.
        table = per_repo_keys()
        self.assertEqual(bootstrap.REF_KEYS, {answer: ref for answer, ref in table.items() if answer in bootstrap.TRACKERS})

    def test_the_shared_files_are_found(self) -> None:
        self.assertGreaterEqual(len(shared_templates()), 14)


if __name__ == "__main__":
    unittest.main()
