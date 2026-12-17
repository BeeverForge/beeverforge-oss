"""Every reader of the start check asks which verdicts are conclusive, and reads the answer.

THE SECOND CHANNEL. `techlead.sight.judge` answers `{ref: NotReady | None}`, None for a card
nothing blocks. "Could not judge" is not in that answer: a card it cleared without the project's
checks (the manifest could not be read), or whose check raised, is left out of the `judged` set
the caller hands in. A caller that reads the answer without that set takes "could not judge" for
"cleared". It happened twice in one change (#1093): the queue request queued such a card and said
"everything it must do has a check that proves it", and the board drew it as ready. Each reader
had tests, and every one of them replaced `judge` with a double that never left a card out.

THE RULE, held on the production code (`tests/the_start_check_readers.py` reads it):

  1. Every call of `sight.judge` hands it a set, by name.
  2. The function that hands the set READS IT AFTER THE CALL, or the set is its own parameter.
     Then the function is held as the check is, and every caller of it is under this same rule:
     that is how `sight.queue_not_ready` is held, with no list naming it, and how any function
     written tomorrow to take `judged=None` and pass it on is. Only a plain function at the top of
     a module can be followed to its callers: a method or a nested function that passes its
     parameter on is refused, and so is a function outside the check's module that passes it on
     and that nothing in the package calls. A parameter the function gives a new value before
     the call is a name of its own, not one passed on.
  3. `sight.render_queue`, which says "ready to start" of every card not in the blocked list, is
     handed a set a check filled before it and nothing rebound since, or its caller's own
     parameter (then the caller is held the same way).
  4. The check is called, never taken as a value, and neither is its module: an alias, a
     `partial`, a default argument are calls the guard cannot follow.

WHAT "READ AFTER" MEANS. A load of the name, in the function the call sits in, written after the
call ends and before the name is given another value. Not a read: the same name handed to another
filling call; a load in the other arm of the same `if`, another case of the same `match` or
another handler of the same `try`; a load the language evaluates before the call although it is
written after (a conditional expression's test, a comprehension's conditions). IN A LOOP the text
still decides: a load written earlier in the body does not count, though the next round reaches
it, because the last round's answer would go unread. The test of a `while` is the exception, and
so is the element of a comprehension whose iterable holds the call: each is evaluated after the
call every time. A CALL THAT RUNS LATER THAN IT IS WRITTEN (in a nested function, a lambda, a
generator expression) must have its read beside it, in the same one. A read under a condition
after the call counts, and so does handing the set to what says "ready" or to any function that
is not a filling one.

THE READERS ARE PINNED BY NAME (`READERS`, `HANDED_THROUGH`). A reader that goes missing is a guard
that stopped seeing it; a new one is added here by whoever writes it.

WHAT IT IS NOT. It reads the code and runs nothing. It does not see a call behind `getattr`, a
name built at run time or a star import, nor code that never runs. It does not know that the
name handed holds a set, whether a reader that loads the set uses it rightly, or whether a
function the set is handed on to reads it: the readers' own tests, through the real check with
the manifest out of reach, hold that (`tests/test_the_product_owner_asks_the_tech_lead_what_to_
queue.py` for the queue request and the board, `tests/test_the_techlead_sees_the_factory_and_
speaks_first.py` for the pack). It can also refuse a reader that is right, and says how to write
it: a read placed in a helper written before the call, or the set put in the answer before the
call, is not seen as a read after it.
"""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest

from tests.the_start_check_readers import DEPTH, SIGHT, read
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "beeverforge"

#: Every function outside the check's own module that calls the check or a function that hands
#: its set through.
READERS = {
    "beeverforge/actions/catalog.py::_LiveWorld.verdict",
    # `board_view._product_board` left on 2026-12-14: it and the product owner role's files read the
    # backlog's check from `sight.checked`, which answers the conclusive verdicts alone
    "beeverforge/runtime/temporal/activities.py::_queued_cards_that_will_stop",
    "beeverforge/techlead/conversation.py::_whole_factory",
}
#: Every function that hands its own parameter through, and the parameter.
HANDED_THROUGH = {f"{SIGHT}.queue_not_ready": "judged"}


