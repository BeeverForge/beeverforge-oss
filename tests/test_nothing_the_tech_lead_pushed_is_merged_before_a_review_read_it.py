"""What the Tech Lead's hand pushes is told to the job before it is pushed, and its merge lands
nothing an independent review has not read at the commit the change is at.

WHAT WAS WRONG. `hand_in` pushed and told no job, and put its own push down as read: the next call of
`merge` then let in what the same hand had written, with nobody else having read it.

The bench and its real git are those of
`test_the_tech_leads_tools_mend_a_change_on_a_bench_without_a_credential`; what the job does with
what it is told is `test_the_tech_leads_hand_is_a_pass_like_any_other`.
"""
# ruff: noqa: F811 — `bench`, `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from temporalio.client import WorkflowExecutionStatus
from temporalio.service import RPCError, RPCStatusCode

from beeverforge.contracts import Manifest, RunResult
from beeverforge.roles import techlead_tools
from beeverforge.runtime.temporal import view
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.a_techlead_session import CLEAR, HEAD, floor, git_bed  # noqa: F401
from tests.test_the_tech_leads_tools_mend_a_change_on_a_bench_without_a_credential import (
    BRANCH,
    _bench_dir,
    bench,  # noqa: F401
    commit,
    git,
)
from tests.test_the_tech_leads_tools_merge_only_what_is_safe_and_was_read import _merge, _ready
from tests.the_tree_read_once import parsed

#: the tools' own words with the engine, before the bed puts its own in their place
ASK, ON, OFF = techlead_tools._as_read, techlead_tools._a_hand_on, techlead_tools._the_hand_off


def _taken(bench) -> str:
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "mine.py").write_text("MINE = 1\n")
    del bench.forge.calls[:]
    return git(bench.bare, "rev-parse", BRANCH)


def _hands_in(bench):
    return bench.call("hand_in", bench.desk("h1"), number=bench.card, what_you_did="added mine.py")


# ── the job is told, before the push ───────────────────────────────────────────────────────────

def test_the_job_stops_before_the_forge_is_asked_and_hears_when_it_is_over(bench):
    taken = _taken(bench)

    text, refused = _hands_in(bench)

    assert not refused, text
    calls = bench.forge.calls
    assert calls.index("the job is told") < calls.index("auto_merge_armed")
    assert bench.hands == [("on", bench.card, taken), ("off", bench.card, taken, True)]
    assert git(bench.bare, "rev-parse", BRANCH) != taken
    assert "has the reviewer read it" in text and "`start` the card" not in text


def test_nothing_is_pushed_under_a_job_that_does_not_answer_and_the_bench_is_kept(bench):
    taken = _taken(bench)
    bench.deaf = "the job is in the middle of something"

    text, refused = _hands_in(bench)

    assert refused and "in the middle of something" in text and "Nothing was pushed" in text
    assert git(bench.bare, "rev-parse", BRANCH) == taken and bench.hands == []
    bench.deaf = ""
    text, refused = bench.call("hand_in", bench.desk("h2"), number=bench.card,
                               what_you_did="added mine.py")
    assert not refused, text


def test_a_push_refused_before_it_was_tried_is_said_to_the_job_as_that(bench):
    taken = _taken(bench)
    bench.forge.armed_by = "Ana Souza"
    text, refused = _hands_in(bench)
    assert refused and bench.hands[-1] == ("off", bench.card, taken, False), text


def test_a_push_git_refused_may_have_been_made_and_is_said_so(bench, monkeypatch):
    taken = _taken(bench)
    real = bench.forge.change_refs

    def stale(*, pr):
        refs = real(pr=pr)
        commit(bench.seed, BRANCH, {"late.py": "LATE = 1\n"}, "a push in the window")
        bench.forge.change_refs = real
        return type(refs)(refs.branch, refs.base, taken)

    bench.forge.change_refs = stale
    text, refused = _hands_in(bench)
    assert refused and bench.hands[-1] == ("off", bench.card, taken, True), text


def test_with_no_job_on_the_card_the_next_one_is_said_to_have_it_read(bench):
    _taken(bench)
    bench.jobs[:] = []
    text, refused = _hands_in(bench)
    assert not refused, text
    assert bench.hands == [] and "`start` the card" in text and "reviewer read" in text


# ── its own reading is no review ────────────────────────────────────────────────────────────────

