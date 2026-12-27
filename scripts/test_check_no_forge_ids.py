"""Guard tests for `scripts/check_no_forge_ids.py`: shipped text never cites a TheForge ADR or requirement ID unqualified."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_no_forge_ids  # noqa: E402
from test_precommit_hook_coverage import _field, _hook_block  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ADR = "ADR-0019"
OTHER_ADR = "ADR-0020"
REQ = "FR-007"


def _template_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "template"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line]


def _hook_skips() -> "re.Pattern[str]":
    exclude = _field(_hook_block("no-forge-ids"), "exclude")
    assert exclude, "the no-forge-ids hook must keep an exclude"
    return re.compile(exclude)


def _copier_excludes(path: str) -> bool:
    """Copier's `_exclude` for a path under template/: gitignore-style, `!` re-includes, the last match wins."""
    patterns = re.findall(r'^  - "([^"]+)"$', (ROOT / "copier.yml").read_text().split("_exclude:")[1].split("\n\n")[0], re.M)
    relative = path[len("template/"):]
    excluded = False
    for pattern in patterns:
        negate = pattern.startswith("!")
        body = pattern[1:] if negate else pattern
        regex = "".join("[^/]*" if char == "*" else re.escape(char) for char in body)
        if re.fullmatch(regex, relative):
            excluded = not negate
    return excluded


