"""A bound that cuts has a name, and `docs/reference/limits.md` says what happens at it (#1298).

WHAT THIS HOLDS. The package cuts texts and lists at numbers chosen while the code was written, and
when real work met one, nobody could say which number it was or that there was one. The page lists
them; this file keeps the page true, and keeps a new one from arriving without a name.

WHAT IT READS IS THE CODE, as a tree: a slice whose bound is a bare number (`text[:4000]`,
`log[-6000:]`), outside a log line. ONLY PAST 300 (`SHORT`), which is how long an error is quoted
here (`str(exc)[:300]`): a guard that stopped each of those would be switched off. The number is
measured. Past 200, 14 of the 46 pull requests open on 2026-12-19 would have been stopped, nearly
all for a quoted error; past 300, one, and 11 of the 239 commits that touch the package among the
last 300 of `main`. So #1283's own bound, 150 characters of an error, is under what this sees.

WHAT IT CANNOT SEE: a bound on how often or how long (`for _ in range(3)`, `timeout=60`), where a
number that stops work and a number that only counts look alike; and a list cut to a few items
(`found[:5]`), which is written as a short commit id is (`sha[:7]`).
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "beeverforge"
PAGE = ROOT / "docs" / "reference" / "limits.md"

#: A cut this short is one line of somebody's words in a sentence, not content (see above).
SHORT = 300
#: The share of the code's named cuts that may be on neither list of the page: the page must not
#: stop the pull request that adds one, and is no inventory once more than this are missing.
MAY_BE_MISSING = 0.10

#: How many cuts past `SHORT` each file still writes as a bare number. It only goes down: name the
#: bound, give it a row in the page, and lower the number here.
UNNAMED = {
    "actions/catalog.py": 3, "adapters/agent/base.py": 1, "adapters/agent/claude_code.py": 1,
    "adapters/agent/codex.py": 2, "adapters/agent/kimi.py": 3, "adapters/agent/opencode.py": 4,
    "adapters/azure_devops.py": 1, "adapters/forge/azure_devops.py": 1,
    "adapters/forge/github.py": 1, "adapters/forge/local.py": 1, "adapters/reviewer/harness.py": 1,
    "adapters/sandbox/timeouts.py": 1, "api/app.py": 1, "cli_refusals.py": 1,
    "contracts/decision.py": 14, "knowledge/gather.py": 2, "knowledge/inventory.py": 2,
    "lifecycle/handed_back.py": 1, "lifecycle/story.py": 1, "observability/health.py": 1,
    "onboarding/move_records.py": 3, "ops/impediment.py": 1, "orchestrator/machine.py": 3,
    "product/asked.py": 1, "product/board.py": 2, "product/engine.py": 9, "product/importing.py": 2,
    "product/module.py": 3, "product/readiness.py": 1, "product/role.py": 8,
    "product/semaphore.py": 1, "product/staging.py": 1, "product/voice.py": 2,
    "review/verdict.py": 1, "runtime/ci_park.py": 1, "runtime/later_deploy.py": 1,
    "runtime/ready.py": 8, "runtime/temporal/activities.py": 10, "runtime/temporal/asks.py": 2,
    "runtime/temporal/workflow.py": 13, "techlead/diagnosis.py": 3,
}

_LOGS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
#: What such a call is made on: `log`, `_log`, `activity.logger`, `logging.getLogger("x")`.
_LOGGER = re.compile(r"\b_?log(ger|ging)?$|\bgetLogger\(.*\)$", re.IGNORECASE)


def _number(node: ast.expr | None) -> int:
    sign = -1 if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) else 1
    node = node.operand if isinstance(node, ast.UnaryOp) else node
    return sign * node.value if isinstance(node, ast.Constant) and type(node.value) is int else 0


def _is_first_of(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "first_of"
            and len(node.args) > 1)


def unnamed_cuts(tree: ast.AST) -> list[tuple[int, int]]:
    """`(line, bound)` for every slice that keeps the first or the last N of something, N a bare
    number past `SHORT`, anywhere but in what is handed to a logger — `first_of`'s bound is one
    too (`util/cut.py`): it says the cut, and a bare number there still has no name."""
    found: list[tuple[int, int]] = []

    def walk(node: ast.AST, logged: bool) -> None:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            logged = logged or (node.func.attr in _LOGS
                                and bool(_LOGGER.search(ast.unparse(node.func.value))))
        if isinstance(node, ast.Slice) and not logged:
            first = _number(node.upper) if node.lower is None else 0
            last = -_number(node.lower) if node.upper is None else 0
            if max(first, last) > SHORT:
                found.append((node.lineno, max(first, last)))
        if _is_first_of(node) and _number(node.args[1]) > SHORT:
            found.append((node.lineno, _number(node.args[1])))
        for child in ast.iter_child_nodes(node):
            walk(child, logged)

    walk(tree, False)
    return found


def _is_a_number(node: ast.expr) -> bool:
    if isinstance(node, ast.Call):      # timedelta(minutes=2)
        return getattr(node.func, "id", "") == "timedelta" and all(
            _is_a_number(a) for a in [*node.args, *(k.value for k in node.keywords)])
    if isinstance(node, ast.BinOp):
        return _is_a_number(node.left) and _is_a_number(node.right)
    node = node.operand if isinstance(node, ast.UnaryOp) else node
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


def constants(tree: ast.Module) -> dict[str, str]:
    """The module's own numbers: `{NAME: its value as the code writes it}`."""
    found = {}
    for node in tree.body:
        name = (node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1
                else node.target if isinstance(node, ast.AnnAssign) else None)
        if isinstance(name, ast.Name) and node.value is not None and _is_a_number(node.value):
            found[name.id] = ast.unparse(node.value)
    return found


