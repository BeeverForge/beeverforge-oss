"""No circle of waits is ever filed, nor made by an edit, and no card of one is started.

SEEN ON A DEPLOYMENT: a breakdown filed three cards that each waited for the next. The filing logged
it and filed them "in their own order"; the pickup did not hold a card for its own circle, so all
three started at once; and a person found the circle and undid it by hand.

What these pin: a breakdown whose cards wait in a circle is sent back to its writer before any of it
reaches the board, with the circle itself, and the cards still in one are not filed while the rest
is; the circle may go through cards the board holds already, or through a card waiting on the part
being filed; an edit that would close one is refused, showing it; and where one exists already, the
pickup, a start by name, the queue's order and the board hold its cards and the ones behind it, say
the circle, and let everything else start.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

import beeverforge.runtime.temporal.activities as acts
from beeverforge.contracts.waiting import section
from beeverforge.product.triage import Ticket as BoardCard
from beeverforge.runtime import circles, ready
from tests.test_a_breakdown_ends_with_every_card_on_the_board import (  # noqa: F401 — a fixture
    _a_door_of_this_tests,
    _break_down,
    _card,
    _front,
    _Live,
)
from tests.test_a_card_waits_for_the_cards_it_depends_on import _floor, _scan, _world

A, B, C, FREE = "Store the records", "Show the records", "Export the records", "Count the records"


def _titles(live) -> list[str]:
    return [t.title for t in live.cards.values()]


def _on_board(number, *waits, title="", req=66, mark="", state="open"):
    body = (f"---\ndepends_on: {json.dumps(list(waits))}\ndepends_on_decided_by: tech-lead\n---\n\n"
            f"## Objective\n\nx\n\n## Source\n\nExecutes **REQ-{req:04d}** in `a/docs` — `0066.md`."
            + (section(mark) if mark else ""))
    return BoardCard(number=number, title=title or f"Card {number}", body=body, column="Backlog",
                     state=state)


# ── 1. a breakdown ───────────────────────────────────────────────────────────────────────────────

def test_a_circle_of_three_goes_back_to_its_writer_and_is_filed_as_the_order_it_answers(
        tmp_path, monkeypatch):
    live = _Live()
    results, _, prompts = _break_down(
        tmp_path, monkeypatch, live, [_front(A, 3), _front(B, 1), _front(C, 2)],
        {"waits": [{"card": 1, "builds_on": [], "depends_on": [], "because": "it comes first"}]})

    assert [r.ok for r in results] == [True] * 3 and len(prompts) == 1
    for title in (A, B, C):
        assert f"“{title}”" in prompts[0], "the writer was not shown the circle"
    assert _titles(live) == [A, B, C]
    assert _card(live, A).depends_on == []
    assert _card(live, B).depends_on == [results[0].ref]
    assert _card(live, C).depends_on == [results[1].ref]


def test_a_circle_its_writer_leaves_is_not_filed_and_the_rest_of_the_breakdown_is(
        tmp_path, monkeypatch):
    live = _Live()
    results, _, prompts = _break_down(
        tmp_path, monkeypatch, live, [_front(B, 2), _front(A, 3), _front(C, 2), _front(FREE)],
        {"waits": []}, None)

    assert [r.ok for r in results] == [True, False, False, True]
    assert sorted(_titles(live)) == sorted([B, FREE]), "a card of the circle reached the board"
    assert _card(live, B).waits_unread == [A], "the card behind it lost its wait"
    for refused in results[1:3]:
        assert f"“{A}”" in refused.found and f"“{C}”" in refused.found and "circle" in refused.found
    assert 1 <= len(prompts) <= 2, "it was asked for ever"


def test_the_cards_of_a_circle_are_asked_for_again_while_a_round_is_left(tmp_path, monkeypatch):
    results, _, _ = _break_down(tmp_path, monkeypatch, _Live(), [_front(A, 2), _front(B, 1)],
                                rounds_left=1)

    assert [(r.ok, r.retry) for r in results] == [(False, True)] * 2


def test_a_card_that_waits_for_itself_goes_back_and_is_not_read_as_waiting_for_nothing(
        tmp_path, monkeypatch):
    live = _Live()
    results, _, prompts = _break_down(tmp_path, monkeypatch, live, [_front(A, 1), _front(FREE)])

    assert [r.ok for r in results] == [False, True] and _titles(live) == [FREE]
    assert len(prompts) >= 1 and "circle" in results[0].found


def test_the_decomposition_keeps_a_card_that_names_itself(tmp_path):
    from beeverforge.product.role import positions_of_others

    assert positions_of_others([2, 1, 9, 0, 2], 1, 3) == [2, 1]


def test_a_circle_through_cards_already_on_the_board_is_found_by_the_part_they_wait_on(
        tmp_path, monkeypatch):
    """#7 waits on the part this breakdown is to file, #8 waits for #7, and the part says it needs
    #8: filed as drafted, its number on #7 would close the circle."""
    live = _Live(_on_board("7", mark=A), _on_board("8", "#7"), _on_board("9"))
    results, _, prompts = _break_down(
        tmp_path, monkeypatch, live, [_front("Records", completes=A, depends_on=["#8"])],
        {"waits": [{"card": 1, "builds_on": [], "depends_on": ["#9"]}]})

    assert "#8" in prompts[0] and "#7" in prompts[0]
    assert results[0].ok and _card(live, "Records").depends_on == ["#9"]
    assert live.get_ticket("#7").depends_on == [results[0].ref]


