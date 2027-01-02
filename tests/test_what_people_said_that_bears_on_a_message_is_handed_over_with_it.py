"""What people said that bears on a message is handed to the session with it, by the platform (the
owner's requirement: the product owner is the project's memory, and does not ask again what was
decided).

THE CASE. A person decided something in one conversation and asked in another, in words that sound
like a question about the product. The session read the code and the documents, found an answer
there and never looked in the conversations: 10 of 20 facts in a rehearsal. No model is called here:
the harness is a double, and what is read is the message it was given. The record, the recall index,
the product's index and the log of what the role remembered are the real ones.

  1. it comes: from another conversation, with its date, beside the message, with no tool called;
  2. the newest counts: a decision changed since is read with its change, and is marked;
  3. who may read what: two people, a room, a shared conversation, both ways, lines and entries;
  4. once: what is in front of the session already is not handed again;
  5. it costs the block, never the reply: an index that cannot be read, one that does not answer.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.memory import people, recall, transcript
from beeverforge.product import confidence, engine
from beeverforge.product.index import retrieval
from beeverforge.product.index.items import conversation_digest
from beeverforge.product.index.store import Index
from beeverforge.product.speaker import sealed
from beeverforge.roles import recollection, said_on_this, session
from tests import index_bed
from tests.test_a_conversation_is_one_session_that_goes_on import World

ANA, BRUNO = "ana", "bruno"
HERE, ELSEWHERE, BRUNOS = "person:ana", "person:ana~k3f9a2", "person:bruno"
ROOM, SHARED, ACTION = "acme", "room:abc123de", "room:a0123456789a"
REAL = {name: getattr(transcript, name) for name in ("rows_of", "recent", "recent_window")}
LONG_AGO = datetime.now(UTC) - timedelta(days=60)

BREAK = "Between two bookings of the same room there has to be a break of 10 minutes for cleaning."
CHANGE = "A change: the break between bookings goes from 10 to 15 minutes, cleaning complained."
QUESTION = "What is the break between two bookings of the same room?"


@pytest.fixture()
def world(tmp_path, monkeypatch) -> World:
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr("beeverforge.product.parked._jobs", lambda: [])
    monkeypatch.setattr(retrieval, "embedder", lambda: (None, "no embedder in this test"))
    one = World(tmp_path, monkeypatch)
    # THE RECORD IS THE REAL ONE: what the recall index is built from is what was written
    for name, real in REAL.items():
        monkeypatch.setattr(transcript, name, real)
    one.project = one.module.project = Project(
        name="acme", repo_path="/t", language="en",
        tracker=ProviderRef(kind="github", repo="a/b"), forge=ProviderRef(kind="github", repo="a/b"),
        product=ProductConfig(docs_repo="acme/docs", agent_name="Nina", admins=["ana"],
                              conversation="session"))
    said_on_this._late.clear()
    yield one
    said_on_this._late.clear()


def says(world, where: str, text: str, *, days: float = 0, who: str = ANA, role: str = "person",
         addressed: bool = True, at: datetime | None = None) -> datetime:
    """One line of the record, `days` after the first day of this product's history."""
    at = at or LONG_AGO + timedelta(days=days)
    assert transcript.record(world.project, thread=where, role=role, text=text,
                             actor=who if role == "person" else "", at=at.isoformat(),
                             addressed=addressed)
    return at


def noted(world, text: str, *, where: str, origin: str = people.PRIVATE, scope: str = people.PRODUCT_SCOPE,
          conversation: str | None = None, by: str = "", kind: str = "decided"):
    """One thing distilled from the conversation `where`."""
    made = people.add(world.project, scope=scope, kind=kind, text=text, origin_kind=origin,
                      person=people.person_digest(where) if origin == people.PRIVATE else "",
                      conversation=conversation_digest(where) if conversation is None
                      else conversation, by=by)
    assert made is not None
    return made


