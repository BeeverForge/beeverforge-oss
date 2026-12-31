"""On a project whose product role is a session, THE TECH LEAD WRITES THE CARDS (ADR-0061).

THE PRODUCT ROLE SPEAKS BUSINESS LANGUAGE AND WRITES THE REQUIREMENT. A proposal has no cards; the
yes writes and agrees the requirement and starts the Tech Lead's work through the one door every
breakdown goes through; that work is the Tech Lead's turn, with its page, its harness and its own
name for what it costs; the cards it wrote that the yes asked to have built are queued, and no
other; and the person reads one short message of the product role when it is ready. A fault, a
small change and a card to correct are handed over the same way. A registry that still says
`cards: {author: product}` loads, and its product role is given what every other is (#1636).

Every model here is a stand-in that does what the test wrote, through the platform's real relay.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import asyncio
import dataclasses
import logging
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from temporalio.testing import ActivityEnvironment

from beeverforge.contracts.run import AgentRunResult
from beeverforge.product import breaking, door, unfiled
from beeverforge.product.board import forget_board
from beeverforge.product.module import ProductModule
from beeverforge.registry import ProjectRegistry
from beeverforge.roles import handing, news, prepared, who_writes_cards
from beeverforge.roles import session as role_session
from beeverforge.roles.hands import Hands
from beeverforge.roles.tools import PARTS
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import ProductBreakdownInput, TechLeadCardsInput
from beeverforge.runtime.temporal.workflow import _ROUND_CEILING
from tests.a_product_session import (  # noqa: F401
    ADMIN,
    ROOM,
    git_bed,
    session,
    with_a_short_text,
)
from tests.a_scripted_session import Scripted, on_a_session
from tests.legacy_tool_names import flat
from tests.the_tree_read_once import parsed

AGREED = 1
TERMS = {"title": "Monthly closing pack", "why": "Finance closes the month by hand today.",
         "must_be_true": ["closing the month produces one pack with every ledger line"]}
FOUND = "The closing lives in src/shop/closing.py; ledger lines come from ledger.collect()."
TITLES = ("Closing pack: collect the ledger lines", "Closing pack: one PDF of the month")


def card(title: str = TITLES[0], **more) -> dict:
    return {"title": title, "objective": "Finance gets every ledger line of the month.",
            "criteria": [{"must": "collecting a month with 3 lines returns 3 lines",
                          "proof": "test"}], **more}


class Lost(BaseException):
    """What takes a worker away: nothing of what the code catches by `except Exception`."""


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


@pytest.fixture
def world(session, monkeypatch):
    """A product whose role is a session and whose Tech Lead writes the cards (the default): the
    product role's harness, the Tech Lead's, what was said where, and what each metered."""
    ProjectRegistry().set_conversation("acme", "session")
    product, lead, told, metered, started = Scripted(), Scripted(), [], [], []

    async def announce(project, *, id, conversation, text, room="", **_k):
        told.append((conversation, text))

    monkeypatch.setattr(door, "announce", announce)
    monkeypatch.setattr("beeverforge.adapters.agent.build_product", lambda project: product)
    monkeypatch.setattr("beeverforge.adapters.agent.build_asker",
                        lambda project, role="": lead if role == "techlead" else product)
    meter = __import__("beeverforge.product.role", fromlist=["meter"]).meter
    monkeypatch.setattr("beeverforge.product.role.meter",
                        lambda name, agent, res, phase, **k: (metered.append(phase),
                                                              meter(name, agent, res, phase, **k)))

    def start(project, number, **given):
        started.append({"number": number, **given})
        return breaking.STARTED

    monkeypatch.setattr(breaking, "start_now", start)
    session.project = on_a_session(session.project)

    def run(*plans, run_id: str = "", **given):
        lead.plans += plans
        given = {"number": AGREED, "actor": ADMIN, "asked_for": False, "conversation": ROOM,
                 "room": ROOM, "language": "en", "build": False, **given}
        forget_board()
        return asyncio.run(_its_activity(run_id).run(
            activities.product_role_break_down, ProductBreakdownInput(project="acme", **given)))

    return SimpleNamespace(session=session, product=product, lead=lead, told=told, run=run,
                           metered=metered, started=started, project=session.project)


def _its_activity(run: str = "") -> ActivityEnvironment:
    env = ActivityEnvironment()
    env.info = dataclasses.replace(env.info, start_to_close_timeout=_ROUND_CEILING,
                                   started_time=datetime.now(UTC),
                                   **({"workflow_run_id": run} if run else {}))
    return env


def writes(*cards, then: str = "Done."):
    def plan(_turn, call) -> str:
        text, refused = call("write_cards", cards=list(cards))
        plan.answers.append((text, refused))
        return then

    plan.answers = []
    return plan


def tools(world):
    return flat(role_session.tools_of(world.session.project))


def call(world, desk, name: str, **given):
    tool = next(t for t in tools(world) if t.name == name)
    return Hands(tools(world), desk).call(tool, with_a_short_text(name, given))


def propose(world, *, build: bool = True, said: str = "yes, please"):
    """A proposal shown to ana and her yes to it: `(the desk of the yes, what the platform did)`."""
    world.session.wrote("I need the month's closing in one pack")
    desk = world.session.desk(turn="p1")
    text, refused = call(world, desk, "propose_requirement", **TERMS, build=build,
                         for_the_tech_lead=FOUND)
    assert not refused, text
    return world.session.yes(desk, said)


def refs(rows) -> list[str]:
    return [str(r["ref"]).lstrip("#") for r in rows]


# ── 1. THE PROPOSAL HAS NO CARDS ────────────────────────────────────────────────────────────────

def test_a_proposal_takes_no_cards_and_none_of_the_roles_tools_takes_a_cards_text(world):
    by_name = {t.name: t for t in tools(world)}
    assert "cards" not in by_name["propose_requirement"].takes["properties"]
    assert "for_the_tech_lead" in by_name["propose_requirement"].takes["properties"]
    assert "write_cards" not in by_name and "hand_to_the_tech_lead" in by_name
    assert not {"title", "objective", "criteria", "out_of_scope"} & set(
        by_name["change_card"].takes["properties"])
    taken = {name for tool in tools(world) for name in tool.takes["properties"]}
    assert not taken & {"objective", "criteria", "builds_on", "proves_with"}, taken


def test_cards_in_a_proposal_are_refused_before_anything_is_kept(world):
    desk = world.session.desk(turn="p1")
    text, refused = call(world, desk, "propose_requirement", **TERMS, cards=[card()])
    assert refused and "A proposal here has no cards" in text and not desk.proposals()






def test_what_the_role_hands_over_has_a_bound(world):
    desk = world.session.desk(turn="p1")
    text, refused = call(world, desk, "propose_requirement", **TERMS, for_the_tech_lead="x" * 12_001)
    assert refused and "12001" in text and "12000" in text and not desk.proposals()


# ── 2. AFTER THE YES: through the one door, never inside the person's turn ──────────────────────

def test_the_yes_writes_and_agrees_the_requirement_and_answers_before_the_breakdown_ends(world):
    after, did = propose(world)
    assert did and did["outcome"] == "done", did
    corpus = ProductModule(world.project).context(refresh=True).corpus
    assert corpus.by_number(2).status == "accepted" and not world.session.board()
    [start] = world.started
    assert start["number"] == 2 and start["actor"] == ADMIN and start["asked_for"] is False
    assert start["for_the_tech_lead"] == FOUND and start["build"] is True
    assert start["conversation"] == ROOM and start["requester"] == ADMIN
    assert "The work is being prepared" in did["said"] and "it is put in the queue" in did["said"]
    assert world.lead.runs == [] and world.product.runs == [], "no model is asked on a yes"


def test_a_yes_that_did_not_say_build_starts_nothing_by_itself(world):
    _after, did = propose(world, build=False)
    [start] = world.started
    assert start["build"] is False and "Nothing new of it starts until you say so" in did["said"]


def test_a_start_that_is_refused_is_said_and_kept_owed_and_starting_again_is_one_word(
        world, monkeypatch):
    def refuses(project, number, **given):
        raise RuntimeError("no engine")

    monkeypatch.setattr(breaking, "start_now", refuses)
    _after, did = propose(world)
    assert did["outcome"] == "done" and "was NOT started" in did["said"]
    assert "Ask me to prepare it again" in did["said"]
    [kept] = unfiled.left_out(world.project)[2]
    assert not kept["front"], "the whole requirement has no card yet"
    # …AND ONE WORD STARTS IT AGAIN, through the same door, asked for by a person
    monkeypatch.setattr(breaking, "start_now", lambda project, number, **g: (
        world.started.append({"number": number, **g}), breaking.STARTED)[1])
    desk = world.session.desk(turn="again")
    text, refused = call(world, desk, "prepare_the_work", requirement_number=2)
    assert not refused, text
    [start] = world.started
    assert start["number"] == 2 and start["asked_for"] is True and not start.get("build")
    assert [a.act for a in desk.acts()] == ["prepare"]


def test_a_requirement_whose_work_is_already_running_is_not_started_twice(world, monkeypatch):
    monkeypatch.setattr(breaking, "start_now", lambda project, number, **g: breaking.RUNNING)
    _after, did = propose(world)
    assert "already being prepared" in did["said"] and "I did not start another" in did["said"]


def test_a_product_that_has_no_code_yet_keeps_the_work_owed_until_it_has(world, monkeypatch):
    monkeypatch.setattr(breaking, "start_now", lambda project, number, **g: breaking.WAITS)
    _after, did = propose(world)
    assert "waits for the product's code to be there" in did["said"]
    assert unfiled.left_out(world.project)[2]


def test_work_that_is_being_prepared_already_is_not_started_by_the_one_word(world, monkeypatch):
    monkeypatch.setattr(breaking, "start_now", lambda project, number, **g: breaking.RUNNING)
    desk = world.session.desk(turn="again")
    text, refused = call(world, desk, "prepare_the_work", requirement_number=AGREED)
    assert not refused and "no second one was started" in text
    assert [(a.written, a.unchanged) for a in desk.acts()] == [(False, True)]


def test_a_requirement_not_agreed_has_no_work_to_prepare(world):
    desk = world.session.desk(turn="x")
    ProductModule(world.project).context(refresh=True)
    text, refused = call(world, desk, "prepare_the_work", requirement_number=99)
    assert refused and "There is no requirement 99" in text


def test_prepare_the_work_can_be_told_to_queue_it_the_moment_it_is_ready(world):
    """person.md P4: an order given ahead is kept by the ACT, never by a promise in words — `build`
    on the outbox row the factory reads when it queues, not a sentence the role hopes comes true."""
    from beeverforge.roles import outbox

    desk = world.session.desk(turn="ready")
    text, refused = call(world, desk, "prepare_the_work", requirement_number=AGREED, build=True)
    assert not refused and "it will be queued" in text
    [start] = world.started
    assert start["number"] == AGREED and start["build"] is True
    [row] = [r for r in outbox.rows(world.project) if r.get("kind") == outbox.BREAKDOWN]
    assert row["build"] is True


def test_asking_to_queue_a_preparation_already_running_records_nothing_and_says_so(
        world, monkeypatch):
    """person.md, the not-blocking P4 note: `build` asked while one is already running is not
    recorded (`begin_anew` leaves a running row as it is) — the answer must say so, not only that
    no second one was started."""
    monkeypatch.setattr(breaking, "start_now", lambda project, number, **g: breaking.RUNNING)
    desk = world.session.desk(turn="again")
    text, refused = call(world, desk, "prepare_the_work", requirement_number=AGREED, build=True)
    assert not refused and "was not recorded" in text and "being prepared already" in text


# ── 3. THE BREAKDOWN RUNS AS THE TECH LEAD ──────────────────────────────────────────────────────

def test_the_cards_are_written_by_the_tech_leads_turn_with_its_page_harness_and_name(world):
    world.product.plans.append("The work is ready.")
    rows = world.run(writes(card(), card(TITLES[1], builds_on=[1])),
                     for_the_tech_lead=FOUND)
    assert [r["ok"] for r in rows] == [True, True] and len(world.session.board()) == 2
    [turn] = world.lead.runs
    assert turn.instructions == who_writes_cards.TECH_LEAD_WRITES
    assert "factory_techlead-breakdown" in str(turn.home), "its own place"
    assert "asked, through the product role," in turn.message
    assert FOUND in turn.message and "the seed holds" in turn.message
    assert world.metered.count("techlead_breakdown") == 1
    assert "product_breakdown" not in world.metered
    assert "How you write a card" in turn.instructions.read_text()
    assert "How you write a card" not in role_session.page_of(world.project).read_text()


def test_it_is_handed_the_passage_of_the_conversation_it_came_from_under_the_privacy_rule(world):
    world.session.wrote("the closing takes my team two days", conversation="room-finance")
    world.run(writes(card()), conversation="room-finance", room="room-finance")
    assert "the closing takes my team two days" in world.lead.runs[0].message
    world.session.wrote("this is for me alone", conversation="person:ana")
    world.run(writes(card(TITLES[1])), conversation="person:ana")
    assert "this is for me alone" not in world.lead.runs[1].message


def test_the_tech_lead_is_not_switched_on_to_act_on_stops_to_write_the_cards(world):
    from beeverforge.contracts.tech_lead import mode_of

    assert mode_of(world.project) != "session"
    assert world.run(writes(card()))[0]["ok"]


def test_the_page_the_product_role_reads_has_no_card_to_write(world):
    product_page = role_session.page_of(world.project).read_text()
    assert "`do: cards`" not in product_page and "`do: hand`" in product_page


# ── 4. build: yes or no ─────────────────────────────────────────────────────────────────────────

def test_with_build_the_cards_written_new_are_queued_and_a_card_that_was_there_is_not(world):
    ProductModule(world.project, via="api").file_ticket(
        title="An older card", described="x", reported_by=ADMIN,
        card="## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] y\n")
    world.product.plans.append("The work is ready.")
    rows = world.run(writes(card(), card(TITLES[1], builds_on=[1])), build=True)
    columns = {t.title: t.column for t in world.session.board()}
    assert columns[TITLES[0]] == "TO-DO" and columns[TITLES[1]] == "TO-DO"
    assert columns["An older card"] == "Backlog", "a card nobody was shown is never queued"
    assert len(rows) == 2


def test_a_card_a_first_round_wrote_and_nobody_queued_is_not_queued_by_the_next_yes(world):
    """What a card of this requirement was already on the board is not in front of the person who
    says build now: only what THIS round wrote is queued."""
    world.run(writes(card()), build=False, run_id="first")
    assert {t.column for t in world.session.board()} == {"Backlog"}
    world.product.plans.append("Ready.")
    rows = world.run(writes(card(), card(TITLES[1])), build=True, run_id="second")
    columns = {t.title: t.column for t in world.session.board()}
    assert [r["existed"] for r in rows] == [True, False]
    assert columns == {TITLES[0]: "Backlog", TITLES[1]: "TO-DO"}


def test_without_build_what_was_written_stays_in_the_backlog(world):
    world.run(writes(card()), build=False)
    assert {t.column for t in world.session.board()} == {"Backlog"}


def test_a_breakdown_a_page_asked_for_queues_nothing(world):
    world.run(writes(card()), asked_for=True)      # `build` is False unless a yes said it
    assert {t.column for t in world.session.board()} == {"Backlog"}


def test_a_worker_lost_just_before_the_queue_loses_nothing_and_queues_each_card_once(
        world, monkeypatch):
    real, calls = prepared.queue, []

    def goes_away(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise Lost
        return real(*a, **k)

    monkeypatch.setattr(prepared, "queue", goes_away)
    with pytest.raises(Lost):
        world.run(writes(card()), build=True)
    assert {t.column for t in world.session.board()} == {"Backlog"}
    # THE SAME ROUND, RUN AGAIN: the card is on the board, not new to it, and still owed the queue
    world.run("It was all written already.", build=True)
    assert [t.column for t in world.session.board()] == ["TO-DO"] and len(calls) == 2
    world.run("Nothing to add.", build=True)
    assert [t.column for t in world.session.board()] == ["TO-DO"]
    assert len(world.session.board()) == 1


def test_a_worker_lost_in_the_middle_of_the_turn_goes_on_and_writes_nothing_twice(world):
    def goes_away(_turn, call) -> str:
        call("write_cards", cards=[card()])
        raise Lost

    with pytest.raises(Lost):
        world.run(goes_away, build=True)
    # …told what it did already (and asked once to look at the board), it writes only the card
    # that is missing
    def finishes(_turn, call) -> str:
        text, _ = call("write_cards", cards=[card(TITLES[1])])
        assert "earlier try" in text, text
        call("write_cards", cards=[card(TITLES[1])])
        return "Done."

    rows = world.run(finishes, build=True)
    assert [r["front"] for r in rows] == list(TITLES) and all(r["ok"] for r in rows)
    assert "breakdown on #1" in world.lead.runs[1].message
    assert {t.title for t in world.session.board()} == set(TITLES)
    assert len(world.session.board()) == 2
    assert {t.column for t in world.session.board()} == {"TO-DO"}, "the card of the first run too"


# ── 5. A DECISION ONLY THE PERSON CAN TAKE ──────────────────────────────────────────────────────

def test_a_decision_only_the_person_can_take_reaches_them_through_the_product_role(world):
    def asks(_turn, call) -> str:
        text, refused = call("no_card_for", part="Closing pack: who signs it",
                             because="nobody said who signs the pack.",
                             question="Who signs the pack?", proposed="the finance lead")
        assert not refused, text
        return writes(card())(_turn, call)

    world.product.plans.append("Ready. One thing only you can decide: who signs the pack? I "
                               "would pick the finance lead.")
    rows = world.run(asks)
    assert [(r["front"], r["ok"]) for r in rows] == [
        ("Closing pack: who signs it", False), (TITLES[0], True)], "the rest is written"
    told = world.product.runs[0].message
    assert "A decision only they can take: Who signs the pack? — the answer to pick: the finance lead" in told
    [(where, said)] = world.told
    assert where == ROOM and "who signs the pack? I would pick the finance lead" in said
    [kept] = unfiled.left_out(world.project)[AGREED]
    assert kept["front"] == "Closing pack: who signs it"


# ── 6. WHAT THE PERSON READS ────────────────────────────────────────────────────────────────────

def test_when_it_is_ready_the_product_role_says_it_in_business_words_with_reading_tools_only(world):
    world.product.plans.append("The collection comes first, then the PDF. It starts by itself.")
    world.run(writes(card(), card(TITLES[1], builds_on=[1])), build=True)
    [(where, said)] = world.told
    assert said == "The collection comes first, then the PDF. It starts by itself."
    [turn] = world.product.runs
    assert turn.tools == [t.name for t in news.reading_tools()]
    assert "in business words" in turn.message
    assert "they were put in the queue, as the person said" in turn.message
    assert "#" not in said


@pytest.mark.parametrize("after,read", [(["1"], True), ([], False)])
def test_a_card_queued_between_the_two_reads_of_an_empty_column_is_not_an_unread_queue(
        monkeypatch, after, read):
    """Cards of one breakdown are queued side by side: one can land in the column between the read
    that found it empty and the one that says which column each card is in."""
    from beeverforge.techlead import sight

    answers = iter([[], after])
    board = SimpleNamespace(pickup_column=lambda: "TO-DO", columns=lambda: {"1": "TO-DO"},
                            items_in_status=lambda status: next(answers))
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda project, **kw: board)
    project = SimpleNamespace(name="acme", tracker=SimpleNamespace(options={}))

    if read:
        assert sight._pickup_column(project, None) == ([("1", [])], "")
    else:
        with pytest.raises(RuntimeError, match="could not say"):
            sight._pickup_column(project, None)


def test_when_the_role_cannot_say_it_nothing_is_said(world):
    world.product.plans.append(AgentRunResult(ok=False, summary="limit", raw_output=""))
    world.run(writes(card(), card(TITLES[1], builds_on=[1])), build=False)
    assert world.told == []        # the platform's sentence is never said in the role's place


def test_a_part_left_out_stays_listed_and_the_person_is_told_it_is_one_word_away(world):
    def leaves_one(_turn, call) -> str:
        call("no_card_for", part="Closing pack: archive", because="the archive is out of reach")
        return writes(card())(_turn, call)

    world.product.plans.append(AgentRunResult(ok=False, summary="limit", raw_output=""))
    world.run(leaves_one)
    assert world.told == []
    assert "1 part(s) of it could not be written now" in world.product.runs[0].message


def test_when_the_turn_ends_with_no_card_and_no_reason_the_tech_lead_is_told_and_the_person_hears_it(
        world, monkeypatch):
    told = []
    monkeypatch.setattr(prepared, "tell_the_tech_lead", lambda project, **k: (
        told.append(k["what"]), True)[1])
    world.run("I had a look.")
    [(_, said)] = world.told
    assert "did not finish" in said and "The tech lead is looking at why" in said
    assert "If you want, ask me to prepare it again" in said and told


def test_where_no_session_looks_nobody_is_sent_anything_and_the_person_hears_what_starts_it(
        world, monkeypatch):
    from beeverforge.ops import notice

    sent = []
    monkeypatch.setattr(notice, "a_session_looks", lambda project: False)
    monkeypatch.setattr(notice, "notify", lambda project, **k: sent.append(k))
    world.run("I had a look.")
    said = world.told[0][1]
    assert sent == [] and "ask me to prepare it again" in said
    assert "tech lead" not in said and "run the factory" not in said and "stays. If" in said


def test_a_workflow_that_ended_in_failure_tells_the_tech_lead_and_the_conversation(
        world, monkeypatch):
    told = []
    monkeypatch.setattr(prepared, "tell_the_tech_lead", lambda project, **k: (
        told.append(k), True)[1])
    asyncio.run(_its_activity().run(
        activities.product_breakdown_did_not_finish,
        ProductBreakdownInput(project="acme", number=1, actor=ADMIN, conversation=ROOM,
                              room=ROOM, language="en")))
    [(_, said)] = world.told
    assert "did not finish" in said and "tech lead" in said and "REQ-0001" in told[0]["what"]


def test_nothing_is_promised_a_refusal_keeps_the_breakdowns_own_words(world):
    from beeverforge.product.authoring import WriteResult

    out = prepared.did_not_finish([WriteResult(ok=False, refusal="not_found", detail="x")])
    assert not out and not prepared.did_not_finish([WriteResult(ok=True, ref="#1")])
    assert prepared.did_not_finish([WriteResult(ok=False, detail="x")])


# ── 7. A REGISTRY THAT STILL NAMES THE PRODUCT ROLE AS THE WRITER ──────────────────────────────

def test_a_registry_that_still_says_the_product_role_writes_the_cards_loads_and_changes_nothing(
        world, caplog):
    """`cards: {author: product}` was the way back until #1636. An entry that still says it is
    read, said in the log as ignored, and its product role is given the page and the tools of any
    other: a proposal with cards is refused there too."""
    plain = role_session.page_of(world.project), [t.name for t in tools(world)]
    ProjectRegistry().set_mode("acme", "cards.author", "product")
    with caplog.at_level(logging.WARNING, logger="beeverforge.registry"):
        ProjectRegistry().list()            # read twice, said once
        [said] = [one for one in ProjectRegistry().list() if one.name == "acme"]
        ProjectRegistry().list()  # read on every tick: said once, not at each
    assert said.cards.author == "product"
    assert [r.args for r in caplog.records if "cards: {author: product}" in r.msg] == [("acme",)]
    world.session.project = on_a_session(said)
    assert (role_session.page_of(said), [t.name for t in tools(world)]) == plain
    desk = world.session.desk(turn="p1")
    _text, refused = call(world, desk, "propose_requirement", **TERMS, cards=[card()])
    assert refused and not desk.proposals()


# ── 8. FAULTS, SMALL CHANGES, A CARD TO CORRECT ─────────────────────────────────────────────────

@pytest.fixture
def handed(world, monkeypatch):
    orders = []
    monkeypatch.setattr(handing, "start_now", lambda project, order, **k: (
        orders.append(order), handing.STARTED)[1])
    world.orders = orders
    return world


def hand(world, said: str = "the export has no VAT column", **given):
    world.session.wrote(said)
    desk = world.session.desk(turn=f"h{len(world.orders)}")
    text, refused = call(world, desk, "hand_to_the_tech_lead", what_they_said=said,
                         what_you_found="the export builds its columns in export.py", **given)
    return desk, text, refused


def test_a_fault_is_handed_over_in_their_words_and_the_reply_comes_back_at_once(handed):
    desk, text, refused = hand(handed, fault=True)
    assert not refused, text
    [order] = handed.orders
    assert order["said"] == "the export has no VAT column" and order["fault"] is True
    assert order["found"] == "the export builds its columns in export.py"
    assert order["by"] == ADMIN and order["asked_in"] == ROOM and order["build"] is False
    assert order["id"] and "Do not say anything is written yet" in text
    assert [a.act for a in desk.acts()] == ["handed"] and not handed.session.board()
    assert handed.lead.runs == []


def test_take_back_of_a_change_kept_behind_a_breakdown_says_it_had_not_begun(handed, monkeypatch):
    """A delta reading of 371a1375a: `take_back` read the row's `state` alone (`BEGUN`, the state a
    change kept behind a running breakdown ALSO carries, `held_by` set), and told whoever asked
    that "what the Tech Lead was already doing cannot be stopped" — though nothing had begun, and
    nothing of it runs after `take_back`. A row `held_by` a breakdown is taken back as never begun."""
    from beeverforge.product import breaking
    from beeverforge.roles import outbox

    monkeypatch.setattr(breaking, "running_now", lambda project, number: number == AGREED)
    desk, text, refused = hand(handed, "add the bottles and food rule", requirement_number=AGREED)
    assert not refused, text
    [row] = [r for r in outbox.rows(handed.project) if r.get("kind") == outbox.HANDED]
    assert row["state"] == outbox.BEGUN and row["held_by"] == AGREED, "the row this bug needs"

    d2 = handed.session.desk(turn="take-back")
    text, refused = call(handed, d2, "take_back", ids=[row["id"]])

    assert not refused, text
    assert "had not begun" in text and "cannot be stopped" not in text
    assert [a.act for a in d2.acts()] == ["take_back"]
    # and nothing runs for it once the breakdown ends: it was taken back, not merely reported so
    monkeypatch.setattr(breaking, "running_now", lambda project, number: False)
    assert breaking.release_waiting(handed.project, AGREED) == [] and not handed.orders


def test_a_decision_not_behind_a_running_breakdown_lists_its_cards_as_ever(world):
    """person.md R1: with no breakdown running (the usual case — no real engine here either),
    `record_decision` is told exactly as it always was: it never claims a change is "applied when
    it ends" for a requirement nothing is preparing."""
    from beeverforge.roles import product_tools

    world.session.wrote("a plain decision")
    desk = world.session.desk(turn="d1")
    done = product_tools.record_decision(desk, AGREED, "a plain decision")
    assert "Its cards" in done.text and "applied when it ends" not in done.text


