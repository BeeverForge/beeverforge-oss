"""The panel is built on the core's public API alone, and what it draws it must be able to read
(flow v2 lot 5, the gaps the product area found).

  1. the `subscribed` frame keeps its own `kind`: the audience (`room`, `shared`, `private`, who
     reads, who shared it) is nested under `audience`, never spread over the frame;
  2. the structured proposal travels on the socket: on the `reply`, and on the `staged` and
     `history` entries of a proposal still waiting, so a reload redraws the card;
  3. `product_requirement` reads one requirement's body — why, criteria with whether each is met,
     out of scope, decisions, questions, affects, its cards, the documents that cite it;
  4. `filed.cards` of the requirements list names each card's title;
  5. `product_conversation_context` says what a conversation touched, derived from its own
     records, and only to the person who may read it.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef

ANA, CARLA, BOSS = "person:ana", "person:carla", "boss"


def _project():
    return Project(name="acme", repo_path="/t", language="en",
                   tracker=ProviderRef(kind="github", repo="a/b"),
                   forge=ProviderRef(kind="github", repo="a/b"),
                   product=ProductConfig(docs_repo="acme/docs", admins=[BOSS]))


# ── 1. the subscribed frame keeps its kind ─────────────────────────────────────────────────────

class _Ws:
    """A socket that asks to subscribe once and then listens."""

    def __init__(self, asked: dict) -> None:
        self.asks = [asked]
        self.sent: list[dict] = []

    async def receive_json(self):
        if self.asks:
            return self.asks.pop(0)
        await asyncio.Event().wait()

    async def send_json(self, frame):
        self.sent.append(frame)

    async def close(self, code=1000, reason=""):
        return None


class _Watch:
    def seconds_left(self):
        return 3600

    def due(self):
        return False


async def _the_subscribed_frame(monkeypatch, asked: dict, *, shared_item=None) -> dict:
    from beeverforge.api import product_chat
    from beeverforge.product import shared
    from beeverforge.registry import ProjectRegistry

    project = _project()
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(shared, "get", lambda product, key: shared_item)
    monkeypatch.setattr(product_chat, "_history", lambda *a, **k: ([], ""))
    monkeypatch.setattr(product_chat, "staged_for", lambda *a, **k: None)
    ws = _Ws({"kind": "subscribe", "project": "acme", **asked})
    actor = Actor(id="ana", via="panel", conversation=ANA, scopes=frozenset({"product"}))
    task = asyncio.create_task(product_chat.serve(ws, actor=actor, watch=_Watch(),
                                                  close_code=lambda why: 1000))
    try:
        for _ in range(200):
            if any(f.get("kind") == "history" for f in ws.sent):
                break
            await asyncio.sleep(0.01)
    finally:
        task.cancel()
    return next(f for f in ws.sent if f.get("kind") in ("subscribed",) or "audience" in f)


async def test_a_shared_conversations_subscribed_frame_keeps_its_kind(monkeypatch):
    from beeverforge.product import shared

    item = shared.Shared(key="room:abc12345", name="Late fees", created_by="ana",
                         created_at="2026-12-01T10:00:00+00:00")
    frame = await _the_subscribed_frame(monkeypatch, {"thread": "room:abc12345"},
                                        shared_item=item)
    assert frame["kind"] == "subscribed", "the audience's kind overwrote the frame's own"
    assert frame["audience"]["kind"] == "shared"
    assert frame["audience"]["audience"] == "project" and frame["audience"]["name"] == "Late fees"
    assert frame["audience"]["readers"]
    assert frame["room"] is False and frame["private"] is False


async def test_a_private_conversations_subscribed_frame_keeps_its_kind(monkeypatch):
    frame = await _the_subscribed_frame(monkeypatch, {"room": False})
    assert frame["kind"] == "subscribed"
    assert frame["private"] is True
    assert frame["audience"]["kind"] == "private" and frame["audience"]["audience"] == "owner"


def test_the_rooms_subscribed_frame_nests_its_audience_too():
    from beeverforge.product import shared

    said = shared.audience(_project(), "acme")
    assert said["kind"] == "room"
    from beeverforge.api.events import SubscribedData

    data = SubscribedData(project="acme", private=False, room=True, session="", audience=said)
    assert data.audience.kind == "room"


# ── 2. the proposal travels on the socket ──────────────────────────────────────────────────────

def _proposal(**more):
    from beeverforge.product.engine import Proposal

    return Proposal(title="Late fees", criteria=["a fee is charged after 5 days",
                                                  "the fee is shown on the invoice"],
                    questions=["Which currency?"], record_language="en",
                    summary=["Charge a fee after 5 days"], **more)


def test_a_reply_carries_the_whole_proposal_beside_its_options():
    from beeverforge.api.product_chat import frames_of
    from beeverforge.product.engine import Confirmation, Reply

    reply = Reply(text="Record this?", in_reply_to="m1",
                  options=Confirmation(token="t", approve="Yes", reject="No", typed="Or type yes"),
                  proposal=_proposal())
    sub = SimpleNamespace(person="ana")
    frame = frames_of({"seq": 4, "type": "answer", "final": True,
                       "replies": [reply.model_dump(mode="json")]}, sub)[0]
    got = frame["proposal"]
    assert got["title"] == "Late fees" and len(got["criteria"]) == 2
    assert got["questions"] == ["Which currency?"] and got["summary"]
    assert got["record_language"] == "en"
    assert got["relations"] == {"supersedes": [], "affects": []}


def test_a_reply_without_a_proposal_says_null():
    from beeverforge.api.product_chat import frames_of

    frame = frames_of({"seq": 4, "type": "answer", "final": True,
                       "replies": [{"text": "hello", "kind": "answer"}]},
                      SimpleNamespace(person="ana"))[0]
    assert frame["proposal"] is None


def test_the_relations_of_a_draft_are_what_it_supersedes_and_affects():
    from beeverforge.product.engine import proposal_of
    from beeverforge.product.role import ProductAnswer, RequirementDraft

    draft = RequirementDraft(title="Late fees", must_be_true=["x"], supersedes=[3],
                             affects=["billing"])
    entry = {"kind": "draft", "answer": ProductAnswer(ok=True, text="t", draft=draft)}
    got = proposal_of(entry, _project())
    assert got.supersedes == [3] and got.affects == ["billing"]


@pytest.fixture
def staged(monkeypatch):
    """A requirement draft staged for ana in the room, through the real store."""
    from beeverforge.memory import messages  # noqa: F401
    from beeverforge.product import staging
    from beeverforge.product.role import ProductAnswer, RequirementDraft
    from tests.test_the_panel_is_a_channel import _Sink
    from tests.the_sink_door import SINK_DOOR

    store = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: store)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: store.of_kind(project, kind,
                                                                             limit))
    staging._reset_for_tests()
    project = SimpleNamespace(name="books", language="en")
    key = staging.key_for("books", "ana")
    draft = RequirementDraft(title="Late fees", must_be_true=["a fee is charged after 5 days"],
                             questions=["Which currency?"], supersedes=[2])
    staging.remember(key, {"kind": "draft", "number": 7,
                           "answer": ProductAnswer(ok=True, text="t", draft=draft)},
                     lang="en", project=project, person="ana")
    yield project
    staging._reset_for_tests()


def test_what_waits_carries_the_proposal_so_a_reload_redraws_the_card(staged):
    from beeverforge.api.product_chat import staged_for

    got = staged_for(staged, "books", "ana")
    assert got["token"] and got["approve"] and got["reject"]
    assert got["proposal"]["title"] == "Late fees"
    assert got["proposal"]["criteria"] == ["a fee is charged after 5 days"]
    assert got["proposal"]["relations"]["supersedes"] == [2]


def test_a_waiting_defect_has_buttons_and_no_proposal(staged):
    from beeverforge.api.product_chat import staged_for
    from beeverforge.product import staging

    key = staging.key_for("books", "bob")
    staging.remember(key, {"kind": "defect", "title": "Toolbar", "restated": "Toolbar"},
                     lang="en", project=staged, person="bob")
    got = staged_for(staged, "books", "bob")
    assert got["token"] and got["proposal"] is None


def test_a_proposal_that_cannot_be_read_leaves_the_buttons_standing(staged, monkeypatch):
    from beeverforge.api.product_chat import staged_for
    from beeverforge.product import staging

    monkeypatch.setattr(staging, "pending_for", lambda *a, **k: 1 / 0)
    got = staged_for(staged, "books", "ana")
    assert got["token"] and got["proposal"] is None


def test_the_models_name_the_proposal_on_every_frame_that_carries_it(staged):
    from beeverforge.api.events import validate
    from beeverforge.api.product_chat import staged_for

    waiting = staged_for(staged, "books", "ana")
    event = {"kind": "staged", "id": "e1", "at": "2026-12-09T12:00:00+00:00",
             "product": "project:books", "data": {"staged": waiting}}
    assert validate(event).data.staged.proposal.title == "Late fees"


# ── the shared world of the three reads ────────────────────────────────────────────────────────

REQ_7 = """# REQ-0007 — Late fees

