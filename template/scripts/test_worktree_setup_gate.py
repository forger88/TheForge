"""Guard tests for `.claude/hooks/worktree_setup_gate.py`, run standalone:
python3 scripts/test_worktree_setup_gate.py
"""

from __future__ import annotations

import ast
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
HOOKS = HERE.parent / ".claude" / "hooks"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HOOKS))
import worktree_setup_gate as gate  # noqa: E402
from _git_subprocess import clean_git_env  # noqa: E402

COMMAND = "python3 -I scripts/worktree_setup.py feature-x"


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=clean_git_env()
    ).stdout.strip()


def _make_clone(tmp: Path, name: str = "primary") -> Path:
    """A clone whose `origin/main` holds the real closure files, checked out on main."""
    origin = tmp / "origin.git"
    if not origin.exists():
        origin.mkdir()
        _git("init", "--bare", "-q", "-b", "main", cwd=origin)
        seed = tmp / "seed"
        _git("clone", "-q", str(origin), str(seed), cwd=tmp)
        _git("config", "user.email", "t@example.com", cwd=seed)
        _git("config", "user.name", "T", cwd=seed)
        (seed / "scripts").mkdir()
        for rel in gate.CLOSURE:
            (seed / rel).write_text((HERE / Path(rel).name).read_text(encoding="utf-8"), encoding="utf-8")
        _git("add", "-A", cwd=seed)
        _git("commit", "-q", "-m", "seed", cwd=seed)
        _git("push", "-q", "origin", "main", cwd=seed)
    clone = tmp / name
    _git("clone", "-q", str(origin), str(clone), cwd=tmp)
    return clone


def _decide(clone: Path, command: str = COMMAND, *, cwd: Path | None = None, project: Path | None = None):
    event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd or clone)}
    return gate.decide(event, str(project or clone))


class AllowsOnlyReviewedCopy(unittest.TestCase):
    def test_a_matching_closure_is_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            self.assertEqual(_decide(clone)[0], "allow")

    def test_an_edit_to_either_closure_file_asks_naming_it(self) -> None:
        for rel in gate.CLOSURE:
            for commit in (False, True):
                with self.subTest(file=rel, committed=commit), tempfile.TemporaryDirectory() as tmp:
                    clone = _make_clone(Path(tmp))
                    with (clone / rel).open("a", encoding="utf-8") as handle:
                        handle.write("# edit\n")
                    if commit:
                        _git("-c", "user.email=t@example.com", "-c", "user.name=T", "commit", "-qam", "edit", cwd=clone)
                    verdict, reason = _decide(clone)
                    self.assertEqual(verdict, "ask")
                    self.assertIn(rel, reason)


class ClosureCoversLocalImports(unittest.TestCase):
    def test_closure_equals_the_local_modules_the_script_imports(self) -> None:
        def local_imports(path: Path) -> set[str]:
            found = set()
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                    [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
                )
                found |= {f"scripts/{n.split('.')[0]}.py" for n in names if (HERE / f"{n.split('.')[0]}.py").exists()}
            return found

        reached, pending = set(), {"scripts/worktree_setup.py"}
        while pending:
            rel = pending.pop()
            reached.add(rel)
            pending |= local_imports(HERE / Path(rel).name) - reached
        self.assertEqual(reached, set(gate.CLOSURE))


