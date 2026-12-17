"""Needs action is a DIALOGUE, and every kind of block has its session (flow v2 lot 5, follow-up).

  1. the answer for the Tech Lead is COMPOSED by the PO from the whole dialogue — one model call, in
     the record's language, and the same text in the person's language for display — when it judges
     the point settled; the person confirms what it will pass on, and a correction redrafts it; a
     message ending in "?" stays a question;
  2. the Tech Lead's `will-stop` finding opens a `soon` session for a block only a person can
     settle, once per card and situation, settled when the card starts or the block clears;
  3. a requirement proposed with open questions opens a `gate` session about the requirement, whose
     answer is recorded as a decision on it.
"""

# ruff: noqa: F811
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from beeverforge.product import action_sessions as sessions
from beeverforge.product import shared
from beeverforge.product.key import product_key
from beeverforge.techlead.sight import NotReady
from tests.test_a_needs_action_is_a_conversation import (  # noqa: F401 — fixtures
    ANA,
    CARLA,
    QUESTION,
    _ask,
    _items,
    _lines,
    _Module,
    module,
    world,
)
from tests.test_the_tech_lead_asks_the_po_first import _ticket

COMPOSED = "Late fees are charged monthly, and quarterly for the big accounts."
SHOWN = "As taxas são cobradas por mês, e por trimestre para as contas grandes."


class Model:
    """The model that composes the answer: scripted replies in order, every prompt kept."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def __call__(self, project, module, prompt):
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _says(settled, record="Not yet.", person="Ainda não."):
    return json.dumps({"settled": settled, "record": record, "person": person})


def _talk(world, thread, text, history):
    """One message of the person in the conversation, through the engine's stage."""
    from beeverforge.product import engine
    from beeverforge.product.staging import key_for

    ex = SimpleNamespace(
        project=world.project, thread=thread, text=text, user=ANA, lang="pt-BR", seen=1,
        source="", channel="", key=key_for(thread, ANA), conversation="\n".join(history),
        module=None,
        message=SimpleNamespace(attachments=()))
    history.append(f"person: {text}")
    return ex, engine._offer_the_answer(ex, SimpleNamespace(text="Entendi."))


# ── 1. the answer is composed from the dialogue ────────────────────────────────────────────────

def test_a_three_message_dialogue_gives_one_composed_answer(world, monkeypatch):
    from beeverforge.product import staging

    _ask(world)
    [item] = _items(world)
    model = Model(_says(False), _says(False), _says(True, COMPOSED, SHOWN))
    monkeypatch.setattr(sessions, "ask_the_model", model)
    history: list[str] = []

    _ex, first = _talk(world, item.key, "I think it is monthly.", history)
    _ex, second = _talk(world, item.key, "But quarterly for the big accounts.", history)
    assert first is None and second is None, "nothing is staged until the PO judges it settled"
    ex, third = _talk(world, item.key, "Yes, that is the rule.", history)

    assert len(model.prompts) == 3
    last = model.prompts[-1]
    assert "I think it is monthly." in last and "But quarterly" in last
    assert "Latest message: Yes, that is the rule." in last and QUESTION in last
    entry = staging.pending_for(ex.key, project=world.project)
    assert entry["kind"] == "tl_answer" and entry["text"] == COMPOSED, "the record's version"
    assert entry["shown"] == SHOWN
    assert SHOWN in third.text and COMPOSED not in third.text, "the person reads their language"
    assert "Tech Lead" in third.text and third.options is not None


