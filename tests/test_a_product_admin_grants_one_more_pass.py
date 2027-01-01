"""A person who administers the product gives ONE more pass to a card waiting at its merge gate
with none left.

WHAT WAS WRONG. The number of passes a person may ask for is the operator's and is stamped on the
job when it starts, so a card in flight whose passes were spent could only be merged with what was
wrong in it, or discarded with its pull request.

Proven on the real `JobWorkflow` in a time-skipping engine, through the act every door calls (the
catalogue row, the card's door on a real local board, the seam that seals), on two projects that
differ: one in English whose people answer first, one in Portuguese whose Tech Lead is a session.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from types import SimpleNamespace

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.client import Client, WorkflowFailureError
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import CancelledError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh  # noqa: F401

from beeverforge import gate_seal
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.contracts.run import KeptWork
from beeverforge.lifecycle.ports import Ports
from beeverforge.product.voice import card_refused, grant_said
from beeverforge.runtime import kept
from beeverforge.runtime.temporal import view, vocabulary
from beeverforge.runtime.temporal.activities import card_pass_granted
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    ClaimInput,
    HoldSyncInput,
    JobParams,
    PassGrantedInput,
    PromoteInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

ADMIN, ASKER, STRANGER = "po-admin-12", "ana-asked-77", "somebody-else-42"
WHY = ("The review found that this change and its neighbour rewrite one section in opposite "
       "ways.\nOne coordinated correction was approved: keep the first, extend it.")
SHAPES = {
    "orchard": {"language": "en", "job": {}, "offers": "grants one more pass",
                "note": "One more pass granted", "requester": "grant this card one more pass"},
    "kiln": {"language": "pt-BR", "job": {"lead_is_a_session": True, "stops_have_codes": True,
                                          "branch_prefix": "kiln", "sandbox": "worktree"},
             "offers": "grants one more pass", "note": "Mais uma passagem liberada",
             "requester": "liberar mais uma passada"},
}


@activity.defn(name="wake_tech_lead")
async def mock_wake(project: str) -> str:
    return ""


@activity.defn(name="say_who_acts")
async def mock_who_acts(inp) -> bool:
    return True


@activity.defn(name="promote_staging")
async def mock_promote(inp: PromoteInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.AWAITING_PROD_APPROVAL)


#: `card_pass_granted` is the real one: it writes the card's record through the card's door
MOCKS = [*head.MOCKS, mock_wake, mock_who_acts, mock_promote, card_pass_granted]


@pytest.fixture(params=sorted(SHAPES))
def shape(request, tmp_path, monkeypatch):
    """A registered project with a product role, its own board, and a card waiting in review."""
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    name = request.param
    said = SHAPES[name]
    registry = ProjectRegistry()
    registry.add(Project(name=name, repo_path=str(tmp_path), language=said["language"],
                         tracker=ProviderRef(kind="local", repo=name, options={}),
                         product=ProductConfig(docs_repo=f"{name}/docs", admins=[ADMIN])))
    project = registry.get(name)
    LocalBoardSetup().create(project=project, owner="", title=name, token=None)
    forget_board()
    tracker, board = build_tracker(project), build_board(project)
    ref = tracker.create_ticket(title="Export the list", body="an export button", requester=ASKER)
    board.set_column(issue=ref, issue_url="", name="In review")
    yield SimpleNamespace(name=name, project=project, tracker=tracker, ref=ref.lstrip("#"),
                          **said)
    forget_board()


@pytest.fixture
async def env(monkeypatch):
    from beeverforge.product import release
    from beeverforge.runtime.temporal import standing

    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    address = e.client.service_client.config.target_host

    async def _client():
        # THE ACT'S OWN CLIENT, on the loop the product side keeps: the engine is the real one
        return await Client.connect(address, namespace=e.client.namespace,
                                    data_converter=pydantic_data_converter)

    monkeypatch.setattr(release, "_client", _client)
    standing._forget_the_standing_loop()
    try:
        yield e
    finally:
        standing._forget_the_standing_loop()
        await e.shutdown()


def _worker(env, *instead):
    """The job's worker, each of `instead` in the place of the activity of its name."""
    named = {getattr(a, "__temporal_activity_definition").name: a for a in (*MOCKS, *instead)}
    return Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                  activities=list(named.values()))


