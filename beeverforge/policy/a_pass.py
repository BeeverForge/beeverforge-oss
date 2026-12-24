"""What a pass took from the tests and the checks it was to satisfy, read off ITS OWN difference.

WHY THE WHOLE CHANGE IS NOT ENOUGH. A pass is told "make it pass", and the cheapest way there is to
change what is passed: take an assertion out of a test the card itself added, drop a case, put a
check on an ignore list. Read against the base, the change may show none of it: the test was not
there before the card, and it still is. Read against what was there before the pass, it is the
first thing one sees. So a change the factory corrected is judged on both.

THE DIFFERENCE IS MEASURED FROM THE COMMIT THE CHANGE WAS FIRST READ AT, so it is all that was
written since, by every pass together: a second pass cannot clear what the first one took.

WHAT THE BASE DID IS NOT THE PASS'S. A pass that merges the moved base into the branch carries
everybody's work with it: a test the base itself took away was taken by nobody here. `Since` holds
the base's own movement and the change before and after, and a line counts as taken only when the
base did not take it, or when the base had it and the change did not lack it before.

IN DOUBT IT IS A PERSON'S. A line of a test that was there and is not there as it was is named,
whether it was an assertion or the number in one; a person reads it in a minute. What is ADDED to a
test is not, unless it stops the test from running.

PURE: unified diffs in (no renames: a test renamed out of sight is one taken away), facts out.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from beeverforge.contracts.criteria import is_a_test_path
from beeverforge.policy import loosened, switched_off

#: A file that decides what a test finds, beside the tests themselves: what it expects to read.
_EXPECTED = re.compile(r"(?:^|/)(?:fixtures|testdata|__fixtures__|__snapshots__)/|\.snap$",
                       re.IGNORECASE)
#: A file that decides WHICH tests run and how: anything written in it may switch one off.
_RUNS_THE_TESTS = re.compile(
    r"(?:^|/)(?:conftest\.py|(?:jest|vitest)\.setup\.\w+|setupTests\.\w+)$")
#: A file outside the pipeline that runs the project's checks: a step taken out of it is one gone.
_RUNS_CHECKS = re.compile(r"(?:^|/)(?:GNUmakefile|[Mm]akefile|[^/]+\.mk|package\.json|[Jj]ustfile|"
                          r"Taskfile\.ya?ml|noxfile\.py|tox\.ini|[^/]+\.(?:sh|ps1|cmd|bat))$")
#: A line whose going takes nothing from a test: blank, a comment, what it imports.
_TAKES_NOTHING = re.compile(r"^\s*(?:$|#(?!\[)|//|/\*|\*[\s/]|import\b|from\s+\S+\s+import\b|"
                            r"using\s+[\w.]+;|(?:const|let|var)\s.*\brequire\()")
#: A line that, added to a test that was there, keeps it from reaching what it asserts.
_STOPS_THE_TEST = re.compile(r"\bxfail\b|^\s*return\s*;?\s*$|\bif\s*\(?\s*(?:False|false|0)\b|"
                             r"\b(?:sys\.exit|os\._exit|process\.exit)\(")
_HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


@dataclass
class _Moved:
    """One file of a diff: the lines it lost and gained, and whether it was not there before."""

    lost: Counter = field(default_factory=Counter)
    gained: Counter = field(default_factory=Counter)
    came: bool = False


def _moved(diff: str) -> dict[str, _Moved]:
    """`{path: what moved in it}`. THE HUNK'S OWN COUNTS SAY WHERE IT ENDS: a removed line that
    begins with `-- ` reads as the header of another file to whoever goes by its first characters,
    and what follows it would be nobody's."""
    out: dict[str, _Moved] = {}
    here, old, new = _Moved(), 0, 0
    for raw in str(diff or "").split("\n"):
        if old > 0 or new > 0:
            if raw.startswith("-"):
                old -= 1
                here.lost[raw[1:].rstrip()] += 1
            elif raw.startswith("+"):
                new -= 1
                here.gained[raw[1:].rstrip()] += 1
            elif not raw.startswith("\\"):
                old, new = old - 1, new - 1
        elif counted := _HUNK.match(raw):
            old, new = int(counted[1] or 1), int(counted[2] or 1)
        elif raw.startswith("diff --git "):
            # `a/<path> b/<path>`, both the same path because no rename is asked for
            name = raw[len("diff --git "):]
            half = name[:(len(name) - 1) // 2].strip('"')
            here = out.setdefault(half[2:], _Moved())
        elif raw.startswith("new file mode"):
            here.came = True
    return out


@dataclass(frozen=True)
class Since:
    """What was written since the change was first read, as git says it. `passed`: from that commit
    to the one read now. When the base moved into the branch meanwhile, `base` is its own movement,
    and `before` and `now` are the change against the base it stood on then and now; else the three
    are empty."""

    passed: str
    base: str = ""
    before: str = ""
    now: str = ""


@dataclass(frozen=True)
class Taken:
    """What the passes took, each by the name a person is shown; and, for the questions asked
    elsewhere, the paths they touched and the lines they added."""

    tests: tuple[str, ...] = ()
    checks: tuple[str, ...] = ()
    paths: tuple[str, ...] = ()
    added: tuple[str, ...] = ()
    #: `path::row` for each way a pass switched a test off (`policy/switched_off.py`)
    switched: tuple[str, ...] = ()


def taken(since: Since) -> Taken:
    """What the passes of `since` took from the tests and the checks, and what they touched."""
    passed, base = _moved(since.passed), _moved(since.base)
    before, now = _moved(since.before), _moved(since.now)
    none = _Moved()
    # a file the card never changed, and that stands now as the base has it, is the base's
    ours = [p for p in {**passed, **{p: m for p, m in now.items() if p not in before}}
            if not (p in base and p not in now and p not in before)]
    tests, added, switched = [], [], []
    for path in ours:
        mine, was = passed.get(path) or now[path], base.get(path, none)
        lost = (mine.lost - was.lost) | (now.get(path, none).lost - before.get(path, none).lost)
        gained = mine.gained - was.gained
        added += gained.elements()
        if _RUNS_THE_TESTS.search(path):
            less = bool(lost or gained)
        elif mine.came and path not in base:
            less = False            # it was not there before, so nothing was taken from it
        else:
            less = bool((is_a_test_path(path) or _EXPECTED.search(path))
                        and _is_less_of_a_test(mine, lost, gained))
        if less:
            tests.append(path)
        if is_a_test_path(path):
            # a lost line is already named as `tests`: the row for it would say it twice
            switched += [f"{path}::{k}" for k in switched_off.found(
                path, gained, lost, new_file=mine.came and path not in base)
                if not (less and k == switched_off.ASSERTION_GONE.key)]
    theirs = set(_checks(since.base))
    checks = [c for c in _checks(since.passed) if c not in theirs]
    # `.gitattributes` can tell git to show no line of a file, to this reading and to the review
    checks += [f"`{p}`: it decides what is shown of a change to whoever reads it"
               for p in sorted(ours) if p.rpartition("/")[2] == ".gitattributes"]
    return Taken(tests=tuple(sorted(tests)), checks=tuple(checks), paths=tuple(sorted(ours)),
                 added=tuple(added), switched=tuple(switched))


def _is_less_of_a_test(moved: _Moved, lost: Counter, gained: Counter) -> bool:
    """Whether a test that was there is not there as it was."""
    if not (moved.lost or moved.gained):
        return True         # git shows no line of it, so what it held is not known
    return (any(not _TAKES_NOTHING.match(line) for line in lost)
            or any(_STOPS_THE_TEST.search(line) for line in gained))


def _checks(diff: str) -> list[str]:
    """What a diff loosens of the project's checks, and the checks it takes out of the files that
    run them outside the pipeline."""
    out = loosened.of_diff(diff)
    for f in loosened._files(diff):
        if _RUNS_CHECKS.search(f.path):
            out += loosened._pipeline(f)
    return list(dict.fromkeys(x.said() for x in out))


__all__ = ["Since", "Taken", "taken"]
