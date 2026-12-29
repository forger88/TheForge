import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from unittest import mock
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import forge_values  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402


class ForgeValuesTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, text: str) -> None:
        (self.root / "forge-values.yml").write_text(text)

    def test_an_absent_file_reads_as_empty_and_the_single_role(self) -> None:
        self.assertEqual(forge_values.read_values(self.root), {})
        self.assertEqual(forge_values.role(self.root), "single")

    def test_an_absent_file_raises_only_when_required(self) -> None:
        with self.assertRaises(FileNotFoundError):
            forge_values.read_values(self.root, required=True)

    def test_an_absent_role_key_is_single(self) -> None:
        self.write("repo_name: 'x'\n")
        self.assertEqual(forge_values.role(self.root), "single")

    def test_each_known_role_is_read(self) -> None:
        for name in ("single", "primary", "companion"):
            with self.subTest(name=name):
                self.write(f"role: '{name}'\n")
                self.assertEqual(forge_values.role(self.root), name)

    def test_an_unknown_role_raises(self) -> None:
        self.write("role: 'primry'\n")
        with self.assertRaises(ValueError):
            forge_values.role(self.root)

    def test_quoting_is_read_back(self) -> None:
        self.write(
            "# a comment\n\nsingle: 'a b'\ndoubled: 'it''s'\ndq: \"x y\"\nbare: 12\nempty: ''\n"
        )
        self.assertEqual(
            forge_values.read_values(self.root),
            {"single": "a b", "doubled": "it's", "dq": "x y", "bare": "12", "empty": ""},
        )

    def test_a_value_may_hold_a_colon(self) -> None:
        self.write("test_command: 'python3 -m x: y'\n")
        self.assertEqual(forge_values.read_values(self.root)["test_command"], "python3 -m x: y")

    def test_whitespace_around_a_value_is_dropped_and_the_value_is_not_split(self) -> None:
        self.write("a:\t'x'\t\nb:   'y'   \nc: two words  \n")
        self.assertEqual(forge_values.read_values(self.root), {"a": "x", "b": "y", "c": "two words"})

    def test_a_lone_or_unbalanced_quote_is_kept_as_it_is(self) -> None:
        self.write("a: '\nb: x'\nc: 'x\nd: \"\ne: x\"\nf: \"x\n")
        self.assertEqual(
            forge_values.read_values(self.root),
            {"a": "'", "b": "x'", "c": "'x", "d": '"', "e": 'x"', "f": '"x'},
        )

    def test_a_key_may_start_with_a_capital_or_an_underscore(self) -> None:
        self.write("Key_1: 'a'\n_k: 'b'\n")
        self.assertEqual(forge_values.read_values(self.root), {"Key_1": "a", "_k": "b"})

    def test_a_line_that_is_not_a_key_is_ignored(self) -> None:
        self.write("  indented: 'x'\n- item\n1bad: 'x'\ngood: 'y'\n")
        self.assertEqual(forge_values.read_values(self.root), {"good": "y"})

    def test_a_rendered_values_file_round_trips(self) -> None:
        # The template writes each value as `key: '<value with quotes doubled>'`.
        value = "pytest -k 'a and b'"
        self.write("role: 'single'\ntest_command: '" + value.replace("'", "''") + "'\n")
        self.assertEqual(forge_values.read_values(self.root)["test_command"], value)


class RepoRefProblemTests(unittest.TestCase):
    def test_a_well_formed_reference_has_no_problem(self) -> None:
        for repo in ("Ab/Cd", "o0/n9", "o_/n_", "o./n.", "o-/n-", "a/b", "0/0"):
            with self.subTest(repo=repo):
                self.assertIsNone(forge_values.repo_ref_problem(repo))

    def test_shape_failures(self) -> None:
        for repo in ("", "acme", "a/b/c", "/y", "a/", "a/b/"):
            with self.subTest(repo=repo):
                self.assertEqual(forge_values.repo_ref_problem(repo), "must be owner/name")

    def test_character_failures(self) -> None:
        for repo in ("a b/c", "a/b c", "a/b;x", "a/b\n", "\na/b", " a/b", "é/b"):
            with self.subTest(repo=repo):
                self.assertIn("character outside", forge_values.repo_ref_problem(repo) or "")

    def test_a_leading_dot_or_dash_is_refused_in_either_part(self) -> None:
        for repo in ("-x/y", "x/-y", ".x/y", "x/.y", "a/.."):
            with self.subTest(repo=repo):
                self.assertIn("starts with", forge_values.repo_ref_problem(repo) or "")

    def test_two_dots_anywhere_are_refused(self) -> None:
        for repo in ("a../b", "a/b..c"):
            with self.subTest(repo=repo):
                self.assertIn("'..'", forge_values.repo_ref_problem(repo) or "")


class PrimaryRootTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "companion"
        self.root.mkdir()
        (self.root / "forge-values.yml").write_text("role: 'companion'\nprimary_path: '../primary'\n")

    def test_primary_path_is_resolved_from_the_repo_root(self) -> None:
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop("FORGE_PRIMARY_ROOT", None)
            self.assertEqual(forge_values.primary_root(self.root), self.root.parent / "primary")

    def test_the_environment_variable_overrides_primary_path(self) -> None:
        with mock.patch.dict(os.environ, {"FORGE_PRIMARY_ROOT": str(self.root.parent / "elsewhere")}):
            self.assertEqual(forge_values.primary_root(self.root), self.root.parent / "elsewhere")

    def test_an_empty_environment_variable_is_not_an_override(self) -> None:
        with mock.patch.dict(os.environ, {"FORGE_PRIMARY_ROOT": ""}):
            self.assertEqual(forge_values.primary_root(self.root), self.root.parent / "primary")

    def test_primary_path_is_read_from_values_root_but_resolved_against_root(self) -> None:
        values = self.root.parent / "main-values"
        values.mkdir()
        (values / "forge-values.yml").write_text("role: 'companion'\nprimary_path: '../from-main'\n")
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop("FORGE_PRIMARY_ROOT", None)
            self.assertEqual(forge_values.primary_root(self.root, values), self.root.parent / "from-main")

    def test_the_environment_variable_still_wins_over_values_root(self) -> None:
        values = self.root.parent / "main-values"
        values.mkdir()
        (values / "forge-values.yml").write_text("role: 'companion'\nprimary_path: '../from-main'\n")
        with mock.patch.dict(os.environ, {"FORGE_PRIMARY_ROOT": str(self.root.parent / "elsewhere")}):
            self.assertEqual(forge_values.primary_root(self.root, values), self.root.parent / "elsewhere")

    def test_no_primary_path_and_no_variable_raises(self) -> None:
        (self.root / "forge-values.yml").write_text("role: 'companion'\n")
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop("FORGE_PRIMARY_ROOT", None)
            with self.assertRaises(ValueError):
                forge_values.primary_root(self.root)