def named_cuts(tree: ast.Module) -> set[str]:
    """The module's own numbers it cuts with, or compares a length to."""
    own, found = constants(tree), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Slice) or (
                isinstance(node, ast.Compare) and "len(" in ast.unparse(node)) or (
                _is_first_of(node)):
            found |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and n.id in own}
    return found


def _package() -> dict[str, ast.Module]:
    return {p.relative_to(PACKAGE).as_posix(): parsed(p) for p in sorted(PACKAGE.rglob("*.py"))}


def _rows() -> list[tuple[str, str, str]]:
    """`(file::NAME, value, told)` of every row of the inventory."""
    return re.findall(r"^\| `([\w/]+\.py::\w+)` \| `([^`]+)` \|[^|]+\|[^|]+\| `(\w+)` \|",
                      PAGE.read_text(encoding="utf-8"), re.M)


# ── the page says what the code says ─────────────────────────────────────────────────────────────

@pytest.mark.whole_tree
def test_every_row_names_a_constant_of_the_code_and_its_value():
    trees, wrong = _package(), []
    for bound, value, told in _rows():
        path, name = bound.split("::")
        own = constants(trees[path]) if path in trees else {}
        if own.get(name) != value:
            wrong.append(f"{bound}: the page says {value}, the code {own.get(name, 'has none')}")
        if told not in ("said", "refused", "logged", "silent"):
            wrong.append(f"{bound}: `{told}` is no word of the page's own table")
    assert not wrong, "docs/reference/limits.md is not what the code does:\n  " + "\n  ".join(wrong)
    assert len(_rows()) > 400, "the page's rows could not be read: its table changed shape"


def test_every_row_is_read():
    """A row written another way is a row nothing checks."""
    inventory = PAGE.read_text(encoding="utf-8").split("\n## Cuts that have no name yet")[0]
    written = [line for line in inventory.splitlines() if "::" in line and line.startswith("| `")]
    assert len(written) == len(_rows()) == len({bound for bound, _v, _t in _rows()})


def test_every_bound_the_page_names_outside_its_tables_exists():
    """The measurements still owed and the constants left out are names too, and names move."""
    page = PAGE.read_text(encoding="utf-8")
    gone = [bound for bound in sorted(set(re.findall(r"`([\w/]+\.py::\w+)`", page)))
            if not (PACKAGE / bound.split("::")[0]).is_file()
            or bound.split("::")[1] not in constants(parsed(PACKAGE / bound.split("::")[0]))]
    assert not gone, f"docs/reference/limits.md names what the code no longer has: {gone}"