class WhatIsFlagged(unittest.TestCase):
    def test_an_unqualified_adr_fails_in_code_scripts_and_markdown(self) -> None:
        for path in ("template/scripts/a.py", "template/scripts/a.sh", "template/docs/a.md"):
            with self.subTest(path=path):
                self.assertEqual(check_no_forge_ids.findings(path, f"see ({ADR}) here\n"), [f"{path}:1: {ADR}"])

    def test_a_qualified_adr_passes(self) -> None:
        for text in (f"(TheForge's {ADR})", f"{ADR} in TheForge", f"TheForge's {ADR}, decision 4"):
            with self.subTest(text=text):
                self.assertEqual(check_no_forge_ids.findings("template/scripts/a.py", text + "\n"), [])

    def test_a_qualified_id_does_not_excuse_a_second_bare_id_before_it_on_the_line(self) -> None:
        text = f"# {OTHER_ADR} and TheForge's {ADR}\n"
        self.assertEqual(check_no_forge_ids.findings("template/scripts/a.py", text), [f"template/scripts/a.py:1: {OTHER_ADR}"])

    def test_a_qualified_id_does_not_excuse_a_second_bare_id_after_it_on_the_line(self) -> None:
        text = f"# TheForge's {ADR} and {OTHER_ADR}\n"
        self.assertEqual(check_no_forge_ids.findings("template/scripts/a.py", text), [f"template/scripts/a.py:1: {OTHER_ADR}"])

    def test_a_trailing_qualifier_does_not_excuse_a_second_bare_id_on_the_line(self) -> None:
        text = f"# {OTHER_ADR} and {ADR} in TheForge\n"
        self.assertEqual(check_no_forge_ids.findings("template/scripts/a.py", text), [f"template/scripts/a.py:1: {OTHER_ADR}"])

    def test_a_qualifier_between_two_ids_binds_only_the_one_it_touches(self) -> None:
        text = f"# {ADR} in TheForge and {OTHER_ADR} in TheForge\n# {OTHER_ADR}, then TheForge's {ADR}\n"
        self.assertEqual(check_no_forge_ids.findings("template/scripts/a.py", text), [f"template/scripts/a.py:2: {OTHER_ADR}"])

    def test_a_qualified_id_on_another_line_does_not_excuse_a_bare_one(self) -> None:
        text = f"# TheForge's {ADR}\n# {OTHER_ADR}\n# {ADR} in TheForge\n# see {ADR}\n"
        self.assertEqual(
            check_no_forge_ids.findings("template/scripts/a.py", text),
            [f"template/scripts/a.py:2: {OTHER_ADR}", f"template/scripts/a.py:4: {ADR}"],
        )

    def test_each_finding_is_printed_with_its_path_and_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.py"
            bad.write_text(f"# fine\n# {ADR}\n")
            failed = subprocess.run([sys.executable, str(Path(check_no_forge_ids.__file__)), str(bad)], capture_output=True, text=True)
        self.assertIn(f"{bad.as_posix()}:2: {ADR}", failed.stderr.splitlines())

    def test_a_requirement_id_fails_outside_markdown_and_passes_inside_it(self) -> None:
        self.assertEqual(check_no_forge_ids.findings("template/a.yaml.jinja", f"# byte for byte ({REQ})\n"), [f"template/a.yaml.jinja:1: {REQ}"])
        self.assertEqual(check_no_forge_ids.findings("template/docs/a.md", f"For example {REQ}.\n"), [])
        self.assertEqual(check_no_forge_ids.findings("template/docs/a.md.jinja", f"For example {REQ}.\n"), [])

    def test_a_markdown_seed_file_may_cite_a_requirement_id_but_a_yaml_seed_may_not(self) -> None:
        self.assertEqual(check_no_forge_ids.findings("template/x/requirement-coverage.md.seed", f"For example {REQ}.\n"), [])
        self.assertEqual(check_no_forge_ids.findings("template/x/forge-values.yml.seed", f"# {REQ}\n"), [f"template/x/forge-values.yml.seed:1: {REQ}"])

    def test_an_nf_requirement_id_fails_outside_markdown(self) -> None:
        self.assertEqual(check_no_forge_ids.findings("template/a.sh", "# NF-" + "012\n"), ["template/a.sh:1: NF-012"])

    def test_the_qualification_forms_do_not_excuse_a_requirement_id(self) -> None:
        self.assertEqual(check_no_forge_ids.findings("template/a.sh", "# TheForge's " + REQ + "\n"), ["template/a.sh:1: " + REQ])

    def test_a_longer_token_is_not_an_id(self) -> None:
        self.assertEqual(check_no_forge_ids.findings("template/scripts/a.py", "MADR-0019 and ADR-0019x\n"), [])

    def test_an_illustrative_pair_passes_only_in_its_own_file(self) -> None:
        path, ids = next(iter(check_no_forge_ids.ILLUSTRATIVE.items()))
        ident = sorted(ids)[0]
        self.assertEqual(check_no_forge_ids.findings(path, f"{ident}\n"), [])
        self.assertEqual(check_no_forge_ids.findings("template/scripts/other.py", f"{ident}\n"), [f"template/scripts/other.py:1: {ident}"])

    def test_an_id_inside_a_longer_hyphenated_name_is_not_an_id(self) -> None:
        self.assertEqual(check_no_forge_ids.findings("template/scripts/a.py", "X-" + ADR + " and Y-" + REQ + "\n"), [])

    def test_a_file_that_is_not_utf8_is_skipped_and_the_rest_are_still_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            binary, bad = Path(tmp) / "blob.bin", Path(tmp) / "bad.py"
            binary.write_bytes(b"\xff\xfe\x00")
            bad.write_text(f"# {ADR}\n")
            self.assertEqual(check_no_forge_ids.main([str(binary)]), 0)
            self.assertEqual(check_no_forge_ids.main([str(binary), str(bad)]), 1)

    def test_the_script_run_directly_fails_with_a_fix_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad, good = Path(tmp) / "bad.py", Path(tmp) / "good.py"
            bad.write_text(f"# {ADR}\n")
            good.write_text("# nothing\n")
            script = str(Path(check_no_forge_ids.__file__))
            failed = subprocess.run([sys.executable, script, str(bad)], capture_output=True, text=True)
            self.assertEqual(failed.returncode, 1)
            self.assertIn("TheForge's ADR-N", failed.stderr)
            self.assertEqual(subprocess.run([sys.executable, script, str(good)], capture_output=True, text=True).returncode, 0)

    def test_main_exits_one_on_a_finding_and_zero_when_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad, good = Path(tmp) / "bad.py", Path(tmp) / "good.py"
            bad.write_text(f"# {ADR}\n")
            good.write_text(f"# TheForge's {ADR}\n")
            self.assertEqual(check_no_forge_ids.main([str(good)]), 0)
            self.assertEqual(check_no_forge_ids.main([str(bad), str(good)]), 1)


class TheShippedTreeIsClean(unittest.TestCase):
    def shipped(self) -> list[str]:
        skips = _hook_skips()
        files = [path for path in _template_files() if not skips.search(path)]
        self.assertGreater(len(files), 100, "the tree walk found almost nothing, so a clean result would mean nothing")
        return files

    def test_no_shipped_file_cites_an_unqualified_forge_id(self) -> None:
        found: list[str] = []
        for path in self.shipped():
            try:
                text = (ROOT / path).read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            found += check_no_forge_ids.findings(path, text)
        self.assertEqual(found, [])

    def test_every_illustrative_pair_still_occurs(self) -> None:
        for path, ids in check_no_forge_ids.ILLUSTRATIVE.items():
            text = (ROOT / path).read_text(encoding="utf-8")
            for ident in ids:
                with self.subTest(path=path, ident=ident):
                    self.assertRegex(text, rf"(?<![\w-]){re.escape(ident)}\b", "a slack entry hides a real citation later")

    def test_the_hooks_exclude_matches_the_copier_exclude_for_every_template_path(self) -> None:
        skips = _hook_skips()
        for path in _template_files():
            with self.subTest(path=path):
                self.assertEqual(bool(skips.search(path)), _copier_excludes(path))


if __name__ == "__main__":
    unittest.main()
