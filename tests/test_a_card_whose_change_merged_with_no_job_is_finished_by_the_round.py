"""A card whose job was ended from outside and whose pull request merged later is finished by the
hourly round (settle_stranded with `finish_merged`), never left In review for good.

SEEN ON A TRIAL DEPLOYMENT: a job was ended from outside; its pull request stayed open with auto-merge
armed and merged later, with no job behind it. The platform knew (`card_state.of` answers `merged`)
and nothing finished it: no deploy watch started, the card stood In review for ever.

THE CLAIMS:
  1. A work-column card whose change merged and that no job holds is taken to its delivery by the
     round: a project that declares a deploy gets ONE watch on the merge commit; a project that
     declares none has the merge for its delivery, and the card goes to Done through its own door
     (`delivered`, the note and the facts the job's own ending writes).
  2. A card whose deploy was watched and reported red, one whose watch runs, one whose watch ended
     without delivering, and a card whose engine, record or forge could not be read: nothing is
     started, nothing is closed, and the log says why.
  3. One look an hour: a second round while the recheck's watch runs does nothing.
"""
# ruff: noqa: F811 — the bed's fixtures are imported by name

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from beeverforge import after_merge
from beeverforge.runtime import card_state
from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (  # noqa: F401
    DEPLOY,
    ROOM,
    _history,
    _merged_and_held,
    _said_on,
    _where,
    board,
    deployment,
    told,
    tracker,
)
from tests.test_a_merged_change_is_delivered_by_a_later_green_deploy import MERGE, _Forge, _run

PR_URL = "https://forge.example/acme/pull/9"


class _Engine:
    """The durable engine as the round meets it: the watches it already holds (`ids` -> status)
    and the ones started now."""

    def __init__(self, watches=None, unreadable=False):
        self.watches = dict(watches or {})
        self.unreadable = unreadable
        self.started: list = []

    async def list_workflows(self, query):
        from temporalio.client import WorkflowExecutionStatus as S

        if self.unreadable:
            raise OSError("the engine did not answer")
        for wf_id, status in self.watches.items():
            yield SimpleNamespace(id=wf_id, status={"running": S.RUNNING,
                                                    "completed": S.COMPLETED}[status])

    async def start_workflow(self, run, inp, **kwargs):
        if kwargs["id"] in self.watches and self.watches[kwargs["id"]] == "running":
            from temporalio.exceptions import WorkflowAlreadyStartedError

            raise WorkflowAlreadyStartedError(kwargs["id"], "DeployWatchWorkflow")
        self.started.append((inp, kwargs))
        self.watches[kwargs["id"]] = "running"


def _forge(runs=()):
    forge = _Forge(list(runs), contains={})
    forge.pr_merged = lambda *, pr: True
    return forge


@pytest.fixture
def world(deployment, tracker, board, told, monkeypatch):
    from beeverforge.actions import catalog

    ref = tracker.create_ticket(title="Monthly report", body="x").lstrip("#")
    board.set_column(issue=ref, issue_url="", name="In review")
    state = SimpleNamespace(deploy=DEPLOY, forge=_forge(), engine=_Engine(), job=False)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    monkeypatch.setattr(card_state, "pull_request_of", lambda project, r: ("merged", PR_URL))
    monkeypatch.setattr(catalog, "_forge_and_manifest", lambda name: (
        deployment, SimpleNamespace(post_merge_deploy=state.deploy, base_branch="main",
                                    environments=None), state.forge))

    async def connected():
        return state.engine, None

    async def job_on_the_card(project, issue):
        return catalog._JobOnTheCard(running=state.job)

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_job_on_the_card", job_on_the_card)
    return SimpleNamespace(ref=ref, tracker=tracker, board=board, told=told, state=state)


def _the_round():
    from beeverforge import actions

    by = actions.Actor(id="techlead", display="the Tech Lead", via="techlead", admin=True,
                       scopes=None)
    return asyncio.run(actions.perform("settle_stranded", project=ROOM, apply=True,
                                       only_work=True, finish_merged=True, by=by))


# ── 1. the round finishes it ──────────────────────────────────────────────────────────────────

def test_a_project_with_no_deploy_has_the_merge_for_its_delivery(world):
    world.state.deploy = None
    out = _the_round()
    assert out.ok and [c["ref"] for c in out.data["finished"]] == [world.ref], out.message
    assert _where(world.ref)[0] == "closed", _where(world.ref)
    latest = _history(world.ref).latest_move
    assert latest.event == "delivered" and latest.facts["job_state"] == "done"
    assert latest.facts["note"] == after_merge.NOTHING_FOLLOWS
    assert world.state.engine.started == []