def test_every_cut_the_page_lists_without_a_name_is_still_written_so():
    section = PAGE.read_text(encoding="utf-8").split("## Cuts that have no name yet")[1]
    listed = re.findall(r"^\| `([\w/]+\.py)` \| `([^`]+)` \|", section.split("\n## ")[0], re.M)
    assert len(listed) >= 5, "the table of unnamed cuts could not be read"
    gone = [f"{path}: {code}" for path, code in listed
            if code not in (PACKAGE / path).read_text(encoding="utf-8")]
    assert not gone, f"these have a name now, or are gone: move their row in the page: {gone}"


@pytest.mark.whole_tree
def test_the_page_lists_nearly_every_named_cut():
    listed = set(re.findall(r"`([\w/]+\.py::\w+)`", PAGE.read_text(encoding="utf-8")))
    cuts = {f"{path}::{name}" for path, tree in _package().items() for name in named_cuts(tree)}
    assert len(cuts) > 250, "the reading of the code went blind"
    missing = sorted(cuts - listed)
    assert len(missing) <= MAY_BE_MISSING * len(cuts), (
        f"{len(missing)} of {len(cuts)} named cuts are on neither list of "
        "docs/reference/limits.md. Add a row for each: what it bounds, what happens when it is "
        "reached, and who is told:\n  " + "\n  ".join(missing))


# ── and a new cut arrives with a name ────────────────────────────────────────────────────────────

@pytest.mark.whole_tree
def test_no_file_gains_a_cut_that_has_no_name():
    found = {path: unnamed_cuts(tree) for path, tree in _package().items()}
    assert sum(map(len, found.values())) > 60, "the reading of the code went blind"
    more = [f"beeverforge/{path}: {len(cuts)} cuts, {UNNAMED.get(path, 0)} known: "
            + ", ".join(f"line {line} at {bound}" for line, bound in cuts)
            for path, cuts in found.items() if len(cuts) > UNNAMED.get(path, 0)]
    assert not more, (
        f"a text or a list is cut at a bare number past {SHORT}. Whoever reads the rest cannot "
        "know it is missing. Give the number a name at the top of the module, say there what "
        "happens to what is cut, tell the reader that it was (a mark, a count), and add its row to "
        "docs/reference/limits.md. A cut that only moved to another file moves its number in "
        "UNNAMED too:\n  " + "\n  ".join(more))


@pytest.mark.parametrize("code, bounds", [
    ("text[:4000]", [4000]),
    ("text[-4000:]", [4000]),
    ("' '.join(out.splitlines()[-400:])", [400]),
    ("f'{why[:600]}'", [600]),
    ("raise Refused(str(exc)[:500])", [500]),
    ("first_of(text, 4000, 'this rule')", [4000]),
    ("first_of(text, MOST, 'this rule')", []),
    ("text[:MOST]", []),                          # it has a name
    ("str(exc)[:300]", []),                       # an error, quoted
    ("sha[:7]", []),
    ("text[4000:]", []),                          # the rest, not a cut
    ("rows[400:800]", []),                        # a page of a read that goes on
    ("log.warning('%s', out[-4000:])", []),
    ("_log.info(f'{out[:4000]}')", []),
    ("activity.logger.error('%s', str(exc)[:900])", []),
    ("catalog.error(text[:4000])", [4000]),       # `error` of something that is no logger
])
def test_what_counts_as_a_cut_without_a_name(code, bounds):
    assert [bound for _line, bound in unnamed_cuts(ast.parse(code))] == bounds


def test_what_counts_as_a_named_cut():
    tree = ast.parse("A = 4_000\nB = 8 * 1024\nC = 3\nD = 60\nE = 'x'\nF = timedelta(minutes=2)\n"
                     "text[:A]\nif len(text) > B: pass\nrange(C)\nrun(timeout=D)\nwait(F)\n")
    assert constants(tree) == {"A": "4000", "B": "8 * 1024", "C": "3", "D": "60",
                               "F": "timedelta(minutes=2)"}
    assert named_cuts(tree) == {"A", "B"}
