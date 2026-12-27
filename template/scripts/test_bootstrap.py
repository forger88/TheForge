"""Guard tests for bootstrap.py's token check.

Stage 0 has not yet wired a project test runner into this generated project
(`.forge/feature-pipeline.md`, "Stage 0: project inception (once per repo)"), so this uses only the
standard library and runs standalone:

    python3 scripts/test_bootstrap.py
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bootstrap  # noqa: E402


def _http_error(path: str, code: int, message: str | None = None) -> urllib.error.HTTPError:
    """An HTTPError with a real, readable JSON body, for the cases that read one."""
    fp = io.BytesIO(json.dumps({"message": message}).encode()) if message is not None else None
    return urllib.error.HTTPError(path, code, "error", {}, fp)


class FakeGitHub:
    """A GitHub stand-in that answers only the calls check_token makes."""

    def __init__(
        self,
        token: str,
        oauth_scopes: str = "",
        other_repos: list[tuple[str, bool]] | None = None,
        installation_repos: int = 1,
        has_contents_access: bool = False,
        has_administration_access: bool = False,
        has_secrets_access: bool = False,
        repo_is_empty: bool = False,
        repo_is_public: bool = False,
    ) -> None:
        self.token = token
        self.repo = "owner/repo"
        self._oauth_scopes = oauth_scopes
        self._other_repos = other_repos or []
        self._installation_repos = installation_repos
        self._has_contents_access = has_contents_access
        self._has_administration_access = has_administration_access
        self._has_secrets_access = has_secrets_access
        self._repo_is_empty = repo_is_empty
        self._repo_is_public = repo_is_public

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[object, dict]:
        if path == f"/repos/{self.repo}/contents/":
            if self._repo_is_empty:
                raise _http_error(path, 404, "This repository is empty.")
            if self._has_contents_access:
                return {}, {}
            raise _http_error(path, 403)
        if path == f"/repos/{self.repo}/actions/permissions":
            if self._has_administration_access:
                return {}, {}
            raise _http_error(path, 403)
        if path == f"/repos/{self.repo}/actions/secrets":
            if self._has_secrets_access:
                return {}, {}
            raise _http_error(path, 403)
        if path == f"/repos/{self.repo}":
            headers = {"X-OAuth-Scopes": self._oauth_scopes} if self._oauth_scopes else {}
            return {"private": not self._repo_is_public}, headers
        if path.startswith("/user/repos"):
            # Only the first page: the other repositories sit on later pages (see paged).
            return [{"full_name": "owner/repo", "private": True}], {}
        if path.startswith("/installation/repositories"):
            return {"total_count": self._installation_repos}, {}
        raise AssertionError(f"unexpected call: {method} {path}")

    def paged(self, path: str) -> list:
        """Every page of the listing; a check that reads only the first page (call) misses the other repositories."""
        if not path.startswith("/user/repos"):
            raise AssertionError(f"unexpected paged call: {path}")
        return [{"full_name": "owner/repo", "private": True}] + [
            {"full_name": name, "private": is_private} for name, is_private in self._other_repos
        ]


class CheckTokenDefaultsToRefusing(unittest.TestCase):
    """The guard test: removing the refusal must go red here."""

    def test_classic_token_refused_by_default(self):
        gh = FakeGitHub(token="ghp_classic")
        with self.assertRaises(bootstrap.Refused):
            bootstrap.check_token(gh, allow_broad=False)

    def test_oauth_scoped_fine_grained_token_refused_by_default(self):
        gh = FakeGitHub(token="github_pat_x", oauth_scopes="repo")
        with self.assertRaises(bootstrap.Refused):
            bootstrap.check_token(gh, allow_broad=False)

    def test_broad_fine_grained_token_refused_by_default(self):
        gh = FakeGitHub(token="github_pat_x", other_repos=[("owner/other-private", True)])
        with self.assertRaises(bootstrap.Refused):
            bootstrap.check_token(gh, allow_broad=False)

    def test_fine_grained_token_reaching_a_public_repository_refused_by_default(self):
        gh = FakeGitHub(token="github_pat_x", other_repos=[("owner/other-public", False)])
        with self.assertRaises(bootstrap.Refused):
            bootstrap.check_token(gh, allow_broad=False)

    def test_fine_grained_token_with_contents_access_refused_by_default(self):
        gh = FakeGitHub(token="github_pat_x", has_contents_access=True)
        with self.assertRaises(bootstrap.Refused):
            bootstrap.check_token(gh, allow_broad=False)

    def test_installation_token_with_contents_access_refused_by_default(self):
        gh = FakeGitHub(token="ghs_x", has_contents_access=True)
        with self.assertRaises(bootstrap.Refused):
            bootstrap.check_token(gh, allow_broad=False)

    def test_fine_grained_token_with_administration_access_refused_by_default(self):
        gh = FakeGitHub(token="github_pat_x", has_administration_access=True)
        with self.assertRaises(bootstrap.Refused):
            bootstrap.check_token(gh, allow_broad=False)

    def test_fine_grained_token_with_secrets_access_refused_by_default(self):
        gh = FakeGitHub(token="github_pat_x", has_secrets_access=True)
        with self.assertRaises(bootstrap.Refused):
            bootstrap.check_token(gh, allow_broad=False)

    def test_scoped_fine_grained_token_passes_by_default(self):
        gh = FakeGitHub(token="github_pat_x")
        bootstrap.check_token(gh, allow_broad=False)  # must not raise

    def test_scoped_fine_grained_token_on_empty_repo_passes_by_default(self):
        """An empty repo's inconclusive Contents probe must not itself cause a refusal."""
        gh = FakeGitHub(token="github_pat_x", repo_is_empty=True)
        bootstrap.check_token(gh, allow_broad=False)  # must not raise

    def test_scoped_fine_grained_token_on_public_repo_passes_by_default(self):
        """A public repo's inconclusive Contents probe must not itself cause a refusal."""
        gh = FakeGitHub(token="github_pat_x", repo_is_public=True)
        bootstrap.check_token(gh, allow_broad=False)  # must not raise

    def test_fine_grained_token_with_administration_access_on_public_repo_refused_by_default(self):
        """A public repo makes the Contents probe inconclusive, but Administration access is still caught."""
        gh = FakeGitHub(token="github_pat_x", repo_is_public=True, has_administration_access=True)
        with self.assertRaises(bootstrap.Refused):
            bootstrap.check_token(gh, allow_broad=False)

    def test_broad_installation_token_refused_by_default(self):
        gh = FakeGitHub(token="ghs_x", installation_repos=2)
        with self.assertRaises(bootstrap.Refused):
            bootstrap.check_token(gh, allow_broad=False)

    def test_single_repository_installation_token_passes_by_default(self):
        gh = FakeGitHub(token="ghs_x", installation_repos=1)
        bootstrap.check_token(gh, allow_broad=False)  # must not raise


