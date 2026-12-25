"""A job stopped because a service did not answer goes on by itself, and holds nobody.

Observed on a deployment: the forge did not answer one check of a pull request. The job parked, the
card said a person was needed, and the project's only lane was held behind it for days, about a
forge that had answered again minutes later.

What is held here: the job tries again at 2, 5, 10 and 20 minutes and then every 30; the card hears
it once; nobody is asked; and six hours of it is the operators', told what was tried. The same for
the model's usage limit. What a retry costs is not changed: an agent pass already paid for is not
run again on this schedule.

Runs the REAL `JobWorkflow` on Temporal's time-skipping test server; every time is the ENGINE's.
"""
# ruff: noqa: F811 — the engine and the world are fixtures, imported by name

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import test_a_finished_job_is_never_restarted_from_the_base as boxed
import test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself as ended
from gate_answers import SEAL_CHECK, answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner, Worker
from test_a_finished_job_is_never_restarted_from_the_base import repo  # noqa: F401
from test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself import (  # noqa: F401
    PR,
    W,
    _hours,
    _start,
    _until,
    env,
    world,
)
from test_walking_skeleton import FakePausedAgent

from beeverforge.contracts import JobState, Manifest, RunResult
from beeverforge.contracts.checks import REPAIR, WAIT, CiDecision
from beeverforge.contracts.run import FROM_THE_FORGE, FinishedChange
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    CiRepairInput,
    HoldSyncInput,
    MergeCheckInput,
    RunJobInput,
    WhoActsInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from beeverforge.techlead import voice
from beeverforge.techlead.classify import GATE, classify, next_try, unanswered

pytestmark = pytest.mark.owns_its_engine

#: what the forge's adapter says when it was not reached at all
SILENT = "GET /_apis/git/pullrequests/7 could not be reached: <urlopen error timed out>"
SCHEDULE = [2, 5, 10, 20, 30, 30, 30]
A_MOMENT = timedelta(seconds=30)


class Services:
    """What answers, from when; and what the factory did about it, by the engine's clock."""

    def __init__(self) -> None:
        self.answers_at: datetime | None = None         # None: it never answers
        self.fails = lambda inp: ApplicationError(SILENT, non_retryable=True)
        self.tried: list[datetime] = []
        self.inputs: list[RunJobInput] = []
        self.said: list[WhoActsInput] = []
        self.diagnosed = 0
        self.repaired = 0
        self.orders: list[datetime] = []
        self.takes: timedelta = timedelta(0)

    def silent(self) -> bool:
        return self.answers_at is None or activity.info().scheduled_time < self.answers_at

    def gaps(self) -> list[float]:
        return [round((b - a).total_seconds() / 60, 1) for a, b in
                zip(self.tried, self.tried[1:], strict=False)]


S = Services()


@pytest.fixture(autouse=True)
def services(world):
    S.__init__()
    return S


@activity.defn(name="run_job")
async def ran(inp: RunJobInput) -> RunResult:
    S.tried.append(activity.info().scheduled_time)
    S.inputs.append(inp)
    if S.silent():
        failed = S.fails(inp)
        if isinstance(failed, Exception):
            raise failed
        return failed
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR)


@activity.defn(name="say_who_acts")
async def says(inp: WhoActsInput) -> bool:
    S.said.append(inp)
    return True


@activity.defn(name="diagnose_impediment")
async def diagnoses(inp: HoldSyncInput) -> bool:
    S.diagnosed += 1
    return False


@activity.defn(name="read_ci_checks")
async def checks(inp: MergeCheckInput) -> CiDecision:
    return W.ci


@activity.defn(name="repair_ci")
async def repairs(inp: CiRepairInput) -> RunResult:
    """The pass reads the checks again before it launches anything (`repairable.what_to_repair`),
    and the forge does not answer that one read."""
    S.repaired += 1
    S.tried.append(activity.info().scheduled_time)
    if S.silent():
        return RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD, pr_url=PR,
                         merge_refused=True, code_changed=False,
                         note=f"the checks on this pull request could not be read ({SILENT}), so "
                              f"no repair pass was launched on a failure nobody saw — resume to "
                              f"read them again")
    W.ci = CiDecision(verdict="pending", action=WAIT)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR, code_changed=False)


