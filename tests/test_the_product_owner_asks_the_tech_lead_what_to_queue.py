"""The product owner sees the board and asks the Tech Lead what to queue and in which order
(#1032).

THE RULE THAT BINDS: the product owner SEES the board and has no power to put a card in To do. The
person ASKS, always through the Tech Lead, who decides with ITS authority and answers in place.

  1. the read: six columns, each card's ref, title, requirement and stage; the backlog's readiness
     verdict, the queue's position, what each queued card waits for and whether an ask is in
     flight, the needs-action card's session, and the project's lane;
  2. asking to queue: a ready card is moved through the card's door and its place is said; a card
     that is not ready is refused with the plain reason; one that only a person can settle is put
     to the person first (the ask-first flow), which becomes a needs-action conversation;
  3. asking to reorder: refused when the card would go before one it waits for; otherwise the
     order is applied through the existing reorder mechanism;
  4. every request and its answer is kept (`TL_REQUEST`), bounded, newest first, in both languages.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import AcceptanceCriterion, Ticket
from beeverforge.memory.ledger import TL_REQUEST, fold
from beeverforge.product import board_view, techlead_asks
from beeverforge.product import readiness as rd
from beeverforge.product.triage import Ticket as BoardTicket
from beeverforge.techlead.sight import NotReady

STAGES = {"Backlog": "backlog", "TO-DO": "todo", "In progress": "in_progress",
          "In review": "in_review", "Needs Review": "needs_review",
          "Needs Tech Intervention": "needs_action", "Done": "done"}


def _board_ticket(number, column, title="A card", body="Executes **REQ-0007**", state="open"):
    return BoardTicket(number=str(number), title=title, body=body, column=column, state=state)


def _card(number, *, depends_on=(), title="A card"):
    return Ticket(id=f"#{number}", title=title, repo="acme/app", objective="x",
                  acceptance_criteria=[AcceptanceCriterion(text="It works")],
                  depends_on=list(depends_on), raw="Executes **REQ-0007**")


# ── 1. the read ────────────────────────────────────────────────────────────────────────────────

def _read(**over):
    tickets = [_board_ticket(10, "Backlog", "Ready one"), _board_ticket(11, "Backlog", "Stuck one"),
               _board_ticket(20, "TO-DO", "First"), _board_ticket(21, "TO-DO", "Second"),
               _board_ticket(30, "In progress", "Being built"),
               _board_ticket(40, "In review", "In review"),
               _board_ticket(41, "Needs Review", "A person reviews"),
               _board_ticket(50, "Needs Tech Intervention", "Stopped"),
               _board_ticket(60, "Done", "Shipped")]
    args = dict(
        tickets=tickets, stages=STAGES,
        verdicts={"10": None, "11": NotReady("11", "Stuck one", "It cannot start yet: no check "
                                             "can prove it.", ("no_check",))},
        todo=[_card(20), _card(21, depends_on=["#20"])],
        sessions={"50": "room:a1b2c3d4e5"}, asking={"21"},
        lane={"lane": 1, "running": 1, "cards": ["30"], "waiting": [], "parked": []},
        language="en")
    args.update(over)
    return board_view.compose(SimpleNamespace(name="acme"), **args)


def test_the_board_has_the_six_columns_in_the_order_a_person_reads_them():
    board = _read()
    assert list(board["columns"]) == ["backlog", "todo", "building", "review", "needs_action",
                                      "done"]
    refs = {name: [c["ref"] for c in cards] for name, cards in board["columns"].items()}
    assert refs == {"backlog": ["10", "11"], "todo": ["20", "21"], "building": ["30"],
                    "review": ["40", "41"], "needs_action": ["50"], "done": ["60"]}


def test_a_card_carries_its_ref_title_requirement_and_stage():
    card = _read()["columns"]["building"][0]
    assert card["ref"] == "30" and card["title"] == "Being built"
    assert card["requirement"] == 7 and card["stage"] == "building"


def test_a_backlog_card_carries_the_readiness_verdict_or_its_plain_reason():
    ready, stuck = _read()["columns"]["backlog"]
    assert ready["ready"] is True and ready["reason"] == ""
    assert stuck["ready"] is False and "no check can prove it" in stuck["reason"]


def test_a_card_nobody_checked_is_not_called_ready():
    ready, _stuck = _read(verdicts={})["columns"]["backlog"]
    assert ready["ready"] is None, "a verdict nobody asked for is not a yes"


def test_a_queued_card_carries_its_place_what_it_waits_for_and_whether_an_ask_is_in_flight():
    """A card that waits for a card still open has no number, and says what holds it (T6)."""
    first, second = _read()["columns"]["todo"]
    assert (first["position"], first["waits_for"], first["ask_in_flight"]) == (1, [], False)
    assert (second["position"], second["held_by"], second["waits_for"],
            second["ask_in_flight"]) == (None, ["#20"], ["#20"], True)


def test_a_needs_action_card_carries_the_session_it_is_talked_through_in():
    [stopped] = _read()["columns"]["needs_action"]
    assert stopped["session"] == "room:a1b2c3d4e5"
    assert _read(sessions={})["columns"]["needs_action"][0]["session"] == ""


def test_the_lane_of_the_project_goes_in_the_read():
    lane = _read()["lane"]
    assert lane["lane"] == 1 and lane["running"] == 1 and lane["cards"] == ["30"]


def test_a_board_that_could_not_be_read_says_so_and_is_not_an_empty_board():
    board = board_view.unread("the board could not be read", SimpleNamespace(name="acme"))
    assert board["read"] is False and "could not be read" in board["why"]
    assert all(cards == [] for cards in board["columns"].values())


def test_done_is_bounded_and_says_how_many_there_are():
    done = [_board_ticket(100 + n, "Done") for n in range(board_view.MAX_DONE + 5)]
    board = _read(tickets=done)
    assert len(board["columns"]["done"]) == board_view.MAX_DONE
    assert board["counts"]["done"] == board_view.MAX_DONE + 5


# ── 2. asking to queue ─────────────────────────────────────────────────────────────────────────

class World:
    """What the Tech Lead needs to answer a request, scripted. Moves and reorders are recorded and
    never performed; the ledger is a list."""

    def __init__(self, *, cards=None, todo=(), verdict=None, stage="backlog", language="en",
                 asked=None, move_ok=True, reorder_ok=True):
        self.language = language
        self.cards = cards if cards is not None else {"10": _card(10)}
        self._todo = [_card(n) if isinstance(n, int) else n for n in todo]
        self._verdict, self._stage = verdict, stage
        self.ledger: list = []
        self.moved: list[str] = []
        self.reordered: list[list[str]] = []
        self.asked_first: list[tuple] = []
        self._asked = asked
        self.move_ok, self.reorder_ok = move_ok, reorder_ok
        self.tick = iter(f"2026-12-09T10:{n // 60:02d}:{n % 60:02d}+00:00" for n in range(5000))

    def now(self):
        return next(self.tick)

    def card(self, ref):
        return self.cards.get(str(ref).lstrip("#"))

    def stage_of(self, ref):
        return self._stage

    def todo(self):
        return list(self._todo)

    def verdict(self, card):
        return self._verdict

    async def move_to_todo(self, ref):
        self.moved.append(ref)
        if self.move_ok:
            self._todo.append(self.cards[ref])
        return self.move_ok, "" if self.move_ok else "the door refused"

    async def reorder(self, refs):
        self.reordered.append(list(refs))
        if self.reorder_ok:
            by_ref = {str(c.id).lstrip("#"): c for c in self._todo}
            self._todo = [by_ref[r] for r in refs]
        return self.reorder_ok, "" if self.reorder_ok else "the board cannot rank"

    def ask_first(self, card, questions):
        self.asked_first.append((str(card.id), list(questions)))
        return self._asked or SimpleNamespace(outcome="asked", note="", degraded="")

    def thread_of(self, ref):
        return "room:a1b2c3d4e5" if self.asked_first else ""

    def read_ledger(self):
        return list(self.ledger)

    def write_ledger(self, rows):
        self.ledger.extend(rows)
        return len(rows)


async def test_the_door_is_asked_off_the_loop_that_serves_everybody_else():
    """THE DOOR BEFORE THE LANE BRINGS UP A CHECKOUT AND MAY ASK A MODEL FOR MINUTES. The ask to
    queue is a coroutine on the API's event loop: asked there, every other request of the panel
    waited for one card's rehearsal. It is asked in a thread, as the scan and a start by name
    ask it."""
    import threading

    world = World(todo=[20])
    asked_on: list = []
    world.verdict = lambda ticket: asked_on.append(threading.current_thread()) or None

    answer = await techlead_asks.ask_queue(world, "10", by="ana")

    assert answer["ok"] and len(asked_on) == 1
    assert asked_on[0] is not threading.current_thread(), "the door ran on the event loop"


async def test_a_ready_card_is_queued_through_the_door_and_its_place_is_said():
    world = World(todo=[20])
    answer = await techlead_asks.ask_queue(world, "10", by="ana")
    assert world.moved == ["10"]
    assert answer["ok"] and answer["outcome"] == "queued" and answer["position"] == 2
    assert "number 2 in the queue" in answer["said"]


async def test_a_card_that_is_not_ready_is_refused_with_the_plain_reason():
    reason = "It cannot start yet: the deliverable of this card is a document."
    world = World(verdict=NotReady("10", "A card", reason, ("not_code",)))
    answer = await techlead_asks.ask_queue(world, "10", by="ana")
    assert world.moved == [] and not answer["ok"] and answer["outcome"] == "not-ready"
    assert reason in answer["said"] and answer["said"].startswith("Not queued")
    assert world.asked_first == [], "nobody can settle this by answering"


async def test_a_missing_check_only_a_person_can_settle_is_put_to_the_person_first():
    world = World(verdict=NotReady(
        "10", "A card", "It cannot start yet: no check of the project can prove: the report "
        "is kept.", ("no_check",), (("the report is kept",),)))
    answer = await techlead_asks.ask_queue(world, "10", by="ana")
    assert world.moved == [] and not answer["ok"] and answer["outcome"] == "needs-person"
    [(card, questions)] = world.asked_first
    assert card == "#10" and "the report is kept" in questions[0]
    assert answer["thread"] == "room:a1b2c3d4e5"
    assert "Needs Business Review" in answer["said"] and "no check" in answer["said"]


async def test_a_question_nobody_can_be_asked_is_said_and_never_pretended():
    world = World(verdict=NotReady("10", "A card", "It cannot start yet: no check.", ("no_check",)),
                  asked=SimpleNamespace(outcome="nobody", note="", degraded=""))
    answer = await techlead_asks.ask_queue(world, "10", by="ana")
    assert answer["outcome"] == "not-ready" and answer["thread"] == ""
    assert "nobody" in answer["said"].lower()


async def test_a_card_that_is_not_in_the_backlog_is_not_queued():
    world = World(stage="in_progress")
    answer = await techlead_asks.ask_queue(world, "10", by="ana")
    assert world.moved == [] and answer["outcome"] == "not-in-backlog"


async def test_a_card_already_in_the_queue_is_told_its_place():
    world = World(todo=[20, "10"], cards={"10": _card(10), "20": _card(20)}, stage="todo")
    world._todo = [_card(20), _card(10)]
    answer = await techlead_asks.ask_queue(world, "10", by="ana")
    assert answer["outcome"] == "already" and answer["position"] == 2 and world.moved == []


async def test_a_card_nobody_finds_is_not_found():
    answer = await techlead_asks.ask_queue(World(cards={}), "99", by="ana")
    assert answer["outcome"] == "not-found" and not answer["ok"]


async def test_a_door_that_refuses_the_move_is_said_and_nothing_is_called_queued():
    world = World(move_ok=False)
    answer = await techlead_asks.ask_queue(world, "10", by="ana")
    assert not answer["ok"] and answer["outcome"] == "not-moved"
    assert "queued" not in answer["said"].lower().replace("not queued", "")


async def test_the_answer_is_in_the_language_of_the_project():
    answer = await techlead_asks.ask_queue(World(language="pt-BR"), "10", by="ana")
    assert "fila" in answer["said"] and "queue" not in answer["said"]


# ── 3. asking to reorder ───────────────────────────────────────────────────────────────────────

def _queue(*pairs):
    return [_card(n, depends_on=deps) for n, deps in pairs]


async def test_a_reorder_the_card_allows_is_applied_through_the_reorder_mechanism():
    world = World(todo=_queue((20, ()), (21, ()), (22, ())), stage="todo")
    answer = await techlead_asks.ask_reorder(world, "22", before="20", by="ana")
    assert world.reordered == [["22", "20", "21"]]
    assert answer["ok"] and answer["outcome"] == "moved" and answer["position"] == 1
    assert "#22 is now before #20" in answer["said"]


async def test_a_card_can_be_moved_after_another():
    world = World(todo=_queue((20, ()), (21, ()), (22, ())), stage="todo")
    answer = await techlead_asks.ask_reorder(world, "20", after="21", by="ana")
    assert world.reordered == [["21", "20", "22"]] and answer["ok"]
    assert "#20 is now after #21" in answer["said"]


async def test_a_reorder_that_puts_a_card_before_one_it_waits_for_is_refused_with_the_reason():
    world = World(todo=_queue((20, ()), (21, ["#20"])), stage="todo")
    answer = await techlead_asks.ask_reorder(world, "21", before="20", by="ana")
    assert world.reordered == [] and not answer["ok"] and answer["outcome"] == "waits"
    assert "#21 waits for #20" in answer["said"] and answer["waits_for"] == ["#20"]


async def test_moving_a_card_after_one_that_waits_for_it_is_refused_too():
    world = World(todo=_queue((20, ()), (21, ["#20"])), stage="todo")
    answer = await techlead_asks.ask_reorder(world, "20", after="21", by="ana")
    assert world.reordered == [] and answer["outcome"] == "waits"
    assert "#21 waits for #20" in answer["said"]


async def test_only_a_queued_card_is_moved():
    world = World(todo=_queue((20, ())), stage="backlog", cards={"10": _card(10), "20": _card(20)})
    answer = await techlead_asks.ask_reorder(world, "10", before="20", by="ana")
    assert answer["outcome"] == "not-queued" and world.reordered == []


async def test_a_reorder_needs_the_other_card_and_a_side():
    world = World(todo=_queue((20, ()), (21, ())), stage="todo")
    nothing = await techlead_asks.ask_reorder(world, "20", by="ana")
    both = await techlead_asks.ask_reorder(world, "20", before="21", after="21", by="ana")
    stranger = await techlead_asks.ask_reorder(world, "20", before="99", by="ana")
    assert [a["outcome"] for a in (nothing, both, stranger)] == ["invalid"] * 3


async def test_a_board_that_cannot_rank_says_so():
    world = World(todo=_queue((20, ()), (21, ())), stage="todo", reorder_ok=False)
    answer = await techlead_asks.ask_reorder(world, "21", before="20", by="ana")
    assert not answer["ok"] and answer["outcome"] == "not-moved"


# ── 4. every request and its answer is kept ────────────────────────────────────────────────────

async def test_every_request_and_its_answer_is_kept_and_listed_newest_first():
    world = World(todo=_queue((20, ()), (21, ())), stage="todo",
                  cards={"10": _card(10), "20": _card(20), "21": _card(21)})
    await techlead_asks.ask_reorder(world, "21", before="20", by="ana")
    await techlead_asks.ask_queue(world, "10", by="bruno")
    listed = techlead_asks.requests(world.read_ledger())
    assert [r["kind"] for r in listed] == ["queue", "reorder"]
    assert listed[0]["by"] == "bruno" and listed[0]["card"] == "10"
    assert listed[1]["by"] == "ana" and listed[1]["ok"] is True
    assert all(r["said"] and r["at"] and r["text"] for r in listed)
    assert {x.kind for x in fold(world.ledger)} == {TL_REQUEST}


async def test_a_request_is_closed_once_answered_and_is_never_left_waiting():
    world = World()
    await techlead_asks.ask_queue(world, "10", by="ana")
    assert all(not x.waiting for x in fold(world.ledger))


async def test_what_is_listed_is_bounded_and_so_is_what_is_kept_of_each():
    world = World(cards={})
    for _ in range(techlead_asks.MAX_LISTED + 7):
        await techlead_asks.ask_queue(world, "9" * 400, by="ana")
    listed = techlead_asks.requests(world.read_ledger())
    assert len(listed) == techlead_asks.MAX_LISTED
    assert all(len(r["text"]) <= techlead_asks.MAX_TEXT and len(r["said"]) <= techlead_asks.MAX_TEXT
               for r in listed)


async def test_an_ask_in_flight_is_a_request_still_open_and_recent():
    world = World()
    opened = techlead_asks.open_request(world, kind="queue", card="10", by="ana", text="Queue #10")
    assert techlead_asks.in_flight(world.read_ledger(), now=world.now()) == {"10"}
    later = "2026-12-09T14:00:00+00:00"
    assert techlead_asks.in_flight(world.read_ledger(), now=later) == set(), \
        "a request that never closed is not an ask in flight for ever"
    assert opened


# ── what the readiness says only a person can settle ───────────────────────────────────────────

def test_the_kinds_only_a_person_can_settle_are_a_check_nobody_runs_and_material_nobody_can_open():
    assert techlead_asks.PERSON_KINDS == {rd.NO_CHECK, rd.UNCITED_MATERIAL, rd.MANUAL_UNACCEPTED}


# ── the rows ───────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def rows(monkeypatch):
    from beeverforge.actions import catalog

    world = World(todo=[20])

    async def _world(proj, by, **_k):
        return world

    import beeverforge.memory.store as loop_store

    monkeypatch.setattr(catalog, "_live_world", _world, raising=False)
    monkeypatch.setattr(loop_store, "read", lambda name, **_k: world.read_ledger())
    monkeypatch.setattr(catalog, "_product_module",
                        lambda name, **kw: (object(), SimpleNamespace(name=name, language="en"),
                                            None))
    return world


async def test_the_row_asks_through_the_tech_lead_with_the_person_named(rows):
    from beeverforge import actions

    by = actions.Actor(id="ana", display="Ana", via="panel", scopes=frozenset({"product"}))
    out = await actions.perform("product_ask_queue", by=by, project="acme", card="10")
    assert out.ok and out.data["outcome"] == "queued" and out.data["position"] == 2
    assert rows.moved == ["10"]
    listed = await actions.perform("product_requests", by=by, project="acme")
    assert listed.ok and [r["by"] for r in listed.data["requests"]] == ["ana"]


async def test_a_credential_that_may_not_use_the_product_area_cannot_ask(rows):
    from beeverforge import actions

    by = actions.Actor(id="eve", via="panel", scopes=frozenset({"floor"}))
    out = await actions.perform("product_ask_queue", by=by, project="acme", card="10")
    assert not out.ok and rows.moved == []


# ── the live world ranks the queue in the To do column ─────────────────────────────────────────

class _Ranking:
    def __init__(self, ok=True):
        self.placed, self.ok = [], ok

    def stage_column(self, key):
        return f"<{key}>"

    def place_after(self, *, issue, issue_url, after, column):
        self.placed.append((issue, after, column))
        return self.ok


async def test_the_live_world_ranks_the_queue_as_a_chain_in_the_todo_column():
    from beeverforge.actions import catalog

    board = _Ranking()
    world = catalog._LiveWorld(SimpleNamespace(name="acme", language="en"),
                               SimpleNamespace(ticket_url=lambda ref: f"u/{ref}"), board,
                               SimpleNamespace(via="panel"))
    assert await world.reorder(["22", "20", "21"]) == (True, "")
    assert board.placed == [("22", None, "<todo>"), ("20", "22", "<todo>"),
                            ("21", "20", "<todo>")]


async def test_a_queue_the_board_will_not_rank_says_which_card_and_stops():
    from beeverforge.actions import catalog

    world = catalog._LiveWorld(SimpleNamespace(name="acme", language="en"), SimpleNamespace(
        ticket_url=lambda ref: ""), _Ranking(ok=False), SimpleNamespace(via="panel"))
    done, why = await world.reorder(["22", "20"])
    assert not done and "#22" in why


# ── the live world: a card nobody could check is never queued (review of #1059, F2/F9) ─────────

def _the_check_answers(monkeypatch, verdicts_and_asked, conclusive=None):
    """The start check, doubled AS IT ANSWERS: the `(verdicts, asked)` pair, and the `judged` set a
    caller hands in filled with the refs whose verdict is conclusive: every one of them, unless
    `conclusive` names fewer (a card cleared without the project's checks is in the verdicts and
    not in it)."""
    from beeverforge.techlead import sight

    verdicts, _asked = verdicts_and_asked

    def _judge(*_a, judged=None, **_k):
        if judged is not None:
            judged.update(verdicts if conclusive is None else conclusive)
        return verdicts_and_asked

    monkeypatch.setattr(sight, "judge", _judge)


def _live_world(monkeypatch, *, judged=({}, False), todo=(), conclusive=None, proj=None,
                real_check=False):
    """The live world, its start check answered from `judged` — `({ref: verdict}, asked)`, with the
    refs it calls conclusive — and, for a card that check cleared, THE DOOR BEFORE THE LANE it asks
    next (ready-before-the-lane), answered from the same pair: a card the check did not judge is a
    door that could not run; one it cleared is verified. `real_check` leaves the check itself
    real."""
    from beeverforge.actions import catalog
    from beeverforge.runtime import ready
    from beeverforge.techlead import sight

    monkeypatch.setattr(sight, "queue", lambda *a, **k: sight.Queue(list(todo), {}, ""))
    if not real_check:
        _the_check_answers(monkeypatch, judged, conclusive)
    verdicts, asked = judged

    def _door(project, ref, *, by="the workflow"):
        ref = str(ref).lstrip("#")
        if real_check:
            return ready.Ready(ok=True, card=ref)
        if not asked or ref not in verdicts:
            return ready.Ready(ok=False, card=ref, could_not_run="the start check did not run")
        found = verdicts[ref]
        return (ready.Ready(ok=True, card=ref) if found is None
                else ready.Ready(ok=False, card=ref, said=found.reason, kind="not_ready"))

    monkeypatch.setattr(ready, "before_the_lane", _door)
    proj = proj or SimpleNamespace(name="acme", language="en")
    world = catalog._LiveWorld(proj, tracker=SimpleNamespace(), board=None,
                               by=catalog.Actor(id="mara", via="panel"))
    moved: list = []

    async def _move(ref):
        moved.append(ref)
        return True, ""

    world.move_to_todo = _move
    world.card = lambda ref: _card(int(str(ref).lstrip("#")))
    world.stage_of = lambda ref: "backlog"
    world.ledger = []
    world.write_ledger = lambda rows: world.ledger.extend(rows) or len(rows)
    world.read_ledger = lambda: list(world.ledger)
    return world, moved


async def test_a_card_whose_readiness_could_not_be_asked_is_not_queued_as_if_ready(monkeypatch):
    world, moved = _live_world(monkeypatch, judged=({}, False))

    answer = await techlead_asks.ask_queue(world, "10", by="mara")

    assert moved == [], "an unchecked card was moved to To do"
    assert not answer["ok"] and answer["outcome"] == "not-ready"
    assert "could not check" in answer["said"], answer["said"]
    assert answer["said"].count("Not queued") == 1, "the refusal is said once"


async def test_a_card_whose_check_failed_for_this_card_alone_is_not_queued_either(monkeypatch):
    world, moved = _live_world(monkeypatch, judged=({"11": None}, True))   # nothing for #10

    answer = await techlead_asks.ask_queue(world, "10", by="mara")

    assert moved == [] and not answer["ok"] and "could not check" in answer["said"]


async def test_a_card_the_check_found_ready_is_queued(monkeypatch):
    world, moved = _live_world(monkeypatch, judged=({"10": None}, True))

    answer = await techlead_asks.ask_queue(world, "10", by="mara")

    assert moved == ["10"] and answer["ok"]


async def test_an_unchecked_card_is_said_in_the_projects_language_and_asks_nobody(monkeypatch):
    world, moved = _live_world(monkeypatch, judged=({}, False))
    world.language = "pt-BR"
    world.ask_first = lambda *a, **k: (_ for _ in ()).throw(AssertionError("a person was asked"))

    answer = await techlead_asks.ask_queue(world, "10", by="mara")

    assert "não consegui conferir" in answer["said"].lower(), answer["said"]


async def test_the_move_is_made_by_the_tech_lead_and_never_with_the_askers_credential(monkeypatch):
    from beeverforge import actions as acts
    from beeverforge.actions import catalog

    seen: list = []

    async def _perform(name, **kw):
        seen.append((name, kw["by"]))
        return SimpleNamespace(ok=True, message="")

    monkeypatch.setattr(acts, "perform", _perform)
    proj = SimpleNamespace(name="acme", language="en")
    world = catalog._LiveWorld(proj, SimpleNamespace(), None,
                               catalog.Actor(id="mara", via="panel", admin=False))

    ok, _why = await world.move_to_todo("10")

    assert ok and seen[0][0] == "card_move"
    by = seen[0][1]
    assert by.id == "techlead" and by.admin is True and by.via == "panel"


def test_a_ref_longer_than_the_ledger_bound_is_cut_in_the_subject(monkeypatch):
    world = World()
    long_ref = "9" * 400

    techlead_asks.open_request(world, kind=techlead_asks.QUEUE, card=long_ref, by="ana", text="x")

    [row] = world.ledger
    assert len(row.subject) <= 40


def test_the_lane_of_a_project_whose_jobs_could_not_be_read_claims_no_running_count():
    lane = board_view.lane_of(SimpleNamespace(name="acme", lane=2), None)

    assert lane["lane"] == 2 and lane["running"] is None and lane["read"] is False


@pytest.mark.parametrize("ref", ["9" * 400, "12\t 7", " 12 \n 8 "], ids=["long", "tab", "newline"])
async def test_a_request_whose_ref_the_ledger_cuts_is_still_closed_with_its_answer(ref):
    """Finding A: the subject is cut to 40 characters (and its whitespace folded) when the request
    opens; the closing looked the row up by the uncut ref, found nothing, and the request stayed
    "in flight" with no answer for ten minutes."""
    world = World(cards={})

    await techlead_asks.ask_queue(world, ref, by="ana")

    [listed] = techlead_asks.requests(world.read_ledger())
    assert listed["said"], "the answer was not kept"
    assert listed["in_flight"] is False, "an answered request is still in flight"
    assert listed["outcome"] == "not-found"
    assert techlead_asks.in_flight(world.read_ledger(), now=world.now()) == set()


class _ThreadedWorld(World):
    """The scripted world, noting on which thread each blocking call ran."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.threads: list[tuple[str, int]] = []

    def _on(self, name):
        import threading

        self.threads.append((name, threading.get_ident()))

    def card(self, ref):
        self._on("card")
        return super().card(ref)

    def stage_of(self, ref):
        self._on("stage_of")
        return super().stage_of(ref)

    def todo(self):
        self._on("todo")
        return super().todo()

    def verdict(self, card):
        self._on("verdict")
        return super().verdict(card)

    def ask_first(self, card, questions):
        self._on("ask_first")
        return super().ask_first(card, questions)

    def thread_of(self, ref):
        self._on("thread_of")
        return super().thread_of(ref)

    def read_ledger(self):
        self._on("read_ledger")
        return super().read_ledger()

    def write_ledger(self, rows):
        self._on("write_ledger")
        return super().write_ledger(rows)