async def _start(env, shape, **job):
    from beeverforge.runtime.temporal.view import job_id

    params = JobParams(project=shape.name, issue=shape.ref,
                       merge_deadline_days=3650, language=shape.language,
                       **{"promote": False, **shape.job, **job})
    return await env.client.start_workflow(
        JobWorkflow.run, params, id=job_id(shape.name, shape.ref), task_queue=gate.TQ)


async def _until_left(h, left: int, *, passes: int | None = None) -> dict:
    async def look():
        g = await h.query(JobWorkflow.awaiting_merge)
        return g if (g and not g.get("working") and g.get("adjusts_left") == left
                     and (passes is None or len(head._ADJUSTS) == passes)) else None
    return await gate._until(f"the gate with {left} pass(es) left", look)


async def _act(shape, who: str, reason: str = WHY, number: str | None = None):
    """The act as every door calls it."""
    from beeverforge import actions
    from beeverforge.policy.authz import PRODUCT

    by = actions.Actor(id=who, display=who, via="panel", admin=False,
                       scopes=frozenset({PRODUCT}))
    return await asyncio.to_thread(lambda: asyncio.run(actions.perform(
        "product_grant_pass", by=by, project=shape.name, number=number or shape.ref,
        reason=reason)))


def _comments(shape) -> list[str]:
    return [c.body for c in shape.tracker.comments(f"#{shape.ref}")]


def _recorded(shape) -> list:
    from beeverforge.lifecycle import record

    history = record.read(record.keyed_sink(), shape.name, shape.ref)
    return [row for row in history.rows if row.event == "pass_granted"]


async def _on_the_record(shape):
    """The one `pass_granted` of the card, once its job has written it and said it there."""
    async def look():
        # the row is written first and the comment after it: both, or neither is read yet
        return _recorded(shape) if any(shape.note in c for c in _comments(shape)) else None
    [row] = await gate._until("the grant on the card's record", look)
    return row


async def _spent(env, shape, **job):
    """A job of a project allowing one pass, that pass asked for and made."""
    h = await _start(env, shape, adjust_passes=1, **job)
    await _until_left(h, 1)
    await answer_merge_gate(h, "adjust", "move the button", ASKER)
    await _until_left(h, 0, passes=1)
    return h


async def test_one_grant_is_one_more_pass_on_the_same_pull_request(env, shape, caplog):
    async with _worker(env):
        h = await _spent(env, shape)
        before = await h.query(JobWorkflow.awaiting_merge)
        assert "granted_passes" not in before and before["adjust_passes"] == 1
        assert shape.offers in before["note"], before["note"]

        with caplog.at_level(logging.INFO, logger="beeverforge.actions"):
            out = await _act(shape, ADMIN)

        assert out.ok, out.message
        assert (out.data["passes"], out.data["granted"]) == (2, 1)
        after = await _until_left(h, 1)
        assert (after["adjust_passes"], after["granted_passes"]) == (2, 1)
        assert after["pr_url"] == before["pr_url"] and shape.offers not in after["note"]
        assert len(head._ADJUSTS) == 1, "the grant ran a pass by itself"
        row = await _on_the_record(shape)

        # the card says who, why, whole
        [note] = [c for c in _comments(shape) if shape.note in c]
        assert ADMIN in note and all(line in note for line in WHY.splitlines())
        # …its record says who and when
        assert row.by == ADMIN and row.ts and row.why == WHY
        # …and the audit line says who asked for which card, the reason as its length
        [line] = [r.getMessage() for r in caplog.records
                  if r.getMessage().startswith("action=product_grant_pass")]
        assert ADMIN in line and "ok=True" in line and str(len(WHY)) in line

        again = await _act(shape, ADMIN)
        assert not again.ok and again.code == "conflict", again.message
        assert len(_recorded(shape)) == 1, "a grant that was refused was recorded"

        await answer_merge_gate(h, "adjust", "keep the first, extend it", ASKER)
        spent = await _until_left(h, 0, passes=2)
        assert head._ADJUSTS[1].pr_url == head._ADJUSTS[0].pr_url == before["pr_url"]
        assert head._ADJUSTS[1].branch_prefix == head._ADJUSTS[0].branch_prefix
        assert head._ADJUSTS[1].change == head._ADJUSTS[0].change
        assert spent["adjust_passes"] == 2

        # one more, this time for the review comments
        assert (await _act(shape, ADMIN)).ok
        await _until_left(h, 1)
        await answer_merge_gate(h, "address", "", ASKER)
        await _until_left(h, 0, passes=3)
        history = await h.fetch_history()
        await h.terminate("done")

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_only_who_administers_the_product_grants_and_says_why(env, shape):
    async with _worker(env):
        h = await _spent(env, shape)
        for who in (ASKER, STRANGER):
            out = await _act(shape, who)
            assert not out.ok and out.code == "denied", out.message
            assert "product-owner" in out.message
        for reason in ("   ", "x" * 301):
            out = await _act(shape, ADMIN, reason)
            assert not out.ok and out.code == "invalid", out.message
        assert "301" in out.message and "300" in out.message
        assert (await h.query(JobWorkflow.awaiting_merge))["adjusts_left"] == 0
        assert _recorded(shape) == []
        await h.terminate("done")


