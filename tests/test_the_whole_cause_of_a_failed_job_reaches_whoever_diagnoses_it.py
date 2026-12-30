"""A FAILED JOB'S WHOLE CAUSE REACHES WHOEVER DIAGNOSES IT, ITS END KEPT, SCRUBBED (#1283).

A job that fails past its retries parks with "job errored after retries: <the first 150
characters>". A tool that fails puts its reason LAST (git's list of ignored paths, a compiler's
final error, a test run's summary), so the cut removed exactly what a diagnosis needs, and the
park's payload carried nothing else of the error. What is pinned, each through the real function:

  1. `describe_whole` keeps the lines of the error and, when it must cut, cuts the FRONT, so the
     end survives and a cut text says it begins late;
  2. a failed `run_job` parks with the short note AND the whole cause on `RunResult.failure`;
  3. the park's payload (`awaiting_action`), read by a real workflow, carries it;
  4. the tech lead's round (`techlead_watch`) reads it onto `Parked.failure` with every credential
     withheld: the workflow wrote it and cannot scrub, and a tool that failed quotes its own
     command line;
  5. a diagnosis asked for on demand is handed the whole cause after the note, scrubbed.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.exceptions import ApplicationError

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.run import FAILURE_MAX
from beeverforge.runtime.temporal.io import HoldSyncInput, JobParams, RunJobInput
from beeverforge.util.causes import describe, describe_whole
from tests.test_a_project_s_rounds_run_whatever_its_pickup_says import PROJECT, _register, _run
from tests.test_causes import _activity_error

DECISIVE = "hint: the path .beeverforge-outbox is ignored by one of your .gitignore files"
TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" * 2


def _long_error(*, first: str = "git add failed") -> str:
    """The shape of the incident: a long list of paths first, the deciding line last."""
    return "\n".join([first, *(f"  path/to/file-{n}.txt" for n in range(900)), DECISIVE])


# ── 1. describe_whole ──────────────────────────────────────────────────────────────────────────

def test_a_short_error_is_kept_whole_with_its_lines():
    exc = _activity_error(ApplicationError("first line\nsecond line", type="RuntimeError"))
    assert describe_whole(exc).endswith("RuntimeError: first line\nsecond line")


def test_a_long_error_is_cut_at_the_front_so_its_end_survives():
    exc = _activity_error(ApplicationError(_long_error(), type="RuntimeError"))
    whole = describe_whole(exc, limit=2000)

    assert len(whole) <= 2000
    assert whole.startswith("…") and whole.endswith(DECISIVE)
    assert "git add failed" not in whole, "the front was kept and the end lost"


def test_the_sentence_for_people_still_cuts_the_front_and_loses_the_end():
    """What the issue measured: `describe` keeps the first 150 characters and nothing after."""
    exc = _activity_error(ApplicationError(_long_error(), type="RuntimeError"))
    assert DECISIVE not in describe(exc, limit=150)


def _what_survives(text: str, *, limit: int) -> str:
    from beeverforge.runtime.failure_evidence import scrubbed

    exc = _activity_error(ApplicationError(text, type="RuntimeError"))
    return scrubbed(describe_whole(exc, limit=limit))


@pytest.mark.parametrize("secret_line,secret", [
    ("fatal: could not read from https://bot:SECRETpassw0rd@host.example/acme/shop.git",
     "SECRETpassw0rd"),
    ("Authorization: Bearer " + "SECRET" + "a1B2c3D4e5F6g7H8i9J0" * 2,
     "SECRET" + "a1B2c3D4e5F6g7H8i9J0" * 2),
    ("curl -H 'Authorization: Bearer SECRETq9x7Zk2m4Wp8Rt6Yu' https://host.example/x",
     "SECRETq9x7Zk2m4Wp8Rt6Yu"),
    ("DB_PASSWORD: SECRETq9x7Zk2m4Wp8Rt6Yu", "SECRETq9x7Zk2m4Wp8Rt6Yu"),
    ("password: SECRETq9x7Zk2m4Wp8Rt6Yu", "SECRETq9x7Zk2m4Wp8Rt6Yu"),
    ("token=SECRETq9x7Zk2m4Wp8Rt6Yu", "SECRETq9x7Zk2m4Wp8Rt6Yu"),
    ("token=" + "ghp_SECRET" + "a1B2c3D4e5F6g7H8i9J0" * 2,
     "ghp_SECRET" + "a1B2c3D4e5F6g7H8i9J0" * 2),
])
@pytest.mark.parametrize("joiner", ["\n", " "], ids=["with newlines", "without newlines"])
def test_a_cut_that_falls_in_or_after_a_credentials_label_leaves_no_piece_of_its_value(
        secret_line, secret, joiner):
    """EVERY cut point from before the label to past the value, the one right after the label's
    space included: the label is what the scrub recognises, so a tail that starts at the value
    alone leaks it. No run of 6 characters of the value survives the cut and then the scrub, and
    the end is kept."""
    text = joiner.join(["start", "a" * 300, secret_line, *(f"line {n}" for n in range(60))])
    pieces = {secret[at:at + 6] for at in range(len(secret) - 5)}
    at = text.index(secret_line)
    for start in range(at - 40, at + len(secret_line) + 6):
        limit = len(text) - start + 1
        kept = _what_survives(text, limit=limit)
        assert not [p for p in pieces if p in kept], (start - at, kept[:80])
        assert kept.endswith("line 59")


def test_one_unbroken_text_with_no_whitespace_keeps_nothing_but_the_mark():
    kept = _what_survives("SECRET" * 5000, limit=100)
    assert kept == "…"


def test_a_cut_that_falls_on_a_line_start_keeps_that_line():
    exc = _activity_error(ApplicationError("first\nsecond\nthird", type="X"))
    whole = describe_whole(exc, limit=len("X: first\nsecond\nthird") - len("X: first\n") + 1)
    assert whole == "…second\nthird"


# ── 2. the park of a failed run_job ────────────────────────────────────────────────────────────

def test_a_failed_run_job_parks_with_a_short_note_and_the_whole_cause():
    from beeverforge.runtime.temporal.workflow import _the_park_of_a_failed_run_job

    exc = _activity_error(ApplicationError(_long_error(), type="RuntimeError"))
    parked = _the_park_of_a_failed_run_job(exc, JobParams(project="acme", issue="12"))

    assert parked.note.startswith("job errored after retries: ") and len(parked.note) < 220
    assert DECISIVE not in parked.note
    assert parked.failure.endswith(DECISIVE) and len(parked.failure) <= FAILURE_MAX


def test_a_result_written_before_the_field_has_no_failure():
    assert RunResult(ticket_id="12", state=JobState.ON_HOLD).failure == ""


# ── 3. the park's payload, from a real workflow ────────────────────────────────────────────────



@pytest.mark.owns_its_engine
async def test_the_park_a_real_workflow_publishes_carries_the_whole_cause():
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    from beeverforge.runtime.temporal.workflow import JobWorkflow
    from tests.a_job_workflow_on_a_test_queue import (
        TQ,
        _start,
        _wait_parked,
        mock_promote_staging,
        mock_refresh_knowledge,
        mock_release_prod,
        mock_status_merged,
        mock_stop_job,
    )

    @activity.defn(name="run_job")
    async def fails(inp: RunJobInput) -> RunResult:
        raise ApplicationError(_long_error(), type="RuntimeError", non_retryable=True)

    @activity.defn(name="mark_needs_action")
    async def marks_the_park(inp: HoldSyncInput) -> str:
        return "ok"

    handed_to_the_diagnosis: list[HoldSyncInput] = []

    @activity.defn(name="diagnose_impediment")
    async def diagnoses_nothing(inp: HoldSyncInput) -> bool:
        handed_to_the_diagnosis.append(inp)
        return False

    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        worker = Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=[
            fails, mock_status_merged, mock_stop_job, mock_refresh_knowledge,
            mock_promote_staging, mock_release_prod, marks_the_park, diagnoses_nothing])
        async with worker:
            h = await _start(env.client, JobParams(project="p", issue="21", promote=False))
            await _wait_parked(h)
            await env.sleep(timedelta(minutes=12))      # run once more by the factory first
            await _wait_parked(h)
            parked = await h.query(JobWorkflow.awaiting_action)
            await h.signal(JobWorkflow.act_on_impediment, args=["skip"])
            await h.result()
    finally:
        await env.shutdown()

    assert parked["note"].startswith("job errored after retries") and DECISIVE not in parked["note"]
    assert parked["failure"].endswith(DECISIVE), parked["failure"][-200:]
    [asked] = handed_to_the_diagnosis
    assert asked.failure.endswith(DECISIVE) and DECISIVE not in asked.note


# ── 4. the tech lead's round, through the real activity ────────────────────────────────────────

LEAKY = ("CalledProcessError: Command 'git push https://x-access-token:" + TOKEN
         + "@example.test/acme/shop.git HEAD' returned non-zero exit status 128.\n"
         "Authorization: Bearer " + TOKEN + "\n" + DECISIVE)


def _the_round_reads(monkeypatch, tmp_path, payload: dict):
    """`techlead_watch` over one running job whose park answers `payload`; what its floor state
    held when the report was made."""
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.techlead import watch as watch_module

    _register(tmp_path, monkeypatch)
    seen: list = []
    real = watch_module.watch

    def spying(state, **kw):
        seen.append(state)
        return real(state, **kw)

    class _Handle:
        async def query(self, name):
            return payload if name == "awaiting_action" else None

    class _Client:
        def list_workflows(self, *_a, **_k):
            async def _jobs():
                yield SimpleNamespace(id=f"beeverforge-{PROJECT}-7",
                                      start_time=datetime.now(UTC) - timedelta(hours=5))

            return _jobs()

        def get_workflow_handle(self, _id):
            return _Handle()

    async def _nothing(*_a, **_k):
        return None

    monkeypatch.setattr(watch_module, "watch", spying)
    monkeypatch.setattr(acts, "engine_client", lambda: _Client())
    for quiet in ("_land_product_proposals", "_repoint_product_orphans",
                  "_converge_card_transitions", "_pull_requests_waiting",
                  "_close_unfiled_of_retired", "_settle_waits_by_the_platform"):
        monkeypatch.setattr(acts, quiet, lambda *a, **k: None)
    monkeypatch.setattr(acts, "_the_rounds_deliveries", _nothing)
    monkeypatch.setattr(acts, "_the_rounds_strandings", _nothing)
    monkeypatch.setattr(acts, "_offer_the_release_to_the_client", _nothing)
    monkeypatch.setattr(acts, "_queued_tickets", lambda project: [])
    monkeypatch.setattr(acts, "_recent_causes", lambda name: {})
    monkeypatch.setattr(acts, "_queued_cards_that_will_stop", lambda project: [])
    _run(acts.techlead_watch(PROJECT))
    return seen[0]


def test_a_parked_jobs_whole_cause_reaches_the_round_without_a_credential(tmp_path, monkeypatch):
    state = _the_round_reads(monkeypatch, tmp_path, {
        "kind": "impediment", "state": "on_hold",
        "note": "job errored after retries: CalledProcessError", "failure": LEAKY})

    [held] = state.parked
    assert TOKEN not in held.failure, "a credential reached whoever reads the park next"
    assert held.failure.endswith(DECISIVE), "the scrub took the reason with the credential"
    assert held.note == "job errored after retries: CalledProcessError"


def test_the_note_the_round_reads_holds_no_credential_either(tmp_path, monkeypatch):
    """The round says the note in the channel and keeps it in the Tech Lead's memory."""
    note = f"job errored after retries: git push https://bot:{TOKEN}@example.test/shop.git failed"
    state = _the_round_reads(monkeypatch, tmp_path, {
        "kind": "impediment", "state": "on_hold", "note": note})
    [held] = state.parked
    assert held.note == note.replace(f"bot:{TOKEN}", "[credential withheld]")


