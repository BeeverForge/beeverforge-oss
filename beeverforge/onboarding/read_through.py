"""What a gate runs when it only names it: a `make` target, a package script, a script of the
repository.

A GATE THAT SAYS `make lint` RUNS THE LINTER, and a reader that stops at its name reports the
linter as run by nobody. Said three times out of five, that is a warning nobody reads, and the one
that is right goes with it. So an alias is opened in the repository's own files, and what stands
behind it is read by the same rules as a command written out.

READ, NEVER RUN. A Makefile's variables are put in from its own assignments and nothing is
evaluated. WHAT CANNOT BE OPENED IS SAID (`Stands.text` is None): a target no rule here has (it may
be included), a script that is not there (`setup:` may make it), a directory only the shell knows.
Nobody may call the checks behind it missing. A PACKAGE SCRIPT IS THE EXCEPTION: a `package.json`
lists all it has, so a name it lacks runs nothing.
"""

from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path

from beeverforge.onboarding.infer import _read
from beeverforge.policy.scanners import words_of

_ASSIGNED = re.compile(r"^(?:export\s+)?([A-Za-z_]\w*)\s*(?:\?|:{1,2})?=\s*(.*)$")
_RULE = re.compile(r"^([^\s#=:][^=:#]*):(?![:=])([^;#=]*)(?:;(.*))?$")
_VARIABLE = re.compile(r"\$[({](\w+)[)}]")
_SHELLS = frozenset({"bash", "sh", "zsh"})
_PROGRAMS = {"python": (".py",), "python3": (".py",), "node": (".js", ".mjs", ".cjs", ".ts")}


@dataclass(frozen=True)
class Stands:
    """What an alias stands for."""

    #: What it runs, as its file has it — or None: nobody here could open it.
    text: str | None
    #: The directory it runs from, relative to the repository.
    at: str = ""
    #: False: a program in another language, whose text names its tools and is no list of commands.
    shell: bool = True
    #: A recipe: each line is a shell of its own, so a `cd` ends with its line.
    recipe: bool = False


#: A directory only the running shell knows (`cd "$WORK"`): what runs there cannot be opened.
NOWHERE = "?"
#: The repository itself, where a script says "my own directory".
_ROOT = "@root/"
_ITS_OWN_DIRECTORY = re.compile(
    r"""\$\(dirname\s+(?:--\s+)?["']?(?:\$0|\$\{?BASH_SOURCE(?:\[0\])?\}?)["']?\)""")


def under(at: str, path: str) -> str:
    """`path` seen from `at`, both relative to the repository: "" is the repository itself, and
    `NOWHERE` a place nobody can tell."""
    if path.startswith(_ROOT):
        at, path = "", path.removeprefix(_ROOT) or "."
    if "$" in path or "`" in path or path.startswith(("/", "~", "-")) or at == NOWHERE:
        return NOWHERE
    joined = posixpath.normpath(posixpath.join(at, path)) if path else at
    return "" if joined == "." else joined


def _recipe(makefile: str, target: str) -> str | None:
    """The commands of `target`: its prerequisites that are rules of the same file, as `make
    <name>`, then its own recipe. None when the file has no such rule."""
    lines = re.sub(r"\\\n\s*", " ", makefile).splitlines()
    variables = {"MAKE": "make", **{m[1]: m[2].strip() for line in lines
                                    if (m := _ASSIGNED.match(line))}}
    rules: dict[str, tuple[list[str], list[str]]] = {}
    current: list[tuple[list[str], list[str]]] = []
    for line in lines:
        if line.startswith("\t"):
            for _, recipe in current:
                recipe.append(line.strip())
        elif (rule := _RULE.match(line)) is not None:
            current = [rules.setdefault(name, ([], [])) for name in rule[1].split()]
            for before, recipe in current:
                before += rule[2].split()
                recipe += [rule[3].strip()] if rule[3] else []
        elif line.strip() and not line.startswith("#"):
            current = []
    if target not in rules:
        return None
    before, recipe = rules[target]
    text = "\n".join([*(f"make {name}" for name in before if name in rules and name != target),
                      *recipe])
    for _ in range(5):  # a variable may be written with others
        text = _VARIABLE.sub(lambda m: variables.get(m[1], m[0]), text)
    return text.replace("$$", "$")


def stands_for(command: str, repo: Path, at: str = "") -> Stands | None:
    """What `command`, run from `at`, stands for — None when it is no alias."""
    words, named = words_of(command)
    if not words:
        return None
    where, head, rest = under(at, named), words[0].rsplit("/", 1)[-1], words[1:]
    if head == "make":
        found = [text for name in ("GNUmakefile", "makefile", "Makefile")
                 if (text := _read(repo / where / name)) is not None]
        target = next((w for w in rest if "=" not in w), "")
        return Stands(_recipe(found[0], target) if found and target else None, where, recipe=True)
    if head in ("npm", "pnpm", "yarn"):
        script = next((w for w in rest if w != "run"), "")
        asked = "run" in rest or script == "test"
        try:
            scripts = json.loads(_read(repo / where / "package.json") or "{}").get("scripts") or {}
        except (ValueError, AttributeError):
            scripts = {}
        if not asked and not (head != "npm" and script in scripts):
            return None
        return Stands(None if where == NOWHERE else str(scripts.get(script) or ""), where)
    path = rest[0] if rest and head in (*_SHELLS, *_PROGRAMS) else words[0]
    if not path.endswith((".sh", ".bash", *_PROGRAMS.get(head, ()))):
        return None
    text = _read(repo / where / path)
    if text is not None:
        own = posixpath.dirname(under(where, path))
        text = _ITS_OWN_DIRECTORY.sub(lambda _: _ROOT + own, text)
    return Stands(text, where, shell=head not in _PROGRAMS)