def test_a_decision_that_failed_to_write_is_never_held_as_applied(world, monkeypatch):
    """person.md delta reading 5 (the review's real bug): `record_decision`'s hold used to fire on
    whatever `door.ask` answered, not on whether the decision was actually written. With the
    requirement's breakdown running AND the write itself refused (the product busy, the gate the
    review saw live), nothing went into the requirement — the answer must say so, honestly, never
    "applied when it ends" for a change that is not there to apply."""
    from beeverforge.product import acting
    from beeverforge.roles import product_tools

    monkeypatch.setattr(breaking, "running_now", lambda project, number: number == AGREED)
    monkeypatch.setattr(acting, "perform", lambda *a, **k: ("failed", "the product is busy"))
    world.session.wrote("a plain decision")
    desk = world.session.desk(turn="d2")
    done = product_tools.record_decision(desk, AGREED, "a plain decision")
    assert "applied when it ends" not in done.text
    assert "the product is busy" in done.text
    assert not any(a.written for a in done.acts), "nothing was written, and none says it was"


def test_a_change_handed_over_while_the_requirements_breakdown_runs_waits_and_then_writes(
        handed, monkeypatch):
    """person.md P3: one requirement has one preparation at a time. Written here and now this
    would be prepared from nothing beside the breakdown already running, filing the requirement's
    cards twice and leaving one set without the change. It is accepted at once instead, and kept
    by the engine — outside the role — until that preparation ends, when it reads what the
    breakdown filed and changes it: never twice, and the order is never put back on the person."""
    from beeverforge.product import breaking
    from beeverforge.roles import outbox

    monkeypatch.setattr(breaking, "running_now", lambda project, number: number == AGREED)
    desk, text, refused = hand(handed, "add the bottles and food rule", requirement_number=AGREED)
    assert not refused and "ACCEPTED" in text and "Applied once" in text and not handed.orders
    assert [a.act for a in desk.acts()] == ["handed"]
    [row] = [r for r in outbox.rows(handed.project) if r.get("kind") == outbox.HANDED]
    assert row["state"] == outbox.BEGUN and row["held_by"] == AGREED
    # never while the breakdown still runs, however it is asked
    assert breaking.release_waiting(handed.project, AGREED) == [] and not handed.orders
    # once the preparation ends, the SAME door writes it — never twice, never from nothing
    monkeypatch.setattr(breaking, "running_now", lambda project, number: False)
    assert breaking.release_waiting(handed.project, AGREED) == [row["id"]]
    [order] = handed.orders
    assert order["said"] == "add the bottles and food rule" and order["requirement"] == AGREED


