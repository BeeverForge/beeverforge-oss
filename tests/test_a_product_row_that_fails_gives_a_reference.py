"""A product row that reads or converses and answers 500 `failed` names a reference, and the log
line that says so names the same one (#186)."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.actions import Actor, catalog
from beeverforge.product import door

_PROJECT = SimpleNamespace(name="acme", language="en", product=None)


class _Engine:
    """An engine that raises, or answers a workflow with `answer`."""

    def __init__(self, answer=None) -> None:
        self.answer = answer

    async def execute_workflow(self, *_args, **_kwargs):
        if self.answer is None:
            raise RuntimeError("the engine did not answer")
        return self.answer


def _wire(monkeypatch, *, answer=None) -> None:
    monkeypatch.setattr(catalog, "_product_module",
                        lambda name, by=None: (object(), _PROJECT, None))

    async def connected():
        return _Engine(answer), None

    monkeypatch.setattr(catalog, "_connected", connected)


async def _refused(row: str, caplog, **args) -> None:
    with caplog.at_level(logging.ERROR, logger="beeverforge"):
        outcome = await actions.perform(row, by=Actor(id="alice", via="cli"),
                                        project="acme", **args)
    assert outcome.code == "failed"
    reference = outcome.data["reference"]
    assert any(f"reference={reference} did={row} " in r.getMessage() for r in caplog.records)


async def test_what_is_waiting_cannot_be_read(monkeypatch, caplog):
    from beeverforge.memory import messages

    def unreadable(_project):
        raise RuntimeError("the store is unreadable")

    _wire(monkeypatch)
    monkeypatch.setattr(messages, "pending", unreadable)
    await _refused("product_pending", caplog)


@pytest.mark.parametrize("row", ["product_needs_action", "product_queue"])
async def test_the_engine_does_not_answer(monkeypatch, caplog, row):
    _wire(monkeypatch)
    await _refused(row, caplog)


async def test_the_queue_pass_says_it_broke(monkeypatch, caplog):
    _wire(monkeypatch, answer={"error": "the board could not be read"})
    await _refused("product_queue", caplog)


@pytest.mark.parametrize("wait", [True, False])
async def test_the_door_refuses_a_message(monkeypatch, caplog, wait):
    ack = SimpleNamespace(accepted=False, reason="the message could not be queued")

    async def receive(*_args, **_kwargs):
        return ack

    async def converse(*_args, **_kwargs):
        return ack, None

    _wire(monkeypatch)
    monkeypatch.setattr(door, "receive", receive)
    monkeypatch.setattr(door, "converse", converse)
    await _refused("product_say", caplog, message="hello", wait=wait)
