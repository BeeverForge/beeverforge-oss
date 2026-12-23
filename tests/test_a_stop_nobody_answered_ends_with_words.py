"""A stopped job never ends in silence, and no clock puts its card back in the backlog (ADR-0065).

Seen on every project: a job stopped, nobody answered for three days, and it ended without a word —
no comment, nothing told to whoever asked for the card, the documents it had written gone with it,
and the card standing in its column with nothing behind it. Any job ended the same way at
twenty-one days, also one that waited "until answered".

What is held here, on the REAL `JobWorkflow` and the real activity that says it, over a local board:
the people who can answer are told once, a day before, with the date; when the job ends the card
says so and stays where it is, whoever asked is told, and what the job had done is kept; a person's
answer then starts a new job that goes on from it; only a person sets the card aside; the number of
days is the project's; and a job parked before this replays, and is told at the hour its own timer
runs out.

Every time is the engine's, on Temporal's time-skipping test server.
"""

from __future__ import annotations

import subprocess
import uuid
from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import DecisionOption, DecisionRequest, JobState, RunResult
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.contracts.project import Project, stopped_days
from beeverforge.contracts.run import DeliveredDocument, KeptWork
from beeverforge.runtime import card_state, kept, unanswered
from beeverforge.runtime.temporal import activities as act
from beeverforge.runtime.temporal.io import (
    CoordinatorSayInput,
    HoldSyncInput,
    JobParams,
    RunJobInput,
    StopEndsInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import the_git_bed

git_bed = the_git_bed.git_bed
TQ = "test-a-stop-ends-with-words"
owns = pytest.mark.owns_its_engine

QUESTION = DecisionRequest(stage="plan", question="which way?", options=[
    DecisionOption(key="a", label="this way", consequence="the short road"),
    DecisionOption(key="b", label="that way")])


class World:
    def __init__(self) -> None:
        self.runs: list[RunJobInput] = []
        self.ends = None
        self.told: list[StopEndsInput] = []
        self.at: list = []
        self.settled: list[HoldSyncInput] = []
        self.said: list[str] = []
        self.the_forge_is_down = False


W = World()


@activity.defn(name="run_job")
async def runs(inp: RunJobInput) -> RunResult:
    W.runs.append(inp)
    return W.ends(inp) if callable(W.ends) else W.ends


@activity.defn(name="tell_a_stop_ends")
async def tells(inp: StopEndsInput) -> str:
    W.told.append(inp)
    W.at.append(activity.info().scheduled_time)
    return f"line about #{inp.issue}"


@activity.defn(name="settle_ticket")
async def settles(inp: HoldSyncInput) -> str:
    W.settled.append(inp)
    return inp.state


@activity.defn(name="notify_coordinator_say")
async def says(inp: CoordinatorSayInput) -> None:
    W.said.append(inp.text)


@activity.defn(name="check_pr_status")
async def status(inp) -> str:
    return "open"


@activity.defn(name="read_ci_checks")
async def checks(inp) -> CiDecision:
    return CiDecision(verdict="success", action=WAIT)


@activity.defn(name="pr_mergeable_state")
async def mergeable(inp) -> str:
    if W.the_forge_is_down:
        raise ApplicationError("the forge answered what nobody expected", non_retryable=True)
    return "blocked"


MOCKS = [runs, tells, settles, says, status, checks, mergeable]


def _policy(**more) -> RunResult:
    """A stop only a person settles (a rule of the organisation), so nothing is tried first."""
    return RunResult(ticket_id="12", state=JobState.ON_HOLD, hold_cause="policy",
                     note="the push was refused by a rule", **more)


@pytest.fixture
async def env():
    W.__init__()
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _start(env, *, ceiling: int | None = None, **params):
    return await env.client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue="12", **params),
        id=f"beeverforge-p-{uuid.uuid4().hex[:8]}", task_queue=TQ,
        **({"execution_timeout": timedelta(days=ceiling)} if ceiling else {}))


def _worker(env):
    return Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS)


def _days(a, b) -> float:
    return round((b - a).total_seconds() / 86400, 1)


# ── the job ─────────────────────────────────────────────────────────────────────────────────────

@owns
async def test_the_people_are_told_a_day_before_and_again_when_it_ends_and_nobody_skipped_it(env):
    W.ends = _policy(documents=[DeliveredDocument(path="docs/a.md", text="half of it")],
                     resume_handle="a-session", spent_turns=7)
    async with _worker(env):
        began = await env.get_current_time()
        h = await _start(env, impediment_deadline_days=5)
        result = await h.result()

    before, ended = W.told
    assert [t.ended for t in W.told] == [False, True]
    assert _days(began, W.at[0]) == 4.0 and _days(began, W.at[1]) == 5.0, W.at
    assert before.until[:16] == W.at[1].isoformat()[:16], "the date it was told is not when it ended"
    assert ended.work.documents[0].text == "half of it" and ended.work.spent_turns == 7
    assert ended.work.resume_handle == "a-session" and ended.work.branch == "beeverforge/12"
    assert result.state == JobState.ON_HOLD and W.settled == [], "a clock set the card aside"
    assert sum("line about" in s for s in W.said) == 2, "the operators' line heard both"