def test_the_engines_own_read_of_the_conversation_puts_the_first_message_in_the_second_prompt(
        world, monkeypatch):
    """Through `engine._this_conversation` (what `converse` hands over) and not a hand-built
    `conversation` string: the model composing the answer reads what the person said before."""
    from beeverforge.memory import transcript
    from beeverforge.product import engine
    from beeverforge.product.staging import key_for

    _ask(world)
    [item] = _items(world)
    model = Model(_says(False))
    monkeypatch.setattr(sessions, "ask_the_model", model)
    transcript.record(world.project, thread=item.key, role="person", text="It is monthly.",
                      actor=ANA, at="2030-01-01T10:00:00+00:00")
    transcript.record(world.project, thread=item.key, role="agent", text="Monthly, noted.",
                      actor="po", at="2030-01-01T10:00:05+00:00")
    ex = SimpleNamespace(
        project=world.project, thread=item.key, channel="", lang="pt-BR", user=ANA, seen=1,
        text="But quarterly for the big accounts.", message=SimpleNamespace(id="m2", attachments=()),
        key=key_for(item.key, ANA), module=None, source="")
    ex.conversation, _before = engine._this_conversation(ex, arrival_ts="")

    engine._offer_the_answer(ex, SimpleNamespace(text="Entendi."))

    assert "It is monthly." in model.prompts[0]
    assert "Latest message: But quarterly for the big accounts." in model.prompts[0]


def test_the_prompt_asks_for_the_record_s_language_and_the_persons(world, monkeypatch):
    _ask(world)
    [item] = _items(world)
    model = Model(_says(False))
    monkeypatch.setattr(sessions, "ask_the_model", model)
    _talk(world, item.key, "Monthly.", [])
    assert "en" in model.prompts[0] and "pt-BR" in model.prompts[0]


def test_a_correction_redrafts_the_staged_answer(world, monkeypatch):
    from beeverforge.product import staging

    _ask(world)
    [item] = _items(world)
    model = Model(_says(True, COMPOSED, SHOWN),
                  _says(True, "Late fees are charged quarterly for every account.",
                        "As taxas são trimestrais para todas as contas."))
    monkeypatch.setattr(sessions, "ask_the_model", model)
    history: list[str] = []
    ex, _ = _talk(world, item.key, "Monthly, quarterly for the big ones.", history)
    ex, again = _talk(world, item.key, "No, quarterly for every account.", history)

    entry = staging.pending_for(ex.key, project=world.project)
    assert entry["text"] == "Late fees are charged quarterly for every account."
    assert "trimestrais" in again.text
    assert "No, quarterly for every account." in model.prompts[1]


def test_a_message_ending_in_a_question_mark_stays_a_question(world, monkeypatch):
    _ask(world)
    [item] = _items(world)
    model = Model()
    monkeypatch.setattr(sessions, "ask_the_model", model)
    _ex, offered = _talk(world, item.key, "Does it include the taxes?", [])
    assert offered is None and model.prompts == []


def test_a_model_that_is_away_falls_back_to_the_persons_own_words_and_says_so(world,
                                                                                monkeypatch):
    from beeverforge.product import staging

    _ask(world)
    [item] = _items(world)
    monkeypatch.setattr(sessions, "ask_the_model", Model(RuntimeError("away")))
    ex, offered = _talk(world, item.key, "Monthly, always.", [])
    assert staging.pending_for(ex.key, project=world.project)["text"] == "Monthly, always."
    assert offered is not None


def test_a_reply_that_is_not_json_is_not_a_settled_point(world, monkeypatch):
    _ask(world)
    [item] = _items(world)
    monkeypatch.setattr(sessions, "ask_the_model", Model("well, maybe"))
    _ex, offered = _talk(world, item.key, "Monthly, always.", [])
    assert offered is None


def test_on_yes_the_composed_text_is_what_is_given_to_the_tech_lead(world, module, monkeypatch):
    from beeverforge.product import confirm, staging

    _ask(world)
    [item] = _items(world)
    monkeypatch.setattr(sessions, "ask_the_model", Model(_says(True, COMPOSED, SHOWN)))
    ex, _ = _talk(world, item.key, "Yes, that is the rule.", [])
    entry = staging.pending_for(ex.key, project=world.project)
    confirm.confirm(world.project, key=ex.key, entry=entry, module=module, user=ANA, lang="en")
    assert _Module.calls[0]["answer"] == COMPOSED