class PrimaryRootFromAWorktreeTests(unittest.TestCase):
    def git(self, cwd: Path, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args], cwd=cwd, env=clean_git_env(), check=True, capture_output=True)

    def test_the_fixture_keeps_the_runners_git_config_over_a_hostile_home_one(self) -> None:
        # Guard: red if the fixture strips GIT_CONFIG_GLOBAL, which exposes the machine's own config (here a signing setup that fails every commit).
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            home = base / "home"
            home.mkdir()
            (home / ".gitconfig").write_text("[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = /nonexistent-gpg\n")
            (base / "runner.gitconfig").write_text("[init]\n\tdefaultBranch = main\n")
            tree = base / "tree"
            tree.mkdir()
            with mock.patch.dict(os.environ, {"HOME": str(home), "GIT_CONFIG_GLOBAL": str(base / "runner.gitconfig")}):
                self.git(tree, "init", "-q")
                self.git(tree, "commit", "-q", "--allow-empty", "-m", "x")

    def test_a_linked_worktree_that_is_not_a_sibling_resolves_the_same_primary(self) -> None:
        # Guard: red if primary_path is resolved against the worktree's own root, which sits elsewhere than the main tree.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            main = base / "companion"
            main.mkdir()
            self.git(main, "init", "-q", "-b", "main")
            (main / "forge-values.yml").write_text("role: 'companion'\nprimary_path: '../primary'\n")
            self.git(main, "add", "-A")
            self.git(main, "commit", "-q", "-m", "x")
            for linked in (main / ".harness" / "wt", base / "far" / "wt"):
                with self.subTest(linked=linked.relative_to(base).as_posix()):
                    self.git(main, "worktree", "add", "-q", "-b", f"b-{linked.name}-{linked.parent.name}", str(linked))
                    with mock.patch.dict(os.environ, clear=False):
                        os.environ.pop("FORGE_PRIMARY_ROOT", None)
                        self.assertEqual(forge_values.primary_root(linked), base / "primary")
                        self.assertEqual(forge_values.main_working_tree(linked), main)

    def test_an_inherited_git_dir_does_not_redirect_the_main_tree_lookup(self) -> None:
        # Guard: red if `clean_git_env` is dropped; a hook's inherited GIT_DIR would resolve against another repository.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            main, other = base / "companion", base / "other"
            for tree in (main, other):
                tree.mkdir()
                self.git(tree, "init", "-q", "-b", "main")
            with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git"), "GIT_COMMON_DIR": str(other / ".git")}):
                self.assertEqual(forge_values.main_working_tree(main), main)

    def test_the_main_tree_itself_resolves_from_any_working_directory(self) -> None:
        # Guard: red if `--path-format=absolute` is dropped, which makes git answer `.git` relative to its own cwd.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            main = base / "companion"
            main.mkdir()
            self.git(main, "init", "-q", "-b", "main")
            (main / "forge-values.yml").write_text("role: 'companion'\nprimary_path: '../primary'\n")
            with mock.patch.dict(os.environ, clear=False):
                os.environ.pop("FORGE_PRIMARY_ROOT", None)
                self.assertEqual(forge_values.primary_root(main), base / "primary")

    def test_a_git_dir_not_named_dot_git_falls_back_to_the_root(self) -> None:
        # Guard: red if the `.git` name check goes, which would resolve against a detached git dir's parent.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            tree = base / "tree"
            tree.mkdir()
            self.git(tree, "init", "-q", "-b", "main", "--separate-git-dir", str(base / "gitdir"))
            self.assertEqual(forge_values.main_working_tree(tree), tree)

    def test_a_git_that_cannot_run_falls_back_to_the_root(self) -> None:
        # Guard: red if either failure escapes, or the fallback stops returning the root.
        for failure in (OSError("no git"), subprocess.TimeoutExpired("git", 30)):
            with self.subTest(failure=type(failure).__name__), mock.patch.object(forge_values.subprocess, "run", side_effect=failure):
                self.assertEqual(forge_values.main_working_tree(Path("/some/root")), Path("/some/root"))

    def test_a_directory_outside_git_resolves_against_itself(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "plain"
            root.mkdir()
            self.assertEqual(forge_values.main_working_tree(root), root)


class DonatedPathsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.primary = Path(tmp.name)
        (self.primary / ".forge").mkdir()

    def write(self, text: str) -> None:
        (self.primary / ".forge" / "donated-files.txt").write_text(text)

    def test_paths_are_returned_in_order_and_comments_are_skipped(self) -> None:
        self.write("# why\n.pre-commit-config.yaml\nscripts/a.py\n")
        self.assertEqual(forge_values.donated_paths(self.primary), [".pre-commit-config.yaml", "scripts/a.py"])

    def test_donated_paths_refuses_parent_segments(self) -> None:
        for line in ("../x", "scripts/../x", "a/..", "scripts\\..\\x"):
            with self.subTest(line=line):
                self.write(line + "\n")
                with self.assertRaisesRegex(ValueError, "parent segment"):
                    forge_values.donated_paths(self.primary)

    def test_a_name_that_only_contains_two_dots_is_allowed(self) -> None:
        self.write("scripts/a..b.py\n")
        self.assertEqual(forge_values.donated_paths(self.primary), ["scripts/a..b.py"])

    def test_donated_paths_refuses_absolute_paths(self) -> None:
        for line in ("/etc/passwd", "\\\\share\\x", "C:/x", "c:x"):
            with self.subTest(line=line):
                self.write(line + "\n")
                with self.assertRaisesRegex(ValueError, "absolute path"):
                    forge_values.donated_paths(self.primary)

    def test_donated_paths_refuses_blank_lines(self) -> None:
        for text in ("a\n\nb\n", "a\n   \nb\n", "\na\n"):
            with self.subTest(text=text):
                self.write(text)
                with self.assertRaisesRegex(ValueError, "blank line"):
                    forge_values.donated_paths(self.primary)

    def test_donated_paths_refuses_surrounding_space_and_duplicates(self) -> None:
        self.write("a \n")
        with self.assertRaisesRegex(ValueError, "space"):
            forge_values.donated_paths(self.primary)
        self.write("a\nb\na\n")
        with self.assertRaisesRegex(ValueError, "listed twice"):
            forge_values.donated_paths(self.primary)

    def test_an_absent_list_raises_rather_than_returning_a_default(self) -> None:
        with self.assertRaises(FileNotFoundError):
            forge_values.donated_paths(self.primary)


class ParseDonatedTests(unittest.TestCase):
    """`parse_donated` is the one validator, used on a list's text by the donation and the overrides-log check."""

    def test_it_reads_text_in_order_and_skips_comments(self) -> None:
        self.assertEqual(forge_values.parse_donated("# why\nscripts/b.py\nscripts/a.py\n"), ["scripts/b.py", "scripts/a.py"])

    def test_it_keeps_every_refusal_of_donated_paths(self) -> None:
        refused = {
            "a blank line": "scripts/a.py\n\nscripts/b.py\n",
            "a parent segment": "scripts/../a.py\n",
            "an absolute path": "/etc/a.py\n",
            "a drive path": "C:/a.py\n",
            "surrounding space": " scripts/a.py\n",
            "a duplicate": "scripts/a.py\nscripts/a.py\n",
        }
        for name, text in refused.items():
            with self.subTest(name):
                with self.assertRaises(ValueError):
                    forge_values.parse_donated(text)

    def test_donated_paths_is_parse_donated_of_the_primarys_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".forge").mkdir()
            (Path(tmp) / ".forge" / "donated-files.txt").write_text("scripts/a.py\n")
            self.assertEqual(forge_values.donated_paths(Path(tmp)), forge_values.parse_donated("scripts/a.py\n"))


