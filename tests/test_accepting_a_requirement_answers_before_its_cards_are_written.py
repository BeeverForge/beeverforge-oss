"""Accepting a requirement on the panel answers once the agreement is written, and its cards are
written after it.

WHAT WAS MEASURED. The acceptance's second act is the breakdown: the model writing and judging
every card of the requirement, about three minutes in all. The panel's click waited for it with
nothing sent back, and about a minute and a half in a connection between the browser and the
factory was cut. The acceptance had been recorded and its cards filed; the page said "not done".

THE RULE THIS FILE HOLDS: the panel's acceptance STARTS the breakdown on the worker, under the
requirement's one workflow id, and does not wait for it. The answer says the cards are being
written (`running`), carries no cards, and the breakdown is started exactly once. A breakdown
that cannot be started is logged under its own code and never costs the agreement. The command
line, a process that ends with its answer, keeps waiting for the cards to print them.
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from tests.test_the_confirmation_executor import _actor, _returns

PROJECT = SimpleNamespace(name="acme", language="en")
FILED = [{"ok": True, "ref": "acme#41", "url": "", "detail": "", "existed": False}]


def _accepted():
    from beeverforge.actions.base import done

    return done("accepted requirement 7.", project="acme", number=7)


class _Engine:
    """An engine whose breakdown, once started, runs until the test lets it end. Starting it
    returns at once, as the real engine's `start_workflow` does; `execute_workflow` would block
    on `release`, and a door that called it is the defect."""

    def __init__(self, *, start_raises: BaseException | None = None) -> None:
        self.started: list[tuple[str, object]] = []
        self.executed: list[str] = []
        self.release = asyncio.Event()
        self.start_raises = start_raises

    async def start_workflow(self, name, inp, **kw):
        if self.start_raises:
            raise self.start_raises
        self.started.append((kw["id"], inp))

    async def execute_workflow(self, name, inp, **kw):
        self.executed.append(kw["id"])
        await self.release.wait()
        return FILED


@pytest.fixture
def engine(monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.product import breaking, door

    e = _Engine()

    async def _the_engine():
        return e

    async def _nobody_running(*_a, **_k):
        return ""

    monkeypatch.setattr(door, "_engine", _the_engine)
    monkeypatch.setattr(breaking, "former_running", _nobody_running)
    monkeypatch.setattr(catalog, "_connected", _returns(e))
    monkeypatch.setattr(catalog, "_where_it_was_written", lambda *_a: ("", ""))
    monkeypatch.setattr("beeverforge.product.events.room_of", lambda _p: "acme-room")
    monkeypatch.setattr("beeverforge.contracts.project.before_its_code", lambda _p: False)
    return e


@pytest.mark.asyncio
async def test_the_panel_is_answered_while_the_breakdown_is_still_running(engine):
    from beeverforge.actions import catalog

    out = await asyncio.wait_for(
        catalog._with_the_work_filed(_accepted(), project="acme", number=7, by=_actor(),
                                     proj=PROJECT), timeout=5)

    assert out.ok and out.message.startswith("accepted requirement 7."), out.message
    assert out.data["running"] is True and out.data["filed"] == []
    assert out.data["nothing_to_build"] is False and out.data["number"] == 7
    assert "being written now" in out.message
    assert not engine.release.is_set(), "the breakdown had not ended when the answer came"
    assert engine.executed == [], "the door waited on the breakdown's execution"


@pytest.mark.asyncio
async def test_the_breakdown_is_started_once_and_told_where_the_requirement_was_agreed(engine):
    from beeverforge.actions import catalog
    from beeverforge.runtime.temporal.io import breakdown_workflow_id

    await catalog._with_the_work_filed(_accepted(), project="acme", number=7, by=_actor(),
                                       proj=PROJECT)

    ((started, inp),) = engine.started
    assert started == breakdown_workflow_id("acme", 7)
    assert inp.asked_for is False and inp.number == 7
    # the click has no conversation of its own: the product's room hears what was filed, which
    # is what a page listens for
    assert inp.conversation == "acme-room" and inp.room == "acme-room"


@pytest.mark.asyncio
async def test_a_breakdown_already_running_is_said_and_nothing_is_started(engine, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.product import breaking

    async def _running(*_a, **_k):
        return "former-id"

    monkeypatch.setattr(breaking, "former_running", _running)
    out = await catalog._with_the_work_filed(_accepted(), project="acme", number=7,
                                             by=_actor(), proj=PROJECT)

    assert engine.started == []
    assert out.ok and out.data["running"] is True
    assert "already running" in out.message


@pytest.mark.asyncio
async def test_a_breakdown_that_cannot_start_is_logged_and_the_agreement_stands(engine, caplog):
    from beeverforge.actions import catalog

    engine.start_raises = RuntimeError("the engine is down")
    with caplog.at_level(logging.ERROR):
        out = await catalog._with_the_work_filed(_accepted(), project="acme", number=7,
                                                 by=_actor(), proj=PROJECT)

    assert out.ok and out.message.startswith("accepted requirement 7.")
    assert out.data["filed"] == [] and "running" not in out.data
    assert any("BEEVERFORGE_PRODUCT_AUTOBREAK_FAILED" in r.getMessage() for r in caplog.records)
    assert "the agreement is recorded either way" in out.message


@pytest.mark.asyncio
async def test_the_command_line_still_waits_for_the_cards_to_print_them(engine):
    from beeverforge.actions import catalog

    task = asyncio.create_task(catalog._with_the_work_filed(
        _accepted(), project="acme", number=7, by=_actor(via="cli"), proj=PROJECT))
    await asyncio.sleep(0.2)
    assert not task.done(), "the command line was answered before its cards were written"
    assert engine.started == [] and len(engine.executed) == 1
    engine.release.set()
    out = await asyncio.wait_for(task, timeout=5)
    assert out.data["filed"] == FILED and "running" not in out.data


# ── the explicit door, `product_break_down`, beside Accept on the same requirement ───────────────

@pytest.fixture
def _promised(monkeypatch):
    from beeverforge.actions import catalog

    requirement = SimpleNamespace(is_promise=True)
    module = SimpleNamespace(context=lambda: SimpleNamespace(
        available=True, reason="", corpus=SimpleNamespace(by_number=lambda _n: requirement)))
    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_kw: (module, PROJECT, None))
    monkeypatch.setattr("beeverforge.product.module.may_act", lambda *_a, **_k: True)


@pytest.mark.asyncio
async def test_a_panel_breakdown_is_answered_while_it_is_still_running(engine, _promised):
    from beeverforge.actions import catalog

    out = await asyncio.wait_for(catalog._product_break_down(
        project="acme", number="7", by=_actor(), yes=True), timeout=5)

    assert out.ok and out.data["running"] is True and out.data["filed"] == []
    assert "being written now" in out.message
    assert engine.executed == [] and not engine.release.is_set()


@pytest.mark.asyncio
async def test_a_panel_breakdown_is_started_once_as_asked_for(engine, _promised):
    from beeverforge.actions import catalog
    from beeverforge.runtime.temporal.io import breakdown_workflow_id

    await catalog._product_break_down(project="acme", number="7", by=_actor(), yes=True)

    ((started, inp),) = engine.started
    assert started == breakdown_workflow_id("acme", 7)
    assert inp.asked_for is True and inp.conversation == inp.room == "acme-room"


@pytest.mark.asyncio
async def test_a_panel_breakdown_already_running_starts_nothing_and_says_so(
        engine, _promised, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.product import breaking

    async def _running(*_a, **_k):
        return "former-id"

    monkeypatch.setattr(breaking, "former_running", _running)
    out = await catalog._product_break_down(project="acme", number="7", by=_actor(), yes=True)

    assert engine.started == [] and out.ok and out.data["running"] is True
    assert "already running" in out.message


@pytest.mark.asyncio
async def test_a_panel_breakdown_that_cannot_start_is_logged_and_answered_as_today(
        engine, _promised, caplog):
    from beeverforge.actions import catalog

    engine.start_raises = RuntimeError("the engine is down")
    with caplog.at_level(logging.ERROR):
        out = await catalog._product_break_down(project="acme", number="7", by=_actor(),
                                                yes=True)

    assert not out.ok and out.code == catalog.FAILED and "Asking again is safe" in out.message
    assert any("BEEVERFORGE_PRODUCT_BREAKDOWN_FAILED" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_the_command_line_breakdown_still_waits_for_its_cards(engine, _promised,
                                                                    monkeypatch):
    from beeverforge.actions import catalog

    monkeypatch.setattr(catalog, "_breakdown_said", lambda *_a: "filed it.")
    task = asyncio.create_task(catalog._product_break_down(
        project="acme", number="7", by=_actor(via="cli"), yes=True))
    await asyncio.sleep(0.2)
    assert not task.done() and engine.started == [] and len(engine.executed) == 1
    engine.release.set()
    out = await asyncio.wait_for(task, timeout=5)
    assert out.data["filed"] == FILED and "running" not in out.data


def test_the_conversation_does_not_come_through_this_action():
    """The person saying yes in chat is answered by `confirm.py`, which starts the same workflow
    through `breaking.start` and says "started" — it never ran this action's chain, so it is
    unchanged by this rule."""
    import inspect

    from beeverforge.product import confirm

    assert "breaking" in inspect.getsource(confirm)
    assert "_with_the_work_filed(" not in inspect.getsource(confirm)
    assert "_product_accept" not in inspect.getsource(confirm)