def _on_the_loop(world) -> list[str]:
    import threading

    loop = threading.get_ident()
    return sorted({name for name, thread in world.threads if thread == loop})


async def test_asking_to_queue_reads_the_tracker_the_board_and_the_ledger_off_the_event_loop():
    """Finding B: the rows run on the server's event loop, and the tracker, board, start check,
    model round and ledger are blocking — every other request waited for them."""
    ready = _ThreadedWorld(todo=[20])
    await techlead_asks.ask_queue(ready, "10", by="ana")
    asked = _ThreadedWorld(verdict=NotReady("10", "A card", "No check can prove it.",
                                            (rd.NO_CHECK,), (("It looks right",),)))
    await techlead_asks.ask_queue(asked, "10", by="ana")

    for world in (ready, asked):
        assert world.threads, "the scripted world was never asked"
        assert _on_the_loop(world) == [], f"blocking calls ran on the event loop: {_on_the_loop(world)}"
    assert {"verdict", "todo", "write_ledger"} <= {n for n, _ in ready.threads}
    assert {"ask_first", "thread_of"} <= {n for n, _ in asked.threads}


async def test_asking_to_reorder_reads_the_queue_and_the_ledger_off_the_event_loop():
    world = _ThreadedWorld(todo=_queue((20, ()), (21, ())), stage="todo")

    answer = await techlead_asks.ask_reorder(world, "21", before="20", by="ana")

    assert answer["ok"]
    assert {"todo", "read_ledger", "write_ledger"} <= {n for n, _ in world.threads}
    assert _on_the_loop(world) == [], f"blocking calls ran on the event loop: {_on_the_loop(world)}"