async def test_without_a_grant_a_spent_card_takes_no_pass_and_is_told_what_is_left(env, shape):
    from beeverforge.product.module import ProductModule

    async with _worker(env):
        h = await _spent(env, shape)
        await answer_merge_gate(h, "adjust", "one more", ASKER)
        g = await _until_left(h, 0)
        await env.sleep(timedelta(hours=1))
        assert len(head._ADJUSTS) == 1 and "granted_passes" not in g
        view = await asyncio.to_thread(
            lambda: ProductModule(shape.project).adjust_view(shape.ref, actor=ASKER))
        assert view["offered"] is False and shape.requester in view["note"], view
        await h.terminate("done")


async def test_no_grant_takes_a_card_past_the_ceiling(env, shape):
    async with _worker(env):
        h = await _start(env, shape, adjust_passes=9, passes_spent=9, passes_asked=9)
        await _until_left(h, 0)
        assert (await _act(shape, ADMIN)).ok
        await _until_left(h, 1)
        await answer_merge_gate(h, "adjust", "the tenth", ASKER)
        g = await _until_left(h, 0, passes=1)
        assert g["adjust_passes"] == 10 and shape.offers not in g["note"], g["note"]

        out = await _act(shape, ADMIN)
        assert not out.ok and out.code == "conflict", out.message
        assert out.message.count("10") >= 2, out.message     # what it has, and the most
        assert len(_recorded(shape)) == 1
        await h.terminate("done")


async def _merged_to_the_last_gate(h) -> dict:
    """The pull request merged: what the job publishes of its passes at the gate after it."""
    await answer_merge_gate(h, "merge", "", ASKER)

    async def look():
        return await h.query(JobWorkflow.release_wait)
    return await gate._until("the gate after the merge", look)


async def test_a_grant_not_used_is_gone_once_the_pull_request_is_merged(env, shape):
    async with _worker(env):
        h = await _spent(env, shape, promote=True)
        assert (await _act(shape, ADMIN)).ok
        await _until_left(h, 1)

        after = await _merged_to_the_last_gate(h)

        assert (after["adjust_passes"], after["adjusts_left"]) == (1, 0), after
        assert "granted_passes" not in after, after
        kept = (await h.query("what_it_did"))["work"]
        assert not kept.get("passes_granted"), kept
        await h.terminate("done")


async def test_a_grant_used_stays_counted_once_the_pull_request_is_merged(env, shape):
    """Two grants, the first used and the second not: with a used one alone the numbers would read
    the same whether or not anything was taken back."""
    async with _worker(env):
        h = await _spent(env, shape, promote=True)
        assert (await _act(shape, ADMIN)).ok
        await _until_left(h, 1)
        await answer_merge_gate(h, "adjust", "the granted one", ASKER)
        await _until_left(h, 0, passes=2)
        assert (await _act(shape, ADMIN)).ok
        await _until_left(h, 1)

        after = await _merged_to_the_last_gate(h)

        assert (after["adjust_passes"], after["adjusts_left"]) == (2, 0), after
        assert after["granted_passes"] == 1, after
        assert (await h.query("what_it_did"))["work"]["passes_granted"] == 1
        await h.terminate("done")