def _trees(package: Path, root: Path) -> dict[str, ast.AST]:
    return {path.relative_to(root).as_posix(): parsed(path)
            for path in sorted(package.rglob("*.py"))}


@pytest.mark.whole_tree
def test_every_reader_of_the_start_check_asks_what_it_judged_and_reads_it():
    reading = read(_trees(PACKAGE, ROOT))

    assert reading.readers == READERS, "a reader was lost, or a new one is not listed here"
    assert reading.through == HANDED_THROUGH
    assert reading.problems == {}, (
        "a reader of the start check takes \"could not judge\" for \"cleared\": hand "
        "`sight.judge` a set and read it after the call, as `_LiveWorld.verdict` does")


# ── planted packages ─────────────────────────────────────────────────────────────────────────

THE_CHECK = '''
    def judge(project, cards, *, judged=None):
        return {}, True

    def queue_not_ready(project, cards, *, judged=None):
        return [v for v in judge(project, cards, judged=judged)[0].values() if v]

    def render_queue(cards, verdicts, *, judged=None):
        return ""
'''
READER = "beeverforge/product/reader.py"
USE = "from beeverforge.techlead import sight\n"


def _reading(files: dict[str, str]):
    files = {"beeverforge/techlead/sight.py": THE_CHECK, **files}
    return read({path: ast.parse(textwrap.dedent(source)) for path, source in files.items()})


def _found(body: str, *, imports: str = USE, path: str = READER) -> list[str]:
    """What is wrong in one planted reader: `body` is the function's body. The function starts
    on line 3, so its body's first line is line 4."""
    source = imports + "\ndef reader(project, cards, card=None):\n" + textwrap.indent(
        textwrap.dedent(body).strip("\n"), "    ") + "\n"
    return _reading({path: source}).problems.get(path, [])


def test_the_walk_names_the_file_and_the_line_of_a_wrong_reader_in_a_planted_package(tmp_path):
    for path, source in {
        "beeverforge/techlead/sight.py": THE_CHECK,
        "beeverforge/product/right.py": USE + "def board(p, cards):\n    judged = set()\n"
        "    found, _ = sight.judge(p, cards, judged=judged)\n    return found, judged\n",
        "beeverforge/product/wrong.py": USE + "def board(p, cards):\n"
        "    return sight.judge(p, cards)[0]\n",
    }.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(textwrap.dedent(source), encoding="utf-8")

    reading = read(_trees(tmp_path / "beeverforge", tmp_path))

    assert reading.problems == {"beeverforge/product/wrong.py": [
        "line 3: `judge` is called without `judged=`"]}
    assert reading.readers == {"beeverforge/product/right.py::board",
                               "beeverforge/product/wrong.py::board"}
    assert reading.through == HANDED_THROUGH, "the seam is held because it hands the set through"


# 1. every call hands the check a set, by name ────────────────────────────────────────────────

def test_a_reader_that_does_not_ask_what_was_judged_is_found():
    assert _found("return sight.judge(project, cards)[0]") == [
        "line 4: `judge` is called without `judged=`"]


def test_a_reader_of_the_blocked_cards_alone_is_found_too():
    assert _found("return sight.queue_not_ready(project, cards)") == [
        "line 4: `queue_not_ready` is called without `judged=`"]


def test_a_set_nobody_can_read_is_found():
    assert _found("return sight.judge(project, cards, judged=set())[0]") == [
        "line 4: `judge` is handed `judged=set()`, a set nobody can read"]


def test_a_set_hidden_in_a_star_is_not_seen_as_handed():
    assert _found("return sight.judge(project, cards, **{'judged': set()})[0]") == [
        "line 4: `judge` is called without `judged=`"]


def test_a_call_at_module_level_is_found():
    assert _reading({READER: USE + "seen = set()\nANSWER = sight.judge(None, [], judged=seen)\n"}
                    ).problems[READER] == [
        "line 3: `judge` is called outside any function, where nothing reads `seen`"]