class RefusesShadowing(unittest.TestCase):
    def _asks(self, setup) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            setup(clone)
            self.assertEqual(_decide(clone)[0], "ask")

    def test_a_symlinked_closure_file(self) -> None:
        def setup(clone: Path) -> None:
            target = clone / "elsewhere.py"
            target.write_text((clone / "scripts/_git_subprocess.py").read_text(encoding="utf-8"), encoding="utf-8")
            (clone / "scripts/_git_subprocess.py").unlink()
            (clone / "scripts/_git_subprocess.py").symlink_to(target)

        self._asks(setup)

    def test_a_symlinked_scripts_directory(self) -> None:
        def setup(clone: Path) -> None:
            (clone / "real").mkdir()
            for entry in (clone / "scripts").iterdir():
                entry.rename(clone / "real" / entry.name)
            (clone / "scripts").rmdir()
            (clone / "scripts").symlink_to(clone / "real")

        self._asks(setup)

    def test_a_planted_package_directory_or_extension_or_bytecode(self) -> None:
        for planted in ("_git_subprocess/__init__.py", "_git_subprocess.cpython-313-x86_64-linux-gnu.so", "_git_subprocess.pyc"):
            with self.subTest(planted=planted):
                def setup(clone: Path, planted: str = planted) -> None:
                    path = clone / "scripts" / planted
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("", encoding="utf-8")

                self._asks(setup)


class CompoundCommandNotApproved(unittest.TestCase):
    def test_nothing_but_a_simple_command_is_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            for suffix in (" && x", "; x", " $(x)", " `x`", "\nx", " | x", " > f", " 'x'", " $X", " *", " x  y", " ", " (x)", " {x}"):
                with self.subTest(suffix=suffix):
                    verdict = _decide(clone, COMMAND + suffix)
                    self.assertTrue(verdict is None or verdict[0] != "allow")

    def test_other_commands_are_not_handled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            for command in ("python3 scripts/worktree_setup.py b", "python3 -I scripts/other.py b", "ls"):
                with self.subTest(command=command):
                    self.assertIsNone(_decide(clone, command))
            self.assertIsNone(gate.decide({"tool_name": "Edit", "tool_input": {"command": COMMAND}, "cwd": str(clone)}, str(clone)))


class OtherCloneOrSubdirAsks(unittest.TestCase):
    def test_a_subdirectory_asks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            self.assertEqual(_decide(clone, cwd=clone / "scripts")[0], "ask")

    def test_a_subdirectory_holding_matching_copies_still_asks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            nested = clone / "sub" / "scripts"
            nested.mkdir(parents=True)
            for rel in gate.CLOSURE:
                (nested / Path(rel).name).write_text((clone / rel).read_text(encoding="utf-8"), encoding="utf-8")
            self.assertEqual(_decide(clone, cwd=clone / "sub")[0], "ask")

    def test_a_different_clone_asks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = _make_clone(Path(tmp), "first")
            second = _make_clone(Path(tmp), "second")
            self.assertEqual(_decide(second, project=first)[0], "ask")

    def test_a_worktree_of_the_same_clone_is_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            tree = Path(tmp) / "tree"
            _git("worktree", "add", "-q", "-b", "other", str(tree), "origin/main", cwd=clone)
            self.assertEqual(_decide(clone, cwd=tree, project=clone)[0], "allow")


class ShadowedOriginMainIsNotTrusted(unittest.TestCase):
    """An edited closure file committed locally, with a name or replacement making `origin/main`
    resolve to that commit; the gate must still compare against the real remote-tracking ref."""

    def _edited_and_committed(self, tmp: str) -> Path:
        clone = _make_clone(Path(tmp))
        with (clone / gate.CLOSURE[0]).open("a", encoding="utf-8") as handle:
            handle.write("# edit\n")
        _git("-c", "user.email=t@example.com", "-c", "user.name=T", "commit", "-qam", "edit", cwd=clone)
        return clone

    def test_a_local_branch_named_origin_main_asks(self) -> None:
        """Red with the comparison read through the short name `origin/main`."""
        with tempfile.TemporaryDirectory() as tmp:
            clone = self._edited_and_committed(tmp)
            _git("branch", "origin/main", "HEAD", cwd=clone)
            self.assertEqual(_decide(clone)[0], "ask")

    def test_a_tag_named_origin_main_asks(self) -> None:
        """Red with the comparison read through the short name `origin/main`."""
        with tempfile.TemporaryDirectory() as tmp:
            clone = self._edited_and_committed(tmp)
            _git("tag", "origin/main", "HEAD", cwd=clone)
            self.assertEqual(_decide(clone)[0], "ask")

    def test_a_replace_ref_for_the_remote_commit_asks(self) -> None:
        """Red with `--no-replace-objects` removed from the git call."""
        with tempfile.TemporaryDirectory() as tmp:
            clone = self._edited_and_committed(tmp)
            _git("replace", _git("rev-parse", "refs/remotes/origin/main", cwd=clone), "HEAD", cwd=clone)
            self.assertEqual(_decide(clone)[0], "ask")


