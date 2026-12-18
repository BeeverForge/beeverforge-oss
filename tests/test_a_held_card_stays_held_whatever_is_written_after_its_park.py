"""A merged card its deploy left undelivered is found by a later green run, whatever was written on
its record after the park (T3, review).

On the local row and the card's real door, with the forge as the one double (a pipeline whose runs
and ancestry are scripted): the card is merged, its watched deploy failed and parked it; then
something else is recorded — the watch ran again and parked it again (what `recheck` does), a
question was asked on it, a person dragged it on the vendor's screen — and a later green run goes
by. HELD IS A CARD WHOSE CHANGE MERGED AND NOTHING HAS DELIVERED, not a card whose last two rows
are exactly the merge and the park.

  * `recheck_held` delivers it without being named;
  * a card it does not deliver is listed with why, never left out of the answer;
  * the move into Done a person is offered is not refused for the wrong reason;
  * `recheck` says why the earlier look did not deliver before it starts another watch;
  * the requester is told once of the delivery itself, not by the merge's telling.
"""
# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

import pytest

from beeverforge.lifecycle import CardEvent, reading, transition
from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (  # noqa: F401
    KEY,
    ROOM,
    _announced,
    _history,
    _merged_and_held,
    _said_on,
    _where,
    board,
    deployment,
    told,
    tracker,
)
from tests.test_a_merged_change_is_delivered_by_a_later_green_deploy import (  # noqa: F401
    MERGE,
    _act,
    _Forge,
    _run,
    held,
)


def _parked_again(world) -> None:
    """The watch ran again (`recheck`) and failed again: a second park by the workflow."""
    moved = transition(world.project, world.ref, CardEvent.PARKED, by="the workflow",
                       facts={"job_state": "on_hold"}, tracker=world.tracker, board=world.board)
    assert not moved.refused, moved.refused


def _a_question(world) -> None:
    moved = transition(world.project, world.ref, CardEvent.QUESTION_ASKED, by="the Tech Lead",
                       why="which environment?", tracker=world.tracker, board=world.board)
    assert not moved.refused, moved.refused


def _dragged_on_the_vendors_screen(world) -> None:
    moved = transition(world.project, world.ref, CardEvent.REORDERED, by="someone",
                       why="moved on the vendor's screen", tracker=world.tracker,
                       board=world.board)
    assert not moved.refused, moved.refused
    assert world.board.set_column(issue=world.ref, issue_url="", name="Needs Tech Intervention") is True


@pytest.fixture
def world(held, deployment, board):
    held.project, held.board = deployment, board
    held.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): True})
    return held


@pytest.mark.parametrize("then", [(), ("again",), ("again", "again"), ("question",),
                                  ("again", "question")])
def test_what_is_written_after_the_park_does_not_unhold_the_card(world, then):
    for step in then:
        {"again": _parked_again, "question": _a_question}[step](world)
    assert reading.held_by_its_deploy(_history(world.ref)), [r.event for r in
                                                              _history(world.ref).rows]


@pytest.mark.parametrize("then", [("again",), ("again", "again"), ("question",)])
def test_the_round_delivers_a_card_it_had_looked_at_once_when_a_later_green_run_goes_by(
        world, then):
    for step in then:
        {"again": _parked_again, "question": _a_question}[step](world)
    out = _act("recheck_held")
    assert out.ok and out.data["delivered"] == [world.ref], out.message
    assert _where(world.ref)[0] == "closed"


def test_a_card_a_person_dragged_on_the_vendors_screen_is_found_without_being_named(world):
    _dragged_on_the_vendors_screen(world)
    assert not reading.held_by_its_deploy(_history(world.ref))   # the record's own rule: not held
    out = _act("recheck_held")
    assert out.ok and out.data["delivered"] == [world.ref], out.message
    assert _where(world.ref)[0] == "closed"


def test_a_card_nothing_green_contains_is_listed_with_why_never_left_out(world):
    world.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): False})
    _parked_again(world)
    _dragged_on_the_vendors_screen(world)
    out = _act("recheck_held")
    assert out.ok and out.data["delivered"] == []
    assert f"#{world.ref}" in out.message, out.message
    assert "nothing to do" not in out.message, out.message