def test_a_project_with_a_deploy_gets_one_watch_on_the_merge(world):
    out = _the_round()
    assert out.ok and [c["ref"] for c in out.data["finished"]] == [world.ref], out.message
    [(inp, kwargs)] = world.state.engine.started
    assert inp.issue == world.ref and inp.pr_url == PR_URL and inp.delivers is True
    assert "-recheck-" in kwargs["id"]
    assert _where(world.ref)[0] == "open", "the watch delivers it, not the round"


def test_a_later_green_run_that_contains_the_merge_delivers_it_without_a_watch(world):
    world.state.forge = _forge([_run(4, "c4", "success")])
    world.state.forge.contained = {(MERGE, "c4"): True}
    out = _the_round()
    assert [c["ref"] for c in out.data["finished"]] == [world.ref], out.message
    assert _history(world.ref).latest_move.event == "delivered"
    assert world.state.engine.started == []


# ── 2. what is left alone ─────────────────────────────────────────────────────────────────────

def test_a_card_whose_own_watch_runs_is_left_alone(world):
    world.state.engine.watches = {f"beeverforge-deploy-{ROOM}-{world.ref}": "running"}
    out = _the_round()
    assert out.data["finished"] == [] and world.state.engine.started == []
    assert _where(world.ref)[0] == "open"


def test_a_card_waiting_for_a_green_run_its_watch_reported_red_is_left_alone(world):
    _merged_and_held(world.ref, "failure")
    world.board.set_column(issue=world.ref, issue_url="", name="In review")
    out = _the_round()
    assert out.data["finished"] == [] and world.state.engine.started == []
    assert _history(world.ref).latest_move.event != "delivered"


def test_an_engine_that_could_not_be_read_changes_nothing_and_says_so(world, caplog):
    world.state.engine.unreadable = True
    with caplog.at_level(logging.INFO):
        out = _the_round()
    assert out.data["finished"] == [] and world.state.engine.started == []
    assert "BEEVERFORGE_DEPLOY_WATCHES_UNREAD" in caplog.text
    assert "BEEVERFORGE_MERGED_CARD_LEFT" in caplog.text
    assert "could not say whether a deploy watch exists" in caplog.text, (
        "the round looked at the engine only through the check, not before it")


def test_a_forge_that_could_not_be_read_changes_nothing_and_says_so(world, caplog):
    def broken(branch):
        raise OSError("the forge did not answer")

    world.state.forge.pr_for_head = broken
    with caplog.at_level(logging.INFO):
        out = _the_round()
    assert out.data["finished"] == [] and world.state.engine.started == []
    assert "BEEVERFORGE_MERGED_CARD_LEFT" in caplog.text and "forge" in caplog.text


def test_a_card_a_job_holds_again_is_not_finished_from_under_it(world):
    world.state.job = True
    out = _the_round()
    assert out.data["finished"] == [] and world.state.engine.started == []


# ── 3. one look an hour ───────────────────────────────────────────────────────────────────────

def test_a_second_round_while_the_watch_runs_does_nothing(world):
    _the_round()
    assert len(world.state.engine.started) == 1
    again = _the_round()
    assert again.data["finished"] == [] and len(world.state.engine.started) == 1


def test_a_watch_that_ended_without_delivering_is_not_started_again_by_itself(world):
    _the_round()
    [wf_id] = list(world.state.engine.watches)
    world.state.engine.watches[wf_id] = "completed"
    _the_round()
    assert len(world.state.engine.started) == 1


def test_a_round_that_is_not_asked_to_finish_leaves_the_merged_card(world):
    from beeverforge import actions

    by = actions.Actor(id="techlead", display="t", via="techlead", admin=True, scopes=None)
    out = asyncio.run(actions.perform("settle_stranded", project=ROOM, apply=True,
                                      by=by))
    assert out.data["finished"] == [] and world.state.engine.started == []


# ── 4. the moments between two reads ──────────────────────────────────────────────────────────

