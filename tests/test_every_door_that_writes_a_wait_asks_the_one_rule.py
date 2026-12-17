"""Every door that writes what a card waits for asks the one rule, refuses in its words, and writes
nothing — and a wait already written stays the start door's to hold and say.

SEEN ON A DEPLOYMENT: three cards were made to wait in a line, the first for the second and the
second for the third, and the third was then asked to wait for the first. The product owner would
not propose it, the correction of the card's split refused it ("#3 cannot wait for #1, which already
waits for it (#3 → #1 → #2 → #3). Nothing changed."), and the start door held the cards of a circle.
The board's own edit of the card wrote it: the person typed `depends_on: ["#1"]` into the third
card's text, the edit compared the sections, wrote the front matter and answered "edited the front
matter". The rule (`module._a_wait_that_cannot_be`) was asked by the doors that write a wait as a
field, and by neither door that writes a card's text whole, where a wait is one line of its fence —
and a card opened with such a fence closed one too.

What these pin, on the real local board, through the catalogue's rows as the panel drives them:

  1. an edit whose text adds a wait that closes a circle, names the card itself or names a card the
     board does not hold is refused in the words of the split's correction, and nothing is written:
     not the text, not a note, not a line of the card's record;
  2. a card opened with such a fence is not opened;
  3. only what the text ADDS is judged: an edit of a card already in a circle goes through, and so
     does the one that takes its wait away; words that name no card are not a card;
  4. a board that could not be read writes no wait nobody checked, and a text that adds none never
     reads it;
  5. the census: every function of the package that writes a card's text is named here, and each
     one either asks the rule before it writes or says why the waits it writes are the card's own,
     as it read them. A writer added tomorrow fails it until it does one or the other.
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest

from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parent.parent

#: A card's text with nothing it waits for, as a person writes one on the board.
TEXT = ("## Objective\n\nCount the records.\n\n## Acceptance criteria\n\n"
        "- [ ] the count is shown\n- [ ] an empty list counts zero\n")


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    """A registered local project whose board `project init` created, as in a deployment."""
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    yield project
    forget_board()


def _act(name: str, **params):
    from beeverforge import actions

    by = actions.Actor(id="rob", display="Rob", via="panel", admin=True)
    return asyncio.run(actions.perform(name, by=by, project="acme", **params))


def _text(*waits: str, body: str = TEXT) -> str:
    """`body` with a fence that says it waits for `waits`, as a person types it on the board."""
    return f"---\ndepends_on: {json.dumps(list(waits))}\n---\n\n{body}" if waits else body


def _opened(title: str, *waits: str) -> str:
    done = _act("card_create", title=title, body=_text(*waits))
    assert done.ok, done.message
    return str(done.data["issue"])


def _tracker(project):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(project)


def _as_it_is(project, ref: str) -> tuple[str, list[str], list[str]]:
    """The card as a second reader finds it: its text, the notes on it, its record's events."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import record

    tracker = _tracker(project)
    rows = record.read(record.keyed_sink(), project.name, canonical_ref(ref)).rows
    return (str(tracker.get_ticket(ref).raw or ""),
            [c.body for c in tracker.comments(ref) or []], [r.event for r in rows])


def _in_a_line(project) -> tuple[str, str, str]:
    """Three cards, the first waiting for the second and the second for the third."""
    one, two, three = _opened("Store the records"), _opened("Show the records"), \
        _opened("Export the records")
    assert _act("card_edit", issue=one, body=_text(two)).ok
    assert _act("card_edit", issue=two, body=_text(three)).ok
    return one, two, three


def _the_rules_words(number: str, detail: str) -> str:
    from beeverforge.product.voice import correction_refused

    return correction_refused("dependency", number=number, detail=detail, language="en")


# ── 1. an edit ───────────────────────────────────────────────────────────────────────────────────

