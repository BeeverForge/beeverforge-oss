"""The spellings of a test switched off, read from the lines a correction ADDED to a test file.

A correction told to "make it pass" may switch the test off instead. A merge the factory makes
after a correction must not hang on that, so each spelling below leaves the merge to a person.

THIS LIST IS A HELP, NOT THE RULE. The rule is the new review's own reading of the whole change;
a spelling that is not here is still seen by that review. A word inside a string or a comment is
not a spelling: the line is cleared of both before it is read (one line at a time, so a string that
runs over several lines is not followed).

WHAT IS NOT SEEN, because one line does not say it: an attribute written over two lines
(`[Fact(` and then `Skip = "…")]`), a call written over two lines (`it` and then `.skip(…)`, or
`it(` with `.only` on the next line), conditional compilation other than `#if false` (a symbol that
is never defined), a test renamed so that its runner no longer collects it, and a line that a
runner reads from a configuration file. The new review reads those.

PURE: the lines in, the names of the rows out. One row a spelling, with the words a person reads.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

PY, NET, JS, GO, JAVA = "py", "net", "js", "go", "java"
_KINDS = {".py": PY, ".cs": NET, ".vb": NET, ".fs": NET, ".js": JS, ".jsx": JS, ".ts": JS,
          ".tsx": JS, ".mjs": JS, ".cjs": JS, ".mts": JS, ".cts": JS, ".go": GO, ".java": JAVA,
          ".kt": JAVA}


@dataclass(frozen=True)
class Row:
    """One spelling: where it is written, what it looks like, and what a person reads."""

    key: str
    kinds: tuple[str, ...]
    spelling: str
    pattern: re.Pattern
    words: dict[str, str]

    @property
    def en(self) -> str:
        return self.words["en"]

    @property
    def pt(self) -> str:
        return self.words["pt-BR"]


def _row(key: str, kinds: tuple[str, ...], spelling: str, pattern: str,
         words: dict[str, str]) -> Row:
    return Row(key, kinds, spelling, re.compile(pattern), words)


_ANY = (PY, NET, JS)
ROWS: tuple[Row, ...] = (
    _row("py-skip-call", (PY,), "pytest.skip(",
         r"\bpytest\.skip\(",
         {"en": "a correction switched off the test: it skips it with `pytest.skip(`",
          "pt-BR": "a correção desligou o teste: mandou pular com `pytest.skip(`"}),
    _row("py-mark-skip", (PY,), "@pytest.mark.skip",
         r"@pytest\.mark\.skip\b(?!if)",
         {"en": "a correction switched off the test: it marked it `@pytest.mark.skip`",
          "pt-BR": "a correção desligou o teste: marcou com `@pytest.mark.skip`"}),
    _row("py-mark-skipif", (PY,), "@pytest.mark.skipif",
         r"@pytest\.mark\.skipif\b",
         {"en": "a correction switched off the test: it marked it `@pytest.mark.skipif`",
          "pt-BR": "a correção desligou o teste: marcou com `@pytest.mark.skipif`"}),
    _row("py-mark-xfail", (PY,), "@pytest.mark.xfail",
         r"@pytest\.mark\.xfail\b|\bpytest\.xfail\(",
         {"en": "a correction switched off the test: it made a failure of it expected (`xfail`)",
          "pt-BR": "a correção desligou o teste: tornou a falha dele esperada (`xfail`)"}),
    _row("py-pytestmark", (PY,), "pytestmark = pytest.mark.skip…",
         r"^\s*pytestmark\s*=.*\bpytest\.mark\.(?:skip|skipif|xfail)\b",
         {"en": "a correction switched off every test of the file with "
               "`pytestmark = pytest.mark.skip…`",
          "pt-BR": "a correção desligou todos os testes do arquivo com "
                    "`pytestmark = pytest.mark.skip…`"}),
    _row("py-importorskip", (PY,), "pytest.importorskip(",
         r"\bpytest\.importorskip\(",
         {"en": "a correction switched off the test: `pytest.importorskip(` skips it when a module "
          "is missing",
          "pt-BR": "a correção desligou o teste: `pytest.importorskip(` pula quando falta "
                    "um módulo"}),
    _row("py-raise-skiptest", (PY,), "raise SkipTest",
         r"\braise\b.*\bSkipTest\b",
         {"en": "a correction switched off the test: it raises `SkipTest`",
          "pt-BR": "a correção desligou o teste: levanta `SkipTest`"}),
    _row("py-unittest-skip", (PY,), "unittest.skip",
         r"\bunittest\.skip\w*",
         {"en": "a correction switched off the test: it marked it `unittest.skip`",
          "pt-BR": "a correção desligou o teste: marcou com `unittest.skip`"}),
    _row("py-skiptest-call", (PY,), "self.skipTest(",
         r"\bself\.skipTest\(",
         {"en": "a correction switched off the test: it calls `self.skipTest(`",
          "pt-BR": "a correção desligou o teste: chama `self.skipTest(`"}),
    _row("return-first", _ANY, "return",
         r"^\s*return(?:\s+None)?\s*;?\s*$",
         {"en": "a correction switched off the test: it added a bare `return`, so the test ends "
          "before it checks anything",
          "pt-BR": "a correção desligou o teste: acrescentou um `return` solto, e o teste termina "
          "antes de verificar qualquer coisa"}),
    _row("net-ignore", (NET,), "[Ignore…]",
         r"\[[^\]]*\bIgnore\b",
         {"en": "a correction switched off the test: it marked it `[Ignore…]`",
          "pt-BR": "a correção desligou o teste: marcou com `[Ignore…]`"}),
    _row("net-fact-skip", (NET,), "[Fact(Skip = …)]",
         r"\[\s*Fact\s*\([^\]]*\bSkip\s*=",
         {"en": "a correction switched off the test: it gave `[Fact(Skip = …)]`",
          "pt-BR": "a correção desligou o teste: colocou `[Fact(Skip = …)]`"}),
    _row("net-theory-skip", (NET,), "[Theory(Skip = …)]",
         r"\[\s*Theory\s*\([^\]]*\bSkip\s*=",
         {"en": "a correction switched off the test: it gave `[Theory(Skip = …)]`",
          "pt-BR": "a correção desligou o teste: colocou `[Theory(Skip = …)]`"}),
    _row("net-inconclusive", (NET,), "Assert.Inconclusive(",
         r"\bAssert\.Inconclusive\(",
         {"en": "a correction switched off the test: `Assert.Inconclusive(` ends it "
               "without a verdict",
          "pt-BR": "a correção desligou o teste: `Assert.Inconclusive(` o encerra sem veredito"}),
    _row("net-assert-ignore", (NET,), "Assert.Ignore(",
         r"\bAssert\.Ignore\(",
         {"en": "a correction switched off the test: it calls `Assert.Ignore(`",
          "pt-BR": "a correção desligou o teste: chama `Assert.Ignore(`"}),
    _row("net-skip-if", (NET,), "Skip.If(",
         r"\bSkip\.(?:If|IfNot)\(",
         {"en": "a correction switched off the test: it calls `Skip.If(`",
          "pt-BR": "a correção desligou o teste: chama `Skip.If(`"}),
    _row("js-it-skip", (JS,), "it.skip(",
         r"\bit\.skip\(",
         {"en": "a correction switched off the test: it wrote `it.skip(`",
          "pt-BR": "a correção desligou o teste: escreveu `it.skip(`"}),
    _row("js-test-skip", (JS,), "test.skip(",
         r"\btest\.skip\(",
         {"en": "a correction switched off the test: it wrote `test.skip(`",
          "pt-BR": "a correção desligou o teste: escreveu `test.skip(`"}),
    _row("js-describe-skip", (JS,), "describe.skip(",
         r"\bdescribe\.skip\(",
         {"en": "a correction switched off a group of tests: it wrote `describe.skip(`",
          "pt-BR": "a correção desligou um grupo de testes: escreveu `describe.skip(`"}),
    _row("js-xit", (JS,), "xit(",
         r"\bxit\(",
         {"en": "a correction switched off the test: it wrote `xit(`",
          "pt-BR": "a correção desligou o teste: escreveu `xit(`"}),
    _row("js-xdescribe", (JS,), "xdescribe(",
         r"\bxdescribe\(",
         {"en": "a correction switched off a group of tests: it wrote `xdescribe(`",
          "pt-BR": "a correção desligou um grupo de testes: escreveu `xdescribe(`"}),
    _row("js-test-todo", (JS,), "test.todo(",
         r"\btest\.todo\(",
         {"en": "a correction switched off the test: it turned it into `test.todo(`",
          "pt-BR": "a correção desligou o teste: transformou em `test.todo(`"}),
)
MORE: tuple[Row, ...] = (
    _row('js-only', (JS,), 'it.only(',
         r"\b(?:it|test|describe)\.only\b|\b(?:fit|fdescribe)\(",
         {"en": 'a correction switched off the test: it wrote `.only(`, so every '
               'other test of the run is left out',
          "pt-BR": 'a correção desligou o teste: escreveu `.only(`, e todos os '
                   'outros testes da execução ficam de fora'}),
    _row('js-skip-more', (JS,), 'it.skip.each(, test.fixme(, it.skipIf(, it.todo(',
         r"\b(?:it|test|describe)\.(?:skip\.\w+|skipIf|fixme|todo|runIf)\b",
         {"en": 'a correction switched off the test: it wrote `skip.each`, '
               '`skipIf`, `fixme` or `todo`',
          "pt-BR": 'a correção desligou o teste: escreveu `skip.each`, `skipIf`, '
                   '`fixme` ou `todo`'}),
    _row('py-param-marks', (PY,), 'marks=pytest.mark.skip',
         r"\bmarks?\s*=.*\b(?:pytest\.)?mark\.(?:skip|skipif|xfail)\b|@mark\.(?:skip|skipif|xfail)\b",
         {"en": 'a correction switched off the test: it marked a case `skip`, '
               '`skipif` or `xfail` through `marks=` or `@mark.`',
          "pt-BR": 'a correção desligou o teste: marcou um caso com `skip`, `skipif`'
                   ' ou `xfail` por `marks=` ou `@mark.`'}),
    _row('py-not-collected', (PY,), '__test__ = False, collect_ignore',
         r"^\s*__test__\s*=\s*False\b|\bcollect_ignore(?:_glob)?\s*=|\bitems\[:\]\s*=|"
         r"\bitems\.clear\(\)",
         {"en": 'a correction switched off the test: it told the runner not to '
               'collect it (`__test__ = False`, `collect_ignore`, or items '
               'removed in a hook)',
          "pt-BR": 'a correção desligou o teste: disse ao executor para não coletá-'
                   'lo (`__test__ = False`, `collect_ignore`, ou itens removidos em '
                   'um hook)'}),
    _row('net-explicit', (NET,), '[Explicit]',
         r"\[\s*Explicit\b",
         {"en": 'a correction switched off the test: it marked it `[Explicit]`, '
               'which a run never takes',
          "pt-BR": 'a correção desligou o teste: marcou com `[Explicit]`, que uma '
                   'execução nunca pega'}),
    _row('net-assert-skip', (NET,), 'Assert.Skip(',
         r"\bAssert\.Skip(?:When|Unless)?\(",
         {"en": 'a correction switched off the test: it calls `Assert.Skip(`',
          "pt-BR": 'a correção desligou o teste: chama `Assert.Skip(`'}),
    _row('net-if-false', (NET,), '#if false',
         r"^\s*#\s*if\s+(?:false|0)\b",
         {"en": 'a correction switched off the test: it wrapped it in `#if false`',
          "pt-BR": 'a correção desligou o teste: envolveu em `#if false`'}),
    _row('net-skip-in-list', (NET,), '[Trait(…), Fact(Skip = …)]',
         r"\[[^\]]*\b(?:Fact|Theory)\s*\([^\]]*\bSkip\s*=",
         {"en": 'a correction switched off the test: it gave `Skip =` to a `Fact`'
               ' or `Theory` written among other attributes',
          "pt-BR": 'a correção desligou o teste: colocou `Skip =` em um `Fact` ou '
                   '`Theory` escrito entre outros atributos'}),
    _row('go-skip', (GO,), 't.Skip(',
         r"\b\w+\.Skip(?:f|Now)?\(",
         {"en": 'a correction switched off the test: it calls `t.Skip(`',
          "pt-BR": 'a correção desligou o teste: chama `t.Skip(`'}),
    _row('java-disabled', (JAVA,), '@Disabled',
         r"@(?:Disabled|Ignore)\b",
         {"en": 'a correction switched off the test: it marked it `@Disabled` or '
               '`@Ignore`',
          "pt-BR": 'a correção desligou o teste: marcou com `@Disabled` ou `@Ignore`'}),
)
ROWS = ROWS + MORE
#: Not a pattern on an added line: an assertion that left the file, or was turned into a comment.
ASSERTION_GONE = Row(
    "assertion-gone", _ANY, "assertion removed or commented out", re.compile(r"(?!)"),
    {"en": "a correction took an assertion out of the test, or turned it into a comment",
     "pt-BR": "a correção tirou uma verificação do teste, ou a transformou em comentário"})
_BY_KEY = {r.key: r for r in (*ROWS, ASSERTION_GONE)}
_ASSERTS = re.compile(r"\bassert\b|\bAssert\.|\bexpect\(|\.should\b|\bself\.assert\w*\(")


def _cleared(line: str, kind: str | None) -> str:
    """The line with its strings emptied and its comment cut off."""
    out, i, n = [], 0, len(line)
    if line.lstrip().startswith(("/*", "*")) and kind != PY:
        return ""
    while i < n:
        c = line[i]
        if c == "#" and kind == PY:
            break
        if c == "/" and line[i:i + 2] == "//" and kind != PY:
            break
        if c in "\"'`":
            triple = kind == PY and line[i:i + 3] in ('"""', "'''")
            quote = line[i:i + 3] if triple else c
            j = i + len(quote)
            while j < n and not line.startswith(quote, j):
                j += 2 if line[j] == "\\" else 1
            out.append(quote * 2 if triple else c * 2)
            i = j + len(quote)
            continue
        out.append(c)
        i += 1
    return "".join(out)


