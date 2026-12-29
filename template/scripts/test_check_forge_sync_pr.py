"""Guard tests for check_forge_sync_pr.py, run standalone:
python3 scripts/test_check_forge_sync_pr.py

The driver runs in a scratch directory beside stub checkers, so each test sees which checkers it ran and how.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _git_subprocess import clean_git_env  # noqa: E402

CHECKERS = ("check_forge_sync_trust_record.py", "check_sdlc_wording_hold.py", "check_integrator_steps.py")
STUB = """\
import json, os, sys
from pathlib import Path
Path(os.environ["STUB_LOG"]).open("a").write(Path(__file__).name + " " + " ".join(sys.argv[1:]) + "\\n")
seen = {a: Path(a).read_text() for a in sys.argv[1:] if Path(a).is_file()}
seen["template-is-repo"] = any((Path(a) / ".git").is_dir() for a in sys.argv[1:])
Path(os.environ["STUB_LOG"] + ".json").open("a").write(json.dumps({"name": Path(__file__).name, "args": sys.argv[1:], "seen": seen}) + "\\n")
sys.exit(1 if Path(__file__).name in os.environ.get("STUB_FAIL", "") else 0)
"""
TOKEN = "sample-secret-token-value"


def git(cwd: Path, *args: str) -> str:
    env = {**clean_git_env(), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    done = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return done.stdout.strip()


class Fixture:
    """A scratch dir with the driver, its imports, stub checkers and a local upstream repo with two commits."""

    def __init__(self, test: unittest.TestCase) -> None:
        self.root = Path(tempfile.mkdtemp())
        test.addCleanup(shutil.rmtree, self.root, True)
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()
        for name in ("check_forge_sync_pr.py", "bootstrap.py", "forge_values.py", "_git_subprocess.py"):
            shutil.copy(HERE / name, self.scripts / name)
        for name in CHECKERS:
            (self.scripts / name).write_text(STUB)
        self.log = self.root / "log"
        self.upstream = self.root / "upstream"
        (self.upstream / "template" / "docs").mkdir(parents=True)
        git(self.upstream, "init", "-q")
        doc = self.upstream / "template" / "docs" / "software-development-lifecycle.md"
        doc.write_text("SDLC-001 first wording\n")
        git(self.upstream, "add", "-A")
        git(self.upstream, "commit", "-qm", "one")
        self.old = git(self.upstream, "rev-parse", "HEAD")
        doc.write_text("SDLC-001 second wording\n")
        git(self.upstream, "commit", "-qam", "two")
        self.new = git(self.upstream, "rev-parse", "HEAD")
        self.files = {n: self.root / n for n in ("body", "old-answers", "new-answers", "old-sdlc", "new-sdlc")}
        for path in self.files.values():
            path.write_text("")

    def answers(self, name: str, commit: str | None, src: str | None = None) -> None:
        lines = [f"_src_path: '{src}'"] if src else []
        lines += [f"_commit: '{commit}'"] if commit else []
        self.files[name].write_text("\n".join(lines) + "\n")

    def sync(self, old: str | None = None, new: str | None = None) -> None:
        self.answers("old-answers", old or self.old, str(self.upstream))
        self.answers("new-answers", new or self.new, "elsewhere-not-cloned")

    def run(self, fail: str = "", token: str = "") -> subprocess.CompletedProcess[str]:
        env = {**clean_git_env(), "STUB_LOG": str(self.log), "STUB_FAIL": fail, "UPSTREAM_SRC_READ_TOKEN": token}
        env.pop("PYTHONPATH", None)
        args = [sys.executable, str(self.scripts / "check_forge_sync_pr.py")]
        for key, path in self.files.items():
            args += [f"--{key}", str(path)]
        return subprocess.run(args, env=env, capture_output=True, text=True, check=False)

    def calls(self) -> dict[str, dict]:
        """Each stub's last call: its argv and what it read from the files and directories it was given."""
        path = Path(str(self.log) + ".json")
        return {c["name"]: c for c in map(json.loads, path.read_text().splitlines())} if path.exists() else {}

    def ran(self) -> list[str]:
        return [line.split()[0] for line in self.log.read_text().splitlines()] if self.log.exists() else []


