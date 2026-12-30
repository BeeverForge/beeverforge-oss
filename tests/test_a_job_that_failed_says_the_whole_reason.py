"""A JOB THAT FAILED PAST ITS RETRIES SAYS ITS WHOLE REASON TO WHO MAY READ IT.

Its note quotes the first 150 characters of the error, and ended inside the one name that was the
answer ("Unable to find image 'beeverforge-…"). The whole text was kept (`RunResult.failure`) and
given to nobody who reads the job: a tool that failed can quote a credential. What is pinned:

  1. a reason that is cut ends at a word, in the note and wherever the note is quoted shorter;
  2. the box's own words reach the error whole, where they were cut at 300 characters;
  3. `GET /api/v1/jobs/{project}/{issue}/detail` gives the whole text as `failure`, its credentials
     withheld, for a held job and for one that ended, and `failure_cut` says when its start is gone;
  4. a job in flight goes on as it did: what a stop is READ from is the text it was read from.
"""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.run import FAILURE_MAX
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import HoldSyncInput, JobParams, RunJobInput
from beeverforge.util.causes import describe, describe_whole
from beeverforge.util.cut import at_a_word
from tests.test_causes import _activity_error

IMAGE = "'beeverforge-python:latest'"
DOCKER = (f"Unable to find image {IMAGE} locally\n"
          "docker: Error response from daemon: pull access denied for beeverforge-python, repository "
          "does not exist or may require 'docker login': denied: requested access to the resource is "
          "denied.\nSee 'docker run --help'.")
BOX = f"could not start the box 'beeverforge-beeverforge-demo-13' (docker run exited 125): {DOCKER}"
TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" * 2
LEAKY = (f"CalledProcessError: git push https://x-access-token:{TOKEN}@forge.example/acme/shop.git\n"
         f"Authorization: Bearer {TOKEN}\nfatal: the remote end hung up")


def _raised(text: str):
    return _activity_error(ApplicationError(text, type="RuntimeError"))


# ── 1. a cut ends at a word ────────────────────────────────────────────────────────────────────

def test_the_note_of_the_box_that_did_not_start_ends_before_the_name_it_has_no_room_for():
    from beeverforge.runtime.temporal.workflow import _the_park_of_a_failed_run_job

    parked = _the_park_of_a_failed_run_job(
        _raised(BOX), JobParams(project="acme", issue="12", stops_have_codes=True))

    assert parked.note.endswith("Unable to find image…"), parked.note
    assert IMAGE in parked.failure and parked.failure.endswith("See 'docker run --help'.")


def test_every_cut_of_a_reason_ends_where_a_word_does():
    whole = " ".join(describe(_raised(BOX), limit=10_000).split())
    for limit in range(60, len(whole)):
        said = describe(_raised(BOX), limit=limit)
        kept = said.removesuffix("…")
        assert len(said) <= limit and said != kept, (limit, said)
        assert whole.startswith(kept) and whole[len(kept)] == " ", (limit, said)
    assert describe(_raised(BOX), limit=len(whole)) == whole


@pytest.mark.parametrize(("text", "most", "said"), [
    ("one two three", 13, "one two three"),
    ("one two three", 12, "one two…"),
    ("one two three", 8, "one two…"),       # the room ends right after a word
    ("one\ntwo three", 6, "one…"),
    ("word " + "x" * 90, 40, "word " + "x" * 34 + "…"),     # no words to cut between
    ("x" * 90, 40, "x" * 39 + "…"),
])
def test_a_text_is_cut_between_two_words_where_it_has_them(text, most, said):
    assert at_a_word(text, most) == said