@pytest.mark.parametrize("imports, called, path", [
    ("from beeverforge.techlead import sight as seen_by", "seen_by.judge", READER),
    ("import beeverforge.techlead.sight as seen_by", "seen_by.judge", READER),
    ("import beeverforge.techlead.sight", "beeverforge.techlead.sight.judge", READER),
    ("from beeverforge import techlead", "techlead.sight.judge", READER),
    ("from beeverforge.techlead.sight import judge as the_check", "the_check", READER),
    # relative, from the file's own package
    ("from . import sight", "sight.judge", "beeverforge/techlead/pack.py"),
    ("from .sight import judge", "judge", "beeverforge/techlead/pack.py"),
    ("from ..techlead import sight", "sight.judge", READER),
    ("from .. import techlead", "techlead.sight.judge", READER),
    ("from . import sight", "sight.judge", "beeverforge/techlead/__init__.py"),
])
def test_the_check_is_found_under_whatever_name_it_was_imported(imports, called, path):
    assert _found(f"return {called}(project, cards)[0]", imports=imports + "\n", path=path) == [
        "line 4: `judge` is called without `judged=`"]


def test_the_check_is_found_through_a_module_that_only_imports_it():
    reading = _reading({
        "beeverforge/product/door.py": "from beeverforge.techlead.sight import judge\n",
        READER: "from beeverforge.product import door\nfrom beeverforge.product.door import judge "
                "as mine\ndef a(p, c):\n    return door.judge(p, c)\ndef b(p, c):\n"
                "    return mine(p, c)\n"})
    assert reading.problems == {READER: ["line 4: `judge` is called without `judged=`",
                                         "line 6: `judge` is called without `judged=`"]}


def test_another_modules_judge_is_not_this_check():
    assert _found("return knowledge_ask.judge(project).accepted",
                  imports="from beeverforge.knowledge import ask as knowledge_ask\n") == []


# 2. the set is read after the call ───────────────────────────────────────────────────────────

def test_a_reader_that_asks_and_never_reads_the_answer_is_found():
    assert _found('''
        seen = set()
        found, asked = sight.judge(project, cards, judged=seen)
        return found
    ''') == ["line 5: `judge` is handed `seen`, which is never read after it"]


def test_two_calls_handed_the_same_set_are_not_each_others_read():
    assert _found('''
        seen = set()
        first = sight.judge(project, cards, judged=seen)
        second = sight.queue_not_ready(project, cards, judged=seen)
        return first, second
    ''') == ["line 5: `judge` is handed `seen`, which is never read after it",
             "line 6: `queue_not_ready` is handed `seen`, which is never read after it"]


def test_a_read_before_the_call_is_not_a_read_of_what_it_judged():
    assert _found('''
        seen = set()
        known = len(seen)
        return sight.judge(project, cards, judged=seen)[0], known
    ''') == ["line 6: `judge` is handed `seen`, which is never read after it"]


def test_in_a_loop_a_read_written_before_the_call_does_not_count():
    assert _found('''
        seen, out = set(), []
        for one in cards:
            out.append(one.id in seen)
            sight.judge(project, [one], judged=seen)
        return out
    ''') == ["line 7: `judge` is handed `seen`, which is never read after it"]


@pytest.mark.parametrize("body", [
    '''
        seen = set()
        if cards:
            found = sight.judge(project, cards, judged=seen)[0]
        else:
            found = {c: None for c in seen}
        return found
    ''',
    '''
        seen = set()
        match card:
            case None:
                return sight.judge(project, cards, judged=seen)[0]
            case _:
                return {card: card in seen}
    ''',
])
def test_a_read_in_the_other_arm_of_the_same_branch_does_not_count(body):
    assert [said.split(": ")[1] for said in _found(body)] == [
        "`judge` is handed `seen`, which is never read after it"]


@pytest.mark.parametrize("body", [
    "seen = set()\nreturn sight.judge(project, cards, judged=seen)[0] if card in seen else None",
    "seen = set()\nreturn [sight.judge(project, [c], judged=seen) for c in cards if c in seen]",
])
def test_what_is_written_after_the_call_and_evaluated_before_it_does_not_count(body):
    assert _found(body) == ["line 5: `judge` is handed `seen`, which is never read after it"]