async def test_a_grant_is_kept_by_the_run_that_goes_on_from_this_one(env, shape):
    """What was granted and spent travels together: forgotten, the passes would read as spent
    against the project's number alone and the next grant would open nothing."""
    async with _worker(env):
        h = await _start(env, shape, adjust_passes=1, passes_spent=2, passes_asked=2,
                         passes_granted=1)
        g = await _until_left(h, 0)
        assert (g["adjust_passes"], g["granted_passes"]) == (2, 1)
        kept = (await h.query("what_it_did"))["work"]
        assert kept["passes_granted"] == 1
        assert (await _act(shape, ADMIN)).ok
        await _until_left(h, 1)
        await h.terminate("done")


async def test_the_job_takes_only_the_panels_grant_and_one_of_two_sent_at_once(env, shape):
    from beeverforge import gate_seal

    async with _worker(env):
        h = await _spent(env, shape)
        await h.signal(JobWorkflow.grant_pass, args=["because", STRANGER, "v1.0.0.0"])

        async def answered():
            return await h.query(JobWorkflow.pass_grant, "v1.0.0.0")
        assert await gate._until("the forged grant judged", answered) == "seal"
        assert (await h.query(JobWorkflow.awaiting_merge))["adjusts_left"] == 0

        seals = [gate_seal.seal(gate_seal.GRANT_PASS, h.id, "because", ADMIN) for _ in range(2)]
        for seal in seals:
            await h.signal(JobWorkflow.grant_pass, args=["because", ADMIN, seal])

        async def both():
            came = [await h.query(JobWorkflow.pass_grant, s) for s in seals]
            return came if None not in came else None
        assert sorted(await gate._until("both judged", both)) == ["", "left"]
        g = await h.query(JobWorkflow.awaiting_merge)
        assert (g["adjust_passes"], g["adjusts_left"]) == (2, 1)
        await h.terminate("done")


async def test_a_card_nobody_waits_on_has_nothing_to_grant(env, shape):
    async with _worker(env):
        out = await _act(shape, ADMIN)
        assert not out.ok and out.code == "conflict", out.message

        h = await _start(env, shape, adjust_passes=1)
        await _until_left(h, 1)
        out = await _act(shape, ADMIN)
        assert not out.ok and out.code == "conflict", out.message
        await answer_merge_gate(h, "discard", "", ASKER)
        await h.result()
        out = await _act(shape, ADMIN)
        assert not out.ok and out.code == "conflict", out.message
        assert _recorded(shape) == []


async def test_a_commit_pushed_from_outside_is_not_read_by_the_waiting_job(env, shape):
    """Why the sentence of a spent card does not offer a person's own commit: a card waiting for a
    person is asked about its checks, and a new head among them starts no reading."""
    async with _worker(env):
        h = await _spent(env, shape)
        reads = len(head._READS)
        gate._CI[0] = CiDecision(verdict="pending", action=WAIT, head="c" * 40)
        seen = gate._READS[0]
        await env.sleep(timedelta(hours=6))

        async def looked():
            return gate._READS[0] > seen + 1
        await gate._until("the checks of the new head read", looked)
        assert len(head._READS) == reads and len(head._ADJUSTS) == 1
        assert "commit" not in (await h.query(JobWorkflow.awaiting_merge))["note"]
        await h.terminate("done")


# ── the job records the grant it took, whatever the person who asked got to hear ────────────────