async def test_a_card_the_record_settles_is_not_moved_by_the_answer_and_is_not_called_queued(
        monkeypatch):
    """Finding C: the record settling what only a person could settle went through `_requeued`,
    which parks the card and answers it back to TO-DO — past the start check, while the person was
    told "Not queued yet". A card in the backlog is never moved by an answer of the record."""
    from tests.test_the_tech_lead_asks_the_po_first import _answer_from_the_record, _Role
    from tests.test_the_tech_lead_asks_the_po_first import _World as _AskBed

    bed = _AskBed(monkeypatch, role=_Role(_answer_from_the_record()))
    seen: dict = {}

    from beeverforge.runtime.temporal import asks

    real = asks.ask_first

    def _ask_first(project, tracker, card, questions, **kw):
        seen.update(kw)
        return real(bed.project, bed.tracker, bed.tracker.ticket, questions,
                    **{**kw, "role_factory": bed.role, "now": lambda: next(bed.tick)})

    monkeypatch.setattr(asks, "ask_first", _ask_first)
    from beeverforge.actions import catalog

    world = catalog._LiveWorld(SimpleNamespace(name="acme", language="en"), SimpleNamespace(),
                               None, catalog.Actor(id="mara", via="panel"))
    verdict = NotReady("41", "Pay the scenarios", "Material nobody can open.",
                       (rd.UNCITED_MATERIAL,), (("table B8",),))

    answer = techlead_asks._refused(world, bed.tracker.ticket, verdict)

    assert seen.get("park") is False, "the live world lets the ask park a card in the backlog"
    assert bed.tracker.moves == [], "an answer of the record moved the card"
    assert answer["outcome"] == "answered" and "Not queued yet" in answer["said"]
    assert bed.tracker.bodies, "what the record settled is written on the card"


