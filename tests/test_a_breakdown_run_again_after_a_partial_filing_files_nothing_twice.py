"""A breakdown round run again after it filed only some of its cards files nothing twice, and leaves
no card it already wrote without a place on the board.

WHY THIS IS ASKED. `ProductBreakdownWorkflow` runs a round again when its worker went away
(restarted by an install, silent past its heartbeat). The round may have filed some of its cards by
then, and the run again must find them: a person who asks again, and the workflow that does, are
promised that what is already there is not filed twice.

Each case runs the real `file_issues` and `_file_one` twice, the first killed the way a worker is
(an exception that is not an `Exception`, so no `except` of the module swallows it):

- killed between two cards: the second run files only the cards the first did not, each of the
  others found by its title or by the number its front claims, and no title is on the board twice;
- killed AFTER a card was written and BEFORE it was placed in its column, which is the one window
  where a card is on the board and the first run's record knows nothing of it: the second run finds
  the card and places it, instead of leaving it for ever in no column;
- a card a person has already moved is never moved back by the second run;
- a card that stands in a column is never moved, whoever put it there: one a person wrote or moved
  by hand has no record of the factory's either, and any breakdown may find it by its title; the
  column is the one the breakdown's own board read shows, a card that read does not show is left;
- what the second run cannot find: a front the writer words differently on the second pass. That
  is a card of another title, nothing a title can match, and it is said in the last test rather than
  assumed away.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.lifecycle import record
from beeverforge.observability.metrics import InMemoryMetricsSink
from beeverforge.product.role import IssueDraft
from tests.test_a_refused_front_files_its_dependents_as_waiting import _module

ALPHA, BETA, GAMMA = ("Store every delivered version", "Show the history of versions",
                      "Export the list of clients")


@pytest.fixture(autouse=True)
def _the_record(monkeypatch):
    """A deployment's store that keeps a card's record, shared by the door and by what reads it."""
    sink = InMemoryMetricsSink()
    monkeypatch.setattr(record, "keyed_sink", lambda: sink)
    return sink


class _Killed(BaseException):
    """The worker going away: nothing in the module may catch it."""


class _Forge:
    """A tracker and its board that outlive a killed run, as the real ones do."""

    def __init__(self):
        self.cards: list[SimpleNamespace] = []
        self.placed: list[tuple[str, str]] = []
        self.die_on_create_number: int | None = None
        self.die_before_placing: str | None = None
        self.die_before_the_door: bool = False
        self.queued_by_a_person: set[str] = set()

    # tracker
    def find_ticket(self, *, title: str):
        found = [c for c in self.cards if c.title == title and c.state == "open"]
        return found[-1].number if found else None

    def create_ticket(self, *, title: str, body: str, **_kw) -> str:
        if self.die_on_create_number == len(self.cards) + 1:
            raise _Killed
        number = f"#{100 + len(self.cards) + 1}"
        self.cards.append(SimpleNamespace(number=number, title=title, body=body, state="open"))
        return number

    def ticket_url(self, ref: str) -> str:
        return f"https://forge/a/b/issues/{ref.lstrip('#')}"

    def get_ticket(self, ref: str):
        if self.die_before_the_door:
            raise _Killed
        card = next((c for c in self.cards if c.number == ref), None)
        return SimpleNamespace(title=card.title if card else "", state="open", raw="")

    def comment(self, *_a, **_k):
        return None

    # board
    def add_item(self, *, issue_url):
        return True

    def set_column(self, *, issue, issue_url, name):
        if self.die_before_placing == issue:
            raise _Killed
        self.placed.append((issue, name))
        return True

    def read(self, **_k):
        """The board as the module reads it: a card's number bare (`101`), as vendors give it."""
        return [SimpleNamespace(number=c.number.lstrip("#"), title=c.title, body=c.body,
                                state=c.state, column=getattr(c, "column", ""))
                for c in self.cards], ""

    @property
    def titles(self) -> list[str]:
        return [c.title for c in self.cards]


def _front(title: str, **kw) -> IssueDraft:
    return IssueDraft(title=title, objective="o", acceptance_criteria=["an observable criterion"],
                      proves_with=["test"], cites=66, builds_on=[], depends_on=[], **kw)


def _run(tmp_path, monkeypatch, forge: _Forge, fronts, *, read=None):
    mod, requirement = _module(tmp_path, monkeypatch, forge, fronts,
                               read_board=read or forge.read)
    monkeypatch.setattr(mod, "_vetter", lambda req, tr: (lambda draft: (draft, "")))
    monkeypatch.setattr(mod, "_born_in_the_queue", lambda *a, **k: None)
    return mod.file_issues(requirement, actor="<@U1>", tracker=forge, board=forge)