@pytest.mark.parametrize("body", [
    # read straight after
    "seen = set()\nfound, _ = sight.judge(project, cards, judged=seen)\n"
    "return {r: v for r, v in found.items() if r in seen}",
    # read under a condition after the call
    "seen = set()\nfound, _ = sight.judge(project, cards, judged=seen)\n"
    "if card:\n    return card in seen\nreturn found",
    # the call in one arm, the read after the whole `if`
    "seen = set()\nfound = sight.judge(project, cards, judged=seen)[0] if cards else {}\n"
    "return found, seen",
    # the test of a `while` reads the set after every round, the last included
    "seen = set()\nwhile len(seen) < len(cards):\n"
    "    sight.judge(project, cards, judged=seen)\nreturn cards",
    # the element of a comprehension is evaluated after its iterable, which holds the call
    "seen = set()\nreturn [(r, r in seen) for r in sight.judge(project, cards, judged=seen)[0]]",
    # an assignment reads the set in its value before it rebinds the name
    "seen = set()\nfound = sight.judge(project, cards, judged=seen)[0]\n"
    "seen = sorted(seen)\nreturn found, card",
    # the call and its read in the same handler of a `try`
    "seen = set()\ntry:\n    pass\nexcept KeyError:\n"
    "    return sight.judge(project, cards, judged=seen)[0], seen\nreturn None",
    # an async reader
    "seen = set()\nasync def later():\n    found = sight.judge(project, cards, judged=seen)\n"
    "    return found, seen\nreturn later",
    # the pack: the blocked cards, then what says ready is told
    "seen = set()\nblocked = sight.queue_not_ready(project, cards, judged=seen)\n"
    "return sight.render_queue(cards, blocked, judged=seen)",
])
def test_a_reader_that_reads_the_set_is_left_alone(body):
    assert _found(body) == []


def test_a_reader_of_the_blocked_cards_that_hands_the_set_on_is_left_alone():
    """The watch: the set goes on to a function that is not a filling one."""
    assert _found('''
        seen = set()
        blocked = sight.queue_not_ready(project, cards, judged=seen)
        return record(blocked, cards, judged=seen)
    ''') == []


def test_a_seam_that_hands_the_set_back_to_its_own_caller_is_left_alone():
    """`queue_not_ready`, in the module of the check: nothing is wrong in it, and it is held
    because it hands its parameter through, not because a list names it."""
    reading = _reading({})
    assert reading.problems == {} and reading.through == HANDED_THROUGH


@pytest.mark.parametrize("body", [
    # a nested function, a lambda and a generator run later than they are written
    "seen = set()\ndef ask():\n    return sight.judge(project, cards, judged=seen)[0]\n"
    "known = len(seen)\nreturn ask(), known",
    "seen = set()\nask = lambda: sight.judge(project, cards, judged=seen)[0]\n"
    "known = len(seen)\nreturn ask(), known",
    "seen = set()\neach = (sight.judge(project, [c], judged=seen)[0] for c in cards)\n"
    "known = len(seen)\nreturn list(each), known",
])
def test_a_call_that_runs_later_than_it_is_written_must_have_its_read_beside_it(body):
    said, = _found(body)
    assert said.endswith("inside a function that runs later than it is written, and the set is "
                         "not read there: the guard cannot place the read")


@pytest.mark.parametrize("body", [
    # the name is given another value before it is read: what is read is another object
    "seen = set()\nfound = sight.judge(project, cards, judged=seen)[0]\n"
    "seen = set(found)\nreturn {r for r in found if r in seen}",
    "seen = set()\nfound = sight.judge(project, cards, judged=seen)[0]\n"
    "for seen in cards:\n    found[seen] = seen in found\nreturn found",
    # another handler of the same `try`, and its `else`
    "seen = set()\ntry:\n    pass\nexcept KeyError:\n"
    "    return sight.judge(project, cards, judged=seen)[0]\nexcept ValueError:\n"
    "    return {c: None for c in seen}",
    "seen = set()\ntry:\n    pass\nexcept KeyError:\n"
    "    return sight.judge(project, cards, judged=seen)[0]\nelse:\n    return len(seen)",
    # the other arm of a conditional expression
    "seen = set()\nreturn sight.judge(project, cards, judged=seen)[0] if cards else len(seen)",
])
def test_a_rebound_name_and_an_arm_that_never_follows_the_call_are_not_reads(body):
    said, = _found(body)
    assert said.endswith("`judge` is handed `seen`, which is never read after it")