def test_the_note_is_cut_at_a_word_where_it_is_quoted_shorter():
    from beeverforge.runtime import ci_park
    from beeverforge.techlead.conversation import waiting_on

    note = "job errored after retries: " + "a reason of some length " * 20
    for said in (ci_park.short(note), waiting_on({"action": {"kind": "impediment", "note": note}})):
        assert said.endswith("…") and note[note.index(said[-20:-1]) + 19] == " ", said

    # With a failing check it has more room, and the end of that line is the link: half of one opens nothing.
    link = "https://ci.example/acme/web/actions/runs/1234567890/job/9876543210"
    check = f"{ci_park.LABEL} 'unit' — step '{'run the tests of this part ' * 10}' ({link})"
    said = ci_park.short(f"the checks failed on the pull request\n{check}\nits log")
    assert said.endswith("…") and "https:" not in said and len(said) <= 400, said


# ── 2. the box's own words ─────────────────────────────────────────────────────────────────────

def _the_box_says(monkeypatch, words: str) -> str:
    import beeverforge.adapters.sandbox.container as box_mod

    def daemon(args, timeout=120, env=None):
        if args[:2] == ["docker", "run"]:
            return 125, words
        return (1, "No such object") if args[:2] == ["docker", "inspect"] else (0, "")

    monkeypatch.setattr(box_mod, "_host", daemon)
    box = box_mod.ContainerSandbox(image="img", project="acme")
    with pytest.raises(RuntimeError) as refused:
        box.prepare(repo_path=Path(__file__).parents[1], base_branch="main", branch="beeverforge/12")
    return str(refused.value)


def test_what_docker_said_of_a_box_that_did_not_start_is_kept_to_its_end(monkeypatch):
    pulled = "".join(f"{n:012x}: Pulling fs layer\n" for n in range(12))
    said = _the_box_says(monkeypatch, pulled + DOCKER)
    assert "(docker run exited 125): 000000000000: Pulling" in said
    assert said.endswith(DOCKER), "the reason was cut before it was kept"


def test_docker_words_past_the_bound_lose_their_start_and_say_so(monkeypatch):
    import beeverforge.adapters.sandbox.container as box_mod

    pulled = "".join(f"{n:012x}: Pulling fs layer\n" for n in range(900))
    said = _the_box_says(monkeypatch, pulled + DOCKER)
    assert said.endswith(DOCKER) and "exited 125): …" in said
    assert len(said) < box_mod.SAID_MAX + 200


# ── 3. the read ────────────────────────────────────────────────────────────────────────────────

class _Handle:
    """A job as the engine holds it: `park` while it is held, `ended` or `raised` once closed."""

    def __init__(self, *, park=None, ended=None, raised=None, silent=False):
        self.id, self.run_id = "beeverforge-acme-12", "run-1"
        self._park, self._ended, self._raised, self._silent = park, ended, raised, silent

    async def describe(self):
        status = tv.WorkflowExecutionStatus
        return SimpleNamespace(
            status=(status.COMPLETED if self._ended is not None else
                    status.FAILED if self._raised is not None else status.RUNNING),
            id=self.id, run_id=self.run_id, start_time=None, close_time=None, memo=None)

    async def query(self, which, *_a, **_k):
        if self._silent:
            await asyncio.sleep(30)
        name = getattr(which, "__name__", str(which))
        return self._park if name == "awaiting_action" else None

    async def result(self):
        if self._raised is not None:
            raise self._raised
        return self._ended


def _detail(monkeypatch, **job) -> dict:
    """What the route answers of one job, through the real read and its declared model."""
    from fastapi.testclient import TestClient

    from beeverforge.api import app as api

    handle = _Handle(**job)

    async def connect():
        return SimpleNamespace(get_workflow_handle=lambda _id, **_k: handle)

    monkeypatch.setattr(tv, "connect", connect)
    monkeypatch.setattr(api, "_temporal", lambda: (tv, "", "default"))
    answered = TestClient(api.app).get("/api/v1/jobs/acme/12/detail")
    assert answered.status_code == 200, answered.text
    return answered.json()


def _park(failure: str, note: str = "job errored after retries: RuntimeError…") -> dict:
    return {"kind": "impediment", "state": "on_hold", "note": note, "failure": failure}