def test_a_circle_the_review_closes_by_rewriting_a_card_is_found_too(tmp_path, monkeypatch):
    live = _Live()
    results, _, _ = _break_down(
        tmp_path, monkeypatch, live, [_front(A, proves_with=[]), _front(B, 1)],
        {"proves_with": ["test"], "builds_on": [2]}, {"waits": []}, {"waits": []})

    assert [r.ok for r in results] == [False, False] and _titles(live) == []


def test_a_breakdown_with_no_circle_asks_nothing(tmp_path, monkeypatch):
    live = _Live(_on_board("7", "#8"), _on_board("8", "#7"))
    results, _, prompts = _break_down(tmp_path, monkeypatch, live,
                                      [_front(A, depends_on=["#7"]), _front(B, 1)])

    assert [r.ok for r in results] == [True, True] and prompts == [], (
        "a circle the board held already was laid on this breakdown")


# ── 2. an edit ───────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("number, wait, shown", [
    ("1", "#1", "itself (#1)"),
    ("3", "#1", "#1, which already waits for it (#3 → #1 → #2 → #3)"),
    ("5", "#4", "#4, which already waits for it (#5 → #4 → #5)"),       # #4 waits on #5's title
    ("3", "#6", ""),                                                  # #6 is delivered
    ("6", "#9", "#9, which is not on the board")])
def test_an_edit_that_closes_a_circle_is_refused_showing_it(number, wait, shown):
    from beeverforge.product.module import _a_wait_that_cannot_be

    board = [_on_board("1", "#2"), _on_board("2", "#3"), _on_board("3"),
             _on_board("4", mark="The fifth"), _on_board("5", title="The fifth"),
             _on_board("6", "#3", state="closed")]
    assert _a_wait_that_cannot_be(number, [wait], board) == shown


def test_a_jira_key_in_another_case_and_a_second_repositorys_card_close_the_same_circle():
    from beeverforge.product.module import _a_wait_that_cannot_be

    keyed = [_on_board("PROJ-1", "proj-2"), _on_board("PROJ-2")]
    assert "PROJ-2 → PROJ-1 → PROJ-2" in _a_wait_that_cannot_be("PROJ-2", ["proj-1"], keyed)
    two = [_on_board("acme/web#4", "#4"), _on_board("4")]
    assert "already waits for it" in _a_wait_that_cannot_be("4", ["acme/web#4"], two,
                                                            default_repo="acme/api")


