"""What an agent's coding pass is told, and held to, about the project's own tests (#639, #1125).

Two halves over one reading of the manifest's `validate:`:

- `how_to_test` is what the brief says: the project's own test command, focused tests otherwise,
  and one test command at a time. Any language: the commands are the project's. Where the gates run
  pytest, the whole suite is left to them, and the brief gives the scoped command instead.
- `GuardedBox` is the box as the pass is handed it: each command the pass runs carries the pytest
  plugin of `session_guard.py`, which refuses a run of the whole suite and bounds the others. Only
  for a project whose gates run pytest. The gates themselves run in the box as it is: no limit of
  an agent's session is theirs.

WHAT GETS AROUND THE GUARD, said plainly: no pytest or pytest-xdist flag that sets a number of
workers, no `PYTEST_ADDOPTS`, and no pytest configuration file the agent edits or names with `-c`:
the host reads the configured number from the base checkout and exports it. An agent that unloads
the plugin by its name (`-p no:…`), clears `PYTEST_PLUGINS`, empties the environment (`env -i`,
`tox`), runs `python -I`, uses a runner that is not pytest by name, or sets the plugin's own
variables, which are plain environment variables like the rest, does: `BEEVERFORGE_TEST_WORKERS=8`
raises the bound, `BEEVERFORGE_TEST_RUN=1` marks the run as one inside a run that is already
bounded, which the plugin leaves alone (a worker, or a test that runs pytest),
`BEEVERFORGE_TEST_SECONDS=0` removes the cap, and `BEEVERFORGE_TEST_SCOPED` changes the command
the refusal prints. Where the project's own bound is `auto`, `PYTEST_XDIST_AUTO_NUM_WORKERS`
changes the count it reads. A command that names every test file, or a `-k` that matches almost
everything, gets past the refusal; the cap still ends it. The brief tells the agent not to. A
command that REPLACES `PYTHONPATH` fails by the plugin's name rather than running unbounded.
"""

from __future__ import annotations

import argparse
import configparser
import functools
import logging
import os
import re
import shlex
import tomllib
from pathlib import Path

from beeverforge.adapters.agent.base import HowToTest
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import Manifest
from beeverforge.contracts.criteria import test_gates
from beeverforge.orchestrator.base_red import runner_of, workdir_of
from beeverforge.orchestrator.validation import applicable_validations, gate_commands

log = logging.getLogger("beeverforge.session_tests")

#: The name the guard is imported by in the box, and the variables that carry its limits there
#: (the constants of `session_guard`: it imports pytest, which this platform does not install).
GUARD = "beeverforge_session_guard"
WORKERS = "BEEVERFORGE_TEST_WORKERS"
SCOPED = "BEEVERFORGE_TEST_SCOPED"
CAP = "BEEVERFORGE_TEST_SECONDS"
#: How long one test run of a session may last: far more than the tests of a few files take, so a
#: run that needs longer is a suite. The gate's time is the gate's own (`timeout_minutes`).
SESSION_TEST_SECONDS = 600
#: The modules put in the box, by the name each has there.
_STAGED = {GUARD: Path(__file__).with_name("session_guard.py"),
           "beeverforge_scoped_tests": Path(__file__).with_name("scoped_tests.py")}
_END = "BEEVERFORGE_END_OF_FILE"
_SHELL_WORDS = frozenset("();<>|&")


def _test_commands(manifest: Manifest) -> dict[str, str]:
    """`{command: gate}` for every gate of the project that runs tests: the repository's own, and
    each component's, because which components a change touches is not known before it is made."""
    found: dict[str, str] = {}
    for touched in ([], *([name] for name in manifest.components)):
        for name, command in gate_commands(applicable_validations(touched, manifest)).items():
            if test_gates([f"{name}: {command}"]):
                found.setdefault(command, name)
    return found


def _normalized(command: str) -> tuple[str, list[int]]:
    """The command as `_words` reads it: a line continuation is a space, a newline is `;`, and
    the ends are trimmed. `where` is the command's own offset of each character of it."""
    chars: list[str] = []
    where: list[int] = []
    i = 0
    while i < len(command):
        if command[i] == "\\" and i + 1 < len(command) and command[i + 1] == "\n":
            chars.append(" ")
            where.append(i)
            i += 2
        else:
            chars.append(command[i])
            where.append(i)
            i += 1
    left, right = 0, len(chars)
    while left < right and chars[left].isspace():
        left += 1
    while right > left and chars[right - 1].isspace():
        right -= 1
    chars, where = chars[left:right], where[left:right]
    text: list[str] = []
    offsets: list[int] = []
    for char, at in zip(chars, where, strict=True):
        if char == "\n":
            text.extend((" ", ";", " "))
            offsets.extend((at, at, at))
        else:
            text.append(char)
            offsets.append(at)
    return "".join(text), offsets


