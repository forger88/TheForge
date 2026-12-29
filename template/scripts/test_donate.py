"""Guard tests for donate.py: a fake GitHub and local bare repos stand in for the companions."""

from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_review_gate  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402
from jinja_paths import render_pr_template  # noqa: E402

# The script's file name is a Jinja conditional, so that only a multi render holds it.
SCRIPT = Path(__file__).resolve().parent / "{% if repo_mode == 'multi' %}donate.py{% endif %}"
_loader = importlib.machinery.SourceFileLoader("donate", str(SCRIPT))
_spec = importlib.util.spec_from_loader("donate", _loader)
donate = importlib.util.module_from_spec(_spec)
sys.modules["donate"] = donate
_loader.exec_module(donate)

TOKEN = "ghp_SECRETTOKEN"
TICKET = "42"
DONATED = ["scripts/guard.py", ".claude/hooks/session-start.sh"]
PER_REPO_DOCS = ["docs/agents/lessons.md", "docs/agents/operational-constants.md", "docs/agents/testing-tools.md", "docs/agents/requirement-coverage.md"]
SEED_KEYS = (
    "pmr_ref arch_ref ideas_ref hanging_ref lfs_ref setup_command test_command lint_command coverage_floor "
    "max_module_lines max_function_code_lines local_full_suite_script local_full_suite_publish_var lfs_status_context"
).split()
SEED_SOURCE = next((Path(__file__).resolve().parent.parent / ".forge").glob("*companion*"))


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


class FakeGitHub:
    """Records every call; `existing` is the open pull request a lookup returns, `merge_result` the merge reply."""

    def __init__(self, repo: str, log: list, existing: list | None = None, merge_result: dict | None = None) -> None:
        self.repo, self.log, self.existing = repo, log, existing or []
        self.merge_result = {"merged": True} if merge_result is None else merge_result

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[object, dict]:
        self.log.append((self.repo, method, path, body))
        if method == "GET":
            return self.existing, {}
        if method == "POST":
            return {"number": 7, "html_url": f"https://example.test/{self.repo}/pull/7"}, {}
        if method == "PUT":
            return self.merge_result, {}
        return None, {}


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.primary = self.base / "primary"
        _git(self.base, "init", "-q", "-b", "main", str(self.primary))
        values = "role: 'primary'\nrepo_owner: 'acme'\nrepo_name: 'primary'\n" + "".join(f"{key}: 'v-{key}'\n" for key in SEED_KEYS)
        _write(self.primary / "forge-values.yml", values)
        _write(self.primary / "forge-companions.json", json.dumps({"companions": []}))
        self.set_donated(DONATED)
        for name in DONATED:
            _write(self.primary / name, f"primary content of {name}\n")
        _write(self.primary / "extra.txt", "not donated\n")
        _write(self.primary / ".github" / "pull_request_template.md", render_pr_template(multi=True))
        for seed in SEED_SOURCE.iterdir():
            _write(self.primary / ".forge" / "companion" / seed.name, seed.read_text())
        self.commit_primary()
        self.log: list = []
        self.bares: dict[str, Path] = {}
        self.missing: set[str] = set()
        self.github_options: dict[str, dict] = {}
        patch = mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN})
        patch.start()
        self.addCleanup(patch.stop)

    def set_donated(self, paths: list[str]) -> None:
        _write(self.primary / ".forge" / "donated-files.txt", "# donated\n" + "\n".join(paths) + "\n")

    def commit_primary(self) -> str:
        _git(self.primary, "add", "-A")
        _git(self.primary, "commit", "-q", "--allow-empty", "-m", "primary")
        return _git(self.primary, "rev-parse", "HEAD")

    def add_companion(self, name: str, *, current: bool = False, extra: dict[str, str] | None = None) -> str:
        """A bare `acme/<name>` repo whose donated files are stale, or equal the primary's when `current`."""
        bare = self.base / "remotes" / f"{name}.git"
        bare.parent.mkdir(exist_ok=True)
        _git(self.base, "init", "-q", "--bare", "-b", "main", str(bare))
        work = self.base / "work" / name
        _git(self.base, "init", "-q", "-b", "main", str(work))
        for path in DONATED:
            _write(work / path, (self.primary / path).read_text() if current else f"stale {path}\n")
        _write(work / "own.txt", "the companion's own file\n")
        for path, text in (extra or {}).items():
            _write(work / path, text)
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "init")
        _git(work, "remote", "add", "origin", str(bare))
        _git(work, "push", "-q", "origin", "main")
        repo = f"acme/{name}"
        self.bares[repo] = bare
        registry = json.loads((self.primary / "forge-companions.json").read_text())
        registry["companions"].append({"repo": repo, "path": f"../{name}", "active": True})
        _write(self.primary / "forge-companions.json", json.dumps(registry))
        self.commit_primary()
        return repo

    def configure(self, ctx: donate.Context) -> None:
        ctx.remote_url = lambda repo: str(self.base / "does-not-exist" / TOKEN) if repo in self.missing else str(self.bares[repo])
        make = getattr(self, "configure_github", None)
        ctx.github = make or (lambda repo: FakeGitHub(repo, self.log, **self.github_options.get(repo, {})))

    def _swap_after_the_checks(self, swap) -> None:
        """Runs `swap(primary)` once `primary_context` has passed, standing in for a concurrent writer in the primary checkout."""
        real = self.configure

        def configure(ctx: donate.Context) -> None:
            real(ctx)
            swap(self.primary)

        self.configure = configure

    def clone_times_out(self) -> mock._patch:
        """A stalled clone: `TimeoutExpired` carries the command, and the real clone command embeds the token in its URL."""
        real = donate.run_git

        def run(command: list[str], timeout: int):
            if "clone" not in command:
                return real(command, timeout)
            raise subprocess.TimeoutExpired([*command, f"https://x-access-token:{TOKEN}@github.com/acme/one.git"], timeout)

        return mock.patch.object(donate, "run_git", run)

    def run_donate(self, *args: str, ticket: str | None = TICKET) -> tuple[int, str, str]:
        """Runs `donate.main`; `push` and `init` get `--ticket` unless the test passes `ticket=None` or its own."""
        needs_ticket = args[0] in ("push", "init") and "--ticket" not in args and ticket is not None
        full = [*args, "--ticket", ticket] if needs_ticket and ticket is not None else list(args)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = donate.main(["--root", str(self.primary), *full], configure=self.configure)
        return code, out.getvalue(), err.getvalue()

    def branches(self, repo: str) -> list[str]:
        return _git(self.bares[repo], "for-each-ref", "--format=%(refname:short)", "refs/heads").split()


