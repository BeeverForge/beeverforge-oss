"""The rest of what the classic role does, through the same verbs: the order of the cards, a check a
person does by hand, a change tried and right, a delivery reopened, a card's checks run, and what only
somebody outside can do (#1276, ADR-0061).
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from beeverforge.roles import open_questions
from tests.a_product_session import ADMIN, OUTSIDER, ROOM, Session, git_bed, session  # noqa: F401
from tests.test_an_act_that_spends_is_done_on_an_order_or_on_a_yes_to_what_was_shown import _cards
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _later_kind(session: Session, kind: str, **where) -> list[open_questions.Open]:
    found = open_questions.open_now(session.desk(**where), later=True)
    return [x for x in found.items if x.kind == kind]


# ── the order ───────────────────────────────────────────────────────────────────────────────────

def test_cards_are_put_in_the_order_they_gave_and_the_others_keep_theirs(session):
    a, b, c = _cards(session, "One", "Two", "Three")
    session.wrote(f"put #{c} first, then #{a}")
    desk = session.desk(turn="orders")
    text, refused = session.call(desk, "order_cards", cards=[c, a])
    assert not refused, text
    from beeverforge.product import queueing

    assert queueing.backlog_now(desk.module(fresh=True))[:2] == [c, a]
    assert [(x.act, x.written) for x in desk.acts()] == [("reorder", True), ("reorder", True)]




def test_an_order_of_a_card_not_on_the_board_is_refused(session):
    session.wrote("put #99 first")
    text, refused = session.call(session.desk(), "order_cards", cards=["99"])
    assert refused and "Not on it: #99" in text




# ── a check by hand ─────────────────────────────────────────────────────────────────────────────

def _checked_by_hand(session: Session) -> str:
    card = {**CARD, "title": "Pack: printed as the paper form",
            "criteria": [{"must": "the printed pack matches the paper form",
                          "proof": "manual-verify"}]}
    text, refused = session.call(session.desk(turn="card"), "write_cards", cards=[card],
                                 fault=True, requirement_number=AGREED)
    assert not refused, text
    return next(str(t.number) for t in _board(session) if t.title == card["title"])




# ── a change tried, a card stopped, what is outside ─────────────────────────────────────────────

def _jobs(monkeypatch, *rows):
    from beeverforge.product import parked

    monkeypatch.setattr(parked, "_jobs", lambda: [
        {"project": "acme", "status": parked.LIVE, "workflow_id": f"w-{r['issue']}", **r}
        for r in rows])




def test_a_stopped_card_is_told_to_who_may_send_it_on_and_their_words_send_it(session,
                                                                               monkeypatch):
    from beeverforge.product import parked
    from beeverforge.roles import product_act_tools

    [ref] = _cards(session, "One")
    monkeypatch.setattr(parked, "read", lambda project, **k: {ref: parked.Parked(ref=ref,
                                                                                 title="One")})
    [one] = _later_kind(session, "stopped")
    assert _later_kind(session, "stopped", person=OUTSIDER) == []
    sent = []
    monkeypatch.setattr(product_act_tools, "send_card_on", lambda desk, n, words: sent.append(
        (n, words)) or product_act_tools.Done("sent"))
    session.wrote("use the cached rates")
    text, refused = session.call(session.desk(), "answer_open_question", id=one.id,
                                 answer="use the cached rates")
    assert not refused and sent == [(ref, "use the cached rates")]




@pytest.fixture
def stopped(session, monkeypatch):
    """A card stopped on a question, and what the engine was asked to do with it."""
    from beeverforge.product import parked
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import view

    [ref] = _cards(session, "One")
    monkeypatch.setattr(parked, "read", lambda project, **k: {
        ref: parked.Parked(ref=ref, title="One", asks=("keep_both", "drop_old"))})
    asked: list = []

    async def connect():
        return object()

    async def act_job(client, project, issue, *, action, choice=""):
        asked.append((action, choice))

    monkeypatch.setattr(view, "connect", connect)
    monkeypatch.setattr(view, "act_job", act_job)

    def let_admins_operate(on: bool = True) -> None:
        file = Path(os.environ["BEEVERFORGE_REGISTRY"])
        rows = yaml.safe_load(file.read_text(encoding="utf-8"))
        rows["projects"]["acme"]["product_admins_operate"] = on
        file.write_text(yaml.safe_dump(rows), encoding="utf-8")
        session.project = ProjectRegistry().get("acme")

    return SimpleNamespace(ref=ref, asked=asked, let_admins_operate=let_admins_operate)


ON_A_STOPPED_CARD = [("choose_for_card", {"option": "keep_both"}, ("resume", "keep_both")),
                     ("set_card_aside", {}, ("skip", ""))]


@pytest.mark.parametrize(("tool", "given", "asked"), ON_A_STOPPED_CARD)
def test_a_product_admin_who_operates_answers_a_stopped_card_in_the_conversation(
        session, stopped, tool, given, asked):
    stopped.let_admins_operate()
    session.wrote("keep both, or stop it")
    desk = session.desk()

    text, refused = session.call(desk, tool, number=stopped.ref, **given)

    assert not refused and stopped.asked == [asked], text
    assert [a.written for a in desk.acts()] == [True]


@pytest.mark.parametrize(("tool", "given", "asked"), ON_A_STOPPED_CARD)
@pytest.mark.parametrize(("on", "person"), [(False, ADMIN), (True, OUTSIDER)])
def test_nobody_else_does_and_they_are_told_whose_it_is(session, stopped, tool, given, asked, on,
                                                       person):
    stopped.let_admins_operate(on)
    session.wrote("keep both, or stop it", person=person)

    text, _ = session.call(session.desk(person=person), tool, number=stopped.ref, **given)

    assert stopped.asked == [] and "the operators'" in text, text


def test_an_option_the_card_does_not_offer_is_refused_with_the_ones_it_does(session, stopped):
    stopped.let_admins_operate()
    session.wrote("take the third one")

    text, refused = session.call(session.desk(), "choose_for_card", number=stopped.ref,
                                 option="third")

    assert refused and "keep_both, drop_old" in text and stopped.asked == []


def test_what_is_outside_is_told_only_to_who_may_say_it_is_done(session):
    from beeverforge.product import outside

    outside.needed(session.project, what="Open the firewall to the rates service", by=ADMIN,
                   conversation=session.desk().conversation)
    assert len(_later_kind(session, "outside")) == 1
    assert _later_kind(session, "outside", person=OUTSIDER) == []




# ── a delivery reopened, others told ────────────────────────────────────────────────────────────

def _closed_as_working(session) -> None:
    """The delivery of requirement 1, answered "it works" here."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, close_by_observation, open_loop
    from beeverforge.product.followup import OWNER

    row = open_loop(ACCEPTANCE, "1", owner=OWNER, ts="2026-12-18T10:00:00+00:00", about=ROOM,
                    context={"asked_by": ADMIN, "conversation": ROOM})
    closed = close_by_observation([row], {(ACCEPTANCE, "1", ROOM): "worked"})
    assert loop_store.write(session.project.name, [row, *closed])