# the set handed through: the caller is held in its turn ──────────────────────────────────────

SEAM = "beeverforge/actions/seam.py"
A_SEAM = USE + '''
def verdict(project, card, judged=None):
    found, _ = sight.judge(project, [card], judged=judged)
    return found.get(card)
'''


def test_a_function_that_hands_its_parameter_through_is_held_and_its_callers_are_found():
    """A reader written tomorrow: it takes `judged=None` and passes it on. Its callers, in its
    own module and in another, never hand a set."""
    reading = _reading({
        SEAM: A_SEAM + "def here(project, card):\n    return verdict(project, card) is None\n",
        READER: "from beeverforge.actions import seam\n"
                "def there(project, card):\n    return seam.verdict(project, card) is None\n"})

    assert reading.problems == {
        SEAM: ["line 7: `verdict` is called without `judged=`"],
        READER: ["line 3: `verdict` is called without `judged=`"]}
    assert reading.through["beeverforge.actions.seam.verdict"] == "judged"
    assert reading.readers == {f"{SEAM}::verdict", f"{SEAM}::here", f"{READER}::there"}


def test_two_functions_handing_the_set_through_are_followed_to_the_last_caller():
    """Two levels, the second by position and under another name; the module that holds the
    outer one is read before the one it calls."""
    reading = _reading({
        "beeverforge/actions/a_first.py": "from beeverforge.actions.seam import verdict\n"
        "def outer(project, card, seen=None):\n    return verdict(project, card, seen)\n",
        SEAM: A_SEAM,
        READER: "from beeverforge.actions import a_first\ndef reader(project, card):\n"
                "    seen = set()\n    return a_first.outer(project, card, seen)\n"
                "def right(project, card):\n    seen = set()\n"
                "    return a_first.outer(project, card, seen), seen\n"})

    assert reading.problems == {READER: [
        "line 4: `outer` is handed `seen`, which is never read after it"]}
    assert reading.through["beeverforge.actions.a_first.outer"] == "seen"


def test_a_function_that_hands_the_set_through_and_whose_caller_reads_it_is_left_alone():
    assert _reading({SEAM: A_SEAM + "def here(project, card):\n    seen = set()\n"
                     "    return verdict(project, card, judged=seen), card in seen\n"}
                    ).problems == {}


def test_two_functions_that_hand_the_set_to_each_other_end_the_reading():
    reading = _reading({SEAM: USE + '''
def ping(project, cards, judged=None):
    return pong(project, cards, judged=judged)

def pong(project, cards, judged=None):
    return ping(project, cards, judged) if cards else sight.judge(project, cards, judged=judged)

def reader(project, cards):
    return ping(project, cards)
'''})
    assert reading.problems == {SEAM: ["line 10: `ping` is called without `judged=`"]}
    assert set(reading.through) >= {"beeverforge.actions.seam.ping", "beeverforge.actions.seam.pong"}


def test_a_set_handed_through_more_functions_than_the_guard_follows_is_refused():
    chain = USE + "def f1(p, c, judged=None):\n    return sight.judge(p, c, judged=judged)\n"
    for n in range(2, DEPTH + 2):
        chain += f"def f{n}(p, c, judged=None):\n    return f{n - 1}(p, c, judged=judged)\n"
    reading = _reading({SEAM: chain})

    assert f"beeverforge.actions.seam.f{DEPTH}" in reading.through
    assert reading.problems == {SEAM: [
        f"line {2 * DEPTH + 3}: `f{DEPTH}` is handed `judged`, a parameter passed on more than "
        f"{DEPTH} functions from the check: the guard follows no further"]}