class PushTests(Fixture):
    def test_a_failed_companion_does_not_stop_the_next_one(self) -> None:
        first, second = self.add_companion("one"), self.add_companion("two")
        self.missing.add(first)
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertRegex(out, rf"(?m)^{first}: failed: ")
        self.assertRegex(out, rf"(?m)^{second}: merged https://example.test/{second}/pull/7$")
        self.assertEqual([call[0] for call in self.log if call[1] == "PUT"], [second])

    def test_an_unchanged_companion_opens_no_pull_request(self) -> None:
        repo = self.add_companion("one", current=True)
        code, out, _ = self.run_donate("push")
        self.assertEqual((code, out), (0, f"{repo}: unchanged\n"))
        self.assertEqual(self.log, [])
        self.assertEqual(self.branches(repo), ["main"])

    def test_a_push_that_withdraws_nothing_never_enters_the_withdrawal_phase(self) -> None:
        """Guard: red if the withdrawal phase runs with no `!` line, since a failure there reports a merged copy as failed."""
        repo = self.add_companion("one")
        with mock.patch.object(donate, "withdraw_donation", side_effect=donate.DonationError("fetch failed")):
            code, out, _ = self.run_donate("push")
        self.assertEqual((code, out), (0, f"{repo}: merged https://example.test/{repo}/pull/7\n"))

    def test_a_manifest_naming_a_parent_directory_is_refused_before_any_write(self) -> None:
        repo = self.add_companion("one")
        self.set_donated([*DONATED, "../x"])
        self.commit_primary()
        before = _git(self.bares[repo], "rev-parse", "main")
        code, out, err = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn("DONATION REFUSED", err)
        self.assertEqual((out, self.log), ("", []))
        self.assertEqual(self.branches(repo), ["main"])
        self.assertEqual(_git(self.bares[repo], "rev-parse", "main"), before)

    def test_writes_only_manifest_paths(self) -> None:
        repo = self.add_companion("one", extra={"extra.txt": "the companion's own extra\n"})
        self.run_donate("push")
        branch = [name for name in self.branches(repo) if name != "main"][0]
        changed = _git(self.bares[repo], "diff", "--name-only", f"main..{branch}").split()
        self.assertEqual(sorted(changed), sorted(DONATED))
        self.assertEqual(_git(self.bares[repo], "show", f"{branch}:extra.txt"), "the companion's own extra")

    def test_never_pushes_main(self) -> None:
        repo = self.add_companion("one")
        before = _git(self.bares[repo], "rev-parse", "main")
        self.run_donate("push")
        self.assertEqual(_git(self.bares[repo], "rev-parse", "main"), before)
        sha = _git(self.primary, "rev-parse", "HEAD")[:12]
        self.assertEqual(self.branches(repo), [f"forge-donation/{sha}", "main"])

    def test_the_commit_is_a_bot_commit_naming_the_primary_commit_and_ticket(self) -> None:
        repo = self.add_companion("one")
        self.run_donate("push", "--ticket", TICKET)
        branch = [name for name in self.branches(repo) if name != "main"][0]
        author = _git(self.bares[repo], "log", "-1", "--format=%an <%ae> / %cn <%ce>", branch)
        self.assertEqual(author, f"{donate.BOT_NAME} <{donate.BOT_EMAIL}> / {donate.BOT_NAME} <{donate.BOT_EMAIL}>")
        message = _git(self.bares[repo], "log", "-1", "--format=%B", branch)
        self.assertIn(f"acme/primary@{_git(self.primary, 'rev-parse', 'HEAD')}", message)
        self.assertIn(f"acme/primary#{TICKET}", message)

    def test_the_bot_identity_credits_no_github_account(self) -> None:
        """Guard: red unless the bot email is on the reserved `.invalid` domain, so no GitHub account (a legacy no-reply form credits whoever owns the login) or real mailbox is named."""
        self.assertTrue(donate.BOT_EMAIL.endswith(".invalid"))

    def test_the_pull_request_body_fills_every_template_field_and_names_the_policy(self) -> None:
        self.add_companion("one")
        self.run_donate("push", "--ticket", TICKET)
        body = next(call[3]["body"] for call in self.log if call[1] == "POST")
        fields = check_review_gate.load_pr_template_fields(self.primary / ".github" / "pull_request_template.md")
        self.assertEqual(check_review_gate.template_field_failures(body, fields), [])
        self.assertEqual(check_review_gate.policy_failures(body, "companion"), [])
        self.assertIn(f"Policy: acme/primary@{_git(self.primary, 'rev-parse', 'HEAD')}", body)
        self.assertIn(f"Ticket: acme/primary#{TICKET}", body)
        self.assertIn("donation; reviewed once in the primary repo (SDLC-124)", body)
        self.assertIn("Before: this repo's donated files differ from the primary repo's", body)
        self.assertIn("After: they equal the primary repo's ", body)
        self.assertIn("How: `donate.py` copied the paths", body)
        post = next(call for call in self.log if call[1] == "POST")
        self.assertTrue(post[3]["title"].startswith("Donate the primary repo's forge files at "))
        merged = next(call for call in self.log if call[1] == "PUT")
        branch = post[3]["head"]
        self.assertEqual(merged[3], {"merge_method": "squash", "sha": _git(self.bares["acme/one"], "rev-parse", branch)})
        self.assertEqual((post[3]["base"], post[3]["head"].startswith("forge-donation/")), ("main", True))
        self.assertEqual(
            check_review_gate.check(body, DONATED, role="companion", head_ref=post[3]["head"], donated=DONATED), [],
            "the body and branch donate.py writes must pass the checker's donation shape",
        )

    def test_the_open_pull_request_lookup_is_owner_qualified_and_open_only(self) -> None:
        """Guard: red if the lookup drops the `owner:` prefix on `head` (a same-named fork branch would match) or `state=open` (a closed pull request would be reused)."""
        self.add_companion("one")
        self.run_donate("push", "--ticket", TICKET)
        branch = next(call[3]["head"] for call in self.log if call[1] == "POST")
        lookups = [call[2] for call in self.log if call[1] == "GET"]
        self.assertEqual(lookups, [f"/repos/acme/one/pulls?head=acme:{branch}&state=open"])

    def test_the_copy_and_the_add_each_name_only_manifest_paths(self) -> None:
        self.add_companion("one")
        seen: dict[str, object] = {}
        real = donate.git

        def spy(ctx, cwd, *args):
            if args[0] == "add":
                seen["add"] = list(args)
                seen["staged"] = sorted(line.split()[-1] for line in real(ctx, cwd, "status", "--porcelain", "-uall").splitlines())
            return real(ctx, cwd, *args)

        with mock.patch.object(donate, "git", spy):
            self.run_donate("push")
        self.assertEqual(seen["add"], ["add", "--", *DONATED])
        self.assertEqual(seen["staged"], sorted(DONATED))

    def test_a_separator_precedes_the_clone_url(self) -> None:
        self.add_companion("one")
        argv: list[list[str]] = []
        real = donate.run_git
        with mock.patch.object(donate, "run_git", lambda command, timeout: (argv.append(command), real(command, timeout))[1]):
            self.run_donate("push")
        clone = next(command for command in argv if "clone" in command)
        self.assertEqual(clone[clone.index("--") + 1], str(self.bares["acme/one"]))

    def test_a_rest_error_naming_the_token_is_redacted_by_the_outcome(self) -> None:
        repo = self.add_companion("one")

        class Leaky(FakeGitHub):
            def call(self, method, path, body=None):
                raise RuntimeError(f"HTTP 401 for {TOKEN}")

        self.configure_github = lambda r: Leaky(r, self.log)
        code, out, err = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertNotIn(TOKEN, out + err)
        self.assertIn(f"{repo}: failed: HTTP 401 for ***", out)

    def test_a_git_failure_message_is_redacted_where_it_is_raised(self) -> None:
        ctx = donate.Context(self.primary, TOKEN, [], "acme/primary", "0" * 40)
        with self.assertRaises(donate.DonationError) as caught:
            donate.git(ctx, None, "clone", "--quiet", "--", str(self.base / "absent" / TOKEN), str(self.base / "x"))
        self.assertNotIn(TOKEN, str(caught.exception))
        self.assertIn("***", str(caught.exception))

    def test_a_clone_timeout_naming_the_token_is_redacted_by_the_push_outcome(self) -> None:
        repo = self.add_companion("one")
        with self.clone_times_out():
            code, out, err = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertNotIn(TOKEN, out + err)
        self.assertIn(f"{repo}: failed: Command '[", out)
        self.assertIn("***", out)

    def test_the_token_is_never_printed(self) -> None:
        repo = self.add_companion("one")
        self.missing.add(repo)
        code, out, err = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertNotIn(TOKEN, out + err)
        self.assertIn("***", out)

    def test_the_temporary_clone_is_removed_whatever_happens(self) -> None:
        created: list[str] = []
        real = tempfile.mkdtemp

        def spy(*args, **kwargs):
            created.append(real(*args, **kwargs))
            return created[-1]

        good, bad = self.add_companion("one"), self.add_companion("two")
        self.missing.add(bad)
        with mock.patch.object(tempfile, "mkdtemp", spy):
            self.run_donate("push")
            self.run_donate("check")
        self.assertEqual(len(created), 4)
        self.assertEqual([path for path in created if os.path.exists(path)], [])
        self.assertTrue(good)

    def test_a_refused_merge_is_a_failure(self) -> None:
        repo = self.add_companion("one")
        self.github_options[repo] = {"merge_result": {"merged": False}}
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn(f"{repo}: failed: the merge of pull request 7 was refused", out)

    def test_a_copy_that_does_not_match_the_primary_is_never_merged(self) -> None:
        repo = self.add_companion("one")
        with mock.patch.object(donate, "committed_file", return_value=(b"corrupt\n", False)):
            code, out, _ = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn(f"{repo}: failed: the donated files still differ after the copy", out)
        self.assertEqual([call for call in self.log if call[1] == "PUT"], [])

    def test_a_rerun_reuses_the_branch_and_the_open_pull_request(self) -> None:
        repo = self.add_companion("one")
        self.github_options[repo] = {"merge_result": {"merged": False}}
        self.run_donate("push")
        self.github_options[repo] = {"existing": [{"number": 9, "html_url": "https://example.test/pull/9"}]}
        self.log.clear()
        code, out, _ = self.run_donate("push")
        self.assertEqual((code, out), (0, f"{repo}: merged https://example.test/pull/9\n"))
        self.assertEqual([call[1] for call in self.log], ["GET", "PUT"])

    def _refused_with_nothing_donated(self, repo: str, *args: str) -> str:
        before = _git(self.bares[repo], "rev-parse", "main")
        code, out, err = self.run_donate(*args)
        self.assertEqual(code, 1, (out, err))
        self.assertIn("DONATION REFUSED", err)
        self.assertEqual((out, self.log), ("", []))
        self.assertEqual(self.branches(repo), ["main"])
        self.assertEqual(_git(self.bares[repo], "rev-parse", "main"), before)
        return err

    def test_a_donated_file_that_is_a_symlink_in_the_primary_is_never_copied(self) -> None:
        repo = self.add_companion("one")
        secret = self.base / "outside" / "token.yml"
        _write(secret, "oauth_token: LOCAL_MACHINE_SECRET\n")
        (self.primary / "scripts" / "guard.py").unlink()
        (self.primary / "scripts" / "guard.py").symlink_to(secret)
        self.commit_primary()
        for command in ("push", "check"):
            with self.subTest(command=command):
                err = self._refused_with_nothing_donated(repo, command)
                self.assertIn("scripts/guard.py is, or sits under, the symlink scripts/guard.py", err)

    def test_a_symlink_swapped_in_after_the_checks_is_never_donated(self) -> None:
        # Guard: red if the copy reads the working tree, which follows a link swapped in after `primary_context` checked.
        repo = self.add_companion("one")
        secret = self.base / "outside" / "token.yml"
        _write(secret, "oauth_token: LOCAL_MACHINE_SECRET\n")

        def swap(primary: Path) -> None:
            (primary / "scripts" / "guard.py").unlink()
            (primary / "scripts" / "guard.py").symlink_to(secret)

        self._swap_after_the_checks(swap)
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 0, out)
        branch = [name for name in self.branches(repo) if name != "main"][0]
        self.assertEqual(_git(self.bares[repo], "show", f"{branch}:scripts/guard.py"), "primary content of scripts/guard.py")

    def test_an_edit_made_after_the_checks_is_never_donated(self) -> None:
        # Guard: red if the copy or the recheck reads the working tree instead of the reviewed commit.
        repo = self.add_companion("one")
        self._swap_after_the_checks(lambda primary: _write(primary / "scripts" / "guard.py", "unreviewed edit\n"))
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 0, out)
        branch = [name for name in self.branches(repo) if name != "main"][0]
        self.assertEqual(_git(self.bares[repo], "show", f"{branch}:scripts/guard.py"), "primary content of scripts/guard.py")

    def test_a_donated_file_keeps_its_bytes_and_executable_bit(self) -> None:
        # Guard: red if the copy decodes the file as text or drops the mode the reviewed commit carries.
        repo = self.add_companion("one")
        raw = b"\xff\xfe not utf-8 \x00\r\n"
        (self.primary / "scripts" / "guard.py").write_bytes(raw)
        (self.primary / ".claude" / "hooks" / "session-start.sh").chmod(0o755)
        self.commit_primary()
        self.assertEqual(self.run_donate("push")[0], 0)
        branch = [name for name in self.branches(repo) if name != "main"][0]
        blob = subprocess.run(["git", "-C", str(self.bares[repo]), "show", f"{branch}:scripts/guard.py"], capture_output=True, check=True, env=clean_git_env()).stdout
        self.assertEqual(blob, raw)
        modes = _git(self.bares[repo], "ls-tree", branch, "--", *DONATED)
        self.assertRegex(modes, r"100755 blob \w+\t\.claude/hooks/session-start\.sh")
        self.assertRegex(modes, r"100644 blob \w+\tscripts/guard\.py")

    def test_a_donated_file_under_a_symlinked_directory_in_the_primary_is_never_copied(self) -> None:
        repo = self.add_companion("one")
        outside = self.base / "outside"
        _write(outside / "guard.py", "LOCAL_MACHINE_SECRET\n")
        for entry in (self.primary / "scripts").iterdir():
            entry.unlink()
        (self.primary / "scripts").rmdir()
        (self.primary / "scripts").symlink_to(outside)
        self.commit_primary()
        err = self._refused_with_nothing_donated(repo, "push")
        self.assertIn("is, or sits under, the symlink scripts in the primary", err)

    def test_a_symlinked_directory_in_the_companion_is_never_written_through(self) -> None:
        repo = self.add_companion("one")
        outside = self.base / "outside"
        outside.mkdir()
        work = self.base / "work" / "one"
        (work / "scripts" / "guard.py").unlink()
        (work / "scripts").rmdir()
        (work / "scripts").symlink_to(outside)
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "symlink")
        _git(work, "push", "-q", "origin", "main")
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn("resolves outside the companion clone", out)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertTrue(repo)

    def test_a_symlink_that_stays_inside_the_clone_is_never_written_through(self) -> None:
        # Guard: red if `inside` stops refusing a symlink component, which a resolve-only check lets through (`scripts -> .git`).
        self.add_companion("one")
        work = self.base / "work" / "one"
        (work / "scripts" / "guard.py").unlink()
        (work / "scripts").rmdir()
        (work / "scripts").symlink_to(".git")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "symlink")
        _git(work, "push", "-q", "origin", "main")
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn("is, or sits under, the symlink scripts in the companion clone", out)

    def test_a_committed_symlink_that_reads_equal_is_not_a_match(self) -> None:
        # Guard: red if `differing` compares working-tree files, which follow a committed symlink and read it as equal.
        repo = self.add_companion("one", current=True)
        work = self.base / "work" / "one"
        _write(work / "real.py", (self.primary / "scripts" / "guard.py").read_text())
        (work / "scripts" / "guard.py").unlink()
        (work / "scripts" / "guard.py").symlink_to("../real.py")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "symlink")
        _git(work, "push", "-q", "origin", "main")
        code, out, _ = self.run_donate("check")
        self.assertEqual((code, out.strip()), (0, f"{repo}: differs"))

    def companion_clone(self, repo: str) -> tuple[donate.Context, Path]:
        ctx = donate.primary_context(self.primary, TICKET, False)
        self.configure(ctx)
        clone = self.base / "inspect" / repo.split("/")[1]
        donate.clone_companion(ctx, repo, clone)
        return ctx, clone

    def test_differing_names_a_path_absent_from_the_primary_or_the_companion(self) -> None:
        # Guard: red if either absence stops being reported (a missing path would otherwise fall through to a hash of nothing).
        repo = self.add_companion("one", current=True)
        _git(self.primary, "rm", "-q", "scripts/guard.py")
        _git(self.primary, "commit", "-q", "-m", "drop")
        ctx, clone = self.companion_clone(repo)
        ctx.paths = ["scripts/guard.py", "nowhere.txt"]
        _write(self.primary / "nowhere.txt", "x\n")
        self.commit_primary()
        ctx.sha = _git(self.primary, "rev-parse", "HEAD")
        self.assertEqual(
            donate.differing(ctx, clone),
            ["scripts/guard.py (absent from the primary)", "nowhere.txt (absent from this repo)"],
        )

    def test_a_committed_symlink_whose_target_text_equals_the_content_is_still_refused(self) -> None:
        # Guard: red if the mode comparison goes, since a symlink blob holds its target text and so can hash equal to a file.
        self.add_companion("one", current=True)
        _write(self.primary / "link.txt", "target.txt")
        self.set_donated([*DONATED, "link.txt"])
        self.commit_primary()
        work = self.base / "work" / "one"
        _write(work / "target.txt", "unrelated\n")
        (work / "link.txt").symlink_to("target.txt")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "symlink")
        _git(work, "push", "-q", "origin", "main")
        ctx, clone = self.companion_clone("acme/one")
        self.assertEqual(donate.differing(ctx, clone), ["link.txt"])

    def test_committed_file_refuses_a_symlink_tree_entry_even_with_a_plain_file_on_disk(self) -> None:
        # Guard: red if committed_file's own mode check is dropped; it reads the committed tree entry, not
        # the working tree, so a plain file on disk cannot stand in for a non-blob entry at the reviewed commit.
        blob = _git(self.primary, "hash-object", "-w", "--", "scripts/guard.py")
        _git(self.primary, "update-index", "--add", "--cacheinfo", f"120000,{blob},scripts/guard.py")
        _git(self.primary, "commit", "-q", "-m", "symlink-mode tree entry, plain-file working tree")
        sha = _git(self.primary, "rev-parse", "HEAD")
        self.assertTrue((self.primary / "scripts" / "guard.py").is_file())
        self.assertFalse((self.primary / "scripts" / "guard.py").is_symlink())
        with self.assertRaises(donate.DonationError) as ctx:
            donate.committed_file(self.primary, sha, "scripts/guard.py")
        self.assertIn("is not a regular file at the reviewed commit", str(ctx.exception))

    def test_a_line_ending_filter_cannot_make_the_committed_blob_read_equal(self) -> None:
        # Guard: red if a user's core.autocrlf stops being caught: the companion commit rewrites the CRLF the primary holds, so the committed blobs differ.
        self.add_companion("one", current=True)
        (self.primary / "scripts" / "guard.py").write_bytes(b"a\r\n")
        self.commit_primary()
        config = self.base / "autocrlf.gitconfig"
        _write(config, "[core]\n\tautocrlf = true\n[user]\n\tname = T\n\temail = t@example.invalid\n")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(config)}):
            code, out, _ = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn("still differ after the copy: scripts/guard.py", out)

    def test_a_destination_under_dot_git_is_refused(self) -> None:
        # Guard: red if `inside` stops refusing a `.git` component (a real directory is not a symlink, so only this check stops it).
        clone = self.base / "clone"
        (clone / ".git" / "hooks").mkdir(parents=True)
        for relative in (".git/hooks/pre-commit", "sub/.GIT/config"):
            with self.subTest(relative=relative), self.assertRaises(donate.DonationError) as ctx:
                donate.inside(clone, relative)
            self.assertIn("under .git", str(ctx.exception))
        self.assertEqual(donate.inside(clone, "scripts/guard.py"), (clone / "scripts" / "guard.py").resolve())

    def test_a_hook_the_clone_inherits_never_runs_during_a_donation(self) -> None:
        repo = self.add_companion("one")
        templates = self.base / "templates"
        marker = self.base / "hook-ran"
        for hook in ("pre-commit", "pre-push"):
            _write(templates / "hooks" / hook, f"#!/bin/sh\ntouch {marker}\nexit 1\n")
            (templates / "hooks" / hook).chmod(0o755)
        # GIT_TEMPLATE_DIR, not a `$HOME/.gitconfig`: `run_guard_tests.py` pins GIT_CONFIG_GLOBAL, so a home config is never read.
        with mock.patch.dict(os.environ, {"GIT_TEMPLATE_DIR": str(templates)}):
            probe = self.base / "probe"
            subprocess.run(["git", "init", "-q", str(probe)], env=clean_git_env(), check=True, capture_output=True)
            self.assertTrue((probe / ".git" / "hooks" / "pre-commit").exists())
            code, out, _ = self.run_donate("push")
        self.assertFalse(marker.exists())
        self.assertEqual((code, out), (0, f"{repo}: merged https://example.test/{repo}/pull/7\n"))

    def test_a_signing_configuration_the_clone_inherits_never_applies_to_a_donation(self) -> None:
        """Guard: red if donation commits stop passing `commit.gpgsign=false` (a configured signer would refuse or prompt in an unattended run)."""
        repo = self.add_companion("one")
        config = self.base / "signing-gitconfig"
        inherited = Path(os.environ["GIT_CONFIG_GLOBAL"]).read_text() if os.environ.get("GIT_CONFIG_GLOBAL") else ""
        _write(config, inherited + "\n[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = /bin/false\n")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(config)}):
            code, out, _ = self.run_donate("push")
        self.assertEqual((code, out), (0, f"{repo}: merged https://example.test/{repo}/pull/7\n"))

    def test_a_registry_row_shaped_like_a_flag_is_a_failure_not_a_git_option(self) -> None:
        _write(self.primary / "forge-companions.json", json.dumps({"companions": [{"repo": "--upload-pack=x/y", "path": "../y", "active": True}]}))
        self.commit_primary()
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn("is not an owner/name repository", out)
        self.assertEqual(self.log, [])

    def test_a_malformed_registry_is_refused(self) -> None:
        _write(self.primary / "forge-companions.json", json.dumps({"companions": [{"path": "../y"}]}))
        self.commit_primary()
        code, _, err = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn("is malformed", err)