class ParseDonatedListTests(unittest.TestCase):
    """A `!` line withdraws a path; it is validated like a listed path and never reaches `parse_donated`."""

    TEXT = "# why\nscripts/a.py\n!.github/workflows/lint.yml\n"

    def test_it_splits_donated_from_withdrawn(self) -> None:
        self.assertEqual(forge_values.parse_donated_list(self.TEXT), (["scripts/a.py"], [".github/workflows/lint.yml"]))

    def test_parse_donated_never_returns_a_withdrawn_line(self) -> None:
        self.assertEqual(forge_values.parse_donated(self.TEXT), ["scripts/a.py"])

    def test_a_withdrawn_path_gets_every_refusal_a_listed_path_gets(self) -> None:
        refused = {
            "a parent segment": "!scripts/../a.py\n",
            "an absolute path": "!/etc/a.py\n",
            "a drive path": "!C:/a.py\n",
            "an empty path": "!\n",
            "space after the bang": "! scripts/a.py\n",
            "a duplicate withdrawal": "!scripts/a.py\n!scripts/a.py\n",
            "listed and withdrawn": "scripts/a.py\n!scripts/a.py\n",
            "withdrawn then listed": "!scripts/a.py\nscripts/a.py\n",
        }
        for name, text in refused.items():
            with self.subTest(name):
                with self.assertRaises(ValueError):
                    forge_values.parse_donated_list(text)

    def test_withdrawn_paths_reads_the_primarys_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".forge").mkdir()
            (Path(tmp) / ".forge" / "donated-files.txt").write_text(self.TEXT)
            self.assertEqual(forge_values.withdrawn_paths(Path(tmp)), [".github/workflows/lint.yml"])


class ModeSwitchTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def register(self, companions: list[dict[str, object]]) -> None:
        (self.root / "forge-companions.json").write_text(json.dumps({"companions": companions}))

    def test_no_registry_and_an_empty_registry_allow_the_switch(self) -> None:
        self.assertIsNone(forge_values.check_mode_switch(self.root))
        self.register([])
        self.assertIsNone(forge_values.check_mode_switch(self.root))

    def test_a_registered_companion_refuses_the_switch_and_says_to_retire_it(self) -> None:
        self.register([{"repo": "o/c", "path": "../c", "active": True}])
        refusal = forge_values.check_mode_switch(self.root)
        self.assertIsNotNone(refusal)
        self.assertIn("retire the companions first", refusal or "")
        self.assertEqual(forge_values.registered_companions(self.root)[0]["repo"], "o/c")

    def test_the_command_exits_non_zero_only_when_a_companion_is_registered(self) -> None:
        cwd = Path.cwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.root)
        self.assertEqual(forge_values.main(["check-mode-switch"]), 0)
        self.register([{"repo": "o/c", "path": "../c", "active": False}])
        self.assertEqual(forge_values.main(["check-mode-switch"]), 1)
        self.assertEqual(forge_values.main([]), 2)

    def test_run_as_a_script_the_check_exits_with_the_same_codes(self) -> None:
        script = Path(forge_values.__file__)
        run = lambda: subprocess.run([sys.executable, "-I", str(script), "check-mode-switch"], cwd=self.root, capture_output=True, text=True)  # noqa: E731
        self.assertEqual(run().returncode, 0)
        self.register([{"repo": "o/c", "path": "../c", "active": True}])
        result = run()
        self.assertEqual(result.returncode, 1)
        self.assertIn("retire the companions first", result.stderr)


