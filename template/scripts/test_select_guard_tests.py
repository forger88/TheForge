"""Guard tests for `select_guard_tests.py`: the scoped guard-script run widens to the full suite on anything it cannot map."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import select_guard_tests  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIGS = (REPO_ROOT / ".pre-commit-config.yaml", REPO_ROOT / "template" / ".pre-commit-config.yaml.jinja")


class SelectionRules(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()

    def write(self, name: str, text: str = "") -> None:
        (self.scripts / name).write_text(text, encoding="utf-8")

    def select(self, *changed: str) -> tuple[list[str] | None, str]:
        files = [f"{self.scripts.as_posix()}/{c}" if "/" not in c else c for c in changed]
        return select_guard_tests.select(files, self.scripts)

    def test_a_changed_script_selects_the_tests_that_name_it(self) -> None:
        self.write("alpha.py")
        self.write("beta.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_beta.py", "import beta\n")
        self.assertEqual(self.select("alpha.py"), (["test_alpha.py"], "static name map"))

    def test_a_test_that_names_only_a_dependent_of_the_changed_script_is_selected(self) -> None:
        """Red if the reverse-import closure is dropped: `b` uses `a`, and only `b`'s test names `b`."""
        self.write("a.py")
        self.write("b.py", "import a\n")
        self.write("test_b.py", "import b\n")
        self.write("test_a.py", "import a\n")
        self.assertEqual(self.select("a.py")[0], ["test_a.py", "test_b.py"])

    def test_a_changed_test_selects_itself(self) -> None:
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.assertEqual(self.select("test_alpha.py")[0], ["test_alpha.py"])

    def test_a_test_that_imports_a_changed_test_module_is_selected(self) -> None:
        """Red if the importer closure over changed tests is dropped: `test_user` takes a helper from `test_base`."""
        self.write("test_base.py", "x = 1\n")
        self.write("test_user.py", "from test_base import x\n")
        self.write("test_other.py", "y = 2\n")
        self.assertEqual(self.select("test_base.py")[0], ["test_base.py", "test_user.py"])

    def test_a_test_that_imports_an_importer_of_a_changed_test_module_is_selected(self) -> None:
        """Red if the closure stops after one pass: `test_a` imports `test_z`, which imports the changed `test_m`, and `test_a` sorts before `test_z`."""
        self.write("test_m.py", "x = 1\n")
        self.write("test_z.py", "from test_m import x\n")
        self.write("test_a.py", "from test_z import x\n")
        self.assertEqual(self.select("test_m.py")[0], ["test_a.py", "test_m.py", "test_z.py"])

    def test_a_non_test_script_that_names_a_changed_test_is_not_selected(self) -> None:
        """Red if the closure pool widens past tests: the runner exits 5 when handed a file with no tests."""
        self.write("test_m.py", "x = 1\n")
        self.write("lister.py", "NAMES = ['test_m']\n")
        self.assertEqual(self.select("test_m.py")[0], ["test_m.py"])

    def test_a_script_no_test_names_runs_the_full_suite(self) -> None:
        self.write("alpha.py")
        self.write("test_other.py", "import other\n")
        self.assertEqual(self.select("alpha.py"), (None, "alpha.py is named by no test"))

    def test_a_script_no_test_names_runs_the_full_suite_even_when_a_directory_listing_test_exists(self) -> None:
        self.write("alpha.py")
        self.write("test_meta.py", "files = sorted(Path('scripts').glob('*.py'))\n")
        self.assertEqual(self.select("alpha.py"), (None, "alpha.py is named by no test"))

    def outside(self, *changed: str) -> tuple[list[str] | None, str]:
        return select_guard_tests.select(list(changed), self.scripts)

    def test_a_code_file_outside_the_scripts_directory_runs_the_full_suite(self) -> None:
        """Red if `.py` or `.sh` files outside the directory are mapped by file name: a test imports a script by its stem."""
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n# alpha.py alpha.py.jinja alpha.sh {% if m %}alpha.py{% endif %}\n")
        for outside in ("template/scripts/alpha.py", "scripts/sub/alpha.py", "template/scripts/alpha.py.jinja", "x/alpha.sh", "x/{% if m %}alpha.py{% endif %}"):
            with self.subTest(file=outside):
                result = select_guard_tests.select([outside], self.scripts)
                self.assertIsNone(result[0])
                self.assertIn("is not directly under", result[1])

    def test_a_prose_or_data_file_no_test_names_runs_the_full_suite(self) -> None:
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        for outside in (".pre-commit-config.yaml", ".forge/x.md", "docs/y.md"):
            with self.subTest(file=outside):
                self.assertEqual(self.outside(outside), (None, f"{outside} is named by no test"))

    def test_a_prose_or_data_file_selects_the_tests_that_name_it(self) -> None:
        """Red if the by-name rule is dropped (the file would run the full suite) or matches every test."""
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_cfg.py", "CONFIG = root / '.pre-commit-config.yaml'\n")
        self.write("test_doc.py", "DOC = root / '.forge/ci-and-checks.md.jinja'\n")
        self.assertEqual(self.outside(".pre-commit-config.yaml"), (["test_cfg.py"], "static name map"))
        self.assertEqual(self.outside(".forge/ci-and-checks.md"), (["test_doc.py"], "static name map"))

    def test_a_skill_file_is_named_by_its_skill_directory(self) -> None:
        self.write("test_skill.py", "SKILL = 'watch-main-ci'\n")
        self.write("test_other.py", "SKILL = 'watch-main-ci-extra'\n")
        for path in (".agents/skills/watch-main-ci/SKILL.md", "docs/skills/watch-main-ci/SKILL.md.jinja"):
            with self.subTest(file=path):
                self.assertEqual(self.outside(path), (["test_skill.py"], "static name map"))

    def test_a_render_input_runs_the_full_suite_even_when_a_test_names_it(self) -> None:
        """Red if `copier.yml`, `.copier-answers.yml` or anything under `template/` is mapped by name: render tests read them unnamed."""
        self.write("test_names.py", "a = 'copier.yml'; b = '.copier-answers.yml'; c = 'x.md.jinja'; d = 'watch-main-ci'\n")
        for path in ("copier.yml", ".copier-answers.yml", "template/.forge/x.md.jinja", "template/.agents/skills/watch-main-ci/SKILL.md"):
            with self.subTest(file=path):
                self.assertEqual(self.outside(path), (None, f"{path} is not directly under {self.scripts.as_posix()}"))

    def test_a_name_inside_a_longer_name_does_not_name_the_file(self) -> None:
        self.write("test_x.py", "see ax.md and x.mdx and other-x.md and v1.x.md\n")
        self.assertEqual(self.outside("docs/x.md"), (None, "docs/x.md is named by no test"))

    def test_an_outside_file_still_adds_the_dynamic_tests(self) -> None:
        self.write("test_cfg.py", "CONFIG = '.pre-commit-config.yaml'\n")
        self.write("test_meta.py", "files = sorted(Path('scripts').glob('*.py'))\n")
        self.assertEqual(self.outside(".pre-commit-config.yaml")[0], ["test_cfg.py", "test_meta.py"])

    def test_one_unmapped_file_among_mapped_ones_runs_the_full_suite(self) -> None:
        self.write("test_cfg.py", "CONFIG = '.pre-commit-config.yaml'\n")
        self.write("_helper.py")
        for files in ((".pre-commit-config.yaml", "scripts/_helper.py"), ("scripts/_helper.py", ".pre-commit-config.yaml"), (".pre-commit-config.yaml", "other/y.py")):
            with self.subTest(files=files):
                self.assertIsNone(self.outside(*files)[0])

    def test_several_outside_files_each_select_the_tests_that_name_them(self) -> None:
        """Red if the loop over outside files stops at the first or last, or keeps only one."""
        self.write("test_a.py", "A = 'a.md'\n")
        self.write("test_b.py", "B = 'b.md'\n")
        self.write("test_c.py", "C = 'c.md'\n")
        for files in (("docs/a.md", "docs/b.md"), ("docs/b.md", "docs/a.md")):
            with self.subTest(files=files):
                self.assertEqual(self.outside(*files), (["test_a.py", "test_b.py"], "static name map"))
        self.assertEqual(self.outside("docs/a.md", "docs/b.md", "docs/c.md")[0], ["test_a.py", "test_b.py", "test_c.py"])

    def test_an_unnamed_outside_file_beside_a_named_one_runs_the_full_suite_in_either_order(self) -> None:
        """Red if only the first or only the last outside file is checked for a naming test."""
        self.write("test_a.py", "A = 'a.md'\n")
        for files in (("docs/a.md", "docs/z.md"), ("docs/z.md", "docs/a.md")):
            with self.subTest(files=files):
                self.assertEqual(self.outside(*files), (None, "docs/z.md is named by no test"))

    def test_several_changed_scripts_each_select_the_tests_that_name_them(self) -> None:
        """Red if the loop over changed scripts keeps only one, or a script named by no test is skipped."""
        for name in ("a", "b", "c"):
            self.write(f"{name}.py")
            self.write(f"test_{name}.py", f"import {name}\n")
        self.assertEqual(self.select("a.py", "b.py"), (["test_a.py", "test_b.py"], "static name map"))
        self.assertEqual(self.select("b.py", "a.py"), (["test_a.py", "test_b.py"], "static name map"))
        self.write("lonely.py")
        for files in (("a.py", "lonely.py"), ("lonely.py", "a.py")):
            with self.subTest(files=files):
                self.assertEqual(self.select(*files), (None, "lonely.py is named by no test"))

    def test_several_changed_tests_each_select_themselves(self) -> None:
        """Red if only one changed test is kept."""
        for name in ("a", "b", "c"):
            self.write(f"test_{name}.py", "")
        self.assertEqual(self.select("test_a.py", "test_b.py")[0], ["test_a.py", "test_b.py"])
        self.assertEqual(self.select("test_b.py", "test_a.py")[0], ["test_a.py", "test_b.py"])

    def test_a_templated_script_outside_the_scripts_directory_runs_the_full_suite_when_a_test_names_it(self) -> None:
        """Red if the `.jinja` suffix is not dropped before the suffix check: `x/alpha.py.jinja` would map by name."""
        self.write("test_alpha.py", "SOURCE = 'alpha.py'\n")
        path = "x/alpha.py.jinja"
        self.assertEqual(self.outside(path), (None, f"{path} is not directly under {self.scripts.as_posix()}"))

    def test_all_files_runs_the_full_suite(self) -> None:
        """Red if `--all-files` can scope: each hook's match set holds a `_`-prefixed helper, and the helper rule alone must widen it."""
        config = (REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
        tracked = subprocess.run(["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True, env=clean_git_env()).stdout.split("\n")
        previous = Path.cwd()
        os.chdir(REPO_ROOT)  # pre-commit runs hooks from the repo root with repo-relative names and a relative `-s` directory
        self.addCleanup(os.chdir, previous)
        for hook in ("guard-script-tests", "template-scripts-tests"):
            with self.subTest(hook=hook):
                block = re.search(rf"- id: {hook}\n(?:.*\n)*?\s+entry: .* -s (\S+) .*\n(?:.*\n)*?\s+files: (.*)\n", config)
                self.assertIsNotNone(block)
                directory, trigger = block.group(1), re.compile(block.group(2))
                matched = [name for name in tracked if trigger.search(name)]
                helpers = [name for name in matched if PurePosixPath(name).parent == PurePosixPath(directory) and PurePosixPath(name).name.startswith("_")]
                self.assertTrue(helpers, matched[:5])
                self.assertIsNone(select_guard_tests.select(matched, Path(directory))[0])
                self.assertEqual(select_guard_tests.select(helpers, Path(directory)), (None, f"{PurePosixPath(helpers[0]).name} is shared by every test"))

    def test_a_shared_helper_runs_the_full_suite(self) -> None:
        for name in ("_helper.py", "run_guard_tests.py", "select_guard_tests.py"):
            self.write(name)
            self.write("test_x.py", f"import {name[:-3]}\n")
            with self.subTest(file=name):
                self.assertEqual(self.select(name), (None, f"{name} is shared by every test"))

    def test_the_selectors_own_test_selects_itself_like_any_test(self) -> None:
        """Red if the selector's test goes back into `ALWAYS_FULL`."""
        self.write("select_guard_tests.py")
        self.write("test_select_guard_tests.py", "import select_guard_tests\n")
        self.write("test_other.py", "import other\n")
        self.assertEqual(self.select("test_select_guard_tests.py"), (["test_select_guard_tests.py"], "static name map"))

    def test_an_empty_file_list_runs_the_full_suite(self) -> None:
        self.assertEqual(select_guard_tests.select([], self.scripts), (None, "no changed files"))

    def test_a_file_missing_from_the_directory_runs_the_full_suite(self) -> None:
        self.write("test_alpha.py", "import alpha\n")
        self.assertEqual(self.select("alpha.py"), (None, "alpha.py is not in " + self.scripts.as_posix()))

    def test_a_test_that_lists_the_directory_is_always_selected(self) -> None:
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_meta.py", "files = sorted(Path('scripts').glob('*.py'))\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py", "test_meta.py"])

    def test_a_test_that_imports_by_name_is_always_selected(self) -> None:
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_dyn.py", "mod = importlib.import_module(name)\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py", "test_dyn.py"])

    def test_each_directory_listing_call_selects_the_test(self) -> None:
        for call in ("glob", "rglob", "iterdir", "listdir", "walk"):
            with self.subTest(call=call):
                self.write("alpha.py")
                self.write("test_alpha.py", "import alpha\n")
                self.write("test_meta.py", f"x = Path('scripts').{call}()\n")
                self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py", "test_meta.py"])

    def test_each_dynamic_import_call_selects_the_test(self) -> None:
        for call in ("import_module", "__import__"):
            with self.subTest(call=call):
                self.write("alpha.py")
                self.write("test_alpha.py", "import alpha\n")
                self.write("test_dyn.py", f"m = {call}(name)\n")
                self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py", "test_dyn.py"])

    def test_a_name_that_merely_ends_in_a_call_name_does_not_select_a_test(self) -> None:
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_near.py", "x = Path('scripts').myglob()\ny = myimport_module(name)\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py"])

    def test_the_directory_name_alone_does_not_select_a_test(self) -> None:
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_name.py", "DIR = 'scripts'\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py"])

    def test_a_non_python_file_named_like_a_test_is_not_a_test(self) -> None:
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_notes.md", "alpha\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py"])

    def test_a_name_that_merely_contains_a_script_name_does_not_name_it(self) -> None:
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_near.py", "import alphabet\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py"])

    def test_a_listing_of_a_directory_whose_name_contains_the_scripts_name_does_not_select_a_test(self) -> None:
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_near.py", "x = Path('myscripts').glob('*')\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py"])

    def test_a_listing_of_a_directory_whose_name_starts_with_the_scripts_name_does_not_select_a_test(self) -> None:
        """Guard: red if the directory name loses its trailing boundary."""
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_near.py", "x = Path('scriptsdir').glob('*')\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py"])

    def test_a_test_naming_only_a_longer_word_ending_in_the_scripts_name_is_not_selected(self) -> None:
        """Red if the stem pattern loses its leading word boundary."""
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_near.py", "import xalpha\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py"])

    def test_a_listing_call_on_the_line_after_the_directory_name_selects_the_test(self) -> None:
        """Red if the one-line lookback to the previous line is dropped."""
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_list.py", "root = Path('scripts')\nfiles = root.glob('*.py')\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py", "test_list.py"])

    def test_a_chain_of_dependents_selects_the_test_of_the_far_end(self) -> None:
        """Red if the closure admits a dependent only when it names every member (any -> all)."""
        self.write("a.py")
        self.write("b.py", "import a\n")
        self.write("c.py", "import b\n")
        self.write("test_a.py", "import a\n")
        self.write("test_c.py", "import c\n")
        self.assertEqual(self.select("a.py")[0], ["test_a.py", "test_c.py"])

    def test_a_listing_through_an_upper_case_constant_selects_the_test(self) -> None:
        """Guard: red if the directory name is matched case-sensitively or only as a whole word."""
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_scan.py", 'paths = sorted(_SCRIPTS_DIR.glob("*.py"))\n')
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py", "test_scan.py"])

    def test_a_whole_tree_scanner_is_always_selected(self) -> None:
        """Guard: red if the named scanners are dropped from the always-chosen set."""
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_hooks_make_no_network_call.py", "x = 1\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py", "test_hooks_make_no_network_call.py"])

    def test_a_listing_of_another_directory_does_not_add_a_test(self) -> None:
        self.write("alpha.py")
        self.write("test_alpha.py", "import alpha\n")
        self.write("test_docs.py", "files = Path('docs').glob('*.md')\n")
        self.assertEqual(self.select("alpha.py")[0], ["test_alpha.py"])


class RunBehaviour(unittest.TestCase):
    def setUp(self) -> None:
        # These tests mock the runner and would otherwise store passes for the real tree; the cache has its own tests.
        patcher = mock.patch.object(select_guard_tests, "open_cache", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("PRE_COMMIT_FROM_REF", "PRE_COMMIT_TO_REF"):
            os.environ.pop(name, None)

    def run_main(self, files: list[str], select_result, codes: list[int] | None = None, deleted: list[str] | None = None, ref_deleted: list[str] | None = None):
        calls: list[list[str]] = []
        codes = list(codes or [0])

        def fake_run(args: list[str]) -> int:
            calls.append(args)
            return codes.pop(0) if codes else 0

        patched = (
            mock.patch.object(select_guard_tests, "select", side_effect=select_result)
            if isinstance(select_result, BaseException)
            else mock.patch.object(select_guard_tests, "select", return_value=select_result)
        )
        with (
            patched,
            mock.patch.object(select_guard_tests, "staged_deletions", return_value=deleted or []),
            mock.patch.object(select_guard_tests, "ref_deletions", return_value=ref_deleted or []),
            mock.patch.object(select_guard_tests, "_run", side_effect=fake_run),
            mock.patch("builtins.print"),
        ):
            status = select_guard_tests.main(["-s", "scripts", "-p", "test_*.py", "--", *files])
        return status, calls

    def test_a_deletion_between_refs_runs_the_full_suite(self) -> None:
        """Red if `main` stops reading `ref_deletions`."""
        status, calls = self.run_main(["scripts/a.py"], (["test_a.py"], "static name map"), ref_deleted=["scripts/gone.sh"])
        self.assertEqual(calls, [["-s", "scripts", "-p", "test_*.py"]])
        self.assertEqual(status, 0)

    def test_a_failing_ref_deletion_lookup_runs_the_full_suite(self) -> None:
        with (
            mock.patch.object(select_guard_tests, "staged_deletions", return_value=[]),
            mock.patch.object(select_guard_tests, "ref_deletions", side_effect=subprocess.CalledProcessError(128, "git")),
            mock.patch.object(select_guard_tests, "select", return_value=(["test_a.py"], "x")),
            mock.patch.object(select_guard_tests, "_run", return_value=0) as run,
            mock.patch("builtins.print"),
        ):
            select_guard_tests.main(["-s", "scripts", "-p", "test_*.py", "--", "scripts/a.py"])
        run.assert_called_once_with(["-s", "scripts", "-p", "test_*.py"])

    def test_a_failing_full_suite_run_fails_the_hook(self) -> None:
        """Red if the full-suite branch stops returning the runner's status (for example `_run(args); return 0`)."""
        status, calls = self.run_main(["scripts/a.py"], (None, "why"), [3])
        self.assertEqual(calls, [["-s", "scripts", "-p", "test_*.py"]])
        self.assertEqual(status, 3)

    def test_a_mapper_error_runs_the_full_suite(self) -> None:
        status, calls = self.run_main(["scripts/a.py"], RuntimeError("boom"))
        self.assertEqual(calls, [["-s", "scripts", "-p", "test_*.py"]])
        self.assertEqual(status, 0)

    def test_a_staged_deletion_under_the_scripts_directory_runs_the_full_suite(self) -> None:
        status, calls = self.run_main(["scripts/a.py"], (["test_a.py"], "static name map"), deleted=["scripts/gone.sh"])
        self.assertEqual(calls, [["-s", "scripts", "-p", "test_*.py"]])
        self.assertEqual(status, 0)

    def test_a_staged_deletion_outside_the_scripts_directory_runs_the_full_suite(self) -> None:
        """Guard: red if the lookup is limited to the scripts directory again."""
        status, calls = self.run_main(["scripts/a.py"], (["test_a.py"], "static name map"), deleted=[".forge/coordinator-core.md"])
        self.assertEqual(calls, [["-s", "scripts", "-p", "test_*.py"]])
        self.assertEqual(status, 0)

    def test_a_staged_deletion_names_the_deleted_path_as_the_reason(self) -> None:
        with (
            mock.patch.object(select_guard_tests, "staged_deletions", return_value=["scripts/gone.sh"]),
            mock.patch.object(select_guard_tests, "select", return_value=(["test_a.py"], "x")),
            mock.patch.object(select_guard_tests, "_run", return_value=0),
            mock.patch("builtins.print") as printed,
        ):
            select_guard_tests.main(["-s", "scripts", "-p", "test_*.py", "--", "scripts/a.py"])
        printed.assert_called_once_with("guard-script-tests: full suite (scripts/gone.sh is deleted)", flush=True)

    def test_a_failing_deletion_lookup_runs_the_full_suite(self) -> None:
        with (
            mock.patch.object(select_guard_tests, "staged_deletions", side_effect=subprocess.CalledProcessError(128, "git")),
            mock.patch.object(select_guard_tests, "select", return_value=(["test_a.py"], "x")),
            mock.patch.object(select_guard_tests, "_run", return_value=0) as run,
            mock.patch("builtins.print"),
        ):
            select_guard_tests.main(["-s", "scripts", "-p", "test_*.py", "--", "scripts/a.py"])
        run.assert_called_once_with(["-s", "scripts", "-p", "test_*.py"])

    def test_an_undecodable_file_runs_the_full_suite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            scripts.mkdir()
            (scripts / "alpha.py").write_bytes(b"\xff\xfe\x00bad")
            (scripts / "test_alpha.py").write_text("import alpha\n", encoding="utf-8")
            with self.assertRaises(UnicodeDecodeError):
                select_guard_tests.select([f"{scripts.as_posix()}/alpha.py"], scripts)
        status, calls = self.run_main(["scripts/a.py"], UnicodeDecodeError("utf-8", b"", 0, 1, "bad"))
        self.assertEqual(calls, [["-s", "scripts", "-p", "test_*.py"]])

    def test_a_scoped_run_hands_every_selected_file_to_one_runner_call(self) -> None:
        """Guard: red if the chosen files run one runner call each, which cannot run them in parallel."""
        status, calls = self.run_main(["scripts/a.py"], (["test_a.py", "test_b.py"], "static name map"), [0])
        self.assertEqual(calls, [["-s", "scripts", "-p", "test_a.py", "-p", "test_b.py"]])
        self.assertEqual(status, 0)

    def test_a_failing_scoped_run_fails_the_hook(self) -> None:
        status, calls = self.run_main(["scripts/a.py"], (["test_a.py", "test_b.py"], "x"), [1])
        self.assertEqual(len(calls), 1)
        self.assertEqual(status, 1)

    def test_a_selected_file_that_finds_no_tests_fails_the_hook(self) -> None:
        status, _ = self.run_main(["scripts/a.py"], (["test_a.py"], "x"), [5])
        self.assertEqual(status, 1)

    def test_the_runner_is_started_with_this_interpreter_and_the_given_arguments(self) -> None:
        with mock.patch.object(select_guard_tests.subprocess, "run") as run:
            run.return_value.returncode = 3
            self.assertEqual(select_guard_tests._run(["-s", "d", "-p", "x"]), 3)
        run.assert_called_once_with(
            [sys.executable, str(select_guard_tests.RUNNER), "-s", "d", "-p", "x"], check=False
        )

    def test_the_record_line_says_which_run_it_is(self) -> None:
        with mock.patch.object(select_guard_tests, "staged_deletions", return_value=[]), \
                mock.patch.object(select_guard_tests, "ref_deletions", return_value=[]), \
                mock.patch.object(select_guard_tests, "select", return_value=(None, "why")), \
                mock.patch.object(select_guard_tests, "_run", return_value=0), mock.patch("builtins.print") as out:
            select_guard_tests.main(["-s", "scripts", "-p", "p", "--", "x"])
        self.assertEqual(out.call_args_list[0].args[0], "guard-script-tests: full suite (why)")
        with mock.patch.object(select_guard_tests, "staged_deletions", return_value=[]), \
                mock.patch.object(select_guard_tests, "ref_deletions", return_value=[]), \
                mock.patch.object(select_guard_tests, "select", return_value=(["test_a.py"], "r")), \
                mock.patch.object(select_guard_tests, "_run", return_value=5), mock.patch("builtins.print") as out:
            select_guard_tests.main(["-s", "scripts", "-p", "p", "--", "x"])
        self.assertEqual(out.call_args_list[0].args[0], "guard-script-tests: scoped to 1 files (test_a.py)")
        self.assertEqual(out.call_args_list[1].args[0], "guard-script-tests: scoped run exited 5 (found no tests)")

    def test_the_script_runs_as_a_program(self) -> None:
        result = subprocess.run(
            [sys.executable, str(Path(select_guard_tests.__file__)), "-s", "scripts"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 2)

    def test_missing_separator_is_an_error(self) -> None:
        with mock.patch("builtins.print"), mock.patch.object(sys, "stderr"):
            self.assertEqual(select_guard_tests.main(["-s", "scripts"]), 2)


class StagedDeletions(unittest.TestCase):
    def test_deleted_and_renamed_away_paths_anywhere_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
            subprocess.run([*git, "init", "-q"], cwd=tmp, check=True, capture_output=True)
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "other").mkdir()
            for name in ("scripts/gone.sh", "scripts/kept.py", "scripts/old.py", "other/gone.txt"):
                (root / name).write_text("x\n", encoding="utf-8")
            subprocess.run([*git, "add", "-A"], cwd=tmp, check=True, capture_output=True)
            subprocess.run([*git, "commit", "-q", "-m", "seed"], cwd=tmp, check=True, capture_output=True)
            subprocess.run([*git, "rm", "-q", "scripts/gone.sh", "other/gone.txt"], cwd=tmp, check=True, capture_output=True)
            subprocess.run([*git, "mv", "scripts/old.py", "scripts/new.py"], cwd=tmp, check=True, capture_output=True)
            (root / "scripts/kept.py").write_text("y\n", encoding="utf-8")
            subprocess.run([*git, "add", "-A"], cwd=tmp, check=True, capture_output=True)
            original = select_guard_tests.subprocess.run
            with mock.patch.object(select_guard_tests.subprocess, "run", side_effect=lambda *a, **k: original(*a, **{**k, "cwd": tmp})):
                self.assertEqual(select_guard_tests.staged_deletions(), ["other/gone.txt", "scripts/gone.sh", "scripts/old.py"])


class ThrowawayGit(unittest.TestCase):
    """A real repository with one seed commit holding `scripts/gone.sh` and `scripts/kept.py`."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.git("init", "-q")
        (self.root / "scripts").mkdir()
        for name in ("scripts/gone.sh", "scripts/kept.py"):
            (self.root / name).write_text("x\n", encoding="utf-8")
        self.commit("seed")
        previous = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("PRE_COMMIT_FROM_REF", "PRE_COMMIT_TO_REF", "GIT_INDEX_FILE", "GIT_DIR"):
            os.environ.pop(name, None)

    def git(self, *args: str) -> str:
        base = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        return subprocess.run([*base, *args], cwd=self.root, capture_output=True, text=True, check=True, env=clean_git_env()).stdout.strip()

    def refs(self, start: str, end: str) -> None:
        os.environ["PRE_COMMIT_FROM_REF"], os.environ["PRE_COMMIT_TO_REF"] = start, end

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")


class RefDeletions(ThrowawayGit):
    def test_without_a_ref_pair_nothing_is_read(self) -> None:
        """Red if the guard on the pair is dropped: an unset variable would reach git as the string `None`, and raise."""
        self.assertEqual(select_guard_tests.ref_deletions(), [])

    def test_one_ref_alone_reads_nothing(self) -> None:
        for name in ("PRE_COMMIT_FROM_REF", "PRE_COMMIT_TO_REF"):
            with self.subTest(only=name), mock.patch.dict(os.environ, {name: "HEAD"}):
                self.assertEqual(select_guard_tests.ref_deletions(), [])

    def test_an_empty_ref_reads_nothing(self) -> None:
        self.refs("HEAD", "")
        self.assertEqual(select_guard_tests.ref_deletions(), [])

    def test_a_from_ref_to_ref_pair_reports_only_the_paths_deleted_between_them(self) -> None:
        start = self.git("rev-parse", "HEAD")
        (self.root / "scripts/gone.sh").unlink()
        (self.root / "scripts/added.py").write_text("y\n", encoding="utf-8")
        (self.root / "scripts/kept.py").write_text("z\n", encoding="utf-8")
        end = self.commit("delete one, add one, edit one")
        self.refs(start, end)
        self.assertEqual(select_guard_tests.ref_deletions(), ["scripts/gone.sh"])

    def test_a_file_only_the_from_side_added_is_no_deletion(self) -> None:
        """Red if the range is two dots: a file added on the from side after the merge base would read as deleted."""
        base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "side")
        (self.root / "scripts/side.py").write_text("s\n", encoding="utf-8")
        side = self.commit("side")
        self.git("checkout", "-q", base)
        (self.root / "scripts/main.py").write_text("m\n", encoding="utf-8")
        main = self.commit("main")
        self.refs(side, main)
        self.assertEqual(select_guard_tests.ref_deletions(), [])


class RefDeletionLookupFailures(ThrowawayGit):
    """A failed lookup must raise, so `main` widens to the full suite; red if `check=True` is dropped."""

    def test_a_ref_pair_with_no_merge_base_raises(self) -> None:
        base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--orphan", "unrelated")
        (self.root / "scripts/gone.sh").unlink()
        (self.root / "scripts/kept.py").unlink()
        (self.root / "other.txt").write_text("o\n", encoding="utf-8")
        orphan = self.commit("unrelated history")
        self.refs(base, orphan)
        with self.assertRaises(subprocess.CalledProcessError):
            select_guard_tests.ref_deletions()

    def test_an_unknown_ref_raises(self) -> None:
        self.refs("no-such-ref", "HEAD")
        with self.assertRaises(subprocess.CalledProcessError):
            select_guard_tests.ref_deletions()


    def test_a_range_naming_a_file_still_fails_on_unknown_refs(self) -> None:
        """Red if the trailing `--` is dropped: an unknown range that matches a file name would be read as a path and exit 0."""
        (self.root / "nope...HEAD").write_text("x\n", encoding="utf-8")
        self.refs("nope", "HEAD")
        with self.assertRaises(subprocess.CalledProcessError):
            select_guard_tests.ref_deletions()

    def test_a_ref_starting_with_a_dash_raises(self) -> None:
        """Red if the flag check is dropped: `--output=` would be read by git as an option and the lookup would narrow silently."""
        for value in ("--output=out.txt", "-Sx"):
            for pair in ((value, "HEAD"), ("HEAD", value)):
                with self.subTest(pair=pair):
                    self.refs(*pair)
                    with self.assertRaises(ValueError):
                        select_guard_tests.ref_deletions()
        self.assertFalse((self.root / "out.txt").exists())

    def test_a_leaked_git_dir_does_not_redirect_the_lookup(self) -> None:
        """Red if `clean_git_env` is not applied: a hook's leaked GIT_DIR would point the diff at another repository."""
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        subprocess.run(["git", "init", "-q", other.name], check=True, capture_output=True, env=clean_git_env())
        (self.root / "scripts/gone.sh").unlink()
        self.git("add", "-A")
        os.environ["GIT_DIR"] = str(Path(other.name) / ".git")
        self.assertEqual(select_guard_tests.staged_deletions(), ["scripts/gone.sh"])


class StagedDeletionsInATemporaryIndex(ThrowawayGit):
    def test_a_deletion_staged_only_in_the_index_git_points_the_hook_at_is_reported(self) -> None:
        """Red if `GIT_INDEX_FILE` is no longer kept: the real index holds no deletion, only the temporary one does."""
        temporary = self.root / "temporary-index"
        shutil.copyfile(self.root / ".git" / "index", temporary)
        env = {**clean_git_env(), "GIT_INDEX_FILE": str(temporary)}
        subprocess.run(["git", "rm", "-q", "--cached", "scripts/gone.sh"], cwd=self.root, check=True, env=env, capture_output=True)
        os.environ["GIT_INDEX_FILE"] = str(temporary)
        self.assertEqual(select_guard_tests.staged_deletions(), ["scripts/gone.sh"])


class HookShape(unittest.TestCase):
    def test_the_guard_script_hook_runs_the_selector_serially_with_filenames(self) -> None:
        """Red if either config drops the selector, `pass_filenames: true` or `require_serial: true`."""
        for config in CONFIGS:
            if not config.exists():
                continue
            text = config.read_text(encoding="utf-8")
            block = re.search(r"- id: guard-script-tests\n(.*?)(?=\n\s*#|\n      - id:)", text, re.S)
            with self.subTest(config=config.name):
                self.assertIsNotNone(block)
                body = block.group(1)
                self.assertRegex(body, r"entry:.*select_guard_tests\.py -s scripts -p 'test_\*\.py' --")
                self.assertIn("pass_filenames: true", body)
                self.assertIn("require_serial: true", body)


if __name__ == "__main__":
    unittest.main()
