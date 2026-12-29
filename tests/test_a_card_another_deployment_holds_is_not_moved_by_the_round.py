"""A card a work column holds with no job in THIS engine, on a board two deployments share, is not
moved to the backlog while another deployment holds its claim (settle_stranded, stranded_among).

THE CLAIMS:
  1. shared_board on, claim held by another deployment: the card stays, and the answer names it.
  2. the claim could not be read: the card stays, and the answer says so.
  3. no claim, or this deployment's own claim, and no job: moved to the backlog as ever.
  4. `stranded_among` agrees with the action.
  5. shared_board off: no claim is read.
  6. whose claim it is, is judged by the id the WORKER claims as, in whichever process asks.
  7. a card this deployment left unanswered, or asked a question about, is held elsewhere too once
     another deployment claims it.
  8. a card whose pull request is open or merged is held elsewhere too while another deployment
     claims it: the round neither calls it unheld nor finishes it in that deployment's place.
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
    monkeypatch.setattr(claims, "the_workers_deployment", lambda: (ME, True))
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


def test_in_another_process_the_workers_own_claim_is_its_own(world, monkeypatch):
    """The panel's and the command line's environment may name another id, or none: a claim this
    deployment's worker left behind is not another deployment's there."""
    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "the-panels-own-name")
    monkeypatch.delenv("BEEVERFORGE_ROLE", raising=False)
    world.state.holder = Holder(deployment=ME, run="old")
    assert card_state.of(world.project, world.ref, board=world.board).stranded
    out = _the_round()
    assert [c["ref"] for c in out.data["moved"]] == [world.ref], out.message


def test_a_held_claim_with_no_worker_to_say_whose_it_is_leaves_the_card(world, monkeypatch):
    monkeypatch.setattr(claims, "the_workers_deployment", lambda: None)
    world.state.holder = Holder(deployment=ME, run="r1")
    state = card_state.of(world.project, world.ref, board=world.board)
    assert state.kind == card_state.UNREADABLE and ME in state.why
    out = _the_round()
    assert out.data["moved"] == [] and _where(world.ref)[2] != "backlog", out.message


@pytest.mark.parametrize("recorded", [card_state.LEFT, card_state.ASKED])
def test_what_this_record_last_said_does_not_hide_the_other_deployments_job(
        world, monkeypatch, recorded):
    monkeypatch.setattr(card_state, "_from_the_record",
                        lambda *args, **kwargs: (recorded, None, ""))
    world.state.holder = Holder(deployment=OTHER, run="r1")
    state = card_state.of(world.project, world.ref, board=world.board)
    assert state.kind == card_state.HELD_ELSEWHERE and state.started
    world.state.holder = None
    assert card_state.of(world.project, world.ref, board=world.board).kind == recorded


@pytest.fixture
def finished(world, monkeypatch):
    """The merged cards the round went on to finish."""
    from beeverforge.actions import catalog

    refs = []

    async def finish(proj, ref, *, by):
        refs.append(ref)
        return {"delivered": False, "started": False, "said": "looked at"}

    monkeypatch.setattr(catalog, "_finish_a_merged_card", finish)
    return refs


def _the_hourly_round():
    from beeverforge import actions

    by = actions.Actor(id="techlead", display="the Tech Lead", via="techlead", admin=True,
                       scopes=None)
    return asyncio.run(actions.perform("settle_stranded", project=ROOM, apply=True,
                                       only_work=True, finish_merged=True, by=by))


@pytest.mark.parametrize("column", ["In progress", "In review"])
@pytest.mark.parametrize("pull", ["open", "merged"])
def test_a_card_held_elsewhere_with_its_pull_request_there_is_held_elsewhere(
        world, finished, monkeypatch, pull, column):
    monkeypatch.setattr(card_state, "pull_request_of", lambda project, r: (pull, "pr/7"))
    world.board.set_column(issue=world.ref, issue_url="", name=column)
    world.state.holder = Holder(deployment=OTHER, run="r1")
    state = card_state.of(world.project, world.ref, board=world.board)
    assert (state.kind, state.held_by, state.started) == (card_state.HELD_ELSEWHERE, OTHER, True)
    out = _the_hourly_round()
    assert finished == [] and out.data["moved"] == [], out.message
    assert OTHER in out.message


@pytest.mark.parametrize("holder", [None, Holder(deployment=ME, run="old")])
@pytest.mark.parametrize("pull,kind", [("open", card_state.UNKNOWN),
                                       ("merged", card_state.MERGED)])
def test_with_no_other_holder_a_pull_request_reads_as_before(
        world, finished, monkeypatch, pull, kind, holder):
    monkeypatch.setattr(card_state, "pull_request_of", lambda project, r: (pull, "pr/7"))
    world.state.holder = holder
    assert card_state.of(world.project, world.ref, board=world.board).kind == kind
    out = _the_hourly_round()
    assert finished == ([world.ref] if pull == "merged" else []), out.message


def test_a_merged_card_whose_claim_could_not_be_read_is_not_finished(
        world, finished, monkeypatch):
    monkeypatch.setattr(card_state, "pull_request_of", lambda project, r: ("merged", "pr/7"))
    world.state.holder = OSError("the forge did not answer")
    out = _the_hourly_round()
    assert finished == [] and out.data["moved"] == [], out.message
    assert "pr/7 is merged" in out.message and "claim could not be read" in out.message