# ── 2. the soon group ──────────────────────────────────────────────────────────────────────────

def _blocked(ref="41", kinds=("no_check",), about=(("the report is kept",),)):
    return NotReady(ref, "Pay the scenarios", "It cannot start yet: no check of the project can "
                    "prove: the report is kept.", kinds, about)


def test_a_queued_card_that_will_stop_on_a_person_opens_a_soon_session(world):
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    [item] = _items(world)
    row = sessions.row_of(item)
    assert row["group"] == "soon" and row["kind"] == "not-ready" and row["card"] == "41"
    assert "queued and I expect it to stop" in row["blocks"]
    assert world.tracker.moves == [], "nothing is parked"
    assert "the report is kept" in _lines(world, item.key)[0]["extra"]["text"]


def test_a_block_the_card_writer_can_fix_opens_nothing(world):
    sessions.sync_expected(world.project, [_blocked(kinds=("not_code",), about=(("document",),))],
                           [world.ticket], language="en")
    assert _items(world) == []


def test_it_is_opened_once_per_card_and_situation(world):
    for _ in range(3):
        sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    [item] = _items(world)
    assert len(_lines(world, item.key)) == 3
    sessions.sync_expected(world.project, [_blocked(about=(("another criterion",),))],
                           [world.ticket], language="en")
    assert len(_lines(world, item.key)) == 6, "a new situation on the card reopens the same one"


def test_it_is_settled_when_the_block_clears_or_the_card_starts(world):
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    [item] = _items(world)
    sessions.sync_expected(world.project, [], [world.ticket], language="en")
    about = shared.get(product_key(world.project), item.key).about
    assert about["settled_at"] and about["settled_where"] == "cleared"
    assert _lines(world, item.key)[-1]["role"] == "techlead"


def test_a_round_that_could_not_judge_the_card_does_not_settle_its_session(world):
    """`sight.judge` leaves a card whose check raised out of its answer: that round says nothing
    about #41, so the person is not told "no longer needs an answer"."""
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], judged={"41"},
                           language="en")
    [item] = _items(world)
    sessions.sync_expected(world.project, [], [world.ticket], judged=set(), language="en")
    assert not shared.get(product_key(world.project), item.key).about.get("settled_at")
    assert len(_lines(world, item.key)) == 3, "nothing was said to the person"
    sessions.sync_expected(world.project, [], [world.ticket], judged={"41"}, language="en")
    assert shared.get(product_key(world.project), item.key).about["settled_where"] == "cleared"


def test_a_queue_read_in_part_does_not_settle_a_card_that_is_merely_missing(world):
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    [item] = _items(world)
    sessions.sync_expected(world.project, [], [], judged=set(), complete=False, language="en")
    assert not shared.get(product_key(world.project), item.key).about.get("settled_at")
    sessions.sync_expected(world.project, [], [], judged=set(), complete=True, language="en")
    assert shared.get(product_key(world.project), item.key).about.get("settled_at")


def test_a_block_that_clears_and_returns_reopens_the_same_session(world):
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    [item] = _items(world)
    sessions.sync_expected(world.project, [], [world.ticket], language="en")
    assert shared.get(product_key(world.project), item.key).about["settled_where"] == "cleared"
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    [again] = _items(world)
    assert again.key == item.key and not again.about.get("settled_at"), "the block is back"
    assert len(_lines(world, item.key)) == 7


def test_a_session_answered_in_the_conversation_stays_settled_when_the_marker_returns(world):
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    [item] = _items(world)
    sessions._settle(world.project, item, where="conversation", by=ANA, answer="done")
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    assert shared.get(product_key(world.project), item.key).about.get("settled_at")


def test_a_card_nobody_can_be_asked_about_opens_no_soon_session(world):
    world.ticket = _ticket(author="", requester="", requester_forge="")
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    assert _items(world) == []


