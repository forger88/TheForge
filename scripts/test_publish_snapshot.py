"""Guard tests for publish_snapshot.py: each one goes red if the check it names is removed.

Standalone, standard-library-only:

    python3 scripts/test_publish_snapshot.py
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_snapshot as ps  # noqa: E402
from _git_env import clean_git_env  # noqa: E402

SCRIPTS_DIR = Path(__file__).resolve().parent
SCRIPT = SCRIPTS_DIR / "publish_snapshot.py"
PLANTED = "zzplantedterm9"
NOTES = "# Release notes\n\nThe first release.\n"


def scratch_script_root(root: Path) -> Path:
    """A standalone copy of publish_snapshot.py and its sibling scripts, rooted
    at `root`, with no committed .theforge-denylist of its own and (being a
    bare tempdir with no .git) no recognisable remote either, so
    check-denylist.sh's own "no denylist; skipping" branch fires for real
    rather than merely being simulated."""
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    for name in ("publish_snapshot.py", "_git_env.py", "check-denylist.sh", "denylist-path.sh"):
        shutil.copy(SCRIPTS_DIR / name, scripts / name)
    return root


def git(cwd: Path, *args: str) -> str:
    env = dict(clean_git_env(), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", TZ="Asia/Tokyo")
    out = subprocess.run(["git", "-C", str(cwd), *args], env=env, capture_output=True, text=True, check=True)
    return out.stdout


class Fixture:
    """A scratch staging repository with a tagged release, and an empty bare public repository."""

    def __init__(self, tmp: str, files: dict[str, str] | None = None) -> None:
        self.tmp = Path(tmp)
        self.staging = self.tmp / "staging"
        self.public = self.tmp / "public.git"
        self.denylist = self.tmp / "denylist.txt"
        self.denylist.write_text(f"{PLANTED}\n")
        self.staging.mkdir()
        git(self.staging, "init", "-q", "-b", "main")
        self.write(files or {
            "README.md": "staging readme\n",
            "docs/release-notes.md": NOTES,
            ".theforge-denylist": "secret-list\n",
            "nested/.theforge-denylist-allow": "x:y\n",
            "template/file.txt": "template\n",
        })
        self.commit_and_tag("v0.1.0")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.public)], check=True, env=clean_git_env())

    def write(self, files: dict[str, str]) -> None:
        for rel, text in files.items():
            path = self.staging / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def commit_and_tag(self, tag: str) -> None:
        git(self.staging, "add", "-A", "-f")
        git(self.staging, "commit", "-q", "-m", "release")
        git(self.staging, "tag", tag)

    def publish(self, *extra: str, version: str = "v0.1.0", denylist: Path | None = None,
                env_extra: dict[str, str] | None = None, script: Path | None = None,
                no_denylist: bool = False) -> subprocess.CompletedProcess:
        env = dict(clean_git_env(), TZ="Asia/Tokyo")
        if no_denylist:
            # No override at all, so resolution falls through to
            # ~/.theforge-denylist / the committed file (both absent for a
            # `script=scratch_script_root(...)` copy).
            env.pop("THEFORGE_DENYLIST_FILE", None)
        else:
            env["THEFORGE_DENYLIST_FILE"] = str(denylist or self.denylist)
        env.update(env_extra or {})
        cmd = [sys.executable, str(script or SCRIPT), "--version", version, "--remote", str(self.public),
               "--repo", str(self.staging), "--require-ancestor-of", "HEAD", *extra]
        return subprocess.run(cmd, env=env, capture_output=True, text=True)

    def public_commits(self, ref: str = "publish-v0.1.0") -> list[str]:
        out = subprocess.run(["git", "-C", str(self.public), "log", "--format=%H", ref],
                             env=clean_git_env(), capture_output=True, text=True)
        return out.stdout.split()

    def public_files(self, ref: str = "publish-v0.1.0") -> list[str]:
        return git(self.public, "ls-tree", "-r", "--name-only", ref).split()

    def public_show(self, path: str, ref: str = "publish-v0.1.0") -> str:
        return git(self.public, "show", f"{ref}:{path}")

    def merge_into_main(self, ref: str) -> None:
        """Stand in for the squash merge of the publish PR."""
        git(self.public, "update-ref", "refs/heads/main", f"refs/heads/{ref}")


class PublishesCleanSnapshots(unittest.TestCase):
    def test_first_publish_is_one_commit_with_the_fixed_identity_at_utc(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            result = fx.publish()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(fx.public_commits()), 1)
            fmt = git(fx.public, "log", "-1", "--format=%an|%ae|%cn|%ce|%ad|%cd|%B", "--date=raw", "publish-v0.1.0")
            name, email, cname, cemail, date, cdate, body = fmt.split("|", 6)
            self.assertEqual((name, email), (ps.DEFAULT_AUTHOR_NAME, ps.DEFAULT_AUTHOR_EMAIL))
            self.assertEqual((cname, cemail), (name, email))
            self.assertTrue(date.endswith(" +0000") and cdate.endswith(" +0000"), (date, cdate))
            self.assertIn("TheForge v0.1.0", body)

    def test_denylist_files_are_never_published_wherever_they_sit(self):
        """Goes red if the exclude is removed or narrowed to the repository root."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assertEqual(fx.publish().returncode, 0)
            files = fx.public_files()
            self.assertIn("README.md", files)
            self.assertIn("template/file.txt", files)
            self.assertEqual([f for f in files if ".theforge-denylist" in f], [])

    def test_release_notes_get_the_notice_inserted_and_keep_their_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assertEqual(fx.publish().returncode, 0)
            notes = fx.public_show("docs/release-notes.md")
            self.assertTrue(notes.startswith("# Release notes\n\n> **Ticket numbers.**"))
            self.assertTrue(notes.endswith("\nThe first release.\n"))
            self.assertEqual(fx.staging.joinpath("docs/release-notes.md").read_text(), NOTES)

    def test_later_snapshot_is_a_child_commit_and_an_unchanged_one_adds_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assertEqual(fx.publish().returncode, 0)
            fx.merge_into_main("publish-v0.1.0")
            self.assertEqual(fx.publish().returncode, 0)
            self.assertEqual(len(fx.public_commits("main")), 1)
            fx.write({"README.md": "changed\n"})
            fx.commit_and_tag("v0.2.0")
            result = fx.publish(version="v0.2.0")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(fx.public_commits("publish-v0.2.0")), 2)
            self.assertEqual(fx.public_show("README.md", "publish-v0.2.0"), "changed\n")

    def test_a_file_deleted_in_staging_disappears_from_public(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assertEqual(fx.publish().returncode, 0)
            fx.merge_into_main("publish-v0.1.0")
            git(fx.staging, "rm", "-q", "template/file.txt")
            fx.commit_and_tag("v0.2.0")
            self.assertEqual(fx.publish(version="v0.2.0").returncode, 0)
            self.assertNotIn("template/file.txt", fx.public_files("publish-v0.2.0"))

    def test_publish_never_moves_main_and_pushes_only_its_branch(self):
        """Goes red if the push targets main again: the public ruleset only accepts a pull request."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assertEqual(fx.publish().returncode, 0)
            self.assertEqual(git(fx.public, "for-each-ref", "--format=%(refname)").split(), ["refs/heads/publish-v0.1.0"])
            fx.merge_into_main("publish-v0.1.0")
            before = git(fx.public, "rev-parse", "main").strip()
            fx.write({"README.md": "two\n"})
            fx.commit_and_tag("v0.2.0")
            self.assertEqual(fx.publish(version="v0.2.0").returncode, 0)
            self.assertEqual(git(fx.public, "rev-parse", "main").strip(), before)
            self.assertEqual(git(fx.public, "tag", "--list").split(), [])

    def test_the_tag_option_is_gone(self):
        """A tag on the snapshot would differ from the squash-merge commit it has to sit on."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assertEqual(fx.publish("--tag").returncode, 2)
            self.assertEqual(fx.public_commits(), [])

    def test_a_pull_request_is_opened_for_a_github_remote(self):
        """Goes red if open_pull_request stops being called or stops targeting main from the publish branch."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            fake = Path(tmp) / "bin"
            fake.mkdir()
            gh = fake / "gh"
            log = Path(tmp) / "gh.log"
            gh.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{log}"\necho https://example.invalid/pull/9\n')
            gh.chmod(0o755)
            env = dict(clean_git_env(), PATH=f"{fake}:{os.environ['PATH']}", THEFORGE_DENYLIST_FILE=str(fx.denylist))
            code = (
                "import sys; sys.path.insert(0, %r); import publish_snapshot as ps; "
                "print(ps.open_pull_request('https://github.com/acme/widgets.git', 'publish-v0.1.0', 'v0.1.0', 7))"
            ) % str(SCRIPT.parent)
            out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
            self.assertEqual(out.stdout.strip(), "https://example.invalid/pull/9", out.stderr)
            args = log.read_text().split("\n")
            self.assertIn("repos/acme/widgets/pulls", args)
            self.assertIn("head=publish-v0.1.0", args)
            self.assertIn("base=main", args)

    def test_publish_calls_open_pull_request_with_its_branch(self):
        """Goes red if publish() stops opening the pull request after the push."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            with mock.patch.dict(os.environ, {"THEFORGE_DENYLIST_FILE": str(fx.denylist)}), \
                    mock.patch.object(ps, "open_pull_request", return_value="https://example.invalid/pull/1") as opened:
                code = ps.main(["--version", "v0.1.0", "--remote", str(fx.public), "--repo", str(fx.staging),
                                "--require-ancestor-of", "HEAD"])
            self.assertEqual(code, 0)
            opened.assert_called_once()
            self.assertEqual(opened.call_args.args[1:3], ("publish-v0.1.0", "v0.1.0"))

    def test_a_callers_url_rewrite_cannot_redirect_any_network_git_call(self):
        """Goes red if any network git call (the reads in open_public and verify_remote, the pre-check, the push)
        drops the isolated environment: a caller's `insteadOf` would send it to the decoy repository."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assertEqual(fx.publish().returncode, 0)
            fx.merge_into_main("publish-v0.1.0")
            fx.write({"README.md": "two\n"})
            fx.commit_and_tag("v0.2.0")
            real_main = git(fx.public, "rev-parse", "main").strip()
            for name, seeded in (("populated", True), ("empty", False)):
                with self.subTest(decoy=name):
                    decoy = Path(tmp) / f"{name}.git"
                    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(decoy)], check=True, env=clean_git_env())
                    if seeded:
                        seed = Path(tmp) / "decoy-seed"
                        seed.mkdir()
                        git(seed, "init", "-q", "-b", "main")
                        (seed / "decoy.txt").write_text("decoy\n")
                        git(seed, "add", "-A")
                        git(seed, "commit", "-q", "-m", "decoy main")
                        git(seed, "checkout", "-q", "-b", "publish-v0.2.0")
                        (seed / "leak.txt").write_text(f"{PLANTED}\n")
                        git(seed, "add", "-A")
                        git(seed, "commit", "-q", "-m", "decoy branch")
                        git(seed, "push", "-q", str(decoy), "main", "publish-v0.2.0")
                    decoy_refs = git(decoy, "for-each-ref", "--format=%(refname) %(objectname)")
                    config = Path(tmp) / f"{name}.gitconfig"
                    config.write_text(f'[url "{decoy}"]\n\tinsteadOf = {fx.public}\n')
                    result = fx.publish(version="v0.2.0", env_extra={"GIT_CONFIG_GLOBAL": str(config)})
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(git(fx.public, "rev-parse", "publish-v0.2.0^").strip(), real_main)
                    self.assertEqual(git(decoy, "for-each-ref", "--format=%(refname) %(objectname)"), decoy_refs)
                    git(fx.public, "update-ref", "-d", "refs/heads/publish-v0.2.0")

    def test_the_publish_push_never_overwrites_a_branch_that_appeared_after_the_pre_check(self):
        """Goes red if the push is forced: a branch created between the pre-check and the push must be rejected, not replaced."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            rival = Path(tmp) / "rival"
            rival.mkdir()
            git(rival, "init", "-q", "-b", "main")
            (rival / "rival.txt").write_text("rival\n")
            git(rival, "add", "-A")
            git(rival, "commit", "-q", "-m", "rival")
            real_run = ps.run

            def run_then_race(cmd, *args, **kwargs):
                out = real_run(cmd, *args, **kwargs)
                if "ls-remote" in cmd and cmd[-1] == "refs/heads/publish-v0.1.0":
                    git(rival, "push", "-q", str(fx.public), "main:refs/heads/publish-v0.1.0")
                return out

            with mock.patch.dict(os.environ, {"THEFORGE_DENYLIST_FILE": str(fx.denylist)}), \
                    mock.patch.object(ps, "run", side_effect=run_then_race):
                code = ps.main(["--version", "v0.1.0", "--remote", str(fx.public), "--repo", str(fx.staging),
                                "--require-ancestor-of", "HEAD"])
            self.assertEqual(code, 2)
            self.assertEqual(git(fx.public, "show", "publish-v0.1.0:rival.txt"), "rival\n")
            self.assertEqual(len(fx.public_commits()), 1)

    def test_an_existing_publish_branch_on_the_remote_is_refused_before_pushing(self):
        """Goes red if the ls-remote pre-check is removed: a rerun would fail late with a non-fast-forward rejection."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assertEqual(fx.publish().returncode, 0)
            before = git(fx.public, "rev-parse", "publish-v0.1.0").strip()
            result = fx.publish()
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("already exists on the remote", result.stderr)
            self.assertEqual(git(fx.public, "rev-parse", "publish-v0.1.0").strip(), before)

    def test_a_failing_post_push_scan_stops_the_pull_request(self):
        """Goes red if open_pull_request runs before, or without, verify_remote passing."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            with mock.patch.dict(os.environ, {"THEFORGE_DENYLIST_FILE": str(fx.denylist)}), \
                    mock.patch.object(ps, "verify_remote", side_effect=ps.PublishError("scan failed")), \
                    mock.patch.object(ps, "open_pull_request") as opened:
                code = ps.main(["--version", "v0.1.0", "--remote", str(fx.public), "--repo", str(fx.staging),
                                "--require-ancestor-of", "HEAD"])
            self.assertEqual(code, 2)
            opened.assert_not_called()

    def test_a_failed_pull_request_says_the_branch_is_already_pushed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            with mock.patch.dict(os.environ, {"THEFORGE_DENYLIST_FILE": str(fx.denylist)}), \
                    mock.patch.object(ps, "open_pull_request", side_effect=ps.PublishError("gh api failed")), \
                    contextlib.redirect_stdout(io.StringIO()) as out, \
                    mock.patch.object(sys, "stderr") as err:
                code = ps.main(["--version", "v0.1.0", "--remote", str(fx.public), "--repo", str(fx.staging),
                                "--require-ancestor-of", "HEAD"])
            self.assertEqual(code, 2)
            self.assertIn("is pushed and verified but its pull request was not opened",
                          "".join(c.args[0] for c in err.write.call_args_list))
            self.assertIn("hand-off input: snapshot sha", out.getvalue())

    def test_the_post_push_scan_reads_the_publish_branch_not_the_default_branch(self):
        """Goes red if verify_remote stops being given the branch: a term only on the branch is then never scanned."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assertEqual(fx.publish().returncode, 0)
            fx.merge_into_main("publish-v0.1.0")
            work = Path(tmp) / "work"
            subprocess.run(["git", "clone", "-q", str(fx.public), str(work)], check=True, env=clean_git_env())
            git(work, "checkout", "-q", "-b", "side")
            (work / "leak.txt").write_text(f"{PLANTED}\n")
            git(work, "add", "-A")
            git(work, "commit", "-q", "-m", "leak")
            git(work, "push", "-q", "origin", "side")
            scratch = Path(tmp) / "scratch"
            scratch.mkdir()
            with mock.patch.dict(os.environ, {"THEFORGE_DENYLIST_FILE": str(fx.denylist)}):
                with self.assertRaises(ps.PublishError):
                    ps.verify_remote(str(fx.public), scratch, "side")
            clean = Path(tmp) / "scratch2"
            clean.mkdir()
            with mock.patch.dict(os.environ, {"THEFORGE_DENYLIST_FILE": str(fx.denylist)}):
                ps.verify_remote(str(fx.public), clean, "main")

    def test_publish_hands_verify_remote_the_publish_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            with mock.patch.dict(os.environ, {"THEFORGE_DENYLIST_FILE": str(fx.denylist)}), \
                    mock.patch.object(ps, "verify_remote") as verified:
                code = ps.main(["--version", "v0.1.0", "--remote", str(fx.public), "--repo", str(fx.staging),
                                "--require-ancestor-of", "HEAD"])
            self.assertEqual(code, 0)
            self.assertEqual(verified.call_args.args[2], "publish-v0.1.0")

    def test_the_ssh_form_of_a_github_remote_is_recognised(self):
        self.assertIsNotNone(ps.GITHUB_REMOTE_RE.match("git@github.com:acme/widgets.git"))
        self.assertIsNotNone(ps.GITHUB_REMOTE_RE.match("https://github.com/acme/widgets"))
        self.assertIsNone(ps.GITHUB_REMOTE_RE.match("https://example.com/acme/widgets.git"))

    def test_every_github_url_form_is_recognised_as_github(self):
        """Goes red if a form is dropped from GITHUB_REMOTE_RE (a pull request is then never opened) or a look-alike host is let in."""
        for url in (
            "ssh://git@github.com/acme/widgets.git",
            "https://x-access-token:TOK@github.com/acme/widgets.git",
            "https://www.github.com/acme/widgets",
            "git://github.com/acme/widgets.git",
            "ssh://git@github.com:22/acme/widgets",
            "ssh://git@ssh.github.com:443/acme/widgets.git",
            "http://github.com/acme/widgets",
            "https://GitHub.com/acme/widgets",
            "https://github.com/acme/widgets/",
            "https://github.com/acme/widgets.git/",
            "git@github.com:acme/widgets.git",
            "org-user.1@github.com:acme/widgets",
        ):
            match = ps.GITHUB_REMOTE_RE.match(url)
            self.assertIsNotNone(match, url)
            self.assertEqual(match.group(1), "acme/widgets", url)
        for url in ("https://github.com.evil.example/acme/widgets", "https://example.com/github.com/acme/widgets",
                    "https://notgithub.com/acme/widgets",
                    # userinfo never spans a `/`: the host here is evil.example
                    "https://evil.example/x@github.com/acme/widgets",
                    "ssh://evil.example/x@github.com/acme/widgets",
                    "https://evil.example/x@github.com:acme/widgets",
                    # the dots in github.com are literal
                    "https://githubXcom/acme/widgets", "git://github-com/acme/widgets",
                    "git@githubXcom:acme/widgets", "git@github-com:acme/widgets",
                    # an scp user is a plain name, never a path or a URL
                    "a/b@github.com:acme/widgets", "evil.example/x@github.com:acme/widgets",
                    "a b@github.com:acme/widgets", "evil.example:x@github.com:acme/widgets",
                    "https://a b@github.com/acme/widgets",
                    # the dots in the `www.` and `ssh.` prefixes are literal too
                    "https://wwwxgithub.com/acme/widgets", "ssh://git@sshxgithub.com/acme/widgets"):
            self.assertIsNone(ps.GITHUB_REMOTE_RE.match(url), url)
        # only a literal `.git` suffix is dropped from the repository name
        self.assertEqual(ps.GITHUB_REMOTE_RE.match("https://github.com/acme/widgetsxgit").group(1), "acme/widgetsxgit")

    def _publish_stdout(self, fx: "Fixture", url: str | None) -> str:
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"THEFORGE_DENYLIST_FILE": str(fx.denylist)}), \
                mock.patch.object(ps, "open_pull_request", return_value=url), contextlib.redirect_stdout(buf):
            code = ps.main(["--version", "v0.1.0", "--remote", str(fx.public), "--repo", str(fx.staging),
                            "--require-ancestor-of", "HEAD"])
        self.assertEqual(code, 0)
        return buf.getvalue()

    def test_the_outcome_messages_say_what_happened(self):
        """Goes red if the pushed, pull-request or no-pull-request line changes meaning or disappears."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            out = self._publish_stdout(fx, "https://example.invalid/pull/1")
            self.assertRegex(out, r"pushed [0-9a-f]{40} \(\d+ files\) to publish-v0\.1\.0 and verified a fresh clone")
            self.assertIn("pull request https://example.invalid/pull/1", out)
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            out = self._publish_stdout(fx, None)
            self.assertIn("no pull request opened: the remote is not on github.com.", out)

    def test_the_handoff_line_names_the_snapshot_sha_and_tree_and_not_a_branch_read(self):
        """Goes red if the hand-off input line (snapshot sha and tree sha) disappears from the output."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            out = self._publish_stdout(fx, "https://example.invalid/pull/1")
            m = re.search(r"hand-off input: snapshot sha ([0-9a-f]{40}), snapshot tree ([0-9a-f]{40})\.", out)
            self.assertIsNotNone(m, out)
            self.assertEqual(m.group(1), fx.public_commits()[0])
            self.assertEqual(m.group(2), git(fx.public, "rev-parse", m.group(1) + "^{tree}").strip())
            self.assertIn("do not read publish-v0.1.0", out)

    def test_a_credential_in_the_remote_is_not_echoed_in_an_error(self):
        """Goes red if run() stops redacting URL userinfo from its failure message."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            result = fx.publish("--dry-run", "--remote", "http://user:SECRET@TOKEN123@127.0.0.1:9/x.git")
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertNotIn("TOKEN123", result.stderr)
            self.assertIn("***@", result.stderr)

    def test_the_public_pull_request_text_names_no_ticket_thread_or_person(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "gh.args"
            fake = Path(tmp) / "bin"
            fake.mkdir()
            gh = fake / "gh"
            gh.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{log}"\necho https://example.invalid/pull/9\n')
            gh.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{fake}:{os.environ['PATH']}"}):
                ps.open_pull_request("https://github.com/acme/widgets.git", "publish-v0.1.0", "v0.1.0", 7)
            text = log.read_text()
            self.assertNotRegex(text, r"#\d")
            self.assertNotIn("claude", text.lower())
            self.assertIn("title=TheForge v0.1.0", text)

    def test_no_pull_request_is_attempted_for_a_non_github_remote(self):
        self.assertIsNone(ps.open_pull_request("/tmp/some/local.git", "publish-v0.1.0", "v0.1.0", 1))

    def test_a_gitignored_file_in_the_snapshot_is_still_published(self):
        """Goes red if `git add -f` is dropped: the scan passed that file, so it must ship."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            fx.write({".gitignore": "ignored.txt\n", "ignored.txt": "kept\n"})
            fx.commit_and_tag("v0.2.0")
            self.assertEqual(fx.publish(version="v0.2.0").returncode, 0)
            self.assertIn("ignored.txt", fx.public_files("publish-v0.2.0"))

    def test_user_git_config_cannot_change_the_commit(self):
        """Goes red if user and system git config are no longer isolated: a hooksPath hook here would fail the commit."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            hooks = Path(tmp) / "hooks"
            hooks.mkdir()
            hook = hooks / "commit-msg"
            hook.write_text("#!/bin/sh\nexit 1\n")
            hook.chmod(0o755)
            config = Path(tmp) / "gitconfig"
            config.write_text(f"[core]\n\thooksPath = {hooks}\n")
            result = fx.publish(env_extra={"GIT_CONFIG_GLOBAL": str(config)})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(fx.public_commits()), 1)

    def test_the_scan_names_the_denylist_it_uses(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            result = fx.publish("--dry-run")
            self.assertIn(str(fx.denylist), result.stdout)

    def test_dry_run_pushes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            result = fx.publish("--dry-run")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(fx.public_commits(), [])


class RefusesBeforePushing(unittest.TestCase):
    """Each case must leave the public repository empty. Goes red if the named check is removed."""

    def assert_refused_and_empty(
        self, fx: Fixture, result: subprocess.CompletedProcess, code: int = 1, term_may_show: bool = False
    ) -> None:
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(fx.public_commits(), [])
        if not term_may_show:  # a path hit necessarily shows the path, which is the term
            self.assertNotIn(PLANTED, result.stdout + result.stderr)

    def test_a_term_in_file_contents_stops_the_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            fx.write({"template/leak.txt": f"see {PLANTED} here\n"})
            fx.commit_and_tag("v0.2.0")
            self.assert_refused_and_empty(fx, fx.publish(version="v0.2.0"))

    def test_a_term_in_a_path_stops_the_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            fx.write({f"template/{PLANTED}.txt": "clean contents\n"})
            fx.commit_and_tag("v0.2.0")
            self.assert_refused_and_empty(fx, fx.publish(version="v0.2.0"), term_may_show=True)

    def test_a_term_in_the_commit_identity_stops_the_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assert_refused_and_empty(fx, fx.publish("--author-name", PLANTED))

    def test_a_personal_email_is_refused_as_the_commit_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            result = fx.publish("--author-email", "someone@example.org")
            self.assert_refused_and_empty(fx, result, code=2)

    def test_a_missing_denylist_fails_closed(self):
        """A THEFORGE_DENYLIST_FILE naming a path that does not exist refuses with
        exit 2, before check-denylist.sh runs at all."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            result = fx.publish(denylist=Path(tmp) / "no-such-list")
            self.assert_refused_and_empty(fx, result, code=2)

    def test_an_empty_denylist_fails_closed(self):
        """A list with no terms must not read as 'scanned and clean'."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            empty = Path(tmp) / "empty-list"
            empty.write_text("# no terms\n")
            fx.write({"template/leak.txt": f"{PLANTED}\n"})
            fx.commit_and_tag("v0.2.0")
            result = fx.publish(version="v0.2.0", denylist=empty)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(fx.public_commits(), [])

    def test_a_release_not_on_main_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            git(fx.staging, "checkout", "-q", "-b", "side")
            fx.write({"README.md": "unreleased\n"})
            fx.commit_and_tag("v0.2.0")
            git(fx.staging, "checkout", "-q", "main")
            result = fx.publish("--require-ancestor-of", "main", version="v0.2.0")
            self.assert_refused_and_empty(fx, result, code=2)

    def test_a_moved_release_notes_heading_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            fx.write({"docs/release-notes.md": "Release notes\n"})
            fx.commit_and_tag("v0.2.0")
            self.assert_refused_and_empty(fx, fx.publish(version="v0.2.0"), code=2)

    def test_a_missing_release_notes_file_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp, {"README.md": "only\n"})
            self.assert_refused_and_empty(fx, fx.publish(), code=2)

    def test_a_symlink_in_the_release_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            os.symlink("README.md", fx.staging / "link")
            fx.commit_and_tag("v0.2.0")
            self.assert_refused_and_empty(fx, fx.publish(version="v0.2.0"), code=2)

    def test_a_bad_version_label_is_refused(self):
        """--ref names a real commit, so only the label check can refuse this."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            self.assert_refused_and_empty(fx, fx.publish("--ref", "HEAD", version="0.1"), code=2)

    def test_publish_runs_the_post_push_scan(self):
        """Goes red if publish stops calling verify_remote: old public history holding a term is only seen after the push."""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(tmp)
            seed = Path(tmp) / "seed"
            seed.mkdir()
            git(seed, "init", "-q", "-b", "main")
            (seed / "old.txt").write_text("clean\n")
            git(seed, "add", "-A")
            git(seed, "commit", "-q", "-m", f"old message with {PLANTED}")
            git(seed, "push", "-q", str(fx.public), "main")
            result = fx.publish()
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("POST-PUSH SCAN", result.stderr)

    def test_a_publish_with_no_reachable_denylist_at_all_is_refused(self):
        """No THEFORGE_DENYLIST_FILE, no ~/.theforge-denylist, and no committed
        .theforge-denylist for the *tool's own* location to find (a standalone
        copy of the scripts, not this repository's real checkout) --
        check-denylist.sh's own "no denylist; skipping" branch exits 0 having
        scanned nothing. Goes red (the publish succeeds) if require_denylist()
        is neutered entirely, not merely its call site inside scan() -- the
        print line in publish() calls it too."""
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as home:
            fx = Fixture(tmp)
            scratch = scratch_script_root(Path(tmp) / "scratch")
            result = fx.publish(
                script=scratch / "scripts" / "publish_snapshot.py",
                no_denylist=True,
                env_extra={"HOME": home},
            )
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("no denylist to scan against", result.stderr)
            self.assertEqual(fx.public_commits(), [])


class ScanUnits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.denylist = Path(self.tmp.name) / "list.txt"
        self.denylist.write_text(f"{PLANTED}\n")
        os.environ["THEFORGE_DENYLIST_FILE"] = str(self.denylist)
        self.addCleanup(os.environ.pop, "THEFORGE_DENYLIST_FILE", None)

    def test_scan_refuses_to_run_inside_a_git_work_tree(self):
        """The allow-list applies inside a work tree; a publish scan must never get one."""
        repo = Path(self.tmp.name) / "repo"
        repo.mkdir()
        git(repo, "init", "-q")
        (repo / "a.txt").write_text("clean\n")
        with self.assertRaises(ps.PublishError):
            ps.scan(["a.txt"], repo)

    def test_scan_reports_a_planted_term_and_a_clean_file(self):
        outside = Path(self.tmp.name) / "tree"
        outside.mkdir()
        (outside / "clean.txt").write_text("fine\n")
        (outside / "dirty.txt").write_text(f"{PLANTED}\n")
        self.assertTrue(ps.scan(["clean.txt"], outside))
        self.assertFalse(ps.scan(["dirty.txt"], outside))

    def test_verify_remote_fails_on_a_public_repository_holding_a_term(self):
        """The post-push scan: goes red if verify_remote stops scanning the clone's files or its log."""
        work = Path(self.tmp.name) / "work"
        work.mkdir()
        git(work, "init", "-q", "-b", "main")
        (work / "a.txt").write_text(f"{PLANTED}\n")
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", "x")
        scratch = Path(self.tmp.name) / "verify-scratch"
        scratch.mkdir()
        with self.assertRaises(ps.PublishError):
            ps.verify_remote(str(work), scratch)

    def test_verify_remote_fails_on_a_term_only_in_a_commit_message(self):
        work = Path(self.tmp.name) / "work2"
        work.mkdir()
        git(work, "init", "-q", "-b", "main")
        (work / "a.txt").write_text("clean\n")
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", f"message with {PLANTED}")
        scratch = Path(self.tmp.name) / "verify-scratch2"
        scratch.mkdir()
        with self.assertRaises(ps.PublishError):
            ps.verify_remote(str(work), scratch)

    def test_scan_refuses_a_missing_denylist(self):
        """Goes red (scan() would scan nothing and return True) if require_denylist()
        is removed -- the Python-side half of this gate."""
        outside = Path(self.tmp.name) / "tree-missing"
        outside.mkdir()
        with mock.patch.dict(os.environ, {"THEFORGE_DENYLIST_FILE": str(Path(self.tmp.name) / "no-such-list")}):
            with self.assertRaises(ps.PublishError):
                ps.scan([], outside)

    def test_scan_refuses_an_empty_denylist(self):
        empty = Path(self.tmp.name) / "empty-list"
        empty.write_text("")
        outside = Path(self.tmp.name) / "tree-empty"
        outside.mkdir()
        with mock.patch.dict(os.environ, {"THEFORGE_DENYLIST_FILE": str(empty)}):
            with self.assertRaises(ps.PublishError):
                ps.scan([], outside)

    def test_verify_remote_passes_a_clean_repository(self):
        work = Path(self.tmp.name) / "work3"
        work.mkdir()
        git(work, "init", "-q", "-b", "main")
        (work / "a.txt").write_text("clean\n")
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", "clean message")
        scratch = Path(self.tmp.name) / "verify-scratch3"
        scratch.mkdir()
        ps.verify_remote(str(work), scratch)


if __name__ == "__main__":
    unittest.main()
