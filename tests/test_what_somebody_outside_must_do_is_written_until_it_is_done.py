"""What somebody OUTSIDE the factory has to do before work goes on is written down with who can do
it and a text to send them, stays in the list of what holds the product until a person says that it
is done, and the card it held is then looked at again (`product/outside.py`).

SEEN ON A DEPLOYMENT: a delivery waited on an action in a pipeline the factory has no access to. The
card said that it had stopped; nothing said who had to do what, nor since when.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.product import outside
from beeverforge.product.blockers import OTHERS
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)
from tests.test_every_blocker_of_a_product_is_one_list import _actor, _acts, _card, _job, _of

WHAT = "register the service connection of the release pipeline"


def _act(row: str, by=None, **params):
    return asyncio.run(actions.perform(row, by=by or _actor(), project="acme", **params))


def _written(card: str = "", **more):
    out = _act("product_outside", what=WHAT, where="the release pipeline", who="the platform team",
               card=card, **more)
    assert out.ok, out.message
    return out


def test_it_is_listed_for_everybody_with_who_can_do_it_and_the_text_to_send(deployment):
    card = _card(deployment, "Deploy the report")
    behind = _card(deployment, "Announce it", waits=(card,))
    out = _written(card)
    for reader in (_actor(), _actor("somebody")):
        [item] = _of(deployment, by=reader).items
        assert (item.group, item.source, item.id) == (OTHERS, "outside", out.data["id"])
        assert WHAT in item.what and item.who == "the platform team" and item.next == ""
        assert item.card == card and item.holds == (card, behind) and item.since
        for said in (WHAT, "the release pipeline", f"#{card}", "acme"):
            assert said in item.forward, said
    assert _acts(item)["product_outside_done"]["params"] == {"project": "acme", "id": item.id}
    assert _acts(item)["product_outside_done"]["may"] is False, "it sends work back"
    assert _acts(item)["product_outside_ask_again"]["may"] is True
    assert out.data["forward"] == item.forward and item.forward in out.message


def test_the_same_action_is_written_once_and_the_authors_text_is_the_one_sent(deployment):
    first = _written(requirement="REQ-0007", text="Hello, could you register it?")
    again = _written(requirement="7")
    assert first.data["new"] and not again.data["new"] and first.data["id"] == again.data["id"]
    [item] = _of(deployment).items
    assert item.forward == "Hello, could you register it?" and item.requirement == "7"
    # …and the same words about another card are another action
    assert _written(_card(deployment, "Deploy it")).data["new"]
    assert not _act("product_outside", what="  ").ok


def test_asked_again_it_takes_a_new_date_and_keeps_waiting(deployment, monkeypatch):
    ident = _written().data["id"]
    monkeypatch.setattr(outside, "_now", lambda: "2027-01-02T10:00:00+00:00")
    out = _act("product_outside_ask_again", by=_actor("somebody"), id=ident)
    assert out.ok and out.data["asked"] == 2 and WHAT in out.data["forward"]
    [item] = _of(deployment).items
    assert "Asked 2 time(s), last on 2027-01-02 10:00 UTC" in item.why
    assert not item.since.startswith("2027"), "it waits since it was first written"
    assert _act("product_outside_ask_again", id="nothing").code == "not_found"


def test_done_it_leaves_the_list_with_who_said_so_and_the_held_card_goes_back(
        deployment, monkeypatch):
    from beeverforge.actions.base import done
    from beeverforge.memory import store
    from beeverforge.memory.ledger import OUTSIDE, fold
    from beeverforge.runtime import card_state

    card, sent = _card(deployment, "Deploy the report"), []

    async def back(**kw):
        sent.append(kw)
        return done("it went back to work")

    monkeypatch.setattr(catalog, "_product_resume_parked", back)
    monkeypatch.setattr(card_state, "of", lambda *_a, **_k: card_state.CardState(
        ref=card, kind=card_state.PARKED))
    ident = _written(card).data["id"]
    refused = _act("product_outside_done", by=_actor("somebody"), id=ident)
    assert refused.code == "denied" and sent == [] and len(_of(deployment).items) == 1
    out = _act("product_outside_done", id=ident)
    assert out.ok and "it went back to work" in out.message and out.data["resumed"] is True
    assert sent[0]["number"] == card and WHAT in sent[0]["instruction"]
    assert _of(deployment).items == []
    [loop] = [x for x in fold(store.read("acme")) if x.kind == OUTSIDE]
    assert loop.outcome == outside.DONE and loop.context["done_by"] == _actor().id
    assert loop.context["done_at"]
    assert _act("product_outside_done", id=ident).code == "not_found", "it was closed already"


def test_a_card_that_may_not_go_back_is_said_and_what_was_done_stays_closed(deployment, monkeypatch):
    from beeverforge.actions.base import refused
    from beeverforge.runtime import card_state

    card = _card(deployment, "Deploy the report")

    async def back(**_kw):
        return refused("denied", "the card waits for its own answer first.")

    monkeypatch.setattr(catalog, "_product_resume_parked", back)
    monkeypatch.setattr(card_state, "of", lambda *_a, **_k: card_state.CardState(
        ref=card, kind=card_state.PARKED))
    out = _act("product_outside_done", id=_written(card).data["id"])
    assert out.ok and out.data["resumed"] is False
    assert "the card waits for its own answer first." in out.message
    assert _of(deployment).items == [], "what was done stays closed"


def test_a_card_that_is_not_stopped_is_sent_nowhere(deployment, monkeypatch):
    """A card of the queue is read by the next pickup, and a running one needs nobody."""
    async def back(**_kw):
        raise AssertionError("nothing is to be sent back")

    monkeypatch.setattr(catalog, "_product_resume_parked", back)
    card = _card(deployment, "Deploy the report")
    out = _act("product_outside_done", id=_written(card).data["id"])
    assert out.ok and "card" not in out.data


def test_what_was_not_recorded_is_never_said_to_be(deployment, monkeypatch):
    from beeverforge.memory import store

    ident = _written().data["id"]
    monkeypatch.setattr(store, "write", lambda *_a, **_k: 0)
    for row, params in (("product_outside", {"what": "another thing"}),
                        ("product_outside_done", {"id": ident}),
                        ("product_outside_ask_again", {"id": ident})):
        out = _act(row, **params)
        assert out.code == "unavailable" and "nothing was recorded" in out.message, row
    with pytest.raises(outside.NotKept):
        outside.needed(deployment, what="another thing", by="x")


def test_a_card_stopped_for_it_is_one_item_with_the_lane_it_holds(deployment):
    """Sent back before the action is done, the card stops again: the action is what comes first."""
    from tests.test_every_blocker_of_a_product_is_one_list import _ask

    card = _card(deployment, "Deploy the report")
    _card(deployment, "Another one")
    _written(card)
    [item] = _of(deployment, _job(card)).items
    assert item.source == "outside" and item.group == OTHERS and item.lane and item.holds[0] == card
    assert item.since == _job(card)["action"]["parked_at"]
    assert list(_acts(item)) == ["product_outside_done", "product_outside_ask_again",
                                 "product_resume_parked", "skip"]
    # …and a question that waits for the reader is still theirs to answer
    _ask(deployment, card, "Monthly or weekly?")
    assert sorted(i.source for i in _of(deployment, _job(card)).items) == ["jobs", "outside"]
