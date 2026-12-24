"""The role reads each agreed requirement's breakdown, and a breakdown the panel started is told
where the requirement was written (#563, ADR-0051 D18, slice 18e).

WHAT WAS MEASURED. On v0.5.0-rc.1 one requirement got three cards through three doors. One of
them was a card the role itself drafted for an accepted requirement: nothing it read said that a
breakdown of that requirement was running, or which cards already carried its work, so it reached
for the one filing marker it had. And the acceptance from the panel broke the requirement down
with nobody in the conversation the requirement came from told what was filed.

THE RULE THIS FILE HOLDS:
  1. the role's requirements index carries a `breakdown` column for each agreed requirement:
     running now (the engine's listing), the cards that execute it (their `## Source`, read as
     the breakdown reads them) — open, delivered or cancelled — none filed, and, when the engine
     cannot be asked, that it is unknown, never "not running";
     its instruction keeps a card for an agreed requirement's work out of `[[TICKET`, and has a
     card about a requirement name it as `REQ-NNNN`;
  2. the module asks the engine once per role, and an engine that cannot be asked is unknown;
  3. a breakdown the panel, the command line or the API starts is told to the conversation its
     requirement was asked in, as the requirement's delivery loop names it — and to nobody new
     when nothing names one.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.memory import store as loop_store
from beeverforge.memory.ledger import DELIVERY, open_loop
from beeverforge.product import breaking
from beeverforge.product.role import Breakdowns
from tests.no_0_7_workflow import HoldsNoFormerWorkflow

ROOT = Path(__file__).resolve().parents[1]


# ── 1. what the role reads ──────────────────────────────────────────────────────────────────────

# ── 2. the module asks the engine once per role ─────────────────────────────────────────────────

def test_the_module_reads_the_running_breakdowns_and_says_unknown_when_it_cannot(monkeypatch,
                                                                                 caplog):
    from beeverforge.product.module import _breakdowns_of

    acme = SimpleNamespace(name="acme")
    monkeypatch.setattr(breaking, "running_numbers_now", lambda project: {66})
    assert _breakdowns_of(acme) == Breakdowns(running=frozenset({66}))

    def _down(project):
        raise RuntimeError("the durable engine is not answering")

    monkeypatch.setattr(breaking, "running_numbers_now", _down)
    with caplog.at_level(logging.INFO, logger="beeverforge.product"):
        assert _breakdowns_of(acme) == Breakdowns(running=None)
    assert "could not be listed" in caplog.text


def test_every_role_the_module_builds_is_handed_the_breakdowns():
    """Reachability, read off the builder: a reader nothing hands to the role is the defect this
    repository keeps shipping — built, tested, and reached by nothing."""
    from beeverforge.product.module import ProductModule

    assert "breakdowns=_breakdowns_of(self.project)," in inspect.getsource(ProductModule._role)


def test_the_running_breakdowns_are_one_listing_of_this_project_alone():
    class _Engine:
        def __init__(self):
            self.queries = []

        async def list_workflows(self, query):
            self.queries.append(query)
            for wf_id in ("beeverforge-product-breakdown-acme-66",
                          "beeverforge-product-breakdown-acme-7",
                          "beeverforge-product-breakdown-acme-2-5",   # project `acme-2`
                          "beeverforge-product-breakdown-other-9"):
                yield SimpleNamespace(id=wf_id)

    engine = _Engine()
    got = asyncio.run(breaking.running_numbers(SimpleNamespace(name="acme"), client=engine))

    assert got == {66, 7}
    assert engine.queries == [breaking._RUNNING], engine.queries


# ── 3. told where the requirement was written ───────────────────────────────────────────────────

@pytest.fixture
def ledger(monkeypatch) -> SimpleNamespace:
    book = SimpleNamespace(rows=[])
    monkeypatch.setattr(loop_store, "read", lambda project, **_k: list(book.rows))
    return book


def _promise(subject, *, conversation="", ts="2026-10-10T10:00:00+00:00"):
    context = {"issues": "#41", **({"conversation": conversation} if conversation else {})}
    return open_loop(DELIVERY, subject, owner="product", ts=ts, context=context)


def test_the_conversation_the_requirement_was_asked_in_is_its_delivery_loops(ledger):
    ledger.rows = [_promise("66", conversation="person:ana", ts="2026-10-09T10:00:00+00:00"),
                   _promise("66", conversation="person:bia", ts="2026-10-10T10:00:00+00:00"),
                   _promise("7", conversation="person:caio"), _promise("8")]
    acme = SimpleNamespace(name="acme")

    assert breaking.written_from(acme, 66) == "person:bia", "the latest conversation wins"
    assert breaking.written_from(acme, 8) == "" and breaking.written_from(acme, 99) == ""


@pytest.fixture
def door(monkeypatch):
    """The panel's door to the breakdown, over an engine that records what it was started with."""
    from beeverforge.actions import catalog
    from tests.test_the_confirmation_executor import _actor, _returns

    started = []

    class _Engine(HoldsNoFormerWorkflow):
        async def execute_workflow(self, name, inp, **kw):
            started.append(inp)
            return []

    monkeypatch.setattr(catalog, "_connected", _returns(_Engine()))
    monkeypatch.setattr("beeverforge.registry.ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda n: SimpleNamespace(name=n)))
    monkeypatch.setattr("beeverforge.product.events.room_of", lambda project: "room:acme")
    return SimpleNamespace(catalog=catalog, started=started, actor=_actor)


def test_TODAYS_RUN_the_panels_acceptance_is_told_where_the_requirement_was_written(door, ledger):
    ledger.rows = [_promise("66", conversation="person:ana")]

    asyncio.run(door.catalog._broken_down_on_the_worker(project="acme", number=66,
                                                        by=door.actor(), asked_for=False))

    ((inp,),) = [door.started]
    assert (inp.conversation, inp.room, inp.asked_for) == ("person:ana", "", False), inp


def test_a_requirement_asked_in_the_room_is_told_in_the_room(door, ledger):
    ledger.rows = [_promise("66", conversation="room:acme")]

    asyncio.run(door.catalog._broken_down_on_the_worker(project="acme", number=66,
                                                        by=door.actor(), asked_for=True))

    assert (door.started[0].conversation, door.started[0].room) == ("room:acme", "room:acme")


def test_a_requirement_whose_record_names_no_conversation_is_told_to_nobody_new(door, ledger):
    asyncio.run(door.catalog._broken_down_on_the_worker(project="acme", number=66,
                                                        by=door.actor(), asked_for=True))

    assert (door.started[0].conversation, door.started[0].room) == ("", "")


def test_a_ledger_that_cannot_be_read_costs_the_telling_never_the_breakdown(door, monkeypatch,
                                                                            caplog):
    def _down(project, **_k):
        raise ConnectionError("the sink is down")

    monkeypatch.setattr(loop_store, "read", _down)
    with caplog.at_level(logging.WARNING):
        asyncio.run(door.catalog._broken_down_on_the_worker(project="acme", number=66,
                                                            by=door.actor(), asked_for=True))

    assert len(door.started) == 1 and door.started[0].conversation == ""
    assert "could not be read" in caplog.text


def test_the_conversations_own_doors_are_unchanged():
    """The conversation passes where it was asked itself (18b); only the doors with none look it up."""
    from beeverforge.product import confirm, engine

    for module in (confirm, engine):
        assert "written_from" not in inspect.getsource(module), module.__name__