class NotASync(unittest.TestCase):
    def test_unchanged_commit_runs_nothing(self) -> None:
        fx = Fixture(self)
        fx.answers("old-answers", fx.old, "nowhere-to-clone")
        fx.answers("new-answers", fx.old, "nowhere-to-clone")
        done = fx.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("not a sync", done.stdout)
        self.assertEqual(fx.ran(), [])

    def test_missing_commit_runs_nothing(self) -> None:
        fx = Fixture(self)
        fx.answers("new-answers", fx.new, "x")
        done = fx.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(fx.ran(), [])

    def test_usage_error_exits_two(self) -> None:
        fx = Fixture(self)
        done = subprocess.run([sys.executable, str(fx.scripts / "check_forge_sync_pr.py")], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 2)


class EachCheckerGuardsTheMerge(unittest.TestCase):
    def test_clean_sync_runs_all_three_and_passes(self) -> None:
        fx = Fixture(self)
        fx.sync()
        done = fx.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertCountEqual(fx.ran(), CHECKERS)
        self.assertIn("trust record ok", done.stdout)
        self.assertIn("integrator steps ok", done.stdout)
        self.assertNotIn("FAILED", done.stderr + done.stdout)

    def test_every_checker_gets_the_fetched_files(self) -> None:
        fx = Fixture(self)
        fx.sync()
        fx.run()
        calls = fx.calls()
        body, old, new = (str(fx.files[k]) for k in ("body", "old-answers", "new-answers"))
        self.assertEqual(calls["check_forge_sync_trust_record.py"]["args"], [body, old, new])
        self.assertEqual(calls["check_sdlc_wording_hold.py"]["args"][:5], [body, old, new, str(fx.files["old-sdlc"]), str(fx.files["new-sdlc"])])
        steps = calls["check_integrator_steps.py"]["args"]
        self.assertEqual(steps[steps.index("--pr-body") + 1], body)
        self.assertTrue(Path(steps[steps.index("--template") + 1]).name == "upstream-clone")

    def test_each_failing_checker_fails_the_driver_and_is_named(self) -> None:
        names = {"check_forge_sync_trust_record.py": "trust record", "check_sdlc_wording_hold.py": "SDLC wording hold",
                 "check_integrator_steps.py": "integrator steps"}
        for script, label in names.items():
            with self.subTest(script=script):
                fx = Fixture(self)
                fx.sync()
                done = fx.run(fail=script)
                self.assertEqual(done.returncode, 1)
                self.assertIn(f"{label} FAILED", done.stderr)
                self.assertCountEqual(fx.ran(), CHECKERS, "a failure must not stop the other checks")

    def test_hold_check_gets_upstream_docs_at_both_commits_and_steps_check_gets_the_clone(self) -> None:
        fx = Fixture(self)
        fx.sync()
        fx.run()
        lines = {line.split()[0]: line.split()[1:] for line in fx.log.read_text().splitlines()}
        hold = lines["check_sdlc_wording_hold.py"]
        self.assertEqual(len(hold), 7)
        # The two trailing arguments are the upstream lifecycle doc at the old and new commit.
        self.assertTrue(hold[5].endswith("sdlc_upstream_old.md") and hold[6].endswith("sdlc_upstream_new.md"))
        seen = fx.calls()["check_sdlc_wording_hold.py"]["seen"]
        self.assertEqual(seen[hold[5]], "SDLC-001 first wording\n")
        self.assertEqual(seen[hold[6]], "SDLC-001 second wording\n")
        steps = lines["check_integrator_steps.py"]
        self.assertTrue(fx.calls()["check_integrator_steps.py"]["seen"]["template-is-repo"])
        self.assertEqual(steps[steps.index("--old") + 1], fx.old)
        self.assertEqual(steps[steps.index("--new") + 1], fx.new)
        self.assertNotIn("--as-of", steps)