def test_an_edit_that_closes_a_circle_is_refused_in_the_words_of_the_split_and_writes_nothing(
        deployment):
    one, two, three = _in_a_line(deployment)
    before = _as_it_is(deployment, three)

    out = _act("card_edit", issue=three, body=_text(one))

    assert not out.ok and out.code == "invalid", out
    assert out.message == (f"{three} cannot wait for {one}, which already waits for it "
                           f"({three} → {one} → {two} → {three}). Nothing changed."), out.message
    assert out.message == _the_rules_words(three, f"{one}, which already waits for it "
                                                  f"({three} → {one} → {two} → {three})")
    assert _as_it_is(deployment, three) == before, "the edit wrote something"


@pytest.mark.parametrize("waits, detail", [
    (lambda one: [one], lambda one: f"itself ({one})"),
    (lambda one: ["#99"], lambda one: "#99, which is not on the board")],
    ids=["itself", "not-on-the-board"])
def test_an_edit_that_names_the_card_itself_or_one_the_board_lacks_is_refused(
        deployment, waits, detail):
    one = _opened("Store the records")
    before = _as_it_is(deployment, one)

    out = _act("card_edit", issue=one, body=_text(*waits(one)))

    assert not out.ok and out.code == "invalid", out
    assert out.message == _the_rules_words(one, detail(one)), out.message
    assert _as_it_is(deployment, one) == before


def test_a_wait_that_closes_nothing_is_written_as_before(deployment):
    one, two = _opened("Store the records"), _opened("Show the records")

    out = _act("card_edit", issue=two, body=_text(one))

    assert out.ok and "front matter" in out.message, out.message
    assert [str(w) for w in _tracker(deployment).get_ticket(two).depends_on] == [one]


# ── 2. a card opened ─────────────────────────────────────────────────────────────────────────────

def test_a_card_opened_with_a_wait_that_cannot_be_is_not_opened(deployment):
    one = _opened("Store the records")
    listed = len(_tracker(deployment).list_tickets(state="all") or [])

    out = _act("card_create", title="Export the records", body=_text("#99"))

    assert not out.ok and out.code == "invalid", out
    assert out.message == _the_rules_words("“Export the records”",
                                           "#99, which is not on the board"), out.message
    assert len(_tracker(deployment).list_tickets(state="all") or []) == listed
    # …and one that waits for a card the board holds is opened, waiting for it
    two = _opened("Show the records", one)
    assert [str(w) for w in _tracker(deployment).get_ticket(two).depends_on] == [one]


def test_a_new_card_named_like_a_card_is_never_taken_for_it(deployment):
    """A new card has no number yet: a title that holds one is no card it could be itself."""
    one = _opened("Store the records")

    assert _opened(f"Follow up {one}", one)


# ── 3. only what the text adds ───────────────────────────────────────────────────────────────────

def test_a_card_in_a_circle_written_elsewhere_is_edited_and_its_wait_taken_away(deployment):
    """A circle written on the vendor's own screen is the start door's to hold and say: the edit
    of the card's description is not refused for it, and the edit that ends it goes through."""
    one, two, three = _in_a_line(deployment)
    _tracker(deployment).update_body(three, _text(one))          # as the vendor's screen writes

    described = _act("card_edit", issue=three,
                     body=_text(one, body=TEXT.replace("Count the records.", "Count them all.")))
    ended = _act("card_edit", issue=three, body=TEXT)

    assert described.ok, described.message
    assert ended.ok, ended.message
    assert _tracker(deployment).get_ticket(three).depends_on == []


def test_what_the_text_adds_is_read_by_the_card_and_not_by_its_spelling():
    from beeverforge.product.waits_written import added

    had = _text("#1", "acme/web#2")

    assert added(had, _text("1", "#2", "#3"), default_repo="acme/web") == ["#3"]
    assert added(had, _text("acme/api#2"), default_repo="acme/web") == ["acme/api#2"], (
        "a card of another repository was taken for this one's of the same number")
    assert added(had, _text("the list of records"), default_repo="acme/web") == [], (
        "words that name no card were judged as a card")
    assert added("", _text("#4", "#4", "#5")) == ["#4", "#5"]
    assert added(_text("#1"), "---\ndepends_on: [oops\n---\n\nx") == []


