"""At a person's merge gate the Tech Lead's session can put its question where the person reads, and
can set the card aside; neither answers the gate.

WHAT WAS WRONG. A job at its merge is not parked, and both of the session's ways out were the act
for a park: `put_aside` was refused with "not parked", and `ask_person` was refused before it asked
anything, because it frees the place first. Most stops are at that gate, so for them the session
could merge, send back, or report a fault of the platform, and nothing else.

THE RULE: `ask_person` adds the question and what was found to what the person already reads there,
and moves nothing; `put_aside` frees the lane as a skip does, through the card's door, and leaves
the pull request open and unanswered: the next job on the card goes back to its merge. What the job
does with either is `test_a_merge_gate_is_asked_about_and_set_aside_without_being_answered`.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts import JobState
from beeverforge.contracts.tech_lead import ITSELF
from beeverforge.product import action_sessions
from beeverforge.roles import limits, techlead_session, techlead_tools
from beeverforge.roles.wakes import stops
from beeverforge.runtime.temporal import asks, view
from tests.a_techlead_session import floor, git_bed  # noqa: F401
from tests.test_a_needs_action_is_a_conversation import (  # noqa: F401
    ANA,
    _items,
    _lines,
    _Module,
    _stage,
    module,
    world,
)
from tests.test_a_parked_job_whose_card_left_the_board_can_be_skipped import _Tracker
from tests.test_the_tech_leads_tools_act_through_the_catalogue_and_say_what_they_did import (
    people,  # noqa: F401
)

BESIDE = techlead_tools._beside_the_gate
QUESTION = {"question": "Should the export carry the tax?", "you_would_pick": "Yes, as the report.",
            "what_you_found": "The card names the total and not the tax."}


# ── ask_person ─────────────────────────────────────────────────────────────────────────────────

def test_a_question_at_a_merge_is_added_to_what_the_person_reads_and_frees_nothing(floor, people):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)

    text, refused = floor.call("ask_person", number=card, **QUESTION)

    assert not refused, text
    assert floor.performed == [], "the gate was answered, or the place was freed"
    [(about, [words], how)] = people.asked
    assert about == card and how["park"] is False and how["trigger"] == asks.AT_THE_MERGE
    assert floor.beside == [(card, words)]
    assert words == ("Should the export carry the tax? I would pick: Yes, as the report. What I "
                     "found: The card names the total and not the tax.")
    assert "stands beside the merge" in text and "holds up no other card" in text
    assert [r["act"] for r in limits.rows(floor.desk("after"), card)] == ["ask_person"]


@pytest.mark.parametrize("asked,hears,says", [
    (asks.NOBODY, True, "merge was asked, and it stands beside the merge"),
    (asks.ASKED, False, "in the list of what waits for them. Nothing was merged")])
def test_one_of_the_two_places_is_enough(floor, people, asked, hears, says):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    people.answers, floor.gate_hears = [asked], hears
    text, refused = floor.call("ask_person", number=card, **QUESTION)
    assert not refused and says in text, text


def test_a_question_that_reached_neither_is_said_to_have_reached_nobody(floor, people):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    people.answers, floor.gate_hears = [asks.NOBODY], False
    text, refused = floor.call("ask_person", number=card, **QUESTION)
    assert refused and "reached nobody" in text and not floor.performed


def test_what_the_record_answers_is_not_put_beside_the_merge(floor, people):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    people.answers = [asks.ANSWERED]
    text, refused = floor.call("ask_person", number=card, **QUESTION)
    assert not refused and "record answers it" in text and floor.beside == []


def test_a_stopped_card_is_asked_about_as_before(floor, people):
    card = floor.a_card()
    floor.parked(card)
    text, refused = floor.call("ask_person", number=card, question="Round up?",
                               you_would_pick="Half up")
    assert not refused, text
    assert floor.performed == [("skip", {"issue": card, "quiet": True})] and floor.beside == []
    [(_, [words], how)] = people.asked
    assert how["trigger"] == "techlead" and words == "Round up? I would pick: Half up"


def test_the_question_is_put_beside_the_gate_of_its_own_card(floor, monkeypatch, caplog):
    put = []

    async def connect():
        return "the engine"

    async def ask(client, project, card, *, question):
        if question == "breaks":
            raise RuntimeError("the job ended")
        put.append((client, project, card, question))

    monkeypatch.setattr(view, "connect", connect)
    monkeypatch.setattr(view, "ask_at_the_gate", ask)
    desk = floor.desk()
    assert BESIDE(desk, "7", "which?") is True
    assert put == [("the engine", desk.project.name, "7", "which?")]
    assert BESIDE(desk, "7", "breaks") is False and "GATE_NOT_TOLD" in caplog.text


# ── the question itself, on the card and in the list of what waits for a person ────────────────

def _asked_at_the_merge(world):
    return asks.ask_first(world.project, world.tracker, world.tracker.ticket, ["Should it carry the tax?"],
                          trigger=asks.AT_THE_MERGE, lang="en", role_factory=world.role,
                          now=lambda: next(world.tick), park=False, group="gate")


def test_the_card_and_the_list_say_it_is_about_a_merge_and_nothing_moves(world):
    assert _asked_at_the_merge(world).outcome == asks.ASKED
    said = world.tracker.said[0][1]
    assert "waits for your decision on its merge" in said and "can be queued" not in said
    assert "the merge stays yours" in said
    [item] = _items(world)
    assert item.about["group"] == "gate" and item.about["kind"] == "yes-no", item.about["kind"]
    assert "waits for a person's merge" in item.about["blocks"]
    assert world.tracker.moves == [] and world.waiting() == []


def test_the_answer_is_written_down_and_is_no_merge(world, module):
    from beeverforge.product import confirm, staging

    _asked_at_the_merge(world)
    assert action_sessions.asked_at_its_merge(world.project, "41") is True
    assert action_sessions.asked_at_its_merge(world.project, "42") is False
    [item] = _items(world)
    ex, _ = _stage(world, "Yes, carry it.", item.key)
    confirm.confirm(world.project, key=ex.key, user=ANA, lang="en", module=module,
                    entry=staging.pending_for(ex.key, project=world.project))
    assert _Module.calls and "carry it" in world.tracker.bodies[-1]
    assert world.tracker.moves == []
    last = _lines(world, item.key)[-1]["extra"]["text"]
    assert "The merge of its change is still yours" in last and "queue it again" not in last
    assert action_sessions.asked_at_its_merge(world.project, "41") is False, "it was answered"


def test_a_question_of_another_kind_is_not_one_at_a_merge(world):
    asks.ask_first(world.project, world.tracker, world.tracker.ticket, ["Which table?"],
                   trigger="material", lang="en", role_factory=world.role,
                   now=lambda: next(world.tick), park=False, group="gate")
    assert action_sessions.asked_at_its_merge(world.project, "41") is False
    [item] = _items(world)
    assert item.about["kind"] == "not-ready"


# ── the session is not told again of a merge it asked about ────────────────────────────────────

NOON = datetime.fromisoformat("2026-12-18T12:00:00+00:00")
AT_THE_GATE = {"issue": "7", "status": "running", "state": "awaiting_your_merge",
               "attention": True, "title": "x", "action": {"kind": "merge_wait", "pr_url": "u"}}
PARKED = {**AT_THE_GATE, "issue": "8", "state": "on_hold", "action": {"kind": "impediment"}}


def test_a_merge_a_person_was_asked_about_is_theirs_until_they_answer():
    def told(asked):
        wakes, _ = stops([AT_THE_GATE, PARKED], [], now=NOON, seen={}, asked=asked)
        return [w.card for w in wakes]

    assert told(lambda card: True) == ["8"], "a stop that is no merge is told all the same"
    assert told(lambda card: False) == ["7", "8"] and told(None) == ["7", "8"]


def test_the_look_asks_the_record_and_one_that_cannot_be_read_hides_no_stop(monkeypatch, tmp_path,
                                                                            caplog):
    project = SimpleNamespace(name="acme")
    monkeypatch.setattr(techlead_session, "home", lambda p: tmp_path)
    look = {"now": NOON, "jobs": [AT_THE_GATE], "cards": [], "stages": {}}
    monkeypatch.setattr(action_sessions, "asked_at_its_merge", lambda p, card: card == "7")
    assert techlead_session.next_stop(project, **look) is None

    def unreadable(p, card):
        raise OSError("the store is away")

    monkeypatch.setattr(action_sessions, "asked_at_its_merge", unreadable)
    stop, _ = techlead_session.next_stop(project, **look)
    assert stop.card == "7" and "ASKED_UNREAD" in caplog.text


# ── put_aside: the skip of the catalogue, at a gate ────────────────────────────────────────────

@pytest.fixture
def at_a_gate(monkeypatch):
    """The catalogue's `skip` of a card on the board whose job is at a person's merge."""
    sent: list[tuple] = []
    made = SimpleNamespace(sent=sent, gate={"pr_url": "u", "auto": False}, tracker=_Tracker("open"))

    class Handle:
        async def query(self, what, *args):
            name = getattr(what, "__name__", what)
            return made.gate if name == "awaiting_merge" else None

        async def signal(self, what, *one, args=()):
            sent.append((what.__name__, *one, *args))

    async def connected():
        return SimpleNamespace(get_workflow_handle=lambda *a, **k: Handle()), None

    project = SimpleNamespace(name="p")
    monkeypatch.setattr(view, "job_handle", lambda c, p, i: Handle())
    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))
    monkeypatch.setattr(catalog, "_board_pair", lambda name: (project, made.tracker, None, None))
    made.skip = lambda by: asyncio.run(catalog._skip(project="p", issue="87", by=by))
    return made


def test_the_tech_leads_skip_at_a_gate_frees_the_lane_through_the_cards_door(at_a_gate):
    out = at_a_gate.skip(techlead_tools._actor())
    assert out.ok, out.message
    assert at_a_gate.sent == [("set_aside_at_the_gate", ITSELF)], "the gate was answered"
    assert at_a_gate.tracker.states == [("87", JobState.SKIPPED)]
    assert len(at_a_gate.tracker.comments) == 1


@pytest.mark.parametrize("payload", [
    {"pr_url": "u", "auto": True}, {"pr_url": "u", "auto": False, "working": True}, None],
    ids=["a merge on its way in", "a pass running on it", "no gate"])
def test_a_merge_no_person_is_waited_for_is_not_set_aside(at_a_gate, payload):
    at_a_gate.gate = payload
    out = at_a_gate.skip(techlead_tools._actor())
    assert not out.ok and at_a_gate.sent == [] and at_a_gate.tracker.states == []


def test_a_persons_skip_at_a_gate_is_answered_as_it_was(at_a_gate):
    out = at_a_gate.skip(Actor(id="rob", display="Rob", via="panel", admin=True))
    assert not out.ok and "discard" in out.message and at_a_gate.sent == []


def test_the_question_travels_to_the_job(at_a_gate):
    asyncio.run(view.ask_at_the_gate(None, "p", "87", question="which?"))
    assert at_a_gate.sent == [("ask_at_the_gate", "which?")]