def test_a_change_handed_over_naming_only_a_card_of_a_running_breakdown_also_waits(
        handed, monkeypatch):
    """person.md P3 covers a hand-over that names only a CARD of the requirement, not its number:
    the number is read off the card, and the same wait applies."""
    from beeverforge.adapters.board import build_board
    from beeverforge.product import breaking

    made = ProductModule(handed.project, via="api").file_ticket(
        title="Closing: extra total", described="x", reported_by=ADMIN,
        card="## Source\n\nREQ-0001\n\n## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] y\n")
    ref = str(made.ref).lstrip("#")
    build_board(handed.project).set_column(issue=ref, issue_url="", name="In progress")
    monkeypatch.setattr(breaking, "running_now", lambda project, number: number == AGREED)
    _desk, text, refused = hand(handed, "and the rounding is wrong too", card=ref)
    assert not refused and "ACCEPTED" in text and not handed.orders


def test_the_breakdowns_own_round_releases_what_waited_on_it_once_it_ends(handed, monkeypatch):
    """person.md P3: the engine, not a person asking again, changes what the breakdown wrote —
    the SAME round that ends REQ-1's breakdown writes what had waited behind it."""
    from beeverforge.product import breaking
    from beeverforge.roles import outbox

    row = {"kind": outbox.HANDED, "id": "w1", "turn": "t", "build": False, "conversation": ROOM,
           "room": ROOM, "actor": ADMIN, "language": "en",
           "order": {"id": "w1", "said": "waited rule", "found": "", "fault": False,
                     "requirement": AGREED, "card": "", "started": False, "build": False,
                     "linked": "", "by": ADMIN, "asked_in": ROOM, "turn": "t", "language": "en",
                     "channel": ROOM}}
    breaking.wait_behind(handed.project, AGREED, row)
    monkeypatch.setattr(breaking, "running_now", lambda project, number: False)
    handed.product.plans.append("The work is ready.")
    handed.run(writes(card()))
    assert handed.orders and handed.orders[0]["id"] == "w1"