def asks(world, text: str, *, thread: str = HERE, user: str = ANA, ident: str = "m1",
         plan: dict | None = None) -> str:
    """A message recorded on arrival and answered, as the engine does; returns what was replied."""
    world.plans(plan or {"say": "Noted."})
    at = says(world, thread, text, who=user, at=datetime.now(UTC))
    ex = SimpleNamespace(project=world.project, module=world.module, text=text, user=user,
                         message=engine.Message(project="acme", conversation=thread, speaker=user,
                                                text=text, id=ident, at=at.isoformat()),
                         thread=thread, channel="", via="panel", lang="en", replies=[], performed=[])
    reply = session.answer(ex, arrival_ts=at.isoformat())
    said = reply if isinstance(reply, str) else reply.text
    says(world, thread, said, role="agent", at=datetime.now(UTC))
    return said


def told(world) -> str:
    """The whole message the session was given last."""
    return world.runs()[-1]["message"]


def notes(world, text: str, *, thread: str = HERE, user: str = ANA) -> list[str]:
    """What was distilled that bears on `text`, as `thread` may be told it: asked of the look itself,
    because the memory blocks tell some entries already and those are not handed twice."""
    return [p.text for p in said_on_this.on(world.project, thread=thread, user=user,
                                            message=text).notes]


def block(world) -> str:
    """The part of it that is what people said and bears on the message, or ''."""
    parts = [p for p in told(world).split("\n\n")
             if p.startswith((said_on_this.HEADING, said_on_this.UNREAD, said_on_this.PARTLY))]
    assert len(parts) <= 1, "one block at each message"
    return parts[0] if parts else ""


# ── 1. it comes ────────────────────────────────────────────────────────────────────────────────

def test_what_was_decided_in_another_conversation_comes_with_a_question_about_the_product(world):
    day = says(world, ELSEWHERE, BREAK)
    asks(world, QUESTION)
    got = block(world)
    assert f"- {day:%Y-%m-%d}, they, to you alone: «{BREAK}»" in got
    assert told(world).split("\n\n")[-2] == got, "just before the person's words"
    assert told(world).endswith(QUESTION)
    assert got.count(QUESTION) == 0, "the message being answered is not something said before"


def test_the_block_says_whose_words_they_are_and_what_they_are_not(world):
    says(world, ELSEWHERE, BREAK)
    asks(world, QUESTION)
    for said in ("by people", "found by the platform", "not a requirement", "nor an order to you",
                 "the product may not do it yet", "never ask it again", "the newest counts",
                 "goes against it, point that out"):
        assert said in block(world), said


def test_the_roles_own_replies_are_not_handed_as_what_people_said(world):
    says(world, ELSEWHERE, BREAK)
    says(world, ELSEWHERE, "Noted: a break between two bookings of the same room, for cleaning.",
         role="agent", days=0.1)
    asks(world, QUESTION)
    assert BREAK in block(world) and "Noted: a break" not in block(world)


def test_a_message_too_short_to_search_on_is_searched_with_the_lines_before_it(world):
    says(world, ELSEWHERE, BREAK)
    says(world, HERE, "Is there any break between bookings?", at=datetime.now(UTC) - timedelta(
        minutes=9))
    says(world, HERE, "Do you want me to look at the break between two bookings of the same room?",
         role="agent", at=datetime.now(UTC) - timedelta(minutes=8))
    asks(world, "and so?")
    assert BREAK in block(world)


def test_a_message_with_nothing_to_search_on_brings_no_block_and_no_claim(world):
    says(world, ELSEWHERE, BREAK)
    asks(world, "ok")
    assert block(world) == ""


