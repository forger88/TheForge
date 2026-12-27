"""Guard: check-merge-text.sh fetches the PR diff and raw files with the right media type, endpoint and fallback."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent / "check-merge-text.sh").read_text(encoding="utf-8")
DIFF = "+++ b/scripts/a.py\n+    _guarded_write(x)\n"


def function_text(name: str) -> str:
    start = SCRIPT.index(f"{name}() {{")
    return SCRIPT[start : SCRIPT.index("\n}\n", start) + 3]


def review_gate_step() -> str:
    start = SCRIPT.index('api_get_diff "pulls/$pr"')
    return SCRIPT[start : SCRIPT.index('|| guard_failed "review-gate"', start)] + "|| echo guard-failed"


class Harness:
    """Runs script fragments with stub `curl` and `gh` that log their arguments and serve a fixture."""

    def __init__(self, root: Path, *, curl_ok: bool, gh_ok: bool, partial: bool = False) -> None:
        (root / "bin").mkdir()
        self.log = root / "log"
        for name, ok, tag in (("curl", curl_ok, "curl"), ("gh", gh_ok, "gh")):
            body = f'echo "{tag} $*" >> "{self.log}"\n'
            if tag == "curl":
                body += "cat > /dev/null\n"
            if ok:
                body += f"printf '%s' \"{DIFF}\"\n"
            else:
                body += ("printf 'partial-body'\n" if partial else "") + "exit 22\n"
            stub = root / "bin" / name
            stub.write_text("#!/bin/bash\n" + body, encoding="utf-8")
            stub.chmod(0o755)
        (root / "work").mkdir()
        (root / "check_review_gate.py").write_text(
            f"import shutil, sys\nshutil.copy(sys.argv[sys.argv.index('--diff') + 1], '{root}/seen.diff')\n", encoding="utf-8"
        )
        self.root = root

    def run(self, fragment: str, *, token: str = "tok", owner_repo: str = "o/r") -> subprocess.CompletedProcess[str]:
        script = (
            f"set -euo pipefail\nhere={self.root}\ndir={self.root}/work\npr=7\nowner_repo='{owner_repo}'\ngh_token='{token}'\n"
            f"gh_repo_placeholder='{{owner}}/{{repo}}'\njson_rest_headers=(-H 'Accept: application/vnd.github+json')\n"
            f"{function_text('rest_curl')}{function_text('api_get_diff')}{function_text('api_get_raw_file')}"
            f"{function_text('api_get')}{function_text('api_get_paginated')}{fragment}\n"
        )
        env = {**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"}
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False, env=env)

    def calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []


class DiffFetch(unittest.TestCase):
    def _harness(self, *, curl_ok: bool = True, gh_ok: bool = True, partial: bool = False) -> tuple[Harness, tempfile.TemporaryDirectory[str]]:
        tmp = tempfile.TemporaryDirectory()
        return Harness(Path(tmp.name), curl_ok=curl_ok, gh_ok=gh_ok, partial=partial), tmp

    def test_rest_asks_for_the_diff_media_type_on_the_pull_endpoint(self) -> None:
        """Guard: red if the Accept header, the endpoint or the REST branch changes (a JSON body would match fewer threat-model rows silently)."""
        h, tmp = self._harness()
        with tmp:
            result = h.run('api_get_diff "pulls/7"')
            self.assertEqual(result.stdout, DIFF)
            self.assertEqual(h.calls(), ["curl -K - -fsS -H Accept: application/vnd.github.diff https://api.github.com/repos/o/r/pulls/7"])

    def test_a_failed_rest_call_falls_back_to_gh_with_the_same_media_type_and_endpoint(self) -> None:
        """Guard: red if the `gh api` fallback is deleted or asks for another media type or repository."""
        h, tmp = self._harness(curl_ok=False)
        with tmp:
            result = h.run('api_get_diff "pulls/7"')
            self.assertEqual(result.stdout, DIFF)
            self.assertEqual(h.calls()[-1], "gh api -H Accept: application/vnd.github.diff repos/o/r/pulls/7")

    def test_no_token_goes_straight_to_gh_and_an_unknown_repo_uses_the_placeholder(self) -> None:
        """Guard: red if the REST branch runs without a token, or the placeholder path is dropped."""
        h, tmp = self._harness()
        with tmp:
            result = h.run('api_get_diff "pulls/7"', token="", owner_repo="")
            self.assertEqual(result.stdout, DIFF)
            self.assertEqual(h.calls(), ["gh api -H Accept: application/vnd.github.diff repos/{owner}/{repo}/pulls/7"])

    def test_both_failing_returns_non_zero(self) -> None:
        """Guard: red if a failed fetch is swallowed, so the caller never degrades to the empty file."""
        h, tmp = self._harness(curl_ok=False, gh_ok=False)
        with tmp:
            self.assertNotEqual(h.run('api_get_diff "pulls/7"').returncode, 0)

    def test_the_raw_file_fetch_asks_for_the_raw_media_type(self) -> None:
        """Guard: red if the raw-file Accept header changes (the contents API would return JSON, not the file)."""
        h, tmp = self._harness()
        with tmp:
            h.run('api_get_raw_file "contents/x?ref=abc"')
            self.assertEqual(h.calls(), ["curl -K - -fsS -H Accept: application/vnd.github.raw https://api.github.com/repos/o/r/contents/x?ref=abc"])
        h, tmp = self._harness(curl_ok=False)
        with tmp:
            h.run('api_get_raw_file "contents/x?ref=abc"')
            self.assertEqual(h.calls()[-1], "gh api -H Accept: application/vnd.github.raw repos/o/r/contents/x?ref=abc")

    def test_the_file_handed_to_the_checker_holds_the_fetched_diff(self) -> None:
        """Guard: red if the diff is not written to pr.diff, or an empty file is passed on a successful fetch."""
        h, tmp = self._harness()
        with tmp:
            result = h.run(review_gate_step())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((h.root / "seen.diff").read_text(encoding="utf-8"), DIFF)
            self.assertTrue(h.calls()[0].endswith("/repos/o/r/pulls/7"), h.calls())

    def test_a_refused_diff_hands_the_checker_an_empty_file_and_warns(self) -> None:
        """Guard: red if a failed fetch passes a partial file or drops the path-only warning."""
        h, tmp = self._harness(curl_ok=False, gh_ok=False)
        with tmp:
            result = h.run(review_gate_step())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((h.root / "seen.diff").read_text(encoding="utf-8"), "")
            self.assertIn("matched by path only", result.stderr)

    def test_a_fetch_that_fails_after_a_partial_body_hands_the_checker_an_empty_file(self) -> None:
        """Guard: red if the fallback leaves the partial body in pr.diff (`: >` replaced by a no-op), so the checker reads a truncated diff."""
        h, tmp = self._harness(curl_ok=False, gh_ok=False, partial=True)
        with tmp:
            result = h.run(review_gate_step())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((h.root / "seen.diff").read_text(encoding="utf-8"), "")

    def test_rest_needs_both_a_token_and_a_repository_for_every_fetch(self) -> None:
        """Guard: red if either the `gh_token` or the `owner_repo` condition of `api_get_diff` or `api_get_raw_file` is dropped."""
        cases = (("api_get_diff", "pulls/7", "pulls/7", "diff"), ("api_get_raw_file", "contents/x?ref=abc", "contents/x?ref=abc", "raw"))
        for function, argument, path, media in cases:
            for token, repo, expected_repo in (("", "o/r", "o/r"), ("tok", "", "{owner}/{repo}")):
                with self.subTest(function=function, token=token, repo=repo):
                    h, tmp = self._harness()
                    with tmp:
                        h.run(f'{function} "{argument}"', token=token, owner_repo=repo)
                        self.assertEqual(h.calls(), [f"gh api -H Accept: application/vnd.github.{media} repos/{expected_repo}/{path}"])

    def test_the_raw_file_fetch_without_a_repository_uses_the_placeholder_path(self) -> None:
        """Guard: red if `api_get_raw_file` drops its `{owner}/{repo}` placeholder fallback."""
        h, tmp = self._harness()
        with tmp:
            h.run('api_get_raw_file "contents/x?ref=abc"', token="", owner_repo="")
            self.assertEqual(h.calls(), ["gh api -H Accept: application/vnd.github.raw repos/{owner}/{repo}/contents/x?ref=abc"])


class JsonFetch(unittest.TestCase):
    """Guards for `api_get` and `api_get_paginated`: the same REST-first conditions, placeholder path and fallback."""

    PAGE_CALL = re.compile(r"curl -K - -fsS -D \S+ -H Accept: application/vnd.github\+json (https://\S+)")

    def _run(self, fragment: str, **kwargs: object) -> tuple[Harness, subprocess.CompletedProcess[str]]:
        curl_ok = bool(kwargs.pop("curl_ok", True))
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(Path(tmp), curl_ok=curl_ok, gh_ok=True)
            result = h.run(fragment, **kwargs)  # type: ignore[arg-type]
            h.saved_calls = h.calls()
            return h, result

    def test_api_get_goes_rest_first_with_a_token_and_a_repository(self) -> None:
        """Guard: red if the REST branch of `api_get` is dropped, or its endpoint or Accept header changes."""
        h, result = self._run('api_get "pulls/7"')
        self.assertEqual(result.stdout, DIFF)
        self.assertEqual(h.saved_calls, ["curl -K - -fsS -H Accept: application/vnd.github+json https://api.github.com/repos/o/r/pulls/7"])

    def test_api_get_needs_both_a_token_and_a_repository_and_uses_the_placeholder(self) -> None:
        """Guard: red if either the `gh_token` or the `owner_repo` condition of `api_get` is dropped, or the placeholder path goes."""
        for token, repo, expected in (("", "o/r", "o/r"), ("tok", "", "{owner}/{repo}"), ("", "", "{owner}/{repo}")):
            with self.subTest(token=token, repo=repo):
                h, _ = self._run('api_get "pulls/7"', token=token, owner_repo=repo)
                self.assertEqual(h.saved_calls, [f"gh api repos/{expected}/pulls/7"])

    def test_api_get_falls_back_to_gh_when_rest_fails_and_says_so(self) -> None:
        """Guard: red if the `gh api` fallback of `api_get` or its stderr notice is deleted."""
        h, result = self._run('api_get "pulls/7"', curl_ok=False)
        self.assertEqual(h.saved_calls[-1], "gh api repos/o/r/pulls/7")
        self.assertIn("falling back to 'gh api'", result.stderr)

    def test_api_get_paginated_requests_each_page_by_its_own_url(self) -> None:
        """Guard: red if the per_page parameter, its `?` or `&` joiner or the page parameter changes, or the REST branch goes."""
        for path, expected in (("pulls/7/commits", "pulls/7/commits?per_page=100&page=1"), ("pulls/7/files?x=1", "pulls/7/files?x=1&per_page=100&page=1")):
            with self.subTest(path=path):
                h, result = self._run(f'api_get_paginated "{path}"')
                self.assertEqual(result.returncode, 0, result.stderr)
                match = self.PAGE_CALL.fullmatch(h.saved_calls[0])
                self.assertIsNotNone(match, h.saved_calls)
                self.assertEqual(match.group(1), "https://api.github.com/repos/o/r/" + expected)  # type: ignore[union-attr]
                self.assertEqual(len(h.saved_calls), 1)

    def test_api_get_paginated_needs_both_a_token_and_a_repository_and_uses_the_placeholder(self) -> None:
        """Guard: red if either condition of `api_get_paginated` is dropped, or its placeholder path goes."""
        for token, repo, expected in (("", "o/r", "o/r"), ("tok", "", "{owner}/{repo}"), ("", "", "{owner}/{repo}")):
            with self.subTest(token=token, repo=repo):
                h, _ = self._run('api_get_paginated "pulls/7/commits"', token=token, owner_repo=repo)
                self.assertEqual(h.saved_calls, [f"gh api repos/{expected}/pulls/7/commits --paginate"])

    def test_api_get_paginated_falls_back_to_gh_paginate_when_rest_fails(self) -> None:
        """Guard: red if the fallback of `api_get_paginated` is deleted or loses `--paginate`."""
        h, result = self._run('api_get_paginated "pulls/7/commits"', curl_ok=False)
        self.assertEqual(h.saved_calls[-1], "gh api repos/o/r/pulls/7/commits --paginate")
        self.assertIn("falling back to 'gh api --paginate'", result.stderr)



if __name__ == "__main__":
    unittest.main()