def test_a_card_whose_job_is_still_in_its_last_steps_is_not_finished_from_under_it(world,
                                                                               monkeypatch):
    """The pull request merged a second ago and the job is still ending: the engine lists it, so
    the card's state is the job's, and the round starts nothing."""
    monkeypatch.setattr(card_state, "running_jobs", lambda: [
        {"project": ROOM, "issue": world.ref, "status": "running", "state": "merged"}])
    out = _the_round()
    assert out.data["finished"] == [] and world.state.engine.started == []
    assert _where(world.ref)[0] == "open"


def test_two_looks_at_once_start_one_watch_whatever_each_read_of_the_engine_said(world,
                                                                             monkeypatch):
    """Both rounds read "no watch" before either started one: the second start is refused by the
    engine for the merge's own id, and that is a conflict, never a second watch."""
    from beeverforge.actions import catalog

    async def nothing_yet(client, project, issue):
        return []

    monkeypatch.setattr(catalog, "_watches_of", nothing_yet)
    by = SimpleNamespace(id="techlead")
    first = asyncio.run(catalog._recheck(project=ROOM, issue=world.ref, by=by))
    second = asyncio.run(catalog._recheck(project=ROOM, issue=world.ref, by=by))
    assert first.ok and not second.ok and second.code == catalog.CONFLICT
    assert len(world.state.engine.started) == 1


def test_two_rounds_at_once_deliver_a_project_with_no_deploy_once(world):
    from beeverforge import actions

    world.state.deploy = None
    by = actions.Actor(id="techlead", display="the Tech Lead", via="techlead", admin=True,
                       scopes=None)

    async def both():
        return await asyncio.gather(*(actions.perform(
            "settle_stranded", project=ROOM, apply=True, finish_merged=True, by=by)
            for _ in range(2)))

    asyncio.run(both())
    delivered = [m for m in _history(world.ref).rows if m.event == "delivered"]
    assert len(delivered) == 1 and _where(world.ref)[0] == "closed"


def test_a_project_whose_manifest_cannot_be_read_is_left_alone_and_says_so(world, monkeypatch,
                                                                       caplog):
    from beeverforge.actions import catalog

    def unreadable(name):
        raise FileNotFoundError("project.yaml")

    monkeypatch.setattr(catalog, "_forge_and_manifest", unreadable)
    with caplog.at_level(logging.INFO):
        out = _the_round()
    assert out.data["finished"] == [] and world.state.engine.started == []
    assert _where(world.ref)[0] == "open"
    assert "BEEVERFORGE_MERGED_CARD_LEFT" in caplog.text and "manifest" in caplog.text


def test_the_rounds_own_step_finishes_the_card_and_says_which_in_the_log(world, caplog):
    from beeverforge.runtime.temporal.activities import _the_rounds_merged_cards

    world.state.deploy = None
    with caplog.at_level(logging.INFO):
        asyncio.run(_the_rounds_merged_cards(SimpleNamespace(name=ROOM)))
    assert _where(world.ref)[0] == "closed"
    assert f"BEEVERFORGE_MERGED_CARDS_FINISHED {ROOM}: #{world.ref}" in caplog.text


def test_the_rounds_step_never_raises_and_says_so_when_the_act_does(world, monkeypatch, caplog):
    from beeverforge import actions
    from beeverforge.runtime.temporal.activities import _the_rounds_merged_cards

    async def broken(*_a, **_k):
        raise RuntimeError("the act fell over")

    monkeypatch.setattr(actions, "perform", broken)
    with caplog.at_level(logging.INFO):
        asyncio.run(_the_rounds_merged_cards(SimpleNamespace(name=ROOM)))
    assert "BEEVERFORGE_MERGED_CARDS_FAILED" in caplog.text


def test_an_operators_check_does_not_start_a_second_watch_beside_a_running_one(world):
    from beeverforge.actions import catalog

    world.state.engine.watches = {f"beeverforge-deploy-{ROOM}-{world.ref}": "running"}
    out = asyncio.run(catalog._recheck(project=ROOM, issue=world.ref, by=SimpleNamespace(id="x")))
    assert not out.ok and out.code == catalog.CONFLICT and world.state.engine.started == []


def test_an_operators_check_started_on_an_engine_that_could_not_be_read_starts_nothing(world):
    from beeverforge.actions import catalog

    world.state.engine.unreadable = True
    out = asyncio.run(catalog._recheck(project=ROOM, issue=world.ref, by=SimpleNamespace(id="x")))
    assert not out.ok and out.code == catalog.UNAVAILABLE and world.state.engine.started == []


