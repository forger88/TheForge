"""Guard: a pre-commit hook makes no network call.

A hook that fetches from a remote hangs or fails on a machine with no network or
credentials, and passes only where one is configured. A hook compares against the
`origin/main` ref already in the clone instead. A script a hook runs may reach the
network only in a subcommand the hook never invokes (OFFLINE_SUBCOMMAND).
"""

from __future__ import annotations

import ast
import re
import shlex
import unittest
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent

# Script path -> (the one subcommand its hook passes, the function that subcommand runs); everything
# else in the script may use the network, but nothing that function reaches may.
OFFLINE_SUBCOMMAND = {"scripts/check_forge_overrides_log.py": ("check", "check")}

NETWORK_GIT = {"fetch", "clone", "ls-remote", "pull"}
NETWORK_CALLS = {"resolve_sync_target", "urlopen"}
NETWORK_HTTP_CLASSES = {"HTTPConnection", "HTTPSConnection"}
# A call on one of these client modules (`requests.get`, `httpx.post`) is a network call; a bare `.get` is a dict lookup.
NETWORK_HTTP_MODULES = {"requests", "httpx", "urllib3"}
# Only a word in command position counts: the start of a line, or after `;`, `&`, `|`, `(`, `$(` or `!`,
# optionally behind a keyword or wrapper (`then`, `timeout 5`, `command`) and `VAR=value` prefixes, so prose inside an `echo` message is not a hit.
_CMD = (
    r"(?:^|[;&|(!]|\$\()\s*(?:(?:then|do|else|elif|if|while|until|time|command|exec|env|nohup|sudo|timeout(?:\s+(?:-\S+|\d\S*))+)\s+)*"
    r"(?:\w+=\S+\s+)*(?:(?:(?:ba)?sh\s+-c|eval)\s+[\"']?)?"
)
SHELL_NETWORK = re.compile(
    _CMD + r"(?:git\s+(?:-\S+\s+(?:\S+\s+)?)*(?:fetch|clone|ls-remote|pull)\b|gh\s+api\b|curl\b|wget\b)"
)


def python_network_calls(source: str) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
            words = [e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            # Any constant after the program name counts, so `["git", "-C", d, "fetch"]` is caught too.
            if words[:1] == ["git"] and NETWORK_GIT & set(words[1:]):
                found.append(f"line {node.lineno}: git {sorted(NETWORK_GIT & set(words))[0]}")
            if words[:1] == ["gh"] and "api" in words[1:]:
                found.append(f"line {node.lineno}: gh api")
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if name in NETWORK_CALLS or name in NETWORK_HTTP_CLASSES:
                found.append(f"line {node.lineno}: call to {name}")
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in NETWORK_HTTP_MODULES:
                found.append(f"line {node.lineno}: call to {func.value.id}.{name}")
            if name in {"run", "call", "check_call", "check_output", "Popen", "system"} and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str) and shell_network_calls(first.value):
                    found.append(f"line {node.lineno}: shell string {first.value!r}")
    return found


def shell_network_calls(source: str) -> list[str]:
    found = []
    for number, line in enumerate(source.splitlines(), 1):
        code = line.split("#", 1)[0]
        # A `#` inside a quoted string or `${#var}` is rare in these hooks; a false positive here is a skip, not a miss.
        if SHELL_NETWORK.search(code):
            found.append(f"line {number}: {code.strip()}")
    return found


def hook_entries(config_text: str) -> list[str]:
    """Every `repo: local` hook entry; a Jinja-templated config is read by pattern, not YAML."""
    try:
        config = yaml.safe_load(config_text)
        return [h["entry"] for r in config["repos"] if r.get("repo") == "local" for h in r["hooks"]]
    except yaml.YAMLError:
        local = config_text.split("repo: local", 1)[-1]
        return re.findall(r"^\s+entry:\s*(.+)$", local, re.MULTILINE)


def script_of(entry: str, prefix: str) -> tuple[str, list[str]] | None:
    """The repo-relative script an entry runs and the arguments it passes, or None for an inline command."""
    try:
        words = shlex.split(entry)
    except ValueError:
        return None
    if words and words[0] in {"python3", "python", "bash", "sh"}:
        words = words[1:]
    if not words or not re.search(r"\.(py|sh)$", words[0]):
        return None
    return (words[0] if words[0].startswith("template/") else prefix + words[0], words[1:])


def inline_entry_network_calls(entries: list[str], prefix: str) -> list[str]:
    """The entries that run an inline command (no script file) and make a network call."""
    return [e for e in entries if script_of(e, prefix) is None and shell_network_calls(e)]


