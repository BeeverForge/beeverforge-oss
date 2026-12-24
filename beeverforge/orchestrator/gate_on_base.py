"""A gate run again as it is written, on the base, to see whether it fails there too.

WHEN. `base_red` asks the base for the failing tests alone, which needs a command that runs the
test tool itself. A gate that does it some other way (`make test`, a script, a database started
first) could not be asked at all, and a card was blamed, and paid for, for what was red on the base
all along. Here the whole gate is run there, once a walk, and what it says is held against what it
said of the card: by the tests it names, or, where it names none, by its verdict and its lines.

IN THE CARD'S OWN TREE, STOOD ON THE BASE, and not in a checkout beside it: what the project's setup
installed is in that tree or points at it. In a checkout of its own a gate finds no interpreter, or
worse, imports the card's code and blames the base for it. The tree is stood back where it was on
every way out, with what the gates had left in it; a tree that is not is an error nobody may go on
from (`TreeNotPutBack`).

A CHANGE TO WHAT IS INSTALLED WOULD PASS FOR THE BASE BEING RED: a card that moves a library breaks
the same tests on the base, with that library still installed. So for such a card (`installs`) the
project's setup is run on the base before the gate, and on the card again after it. What a setup
does not take out stays installed for both.

UNKNOWN IS NEVER "THE BASE'S". A base that could not be stood on, a gate that did not finish there
or that stopped before it named a test: each is a reason (`WHY`), said on the card when it stops.
"""

from __future__ import annotations

import logging
import re
import shlex
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Protocol

from beeverforge.adapters.credential.package_feeds import handed_to
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.timeouts import timed_out
from beeverforge.orchestrator.errors import SetupFailed
from beeverforge.orchestrator.validation import could_not_run

log = logging.getLogger("beeverforge.gate_on_base")

#: The most one gate may take on the base, whatever its own budget is.
LONGEST = 1200

#: What stands for a gate that named no test, where the tests would stand.
WHOLE = "check:"

CHECKOUT, SLOW, ELSEWHERE, CUT, RERUN, INSTALLED, SETUP, BROKE = (
    "checkout", "slow", "elsewhere", "cut", "rerun", "installed", "setup", "broke")

#: WHAT A PERSON READS when nobody could say whether the base fails too.
WHY = {
    CHECKOUT: {
        "en": "the line as it was before this change could not be prepared to run the check on",
        "pt-BR": "não deu para preparar a linha como estava antes desta mudança para executar "
                 "lá a verificação"},
    SLOW: {
        "en": "the same check did not finish there in the time it is given",
        "pt-BR": "a mesma verificação não terminou lá no tempo que tem"},
    ELSEWHERE: {
        "en": "the same check fails there too, and stops before it says which tests",
        "pt-BR": "a mesma verificação também falha lá, e para antes de dizer que testes são"},
    CUT: {
        "en": "the check says that more tests fail than it names",
        "pt-BR": "a verificação diz que falham mais testes do que os que nomeia"},
    RERUN: {
        "en": "the same tests could not be run there to the end",
        "pt-BR": "não deu para executar lá os mesmos testes até o fim"},
    INSTALLED: {
        "en": "this audit reads what is installed here, and what was installed before this "
              "change is not here to be read",
        "pt-BR": "esta auditoria lê o que está instalado aqui, e o que estava instalado antes "
                 "desta mudança não está aqui para ser lido"},
    SETUP: {
        "en": "this change alters what is installed, and what was installed before it could not be "
              "put in to run the check on",
        "pt-BR": "esta mudança altera o que é instalado, e não deu para instalar o que havia antes "
                 "dela para executar lá a verificação"},
    BROKE: {
        "en": "the comparison itself broke, and the factory's log says how",
        "pt-BR": "a própria comparação falhou, e o registro da fábrica diz como"},
}
_SAID = {
    "en": "Nobody knows whether `{base}` fails this too: {why}. So it counts as this card's.",
    "pt-BR": "Ninguém sabe se `{base}` também falha nisto: {why}. Por isso conta como deste "
             "cartão.",
}


class TreeNotPutBack(RuntimeError):
    """The card's tree could not be stood back on its own commit: nothing may go on from it."""


class _Box(Protocol):
    def run(self, *, workspace: Workspace, command: str, timeout: int) -> tuple[int, str]: ...


def said(why: str, *, base: str, language: str | None = None) -> str:
    """Why nobody knows whether the base is red, in the reader's language, or "" for no reason."""
    from beeverforge.orchestrator import dotnet_tests
    from beeverforge.product.voice import _pick

    words = {**dotnet_tests.WHY, **WHY}.get(why)
    return _pick(_SAID, language).format(base=base, why=_pick(words, language)) if words else ""


def named(what: str, language: str | None = None) -> str:
    """One thing the base is red on, as a person reads it: a test, an advisory, or a whole check."""
    from beeverforge.product.voice import _pick

    plain = what.replace("`", "'")
    if not plain.startswith(WHOLE):
        return f"`{plain}`"
    return _pick({"en": "the check `{n}`", "pt-BR": "a verificação `{n}`"}, language).format(
        n=plain.removeprefix(WHOLE))


