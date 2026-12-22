"""Needs action is a CONVERSATION, not a form (#1033; ADR-0048 as amended).

Each block, or expected block, that the Tech Lead raised and the PO could not settle from the record
is a chat session of kind `action`. It is opened when the question goes to the person, listed under
`needs_action[]` of `product_sessions`, answered in the conversation like any other with ONE
confirmation for the Tech Lead, and settled by an answer on the card as by one in the conversation.

  1. opening: bound to the question, seeded with the exchange, the card's comment still posted;
  2. the key is stable per question — a follow-up on the same card or requirement REOPENS it;
  3. the four kinds of block (a decision, a yes or no, a missing document, a card not ready) and
     the three groups (now, soon, gate) — and the row a page draws from them;
  4. who reads it: the person asked and the product's admins, and for anybody else it is not there;
  5. answering in the conversation: the PO holds the answer and stages one confirmation; on yes it
     does what the sweep does for an answer on the card, and the session is settled;
  6. answering on the card settles the session, saying where; a gate question (a card still in
     Backlog) records the answer and moves nothing.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts import JobState
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.memory import transcript
from beeverforge.product import action_sessions as sessions
from beeverforge.product import shared
from beeverforge.product.key import product_key
from tests.test_the_tech_lead_asks_the_po_first import (
    B8,
    QUESTION,
    _Role,
    _ticket,
    _World,
)

ANA, CARLA, BOSS = "person:ana", "person:carla", "boss"


def _project(**over):
    base = dict(name="acme", repo_path="/t", language="en", people={"mara": ANA},
                tracker=ProviderRef(kind="github", repo="a/b"),
                forge=ProviderRef(kind="github", repo="a/b"),
                product=ProductConfig(docs_repo="acme/docs", agent_name="Clara", admins=[BOSS]))
    base.update(over)
    return Project(**base)


@pytest.fixture
def world(tmp_path, monkeypatch, a_remote_that_never_answers):
    """The Tech Lead's asks on a real SQLite store, a real registry of conversations, the project's
    people (`mara` on the tracker is `person:ana` in the product area) and a fake product role
    that finds nothing in the record. The project's documentation repository is never stood up:
    after a write, the requirements publication reads it (`a_remote_that_never_answers`)."""
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)
    monkeypatch.setattr(sessions, "ask_the_model", _echo_model)
    w = _World(monkeypatch, role=_Role("The record does not say."))
    w.project = _project()
    w.project.__dict__["tracker"] = w.project.tracker
    monkeypatch.setattr(catalog, "_product_module",
                        lambda name, **_k: (object(), w.project, None))
    return w


def _echo_model(project, module, prompt):
    """The model that composes the answer, standing in: the person has settled the point and the
    answer is their own latest words, in both languages."""
    import json
    import re

    said = re.search(r"^Latest message: (.*)$", prompt, re.MULTILINE).group(1)
    return json.dumps({"settled": True, "record": said, "person": said})


def _ask(w, question=QUESTION, *, role=None, group="", park=True):
    """`asks.ask_first` as the world asks it, with the group and the park the Tech Lead's own
    callers choose."""
    from beeverforge.knowledge import ask
    from beeverforge.runtime.temporal import asks

    return asks.ask_first(w.project, w.tracker, w.tracker.ticket, [question], trigger=ask.MATERIAL,
                          lang="en", repo="acme/app", role_factory=role or w.role,
                          now=lambda: next(w.tick), poster="beeverforge-bot", group=group,
                          park=park)


def _items(w):
    return [i for i in shared.listed(product_key(w.project)) if i.kind == "action"]


def _lines(w, thread):
    rows, _ = transcript.rows(w.project, limit=100)
    return sorted((r for r in rows if r.get("ticket") == thread), key=lambda r: r["ts"])


# ── 1. opening ─────────────────────────────────────────────────────────────────────────────────

def test_a_question_to_the_person_opens_a_conversation_bound_to_it_and_the_card_still_says_it(world):
    result = _ask(world)
    assert result.outcome == "asked"
    [item] = _items(world)
    assert item.kind == "action" and item.key.startswith("room:")
    assert item.about["card"] == "41" and item.about["requirement"] == "12"
    assert item.about["requester"] == "mara" and QUESTION in item.about["question"]
    assert world.tracker.said and QUESTION in world.tracker.said[0][1], \
        "the card's comment is not replaced: the two paths coexist"


def test_the_conversation_is_seeded_with_the_exchange_as_transcript_lines(world):
    _ask(world)
    [item] = _items(world)
    lines = _lines(world, item.key)
    assert [r["role"] for r in lines] == ["techlead", "agent", "agent"]
    assert QUESTION in lines[0]["extra"]["text"]
    assert "record" in lines[1]["extra"]["text"].lower()
    assert "your own words" in lines[2]["extra"]["text"]


def test_what_the_po_found_in_the_record_is_said_in_the_second_line(world):
    world.role = _Role(f'CONTRADICTION: "{B8}" against "Late fee: 2% after 30 days of delay"')
    _ask(world, role=world.role)
    [item] = _items(world)
    assert "B8.1 pays on day 1" in _lines(world, item.key)[1]["extra"]["text"]


def test_a_question_nobody_can_be_asked_opens_no_conversation(world):
    world.ticket = _ticket(author="", requester="", requester_forge="")
    world.tracker.ticket = world.ticket
    result = _ask(world)
    assert result.outcome == "nobody" and _items(world) == []


# ── 2. the key is stable per question ──────────────────────────────────────────────────────────

def test_the_same_question_raised_twice_is_one_conversation(world):
    _ask(world)
    _ask(world)
    assert len(_items(world)) == 1


def test_a_follow_up_on_the_same_card_reopens_the_same_session(world):
    _ask(world)
    [first] = _items(world)
    sessions._settle(world.project, first, where="conversation", by=ANA, answer="monthly")
    assert shared.get(product_key(world.project), first.key).about["settled_at"]

    _ask(world, "And what about leap years?")

    [again] = _items(world)
    assert again.key == first.key, "a second conversation was opened about one card"
    assert not again.about.get("settled_at"), "the follow-up did not reopen it"
    assert "leap years" in again.about["question"]
    lines = _lines(world, first.key)
    assert len(lines) == 6 and "new question" in lines[3]["extra"]["text"]


def test_another_card_of_the_same_requirement_has_a_conversation_of_its_own(world):
    """Review of #1060, F1: the requirement fallback of `find` reopened card #41's conversation for
    card #42, replaced its card, question and requester, and the first card's loop was never
    answered from the conversation."""
    world.project = _project(people={"mara": ANA, "joe": CARLA})
    _ask(world)
    world.ticket = _ticket(id="#42", title="Pay the other scenarios", author="joe")
    world.tracker.ticket = world.ticket
    _ask(world, "Which table pays the late fee?")

    first, second = sorted(_items(world), key=lambda i: i.about["card"])

    assert first.key != second.key, "one conversation was opened for two cards"
    assert (first.about["card"], first.about["requester"]) == ("41", "mara")
    assert (second.about["card"], second.about["requester"]) == ("42", "joe")
    assert QUESTION in first.about["question"] and "late fee" in second.about["question"]


async def test_each_requester_reads_only_the_conversation_of_their_own_card(world):
    world.project = _project(people={"mara": ANA, "joe": CARLA})
    _ask(world)
    world.ticket = _ticket(id="#42", title="Pay the other scenarios", author="joe")
    world.tracker.ticket = world.ticket
    _ask(world, "Which table pays the late fee?")
    by_card = {i.about["card"]: i for i in _items(world)}

    assert not (await _as(CARLA, "product_thread", thread=by_card["41"].key)).ok
    assert (await _as(CARLA, "product_thread", thread=by_card["42"].key)).ok
    assert (await _as(ANA, "product_thread", thread=by_card["41"].key)).ok
    assert not (await _as(ANA, "product_thread", thread=by_card["42"].key)).ok


def test_a_follow_up_about_a_requirement_with_no_card_still_finds_its_conversation():
    item = shared.Shared(key="room:r1", kind="action", name="REQ 12", created_by="techlead", created_at="",
                         about={"card": "", "requirement": "12"})
    import beeverforge.product.action_sessions as mod

    original = mod.shared.listed
    mod.shared.listed = lambda product: [item]
    try:
        assert sessions.find("acme", requirement="12") is item
        assert sessions.find("acme", card="41", requirement="12") is None
    finally:
        mod.shared.listed = original


# ── 3. the four kinds of block, the three groups ───────────────────────────────────────────────

@pytest.mark.parametrize("question, group, trigger, kind", [
    ("Which currency does the fee use?", "now", "unclear", "decision"),
    ("Is the fee charged once per invoice?", "now", "unclear", "yes-no"),
    ("What does table B8 of the decision package say?", "now", "material", "document"),
    ("How can we check that the report is kept?", "gate", "material", "not-ready"),
])
def test_the_four_kinds_of_block(question, group, trigger, kind):
    assert sessions.kind_of(question, group=group, trigger=trigger) == kind


@pytest.mark.parametrize("group, sentence", [
    ("now", "#41 is stopped"), ("soon", "#41 is queued and I expect it to stop"),
    ("gate", "#41 cannot go into To do")])
def test_the_three_groups_say_what_they_block(world, group, sentence):
    sessions.open_session(world.project, ticket=world.ticket, to_person=[QUESTION],
                          group=group, requester="mara", language="en")
    [row] = [sessions.row_of(i) for i in _items(world)]
    assert row["group"] == group and sentence in row["blocks"]
    assert row["card"] == "41" and row["requirement"] in (12, "12")


# ── 4. the list, and who reads it ──────────────────────────────────────────────────────────────

async def _as(who: str, row: str, **params):
    by = Actor(id=who, via="panel", conversation=who, scopes=frozenset({"product"}))
    return await actions.perform(row, by=by, project="acme", **params)


async def test_the_list_carries_each_row_the_page_needs(world):
    _ask(world)
    out = await _as(ANA, "product_sessions")
    [row] = out.data["needs_action"]
    assert set(row) >= {"thread", "title", "blocks", "group", "requirement", "card", "since",
                        "settled", "last", "kind", "raised_by", "looked_in_the_record"}
    assert row["group"] == "now" and row["settled"] is False and row["card"] == "41"
    assert "is stopped" in row["blocks"] and "your own words" in row["last"]
    assert out.data["needs_action_count"] == 1
    assert [s["kind"] for s in out.data["shared"]] == ["action"], "also in the conversation list"


async def test_the_product_admins_read_it_and_a_stranger_does_not_know_it_exists(world):
    _ask(world)
    [item] = _items(world)
    assert (await _as(BOSS, "product_sessions")).data["needs_action_count"] == 1
    carla = await _as(CARLA, "product_sessions")
    assert carla.data["needs_action"] == [] and carla.data["shared"] == []
    opened = await _as(CARLA, "product_thread", thread=item.key)
    assert not opened.ok and opened.code == actions.NOT_FOUND
    mine = await _as(ANA, "product_thread", thread=item.key)
    assert mine.ok


async def test_a_settled_one_leaves_the_count_and_stays_listed(world):
    _ask(world)
    [item] = _items(world)
    sessions._settle(world.project, item, where="card", by="mara", answer="monthly")
    out = await _as(ANA, "product_sessions")
    assert out.data["needs_action_count"] == 0
    assert out.data["needs_action"][0]["settled"] is True
    assert out.data["needs_action"][0]["settled_where"] == "card"


# ── 5. answering in the conversation ───────────────────────────────────────────────────────────

class _Module:
    """The product module as the confirmation and the sweep reach it: the decision it records, the
    tracker it hands, and the one write the confirmation performs."""

    calls: list = []

    def __init__(self, project, *, via="api", tracker=None, filed=None):
        self.project, self.tracker, self.filed = project, tracker, filed or []

    def record_answer(self, **kw):
        type(self).calls.append(kw)
        return SimpleNamespace(ok=True, existed=False, detail="")

    def _tracker(self):
        return self.tracker

    def context(self, refresh=False):
        """The corpus as it reads after the answer: the requirement's document leaves nothing
        open, so the answer settles its gate conversation."""
        left_nothing_open = SimpleNamespace(body="")
        return SimpleNamespace(corpus=SimpleNamespace(by_number=lambda n: left_nothing_open))

    def answer_the_tech_lead(self, entry, *, by):
        return sessions.give_answer(self.project, self, entry, by=by)


@pytest.fixture
def module(world, monkeypatch):
    import beeverforge.product.module as product

    _Module.calls = []
    monkeypatch.setattr(product, "ProductModule", _Module)
    return _Module(world.project, tracker=world.tracker)


def _exchange(world, text, *, thread, attachments=()):
    from beeverforge.product.staging import key_for

    return SimpleNamespace(
        project=world.project, thread=thread, text=text, user=ANA, lang="en", seen=1, source="",
        channel="", key=key_for(thread, ANA), message=SimpleNamespace(attachments=attachments))


def _stage(world, text, thread, **kw):
    from beeverforge.product import engine

    ex = _exchange(world, text, thread=thread, **kw)
    return ex, engine._offer_the_answer(ex, SimpleNamespace(text="Thanks, that is clear."))


def test_the_po_holds_the_answer_and_stages_one_confirmation_for_the_tech_lead(world):
    from beeverforge.product import staging

    _ask(world)
    [item] = _items(world)
    ex, offered = _stage(world, "B8.1 pays on day 1; the others on day 30.", item.key)
    entry = staging.pending_for(ex.key, project=world.project)
    assert entry["kind"] == "tl_answer" and entry["card"] == "41" and entry["thread"] == item.key
    assert "pass to the Tech Lead about #41" in offered.text and "B8.1 pays on day 1" in offered.text
    assert offered.options is not None, "one confirmation, with its buttons"


def test_a_question_to_the_po_is_a_conversation_and_stages_nothing(world):
    _ask(world)
    [item] = _items(world)
    _ex, offered = _stage(world, "What do you mean by table B8?", item.key)
    assert offered is None


def test_a_conversation_that_is_not_a_needs_action_one_stages_nothing(world):
    _ex, offered = _stage(world, "B8.1 pays on day 1.", "acme")
    assert offered is None


def test_on_yes_the_answer_does_what_the_sweep_does_and_the_session_is_settled(world, module):
    from beeverforge.product import confirm, staging

    _ask(world)
    [item] = _items(world)
    ex, _ = _stage(world, "B8.1 pays on day 1; the others on day 30.", item.key)
    entry = staging.pending_for(ex.key, project=world.project)

    said = confirm.confirm(world.project, key=ex.key, entry=entry, module=module, user=ANA,
                           lang="en")

    [call] = _Module.calls
    assert call["requirement"] == 12 and call["said_by"] == ANA, \
        "recorded as a decision on the requirement"
    assert "B8.1 pays on day 1; the others on day 30." in world.tracker.bodies[-1]
    assert world.tracker.moves[-1] == ("41", JobState.TODO), "the card is back in the queue"
    about = shared.get(product_key(world.project), item.key).about
    assert about["settled_at"] and about["settled_where"] == "conversation"
    assert "wrote your answer on #41" in _lines(world, item.key)[-1]["extra"]["text"]
    assert _lines(world, item.key)[-1]["role"] == "techlead"
    assert "gave it to the Tech Lead" in said


def test_the_confirmation_is_the_persons_own_and_nobody_elses(world, module):
    from beeverforge.product import confirm, staging

    _ask(world)
    [item] = _items(world)
    ex, _ = _stage(world, "B8.1 pays on day 1.", item.key)
    entry = staging.pending_for(ex.key, project=world.project)
    refused = confirm.confirm(world.project, key=ex.key, entry=entry, module=module,
                              user=CARLA, lang="en")
    assert not _Module.calls and "gave it" not in refused
    assert staging.pending_for(ex.key, project=world.project) is not None, "it stays staged"


def test_a_document_attached_in_the_conversation_is_filed_and_cited(world, module, monkeypatch):
    from beeverforge.product import attachments as files
    from beeverforge.product import confirm, from_chat, staging

    _ask(world)
    [item] = _items(world)
    kept = SimpleNamespace(id="a" * 64, name="b8-table.pdf")
    monkeypatch.setattr(files, "find", lambda key, conversation, ident: kept)
    monkeypatch.setattr(files, "data_of", lambda key, found: b"%PDF")
    monkeypatch.setattr(from_chat, "file_attachment", lambda *a, **k: SimpleNamespace(
        ok=True, path="from-chat/2026-12-09-b8-table.pdf", why=""))
    ex, _ = _stage(world, "The table settles it.", item.key,
                   attachments=({"id": "a" * 64, "name": "b8-table.pdf"},))
    entry = staging.pending_for(ex.key, project=world.project)
    assert entry["attachments"] == [{"id": "a" * 64, "name": "b8-table.pdf"}]

    confirm.confirm(world.project, key=ex.key, entry=entry, module=module, user=ANA, lang="en")

    assert "from-chat/2026-12-09-b8-table.pdf" in _Module.calls[0]["answer"]
    assert "from-chat/2026-12-09-b8-table.pdf" in world.tracker.bodies[-1]


def test_an_answer_the_card_refused_does_not_settle_the_question(world, module, monkeypatch):
    from beeverforge.product import confirm, staging

    _ask(world)
    [item] = _items(world)
    ex, _ = _stage(world, "Monthly.", item.key)
    entry = staging.pending_for(ex.key, project=world.project)
    monkeypatch.setattr("beeverforge.lifecycle.transition",
                        lambda *a, **k: SimpleNamespace(refused="the card is gone", outcome=str,
                                                        recorded=False))
    said = confirm.confirm(world.project, key=ex.key, entry=entry, module=module, user=ANA,
                           lang="en")
    assert "the card is gone" in said
    assert not shared.get(product_key(world.project), item.key).about.get("settled_at")


# ── 6. answering on the card, and the gate ─────────────────────────────────────────────────────

def test_an_answer_given_on_the_card_settles_the_conversation_and_says_where(world):
    _ask(world)
    [item] = _items(world)
    settled = sessions.settle_card(world.project, "41", by="mara", answer="Monthly.",
                                   language="en")
    assert settled == [item.key]
    about = shared.get(product_key(world.project), item.key).about
    assert about["settled_where"] == "card" and about["answer"] == "Monthly."
    last = _lines(world, item.key)[-1]
    assert last["role"] == "techlead" and "answered this on #41" in last["extra"]["text"]
    assert sessions.settle_card(world.project, "41", by="mara", answer="x") == [], \
        "a settled conversation is settled once"


def test_the_sweep_settles_the_conversation_when_it_reads_the_answer_on_the_card(monkeypatch):
    from beeverforge.adapters.tracker.base import TicketComment
    from tests.test_the_tech_lead_asks_the_po_first import _sweep, _sweep_loop

    settled: list = []
    monkeypatch.setattr(sessions, "settle_card", lambda project, card, **kw: settled.append(
        (card, kw["by"], kw["answer"])) or [])
    answer = TicketComment(author="mara", body="Monthly.", created_at="2026-12-09T11:00:00+00:00")
    s = _sweep(monkeypatch, [_sweep_loop()], [answer])

    assert s.run().startswith("answered:1")
    assert settled == [("41", "mara", "Monthly.")]


def test_a_question_about_a_card_in_the_backlog_is_a_gate_and_parks_nothing(world):
    result = _ask(world, park=False, group="gate")
    assert result.outcome == "asked"
    [item] = _items(world)
    assert item.about["group"] == "gate" and item.about["kind"] == "not-ready"
    assert world.tracker.moves == [] and world.waiting() == [], \
        "no park and no question waiting on the card"
    assert world.tracker.said, "the card still says it"


def test_the_comment_on_a_gate_card_points_to_the_conversation_and_does_not_promise_the_queue(world):
    """Review F2: the gate question's comment said the answer would put the card back in the queue
    and that nothing was being built, and nothing reads a reply on the card for a gate session."""
    _ask(world, park=False, group="gate")

    said = world.tracker.said[0][1]

    assert "Needs Business Review" in said, said
    assert "back in the queue" not in said and "nothing is being built" not in said, said


def test_two_queue_requests_for_one_gate_question_comment_once(world):
    _ask(world, park=False, group="gate")
    _ask(world, park=False, group="gate")

    assert len(world.tracker.said) == 1, "the same question was posted on the card twice"
    assert len(_items(world)) == 1


def test_a_gate_question_the_record_settles_requeues_nothing(world):
    """The step 18 review's F4: `_requeued` parks the card and answers it back to TO-DO, which a
    card in the backlog must never get from an answer."""
    from tests.test_the_tech_lead_asks_the_po_first import _answer_from_the_record

    world.role = _Role(_answer_from_the_record())

    result = _ask(world, park=False, group="gate", role=world.role)

    assert result.outcome == "answered"
    assert world.tracker.moves == [], "the card was moved by an answer of the record"
    assert B8 in world.tracker.bodies[0], "what the record settled is written on the card"


def test_the_answer_to_a_gate_question_is_recorded_and_moves_nothing(world, module):
    from beeverforge.product import confirm, staging

    _ask(world, park=False, group="gate")
    [item] = _items(world)
    ex, _ = _stage(world, "Check it by reading the history page.", item.key)
    entry = staging.pending_for(ex.key, project=world.project)
    said = confirm.confirm(world.project, key=ex.key, entry=entry, module=module, user=ANA,
                           lang="en")
    assert _Module.calls and "history page" in world.tracker.bodies[-1]
    assert world.tracker.moves == [], "only the Tech Lead's own check queues a card"
    assert "Ask me to queue it again" in _lines(world, item.key)[-1]["extra"]["text"]
    assert "gave it" in said


# ── who the page says can read it, and who the socket lets in ──────────────────────────────────

def test_the_header_of_a_needs_action_conversation_says_who_can_read_it(world):
    _ask(world)
    [item] = _items(world)

    said = shared.audience(world.project, item.key)

    assert said["kind"] == "action" and said["audience"] == "requester"
    assert "Only the person asked and the product's admins" in said["readers"], said
    assert "Everybody" not in said["readers"]


def test_the_socket_hands_the_conversation_to_the_person_asked_and_the_admins_alone(world):
    from beeverforge.api.product_chat import conversation_for

    _ask(world)
    [item] = _items(world)

    def person(who):
        return Actor(id=who, via="panel", conversation=who, scopes=frozenset({"product"}))

    assert conversation_for(person(ANA), world.project, {"thread": item.key}) == (item.key, "")
    assert conversation_for(person(BOSS), world.project, {"thread": item.key}) == (item.key, "")
    key, why = conversation_for(person(CARLA), world.project, {"thread": item.key})
    assert key == "" and "no such conversation" in why, "a stranger is told it is not there"


# ── its lines stay in it: no recall, search, distillate or agenda of the room reads them ──────────

def _recall(world, tmp_path, *, own, overheard=False):
    from beeverforge.memory import recall

    return recall.recall(world.project.name, QUESTION, index_dir=tmp_path / "idx", own=own,
                         partition=transcript.partition(world.project), overheard=overheard)


def test_the_lines_of_a_needs_action_conversation_are_not_recalled_into_the_room(world, tmp_path):
    """The second review of #1060: the earlier test read the raw index of ANOTHER partition, so it
    could not fail. This one recalls, as a stranger and as the room, from the partition the lines
    were written to — and a room line about the same thing proves the read reached them."""
    _ask(world)
    [item] = _items(world)
    transcript.record(world.project, thread="acme", role="person", actor=CARLA,
                      text=f"In the room: {QUESTION}")

    for own, overheard in ((CARLA, False), ("acme", False), ("", True)):
        hits = _recall(world, tmp_path, own=own, overheard=overheard)
        assert any(h.said.where == "acme" for h in hits), "the read never reached the partition"
        assert not [h for h in hits if h.said.where == item.key], (
            f"a needs-action conversation's line was recalled for {own or 'the explicit recall'}")


def test_a_needs_action_conversations_lines_are_not_in_the_products_search(world, tmp_path):
    from beeverforge.memory.recall import CONVERSATION, Said
    from beeverforge.product.index.items import conversation_digest
    from beeverforge.product.index.store import Index
    from beeverforge.product.index.sync import sync

    _ask(world)
    [item] = _items(world)
    said = [Said(id=f"t:{n}", ts=f"2026-12-09T10:00:0{n}+00:00", store=CONVERSATION, where=where,
                 role="person", actor="", text=QUESTION)
            for n, where in enumerate((item.key, "acme"))]
    index = Index("p", path=tmp_path / "index.db")

    sync(index, said=said)

    with index.open() as con:
        found = {row[0] for row in con.execute("SELECT conversation FROM items WHERE kind = 'turn'")}
    assert found == {conversation_digest("acme")}, \
        "a needs-action conversation's line is in the product's search, which everybody reads"


def test_a_needs_action_conversation_is_never_distilled_into_the_record(world):
    from datetime import UTC, datetime, timedelta

    from beeverforge.memory.recall import CONVERSATION, Said
    from beeverforge.product import distil

    _ask(world)
    [item] = _items(world)
    then = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)
    lines = [Said(id=f"t:{n}", ts=(then + timedelta(minutes=n)).isoformat(), store=CONVERSATION,
                  where=where, role="agent" if n % 2 else "person", actor="", text=f"line {n}")
             for where in (item.key, "acme") for n in range(6)]

    spans = distil.spans(world.project, lines, distilled={}, now=then + timedelta(days=1))

    assert [s.conversation for s in spans] == ["acme"], \
        "a conversation only the person asked and the admins read was distilled for everybody"


def test_what_a_needs_action_conversation_owes_is_not_on_the_rooms_agenda(world):
    from beeverforge.memory.ledger import DELIVERY, open_loop
    from beeverforge.product import agenda

    _ask(world)
    [item] = _items(world)
    loop = open_loop(DELIVERY, "#41", owner="product", about="d1",
                     ts="2026-12-09T10:00:00+00:00", context={"conversation": item.key})

    where = agenda.audience(loop, room="acme")

    assert where.room is False, "the room's agenda shows what a needs-action conversation owes"


def test_a_chat_key_is_never_spelled_as_a_needs_action_one(world):
    product = product_key(world.project)
    assert shared.is_action_key(shared.action_key(product, "card:41"))
    for _ in range(60):
        made = shared.create(product, name="Chat", by="ana")
        assert not shared.is_action_key(made.key), made.key


# ── only the person asked gives the Tech Lead the answer (second review of #1060) ──────────────

def test_an_admin_talking_in_the_conversation_stages_no_answer_for_the_tech_lead(world):
    from beeverforge.product import engine, staging

    _ask(world)
    [item] = _items(world)
    ex = _exchange(world, "B8.1 pays on day 1.", thread=item.key)
    ex.user = BOSS
    ex.key = staging.key_for(item.key, BOSS)

    offered = engine._offer_the_answer(ex, SimpleNamespace(text="Noted."))

    assert offered is None, "an admin's words were staged as the answer of the person asked"
    assert staging.pending_for(ex.key, project=world.project) is None


def test_an_admin_cannot_confirm_an_answer_for_the_tech_lead(world, module):
    from beeverforge.product import confirm, staging

    _ask(world)
    [item] = _items(world)
    key = staging.key_for(item.key, BOSS)
    staging.remember(key, {"kind": "tl_answer", "thread": item.key, "card": "41",
                           "text": "B8.1 pays on day 1.", "attachments": []},
                     project=world.project, person=BOSS)
    entry = staging.pending_for(key, project=world.project)

    said = confirm.confirm(world.project, key=key, entry=entry, module=module, user=BOSS,
                           lang="en")

    assert not _Module.calls and "gave it" not in said, said
    assert "Only the person" in said, said
    assert not shared.get(product_key(world.project), item.key).about.get("settled_at")


# ── the conversation reads in the order it was said ────────────────────────────────────────────

def test_a_line_written_in_the_same_breath_as_the_seed_still_comes_after_it(world, monkeypatch):
    """The CI of #1061: the seed's second and third lines were stamped 1 and 2 ms AHEAD, so the
    Tech Lead's line about an answer on the card, written within 2 ms, sorted before them."""
    from datetime import UTC, datetime

    frozen = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)
    monkeypatch.setattr(sessions, "_now", lambda: frozen)
    _ask(world)
    [item] = _items(world)

    sessions.settle_card(world.project, "41", by="mara", answer="Monthly.", language="en")

    lines = _lines(world, item.key)
    assert [r["role"] for r in lines] == ["techlead", "agent", "agent", "techlead"]
    assert "answered this on #41" in lines[-1]["extra"]["text"]


def test_a_question_reopened_in_the_same_breath_as_its_answer_reads_after_it(world, monkeypatch):
    """The same rule whatever offset a line is written at: the card is answered, and the follow-up
    reopens the conversation within the same millisecond — its seed is read after the answer's
    line, never above it."""
    from datetime import UTC, datetime

    frozen = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)
    monkeypatch.setattr(sessions, "_now", lambda: frozen)
    _ask(world)
    [item] = _items(world)
    sessions.settle_card(world.project, "41", by="mara", answer="Monthly.", language="en")

    _ask(world, "And what about leap years?")

    roles = [r["role"] for r in _lines(world, item.key)]
    assert roles == ["techlead", "agent", "agent", "techlead", "techlead", "agent", "agent"], roles
    assert "answered this on #41" in _lines(world, item.key)[3]["extra"]["text"]