class UpstreamIsReadFromTheBase(unittest.TestCase):
    def test_src_path_comes_from_the_old_answers_only(self) -> None:
        fx = Fixture(self)
        fx.answers("old-answers", fx.old, "no-such-repo-anywhere")
        fx.answers("new-answers", fx.new, str(fx.upstream))
        done = fx.run()
        self.assertEqual(done.returncode, 1)
        self.assertIn("could not clone", done.stderr)

    def test_missing_src_path_fails_closed(self) -> None:
        fx = Fixture(self)
        fx.answers("old-answers", fx.old)
        fx.answers("new-answers", fx.new)
        done = fx.run()
        self.assertEqual(done.returncode, 1)
        self.assertIn("no _src_path", done.stderr)
        self.assertEqual(fx.ran(), ["check_forge_sync_trust_record.py"])
        self.assertIn("SDLC wording hold FAILED", done.stderr)
        self.assertIn("integrator steps FAILED", done.stderr)

    def test_unreachable_source_fails_closed_without_leaking_the_token(self) -> None:
        fx = Fixture(self)
        fx.answers("old-answers", fx.old, "https://example.invalid/none.git")
        fx.answers("new-answers", fx.new, "x")
        done = fx.run(token=TOKEN)
        self.assertEqual(done.returncode, 1)
        self.assertIn("could not clone", done.stderr)
        self.assertNotIn(TOKEN, done.stdout + done.stderr)
        self.assertNotIn("check_sdlc_wording_hold.py", fx.ran())

    def test_unresolvable_commit_fails_closed(self) -> None:
        fx = Fixture(self)
        fx.sync(new="0" * 40)
        done = fx.run()
        self.assertEqual(done.returncode, 1)
        self.assertIn("does not resolve", done.stderr)
        self.assertIn("SDLC wording hold FAILED", done.stderr)
        self.assertIn("integrator steps FAILED", done.stderr)

    def test_unresolvable_old_commit_fails_closed(self) -> None:
        fx = Fixture(self)
        fx.sync(old="1" * 40)
        done = fx.run()
        self.assertEqual(done.returncode, 1)
        self.assertIn("does not resolve", done.stderr)
        self.assertNotIn("check_sdlc_wording_hold.py", fx.ran())

    def test_a_flag_shaped_old_commit_exits_before_any_clone(self) -> None:
        fx = Fixture(self)
        fx.sync(old="--upload-pack=touch-evidence")
        done = fx.run()
        self.assertEqual(done.returncode, 1)
        self.assertIn("begins with '-'", done.stderr)
        self.assertNotIn("check_sdlc_wording_hold.py", fx.ran())

    def test_a_head_without_a_commit_is_refused_not_read_as_not_a_sync(self) -> None:
        """Guard: red if a head answers file with no _commit read as not a sync while the base has one."""
        fx = Fixture(self)
        fx.answers("old-answers", fx.old, str(fx.upstream))
        fx.answers("new-answers", None)
        done = fx.run()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("no readable _commit", done.stderr)
        self.assertEqual(fx.ran(), [])

    def test_a_head_pin_spelled_so_the_parser_cannot_read_it_is_refused(self) -> None:
        """Guard: red if a quoted key or a space before the colon read as "not a sync", skipping all three checks."""
        for spelling in ('"_commit": {new}', "_commit : {new}"):
            fx = Fixture(self)
            fx.answers("old-answers", fx.old, str(fx.upstream))
            fx.files["new-answers"].write_text(spelling.format(new=fx.new) + "\n")
            done = fx.run()
            self.assertEqual(done.returncode, 1, spelling)
            self.assertEqual(fx.ran(), [], spelling)

    def test_two_answers_files_without_a_commit_are_not_a_sync(self) -> None:
        """Guard: red if the head check refused a head with no pin when the base has none either."""
        fx = Fixture(self)
        fx.answers("old-answers", None)
        fx.answers("new-answers", None)
        done = fx.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(fx.ran(), [])

    def test_a_base_without_a_commit_is_still_not_a_sync(self) -> None:
        """Guard: red if the head check also refused a first pin, which every new project's first PR has."""
        fx = Fixture(self)
        fx.answers("old-answers", None)
        fx.answers("new-answers", fx.new, "x")
        done = fx.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(fx.ran(), [])

    def test_a_missing_answers_file_reads_as_empty(self) -> None:
        fx = Fixture(self)
        fx.answers("new-answers", fx.new, "x")
        fx.files["old-answers"].unlink()
        done = fx.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("not a sync", done.stdout)

    def test_a_missing_lifecycle_doc_upstream_reads_as_empty(self) -> None:
        fx = Fixture(self)
        fx.sync()
        git(fx.upstream, "rm", "-q", "template/docs/software-development-lifecycle.md")
        git(fx.upstream, "commit", "-qm", "drop doc")
        fx.sync(new=git(fx.upstream, "rev-parse", "HEAD"))
        done = fx.run()
        self.assertEqual(done.returncode, 0, done.stderr)
        hold = fx.calls()["check_sdlc_wording_hold.py"]
        self.assertEqual(hold["seen"][hold["args"][6]], "")

    def test_flag_shaped_commit_exits_before_any_clone(self) -> None:
        fx = Fixture(self)
        fx.sync(new="--upload-pack=touch-evidence")
        done = fx.run()
        self.assertEqual(done.returncode, 1)
        self.assertIn("begins with '-'", done.stderr)
        self.assertIn("SDLC wording hold FAILED", done.stderr)
        self.assertIn("integrator steps FAILED", done.stderr)
        self.assertNotIn("check_sdlc_wording_hold.py", fx.ran())
        self.assertNotIn("check_integrator_steps.py", fx.ran())

    def test_checkers_run_from_beside_the_driver_never_from_the_clone(self) -> None:
        fx = Fixture(self)
        fx.sync()
        (fx.upstream / "template" / "scripts").mkdir(parents=True)
        (fx.upstream / "template" / "scripts" / "check_sdlc_wording_hold.py").write_text("raise SystemExit(7)\n")
        git(fx.upstream, "add", "-A")
        git(fx.upstream, "commit", "-qm", "hostile")
        done = fx.run()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_missing_sibling_checker_fails_closed(self) -> None:
        fx = Fixture(self)
        fx.sync()
        (fx.scripts / "check_integrator_steps.py").unlink()
        done = fx.run()
        self.assertEqual(done.returncode, 1)
        self.assertIn("integrator steps FAILED", done.stderr)
        self.assertIn("is not beside this driver", done.stderr)