def reachable_network_calls(source: str, entry: str, directory: Path | None = None) -> list[str]:
    """Network calls in `entry` or any module-level function it reaches by name, including one imported
    from a sibling module in `directory`."""
    tree = ast.parse(source)
    sources = {n.name: source for n in tree.body if isinstance(n, ast.FunctionDef)}
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    for imp in (n for n in tree.body if isinstance(n, ast.ImportFrom) and n.module and directory is not None):
        sibling = directory / f"{imp.module}.py"
        if sibling.exists():
            text = sibling.read_text(encoding="utf-8")
            for fn in (n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef)):
                for alias in imp.names:
                    if alias.name == fn.name:
                        functions[alias.asname or fn.name], sources[alias.asname or fn.name] = fn, text
    seen: set[str] = set()
    pending = [entry]
    found: list[str] = []
    while pending:
        name = pending.pop()
        if name in seen or name not in functions:
            continue
        seen.add(name)
        segment = ast.get_source_segment(sources[name], functions[name]) or ""
        found += [f"{name}: {call}" for call in python_network_calls(segment)]
        pending += [n.id for n in ast.walk(functions[name]) if isinstance(n, ast.Name) and n.id in functions]
        pending += [n.func.id for n in ast.walk(functions[name]) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    return found


class ScannerSeesNetworkCalls(unittest.TestCase):
    """The scan must go red on each shape it exists to catch."""

    def test_python_shapes(self) -> None:
        for source in (
            'run_git(["git", "fetch", "origin"], 5)',
            'subprocess.run(("git", "ls-remote", url))',
            'subprocess.run(["gh", "api", "x"])',
            'run_git(["git", "-C", d, "fetch", "origin"], 5)',
            'run_git(["git", "-c", "k=v", "ls-remote", u], 5)',
            'subprocess.run(["gh", "-R", x, "api", y])',
            "resolve_sync_target(url, 5, run_git)",
            "urllib.request.urlopen(url)",
            "http.client.HTTPSConnection(host)",
        ):
            with self.subTest(source=source):
                self.assertTrue(python_network_calls(source))

    def test_each_python_rule_is_red_with_only_that_rule_removed(self) -> None:
        # One source per rule, so deleting a single entry from NETWORK_GIT, NETWORK_CALLS or
        # NETWORK_HTTP_CLASSES fails exactly its case.
        for source, rule in (
            ('subprocess.run(["git", "fetch"])', "fetch"),
            ('subprocess.run(["git", "clone", u])', "clone"),
            ('subprocess.run(["git", "ls-remote", u])', "ls-remote"),
            ('subprocess.run(["git", "pull"])', "pull"),
            ("resolve_sync_target(u, 5, run)", "resolve_sync_target"),
            ("urlopen(u)", "urlopen"),
            ("HTTPConnection(host)", "HTTPConnection"),
            ("HTTPSConnection(host)", "HTTPSConnection"),
            ('subprocess.run(["gh", "api", x])', "gh api"),
        ):
            with self.subTest(rule=rule):
                self.assertTrue(python_network_calls(source), f"nothing flags {rule}")

    def test_a_network_call_reachable_from_the_offline_entry_is_found(self) -> None:
        source = (
            "def helper(u):\n    return run_git(['git', 'ls-remote', u], 5)\n"
            "def check(u):\n    return helper(u)\n"
            "def build(u):\n    return 1\n"
        )
        self.assertTrue(reachable_network_calls(source, "check"))
        self.assertEqual(reachable_network_calls(source, "build"), [])

    def test_a_function_passed_by_name_is_followed(self) -> None:
        source = (
            "def hit(u):\n    return run_git(['git', 'fetch', u], 5)\n"
            "def check(u):\n    return apply(hit, u)\n"
        )
        self.assertTrue(reachable_network_calls(source, "check"))

    def test_a_shell_string_and_an_http_client_call_are_found(self) -> None:
        for source in (
            'subprocess.run("git fetch origin", shell=True)',
            'os.system("curl -s u")',
            'subprocess.call("git pull", shell=True)',
            'subprocess.check_call("git clone u", shell=True)',
            'subprocess.check_output("wget u", shell=True)',
            'subprocess.Popen("curl u", shell=True)',
            "requests.get(url)",
            "httpx.post(url)",
            "urllib3.request('GET', url)",
        ):
            with self.subTest(source=source):
                self.assertTrue(python_network_calls(source))
        self.assertEqual(python_network_calls('subprocess.run(args=["ls"])'), [])
        self.assertEqual(python_network_calls('d.get("k")\nsubprocess.run("git show x", shell=True)'), [])

    def test_a_network_call_in_an_imported_sibling_module_is_found(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "helpers.py").write_text("def pull_it(u):\n    return run(['git', 'fetch', u])\n")
            source = "from helpers import pull_it\ndef check(u):\n    return pull_it(u)\n"
            self.assertTrue(reachable_network_calls(source, "check", Path(tmp)))
            aliased = "from helpers import pull_it as go\ndef check(u):\n    return go(u)\n"
            self.assertTrue(reachable_network_calls(aliased, "check", Path(tmp)))
            self.assertEqual(reachable_network_calls(source, "check"), [])

    def test_python_local_git_is_not_flagged(self) -> None:
        self.assertEqual(python_network_calls('run_git(["git", "show", "origin/main:x"], 5)'), [])

    def test_shell_shapes(self) -> None:
        for source in (
            "git fetch origin main", "git -c a=b fetch origin", "gh api repos/x", "curl -s url", "git ls-remote origin",
            'out="$(gh api x)"', "if ! git fetch -q origin; then", "x | curl -s u",
        ):
            with self.subTest(source=source):
                self.assertTrue(shell_network_calls(source))

    def test_each_shell_verb_is_red_with_only_that_verb_removed(self) -> None:
        for verb in ("git fetch o", "git clone u", "git ls-remote o", "git pull", "gh api x", "curl u", "wget u"):
            with self.subTest(verb=verb):
                self.assertTrue(shell_network_calls(verb), f"nothing flags {verb}")

    def test_each_command_position_shape_is_red_with_only_that_shape_removed(self) -> None:
        for source, shape in (
            ("true; git fetch o", "after ;"),
            ("true & git fetch o", "after &"),
            ("true | git fetch o", "after |"),
            ("(git fetch o)", "after ("),
            ("x=$(git fetch o)", "after $("),
            ("! git fetch o", "after !"),
            ("A=1 git fetch o", "after one VAR=value prefix"),
            ("A=1 B=2 git fetch o", "after two VAR=value prefixes"),
            ("GIT_TERMINAL_PROMPT=never git fetch o", "after a multi-character VAR=value prefix"),
            ("git fetch o", "at the start of a line"),
        ):
            with self.subTest(shape=shape):
                self.assertTrue(shell_network_calls(source), f"nothing flags a call {shape}")

    def test_a_trailing_comment_is_cut_before_the_scan(self) -> None:
        self.assertEqual(shell_network_calls("true  # ; git fetch origin"), [])
        self.assertEqual(shell_network_calls("  # ; git fetch origin"), [])
        self.assertTrue(shell_network_calls("git fetch o  # why"))

    def test_a_keyword_or_wrapper_before_the_command_does_not_hide_it(self) -> None:
        for source, shape in (
            ("if x; then git fetch o", "then"),
            ("for r in a; do git fetch $r", "do"),
            ("else git pull", "else"),
            ("elif git fetch o; then", "elif"),
            ("if git fetch o; then", "if"),
            ("while git fetch o; do", "while"),
            ("until git fetch o; do", "until"),
            ("time git fetch o", "time"),
            ("env git fetch o", "env"),
            ("nohup git fetch o", "nohup"),
            ("timeout 5 git fetch o", "timeout"),
            ("timeout -k 1 5 git fetch o", "timeout with a flag"),
            ("command git ls-remote o", "command"),
            ("exec curl u", "exec"),
            ("sudo wget u", "sudo"),
            ("then timeout 5 git fetch o", "a keyword stacked before a wrapper"),
            ("sudo timeout 5 wget u", "two wrappers stacked"),
            ("timeout 5s git fetch o", "a timeout duration with a unit"),
            ("timeout 1m curl u", "a timeout duration in minutes"),
            ('bash -c "gh api repos/x"', "bash -c"),
            ("sh -c 'git fetch o'", "sh -c"),
            ('eval "curl u"', "eval"),
            ("eval curl u", "an unquoted eval"),
            ("timeout --foreground 5 git fetch o", "a long timeout flag"),
        ):
            with self.subTest(shape=shape):
                self.assertTrue(shell_network_calls(source), f"nothing flags {shape}")

    def test_shell_comments_and_local_git_are_not_flagged(self) -> None:
        self.assertEqual(shell_network_calls("# git fetch origin\ngit show origin/main:x"), [])
        self.assertEqual(shell_network_calls('echo "a plain git clone, a downloaded copy"'), [])


class EntryParsing(unittest.TestCase):
    """`script_of` decides which hook scripts the scan reads; a wrong answer skips them silently."""

    def test_each_interpreter_prefix_is_stripped(self) -> None:
        for interpreter in ("python3", "python", "bash", "sh"):
            with self.subTest(interpreter=interpreter):
                self.assertEqual(script_of(f"{interpreter} scripts/x.py a b", ""), ("scripts/x.py", ["a", "b"]))

    def test_a_bare_script_path_and_an_inline_command(self) -> None:
        self.assertEqual(script_of("scripts/x.sh", ""), ("scripts/x.sh", []))
        self.assertIsNone(script_of("git diff --check", ""))
        self.assertIsNone(script_of("python3 -c 'print(1)'", ""))

    def test_the_template_prefix_is_added_once(self) -> None:
        self.assertEqual(script_of("python3 scripts/x.py", "template/"), ("template/scripts/x.py", []))
        self.assertEqual(script_of("python3 template/scripts/x.py", "template/"), ("template/scripts/x.py", []))

    def test_entries_are_read_from_yaml_and_from_a_templated_config(self) -> None:
        plain = "repos:\n- repo: local\n  hooks:\n  - id: a\n    entry: python3 scripts/a.py\n  - id: b\n    entry: bash scripts/b.sh\n"
        templated = "{% if x %}\nrepos:\n- repo: https://example.invalid/x\n  hooks:\n  - id: z\n    entry: python3 scripts/z.py\n- repo: local\n  hooks:\n  - id: a\n    entry: python3 scripts/a.py\n  - id: b\n    entry: bash scripts/b.sh\n"
        self.assertEqual(hook_entries(plain), ["python3 scripts/a.py", "bash scripts/b.sh"])
        self.assertEqual(hook_entries(templated), ["python3 scripts/a.py", "bash scripts/b.sh"])

    def test_an_inline_entry_with_a_network_call_is_reported(self) -> None:
        entries = ["python3 scripts/a.py", "git fetch origin main", "true", "bash -c 'curl u'", "git fetch 'unclosed"]
        self.assertEqual(
            inline_entry_network_calls(entries, ""), ["git fetch origin main", "bash -c 'curl u'", "git fetch 'unclosed"]
        )

    def test_a_non_local_repo_contributes_no_entry(self) -> None:
        text = "repos:\n- repo: https://example.invalid/x\n  hooks:\n  - id: a\n    entry: python3 scripts/a.py\n"
        self.assertEqual(hook_entries(text), [])


class HooksMakeNoNetworkCall(unittest.TestCase):
    CONFIGS = (
        (REPO_ROOT / ".pre-commit-config.yaml", ""),
        (REPO_ROOT / "template" / ".pre-commit-config.yaml.jinja", "template/"),
    )

    def test_no_local_hook_script_calls_the_network(self) -> None:
        contributed: dict[str, set[str]] = {}
        for config, prefix in self.CONFIGS:
            if not config.exists():
                continue
            entries = hook_entries(config.read_text(encoding="utf-8"))
            with self.subTest(config=config.name, check="inline entries"):
                self.assertEqual(inline_entry_network_calls(entries, prefix), [], "an inline hook entry makes a network call")
            for entry in entries:
                resolved = script_of(entry, prefix)
                if resolved is None:
                    continue
                script, args = resolved
                path = REPO_ROOT / script
                if not path.exists():
                    continue
                with self.subTest(config=config.name, script=script):
                    contributed.setdefault(config.name, set()).add(path.suffix)
                    allowed = OFFLINE_SUBCOMMAND.get(script.removeprefix("template/"))
                    if allowed is not None:
                        subcommand, function = allowed
                        self.assertEqual(args[:1], [subcommand], f"{entry}: hook must pass only the `{subcommand}` subcommand")
                        self.assertEqual(reachable_network_calls(path.read_text(encoding="utf-8"), function, path.parent), [])
                        continue
                    source = path.read_text(encoding="utf-8")
                    calls = python_network_calls(source) if path.suffix == ".py" else shell_network_calls(source)
                    self.assertEqual(calls, [], f"{script} makes a network call a hook runs: {calls}")
        # Each config must hand the scan every script kind it runs: a parsing change that drops one whole
        # kind (every `python3 ...` entry, say) leaves the other kind to pass alone. The root config runs
        # shell hooks too, so it is where a dropped `.sh` kind shows; the template config runs only Python.
        expected = {".pre-commit-config.yaml": {".py", ".sh"}, ".pre-commit-config.yaml.jinja": {".py"}}
        for config, prefix in self.CONFIGS:
            if config.exists():
                self.assertEqual(
                    contributed.get(config.name), expected[config.name], f"{config.name}: scanned script kinds drifted"
                )


if __name__ == "__main__":
    unittest.main()