@activity.defn(name="merge_pr_saying_why")
async def merges(inp: MergeCheckInput) -> str:
    S.orders.append(activity.info().scheduled_time)
    if S.silent():
        return SILENT
    W.forge.says = [(activity.info().scheduled_time, "merged")]
    return ""


@activity.defn(name="tell_the_requester")
async def tells(inp) -> bool:
    """Registered so its absence is not logged as a failure next to one that is real: the job is
    told nothing here, and its telling is best-effort (`workflow._tell_the_requester`)."""
    return True


def _name(fn) -> str:
    return getattr(fn, "__temporal_activity_definition").name


OURS = [ran, says, diagnoses, checks, repairs, merges, tells, SEAL_CHECK]
MOCKS = [*(m for m in ended.MOCKS if _name(m) not in {_name(o) for o in OURS}), *OURS]


def _worker(env: WorkflowEnvironment, **kw):
    return Worker(env.client, task_queue=ended.TQ, workflows=ended.FLOWS, activities=MOCKS, **kw)


async def _action(h) -> dict:
    return await h.query(JobWorkflow.awaiting_action) or {}


async def _parked(h, kind: str) -> dict:
    async def is_() -> bool:
        return (await _action(h)).get("kind") == kind
    await _until(is_, f"a park of kind {kind}")
    return await _action(h)


async def _gate_open(h) -> None:
    async def is_() -> bool:
        seen = await h.query(JobWorkflow.awaiting_merge) or {}
        return bool(seen.get("gate_live")) and not seen.get("working")
    await _until(is_, "the merge gate")


def _at(when: str) -> datetime:
    return datetime.fromisoformat(when)


# ── the stop, as it was seen ────────────────────────────────────────────────────────────────────

async def test_a_forge_that_answers_again_lets_the_job_go_on_and_nobody_is_asked(env):
    S.answers_at = (await env.get_current_time()) + timedelta(minutes=30)
    async with _worker(env):
        h = await _start(env)
        await _hours(env, 1)
        await _gate_open(h)
        await h.terminate()
    assert S.gaps() == SCHEDULE[:4], S.gaps()
    assert W.marked == [] and S.diagnosed == 0, "a person was asked about a forge that was away"


async def test_the_schedule_is_soon_at_first_and_then_every_half_hour_and_the_card_hears_once(env):
    async with _worker(env):
        h = await _start(env)
        await _hours(env, 3)
        seen = await _action(h)
        await h.terminate()
    assert S.gaps()[:len(SCHEDULE)] == SCHEDULE, S.gaps()
    [said] = S.said
    assert (said.said, said.issue) == ("service.trying", "10")
    assert seen["kind"] == "self_healing" and W.marked == []


async def test_what_the_job_says_of_itself_is_who_acts_since_when_and_what_is_next(env):
    began = await env.get_current_time()
    async with _worker(env):
        h = await _start(env)
        await _parked(h, "self_healing")
        first = (await _action(h))["acting"]
        await _hours(env, 1)
        later = (await _action(h))["acting"]
        await h.terminate()
    assert (first["who"], first["doing"], first["tries"]) == ("factory", "trying_again", 0)
    assert _at(first["next_at"]) - _at(first["since"]) == timedelta(minutes=2)
    assert _at(first["until"]) - _at(first["since"]) == timedelta(hours=6)
    assert abs(_at(first["since"]) - began) < A_MOMENT
    assert later["since"] == first["since"] and later["tries"] == 4, later
    assert _at(later["next_at"]) > _at(first["next_at"])


async def test_past_six_hours_it_is_the_operators_with_what_was_tried(env):
    async with _worker(env):
        h = await _start(env)
        await _hours(env, 8)
        parked = await _parked(h, "impediment")
        tries = len(S.tried) - 1
        await h.terminate()
    last = S.tried[-1] - S.tried[0]
    assert timedelta(hours=6) <= last <= timedelta(hours=6, minutes=1), last
    assert len(W.marked) == 1 and S.diagnosed == 1
    acting = parked["acting"]
    assert (acting["who"], acting["doing"], acting["tries"]) == ("operators", "tried", tries)
    assert acting["next_at"] == "" and acting["until"] == ""
    assert [s.said for s in S.said] == ["service.trying", "service.over"]
    assert S.said[-1].tries == tries