@owns
async def test_an_answer_after_the_warning_goes_on_at_once(env):
    W.ends = lambda inp: _policy() if not inp.attempt else RunResult(
        ticket_id="12", state=JobState.DONE)
    async with _worker(env):
        h = await _start(env, impediment_deadline_days=3)
        await env.sleep(timedelta(days=2, hours=2))
        parked = await h.query("awaiting_action")
        assert parked["at_deadline"] == "ends" and parked["ends_at"] == W.told[0].until
        await h.signal("act_on_impediment", args=["resume", ""])
        result = await h.result()
    assert result.state == JobState.DONE and len(W.told) == 1


@owns
async def test_a_question_waits_as_long_as_a_job_may_live_and_then_says_so(env):
    W.ends = RunResult(ticket_id="12", state=JobState.BLOCKED, note="which way?",
                       decision=QUESTION)
    async with _worker(env):
        began = await env.get_current_time()
        h = await _start(env, ceiling=21)
        await env.sleep(timedelta(days=1))
        parked = await h.query("awaiting_action")
        assert parked["wakes_at"] is None and parked["ends_at"], parked
        result = await h.result()
    assert result.state == JobState.BLOCKED
    assert [t.ended for t in W.told] == [False, True] and W.told[1].work.decision == QUESTION
    assert 20.5 < _days(began, W.at[1]) < 21, "the engine would have ended it without a word"


@owns
async def test_a_pull_request_nobody_merges_says_so_before_the_engine_ends_its_job(env):
    W.ends = RunResult(ticket_id="12", state=JobState.PR_OPEN, pr_url="https://f/pr/1")
    async with _worker(env):
        began = await env.get_current_time()
        h = await _start(env, ceiling=21, merge_deadline_days=60)
        result = await h.result()
    assert [t.ended for t in W.told] == [False, True], [t.model_dump() for t in W.told]
    assert W.told[1].pr_url == "https://f/pr/1" and 20.5 < _days(began, W.at[1]) < 21
    assert result.state == JobState.ON_HOLD


@owns
async def test_a_job_that_stopped_on_a_fault_of_the_watch_still_names_its_pull_request(env):
    W.ends, W.the_forge_is_down = RunResult(ticket_id="12", state=JobState.PR_OPEN,
                                            pr_url="https://f/pr/1"), True
    async with _worker(env):
        h = await _start(env, impediment_deadline_days=3)
        await h.result()
    assert W.told[-1].ended and W.told[-1].pr_url == "https://f/pr/1", W.told


@owns
async def test_the_job_that_takes_it_up_goes_on_from_what_was_kept(env):
    W.ends = RunResult(ticket_id="12", state=JobState.DONE)
    work = KeptWork(resume_handle="a-session", spent_turns=7, answer="DECISION a — this way",
                    documents=[DeliveredDocument(path="docs/a.md", text="half of it")])
    async with _worker(env):
        await (await _start(env, takes_up=work)).result()
    first = W.runs[0]
    assert (first.resume_handle, first.spent_turns, first.decision) == (
        "a-session", 7, "DECISION a — this way")
    assert first.outbox == work.documents


# ── what is said, where, and what is kept: the real activity over a local board ─────────────────