- **Status:** accepted
- **Asked by:** ana
- **Date:** 2026-11-02
- **Supersedes:** —

## Why

Clients pay late and nobody notices.

## What must be true

- [ ] a fee is charged after 5 days
- [ ] the fee is shown on the invoice
- [ ] the client is told before the fee

## Out of scope

- Refunds of fees already paid

## Affects

- `billing`

## Open questions

- Which currency is the fee in?

## Decisions taken during execution

| Date | Decision | Who decided and where |
|---|---|---|
| 2026-11-10 | The fee is 2% of the invoice | carla, in the room |
"""

REQ_8 = """# REQ-0008 — Refunds

- **Status:** dropped
- **Asked by:** ana
- **Date:** 2026-11-03
- **Supersedes:** —
- **Dropped by:** carla on 2026-11-20 — the client no longer sells refundable plans

## Why

Refunds.

## What must be true

- [ ] a refund is possible
"""


def _card(number, title, *, state="open", reason="", column="To Do", criteria=(), req=7):
    body = f"## Source\n\nExecutes **REQ-{req:04d}**\n\n## Acceptance criteria\n\n" + "\n".join(
        f"- [ ] {c}" for c in criteria)
    from beeverforge.product.triage import Ticket

    return Ticket(number=str(number), title=title, body=body, state=state, state_reason=reason,
                  column=column)


@pytest.fixture
def world(tmp_path, monkeypatch):
    from beeverforge.product import board, corpus, documents_view

    requirements = tmp_path / "requirements"
    requirements.mkdir()
    (requirements / "0007-late-fees.md").write_text(REQ_7)
    (requirements / "0008-refunds.md").write_text(REQ_8)
    loaded = corpus.load_corpus(requirements)
    project = _project()
    module = SimpleNamespace(project=project, context=lambda refresh=False: SimpleNamespace(
        available=True, reason="", corpus=loaded, docs_path=str(tmp_path)),
        corpus_findings=lambda: [])
    monkeypatch.setattr(catalog, "_product_module", lambda name, **kw: (module, project, None))
    tickets = [
        _card(41, "Charge the fee", state="closed", reason="completed", column="Done",
              criteria=["a fee is charged after 5 days"]),
        _card(42, "Show the fee", column="In Progress",
              criteria=["the fee is shown on the invoice"]),
        _card(43, "Unrelated", req=8, criteria=["a refund is possible"]),
    ]
    stages = {"Done": "done", "In Progress": "in_progress", "To Do": "todo"}
    monkeypatch.setattr(board, "read_board", lambda p, **kw: (list(tickets), ""))
    monkeypatch.setattr(board, "stages_for", lambda p, t, **kw: dict(stages))
    monkeypatch.setattr(documents_view, "documents_citing", lambda p, n, **kw: (
        [{"id": "d1", "name": "Decision package"}] if n == 7 else [], []))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)
    return SimpleNamespace(module=module, project=project, tickets=tickets, board=board)


async def _as(who, row, **params):
    by = Actor(id=who, via="panel", conversation=who, scopes=frozenset({"product"}))
    return await actions.perform(row, by=by, project="acme", **params)


# ── 3. a requirement's body can be read ────────────────────────────────────────────────────────

async def test_a_requirements_body_is_read_whole(world):
    out = await _as(CARLA, "product_requirement", number=7)
    assert out.ok, out.message
    d = out.data
    assert d["number"] == 7 and d["title"] == "Late fees" and d["status"] == "accepted"
    assert d["why"] == "Clients pay late and nobody notices."
    assert d["out_of_scope"] == ["Refunds of fees already paid"]
    assert d["questions"] == ["Which currency is the fee in?"]
    assert d["affects"] == ["billing"]
    assert d["asked_by"] == "ana" and d["date"] == "2026-11-02"
    assert d["superseded_by"] is None and d["dropped_reason"] == ""
    assert d["decisions"] == [{"date": "2026-11-10", "who": "carla, in the room",
                               "text": "The fee is 2% of the invoice"}]


async def test_each_criterion_says_whether_the_cards_delivery_meets_it(world):
    d = (await _as(CARLA, "product_requirement", number=7)).data
    got = {c["text"]: c["met"] for c in d["criteria"]}
    assert got == {"a fee is charged after 5 days": True,    # carried by a delivered card
                   "the fee is shown on the invoice": False,  # carried, not delivered yet
                   "the client is told before the fee": None}  # carried by no card: not known


async def test_the_cards_come_with_their_titles_and_stages(world):
    d = (await _as(CARLA, "product_requirement", number=7)).data
    assert d["cards"] == [{"ref": "#41", "title": "Charge the fee", "stage": "done",
                           "closed": True},
                          {"ref": "#42", "title": "Show the fee", "stage": "in_progress",
                           "closed": False}]


async def test_the_documents_it_cites_are_the_documents_views_uses(world):
    d = (await _as(CARLA, "product_requirement", number=7)).data
    assert d["documents"] == [{"id": "d1", "name": "Decision package"}]


async def test_a_dropped_requirement_says_why(world):
    d = (await _as(CARLA, "product_requirement", number=8)).data
    assert d["status"] == "dropped"
    assert d["dropped_reason"] == "the client no longer sells refundable plans"


async def test_a_board_that_cannot_be_read_leaves_every_criterion_unknown_and_says_so(world):
    world.board.read_board = lambda p, **kw: ([], "the board is down")
    d = (await _as(CARLA, "product_requirement", number=7)).data
    assert all(c["met"] is None for c in d["criteria"])
    assert d["cards"] is None and d["gaps"]


async def test_a_requirement_that_is_not_there_is_not_found(world):
    out = await _as(CARLA, "product_requirement", number=99)
    assert not out.ok and out.code == actions.NOT_FOUND
    out = await _as(CARLA, "product_requirement", number="seven")
    assert not out.ok and out.code == actions.INVALID


async def test_the_requirement_is_read_only_and_open_to_the_product_area(world):
    spec = catalog.CATALOG["product_requirement"]
    assert spec.needs_admin is False and spec.scope == "product"
    assert (await _as("person:nobody", "product_requirement", number=7)).ok


# ── 4. the filed cards of the list carry a title ───────────────────────────────────────────────

def test_a_filed_card_names_its_title():
    from beeverforge.product.filed import filed_for

    got = filed_for([_card(41, "Charge the fee", column="Done")], {"Done": "done"}, {})
    assert got[7]["cards"] == [{"ref": "#41", "title": "Charge the fee", "stage": "done",
                                "closed": False}]


async def test_the_requirements_list_carries_the_titles_of_the_cards(world):
    out = await _as(CARLA, "product_requirements")
    assert out.ok, out.message
    row = next(r for r in out.data["requirements"] if r["number"] == 7)
    assert [c["title"] for c in row["filed"]["cards"]] == ["Charge the fee", "Show the fee"]


# ── 5. what a conversation touched ─────────────────────────────────────────────────────────────

@pytest.fixture
def talked(world, monkeypatch, tmp_path):
    """Ana's own conversation: a turn names REQ-7, a draft of REQ-7 was staged and confirmed
    there, card #41 was named, and one file was sent and filed as a document."""
    from beeverforge.memory import messages, transcript
    from beeverforge.product import attachments, documents_view
    from beeverforge.product import shared as shared_mod

    own = ANA
    turns = [SimpleNamespace(role="person", actor="ana", text="what about REQ-0007 and #41? and REQ-0099, #99?",
                             ts="t1"),
             SimpleNamespace(role="agent", actor="", text="REQ-0007 is accepted.", ts="t2")]
    monkeypatch.setattr(transcript, "page", lambda project, *, thread, before="", **kw: (
        list(turns) if thread == own else [], ""))
    ask = messages.Message(kind="ask", text="Record this requirement?", ts="2026-12-09T10:00:00",
                           token=f"{own}|abc", approve="Yes", reject="No",
                           payload=json.dumps({"kind": "draft", "number": 7}))
    monkeypatch.setattr(messages, "asked", lambda project, **kw: [
        (ask, messages.Message(kind="answer", text="approve", ts="2026-12-09T10:01:00",
                               token=f"{own}|abc")),
        (messages.Message(kind="ask", text="elsewhere REQ-0008", ts="t", token="person:other|x",
                          approve="Yes", reject="No"), None)])
    monkeypatch.setattr(attachments, "listed_in", lambda key, conversation: (
        [{"id": "f1", "name": "b8.md", "type": "markdown", "size": 10,
          "filed": "from-chat/2026-12-09-b8.md"},
         {"id": "f2", "name": "draft.pdf", "type": "pdf", "size": 10, "filed": ""}]
        if conversation == own else []))
    monkeypatch.setattr(documents_view, "name_of", lambda p, path: "Decision package")
    monkeypatch.setattr(shared_mod, "listed", lambda product: [])
    from beeverforge.api import product_chat

    monkeypatch.setattr(product_chat, "staged_for", lambda project, conversation, person: (
        {"token": "t2", "approve": "Yes", "reject": "No", "proposal": {"title": "Next"}}
        if conversation == own else None))
    return SimpleNamespace(own=own)


