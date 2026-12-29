"""Guard tests for check_donated_files.py: each builds a real primary checkout (with a bare origin) and a companion."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_donated_files  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

DONATED = ["scripts/guard.py", ".claude/hooks/session-start.sh"]
FAILED = check_donated_files.FAILED


def _git(cwd: Path, *args: str) -> str:
    env = clean_git_env()
    done = subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=noreply@anthropic.com", *args],
        cwd=cwd, env=env, capture_output=True, text=True, check=True,
    )
    return done.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.bare = base / "acme" / "primary.git"
        self.bare.parent.mkdir()
        _git(base, "init", "-q", "--bare", "-b", "main", str(self.bare))
        self.primary = base / "primary"
        _git(base, "init", "-q", "-b", "main", str(self.primary))
        _git(self.primary, "remote", "add", "origin", str(self.bare))
        _write(self.primary / "forge-values.yml", "role: 'primary'\n")
        _write(self.primary / ".forge" / "donated-files.txt", "# donated\n" + "\n".join(DONATED) + "\n")
        for name in DONATED:
            _write(self.primary / name, f"content of {name}\n")
        _git(self.primary, "add", "-A")
        _git(self.primary, "commit", "-q", "-m", "primary")
        _git(self.primary, "push", "-q", "origin", "main")
        self.root = base / "companion"
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_repo: 'acme/primary'\nprimary_path: '../primary'\n")
        for name in DONATED:
            _write(self.root / name, f"content of {name}\n")
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("FORGE_PRIMARY_ROOT", None)

    def run_main(self, *args: str) -> tuple[int, list[str]]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = check_donated_files.main(["--root", str(self.root), *args])
        return code, out.getvalue().splitlines()

    def assert_fails(self, text: str, *args: str) -> list[str]:
        code, lines = self.run_main(*args)
        self.assertEqual(code, 1, lines)
        self.assertTrue(lines[0].startswith(FAILED), lines)
        self.assertIn(text, lines[0])
        return lines


class RoleTests(Fixture):
    def test_single_and_primary_roles_pass_silently_even_with_no_primary(self) -> None:
        for role in ("single", "primary"):
            _write(self.root / "forge-values.yml", f"role: '{role}'\n")
            self.assertEqual(self.run_main(), (0, []))
            self.assertEqual(self.run_main("--session-start"), (0, []))

    def test_no_values_file_is_single(self) -> None:
        (self.root / "forge-values.yml").unlink()
        self.assertEqual(self.run_main(), (0, []))

    def test_an_unknown_role_fails_rather_than_passing(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companon'\n")
        self.assert_fails("role must be one of")


class DonatedFileTests(Fixture):
    def test_matching_files_pass_silently(self) -> None:
        self.assertEqual(self.run_main(), (0, []))

    def test_a_differing_file_fails_and_is_listed(self) -> None:
        _write(self.root / "scripts/guard.py", "edited locally\n")
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertEqual(lines[1:], ["  scripts/guard.py"])

    def test_same_size_different_bytes_fails(self) -> None:
        original = (self.root / "scripts/guard.py").read_bytes()
        changed = bytes([original[0] ^ 1]) + original[1:]
        (self.root / "scripts/guard.py").write_bytes(changed)
        for side in (self.primary, self.root):
            os.utime(side / "scripts/guard.py", (1, 1))  # same size and mtime: only the bytes differ
        self.assertEqual(len(changed), len(original))
        self.assertEqual((self.root / "scripts/guard.py").stat().st_size, (self.primary / "scripts/guard.py").stat().st_size)
        self.assert_fails("1 donated file(s) differ")

    def test_every_differing_path_is_listed(self) -> None:
        for name in DONATED:
            _write(self.root / name, "x\n")
        lines = self.assert_fails("2 donated file(s) differ")
        self.assertEqual(lines[1:], [f"  {name}" for name in DONATED])

    def test_a_file_absent_from_the_companion_fails(self) -> None:
        (self.root / "scripts/guard.py").unlink()
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertIn("absent from this repo", lines[1])

    def test_a_donated_file_that_is_a_symlink_in_the_primary_fails_even_when_the_bytes_match(self) -> None:
        target = self.primary.parent / "elsewhere.py"
        target.write_text((self.root / "scripts/guard.py").read_text())
        (self.primary / "scripts/guard.py").unlink()
        (self.primary / "scripts/guard.py").symlink_to(target)
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertIn("scripts/guard.py (a symlink in the primary)", lines[1])

    def test_a_donated_file_under_a_symlinked_directory_in_the_primary_fails(self) -> None:
        real = self.primary / "real-scripts"
        (self.primary / "scripts").rename(real)
        (self.primary / "scripts").symlink_to(real)
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertIn("scripts/guard.py (a symlink in the primary)", lines[1])

    def test_a_donated_file_that_is_a_symlink_in_the_companion_fails_even_when_the_bytes_match(self) -> None:
        target = self.root.parent / "elsewhere.py"
        target.write_text((self.primary / "scripts/guard.py").read_text())
        (self.root / "scripts/guard.py").unlink()
        (self.root / "scripts/guard.py").symlink_to(target)
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertIn("scripts/guard.py (a symlink in this repo)", lines[1])

    def test_a_dangling_symlink_in_the_companion_fails(self) -> None:
        (self.root / "scripts/guard.py").unlink()
        (self.root / "scripts/guard.py").symlink_to(self.root / "nowhere")
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertIn("(a symlink in this repo)", lines[1])

    def test_a_donated_file_under_a_symlinked_directory_in_the_companion_fails(self) -> None:
        real = self.root / "real-scripts"
        (self.root / "scripts").rename(real)
        (self.root / "scripts").symlink_to(real)
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertIn("scripts/guard.py (a symlink in this repo)", lines[1])

    def test_an_exec_bit_added_in_the_companion_fails(self) -> None:
        (self.root / "scripts/guard.py").chmod(0o755)
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertEqual(lines[1], "  scripts/guard.py")

    def test_an_exec_bit_dropped_in_the_companion_fails(self) -> None:
        (self.primary / "scripts/guard.py").chmod(0o755)
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertEqual(lines[1], "  scripts/guard.py")

    def test_matching_executable_files_pass(self) -> None:
        for side in (self.primary, self.root):
            (side / "scripts/guard.py").chmod(0o755)
        self.assertEqual(self.run_main(), (0, []))

    def test_group_and_other_bits_are_not_a_difference(self) -> None:
        (self.root / "scripts/guard.py").chmod(0o654)
        self.assertEqual(self.run_main(), (0, []))

    def test_an_owner_exec_bit_added_with_no_other_exec_bit_fails(self) -> None:
        (self.root / "scripts/guard.py").chmod(0o744)
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertEqual(lines[1], "  scripts/guard.py")

    def test_a_mode_drift_is_refused_even_with_core_filemode_false(self) -> None:
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "config", "core.fileMode", "false")
        (self.root / "scripts/guard.py").chmod(0o755)
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertEqual(lines[1], "  scripts/guard.py")

    def test_a_companion_symlink_fails_at_session_start_too(self) -> None:
        (self.root / "scripts/guard.py").unlink()
        (self.root / "scripts/guard.py").symlink_to(self.primary / "scripts/guard.py")
        lines = self.assert_fails("1 donated file(s) differ", "--session-start")
        self.assertIn("(a symlink in this repo)", lines[1])

    def test_an_unreadable_donated_file_is_a_reported_failure_not_a_traceback(self) -> None:
        with mock.patch.object(check_donated_files, "differences", side_effect=OSError("denied")):
            self.assert_fails("a donated file could not be read: denied")

    def test_a_listed_file_absent_from_the_primary_fails(self) -> None:
        (self.primary / "scripts/guard.py").unlink()
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertIn("absent from the primary", lines[1])

    def test_a_missing_donated_list_fails(self) -> None:
        (self.primary / ".forge" / "donated-files.txt").unlink()
        self.assert_fails("donated list is unreadable")

    def test_a_bad_donated_list_fails(self) -> None:
        _write(self.primary / ".forge" / "donated-files.txt", "../escape\n")
        self.assert_fails("donated list is unreadable")


class CommitCompareTests(Fixture):
    """`differences_at` and `--compare-at`: two commits compared by blob id and mode, never by working-tree content."""

    PATH = DONATED[0]

    def setUp(self) -> None:
        super().setUp()
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "companion")
        self.companion_rev = _git(self.root, "rev-parse", "HEAD")
        self.primary_rev = _git(self.primary, "rev-parse", "HEAD")

    def at(self, paths: list[str] | None = None, companion_rev: str | None = None, primary_rev: str | None = None) -> list[str]:
        return check_donated_files.differences_at(
            self.root, companion_rev or self.companion_rev, self.primary, primary_rev or self.primary_rev, paths or DONATED
        )

    def commit(self, repo: Path, text: str | bytes, path: str | None = None) -> str:
        target = repo / (path or self.PATH)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.unlink(missing_ok=True)
        target.write_bytes(text if isinstance(text, bytes) else text.encode())
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "edit")
        return _git(repo, "rev-parse", "HEAD")

    def plant_replace(self, repo: Path, rev: str, path: str, text: str) -> None:
        """Replace the commit `rev` with a sibling commit whose `path` holds `text`, so a read that honours replace refs sees it."""
        _git(repo, "checkout", "-q", "-b", "scratch", rev)
        alt = self.commit(repo, text, path)
        _git(repo, "checkout", "-q", "main")
        _git(repo, "replace", rev, alt)

    def test_identical_commits_have_no_differences(self) -> None:
        self.assertEqual(self.at(), [])

    def test_the_companion_rev_is_read_not_the_working_tree_or_head(self) -> None:
        self.commit(self.root, "a later committed version\n")
        (self.root / self.PATH).write_text("an uncommitted edit\n")
        self.assertEqual(self.at(), [])
        self.assertEqual(self.at(companion_rev="HEAD"), [self.PATH])

    def test_the_primary_rev_is_read_not_the_checked_out_branch(self) -> None:
        self.commit(self.primary, "unpushed primary work\n")
        self.assertEqual(self.at(), [])
        self.assertEqual(self.at(primary_rev="HEAD"), [self.PATH])

    def test_a_replace_ref_in_the_primary_does_not_change_what_is_compared(self) -> None:
        self.plant_replace(self.primary, self.primary_rev, self.PATH, "swapped bytes\n")
        self.assertEqual(self.at(), [])

    def test_a_replace_ref_in_the_companion_does_not_change_what_is_compared(self) -> None:
        self.plant_replace(self.root, self.companion_rev, self.PATH, "swapped bytes\n")
        self.assertEqual(self.at(), [])

    def test_a_symlink_differs_from_a_regular_file_with_the_same_text(self) -> None:
        _write(self.primary / self.PATH, "target.txt")
        _git(self.primary, "commit", "-q", "-am", "text")
        (self.root / self.PATH).unlink()
        (self.root / self.PATH).symlink_to("target.txt")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "link")
        self.assertEqual(self.at(companion_rev="HEAD", primary_rev="HEAD"), [self.PATH])

    def test_an_exec_bit_difference_is_reported(self) -> None:
        (self.root / self.PATH).chmod(0o755)
        _git(self.root, "commit", "-q", "-am", "mode")
        self.assertEqual(self.at(companion_rev="HEAD"), [self.PATH])

    def test_same_size_different_bytes_and_crlf_both_differ(self) -> None:
        for text in (b"content of scripts/guarX.py\n", b"content of scripts/guard.py\r\n"):
            with self.subTest(text=text):
                rev = self.commit(self.root, text)
                self.assertEqual(self.at(companion_rev=rev), [self.PATH])

    def test_a_path_absent_from_either_side_or_a_directory_is_absent(self) -> None:
        self.assertEqual(self.at(["scripts/nope.py"]), ["scripts/nope.py (absent from the primary)"])
        self.commit(self.primary, "x\n", "extra.py")
        self.assertEqual(self.at(["extra.py"], primary_rev="HEAD"), ["extra.py (absent from this repo)"])
        self.assertEqual(self.at(["scripts"]), ["scripts (absent from the primary)"])

    def test_a_flag_shaped_or_unresolvable_rev_raises(self) -> None:
        for bad in ("--output=/tmp/x", "no-such-rev"):
            with self.subTest(rev=bad):
                with self.assertRaisesRegex(ValueError, "may not start with|failed"):
                    self.at(companion_rev=bad)
                with self.assertRaisesRegex(ValueError, "may not start with|failed"):
                    self.at(primary_rev=bad)

    def test_a_flag_shaped_rev_is_refused_before_git_runs(self) -> None:
        with mock.patch.object(check_donated_files, "run_git") as run_git:
            with self.assertRaisesRegex(ValueError, "may not start with"):
                self.at(companion_rev="--output=/tmp/x")
        run_git.assert_not_called()

    def test_a_flag_shaped_primary_rev_is_refused_before_git_runs(self) -> None:
        # Guard: red if the primary rev drops out of the flag-shaped check, leaving only git's own refusal.
        with mock.patch.object(check_donated_files, "run_git") as run_git:
            with self.assertRaisesRegex(ValueError, "may not start with"):
                self.at(primary_rev="--output=/tmp/x")
        run_git.assert_not_called()

    def test_a_replace_ref_on_an_annotated_tag_does_not_change_the_commit_a_tag_names(self) -> None:
        # Guard: red if rev-parse honours replace refs, which would peel the tag to the replacement's commit.
        _git(self.primary, "tag", "-a", "-m", "release", "real", self.primary_rev)
        _git(self.primary, "checkout", "-q", "-b", "scratch", self.primary_rev)
        alt = self.commit(self.primary, "swapped bytes\n")
        _git(self.primary, "tag", "-a", "-m", "swapped", "fake", alt)
        _git(self.primary, "checkout", "-q", "main")
        _git(self.primary, "replace", _git(self.primary, "rev-parse", "refs/tags/real"), _git(self.primary, "rev-parse", "refs/tags/fake"))
        self.assertEqual(self.at(primary_rev="real"), [])

    def test_a_rev_that_is_not_a_commit_raises(self) -> None:
        with self.assertRaisesRegex(ValueError, "failed"):
            self.at(companion_rev="HEAD^{tree}")
        with self.assertRaisesRegex(ValueError, "failed"):
            self.at(primary_rev="HEAD^{tree}")

    def test_different_object_formats_raise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sha256 = Path(tmp)
            _git(sha256, "init", "-q", "--object-format=sha256", "-b", "main")
            self.commit(sha256, "content of scripts/guard.py\n")
            with self.assertRaisesRegex(ValueError, "object format"):
                check_donated_files.differences_at(self.root, self.companion_rev, sha256, "HEAD", DONATED)

    def run_compare(self, *, role: str = "companion", paths: list[str] | None = None, rev: str | None = None) -> tuple[int, list[str]]:
        _write(self.root / "forge-values.yml", f"role: '{role}'\nprimary_repo: 'acme/primary'\nprimary_path: '../primary'\n")
        listing = self.root.parent / "paths.txt"
        listing.write_text("\n".join(paths or DONATED) + "\n")
        return self.run_main("--compare-at", rev or self.companion_rev, "--primary-rev", self.primary_rev, "--paths-from", str(listing))

    def test_the_command_passes_in_silence_when_the_commits_match(self) -> None:
        self.assertEqual(self.run_compare(), (0, []))

    def test_the_command_lists_each_differing_path(self) -> None:
        rev = self.commit(self.root, "other\n")
        code, lines = self.run_compare(rev=rev)
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith(FAILED), lines)
        self.assertEqual(lines[1:], [f"  {self.PATH}"])

    def test_a_bad_rev_fails_with_the_failure_line(self) -> None:
        code, lines = self.run_compare(rev="no-such-rev")
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith(FAILED), lines)

    def test_the_command_refuses_a_primary_that_is_not_the_registered_one(self) -> None:
        # Guard: red if `--compare-at` compares against an unverified primary checkout.
        _git(self.primary, "remote", "set-url", "origin", "https://github.com/acme/other.git")
        code, lines = self.run_compare()
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith(FAILED), lines)
        self.assertIn("not the registered primary acme/primary", lines[0])

    def test_the_command_fails_closed_outside_the_companion_role(self) -> None:
        for role in ("single", "primary"):
            with self.subTest(role=role):
                code, lines = self.run_compare(role=role)
                self.assertEqual(code, 1)
                self.assertIn("needs the companion role", lines[0])

    def test_a_partial_set_of_compare_flags_is_a_usage_error(self) -> None:
        with self.assertRaises(SystemExit) as raised, mock.patch("sys.stderr", io.StringIO()):
            self.run_main("--compare-at", self.companion_rev)
        self.assertEqual(raised.exception.code, 2)


class WithdrawnPathTests(Fixture):
    """A path the primary withdraws (`!` line) must be absent; present on either side fails."""

    GONE = ".github/workflows/lint.yml"

    def setUp(self) -> None:
        super().setUp()
        text = (self.primary / ".forge" / "donated-files.txt").read_text()
        _write(self.primary / ".forge" / "donated-files.txt", text + f"!{self.GONE}\n")

    def test_a_leftover_withdrawn_file_fails_the_working_tree_check(self) -> None:
        _write(self.root / self.GONE, "old\n")
        lines = self.assert_fails("1 donated file(s) differ")
        self.assertIn(f"{self.GONE} (withdrawn by the primary, still present)", lines[1])

    def test_no_withdrawn_file_passes(self) -> None:
        self.assertEqual(self.run_main(), (0, []))

    def test_a_dangling_symlink_at_a_withdrawn_path_still_fails(self) -> None:
        (self.root / self.GONE).parent.mkdir(parents=True)
        (self.root / self.GONE).symlink_to("nowhere")
        self.assert_fails("1 donated file(s) differ")

    def test_the_donated_set_is_unchanged_by_a_withdrawn_line(self) -> None:
        self.assertEqual(check_donated_files.forge_values.donated_paths(self.primary), DONATED)

    def test_differences_at_fails_a_withdrawn_path_present_at_either_revision(self) -> None:
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "companion")
        clean = _git(self.root, "rev-parse", "HEAD")
        primary_rev = _git(self.primary, "rev-parse", "HEAD")
        at = check_donated_files.differences_at
        self.assertEqual(at(self.root, clean, self.primary, primary_rev, DONATED, [self.GONE]), [])
        _write(self.root / self.GONE, "old\n")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "leftover")
        dirty = _git(self.root, "rev-parse", "HEAD")
        self.assertEqual(
            at(self.root, dirty, self.primary, primary_rev, DONATED, [self.GONE]),
            [f"{self.GONE} (withdrawn by the primary, still present)"],
        )
        _write(self.primary / self.GONE, "primary kept it\n")
        _git(self.primary, "add", "-A")
        _git(self.primary, "commit", "-q", "-m", "primary has it")
        primary_dirty = _git(self.primary, "rev-parse", "HEAD")
        self.assertEqual(len(at(self.root, clean, self.primary, primary_dirty, DONATED, [self.GONE])), 1)

    def test_a_withdrawn_path_in_paths_is_judged_only_as_withdrawn(self) -> None:
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "companion")
        rev, primary_rev = _git(self.root, "rev-parse", "HEAD"), _git(self.primary, "rev-parse", "HEAD")
        self.assertEqual(
            check_donated_files.differences_at(self.root, rev, self.primary, primary_rev, [*DONATED, self.GONE], [self.GONE]), []
        )

    def test_compare_at_reads_the_withdrawn_set_from_the_given_list(self) -> None:
        _write(self.root / self.GONE, "old\n")
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "companion")
        rev, primary_rev = _git(self.root, "rev-parse", "HEAD"), _git(self.primary, "rev-parse", "HEAD")
        paths = self.root / "paths.txt"
        paths.write_text("\n".join(DONATED) + "\n")
        listed = self.primary / ".forge" / "donated-files.txt"
        without = self.root / "without.txt"
        without.write_text("\n".join(DONATED) + "\n")
        values_root = self.root
        failing = check_donated_files.compare_at(self.root, values_root, rev, primary_rev, paths, listed)
        self.assertIn("still present", "\n".join(failing))
        self.assertEqual(check_donated_files.compare_at(self.root, values_root, rev, primary_rev, paths, without), [])


class PrimaryTests(Fixture):
    def test_a_missing_primary_fails(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_repo: 'acme/primary'\nprimary_path: '../nowhere'\n")
        self.assert_fails("is missing")

    def test_no_primary_path_fails(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_repo: 'acme/primary'\n")
        self.assert_fails("no primary_path")

    def test_the_environment_override_wins_over_primary_path(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_repo: 'acme/primary'\nprimary_path: '../nowhere'\n")
        os.environ["FORGE_PRIMARY_ROOT"] = str(self.primary)
        self.assertEqual(self.run_main(), (0, []))

    def test_a_folder_that_is_not_a_git_checkout_fails(self) -> None:
        plain = self.primary.parent / "plain"
        plain.mkdir()
        os.environ["FORGE_PRIMARY_ROOT"] = str(plain)
        self.assert_fails("not a git checkout")

    def test_wrong_origin_fails(self) -> None:
        _git(self.primary, "remote", "set-url", "origin", "https://github.com/acme/other.git")
        self.assert_fails("not the registered primary acme/primary")

    def test_an_origin_with_a_credential_never_reaches_the_message(self) -> None:
        _git(self.primary, "remote", "set-url", "origin", "https://x-access-token:s3cret@github.com/acme/other.git")
        lines = self.assert_fails("not the registered primary")
        self.assertNotIn("s3cret", "\n".join(lines))

    def test_an_unset_primary_repo_fails_even_for_an_origin_with_no_owner(self) -> None:
        _git(self.primary, "remote", "set-url", "origin", "primary")
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_path: '../primary'\n")
        self.assert_fails("primary_repo is unset")

    def test_a_primary_repo_that_is_not_owner_name_fails_before_the_origin_comparison(self) -> None:
        for repo in ("-x/y", "a/..", "a/b/c"):
            with self.subTest(repo=repo):
                _write(self.root / "forge-values.yml", f"role: 'companion'\nprimary_repo: '{repo}'\nprimary_path: '../primary'\n")
                self.assert_fails("is not owner/name")

    def test_a_wrong_origin_is_reported_even_when_the_session_start_fetch_would_follow(self) -> None:
        _git(self.primary, "remote", "set-url", "origin", "https://github.com/acme/other.git")
        self.assert_fails("not the registered primary acme/primary", "--session-start")

    def test_a_primary_that_is_not_in_the_primary_role_fails(self) -> None:
        _write(self.primary / "forge-values.yml", "role: 'single'\n")
        self.assert_fails("not 'primary'")

    def test_a_primary_with_an_unknown_role_fails(self) -> None:
        _write(self.primary / "forge-values.yml", "role: 'primry'\n")
        self.assert_fails("role must be one of")

    def test_a_primary_with_no_values_file_fails(self) -> None:
        (self.primary / "forge-values.yml").unlink()
        self.assert_fails("not 'primary'")


class RepoSlugTests(unittest.TestCase):
    def test_each_remote_shape_reads_as_owner_and_name(self) -> None:
        for url in (
            "https://github.com/Acme/Primary.git",
            "https://github.com/Acme/Primary",
            "https://github.com/Acme/Primary/",
            "https://user:tok@github.com/Acme/Primary.git",
            "git@github.com:Acme/Primary.git",
            "ssh://git@github.com/Acme/Primary.git",
            "/srv/git/Acme/Primary.git",
            "https://github.com:443/Acme/Primary.git",
        ):
            with self.subTest(url=url):
                self.assertEqual(check_donated_files.repo_slug(url), "acme/primary")

    def test_a_url_with_no_owner_has_no_slug(self) -> None:
        self.assertEqual(check_donated_files.repo_slug("primary"), "")
        self.assertEqual(check_donated_files.repo_slug(""), "")


class SessionStartTests(Fixture):
    def advance_origin(self) -> None:
        other = self.primary.parent / "other-clone"
        _git(self.primary.parent, "clone", "-q", str(self.bare), str(other))
        _write(other / "scripts/guard.py", "newer\n")
        _git(other, "add", "-A")
        _git(other, "commit", "-q", "-m", "newer")
        _git(other, "push", "-q", "origin", "main")

    def test_session_start_prints_fallback(self) -> None:
        code, lines = self.run_main("--session-start")
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 1)
        self.assertIn(f"{self.primary}/.forge/entrypoint.md", lines[0])
        self.assertIn("read that file and every file it imports before any other work", lines[0])

    def test_the_fallback_from_a_linked_worktree_names_a_path_that_exists_from_there(self) -> None:
        # Guard: red if the raw `primary_path` is printed, which is relative to the main tree and dangles from a worktree elsewhere.
        for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "x")):
            _git(self.root, *args)
        linked = self.root.parent / "far" / "wt"
        _git(self.root, "worktree", "add", "-q", "-b", "prototype/deep", str(linked))
        line = check_donated_files.fallback_line(linked)
        self.assertIn(f"{self.primary}/.forge/entrypoint.md", line)
        self.assertNotIn("../primary", line)

    def test_the_fallback_names_the_environment_override_when_one_is_set(self) -> None:
        os.environ["FORGE_PRIMARY_ROOT"] = str(self.primary)
        self.assertIn(f"{self.primary}/.forge/entrypoint.md", self.run_main("--session-start")[1][0])

    def test_the_fallback_follows_a_failure_line(self) -> None:
        _write(self.root / "scripts/guard.py", "edited\n")
        code, lines = self.run_main("--session-start")
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith(FAILED))
        self.assertIn("entrypoint.md", lines[-1])

    def test_the_pre_commit_form_prints_no_fallback(self) -> None:
        self.assertEqual(self.run_main(), (0, []))

    def test_a_stale_primary_is_fast_forwarded_then_compared(self) -> None:
        self.advance_origin()
        _write(self.root / "scripts/guard.py", "newer\n")
        self.assertEqual(self.run_main("--session-start")[0], 0)
        self.assertEqual((self.primary / "scripts/guard.py").read_text(), "newer\n")

    def test_without_the_fast_forward_a_stale_primary_differs(self) -> None:
        self.advance_origin()
        _write(self.root / "scripts/guard.py", "newer\n")
        self.assert_fails("1 donated file(s) differ")

    def test_a_dirty_primary_fails(self) -> None:
        _write(self.primary / "untracked.txt", "x\n")
        self.assert_fails("uncommitted changes", "--session-start")

    def test_a_primary_off_main_fails(self) -> None:
        _git(self.primary, "checkout", "-q", "-b", "topic")
        self.assert_fails("not 'main'", "--session-start")

    def test_a_primary_that_cannot_fast_forward_fails(self) -> None:
        _write(self.primary / "local.txt", "x\n")
        _git(self.primary, "add", "-A")
        _git(self.primary, "commit", "-q", "-m", "local only")
        self.advance_origin()
        self.assert_fails("cannot be fast-forwarded", "--session-start")

    def test_an_unreachable_origin_fails(self) -> None:
        self.bare.rename(self.bare.parent / "moved.git")
        self.assert_fails("git fetch origin main failed", "--session-start")


class PrintPrimaryTests(Fixture):
    def test_prints_the_verified_primary_path(self) -> None:
        self.assertEqual(self.run_main("--print-primary"), (0, [str(self.primary)]))

    def test_values_come_from_values_root_not_root(self) -> None:
        main_values = self.root.parent / "main-values"
        _write(main_values / "forge-values.yml", "role: 'companion'\nprimary_repo: 'acme/primary'\nprimary_path: '../primary'\n")
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_repo: 'acme/other'\nprimary_path: '../nowhere'\n")
        self.assertEqual(self.run_main("--print-primary", "--values-root", str(main_values)), (0, [str(self.primary)]))

    def test_a_wrong_origin_fails(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_repo: 'acme/other'\nprimary_path: '../primary'\n")
        self.assert_fails("not the registered primary", "--print-primary")

    def test_a_missing_primary_fails(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_repo: 'acme/primary'\nprimary_path: '../nowhere'\n")
        self.assert_fails("is missing", "--print-primary")

    def test_a_non_primary_role_in_the_primary_fails(self) -> None:
        _write(self.primary / "forge-values.yml", "role: 'single'\n")
        self.assert_fails("not 'primary'", "--print-primary")

    def test_a_non_companion_role_prints_nothing(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'primary'\n")
        self.assertEqual(self.run_main("--print-primary"), (0, []))


class ValuesRootTests(Fixture):
    """`--values-root` (the merge gate's copy from `main`) decides the role and the primary; the PR's working tree never does."""

    COMPANION = "role: 'companion'\nprimary_repo: 'acme/primary'\nprimary_path: '../primary'\n"

    def _main_values(self, text: str = COMPANION) -> str:
        main_values = self.root.parent / "main-values"
        _write(main_values / "forge-values.yml", text)
        return str(main_values)

    def test_a_companion_role_on_main_is_not_dodged_by_a_single_role_in_the_working_tree(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'single'\n")
        self.assertEqual(self.run_main("--print-primary", "--values-root", self._main_values()), (0, [str(self.primary)]))

    def test_a_single_role_on_main_is_not_overridden_by_a_companion_role_in_the_working_tree(self) -> None:
        self.assertEqual(self.run_main("--print-primary", "--values-root", self._main_values("role: 'single'\n")), (0, []))

    def test_check_mode_takes_the_role_from_values_root(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'single'\n")
        _write(self.root / "scripts/guard.py", "edited\n")
        self.assert_fails("differ from the primary's", "--values-root", self._main_values())

    def test_check_mode_takes_the_primary_from_values_root_not_the_working_tree(self) -> None:
        _write(self.root / "forge-values.yml", "role: 'companion'\nprimary_repo: 'acme/other'\nprimary_path: '../nowhere'\n")
        self.assertEqual(self.run_main("--values-root", self._main_values()), (0, []))


if __name__ == "__main__":
    unittest.main()
