"""`product_agenda` lists the person's own waiting proposals and the requirements their yes settles,
and a page that shows buttons hears that its proposal was answered through `product_answer`."""
# ruff: noqa: F811 — fixtures imported by name
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.api.product_chat import ProductChat, Subscriber, _Watch, staged_for
from beeverforge.memory import messages
from beeverforge.product import door, staging
from beeverforge.product.authoring import render_requirement
from beeverforge.product.module import ProductModule
from beeverforge.product.role import RequirementDraft
from beeverforge.roles import waiting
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


def test_whoever_may_settle_a_requirement_is_listed_the_unsettled_ones(product):
    found = [i for i in _agenda()["items"] if i["kind"] == "requirement"]
    assert [(i["number"], i["title"], i["status"]) for i in found] == [
        (2, "Export the list", "proposed")], found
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

    async def answered_elsewhere():
        out = await actions.perform("product_answer", by=_actor(ADMIN, MINE), project="acme",
                                    token=token, answer="reject", yes=True)
        assert out.ok, out.message
        await _Watch(hub, "p", MINE)._once()
        return [sub.frames.get_nowait()[1] for _ in range(sub.frames.qsize())]

    frames = asyncio.run(answered_elsewhere())

    assert {"kind": "staged", "staged": None} in frames, frames