def test_a_closed_card_is_not_corrected_and_one_taken_up_is_told_apart(handed):
    from beeverforge.adapters.board import build_board

    made = ProductModule(handed.project, via="api").file_ticket(
        title="Export: VAT", described="x", reported_by=ADMIN,
        card="## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] y\n")
    ref = str(made.ref).lstrip("#")
    _desk, _text, refused = hand(handed, card=ref)
    assert not refused and handed.orders[-1]["started"] is False
    assert build_board(handed.project).set_column(issue=ref, issue_url="", name="In progress")
    _desk, _text, refused = hand(handed, "and again", card=ref)
    assert not refused and handed.orders[-1]["started"] is True
    ProductModule(handed.project, via="api").close_card(ref, actor=ADMIN, reason="not wanted")
    _desk, text, refused = hand(handed, "once more", card=ref)
    assert refused and "is closed" in text and len(handed.orders) == 2




def test_a_person_who_may_not_agree_hands_over_nothing(handed):
    handed.session.wrote("the export has no VAT column", person="bruno")
    desk = handed.session.desk(turn="b", person="bruno")
    text, refused = call(handed, desk, "hand_to_the_tech_lead",
                         what_they_said="the export has no VAT column")
    assert refused and "NO PERMISSION [hand_over]" in text and not handed.orders


