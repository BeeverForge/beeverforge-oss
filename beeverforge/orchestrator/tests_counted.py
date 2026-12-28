"""How many tests a check ran and how they ended, read from its tool's final summary.

Text in, counts out. Each pattern is the whole of a summary line as the tool writes it, so a
sentence that mentions "3 passed" is not one. Output with no such line says nothing (None).
"""

from __future__ import annotations

import re

from beeverforge.contracts.run import CountedTests

_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")

_OUTCOME = (r"\d+ (?:failed|passed|skipped|deselected|xfailed|xpassed|warnings?|errors?|rerun"
            r"|subtests passed|subtests failed)")
_SAID = rf"(?:{_OUTCOME}(?:, {_OUTCOME})*|no tests ran)"
_TOOK = r" in \d+(?:\.\d+)?s(?: \([^()]*\d:\d\d:\d\d\))?"
#: `=== 3 failed, 120 passed in 12.34s ===`, and the quiet form with no rule around it
_PYTEST = re.compile(rf"^(?:=+ (?P<ruled>{_SAID}){_TOOK} =+|(?P<quiet>{_SAID}){_TOOK})$")
#: pytest's `report_collect`: the parts after the count are each printed only when not zero, and
#: `selected` only when some were deselected
_COLLECTED = re.compile(r"^(?:collecting \.\.\. )?collected (\d+) items?"
                        r"((?: / \d+ (?:errors?|deselected|skipped|selected))*)$")
_DOTNET = re.compile(r"^(?:Passed|Failed|Skipped)!\s+-\s+Failed:\s*(\d+), Passed:\s*(\d+), "
                     r"Skipped:\s*(\d+), Total:\s*(\d+), Duration: ")
_JEST = re.compile(r"^Tests:\s+((?:\d+ (?:failed|skipped|todo|passed), )*)(\d+) total$")
_VITEST_ONE = r"\d+ (?:failed|passed|skipped|todo)"
_VITEST = re.compile(rf"^Tests\s+({_VITEST_ONE}(?: \| {_VITEST_ONE})*) \((\d+)\)$")


def read(output: str) -> CountedTests | None:
    """The counts of the LAST summary in `output`, or None when there is none. The lines `dotnet
    test` writes, one per test assembly, are added up."""
    lines = [line.strip() for line in _ANSI.sub("", output or "").splitlines()]
    found: CountedTests | None = None
    dotnet: list[tuple[int, ...]] = []
    collected: dict[str, int] | None = None
    for line in lines:
        if m := _COLLECTED.match(line):
            collected = {"items": int(m.group(1)), **_by_word(m.group(2))}
        elif m := _PYTEST.match(line):
            found = _pytest(m.group("ruled") or m.group("quiet"), collected)
            collected = None
        elif m := _DOTNET.match(line):
            dotnet.append(tuple(int(n) for n in m.groups()))
            failed, passed, skipped, total = (sum(column) for column in zip(*dotnet, strict=True))
            found = CountedTests(tool="dotnet", collected=total, passed=passed, failed=failed,
                                 skipped=skipped)
        elif m := _JEST.match(line):
            found = _javascript("jest", m.group(1), int(m.group(2)))
        elif m := _VITEST.match(line):
            found = _javascript("vitest", m.group(1), int(m.group(2)))
    return found


def _by_word(said: str) -> dict[str, int]:
    return {word: int(n) for n, word in re.findall(r"(\d+) ([a-z]+(?: (?:passed|failed))?)", said)}


def _pytest(said: str, collected: dict[str, int] | None) -> CountedTests:
    """The summary's counts, with what the collection line said when there was one."""
    # an outcome the summary leaves out is one it had none of
    n = _by_word(said)
    line = n if collected is None else collected
    return CountedTests(tool="pytest", deselected=line.get("deselected"),
                        collected=None if collected is None
                        else collected.get("selected", collected["items"]),
                        passed=n.get("passed", 0),
                        failed=n.get("failed", 0), skipped=n.get("skipped", 0),
                        errors=n.get("error", 0) + n.get("errors", 0))


def _javascript(tool: str, said: str, total: int) -> CountedTests:
    n = _by_word(said)
    return CountedTests(tool=tool, collected=total, passed=n.get("passed", 0),
                        failed=n.get("failed", 0), skipped=n.get("skipped", 0))