def test_a_session_about_nothing_is_refused_by_name(world):
    with pytest.raises(ValueError, match="card or a requirement"):
        sessions.open_session(world.project, to_person=["Which?"], requester=ANA, language="en")


def test_judge_names_only_the_cards_it_could_really_judge(monkeypatch):
    from beeverforge.techlead import sight

    class Mod:
        START_BLOCKS = frozenset({"no_check"})

        @staticmethod
        def gates_of(_manifest):
            return ["unit"]

        @staticmethod
        def readiness(card, around, **_k):
            if card.id == "#2":
                raise RuntimeError("boom")
            return []

        @staticmethod
        def start_reason(blocking, language):
            return "no"

    monkeypatch.setattr(sight, "_readiness_module", lambda: Mod)
    monkeypatch.setattr(sight, "_manifest_of", lambda p: object())
    cards = [SimpleNamespace(id="#1", title="a"), SimpleNamespace(id="#2", title="b")]
    judged: set[str] = set()
    sight.judge(SimpleNamespace(name="x"), cards, judged=judged)
    assert judged == {"1"}, "a card whose check raised was not judged"

    def unreadable(_p):
        raise RuntimeError("no repo")

    monkeypatch.setattr(sight, "_manifest_of", unreadable)
    judged = set()
    sight.judge(SimpleNamespace(name="x"), cards[:1], judged=judged)
    assert judged == set(), "cleared without the project's gates is not cleared"


def test_a_session_already_stopped_on_the_card_is_left_as_it_is(world):
    _ask(world)
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    [item] = _items(world)
    assert item.about["group"] == "now"


def test_the_watch_round_opens_the_sessions_for_the_cards_that_will_stop(world, monkeypatch):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.techlead import sight

    monkeypatch.setattr(sight, "_readiness_module", lambda: object())
    monkeypatch.setattr(sight, "todo_cards", lambda project: ([world.ticket], ""))
    monkeypatch.setattr(sight, "queue_not_ready", lambda *a, **k: [_blocked()])
    monkeypatch.setattr("beeverforge.techlead.conversation.tracker_for", lambda p: world.tracker)

    found = acts._queued_cards_that_will_stop(world.project)

    assert [w.ticket for w in found] == ["41"]
    assert [i.about["group"] for i in _items(world)] == ["soon"]


# ── 3. a requirement that cannot be accepted ───────────────────────────────────────────────────

def test_a_requirement_proposed_with_open_questions_opens_a_gate_session(world):
    key = sessions.open_requirement_session(
        world.project, number=12, title="Late fees", questions=["Which currency?"],
        requester=ANA, language="en")
    [item] = _items(world)
    assert item.key == key
    row = sessions.row_of(item)
    assert row["group"] == "gate" and row["card"] == "" and str(row["requirement"]) == "12"
    assert "REQ-0012 cannot be accepted" in row["blocks"] and row["kind"] == "decision"
    lines = _lines(world, key)
    assert [r["role"] for r in lines] == ["techlead", "agent", "agent"]
    assert "Which currency?" in lines[0]["extra"]["text"]


def test_the_same_requirement_is_one_session(world):
    for _ in range(2):
        sessions.open_requirement_session(world.project, number=12, title="Late fees",
                                          questions=["Which currency?"], requester=ANA,
                                          language="en")
    assert len(_items(world)) == 1


def test_a_proposal_with_open_questions_opens_the_session_and_one_without_opens_none(
        world, monkeypatch):
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.module import ProductModule
    from beeverforge.product.role import ProductAnswer, RequirementDraft

    ctx = SimpleNamespace(available=True, link=SimpleNamespace(docs_repo="acme/docs"),
                          requirements_dir="requirements")
    monkeypatch.setattr(ProductModule, "context", lambda self, refresh=False: ctx)
    monkeypatch.setattr(ProductModule, "_checked_write",
                        lambda self, **kw: WriteResult(ok=True, number=12, ref="REQ-0012"))
    mod = ProductModule(world.project, via="api")

    def propose(questions):
        draft = RequirementDraft(title="Late fees", questions=questions)
        return mod.propose(ProductAnswer(ok=True, draft=draft), actor=ANA, asked_by=ANA,
                           on_own_behalf=True)

    assert propose([]).ok and _items(world) == []
    assert propose(["Which currency?"]).ok
    [item] = _items(world)
    assert item.about["group"] == "gate" and str(item.about["requirement"]) == "12"