def test_nor_does_the_stop_the_round_reads(tmp_path, monkeypatch):
    """The Tech Lead's ledger keeps it whole."""
    data = {"question": f"push to https://bot:{TOKEN}@example.test/shop.git?", "branch": "b"}
    state = _the_round_reads(monkeypatch, tmp_path, {
        "kind": "impediment", "state": "on_hold", "note": "decision needed",
        "stop": {"code": "decision-needed", "data": data, "tried": {}}})
    [held] = state.parked
    assert held.stop == {"code": "decision-needed", "tried": {}, "data": {
        **data, "question": data["question"].replace(f"bot:{TOKEN}", "[credential withheld]")}}


def test_a_park_with_no_failure_text_reads_as_none(tmp_path, monkeypatch):
    state = _the_round_reads(monkeypatch, tmp_path, {
        "kind": "impediment", "state": "on_hold", "note": "validations failed"})
    assert [p.failure for p in state.parked] == [""]


# ── 5. the diagnosis of a park, on the way to it and asked for on demand ───────────────────────────────────────────────────────

def test_the_diagnosis_a_park_triggers_is_handed_the_whole_cause_without_a_credential(monkeypatch):
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.techlead import diagnosis

    seen: dict = {}
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: "proj"))
    monkeypatch.setattr(acts, "_tracker_for", lambda _p: SimpleNamespace())
    monkeypatch.setattr(acts, "_the_failing_log", lambda *_a, **_k: "")
    monkeypatch.setattr(diagnosis, "diagnose", lambda project, **kw: seen.update(kw))

    acts._do_diagnose(HoldSyncInput(  # noqa: SLF001
        project="p", issue="12", note="job errored after retries: CalledProcessError",
        failure=LEAKY))

    assert seen["note"].startswith("job errored after retries: CalledProcessError")
    assert seen["note"].endswith(DECISIVE) and TOKEN not in seen["note"]