def test_a_board_whose_stages_cannot_be_read_says_so_and_never_raises(monkeypatch):
    """Minor D: the read promised it never raises, and only the board's own read was guarded."""
    from beeverforge.product import board as product_board_module

    monkeypatch.setattr(product_board_module, "read_board", lambda *a, **k: ([], None))

    def _boom(*a, **k):
        raise RuntimeError("the stage map is unreadable")

    monkeypatch.setattr(product_board_module, "stages_for", _boom)

    board = board_view.product_board(SimpleNamespace(name="acme", language="en"))

    assert board["read"] is False and "stage map is unreadable" in board["why"]


# ── a card cleared without the project's checks is not "ready" (upstream #1059, fourth round) ───
#
# `sight.judge` clears a card when nothing blocks it, and says in `judged` whether that verdict is
# conclusive. With the project's manifest out of reach its gates are not known, the criterion no
# check can prove is not judged, and the card comes back cleared and OUTSIDE `judged`. The queue
# request, the board read and the Tech Lead's pack took that for "ready".

LAYOUT = "The two panels are aligned in the layout of the dashboard"


def _a_registered_project():
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef

    return Project(name="acme", repo_path="/t", language="en",
                   tracker=ProviderRef(kind="github", repo="acme/app"),
                   forge=ProviderRef(kind="github", repo="acme/app"),
                   product=ProductConfig(docs_repo="acme/docs", agent_name="Nina"))