class ExcessPermissions(unittest.TestCase):
    """The guard test: a probe that stops distinguishing 403 from 200 must go red here."""

    def test_contents_excess_when_readable_on_a_private_repo(self):
        gh = FakeGitHub(token="github_pat_x", has_contents_access=True)
        excess, inconclusive = bootstrap._excess_permissions(gh, repo_is_public=False)
        self.assertIn("Contents", excess)
        self.assertEqual(inconclusive, [])

    def test_contents_no_excess_when_forbidden(self):
        gh = FakeGitHub(token="github_pat_x", has_contents_access=False)
        excess, inconclusive = bootstrap._excess_permissions(gh, repo_is_public=False)
        self.assertEqual(excess, [])
        self.assertEqual(inconclusive, [])

    def test_contents_no_excess_when_not_found_without_an_empty_repo_message(self):
        """A plain 404 with no message (the common no-access case) is not mistaken for an empty repo."""
        gh = FakeGitHub(token="github_pat_x")
        gh.call = mock.Mock(side_effect=_http_error("url", 404))
        excess, inconclusive = bootstrap._excess_permissions(gh, repo_is_public=False)
        self.assertEqual(excess, [])
        self.assertEqual(inconclusive, [])

    def test_contents_inconclusive_when_repo_is_empty(self):
        """An empty repository 404s on the Contents probe regardless of what the token can do."""
        gh = FakeGitHub(token="github_pat_x", has_contents_access=True, repo_is_empty=True)
        excess, inconclusive = bootstrap._excess_permissions(gh, repo_is_public=False)
        self.assertNotIn("Contents", excess)
        self.assertTrue(any("Contents" in item for item in inconclusive))

    def test_contents_inconclusive_and_not_probed_when_repo_is_public(self):
        """A public repo's contents are readable by any token, so the probe can't be trusted either way."""
        gh = FakeGitHub(token="github_pat_x", has_contents_access=False)
        excess, inconclusive = bootstrap._excess_permissions(gh, repo_is_public=True)
        self.assertNotIn("Contents", excess)
        self.assertTrue(any("Contents" in item for item in inconclusive))

    def test_administration_excess_when_actions_permissions_readable(self):
        gh = FakeGitHub(token="github_pat_x", has_administration_access=True)
        excess, _ = bootstrap._excess_permissions(gh, repo_is_public=False)
        self.assertIn("Administration", excess)

    def test_administration_no_excess_when_forbidden(self):
        gh = FakeGitHub(token="github_pat_x", has_administration_access=False)
        excess, _ = bootstrap._excess_permissions(gh, repo_is_public=False)
        self.assertNotIn("Administration", excess)

    def test_secrets_excess_when_actions_secrets_readable(self):
        gh = FakeGitHub(token="github_pat_x", has_secrets_access=True)
        excess, _ = bootstrap._excess_permissions(gh, repo_is_public=False)
        self.assertIn("Secrets", excess)

    def test_secrets_no_excess_when_forbidden(self):
        gh = FakeGitHub(token="github_pat_x", has_secrets_access=False)
        excess, _ = bootstrap._excess_permissions(gh, repo_is_public=False)
        self.assertNotIn("Secrets", excess)

    def test_all_three_probes_fail_open_to_excess_on_an_unrelated_error(self):
        """A probe that fails open on a surprising status would hide excess access, not just this repo's absence."""
        gh = FakeGitHub(token="github_pat_x")
        gh.call = mock.Mock(side_effect=_http_error("url", 500))
        excess, _ = bootstrap._excess_permissions(gh, repo_is_public=False)
        self.assertEqual(set(excess), {"Contents", "Administration", "Secrets"})