def test_the_note_is_scrubbed_too_where_it_reaches_the_diagnosis():
    from beeverforge.techlead.diagnosis import with_the_whole_cause

    note = "job errored after retries: git push https://x-access-token:" + TOKEN + "@h/r.git"
    assert TOKEN not in with_the_whole_cause(note, "")
    assert TOKEN not in with_the_whole_cause(note, DECISIVE)


def test_a_whole_cause_that_could_not_be_read_is_said_to_the_diagnosis():
    from beeverforge.techlead.diagnosis import with_the_whole_cause

    told = with_the_whole_cause("job errored after retries: X", None)
    assert told.startswith("job errored after retries: X") and "could not be read" in told


async def test_a_job_that_cannot_be_asked_for_its_failure_says_so_to_the_diagnosis(monkeypatch):
    from beeverforge import actions
    from tests.test_the_action_layer import _parked_floor

    _parked_floor(monkeypatch, [{"project": "demo", "issue": "412", "state": "on_hold",
                                 "attention": True, "action": {"note": "job errored: X"}}])
    seen = {}

    class _Job:
        async def query(self, asked):
            raise RuntimeError("the worker is gone")

    def _diagnose(project, *, issue, state, note, tracker=None, branch=""):
        seen["note"] = note
        return SimpleNamespace(headline="h")

    monkeypatch.setattr("beeverforge.runtime.temporal.view.job_handle",
                        lambda client, project, issue: _Job())
    monkeypatch.setattr("beeverforge.techlead.diagnosis.diagnose", _diagnose)
    monkeypatch.setattr("beeverforge.contracts.handoff_to_plain", lambda ho, ref="": "analysis")

    out = await actions.perform("diagnose", by=actions.SYSTEM, project="demo", issue="412")

    assert out.ok, out.message
    assert "could not be read" in seen["note"]