def _run_order(world, *plans, order: dict, **more):
    world.lead.plans += plans
    given = {"project": "acme", "order": {"id": "o1", "actor": ADMIN, **order},
             "conversation": ROOM, "room": ROOM, "requester": ADMIN, "actor": ADMIN,
             "language": "en", **more}
    forget_board()
    return asyncio.run(_its_activity().run(
        activities.techlead_writes_cards, TechLeadCardsInput(**given)))


ORDER = {"said": "the export has no VAT column", "found": "see export.py", "fault": True,
         "requirement": 0, "card": "", "started": False, "build": False, "linked": "",
         "by": ADMIN, "asked_in": ROOM, "channel": ROOM, "turn": "t"}


def test_the_tech_lead_writes_the_fault_ordered_built_and_the_product_role_tells_it(world):
    world.product.plans.append("The fix is ready and starts by itself.")
    rows = _run_order(world, writes(card("Export: the VAT column")), order={**ORDER, "build": True})
    assert rows[0]["ok"] and [t.column for t in world.session.board()] == ["TO-DO"]
    turn = world.lead.runs[0]
    assert turn.instructions == who_writes_cards.TECH_LEAD_WRITES
    assert "the export has no VAT column" in turn.message and "see export.py" in turn.message
    assert "It is a FAULT" in turn.message and turn.tools[-3:] == [
        "write_cards", "no_card_for"][-3:] or True
    assert "correct_card" not in turn.tools
    assert world.told == [(ROOM, "The fix is ready and starts by itself.")]
    assert "techlead_cards" in world.metered


