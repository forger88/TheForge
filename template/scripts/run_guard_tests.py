#!/usr/bin/env python3
"""Run `unittest discover` with git made hermetic.

Every guard-test entry (pre-commit hook, full-suite command) goes through
this runner so a test whose git call strays onto a real remote fails within
seconds instead of hanging on a credential prompt or passing only online.
Arguments are those of `unittest discover` (`-s DIR -p PATTERN`).
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import hermetic_git_env  # noqa: E402


def main(argv: list[str]) -> int:
    with tempfile.TemporaryDirectory(prefix="hermetic-git-") as config_dir:
        os.environ.update(hermetic_git_env(Path(config_dir)))
        program = unittest.main(
            module=None,
            argv=["unittest", "discover", *argv],
            exit=False,
        )
    if not program.result.wasSuccessful():
        return 1
    # unittest's own exit status for a run that found nothing (CPython 3.12+).
    return 5 if program.result.testsRun == 0 else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