class MalformedInputTests(Fixture):
    def refused(self, registry: str, command: str = "push") -> str:
        (self.primary / "forge-companions.json").write_text(registry)
        self.commit_primary()
        code, _, err = self.run_donate(command)
        self.assertEqual(code, 1)
        return err

    def test_a_registry_row_that_is_not_an_object_is_refused(self) -> None:
        self.assertIn("is malformed", self.refused(json.dumps({"companions": ["acme/one"]})))

    def test_a_registry_that_is_not_json_is_refused(self) -> None:
        self.assertIn("is malformed", self.refused("{not json"))

    def test_a_primary_without_a_donated_list_is_refused(self) -> None:
        (self.primary / ".forge" / "donated-files.txt").unlink()
        self.commit_primary()
        self.assertIn("DONATION REFUSED", self.run_donate("push")[2])

    def test_a_primary_without_its_own_identity_is_refused(self) -> None:
        for kept in ("", "repo_owner: 'acme'\n", "repo_name: 'primary'\n"):
            with self.subTest(kept=kept):
                (self.primary / "forge-values.yml").write_text(f"role: 'primary'\n{kept}")
                self.commit_primary()
                self.assertIn("no repo_owner and repo_name", self.run_donate("push")[2])

    def test_a_traversal_shaped_row_is_refused_by_push_and_check_before_any_git(self) -> None:
        # Guard: red if push_one or check_one stops calling require_repo.
        for repo in ("a/..", ".x/y"):
            _write(self.primary / "forge-companions.json", json.dumps({"companions": [{"repo": repo, "path": "../y", "active": True}]}))
            self.commit_primary()
            for command in ("push", "check"):
                with self.subTest(repo=repo, command=command):
                    out = self.run_donate(command)[1]
                    self.assertIn(f"{repo}: failed: '{repo}' is not an owner/name repository", out)
                    self.assertEqual(self.log, [])

    def test_check_reports_a_flag_shaped_row_as_a_failure(self) -> None:
        out = self.run_donate("check")[1]
        self.assertEqual(out, "")
        (self.primary / "forge-companions.json").write_text(json.dumps({"companions": [{"repo": "-x/y", "path": "../y", "active": True}]}))
        self.commit_primary()
        self.assertIn("-x/y: failed: '-x/y' is not an owner/name repository", self.run_donate("check")[1])