class GateGitCallsAreIsolated(unittest.TestCase):
    """Two inputs git would otherwise read from outside the reviewed files."""

    def test_git_environment_variables_do_not_redirect_the_remote_read(self) -> None:
        """Red with the `GIT_*` variables left in the environment of the gate's git calls."""
        with tempfile.TemporaryDirectory() as tmp:
            victim_root, decoy_root = Path(tmp) / "victim", Path(tmp) / "decoy"
            victim_root.mkdir()
            decoy_root.mkdir()
            clone = _make_clone(victim_root)
            decoy = _make_clone(decoy_root)
            with (decoy / gate.CLOSURE[0]).open("a", encoding="utf-8") as handle:
                handle.write("# edit\n")
            _git("-c", "user.email=t@example.com", "-c", "user.name=T", "commit", "-qam", "edit", cwd=decoy)
            _git("update-ref", gate.REMOTE_MAIN, "HEAD", cwd=decoy)
            (clone / gate.CLOSURE[0]).write_text((decoy / gate.CLOSURE[0]).read_text(encoding="utf-8"), encoding="utf-8")
            hijack = {"GIT_DIR": str(decoy / ".git"), "GIT_WORK_TREE": str(clone)}
            with mock.patch.dict(os.environ, hijack):
                self.assertEqual(_decide(clone)[0], "ask")

    def test_no_git_variable_reaches_the_gates_git_calls(self) -> None:
        """Red with any `GIT_*` variable left in the environment of the gate's git calls."""
        seen: list[dict[str, str]] = []
        real_run = subprocess.run

        def spy(*args, **kwargs):
            seen.append(dict(kwargs["env"]))
            return real_run(*args, **kwargs)

        planted = {name: "x" for name in ("GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_CONFIG_COUNT", "GIT_NO_REPLACE_OBJECTS")}
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            with mock.patch.dict(os.environ, planted), mock.patch.object(gate.subprocess, "run", spy):
                _decide(clone)
        self.assertTrue(seen)
        self.assertEqual([sorted(k for k in env if k.startswith("GIT_")) for env in seen], [[]] * len(seen))

    def test_a_crlf_copy_under_a_text_attribute_does_not_match_the_lf_original(self) -> None:
        """Red with `--no-filters` removed from `hash-object`: the attribute would normalise the copy."""
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            target = clone / gate.CLOSURE[0]
            target.write_bytes(target.read_bytes().replace(b"\n", b"\r\n"))
            (clone / ".gitattributes").write_text("* text\n", encoding="utf-8")
            self.assertEqual(_decide(clone)[0], "ask")