async def test_a_conversation_says_what_it_touched(world, talked):
    out = await _as(ANA, "product_conversation_context", session="")
    assert out.ok, out.message
    d = out.data
    assert d["requirements"] == [{"number": 7, "title": "Late fees", "status": "accepted"}]
    assert d["cards"] == [{"ref": "#41", "title": "Charge the fee", "stage": "done"}]
    assert d["documents"] == [{"id": documents_view_id("from-chat/2026-12-09-b8.md"),
                               "name": "Decision package"}]
    assert d["staged"]["proposal"] == {"title": "Next"}
    assert d["needs_action"] == []


def documents_view_id(path):
    from beeverforge.product import documents_view

    return documents_view.doc_id(path)


async def test_a_name_that_resolves_to_nothing_is_not_listed(world, talked):
    d = (await _as(ANA, "product_conversation_context", session="")).data
    assert [r["number"] for r in d["requirements"]] == [7]
    assert [c["ref"] for c in d["cards"]] == ["#41"]


async def test_an_open_needs_action_about_what_it_touched_is_listed_only_to_who_may_read_it(
        world, talked, monkeypatch):
    from beeverforge.product import shared

    item = shared.Shared(key="room:act12345", name="Is the fee 2%?", created_by="techlead",
                         created_at="2026-12-09T09:00:00+00:00", kind="action",
                         about={"kind": "yes-no", "group": "now", "requirement": "7",
                                "card": "42"})
    monkeypatch.setattr(shared, "listed", lambda product: [item])
    monkeypatch.setattr(shared, "may_read", lambda *a, **k: False)
    assert (await _as(ANA, "product_conversation_context", session="")).data["needs_action"] == []
    monkeypatch.setattr(shared, "may_read", lambda *a, **k: True)
    got = (await _as(ANA, "product_conversation_context", session="")).data["needs_action"]
    assert [row["thread"] for row in got] == ["room:act12345"]