def test_the_move_into_done_is_not_refused_for_a_reason_that_is_not_so(world):
    _parked_again(world)
    _a_question(world)
    out = _act("card_move", issue=world.ref, column="done")
    assert out.ok, out.message
    assert _where(world.ref)[0] == "closed"


def test_recheck_says_why_the_earlier_look_did_not_deliver(world, monkeypatch):
    from beeverforge.actions import catalog

    world.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): False})
    world.state.forge.pr_merged = lambda *, pr: True

    started: list = []

    class _Engine:
        async def start_workflow(self, *args, **kwargs):
            started.append((args, kwargs))

        async def list_workflows(self, query):
            for _ in ():
                yield _

    async def connected():
        return _Engine(), None

    monkeypatch.setattr(catalog, "_connected", connected)
    out = _act("recheck", issue=world.ref)
    assert out.ok and len(started) == 1, out.message
    assert "No later green run was found to contain it" in out.message, out.message


def test_the_requester_hears_the_delivery_itself_once(world):
    before = list(world.told)
    out = _act("recheck_held")
    assert out.data["delivered"] == [world.ref]
    assert world.told[len(before):] == [(KEY, _announced(world.ref))], world.told
    _act("recheck_held")
    assert world.told[len(before):] == [(KEY, _announced(world.ref))], "told twice"
    assert _said_on(world.tracker, world.ref)


# ── the operators are told ONCE of one failed deploy, in the project's language ────────────────

def _the_watch_over(monkeypatch, *, language: str):
    """The activities a watch runs on a failed last-stage deploy — `notify_deploy`, then
    `deploy_failure_detail` — over one forge and one notifier; what the notifier was told."""
    from types import SimpleNamespace

    import beeverforge.factory as factory
    from beeverforge.runtime.temporal import activities as acts

    class _Failing:
        def merge_commit_sha(self, *, pr):
            return MERGE

        def deploy_run_status(self, *, sha, workflow):
            return "failure", "https://github.com/acme/app/actions/runs/77"

        def deploy_failure(self, *, run):
            return {"stage": "deploy / az webapp deploy", "url": "https://ci/77/job",
                    "excerpt": "ERROR: the slot is locked"}

    told: list[tuple[str, str]] = []
    monkeypatch.setattr(acts, "_forge_for", lambda project: _Failing())
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: SimpleNamespace(
        name=name, language=language))
    monkeypatch.setattr(factory, "notifier_for_project", lambda project: SimpleNamespace(
        notify=lambda *, message, level: told.append((message, level))))
    return acts, told


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_one_failed_deploy_tells_the_operators_once_in_the_projects_language(monkeypatch,
                                                                             language):
    import asyncio

    from temporalio.testing import ActivityEnvironment

    from beeverforge.runtime.temporal.io import DeployFailureInput, DeployNotifyInput

    acts, told = _the_watch_over(monkeypatch, language=language)
    asyncio.run(ActivityEnvironment().run(acts.notify_deploy, DeployNotifyInput(
        project="acme", issue="12", status="failure", env="dev", delivers=True,
        run_url="https://github.com/acme/app/actions/runs/77")))
    asyncio.run(ActivityEnvironment().run(acts.deploy_failure_detail, DeployFailureInput(
        project="acme", issue="12", pr_url="https://forge/pr/9", workflow="deploy.yml",
        env="dev", watched="failure")))
    assert len(told) == 1, told
    [(message, level)] = told
    assert level == "error"
    assert "deploy / az webapp deploy" in message and "ERROR: the slot is locked" in message
    assert "https://ci/77/job" in message
    assert ("falhou" in message) == (language == "pt-BR"), message


def test_a_failed_deploy_that_does_not_deliver_the_card_keeps_its_plain_notice(monkeypatch):
    import asyncio

    from temporalio.testing import ActivityEnvironment

    from beeverforge.runtime.temporal.io import DeployNotifyInput

    acts, told = _the_watch_over(monkeypatch, language="en")
    asyncio.run(ActivityEnvironment().run(acts.notify_deploy, DeployNotifyInput(
        project="acme", issue="12", status="failure", env="dev",
        run_url="https://github.com/acme/app/actions/runs/77")))
    [(message, _level)] = told
    assert "deploy failure" in message and "waits for a green deploy" not in message, message