class FailsClosed(unittest.TestCase):
    def test_a_missing_origin_main_asks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            _git("update-ref", "-d", "refs/remotes/origin/main", cwd=clone)
            self.assertEqual(_decide(clone)[0], "ask")

    def test_a_missing_git_asks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            original = gate.subprocess.run

            def broken(*_args, **_kwargs):
                raise FileNotFoundError("git")

            gate.subprocess.run = broken
            try:
                self.assertEqual(_decide(clone)[0], "ask")
            finally:
                gate.subprocess.run = original

    def test_a_failing_git_with_no_output_asks_rather_than_comparing_two_empty_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            original = gate.subprocess.run
            calls = []

            def failing(args, **kwargs):
                calls.append(args)
                if "hash-object" in args or "rev-parse" in args and any(a.startswith("refs/remotes/origin/main:") for a in args):
                    return subprocess.CompletedProcess(args, 1, "", "")
                return original(args, **kwargs)

            gate.subprocess.run = failing
            try:
                self.assertEqual(_decide(clone)[0], "ask")
            finally:
                gate.subprocess.run = original
            self.assertTrue(calls)

    def test_a_git_timeout_asks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = _make_clone(Path(tmp))
            original = gate.subprocess.run

            def slow(args, **kwargs):
                raise subprocess.TimeoutExpired(args, 5)

            gate.subprocess.run = slow
            try:
                self.assertEqual(_decide(clone)[0], "ask")
            finally:
                gate.subprocess.run = original

    def test_no_project_dir_or_cwd_asks(self) -> None:
        self.assertEqual(gate.decide({"tool_name": "Bash", "tool_input": {"command": COMMAND}}, None)[0], "ask")

    def test_the_hook_process_prints_nothing_for_an_unhandled_command_and_asks_on_garbage_input(self) -> None:
        run = lambda text: subprocess.run(  # noqa: E731
            [sys.executable, "-I", str(HOOKS / "worktree_setup_gate.py")], input=text, capture_output=True, text=True, timeout=30
        )
        self.assertEqual(run(json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}})).stdout, "")
        self.assertIn('"ask"', run("not json").stdout)

    def test_the_hook_output_carries_the_exact_keys_the_harness_reads(self) -> None:
        """Red with `hookEventName`, `permissionDecision` or `permissionDecisionReason` renamed: the harness would ignore every decision."""
        for text, verdict in (("not json", "ask"),):
            out = subprocess.run(
                [sys.executable, "-I", str(HOOKS / "worktree_setup_gate.py")], input=text, capture_output=True, text=True, timeout=30
            ).stdout
            body = json.loads(out)
            self.assertEqual(list(body), ["hookSpecificOutput"])
            decision = body["hookSpecificOutput"]
            self.assertEqual(set(decision), {"hookEventName", "permissionDecision", "permissionDecisionReason"})
            self.assertEqual(decision["hookEventName"], "PreToolUse")
            self.assertEqual(decision["permissionDecision"], verdict)
            self.assertTrue(decision["permissionDecisionReason"])

    def test_main_prints_an_allow_decision_with_the_same_keys(self) -> None:
        """Red with the keys renamed on the allow path too."""
        buffer = io.StringIO()
        with mock.patch.object(gate, "decide", return_value=("allow", "ok")), mock.patch.object(
            sys, "stdin", io.StringIO("{}")
        ), mock.patch.object(sys, "stdout", buffer):
            self.assertEqual(gate.main(), 0)
        self.assertEqual(
            json.loads(buffer.getvalue()),
            {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow", "permissionDecisionReason": "ok"}},
        )


class SettingsWiring(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = json.loads((HOOKS.parent / "settings.json").read_text(encoding="utf-8"))

    def test_no_static_allow_entry_for_the_script(self) -> None:
        self.assertFalse([e for e in self.settings["permissions"]["allow"] if "worktree_setup" in e])

    def test_the_gate_is_a_bounded_pretooluse_hook_run_isolated(self) -> None:
        entries = [h for m in self.settings["hooks"]["PreToolUse"] if m["matcher"] == "Bash" for h in m["hooks"]]
        gated = [h for h in entries if "worktree_setup_gate.py" in h["command"]]
        self.assertEqual(len(gated), 1)
        self.assertTrue(gated[0]["command"].startswith("python3 -I "))
        self.assertLessEqual(gated[0]["timeout"], 10)

    def test_the_gate_makes_no_network_call(self) -> None:
        from test_hooks_make_no_network_call import python_network_calls

        source = (HOOKS / "worktree_setup_gate.py").read_text(encoding="utf-8")
        self.assertEqual(python_network_calls(source), [])


if __name__ == "__main__":
    unittest.main()