async def test_what_another_persons_act_staged_is_not_this_persons_context(world, talked):
    out = await _as(ANA, "product_conversation_context", session="")
    assert 8 not in [r["number"] for r in out.data["requirements"]]


async def test_somebody_elses_private_conversation_is_not_readable(world, talked):
    out = await _as(CARLA, "product_conversation_context", thread=ANA)
    assert not out.ok and out.code == actions.DENIED


async def test_a_conversation_context_row_is_read_only_and_open_to_the_product_area(world):
    spec = catalog.CATALOG["product_conversation_context"]
    assert spec.needs_admin is False and spec.scope == "product"
    assert "session" in spec.optional and "thread" in spec.optional


async def test_a_needs_action_conversation_says_what_it_is_about(world, talked, monkeypatch):
    from beeverforge.product import shared

    item = shared.Shared(key="room:act12345", name="Is the fee 2%?", created_by="techlead",
                         created_at="2026-12-09T09:00:00+00:00", kind="action",
                         about={"kind": "yes-no", "group": "now", "requirement": "7",
                                "card": "42", "question": "Is the fee 2%?"})
    monkeypatch.setattr(shared, "get", lambda product, key: item)
    monkeypatch.setattr(shared, "may_read", lambda *a, **k: True)
    out = await _as(ANA, "product_conversation_context", thread="room:act12345")
    assert out.ok, out.message
    assert out.data["needs_action"] == [{"thread": "room:act12345", "kind": "yes-no",
                                         "group": "now", "requirement": "7", "card": "42",
                                         "settled": False}]
    assert 7 in [r["number"] for r in out.data["requirements"]]
    assert "#42" in [c["ref"] for c in out.data["cards"]]


