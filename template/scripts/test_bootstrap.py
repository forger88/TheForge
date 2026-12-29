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


_REPORT_DIR = tempfile.TemporaryDirectory()


def setUpModule() -> None:
    """Keep every test's `bootstrap.main()` call from writing a report into the real checkout."""
    patcher = mock.patch.object(bootstrap, "REPORT", Path(_REPORT_DIR.name) / "unused-report.md")
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)
    unittest.addModuleCleanup(_REPORT_DIR.cleanup)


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


class ManualDispatchOnlyCheck(unittest.TestCase):
    """The shipped always-on review-gate-check workflow is no offender; any other trigger still is."""

    PR_TRIGGER = "on:\n  pull_request:\n    types: [opened]\n"

    def offenders_for(self, files: dict[str, str]) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            wf = Path(tmp) / ".github" / "workflows"
            wf.mkdir(parents=True)
            for name, text in files.items():
                (wf / name).write_text(text)
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                return bootstrap.manual_dispatch_only()
            finally:
                os.chdir(cwd)

    def test_the_event_names_are_split_only_at_top_level_commas(self):
        for text, expected in (
            ("on: [pull_request, workflow_dispatch]\n", {"pull_request", "workflow_dispatch"}),
            ("on: {pull_request: {types: [opened, synchronize]}, push: {branches: [a, b]}}\n", {"pull_request", "push"}),
            ("on: {'push': {branches: [a, b]}, \"workflow_dispatch\": {}}  # pull_request\n", {"push", "workflow_dispatch"}),
        ):
            with self.subTest(text=text):
                self.assertEqual(bootstrap.workflow_triggers(text), expected)

    def test_the_shipped_review_gate_check_is_not_an_offender(self):
        self.assertEqual(self.offenders_for({"review-gate-check.yml": self.PR_TRIGGER}), [])

    def test_another_workflow_on_pull_request_is_still_an_offender(self):
        self.assertEqual(
            self.offenders_for({"review-gate-check.yml": self.PR_TRIGGER, "build.yml": self.PR_TRIGGER}),
            [str(Path(".github/workflows/build.yml"))],
        )

    def test_every_trigger_is_reported_in_a_workflow_that_sorts_after_the_exempt_file(self):
        for trigger in ("push", "pull_request", "pull_request_target", "schedule", "workflow_run"):
            with self.subTest(trigger=trigger):
                self.assertEqual(
                    self.offenders_for(
                        {"review-gate-check.yml": self.PR_TRIGGER, "zz.yml": f"on:\n  {trigger}:\n    x: 1\n"}
                    ),
                    [str(Path(".github/workflows/zz.yml"))],
                )

    def test_a_manual_dispatch_only_workflow_is_no_offender(self):
        self.assertEqual(self.offenders_for({"zz.yml": "on:\n  workflow_dispatch:\n"}), [])

    def test_the_exempt_set_is_exactly_the_review_gate_check(self):
        self.assertEqual(bootstrap.ALWAYS_ON_WORKFLOWS, {"review-gate-check.yml": frozenset({"pull_request"})})

    def checklist_for(self, files: dict[str, str]) -> str:
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            wf = Path(tmp) / ".github" / "workflows"
            wf.mkdir(parents=True)
            for name, text in files.items():
                (wf / name).write_text(text)
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                with mock.patch("sys.stdout", buf):
                    bootstrap.print_checklist("owner/repo", {}, False)
            finally:
                os.chdir(cwd)
        return buf.getvalue()

    def test_checklist_line_is_unticked_with_the_offender_named(self):
        out = self.checklist_for({"zz.yml": self.PR_TRIGGER})
        self.assertIn(f"[ ] every workflow is manual-dispatch only{bootstrap.EXCEPTION_NOTE}: fix {Path('.github/workflows/zz.yml')}", out)
        self.assertNotIn("[x] every workflow", out)

    def test_checklist_line_is_ticked_when_there_is_no_offender(self):
        out = self.checklist_for({"review-gate-check.yml": self.PR_TRIGGER})
        self.assertIn(f"  [x] every workflow is manual-dispatch only{bootstrap.EXCEPTION_NOTE}\n", out)

    def test_the_exemption_is_by_exact_file_name(self):
        self.assertEqual(
            self.offenders_for({"review-gate-check.yaml": self.PR_TRIGGER}),
            [str(Path(".github/workflows/review-gate-check.yaml"))],
        )

    def test_a_push_trigger_in_the_review_gate_workflow_is_an_offender(self):
        for name, text in {
            "block": "on:\n  pull_request:\n  push:\n    branches: [main]\n",
            "list": "on: [pull_request, push]\n",
            "scalar": "on: push\n",
            "target": "on:\n  pull_request_target:\n",
        }.items():
            with self.subTest(form=name):
                self.assertEqual(
                    self.offenders_for({"review-gate-check.yml": text}),
                    [str(Path(".github/workflows/review-gate-check.yml"))],
                )

    def test_every_trigger_form_of_pull_request_in_the_review_gate_workflow_is_allowed(self):
        for text in ("on: pull_request\n", "on: [pull_request]\n", "on:\n  - pull_request\n", "on: {pull_request: {types: [opened]}}\n", "on: {pull_request: {types: [opened, synchronize]}}\n", "on:\n  'pull_request':\n"):
            with self.subTest(text=text):
                self.assertEqual(self.offenders_for({"review-gate-check.yml": text}), [])

    def test_every_trigger_form_is_read_in_any_other_workflow(self):
        for text in (
            "on: push\n",
            "on: [workflow_dispatch, push]\n",
            "on:\n  - schedule\n",
            "on: {workflow_run: {workflows: [x]}}\n",
            "'on':\n  push:\n",
            "on:\n  workflow_dispatch:\n  push:\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.offenders_for({"other.yml": text}), [str(Path(".github/workflows/other.yml"))])

    def test_workflow_dispatch_alone_is_no_offender_in_any_form(self):
        for text in ("on: workflow_dispatch\n", "on: [workflow_dispatch]\n", "on:\n  workflow_dispatch:  # manual\n", "on: workflow_dispatch  # not push\n", "on:\n  workflow_dispatch:\n  # push:\n", "on:\n  'workflow_dispatch':\n", "name: x\non:\n  workflow_dispatch:\n\njobs:\n  on:\n    push: 1\n"):
            with self.subTest(text=text):
                self.assertEqual(self.offenders_for({"other.yml": text}), [])

    def test_the_printed_checklist_line_names_the_exception(self):
        out = io.StringIO()
        with mock.patch.object(bootstrap, "manual_dispatch_only", return_value=[]), mock.patch("sys.stdout", out):
            bootstrap.print_checklist("owner/repo", {}, True)
        self.assertIn("every workflow is manual-dispatch only, bar review-gate-check.yml on pull_request", out.getvalue())

    def test_the_printed_checklist_line_lists_offenders_unticked(self):
        out = io.StringIO()
        with mock.patch.object(bootstrap, "manual_dispatch_only", return_value=["a.yml", "b.yml"]), mock.patch("sys.stdout", out):
            bootstrap.print_checklist("owner/repo", {}, True)
        self.assertIn(
            "[ ] every workflow is manual-dispatch only, bar review-gate-check.yml on pull_request: fix a.yml, b.yml",
            out.getvalue(),
        )

    def test_every_offending_workflow_is_reported_not_only_the_first(self):
        self.assertEqual(
            self.offenders_for({"a.yml": self.PR_TRIGGER, "b.yml": self.PR_TRIGGER}),
            [str(Path(".github/workflows/a.yml")), str(Path(".github/workflows/b.yml"))],
        )

    def test_the_trigger_key_and_its_comments_are_read_in_every_shape(self):
        for text, expected in (
            ('"on":\n  push:\n', {"push"}),
            ("on:\n  workflow_dispatch:\n# a note at column zero\n  push:\n", {"workflow_dispatch", "push"}),
            ("on:\n  workflow_dispatch:\n\n  push:\n", {"workflow_dispatch", "push"}),
            ("on:\n  - 'push'\n  - \"workflow_dispatch\"\n", {"push", "workflow_dispatch"}),
            ("on:\n  - [push, workflow_dispatch]\n", {"push", "workflow_dispatch"}),
            ("on: [workflow_dispatch, 'x#y', push]\n", {"workflow_dispatch", "x#y", "push"}),
            ("# on: push\non:\n  workflow_dispatch: # push\n", {"workflow_dispatch"}),
        ):
            with self.subTest(text=text):
                self.assertEqual(bootstrap.workflow_triggers(text), expected)

    def test_a_key_that_merely_ends_in_on_or_is_nested_is_not_the_trigger_key(self):
        for text, expected in (
            ('jobs:\n  t:\n    with:\n      python-version: "3"\non:\n  workflow_dispatch:\n', {"workflow_dispatch"}),
            ("jobs:\n  t:\n    with:\n      on: push\non:\n  workflow_dispatch:\n", {"workflow_dispatch"}),
            ("version: 3\non: workflow_dispatch\n", {"workflow_dispatch"}),
        ):
            with self.subTest(text=text):
                self.assertEqual(bootstrap.workflow_triggers(text), expected)

    def test_an_empty_trigger_name_is_dropped(self):
        for text in ("on: []\n", "on: {}\n", "on: ''\n"):
            with self.subTest(text=text):
                self.assertEqual(bootstrap.workflow_triggers(text), set())
        self.assertEqual(bootstrap.workflow_triggers("on: [workflow_dispatch, ]\n"), {"workflow_dispatch"})

    def test_an_unindented_block_list_and_multi_line_flow_forms_are_read(self):
        for text, expected in (
            ("on:\n- push\n- workflow_dispatch\njobs:\n  t: {}\n", {"push", "workflow_dispatch"}),
            ("on: [workflow_dispatch,\n  push]\njobs: {}\n", {"workflow_dispatch", "push"}),
            ("on: {workflow_dispatch: {},\n  push: {branches:\n    [main]}}\njobs: {}\n", {"workflow_dispatch", "push"}),
            ("on: [\n  workflow_dispatch, # c\n  push,\n]\n", {"workflow_dispatch", "push"}),
        ):
            with self.subTest(text=text):
                self.assertEqual(bootstrap.workflow_triggers(text), expected)

    def test_a_multi_line_push_trigger_is_an_offender(self):
        self.assertEqual(
            self.offenders_for({"zz.yml": "on: {workflow_dispatch: {},\n  push: {branches: [main]}}\n"}),
            [str(Path(".github/workflows/zz.yml"))],
        )


class MarkerTrackerTests(unittest.TestCase):
    def test_post_merge_finding_label_is_created(self):
        self.assertIn("post-merge-finding", bootstrap.LABELS)

    def test_tracker_body_has_run_log_and_no_watermark_line(self):
        body = bootstrap.TRACKERS["post_merge_review_tracker"][1]
        self.assertIn("## Run log", body)
        self.assertIn("| Findings |", body)
        self.assertNotIn("**Watermark:**", body)


class SavesTheRunReport(unittest.TestCase):
    """The guard tests: each must go red when the report write, its append, its redaction or its error capture is removed."""

    TOKEN = "github_pat_secretvalue"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.answers = self.dir / ".copier-answers.yml"
        self.answers.write_text("repo_owner: owner\nrepo_name: repo\n")
        self.report = self.dir / "docs" / "bootstrap-report.md"
        self.out = io.StringIO()

    def run_main(self, argv: list[str], gh=None, print_token: bool = False, env_token: str | None = None) -> int:
        def labels(_gh: object) -> None:
            if print_token:
                print(f"leaked {self.TOKEN}")

        with (
            mock.patch.object(sys, "argv", ["bootstrap.py", *argv]),
            mock.patch.dict(os.environ, {"GITHUB_TOKEN": self.TOKEN if env_token is None else env_token}),
            mock.patch.object(bootstrap, "ANSWERS", self.answers),
            mock.patch.object(bootstrap, "VALUES", self.dir / "forge-values.yml"),
            mock.patch.object(bootstrap, "REPORT", self.report),
            mock.patch.object(bootstrap, "GitHub", gh or (lambda token, repo, dry_run: FakeGitHub(token))),
            mock.patch.object(bootstrap, "ensure_labels", labels),
            mock.patch.object(bootstrap, "ensure_trackers", lambda _gh, answers: {key: "1" for key in bootstrap.TRACKERS}),
            mock.patch.object(bootstrap, "manual_dispatch_only", return_value=[]),
            mock.patch("sys.stdout", self.out),
        ):
            return bootstrap.main()

    def test_a_refused_token_under_from_copier_is_saved_and_still_exits_zero(self) -> None:
        refused = lambda token, repo, dry_run: FakeGitHub(token, oauth_scopes="repo")  # noqa: E731
        self.assertEqual(self.run_main(["--from-copier"], refused), 0)
        saved = self.report.read_text()
        self.assertIn("Skipping bootstrap's GitHub steps", saved)
        self.assertIn("Exit: 0", saved)
        self.assertIn("--from-copier", saved)
        self.assertIn(f"Saved this run's report to {self.report}", self.out.getvalue())

    def test_a_second_run_appends_and_leaves_the_first_section_alone(self) -> None:
        self.run_main(["--from-copier"])
        first = self.report.read_text()
        self.run_main([])
        second = self.report.read_text()
        self.assertTrue(second.startswith(first))
        self.assertEqual(second.count("\n## "), 2)
        self.assertEqual(second.count("# Bootstrap run report"), 1)

    def test_a_hand_run_refusal_is_recorded_and_still_raises_the_same_exit(self) -> None:
        refused = lambda token, repo, dry_run: FakeGitHub(token, oauth_scopes="repo")  # noqa: E731
        with self.assertRaises(SystemExit) as cm:
            self.run_main([], refused)
        message = cm.exception.code
        self.assertIsInstance(message, str)
        saved = self.report.read_text()
        self.assertIn(message, saved)
        self.assertIn("Exit: 1", saved)

    def test_an_unexpected_exception_is_recorded_and_still_raised(self) -> None:
        with mock.patch.object(bootstrap, "check_token", side_effect=RuntimeError("boom")), self.assertRaises(RuntimeError):
            self.run_main([])
        self.assertIn("RuntimeError: boom", self.report.read_text())

    def test_the_token_value_never_reaches_the_file(self) -> None:
        self.run_main([], print_token=True)
        saved = self.report.read_text()
        self.assertNotIn("secretvalue", saved)
        self.assertIn("leaked <redacted>", saved)

    def test_a_token_ending_in_cr_or_newline_never_reaches_the_file_through_an_exception(self) -> None:
        for tail in ("\r", "\n", "\r\n"):
            with self.subTest(tail=tail):
                token = self.TOKEN + tail
                error = ValueError(f"Invalid header value {('Bearer ' + token).encode()!r}")
                with mock.patch.object(bootstrap, "check_token", side_effect=error), self.assertRaises(ValueError):
                    self.run_main([], env_token=token)
                saved = self.report.read_text()
                self.assertIn("ValueError: Invalid header value", saved)
                self.assertNotIn("secretvalue", saved)
                self.report.unlink()

    def test_a_token_ending_in_cr_or_newline_never_reaches_the_file_through_a_system_exit_note(self) -> None:
        for tail in ("\r", "\n"):
            with self.subTest(tail=tail):
                token = self.TOKEN + tail
                with mock.patch.object(bootstrap, "check_token", side_effect=SystemExit(f"failed with {token!r}")), self.assertRaises(SystemExit):
                    self.run_main([], env_token=token)
                saved = self.report.read_text()
                self.assertIn("failed with", saved)
                self.assertNotIn("secretvalue", saved)
                self.report.unlink()

    def test_a_token_with_a_trailing_cr_or_newline_is_stripped_before_use(self) -> None:
        for tail in ("\r", "\n"):
            with self.subTest(tail=tail):
                seen: list[str | None] = []

                def gh(token, repo, dry_run, seen=seen):
                    seen.append(token)
                    return FakeGitHub(token)

                self.assertEqual(self.run_main([], gh, print_token=True, env_token=self.TOKEN + tail), 0)
                self.assertEqual(seen, [self.TOKEN])
                self.assertNotIn("secretvalue", self.report.read_text())
                self.report.unlink()

    def test_a_token_with_a_control_character_inside_is_refused_without_quoting_it(self) -> None:
        for token in ("github_pat_secret\rvalue", "github_pat_secret\x07value", "github_pat_secret value", "github_pat_secret\u00e9value"):
            with self.subTest(token=token):
                self.assertEqual(self.run_main(["--from-copier"], env_token=token), 0)
                saved = self.report.read_text()
                self.assertIn("GITHUB_TOKEN contains", saved)
                self.assertNotIn("secret", saved)
                self.report.unlink()

    def test_the_refusal_never_prints_the_token_to_the_terminal(self) -> None:
        # The saved report redacts the token anyway, so only the captured terminal output and the exit message can catch a quoting refusal.
        for token in ("github_pat_secret\rvalue", "github_pat_secret\x07value", "github_pat_secret value", "github_pat_secret\u00e9value"):
            with self.subTest(token=token):
                forms = (token, token.strip(), repr(token), repr(token)[1:-1], "secret")
                self.out = io.StringIO()
                self.assertEqual(self.run_main(["--from-copier"], env_token=token), 0)
                terminal = self.out.getvalue()
                self.assertIn("GITHUB_TOKEN contains", terminal)
                for form in forms:
                    self.assertNotIn(form, terminal)
                self.report.unlink()
                with self.assertRaises(SystemExit) as raised:
                    self.run_main([], env_token=token)
                exit_message = str(raised.exception.code)
                self.assertIn("GITHUB_TOKEN contains", exit_message)
                for form in forms:
                    self.assertNotIn(form, exit_message)
                self.report.unlink()

    def test_the_repr_escaped_form_of_a_token_is_redacted_too(self) -> None:
        token = "github_pat_secret\rvalue"
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": token}), mock.patch.object(bootstrap, "REPORT", self.report):
            bootstrap.save_report("", 1, f"ValueError: {token!r}\n")
        saved = self.report.read_text()
        self.assertNotIn("secret", saved)
        self.assertIn("<redacted>", saved)

    def test_a_run_with_no_token_set_leaves_the_report_unredacted(self) -> None:
        for blank in ("", "  \n"):
            with self.subTest(blank=blank):
                with mock.patch.dict(os.environ, {"GITHUB_TOKEN": blank}), mock.patch.object(bootstrap, "REPORT", self.report):
                    bootstrap.save_report("plain output", 0, "")
                saved = self.report.read_text()
                self.assertIn("plain output", saved)
                self.assertNotIn("<redacted>", saved)
                self.report.unlink()

    def test_a_dry_run_writes_no_report(self) -> None:
        self.run_main(["--dry-run"])
        self.assertFalse(self.report.exists())

    def test_a_run_outside_a_project_writes_no_report(self) -> None:
        self.answers.unlink()
        with self.assertRaises(SystemExit):
            self.run_main([])
        self.assertFalse(self.report.exists())

    def test_a_run_with_no_flags_says_so_in_its_heading(self) -> None:
        self.run_main([])
        saved = self.report.read_text()
        self.assertTrue(saved.startswith("# Bootstrap run report\n"))
        self.assertIn("bootstrap.py no flags\n", saved)

    def test_an_exit_code_and_a_bare_exit_are_recorded_as_they_are(self) -> None:
        for exit_arg, expected in ((3, 3), (None, None)):
            with self.subTest(exit_arg=exit_arg):
                self.report.unlink(missing_ok=True)
                with mock.patch.object(bootstrap, "_run", side_effect=SystemExit(exit_arg)), self.assertRaises(SystemExit) as cm:
                    self.run_main([])
                self.assertEqual(cm.exception.code, expected)
                self.assertIn(f"Exit: {expected or 0}\n", self.report.read_text())

    def test_an_interrupt_is_recorded_with_its_real_exit_code_and_still_raised(self) -> None:
        for error, expected in ((KeyboardInterrupt(), 130), (GeneratorExit("stop"), 1)):
            with self.subTest(error=type(error).__name__):
                self.report.unlink(missing_ok=True)
                with mock.patch.object(bootstrap, "_run", side_effect=error), self.assertRaises(type(error)):
                    self.run_main([])
                saved = self.report.read_text()
                self.assertIn(f"Exit: {expected}\n", saved)
                self.assertIn(type(error).__name__, saved)

    def test_a_non_zero_return_is_recorded_and_returned(self) -> None:
        with mock.patch.object(bootstrap, "_run", return_value=2):
            self.assertEqual(self.run_main(["--refresh-manifest"]), 2)
        self.assertIn("Exit: 2\n", self.report.read_text())

    def test_a_run_that_only_finds_the_values_file_still_saves_its_report(self) -> None:
        self.answers.unlink()
        (self.dir / "forge-values.yml").write_text("role: 'sideways'\n")
        self.assertEqual(self.run_main(["--from-copier"]), 0)
        self.assertIn("Skipping bootstrap", self.report.read_text())

    def test_an_unwritable_report_path_warns_and_still_exits_zero(self) -> None:
        (self.dir / "docs").write_text("a file, not a directory")
        self.assertEqual(self.run_main(["--from-copier"]), 0)
        self.assertIn("Could not save this run's report", self.out.getvalue())
        self.assertNotIn("Saved this run's report", self.out.getvalue())


if __name__ == "__main__":
    unittest.main()