#: How many of them a sentence names; the rest are counted.
_SAID_AT_MOST = 3


def several(what, language: str | None = None) -> str:
    """Everything the base is red on, as part of a sentence."""
    from beeverforge.product.voice import _pick

    every = list(dict.fromkeys(what))
    shown = ", ".join(named(w, language) for w in every[:_SAID_AT_MOST])
    more = len(every) - _SAID_AT_MOST
    return shown + (_pick({"en": " and {n} more", "pt-BR": " e mais {n}"}, language).format(n=more)
                    if more > 0 else "")


# ── the run ─────────────────────────────────────────────────────────────────────────────────────

_GIT_DIR = '"$(git rev-parse --absolute-git-dir)'
#: A PYTHON THAT RAN ON ONE TREE LEAVES BYTECODE THAT THE OTHER'S MAY READ: two versions of a file
#: of one size, written in one second, are one file to it. The base's goes to a folder of its own.
_OWN_BYTECODE = f"export PYTHONPYCACHEPREFIX={_GIT_DIR}/base-gate\""
_UNTRACKED = "git -c core.quotePath=false ls-files -o --exclude-standard | LC_ALL=C sort"
_COMMIT = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$", re.M)


def ask(box: _Box, ws: Workspace, command: str) -> str | None:
    """What git answers in the box, or None when it did not."""
    try:
        rc, out = box.run(workspace=ws, command=command, timeout=120)
    except Exception as exc:  # a box that does not answer said nothing
        rc, out = 1, str(exc)
    if rc != 0:
        log.warning("`%s` did not answer in the box (%s)", command[:80],
                    " ".join((out or "").split())[:160])
        return None
    return out or ""


#: The files a project's dependencies and its build are written in, by name.
_INSTALLS = re.compile(
    r"(?:^|/)(?:(?:requirements|constraints|Pipfile|Dockerfile)[^/]*|pyproject\.toml|"
    r"setup\.(?:py|cfg)|environment\.ya?ml|[^/]*[.-]lock(?:\.(?:json|ya?ml))?|package\.json|"
    r"npm-shrinkwrap\.json|composer\.json|[^/]*\.(?:\w+proj|props|targets|slnx?|gemspec|mk|sh)|"
    r"global\.json|nuget\.config|packages\.config|go\.(?:mod|sum|work)|Cargo\.toml|Gemfile|"
    r"pom\.xml|[^/]*\.gradle(?:\.kts)?|Makefile|\.nvmrc|\.[a-z]+-versions?)$", re.I)


def installs(box: _Box, ws: Workspace, ref: str, setup: Iterable[str], *, to: str = "HEAD") -> bool:
    """Whether what the project installs may differ between `ref` and `to`: a file a setup is known
    to read, or one that its own commands name. True when git could not say."""
    changed = ask(box, ws, f"git -c core.quotePath=false diff --name-only {shlex.quote(ref)} "
                           f"{shlex.quote(to)}")
    if changed is None:
        return True
    commands = " ".join(setup)
    return any(_INSTALLS.search(path) or path.rsplit("/", 1)[-1] in commands
               for path in changed.splitlines() if path.strip())


def _put_back(box: _Box, ws: Workspace, stood: str, tip: str, kept: str) -> None:
    """The tree as the gates left it: on its own branch and commit, with the files they had changed
    changed again, and without the new ones the base's run made."""
    back = (f"git checkout -q -f {shlex.quote(stood)} && "
            f"test \"$(git rev-parse HEAD)\" = {shlex.quote(tip)}")
    if ask(box, ws, back) is None and ask(box, ws, back) is None:
        raise TreeNotPutBack(
            f"the card's tree could not be stood back on {tip[:12]} after a check was run on the "
            f"base in it, so nothing goes on from it")
    if kept and ask(box, ws, f"git stash apply -q {kept}") is None:
        log.warning("what the gates had left in the tree could not be put back; the commit is "
                    "whole")
    ask(box, ws, f"{_UNTRACKED} | LC_ALL=C comm -13 {_GIT_DIR}/base-gate-before\" - | "
                  f"while IFS= read -r f; do rm -f -- \"$f\"; done; "
                  f"rm -rf {_GIT_DIR}/base-gate\" {_GIT_DIR}/base-gate-before\"")