async def test_an_operator_who_resumes_after_the_tries_gives_it_six_more_hours(env):
    async with _worker(env):
        h = await _start(env)
        await _hours(env, 8)
        await _parked(h, "impediment")
        so_far = len(S.tried)
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _until(lambda: len(S.tried) > so_far, "the run the operator asked for")
        again = (await _parked(h, "self_healing"))["acting"]
        await h.terminate()
    assert again["tries"] == 0 and _at(again["since"]) > S.tried[so_far - 1]


# ── the same, where the pull request is already open ────────────────────────────────────────────

async def test_a_check_the_forge_did_not_answer_goes_back_to_the_watch_and_not_to_the_builder(env):
    """THE BUILDER ANSWERS AND THE REPAIR'S READ DOES NOT, BY CONSTRUCTION. This test used to make
    the forge silent by resetting `S.answers_at` in real time once it saw the builder's run, and
    the job raced it: on a CI runner the job reached `repair_ci` inside the test's 20 ms poll, the
    repair read a forge that answered, nothing parked, and the test waited out its 12 s on a park
    two engine minutes away (seen 2026-12-17 on two unrelated branches; reproduced by holding the
    test 1 s before the reset). The forge is silent from the start, and the builder's own run is
    the one answer it gives."""
    W.ci = CiDecision(verdict="failure", action=REPAIR, checks=["build"])
    S.fails = lambda inp: RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR)
    async with _worker(env):
        h = await _start(env)
        await _parked(h, "self_healing")
        assert S.repaired == 1, "the repair was not the one that could not read the checks"
        S.answers_at = await env.get_current_time()
        await _hours(env, 1)
        await _gate_open(h)
        await h.terminate()
    assert len(S.inputs) == 1, "the builder ran again for a check nobody could read"
    assert S.repaired >= 2 and W.marked == []


async def test_a_merge_a_person_ordered_is_ordered_again_and_not_asked_again(env):
    """The person answered; what did not answer is the forge."""
    S.answers_at = (await env.get_current_time())
    async with _worker(env):
        h = await _start(env)
        await _gate_open(h)
        S.answers_at = (await env.get_current_time()) + timedelta(minutes=5)
        await answer_merge_gate(h, "merge", "", "ana")
        result = await h.result()
    assert result.state == JobState.MERGED
    assert len(S.orders) == 3, S.orders
    assert S.orders[1] - S.orders[0] >= timedelta(minutes=2)
    assert W.marked == [] and len(S.inputs) == 1


async def test_whoever_wakes_the_job_by_hand_orders_no_merge_in_another_s_name(env):
    """The clock repeats the order its person gave; a hand on `resume` is not that person's."""
    S.answers_at = (await env.get_current_time())
    async with _worker(env):
        h = await _start(env)
        await _gate_open(h)
        S.answers_at = (await env.get_current_time()) + timedelta(days=30)
        await answer_merge_gate(h, "merge", "", "ana")
        await _parked(h, "self_healing")
        S.answers_at = await env.get_current_time()
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _gate_open(h)
        await h.terminate()
    assert len(S.orders) == 1, "a merge was ordered by a `resume`"


# ── the model's usage limit ─────────────────────────────────────────────────────────────────────

def _limited(until: str | None = None):
    return lambda inp: RunResult(ticket_id=inp.issue, state=JobState.PAUSED, note="rate limited",
                                 retry_at=until, resume_handle="sess-1")


async def test_a_usage_limit_is_tried_again_soon_and_passes_to_the_operators_at_six_hours(env):
    S.fails = _limited()
    async with _worker(env):
        h = await _start(env)
        limited = (await _parked(h, "rate_limit"))["acting"]
        await _hours(env, 8)
        parked = await _parked(h, "impediment")
        await h.terminate()
    assert S.gaps()[:5] == SCHEDULE[:5], S.gaps()
    assert (limited["who"], limited["doing"]) == ("factory", "trying_again")
    assert parked["acting"]["who"] == "operators" and parked["attempts_spent"] == len(S.tried) - 1
    assert all(i.resume_handle == "sess-1" for i in S.inputs[1:])


