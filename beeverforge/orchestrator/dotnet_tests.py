"""Which tests a `dotnet test` gate failed, and whether the same ones are red on the base.

THE ANSWER IS THE ONE `base_red` GIVES FOR PYTEST, read from another tool. Its output names each
failing test as it ends, and each test project closes with a line that counts them. The gate keeps
only its last lines, and one failure with its trace fills them, so the names are read from the WHOLE
output when the gate runs (`of_a_gate`) and kept on its result.

A READING THAT MIGHT BE PARTIAL IS NO READING. The names count only when every project that started
said how it ended, nothing failed to build, and there are as many names as failures counted.
Anything else is a reason (`WHY`), said on the card when it stops, and the card is then failed as
it always was.

A NAME IS THE CLASS AND THE METHOD. Two of the three test frameworks print the method alone; its
class is taken from the test's own line of its trace, and a method two classes have is no name.

THE BASE RUNS THE GATE'S OWN COMMAND, narrowed to those tests with the tool's own filter, one
project at a time: what comes before it (a database, a variable) is part of how those tests pass.
"""

from __future__ import annotations

import re
import shlex
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Protocol

from beeverforge.adapters.credential.package_feeds import handed_to
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts.run import FailingTests

_IDENT = r"[^\W\d]\w*"
_FULL = re.compile(rf"{_IDENT}(?:[.+]{_IDENT})+")
_FAILED = re.compile(r"^  Failed (\S.*) \[[^\[\]]*\]\s*$")
#: How xUnit names one when the command is too quiet for the tool's own line.
_QUIETLY = re.compile(r"^\[xUnit\.net [\d:.]+\]\s+(\S.*) \[FAIL\]\s*$")
_STARTED = re.compile(r"^Test run for (.+\.dll) \((\.NET\w*,Version=v[\d.]+)\)\s*$")
_ENDED = re.compile(r"^(?:Failed|Passed|Skipped)!\s+- Failed:\s+(\d+), Passed:\s+\d+, .*"
                    r" - (\S.*\.dll) \(([^()]+)\)\s*$")
#: The same two facts as the tool writes them at a more talkative setting, with no project's name.
_ENDED_TALKING = re.compile(r"^Test Run (?:Failed|Successful)\.\s*$")
_COUNTED_TALKING = re.compile(r"^     Failed: (\d+)\s*$")
_HAD_NONE = re.compile(r"^No test (?:matches the given testcase filter .* in|is available in) "
                       r"(.+?\.dll)\b")
_BROKEN = re.compile(r": error [A-Z]{2,}\d+: .*\[[^\[\]]+proj(?:::[^\[\]]*)?\]\s*$"
                     r"|^Test Run Aborted|^The active test run was aborted"
                     r"|^An exception occurred while invoking executor")
_FRAME = rf"^\s*(?:\d+\)\s+)?at ({_IDENT}(?:[.+]{_IDENT})*)\.%s\("
#: Where the lines of one failure stop, in an output or in the end of one.
_NEXT = re.compile(r"^(?:\$ |Test run for |\[xUnit\.net |(?:Failed|Passed|Skipped)!\s)")
#: The most tests asked of the base at once: a suite that is red from end to end is not compared.
_MOST = 300
_LONGEST = 60_000

STOPPED, QUIET, MIXED, CLASSLESS, NONE_FAILED, MANY, COMMAND, BASE = (
    "stopped", "quiet", "mixed", "classless", "none-failed", "many", "command", "base")

#: `COMMAND` IS NO REASON TO STOP: a command that cannot be asked for some tests only is run whole
#: (`gate_on_base`).
#: WHAT A PERSON READS when the comparison could not be made, and what they can do about it.
WHY = {
    STOPPED: {
        "en": "the build or a test project stopped before every test had run",
        "pt-BR": "a compilação ou um projeto de testes parou antes de todos os testes correrem"},
    QUIET: {
        "en": "the test command prints how many tests failed and not which — take `-v quiet` out "
              "of it",
        "pt-BR": "o comando de testes diz quantos falharam e não quais — tire dele o `-v quiet`"},
    MIXED: {
        "en": "two test projects wrote at the same time and the names came out mixed — `-m:1` in "
              "the test command runs one at a time",
        "pt-BR": "dois projetos de testes escreveram ao mesmo tempo e os nomes saíram misturados — "
                 "`-m:1` no comando de testes corre um de cada vez"},
    CLASSLESS: {
        "en": "a failing test is named without its class, and its trace does not say which it is",
        "pt-BR": "um teste que falha vem sem o nome da classe, e o rasto dele não diz qual é"},
    NONE_FAILED: {
        "en": "the command failed and no test of it did",
        "pt-BR": "o comando falhou e nenhum teste dele falhou"},
    MANY: {
        "en": f"more than {_MOST} tests fail, too many to run again one by one",
        "pt-BR": f"falham mais de {_MOST} testes, demasiados para correr de novo um a um"},
    BASE: {
        "en": "the same tests could not be run there to the end",
        "pt-BR": "não deu para correr lá os mesmos testes até ao fim"},
}
class _Box(Protocol):
    def run(self, *, workspace: Workspace, command: str, timeout: int) -> tuple[int, str]: ...