class CommandTests(unittest.TestCase):
    """`get`, `get-repo`, `role` and `primary-only`, the commands a donated workflow and a donated hook call."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        cwd = Path.cwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.root)

    def run_script(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-I", str(Path(forge_values.__file__)), *args], cwd=self.root, capture_output=True, text=True)

    def write(self, text: str) -> None:
        (self.root / "forge-values.yml").write_text(text)

    def test_get_prints_the_value_and_fails_for_an_absent_key(self) -> None:
        self.write("test_command: 'make test: all'\n")
        result = self.run_script("get", "test_command")
        self.assertEqual((result.returncode, result.stdout), (0, "make test: all\n"))
        missing = self.run_script("get", "setup_command")
        self.assertEqual(missing.returncode, 1)
        self.assertIn("has no value for setup_command", missing.stderr)

    def test_get_fails_for_an_empty_value(self) -> None:
        self.write("test_command: ''\n")
        self.assertEqual(self.run_script("get", "test_command").returncode, 1)

    def test_primary_only_with_a_missing_executable_exits_127_not_a_traceback(self) -> None:
        self.write("role: 'primary'\n")
        result = self.run_script("primary-only", "no-such-binary-here")
        self.assertEqual(result.returncode, 127)
        self.assertNotIn("Traceback", result.stderr)

    def test_get_repo_prints_a_valid_reference_and_fails_for_an_absent_or_malformed_one(self) -> None:
        self.write("primary_repo: 'acme/primary'\n")
        ok = self.run_script("get-repo", "primary_repo")
        self.assertEqual((ok.returncode, ok.stdout), (0, "acme/primary\n"))
        absent = self.run_script("get-repo", "other")
        self.assertEqual(absent.returncode, 1)
        self.assertIn("has no value for other", absent.stderr)
        for bad in ("a/..", ".x/y", "-x/y", "a/b/c", ""):
            self.write(f"primary_repo: '{bad}'\n")
            result = self.run_script("get-repo", "primary_repo")
            self.assertEqual((result.returncode, result.stdout), (1, ""), bad)
        self.write("primary_repo: 'a/..'\n")
        self.assertIn("is not owner/name", self.run_script("get-repo", "primary_repo").stderr)

    def test_role_prints_the_role_and_is_single_for_an_absent_file_or_key(self) -> None:
        self.assertEqual(self.run_script("role").stdout, "single\n")
        self.write("other: 'x'\n")
        self.assertEqual(self.run_script("role").stdout, "single\n")
        for role in ("single", "primary", "companion"):
            self.write(f"role: '{role}'\n")
            result = self.run_script("role")
            self.assertEqual((result.returncode, result.stdout), (0, f"{role}\n"))

    def test_role_and_primary_only_fail_cleanly_on_an_unknown_role(self) -> None:
        # Guard: red if _cli_role stops catching, which leaves a traceback and no message.
        for value in ("compnion", "Companion"):
            self.write(f"role: '{value}'\n")
            for args in (("role",), ("primary-only", sys.executable, "-c", "print('ran')")):
                result = self.run_script(*args)
                self.assertEqual((result.returncode, result.stdout), (1, ""), (value, args))
                self.assertIn(value, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_role_fails_cleanly_on_an_unreadable_file(self) -> None:
        (self.root / "forge-values.yml").write_bytes(b"\xff\xfe\x00")
        result = self.run_script("role")
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertNotIn("Traceback", result.stderr)

    def test_role_reports_an_unreadable_values_file_without_a_traceback(self) -> None:
        # Guard: red if _cli_role stops catching OSError.
        err = io.StringIO()
        with mock.patch.object(forge_values, "role", side_effect=PermissionError("denied")), contextlib.redirect_stderr(err):
            self.assertEqual(forge_values.main(["role"]), 1)
        self.assertIn("denied", err.getvalue())

    def test_get_with_no_values_file_fails(self) -> None:
        self.assertEqual(self.run_script("get", "test_command").returncode, 1)

    def test_primary_only_runs_the_command_and_returns_its_exit_code_outside_a_companion(self) -> None:
        for role in ("single", "primary"):
            self.write(f"role: '{role}'\n")
            ran = self.run_script("primary-only", sys.executable, "-c", "print('ran')")
            self.assertEqual((ran.returncode, ran.stdout), (0, "ran\n"))
            failed = self.run_script("primary-only", sys.executable, "-c", "raise SystemExit(7)")
            self.assertEqual(failed.returncode, 7)

    def test_primary_only_passes_extra_arguments_to_the_command(self) -> None:
        self.write("role: 'primary'\n")
        ran = self.run_script("primary-only", sys.executable, "-c", "import sys; print(sys.argv[1:])", "a.md", "b.md")
        self.assertEqual(ran.stdout, "['a.md', 'b.md']\n")

    def test_primary_only_does_nothing_in_a_companion(self) -> None:
        self.write("role: 'companion'\n")
        ran = self.run_script("primary-only", sys.executable, "-c", "print('ran'); raise SystemExit(7)")
        self.assertEqual((ran.returncode, ran.stdout), (0, ""))

    def test_primary_only_with_no_command_and_unknown_commands_are_usage_errors(self) -> None:
        self.assertEqual(self.run_script("primary-only").returncode, 2)
        self.assertEqual(self.run_script("nonsense").returncode, 2)
        self.assertEqual(self.run_script("get").returncode, 2)
        self.assertEqual(self.run_script("nonsense", "test_command").returncode, 2)
        self.write("role: 'primary'\n")
        ran = self.run_script("nonsense", sys.executable, "-c", "print('ran')")
        self.assertEqual((ran.returncode, ran.stdout), (2, ""))


class WordLengthTests(unittest.TestCase):
    def test_the_bounds_are_inclusive_and_count_the_space(self) -> None:
        for word in ("ABCDEFGH", "ABCDEFGHIJKLM", "SALT HARBOUR"):
            self.assertEqual(forge_values.word_length_problems("codeword", word), [], word)

    def test_a_word_outside_the_bounds_is_reported_with_its_label_and_length(self) -> None:
        for word in ("ABCDEFG", "ABCDEFGHIJKLMN"):
            problems = forge_values.word_length_problems("codeword", word)
            self.assertEqual(len(problems), 1, word)
            self.assertIn("codeword", problems[0])
            self.assertIn(f"{len(word)} characters", problems[0])


if __name__ == "__main__":
    unittest.main()
