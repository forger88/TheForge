"""Guard tests for check_pins.py, run standalone: python3 scripts/test_check_pins.py"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_pins  # noqa: E402


class NoChecksConfigured(unittest.TestCase):
    """With no checks configured the script must say so and pass, never silently
    fail or silently pass with no explanation."""

    def test_empty_checks_passes_and_announces_itself(self) -> None:
        with mock.patch.object(check_pins, "CHECKS", []), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(check_pins.main(), 0)
        self.assertIn("NOT RUNNING", out.getvalue())


class UnconfiguredNotice(unittest.TestCase):
    """Before stage 0 only the shipped check is registered; the script must say the floating-version
    checks are missing rather than pass silently (`.forge/code-shape-rules.md` calls the shipped
    guards stubs that say so)."""

    def test_only_the_shipped_check_registered_prints_the_notice_and_still_runs_it(self) -> None:
        ran: list[bool] = []

        def shipped() -> list[str]:
            ran.append(True)
            return []

        with (
            mock.patch.object(check_pins, "SHIPPED_CHECKS", [shipped]),
            mock.patch.object(check_pins, "CHECKS", [shipped]),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(check_pins.main(), 0)
        self.assertIn("floating-version checks not configured", out.getvalue())
        self.assertEqual(ran, [True])

    def test_a_check_added_at_stage_0_silences_the_notice(self) -> None:
        def shipped() -> list[str]:
            return []

        with (
            mock.patch.object(check_pins, "SHIPPED_CHECKS", [shipped]),
            mock.patch.object(check_pins, "CHECKS", [shipped, lambda: []]),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(check_pins.main(), 0)
        self.assertNotIn("not configured", out.getvalue())


class Dispatch(unittest.TestCase):
    """The guard test: once stage 0 adds a real check to CHECKS, main() must
    actually run it and fail the commit on what it reports -- dropping the
    aggregation, the exit-code mapping, or the stderr print must go red here."""

    def test_a_passing_check_with_no_findings_passes(self) -> None:
        with mock.patch.object(check_pins, "CHECKS", [lambda: []]):
            self.assertEqual(check_pins.main(), 0)

    def test_a_single_failing_check_fails_and_prints_its_lines(self) -> None:
        with (
            mock.patch.object(check_pins, "CHECKS", [lambda: ["requirements.txt: foo==1.2.* is not pinned"]]),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(check_pins.main(), 1)
        self.assertIn("foo==1.2.* is not pinned", err.getvalue())

    def test_findings_from_every_check_are_aggregated(self) -> None:
        checks = [lambda: ["a: unpinned"], lambda: [], lambda: ["b: unpinned"]]
        with (
            mock.patch.object(check_pins, "CHECKS", checks),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(check_pins.main(), 1)
        output = err.getvalue()
        self.assertIn("a: unpinned", output)
        self.assertIn("b: unpinned", output)

    def test_all_checks_passing_passes(self) -> None:
        with mock.patch.object(check_pins, "CHECKS", [lambda: [], lambda: []]):
            self.assertEqual(check_pins.main(), 0)


class PipeToInterpreter(unittest.TestCase):
    """A download piped into an interpreter in a Dockerfile RUN or a workflow run: step fails."""

    def _findings(self, name: str, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            return check_pins.check_no_pipe_to_interpreter_installs(Path(tmp))

    def test_every_pipe_shape_fails_in_a_dockerfile(self) -> None:
        for command in (
            "curl -sSL https://example.invalid/install.sh | sh",
            "curl -sSL https://example.invalid/install.sh | bash -s -- --yes",
            "wget -qO- https://example.invalid/install.sh | zsh",
            "wget -qO- https://example.invalid/setup.py | python3 -",
            "curl -fsSL https://example.invalid/setup.py | sudo -H python3.11 -",
            "curl -sSL https://example.invalid/install.sh | /bin/sh",
            "curl -sSL https://example.invalid/install.sh | env TOOL_DIR=/opt/tool sh",
            "curl -sSL https://example.invalid/install.sh | sudo -u root bash",
            "curl -sSL https://example.invalid/install.sh | tee /tmp/x | dash",
        ):
            with self.subTest(command=command):
                self.assertEqual(len(self._findings("Dockerfile", f"FROM scratch\nRUN {command}\n")), 1)

    def test_a_pipe_in_a_workflow_run_step_fails(self) -> None:
        text = "jobs:\n  build:\n    steps:\n      - run: curl -sSL https://example.invalid/i.sh | bash\n"
        findings = self._findings(".github/workflows/ci.yml", text)
        self.assertEqual(len(findings), 1)
        self.assertIn(".github/workflows/ci.yml:4", findings[0])

    def test_a_continued_run_is_one_command(self) -> None:
        text = "FROM scratch\nRUN curl -sSL https://example.invalid/i.sh \\\n    | sh\n"
        findings = self._findings("Dockerfile", text)
        self.assertEqual(len(findings), 1)
        self.assertIn("Dockerfile:2", findings[0])

    def test_pinned_installs_plain_downloads_and_comments_pass(self) -> None:
        text = (
            "FROM scratch\n"
            "RUN pip install pkg==1.2.3 && apt-get install -y pkg=1.2.3-1\n"
            "RUN curl -sSL -o /tmp/tool.tgz https://example.invalid/tool.tgz\n"
            "RUN curl -sSL https://example.invalid/x | sha256sum\n"
            "RUN curl -fsSL https://example.invalid/x || sh fallback.sh\n"
            "RUN curl -fsSL https://example.invalid/x | sh-wrapper\n"
            "RUN curl -fsSL https://example.invalid/x | python3 -c 'import sys; print(len(sys.stdin.read()))'\n"
            "# RUN curl -sSL https://example.invalid/i.sh | sh\n"
        )
        self.assertEqual(self._findings("Dockerfile", text), [])

    def test_vendored_and_vcs_directories_are_not_scanned(self) -> None:
        for directory in ("node_modules/pkg", ".venv/lib", ".git/hooks", ".claude/worktrees/x"):
            with self.subTest(directory=directory):
                self.assertEqual(self._findings(f"{directory}/Dockerfile", "RUN curl https://example.invalid/i.sh | sh\n"), [])

    def test_only_yaml_files_under_the_workflows_directory_are_scanned(self) -> None:
        line = "curl https://example.invalid/i.sh | sh\n"
        self.assertEqual(self._findings(".github/workflows/notes.md", line), [])
        self.assertEqual(len(self._findings(".github/workflows/ci.yaml", line)), 1)

    def test_a_dockerfile_with_a_suffix_is_scanned_like_a_dockerfile(self) -> None:
        line = "RUN curl https://example.invalid/i.sh | sh\n"
        for name in ("Dockerfile", "Dockerfile.prod", "Dockerfile-build", "docker/Dockerfile.dev"):
            with self.subTest(name=name):
                self.assertEqual(len(self._findings(name, line)), 1)

    def test_files_that_are_not_dockerfiles_or_workflows_are_ignored(self) -> None:
        self.assertEqual(self._findings("README.md", "curl https://example.invalid/i.sh | sh\n"), [])

    def test_the_check_ships_in_checks_and_main_fails_on_it(self) -> None:
        self.assertIn(check_pins.check_no_pipe_to_interpreter_installs, check_pins.CHECKS)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Dockerfile").write_text("RUN curl https://example.invalid/i.sh | sh\n", encoding="utf-8")
            with (
                mock.patch.object(check_pins, "CHECKS", [lambda: check_pins.check_no_pipe_to_interpreter_installs(Path(tmp))]),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(check_pins.main(), 1)


if __name__ == "__main__":
    unittest.main()