# ── 4. the board ─────────────────────────────────────────────────────────────────────────────────

def test_a_board_that_could_not_be_read_writes_no_wait_and_one_never_asked_is_never_read(
        deployment, monkeypatch):
    from beeverforge.product import board

    one, two = _opened("Store the records"), _opened("Show the records")
    before = _as_it_is(deployment, two)
    read: list[str] = []

    def _down(*_a, **_k):
        read.append("board")
        return [], "the board is out of reach"

    monkeypatch.setattr(board, "read_board", _down)

    held = _act("card_edit", issue=two, body=_text(one))
    plain = _act("card_edit", issue=one, body=TEXT.replace("Count the records.", "Count them."))

    assert not held.ok and held.code == "unavailable", held
    assert one in held.message and "Nothing changed" in held.message, held.message
    assert _as_it_is(deployment, two) == before
    assert plain.ok and read == ["board"], (plain.message, read)


# ── 5. the census ────────────────────────────────────────────────────────────────────────────────

#: Every function of `beeverforge/` that writes a card's text and can write a wait into it, and the
#: function of the same file that asks the rule before the text is written.
ASK = {
    ("beeverforge/actions/catalog.py", "_card_create"): "_card_create",
    ("beeverforge/actions/catalog.py", "_card_edit"): "_card_edit",
    ("beeverforge/product/module.py", "correct_split"): "correct_split",
    ("beeverforge/product/unfiled_waits.py", "_settle_one"): "_settle_one",
    # the breakdown asks for every front at once: a circle runs through fronts not filed yet
    ("beeverforge/product/module.py", "_file_one"): "file_issues",
    # the Tech Lead is asked only about cards a wait may be on: open on the board, and none that
    # waits for this one down the chain (read through the tracker, `_waits_for_this_one`). A
    # criterion that needs a card names that card itself (`_route_not_ready`): a circle it would
    # close is held at the start and said there, as one written on the vendor's own screen is
    ("beeverforge/runtime/temporal/activities.py", "_decide_the_waits"): "_waits_to_judge",
}
#: The names that ask: the rule, the question every door that writes a card's text asks it
#: through, and the two readings of it a breakdown and the Tech Lead hold the cards with.
RULE = frozenset({"_a_wait_that_cannot_be", "a_wait_refused", "_its_waits_refused", "_Waits",
                  "_waits_for_this_one"})