class MergingGitHub(FakeGitHub):
    """A FakeGitHub whose merge squashes the pull request's branch onto the bare companion's main, so a second phase sees the first."""

    def __init__(self, repo: str, log: list, bare: Path, heads: list, **kwargs) -> None:
        super().__init__(repo, log, **kwargs)
        self.bare, self.heads = bare, heads

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[object, dict]:
        if method == "POST":
            self.heads.append(body["head"])
            super().call(method, path, body)
            return {"number": len(self.heads), "html_url": f"https://example.test/{self.repo}/pull/{len(self.heads)}"}, {}
        if method == "PUT":
            tree = _git(self.bare, "rev-parse", f"refs/heads/{self.heads[-1]}^{{tree}}")
            squash = _git(self.bare, "commit-tree", tree, "-p", "refs/heads/main", "-m", "squash")
            _git(self.bare, "update-ref", "refs/heads/main", squash)
        return super().call(method, path, body)


WORKFLOW = ".github/workflows/lint.yml"


class WithdrawalTests(Fixture):
    """A `!` line withdraws a path: it is removed from a companion, in its own pull request, and nothing else is."""

    def setUp(self) -> None:
        super().setUp()
        self.heads: list[str] = []
        self.withdraw([WORKFLOW])

    def withdraw(self, paths: list[str]) -> None:
        self.set_donated(DONATED)
        text = (self.primary / ".forge" / "donated-files.txt").read_text()
        _write(self.primary / ".forge" / "donated-files.txt", text + "".join(f"!{path}\n" for path in paths))
        self.commit_primary()

    def configure_github(self, repo: str) -> FakeGitHub:
        return MergingGitHub(repo, self.log, self.bares[repo], self.heads)

    def test_a_stale_companion_gets_a_copy_pull_request_then_a_withdrawal_that_deletes_only_the_withdrawn_path(self) -> None:
        repo = self.add_companion("one", extra={WORKFLOW: "old\n", ".github/workflows/own.yml": "own\n"})
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 0, out)
        self.assertEqual([call[1] for call in self.log if call[1] in ("POST", "PUT")], ["POST", "PUT", "POST", "PUT"])
        tree = _git(self.bares[repo], "ls-tree", "-r", "--name-only", "main").split()
        self.assertNotIn(WORKFLOW, tree)
        for kept in (".github/workflows/own.yml", "own.txt", *DONATED):
            self.assertIn(kept, tree)
        bodies = [call[3]["body"] for call in self.log if call[1] == "POST" and "body" in (call[3] or {})]
        self.assertIn("copied the paths", bodies[0])
        self.assertNotIn("withdrawn paths are gone", bodies[0])
        self.assertIn("donated files differ", bodies[0])
        self.assertIn("removed the paths the primary's", bodies[1])
        self.assertIn("the withdrawn paths are gone", bodies[1])
        self.assertIn("holds files the primary repo withdraws", bodies[1])
        self.assertEqual(out, f"{repo}: merged https://example.test/{repo}/pull/1 https://example.test/{repo}/pull/2\n")
        sha = _git(self.primary, "rev-parse", "HEAD")[:12]
        copy, withdrawal = f"forge-donation/{sha}", f"forge-donation/{sha}-withdraw"
        self.assertIn(withdrawal, self.branches(repo))
        self.assertEqual(_git(self.bares[repo], "diff", "--name-only", f"{copy}~1", copy).split(), sorted(DONATED))
        self.assertEqual(_git(self.bares[repo], "diff", "--name-only", f"{withdrawal}~1", withdrawal).split(), [WORKFLOW])

    def test_a_current_companion_holding_a_withdrawn_path_gets_only_the_withdrawal(self) -> None:
        repo = self.add_companion("one", current=True, extra={WORKFLOW: "old\n"})
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 0, out)
        self.assertEqual(out, f"{repo}: merged https://example.test/{repo}/pull/1\n")
        self.assertEqual(len([call for call in self.log if call[1] == "PUT"]), 1)
        self.assertNotIn(WORKFLOW, _git(self.bares[repo], "ls-tree", "-r", "--name-only", "main").split())

    def test_a_companion_without_the_withdrawn_path_is_unchanged(self) -> None:
        repo = self.add_companion("one", current=True)
        code, out, _ = self.run_donate("push")
        self.assertEqual((code, out, self.log), (0, f"{repo}: unchanged\n", []))

    def test_a_path_that_is_neither_donated_nor_withdrawn_is_never_deleted(self) -> None:
        repo = self.add_companion("one", current=True, extra={WORKFLOW: "old\n", ".github/workflows/tests.yml": "kept\n"})
        self.run_donate("push")
        self.assertIn(".github/workflows/tests.yml", _git(self.bares[repo], "ls-tree", "-r", "--name-only", "main").split())

    def test_init_refuses_a_companion_holding_a_withdrawn_path_before_any_pull_request(self) -> None:
        """Guard: red if `init` stops refusing, which would delete a file the primary never donated."""
        repo = self.add_companion("new", extra={WORKFLOW: "the companion's own\n"})
        registry = json.loads((self.primary / "forge-companions.json").read_text())
        registry["companions"] = []
        _write(self.primary / "forge-companions.json", json.dumps(registry))
        self.commit_primary()
        code, out, _ = self.run_donate("init", repo)
        self.assertEqual(code, 1)
        self.assertIn(f"{WORKFLOW} already exists", out)
        self.assertEqual([call for call in self.log if call[1] in ("POST", "PUT")], [])
        self.assertEqual(self.branches(repo), ["main"])
        self.assertIn(WORKFLOW, _git(self.bares[repo], "ls-tree", "-r", "--name-only", "main").split())
        self.assertEqual(json.loads((self.primary / "forge-companions.json").read_text())["companions"], [])

    def new_registry_companion(self, name: str, **kwargs) -> str:
        repo = self.add_companion(name, **kwargs)
        registry = json.loads((self.primary / "forge-companions.json").read_text())
        registry["companions"] = []
        _write(self.primary / "forge-companions.json", json.dumps(registry))
        self.commit_primary()
        return repo

    def test_init_never_runs_the_withdrawal_phase(self) -> None:
        """Guard: red if `init` re-enters the withdrawal after its copy merged; a failure there strands the seeds."""
        repo = self.new_registry_companion("new")
        with mock.patch.object(donate, "withdraw_donation", side_effect=donate.DonationError("fetch failed")):
            code, out, _ = self.run_donate("init", repo)
        self.assertEqual(code, 0, out)
        self.assertIn("register-companion-new", _git(self.primary, "branch", "--list").replace("*", "").split())

    def test_init_accepts_a_withdrawn_path_under_a_symlinked_directory_and_deletes_nothing(self) -> None:
        repo = self.new_registry_companion("new")
        work = self.base / "work" / "new"
        (work / ".github").mkdir()
        (work / "real").mkdir()
        (work / ".github" / "workflows").symlink_to("../real")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "linked dir")
        _git(work, "push", "-q", "origin", "main")
        code, out, _ = self.run_donate("init", repo)
        self.assertEqual(code, 0, out)
        self.assertIn(".github/workflows", _git(self.bares[repo], "ls-tree", "-r", "--name-only", "main").split())

    def test_init_refuses_a_withdrawn_path_held_by_main_when_the_default_branch_is_another(self) -> None:
        """Guard: red if the refusal reads the clone's default branch instead of `main`, which the donation targets."""
        repo = self.new_registry_companion("new", extra={WORKFLOW: "the companion's own\n"})
        work = self.base / "work" / "new"
        _git(work, "checkout", "-q", "-b", "trunk")
        _git(work, "rm", "-q", WORKFLOW)
        _git(work, "commit", "-q", "-m", "trunk without it")
        _git(work, "push", "-q", "origin", "trunk")
        _git(self.bares[repo], "symbolic-ref", "HEAD", "refs/heads/trunk")
        code, out, _ = self.run_donate("init", repo)
        self.assertEqual(code, 1)
        self.assertIn(f"{WORKFLOW} already exists", out)
        self.assertIn(WORKFLOW, _git(self.bares[repo], "ls-tree", "-r", "--name-only", "main").split())
        self.assertEqual(self.branches(repo), ["main", "trunk"])

    def test_check_compares_main_when_the_default_branch_is_another(self) -> None:
        repo = self.add_companion("one")
        self.assertEqual(self.run_donate("push")[0], 0)
        work = self.base / "work" / "one"
        _git(work, "pull", "-q", "origin", "main")
        _git(work, "checkout", "-q", "-b", "trunk")
        _write(work / DONATED[0], "changed\n")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "trunk")
        _git(work, "push", "-q", "origin", "trunk")
        _git(self.bares[repo], "symbolic-ref", "HEAD", "refs/heads/trunk")
        _write(self.primary / DONATED[0], "changed\n")
        _git(self.primary, "add", "-A")
        _git(self.primary, "commit", "-q", "-m", "change")
        code, out, _ = self.run_donate("check")
        self.assertIn("differs", out)

    def test_init_refuses_a_seed_held_by_main_when_the_default_branch_is_another(self) -> None:
        """Guard: red if the seed check or the copy branch starts from the default branch, not `main`."""
        repo = self.new_registry_companion("new", extra={"CLAUDE.md": "the companion's own rules\n"})
        work = self.base / "work" / "new"
        _git(work, "checkout", "-q", "-b", "trunk")
        _git(work, "rm", "-q", "CLAUDE.md")
        _git(work, "commit", "-q", "-m", "trunk without it")
        _git(work, "push", "-q", "origin", "trunk")
        _git(self.bares[repo], "symbolic-ref", "HEAD", "refs/heads/trunk")
        code, out, _ = self.run_donate("init", repo)
        self.assertEqual(code, 1)
        self.assertIn("CLAUDE.md already exists", out)

    def test_a_donation_branch_starts_from_main_when_the_default_branch_is_another(self) -> None:
        repo = self.add_companion("one")
        work = self.base / "work" / "one"
        _git(work, "checkout", "-q", "-b", "trunk")
        _write(work / "trunk-only.txt", "only on trunk\n")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "trunk work")
        _git(work, "push", "-q", "origin", "trunk")
        _git(self.bares[repo], "symbolic-ref", "HEAD", "refs/heads/trunk")
        self.assertEqual(self.run_donate("push")[0], 0)
        self.assertNotIn("trunk-only.txt", _git(self.bares[repo], "ls-tree", "-r", "--name-only", "main").split())
        sha = _git(self.primary, "rev-parse", "HEAD")[:12]
        self.assertEqual(_git(self.bares[repo], "diff", "--name-only", f"forge-donation/{sha}~1", f"forge-donation/{sha}").split(), sorted(DONATED))

    def test_init_accepts_a_companion_without_the_withdrawn_path(self) -> None:
        repo = self.add_companion("new")
        registry = json.loads((self.primary / "forge-companions.json").read_text())
        registry["companions"] = []
        _write(self.primary / "forge-companions.json", json.dumps(registry))
        self.commit_primary()
        code, out, _ = self.run_donate("init", repo)
        self.assertEqual(code, 0, out)

    def test_a_withdrawn_symlink_is_refused_and_main_is_untouched(self) -> None:
        repo = self.add_companion("one", current=True)
        work = self.base / "work" / "one"
        (work / ".github" / "workflows").mkdir(parents=True)
        (work / WORKFLOW).symlink_to("../../own.txt")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "link")
        _git(work, "push", "-q", "origin", "main")
        before = _git(self.bares[repo], "rev-parse", "main")
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn("symlink", out)
        self.assertEqual(_git(self.bares[repo], "rev-parse", "main"), before)

    def test_a_withdrawn_path_under_a_symlinked_directory_is_refused(self) -> None:
        repo = self.add_companion("one", current=True)
        work = self.base / "work" / "one"
        (work / ".github").mkdir()
        (work / "real").mkdir()
        (work / ".github" / "workflows").symlink_to("../real")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "linked dir")
        _git(work, "push", "-q", "origin", "main")
        before = _git(self.bares[repo], "rev-parse", "main")
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn("symlink", out)
        self.assertEqual(_git(self.bares[repo], "rev-parse", "main"), before)

    def test_a_withdrawn_path_that_looks_like_a_pathspec_is_removed_literally(self) -> None:
        """Guard: red if `git rm` loses `--literal-pathspecs`; a leading colon is pathspec magic."""
        self.withdraw([WORKFLOW, ":w.txt", "-w.txt", "absent.txt"])
        repo = self.add_companion("one", current=True, extra={WORKFLOW: "old\n", ":w.txt": "old\n", "-w.txt": "old\n"})
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 0, out)
        tree = _git(self.bares[repo], "ls-tree", "-r", "--name-only", "main").split()
        for gone in (":w.txt", "-w.txt", WORKFLOW):
            self.assertNotIn(gone, tree)

    def test_the_withdrawal_branch_is_one_commit_on_the_companions_fetched_main(self) -> None:
        """Guard: red if the clone is not reset to the companion's `main` before the withdrawal branch is cut."""
        repo = self.add_companion("one", extra={WORKFLOW: "old\n"})
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 0, out)
        sha = _git(self.primary, "rev-parse", "HEAD")[:12]
        self.assertEqual(_git(self.bares[repo], "rev-list", "--count", f"main~1..forge-donation/{sha}-withdraw"), "1")

    def test_a_path_the_primary_still_holds_is_never_merged_as_withdrawn(self) -> None:
        """Guard: red if the withdrawal's own pre-merge comparison is dropped."""
        repo = self.add_companion("one", current=True, extra={WORKFLOW: "old\n"})
        _write(self.primary / WORKFLOW, "still here\n")
        self.commit_primary()
        before = _git(self.bares[repo], "rev-parse", "main")
        code, out, _ = self.run_donate("push")
        self.assertEqual(code, 1, out)
        self.assertIn("after the withdrawal", out)
        self.assertEqual([call for call in self.log if call[1] == "PUT"], [])
        self.assertEqual(_git(self.bares[repo], "rev-parse", "main"), before)

    def test_check_reports_differs_for_a_leftover_withdrawn_path(self) -> None:
        stale = self.add_companion("one", current=True, extra={WORKFLOW: "old\n"})
        clean = self.add_companion("two", current=True)
        code, out, _ = self.run_donate("check")
        self.assertEqual((code, out), (0, f"{stale}: differs\n{clean}: matches\n"))
        self.assertEqual(self.log, [])