def _a_card_about(number: int, criterion: str):
    """A card of one criterion. The LAYOUT one DECLARES its proof a gate the project does not have
    (`gate:browser`): that is what a start door refuses a card for. A layout criterion that names
    nothing is only suspected of needing such a gate, and a suspicion is rehearsed, never refused."""
    proof = "gate:browser" if criterion == LAYOUT else None
    return Ticket(id=f"#{number}", title="A card", repo="acme/app", objective="x",
                  acceptance_criteria=[AcceptanceCriterion(text=criterion, verified_by=proof)],
                  raw="Executes **REQ-0007**")


@pytest.fixture
def no_manifest(monkeypatch):
    """THE OUTAGE: the worker's checkout of the code repository cannot be reached, so the
    project's gates are not known. Everything else of the start check is the real one."""
    from beeverforge.runtime import repo_cache

    monkeypatch.setattr(repo_cache.RepoCache, "sync", lambda self, *a, **k: None)


@pytest.fixture
def a_project_with_no_browser_gate(monkeypatch):
    """The same project with its manifest read: one blocking gate, the tests, and none that can
    prove a layout."""
    from beeverforge.techlead import sight

    manifest = SimpleNamespace(components={}, validation={
        "tests": SimpleNamespace(command="pytest -q", advisory=False)})
    monkeypatch.setattr(sight, "_manifest_of", lambda project: manifest)
    # nothing else is cloned here: these cards name no document, and the suite reaches no network
    monkeypatch.setattr(sight, "_product_reach", lambda project: None)
    from beeverforge.runtime import repo_cache

    monkeypatch.setattr(repo_cache.RepoCache, "sync", lambda self, *a, **k: None)