async def test_a_limit_that_says_when_it_expires_is_waited_for_until_then(env):
    """Asking every half hour before the hour it names would be asking what is already known; the
    six hours begin when it should have answered."""
    began = await env.get_current_time()
    S.fails = _limited((began + timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    S.answers_at = began + timedelta(hours=9)
    async with _worker(env):
        h = await _start(env)
        acting = (await _parked(h, "rate_limit"))["acting"]
        await _hours(env, 10)
        await _gate_open(h)
        await h.terminate()
    assert len(S.tried) == 2 and S.tried[1] >= S.answers_at, S.tried
    assert _at(acting["next_at"]) >= S.answers_at
    assert _at(acting["until"]) - S.answers_at >= timedelta(hours=5, minutes=59)
    assert W.marked == []


# ── what a retry costs is not changed ───────────────────────────────────────────────────────────

async def test_a_pass_already_paid_for_is_not_run_again_on_this_schedule(env, monkeypatch):
    """The builder worked and what it wrote was lost when the push was not answered: running it
    again costs a whole pass, so the old bound on those stands (three, far apart)."""
    monkeypatch.setattr(wf, "_A_RUN_THAT_COST_NOTHING", timedelta(seconds=-1))
    async with _worker(env, workflow_runner=UnsandboxedWorkflowRunner()):
        h = await _start(env)
        first = (await _parked(h, "self_healing"))["acting"]
        await _hours(env, 8)
        parked = await _parked(h, "impediment")
        await h.terminate()
    assert S.gaps() == [15, 45, 90], S.gaps()
    assert "acting" not in parked
    # …AND THE BOX CALLED NOBODY ABOUT IT, so the job says who is on it, and the card hears it once
    assert (first["who"], first["doing"], first["tries"]) == ("factory", "trying_again", 0)
    assert round((_at(first["next_at"]) - _at(first["since"])).total_seconds() / 60) == 15
    assert [said.said for said in S.said] == ["service.paid"], S.said


async def test_a_finished_change_is_opened_by_the_next_try_whatever_the_run_had_cost(env,
                                                                                       monkeypatch):
    """Only its pull request is missing (#952), so a try pays for nothing again and comes soon. An
    attempt that is lost before it opened it, whose park the workflow makes, leaves it to the next."""
    monkeypatch.setattr(wf, "_A_RUN_THAT_COST_NOTHING", timedelta(seconds=-1))
    left = FinishedChange(head="a" * 40, card="d", body="Closes #10",
                    result=RunResult(ticket_id="10", state=JobState.PR_OPEN))
    refused = RunResult(ticket_id="10", state=JobState.ON_HOLD, finished=left,
                        resume_handle=FROM_THE_FORGE,
                        note="the pull request could not be opened: RateLimited: gh pr create "
                             "failed: GraphQL: API rate limit already exceeded")
    S.answers_at = (await env.get_current_time()) + timedelta(minutes=10)
    S.fails = lambda inp: (refused if inp.finished is None
                           else ApplicationError(SILENT, non_retryable=True))
    async with _worker(env, workflow_runner=UnsandboxedWorkflowRunner()):
        h = await _start(env)
        await _hours(env, 1)
        await _gate_open(h)
        await h.terminate()
    assert [i.finished for i in S.inputs] == [None, left, left]
    assert S.gaps() == [2, 15], S.gaps()
    assert W.marked == []


async def test_a_stop_that_is_no_service_s_is_a_person_s_as_before(env):
    S.fails = lambda inp: RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD,
                                    note="validations failed after 2 repairs")
    async with _worker(env):
        h = await _start(env)
        parked = await _parked(h, "impediment")
        await h.terminate()
    assert len(S.tried) == 1 and S.said == [] and "acting" not in parked


async def test_the_run_is_told_the_job_tries_again_by_itself(env):
    """So the box does not call a person about what the job is about to try (`JobRunner._hold`)."""
    async with _worker(env):
        h = await _start(env)
        await _hours(env, 1)
        await h.terminate()
    assert [i.tried_again for i in S.inputs][:3] == [0, 1, 2]


async def test_a_stop_that_passed_by_itself_is_said_once_with_why_and_what_is_left(env):
    S.answers_at = (await env.get_current_time()) + timedelta(minutes=30)
    async with _worker(env):
        h = await _start(env)
        await _hours(env, 1)
        await _gate_open(h)
        await h.terminate()
    assert [w.said for w in S.said] == ["service.trying", "park.passed.pr"]
    assert "could not be reached" in S.said[-1].why


async def test_a_job_a_person_released_says_no_such_line(env):
    S.fails = lambda inp: RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD,
                                    note="validations failed after 2 repairs")
    async with _worker(env):
        h = await _start(env)
        await _parked(h, "impediment")
        S.answers_at = await env.get_current_time()
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _gate_open(h)
        await h.terminate()
    assert not [w for w in S.said if w.said.startswith("park.passed")]


