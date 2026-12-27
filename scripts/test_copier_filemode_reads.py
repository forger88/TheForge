"""Guard test: a render under the pinned copier reads `core.fileMode` once per render, not once per file.

Standalone: python3 scripts/test_copier_filemode_reads.py

copier 9.19.1 ran `git config core.fileMode` once per rendered file; the
copier pinned in requirements-dev.in does it once per render. A pin move to
a copier that spawns per file fails here.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_subprocess import clean_git_env  # noqa: E402

FILE_COUNT = 25


def _git(*args: str, cwd: Path, env: dict[str, str]) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


class FileModeReadsPerRender(unittest.TestCase):
    def setUp(self) -> None:
        try:
            import copier  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("copier is not installed in this environment") from None
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        template = self.tmp / "template"
        template.mkdir()
        (template / "copier.yml").write_text("_subdirectory: files\n")
        files = template / "files"
        files.mkdir()
        for index in range(FILE_COUNT):
            (files / f"f{index}.txt").write_text(f"file {index}\n")
        (files / "run.sh").write_text("#!/bin/sh\n")
        (files / "run.sh").chmod(0o755)
        self.template = template
        # A counting `git` ahead of the real one on PATH: one log line per `core.fileMode` query.
        real_git = shutil.which("git")
        assert real_git is not None
        shim_dir = self.tmp / "shim"
        shim_dir.mkdir()
        self.log = self.tmp / "filemode.log"
        shim = shim_dir / "git"
        shim.write_text(
            '#!/bin/sh\ncase "$*" in *core.fileMode*) echo query >> "$FILEMODE_LOG";; esac\n' f'exec {real_git} "$@"\n'
        )
        shim.chmod(0o755)
        self.setup_env = clean_git_env()
        self.env = dict(self.setup_env)
        self.env["PATH"] = f"{shim_dir}{os.pathsep}{self.env['PATH']}"
        self.env["FILEMODE_LOG"] = str(self.log)

    def _render(self, dest: Path) -> int:
        subprocess.run(
            [sys.executable, "-m", "copier", "copy", "--defaults", "--overwrite", str(self.template), str(dest)],
            check=True,
            capture_output=True,
            text=True,
            env=self.env,
        )
        return len(self.log.read_text().splitlines()) if self.log.exists() else 0

    def _dest_repo(self, file_mode: str | None) -> Path:
        dest = Path(tempfile.mkdtemp(dir=self.tmp))
        _git("init", "-q", cwd=dest, env=self.setup_env)
        if file_mode is not None:
            _git("config", "core.fileMode", file_mode, cwd=dest, env=self.setup_env)
        return dest

    def test_one_read_per_render_whatever_the_setting(self):
        for setting in (None, "true", "false"):
            with self.subTest(core_fileMode=setting):
                self.log.unlink(missing_ok=True)
                dest = self._dest_repo(setting)
                self.assertEqual(
                    self._render(dest),
                    1,
                    f"expected exactly one core.fileMode read for {FILE_COUNT + 1} files; "
                    "this copier version reads it per file (see requirements-dev.in)",
                )

    def test_false_setting_still_syncs_the_executable_bit_into_the_index(self):
        dest = self._dest_repo("false")
        (dest / "run.sh").write_text("#!/bin/sh\n")
        (dest / "run.sh").chmod(0o644)
        _git("add", "run.sh", cwd=dest, env=self.setup_env)
        self._render(dest)
        index = _git("ls-files", "--stage", "run.sh", cwd=dest, env=self.setup_env)
        self.assertTrue(index.startswith("100755"), index)
        self.assertTrue((dest / "run.sh").stat().st_mode & stat.S_IXUSR)


if __name__ == "__main__":
    unittest.main()