async def _asked_to_queue(monkeypatch, card):
    world, moved = _live_world(monkeypatch, proj=_a_registered_project(), real_check=True)
    world.card = lambda ref: card
    # what only a person can settle is put to a person first; here nobody can be asked
    world.ask_first = lambda *a, **k: SimpleNamespace(outcome="nobody")
    return await techlead_asks.ask_queue(world, "10", by="mara"), moved


async def test_a_card_the_real_check_could_not_judge_is_not_queued_and_is_said_not_checked(
        monkeypatch, no_manifest, caplog):
    """Through the REAL `sight.judge` and the real `_LiveWorld.verdict`, with the manifest out of
    reach: the card was moved to To do and the answer said "everything it must do has a check
    that proves it"."""
    with caplog.at_level("WARNING"):
        answer, moved = await _asked_to_queue(monkeypatch, _a_card_about(10, LAYOUT))

    assert moved == [], "a card nobody could judge was moved to To do"
    assert not answer["ok"] and answer["outcome"] == "not-ready"
    assert "could not check" in answer["said"], answer["said"]
    assert "has a check that proves it" not in answer["said"]
    assert "BEEVERFORGE_QUEUE_UNCHECKED" in caplog.text
    assert "the project's checks could not be read" in caplog.text


async def test_the_same_card_with_the_checks_known_is_refused_for_what_no_check_proves(
        monkeypatch, a_project_with_no_browser_gate):
    """What the false "ready" hid: with the gates read, this card is not ready at all."""
    answer, moved = await _asked_to_queue(monkeypatch, _a_card_about(10, LAYOUT))

    assert moved == [] and not answer["ok"]
    assert "could not check" not in answer["said"] and LAYOUT in answer["said"], answer["said"]