def test_a_second_look_that_reads_the_card_before_the_first_one_moved_it_delivers_nothing_twice(
        world, caplog):
    """What two rounds at once do, made certain: the second reads the card as it was in review
    (the board has not yet shown the first's move) and decides to deliver it again."""
    world.state.deploy = None
    with caplog.at_level(logging.INFO):
        assert _the_round().data["finished"], "the control did not deliver"
        world.board.set_column(issue=world.ref, issue_url="", name="In review")

        _the_round()

    delivered = [m for m in _history(world.ref).rows if m.event == "delivered"]
    assert len(delivered) == 1
    assert caplog.text.count("BEEVERFORGE_DELIVERED_AT_THE_MERGE") == 1


def test_a_record_that_cannot_be_read_changes_nothing_and_says_so(world, monkeypatch, caplog):
    from beeverforge.actions import catalog

    monkeypatch.setattr(catalog, "_the_cards_record",
                        lambda proj, issue: (None, "the card's record would not answer"))
    with caplog.at_level(logging.INFO):
        out = _the_round()
    assert out.data["finished"] == [] and world.state.engine.started == []
    assert _where(world.ref)[0] == "open"
    assert "BEEVERFORGE_MERGED_CARD_LEFT" in caplog.text and "would not answer" in caplog.text


def test_a_job_list_that_could_not_be_read_changes_nothing(world, monkeypatch):
    monkeypatch.setattr(card_state, "running_jobs", lambda: None)
    out = _the_round()
    assert not out.ok and out.code == "unavailable" and world.state.engine.started == []
    assert _where(world.ref)[0] == "open"


def test_the_watches_of_a_card_are_its_own_and_not_those_of_a_card_whose_key_starts_the_same(world):
    from beeverforge.actions import catalog

    mine = f"beeverforge-deploy-{ROOM}-{world.ref}"
    world.state.engine.watches = {mine: "running", f"{mine}-recheck-1a2b3c4d": "completed",
                                  f"{mine}0": "running"}

    found = asyncio.run(catalog._watches_of(world.state.engine, ROOM, world.ref))

    assert sorted(found) == [(mine, "running"), (f"{mine}-recheck-1a2b3c4d", "completed")]


def test_the_watches_of_a_card_are_unknown_not_none_when_the_engine_cannot_be_asked(world):
    from beeverforge.actions import catalog

    world.state.engine.unreadable = True

    assert asyncio.run(catalog._watches_of(world.state.engine, ROOM, world.ref)) is None


# ── 5. what the answer says, and what a review asked ──────────────────────────────────────────

def test_a_watch_that_died_is_started_again_once_and_the_card_its_park_took_out_ends_the_repeat(
        world):
    """The engine forgot the ended watch (the job ended from outside and wrote nothing): the round
    starts one more. That watch ends red and PARKS the card, which leaves the work column; the
    round never looks at it again, whatever the engine's list says from then on."""
    out = _the_round()
    assert [c["ref"] for c in out.data["finished"]] == [world.ref]
    assert len(world.state.engine.started) == 1
    world.state.engine.watches.clear()          # the engine's retention took the ended watch

    world.board.set_column(issue=world.ref, issue_url="", name="Needs Tech Intervention")   # the park
    for _ in range(2):
        again = _the_round()
        assert again.data["finished"] == [] and again.data["stays"] == []
        world.state.engine.watches.clear()

    assert len(world.state.engine.started) == 1
    assert _where(world.ref)[2] == "needs_action"


def test_the_round_leaves_a_stranded_needs_action_card_where_it_is_and_the_action_alone_moves_it(
        world, monkeypatch):
    from beeverforge import actions
    from beeverforge.runtime.temporal.activities import _the_rounds_merged_cards

    other = world.tracker.create_ticket(title="Stranded", body="x").lstrip("#")
    merged_one = card_state.pull_request_of
    monkeypatch.setattr(card_state, "pull_request_of", lambda project, ref: (
        ("", "") if str(ref).lstrip("#") == other else merged_one(project, ref)))
    world.board.set_column(issue=other, issue_url="", name="Needs Tech Intervention")
    said_before = list(_said_on(world.tracker, other))

    asyncio.run(_the_rounds_merged_cards(SimpleNamespace(name=ROOM)))

    assert _where(other)[2] == "needs_action", "the round moved a card it was not asked to touch"
    assert _said_on(world.tracker, other) == said_before
    by = actions.Actor(id="op", display="an operator", via="panel", admin=True, scopes=None)
    asyncio.run(actions.perform("settle_stranded", project=ROOM, apply=True, by=by))
    assert _where(other)[2] != "needs_action", "the control: the action alone does move it"