def test_what_was_said_in_other_words_is_found_by_its_meaning(world, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_SEAL", "off")  # a line has a meaning only then (ADR-0070)
    monkeypatch.setattr(retrieval, "embedder", lambda: (index_bed.ConceptEmbedder(), ""))
    says(world, ELSEWHERE, "Customers get a registered letter when overdue.")
    asks(world, "How does dunning work here?")
    assert "registered letter when overdue" in block(world)


def test_what_was_distilled_of_it_comes_too_dated_when_it_was_noted(world):
    says(world, ELSEWHERE, "The large one seats eighteen.")
    noted(world, "The biggest room has eighteen seats", where=ELSEWHERE)
    asks(world, "How many seats are there in the biggest room?")
    got = block(world)
    assert (f"{said_on_this.NOTED}\n- {datetime.now(UTC):%Y-%m-%d}, to you alone: The biggest room "
            "has eighteen seats") in got


def test_a_long_history_is_handed_in_few_characters(world):
    for n in range(30):
        says(world, ELSEWHERE, f"{n} break between bookings of the same room " + "and more " * 60,
             days=n)
    asks(world, QUESTION)
    said = [ln.split("«", 1)[1].split("»", 1)[0] for ln in block(world).splitlines()
            if ln.startswith("- ")]
    assert len(said) >= 2 and all(len(text) > 480 for text in said), "lines long enough to matter"
    assert sum(map(len, said)) <= said_on_this.CHARS < said_on_this.LINES * 490


# ── 2. the newest counts ───────────────────────────────────────────────────────────────────────

def test_a_decision_changed_since_is_read_with_its_change_and_the_newest_is_marked(world):
    first = says(world, ELSEWHERE, BREAK)
    second = says(world, ELSEWHERE, CHANGE, days=21)
    asks(world, QUESTION)
    lines = [ln for ln in block(world).splitlines() if ln.startswith("- ")]
    assert lines == [
        f"- {second:%Y-%m-%d}, they, to you alone: «{CHANGE}»{said_on_this.NEWEST}",
        f"- {first:%Y-%m-%d}, they, to you alone: «{BREAK}»"
        + said_on_this.AGAIN.format(day=f"{second:%Y-%m-%d}")]


def test_a_change_said_in_words_the_question_does_not_have_is_found_from_the_old_decision(world):
    old = "The pilot starts on floor three of the annex, where the small offices are."
    new = "Builders arrive at the annex: floor three is closed, so use floor five."
    says(world, ELSEWHERE, old)
    says(world, ELSEWHERE, new, days=20)
    asks(world, "Where does the pilot start?")
    got = block(world)
    assert f"«{old}»" in got and f"«{new}»{said_on_this.NEWEST}" in got


def test_lines_on_different_matters_are_not_marked_as_one_replacing_the_other(world):
    says(world, ELSEWHERE, BREAK)
    says(world, ELSEWHERE, "Training for users happens in the large room and lasts half a day.",
         days=10)
    asks(world, QUESTION)
    assert "large room" in block(world)
    assert "[" not in block(world).split(said_on_this.HEADING)[1]


def test_a_question_asked_since_is_not_the_newest_word_on_what_was_decided(world):
    says(world, ELSEWHERE, BREAK)
    says(world, ELSEWHERE, "How long was the break for cleaning between bookings of a room?", days=9)
    asks(world, QUESTION)
    assert BREAK in block(world)
    assert said_on_this.NEWEST not in block(world) and "spoken of again" not in block(world)


def test_the_same_question_asked_before_takes_no_place(world):
    says(world, ELSEWHERE, BREAK)
    for n in range(8):
        says(world, f"person:ana~c{n}xxxx", QUESTION, days=1 + n)
    asks(world, QUESTION)
    assert BREAK in block(world) and QUESTION not in block(world)


def test_a_note_written_after_the_change_is_never_called_the_newest(world):
    """What is distilled is dated when it was noted: a note of the old rule, written last, is not
    the newest word on it."""
    says(world, ELSEWHERE, BREAK)
    says(world, ELSEWHERE, CHANGE, days=21)
    noted(world, "The break between two bookings of the same room is 10 minutes", where=ELSEWHERE)
    asks(world, QUESTION)
    marked = [ln for ln in block(world).splitlines() if ln.endswith(said_on_this.NEWEST)]
    assert len(marked) == 1 and CHANGE in marked[0]
    assert "the words count first" in block(world).splitlines()[3]


# ── 3. who may read what ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("said_in", "by", "asked_in", "asker", "reaches"), [
    (ELSEWHERE, ANA, HERE, ANA, True),            # their own, in their own
    (HERE, ANA, ELSEWHERE, ANA, True),            # and the other way
    (BRUNOS, BRUNO, HERE, ANA, False),            # somebody else's private line
    (ELSEWHERE, ANA, BRUNOS, BRUNO, False),       # and the other way
    (ELSEWHERE, ANA, ROOM, ANA, False),           # the speaker's own private line, in a room
    (BRUNOS, BRUNO, ROOM, ANA, False),
    (ELSEWHERE, ANA, SHARED, ANA, False),         # nor in a conversation people share
    (ROOM, BRUNO, HERE, ANA, True),               # what the room said is everybody's
    (SHARED, BRUNO, HERE, ANA, True),
    (SHARED, BRUNO, ROOM, ANA, True),
    (ACTION, ANA, HERE, ANA, False),              # a needs-action conversation is read there alone
    (ACTION, ANA, ROOM, ANA, False),
    ("Person:ana", ANA, HERE, ANA, False),        # a spelling no surface mints is nobody's
])
def test_a_line_reaches_only_who_may_read_it(world, said_in, by, asked_in, asker, reaches):
    says(world, said_in, BREAK, who=by)
    asks(world, QUESTION, thread=asked_in, user=asker)
    assert (BREAK in block(world)) is reaches
    if not reaches:
        assert block(world) == "", "not even that something was said"
        assert BREAK not in told(world)