@pytest.mark.parametrize("source", [
    "class World:\n    def verdict(self, project, card, judged=None):\n"
    "        return sight.judge(project, [card], judged=judged)\n",
    "def outer(project, cards):\n    def one(card, judged=None):\n"
    "        return sight.judge(project, [card], judged=judged)\n    return one\n",
    "def outer(project):\n    return lambda card, judged=None: sight.judge(project, [card], "
    "judged=judged)\n",
])
def test_a_method_or_a_nested_function_that_hands_its_parameter_through_is_refused(source):
    said, = _reading({SEAM: USE + source}).problems[SEAM]
    assert said.endswith("the parameter of a method or of a nested function: the guard cannot "
                         "follow one to its callers")


def test_a_function_that_passes_its_parameter_on_and_that_nothing_calls_is_refused():
    assert _reading({SEAM: A_SEAM}).problems == {SEAM: [
        "line 3: `verdict` hands its own parameter to the check and nothing in the package calls "
        "it: nobody reads what was judged"]}


@pytest.mark.parametrize("makes_its_own, answers, said", [
    # the parameter is given a new value before the call, and nothing reads it after
    ("judged = set()", "found",
     {SEAM: ["line 5: `judge` is handed `judged`, which is never read after it"]}),
    # a seam that makes its own set when it is given none, and reads it: its callers owe nothing
    ("judged = set() if judged is None else judged",
     "{r: v for r, v in found.items() if r in judged}", {}),
])
def test_a_parameter_given_a_new_value_before_the_call_is_the_functions_own(
        makes_its_own, answers, said):
    reading = _reading({SEAM: USE + f'''
def verdict(project, card, judged=None):
    {makes_its_own}
    found, _ = sight.judge(project, [card], judged=judged)
    return {answers}

def reader(project, card):
    return verdict(project, card)
'''})
    assert reading.problems == said
    assert "beeverforge.actions.seam.verdict" not in reading.through


def test_a_function_that_hands_two_sets_through_is_held_for_both():
    reading = _reading({SEAM: USE + '''
def both(project, first, second, a=None, b=None):
    return sight.judge(project, first, judged=a), sight.judge(project, second, judged=b)

def reader(project, cards):
    seen = set()
    return both(project, cards, cards, a=seen), seen
'''})
    assert reading.through["beeverforge.actions.seam.both"] == "a, b"
    assert reading.problems == {SEAM: ["line 8: `both` is called without `b=`"]}


# 3. what says ready is told ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("handed, said", [
    ("", "`render_queue` is called without `judged=`"),
    (", judged=None", "`render_queue` is handed `judged=None`, a set no check filled before it"),
    (", judged=seen", "`render_queue` is handed `judged=seen`, a set no check filled before it"),
])
def test_what_says_ready_of_every_card_not_blocked_is_told_which_were_judged(handed, said):
    assert _found(f"seen = set()\nreturn sight.render_queue(cards, {{}}{handed})") == [
        f"line 5: {said}"]
    assert _found("seen = set()\nblocked = sight.queue_not_ready(project, cards, judged=seen)\n"
                  "return sight.render_queue(cards, blocked, judged=seen)") == []


@pytest.mark.parametrize("body, said", [
    # another set than the one a check filled
    ("a, b = set(), set()\nblocked = sight.queue_not_ready(project, cards, judged=a)\n"
     "return sight.render_queue(cards, blocked, judged=b), a",
     ["line 6: `render_queue` is handed `judged=b`, a set no check filled before it"]),
    # the check fills it after it was told
    ("seen = set()\ntext = sight.render_queue(cards, {}, judged=seen)\n"
     "return text, sight.queue_not_ready(project, cards, judged=seen), seen",
     ["line 5: `render_queue` is handed `judged=seen`, a set no check filled before it"]),
    # the name is given another value between the check and what says ready
    ("seen = set()\nblocked = sight.queue_not_ready(project, cards, judged=seen)\n"
     "seen = None\nreturn sight.render_queue(cards, blocked, judged=seen)",
     ["line 5: `queue_not_ready` is handed `seen`, which is never read after it",
      "line 7: `render_queue` is handed `judged=seen`, a set no check filled before it"]),
    # the check written inside the very call that is told: filled before the call runs
    ("seen = set()\nreturn sight.render_queue(\n"
     "    cards, sight.queue_not_ready(project, cards, judged=seen), judged=seen)", []),
])
def test_what_says_ready_is_told_the_very_set_a_check_filled_before_it(body, said):
    assert _found(body) == said


