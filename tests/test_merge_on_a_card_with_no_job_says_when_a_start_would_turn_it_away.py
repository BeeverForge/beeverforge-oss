"""#1281 — `merge` on a card with no job sends nobody to a `start` that would turn the card away."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.contracts import stop as stops
from tests.test_a_ready_change_with_no_job_reaches_its_merge_when_started import (
    _left_open,
    deployment,  # noqa: F401 — the fixture
    engine,  # noqa: F401 — the fixture
    forge,  # noqa: F401 — the fixture
)


@pytest.mark.parametrize("stop,mergeable,held", [(stops.AGENT_STOPPED, "clean", False),
                                                 (stops.AGENT_STOPPED, "dirty", True),
                                                 (stops.GATES_RED, "clean", True)])
def test_merge_says_whether_a_start_would_take_the_card(
        deployment, engine, forge, monkeypatch, stop, mergeable, held):  # noqa: F811
    from beeverforge.runtime.temporal import view as tv

    async def not_at_the_gate(*_a, **_kw):
        raise tv.NotParked("the job is not waiting at the merge gate (yet)")

    async def describe():
        return SimpleNamespace(status=SimpleNamespace(name="COMPLETED"))

    monkeypatch.setattr(tv, "answer_merge_gate", not_at_the_gate)
    monkeypatch.setattr(tv, "job_handle", lambda *_a: SimpleNamespace(describe=describe))
    forge.mergeable = mergeable
    ref = _left_open(deployment, stop)

    out = asyncio.run(actions.perform("merge", by=actions.Actor(id="rob", via="panel", admin=True),
                                      project="acme", issue=ref))

    assert out.code == actions.CONFLICT
    assert ("would turn it away" in out.message) is held, out.message
    assert ("takes the change to its merge" in out.message) is not held, out.message