def _ended(failure: str, note: str = "job errored after retries: RuntimeError…") -> dict:
    return RunResult(ticket_id="12", state=JobState.SKIPPED, note=note,
                     failure=failure).model_dump(mode="json")


HELD_AND_ENDED = pytest.mark.parametrize("job", [
    lambda *said: {"park": _park(*said)}, lambda *said: {"ended": _ended(*said)}],
    ids=["held", "ended"])


@HELD_AND_ENDED
def test_the_detail_gives_the_whole_reason(monkeypatch, job):
    said = _detail(monkeypatch, **job(f"RuntimeError: {BOX}"))
    assert said["failure"] == f"RuntimeError: {BOX}"
    assert said["failure_cut"] is False
    assert "failure" not in (said.get("action") or {}), "the raw text left with the park"


@HELD_AND_ENDED
def test_no_credential_leaves_with_the_reason(monkeypatch, job):
    """THE WHOLE ANSWER, not the new field alone: the note is the front of the same error, and the
    detail repeats it in `why`."""
    note = f"job errored after retries: git push https://x-access-token:{TOKEN}@forge.example/a.git"
    said = _detail(monkeypatch, **job(LEAKY, note))
    assert TOKEN not in json.dumps(said), said
    assert said["failure"].endswith("fatal: the remote end hung up")
    assert said["failure"].count("[credential withheld]") == 2, said["failure"]
    assert "[credential withheld]@forge.example/a.git" in said["why"]


@HELD_AND_ENDED
def test_a_reason_longer_than_the_bound_says_its_start_is_gone(monkeypatch, job):
    raised = _raised("the first line\n" + "".join(f"  path/to/file-{n}.txt\n" for n in range(900))
                     + "fatal: the reason")
    kept = describe_whole(raised, limit=FAILURE_MAX)
    said = _detail(monkeypatch, **job(kept))
    assert said["failure_cut"] is True and len(said["failure"]) <= FAILURE_MAX
    assert said["failure"].startswith("…  path/to/file-") or said["failure"].startswith("…path/to/")
    assert said["failure"].endswith("fatal: the reason")


@HELD_AND_ENDED
def test_a_job_with_no_such_failure_says_so_with_null(monkeypatch, job):
    said = _detail(monkeypatch, **job(""))
    assert (said["failure"], said["failure_cut"]) == (None, False)


def test_a_job_whose_workflow_failed_says_on_what(monkeypatch):
    raised = WorkflowFailureError(cause=_raised(f"{BOX}\n{LEAKY}"))
    said = _detail(monkeypatch, raised=raised)
    assert said["state"] == "failed" and IMAGE in said["failure"]
    assert TOKEN not in json.dumps(said) and said["failure_cut"] is False


def test_a_job_that_did_not_answer_claims_nothing_of_its_reason(monkeypatch):
    monkeypatch.setattr(tv, "job_deadline", lambda: 0.05)
    said = _detail(monkeypatch, silent=True)
    assert said["unread"] is True and "failure" not in said


async def test_the_list_of_jobs_still_leaves_the_text_out():
    """The list is read by every page every few seconds: it gives the note, never the whole text."""
    handle = _Handle(park=_park(LEAKY))
    client = SimpleNamespace(get_workflow_handle=lambda _id, **_k: handle)
    _state, action, _live = await tv._domain_state(client, await handle.describe())
    assert action["kind"] == "impediment" and "failure" not in action


# ── 3b. the same, of a real job on the real engine ─────────────────────────────────────────────

