"""Guard tests for the threat-model row matcher: each mapping rule maps a changed path or identifier to the row naming it."""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import threat_model_match as tmm  # noqa: E402

MODEL = """\
## 5. Boundaries

| B1 Publish | `scripts/publish.sh` and the host | `push_marker` | `private_dir_ok` |

## 7. STRIDE

| ID | Boundary |
|---|---|
| T1 | B1 | Tampering | a thing | `scripts/tool.py`; `read_thing` | `check_thing` |
| T2 | B1 | Spoofing | other | `docs/security/threat-model.md` | `main` |
| T3a | B1 | Tampering | third | `Helper` | `x` |

### T1 detail

- `scripts/extra.py` keeps the lock.

### Not a row

- `scripts/orphan.py` sits under no ID.
"""


class ParseRows(unittest.TestCase):
    def test_a_table_row_is_keyed_by_the_id_in_its_first_cell(self) -> None:
        rows = tmm.parse_rows(MODEL)
        self.assertEqual(rows["T1"] & {"scripts/tool.py", "read_thing"}, {"scripts/tool.py", "read_thing"})

    def test_a_first_cell_with_a_title_still_keys_the_id(self) -> None:
        """Guard: red if the ID were required to be the whole first cell."""
        self.assertIn("B1", tmm.parse_rows(MODEL))

    def test_a_lettered_id_is_kept_whole(self) -> None:
        self.assertIn("T3a", tmm.parse_rows(MODEL))

    def test_a_detail_heading_adds_its_bullets_to_the_row(self) -> None:
        """Guard: red if detail bullets were not attributed to their heading's ID."""
        self.assertIn("scripts/extra.py", tmm.parse_rows(MODEL)["T1"])

    def test_a_heading_that_is_not_an_id_ends_the_detail_section(self) -> None:
        """Guard: red if a section after a detail kept feeding that detail."""
        self.assertNotIn("scripts/orphan.py", tmm.parse_rows(MODEL)["T1"])

    def test_the_header_row_is_not_a_row(self) -> None:
        self.assertNotIn("ID", tmm.parse_rows(MODEL))


class IdShapes(unittest.TestCase):
    """Guard: red if a row or heading ID pattern lost a letter count, a digit count or the suffix."""

    def test_table_row_ids_keep_three_letters_two_digits_and_a_suffix(self) -> None:
        text = "| ABC1 x | `one_a` |\n| T12 x | `two_b` |\n| T3a x | `three_c` |\n"
        self.assertEqual(set(tmm.parse_rows(text)), {"ABC1", "T12", "T3a"})

    def test_heading_ids_keep_three_letters_two_digits_and_a_suffix(self) -> None:
        text = "### ABC1 d\n`one_a`\n### T12 d\n`two_b`\n### T3a d\n`three_c`\n"
        rows = tmm.parse_rows(text)
        self.assertEqual(rows, {"ABC1": {"one_a"}, "T12": {"two_b"}, "T3a": {"three_c"}})


    def test_a_hyphenated_table_row_id_is_keyed_whole(self) -> None:
        """Guard: red if the hyphenated branch of the row ID were removed."""
        text = "| T-API-7 x | `one_a` |\n| T-AUTH-12a x | `two_b` |\n"
        self.assertEqual(set(tmm.parse_rows(text)), {"T-API-7", "T-AUTH-12a"})

    def test_a_hyphenated_detail_heading_is_keyed_whole(self) -> None:
        """Guard: red if the heading ID pattern stopped reading hyphenated IDs."""
        self.assertEqual(tmm.parse_rows("### T-DB-4 detail\n- `one_a`\n"), {"T-DB-4": {"one_a"}})


    def test_the_documented_hyphenated_shapes_are_rows_in_tables_and_headings(self) -> None:
        """Guard: red if the hyphenated prefix were narrowed to one letter or a segment lost its digits."""
        for row_id in ("AB-API-7", "ABC-API-7", "T-K8S-1"):
            self.assertEqual(set(tmm.parse_rows(f"| {row_id} x | `one_a` |\n")), {row_id}, row_id)
            self.assertEqual(tmm.parse_rows(f"### {row_id} detail\n- `one_a`\n"), {row_id: {"one_a"}}, row_id)

    def test_a_year_or_a_four_letter_prefix_is_not_a_row(self) -> None:
        """Guard: red if a segment could start with a digit, or the prefix lost its three-letter cap."""
        for first in ("CVE-2024-1", "ABCD-API-7"):
            self.assertEqual(tmm.parse_rows(f"| {first} | `a_b` |\n"), {}, first)
            self.assertEqual(tmm.parse_rows(f"### {first} detail\n- `a_b`\n"), {}, first)