#: Every other writer of a card's text, and why what the card waits for is, after it, what it was.
KEEP = {
    ("beeverforge/onboarding/preview_propose.py", "_as_card"):
        "the platform's own card proposing a preview, whose fence names no wait",
    ("beeverforge/onboarding/records_card.py", "file"):
        "the platform's own card for the design records, which waits for nothing",
    ("beeverforge/onboarding/records_card.py", "_made_whole"):
        "the platform's own card for the design records, which waits for nothing",
    ("beeverforge/onboarding/records_cited.py", "_correct_one"):
        "a moved record's path, rewritten in the text as it was read",
    ("beeverforge/ops/impediment.py", "_report"):
        "the factory's own impediment card, whose text has no fence of waits",
    ("beeverforge/product/criterion_kinds.py", "written_on_the_card"):
        "each criterion's proof, into the fence as it was read",
    ("beeverforge/product/unfiled_waits.py", "amend"):
        "a sentence about a part now filed, in the text as read: it adds no wait, and one it takes "
        "out belonged to a requirement that is out of force",
    ("beeverforge/product/module.py", "file_ticket"):
        "a card a person asked for: its fence is the requester's, the words go under a heading",
    ("beeverforge/product/module.py", "file_defect"):
        "a defect a person reported: its fence is the requester's, the words go under a heading",
    ("beeverforge/product/module.py", "accept_manual_verify"):
        "who accepted the verification by hand, into the fence as it was read",
    ("beeverforge/product/module.py", "refine"): "the criteria's section, in the text as read",
    ("beeverforge/product/module.py", "correct_card"):
        "one section of the text, every other line as it was read",
    ("beeverforge/product/module.py", "write_the_instruction"):
        "the criteria's and the instruction's sections, in the text as read",
    ("beeverforge/product/module.py", "_written_and_resumed"):
        "the criteria's and the instruction's sections, in the text as read",
    ("beeverforge/product/module.py", "align_card"):
        "the sections a requirement derives, in the text as read",
    ("beeverforge/product/module.py", "repoint_orphans"): "the Source section, in the text as read",
    ("beeverforge/product/shared_files.py", "_edited"):
        "the shared material's section, in the text as read",
    ("beeverforge/runtime/ready.py", "file_what_was_pasted"):
        "a section of filed material, after the text as read",
    ("beeverforge/runtime/temporal/activities.py", "_say_what_it_delivers"):
        "what the card delivers, into the fence as it was read",
    ("beeverforge/runtime/temporal/activities.py", "_record_the_areas"):
        "the areas the card is expected to touch (#1162): two keys of the fence, edited in place, "
        "and every other byte of it as it was read",
    ("beeverforge/runtime/temporal/activities.py", "_do_split"):
        "a split's part waits for what its card waited for, as read, and the parts before it",
    ("beeverforge/runtime/temporal/asks.py", "_write_what_the_record_settled"):
        "a section of answers, in the text as read",
    ("beeverforge/runtime/temporal/asks.py", "write_the_answer_on_the_card"):
        "a section of answers, in the text as read",
}
#: Where a write of a card's text is not a door but the port: a row implementing it, and the
#: in-memory harness a contributor's adapter is run against.
ROWS = ("beeverforge/adapters/", "beeverforge/testing/")
WRITES = ("update_body", "create_ticket")


def _functions(body):
    """The functions a module or class defines — methods included, nested functions not: a write
    inside a function's own helper belongs to the function."""
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node
        elif isinstance(node, ast.ClassDef):
            yield from _functions(node.body)


def _named(node: ast.AST) -> set[str]:
    return ({x.id for x in ast.walk(node) if isinstance(x, ast.Name)}
            | {x.attr for x in ast.walk(node) if isinstance(x, ast.Attribute)})


def _calls(fn: ast.AST, name: str) -> bool:
    return any(isinstance(x, ast.Call) and isinstance(x.func, (ast.Name, ast.Attribute))
               and (getattr(x.func, "id", "") or getattr(x.func, "attr", "")) == name
               for x in ast.walk(fn))


def _every_function() -> dict[tuple[str, str], ast.AST]:
    found: dict[tuple[str, str], ast.AST] = {}
    for path in sorted((ROOT / "beeverforge").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        for fn in _functions(parsed(path).body):
            found[(rel, fn.name)] = fn
    return found


@pytest.mark.whole_tree
def test_every_writer_of_a_cards_text_asks_the_rule_or_says_why_it_need_not():
    functions = _every_function()
    writers = {key for key, fn in functions.items()
               if not key[0].startswith(ROWS) and any(_calls(fn, w) for w in WRITES)}

    assert writers == set(ASK) | set(KEEP), (
        f"a new writer of a card's text asks the rule before it writes "
        f"(`waits_written.a_wait_refused`), or is named in KEEP with why what the card waits for "
        f"is what it was: {sorted(writers - set(ASK) - set(KEEP))}; gone: "
        f"{sorted((set(ASK) | set(KEEP)) - writers)}")
    assert not set(ASK) & set(KEEP)
    for (rel, writer), asker in ASK.items():
        assert _named(functions[(rel, asker)]) & RULE, f"{rel}::{asker} does not ask, for {writer}"
    # …and each name that asks is the rule, or asks it
    assert _calls(functions[("beeverforge/actions/catalog.py", "_its_waits_refused")],
                  "a_wait_refused")
    assert _calls(functions[("beeverforge/product/waits_written.py", "a_wait_refused")],
                  "_a_wait_that_cannot_be")