class RefusalTests(Fixture):
    def test_a_dirty_primary_checkout_is_refused(self) -> None:
        self.add_companion("one")
        _write(self.primary / "scripts" / "guard.py", "edited, unreviewed\n")
        code, _, err = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn("must be a clean main", err)
        self.assertEqual(self.log, [])

    def test_a_primary_checkout_off_main_is_refused(self) -> None:
        self.add_companion("one")
        _git(self.primary, "checkout", "-q", "-b", "topic")
        self.assertIn("must be a clean main", self.run_donate("push")[2])

    def test_only_a_primary_role_donates(self) -> None:
        self.add_companion("one")
        _write(self.primary / "forge-values.yml", "role: 'companion'\nrepo_owner: 'acme'\nrepo_name: 'primary'\n")
        self.commit_primary()
        code, _, err = self.run_donate("push")
        self.assertEqual(code, 1)
        self.assertIn("only a primary repo donates", err)

    def test_a_missing_token_stops_push_and_init_but_not_check(self) -> None:
        self.add_companion("one")
        with mock.patch.dict(os.environ):
            os.environ.pop("GITHUB_TOKEN")
            self.assertIn("GITHUB_TOKEN is not set", self.run_donate("push")[2])
            self.assertIn("GITHUB_TOKEN is not set", self.run_donate("init", "acme/new")[2])
            self.assertEqual(self.run_donate("check")[0], 0)

    def test_a_push_or_init_without_a_ticket_is_refused_before_anything_is_donated(self) -> None:
        """Guard: red if `--ticket` becomes optional again; ADR-0019 backs every donation by a ticket and a pull request."""
        self.add_companion("one")
        for args in (("push",), ("init", "acme/new")):
            with self.subTest(command=args[0]), self.assertRaises(SystemExit):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.run_donate(*args, ticket=None)
        self.assertEqual(self.log, [])

    def test_check_needs_no_ticket(self) -> None:
        """Guard: red if the ticket requirement spreads to the read-only `check`."""
        self.assertEqual(self.run_donate("check", ticket=None)[0], 0)

    def test_a_ticket_must_be_a_number(self) -> None:
        for args in (("push", "--ticket", "4;2"), ("init", "owner/one", "--ticket", "4;2")):
            with self.subTest(command=args[0]), self.assertRaises(SystemExit):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.run_donate(*args)