def test_the_answer_is_recorded_as_a_decision_on_the_requirement_and_moves_no_card(
        world, module, monkeypatch):
    from beeverforge.product import confirm, staging

    key = sessions.open_requirement_session(
        world.project, number=12, title="Late fees", questions=["Which currency?"],
        requester=ANA, language="en")
    monkeypatch.setattr(sessions, "ask_the_model", Model(_says(True, "Euros.", "Euros.")))
    ex, _ = _talk(world, key, "Euros.", [])
    entry = staging.pending_for(ex.key, project=world.project)

    said = confirm.confirm(world.project, key=ex.key, entry=entry, module=module, user=ANA,
                           lang="en")

    [call] = _Module.calls
    assert call["requirement"] == 12 and call["said_by"] == ANA and call["answer"] == "Euros."
    assert world.tracker.moves == [] and world.tracker.bodies == []
    about = shared.get(product_key(world.project), key).about
    assert about["settled_at"] and about["settled_where"] == "conversation"
    assert "REQ-0012" in _lines(world, key)[-1]["extra"]["text"]
    assert "gave it to the Tech Lead" in said


async def test_a_stranger_does_not_see_a_requirements_session(world):
    from beeverforge import actions
    from beeverforge.actions.base import Actor

    key = sessions.open_requirement_session(
        world.project, number=12, title="Late fees", questions=["Which currency?"],
        requester=ANA, language="en")
    by = Actor(id=CARLA, via="panel", conversation=CARLA, scopes=frozenset({"product"}))
    out = await actions.perform("product_thread", by=by, project="acme", thread=key)
    assert not out.ok and out.code == actions.NOT_FOUND
    assert pytest is not None


# ── 4. an answer in a requirement's conversation names the questions it settles ─────────────────

def _gate(world, questions):
    return sessions.open_requirement_session(
        world.project, number=12, title="Late fees", questions=questions, requester=ANA,
        language="en")


def test_an_answer_in_a_requirements_conversation_is_composed_with_its_open_questions(
        world, monkeypatch):
    """Seen live: every answer a requester gave in a requirement's conversation crashed on a helper
    that no longer existed, was staged as the bare words naming no question, and the same question
    came back after every yes — a loop the person could not leave."""
    from beeverforge.product import staging

    key = _gate(world, ["Which currency?", "Who approves a refund?"])
    reply = json.dumps({"settled": True, "record": "Euros; the finance lead approves.",
                        "person": "Euros; o responsável financeiro aprova.", "settles": [1, 2]})
    model = Model(reply)
    monkeypatch.setattr(sessions, "ask_the_model", model)
    ex, _ = _talk(world, key, "Euros, and the finance lead approves refunds.", [])

    [prompt] = model.prompts
    assert "Which currency?" in prompt and "Who approves a refund?" in prompt
    entry = staging.pending_for(ex.key, project=world.project)
    assert entry["settles"] == ["Which currency?", "Who approves a refund?"]


def test_an_answer_that_could_not_be_composed_leaves_the_questions_to_the_document(
        world, monkeypatch):
    """The person's own words are staged, and naming no question they settle NOTHING: the yes
    reads the requirement's document for the questions the answer settles."""
    from beeverforge.product import staging

    key = _gate(world, ["Which currency?"])
    monkeypatch.setattr(sessions, "ask_the_model", Model(RuntimeError("the model is away")))
    ex, _ = _talk(world, key, "Euros.", [])

    entry = staging.pending_for(ex.key, project=world.project)
    assert entry["text"] == "Euros." and "settles" not in entry