@dataclass
class _Failure:
    name: str
    lines: list[str] = field(default_factory=list)


def _full_name(failure: _Failure) -> str:
    """The failure's name with its class, as the tool's filter takes it, or ""."""
    head = re.split(r"[ (]", failure.name, maxsplit=1)[0]
    if _FULL.fullmatch(head):
        return failure.name
    if not re.fullmatch(_IDENT, head):
        return ""
    frame = re.compile(_FRAME % re.escape(head))
    classes = {m[1] for line in failure.lines if (m := frame.match(line))}
    return f"{classes.pop()}.{failure.name}" if len(classes) == 1 else ""


def read(output: str) -> FailingTests:
    """The tests a failed `dotnet test` names, or why they cannot be told."""
    started: list[tuple[str, str]] = []
    ended: list[str] = []
    talking = counted = 0
    loud: list[_Failure] = []
    quiet: list[_Failure] = []
    #: how many of `loud` had been named when each project said it ended, and its framework
    closed: list[tuple[int, int, str]] = []
    for line in (output or "").splitlines():
        if _BROKEN.search(line):
            return FailingTests(unread=STOPPED)
        if got := _STARTED.match(line):
            started.append((got[1].rsplit("/", 1)[-1], got[2]))
        elif got := _ENDED.match(line):
            ended.append(got[2])
            counted += int(got[1])
            closed.append((len(loud), int(got[1]), got[3]))
        elif _ENDED_TALKING.match(line):
            talking += 1
        elif talking and started and (got := _COUNTED_TALKING.match(line)):
            counted += int(got[1])
            closed.append((len(loud), int(got[1]), started[-1][1]))
        elif got := _HAD_NONE.match(line):
            ended.append(got[1].rsplit("/", 1)[-1])
        elif got := _FAILED.match(line):
            loud.append(_Failure(got[1]))
        elif got := _QUIETLY.match(line):
            quiet.append(_Failure(got[1]))
        elif loud:
            loud[-1].lines.append(line)
    if not started or len(started) != len(ended) + talking or (
            not talking and Counter(name for name, _ in started) != Counter(ended)):
        return FailingTests(unread=STOPPED)
    if not counted:
        return FailingTests(unread=NONE_FAILED)
    found = loud or quiet
    if len(found) != counted:
        return FailingTests(unread=MIXED if loud else QUIET)
    if len(found) > _MOST:
        return FailingTests(unread=MANY)
    names = [_full_name(f) for f in found]
    if not all(names):
        return FailingTests(unread=CLASSLESS)
    if len(set(started)) > len({name for name, _ in started}):
        # THE SAME PROJECT RAN FOR TWO FRAMEWORKS: a test is then one per framework, and each
        # failure belongs to the project that ended next
        before = 0
        for upto, failed, framework in closed:
            if not loud or upto - before != failed:
                return FailingTests(unread=MIXED)
            names[before:upto] = [f"{n} [{framework}]" for n in names[before:upto]]
            before = upto
    seen: Counter[str] = Counter()
    out = []
    for name in names:
        seen[name] += 1  # one name twice is two failures, and one of them red there is one
        out.append(name if seen[name] == 1 else f"{name} #{seen[name]}")
    return FailingTests(names=sorted(out))


def _runs_it(command: str) -> bool:
    return re.search(r"(?:^|[\s;&|(])(?:\S*/)?dotnet\s+test\b", command or "") is not None


def of_a_gate(command: str, output: str) -> FailingTests | None:
    """What a failed gate's whole output says of its tests, or None for a gate that is not this
    tool's, by its command or by what it printed."""
    if not _runs_it(command) and not any(
            _ENDED.match(ln) or _STARTED.match(ln) for ln in (output or "").splitlines()):
        return None
    return read(output)


# ── the same command, for those tests alone ────────────────────────────────────────────────────

#: One word, or one thing that ends a command, as a shell reads them.
WORD = re.compile(
    r"""\d*>{1,2}(?:&\d+)?|&>{1,2}|&&|\|\||\n|[;&|()<`]"""
    r"""|(?:[^\s;&|()<>'"\\`]|\\.|'[^']*'|"(?:\\.|[^"\\])*")+""", re.DOTALL)
_ASSIGNS = re.compile(r"^[A-Za-z_]\w*=")
_PARALLEL = re.compile(r"^[-/](?:m|maxcpucount)(?::|$)", re.IGNORECASE)


def _segments(command: str) -> list[list[re.Match]] | None:
    """The words of each command a gate runs one after the other, or None when it does anything
    else with them: a pipe hides the exit code, and a shell of its own is not read here."""
    out: list[list[re.Match]] = [[]]
    for word in WORD.finditer(command):
        if word[0] in ("&&", ";", "\n"):
            out.append([])
        elif word[0] in ("||", "|", "&", "(", ")", "<", "`"):
            return None
        else:
            out[-1].append(word)
    return out


