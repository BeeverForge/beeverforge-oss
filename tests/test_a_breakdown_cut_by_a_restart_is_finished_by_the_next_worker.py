"""A breakdown cut by a worker restart in the middle of its round is finished by the next worker:
no card twice, the card that was written and not placed placed, and the person reads nothing of a
failure and the summary once.

THE WHOLE CHAIN OF THE ISSUE'S FIRST LINE, IN ONE TEST. A real worker on a test server runs the real
`product_role_break_down` activity (its heartbeat, its telling, its record of what was not filed),
which runs the real `file_issues` over a tracker and a board that outlive the worker. The fakes are
the role's turn (it calls `file_issues` itself) and the role's answer: the three fronts it
decomposes the requirement into. The worker is stopped
while the third card is written and not yet placed; the next worker is handed the same round.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from datetime import timedelta

import pytest
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.roles import product_tools
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import ProductBreakdownInput
from beeverforge.runtime.temporal.workflow import ProductBreakdownWorkflow
from tests.test_a_breakdown_run_again_after_a_partial_filing_files_nothing_twice import (
    ALPHA,
    BETA,
    GAMMA,
    _Forge,
    _front,
    _module,
    _the_record,  # noqa: F401 — a store that keeps a card's record, autouse there and here
)

TQ = "breakdown-cut-by-a-restart-test"


class _CutForge(_Forge):
    """The tracker and board of the test: the worker is stopped under the third card's door."""

    def __init__(self) -> None:
        super().__init__()
        self.cut_here = threading.Event()
        self.cut = True
        self.hold = threading.Event()

    def get_ticket(self, ref: str):
        if self.cut and len(self.cards) == 3:
            self.cut_here.set()
            self.hold.wait(60)
            raise RuntimeError("the worker is gone")
        return super().get_ticket(ref)


@pytest.fixture
def registry(monkeypatch, tmp_path):
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project
    from beeverforge.registry import ProjectRegistry

    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    books = Project(name="books", repo_path="/work/books", language="en",
                    product=ProductConfig(docs_repo="acme/books-docs", admins=["U0ADMIN"],
                                          agent_name="Nina"))
    ProjectRegistry(path).add(books)
    return books


@pytest.fixture
async def env(monkeypatch):
    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    monkeypatch.setattr(wf, "_ROUND_HEARTBEAT", timedelta(seconds=1))
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


def _worker(env, **kw):
    return Worker(env.client, task_queue=TQ, workflows=[ProductBreakdownWorkflow],
                  activities=[activities.product_role_break_down,
                              activities.product_breakdown_did_not_finish],
                  workflow_runner=UnsandboxedWorkflowRunner(), max_cached_workflows=0, **kw)


@pytest.mark.owns_its_engine
async def test_a_breakdown_cut_after_some_cards_is_finished_by_the_next_worker_once(
        env, registry, tmp_path, monkeypatch):
    forge = _CutForge()
    told: list[tuple[str, str]] = []
    runs: list[int] = []
    first_run_over = threading.Event()
    mod, requirement = _module(tmp_path, monkeypatch, forge,
                               [_front(ALPHA), _front(BETA), _front(GAMMA)], read_board=forge.read)
    monkeypatch.setattr(mod, "_born_in_the_queue", lambda *a, **k: None)
    monkeypatch.setattr(mod, "_tracker", lambda: forge)
    monkeypatch.setattr(mod, "_board", lambda: forge)

    def the_real_filing(project, number, *, actor, asked_for, conversation="", requester="",
                        run="", handed=""):
        runs.append(run)
        first = len(runs) == 1
        try:
            drafts = [(f.model_copy(update={"cites": number}), "")
                      for f in (_front(ALPHA), _front(BETA), _front(GAMMA))]
            filed = product_tools.file_cards(mod.project, mod, drafts, requirement, by=actor,
                                             requester=actor, conversation=conversation)
            return [card.made for card in filed.cards]
        finally:
            if first:
                first_run_over.set()

    async def said(project, *, id, conversation, text, room="", **_kw):
        told.append((id, text))

        class _Ack:
            accepted = True

        return _Ack()

    monkeypatch.setattr("beeverforge.roles.breakdown.cards_of", the_real_filing)
    monkeypatch.setattr("beeverforge.product.door.announce", said)
    # WHAT THE PERSON READS is the product role's message, held where that is: here, that it is
    # said once, and that nothing of a failure is
    monkeypatch.setattr(activities, "_the_work_is_told",
                        lambda project, inp, results, queued, lead_told:
                        "The work is ready." if results is not None else "It did not finish.")
    inp = ProductBreakdownInput(project="books", number=66, actor="U0ADMIN", asked_for=True,
                                conversation="C1", room="R1")

    async with _worker(env, graceful_shutdown_timeout=timedelta(0)):
        handle = await env.client.start_workflow(
            ProductBreakdownWorkflow.run, inp, id=f"breakdown-{uuid.uuid4()}", task_queue=TQ)
        assert await asyncio.to_thread(forge.cut_here.wait, 30), "the round never reached card 3"
        assert [c.title for c in forge.cards] == [ALPHA, BETA, GAMMA]
        assert len(forge.placed) == 2, "the third card was placed before the worker was stopped"
    # the worker is gone under the third card: written, never placed. The next one finishes it
    forge.cut = False
    try:
        async with _worker(env):
            rows = await asyncio.wait_for(handle.result(), timeout=90)
    finally:
        # THE FIRST RUN'S THREAD IS LET GO AND WAITED FOR, never left to finish under the
        # assertions: what it does with the error it raises (a log, a write) is over before any
        # of them reads the tracker, by an event it sets itself and not by a pause
        forge.hold.set()
        assert await asyncio.to_thread(first_run_over.wait, 30), "the first run never ended"

    assert [c.title for c in forge.cards] == [ALPHA, BETA, GAMMA], "a card was filed twice"
    assert sorted(issue for issue, _ in forge.placed) == ["101", "102", "103"], forge.placed
    assert [r["ok"] for r in rows] == [True, True, True] and len(runs) == 2
    assert runs[0] == runs[1], "the round run again was not the same round"
    assert len(told) == 1, f"the person was told {len(told)} times: {told}"
    assert "did not finish" not in told[0][1].lower(), told[0][1]