def _run_both(tmp_path, monkeypatch, forge: _Forge, fronts, second=None):
    with pytest.raises(_Killed):
        _run(tmp_path, monkeypatch, forge, fronts)
    forge.die_on_create_number = None
    forge.die_before_placing = None
    forge.die_before_the_door = False
    return _run(tmp_path, monkeypatch, forge, fronts if second is None else second)


def test_a_round_killed_between_two_cards_files_only_the_rest_when_run_again(
        tmp_path, monkeypatch):
    forge = _Forge()
    forge.die_on_create_number = 3
    fronts = [_front(ALPHA), _front(BETA), _front(GAMMA)]

    results = _run_both(tmp_path, monkeypatch, forge, fronts)

    assert sorted(forge.titles) == sorted([ALPHA, BETA, GAMMA]), forge.titles
    assert [r.ok for r in results] == [True, True, True]
    assert [r.existed for r in results] == [True, True, False]
    assert len(forge.cards) == 3, "the same work was filed twice"


def test_a_front_that_claims_the_card_the_killed_round_filed_reuses_it_by_its_number(
        tmp_path, monkeypatch):
    """The second decomposition is shown the cards the requirement already has, and may say a front
    is carried by one of them instead of writing it again; the claim is verified on the board."""
    forge = _Forge()
    forge.die_on_create_number = 2
    first = [_front(ALPHA), _front(BETA)]
    with pytest.raises(_Killed):
        _run(tmp_path, monkeypatch, forge, first)
    forge.die_on_create_number = None
    [alpha] = forge.cards
    # the writer words the first front differently now, and names the card that carries it
    second = [_front("Keep each delivered version", already_on_board=alpha.number.lstrip("#")),
              _front(BETA)]

    results = _run(tmp_path, monkeypatch, forge, second)

    assert len(forge.cards) == 2 and forge.titles == [ALPHA, BETA], forge.titles
    assert results[0].ref == alpha.number and results[0].existed


def test_a_card_written_before_its_door_was_gone_through_is_placed_by_the_run_again(
        tmp_path, monkeypatch):
    """THE WINDOW. The worker died after the card was written and before the door recorded and
    placed it: the card is on the board, and nothing but the run again knows it has no column."""
    forge = _Forge()
    forge.die_before_the_door = True
    fronts = [_front(ALPHA)]

    with pytest.raises(_Killed):
        _run(tmp_path, monkeypatch, forge, fronts)
    assert forge.placed == [] and len(forge.cards) == 1, "the case did not open the window"
    forge.die_before_the_door = False
    results = _run(tmp_path, monkeypatch, forge, fronts)

    assert len(forge.cards) == 1, "the card was written twice"
    assert results[0].existed
    assert [issue for issue, _ in forge.placed] == ["101"], (
        "the card the first run wrote was left without a column", forge.placed)


def test_a_card_whose_placement_was_recorded_is_left_to_the_record_not_placed_again(
        tmp_path, monkeypatch, _the_record):
    """Killed inside the placement itself: the door had recorded the transition, so the hourly
    round places it again from the record, and the run again must not do it a second time."""
    forge = _Forge()
    forge.die_before_placing = "101"
    fronts = [_front(ALPHA)]

    with pytest.raises(_Killed):
        _run(tmp_path, monkeypatch, forge, fronts)
    assert record.read(_the_record, "books", "101").rows, "the door did not record the filing"
    forge.die_before_placing = None
    _run(tmp_path, monkeypatch, forge, fronts)

    assert forge.placed == [], "the run again placed a card whose record owns the placement"


def test_a_card_that_was_placed_is_not_placed_again_by_the_run_again(tmp_path, monkeypatch):
    forge = _Forge()
    fronts = [_front(ALPHA)]
    _run(tmp_path, monkeypatch, forge, fronts)
    placed_once = list(forge.placed)
    assert placed_once

    _run(tmp_path, monkeypatch, forge, fronts)

    assert forge.placed == placed_once, "a card already in its column was moved again"


def _a_persons_card(forge: _Forge, title: str, column: str):
    """A card written by hand, or by another tool: the factory has no record of it."""
    number = forge.create_ticket(title=title, body="Written by a person.")
    forge.cards[-1].column = column
    return number


@pytest.mark.parametrize("claimed", [False, True], ids=["by its title", "by its number"])
def test_a_card_a_person_put_in_a_column_is_found_and_never_moved(tmp_path, monkeypatch, claimed):
    """A first breakdown, nothing killed: the front is a card a person wrote, which is being built.
    It carries the front, and it stays where it stands."""
    forge = _Forge()
    number = _a_persons_card(forge, ALPHA, "In progress")
    claim = {"already_on_board": number.lstrip("#")} if claimed else {}

    results = _run(tmp_path, monkeypatch, forge, [_front(ALPHA, **claim)])

    assert len(forge.cards) == 1 and results[0].existed and results[0].ref == number
    assert forge.placed == [], "a person's card was pulled out of its column"