@pytest.mark.owns_its_engine
async def test_a_real_job_says_its_reason_while_it_is_held_and_after_a_person_ends_it():
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    from beeverforge.runtime.temporal.workflow import JobWorkflow
    from tests import a_job_workflow_on_a_test_queue as bed

    @activity.defn(name="run_job")
    async def fails(inp: RunJobInput) -> RunResult:
        raise ApplicationError(BOX, type="RuntimeError", non_retryable=True)

    @activity.defn(name="mark_needs_action")
    async def marks_the_park(inp: HoldSyncInput) -> str:
        return "ok"

    @activity.defn(name="diagnose_impediment")
    async def diagnoses_nothing(inp: HoldSyncInput) -> bool:
        return False

    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        worker = Worker(env.client, task_queue=bed.TQ, workflows=[JobWorkflow], activities=[
            fails, bed.mock_status_merged, bed.mock_stop_job, bed.mock_refresh_knowledge,
            bed.mock_promote_staging, bed.mock_release_prod, marks_the_park, diagnoses_nothing])
        async with worker:
            h = await env.client.start_workflow(
                JobWorkflow.run,
                JobParams(project="p", issue="21", promote=False, stops_have_codes=True),
                id=tv.job_id("p", "21"), task_queue=bed.TQ)
            await bed._wait_parked(h)
            await env.sleep(timedelta(minutes=12))      # run once more by the factory first
            await bed._wait_parked(h)
            held = await tv.job_detail(env.client, "p", "21", "default")
            await h.signal(JobWorkflow.act_on_impediment, args=["skip"])
            await h.result()
            ended = await tv.job_detail(env.client, "p", "21", "default")
    finally:
        await env.shutdown()

    assert held["action"]["note"].endswith("Unable to find image…"), held["action"]["note"]
    assert held["failure"].endswith(BOX) and held["failure_cut"] is False
    assert ended["state"] == "skipped" and ended["failure"] == held["failure"]


async def test_a_held_job_that_ends_with_no_persons_skip_keeps_its_whole_reason():
    """Nobody skipped it: its time ran out, and it ends held. The person who opens it the week
    after reads the same reason."""
    from beeverforge.runtime.temporal import workflow as wf

    params = JobParams(project="acme", issue="12", stops_have_codes=True)
    held = wf._the_park_of_a_failed_run_job(_raised(BOX), params)
    ended = await wf.JobWorkflow()._skip(params, held, held.note, by_a_person=False)
    assert ended.state == JobState.ON_HOLD and ended.stop == held.stop
    assert ended.failure == held.failure and ended.failure.endswith(BOX)


async def test_a_change_the_line_to_merge_could_not_take_keeps_its_whole_reason(monkeypatch):
    """The other stop with the code of a job that failed: its note quotes 160 characters."""
    from beeverforge.runtime.temporal import workflow as wf

    async def refuses(*_a, **_k):
        raise _raised(BOX)

    async def gives_back(*_a, **_k):
        return None

    job = wf.JobWorkflow()
    monkeypatch.setattr(wf.workflow, "execute_activity", refuses)
    monkeypatch.setattr(wf.workflow, "info",
                        lambda: SimpleNamespace(workflow_id="beeverforge-p-12", run_id="r"))
    monkeypatch.setattr(job, "_gives_up_its_turn", gives_back)
    parked = await job._waits_for_its_turn(
        JobParams(project="p", issue="12", stops_have_codes=True),
        RunResult(ticket_id="12", state=JobState.PR_OPEN, pr_url="https://forge.example/pr/1"))
    assert "Unable to find image…)" in parked.note and parked.failure.endswith(BOX)


# ── 4. the jobs that run when this is installed ────────────────────────────────────────────────

HISTORIES = Path(__file__).parent / "fixtures" / "histories"


@pytest.mark.parametrize("name", ["a_failure_cut_inside_a_word_before_stops_had_a_code",
                                  "a_failure_cut_inside_a_word_with_its_stops_code"])
async def test_a_job_whose_reason_was_cut_inside_a_word_replays(name):
    """Recorded on main at bd425dfe, whose cut fell inside "rate limits": read as "rate limit", a
    service out of breath, so the job waits and runs again by itself. Read at the word before, it is
    a stop nobody knows, which asks a person: other commands, and the job in flight would break."""
    from temporalio.client import WorkflowHistory
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.worker import Replayer

    from beeverforge.runtime.temporal.workflow import JobWorkflow

    raw = (HISTORIES / f"{name}.json").read_text(encoding="utf-8")
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(WorkflowHistory.from_json(name, raw))
