"""`product_agenda` lists the person's own waiting proposals and the requirements their yes settles,
and a page that shows buttons hears that its proposal was answered through `product_answer`."""
# ruff: noqa: F811 — fixtures imported by name
from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.api.product_chat import ProductChat, Subscriber, _Watch, staged_for
from beeverforge.memory import messages, sealed
from beeverforge.product import door, staging
from beeverforge.product.authoring import render_requirement
from beeverforge.product.conversation import session_key
from beeverforge.product.module import ProductModule
from beeverforge.product.role import RequirementDraft
from beeverforge.roles import places, waiting
from tests import a_product_session
from tests.a_product_session import ADMIN, git_bed  # noqa: F401

OTHER = "bia"
MINE, THEIRS = "person:ana", "person:bia"


@pytest.fixture()
def product(tmp_path, monkeypatch, git_bed):  # noqa: F811
    """The session bed, with one requirement written and not settled beside the agreed one."""
    from beeverforge.product.board import forget_board

    make = a_product_session._context_files

    def with_a_proposed_one(where):
        made = make(where)
        (made / "requirements" / "0002-export.md").write_text(render_requirement(RequirementDraft(
            title="Export the list", why="People need it elsewhere.",
            must_be_true=["the list can be exported"]), number=2))
        return made

    monkeypatch.setattr(a_product_session, "_context_files", with_a_proposed_one)
    staging._reset_for_tests()
    made = a_product_session.a_session(tmp_path, monkeypatch, git_bed)
    yield made.project
    staging._reset_for_tests()
    forget_board()


def _actor(person: str, conversation: str):
    return actions.Actor(id=person, via="panel", admin=True, conversation=conversation,
                         scopes=frozenset({actions.PRODUCT}))


def _agenda(person: str = ADMIN, conversation: str = MINE) -> dict:
    out = asyncio.run(actions.perform("product_agenda", by=_actor(person, conversation),
                                      project="acme"))
    assert out.ok, out.message
    return out.data


def _stage(project, conversation: str, person: str) -> str:
    key = staging.key_for(conversation, person)
    staging.remember(key, {"kind": "drop", "number": 1}, project=project, person=person)
    return staging.waiting_in(project, conversation, person)["token"]


def _keep(project, conversation: str, person: str, title: str) -> str:
    return waiting.put(project, person=person, conversation=conversation, message="m1",
                       draft={"title": title})["id"]


def _proposals(data: dict) -> dict:
    return {i["subject"]: i for i in data["items"] if i["kind"] == "proposal"}


def test_each_person_is_listed_their_own_proposals_and_none_of_anothers(product):
    kept, staged = _keep(product, MINE, ADMIN, "Mine"), _stage(product, "acme", ADMIN)
    hers = _keep(product, THEIRS, OTHER, "Hers")
    hidden = _stage(product, THEIRS, OTHER)

    found = _proposals(_agenda())

    assert set(found) == {kept, staged}, found
    assert found[kept]["text"] == "Mine" and found[kept]["token"] == ""
    assert found[kept]["thread"] == MINE and found[kept]["since"]
    assert (found[kept]["at"], found[kept]["session"]) == ("own", "")
    assert (found[staged]["at"], found[staged]["session"]) == ("room", "")
    assert "say so in its conversation" in found[kept]["said"]
    assert found[staged]["token"] == staged and found[staged]["text"]
    drawn = staged_for(product, "acme", ADMIN)
    assert drawn["approve"] and {k: found[staged][k] for k in drawn} == drawn
    assert set(_proposals(_agenda(OTHER, THEIRS))) == {hers, hidden}


def test_what_was_answered_is_not_listed(product):
    kept = _keep(product, MINE, ADMIN, "Mine")
    waiting.settle(product, kept, waiting.DONE)
    token = _stage(product, MINE, ADMIN)
    messages.answer("acme", token=token, answer="no", by=ADMIN)
    live = _keep(product, MINE, ADMIN, "Still waits")

    assert set(_proposals(_agenda())) == {live}


def test_a_proposal_that_was_replaced_or_whose_time_ran_out_is_not_listed(product, monkeypatch):
    first = _stage(product, MINE, ADMIN)
    staging.remember(staging.key_for(MINE, ADMIN), {"kind": "drop", "number": 2}, project=product,
                     person=ADMIN)
    second = staging.waiting_in(product, MINE, ADMIN)["token"]
    assert second != first and set(_proposals(_agenda())) == {second}

    monkeypatch.setattr(staging, "PROPOSAL_TTL_SECONDS", -1)

    assert _proposals(_agenda()) == {}


def test_a_proposal_in_another_of_their_conversations_opens_that_one(product):
    there = session_key(MINE, "k3f9a2")
    kept = _keep(product, there, ADMIN, "Said there")

    found = _proposals(_agenda())[kept]

    assert (found["at"], found["session"], found["thread"]) == ("own", "k3f9a2", there)