def _reads_of_a_breakdown_that_finds_three_cards(tmp_path, monkeypatch, column: str):
    forge = _Forge()
    for title in (ALPHA, BETA, GAMMA):
        forge.create_ticket(title=title, body="Written by a person.")
        forge.cards[-1].column = column
    reads: list[int] = []

    def counted(**k):
        reads.append(1)
        return forge.read(**k)

    _run(tmp_path, monkeypatch, forge, [_front(ALPHA), _front(BETA), _front(GAMMA)], read=counted)
    return len(reads), len(forge.placed)


def test_finding_a_card_with_no_record_costs_no_read_of_the_board(tmp_path, monkeypatch):
    """The column of a found card comes from the read the breakdown already made, whatever the
    store keeps (here one that keeps records): placing the three cards that stand in no column
    reads the board exactly as often as leaving the three that stand in one."""
    placing, placed = _reads_of_a_breakdown_that_finds_three_cards(tmp_path, monkeypatch, "")
    leaving, left = _reads_of_a_breakdown_that_finds_three_cards(tmp_path, monkeypatch, "Doing")

    assert (placed, left) == (3, 0)
    assert placing == leaving, f"placing read the board {placing - leaving} more times"


def _found_but_shown_as(forge: _Forge, monkeypatch, *, card: str, shown: list[tuple[str, str]]):
    """A card the tracker finds by its title, and a board read showing `shown` (number, column)."""
    forge.create_ticket(title=ALPHA, body="Written by a person.")
    forge.cards[-1].number = card
    monkeypatch.setattr(forge, "read", lambda **_k: (
        [SimpleNamespace(number=n, title=ALPHA, body="", state="open", column=c)
         for n, c in shown], ""))


@pytest.mark.parametrize(
    "card, shown",
    [("owner/web#3", [("3", "")]),            # another repository's card is not the plain 3
     ("#101", []),                            # a card the board read does not contain
     ("#101", [("102", "")])],                # a read that shows other cards only
    ids=["another repository", "not on the board", "other cards only"])
def test_a_card_the_board_read_does_not_show_is_left_alone(tmp_path, monkeypatch, card, shown):
    forge = _Forge()
    _found_but_shown_as(forge, monkeypatch, card=card, shown=shown)

    results = _run(tmp_path, monkeypatch, forge, [_front(ALPHA)])

    assert results[0].existed and forge.placed == [], "a card not on the read was placed"


@pytest.mark.parametrize("column, placed", [("", True), ("Doing", False)],
                         ids=["no column", "in a column"])
def test_a_key_in_another_case_is_the_same_card_on_the_read(tmp_path, monkeypatch, column, placed):
    forge = _Forge()
    _found_but_shown_as(forge, monkeypatch, card="dar-1", shown=[("DAR-1", column)])

    _run(tmp_path, monkeypatch, forge, [_front(ALPHA)])

    assert bool(forge.placed) is placed, forge.placed


def test_a_card_in_no_column_of_a_board_that_cannot_be_read_is_left(tmp_path, monkeypatch):
    forge = _Forge()
    forge.die_before_the_door = True
    with pytest.raises(_Killed):
        _run(tmp_path, monkeypatch, forge, [_front(ALPHA)])
    forge.die_before_the_door = False
    monkeypatch.setattr(forge, "read", lambda **k: ([], "the board did not answer"))

    results = _run(tmp_path, monkeypatch, forge, [_front(ALPHA)])

    assert results[0].existed and forge.placed == [], "unread was taken for empty"


def test_a_record_that_cannot_be_read_leaves_the_card_where_it_is(tmp_path, monkeypatch):
    """Unread is not empty: with no way to tell a card never placed from one a person moved, it is
    not placed, and the run again still finds it rather than writing it twice."""
    def unreadable():
        raise record.Unrecordable("the store cannot keep a record")

    forge = _Forge()
    forge.die_before_the_door = True
    fronts = [_front(ALPHA)]
    with pytest.raises(_Killed):
        _run(tmp_path, monkeypatch, forge, fronts)
    forge.die_before_the_door = False
    monkeypatch.setattr(record, "keyed_sink", unreadable)

    results = _run(tmp_path, monkeypatch, forge, fronts)

    assert len(forge.cards) == 1 and results[0].existed and forge.placed == []


def test_a_front_worded_differently_by_the_run_again_is_a_new_card_and_that_is_said_here(
        tmp_path, monkeypatch):
    """THE WINDOW A TITLE CANNOT CLOSE. The second decomposition is a model's: when it words a
    front the first round filed in new words and claims no card for it, nothing matches it. This
    pins what happens, so nobody believes it is covered: a second card, visible on the board."""
    forge = _Forge()
    forge.die_on_create_number = 2

    results = _run_both(tmp_path, monkeypatch, forge, [_front(ALPHA), _front(BETA)],
                        second=[_front("Keep every version that was delivered"), _front(BETA)])

    assert len(forge.cards) == 3 and all(r.ok for r in results)
