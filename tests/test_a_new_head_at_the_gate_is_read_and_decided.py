"""A new head at a person's merge gate is read, and the merge stays theirs (the stop of 2026-12-12).

WHAT HAPPENED. A card's pull request waited at its merge gate for a person: its review read one
criterion only. The requester asked for one more pass on the same pull request; the pass ran, pushed
and the build went green — and the job went back to "waiting for your merge", the pull request's
own description saying "Review out of date — a pass rewrote this pull request after the reviewer
read it, and nothing re-ran the reviewer". It held the project's only lane for fourteen hours until
an operator merged it by hand.

THE CAUSE. The gate's decision belonged to a head that no longer existed: after a pass that changed
the head at the gate, nothing read the new head.

THE RULE PINNED HERE, on the real `JobWorkflow` in a time-skipping engine with the merge gate's own
harness: a pass that changed the pull request's head while a person holds its merge — the
requester's or an operator's adjust, the pass on its review comments, a repair of a red check — is
followed by ONE path (`JobWorkflow._a_new_head_is_read`): the new head is read
(`review_pr`, handed what the decision reads, with the pass's own gates in place of the old ones),
and the verdict replaces the out-of-date one and is said on the card. WHOSE MERGE IT IS DOES NOT
DEPEND ON WHAT THE READING ANSWERS: the policy used to merge the new head when it allowed it, until
2026-12-18; after a pass the merge is a person's, whoever's it was before
(`test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once`). A pass that pushed nothing
reads nothing. Behind `workflow.patched`, keyed by the read: a history recorded before it replays.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.contracts.run import DeliveredDocument, ValidationResult
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    CiRepairInput,
    FiledDocuments,
    FileDocumentsInput,
    ReReviewSaidInput,
    ReviewPassInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import A_NEW_HEAD_IS_READ, JobWorkflow

pytestmark = pytest.mark.owns_its_engine

QUIET = CiDecision(verdict="pending", action=WAIT)
READ = ReviewResult(decision="approved", score=90, summary="the new head, read")


def _gates(*names_passed: tuple[str, bool]) -> list[ValidationResult]:
    return [ValidationResult(name=n, command="true", exit_code=0 if ok else 1, passed=ok)
            for n, ok in names_passed]


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


_READS: list[ReviewPassInput] = []
_SAID: list[ReReviewSaidInput] = []
_ADJUSTS: list[AdjustInput] = []
_REPAIRS: list[CiRepairInput] = []
#: what the head read answers, whether an adjust pushed, whether the first run merges itself
_MERGES = [False]
_PUSHED = [True]
_AUTO = [False]


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url="https://x/pr/1",
                     branch="beeverforge/12", auto_merge=_AUTO[0], validations=_gates(("test", True)),
                     validated_head="a" * 40,
                     review=ReviewResult(decision="approved_with_findings", score=86,
                                         summary="one criterion only read"))


@activity.defn(name="adjust_pr")
async def mock_adjust(inp: AdjustInput) -> RunResult:
    _ADJUSTS.append(inp)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=_PUSHED[0],
                     validations=_gates(("test", True), ("docs", True)) if _PUSHED[0] else [],
                     validated_head="b" * 40 if _PUSHED[0] else "")


@activity.defn(name="repair_ci")
async def mock_repair(inp: CiRepairInput) -> RunResult:
    _REPAIRS.append(inp)
    gate._CI[0] = QUIET  # the repair turned the checks green
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=True, auto_merge=True)


@activity.defn(name="review_pr")
async def mock_review(inp: ReviewPassInput) -> RunResult:
    _READS.append(inp)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False, review=READ, auto_merge=_MERGES[0],
                     document="the card names `docs/a.md`", prose_only=False,
                     reading_criteria=["the document lists every rule"])


@activity.defn(name="say_the_re_review")
async def mock_said(inp: ReReviewSaidInput) -> bool:
    _SAID.append(inp)
    return True


@activity.defn(name="card_adjusted")
async def mock_adjusted(inp) -> str:
    return "told"


@activity.defn(name="tell_the_requester")
async def mock_tell(inp) -> None:
    return None


@activity.defn(name="tell_the_requester_it_merged")
async def mock_merged_told(inp) -> bool:
    return True


@activity.defn(name="notify_coordinator")
async def mock_notify(inp) -> None:
    return None


_OURS = {"run_job", "repair_ci"}
MOCKS = [*(m for m in gate.MOCKS if getattr(m, "__temporal_activity_definition").name not in _OURS),
         mock_run_job, mock_adjust, mock_repair, mock_review, mock_said, mock_adjusted, mock_tell,
         mock_merged_told, mock_notify]


@pytest.fixture(autouse=True)
def _fresh():
    gate._REPAIRS.clear(), gate._CLOSED.clear(), gate._MERGED.clear()
    gate._HOLD_REPAIR.clear(), gate._HOLD_READ.clear()
    gate._READS[0] = 0
    gate._CI[0], gate._MSTATE[0] = QUIET, "blocked"
    gate._UPDATES.clear(), gate._AT.clear(), gate._FORCED.clear()
    gate._AUTO[0] = False
    _READS.clear(), _SAID.clear(), _ADJUSTS.clear(), _REPAIRS.clear()
    _MERGES[0], _PUSHED[0], _AUTO[0] = False, True, False


async def _at_the_gate(h, *, after: int = 0, of: list | None = None) -> dict:
    async def look():
        g = await h.query(JobWorkflow.awaiting_merge)
        return g if (g and g.get("gate_live") and not g.get("working")
                     and len(of if of is not None else []) >= after) else None
    return await gate._until("the gate open", look)


async def _merged(h):
    """The job's end, within a real minute: a job that never merges runs the watch to its deadline
    on the engine's clock, which a broken merge would turn into a test that hangs instead of
    failing."""
    import asyncio

    return await asyncio.wait_for(h.result(), timeout=60)


async def _discard(h) -> None:
    await answer_merge_gate(h, "discard", "", "ana")
    await h.result()


async def _one_more_pass(h) -> None:
    await answer_merge_gate(h, "adjust", "add the two other documents and their tests", "ana")


# ── the requester's one more pass ──────────────────────────────────────────────────────────────

async def test_a_pass_that_pushed_at_the_gate_is_read_and_the_verdict_is_said(env):
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _at_the_gate(h)
        await _one_more_pass(h)
        await _at_the_gate(h, after=1, of=_READS)

        [read] = _READS
        assert read.asked == ["add the two other documents and their tests"], (
            "the reader is not told what the person asked for, and finds it unasked")
        assert read.decided_from is not None
        assert [g["name"] for g in read.decided_from["validations"]] == ["test", "docs"], (
            "the new head was decided on the old head's gates")
        assert read.decided_from["validated_head"] == "b" * 40, "the reader is not handed them"
        assert read.decided_from["defers_at"] == [], (
            "a criterion would go to another card while the merge is a person's (#965)")
        [said] = _SAID
        assert said.review is not None and said.merges is False
        verdict = await h.query(JobWorkflow.verdict) or {}
        assert verdict.get("summary") == READ.summary and not verdict.get("stale"), (
            "the review stayed out of date after the platform read the new head")
        assert gate._MERGED == []
        await _discard(h)


async def test_a_new_head_the_policy_would_merge_is_merged_by_the_person(env):
    """It was merged with nobody pressing anything: the reading after a pass looks at less than the
    first decision did, so its yes is said to the person and the merge is theirs."""
    _MERGES[0] = True
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _at_the_gate(h)
        await _one_more_pass(h)
        await _at_the_gate(h, after=1, of=_READS)
        assert gate._MERGED == [] and [s.merges for s in _SAID] == [False]

        await answer_merge_gate(h, "merge", "", "ana")
        done = await _merged(h)

    assert done.state is JobState.MERGED and gate._MERGED == ["https://x/pr/1"]


async def test_a_pass_that_pushed_nothing_reads_nothing(env):
    _PUSHED[0] = False
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _at_the_gate(h)
        await _one_more_pass(h)
        await _at_the_gate(h, after=1, of=_ADJUSTS)

        assert _READS == [] and _SAID == []
        await _discard(h)


# ── a repair of a red check on a person's pull request ────────────────────────────────────────

async def test_a_repair_that_pushed_on_a_persons_pull_request_is_read(env):
    gate._CI[0] = gate.RED
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        for _ in range(200):
            if _READS:
                break
            await env.sleep(timedelta(seconds=30))

        assert len(_REPAIRS) == 1 and len(_READS) == 1, (len(_REPAIRS), len(_READS))
        assert _READS[0].asked == [], "nobody asked for anything"
        assert [s.merges for s in _SAID] == [False]
        for _ in range(200):  # the watch rests after a repair: let the engine's clock run
            g = await h.query(JobWorkflow.awaiting_merge)
            if g and g.get("gate_live") and not g.get("working"):
                break
            await env.sleep(timedelta(seconds=30))
        await _discard(h)


async def test_a_job_the_machine_was_merging_is_read_after_a_repair_and_becomes_a_persons(env):
    """It was not read, and the armed merge took the repair unread. The card is told once whose
    merge it is from here, and then what the reading found."""
    gate._CI[0] = gate.RED
    _AUTO[0] = True
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        for _ in range(200):
            if _REPAIRS:
                break
            await env.sleep(timedelta(seconds=30))
        for _ in range(20):
            await env.sleep(timedelta(seconds=30))

        assert len(_REPAIRS) == 1 and len(_READS) == 1
        told, read = _SAID
        assert told.after_a_pass and told.review is None
        assert read.review is not None and read.merges is False
        assert gate._MERGED == [] and gate._FORCED == []
        assert (await h.query(JobWorkflow.awaiting_merge))["auto"] is False
        await h.terminate("done")


# ── replay ─────────────────────────────────────────────────────────────────────────────────────

def _patched_as(monkeypatch, answer):
    from temporalio import workflow as tw

    real = tw.patched
    monkeypatch.setattr(tw, "patched", lambda name: answer(name, real) if name.startswith(
        A_NEW_HEAD_IS_READ) else real(name))


async def test_a_job_recorded_before_the_change_replays(env, monkeypatch):
    with monkeypatch.context() as m:
        _patched_as(m, lambda name, real: False)
        async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                          activities=MOCKS):
            h = await gate._start(env.client)
            await _at_the_gate(h)
            await _one_more_pass(h)
            await _at_the_gate(h, after=1, of=_ADJUSTS)
            assert _READS == [], "the old arm read the head"
            await _discard(h)
        history = await h.fetch_history()

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)

    _patched_as(monkeypatch, lambda name, real: True)
    with pytest.raises(Exception) as caught:
        await Replayer(workflows=[JobWorkflow],
                       data_converter=pydantic_data_converter).replay_workflow(history)
    said = str(caught.value)
    assert "determinis" in said.lower() or "TMPRL1100" in said or "Nondeterminism" in said, (
        f"the new arm failed the replay for another reason: {said[:400]}")


async def test_a_job_started_after_the_change_replays_its_own_history(env):
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _at_the_gate(h)
        await _one_more_pass(h)
        await _at_the_gate(h, after=1, of=_READS)
        await _discard(h)
    history = await h.fetch_history()

    assert len(_READS) == 1
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


# ── a card of code and a design record, through both ───────────────────────────────────────────

RECORD = "design-records/0004-the-price-history-is-kept-a-week.md"
_FILINGS: list = []


async def test_a_card_of_code_and_a_record_adjusted_at_the_gate_is_read_merged_and_filed(env):
    """The other side's documents (T7) and this side's new head (the stop of 2026-12-12), in one
    job: a card that changes code and delivers a design record waits at a person's gate; the
    requester's one more pass pushes; the new head is read and the person merges it; the record the
    run carried is filed into the context repository once the pull request merged."""
    record = DeliveredDocument(path=RECORD, text="# ADR-0004: the history is kept a week\n")

    @activity.defn(name="run_job")
    async def both(inp: RunJobInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url="https://x/pr/1",
                         branch="beeverforge/12", auto_merge=False, delivers="both",
                         documents=[record], validations=_gates(("test", True)),
                         review=ReviewResult(decision="approved", score=86, summary="read"))

    @activity.defn(name="file_documents")
    async def filed(inp: FileDocumentsInput) -> FiledDocuments:
        _FILINGS.append(inp)
        return FiledDocuments(ok=True, repo="acme/shop-context", commit="c0ffee" * 6 + "c0ff",
                              paths=[d.path for d in inp.documents],
                              links=[f"/documents/{d.path}" for d in inp.documents])

    _MERGES[0] = True
    _FILINGS.clear()
    mocks = [m for m in MOCKS if getattr(m, "__temporal_activity_definition").name != "run_job"]
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                      activities=[*mocks, both, filed]):
        h = await gate._start(env.client)
        await _at_the_gate(h)
        await _one_more_pass(h)
        await _at_the_gate(h, after=1, of=_READS)
        await answer_merge_gate(h, "merge", "", "ana")

        done = await _merged(h)
    history = await h.fetch_history()

    assert len(_ADJUSTS) == 1 and len(_READS) == 1, (len(_ADJUSTS), len(_READS))
    assert gate._MERGED == ["https://x/pr/1"] and done.state is JobState.MERGED
    [filing] = _FILINGS
    assert [d.path for d in filing.documents] == [RECORD] and filing.delivers == "both"
    assert filing.pr_url == "https://x/pr/1"
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