def test_what_the_hand_pushed_is_not_read_by_its_having_pushed_it(bench):
    _taken(bench)
    text, refused = _hands_in(bench)
    assert not refused, text
    bench.stopped_at_the_merge(bench.card)
    text, refused = _merge(bench, bench.card)
    assert refused and "moved since you read it" in text and not bench.acts("merge")


def test_a_commit_no_independent_review_read_is_not_merged_and_a_reading_is_asked_for(bench):
    """Read whole by the Tech Lead itself (`look`), its checks green, and still not merged."""
    _taken(bench)
    _hands_in(bench)
    bench.stopped_at_the_merge(bench.card)
    bench.call("read_change", number=bench.card)

    text, refused = _merge(bench, bench.card)

    assert refused and "no independent review has read" in text and not bench.acts("merge")
    assert git(bench.bare, "rev-parse", BRANCH)[:10] in text
    assert bench.acts("review") == [("review", {"issue": bench.card})]
    assert "I have asked for that reading" in text

    # …and once one has, and the policy leaves nothing to a person, it goes in at that commit
    now = git(bench.bare, "rev-parse", BRANCH)
    bench.change, bench.after_a_pass = bench.change.model_copy(update={"read_at": now}), True
    text, refused = _merge(bench, bench.card, turn="m2")
    assert not refused, text
    assert bench.acts("merge")[0][1]["head"] == now


def test_a_reading_made_before_the_last_push_is_none(floor):
    """The commit is the one it read, and something was pushed, or may have been, since."""
    card = _ready(floor)
    floor.unread = True
    text, refused = _merge(floor, card)
    assert refused and "no independent review has read" in text
    assert not floor.acts("merge") and floor.acts("review")


@pytest.mark.parametrize("gate,says", [
    ({"working": True}, "being worked on right now"),
    ({"can_review": False}, "cannot have it read again: ask_person")])
def test_a_reading_is_not_asked_for_where_none_can_be_made(floor, gate, says):
    card = _ready(floor)
    floor.change = floor.change.model_copy(update={"read_at": "b" * 40})
    floor.jobs[0]["action"].update(gate)
    text, refused = _merge(floor, card)
    assert refused and says in text and not floor.acts("review") and not floor.acts("merge")


def test_a_reading_the_job_did_not_take_leaves_it_to_a_person(floor):
    card = _ready(floor)
    floor.unread = True
    floor.refuses["review"] = "the job cannot hear it"
    text, refused = _merge(floor, card)
    assert refused and "the job cannot hear it" in text and "ask_person" in text


@pytest.mark.parametrize("choice", ["merge", " Merge "])
def test_a_stops_option_that_merges_is_not_the_tech_leads_to_pick(floor, choice):
    """A pull request that keeps falling behind asks a person, who may force it in as it stands."""
    card = floor.a_card()
    floor.parked(card)
    text, refused = floor.call("carry_on", number=card, why="it is green", choice=choice)
    assert refused and "a person's to pick" in text and not floor.acts("resume")
    text, refused = floor.call("carry_on", floor.desk("t2"), number=card, why="x", choice="wait")
    assert not refused and floor.acts("resume")[0][1]["choice"] == "wait", text


# ── the engine's side of it ─────────────────────────────────────────────────────────────────────

class Job:
    """A job's handle: what it was sent, and after how many looks it lets the hand push."""

    def __init__(self, *, status=WorkflowExecutionStatus.RUNNING, lets_after: int | None = 0):
        self.status, self.lets_after, self.sent, self.asked = status, lets_after, [], 0

    async def describe(self):
        if isinstance(self.status, Exception):
            raise self.status
        return type("D", (), {"status": self.status})()

    async def signal(self, what, *one, args=()):
        self.sent.append((what.__name__, *one, *args))

    async def query(self, what, *args):
        assert what is JobWorkflow.the_hand_may_push and args == (HEAD,)
        self.asked += 1
        return self.lets_after is not None and self.asked > self.lets_after


@pytest.fixture
def told(monkeypatch):
    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(view.asyncio, "sleep", no_wait)

    def tell(job: Job):
        monkeypatch.setattr(view, "job_handle", lambda c, p, i: job)
        return asyncio.run(view.a_hand_on_the_change(None, "acme", "7", was=HEAD))
    return tell


