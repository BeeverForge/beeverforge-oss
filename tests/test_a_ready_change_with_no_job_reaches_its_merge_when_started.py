"""A card whose change is open and ready, with no job behind it, can be started: its job takes the
change to the merge gate. It was turned away as unchanged, and `merge` said the card was not
waiting on a merge, so the only way left was to merge on the forge, outside the platform.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.contracts import stop as stops
from beeverforge.lifecycle import CardEvent, transition
from beeverforge.runtime import endings, job_branch, ready
from beeverforge.runtime.temporal import activities as acts
from tests.test_a_card_set_aside_starts_again_once_what_stopped_it_is_gone import Forge
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (
    _admitted,
    _queued,
    _requeued,
    _start,
    _tracker,
    deployment,  # noqa: F401 — the fixture
    engine,  # noqa: F401 — the fixture
)


@pytest.fixture
def forge(monkeypatch):
    double = Forge(mergeable="clean", checks="success")
    monkeypatch.setattr(job_branch, "_forge_of", lambda project: double)
    monkeypatch.setattr(ready, "branch_tip_time", lambda project, ticket: "")

    def never(_inp):
        raise AssertionError("a card with nothing left to build was rehearsed")

    monkeypatch.setattr(acts, "_do_preflight", never)
    return double


def _left_open(project, stop: str = stops.AGENT_STOPPED) -> str:
    """A card whose job opened a pull request and was then set aside."""
    ref = _queued(project)
    tracker = _tracker(project)
    transition(project, ref, CardEvent.PR_OPENED, by="w", tracker=tracker, event_id="opened",
               facts={job_branch.BRANCH: f"beeverforge/{ref}"})
    stamp = endings.stamp_for(project, ref, tracker=tracker, outcome=endings.SKIPPED,
                              reason="set aside", stop=stop)
    transition(project, ref, CardEvent.SKIPPED, by="a", tracker=tracker, event_id="set-aside",
               facts={endings.ENDED: stamp})
    _requeued(project, ref)
    return ref


@pytest.mark.parametrize("stop", [stops.AGENT_STOPPED, stops.SET_ASIDE, stops.CONFLICT])
def test_a_start_by_name_admits_it_with_no_rehearsal_and_its_job_finds_it_verified(
        deployment, engine, forge, stop):  # noqa: F811
    ref = _left_open(deployment, stop)

    out = _start(ref, by=actions.SYSTEM)

    assert out.ok, out.message
    assert [wf for wf, _ in engine.launched] == [f"beeverforge-acme-{ref}"]
    assert ready.in_the_job("acme", ref).verdict == "fit"


def test_the_pickup_takes_it_and_holds_it_while_it_is_not_ready(deployment, forge):  # noqa: F811
    ref = _left_open(deployment)
    for forge.mergeable, forge.checks in (("dirty", "success"), ("clean", "failure"),
                                          ("clean", "pending")):
        assert _admitted(deployment, [ref]) == []
        _requeued(deployment, ref)
    forge.mergeable, forge.checks = "clean", "success"
    assert _admitted(deployment, [ref]) == [ref]


@pytest.mark.parametrize("stop", [
    stops.GATES_RED, stops.SECRET_ON_THE_FORGE, stops.SECRET_IN_THE_COMMITS,
    stops.SUPPRESSION_ADDED, stops.CHECKS_WEAKENED, stops.SCOPE_TOO_WIDE,
    stops.DOCUMENTS_UNPROVEN])
def test_what_only_the_factory_saw_is_not_gone_because_the_forge_is_green(
        deployment, forge, stop):  # noqa: F811
    assert _admitted(deployment, [_left_open(deployment, stop)]) == []


def _merge_answers(deployment, monkeypatch, status: str, stop: str) -> str:  # noqa: F811
    from beeverforge.runtime.temporal import view as tv

    async def not_at_the_gate(*_a, **_kw):
        raise RuntimeError("this job is not waiting on a merge")

    async def describe():
        return SimpleNamespace(status=SimpleNamespace(name=status))

    monkeypatch.setattr(tv, "answer_merge_gate", not_at_the_gate)
    monkeypatch.setattr(tv, "job_handle", lambda *_a: SimpleNamespace(describe=describe))
    ref = _left_open(deployment, stop)

    out = asyncio.run(actions.perform("merge", by=actions.Actor(id="rob", via="panel", admin=True),
                                      project="acme", issue=ref))

    assert out.code == actions.CONFLICT
    return out.message


@pytest.mark.parametrize("status,said", [("COMPLETED", True), ("RUNNING", False)])
def test_merge_on_a_card_with_no_job_says_that_starting_it_takes_the_change_to_its_merge(
        deployment, engine, forge, monkeypatch, status, said):  # noqa: F811
    message = _merge_answers(deployment, monkeypatch, status, stops.AGENT_STOPPED)

    assert ("takes the change to its merge" in message) is said, message


@pytest.mark.parametrize("stop,mergeable", [(stops.AGENT_STOPPED, "dirty"),
                                            (stops.SECRET_ON_THE_FORGE, "clean")])
def test_merge_does_not_send_a_person_to_a_start_that_would_turn_the_card_away(
        deployment, engine, forge, monkeypatch, stop, mergeable):  # noqa: F811
    forge.mergeable = mergeable

    message = _merge_answers(deployment, monkeypatch, "COMPLETED", stop)

    assert "would turn it away" in message and "takes the change" not in message, message