def _words(command: str) -> list[str]:
    """A shell command's words, its operators (`&&`, `|`, `;`, a new line) among them as words of
    their own; [] for one this cannot read."""
    text, _ = _normalized(command)
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    try:
        return list(lexer)
    except ValueError:
        return []


def _spans(command: str) -> list[tuple[int, int]]:
    """The `(start, end)` offsets in `command` of each raw word, in the order `_words` returns
    them: quotes and expansions kept as written. [] when a quote is unclosed."""
    text, where = _normalized(command)
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(text):
        if text[i].isspace():
            i += 1
            continue
        start = i
        if text[i] in _SHELL_WORDS:
            while i < len(text) and text[i] in _SHELL_WORDS:
                i += 1
        else:
            while i < len(text) and not text[i].isspace() and text[i] not in _SHELL_WORDS:
                if text[i] in "'\"":
                    quote = text[i]
                    i += 1
                    while i < len(text) and text[i] != quote:
                        i += (2 if quote == '"' and text[i] == "\\" and i + 1 < len(text)
                              else 1)
                    if i >= len(text):
                        return []
                    i += 1
                elif text[i] == "\\":
                    i += 2
                else:
                    i += 1
        spans.append((where[start], where[min(i, len(text)) - 1] + 1))
    return spans


def _ends_a_command(word: str) -> bool:
    return bool(word) and set(word) <= _SHELL_WORDS


def pytest_arguments(command: str) -> list[list[str]]:
    """The arguments of each pytest a shell command runs, up to where the shell ends that command;
    [] for a command that runs none, or that this cannot read."""
    runs: list[list[str]] = []
    inside = False
    for word in _words(command):
        if _ends_a_command(word):
            inside = False
        elif inside:
            runs[-1].append(word)
        elif word.rsplit("/", 1)[-1] == "pytest":
            inside = True
            runs.append([])
    return runs


def workers_declared(commands) -> str:
    """The smallest number of workers the project's own test commands give pytest-xdist (`-n 1`),
    `auto` when that is all they say, "" when none names any. The smallest, because it is the one
    number every gate of the project is known to fit the box with."""
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("-n", "--numprocesses", nargs="?", default="")
    named = {parser.parse_known_args(run)[0].numprocesses or ""
             for command in commands for run in pytest_arguments(command)}
    numbers = sorted(int(n) for n in named if n.isdigit() and int(n) > 0)
    return str(numbers[0]) if numbers else "auto" if named & {"auto", "logical"} else ""


_CONFIG_FILES = (("pytest.ini", "pytest"), (".pytest.ini", "pytest"),
                 ("pyproject.toml", ""), ("tox.ini", "pytest"), ("setup.cfg", "tool:pytest"))


def _config_named(run: list[str]) -> str | None:
    """The config file a pytest run names with `-c`/`--config-file`, or None."""
    for i, word in enumerate(run):
        if word in ("-c", "--config-file"):
            return run[i + 1] if i + 1 < len(run) else None
        if word.startswith("--config-file="):
            return word.partition("=")[2]
        if word.startswith("-c") and not word.startswith("--") and len(word) > 2:
            return word[2:]
    return None


def _declared_in(path: Path, section: str) -> list[str] | None:
    """The words of a config file's `addopts`: [] when it has none, None when the file is not a
    pytest configuration this can read. `section` "" is a pyproject's
    `[tool.pytest.ini_options]`."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if not section:
        try:
            doc = tomllib.loads(text)
        except (tomllib.TOMLDecodeError, ValueError):
            return None
        table = doc.get("tool")
        table = table.get("pytest") if isinstance(table, dict) else None
        table = table.get("ini_options") if isinstance(table, dict) else None
        if not isinstance(table, dict):
            return None
        raw = table.get("addopts", [])
    else:
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read_string(text)
        except configparser.Error:
            return None
        if not parser.has_section(section):
            return None
        raw = parser.get(section, "addopts", fallback="")
    if isinstance(raw, list):
        return [str(a) for a in raw]
    if not isinstance(raw, str):
        return []
    try:
        return shlex.split(raw)
    except ValueError:
        return None


def _inside(root: Path, path: Path) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        return False
    return resolved == root or root in resolved.parents


def _config_words(root: Path, where: str, run: list[str]) -> list[str]:
    """The `addopts` words of the pytest configuration this run would read from the base checkout:
    the file `-c` names, else the first configuration at the run's folder or above it."""
    named = _config_named(run)
    if named is not None:
        path = Path(os.path.normpath(os.path.join(str(root), where, named)))
        if not _inside(root, path) or not path.is_file():
            return []
        section = ("" if path.name == "pyproject.toml"
                   else "tool:pytest" if path.name == "setup.cfg" else "pytest")
        return _declared_in(path, section) or []
    start = Path(os.path.normpath(os.path.join(str(root), where)))
    if not _inside(root, start):
        return []
    for folder in (start, *start.parents):
        if folder != root and root not in folder.parents:
            continue
        for name, section in _CONFIG_FILES:
            path = folder / name
            if path.is_file():
                words = _declared_in(path, section)
                if words is not None:
                    return words
        if folder == root:
            break
    return []