class _Wire:
    """The job's handle as the act holds it, with what the network does to a grant: `held` keeps
    the signal back for the test to deliver later; after it, `lost` says which queries raise."""

    def __init__(self, handle, *, lost=lambda query, nth: False, held: list | None = None):
        self._handle, self._lost, self._held = handle, lost, held
        self._sent, self._asked = False, {}

    def __getattr__(self, name):
        return getattr(self._handle, name)

    async def signal(self, signal, *, args):
        self._sent = True
        if self._held is not None:
            self._held.append(args)
            return
        await self._handle.signal(signal, args=args)

    async def query(self, query, *args):
        if self._sent:
            nth = self._asked[query.__name__] = self._asked.get(query.__name__, 0) + 1
            if self._lost(query.__name__, nth):
                raise RuntimeError("the worker is restarting")
        return await self._handle.query(query, *args)


def _on_a_bad_wire(monkeypatch, **wire):
    real = view.job_handle
    monkeypatch.setattr(view, "job_handle", lambda *a: _Wire(real(*a), **wire))
    monkeypatch.setattr(view, "_GRANT_ASKS", 3)


def _said(shape, reason: str) -> str:
    return grant_said(reason, ref=shape.ref, language=shape.language)


async def _is_recorded_with_who_and_why(shape):
    row = await _on_the_record(shape)
    assert (row.by, row.why) == (ADMIN, WHY)
    assert any(shape.note in c and ADMIN in c for c in _comments(shape))


async def test_one_query_lost_after_the_signal_is_asked_again_and_the_grant_is_told(
        env, shape, monkeypatch):
    async with _worker(env):
        h = await _spent(env, shape)
        _on_a_bad_wire(monkeypatch, lost=lambda query, nth: query == "pass_grant" and nth == 1)

        out = await _act(shape, ADMIN)

        assert out.ok, out.message
        assert (out.data["passes"], out.data["granted"]) == (2, 1)
        await _is_recorded_with_who_and_why(shape)
        await h.terminate("done")


async def test_a_job_that_cannot_be_asked_after_the_signal_is_never_said_to_have_given_nothing(
        env, shape, monkeypatch):
    async with _worker(env):
        h = await _spent(env, shape)
        _on_a_bad_wire(monkeypatch, lost=lambda query, nth: True)

        out = await _act(shape, ADMIN)

        assert not out.ok, out.message
        assert _said(shape, "unconfirmed") in out.message
        assert _said(shape, "unreachable") not in out.message
        await _until_left(h, 1)
        await _is_recorded_with_who_and_why(shape)
        await h.terminate("done")


async def test_a_grant_the_job_takes_after_the_person_stopped_waiting_is_still_on_the_card(
        env, shape, monkeypatch):
    held: list = []
    async with _worker(env):
        h = await _spent(env, shape)
        _on_a_bad_wire(monkeypatch, held=held)

        out = await _act(shape, ADMIN)

        assert not out.ok and _said(shape, "unconfirmed") in out.message, out.message
        assert _recorded(shape) == []

        [args] = held
        await h.signal(JobWorkflow.grant_pass, args=args)
        await _until_left(h, 1)
        await _is_recorded_with_who_and_why(shape)
        await h.terminate("done")


async def test_a_grant_the_job_confirmed_is_told_though_its_numbers_cannot_be_read(
        env, shape, monkeypatch):
    async with _worker(env):
        h = await _spent(env, shape)
        _on_a_bad_wire(monkeypatch, lost=lambda query, nth: query == "awaiting_merge")

        out = await _act(shape, ADMIN)

        assert out.ok, out.message
        assert (out.data["passes"], out.data["granted"]) == (2, 1)
        await _is_recorded_with_who_and_why(shape)
        await h.terminate("done")


async def _sent_to_the_job(h) -> str:
    """A sealed grant sent straight to the job, past the act's own look: what the job makes of it."""
    seal = gate_seal.seal(gate_seal.GRANT_PASS, h.id, WHY, ADMIN)
    await h.signal(JobWorkflow.grant_pass, args=[WHY, ADMIN, seal])

    async def answered():
        came = await h.query(JobWorkflow.pass_grant, seal)
        return None if came is None else (came,)
    return (await gate._until("the grant judged", answered))[0]