def test_a_function_that_fills_the_set_and_tells_it_can_be_called():
    """A pack of its own: it asks the check and says "ready", both with its own parameter. Its
    caller hands a set and reads it, and nothing is wrong."""
    assert _reading({SEAM: USE + '''
def pack(project, cards, judged):
    blocked = sight.queue_not_ready(project, cards, judged=judged)
    return sight.render_queue(cards, blocked, judged=judged)

def reader(project, cards):
    seen = set()
    return pack(project, cards, seen), seen
'''}).problems == {}


def test_a_function_that_hands_its_parameter_on_to_what_says_ready_is_held_too():
    reading = _reading({SEAM: USE + '''
def pack(cards, verdicts, judged=None):
    return sight.render_queue(cards, verdicts, judged=judged)

def reader(project, cards):
    return pack(cards, {})
'''})
    assert reading.problems == {SEAM: ["line 7: `pack` is called without `judged=`"]}


# 4. the check is called, never taken as a value ──────────────────────────────────────────────

@pytest.mark.parametrize("body", [
    "check = sight.judge\nreturn check(project, cards)",
    "return functools.partial(sight.queue_not_ready, project)(cards)",
])
def test_the_check_taken_as_a_value_is_found(body):
    said, = _found(body)
    assert said.endswith("is taken as a value, where the guard cannot follow it to its call")


@pytest.mark.parametrize("source", [
    "start = sight\ndef reader(project, cards):\n    return start.judge(project, cards)[0]\n",
    "def reader(project, cards):\n    s = sight\n    return s.judge(project, cards)[0]\n",
    "def reader(project, cards, check=sight):\n    return check.judge(project, cards)[0]\n",
    "class World:\n    def __init__(self):\n        self.sight = sight\n",
])
def test_the_module_of_the_check_taken_as_a_value_is_found(source):
    said, = _reading({READER: USE + source}).problems[READER]
    assert said.endswith("`sight`, the module of the check, is taken as a value, where the guard "
                         "cannot follow it to its call")


@pytest.mark.parametrize("imports, called", [
    ("from beeverforge.product.helpers import sight", "sight.judge"),
    ("from beeverforge.product import helpers", "helpers.sight.judge"),
    ("from beeverforge.product import start_check", "start_check.judge"),
])
def test_the_module_of_the_check_is_found_through_a_module_that_only_imports_it(imports, called):
    reading = _reading({
        "beeverforge/product/helpers.py": USE,
        "beeverforge/product/__init__.py": "from beeverforge.techlead import sight as start_check\n",
        READER: f"{imports}\ndef reader(project, cards):\n    return {called}(project, cards)[0]\n"})
    assert reading.problems == {READER: ["line 3: `judge` is called without `judged=`"]}


@pytest.mark.parametrize("source", [
    # a parameter and a local named like the module or like a held function are the function's own
    "def reader(sight, cards):\n    return sight.judge(cards)\n",
    "def verdict(project, card, judged):\n    return sight.judge(project, [card], judged=judged)\n"
    "def reader(project, card):\n    seen = set()\n    verdict = card\n"
    "    return verdict, seen\n"
    "def other(project, card):\n    seen = set()\n    return verdict(project, card, seen), seen\n",
])
def test_a_name_the_function_binds_itself_is_not_the_imported_one(source):
    assert _reading({READER: USE + source}).problems == {}


def test_a_function_written_under_a_module_level_if_is_at_the_top_of_its_module():
    reading = _reading({SEAM: USE + '''
if True:
    def verdict(project, card, judged=None):
        return sight.judge(project, [card], judged=judged)

def reader(project, card):
    return verdict(project, card)
'''})
    assert reading.problems == {SEAM: ["line 8: `verdict` is called without `judged=`"]}
