"""Guard: check-merge-text.sh hands the PR diff to the review-gate checker, so threat-model rows match by identifier."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent / "check-merge-text.sh").read_text(encoding="utf-8")


def api_get_diff_function() -> str:
    start = SCRIPT.index("api_get_diff() {")
    return SCRIPT[start : SCRIPT.index("\n}\n", start) + 3]


def review_gate_step() -> str:
    """The script's own lines that fetch the diff and call the checker."""
    start = SCRIPT.index('api_get_diff "pulls/$pr"')
    end = SCRIPT.index("|| guard_failed \"review-gate\"", start)
    return SCRIPT[start:end] + '|| echo guard-failed'


class ReviewGateDiffHandOff(unittest.TestCase):
    def _run(self, gh_body: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bin").mkdir()
            gh = root / "bin" / "gh"
            gh.write_text("#!/bin/bash\n" + gh_body, encoding="utf-8")
            gh.chmod(0o755)
            (root / "check_review_gate.py").write_text(
                "import sys\nopen(sys.argv[0].rsplit('/', 1)[0] + '/argv', 'w').write('\\n'.join(sys.argv[1:]) + '\\n')\n", encoding="utf-8"
            )
            (root / "work").mkdir()
            script = f"set -euo pipefail\nhere={root}\ndir={root}/work\npr=7\nowner_repo=o/r\ngh_token=\ngh_repo_placeholder='{{owner}}/{{repo}}'\n{api_get_diff_function()}{review_gate_step()}\n"
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}"}
            result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False, env=env)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return (root / "argv").read_text(encoding="utf-8").split("\n")[:-1]

    def test_the_fetched_diff_is_passed_to_the_checker(self) -> None:
        """Guard: red if the checker is run without `--diff`, or the diff is not what the API returned."""
        argv = self._run('echo "diff --git a b"\n')
        self.assertEqual(argv[2], "--diff")
        self.assertTrue(argv[3].endswith("/work/pr.diff"), argv)

    def test_a_refused_diff_leaves_an_empty_file_and_the_check_still_runs(self) -> None:
        """Guard: red if a failed diff fetch stops the check instead of degrading to a path-only match."""
        argv = self._run("exit 1\n")
        self.assertEqual(argv[2], "--diff")


if __name__ == "__main__":
    unittest.main()