def test_the_hand_waits_until_the_job_says_it_may(told):
    job = Job(lets_after=3)
    assert told(job) is True
    assert job.sent == [("a_hand_is_on_the_change", HEAD)] and job.asked == 4


@pytest.mark.parametrize("status", [
    WorkflowExecutionStatus.COMPLETED, RPCError("no such job", RPCStatusCode.NOT_FOUND, b"")])
def test_with_no_job_running_there_is_nobody_to_tell(told, status):
    job = Job(status=status)
    assert told(job) is False and job.sent == []


def test_an_engine_that_does_not_answer_is_not_a_card_no_job_holds(told):
    with pytest.raises(RPCError):
        told(Job(status=RPCError("down", RPCStatusCode.UNAVAILABLE, b"")))


def test_a_job_that_never_says_it_is_told_the_hand_gave_up(told):
    job = Job(lets_after=None)
    with pytest.raises(view.GateDeaf):
        told(job)
    assert job.sent[-1] == ("the_hand_is_off", HEAD, False)


def test_the_job_is_told_when_it_is_over(monkeypatch):
    job = Job()
    monkeypatch.setattr(view, "job_handle", lambda c, p, i: job)
    asyncio.run(view.the_hand_is_off(None, "acme", "7", was=HEAD, tried=True))
    assert job.sent == [("the_hand_is_off", HEAD, True)]


def test_the_job_asks_the_same_policy_the_tool_did(monkeypatch):
    from beeverforge.runtime.temporal import activities, worker
    from beeverforge.runtime.temporal.io import MergeAskedInput
    from beeverforge.techlead import sight

    monkeypatch.setattr(activities, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda name: SimpleNamespace(
                            name=name, forge=SimpleNamespace(repo="acme/app"), tracker=None)))
    read_of = []
    monkeypatch.setattr(sight, "_manifest_of",
                        lambda project: read_of.append(project.name) or Manifest(merge_policy="auto"))

    def asked(**more):
        return asyncio.run(activities.what_holds_the_merge(MergeAskedInput(
            project="acme", result=RunResult(**{**CLEAR, "test_census_before": 3,
                                                "test_census_after": 3}), **more)))

    assert asked() is None and read_of == ["acme"]
    assert asked(after_a_pass=True).kind == "tests-uncounted"
    assert activities.what_holds_the_merge in worker.WORKER_ACTIVITIES


@pytest.mark.whole_tree
def test_every_door_that_starts_a_job_says_whether_the_tech_lead_is_a_session():
    """Read off the package: a door that leaves it out starts jobs that read nothing they find."""
    doors = []
    for path in sorted((Path(view.__file__).parents[2]).rglob("*.py")):
        for node in ast.walk(parsed(path)):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "JobParams":
                said = {k.arg: ast.unparse(k.value) for k in node.keywords}
                doors.append((path.name, said.get("lead_is_a_session", "")))
    assert len(doors) >= 4 and all(v.startswith("is_a_session(") for _, v in doors), doors


def test_the_tools_ask_the_job_of_their_own_card(floor, monkeypatch):
    asked = []

    async def connect():
        return "the engine"

    def answers(name, answer):
        async def ask(client, project, card, **said):
            asked.append((name, client, project, card, said))
            return answer
        return ask

    monkeypatch.setattr(view, "connect", connect)
    monkeypatch.setattr(view, "the_change_as_read", answers("read", None))
    monkeypatch.setattr(view, "a_hand_on_the_change", answers("on", True))
    monkeypatch.setattr(view, "the_hand_is_off", answers("off", None))
    desk = floor.desk()
    assert ASK(desk, "7") == {} and ON(desk, "7", HEAD) is True
    OFF(desk, "7", HEAD, False)
    here = ("the engine", desk.project.name, "7")
    assert asked == [("read", *here, {}), ("on", *here, {"was": HEAD}),
                     ("off", *here, {"was": HEAD, "tried": False})]


def test_what_a_job_that_ended_knew_is_not_read_as_what_one_knows(monkeypatch):
    class Ended(Job):
        async def query(self, what, *args):
            return {"read_at": HEAD}

    for status, known in ((WorkflowExecutionStatus.COMPLETED, None),
                          (WorkflowExecutionStatus.RUNNING, {"read_at": HEAD})):
        monkeypatch.setattr(view, "job_handle", lambda c, p, i, s=status: Ended(status=s))
        assert asyncio.run(view.the_change_as_read(None, "acme", "7")) == known