_THE_REAL_PRODUCT_MODULE = catalog._product_module


# ── 6. what the conversation context says it could not read ────────────────────────────────────

@pytest.fixture
def quiet(world, monkeypatch):
    """Ana's own conversation with nothing said in it, no files, nothing waiting."""
    from beeverforge.api import product_chat
    from beeverforge.memory import transcript
    from beeverforge.product import attachments
    from beeverforge.product import shared as shared_mod

    monkeypatch.setattr(transcript, "page", lambda project, *, thread, before="", **kw: ([], ""))
    monkeypatch.setattr(attachments, "listed_in", lambda key, conversation: [])
    monkeypatch.setattr(shared_mod, "listed", lambda product: [])
    monkeypatch.setattr(product_chat, "staged_for", lambda *a, **k: None)
    return world


def _staged(token, number):
    from beeverforge.memory import messages

    return messages.Message(kind=messages.ASKED, text=f"Record REQ-{number:04d}?",
                            ts=f"2026-12-09T10:0{number}:00", token=token, approve="Yes",
                            reject="No", payload=json.dumps({"kind": "draft", "number": number}))


async def test_earlier_staged_drafts_of_the_conversation_are_said_to_be_left_out(quiet,
                                                                                 monkeypatch):
    """`messages.asked` keeps the LATEST ask under a key: two drafts staged in one conversation
    read as one, and the other's requirement vanished without a word."""
    from beeverforge.memory import messages

    monkeypatch.setattr(messages, "read", lambda project, **kw: [
        _staged(f"{ANA}|a", 7), _staged(f"{ANA}|b", 8)])

    d = (await _as(ANA, "product_conversation_context", session="")).data

    assert any("latest staged" in g for g in d["gaps"]), d["gaps"]
    assert [r["number"] for r in d["requirements"]] == [8], "the latest is read, the rest is said"