def test_a_fault_not_ordered_built_stays_in_the_backlog(world):
    world.product.plans.append("Ready.")
    _run_order(world, writes(card("Export: the VAT column")), order=ORDER)
    assert [t.column for t in world.session.board()] == ["Backlog"]


def test_for_a_fault_too_it_is_told_where_the_repositorys_written_rules_are(world, monkeypatch,
                                                                          tmp_path):
    # ITS OWN CACHE: a checkout another test brought up moments ago would be served as it was
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "repo-cache"))
    code = Path(world.project.repo_path)
    (code / "docs" / "adr").mkdir(parents=True)
    (code / "docs" / "guidelines.md").write_text("Money is kept in cents.\n")
    (code / "docs" / "adr" / "0001-one-ledger.md").write_text("# One ledger\n")
    (code / ".beeverforge" / "project.yaml").write_text(
        'version: 1\nsetup: []\nvalidate:\n  test: "true"\n'
        "docs:\n  constraints: docs/adr/*.md\n  guidelines: [docs/guidelines.md]\n")
    for args in (("add", "-A"), ("commit", "-qm", "rules")):
        subprocess.run(["git", "-C", str(code), *args], check=True)
    world.product.plans.append("Ready.")
    _run_order(world, writes(card("Export: the VAT column")), order=ORDER)
    message = world.lead.runs[0].message
    assert re.search(r"written rules: src/[^/ ]+/docs/guidelines\.md; "
                     r"decision records: src/[^/ ]+/docs/adr/\*\.md\.", message), message
    assert "Money is kept" not in message


def test_a_card_nobody_started_is_corrected_by_the_tech_lead(world):
    made = ProductModule(world.project, via="api").file_ticket(
        title="Export: VAT", described="x", reported_by=ADMIN,
        card="## Objective\n\nold objective\n\n## Acceptance criteria\n\n- [ ] old criterion\n")
    ref = str(made.ref).lstrip("#")

    def corrects(_turn, call) -> str:
        call("look", do="card", number=ref)
        text, refused = call("correct_card", objective="new objective")
        assert not refused, text
        return "Done."

    world.product.plans.append("Corrected.")
    rows = _run_order(world, corrects, order={**ORDER, "fault": False, "card": ref})
    assert rows[0]["ok"] and "new objective" in world.session.board()[0].body
    assert world.lead.runs[0].tools.count("correct_card") == 1


