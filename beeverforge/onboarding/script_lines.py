"""A command of a pipeline script that reads a variable the script itself sets above it.

Taken alone, such a line is not what the pipeline runs: the variable is empty in the box, and a test
filter is gone with it. Where every line above is one whose effect the text alone decides (plain
words into a variable, a test between literals), the lines are followed and the command is written
whole. Anything else is said, and nothing is guessed. Nothing is run.
"""

from __future__ import annotations

import re
import shlex

# one character at a time inside the repetition, so a line that does not match fails quickly
_WORD = r"""(?:'[^']*'|"[^"$`\\]*"|[A-Za-z0-9_./:=,@%+!-])+"""
_LITERALS = re.compile(rf"(?:{_WORD}(?:\s+|$))*")
_SCALAR = re.compile(rf"([A-Za-z_]\w*)=({_WORD})?")
_ARRAY = re.compile(rf"([A-Za-z_]\w*)(\+?)=\(\s*((?:{_WORD}(?:\s+|(?=\))))*)\)")
_IF = re.compile(r"if\s+(\[\[?)\s+(.*?)\s+(\]\]?)\s*;\s*then")
_SET = re.compile(r"set(?:\s+(?:[-+][A-Za-z]+|pipefail|errexit|nounset|errtrace|xtrace))+")
_SHELL_WORD = re.compile(r"""(?:[^\s'"\\]|\\.|'[^']*'|"(?:\\.|[^"\\])*")+""")
_QUIET = re.compile(r"""\\.|'[^']*'|("(?:\\.|[^"\\])*")""")
_READ = re.compile(r"\$(?:\{[#!]?)?([A-Za-z_]\w*)")
_WHOLE = re.compile(r'(")?\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)(\[[@*]\])?\})(?(1)")')
#: a name whose value is not copied into a proposal, nor quoted in a question
SECRET_NAME = re.compile(r"key|token|secret|passw|pwd|credential", re.IGNORECASE)
_ASSIGNS = re.compile(r"\s*(?:export\s+)?[A-Za-z_]\w*=")
_CHANGES_THE_SHELL = frozenset({"IFS", "PATH", "HOME"})


def logical_lines(lines: list[str]) -> list[tuple[int, str]]:
    """`(the index of its first line, the text)`, with lines a `\\` continues joined."""
    out: list[tuple[int, str]] = []
    held, start = "", 0
    for index, line in enumerate(lines):
        start = start if held else index
        if (len(line) - len(line.rstrip("\\"))) % 2:
            held += line[:-1] + " "
            continue
        out.append((start, held + line))
        held = ""
    if held:
        out.append((start, held))
    return out


def _reads(text: str) -> list[str]:
    return _READ.findall(_QUIET.sub(lambda m: m[1] or " ", text))


def _sets(name: str, text: str) -> bool:
    return not text.lstrip().startswith("#") and re.search(
        rf"(?:^|[\s;&|(]){name}(?:\[[^\]]*\])?\+?=|\b(?:read|mapfile|readarray)\b[^;&|]*\s{name}\b"
        rf"|\bfor\s+{name}\s+in\b|\bprintf\s+-v\s+{name}\b", text) is not None


def _literals(text: str) -> list[str]:
    return [shlex.split(word)[0] for word in re.findall(_WORD, text)]


def _holds(test: re.Match) -> bool | None:
    """Whether a test between literals holds, or None for any other test."""
    if len(test[1]) != len(test[3]) or not _LITERALS.fullmatch(test[2]):
        return None
    words = re.findall(_WORD, test[2])
    if len(words) == 2 and words[0] in ("-n", "-z"):
        return bool(_literals(words[1])[0]) is (words[0] == "-n")
    if len(words) == 3 and words[1] in ("=", "==", "!="):
        return (_literals(words[0]) == _literals(words[2])) is (words[1] != "!=")
    return None