async def test_a_card_the_real_check_cleared_with_the_checks_known_is_queued(
        monkeypatch, a_project_with_no_browser_gate):
    answer, moved = await _asked_to_queue(monkeypatch, _a_card_about(10, "It works"))

    assert moved == ["10"] and answer["ok"], answer["said"]


async def test_a_card_the_check_cleared_but_did_not_judge_is_not_queued_either(monkeypatch):
    """The double, answering as the real check does in that round: cleared, and not in `judged`."""
    world, moved = _live_world(monkeypatch, judged=({"10": None}, True), conclusive=())

    answer = await techlead_asks.ask_queue(world, "10", by="mara")

    assert moved == [] and not answer["ok"] and answer["outcome"] == "not-ready"
    assert "could not check" in answer["said"], answer["said"]


def _the_board_read(monkeypatch, *cards):
    """The product's board read (`board_view.product_board`) over a backlog of `cards`, with the
    start check as the caller left it."""
    from beeverforge.memory import store as loop_store
    from beeverforge.product import board as product_board_module
    from beeverforge.techlead import sight

    tickets = [_board_ticket(str(c.id).lstrip("#"), "Backlog") for c in cards]
    by_ref = {str(c.id).lstrip("#"): c for c in cards}
    monkeypatch.setattr(product_board_module, "read_board", lambda *a, **k: (tickets, ""))
    monkeypatch.setattr(product_board_module, "stages_for", lambda *a, **k: STAGES)
    monkeypatch.setattr(sight, "todo_cards", lambda *a, **k: ([], ""))
    monkeypatch.setattr(loop_store, "read", lambda name, **_k: [])
    # which document each card delivered is not this read's subject, and listing the code
    # repository's design records would clone it: the suite reaches no network
    monkeypatch.setattr(board_view, "_what_cards_delivered", lambda project: ({}, []))
    tracker = SimpleNamespace(get_ticket=lambda ref: by_ref[str(ref).lstrip("#")])
    board = board_view.product_board(_a_registered_project(), jobs=[], tracker=tracker)
    assert board["read"], board["why"]
    return board


