"""A requirement agreed or broken down from the panel or the command line moves the plan item it
was written for, as the conversation's own yes does (#869)."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

import subprocess

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.product import breaking, plans
from beeverforge.product.module import ProductModule
from tests.a_product_session import ADMIN, a_requirement_agreed, git_bed, session  # noqa: F401


def _by(via: str) -> Actor:
    return Actor(id=ADMIN, via=via, scopes=frozenset({"product"}), admin=True)


def _planned(project, number: int) -> None:
    plans._change(project, lambda kept: kept.append(plans.Plan(
        conversation="room", items=[plans.PlanItem(id=1, position=1, title="The part")])) or True)
    plans.mark_written(project, "room", plans.current(project, "room").items[0].id, number)


def _state(project) -> str:
    return plans.current(project, "room").items[0].state


@pytest.mark.parametrize("started, state", [(breaking.STARTED, plans.BROKEN_DOWN),
                                            (breaking.WAITS, plans.WRITTEN)])
async def test_a_breakdown_started_from_the_panel(session, monkeypatch, started, state):
    async def start(*_a, **_k):
        return started

    monkeypatch.setattr(breaking, "start", start)
    _planned(session.project, 1)

    out = await actions.perform("product_break_down", by=_by("panel"), project="acme",
                                number="1", yes=True)

    assert out.ok, out.message
    assert _state(session.project) == state


@pytest.mark.parametrize("filed, state", [([{"ref": "#7", "ok": True}], plans.BROKEN_DOWN),
                                          ([{"ref": "", "ok": False}], plans.WRITTEN)])
async def test_a_breakdown_that_was_running_moves_it_only_when_it_wrote_a_card(
        session, monkeypatch, filed, state):
    async def running(**_kw):
        raise catalog._AlreadyBreakingDown(filed)

    monkeypatch.setattr(catalog, "_broken_down_on_the_worker", running)
    _planned(session.project, 1)

    await actions.perform("product_break_down", by=_by("cli"), project="acme", number="1",
                          yes=True)

    assert _state(session.project) == state


async def test_accepting_from_the_command_line(session, tmp_path, monkeypatch):
    where = tmp_path / "write"
    subprocess.run(["git", "clone", "-q", ProductModule(session.project)._clone_url("acme/docs"),
                    str(where)], check=True, capture_output=True)
    (where / "requirements" / "0002-later.md").write_text(
        a_requirement_agreed().replace("# Seed", "# Later").replace("REQ-0001", "REQ-0002")
        .replace("accepted", "proposed"))
    for args in (["add", "-A"], ["commit", "-qm", "later"], ["push", "-q"]):
        subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True)

    async def nothing_filed(**_kw):
        return []

    monkeypatch.setattr(catalog, "_broken_down_on_the_worker", nothing_filed)
    _planned(session.project, 2)

    out = await actions.perform("product_accept", by=_by("cli"), project="acme", number="2",
                                yes=True)

    assert out.ok, out.message
    assert _state(session.project) == plans.AGREED