def _follow(above: list[tuple[int, str]]) -> tuple[dict[str, str | list[str]], int | None, str]:
    """The variables the lines leave, or the index of the first line that is not followed (None
    with a reason when the command itself sits where the script would not run it)."""
    held: dict[str, str | list[str]] = {}
    branches: list[list[bool]] = []  # [the test held, in its `else`]
    for index, raw in above:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"\s+#[^\"'`$]*$", "", line)  # a comment after the words
        runs = all(test != other for test, other in branches)
        if test := _IF.fullmatch(line):
            answer = _holds(test)
            if answer is None:
                return held, index, ""
            branches.append([answer, False])
        elif line == "else" and branches and not branches[-1][1]:
            branches[-1][1] = True
        elif line == "fi" and branches:
            branches.pop()
        elif _SET.fullmatch(line):
            continue
        elif found := _SCALAR.fullmatch(line) or _ARRAY.fullmatch(line):
            name = found[1]
            if name in _CHANGES_THE_SHELL or SECRET_NAME.search(name):
                return held, index, ""
            if not runs:
                continue
            if found.re is _SCALAR:
                held[name] = _literals(found[2])[0] if found[2] else ""
            else:
                before = held.get(name, []) if found[2] else []
                before = [before] if isinstance(before, str) else before
                held[name] = [*before, *_literals(found[3])]
        else:
            return held, index, ""
    if not all(test != other for test, other in branches):
        return held, None, "it sits under a test that does not hold"
    return held, None, ""


def _words(value: str | list[str], index: str | None, quoted: bool) -> list[str] | None:
    """What one reference becomes, each word quoted for the shell, or None when this cannot say."""
    if isinstance(value, list):
        if index is None:
            return None
        values = [" ".join(value)] if quoted and index == "[*]" else value
    else:
        values = [value]
    if not quoted:
        if any(re.search(r"[\s*?\[]", v) for v in values):
            return None
        values = [v for v in values if v]
    return [shlex.quote(v) for v in values]


def whole(command: str, above: list[tuple[int, str]], before: str = "",
          ) -> tuple[str, list[str], tuple[str, int | None, str] | None]:
    """`(the command, what was put into it, None)`, or `(the command, [], (the variable, the line
    that is not followed, or why))` for one that reads a variable its script sets and cannot be
    written. `above` is the logical lines before its own, `before` what its line holds before it."""
    ours = [n for n in dict.fromkeys(_reads(command))
            if _sets(n, before) or any(_sets(n, text) for _, text in above)]
    if not ours:
        return command, [], None
    held, at, why = _follow(above)
    if at is not None or why:
        return command, [], (ours[0], at, why)
    out, end, seen, said = "", 0, 0, {}
    for word in _SHELL_WORD.finditer(command):
        reads = [n for n in _reads(word[0]) if n in ours]
        if not reads:
            continue
        seen += len(reads)
        ref = _WHOLE.fullmatch(word[0])
        name = ref and (ref[2] or ref[3])
        put = None if not ref or name not in held or _sets(name, before) else _words(
            held[name], ref[4], bool(ref[1]))
        if put is None:
            return command, [], (reads[0], None, f"`{word[0]}` is not a value those lines give")
        gap = command[end:word.start()]
        out += (gap if put else gap.rstrip()) + " ".join(put)
        end = word.end()
        said[name] = f"`{name}` is " + (f"`{' '.join(put)}`" if put else "empty")
    if seen != sum(n in ours for n in _reads(command)):
        return command, [], (ours[0], None, "the line's quotes could not be read")
    return out + command[end:], list(said.values()), None


def set_on(command: str, above: list[tuple[int, str]]) -> list[int]:
    """The index of each line above that sets a variable the command reads."""
    return [at for at, text in above if any(_sets(n, text) for n in _reads(command))]


def without_its_value(line: str) -> str:
    """A line that may hold a secret, as it is shown to people: the name it sets, or its first word,
    and nothing after it."""
    sets = _ASSIGNS.match(line)
    return f"{sets.group().strip()}…" if sets else f"{(line.split() or [''])[0][:40]} …"