async def test_a_conversation_with_one_staged_draft_has_no_such_gap(quiet, monkeypatch):
    from beeverforge.memory import messages

    monkeypatch.setattr(messages, "read", lambda project, **kw: [_staged(f"{ANA}|a", 7)])

    d = (await _as(ANA, "product_conversation_context", session="")).data

    assert d["gaps"] == [] and [r["number"] for r in d["requirements"]] == [7]


async def test_a_board_read_in_part_is_said_and_no_criterion_is_called_met(world):
    """tickets AND an error: the read came back with some of the board. `met` is computed from
    what is there, so it is unknown, and the cards are not given as the complete list."""
    world.board.read_board = lambda p, **kw: (list(world.tickets[:1]), "the second page failed")

    d = (await _as(CARLA, "product_requirement", number=7)).data

    assert d["gaps"] and any("board" in g for g in d["gaps"])
    assert all(c["met"] is None for c in d["criteria"])


async def test_a_complete_board_read_still_says_what_is_met(world):
    d = (await _as(CARLA, "product_requirement", number=7)).data
    assert [c["met"] for c in d["criteria"]][:2] == [True, False]


async def test_a_listed_needs_action_matches_by_the_cards_it_carries_and_a_padded_number(
        world, talked, monkeypatch):
    from beeverforge.product import shared

    by_cards = shared.Shared(key="room:act00001", name="One", created_by="techlead",
                             created_at="2026-12-09T09:00:00+00:00", kind="action",
                             about={"kind": "yes-no", "group": "now", "cards": ["#41", "#50"]})
    by_number = shared.Shared(key="room:act00002", name="Two", created_by="techlead",
                              created_at="2026-12-09T09:00:00+00:00", kind="action",
                              about={"kind": "decision", "group": "gate", "requirement": "0007"})
    monkeypatch.setattr(shared, "listed", lambda product: [by_cards, by_number])
    monkeypatch.setattr(shared, "may_read", lambda *a, **k: True)

    got = (await _as(ANA, "product_conversation_context", session="")).data["needs_action"]

    assert sorted(row["thread"] for row in got) == ["room:act00001", "room:act00002"]