def narrowed(command: str, names: Iterable[str]) -> str:
    """`command` with each `dotnet test` of it asked for the tests `names` alone, or "" when that
    cannot be written. What it builds is built again: the checkout it runs on has nothing built."""
    segments = _segments(command)
    methods = sorted({m[0] for n in names if (m := _FULL.match(n))})
    asked = "|".join(f"FullyQualifiedName={m}" for m in methods)
    if not segments or not methods or len(asked) > _LONGEST:
        return ""
    edits: list[tuple[int, int, str]] = []
    narrowed_any = False
    for words in segments:
        texts = [w[0] for w in words]
        at = next((i for i, t in enumerate(texts) if not _ASSIGNS.match(t)), len(texts))
        if [t.rsplit("/", 1)[-1] for t in texts[at:at + 2]] != ["dotnet", "test"]:
            continue
        narrowed_any = True
        own, mine = texts.index("--") if "--" in texts else len(texts), asked
        for i in range(at + 2, own):
            flag, _, value = texts[i].replace(":", "=", 1).partition("=")
            if flag == "--filter":
                last = i if value else i + 1
                raw = texts[i][len("--filter="):] if value else texts[i + 1:i + 2] and texts[i + 1]
                if not raw or "$" in raw:
                    return ""
                mine = f"({shlex.split(raw)[0]})&({asked})"
                edits.append((words[i].start(), words[last].end(), ""))
            elif texts[i] in ("--no-build", "--no-restore"):
                edits.append((words[i].start(), words[i].end(), ""))
        alone = "" if any(_PARALLEL.match(t) for t in texts[at:own]) else " -m:1"
        here = words[at + 1].end()
        edits.append((here, here, f" --filter {shlex.quote(mine)}{alone}"))
    if not narrowed_any:
        return ""
    for start, end, text in sorted(edits, reverse=True):
        command = command[:start] + text + command[end:]
    return command if all(w not in command for w in (";", "\n")) else f"{{ {command}\n}}"


def red_on(box: _Box, ws: Workspace, ref: str, command: str, names: Iterable[str], *, timeout: int,
           scope: str = "") -> tuple[frozenset[str] | None, str]:
    """`(the tests among names that fail on ref, "")`, or `(None, why)` when it cannot be said. A
    test the base does not have runs nowhere there, and is not red on it."""
    from beeverforge.orchestrator.at_a_commit import run_at

    asked = narrowed(command, names)
    if not asked:
        return None, COMMAND
    with handed_to(box):
        ran = run_at(box, ws, ref, asked, timeout=timeout, scope=scope)
    if ran is None:
        return None, BASE
    rc, out = ran
    if rc == 0:
        return frozenset(), ""
    found = read(out)
    return (None, BASE) if found.unread else (frozenset(found.names), "")


# ── what is done with the names ────────────────────────────────────────────────────────────────

def is_named(test: str, criteria: str) -> bool:
    """Whether the card's criteria name this test, by its method or by its class."""
    full = _FULL.match(test)
    return full is not None and any(
        re.search(rf"(?<!\w){re.escape(part)}(?!\w)", criteria)
        for part in re.split(r"[.+]", full[0])[-2:])


def without(output: str, tests: Iterable[str]) -> str:
    """`output` with the lines of each failure named in `tests` cut out. One that fails for one
    framework and not for another is left: the half that is the card's is in the same words."""
    cut = set(tests)
    if not cut:
        return output
    methods = "|".join(re.escape(m[0].replace("+", ".")) for t in cut if (m := _FULL.match(t)))
    traces_one = re.compile(rf"^\s*(?:\d+\)\s+)?at (?:{methods or '(?!)'})\(")
    lines = output.splitlines()
    kept: list[str] = []
    i = 0
    while i < len(lines):
        if i == 0 or lines[i - 1].startswith("$ "):
            # THE FIRST LINES A GATE KEPT may be the end of a failure whose name was cut off: its
            # own trace still says whose they are
            end = i
            while end < len(lines) and not _FAILED.match(lines[end]) and not _NEXT.match(
                    lines[end]):
                end += 1
            if any(traces_one.match(line) for line in lines[i:end]):
                i = end
                continue
        quiet = _QUIETLY.match(lines[i])
        if quiet and quiet[1] in cut:
            i += 1
            continue
        loud = _FAILED.match(lines[i])
        end = i + 1
        if loud:
            while end < len(lines) and not _FAILED.match(lines[end]) and not _NEXT.match(
                    lines[end]):
                end += 1
            if _full_name(_Failure(loud[1], lines[i + 1:end])) in cut:
                i = end
                continue
        kept += lines[i:end]
        i = end
    return "\n".join(kept) + ("\n" if output.endswith("\n") else "")