def _workers_in(words: list[str]) -> str:
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("-n", "--numprocesses", nargs="?", default="")
    try:
        return parser.parse_known_args(words)[0].numprocesses or ""
    except SystemExit:
        return ""


def configured_workers(commands, repo_path) -> str:
    """The smallest number of workers the project's pytest configuration gives, read from the base
    checkout for each gate's pytest run: `auto` when that is all they say, "" when none names any or
    there is no checkout to read. Read on the host, never from the tree the run reads (#639)."""
    if repo_path is None:
        return ""
    root = Path(repo_path).resolve()
    named: set[str] = set()
    for command in commands:
        where = workdir_of(command)
        if where is None:
            continue
        for run in pytest_arguments(command):
            declared = _workers_in(_config_words(root, where, run))
            if declared:
                named.add(declared)
    numbers = sorted(int(n) for n in named if n.isdigit() and int(n) > 0)
    return str(numbers[0]) if numbers else "auto" if named & {"auto", "logical"} else ""


_SHELL_KEYWORDS = frozenset({"if", "then", "else", "elif", "fi", "for", "while", "until",
                             "do", "done", "case", "esac", "select", "function", "time",
                             "coproc", "in", "!"})
_SHELL_NAMES = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "ash", "csh", "tcsh"})
_RUNNER_COMMANDS = frozenset({"uv", "poetry", "pdm", "pipenv", "pipx", "hatch", "rye"})
_SAFE_RUNNER_TOKEN = re.compile(r"[-A-Za-z0-9_./:@%+=,]+")
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def _is_assignment(word: str) -> bool:
    return bool(_ASSIGNMENT.match(word))


def _one_line(command: str) -> bool:
    """Whether the command, apart from its leading and trailing space, has no new line that is
    not a `\\` continuation: a gate on two lines is not one this can extend."""
    first = next((i for i, ch in enumerate(command) if not ch.isspace()), len(command))
    last = len(command)
    while last > first and command[last - 1].isspace():
        last -= 1
    for i in range(first, last):
        if command[i] not in "\n\r":
            continue
        slashes = 0
        j = i - 1
        while j >= 0 and command[j] == "\\":
            slashes += 1
            j -= 1
        if slashes % 2 == 0:
            return False
    return True


def _unsafe(text: str) -> bool:
    """Whether the shell text runs a subshell or brace group, a command substitution, backticks
    or a here-document: a shape the scoped command does not understand."""
    quote = ""
    i = 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            if ch == "'":
                quote = ""
            i += 1
        elif quote == '"':
            if ch == "\\" and i + 1 < len(text):
                i += 2
            elif ch == '"':
                quote = ""
                i += 1
            elif ch == "`" or (ch == "$" and i + 1 < len(text) and text[i + 1] == "("):
                return True
            else:
                i += 1
        elif ch == "\\" and i + 1 < len(text):
            i += 2
        elif ch in "'\"":
            quote = ch
            i += 1
        elif ch == "`" or (ch == "$" and i + 1 < len(text) and text[i + 1] == "("):
            return True
        elif ch in "(){}":
            return True
        elif ch == "<" and i + 1 < len(text) and text[i + 1] == "<":
            return True
        else:
            i += 1
    return False


def _kind(word: str, raw: str) -> str:
    if raw != word or not raw or not all(ch in _SHELL_WORDS for ch in raw):
        return "word"
    if raw in ("&&", "||", ";", "|"):
        return "sep"
    if "<" in raw or ">" in raw:
        return "redir"
    return "op"


def _runner_tokens_ok(tokens: list[str]) -> bool:
    """Whether the words before pytest are a runner this can extend: Python running the module,
    `uv run` and its peers, or none at all (pytest itself)."""
    if not tokens:
        return True
    if not all(_SAFE_RUNNER_TOKEN.fullmatch(token) for token in tokens):
        return False
    if any(token in _SHELL_KEYWORDS or token in ("-c", "-e")
           or token.rsplit("/", 1)[-1] in _SHELL_NAMES for token in tokens):
        return False
    first = tokens[0].rsplit("/", 1)[-1]
    if re.fullmatch(r"python(3(\.\d+)?)?", first) and tokens[-1] == "-m":
        return True
    return first in _RUNNER_COMMANDS and "run" in tokens[1:]