async def test_somebody_who_may_not_read_a_needs_action_conversation_gets_not_found(
        world, talked, monkeypatch):
    """The conversation is named by `thread`: it is checked before the context is read, with the
    real `shared.may_read` (the other tests stub it)."""
    from beeverforge.product import shared

    item = shared.Shared(key="room:act12345", name="Is the fee 2%?", created_by="techlead",
                         created_at="2026-12-09T09:00:00+00:00", kind="action",
                         about={"kind": "yes-no", "group": "now", "requirement": "7",
                                "card": "42", "requester": "person:carla"})
    monkeypatch.setattr(shared, "get", lambda product, key: item)

    out = await _as(ANA, "product_conversation_context", thread="room:act12345")

    assert not out.ok and out.code == actions.NOT_FOUND


async def test_the_requirement_row_is_reached_through_the_real_module_and_the_scope(
        world, monkeypatch):
    """`_product_module` is not stubbed here: the project is looked up and the module built as
    for any row, so a project with the product role off and an actor without the product scope
    are refused as they are in service."""
    from beeverforge.product.module import ProductModule

    monkeypatch.setattr(catalog, "_product_module", _THE_REAL_PRODUCT_MODULE)
    project = _project()
    ctx = world.module.context()
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))
    monkeypatch.setattr(ProductModule, "context", lambda self, refresh=False: ctx)
    from beeverforge.product import board

    monkeypatch.setattr(board, "read_board", lambda p, **kw: (list(world.tickets), ""))
    monkeypatch.setattr(board, "stages_for", lambda p, t, **kw: {"Done": "done"})

    assert (await _as("person:nobody", "product_requirement", number=7)).ok
    nobody = Actor(id="x", via="panel", conversation="x", scopes=frozenset())
    refused_ = await actions.perform("product_requirement", by=nobody, project="acme", number=7)
    assert not refused_.ok and refused_.code == actions.DENIED
    off = project.model_copy(update={"product": None})
    monkeypatch.setattr(catalog, "_project", lambda name: (off, None))
    assert (await _as(ANA, "product_requirement", number=7)).code == actions.INVALID


async def test_the_history_frame_carries_the_proposal_waiting_in_the_conversation(monkeypatch):
    from beeverforge.api import events, product_chat
    from beeverforge.product import shared
    from beeverforge.registry import ProjectRegistry

    project = _project()
    from beeverforge.product.engine import proposal_frame

    waiting = {"token": "t2", "approve": "Yes", "reject": "No",
               "proposal": proposal_frame(_proposal().model_dump(mode="json"))}
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(shared, "get", lambda product, key: None)
    monkeypatch.setattr(product_chat, "_history", lambda *a, **k: ([], ""))
    monkeypatch.setattr(product_chat, "staged_for", lambda *a, **k: waiting)
    ws = _Ws({"kind": "subscribe", "project": "acme", "room": False})
    actor = Actor(id="ana", via="panel", conversation=ANA, scopes=frozenset({"product"}))
    task = asyncio.create_task(product_chat.serve(ws, actor=actor, watch=_Watch(),
                                                  close_code=lambda why: 1000))
    try:
        for _ in range(200):
            if any(f.get("kind") == "history" for f in ws.sent):
                break
            await asyncio.sleep(0.01)
    finally:
        task.cancel()

    history = next(f for f in ws.sent if f.get("kind") == "history")
    assert history["staged"]["proposal"]["title"] == "Late fees"
    event = {"kind": "history", "id": "e1", "at": "2026-12-09T12:00:00+00:00",
             "product": "project:acme", "data": {k: v for k, v in history.items()
                                                 if k != "kind"}}
    assert events.validate(event).data.staged.proposal.title == "Late fees"