def test_the_tech_lead_is_not_asked_about_a_card_that_waits_for_this_one():
    """At the start of a card nobody decided for, a card its text names is no wait it can have when
    that card already waits, down a chain, for this one."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    cards = {"1": ("", "Unlike #3 and #5."), "2": ("#1", ""), "3": ("#2", ""), "5": ("", "")}

    def get_ticket(ref):
        waits, text = cards[str(ref).lstrip("#")]
        fence = f'---\ndepends_on: ["{waits}"]\n---\n\n' if waits else ""
        return parse_ticket_body(id=f"#{str(ref).lstrip('#')}", title="t", repo="o/app",
                                 body=f"{fence}## Objective\n\nx\n\n## Acceptance criteria\n\n- {text}")

    project = SimpleNamespace(name="p", forge=SimpleNamespace(repo="o/app", kind="github"),
                              tracker=SimpleNamespace(repo="o/app", kind="github"))
    asked = acts._waits_to_judge(project, SimpleNamespace(get_ticket=get_ticket), get_ticket("1"))
    assert [ref for ref, _ in asked] == ["#5"]


# ── 3. the pickup ────────────────────────────────────────────────────────────────────────────────

def _said_by_the_pickup(monkeypatch):
    said: list[tuple[str, str]] = []
    monkeypatch.setattr(acts, "_say_on_the_card",
                        lambda project, tracker, ref, text: said.append((ref, text)))
    return said


def test_no_card_of_a_circle_nor_one_behind_it_is_picked_up_and_the_others_are(monkeypatch,
                                                                              tmp_path):
    _world(monkeypatch, tmp_path, cards=[("1", ["2"]), ("2", ["3"]), ("3", ["1"]), ("4", ["3"]),
                                         ("5", []), ("6", ["6"])])
    _floor(monkeypatch, 5)
    said = _said_by_the_pickup(monkeypatch)

    assert _scan() == ["5"]
    told = dict(said)
    assert "#1 → #2 → #3 → #1" in told["1"] and "#2 → #3 → #1 → #2" in told["2"]
    assert "waits on a circle" in told["4"] and "in a circle" in told["3"]
    assert "#6 → #6" in told["6"], "a card that waits for itself was not said to"


def test_once_a_person_corrects_the_circle_the_cards_start_in_turn(monkeypatch, tmp_path):
    _world(monkeypatch, tmp_path, cards=[("1", []), ("2", ["3"]), ("3", ["1"])])
    _floor(monkeypatch, 5)

    assert _scan() == ["1"]


# ── 4. a start by name ───────────────────────────────────────────────────────────────────────────

@pytest.fixture
def door(monkeypatch):
    """`ready.before_the_lane` over a board of `{ref: its waits}`; the pre-flight is this test's."""
    board: dict[str, object] = {}
    said: list[tuple[str, str]] = []
    ran: list[str] = []

    def get_ticket(ref):
        found = board[str(ref).lstrip("#")]
        if isinstance(found, Exception):
            raise found
        return SimpleNamespace(id=f"#{ref}", state="open", depends_on=list(found), waits_unread=[])

    monkeypatch.setattr(acts, "_tracker_for", lambda p: SimpleNamespace(get_ticket=get_ticket))
    monkeypatch.setattr(acts, "_say_on_the_card", lambda p, t, ref, text: said.append((ref, text)))
    monkeypatch.setattr(acts, "_do_preflight", lambda inp: ran.append(inp.issue) or
                        SimpleNamespace(verdict="fit", degraded="", children=[], kind="", plan="",
                                        would_have_held=""))
    project = SimpleNamespace(name="p", language="en", tracker=SimpleNamespace(repo="o/app"),
                              forge=SimpleNamespace(repo="o/app"))
    ready._TRIED.clear()

    def ask(ref, cards):
        board.clear()
        board.update(cards)
        return ready.before_the_lane(project, ref)

    return SimpleNamespace(ask=ask, said=said, ran=ran)