def _pytest_at(segment: list[int], words: list[str]) -> int | None:
    """Where among these words the pytest invocation starts, or None if they run no pytest."""
    start = 0
    while start < len(segment) and _is_assignment(words[segment[start]]):
        start += 1
    if start >= len(segment):
        return None
    first = words[segment[start]].rsplit("/", 1)[-1]
    if first == "pytest":
        return start
    if re.fullmatch(r"python(3(\.\d+)?)?", first) or first in _RUNNER_COMMANDS:
        return next((at for at in range(start + 1, len(segment))
                     if words[segment[at]].rsplit("/", 1)[-1] == "pytest"), None)
    return None


def _runner_understood(runner: str) -> bool:
    """Whether `runner_of`'s answer can be printed as a command of its own."""
    try:
        tokens = shlex.split(runner)
    except ValueError:
        return False
    at = next((i for i, token in enumerate(tokens)
               if token.rsplit("/", 1)[-1] == "pytest"), None)
    if at is None:
        return False
    before = tokens[:at]
    if any(token in _SHELL_KEYWORDS or token.rsplit("/", 1)[-1] in _SHELL_NAMES
           for token in before):
        return False
    start = 0
    while start < len(before) and _is_assignment(before[start]):
        start += 1
    return _runner_tokens_ok(before[start:])


def _scoped_own(command: str) -> str | None:
    """The gate's own words before the option, or None for a shape this does not understand."""
    if runner_of(command) is None or not _one_line(command):
        return None
    text, _ = _normalized(command)
    if _unsafe(text):
        return None
    words = _words(command)
    spans = _spans(command)
    if not words or not spans or len(spans) != len(words):
        return None
    raws = [command[start:end] for start, end in spans]
    kinds = [_kind(word, raw) for word, raw in zip(words, raws, strict=True)]
    i = 0
    while i < len(words):
        segment: list[int] = []
        while i < len(words) and kinds[i] == "word":
            segment.append(i)
            i += 1
        if not segment:
            return None
        boundary = kinds[i] if i < len(words) else "end"
        at = _pytest_at(segment, words)
        if at is None:
            if boundary != "sep" or words[i] != "&&":
                return None
            first = next((words[k] for k in segment
                          if not _is_assignment(words[k])), words[segment[-1]])
            if first in _SHELL_KEYWORDS or first.rsplit("/", 1)[-1] in _SHELL_NAMES:
                return None
            i += 1
            continue
        before = [words[k] for k in segment[:at]]
        start = 0
        while start < len(before) and _is_assignment(before[start]):
            start += 1
        if not _runner_tokens_ok(before[start:]) or boundary == "op":
            return None
        if any(word.rsplit("/", 1)[-1] == "pytest" for word in words[i:]):
            return None
        args = [words[k] for k in segment[at + 1:]]
        no_floor = " --no-cov" if any(w.startswith("--cov") for w in args) else ""
        if boundary == "end":
            own = command.strip()
        else:
            cut = i
            if (kinds[cut] == "redir" and cut and raws[cut - 1].isdigit()
                    and spans[cut][0] == spans[cut - 1][1]):
                cut -= 1
            own = command[:spans[cut][0]].rstrip()
        return f"{own}{no_floor}"
    return None


def scoped_command(command: str) -> str:
    """A pytest gate's own command, for the tests of the files an agent names: the same words, so
    the same markers, configuration and interpreter, without the coverage floor a few tests cannot
    reach. It answers only for a gate it fully understands: optional `NAME=value` words and plain
    `x &&` commands before one pytest, then pytest's own arguments up to the end or the first
    `&&`, `||`, `;`, `|` or redirection; anything else, and a gate that runs no pytest, gives "".
    The text before the option is kept as written, quotes and expansions included, on one line: a
    backslash followed by a newline is one space, and any other newline is not understood; a file
    descriptor directly before a redirection goes with the redirection."""
    if not _one_line(command):
        return ""
    own = _scoped_own(_normalized(command)[0])
    return f"{own} --tests-for <file or module>" if own is not None else ""


def _general_command(command: str) -> str:
    """The general form for a pytest gate whose own command is not understood: the project's
    runner when `runner_of` knows one, else `pytest`, and no other option of the gate."""
    runner = runner_of(command)
    if runner is None:
        return ""
    if not _runner_understood(runner):
        runner = "pytest"
    return f"{runner} --tests-for <file or module>"