@pytest.mark.parametrize("held", ["{half", "null", "[]", '{"state": "waits"}'])
def test_a_kept_proposal_that_cannot_be_read_is_said_beside_the_ones_that_were(product, held):
    kept, lost = _keep(product, MINE, ADMIN, "Mine"), _keep(product, MINE, ADMIN, "Lost")
    (waiting._dir(product) / f"{lost}.json").write_text(held, encoding="utf-8")

    data = _agenda()

    assert set(_proposals(data)) == {kept} and "proposals waiting for you" in data["unread"]
    listed = asyncio.run(actions.perform("product_pending", by=_actor(ADMIN, MINE),
                                         project="acme"))
    assert [r["text"] for r in listed.data["pending"] if r["text"]] == ["Mine"]
    assert "proposals waiting for you" in listed.data["unread"]
    assert "proposals waiting for you" in listed.message


def test_whoever_may_settle_a_requirement_is_listed_the_unsettled_ones(product):
    found = [i for i in _agenda()["items"] if i["kind"] == "requirement"]
    assert [(i["number"], i["title"], i["status"], i["came_from_the_code"]) for i in found] == [
        (2, "Export the list", "proposed", False)], found
    assert [i for i in _agenda(OTHER, THEIRS)["items"] if i["kind"] == "requirement"] == []


def test_a_list_that_could_not_be_read_is_said_and_not_empty(product, monkeypatch):
    def gone(*_a, **_k):
        raise OSError("gone")

    monkeypatch.setattr(messages, "pending", gone)
    monkeypatch.setattr(ProductModule, "context",
                        lambda self, **_k: SimpleNamespace(available=False, docs_path=""))

    unread = _agenda()["unread"]

    assert "proposals waiting for you" in unread and "requirements still to settle" in unread


def test_a_page_hears_that_its_proposal_was_answered_through_the_act(product, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.runtime.temporal import activities

    token = _stage(product, MINE, ADMIN)

    class Engine:
        async def execute_workflow(self, _name, inp, **_k):
            return await activities.product_role_answer(inp)

    async def connected():
        return Engine(), None

    async def nothing_new(_client, _wid, _cursor):
        return {"seq": 0, "entries": []}

    async def engine():
        return None

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(door, "watch", nothing_new)
    hub = ProductChat(engine=engine)
    sub = Subscriber(person=ADMIN, own=MINE, product="p", project="acme", conversation=MINE,
                     may_read_room=True, frames=asyncio.Queue(), held=None)
    sub.staged = staged_for(product, MINE, ADMIN)
    assert sub.staged["token"] == token
    hub._subs.add(sub)

    watch = _Watch(hub, "p", MINE)

    def staged_frames() -> list[dict]:
        told = [sub.frames.get_nowait()[1] for _ in range(sub.frames.qsize())]
        return [f for f in told if f["kind"] == "staged"]

    async def answered_elsewhere():
        await watch._once()                                # it has read what is staged once
        assert not staged_frames() and watch._staged_at > time.monotonic()
        out = await actions.perform("product_answer", by=_actor(ADMIN, MINE), project="acme",
                                    token=token, answer="reject", yes=True)
        assert out.ok, out.message
        await watch._once()
        assert not staged_frames(), "read again before its time"
        watch._staged_at = 0.0                             # STAGED_TICK later
        await watch._once()
        return staged_frames()

    frames = asyncio.run(answered_elsewhere())

    assert {"kind": "staged", "staged": None} in frames, frames


def test_a_second_proposal_of_a_conversation_has_its_own_buttons(product):
    anybodys = _stage(product, MINE, "")
    mine = _stage(product, MINE, ADMIN)

    listed = {i["token"]: i for i in _proposals(_agenda()).values()}

    assert set(listed) == {anybodys, mine}
    for token, item in listed.items():
        assert item["approve"] and item["reject"] and "proposal" in item, (token, item)


@pytest.mark.parametrize("damage", [{"conversation": ...}, {"conversation": None}, {"at": 1e20},
                                    {"at": 1e12}])
def test_a_kept_row_that_cannot_be_listed_is_said_as_unread_and_the_rest_is_listed(
        product, monkeypatch, damage):
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")     # a readable row: sealed, it opens nowhere
    _keep(product, MINE, ADMIN, "Mine")
    other = places.shelf(product) / "waiting" / f"{_keep(product, MINE, ADMIN, 'Bad')}.json"
    row = {**json.loads(other.read_text()), **damage}
    other.write_text(json.dumps({k: v for k, v in row.items() if v is not ...}))

    out = asyncio.run(actions.perform("product_pending", by=_actor(ADMIN, MINE), project="acme"))

    assert out.ok, out.message
    assert [r["text"] for r in out.data["pending"]] == ["Mine"] and out.data["unread"]


def test_a_damaged_kept_file_does_not_keep_the_others_from_being_marked_shown(product):
    kept = _keep(product, MINE, ADMIN, "Mine")
    (places.shelf(product) / "waiting" / "Sdamaged.json").write_text("{not a row")

    waiting.mark_shown(product, "m1")

    assert waiting.get(product, kept)["shown"]