@pytest.mark.the_door
@pytest.mark.parametrize("mode", [ready.SHADOW, ready.GATE])
@pytest.mark.parametrize("ref", ["1", "3", "4"])
def test_a_start_by_name_starts_no_card_of_a_circle_nor_one_behind_it(door, monkeypatch, ref, mode):
    monkeypatch.setattr(ready, "mode_of", lambda p: mode)
    answer = door.ask(ref, {"1": ["#2"], "2": ["#3"], "3": ["#1"], "4": ["#1"]})

    assert not answer.ok and answer.circle and door.ran == []
    assert "→" in answer.said and door.said == [(ref, answer.said)]


@pytest.mark.the_door
def test_a_card_that_waits_with_no_circle_is_the_pre_flights_to_judge(door, monkeypatch):
    monkeypatch.setattr(ready, "mode_of", lambda p: ready.GATE)

    assert door.ask("1", {"1": ["#2"], "2": [], "3": ["#1"]}).ok and door.ran == ["1"]
    assert door.ask("1", {"1": ["#9"]}).ok and door.ran == ["1", "1"], "a card not there held it"


@pytest.mark.the_door
def test_a_chain_that_could_not_be_read_is_not_a_chain_with_no_circle(door, monkeypatch):
    monkeypatch.setattr(ready, "mode_of", lambda p: ready.GATE)
    answer = door.ask("1", {"1": ["#2"], "2": RuntimeError("503 from the forge")})

    assert not answer.ok and "#2 could not be read" in answer.could_not_run and door.ran == []


def test_not_even_force_starts_a_card_of_a_circle(monkeypatch):
    from beeverforge.actions import catalog

    monkeypatch.setattr(ready, "before_the_lane", lambda *a, **k: ready.Ready(
        ok=False, card="1", said="#1 → #2 → #1", circle=("#1", "#2", "#1")))
    monkeypatch.setattr(catalog, "_a_product_admin", lambda found, by: True)
    bad, _ = asyncio.run(catalog._not_verified_before_the_lane(
        SimpleNamespace(name="p"), "1", by="ana", force=True))

    assert bad is not None and not bad.ok and "#1 → #2 → #1" in bad.message


# ── 5. the queue, the Tech Lead and the board say it ─────────────────────────────────────────────

def _queued(**waits):
    from beeverforge.contracts import Ticket

    return {ref: Ticket(id=f"#{ref}", title=f"Card {ref}", objective="x", repo="o/app",
                        depends_on=list(on)) for ref, on in
            ((k.lstrip("_"), v) for k, v in waits.items())}


def test_a_card_of_a_circle_has_no_number_in_the_queue():
    from beeverforge.runtime.pickup_order import places

    read = _queued(_1=["#2"], _2=["#1"], _3=["#2"], _4=[])
    found = places(list(read), read)

    assert [found[r].position for r in "1234"] == [None, None, None, 1]
    assert found["1"].circle == ("#1", "#2", "#1") and found["3"].circle == ("#2", "#1", "#2")
    assert found["4"].circle == ()


def test_the_tech_lead_reads_the_circle_and_who_may_end_it():
    from beeverforge.runtime.pickup_order import places
    from beeverforge.techlead import sight

    read = _queued(_1=["#2"], _2=["#1"], _4=[])
    edges = sight.render_edges(list(read.values()))
    queue = sight.render_queue(list(read.values()), {}, places=places(list(read), read))

    assert "#1 → #2 → #1" in edges and "propose" in edges and "product admin" in edges
    [line] = [x for x in queue.splitlines() if x.startswith("- #1 ")]
    assert "circle of waits" in line and "ready to start" not in line
    assert "circle" not in sight.render_edges(list(_queued(_1=["#2"], _2=[]).values()))


@pytest.mark.parametrize("language, words", [("en", "circle of waits"),
                                             ("pt-BR", "círculo de esperas")])