class HttpErrorMessage(unittest.TestCase):
    """The guard test: losing the "can't read a body" fallback must go red here, not crash."""

    def test_reads_the_message_field(self):
        err = _http_error("url", 404, "This repository is empty.")
        self.assertEqual(bootstrap._http_error_message(err), "This repository is empty.")

    def test_empty_string_when_body_is_unreadable(self):
        err = urllib.error.HTTPError("url", 404, "Not Found", {}, None)
        self.assertEqual(bootstrap._http_error_message(err), "")


class CommandLineDefaultsToRefusing(unittest.TestCase):
    """The guard test: flipping --allow-broad-token's default must go red here."""

    def run_main(self, argv: list[str]) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            answers = Path(tmp) / ".copier-answers.yml"
            answers.write_text("repo_owner: owner\nrepo_name: repo\n")
            with (
                mock.patch.object(sys, "argv", ["bootstrap.py", *argv]),
                mock.patch.dict(os.environ, {"GITHUB_TOKEN": "ghp_classic"}),
                mock.patch.object(bootstrap, "ANSWERS", answers),
                mock.patch.object(bootstrap, "VALUES", Path(tmp) / "forge-values.yml"),
                mock.patch.object(bootstrap, "GitHub", lambda token, repo, dry_run: FakeGitHub(token)),
                mock.patch.object(bootstrap, "ensure_labels", side_effect=RuntimeError("past the token check")),
            ):
                bootstrap.main()

    def test_broad_token_refused_without_flag(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_main([])
        self.assertNotIn(cm.exception.code, (0, None))

    def test_broad_token_passes_check_with_flag(self):
        with self.assertRaisesRegex(RuntimeError, "past the token check"):
            self.run_main(["--allow-broad-token"])


class FromCopierSkipsCleanlyInsteadOfDeletingTheProject(unittest.TestCase):
    """The guard test: dropping --from-copier's exit-0 handling must go red here.

    Without --from-copier, main() must still exit non-zero on these same failures
    (a human running the script by hand should see a failure), which is what makes
    the --from-copier branch a deliberate opt-in rather than swallowing every error.
    """

    def run_main(self, argv: list[str], github_factory) -> int:
        with tempfile.TemporaryDirectory() as tmp:
            answers = Path(tmp) / ".copier-answers.yml"
            answers.write_text("repo_owner: owner\nrepo_name: repo\n")
            with (
                mock.patch.object(sys, "argv", ["bootstrap.py", *argv]),
                mock.patch.dict(os.environ, {"GITHUB_TOKEN": "github_pat_x"}),
                mock.patch.object(bootstrap, "ANSWERS", answers),
                mock.patch.object(bootstrap, "VALUES", Path(tmp) / "forge-values.yml"),
                mock.patch.object(bootstrap, "GitHub", github_factory),
            ):
                return bootstrap.main()

    def test_refused_token_exits_zero_with_from_copier(self):
        result = self.run_main(["--from-copier"], lambda token, repo, dry_run: FakeGitHub(token, oauth_scopes="repo"))
        self.assertEqual(result, 0)

    def test_refused_token_exits_non_zero_without_from_copier(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_main([], lambda token, repo, dry_run: FakeGitHub(token, oauth_scopes="repo"))
        self.assertNotIn(cm.exception.code, (0, None))

    def test_repository_not_found_exits_zero_with_from_copier(self):
        def raise_404(token: str, repo: str, dry_run: bool):
            gh = FakeGitHub(token)
            gh.call = mock.Mock(side_effect=bootstrap.urllib.error.HTTPError("url", 404, "Not Found", {}, None))
            return gh

        result = self.run_main(["--from-copier"], raise_404)
        self.assertEqual(result, 0)

    def test_repository_not_found_exits_non_zero_without_from_copier(self):
        def raise_404(token: str, repo: str, dry_run: bool):
            gh = FakeGitHub(token)
            gh.call = mock.Mock(side_effect=bootstrap.urllib.error.HTTPError("url", 404, "Not Found", {}, None))
            return gh

        with self.assertRaises(SystemExit) as cm:
            self.run_main([], raise_404)
        self.assertNotIn(cm.exception.code, (0, None))

    def _raising(self, exc: Exception):
        def factory(token: str, repo: str, dry_run: bool):
            gh = FakeGitHub(token)
            gh.call = mock.Mock(side_effect=exc)
            return gh

        return factory

    def test_network_error_exits_zero_with_from_copier(self):
        for exc in (
            bootstrap.urllib.error.URLError("DNS failure"),
            TimeoutError("timed out"),
            OSError("connection refused"),
            bootstrap.json.JSONDecodeError("Expecting value", "", 0),
        ):
            with self.subTest(exc=type(exc).__name__):
                result = self.run_main(["--from-copier"], self._raising(exc))
                self.assertEqual(result, 0)

    def test_network_error_exits_non_zero_without_from_copier(self):
        for exc in (
            bootstrap.urllib.error.URLError("DNS failure"),
            TimeoutError("timed out"),
            OSError("connection refused"),
            bootstrap.json.JSONDecodeError("Expecting value", "", 0),
        ):
            with self.subTest(exc=type(exc).__name__):
                with self.assertRaises(SystemExit) as cm:
                    self.run_main([], self._raising(exc))
                self.assertNotIn(cm.exception.code, (0, None))


class WritesTheFirstForgeManifestOnlyFromCopier(unittest.TestCase):
    """The guard tests for `write_initial_manifest`: each goes red with its rule removed. The
    runner is injected, as `_git_subprocess`'s own tests do, so no Copier or network is needed."""

    ANSWERS = "_commit: v1\n_src_path: gh:owner/forge\nrepo_owner: owner\nrepo_name: repo\n"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.answers = self.dir / ".copier-answers.yml"
        self.answers.write_text(self.ANSWERS)
        self.manifest = self.dir / "forge-manifest.json"
        self.calls: list[list[str]] = []
        self.kwargs: list[dict] = []

    def patched(self):
        return mock.patch.multiple(bootstrap, ANSWERS=self.answers, MANIFEST=self.manifest)

    def runner(self, returncode: int = 0):
        def run(argv, **kwargs):
            self.calls.append(argv)
            self.kwargs.append(kwargs)
            if returncode == 0 and "build" in argv:
                self.manifest.write_text("{}")
            return mock.Mock(returncode=returncode, stdout="", stderr="render exploded")

        return run

    def test_from_copier_writes_manifest_from_a_fresh_render(self):
        with self.patched():
            bootstrap.write_initial_manifest(self.runner())
        render, build = self.calls
        self.assertIn("--skip-tasks", render)
        self.assertEqual(render[render.index("--vcs-ref") + 1], "v1")
        self.assertIn("gh:owner/forge", render)
        self.assertIn("build", build)
        self.assertEqual(build[-1], render[-1], "build must read the render the first step wrote")

    def test_the_render_reads_the_projects_own_answers(self):
        """Without `--data-file` the render uses default answers and every answer-dependent file
        would diverge from the manifest."""
        with self.patched():
            bootstrap.write_initial_manifest(self.runner())
        render = self.calls[0]
        self.assertEqual(render[render.index("--data-file") + 1], str(self.answers))

    def test_every_step_runs_with_a_clean_git_environment_and_a_timeout(self):
        with self.patched(), mock.patch.object(bootstrap, "clean_git_env", return_value={"MARK": "clean"}):
            bootstrap.write_initial_manifest(self.runner())
        self.assertEqual(len(self.kwargs), 2)
        for kwargs in self.kwargs:
            self.assertEqual(kwargs["env"], {"MARK": "clean"})
            self.assertEqual(kwargs["timeout"], bootstrap.RENDER_TIMEOUT)

    def test_a_render_timeout_warns_instead_of_raising(self):
        """A raised error would make Copier's task fail and delete the new project."""

        def run(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

        out = io.StringIO()
        with self.patched(), mock.patch("sys.stdout", out):
            bootstrap.write_initial_manifest(run)
        self.assertIn("Could not write forge-manifest.json", out.getvalue())

    def test_a_flag_shaped_source_is_refused_before_anything_runs(self):
        self.answers.write_text("_commit: v1\n_src_path: --upload-pack=x\n")
        out = io.StringIO()
        with self.patched(), mock.patch("sys.stdout", out):
            bootstrap.write_initial_manifest(self.runner())
        self.assertEqual(self.calls, [])
        self.assertIn("no usable _commit/_src_path", out.getvalue(), "the flag check, not the relative-path check, must refuse it")

    def test_every_skip_path_reports_failure_so_a_refresh_exits_non_zero(self):
        for answers in (
            "_commit: v1\n_src_path: --upload-pack=x\n",
            "_commit: --upload-pack=x\n_src_path: gh:owner/forge\n",
            "repo_owner: owner\n",
            "_commit: v1\n_src_path: ../forge\n",
        ):
            with self.subTest(answers=answers):
                self.answers.write_text(answers)
                with self.patched(), mock.patch("sys.stdout", io.StringIO()):
                    self.assertFalse(bootstrap.write_initial_manifest(self.runner(), overwrite=True))
                    with mock.patch.object(sys, "argv", ["bootstrap.py", "--refresh-manifest"]):
                        self.assertEqual(bootstrap.main(), 1)
                self.assertEqual(self.calls, [])

    def test_a_relative_source_is_refused_before_anything_runs(self):
        """The nested render runs from the new project, so a relative path names another directory."""
        for src in (".", "../forge", "forge", "./forge"):
            with self.subTest(src=src):
                self.answers.write_text(f"_commit: v1\n_src_path: {src}\n")
                out = io.StringIO()
                with self.patched(), mock.patch("sys.stdout", out):
                    bootstrap.write_initial_manifest(self.runner())
                self.assertEqual(self.calls, [])
                self.assertIn("is relative", out.getvalue())

    def test_the_relative_source_remedy_is_one_the_user_can_follow(self):
        """From the directory a relative `_src_path` is relative to, neither the answers file nor
        `scripts/` exists, so the remedy has to make the path absolute and rerun the refresh."""
        self.answers.write_text("_commit: v1\n_src_path: ../forge\n")
        out = io.StringIO()
        with self.patched(), mock.patch("sys.stdout", out):
            bootstrap.write_initial_manifest(self.runner())
        printed = out.getvalue()
        self.assertIn("make it absolute", printed)
        self.assertIn("scripts/bootstrap.py --refresh-manifest", printed)
        self.assertNotIn("directory it is relative to", printed)

    def test_absolute_and_remote_sources_are_not_relative(self):
        for src in ("/srv/forge", "~/forge", "gh:owner/forge", "https://example.com/forge.git", "git@example.com:owner/forge.git", "file:///srv/forge"):
            with self.subTest(src=src):
                self.assertFalse(bootstrap.is_relative_src(src))

    def test_existing_manifest_is_never_overwritten(self):
        self.manifest.write_text("kept")
        with self.patched():
            bootstrap.write_initial_manifest(self.runner())
        self.assertEqual(self.calls, [])
        self.assertEqual(self.manifest.read_text(), "kept")

    def test_render_failure_warns_and_returns(self):
        out = io.StringIO()
        with self.patched(), mock.patch("sys.stdout", out):
            bootstrap.write_initial_manifest(self.runner(returncode=1))
        self.assertIn("Could not write forge-manifest.json", out.getvalue())
        self.assertIn("check_forge_overrides_log.py build", out.getvalue())
        self.assertEqual(len(self.calls), 1, "a failed render must not go on to build")

    def test_a_missing_copier_binary_warns_and_returns(self):
        def run(argv, **kwargs):
            raise FileNotFoundError("copier")

        out = io.StringIO()
        with self.patched(), mock.patch("sys.stdout", out):
            bootstrap.write_initial_manifest(run)
        self.assertIn("Could not write forge-manifest.json", out.getvalue())

    def test_a_flag_shaped_ref_is_refused_before_anything_runs(self):
        self.answers.write_text("_commit: --upload-pack=x\n_src_path: gh:owner/forge\n")
        with self.patched():
            bootstrap.write_initial_manifest(self.runner())
        self.assertEqual(self.calls, [])

    def test_no_commit_in_the_answers_warns_and_returns(self):
        self.answers.write_text("repo_owner: owner\n")
        out = io.StringIO()
        with self.patched(), mock.patch("sys.stdout", out):
            bootstrap.write_initial_manifest(self.runner())
        self.assertEqual(self.calls, [])
        self.assertIn("Skipping forge-manifest.json", out.getvalue())

    def run_main(self, argv: list[str]) -> tuple[int, mock.Mock]:
        step = mock.Mock()
        with (
            self.patched(),
            mock.patch.object(sys, "argv", ["bootstrap.py", *argv]),
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(bootstrap, "write_initial_manifest", step),
        ):
            return bootstrap.main(), step

    def test_manifest_step_runs_from_copier_even_without_a_token(self):
        code, step = self.run_main(["--from-copier"])
        self.assertEqual(code, 0)
        step.assert_called_once_with()

    def test_overwrite_rebuilds_an_existing_manifest(self):
        self.manifest.write_text("stale")
        with self.patched():
            self.assertTrue(bootstrap.write_initial_manifest(self.runner(), overwrite=True))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.manifest.read_text(), "{}")

    def test_a_failed_overwrite_reports_failure(self):
        with self.patched(), mock.patch("sys.stdout", io.StringIO()):
            self.assertFalse(bootstrap.write_initial_manifest(self.runner(returncode=1), overwrite=True))

    def test_refresh_manifest_overwrites_and_stops_before_any_github_step(self):
        step = mock.Mock(return_value=True)
        with (
            self.patched(),
            mock.patch.object(sys, "argv", ["bootstrap.py", "--refresh-manifest"]),
            mock.patch.dict(os.environ, {"GITHUB_TOKEN": "t"}, clear=True),
            mock.patch.object(bootstrap, "write_initial_manifest", step),
            mock.patch.object(bootstrap, "GitHub", side_effect=AssertionError("must not reach GitHub")),
        ):
            self.assertEqual(bootstrap.main(), 0)
        step.assert_called_once_with(overwrite=True)

    def test_refresh_manifest_exits_non_zero_when_the_render_fails(self):
        with (
            self.patched(),
            mock.patch.object(sys, "argv", ["bootstrap.py", "--refresh-manifest"]),
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(bootstrap, "write_initial_manifest", mock.Mock(return_value=False)),
        ):
            self.assertEqual(bootstrap.main(), 1)

    def test_the_printed_checklist_ends_with_the_refresh_step_after_the_recopy(self):
        out = io.StringIO()
        with mock.patch.object(bootstrap, "manual_dispatch_only", return_value=[]), mock.patch("sys.stdout", out):
            bootstrap.print_checklist("owner/repo", {}, True)
        printed = out.getvalue()
        recopy, refresh = printed.find("copier recopy"), printed.find("scripts/bootstrap.py --refresh-manifest")
        self.assertNotEqual(refresh, -1, "the checklist must name the refresh step")
        self.assertGreater(refresh, recopy, "the refresh follows the recopy whose renders it records")
        self.assertNotEqual(recopy, -1)

    def test_hand_run_never_writes_manifest(self):
        code, step = self.run_main([])
        self.assertEqual(code, 0)
        step.assert_not_called()

    def test_dry_run_from_copier_writes_nothing(self):
        _, step = self.run_main(["--from-copier", "--dry-run"])
        step.assert_not_called()


class CompanionBootstrap(unittest.TestCase):
    """The guard tests for a companion repository: each goes red with its rule removed."""

    VALUES = (
        "role: 'companion'\nrepo_owner: 'acme'\nrepo_name: 'side'\n"
        "pmr_ref: ''\narch_ref: ''\nideas_ref: '#7'\nhanging_ref: ''\nlfs_ref: ''\n"
    )
    ANSWERS = "repo_owner: 'primary-owner'\nrepo_name: 'primary'\npost_merge_review_tracker: '9'\n"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.values = self.dir / "forge-values.yml"
        self.values.write_text(self.VALUES)
        self.answers = self.dir / ".copier-answers.yml"
        self.answers.write_text(self.ANSWERS)
        self.repos: list[str] = []
        self.seen: list[dict[str, str]] = []
        self.out = io.StringIO()

    def run_main(self, argv: list[str] | None = None, token: str | None = "github_pat_x") -> int:
        def gh(token: str, repo: str, dry_run: bool) -> FakeGitHub:
            self.repos.append(repo)
            return FakeGitHub(token)

        def trackers(_gh: object, answers: dict[str, str]) -> dict[str, str]:
            self.seen.append(dict(answers))
            return {key: str(40 + n) for n, key in enumerate(bootstrap.TRACKERS)}

        with (
            mock.patch.object(sys, "argv", ["bootstrap.py", *(argv or [])]),
            mock.patch.dict(os.environ, {"GITHUB_TOKEN": token or ""}),
            mock.patch.object(bootstrap, "ANSWERS", self.answers),
            mock.patch.object(bootstrap, "VALUES", self.values),
            mock.patch.object(bootstrap, "GitHub", gh),
            mock.patch("sys.stdout", self.out),
            mock.patch.object(bootstrap, "ensure_labels"),
            mock.patch.object(bootstrap, "ensure_trackers", trackers),
            mock.patch.object(bootstrap, "manual_dispatch_only", return_value=[]),
        ):
            return bootstrap.main()

    def test_the_numbers_land_in_the_values_file_and_the_answers_file_is_untouched(self) -> None:
        self.assertEqual(self.run_main(), 0)
        written = bootstrap.forge_values.read_values(self.dir)
        for n, key in enumerate(bootstrap.TRACKERS):
            self.assertEqual(written[bootstrap.REF_KEYS[key]], f"#{40 + n}")
        self.assertEqual(self.answers.read_text(), self.ANSWERS)

    def test_the_repository_and_the_recorded_numbers_come_from_the_values_file(self) -> None:
        self.run_main()
        self.assertEqual(self.repos, ["acme/side"])
        self.assertEqual(self.seen[0]["deferred_ideas_epic"], "7")
        self.assertEqual(self.seen[0]["post_merge_review_tracker"], "")

    def test_a_repo_argument_that_is_not_owner_name_is_refused_before_any_api_call(self) -> None:
        with self.assertRaises(SystemExit) as cm:
            self.run_main(["--repo", "acme/../side"])
        self.assertNotIn(cm.exception.code, (0, None))
        self.assertEqual(self.repos, [])

    def test_from_copier_and_refresh_manifest_are_refused(self) -> None:
        for flag in ("--from-copier", "--refresh-manifest"):
            with self.subTest(flag=flag), self.assertRaises(SystemExit) as cm:
                self.run_main([flag])
            self.assertNotIn(cm.exception.code, (0, None))

    def test_a_dry_run_writes_nothing(self) -> None:
        self.run_main(["--dry-run"])
        self.assertEqual(self.values.read_text(), self.VALUES)

    def test_an_unknown_role_exits_non_zero_but_zero_under_from_copier(self) -> None:
        self.values.write_text("role: 'sideways'\n")
        with self.assertRaises(SystemExit) as cm:
            self.run_main()
        self.assertNotIn(cm.exception.code, (0, None))
        self.assertEqual(self.run_main(["--from-copier"]), 0)

    def test_the_checklist_names_the_file_each_role_records_into(self) -> None:
        self.run_main()
        self.assertIn(f"recorded in {self.values}", self.out.getvalue())
        self.assertNotIn(str(self.answers), self.out.getvalue())
        self.values.write_text("role: 'single'\n")
        self.out.truncate(0)
        self.run_main()
        self.assertIn(f"recorded in {self.answers}", self.out.getvalue())

    def test_without_a_token_the_checklist_shows_recorded_numbers_and_question_marks(self) -> None:
        self.run_main(token=None)
        out = self.out.getvalue()
        self.assertIn("Deferred ideas: #7 recorded", out)
        self.assertIn("Post-merge review tracker: #? recorded", out)
        self.assertEqual(self.repos, [])
        self.values.write_text("role: 'single'\n")
        self.out.truncate(0)
        self.run_main(token=None)
        self.assertIn("Post-merge review tracker: #9 recorded", self.out.getvalue())
        self.assertIn("Deferred ideas: #? recorded", self.out.getvalue())

    def test_a_single_repo_takes_its_repository_from_the_answers_file_or_the_repo_argument(self) -> None:
        self.values.write_text("role: 'single'\n")
        self.run_main()
        self.run_main(["--repo", "other/place"])
        self.assertEqual(self.repos, ["primary-owner/primary", "other/place"])

    def test_a_single_repo_without_an_answers_file_exits_non_zero(self) -> None:
        self.values.write_text("role: 'single'\n")
        self.answers.unlink()
        with self.assertRaises(SystemExit) as cm:
            self.run_main()
        self.assertNotIn(cm.exception.code, (0, None))
        self.assertEqual(self.repos, [])

    def test_the_ref_keys_cover_exactly_the_trackers(self) -> None:
        self.assertEqual(set(bootstrap.REF_KEYS), set(bootstrap.TRACKERS))

    def test_a_second_run_reuses_the_recorded_numbers_and_creates_nothing(self) -> None:
        recorded = {key: str(41 + n) for n, key in enumerate(bootstrap.TRACKERS)}
        gh = mock.Mock(token="t", repo="acme/side")
        gh.paged.return_value = [{"title": title, "number": int(recorded[key])} for key, (title, _) in bootstrap.TRACKERS.items()]
        self.assertEqual(bootstrap.ensure_trackers(gh, recorded), recorded)
        gh.call.assert_not_called()

    def test_a_malformed_owner_in_the_values_file_is_refused_before_any_api_call(self) -> None:
        self.values.write_text(self.VALUES.replace("acme", "ac me"))
        with self.assertRaises(SystemExit) as cm:
            self.run_main()
        self.assertNotIn(cm.exception.code, (0, None))
        self.assertEqual(self.repos, [])

    def test_a_single_repo_still_writes_the_answers_file(self) -> None:
        self.values.write_text("role: 'single'\n")
        self.run_main()
        self.assertEqual(self.values.read_text(), "role: 'single'\n")
        self.assertIn("post_merge_review_tracker: '40'", self.answers.read_text())


class CheckTokenAllowBroadOptsOut(unittest.TestCase):
    def test_classic_token_allowed_with_flag(self):
        gh = FakeGitHub(token="ghp_classic")
        bootstrap.check_token(gh, allow_broad=True)  # must not raise

    def test_oauth_scoped_fine_grained_token_allowed_with_flag(self):
        gh = FakeGitHub(token="github_pat_x", oauth_scopes="repo")
        bootstrap.check_token(gh, allow_broad=True)  # must not raise

    def test_broad_fine_grained_token_allowed_with_flag(self):
        gh = FakeGitHub(token="github_pat_x", other_repos=[("owner/other-private", True)])
        bootstrap.check_token(gh, allow_broad=True)  # must not raise

    def test_fine_grained_token_with_contents_access_allowed_with_flag(self):
        gh = FakeGitHub(token="github_pat_x", has_contents_access=True)
        bootstrap.check_token(gh, allow_broad=True)  # must not raise

    def test_fine_grained_token_with_administration_access_allowed_with_flag(self):
        gh = FakeGitHub(token="github_pat_x", has_administration_access=True)
        bootstrap.check_token(gh, allow_broad=True)  # must not raise

    def test_fine_grained_token_with_secrets_access_allowed_with_flag(self):
        gh = FakeGitHub(token="github_pat_x", has_secrets_access=True)
        bootstrap.check_token(gh, allow_broad=True)  # must not raise

    def test_broad_installation_token_allowed_with_flag(self):
        gh = FakeGitHub(token="ghs_x", installation_repos=2)
        bootstrap.check_token(gh, allow_broad=True)  # must not raise


class MarkerTrackerTests(unittest.TestCase):
    def test_post_merge_finding_label_is_created(self):
        self.assertIn("post-merge-finding", bootstrap.LABELS)

    def test_tracker_body_has_run_log_and_no_watermark_line(self):
        body = bootstrap.TRACKERS["post_merge_review_tracker"][1]
        self.assertIn("## Run log", body)
        self.assertIn("| Findings |", body)
        self.assertNotIn("**Watermark:**", body)


if __name__ == "__main__":
    unittest.main()