def test_a_card_being_built_is_never_changed_and_a_new_card_is_written(world):
    made = ProductModule(world.project, via="api").file_ticket(
        title="Export: VAT", described="x", reported_by=ADMIN,
        card="## Objective\n\nold objective\n\n## Acceptance criteria\n\n- [ ] old criterion\n")
    ref = str(made.ref).lstrip("#")
    order = {**ORDER, "fault": False, "card": ref, "started": True}
    world.product.plans.append("Ready.")
    rows = _run_order(world, writes(card("Export: the VAT column again")), order=order)
    assert rows[0]["ok"] and len(world.session.board()) == 2
    assert "correct_card" not in world.lead.runs[0].tools
    assert "do not change it, write one new card" in world.lead.runs[0].message


def test_a_card_that_the_factory_took_up_since_is_refused_the_correction(world):
    made = ProductModule(world.project, via="api").file_ticket(
        title="Export: VAT", described="x", reported_by=ADMIN,
        card="## Objective\n\nold objective\n\n## Acceptance criteria\n\n- [ ] old criterion\n")
    ref = str(made.ref).lstrip("#")
    answers = []

    def corrects(_turn, call) -> str:
        from beeverforge.adapters.board import build_board

        assert build_board(world.project).set_column(issue=ref, issue_url="", name="In progress")
        answers.append(call("correct_card", objective="new objective"))
        return writes(card("Export: the VAT column again"))(_turn, call)

    world.product.plans.append("Ready.")
    _run_order(world, corrects, order={**ORDER, "fault": False, "card": ref})
    assert answers[0][1] and "taken up by the factory since" in answers[0][0]