def run(box: _Box, ws: Workspace, ref: str, command: str, *, timeout: int,
        prepare: Callable[[], None] | None = None) -> tuple[tuple[int, str] | None, str]:
    """`((exit code, output), "")` of the gate `command` with the tree standing on `ref`, or
    `(None, why)`. `prepare` installs what the tree it stands on asks for: it is run on `ref` before
    the gate and on the card after it. Raises `TreeNotPutBack` when the card's tree is not whole
    again, or what it installs is not."""
    stood = (ask(box, ws, "git symbolic-ref -q --short HEAD || git rev-parse HEAD") or "").strip()
    tip = (ask(box, ws, "git rev-parse HEAD") or "").strip()
    if not stood or not _COMMIT.fullmatch(tip):
        return None, CHECKOUT
    # a commit of what the gates changed and nobody committed; it touches neither tree nor index
    left = ask(box, ws, "git -c user.name=gate -c user.email=gate@localhost stash create")
    if left is None or ask(box, ws, f"{_UNTRACKED} > {_GIT_DIR}/base-gate-before\"") is None:
        return None, CHECKOUT
    kept = (_COMMIT.findall(left) or [""])[-1]
    try:
        if ask(box, ws, f"git checkout -q -f --detach {shlex.quote(ref)}") is None:
            return None, CHECKOUT
        if prepare is not None:
            try:
                prepare()
            except SetupFailed as exc:
                log.warning("what the base installs could not be put in (%s)", str(exc)[:160])
                return None, SETUP
        try:
            with handed_to(box):
                rc, out = box.run(workspace=ws, command=f"{_OWN_BYTECODE}\n{command}",
                                  timeout=timeout)
        except Exception as exc:  # a box that dies or stops it: unknown, never an answer
            log.warning("a gate could not be run on the base (%s)", str(exc)[:160])
            return None, SLOW if isinstance(exc, TimeoutError) else RERUN
    finally:
        _put_back(box, ws, stood, tip, kept)
        if prepare is not None:
            try:
                prepare()
            except SetupFailed as exc:
                raise TreeNotPutBack("what the card installs could not be put in again after a "
                                     "check was run on the base, so nothing goes on from it"
                                     ) from exc
    if timed_out(rc, out):
        return None, SLOW
    return (None, RERUN) if could_not_run(rc, out) else ((rc, out or ""), "")


# ── what two outputs of one gate say, when neither names a test ─────────────────────────────────

_COLOUR = re.compile(r"(?:\x1b|\^\[)\[[0-9;]*[A-Za-z]")
#: HOW MANY FAILED IS WHAT IT SAYS; every other number (a duration, a seed, a count of files) is
#: different in two runs of one thing.
_COUNT = re.compile(r"\b(\d+)(?=\s+(?:failed|failures?|failing|errors?|problems?|issues?|"
                    r"violations?|warnings?)\b)|(?<=\bfailed:)\s*(\d+)|(?<=\bfailures:)\s*(\d+)|"
                    r"(?<=\berrors:)\s*(\d+)", re.I)
_VARIES = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|\b(?=\w*\d)[0-9a-f]{7,64}\b|"
                     r"/tmp/\S+|\d+", re.I)
#: A LINE THAT SAYS A THING PASSED, or how far a run is, is no failure of anybody's.
_NO_FAILURE = re.compile(r"^\s*(?:(?:ok|pass(?:ed|es)?)\b|[✓✔√]|--- PASS|=== |.*\.\.\. ok$|"
                         r"(?-i:.*\bPASSED\b)|[.FEsSxX]+\s*(?:\[\s*\d+%\])?$)", re.I)
#: How the tools that are not read test by test name one that failed.
_A_NAME = re.compile(r"^\s*(?:--- FAIL: (?P<go>\S+)(?: \([\d.]+s\))?|"
                     r"test (?P<cargo>\S+) \.\.\. FAILED|"
                     r"● (?P<jest>\S.*\S)|not ok \d+ -? ?(?P<tap>\S.*)|[✕✖×] (?P<mark>\S.*?)"
                     r"(?: \(\d+ ?m?s\))?|FAIL:?\s+(?P<file>\S+))\s*$")
_NAMES_SHOWN = 8


def _normal(line: str) -> str:
    line = _COLOUR.sub("", line).strip()
    kept = _COUNT.sub(lambda m: " " + "".join(chr(ord("a") + int(d))
                                              for d in m[0].strip()) + "#", line)
    return " ".join(_VARIES.sub("0", kept).split())


def only_of_the_card(card: str, base: str) -> str:
    """The lines of `card` that `base` does not have, as they were printed: "" when the base says
    all of it. Lines are counted, so a second failure in the same words is seen."""
    there = Counter(_normal(line) for line in base.splitlines())
    mine = []
    for line in card.splitlines():
        told = _normal(line)
        if not told or _NO_FAILURE.match(_COLOUR.sub("", line)):
            continue
        if there[told] > 0:
            there[told] -= 1
        else:
            mine.append(line)
    return "\n".join(mine)


def failures_named(name: str, output: str) -> tuple[str, ...]:
    """What the gate `name` failed on, for a person: the first names its tool wrote, else the check
    as a whole."""
    found = [next(g for g in m.groups() if g) for line in output.splitlines()
             if (m := _A_NAME.match(_COLOUR.sub("", line)))]
    return tuple(dict.fromkeys(found))[:_NAMES_SHOWN] or (f"{WHOLE}{name}",)
