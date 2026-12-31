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
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh  # noqa: F401

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.runtime.temporal.io import JobParams, PromoteInput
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


MOCKS = [*head.MOCKS, mock_wake, mock_who_acts, mock_promote]


@pytest.fixture(params=sorted(SHAPES))
def shape(request, tmp_path, monkeypatch):
    """A registered project with a product role, its own board, and a card waiting in review."""
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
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


def _worker(env):
    return Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS)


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

        # the card says who, why, whole
        [note] = [c for c in _comments(shape) if shape.note in c]
        assert ADMIN in note and all(line in note for line in WHY.splitlines())
        # …its record says who and when
        [row] = _recorded(shape)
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