def _scoped_parts(commands) -> tuple[list[str], list[str]]:
    """The specific scoped commands and the general ones, each in gate order without repeats."""
    specific: list[str] = []
    general: list[str] = []
    for command in commands:
        if runner_of(command) is None:
            continue
        own = scoped_command(command)
        if own:
            specific.append(own)
        else:
            general.append(_general_command(command))
    return list(dict.fromkeys(specific)), list(dict.fromkeys(general))


def _guarded(commands) -> bool:
    """Whether the guard fits this project: a gate runs pytest, and none sets `PYTHONPATH` itself.
    An agent would write that command as the project does, and lose the plugin's folder with it."""
    return (any(runner_of(c) for c in commands)
            and not any(re.search(r"(?<!\w)PYTHONPATH=", c) for c in commands))


def how_to_test(manifest: Manifest) -> HowToTest | None:
    """What the brief tells a coding pass about running this project's tests, or None for a
    project with no gate that runs any."""
    commands = _test_commands(manifest)
    if not commands:
        return None
    told = HowToTest(commands=[f"{name}: {command}" for command, name in commands.items()])
    if _guarded(commands):
        told.workers = workers_declared(commands) or "configured"
        told.scoped, told.general = _scoped_parts(commands)
        told.minutes = SESSION_TEST_SECONDS // 60
    return told


def for_the_agent(box, manifest: Manifest, repo_path=None):
    """`box` as an agent pass is handed it: guarded where the project's gates run pytest, and the
    box itself where they do not. `repo_path` is the base checkout whose pytest configuration the
    host reads for a gate that names no number, never the tree the agent's run reads."""
    commands = _test_commands(manifest)
    if not _guarded(commands):
        return box
    specific, general = _scoped_parts(commands)
    shown = [*specific, *general]
    if general:
        shown.append("(the project's other options are not in it)")
    most = workers_declared(commands) or configured_workers(commands, repo_path)
    return GuardedBox(box, {WORKERS: most, CAP: str(SESSION_TEST_SECONDS),
                            SCOPED: "\n  ".join(shown)})


class GuardedBox:
    """A box whose every command carries the guard. Everything but `run` is the box's own, read
    and set through this one, so a harness finds each optional capability where it was."""

    def __init__(self, box, limits: dict[str, str]) -> None:
        vars(self).update(_box=box, _limits=limits, _armed=None)

    def __getattr__(self, name: str):
        return getattr(self._box, name)

    def __setattr__(self, name: str, value) -> None:
        setattr(self._box, name, value)

    @property
    def run(self):
        """The box's `run`, with its own signature (a harness asks it for `on_output`)."""
        there = self._box.run

        @functools.wraps(there)
        def run(*, workspace: Workspace, command: str, **how):
            return there(workspace=workspace, command=self._arm(workspace) + command, **how)
        return run

    def _arm(self, workspace: Workspace) -> str:
        """The exports every command of this pass starts with, the guard staged on the first one.

        IN THE CHECKOUT'S OWN GIT DIRECTORY: it is private to the job, never committed, readable
        under every harness's sandbox, and goes with the checkout. A box where it cannot be put
        runs the pass as it always did, and the log says so: the bound is worth less than the
        pass."""
        if self._armed is None:
            files = "".join(f"cat > \"$d/{name}.py\" <<'{_END}'\n"
                            f"{source.read_text(encoding='utf-8')}\n{_END}\n"
                            for name, source in _STAGED.items())
            rc, out = self._box.run(workspace=workspace, timeout=60, command=(
                'set -e\nd="$(git rev-parse --absolute-git-dir)"/beeverforge-session\n'
                f'mkdir -p "$d"\n{files}printf "%s\\n" "$d"'))
            where = out.strip().rpartition("\n")[2].strip()
            armed = ""
            if rc == 0 and where.startswith("/"):
                limits = " ".join(f"{k}={shlex.quote(v)}" for k, v in self._limits.items())
                armed = (f'export PYTHONPATH={shlex.quote(where)}"${{PYTHONPATH:+:$PYTHONPATH}}" '
                         f'PYTEST_PLUGINS={GUARD}"${{PYTEST_PLUGINS:+,$PYTEST_PLUGINS}}" '
                         f"{limits}; ")
            else:
                log.warning("BEEVERFORGE_SESSION_UNGUARDED the test runs this pass starts are not "
                            "bounded: the guard could not be put in the box (exit %s: %s)", rc,
                            out.strip()[-200:])
            vars(self)["_armed"] = armed
        return self._armed