def test_what_is_outside_is_written_down_and_nothing_goes_to_who_runs_the_factory(
        session, monkeypatch):
    """The product role has no road to the factory's operators: it answers with what its tools give
    it, hands a fault to the tech lead, or says it could not find out. A person told that somebody
    has their question waits for nothing (seen in use: five questions nobody had answered)."""
    from beeverforge.ops import notice

    sent = []
    monkeypatch.setattr(notice, "notify", lambda project, **k: sent.append(k))
    monkeypatch.setattr(notice, "add_to", lambda *a, **k: sent.append(k))
    session.wrote("the rates service does not answer, and nobody can tell me why")
    text, refused = session.call(session.desk(turn="o"), "ask_others",
                                 what="Open the firewall to the rates service", where="network")
    assert not refused and "Written down" in text
    _, refused = session.call(session.desk(turn="x"), "ask_others", who="operators", what="x")
    assert refused
    text, refused = session.call(session.desk(turn="y"), "ask_others", what="  ")
    assert refused and "Nothing was written down" in text
    assert sent == []


def test_no_tool_of_the_product_role_names_the_operators_as_somebody_it_can_tell():
    from beeverforge.roles import tools

    [one] = [t for t in tools.PARTS if t.name == "ask_others"]
    assert set(one.takes["properties"]) == {"what", "card", "where", "text"}


# ── a card's checks ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("on", (False, True))
def test_the_question_names_the_tool_only_to_who_may_use_it(session, stopped, on):
    stopped.let_admins_operate(on)

    [one] = _later_kind(session, "stopped")

    assert "keep_both, drop_old" in one.asked and ("`do: choose`" in one.asked) is on


@pytest.mark.parametrize(("tool", "given", "asked"), ON_A_STOPPED_CARD)
def test_grants_that_cannot_be_read_are_unavailable_and_nothing_is_done(
        session, stopped, monkeypatch, tool, given, asked):
    from beeverforge.policy import authz

    stopped.let_admins_operate()
    session.wrote("keep both, or stop it")
    desk = session.desk()

    def away(*_a, **_k):
        raise OSError("the store is away")

    monkeypatch.setattr(authz, "_project_roles", away)

    text, refused = session.call(desk, tool, number=stopped.ref, **given)

    assert refused and stopped.asked == []
    assert "could not read the grant source" in text and "the operators'" not in text, text


def test_who_may_not_choose_is_not_told_the_options(session, stopped):
    session.wrote("take the third one")

    text, refused = session.call(session.desk(), "choose_for_card", number=stopped.ref,
                                 option="third")

    assert refused and "the operators'" in text and "keep_both" not in text
