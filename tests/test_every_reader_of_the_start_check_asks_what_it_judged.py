"""Every reader of the start check asks which verdicts are conclusive, and reads the answer.

THE SECOND CHANNEL. `techlead.sight.judge` answers `{ref: NotReady | None}`, None for a card
nothing blocks. "Could not judge" is not in that answer: a card it cleared without the project's
checks (the manifest could not be read), or whose check raised, is left out of the `judged` set
the caller hands in. A caller that reads the answer without that set takes "could not judge" for
"cleared". It happened twice in one change (#1093): the queue request queued such a card and said
"everything it must do has a check that proves it", and the board drew it as ready. Each reader
had tests, and every one of them replaced `judge` with a double that never left a card out.

THE RULE, held on the production code and not on one reader at a time:

  1. every call of `sight.judge` passes `judged=` a name, and so does every call of
     `sight.queue_not_ready`, which answers only the cards the check blocks and hands the set
     through to its own caller;
  2. the function that passes it READS that name afterwards, or the name is its own parameter and
     goes back to its caller, which this rule then holds in its turn;
  3. `sight.render_queue`, which says "ready to start" of every card not in the blocked list it is
     handed, is told which cards were judged.

PROVEN ON PLANTED READERS, so the guard is known to see the cut: the checker is run here on
source written for it, with each way a reader can ignore the set.

WHAT IT IS NOT. It reads the code and runs nothing: it does not see a call behind `getattr`, and
it does not know whether a reader that loads the name uses it rightly. The readers' own tests,
through the real check with the manifest out of reach, hold that
(`tests/test_the_product_owner_asks_the_tech_lead_what_to_queue.py`). A name the module is
imported under counts for the whole file it is imported in.
"""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest

from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "beeverforge"

#: The module the check lives in, and the functions of it this guard holds the callers of: the
#: two that FILL the set a caller hands in, and the one that says "ready" and must be handed it.
SIGHT = "beeverforge.techlead.sight"
CHECKS, SAYS_READY = ("judge", "queue_not_ready"), "render_queue"
HELD = (*CHECKS, SAYS_READY)
THE_SET = "judged"