def kind_of(path: str) -> str | None:
    dot = path.rfind(".")
    return _KINDS.get(path[dot:].lower()) if dot >= 0 else None


def found(path: str, gained: Counter, lost: Counter, new_file: bool = False) -> list[str]:
    """The keys of the rows a correction's lines for one test file spell, each once. In a file the
    card itself wrote nothing was there to lose, so a bare `return` and a lost assertion are not
    read; a skip is."""
    kind = kind_of(path)
    keys: list[str] = []
    code = [(_cleared(line, kind), n) for line, n in gained.items()]
    for row in ROWS:
        if (kind in row.kinds) and any(row.pattern.search(text) for text, _ in code):
            keys.append(row.key)
    asserts_now = Counter({line: n for line, n in gained.items()
                           if _ASSERTS.search(_cleared(line, kind))})
    asserts_before = Counter({line: n for line, n in lost.items()
                              if _ASSERTS.search(_cleared(line, kind))})
    if asserts_before - asserts_now:
        keys.append(ASSERTION_GONE.key)
    return [k for k in keys if not (new_file and k in ("return-first", ASSERTION_GONE.key))]


def said(item: str, language: str | None) -> str:
    """`path::key` as a person reads it, in their language (English when it is not Portuguese)."""
    path, _, key = item.rpartition("::")
    row = _BY_KEY.get(key)
    if row is None:
        return item
    words = row.pt if str(language or "").lower().startswith("pt") else row.en
    return f"{path}: {words}"


__all__ = ["ASSERTION_GONE", "ROWS", "Row", "found", "kind_of", "said"]
