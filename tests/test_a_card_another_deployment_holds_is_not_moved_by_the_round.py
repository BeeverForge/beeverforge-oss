"""A card a work column holds with no job in THIS engine, on a board two deployments share, is not
moved to the backlog while another deployment holds its claim (settle_stranded, stranded_among).

THE CLAIMS:
  1. shared_board on, claim held by another deployment: the card stays, and the answer names it.
  2. the claim could not be read: the card stays, and the answer says so.
  3. no claim, or this deployment's own claim, and no job: moved to the backlog as ever.
  4. `stranded_among` agrees with the action.
  5. shared_board off: no claim is read.
"""
# ruff: noqa: F811 — the bed's fixtures are imported by name

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge.adapters.forge.base import Holder
from beeverforge.runtime import card_state, claims
from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (  # noqa: F401
    ROOM,
    _where,
    board,
    deployment,
    told,
    tracker,
)

ME, OTHER = "deployment-b", "deployment-a"


@pytest.fixture
def world(deployment, tracker, board, told, monkeypatch):
    from beeverforge.actions import catalog

    ref = tracker.create_ticket(title="Monthly report", body="x").lstrip("#")
    board.set_column(issue=ref, issue_url="", name="In progress")
    state = SimpleNamespace(holder=None, reads=[], shared=True)
    deployment.shared_board = True

    def holder_of(project, card, *, forge):
        state.reads.append(card)
        if isinstance(state.holder, Exception):
            raise state.holder
        return state.holder

    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    monkeypatch.setattr(card_state, "pull_request_of", lambda project, r: ("none", ""))
    monkeypatch.setattr(claims, "holder_of", holder_of)
    monkeypatch.setattr(claims, "deployment_id", lambda: ME)
    monkeypatch.setattr("beeverforge.runtime.temporal.activities._forge_for", lambda p: object())

    async def live(project, issue):
        return {}

    monkeypatch.setattr(catalog, "_live_on_the_card", live)
    monkeypatch.setattr(catalog, "_board_pair", lambda name: (deployment, tracker, board, None))
    return SimpleNamespace(ref=ref, board=board, state=state, project=deployment)


def _the_round():
    from beeverforge import actions

    by = actions.Actor(id="techlead", display="the Tech Lead", via="techlead", admin=True,
                       scopes=None)
    return asyncio.run(actions.perform("settle_stranded", project=ROOM, apply=True,
                                       only_work=True, by=by))


def test_a_card_another_deployment_holds_stays_and_the_answer_names_it(world):
    world.state.holder = Holder(deployment=OTHER, run="r1")
    out = _the_round()
    assert out.ok and out.data["moved"] == [], out.message
    assert OTHER in out.message
    assert [c["kind"] for c in out.data["stays"]] == [card_state.HELD_ELSEWHERE]
    assert _where(world.ref)[2] != "backlog"


def test_a_claim_that_could_not_be_read_leaves_the_card_and_says_so(world):
    world.state.holder = OSError("the forge did not answer")
    out = _the_round()
    assert out.ok and out.data["moved"] == [], out.message
    assert "claim could not be read" in out.message
    assert _where(world.ref)[2] != "backlog"


@pytest.mark.parametrize("holder", [None, Holder(deployment=ME, run="old")])
def test_no_claim_or_its_own_claim_and_no_job_is_still_moved(world, holder):
    world.state.holder = holder
    out = _the_round()
    assert out.ok and [c["ref"] for c in out.data["moved"]] == [world.ref], out.message
    assert _where(world.ref)[2] == "backlog"


def test_the_other_readers_agree_with_the_action(world):
    cards = [(world.ref, "In progress", "in_progress")]
    world.state.holder = Holder(deployment=OTHER, run="r1")
    assert card_state.stranded_among(world.project, cards) == set()
    world.state.holder = OSError("down")
    assert card_state.stranded_among(world.project, cards) == set()
    world.state.holder = None
    assert card_state.stranded_among(world.project, cards) == {world.ref}


def test_a_board_that_is_not_shared_reads_no_claim(world):
    world.project.shared_board = False
    world.state.holder = Holder(deployment=OTHER, run="r1")
    out = _the_round()
    assert [c["ref"] for c in out.data["moved"]] == [world.ref]
    assert world.state.reads == []


def test_a_card_another_deployment_holds_is_not_sent_back_to_the_queue(world, monkeypatch):
    """What "send back to work" and "retry" ask: a job works the card, so nothing is moved, queued
    or written here, and a door that asks whether the card is started is told that it is."""
    from beeverforge import actions
    from beeverforge.actions import catalog
    from beeverforge.product import techlead_asks

    asked, written = [], []

    async def ask_queue(*args, **kwargs):
        asked.append(args)
        return {"ok": True, "said": "queued"}

    monkeypatch.setattr(techlead_asks, "ask_queue", ask_queue)
    world.state.holder = Holder(deployment=OTHER, run="r1")
    by = actions.Actor(id="ana", display="Ana", via="panel", admin=True, scopes=None)
    sent = asyncio.run(catalog._back_to_the_queue(
        ROOM, world.ref, by=by, write=lambda: written.append(1)))
    assert sent is None and asked == [] and written == []
    assert _where(world.ref)[2] != "backlog"
    assert card_state.of(world.project, world.ref, board=world.board).started
