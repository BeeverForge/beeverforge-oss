# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import asyncio

import pytest
from temporalio.testing import ActivityEnvironment

from beeverforge import after_merge
from beeverforge.contracts import JobState
from beeverforge.contracts.manifest import PostMergeDeploy
from beeverforge.memory.ledger import DELIVERY, open_loop
from beeverforge.product import events, followup
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import HoldSyncInput, MergedInput

ROOM, LANG, AGENT = "acme", "en", "Nina"


ASKER, ADMIN = "ana-asked-77", "po-admin-12"


#: The requester's own conversation, where the card was asked for and where it is announced.
KEY = f"person:{ASKER}"


TITLE = "Export the list"


PR = "https://forge.example/acme/pull/9"


DEPLOY = PostMergeDeploy(workflow="deploy.yml", env="staging", url="https://stg.acme.example",
                         timeout_minutes=30)


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    """A registered local project with a product role, its board `project init` made, and the SQLite
    store a deployment runs — the card's record and the ledger live in it."""
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    registry = ProjectRegistry()
    registry.add(Project(name=ROOM, repo_path=str(tmp_path), language=LANG,
                         tracker=ProviderRef(kind="local", repo=ROOM, options={}),
                         product=ProductConfig(docs_repo="acme/docs", admins=[ADMIN],
                                               agent_name=AGENT)))
    project = registry.get(ROOM)
    LocalBoardSetup().create(project=project, owner="", title=ROOM, token=None)
    forget_board()
    yield project
    forget_board()


@pytest.fixture
def tracker(deployment):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(deployment)


@pytest.fixture
def board(deployment):
    from beeverforge.adapters.board import build_board

    return build_board(deployment)


@pytest.fixture
def told(monkeypatch) -> list[tuple[str, str]]:
    """What the conversations were told, through the one door every telling goes through."""
    said: list[tuple[str, str]] = []
    monkeypatch.setattr(events, "_tell", lambda project, **kw: said.append(
        (kw["conversation"], kw["text"])) or True)
    monkeypatch.setattr(events, "_preview_offered", lambda project, card: False)
    return said


def _asked_for(project, tracker, board, *, body: str = "an export button on the list") -> str:
    """A card somebody asked for in their own conversation, its delivery owed to them there (the
    promise its filing carries, opened as the door opens it), at its merge: In review."""
    from beeverforge.lifecycle import loops
    from beeverforge.product.module import ProductModule

    ref = tracker.create_ticket(title=TITLE, body=body, requester=ASKER).lstrip("#")
    board.set_column(issue=ref, issue_url="", name="In review")
    loops.owe(project, ref, ProductModule(project)._track_ticket(
        ref, title=TITLE, conversation=KEY, requester=ASKER))
    return ref


def _run(activity_fn, inp):
    """One activity as the worker runs it — its own context, so its event ids are its own."""
    return asyncio.run(ActivityEnvironment().run(activity_fn, inp))


def _settle(ref: str, state: JobState, note: str) -> str:
    return _run(acts.settle_ticket, HoldSyncInput(project=ROOM, issue=ref, state=state.value,
                                                  note=note))


def _the_job_tells_it_merged(ref: str) -> None:
    _run(acts.tell_the_requester_it_merged,
         MergedInput(project=ROOM, issue=ref, pr_url=PR, stages_follow=True))


def _merged_and_held(ref: str, status: str, *, told_first: bool = True) -> str:
    """What the job and its watch write when the deploy is the card's last stage and it is NOT
    seen green: the job's settle at the merge, its telling, and the watch's park with its note —
    the telling before or after the park, as the engine may run the two workflows. Returns the
    note the watch left."""
    assert _settle(ref, JobState.MERGED, after_merge.delivered_when_deployed(DEPLOY)) == "merged"
    if told_first:
        _the_job_tells_it_merged(ref)
    note = after_merge.not_deployed(DEPLOY.env, status, DEPLOY.timeout_minutes, project=ROOM,
                                    issue=ref)
    assert _settle(ref, JobState.ON_HOLD, note) == "on_hold"
    if not told_first:
        _the_job_tells_it_merged(ref)
    return note


def _where(ref: str) -> tuple[str, str, str]:
    """`(state, closed_reason, column_key)` of the card on the local board."""
    from beeverforge.adapters.board_db import connect

    with connect() as conn:
        row = conn.execute("SELECT state, closed_reason, column_key FROM cards "
                           "WHERE project = ? AND ref = ?", (ROOM, int(ref))).fetchone()
    return tuple(row)


def _history(ref: str):
    from beeverforge.lifecycle import record

    return record.read(record.keyed_sink(), ROOM, ref)


def _said_on(tracker, ref: str) -> list[str]:
    return [c.body for c in tracker.comments(f"#{ref}") or []]


def _announced(ref: str) -> str:
    """The delivery's own sentence and its "did it work?", as the door's announcement composes them
    on the green deploy's path (`loops.announce`)."""
    loop = open_loop(DELIVERY, f"cartao-{ref}", owner="product", ts="t",
                     context={"issues": ref, "ticket": "1", "title": TITLE})
    return (followup.delivered_text(loop, agent_name=AGENT, language=LANG)
            + followup.acceptance_question(loop, agent_name=AGENT, language=LANG))