class CheckTests(Fixture):
    def test_check_reports_each_companion_and_writes_nothing(self) -> None:
        stale, current = self.add_companion("one"), self.add_companion("two", current=True)
        code, out, _ = self.run_donate("check")
        self.assertEqual((code, out), (0, f"{stale}: differs\n{current}: matches\n"))
        self.assertEqual(self.log, [])
        self.assertEqual((self.branches(stale), self.branches(current)), (["main"], ["main"]))

    def test_a_clone_timeout_naming_the_token_is_redacted_by_the_check_outcome(self) -> None:
        repo = self.add_companion("one")
        with self.clone_times_out():
            code, out, err = self.run_donate("check")
        self.assertEqual(code, 1)
        self.assertNotIn(TOKEN, out + err)
        self.assertIn(f"{repo}: failed: Command '[", out)
        self.assertIn("***", out)

    def test_check_exits_1_for_a_companion_it_could_not_read(self) -> None:
        repo = self.add_companion("one")
        self.missing.add(repo)
        code, out, _ = self.run_donate("check")
        self.assertEqual(code, 1)
        self.assertIn(f"{repo}: failed: ", out)


class InitTests(Fixture):
    def new_companion(self, name: str = "new", files: dict[str, str] | None = None) -> str:
        repo = self.add_companion(name, extra=files)
        registry = json.loads((self.primary / "forge-companions.json").read_text())
        registry["companions"] = []
        _write(self.primary / "forge-companions.json", json.dumps(registry))
        self.commit_primary()
        return repo

    def test_init_donates_the_seeds_with_the_files_and_registers_the_row(self) -> None:
        repo = self.new_companion()
        code, out, _ = self.run_donate("init", repo)
        self.assertEqual(code, 0)
        self.assertIn(f"{repo}: merged ", out)
        self.assertIn("approves its external imports once", out)
        self.assertIn("needs FORGE_PRIMARY_ROOT set, or an absolute import", out)
        self.assertIn("python3 scripts/bootstrap.py", out)
        branch = [name for name in self.branches(repo) if name != "main"][0]
        values = _git(self.bares[repo], "show", f"{branch}:forge-values.yml")
        for key in ("pmr_ref", "arch_ref", "ideas_ref", "hanging_ref", "lfs_ref"):
            self.assertIn(f"\n{key}: ''\n", values)
            self.assertNotIn(f"v-{key}", values)
        for expected in ("role: 'companion'", "primary_repo: 'acme/primary'", "primary_path: '../primary'", "repo_name: 'new'", "setup_command: 'v-setup_command'"):
            self.assertIn(expected, values)
        claude = _git(self.bares[repo], "show", f"{branch}:CLAUDE.md")
        self.assertIn("# Working on new", claude)
        self.assertNotRegex(claude, r"\{\{")
        self.assertEqual(json.loads((self.primary / "forge-companions.json").read_text())["companions"], [{"repo": repo, "path": "../new", "active": True}])
        changed = _git(self.bares[repo], "diff", "--name-only", f"main..{branch}").split()
        self.assertEqual(sorted(changed), sorted([*DONATED, "CLAUDE.md", "forge-values.yml", *PER_REPO_DOCS]))
        for target in PER_REPO_DOCS:
            seed = (SEED_SOURCE / f"{Path(target).name}.seed").read_text()
            self.assertEqual(_git(self.bares[repo], "show", f"{branch}:{target}"), seed.rstrip("\n"), target)

    def test_the_per_repo_docs_come_from_the_shipped_seed_not_the_primarys_own_copy(self) -> None:
        """Guard: red if a seed's source becomes the primary's `docs/agents/` doc, which holds the primary's own content."""
        repo = self.new_companion()
        _write(self.primary / "docs" / "agents" / "lessons.md", "the primary's own lessons\n")
        self.commit_primary()
        self.run_donate("init", repo)
        branch = [name for name in self.branches(repo) if name != "main"][0]
        shown = _git(self.bares[repo], "show", f"{branch}:docs/agents/lessons.md")
        self.assertNotIn("primary's own lessons", shown)
        self.assertEqual(shown, (SEED_SOURCE / "lessons.md.seed").read_text().rstrip("\n"))

    def test_init_fills_the_companions_own_owner_and_name(self) -> None:
        self.new_companion("new")
        self.bares["other/new"] = self.bares.pop("acme/new")
        self.run_donate("init", "other/new")
        branch = [name for name in self.branches("other/new") if name != "main"][0]
        values = _git(self.bares["other/new"], "show", f"{branch}:forge-values.yml")
        self.assertIn("repo_owner: 'other'", values)
        self.assertIn("repo_name: 'new'", values)

    def test_init_keeps_the_rows_already_registered(self) -> None:
        existing = self.add_companion("old")
        repo = self.new_companion("new")
        _write(self.primary / "forge-companions.json", json.dumps({"companions": [{"repo": existing, "path": "../old", "active": False}]}))
        self.commit_primary()
        self.assertEqual(self.run_donate("init", repo)[0], 0)
        rows = json.loads((self.primary / "forge-companions.json").read_text())["companions"]
        self.assertEqual([row["repo"] for row in rows], [existing, repo])
        self.assertFalse(rows[0]["active"])

    def test_init_creates_the_registry_when_there_is_none(self) -> None:
        repo = self.new_companion()
        (self.primary / "forge-companions.json").unlink()
        self.commit_primary()
        self.assertEqual(self.run_donate("init", repo)[0], 0)
        self.assertEqual(json.loads((self.primary / "forge-companions.json").read_text()), {"companions": [{"repo": repo, "path": "../new", "active": True}]})

    def test_a_seed_edited_after_the_checks_is_never_donated(self) -> None:
        # Guard: red if `init` reads the seeds from the working tree rather than the reviewed commit.
        repo = self.new_companion()
        self._swap_after_the_checks(lambda primary: _write(primary / ".forge" / "companion" / "CLAUDE.md.seed", "unreviewed seed {{ repo_name }}\n"))
        self.assertEqual(self.run_donate("init", repo)[0], 0)
        branch = [name for name in self.branches(repo) if name != "main"][0]
        self.assertIn("# Working on new", _git(self.bares[repo], "show", f"{branch}:CLAUDE.md"))

    def test_init_commits_the_registry_row_on_a_branch_and_leaves_main_clean(self) -> None:
        # Guard: red if init writes the row onto `main`, which leaves it dirty so the next donate run refuses.
        repo = self.new_companion()
        code, out, _ = self.run_donate("init", repo)
        self.assertEqual(code, 0)
        # Guard: red if the success line goes; it is the only prompt that says the row sits unpushed on a branch.
        self.assertIn("Registered acme/new on the branch register-companion-new of the primary, with main untouched: push it, open its pull request, then return to main.", out)
        self.assertEqual(_git(self.primary, "branch", "--show-current"), "register-companion-new")
        self.assertEqual(_git(self.primary, "status", "--porcelain"), "")
        self.assertEqual(json.loads(_git(self.primary, "show", "main:forge-companions.json"))["companions"], [])
        self.assertEqual(json.loads(_git(self.primary, "show", "HEAD:forge-companions.json"))["companions"], [{"repo": repo, "path": "../new", "active": True}])
        self.assertEqual(_git(self.primary, "log", "-1", "--format=%ae"), donate.BOT_EMAIL)
        _git(self.primary, "checkout", "-q", "main")
        self.assertEqual(self.run_donate("check")[0], 0)

    def test_init_reports_a_registry_branch_that_cannot_be_made(self) -> None:
        repo = self.new_companion()
        _git(self.primary, "branch", "register-companion-new")
        code, _, err = self.run_donate("init", repo)
        self.assertEqual(code, 1)
        self.assertIn("merged but its registry row was not committed", err)

    def test_init_writes_a_value_with_a_single_quote_as_valid_yaml(self) -> None:
        # Guard: red if render_seed stops doubling single quotes for forge-values.yml, or doubles them in CLAUDE.md as well.
        repo = self.new_companion()
        quoted = self.base / "pri'mary"
        self.primary.rename(quoted)
        self.primary = quoted
        text = (self.primary / "forge-values.yml").read_text().replace("setup_command: 'v-setup_command'", "setup_command: 'it''s ok'")
        _write(self.primary / "forge-values.yml", text)
        self.commit_primary()
        self.assertEqual(self.run_donate("init", repo)[0], 0)
        branch = [name for name in self.branches(repo) if name != "main"][0]
        written = _git(self.bares[repo], "show", f"{branch}:forge-values.yml")
        self.assertIn("setup_command: 'it''s ok'", written)
        self.assertIn("primary_path: '../pri''mary'", written)
        parse_dir = self.base / "parsed"
        _write(parse_dir / "forge-values.yml", written)
        values = donate.forge_values.read_values(parse_dir)
        self.assertEqual((values["setup_command"], values["primary_path"]), ("it's ok", "../pri'mary"))
        self.assertIn("@../pri'mary/.forge/entrypoint.md", _git(self.bares[repo], "show", f"{branch}:CLAUDE.md"))

    def test_init_never_writes_a_seed_through_a_dangling_symlink_leading_outside_the_clone(self) -> None:
        for seed in ("CLAUDE.md", "forge-values.yml"):
            with self.subTest(seed=seed):
                repo = self.new_companion(seed.split(".")[0].lower())
                outside = self.base / f"outside-{seed}"
                work = self.base / "work" / seed.split(".")[0].lower()
                (work / seed).symlink_to(outside)
                _git(work, "add", "-A")
                _git(work, "commit", "-q", "-m", "dangling seed link")
                _git(work, "push", "-q", "origin", "main")
                code, out, _ = self.run_donate("init", repo)
                self.assertEqual(code, 1)
                self.assertIn(f"{repo}: failed: {seed} resolves outside the companion clone", out)
                self.assertFalse(outside.exists())
                self.assertEqual(json.loads((self.primary / "forge-companions.json").read_text()), {"companions": []})

    def test_init_donates_the_seeds_even_when_the_donated_files_already_match(self) -> None:
        repo = self.add_companion("new", current=True)
        _write(self.primary / "forge-companions.json", json.dumps({"companions": []}))
        self.commit_primary()
        self.assertIn(f"{repo}: merged ", self.run_donate("init", repo)[1])
        branch = [name for name in self.branches(repo) if name != "main"][0]
        self.assertEqual(sorted(_git(self.bares[repo], "diff", "--name-only", f"main..{branch}").split()), sorted(["CLAUDE.md", "forge-values.yml", *PER_REPO_DOCS]))

    def test_init_computes_the_primary_path_from_the_given_path(self) -> None:
        repo = self.new_companion()
        self.run_donate("init", repo, "--path", "../sub/new")
        branch = [name for name in self.branches(repo) if name != "main"][0]
        self.assertIn("primary_path: '../../primary'", _git(self.bares[repo], "show", f"{branch}:forge-values.yml"))

    def test_init_refuses_a_repo_already_in_the_registry(self) -> None:
        repo = self.add_companion("one")
        code, _, err = self.run_donate("init", repo)
        self.assertEqual(code, 1)
        self.assertIn("is already in forge-companions.json", err)
        self.assertEqual(self.log, [])

    def test_init_refuses_a_repo_already_in_the_registry_whatever_its_case(self) -> None:
        for registered, requested in (("acme/one", "ACME/One"), ("ACME/One", "acme/one")):
            with self.subTest(registered=registered, requested=requested):
                _write(self.primary / "forge-companions.json", json.dumps({"companions": [{"repo": registered, "path": "../one", "active": True}]}))
                self.commit_primary()
                code, _, err = self.run_donate("init", requested)
                self.assertEqual(code, 1)
                self.assertIn(f"{requested} is already in forge-companions.json", err)
                self.assertEqual(self.log, [])

    def test_init_never_overwrites_a_companions_own_seed_file(self) -> None:
        repo = self.new_companion(files={"CLAUDE.md": "the companion's own rules\n"})
        code, out, _ = self.run_donate("init", repo)
        self.assertEqual(code, 1)
        self.assertIn("CLAUDE.md already exists", out)
        self.assertEqual(self.branches(repo), ["main"])
        self.assertEqual(json.loads((self.primary / "forge-companions.json").read_text())["companions"], [])

    def test_init_never_overwrites_a_companions_own_per_repo_doc(self) -> None:
        """Guard: red if a docs/agents seed target is written over a file the companion already has."""
        repo = self.new_companion(files={"docs/agents/lessons.md": "the companion's own lessons\n"})
        code, out, _ = self.run_donate("init", repo)
        self.assertEqual(code, 1)
        self.assertIn("docs/agents/lessons.md already exists", out)
        self.assertEqual(self.branches(repo), ["main"])

    def test_init_leaves_the_registry_alone_when_the_donation_fails(self) -> None:
        repo = self.new_companion()
        self.github_options[repo] = {"merge_result": {"merged": False}}
        self.assertEqual(self.run_donate("init", repo)[0], 1)
        self.assertEqual(json.loads((self.primary / "forge-companions.json").read_text())["companions"], [])

    def test_init_refuses_an_absolute_path_and_a_bad_repo(self) -> None:
        for args in (("acme/new", "--path", "/tmp/new"), ("acme/ne w",), ("acme",), ("a/..",), (".x/y",)):
            with self.subTest(args=args):
                self.assertIn("not a registrable companion", self.run_donate("init", *args)[2])

    def test_a_seed_that_is_a_symlink_in_the_primary_is_never_donated(self) -> None:
        repo = self.new_companion()
        secret = self.base / "outside" / "token.yml"
        _write(secret, "oauth_token: LOCAL_MACHINE_SECRET\n")
        seed = self.primary / ".forge" / "companion" / "CLAUDE.md.seed"
        seed.unlink()
        seed.symlink_to(secret)
        self.commit_primary()
        code, out, err = self.run_donate("init", repo)
        self.assertEqual(code, 1)
        self.assertIn("the seed CLAUDE.md.seed is, or sits under, the symlink .forge/companion/CLAUDE.md.seed", err)
        self.assertEqual((out, self.log), ("", []))

    def test_a_seed_key_the_primary_lacks_is_refused_before_any_clone(self) -> None:
        repo = self.new_companion()
        _write(self.primary / "forge-values.yml", "role: 'primary'\nrepo_owner: 'acme'\nrepo_name: 'primary'\n")
        self.commit_primary()
        code, _, err = self.run_donate("init", repo)
        self.assertEqual(code, 1)
        self.assertIn("does not carry", err)
        self.assertEqual(self.log, [])