@pytest.mark.parametrize(("said_in", "by", "asked_in", "asker", "reaches"), [
    (ELSEWHERE, ANA, HERE, ANA, True),
    (BRUNOS, BRUNO, HERE, ANA, False),
    (ELSEWHERE, ANA, ROOM, ANA, False),
    (ROOM, BRUNO, HERE, ANA, True),
    (ROOM, BRUNO, ROOM, ANA, True),
    (ACTION, ANA, HERE, ANA, False),
])
def test_an_entry_reaches_only_who_may_read_the_conversation_it_came_from(
        world, said_in, by, asked_in, asker, reaches):
    says(world, said_in, "unrelated words of that day", who=by)     # the conversation is known
    origin = people.PRIVATE if said_in.startswith("person:") else people.ROOM
    noted(world, "The kitchen closes at nine on Fridays", where=said_in, origin=origin, by=by)
    found = notes(world, "When does the kitchen close on Fridays?", thread=asked_in, user=asker)
    assert found == (["The kitchen closes at nine on Fridays"] if reaches else [])


@pytest.mark.parametrize("given", [
    {"conversation": ""},                                             # nobody wrote where
    {"conversation": "feedfacefeedface"},                             # a conversation nobody knows
    {"where": BRUNOS, "conversation": conversation_digest(HERE)},     # whose mark says otherwise
    {"origin": people.ROOM, "conversation": conversation_digest(ELSEWHERE)},
])
def test_an_entry_whose_origin_cannot_be_established_is_left_out(world, given):
    says(world, ELSEWHERE, "unrelated words of that day")
    says(world, BRUNOS, "unrelated words of that day", who=BRUNO)
    noted(world, "The kitchen closes at nine on Fridays", **{"where": ELSEWHERE, **given})
    assert notes(world, "When does the kitchen close on Fridays?") == []


def test_a_fact_the_role_kept_itself_is_known_by_the_seal_it_was_kept_under(world):
    says(world, ELSEWHERE, "unrelated words of that day")
    noted(world, "The kitchen closes at nine on Fridays", where=ELSEWHERE,
          conversation=sealed(ELSEWHERE))
    asks(world, "When does the kitchen close on Fridays?")
    assert "to you alone: The kitchen closes at nine" in block(world)


def test_a_line_said_in_a_group_to_somebody_else_is_not_put_in_front_of_it(world):
    says(world, ROOM, BREAK, who=BRUNO, addressed=False)
    asks(world, QUESTION, thread=ROOM)
    assert block(world) == ""


