"""Where the Tech Lead is a session, a stop is its own before it is any person's (#1294).

Seen in use: a job stopped, the card said "needs you", a diagnosis was written for people and the
channel spoke, and three minutes later the session arrived with the right cause and mended it. The
people had been called for nothing, and by the second time they no longer looked.

What is held here, on the REAL `JobWorkflow` over Temporal's time-skipping server:

  1. the job that stops tells nobody, asks no diagnosis, and has the session look at once;
  2. a person is told when the session gives it up, once, with what it tried, and when an hour
     passes with no word of it; a turn that is under way, and an answer, each give it its hour;
  3. the same at a merge that does not go in by itself, unless what holds it is the project's own
     rule for its people;
  4. on every other project the job does what it always did, command by command.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.contracts.run import MergeHold
from beeverforge.contracts.tech_lead import ITSELF
from beeverforge.roles.wakes import NO_ANSWER, stops
from beeverforge.runtime.temporal.io import (
    CoordinatorSayInput,
    HoldSyncInput,
    JobParams,
    ReadyForYouInput,
    RunJobInput,
    WhoActsInput,
)
from beeverforge.runtime.temporal.vocabulary import (
    GIVES_UP,
    LEAD_ASKED,
    LEAD_GAVE_UP,
    LEAD_HAS_IT,
    LEAD_THEIRS,
    LEAD_UNHEARD,
    LOOKED,
    LOOKING,
    SILENT,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

TQ = "test-the-tech-lead-hears-first"
owns = pytest.mark.owns_its_engine
PR = "https://f/pr/1"


class World:
    def __init__(self) -> None:
        self.ends = None
        #: every telling, in the order it was made: what it was and what it said
        self.told: list[tuple[str, object]] = []
        self.at: dict[str, object] = {}

    def saw(self, what: str, said: object) -> None:
        self.told.append((what, said))
        self.at.setdefault(what, activity.info().scheduled_time)

    def kinds(self) -> list[str]:
        return [what for what, _said in self.told]


W = World()


@activity.defn(name="run_job")
async def runs(inp: RunJobInput) -> RunResult:
    return W.ends(inp) if callable(W.ends) else W.ends


@activity.defn(name="wake_tech_lead")
async def wakes(project: str) -> str:
    W.saw("woken", project)
    return ""


@activity.defn(name="say_who_acts")
async def who_acts(inp: WhoActsInput) -> bool:
    W.saw("card", inp)
    return True


@activity.defn(name="mark_needs_action")
async def marks(inp: HoldSyncInput) -> str:
    W.saw("needs you", inp)
    return "ana"


@activity.defn(name="diagnose_impediment")
async def diagnoses(inp: HoldSyncInput) -> bool:
    W.saw("diagnosis", inp)
    return True


@activity.defn(name="notify_coordinator_say")
async def says(inp: CoordinatorSayInput) -> None:
    if inp.kind == "needs_action":
        W.saw("channel", inp.text)


@activity.defn(name="tell_the_requester")
async def tells(inp: ReadyForYouInput) -> bool:
    W.saw("requester", inp)
    return True


@activity.defn(name="settle_ticket")
async def settles(inp: HoldSyncInput) -> str:
    return inp.state


@activity.defn(name="verify_gate_seal")
async def seals(inp) -> str:
    return ""


@activity.defn(name="check_pr_status")
async def status(inp) -> str:
    return "open"


@activity.defn(name="read_ci_checks")
async def checks(inp) -> CiDecision:
    return CiDecision(verdict="success", action=WAIT)


@activity.defn(name="pr_mergeable_state")
async def mergeable(inp) -> str:
    return "blocked"


MOCKS = [runs, wakes, who_acts, marks, diagnoses, says, tells, settles, seals, status, checks,
         mergeable]
PEOPLE = {"needs you", "diagnosis", "channel", "requester"}


def _stop(**more) -> RunResult:
    """A stop nothing is tried for first: a rule of the organisation refused the push."""
    return RunResult(**{"ticket_id": "12", "state": JobState.ON_HOLD, "hold_cause": "policy",
                        "note": "the push was refused by a rule", **more})


def _open(kind: str = "rejected") -> RunResult:
    return RunResult(ticket_id="12", state=JobState.PR_OPEN, pr_url=PR,
                     review=ReviewResult(decision="rejected", score=40, summary="it is wrong"),
                     held_by=MergeHold(kind=kind))


@pytest.fixture
async def env():
    W.__init__()
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _start(env, *, session: bool = True, **params):
    return await env.client.start_workflow(
        JobWorkflow.run, JobParams(**{"project": "p", "issue": "12", "review": False,
                                      "lead_is_a_session": session, "deadline_skips": not session,
                                      **params}),
        id=f"beeverforge-p-{uuid.uuid4().hex[:8]}", task_queue=TQ)


def _worker(env):
    return Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS)


async def _parked(h, env) -> dict:
    for _ in range(40):
        if (stop := await h.query("awaiting_action")) is not None:
            return stop
        await env.sleep(timedelta(seconds=5))
    raise AssertionError("it never stopped")


async def _at_its_merge(h, env, who: str) -> dict:
    for _ in range(40):
        stop = await h.query("awaiting_merge") or {}
        if stop.get("lead") == who and (who != LEAD_HAS_IT or stop.get("acting")):
            return stop
        await env.sleep(timedelta(seconds=30))
    raise AssertionError(f"never {who}: {stop}")


# ── 1. nobody is told, and the session looks at once ────────────────────────────────────────────

@owns
async def test_a_stop_is_told_to_the_session_at_once_and_to_no_person(env):
    W.ends = _stop()
    async with _worker(env):
        h = await _start(env)
        stop = await _parked(h, env)
        await env.sleep(timedelta(minutes=20))

        assert "woken" in W.kinds() and not PEOPLE & set(W.kinds()), W.kinds()
        [(_what, card)] = [t for t in W.told if t[0] == "card"]
        assert card.said == "lead.has-it" and "refused by a rule" in card.why
        assert stop["lead"] == LEAD_HAS_IT and stop["lead_since"] == stop["parked_at"]
        assert (stop["acting"]["who"], stop["acting"]["doing"]) == ("tech_lead", "looking")
        [wake], _ = stops([{"issue": "12", "status": "running", "state": "on_hold",
                            "title": "x", "action": stop}], [], now=await env.get_current_time(),
                          seen={})
        assert wake.key == f"stop:12:{stop['parked_at']}" and "No person was told" in wake.text
        await h.terminate()


@owns
async def test_what_the_session_does_about_it_goes_on_and_nobody_ever_hears(env):
    W.ends = lambda inp: _stop() if not inp.attempt else RunResult(
        ticket_id="12", state=JobState.DONE)
    async with _worker(env):
        h = await _start(env)
        await _parked(h, env)
        await h.signal("act_on_impediment", args=["resume", ""])
        result = await h.result()
    assert result.state == JobState.DONE and not PEOPLE & set(W.kinds()), W.kinds()


@owns
async def test_it_stops_again_and_is_the_sessions_again(env):
    W.ends = _stop()
    async with _worker(env):
        h = await _start(env)
        first = await _parked(h, env)
        await h.signal("act_on_impediment", args=["resume", ""])
        for _ in range(40):
            await env.sleep(timedelta(seconds=5))
            again = await h.query("awaiting_action")
            if again and again["parked_at"] != first["parked_at"]:
                break
        assert again["lead"] == LEAD_HAS_IT and W.kinds().count("woken") == 2
        assert not PEOPLE & set(W.kinds()), W.kinds()
        await h.terminate()


# ── 2. when a person is told, once ──────────────────────────────────────────────────────────────

@owns
async def test_a_stop_it_gives_up_is_told_to_a_person_once_with_what_it_tried(env):
    W.ends = _stop()
    async with _worker(env):
        h = await _start(env)
        stop = await _parked(h, env)
        await h.signal("the_lead_says", args=[
            GIVES_UP, stop["lead_since"], "The rule is the organisation's: I ran it twice."])
        await env.sleep(timedelta(minutes=5))
        after = await h.query("awaiting_action")

        assert [k for k in W.kinds() if k in PEOPLE] == ["needs you", "channel"], W.kinds()
        told = dict(W.told)
        assert "I ran it twice" in told["needs you"].note and "I ran it twice" in told["channel"]
        assert after["lead"] == LEAD_GAVE_UP and "I ran it twice" in after["lead_tried"]
        found, _ = stops([{"issue": "12", "status": "running", "state": "on_hold", "title": "x",
                           "attention": True, "action": after}], [],
                         now=await env.get_current_time(), seen={})
        assert found == [], "what it gave up is not told to it again"
        await env.sleep(timedelta(hours=5))
        assert W.kinds().count("needs you") == 1 and W.kinds().count("channel") == 1
        await h.signal("act_on_impediment", args=["skip", ""])
        await h.result()


@owns
async def test_a_session_that_says_nothing_for_an_hour_costs_a_person_no_more_than_that(env):
    W.ends = _stop()
    async with _worker(env):
        h = await _start(env)
        stop = await _parked(h, env)
        await env.sleep(NO_ANSWER + timedelta(minutes=2))
        after = await h.query("awaiting_action")

        assert [k for k in W.kinds() if k in PEOPLE] == ["needs you", "diagnosis", "channel"]
        waited = W.at["needs you"] - W.at["woken"]
        assert NO_ANSWER - timedelta(minutes=1) < waited < NO_ANSWER + timedelta(minutes=2), waited
        assert "did not answer within an hour" in dict(W.told)["needs you"].note
        assert after["lead"] == LEAD_UNHEARD and after["parked_at"] != stop["parked_at"]
        [wake], _ = stops([{"issue": "12", "status": "running", "state": "on_hold", "title": "x",
                            "attention": True, "action": after}], [],
                          now=await env.get_current_time(), seen={})
        assert wake.card == "12", "a session that comes back may still mend it"
        await h.terminate()


@owns
async def test_a_turn_under_way_and_an_answer_each_give_it_another_hour(env):
    W.ends = _stop()
    async with _worker(env):
        h = await _start(env)
        since = (await _parked(h, env))["lead_since"]
        await env.sleep(timedelta(minutes=50))
        await h.signal("the_lead_says", args=[LOOKING, since, ""])
        await env.sleep(timedelta(minutes=40))
        assert not PEOPLE & set(W.kinds()), "it is working on it"
        await h.signal("the_lead_says", args=[LOOKED, since, ""])
        await env.sleep(timedelta(minutes=50))
        assert not PEOPLE & set(W.kinds()), "it answered less than an hour ago"
        stop = await h.query("awaiting_action")
        assert stop["acting"]["tries"] == 1
        await env.sleep(timedelta(minutes=15))
        assert "needs you" in W.kinds()
        await h.terminate()


@owns
async def test_a_turn_that_ended_with_no_answer_gives_no_time_and_another_stops_word_none(env):
    W.ends = _stop()
    async with _worker(env):
        h = await _start(env)
        since = (await _parked(h, env))["lead_since"]
        await env.sleep(timedelta(minutes=50))
        await h.signal("the_lead_says", args=[LOOKING, since, ""])
        await h.signal("the_lead_says", args=[GIVES_UP, "another moment", "not about this"])
        await env.sleep(timedelta(minutes=20))
        assert not PEOPLE & set(W.kinds())
        await h.signal("the_lead_says", args=[SILENT, since, ""])
        await env.sleep(timedelta(minutes=2))
        assert "needs you" in W.kinds() and "not about this" not in dict(W.told)["needs you"].note
        await h.terminate()


@owns
async def test_a_person_who_answers_before_it_is_heard(env):
    W.ends = _stop()
    async with _worker(env):
        h = await _start(env)
        await _parked(h, env)
        await h.signal("act_on_impediment", args=["skip", ""])
        result = await h.result()
    assert result.state == JobState.SKIPPED and not PEOPLE & set(W.kinds()), W.kinds()


# ── 3. at a merge that does not go in by itself ─────────────────────────────────────────────────

@owns
async def test_a_merge_the_change_holds_is_looked_at_by_the_session_first(env):
    W.ends = _open()
    async with _worker(env):
        h = await _start(env)
        stop = await _at_its_merge(h, env, LEAD_HAS_IT)
        assert "woken" in W.kinds() and not PEOPLE & set(W.kinds()), W.kinds()
        assert stop["acting"]["doing"] == "looking"
        given_up_at = await env.get_current_time()
        await h.signal("the_lead_says", args=[GIVES_UP, stop["lead_since"], "It needs a decision."])
        after = await _at_its_merge(h, env, LEAD_GAVE_UP)
        told = W.at["requester"] - given_up_at
        assert told < timedelta(seconds=20), f"told when the watch had rested: {told}"
        await env.sleep(timedelta(hours=3))

        assert [k for k in W.kinds() if k in PEOPLE] == ["channel", "requester"], W.kinds()
        assert after["lead_tried"] == "It needs a decision."
        assert dict(W.told)["requester"].ask_reviewers is True
        assert [s.said for k, s in W.told if k == "card"] == [
            "lead.has-the-merge", "lead.leaves-the-merge"]
        assert W.kinds().count("woken") == 1, "one look for one head"
        await h.terminate()


@owns
async def test_a_merge_it_says_nothing_of_is_a_persons_after_an_hour(env):
    W.ends = _open()
    async with _worker(env):
        h = await _start(env)
        await _at_its_merge(h, env, LEAD_HAS_IT)
        await env.sleep(NO_ANSWER + timedelta(minutes=5))
        stop = await h.query("awaiting_merge")
        assert stop["lead"] == LEAD_UNHEARD and W.kinds().count("requester") == 1
        waited = W.at["requester"] - W.at["woken"]
        assert waited < NO_ANSWER + timedelta(minutes=4), waited
        await h.terminate()


@owns
async def test_whom_it_asked_at_the_merge_is_not_told_a_second_time(env):
    W.ends = _open()
    async with _worker(env):
        h = await _start(env)
        stop = await _at_its_merge(h, env, LEAD_HAS_IT)
        await h.signal("ask_at_the_gate", "Is the old report still used? I would drop it.")
        asked = await _at_its_merge(h, env, LEAD_ASKED)
        await env.sleep(timedelta(hours=6))
        assert "old report" in asked["asked"] and not PEOPLE & set(W.kinds()), W.kinds()
        await h.signal("the_lead_says", args=[GIVES_UP, stop["lead_since"], "They said no."])
        await _at_its_merge(h, env, LEAD_GAVE_UP)
        assert W.kinds().count("requester") == 1, "after the answer it was left to them"
        await h.terminate()


@owns
@pytest.mark.parametrize("kind", ["policy", "by-hand", "look", "risk", "protected"])
async def test_a_merge_that_is_the_peoples_by_the_projects_rule_is_told_to_them_at_once(env, kind):
    W.ends = _open(kind)
    async with _worker(env):
        h = await _start(env)
        stop = await _at_its_merge(h, env, LEAD_THEIRS)
        assert "requester" in W.kinds() and "woken" not in W.kinds(), W.kinds()
        found, _ = stops([{"issue": "12", "status": "running", "state": "awaiting_your_merge",
                           "title": "x", "attention": True,
                           "action": {"kind": "merge_wait", **stop}}], [],
                         now=await env.get_current_time(), seen={})
        assert found == [], "nothing is the session's to do there"
        await h.terminate()


@owns
@pytest.mark.parametrize("by, who", [("ana", LEAD_THEIRS), (ITSELF, LEAD_HAS_IT)])
async def test_a_merge_a_person_answered_at_is_theirs_and_its_own_answer_leaves_it_its_own(
        env, by, who):
    W.ends = _open()
    async with _worker(env):
        h = await _start(env)
        await _at_its_merge(h, env, LEAD_HAS_IT)
        await h.signal("human_merge_gate", args=["review", "", by, f"seal-{by}"])
        await env.sleep(timedelta(minutes=20))
        assert (await h.query("awaiting_merge"))["lead"] == who
        await h.terminate()


# ── a job begun before this ─────────────────────────────────────────────────────────────────────

@owns
@pytest.mark.parametrize("ends, at", [(_stop, "awaiting_action"), (_open, "awaiting_merge")])
async def test_a_job_that_stopped_before_this_replays_and_keeps_the_road_it_began_on(
        env, monkeypatch, ends, at):
    from temporalio import workflow as tw
    from temporalio.worker import Replayer

    from beeverforge.runtime.temporal import workflow as wf

    W.ends = ends()
    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False
                  if name == wf._THE_LEAD_HEARS_FIRST else real(name))
        async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS,
                          max_cached_workflows=0):
            h = await _start(env)
            await env.sleep(timedelta(minutes=30))
        before = await h.fetch_history()
    assert "woken" not in W.kinds() and PEOPLE & set(W.kinds()), "it was recorded the old way"
    replayer = Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter)
    await replayer.replay_workflow(before)
    told = len(W.told)
    async with _worker(env):            # a worker of this version takes it up
        await env.sleep(timedelta(hours=3))
        stop = await h.query(at)
        assert "lead" not in stop and "woken" not in W.kinds() and len(W.told) == told
        await replayer.replay_workflow(await h.fetch_history())
        await h.terminate()


# ── 4. every other project ──────────────────────────────────────────────────────────────────────

@owns
async def test_a_project_whose_tech_lead_is_no_session_tells_its_people_at_once(env):
    W.ends = _stop()
    async with _worker(env):
        h = await _start(env, session=False)
        for _ in range(40):
            await env.sleep(timedelta(seconds=5))
            if "channel" in W.kinds():
                break
        stop = await h.query("awaiting_action")
        assert [k for k in W.kinds()] == ["needs you", "diagnosis", "channel"], W.kinds()
        assert "lead" not in stop and "acting" not in stop
        history = await h.fetch_history()
        markers = [e.marker_recorded_event_attributes.details["patch-data"].payloads[0].data
                   for e in history.events if e.HasField("marker_recorded_event_attributes")
                   and "patch-data" in e.marker_recorded_event_attributes.details]
        assert not any(b"the-tech-lead-hears-first" in m for m in markers), markers
        await h.terminate()


@owns
async def test_a_merge_of_any_other_project_is_told_to_its_requester_at_once(env):
    W.ends = _open()
    async with _worker(env):
        h = await _start(env, session=False)
        await env.sleep(timedelta(minutes=5))
        stop = await h.query("awaiting_merge")
        assert W.kinds() == ["requester"] and "lead" not in stop, (W.kinds(), stop)
        assert dict(W.told)["requester"].ask_reviewers is False
        await h.terminate()