class RepoReferenceCallerTests(unittest.TestCase):
    def test_require_repo_accepts_a_reference_and_refuses_a_traversal(self) -> None:
        donate.require_repo("acme/new")
        for repo in ("a/..", ".x/y", "-x/y", "a/b/c", "a b/c", ""):
            with self.subTest(repo=repo), self.assertRaises(donate.DonationError) as ctx:
                donate.require_repo(repo)
            self.assertIn("is not an owner/name repository", str(ctx.exception))


class RenderSeedTests(unittest.TestCase):
    def test_a_key_may_hold_capitals_underscores_and_digits(self) -> None:
        self.assertEqual(donate.render_seed("{{ Ab_1 }}{{ _x }}{{ Z }}", {"Ab_1": "1", "_x": "2", "Z": "3"}), "123")

    def test_yaml_quoting_doubles_single_quotes_only_when_asked(self) -> None:
        self.assertEqual(donate.render_seed("'{{ x }}'", {"x": "a'b"}, yaml_quoted=True), "'a''b'")
        self.assertEqual(donate.render_seed("`{{ x }}`", {"x": "a'b"}), "`a'b`")

    def test_the_script_runs_as_a_program(self) -> None:
        done = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("init", done.stdout)

    def test_fills_each_key_and_refuses_an_unknown_one(self) -> None:
        self.assertEqual(donate.render_seed("a {{ x }} b {{ y }}", {"x": "1", "y": "2"}), "a 1 b 2")
        with self.assertRaises(ValueError):
            donate.render_seed("{{ missing }}", {})

    def test_the_shipped_seeds_use_only_keys_the_values_template_carries(self) -> None:
        template = (Path(__file__).resolve().parent.parent / "forge-values.yml.jinja").read_text()
        carried = set(re.findall(r"^([A-Za-z_]\w*):", template, re.MULTILINE)) | {"primary_repo", "primary_path"}
        used = {key for seed in SEED_SOURCE.iterdir() for key in re.findall(r"\{\{ (\w+) \}\}", seed.read_text())}
        self.assertEqual(used - carried, set())


if __name__ == "__main__":
    unittest.main()