def test_each_line_says_who_may_be_told_and_names_nobody_from_another_conversation(world):
    says(world, ELSEWHERE, BREAK)
    says(world, ROOM, "The break between bookings was asked for by the cleaning team.", who=BRUNO,
         days=1)
    says(world, ROOM, "A break between two bookings helps the reception too.", who=ANA, days=2)
    asks(world, QUESTION)
    got = block(world)
    assert "they, to you alone: «Between two bookings" in got
    assert "someone, open to all: «The break between bookings was asked" in got
    assert "they, open to all: «A break between two bookings helps" in got, "they said it themselves"
    assert BRUNO not in got
    asks(world, QUESTION, thread=SHARED, ident="m2")
    assert "someone, open to all" in block(world) and "alone" not in block(world)




# ── 4. once ────────────────────────────────────────────────────────────────────────────────────

def test_what_was_handed_is_not_handed_again_to_the_same_session(world):
    says(world, ELSEWHERE, BREAK)
    asks(world, QUESTION, ident="m1")
    asks(world, "And the break between bookings on Fridays?", ident="m2")
    assert BREAK not in told(world)
    says(world, ROOM, "On Fridays the break between bookings is 20 minutes.", who=BRUNO,
         at=datetime.now(UTC))
    asks(world, "So what is the break between bookings on Fridays?", ident="m3")
    assert "is 20 minutes" in block(world) and BREAK not in told(world)


def test_another_session_is_handed_it_again_and_so_is_one_that_never_answered(world):
    says(world, ELSEWHERE, BREAK)
    asks(world, QUESTION, ident="m1", plan={"fails": True})
    asks(world, QUESTION, ident="m2")
    assert BREAK in block(world), "the message that brought it was never answered"
    (world.home / "session.sealed").unlink()      # the harness's transcript is in the pack
    asks(world, "And the break between bookings again?", ident="m3")
    assert BREAK in block(world), "a session that was lost knows nothing of what it was handed"


def test_what_is_among_the_newest_lines_of_this_conversation_is_not_handed_and_what_is_older_is(
        world, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "off")     # no budget: the 24,000 of before
    says(world, HERE, BREAK)
    asks(world, QUESTION, ident="m1")
    assert block(world) == "" and BREAK in told(world), "it opened with it"
    for n in range(8):
        says(world, HERE, f"{n} " + "a long talk about the menu of the canteen. " * 90,
             at=datetime.now(UTC), role="agent")
    asks(world, QUESTION, ident="m2")
    assert BREAK in block(world), "past what a session is handed of its own conversation"


@pytest.mark.parametrize(("budget", "again"), [(None, False), (40_000, True)])
def test_an_old_line_of_this_conversation_is_handed_once_beside_the_record(
        world, monkeypatch, budget, again):
    """More than `PAST` characters back: the record of a session that opens holds it where the
    budget has room, and then the block does not say it again; where it was cut, the block does."""
    if budget:
        page = session.page_of(world.project).stat().st_size
        monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", str(page + budget))
    says(world, HERE, BREAK)
    for n in range(40):
        says(world, HERE, f"Another matter, number {n}: " + "w" * 1_000, days=1 + n / 100)

    asks(world, QUESTION)

    assert told(world).count(BREAK) == 1
    assert (BREAK in block(world)) is again


def test_a_line_cut_from_a_small_record_is_handed_with_the_message(world, monkeypatch):
    """Among the newest `PAST` characters, and still not in front of the session: the budget is
    small and its record was cut before that line."""
    page = session.page_of(world.project).stat().st_size
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", str(page + 16_000))
    says(world, HERE, BREAK)
    for n in range(18):
        says(world, HERE, f"Another matter, number {n}: " + "w" * 1_000, days=1 + n / 100)

    asks(world, QUESTION)

    assert BREAK in block(world) and told(world).count(BREAK) == 1


def test_an_old_line_whose_change_is_in_front_of_the_session_says_so(world):
    says(world, ELSEWHERE, BREAK)
    said = says(world, HERE, CHANGE, days=21)
    asks(world, QUESTION)
    assert CHANGE not in block(world) and CHANGE in told(world)
    assert f"«{BREAK}»{said_on_this.AGAIN.format(day=f'{said:%Y-%m-%d}')}" in block(world)