async def test_no_pass_is_granted_while_a_pass_is_running(env, shape):
    over = asyncio.Event()

    @activity.defn(name="adjust_pr")
    async def still_running(inp: AdjustInput) -> RunResult:
        await over.wait()
        return await head.mock_adjust(inp)

    async with _worker(env, still_running):
        h = await _start(env, shape, adjust_passes=1)
        await _until_left(h, 1)
        await answer_merge_gate(h, "adjust", "move the button", ASKER)

        async def running():
            return (await h.query(JobWorkflow.awaiting_merge) or {}).get("working")
        await gate._until("the pass running", running)

        out = await _act(shape, ADMIN)
        assert not out.ok and _said(shape, vocabulary.PASS_RUNNING) in out.message, out.message
        assert await _sent_to_the_job(h) == vocabulary.PASS_RUNNING

        over.set()
        after = await _until_left(h, 0, passes=1)
        assert after["adjust_passes"] == 1 and "granted_passes" not in after, after
        assert _recorded(shape) == []
        await h.terminate("done")


async def test_no_pass_is_granted_once_the_change_has_merged(env, shape):
    async with _worker(env):
        h = await _spent(env, shape, promote=True)
        before = await _merged_to_the_last_gate(h)

        out = await _act(shape, ADMIN)
        assert not out.ok and _said(shape, vocabulary.NOT_AT_THE_GATE) in out.message, out.message
        assert await _sent_to_the_job(h) == vocabulary.NOT_AT_THE_GATE

        after = await h.query(JobWorkflow.release_wait)
        assert after["adjust_passes"] == before["adjust_passes"] == 1, after
        assert _recorded(shape) == []
        await h.terminate("done")


async def test_a_used_grant_still_counts_in_the_job_started_from_the_kept_work(env, shape):
    async with _worker(env):
        h = await _spent(env, shape)
        assert (await _act(shape, ADMIN)).ok
        await _until_left(h, 1)
        await answer_merge_gate(h, "adjust", "the granted one", ASKER)
        await _until_left(h, 0, passes=2)
        work = KeptWork(**(await h.query("what_it_did"))["work"])
        await h.terminate("its job ended with no answer")

        assert kept.keep(shape.name, shape.ref, work)
        h = await _start(env, shape, adjust_passes=1, **kept.for_the_next_job(shape.name,
                                                                              shape.ref))
        g = await _until_left(h, 0)

        assert (g["adjust_passes"], g["granted_passes"]) == (2, 1), g
        await h.terminate("done")


async def test_the_card_leaves_its_gate_only_once_the_grant_is_on_its_record(env, shape):
    written = asyncio.Event()

    @activity.defn(name="card_pass_granted")
    async def slow(inp: PassGrantedInput) -> str:
        await written.wait()
        return await card_pass_granted(inp)

    async with _worker(env, slow):
        h = await _spent(env, shape)
        assert (await _act(shape, ADMIN)).ok
        await answer_merge_gate(h, "discard", "", ASKER)
        await asyncio.sleep(1)
        assert gate._CLOSED == [] and _recorded(shape) == []

        written.set()
        await h.result()
        assert gate._CLOSED
        await _is_recorded_with_who_and_why(shape)


async def test_a_record_that_fails_once_is_written_by_the_next_try(env, shape):
    tries: list = []

    @activity.defn(name="card_pass_granted")
    async def fails_once(inp: PassGrantedInput) -> str:
        tries.append(inp)
        if len(tries) == 1:
            raise RuntimeError("the store did not answer")
        return await card_pass_granted(inp)

    async with _worker(env, fails_once):
        h = await _spent(env, shape)
        assert (await _act(shape, ADMIN)).ok
        await _is_recorded_with_who_and_why(shape)
        assert len(tries) == 2
        await h.terminate("done")


async def test_a_record_that_cannot_be_written_is_logged_and_the_job_goes_on(env, shape, caplog):
    @activity.defn(name="card_pass_granted")
    async def never(inp: PassGrantedInput) -> str:
        raise RuntimeError("the store is gone")

    async with _worker(env, never):
        h = await _spent(env, shape)
        assert (await _act(shape, ADMIN)).ok
        await _until_left(h, 1)
        await answer_merge_gate(h, "discard", "", ASKER)
        await h.result()

    assert any("BEEVERFORGE_PASS_GRANTED_UNRECORDED" in r.getMessage() for r in caplog.records)