def _readiness_of(board) -> list[tuple]:
    return [(c["ref"], c["ready"], c["reason"]) for c in board["columns"]["backlog"]]


def test_the_board_does_not_call_ready_a_card_the_real_check_could_not_judge(
        monkeypatch, no_manifest):
    board = _the_board_read(monkeypatch, _a_card_about(10, LAYOUT), _a_card_about(11, "It works"))

    assert _readiness_of(board) == [("10", None, ""), ("11", None, "")], (
        "a card nobody could judge is shown as ready")
    assert any("2 backlog card(s)" in gap and "could not be read" in gap
               for gap in board["gaps"]), board["gaps"]


def test_the_board_says_ready_and_not_ready_when_the_checks_are_known(
        monkeypatch, a_project_with_no_browser_gate):
    board = _the_board_read(monkeypatch, _a_card_about(10, LAYOUT), _a_card_about(11, "It works"))

    (_stuck, not_ready, why), (_fine, ready, no_reason) = _readiness_of(board)
    assert not_ready is False and LAYOUT in why
    assert ready is True and no_reason == ""
    assert not any("the project's checks could not be read" in gap for gap in board["gaps"])


def test_the_board_reads_only_the_verdicts_the_check_calls_conclusive(monkeypatch):
    """The double: both cards cleared, one of them outside `judged`."""
    _the_check_answers(monkeypatch, ({"10": None, "11": None}, True), conclusive={"11"})

    board = _the_board_read(monkeypatch, _a_card_about(10, "It works"),
                            _a_card_about(11, "It works"))

    assert [ready for _ref, ready, _why in _readiness_of(board)] == [None, True]
    assert any("1 backlog card(s)" in gap for gap in board["gaps"]), board["gaps"]


# ── the Tech Lead's pack: "ready to start" is said only of a card the check judged ────────────

def _the_pack_says(monkeypatch, *cards) -> str:
    """`queue.md` of the pack the Tech Lead reads (`conversation._whole_factory`), over a queue of
    `cards`, with the start check as the caller left it."""
    from beeverforge.techlead import conversation, sight

    monkeypatch.setattr(sight, "queue", lambda *a, **k: sight.Queue(list(cards), {}, ""))
    monkeypatch.setattr(conversation, "tracker_for", lambda project: None)
    files, _record, _gaps = conversation._whole_factory(_a_registered_project(), [])
    return files["queue.md"]


def _line_of(text: str, ref: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(f"- #{ref} "))


def test_the_pack_does_not_say_ready_of_a_card_the_real_check_could_not_judge(
        monkeypatch, no_manifest):
    text = _the_pack_says(monkeypatch, _a_card_about(10, LAYOUT))

    assert "ready to start" not in _line_of(text, "10"), text
    assert "readiness not checked" in _line_of(text, "10"), text


def test_the_pack_says_ready_and_will_stop_when_the_checks_are_known(
        monkeypatch, a_project_with_no_browser_gate):
    text = _the_pack_says(monkeypatch, _a_card_about(10, LAYOUT), _a_card_about(11, "It works"))

    assert "WILL STOP AT ITS START" in _line_of(text, "10"), text
    assert _line_of(text, "11").endswith("ready to start"), text


def test_the_queue_is_rendered_with_what_the_check_judged():
    from beeverforge.techlead import sight

    cards = [_a_card_about(10, "It works"), _a_card_about(11, "It works")]

    text = sight.render_queue(cards, {}, judged={"11"})

    assert "readiness not checked" in _line_of(text, "10") and "ready" not in _line_of(
        text, "10").replace("readiness", "")
    assert _line_of(text, "11").endswith("ready to start")