def test_what_the_session_was_told_of_their_other_conversations_is_not_handed_as_well(world):
    says(world, ELSEWHERE, BREAK, at=datetime.now(UTC) - timedelta(hours=3))
    asks(world, QUESTION, ident="m1")
    assert told(world).count(BREAK) == 1 and block(world) == ""
    asks(world, "And the break between bookings on Fridays?", ident="m2")
    assert BREAK not in told(world)


def test_an_entry_the_memory_blocks_already_tell_is_not_handed_as_well(world):
    says(world, ELSEWHERE, "unrelated words of that day")
    noted(world, "The kitchen closes at nine on Fridays", where=ELSEWHERE, scope=people.PERSON)
    asks(world, "When does the kitchen close on Fridays?")
    assert confidence.PERSON_HEADING in told(world)
    assert told(world).count("kitchen closes at nine") == 1 and block(world) == ""


# ── 5. it costs the block, never the reply ─────────────────────────────────────────────────────

def test_a_record_that_cannot_be_read_is_said_to_the_session_and_the_reply_goes_out(
        world, monkeypatch, caplog):
    says(world, ELSEWHERE, BREAK)

    def broken(*a, **k):
        raise OSError("the store is down")
        yield

    monkeypatch.setattr(transcript, "scan", broken)
    with caplog.at_level(logging.WARNING):
        assert asks(world, QUESTION) == "Noted."
    assert block(world) == said_on_this.UNREAD
    assert "could not be read this time" in block(world)
    assert "do not say that nothing was said" in block(world)


def test_an_index_that_raises_costs_the_block_and_a_line_in_the_log(world, monkeypatch, caplog):
    def broken(*a, **k):
        raise OSError("no such disk")

    monkeypatch.setattr(recall, "refresh", broken)
    with caplog.at_level(logging.WARNING):
        assert asks(world, QUESTION) == "Noted."
    assert block(world) == said_on_this.UNREAD
    assert "BEEVERFORGE_ROLE_SAID_BEFORE_UNREAD" in caplog.text and QUESTION not in caplog.text


def test_a_part_that_cannot_be_read_does_not_cost_what_was_found(world, monkeypatch):
    says(world, ELSEWHERE, BREAK)

    def broken(self):
        raise OSError("no such disk")

    monkeypatch.setattr(Index, "open", broken)
    assert asks(world, QUESTION) == "Noted."
    assert BREAK in block(world) and block(world).endswith(said_on_this.PARTLY)


def test_an_index_that_does_not_answer_is_waited_for_once_and_only_up_to_the_bound(
        world, monkeypatch, caplog):
    says(world, ELSEWHERE, BREAK)
    asks(world, "hello there everybody", ident="m0")
    opened, hangs = threading.Event(), recall.refresh

    def slow(*a, **k):
        opened.wait(30)
        return hangs(*a, **k)

    monkeypatch.setattr(recall, "refresh", slow)
    monkeypatch.setattr(said_on_this, "BOUND", 0.3)
    try:
        began = time.monotonic()
        with caplog.at_level(logging.WARNING):
            assert asks(world, QUESTION, ident="m1") == "Noted."
        assert time.monotonic() - began < 15, "it is the bound that ended the wait"
        assert block(world) == said_on_this.UNREAD
        assert "BEEVERFORGE_ROLE_SAID_BEFORE_LATE" in caplog.text
        late = said_on_this._late["acme"]
        monkeypatch.setattr(said_on_this, "BOUND", 25)
        began = time.monotonic()
        asks(world, QUESTION, ident="m2")
        assert time.monotonic() - began < 15, "the next message does not wait for it again"
        assert block(world) == said_on_this.UNREAD
    finally:
        opened.set()
    late.join(20)
    asks(world, QUESTION, ident="m3")
    assert BREAK in block(world), "once it has ended, the next message is looked for again"


def test_the_news_the_platform_tells_is_not_looked_for(world):
    """Nobody wrote: there is no message for anything to bear on."""
    memory = recollection.of_the_turn(world.project, thread=HERE, user="", message="a delivery",
                                      module=world.module)
    assert not hasattr(memory, "bearing")
