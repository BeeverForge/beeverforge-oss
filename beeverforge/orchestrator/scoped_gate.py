"""A red pytest gate's own command, for the tests a repair can have changed the answer of (#1124).

A repair takes minutes and the whole suite half an hour, so a repair is checked first on the tests
that failed and the tests of the files it changed. That check can only say NO: what it passes is
then judged by the whole suite, as before.

IT FAILS CLOSED. A command this cannot rewrite word by word (something runs after its pytest, a
shell expansion, an option it does not know before a path) has no scoped form, None, and the
caller runs the gates whole. The same for a gate that runs its tests with anything but pytest.
"""

from __future__ import annotations

import configparser
import os
import posixpath
import re
import shlex
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from beeverforge.orchestrator.base_red import workdir_of
from beeverforge.orchestrator.scoped_tests import plain_text

#: The options of pytest, and of the plugins projects use most, that take the next word as their
#: value. A word after any OTHER option may be its value or a path, and this does not guess.
_TAKES_THE_NEXT = frozenset("""
    -c --config-file --rootdir --confcutdir --basetemp -p -o --override-ini -W --pythonwarnings
    -k -m --ignore --ignore-glob --deselect --maxfail --tb -r --color --capture --show-capture
    --import-mode --verbosity --durations --durations-min --junitxml --junit-xml --junit-prefix
    --log-level --log-file --log-file-level --log-cli-level -n --numprocesses --maxprocesses
    --dist --cov --cov-report --cov-config --cov-fail-under --cov-context --timeout
    --timeout-method --ds --dc --asyncio-mode --reruns --reruns-delay
""".split())
_TAKES_NOTHING = frozenset("""
    --quiet --verbose --exitfirst --showlocals --strict --strict-markers --strict-config --lf
    --last-failed --ff --failed-first --no-cov --cov-branch --cov-append --cov-reset --no-header
    --no-summary --disable-warnings --disable-pytest-warnings --cache-clear --runxfail
    --create-db --reuse-db --no-migrations --nomigrations
""".split())
_PYTEST = re.compile(r"(?:^|(?<=[\s;&|(]))(?:[^\s'\"`;&|()]*/)?pytest(?=\s|$)")
#: What a shell would expand, or run: such a word cannot be written again between quotes.
_EXPANDS = re.compile(r"[$`\\*?~{}\[\]<>|&;()\n#!]")
#: One argument of a process holds 128 KiB on Linux, and the whole command is one.
_LONGEST = 100_000


@dataclass(frozen=True)
class Scoped:
    """What runs in place of a gate's command: the same command, for these tests alone."""

    command: str
    tests: tuple[str, ...]


def scoped(command: str, *, root: Path | str, failed: Iterable[tuple[str, str]],
           covering: Iterable[str], not_owed: Iterable[tuple[str, str]] = ()) -> Scoped | None:
    """`command` for the tests that `failed` (file and name, as the gate prints them) and the test
    files `covering` the change (from `root`, the tree on this machine), or None when it has no
    such form. The tests in `not_owed` are left out: they fail whatever the repair does."""
    where = workdir_of(command)
    text = command.replace("\\\n", " ").strip()
    found = list(_PYTEST.finditer(text))
    if where is None or len(found) != 1:
        return None
    before, after = text[:found[0].end()], text[found[0].end():]
    if _EXPANDS.search(after):
        return None
    try:
        split = _options_and_paths(shlex.split(after))
    except ValueError:  # a quote opened before it ends here: the pytest is in somebody's `-c "…"`
        return None
    if split is None:
        return None
    options, paths = split
    folder = Path(root) / where
    parts = where.split("/") if where else []
    folders = [Path(root).joinpath(*parts[:n]) for n in range(len(parts), -1, -1)]
    configured = _configuration(*folders)
    if configured is None:
        return None
    within = paths or _testpaths(configured)
    if within is None:
        return None
    files = {posixpath.relpath(f, where or ".") for f in covering
             if not where or f.startswith(f"{where}/")}
    files = {f for f in files if _inside(f, within)}
    left_out = set(not_owed)
    tests = sorted(files | {
        # every parameter set of a test that failed: its id is cut at the first space where the
        # gate prints it, and one that names nothing ends the run
        f"{file}::{name.partition('[')[0]}" if name else file
        for file, name in set(failed) - left_out
        if file not in files and (folder / file).is_file()})
    if not tests:
        return None
    if any("--cov" in text for text in configured.values()):
        options.append("--no-cov")  # a few tests cannot reach the coverage asked of all
    options += [f"--deselect={f}::{n}" if n else f"--deselect={f}" for f, n in sorted(left_out)]
    whole = f"{before} {shlex.join([*options, *tests])}"
    return Scoped(whole, tuple(tests)) if len(whole) <= _LONGEST else None


def _options_and_paths(words: list[str]) -> tuple[list[str], list[str]] | None:
    """What follows `pytest`, as the options to keep and the paths they are followed by; None when
    a word could be either. The coverage options are not kept: the scoped run measures none."""
    options: list[str] = []
    paths: list[str] = []
    rest = list(words)
    while rest:
        word = rest.pop(0)
        if not word.startswith("-"):
            if "::" in word:
                return None
            paths.append(posixpath.normpath(word))
            continue
        taken = [word]
        a_value_follows = bool(rest) and not rest[0].startswith("-")
        if word in _TAKES_THE_NEXT:
            if a_value_follows:
                taken.append(rest.pop(0))
        elif (a_value_follows and "=" not in word and word not in _TAKES_NOTHING
              and not re.fullmatch(r"-(?:[qvxsl]+|[nrpmkWo].+)", word)):
            return None
        if not word.startswith(("--cov", "--no-cov")):
            options += taken
    return options, paths


def _configuration(*folders: Path) -> dict[str, str] | None:
    """The text of the first folder's pytest configuration, by file name: the file pytest reads,
    in its own order, looked for upwards. None when a configuration there cannot be read: pytest
    would read it, and this cannot say what test paths it names."""
    for folder in folders:
        for name, section in (("pytest.toml", ""), (".pytest.toml", ""), ("pytest.ini", ""),
                              (".pytest.ini", ""), ("pyproject.toml", "[tool.pytest"),
                              ("tox.ini", "[pytest]"), ("setup.cfg", "[tool:pytest]")):
            text = plain_text(str(folder / name))
            if os.path.lexists(folder / name) and text is None:
                return None
            if text is not None and section in text:
                return {name: text}
    return {}


def _testpaths(configured: dict[str, str]) -> list[str] | None:
    """Where a pytest given no path looks for tests: a test outside is no part of the gate, and
    may need what the box has not. [] for everywhere; None when that cannot be read."""
    for name, text in configured.items():
        try:
            if name.endswith(".toml"):
                held = tomllib.loads(text)
                held = held.get("tool", held).get("pytest", {})
                said = held.get("ini_options", held).get("testpaths", [])
            else:
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                parser.read_string(text)
                section = "tool:pytest" if name == "setup.cfg" else "pytest"
                said = parser.get(section, "testpaths", fallback="")
        except (tomllib.TOMLDecodeError, configparser.Error, AttributeError):
            return None
        paths = said.split() if isinstance(said, str) else [str(p) for p in said]
        if any(_EXPANDS.search(p) for p in paths):
            return None
        return [posixpath.normpath(p) for p in paths]
    return []


def _inside(file: str, within: list[str]) -> bool:
    return not within or any(w == "." or file == w or file.startswith(f"{w}/") for w in within)