def test_the_board_shows_the_cards_of_a_circle_as_blocked_with_it(language, words):
    from beeverforge.product.board_view import compose

    tickets = [_on_board("1", "#2"), _on_board("2", "#1"), _on_board("3", "#1"), _on_board("4")]
    board = compose(SimpleNamespace(name="acme"), tickets=tickets, stages={"Backlog": "backlog"},
                    verdicts=dict.fromkeys("1234"), todo=[], language=language)
    at = {c["ref"]: c for c in board["columns"]["backlog"]}

    for ref in "123":
        assert at[ref]["ready"] is False and words in at[ref]["reason"] and "→" in at[ref]["reason"]
    assert at["4"]["ready"] is True


def test_a_card_named_with_its_own_repository_is_the_same_card_on_the_board():
    from beeverforge.product.board_view import compose

    tickets = [_on_board("1", "acme/api#2"), _on_board("2", "#1")]
    board = compose(SimpleNamespace(name="acme", forge=SimpleNamespace(repo="acme/api")),
                    tickets=tickets, stages={"Backlog": "backlog"},
                    verdicts=dict.fromkeys("12"), todo=[], language="en")
    assert [c["ready"] for c in board["columns"]["backlog"]] == [False, False]


def test_a_circle_through_a_queued_card_and_one_in_the_backlog_is_said_on_both():
    from beeverforge.product.board_view import compose

    one, two = _on_board("1", "#2"), _on_board("2", "#1")
    one = one.model_copy(update={"column": "To Do"})
    queued = _queued(_1=["#2"])
    board = compose(SimpleNamespace(name="acme"), tickets=[one, two],
                    stages={"Backlog": "backlog", "To Do": "todo"}, verdicts={"2": None},
                    todo=list(queued.values()), language="en")

    assert board["columns"]["todo"][0]["circle"] == ["#1", "#2", "#1"]
    assert board["columns"]["todo"][0]["position"] is None
    assert board["columns"]["backlog"][0]["ready"] is False


def test_the_queue_the_role_proposes_leaves_a_circle_out_and_says_it():
    from beeverforge.product.module import _not_waiting

    tickets = [_on_board("1", "#2"), _on_board("2", "#1"), _on_board("4")]
    kept, said = _not_waiting(tickets, tickets, "en")

    assert [t.number for t in kept] == ["4"] and "#1 → #2 → #1" in said


# ── 6. the graph ─────────────────────────────────────────────────────────────────────────────────

def test_the_circle_said_is_the_real_one_and_the_shortest():
    graph = {1: [2, 4], 2: [3], 3: [1], 4: [1], 5: [3], 6: []}

    assert circles.through(graph, 1) == [1, 4, 1] and circles.through(graph, 2) == [2, 3, 1, 2]
    assert circles.through(graph, 5) == [] and circles.ahead_of(graph, 5) == [3, 1, 2, 3]
    assert circles.ahead_of(graph, 6) == [] and len(circles.every(graph)) == 2


def test_a_chain_longer_than_is_followed_is_not_known_and_never_no_circle():
    def read(ref):
        return SimpleNamespace(state="open", depends_on=[f"#{int(str(ref).lstrip('#')) + 1}"],
                               waits_unread=[], id=ref)

    found, why = circles.of_a_card("#1", read, key_of=circles.key, gone=lambda exc: False)
    assert found == [] and "more than" in why


def test_the_writers_answer_is_taken_for_the_cards_of_the_circle_alone(tmp_path, monkeypatch):
    live = _Live()
    results, _, _ = _break_down(
        tmp_path, monkeypatch, live, [_front(A, 2), _front(B, 1), _front(C, 2)],
        {"waits": [{"card": 1, "builds_on": []}, {"card": 3, "builds_on": []}]})

    assert [r.ok for r in results] == [True] * 3
    assert _card(live, C).depends_on == [results[1].ref], "a card outside the circle lost its wait"