# ── jobs already running ────────────────────────────────────────────────────────────────────────

async def test_a_job_parked_before_this_replays_and_takes_the_new_way_at_its_next_stop(
        env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        later = (wf._A_SERVICE_IS_TRIED_AGAIN, wf._A_STOP_IS_RUN_ONCE_MORE)
        m.setattr(tw, "patched", lambda name: False
                  if name.startswith(later) else real(name))
        async with _worker(env, max_cached_workflows=0):
            h = await _start(env)
            await _parked(h, "impediment")
            before = await h.fetch_history()
    assert len(S.tried) == 1, "the recording is not of a job from before"
    replayer = Replayer(workflows=ended.FLOWS, data_converter=pydantic_data_converter)
    await replayer.replay_workflow(before)
    async with _worker(env):
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        acting = (await _parked(h, "self_healing"))["acting"]
        after = await h.fetch_history()
        await h.terminate()
    assert acting["who"] == "factory"
    await replayer.replay_workflow(after)


# ── the box, which speaks on the card itself ────────────────────────────────────────────────────

@pytest.fixture
def one_job(repo, tmp_path):
    """A real runner over a real repository; its agent stops on a dropped connection."""
    return boxed._Job(repo, tmp_path, agent=boxed._Agent(stop_first="connection reset by peer"),
                      manifest=Manifest(validate={"test": "true", "security": "true"},
                                        recovery_max_attempts=0))


@pytest.mark.parametrize("tried,calls", [(0, False), (3, False), (None, True)],
                         ids=["the job tries again", "it already did", "nobody tries again"])
def test_the_box_calls_a_person_only_when_nothing_tries_again(one_job, tried, calls):
    """`tried_again` None is a run no workflow holds, or one of a worker from before this."""
    result = one_job.runner().run(boxed.TICKET.id, **({} if tried is None else {"tried_again": tried}))
    assert result.state == JobState.ON_HOLD and "connection reset" in result.note
    assert result.resume_handle, "what the pass had written was not kept"
    said = [c for c in one_job.tracker.comments if "connection reset" in c]
    assert bool(said) is calls, one_job.tracker.comments
    parked = [b for b in result.handed_back or [] if b.state == JobState.ON_HOLD]
    assert bool(parked) is calls, "the card was put to a person about what the job tries again"


def test_the_box_says_a_usage_limit_once(one_job):
    one_job.agent = FakePausedAgent("rate_limit", retry_at="15:00")
    for tried in (0, 1, 2):
        assert one_job.runner().run(boxed.TICKET.id, tried_again=tried).state == JobState.PAUSED
    assert len([c for c in one_job.tracker.comments if "15:00" in c]) == 1


@pytest.mark.parametrize("said", ["service.trying", "service.paid", "service.over",
                                  "review.unsettled", "park.passed", "park.passed.pr"])
@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
async def test_what_is_said_on_the_card_is_in_its_language_and_whole(monkeypatch, said, language):
    told: list[tuple[str, str]] = []
    project = SimpleNamespace(name="acme", language=language)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(acts, "_tracker_for", lambda p: None)
    monkeypatch.setattr(acts, "_queued", lambda p, t: SimpleNamespace(
        comment=lambda ref, body: told.append((ref, body))))
    assert await acts.say_who_acts(WhoActsInput(project="acme", issue="9", said=said,
                                                detail="network", minutes=2, hours=6, tries=15))
    [(ref, body)] = told
    assert ref == "9" and "{" not in body
    assert (" the " in body.lower()) is (language == "en"), body
    if said in ("service.trying", "service.over"):
        assert "6" in body and ("2 min" in body or "15" in body), body


@pytest.mark.parametrize(("note", "en", "pt"), [
    ("job errored after retries: ActivityError: Activity task timed out",
     "ran out of time", "passou do tempo"),
    ("job errored after retries: HTTPError: HTTP 502: Bad Gateway", "a network", "falha de rede"),
    ("job errored after retries: KeyError: 'x'", "a step of the job", "um passo do trabalho"),
    ("the gate `test` did not start", "the gate `test`", "the gate `test`"),
])
def test_a_stop_that_passed_is_said_without_an_exceptions_name(note, en, pt):
    """#1575"""
    for language, words in (("en", en), ("pt-BR", pt)):
        said = voice.why_it_stopped(note, language)
        assert words in said and "Error" not in said and "errored" not in said


async def test_the_card_hears_plain_words_and_the_workers_log_keeps_the_name(monkeypatch, caplog):
    """#1575"""
    from beeverforge.observability.logs import OURS

    told: list[str] = []
    project = SimpleNamespace(name="acme", language="en")
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(acts, "_tracker_for", lambda p: None)
    monkeypatch.setattr(acts, "_queued", lambda p, t: SimpleNamespace(
        comment=lambda ref, body: told.append(body)))
    with caplog.at_level("INFO", logger="beeverforge"):
        assert await acts.say_who_acts(WhoActsInput(
            project="acme", issue="9", said="park.passed",
            why="job errored after retries: ActivityError: Activity task timed out"))
    [body] = told
    assert "ran out of time" in body and "Error" not in body
    [kept] = [r for r in caplog.records if "BEEVERFORGE_STOP_PASSED" in r.getMessage()]
    assert "ActivityError" in kept.getMessage()
    assert kept.name.split(".")[0] in OURS, "the worker drops the INFO of any other logger"


# ── which stops are a service's, and when the next try is: pure ─────────────────────────────────

@pytest.mark.parametrize("note", [
    SILENT,
    f"job errored after retries: {SILENT}",
    "GET /_apis/build/builds → 503 Service Unavailable",
    "job errored after retries: gh pr view failed: HTTP 502: Bad Gateway (https://api.example)",
    "gh pr checks failed: error connecting to api.example.com",
    "fatal: unable to access 'https://forge.example/x.git/': Could not resolve host: forge.example",
    "could not clone: the remote end hung up unexpectedly",
    "could not clone: Failed to connect to forge.example port 443 after 130001 ms",
    "agent stopped: API Error: 529 overloaded_error",
    "agent stopped: connection reset by peer",
    "the forge did not answer in 20s",
    "job errored after retries: The read operation timed out",
])
def test_a_service_that_did_not_answer_is_known_by_what_it_left_behind(note):
    assert unanswered(note) is not None, classify(note)


@pytest.mark.parametrize("note,cause", [
    ("validations failed after 2 repairs", ""),
    ("setup: `make deps` exited 1", ""),
    ("bad credentials", ""),
    ("a check named 'connection timed out tests' is failing", GATE),
    ("the merge lost a race: base branch was modified", ""),
    ("ActivityError: Activity task timed out", ""),
    ("card `SHOP-503` was not found", ""),
    ("a suite of 502 tests failed", ""),
    ("", ""),
])
def test_and_nothing_else_is(note, cause):
    assert unanswered(note, cause=cause) is None


def test_a_stop_whose_tries_are_spent_is_not_begun_again():
    assert unanswered("still rate-limited after 16 auto-resumes") is None
    assert unanswered("rate limit", spent=3) is None


def test_the_tries_fill_the_six_hours_and_end_on_them():
    waited, steps = 0.0, []
    while (step := next_try(len(steps), waited)) is not None:
        steps.append(step)
        waited += step
        assert len(steps) < 50
    assert [s / 60 for s in steps[:7]] == SCHEDULE
    assert waited == 6 * 3600


def test_a_note_that_only_quotes_the_engines_words_did_not_run_out_of_time():
    from beeverforge.techlead import voice

    quoted = voice.why_it_stopped("job errored after retries: ValueError: the check "
                                  "`activity task timed out` failed", "en")
    assert "ran out of time" not in quoted and "interrupted" not in quoted
    assert "ran out of time" in voice.why_it_stopped(
        "job errored after retries: TimeoutError: activity task timed out", "en")
    assert "interrupted" in voice.why_it_stopped(
        "job errored after retries: ActivityError: activity Heartbeat timeout", "en")