def test_the_diagnosis_reads_the_note_and_then_the_whole_cause_without_a_credential():
    from beeverforge.techlead.diagnosis import with_the_whole_cause

    told = with_the_whole_cause("job errored after retries: CalledProcessError", LEAKY)

    assert told.startswith("job errored after retries: CalledProcessError")
    assert TOKEN not in told and told.endswith(DECISIVE)
    assert with_the_whole_cause("only the note", "") == "only the note"


async def test_the_on_demand_diagnosis_is_handed_the_whole_cause(monkeypatch):
    from beeverforge import actions
    from tests.test_the_action_layer import _parked_floor

    _parked_floor(monkeypatch, [{
        "project": "demo", "issue": "412", "state": "on_hold", "attention": True,
        "action": {"note": "job errored after retries: CalledProcessError"}}])
    seen = {}

    class _Job:
        async def query(self, asked):
            return {"note": "job errored after retries: CalledProcessError", "failure": LEAKY}

    monkeypatch.setattr("beeverforge.runtime.temporal.view.job_handle",
                        lambda client, project, issue: _Job())

    def _diagnose(project, *, issue, state, note, tracker=None, branch=""):
        seen["note"] = note
        return SimpleNamespace(headline="h")

    monkeypatch.setattr("beeverforge.techlead.diagnosis.diagnose", _diagnose)
    monkeypatch.setattr("beeverforge.contracts.handoff_to_plain", lambda ho, ref="": "analysis")

    out = await actions.perform("diagnose", by=actions.SYSTEM, project="demo", issue="412")

    assert out.ok, out.message
    assert seen["note"].startswith("job errored after retries") and seen["note"].endswith(DECISIVE)
    assert TOKEN not in seen["note"]


async def test_a_job_that_does_not_answer_in_time_is_read_as_unreadable_not_waited_for(
        monkeypatch):
    import asyncio

    from beeverforge.actions.catalog import _the_whole_failure_of
    from beeverforge.runtime.temporal import view

    class _Silent:
        async def query(self, asked):
            await asyncio.sleep(30)

    monkeypatch.setattr(view, "job_deadline", lambda: 0.05)
    monkeypatch.setattr(view, "_SILENT_UNTIL", 0.0)
    monkeypatch.setattr(view, "job_handle", lambda client, project, issue: _Silent())

    assert await asyncio.wait_for(_the_whole_failure_of(object(), "demo", "412"), 5) is None
    assert view.unreachable_for() == 0, "the job's silence was remembered as the engine's (#145)"