@pytest.fixture
def board(monkeypatch, tmp_path):
    """`shop` on the local board, with one card in Needs Action."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    ProjectRegistry().add(Project(name="shop", repo_path=str(tmp_path), language="en",
                                  tracker=ProviderRef(kind="local", repo="shop", options={})))
    project = ProjectRegistry().get("shop")
    LocalBoardSetup().create(project=project, owner="", title="shop", token=None)
    tracker = build_tracker(project)
    assert tracker.create_ticket(title="export", body="x") == "#1"
    monkeypatch.setattr(unanswered, "_on_the_forge", lambda project, issue: True)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    monkeypatch.setattr(card_state, "pull_request_of", lambda project, ref: ("", ""))
    made = build_board(project)
    assert made.set_column(issue="1", issue_url="", name="In progress")
    tracker.set_state("#1", JobState.ON_HOLD)
    return project, tracker, made


def _stop(**more) -> StopEndsInput:
    return StopEndsInput(project="shop", issue="1", run="run-1", stop=1, note="which way?",
                         until="2026-12-22T09:00:00+00:00",
                         **{"work": KeptWork(branch="beeverforge/1", decision=QUESTION),
                            **more})


def _comments(tracker) -> list[str]:
    return [c.body for c in tracker.comments("#1")]


def test_the_card_says_when_its_job_ends_and_stays_where_it_is(board):
    project, tracker, made = board
    where = dict(made.columns())
    line = unanswered.say(project, _stop(), tracker=tracker)

    [said] = _comments(tracker)
    assert "ends on 22 December 2026 at 09:00 UTC" in said and "which way?" in said, said
    assert "#1 still waits for an answer" in line
    assert made.columns() == where
    assert unanswered.say(project, _stop(), tracker=tracker) == "" and len(_comments(tracker)) == 1


def test_when_it_ends_the_card_waits_with_the_people_and_its_work_is_kept(board):
    project, tracker, made = board
    where = dict(made.columns())
    unanswered.say(project, _stop(ended=True), tracker=tracker)

    [said] = _comments(tracker)
    assert "`beeverforge/1`" in said and "no clock puts it back in the backlog" in said, said
    assert made.columns() == where
    state = card_state.of(project, "1", board=made, tracker=tracker)
    assert state.kind == card_state.LEFT and not state.stranded
    assert kept.of("shop", "1").decision == QUESTION


@pytest.fixture
def context(board, git_bed, tmp_path, monkeypatch):
    """`shop`'s context repository, a real bare one, and what its branches hold."""
    from beeverforge.contracts.product import ProductConfig

    project, tracker, _made = board
    seed = the_git_bed.a_repository_with_files(
        git_bed, tmp_path / "seed", {"README.md": "context\n", "product.yaml": "schema: 1\n"})
    bare = tmp_path / "context.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(bare)], check=True)
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda _project, repo, token="": str(bare))
    served = project.model_copy(update={"product": ProductConfig(docs_repo="acme/shop-context")})

    def branches() -> dict[str, str]:
        git = ["git", "--git-dir", str(bare)]
        names = subprocess.run([*git, "branch", "--format=%(refname:short)"], check=True,
                               capture_output=True, text=True).stdout.split()
        return {n: subprocess.run([*git, "show", f"{n}:{DRAFT.path}"], capture_output=True,
                                  text=True).stdout for n in names}

    return served, tracker, branches


DRAFT = DeliveredDocument(path="design-records/0004-how-long-the-history-is-kept.md",
                          text="# ADR-0004: half of it\n")


def test_the_documents_it_had_written_are_on_a_branch_a_person_can_open(context):
    project, tracker, branches = context
    unanswered.say(project, _stop(ended=True, work=KeptWork(documents=[DRAFT])), tracker=tracker)

    held = branches()
    [kept_on] = [n for n in held if n != "main"]
    assert held[kept_on] == DRAFT.text and held["main"] == "", "nobody accepted it"
    [said] = _comments(tracker)
    assert DRAFT.path in said and f"`acme/shop-context`, `{kept_on}`" in said, said
    assert kept.of("shop", "1").documents == [DRAFT]


def test_documents_that_could_not_be_put_there_are_said_to_be_with_the_factory(context, monkeypatch,
                                                                               caplog):
    project, tracker, branches = context

    def refuses(**_kw):
        raise RuntimeError("the forge did not answer")

    monkeypatch.setattr("beeverforge.product.authoring.file_delivered_documents", refuses)
    unanswered.say(project, _stop(ended=True, work=KeptWork(documents=[DRAFT])), tracker=tracker)
    assert set(branches()) == {"main"} and "BEEVERFORGE_DOCUMENTS_NOT_SHOWN" in caplog.text
    assert "are kept by the factory" in _comments(tracker)[0]
    assert kept.of("shop", "1").documents == [DRAFT]


def test_a_clock_never_moves_it_and_a_persons_act_does(board):
    project, tracker, made = board
    unanswered.say(project, _stop(ended=True), tracker=tracker)
    state = card_state.of(project, "1", board=made, tracker=tracker)

    assert not state.stranded, "the hourly round would put it back in the backlog"
    assert card_state.settle(project, state, by="somebody", tracker=tracker, board=made)
    assert "had ended with no answer" in _comments(tracker)[-1]
    assert kept.of("shop", "1"), "what was done is still there for its next job"


def test_the_answer_to_its_question_goes_to_the_next_job(board):
    project, tracker, _made = board
    unanswered.say(project, _stop(ended=True), tracker=tracker)

    assert kept.answered("shop", "1", "z") == ""
    assert kept.answered("shop", "1", "A") == "DECISION a — this way (the short road)"
    params = kept.for_the_next_job("shop", "#1")
    assert params["takes_up"].answer.startswith("DECISION a")
    kept.taken_up("shop", "1")
    assert kept.for_the_next_job("shop", "1") == {}


def test_a_card_whose_people_answered_is_picked_up_before_a_new_one(board):
    kept.keep("shop", "7", KeptWork())
    assert act._the_answered_first("shop", ["5", "6", "7", "8"]) == ["7", "5", "6", "8"]


@pytest.mark.parametrize("said, days", [(None, 3), (7, 7), (0, 1), (40, 18), ("soon", 3)])
def test_the_number_of_days_is_the_projects(tmp_path, said, days):
    project = Project(name="shop", repo_path=str(tmp_path),
                      **({} if said is None else {"stopped_days": said}))
    assert stopped_days(project) == days