def test_a_card_the_round_delivered_is_listed_as_delivered_not_as_staying(world):
    world.state.deploy = None
    out = _the_round()
    assert [c["ref"] for c in out.data["finished"]] == [world.ref]
    assert out.data["stays"] == [] and "stays in" not in out.message
    assert "stay where something holds them" not in out.message
    assert f"#{world.ref}" in out.message and "Done" in out.message


def test_a_card_whose_watch_was_started_stays_and_the_line_says_so(world):
    out = _the_round()
    assert [c["ref"] for c in out.data["stays"]] == [world.ref]
    assert "stays in" in out.message and "reading the" in out.message


def test_a_card_whose_state_could_not_be_told_is_left_with_a_line_and_a_row(world, monkeypatch,
                                                                       caplog):
    from beeverforge.adapters.forge import registry

    def broken(*_a, **_k):
        raise OSError("the forge did not answer")

    # card_state's OWN read of the forge, broken at its lowest layer
    monkeypatch.setattr(card_state, "pull_request_of", card_state._forge_pull_request)
    monkeypatch.setattr(registry, "build_forge", broken)
    with caplog.at_level(logging.INFO):
        out = _the_round()
    assert out.data["finished"] == [] and world.state.engine.started == []
    assert [c["ref"] for c in out.data["stays"]] == [world.ref]
    assert "could not be told" in out.message
    assert f"BEEVERFORGE_MERGED_CARD_LEFT {ROOM}#{world.ref}" in caplog.text


def test_a_card_whose_state_could_not_be_told_is_said_only_when_the_round_finishes(world,
                                                                               monkeypatch):
    from beeverforge import actions
    from beeverforge.adapters.forge import registry

    monkeypatch.setattr(card_state, "pull_request_of", card_state._forge_pull_request)
    monkeypatch.setattr(registry, "build_forge", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    by = actions.Actor(id="techlead", display="t", via="techlead", admin=True, scopes=None)
    out = asyncio.run(actions.perform("settle_stranded", project=ROOM, apply=True, by=by))
    assert out.data["stays"] == []


def test_a_job_list_that_cannot_be_read_is_unavailable_for_the_check_and_for_the_delivery(
        world, monkeypatch):
    from beeverforge.actions import catalog

    async def cannot_tell(project, issue):
        return catalog._JobOnTheCard(cannot_tell="the engine could not be asked")

    monkeypatch.setattr(catalog, "_job_on_the_card", cannot_tell)
    for deploy in (DEPLOY, None):
        world.state.deploy = deploy
        out = asyncio.run(catalog._recheck(project=ROOM, issue=world.ref,
                                           by=SimpleNamespace(id="x")))
        assert not out.ok and out.code == catalog.UNAVAILABLE
    assert _where(world.ref)[0] == "open"


def test_the_comment_that_says_why_is_on_the_card(world):
    world.state.deploy = None
    _the_round()
    said = " ".join(_said_on(world.tracker, world.ref))
    assert after_merge.NOTHING_FOLLOWS in said


def test_the_recheck_action_itself_delivers_a_project_that_declares_no_deploy(world):
    from beeverforge import actions

    world.state.deploy = None
    by = actions.Actor(id="op", display="an operator", via="panel", admin=True, scopes=None)
    out = asyncio.run(actions.perform("recheck", project=ROOM, issue=world.ref, by=by))
    assert out.ok and out.data["delivered"] is True, out.message
    assert _where(world.ref)[0] == "closed" and world.state.engine.started == []


def test_a_job_list_that_fails_between_the_check_and_the_delivery_delivers_nothing(world,
                                                                              monkeypatch):
    from beeverforge.actions import catalog

    world.state.deploy = None
    answers = [catalog._JobOnTheCard(running=False),
               catalog._JobOnTheCard(cannot_tell="the engine could not be asked")]

    async def second_look_fails(project, issue):
        return answers.pop(0)

    monkeypatch.setattr(catalog, "_job_on_the_card", second_look_fails)
    out = asyncio.run(catalog._recheck(project=ROOM, issue=world.ref, by=SimpleNamespace(id="x")))
    assert not out.ok and out.code == catalog.UNAVAILABLE
    assert _where(world.ref)[0] == "open"
