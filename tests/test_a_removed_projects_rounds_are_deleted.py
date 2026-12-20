"""A project taken out of the registry takes its scheduled rounds with it (#695).

`project remove` wrote the registry and left the project's four schedules on the engine. Measured
on a deployment: each went on firing, hourly, for a project nobody held, and logged an error every
time (`techlead watch: project '<name>' is not in the registry`). Enabling made the rounds (#243)
and `rounds: off` deleted them; removing was the case that did neither.

TWO DOORS. The removal deletes them, and says so in one sentence when the engine could not be asked;
and a round that fires for a project this deployment does not hold deletes the project's rounds
itself, which is what ends the ones that earlier removals left.

WHAT IS NEVER EVIDENCE THAT A PROJECT IS GONE: a registry file that is missing, blank, only comments
or unreadable, or an entry that does not build. A worker whose volume was not mounted would delete every round of
every project.

The engine is faked: a client that records the schedules it holds. No server, and nothing here waits
for a clock to go by: the engine that never answers never does, so its bound is the only way out.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
from tests.test_a_project_s_rounds_follow_its_enabled_switch import _Engine, _register, _run

PROJECT, OTHER = "acme", "globex"


def _four(name: str) -> set[str]:
    from beeverforge.runtime.temporal import schedule as s

    return {f"{prefix}-{name}" for prefix in (
        s.WATCH_SCHEDULE_PREFIX, s.OKF_SCHEDULE_PREFIX, s.CARD_QUESTION_SCHEDULE_PREFIX,
        s.PRODUCT_SCHEDULE_PREFIX)}


class _Silent(_Engine):
    """It takes the connection and answers no deletion."""

    def get_schedule_handle(self, sid):
        class _Handle:
            async def delete(self, *_a, **_k):
                await asyncio.Event().wait()

        return _Handle()


class _Gone(_Engine):
    """It refuses every deletion, as an engine that went away after the connection does."""

    def get_schedule_handle(self, sid):
        class _Handle:
            async def delete(self, *_a, **_k):
                from temporalio.service import RPCError, RPCStatusCode

                raise RPCError("connection reset", RPCStatusCode.UNAVAILABLE, b"")

        return _Handle()


def _serve(monkeypatch, engine):
    from beeverforge.runtime.temporal import schedule

    async def _connect(*_a, **_k):
        if isinstance(engine, Exception):
            raise engine
        return engine

    monkeypatch.setattr(schedule, "connect", _connect)
    return engine


@pytest.fixture
def engine(tmp_path, monkeypatch):
    _register(tmp_path, monkeypatch, enabled=True)
    _register(tmp_path, monkeypatch, enabled=True, name=OTHER)
    return _serve(monkeypatch, _Engine(_four(PROJECT) | _four(OTHER) | {"beeverforge-poller"}))


def _remove(name: str = PROJECT):
    from beeverforge import actions
    from beeverforge.actions.base import Actor

    return _run(actions.perform("project_remove", by=Actor(id="t", via="test", admin=True),
                                project=name))


def _registered() -> list[str]:
    from beeverforge.registry import ProjectRegistry

    return sorted(p.name for p in ProjectRegistry().list())


# ── the removal ─────────────────────────────────────────────────────────────────────────────────

def test_removing_a_project_deletes_its_rounds_and_nobody_elses(engine):
    outcome = _remove()
    assert outcome.ok, outcome.message
    assert _registered() == [OTHER]
    assert engine.existing == _four(OTHER) | {"beeverforge-poller"}
    assert "not deleted" not in outcome.message


def test_what_a_boot_schedules_for_a_project_is_what_its_removal_deletes(engine):
    """The set is the boot's own: a fifth per-project schedule that the removal does not know
    would be left behind, and this is where it is seen."""
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import schedule

    registry = ProjectRegistry()
    held = registry.get(PROJECT)
    registry.remove(PROJECT)
    registry.add(held.model_copy(update={"product": ProductConfig(docs_repo="acme/context")}))
    engine.existing.clear()

    async def boot():
        for ensure in (schedule.ensure_techlead_watch, schedule.ensure_product_sweeps,
                       schedule.ensure_okf_refresh, schedule.ensure_card_question_sweeps):
            await ensure()

    _run(boot())
    made = {sid for sid in engine.existing if sid.endswith(f"-{PROJECT}")}
    assert made == _four(PROJECT), "the boot did not schedule the four this file speaks of"
    _remove()
    assert not {sid for sid in engine.existing if sid.endswith(f"-{PROJECT}")}


def test_a_round_that_is_already_gone_is_no_error(engine):
    engine.existing -= _four(PROJECT)
    outcome = _remove()
    assert outcome.ok, outcome.message
    assert _registered() == [OTHER]
    assert "not deleted" not in outcome.message


def _said_what_was_left(outcome) -> None:
    assert outcome.ok, outcome.message
    assert _registered() == [OTHER], "the engine's failure kept the project registered"
    assert "not deleted" in outcome.message
    # how they go: by themselves, or by the engine's own command, for each by its id
    assert "next time they run" in outcome.message
    assert "temporal schedule delete --schedule-id" in outcome.message
    for sid in _four(PROJECT):
        assert sid in outcome.message


def test_an_engine_that_cannot_be_reached_is_named_and_the_project_is_removed(engine, monkeypatch):
    _serve(monkeypatch, RuntimeError("connection refused by engine.example:7233"))
    outcome = _remove()
    _said_what_was_left(outcome)
    assert "connection refused by engine.example:7233" in outcome.message


def test_an_engine_that_goes_away_during_the_removal_is_named_too(engine, monkeypatch):
    _serve(monkeypatch, _Gone(_four(PROJECT)))
    outcome = _remove()
    _said_what_was_left(outcome)
    assert "connection reset" in outcome.message


def test_an_engine_that_never_answers_does_not_hold_the_removal(engine, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_ENGINE_DEADLINE", "0.01")
    _serve(monkeypatch, _Silent(_four(PROJECT)))
    outcome = _remove()
    _said_what_was_left(outcome)
    assert "did not answer within 0.01s" in outcome.message


def test_a_name_nobody_registered_deletes_no_schedule(engine):
    engine.existing |= _four("gone-before")
    outcome = _remove("gone-before")
    assert not outcome.ok
    assert _four("gone-before") <= engine.existing


# ── the round whose project is gone ─────────────────────────────────────────────────────────────

ROUNDS = {
    "techlead_watch": PROJECT,
    "card_question_sweep": PROJECT,
    "product_sweep": PROJECT,
    "refresh_knowledge": KnowledgeRefreshInput(project=PROJECT),
}


def _fire(name: str):
    from beeverforge.runtime.temporal import activities

    return _run(getattr(activities, name)(ROUNDS[name]))


def _warned(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.fixture
def orphaned(tmp_path, monkeypatch):
    """What a removal before this rule left: the schedules, and no project."""
    _register(tmp_path, monkeypatch, enabled=True, name=OTHER)
    return _serve(monkeypatch, _Engine(_four(PROJECT) | _four(OTHER)))


@pytest.mark.parametrize("name", sorted(ROUNDS))
def test_an_orphan_round_deletes_itself_and_logs_one_line(name, orphaned, caplog):
    with caplog.at_level(logging.INFO):
        assert _fire(name) == "no-project"
    assert orphaned.existing == _four(OTHER)
    said = _warned(caplog)
    assert len(said) == 1, said
    assert "BEEVERFORGE_ORPHAN_SCHEDULE" in said[0] and PROJECT in said[0]


@pytest.mark.parametrize("name", sorted(ROUNDS))
def test_the_last_projects_round_deletes_itself_too(name, orphaned):
    """The boot keeps every schedule when its registry lists nothing, so this is the one door left
    for the deployment whose only project was removed."""
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().remove(OTHER)
    assert _fire(name) == "no-project"
    assert _four(PROJECT).isdisjoint(orphaned.existing)


#: What the file holds when it cannot say that a project is gone.
CANNOT_SAY = {
    "missing": None, "blank": "", "blank lines": "\n  \n", "only comments": "# put yours here\n",
    "no list of projects": "other: 1\n", "a list with nothing in it": "projects:\n",
    "unreadable": "projects: [unclosed",
    "an entry that does not build": f"projects:\n  {PROJECT}:\n    name: 7\n",
}


@pytest.mark.parametrize("held", CANNOT_SAY)
@pytest.mark.parametrize("name", sorted(ROUNDS))
def test_a_registry_that_cannot_say_deletes_nothing(name, held, orphaned, caplog):
    from beeverforge.registry import ProjectRegistry

    path = ProjectRegistry().path
    if CANNOT_SAY[held] is None:
        path.unlink()
    else:
        path.write_text(CANNOT_SAY[held])
    before = set(orphaned.existing)
    try:
        _fire(name)
    except Exception:  # noqa: BLE001 — how the round reports it is its own; what it keeps is ours
        pass
    assert orphaned.existing == before
    kept = [r.getMessage() for r in caplog.records if "its rounds are kept" in r.getMessage()]
    # a file that says nothing is read, and an entry that does not build is there: only what could
    # not be read is said here
    assert len(kept) == (held == "unreadable"), kept
    assert all(PROJECT in line for line in kept)


def test_an_orphan_the_engine_would_not_delete_is_said_once_and_tried_at_the_next_run(
        orphaned, monkeypatch, caplog):
    _serve(monkeypatch, _Gone(_four(PROJECT)))
    with caplog.at_level(logging.INFO):
        assert _fire("techlead_watch") == "no-project"
    said = _warned(caplog)
    assert len(said) == 1, said
    assert "connection reset" in said[0] and "next run" in said[0]


def test_a_registered_projects_round_keeps_its_schedules(engine):
    from beeverforge.runtime.temporal import schedule

    before = set(engine.existing)
    assert _run(schedule.retire_the_rounds_of_a_project_not_held(PROJECT)) is False
    assert engine.existing == before


def test_the_knowledge_round_ends_at_the_project_that_is_gone(monkeypatch):
    """Its other steps each read the project again: without it one raised, and the rest said
    nothing anybody needed. The word is new, so no recorded history holds it and none replays
    differently."""
    from beeverforge.runtime.temporal import workflow as wf

    ran: list[str] = []

    async def execute(step, *_a, **_k):
        ran.append(step.__name__)
        return "no-project" if step.__name__ == "refresh_knowledge" else {"said": "", "more": False}

    monkeypatch.setattr(wf.workflow, "patched", lambda _marker: True)
    monkeypatch.setattr(wf.workflow, "execute_activity", execute)
    assert _run(wf.KnowledgeRefreshWorkflow().run(PROJECT)) == "no-project"
    assert ran == ["refresh_knowledge"]