class MatchRows(unittest.TestCase):
    rows = tmm.parse_rows(MODEL)

    def test_a_hyphenated_row_matches_by_changed_path(self) -> None:
        """Guard: red if a hyphenated row never reached the path match."""
        rows = tmm.parse_rows("| T-API-7 | `scripts/tool.py` |\n")
        self.assertEqual(tmm.match_rows(rows, ["scripts/tool.py"]), {"T-API-7"})

    def test_a_hyphenated_row_matches_by_changed_identifier(self) -> None:
        """Guard: red if a hyphenated row never reached the identifier match."""
        rows = tmm.parse_rows("| T-API-7 | `check_thing` |\n")
        self.assertEqual(tmm.match_rows(rows, ["a.py"], "+def check_thing():\n"), {"T-API-7"})

    def test_a_templated_name_matches_by_its_rendered_name(self) -> None:
        """Guard: red if a row naming `tool.py` ignored a changed file whose source name wraps it in a conditional."""
        rows = {"T9": {"tool.py"}}
        self.assertEqual(tmm.match_rows(rows, ["scripts/{% if flag == 'on' %}tool.py{% endif %}"]), {"T9"})

    def test_a_templated_name_that_also_ends_in_jinja_matches_by_its_rendered_name(self) -> None:
        """Guard: red if the `.jinja` suffix stopped a wrapped name from being unwrapped, or a plain `.py.jinja` from matching its rendered name."""
        rows = {"T9": {"donated-files.txt"}, "T8": {"tool.py"}}
        self.assertEqual(tmm.match_rows(rows, ["x/{% if flag == 'on' %}donated-files.txt{% endif %}.jinja"]), {"T9"})
        self.assertEqual(tmm.match_rows(rows, ["scripts/tool.py.jinja"]), {"T8"})

    def test_a_templated_name_matches_a_row_naming_its_rendered_stem(self) -> None:
        """Guard: red if only the rendered file name, not its stem, were matched."""
        rows = {"T9": {"tool"}}
        self.assertEqual(tmm.match_rows(rows, ["scripts/{% if flag == 'on' %}tool.py{% endif %}"]), {"T9"})

    def test_a_wrapped_name_with_a_brace_or_percent_sign_is_not_unwrapped(self) -> None:
        """Guard: red if the wrapper pattern accepted a brace or percent sign in the wrapped name."""
        for wrapped in ("a{b.py", "a}b.py", "a%b.py"):
            rows = {"T9": {wrapped}}
            self.assertEqual(tmm.match_rows(rows, [f"scripts/{{% if x %}}{wrapped}{{% endif %}}"]), set())

    def test_a_full_path_matches(self) -> None:
        self.assertEqual(tmm.match_rows(self.rows, ["scripts/tool.py"]), {"T1"})

    def test_a_basename_matches_a_row_that_names_only_the_file(self) -> None:
        """Guard: red if the basename were not compared."""
        rows = {"T9": {"tool.py"}}
        self.assertEqual(tmm.match_rows(rows, ["scripts/tool.py"]), {"T9"})

    def test_a_stem_matches_a_row_that_names_the_module(self) -> None:
        """Guard: red if the stem were not compared."""
        rows = {"T9": {"tool"}}
        self.assertEqual(tmm.match_rows(rows, ["scripts/tool.py"]), {"T9"})

    def test_a_detail_bullet_path_matches_its_row(self) -> None:
        self.assertEqual(tmm.match_rows(self.rows, ["scripts/extra.py"]), {"T1"})

    def test_an_unnamed_path_matches_nothing(self) -> None:
        self.assertEqual(tmm.match_rows(self.rows, ["scripts/other.py"]), set())

    def test_the_security_docs_themselves_are_never_matched(self) -> None:
        """Guard: red if a change to the model file matched the row that names it."""
        self.assertEqual(tmm.match_rows(self.rows, ["docs/security/threat-model.md"]), set())

    def test_an_added_identifier_matches(self) -> None:
        self.assertEqual(tmm.match_rows(self.rows, [], "+    return read_thing(x)\n"), {"T1"})

    def test_a_removed_identifier_matches(self) -> None:
        """Guard: red if removed lines were not read."""
        self.assertEqual(tmm.match_rows(self.rows, [], "-    check_thing()\n"), {"T1"})

    def test_a_camel_case_identifier_matches(self) -> None:
        self.assertEqual(tmm.match_rows(self.rows, [], "+class Helper:\n"), {"T3a"})

    def test_a_context_line_does_not_match(self) -> None:
        """Guard: red if unchanged context lines were read."""
        self.assertEqual(tmm.match_rows(self.rows, [], " read_thing()\n"), set())

    def test_a_file_header_does_not_match(self) -> None:
        """Guard: red if the `+++`/`---` headers were read as changed lines."""
        self.assertEqual(tmm.match_rows(self.rows, [], "--- check_thing\n+++ read_thing\n"), set())

    def test_a_plain_word_token_never_matches_by_identifier(self) -> None:
        """Guard: red if `main` matched any diff that says main."""
        self.assertEqual(tmm.match_rows(self.rows, [], "+git checkout main\n"), set())