# ── a card its record could not keep the grant on gets none ────────────────────────────────────

async def _grants_signalled(h) -> int:
    return sum(1 for e in (await h.fetch_history()).events
               if e.workflow_execution_signaled_event_attributes.signal_name == "grant_pass")


async def _nothing_was_sent(h, shape):
    assert await _grants_signalled(h) == 0
    g = await h.query(JobWorkflow.awaiting_merge)
    assert (g["adjust_passes"], g["adjusts_left"]) == (1, 0) and "granted_passes" not in g, g
    assert _recorded(shape) == []


def _moved_to_the_backlog(shape):
    from beeverforge.adapters.board import build_board

    build_board(shape.project).set_column(issue=f"#{shape.ref}", issue_url="", name="Backlog")


def _closed(shape):
    shape.tracker.close_ticket(f"#{shape.ref}", reason="closed by hand", delivered=False)


@pytest.mark.parametrize(("by_hand", "state"), [(_moved_to_the_backlog, "backlog"),
                                                (_closed, "closed")])
async def test_a_card_the_board_no_longer_holds_is_given_no_pass(env, shape, by_hand, state):
    async with _worker(env):
        h = await _spent(env, shape)
        by_hand(shape)

        out = await _act(shape, ADMIN)

        assert not out.ok and out.code == "conflict", out.message
        assert card_refused("pass_granted", state=state, ref=shape.ref,
                            language=shape.language) in out.message
        assert "pass_granted" not in out.message, "the refusal shows the event's own name"
        await _nothing_was_sent(h, shape)
        await h.terminate("done")


async def test_a_board_that_cannot_be_read_gives_no_pass(env, shape, monkeypatch):
    async with _worker(env):
        h = await _spent(env, shape)
        monkeypatch.setattr(Ports, "_where", lambda self: None)

        out = await _act(shape, ADMIN)

        assert not out.ok and out.code != "conflict", out.message     # a failure, not a no
        await _nothing_was_sent(h, shape)
        await h.terminate("done")


async def test_a_grant_is_recorded_once_and_by_the_job_alone(env, shape):
    written = asyncio.Event()

    @activity.defn(name="card_pass_granted")
    async def slow(inp: PassGrantedInput) -> str:
        await written.wait()
        return await card_pass_granted(inp)

    async with _worker(env, slow):
        h = await _spent(env, shape)
        assert (await _act(shape, ADMIN)).ok
        assert _recorded(shape) == [], "the act wrote a record of its own"

        written.set()
        await _is_recorded_with_who_and_why(shape)
        await answer_merge_gate(h, "discard", "", ASKER)
        await h.result()
        assert len(_recorded(shape)) == 1


async def test_a_cancelled_job_ends_without_waiting_for_the_record_of_its_grant(env, shape):
    written = asyncio.Event()
    journal: list[str] = []
    released: list[str] = []

    @activity.defn(name="card_pass_granted")
    async def slow(inp: PassGrantedInput) -> str:
        await written.wait()
        return await card_pass_granted(inp)

    @activity.defn(name="claim_card")
    async def claimed(inp: ClaimInput) -> str:
        return ""

    @activity.defn(name="release_claim")
    async def release(inp: ClaimInput) -> str:
        released.append(inp.issue)
        return ""

    @activity.defn(name="record_outcome")
    async def journalled(inp: HoldSyncInput) -> str:
        journal.append(inp.state)
        return ""

    async with _worker(env, slow, claimed, release, journalled):
        h = await _spent(env, shape, shared_board=True)
        assert (await _act(shape, ADMIN)).ok

        await h.cancel()

        async def ended_but_for_the_record():
            return (journal, released) if journal and released else None
        await gate._until("the journal line and the claim's release", ended_but_for_the_record)
        assert (journal, released) == ([JobState.ON_HOLD.value], [shape.ref])
        assert _recorded(shape) == []

        written.set()
        with pytest.raises(WorkflowFailureError) as ended:
            await h.result()
        assert isinstance(ended.value.cause, CancelledError), ended.value.cause
        await _is_recorded_with_who_and_why(shape)