def _names(tree: ast.AST, *, home: bool) -> tuple[set[str], dict[str, str]]:
    """`(names the sight module is known by here, {local name: function of it})`, from every import
    of the module, wherever it is written (an import inside a function is the common case)."""
    modules: set[str] = set()
    functions: dict[str, str] = {name: name for name in HELD} if home else {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == SIGHT.rsplit(".", 1)[0]:
            modules |= {a.asname or a.name for a in node.names if a.name == SIGHT.rsplit(".", 1)[1]}
        elif isinstance(node, ast.ImportFrom) and node.module == SIGHT:
            functions.update({a.asname or a.name: a.name for a in node.names if a.name in HELD})
        elif isinstance(node, ast.Import):
            modules |= {a.asname for a in node.names if a.name == SIGHT and a.asname}
    return modules, functions


def _called(call: ast.Call, modules: set[str], functions: dict[str, str]) -> str:
    """Which of the held functions `call` calls, or ""."""
    func = call.func
    if isinstance(func, ast.Name):
        return functions.get(func.id, "")
    if isinstance(func, ast.Attribute) and func.attr in HELD:
        owner = func.value
        if isinstance(owner, ast.Name) and owner.id in modules:
            return func.attr
        if ast.unparse(owner) == SIGHT:
            return func.attr
    return ""


def unheeded(tree: ast.AST, *, home: bool = False) -> list[str]:
    """Every call in `tree` that breaks the rule, as `line N: what is wrong`. `home` is whether
    the tree is the sight module itself, where the functions are called by their bare names."""
    modules, functions = _names(tree, home=home)
    problems: list[str] = []

    def visit(node: ast.AST, function: ast.AST | None) -> None:
        for child in ast.iter_child_nodes(node):
            inside = child if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else function
            if isinstance(child, ast.Call) and (which := _called(child, modules, functions)):
                problems.extend(_judge(child, which, function))
            visit(child, inside)

    visit(tree, None)
    return sorted(problems)


def _judge(call: ast.Call, which: str, function: ast.AST | None) -> list[str]:
    where = f"line {call.lineno}: `{which}`"
    handed = next((k.value for k in call.keywords if k.arg == THE_SET), None)
    if handed is None:
        return [f"{where} is called without `{THE_SET}=`"]
    if which == SAYS_READY:
        return []
    if not isinstance(handed, ast.Name):
        return [f"{where} is handed `{THE_SET}={ast.unparse(handed)}`, a set nobody can read"]
    if function is None:
        return [f"{where} is called outside any function, where nothing reads `{handed.id}`"]
    parameters = {a.arg for a in (*function.args.args, *function.args.kwonlyargs,
                                  *function.args.posonlyargs)}
    if handed.id in parameters:
        return []
    read = [n for n in ast.walk(function) if isinstance(n, ast.Name) and n.id == handed.id
            and isinstance(n.ctx, ast.Load) and n is not handed]
    return [] if read else [f"{where} is handed `{handed.id}`, which is never read after it"]


# ── the production code ──────────────────────────────────────────────────────────────────────

@pytest.mark.whole_tree
def test_every_reader_of_the_start_check_asks_what_it_judged_and_reads_it():
    found: dict[str, list[str]] = {}
    readers = 0
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(ROOT).as_posix()
        tree = parsed(path)
        home = relative == SIGHT.replace(".", "/") + ".py"
        modules, functions = _names(tree, home=home)
        readers += sum(1 for n in ast.walk(tree) if isinstance(n, ast.Call)
                       and _called(n, modules, functions) in CHECKS)
        problems = unheeded(tree, home=home)
        if problems:
            found[relative] = problems

    assert readers >= 4, "the walk lost the readers of the check: it has stopped measuring them"
    assert found == {}, (
        "a reader of the start check takes \"could not judge\" for \"cleared\": hand "
        f"`sight.judge` a `{THE_SET}` set and read it, as `_LiveWorld.verdict` does")


# ── the guard, on planted readers ────────────────────────────────────────────────────────────

def _planted(source: str, **kw) -> list[str]:
    return unheeded(ast.parse(textwrap.dedent(source)), **kw)


def test_a_reader_that_does_not_ask_what_was_judged_is_found():
    assert _planted('''
        def verdict(project, card):
            from beeverforge.techlead import sight

            found, asked = sight.judge(project, [card])
            return found.get(card.id)
    ''') == ["line 5: `judge` is called without `judged=`"]


def test_a_reader_that_asks_and_never_reads_the_answer_is_found():
    assert _planted('''
        from beeverforge.techlead import sight

        def verdict(project, card):
            seen = set()
            found, asked = sight.judge(project, [card], judged=seen)
            return found.get(card.id)
    ''') == ["line 6: `judge` is handed `seen`, which is never read after it"]


def test_a_set_nobody_can_read_is_found():
    assert _planted('''
        from beeverforge.techlead import sight

        def verdict(project, card):
            return sight.judge(project, [card], judged=set())[0].get(card.id)
    ''') == ["line 5: `judge` is handed `judged=set()`, a set nobody can read"]


@pytest.mark.parametrize("imported, called", [
    ("from beeverforge.techlead import sight as seen_by", "seen_by.judge"),
    ("import beeverforge.techlead.sight as seen_by", "seen_by.judge"),
    ("import beeverforge.techlead.sight", "beeverforge.techlead.sight.judge"),
    ("from beeverforge.techlead.sight import judge as the_check", "the_check"),
])
def test_the_check_is_found_under_whatever_name_it_was_imported(imported, called):
    assert len(_planted(f'''
        {imported}

        def verdict(project, card):
            return {called}(project, [card])[0]
    ''')) == 1


def test_a_call_at_module_level_is_found():
    assert _planted('''
        from beeverforge.techlead import sight
        seen = set()
        ANSWER = sight.judge(None, [], judged=seen)
    ''') == ["line 4: `judge` is called outside any function, where nothing reads `seen`"]


def test_a_reader_that_reads_the_set_is_left_alone():
    assert _planted('''
        from beeverforge.techlead import sight

        def verdict(project, card):
            judged = set()
            found, asked = sight.judge(project, [card], judged=judged)
            return found[card.id] if card.id in judged else "not checked"
    ''') == []


def test_a_seam_that_hands_the_set_back_to_its_own_caller_is_left_alone():
    assert _planted('''
        def judge(project, cards, *, judged=None):
            return {}, True

        def queue_not_ready(project, cards, *, judged=None):
            verdicts, _asked = judge(project, cards, judged=judged)
            return [v for v in verdicts.values() if v is not None]
    ''', home=True) == []


def test_a_reader_of_the_blocked_cards_alone_is_found_too():
    """`queue_not_ready` answers only the cards the check blocks. A caller that does not ask it
    which cards were judged can only take every other card for ready."""
    assert _planted('''
        from beeverforge.techlead import sight

        def will_stop(project, cards):
            return {n.ref for n in sight.queue_not_ready(project, cards)}
    ''') == ["line 5: `queue_not_ready` is called without `judged=`"]


def test_a_reader_of_the_blocked_cards_that_hands_the_set_on_is_left_alone():
    assert _planted('''
        from beeverforge.techlead import sight

        def will_stop(project, cards, record):
            judged = set()
            found = sight.queue_not_ready(project, cards, judged=judged)
            return record(found, cards, judged=judged)
    ''') == []


def test_another_modules_judge_is_not_this_check():
    assert _planted('''
        from beeverforge.knowledge import ask as knowledge_ask

        def settled(question):
            return knowledge_ask.judge(question).accepted
    ''') == []


def test_what_says_ready_of_every_card_not_blocked_is_told_which_were_judged():
    said = '''
        from beeverforge.techlead import sight

        def pack(cards, verdicts{param}):
            return sight.render_queue(cards, verdicts{handed})
    '''
    assert _planted(said.format(param="", handed="")) == [
        "line 5: `render_queue` is called without `judged=`"]
    assert _planted(said.format(param=", judged", handed=", judged=judged")) == []