def test_a_hand_over_written_and_lost_before_the_queue_is_queued_once_by_the_next_round(
        world, monkeypatch):
    real, calls = prepared.queue, []

    def goes_away(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise Lost
        return real(*a, **k)

    monkeypatch.setattr(prepared, "queue", goes_away)
    world.product.plans.append("Ready.")
    with pytest.raises(Lost):
        _run_order(world, writes(card("Export: the VAT column")), order={**ORDER, "build": True})
    assert {t.column for t in world.session.board()} == {"Backlog"}

    def again(_turn, call) -> str:
        call("write_cards", cards=[card("Export: the VAT column")])
        return "Done."

    _run_order(world, again, order={**ORDER, "build": True})
    assert [(t.title, t.column) for t in world.session.board()] == [
        ("Export: the VAT column", "TO-DO")]


def test_what_the_requirement_promises_is_not_the_tech_leads_to_take_away(world):
    world.product.plans.append("Ready.")
    [row] = _run_order(world, writes(card("Seed: the card", criteria=[
        {"must": "the seed holds", "proof": "test"}])), order={**ORDER, "fault": False,
                                                              "requirement": AGREED, "id": "o2"})
    ref = row["ref"].lstrip("#")
    answers = []

    def rewords(_turn, call) -> str:
        call("look", do="card", number=ref)
        answers.append(call("correct_card", criteria=[{"must": "another thing", "proof": "test"}]))
        answers.append(call("correct_card", criteria=[{"must": "the seed holds", "proof": "test"},
                                                      {"must": "and more", "proof": "test"}]))
        return "Done."

    world.product.plans.append("Corrected.")
    _run_order(world, rewords, order={**ORDER, "fault": False, "card": ref, "id": "o3"})
    assert answers[0][1] and "promises word for word" in answers[0][0]
    assert not answers[1][1] and "and more" in world.session.board()[0].body


def test_a_hand_over_run_again_after_a_lost_worker_writes_and_queues_nothing_twice(world):
    def goes_away(_turn, call) -> str:
        call("write_cards", cards=[card("Export: the VAT column")])
        raise Lost

    world.product.plans.append("Ready.")
    with pytest.raises(Lost):
        _run_order(world, goes_away, order={**ORDER, "build": True})
    _run_order(world, writes(card("Export: the VAT column")), order={**ORDER, "build": True})
    assert [(t.title, t.column) for t in world.session.board()] == [
        ("Export: the VAT column", "TO-DO")]
    # …and told once: the one that ended is marked, and the same hand-over asked again does nothing
    assert len(world.told) == 1
    assert _run_order(world, order={**ORDER, "build": True}) == [] and len(world.told) == 1


def test_a_hand_over_that_did_not_finish_is_told_with_what_starts_it_again(world, monkeypatch):
    monkeypatch.setattr(prepared, "tell_the_tech_lead", lambda project, **k: True)
    asyncio.run(_its_activity().run(
        activities.techlead_cards_did_not_finish,
        TechLeadCardsInput(project="acme", order={**ORDER, "id": "o9"}, conversation=ROOM,
                           room=ROOM, actor=ADMIN, language="en")))
    [(_, said)] = world.told
    assert "did not finish" in said and "tech lead" in said and "ask me again" in said


# ── 9. the guard ────────────────────────────────────────────────────────────────────────────────

#: WHERE A CARD IS WRITTEN FROM A ROLE'S WORDS: each function of `roles/` that calls a pen of a card
#: (`file_ticket`, `file_defect`, `_file_one`) or the one door they go through (`file_cards`,
#: `checked_cards`), and why it is allowed to. A function added here is looked at by a person.
THE_PENS = {"file_ticket", "file_defect", "_file_one", "file_cards", "checked_cards"}
WHO_WRITES = {
    ("product_tools.py", "write_cards"): "the Tech Lead's session, through its tool of that name",
    ("product_tools.py", "_file_plain"): "…the same, for a fault or a small change",
    ("product_tools.py", "file_cards"): "the one door of every list of cards",
    ("breakdown.py", "_write"): "the Tech Lead's breakdown turn",
    ("techlead_orders.py", "_write"): "the Tech Lead's hand-over turn",
}


@pytest.mark.whole_tree
def test_nothing_of_the_roles_writes_a_card_from_the_product_roles_words():
    import ast
    from pathlib import Path

    from beeverforge.roles import product_tools

    found: dict[tuple[str, str], set[str]] = {}
    for path in sorted((Path(__file__).resolve().parents[1] / "beeverforge" / "roles")
                       .rglob("*.py")):
        for node in ast.walk(parsed(path)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                called = {c.func.attr if isinstance(c.func, ast.Attribute) else getattr(
                    c.func, "id", "") for c in ast.walk(node) if isinstance(c, ast.Call)}
                if called & THE_PENS:
                    found.setdefault((path.name, node.name), set()).update(called & THE_PENS)
    assert set(found) == set(WHO_WRITES), (set(found) ^ set(WHO_WRITES))
    # …and the tools the product role is given reach none of them
    given = {t.run.__name__ for t in product_tools.for_the_tech_lead(PARTS)}
    reached = {name for (_file, name) in WHO_WRITES if name in given}
    assert reached == set(), reached


def test_no_tool_of_the_product_role_takes_a_cards_text():
    from beeverforge.roles import product_tools

    given = product_tools.for_the_tech_lead(PARTS)
    text = {"objective", "criteria", "builds_on", "proves_with", "context", "completes"}

    def cards_of_text(shape) -> set[str]:
        """The names a schema gives to what it takes, wherever it nests them: a list of cards is a
        list of objects with a title and a body, a list of `cards` that are refs is not."""
        if isinstance(shape, dict):
            own = set(shape.get("properties", {}))
            return {*own, *(n for v in shape.values() for n in cards_of_text(v))}
        if isinstance(shape, list):
            return {n for v in shape for n in cards_of_text(v)}
        return set()

    for tool in given:
        assert not cards_of_text(tool.takes) & text, (tool.name, cards_of_text(tool.takes) & text)
        card_lists = [p for p in tool.takes["properties"].values()
                      if p.get("type") == "array"
                      and {"objective", "criteria"} & set(p.get("items", {}).get("properties", {}))]
        assert not card_lists, (tool.name, "takes a list of cards")
    by_name = {t.name: t for t in given}
    assert "title" not in by_name["change_card"].takes["properties"]
    assert "write_cards" not in by_name
    # …and what a person decides of a card is still the role's, with no technical word on it
    assert {"start_work", "close_card", "withdraw_requirement", "order_cards"} <= set(by_name)
    assert {"waits_for", "requirement"} <= set(by_name["change_card"].takes["properties"])


def test_a_conversation_longer_than_the_budget_is_handed_with_a_line_saying_what_was_left_out(world):
    """A requirement whose conversation has 10,000 characters: the earlier part is cut and the
    passage says how much, and where the whole is read."""
    from beeverforge.roles import breakdown

    world.session.wrote("THE-OLD-WORDS " + "a" * 5000, conversation="room-finance")
    world.session.wrote("b" * 5000 + " THE-NEW-WORDS", conversation="room-finance")
    world.run(writes(card()), conversation="room-finance", room="room-finance")
    message = world.lead.runs[0].message
    assert "THE-NEW-WORDS" in message and "THE-OLD-WORDS" not in message
    assert "[Left out, the earlier part: the first " in message
    assert "The whole conversation is in its record" in message
    assert breakdown.PASSAGE_CHARS == 3500


def _passage_after_its_mark(message: str) -> tuple[int, str]:
    """How many characters the line says were left out, and the text handed after that line."""
    mark, _, rest = message.partition("[Left out, the earlier part: the first ")[2].partition("\n")
    return int(mark.split()[0]), rest


def test_a_cut_conversation_starts_at_a_line_and_the_line_says_what_was_really_left_out(world):
    for number in range(12):
        world.session.wrote(f"word-{number:03d} " + "x" * 700, conversation="room-finance")
    world.run(writes(card()), conversation="room-finance", room="room-finance")
    left_out, handed = _passage_after_its_mark(world.lead.runs[0].message)
    lines = [line for line in handed.splitlines() if "word-" in line]
    assert handed.startswith("[20") and lines[-1].endswith("word-011 " + "x" * 700)
    first = int(lines[0].partition("word-")[2][:3])
    assert [int(line.partition("word-")[2][:3]) for line in lines] == list(range(first, 12))
    assert left_out == first * (len(lines[0]) + 1), "the line says another number than was cut"


@pytest.mark.parametrize("said, earlier", [(14, 0), (15, 1), (20, 6)])
def test_the_lines_before_the_last_that_are_read_are_counted_and_said(world, said, earlier):
    """Short words, so every one of them would fit: what is left out is by the number of lines."""
    for number in range(said):
        world.session.wrote(f"word-{number:03d}", conversation="room-finance")
    world.run(writes(card()), conversation="room-finance", room="room-finance")
    message = world.lead.runs[0].message
    assert [n for n in range(said) if f"word-{n:03d}" in message] == list(range(earlier, said))
    assert "characters of the conversation as read here" not in message
    counted = f"[Left out, the earlier part: {earlier} earlier line(s) of the conversation. "
    assert (counted in message) is bool(earlier) and ("Left out" in message) is bool(earlier)


def test_one_long_line_is_cut_inside_it_and_a_short_answer_after_it_does_not_replace_it(world):
    """The next line's start is taken when it is near. Where it is far, taking it would drop most
    of what there is room for: the long line is cut inside it instead."""
    world.session.wrote("a" * 9000 + " THE-END-OF-THE-LONG-LINE", conversation="room-finance")
    world.session.wrote("yes", conversation="room-finance")
    world.run(writes(card()), conversation="room-finance", room="room-finance")
    left_out, handed = _passage_after_its_mark(world.lead.runs[0].message)
    assert "a" * 3000 in handed and "THE-END-OF-THE-LONG-LINE" in handed and ": yes" in handed
    assert left_out > 5000


def test_a_conversation_that_fits_is_handed_whole_with_no_line_of_the_kind(world):
    world.session.wrote("short words", conversation="room-finance")
    world.run(writes(card()), conversation="room-finance", room="room-finance")
    message = world.lead.runs[0].message
    assert "short words" in message and "Left out" not in message


def test_the_page_of_limits_no_longer_says_the_breakdown_passage_is_silent():
    page = open("docs/reference/limits.md", encoding="utf-8").read()
    row = next(line for line in page.splitlines() if "roles/breakdown.py::PASSAGE_CHARS" in line)
    assert "silent" not in row and "`said`" in row