class CloneTimeout(unittest.TestCase):
    def test_a_clone_that_times_out_is_reported_by_name_without_the_credential(self) -> None:
        import check_forge_sync_pr as driver

        seen: list[int] = []

        def hang(cmd, timeout, **_):  # type: ignore[no-untyped-def]
            seen.append(timeout)
            raise subprocess.TimeoutExpired(cmd, timeout)

        real = driver.run_git
        driver.run_git = hang
        try:
            message = driver._clone_upstream("https://example.invalid/x.git", "a", "b", "/nonexistent")
        finally:
            driver.run_git = real
        self.assertEqual(message, "timed out cloning https://example.invalid/x.git")
        self.assertEqual(seen, [300])

    def _messages_with_a_token(self) -> list[str]:
        import check_forge_sync_pr as driver

        url = "https://user:pw-456@example.invalid/x.git"
        outcomes = [
            lambda cmd, timeout: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd, timeout)),
            lambda cmd, timeout: subprocess.CompletedProcess(cmd, 1, stdout="", stderr=""),
            lambda cmd, timeout: subprocess.CompletedProcess(cmd, 0 if cmd[1] == "clone" else 1, stdout="", stderr=""),
        ]
        messages: list[str] = []
        real, saved = driver.run_git, os.environ.get("UPSTREAM_SRC_READ_TOKEN")
        os.environ["UPSTREAM_SRC_READ_TOKEN"] = "tok-123"
        try:
            for outcome in outcomes:
                driver.run_git = lambda cmd, timeout, _o=outcome, **_: _o(cmd, timeout)
                messages.append(str(driver._clone_upstream(url, "a", "b", "/nonexistent")))
        finally:
            driver.run_git = real
            if saved is None:
                os.environ.pop("UPSTREAM_SRC_READ_TOKEN", None)
            else:
                os.environ["UPSTREAM_SRC_READ_TOKEN"] = saved
        return messages

    def test_no_failure_message_carries_the_credential_or_hides_the_source(self) -> None:
        messages = self._messages_with_a_token()
        self.assertEqual(len(messages), 3)
        for message in messages:
            self.assertNotIn("tok-123", message)
            self.assertNotIn("pw-456", message)
            self.assertIn("example.invalid/x.git", message)
        self.assertEqual([m.split(" ")[0] for m in messages], ["timed", "could", "_commit"])

    def test_a_shorthand_source_is_expanded_before_the_token_is_added(self) -> None:
        import check_forge_sync_pr as driver

        argvs: list[list[str]] = []

        def record(cmd, timeout, **_):  # type: ignore[no-untyped-def]
            argvs.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

        real, saved = driver.run_git, os.environ.get("UPSTREAM_SRC_READ_TOKEN")
        driver.run_git = record
        os.environ["UPSTREAM_SRC_READ_TOKEN"] = "tok-123"
        try:
            driver._clone_upstream("gh:example-org/example-repo", "a", "b", "/nonexistent")
        finally:
            driver.run_git = real
            if saved is None:
                os.environ.pop("UPSTREAM_SRC_READ_TOKEN", None)
            else:
                os.environ["UPSTREAM_SRC_READ_TOKEN"] = saved
        self.assertEqual(argvs[0][4], "https://x-access-token:tok-123@github.com/example-org/example-repo.git")

    def test_an_answers_file_that_is_not_text_is_refused_not_read_leniently(self) -> None:
        fx = Fixture(self)
        fx.sync()
        fx.files["old-answers"].write_bytes(fx.files["old-answers"].read_bytes() + b"\xff\n")
        with self.assertRaises(UnicodeDecodeError):
            import check_forge_sync_pr as driver

            driver._read(fx.files["old-answers"])

    def test_the_clone_carries_the_credential_and_ends_options_before_the_url(self) -> None:
        import check_forge_sync_pr as driver

        argvs: list[list[str]] = []

        def record(cmd, timeout, **_):  # type: ignore[no-untyped-def]
            argvs.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

        real, saved = driver.run_git, os.environ.get("UPSTREAM_SRC_READ_TOKEN")
        driver.run_git = record
        os.environ["UPSTREAM_SRC_READ_TOKEN"] = "tok-123"
        try:
            driver._clone_upstream("https://example.invalid/x.git", "a", "b", "/nonexistent")
        finally:
            driver.run_git = real
            if saved is None:
                os.environ.pop("UPSTREAM_SRC_READ_TOKEN", None)
            else:
                os.environ["UPSTREAM_SRC_READ_TOKEN"] = saved
        clone = argvs[0]
        self.assertEqual(clone[:4], ["git", "clone", "--quiet", "--"])
        self.assertIn("tok-123", clone[4])

    def test_every_git_call_ends_options_before_the_commit(self) -> None:
        import check_forge_sync_pr as driver

        argvs: list[list[str]] = []

        def record(cmd, timeout, **_):  # type: ignore[no-untyped-def]
            argvs.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, stdout="text", stderr="")

        real = driver.run_git
        driver.run_git = record
        try:
            self.assertIsNone(driver._clone_upstream("https://example.invalid/x.git", "a", "b", "/clone"))
            self.assertEqual(driver._git_show("/clone", "a", "p"), "text")
        finally:
            driver.run_git = real
        self.assertEqual(argvs[1], ["git", "-C", "/clone", "rev-parse", "--verify", "--quiet", "--end-of-options", "a^{commit}"])
        self.assertEqual(argvs[3], ["git", "-C", "/clone", "show", "--end-of-options", "a:p"])

    def test_a_commit_range_does_not_pass_as_a_commit(self) -> None:
        fx = Fixture(self)
        fx.sync(new=f"{fx.old}..{fx.new}")
        done = fx.run()
        self.assertEqual(done.returncode, 1)
        self.assertIn("does not resolve", done.stderr)

    def test_showing_a_file_from_the_clone_is_bounded_to_a_minute(self) -> None:
        import check_forge_sync_pr as driver

        seen: list[int] = []

        def fake(cmd, timeout, **_):  # type: ignore[no-untyped-def]
            seen.append(timeout)
            return subprocess.CompletedProcess(cmd, 0, stdout="text", stderr="")

        real = driver.run_git
        driver.run_git = fake
        try:
            self.assertEqual(driver._git_show("c", "x", "p"), "text")
        finally:
            driver.run_git = real
        self.assertEqual(seen, [60])


if __name__ == "__main__":
    unittest.main()