class Boundaries(unittest.TestCase):
    def test_a_first_cell_continuing_past_the_id_is_not_a_row(self) -> None:
        """Guard: red if the trailing word boundary of the row ID were dropped."""
        self.assertEqual(tmm.parse_rows("| T1xyz | `a_b` |\n"), {})

    def test_a_detail_heading_continuing_past_the_id_is_not_a_detail(self) -> None:
        """Guard: red if the trailing word boundary of the heading ID were dropped."""
        self.assertEqual(tmm.parse_rows("### T1xyz detail\n- `a_b`\n"), {})

    def test_other_hyphenated_first_cells_are_not_rows(self) -> None:
        """Guard: red if the hyphenated branch stopped requiring a capital segment after the prefix."""
        for first in ("REQ-001", "SHA-256", "UTF-8", "Cache-size", "Retry-limit"):
            self.assertEqual(tmm.parse_rows(f"| {first} | `a_b` |\n"), {}, first)

    def test_a_hyphenated_id_continuing_past_the_number_is_not_a_row(self) -> None:
        """Guard: red if the trailing word boundary were dropped from the hyphenated branch."""
        self.assertEqual(tmm.parse_rows("| T-API-7xyz | `a_b` |\n"), {})
        self.assertEqual(tmm.parse_rows("### T-API-7xyz detail\n- `a_b`\n"), {})

    def test_a_segment_longer_than_eight_characters_is_not_a_row(self) -> None:
        """Guard: red if the segment length cap were removed."""
        self.assertEqual(tmm.parse_rows("| T-ABCDEFGHI-7 | `a_b` |\n"), {})
        self.assertEqual(set(tmm.parse_rows("| T-ABCDEFGH-7 | `a_b` |\n")), {"T-ABCDEFGH-7"})

    def test_more_than_four_segments_is_not_a_row(self) -> None:
        """Guard: red if the segment count cap were removed."""
        self.assertEqual(tmm.parse_rows("| T-A-B-C-D-E-7 | `a_b` |\n"), {})
        self.assertEqual(set(tmm.parse_rows("| T-A-B-C-D-7 | `a_b` |\n")), {"T-A-B-C-D-7"})

    def test_a_long_run_of_segments_is_scanned_in_linear_time(self) -> None:
        """Guard: red if the segment count cap were removed (quadratic backtracking)."""
        import time

        text = "T" + "-A" * 20000 + "x"
        start = time.monotonic()
        tmm.ROW_ID_RE.findall(text)
        re.compile(rf"\b{tmm.ROW_ID}\b").findall(text)
        self.assertLess(time.monotonic() - start, 1.0)

    def test_a_long_token_is_read_whole(self) -> None:
        """Guard: red if a token were read one character long."""
        self.assertIn("scripts/tool.py", tmm.parse_rows("| T1 | `scripts/tool.py` |\n")["T1"])


class IdentifierShapes(unittest.TestCase):
    def _matches(self, token: str, line: str) -> set[str]:
        return tmm.match_rows({"T1": {token}}, [], line)

    def test_a_leading_underscore_name_matches(self) -> None:
        """Guard: red if `_` were dropped from the identifier's first-character class."""
        self.assertEqual(self._matches("_hidden_name", "+_hidden_name()\n"), {"T1"})

    def test_a_capitalised_first_character_matches(self) -> None:
        self.assertEqual(self._matches("Read_thing", "+Read_thing()\n"), {"T1"})

    def test_a_later_capital_matches(self) -> None:
        self.assertEqual(self._matches("read_Thing", "+read_Thing()\n"), {"T1"})

    def test_a_later_digit_matches(self) -> None:
        self.assertEqual(self._matches("read_v2", "+read_v2()\n"), {"T1"})

    def test_a_later_underscore_matches(self) -> None:
        self.assertEqual(self._matches("readThing_", "+readThing_()\n"), {"T1"})

    def test_an_all_caps_word_never_matches(self) -> None:
        """Guard: red if an all-caps word such as `HOME` counted as an identifier."""
        self.assertEqual(self._matches("HOME", "+HOME=1\n"), set())


class Cli(unittest.TestCase):
    def test_run_as_a_script_it_prints_the_matches(self) -> None:
        """Guard: red if the script entry point were disabled."""
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            model, files = Path(tmp) / "m.md", Path(tmp) / "f.txt"
            model.write_text(MODEL, encoding="utf-8")
            files.write_text("scripts/tool.py\n", encoding="utf-8")
            done = subprocess.run([sys.executable, str(Path(tmm.__file__)), "--model", str(model), "--files", str(files)], capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.split(), ["T1"])
    def test_it_prints_the_matched_ids_sorted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            model, files, diff = (Path(tmp) / n for n in ("m.md", "f.txt", "d.diff"))
            model.write_text(MODEL, encoding="utf-8")
            files.write_text("scripts/tool.py\n\n", encoding="utf-8")
            diff.write_text("+x = Helper()\n", encoding="utf-8")
            from contextlib import redirect_stdout
            from io import StringIO

            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(tmm.main(["--model", str(model), "--files", str(files), "--diff", str(diff)]), 0)
            self.assertEqual(out.getvalue().split(), ["T1", "T3a"])


if __name__ == "__main__":
    unittest.main()
