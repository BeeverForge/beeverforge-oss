"""An action that keeps its HTTP request open for more than twenty seconds says so in the log.

WHY. A click that waits on a model, the worker or a long network operation sends nothing back
while it waits, and past about a minute and a half something between the browser and the factory
cuts the connection: the page says "not done" about an act that finished. One WARNING line,
`BEEVERFORGE_ACT_SLOW name=<action> seconds=<n> via=<surface>`, makes the next such click
findable in one grep, whether or not the act is later made to answer first.
"""

from __future__ import annotations

import logging

import pytest

from beeverforge.actions import Actor
from beeverforge.actions.base import done


@pytest.fixture
def route(monkeypatch):
    from beeverforge.api import app as panel

    clock = {"now": 1000.0}
    monkeypatch.setattr(panel.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(panel, "_actor", lambda _r: Actor(id="ana", via="panel"))

    def _taking(seconds, raises=False):
        async def _perform(name, *, by, **_params):
            clock["now"] += seconds
            if raises:
                raise RuntimeError("the action broke")
            return done("ok")

        monkeypatch.setattr(panel.actions, "perform", _perform)

    async def _act(name="product_accept"):
        return await panel.act(name, panel.ActRequest(params={}), None)

    return _taking, _act


def _slow_lines(caplog):
    return [r.getMessage() for r in caplog.records if "BEEVERFORGE_ACT_SLOW" in r.getMessage()]


@pytest.mark.asyncio
async def test_an_action_past_twenty_seconds_is_logged_once_with_its_name_and_surface(
        route, caplog):
    taking, act = route
    taking(95)
    with caplog.at_level(logging.WARNING):
        await act()
    assert _slow_lines(caplog) == ["BEEVERFORGE_ACT_SLOW name=product_accept seconds=95 via=panel"]


@pytest.mark.asyncio
async def test_a_quick_action_logs_nothing(route, caplog):
    taking, act = route
    taking(3)
    with caplog.at_level(logging.WARNING):
        await act()
    assert _slow_lines(caplog) == []


@pytest.mark.asyncio
async def test_a_slow_action_that_raises_is_still_logged(route, caplog):
    taking, act = route
    taking(40, raises=True)
    with caplog.at_level(logging.WARNING), pytest.raises(RuntimeError):
        await act()
    assert len(_slow_lines(caplog)) == 1
