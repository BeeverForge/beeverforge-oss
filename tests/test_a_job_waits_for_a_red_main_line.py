"""The job of a card held by a red main line: it waits, pays nobody, and goes on by itself.

SEEN, on a package with a published advisory: the card was read rightly as held by the main line,
and waited at a person's merge. Once the line was mended the person pressed Merge, and the watch
then read the build the forge had run before, red still, and paid a pass for it, which changed
nothing. So here the old red stands on the forge in every test, and whoever reads it pays.

The real `JobWorkflow` on the engine's own clock; what the box and the forge answer is played. What
the box does is `test_a_card_held_by_a_red_main_line_goes_on_by_itself.py`.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.client import WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh  # noqa: F401
from test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once import (  # noqa: F401
    _ours,
    env,
)

from beeverforge.adapters.forge.base import Reran, RerunRefused
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.contracts.run import FAILS_ALONE, GOES_ON, IN_CONFLICT, MainLine
from beeverforge.orchestrator import base_red_hold
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import (
    THE_BASE_MOVED,
    AdjustInput,
    AfterMainInput,
    MainLook,
    MainLookInput,
    MergeCheckInput,
    WhoActsInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

WAITS = MainLine(tests=["tests/test_a.py::test_a"], since="2026-12-19T21:25:00+00:00",
                 commit="red", base="main")
GREEN = CiDecision(verdict="success")

_LOOKED: list[MainLookInput] = []
_RAN: list[AfterMainInput] = []
_AGAIN: list[str] = []
_CARD: list[str] = []
#: where the main line stands and whether the card's work is worth running there
_LINE = [MainLook(commit="red")]
#: what each run on it comes to, the last one for every one after; and what the forge says of its
#: checks, each once
_COMES_TO: list[object] = []
_REFUSALS: list[str] = []


@activity.defn(name="look_at_the_main_line")
async def mock_look(inp: MainLookInput) -> MainLook:
    _LOOKED.append(inp)
    now = _LINE[0]
    return now.model_copy(update={"go": now.go and now.commit != inp.waits.commit})


@activity.defn(name="go_on_after_main")
async def mock_go_on(inp: AfterMainInput) -> RunResult:
    _RAN.append(inp)
    came = _COMES_TO.pop(0) if len(_COMES_TO) > 1 else _COMES_TO[0]
    if isinstance(came, Exception):
        raise came
    came = dict(came)
    return RunResult(**{
        "ticket_id": inp.issue, "state": JobState.PR_OPEN, "code_changed": False,
        "validations": head._gates(("test", True)),
        "waits_for_main": WAITS.model_copy(update={"commit": _LINE[0].commit,
                                                   "then": came.pop("then")})}
        | came)


@activity.defn(name="run_its_checks_on_todays_main")
async def mock_again(inp: MergeCheckInput) -> str:
    _AGAIN.append(inp.pr_url)
    if _REFUSALS:
        return _REFUSALS.pop(0)
    gate._CI[0] = head.QUIET            # the old red is gone: the new run is out
    return ""


@activity.defn(name="say_who_acts")
async def mock_who_acts(inp: WhoActsInput) -> bool:
    _CARD.append(inp.said)
    return True


MOCKS = [*after.MOCKS, mock_look, mock_go_on, mock_again, mock_who_acts]


@pytest.fixture(autouse=True)
def _held(_fresh, _ours):  # noqa: F811
    for kept in (_LOOKED, _RAN, _AGAIN, _CARD, _COMES_TO, _REFUSALS):
        kept.clear()
    _LINE[0] = MainLook(commit="red")
    _COMES_TO.append({"then": GOES_ON, "auto_merge": True})
    gate._CI[0], gate._MSTATE[0] = gate.RED, "blocked"      # the build from before stands there
    after._LANDS[0] = False         # the forge takes a merge it is asked for and lands none yet
    after._FIRST.update(waits_for_main=WAITS, base_red=list(WAITS.tests),
                        validations=head._gates(("test", False)))


async def _waits(h, more: str = "goes on by itself") -> dict:
    async def look():
        g = await after._gate(h)
        return g if g.get("waits_for_main") and more in (g.get("note") or "") else None
    return await gate._until("the card waiting for the main line", look)


def _mended() -> None:
    _LINE[0] = MainLook(commit="green", go=True)


async def _lands(env, h) -> RunResult:  # noqa: F811
    """The new review is in and the merge is a person's (the commit that was read cannot be taken: the factory arms
    nothing after a wait): they merge, the new build passes, the forge lands it, the job ends."""
    await after._the_clock_runs(env, lambda: head._READS)
    await answer_merge_gate(h, "merge", "", "ana")
    await after._the_clock_runs(env, lambda: gate._CI[0] is head.QUIET)
    after._LANDS[0] = True
    gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
    return await head._merged(h)


async def test_it_waits_at_no_cost_and_lands_by_itself_once_the_line_is_green(
        env: WorkflowEnvironment):  # noqa: F811 — an engine of this test's own
    async with after._worker(env, MOCKS):
        h = await gate._start(env.client)
        said = await _waits(h)
        assert "nobody has to do anything" in said["note"] and "`tests/test_a.py::test_a`" in (
            said["note"]) and "19 December 2026 at 21:25 UTC" in said["note"]
        assert said["auto"] is True, "nobody is asked to merge it"
        for _ in range(20):
            await after._skips(env, timedelta(seconds=61))
        assert (await h.query(JobWorkflow.place))["place"] == "waiting", "the lane is the next's"
        assert gate._READS[0] == 0, "the build from before was read"
        assert head._REPAIRS == [] and _RAN == [] and len(_LOOKED) > 5
        assert after._TOLD == [] and [n for n in after._NOTICES if n.kind == "needs_action"] == []

        _mended()
        done = await _lands(env, h)
        history = await h.fetch_history()
    assert done.state is JobState.MERGED and after._HEALS == [] and len(after._ASKED) >= 1
    assert len(_RAN) == 1 and _AGAIN == [after.PR] and head._REPAIRS == []
    assert len(after._TOLD) == 1, "told once that the merge is theirs, after the new review"
    decided = _RAN[0].decided
    assert decided["waits_for_main"]["commit"] == "red" and decided["review"]["score"] == 86
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_a_merge_somebody_orders_meanwhile_stands_and_the_old_red_is_not_read(
        env):  # noqa: F811
    after._LANDS[0] = False             # the forge takes it, and lands it once its build passes
    _COMES_TO[:] = [{"then": GOES_ON, "auto_merge": False}]
    async with after._worker(env, MOCKS):
        h = await gate._start(env.client)
        await _waits(h)
        # The card is visible before the first look at main resets auto_merge. Order the
        # merge during the wait, after that reset, as the scenario requires.
        await after._the_clock_runs(env, lambda: _LOOKED)
        await answer_merge_gate(h, "merge", "", "ana")
        await after._the_clock_runs(env, lambda: after._ASKED)
        await _waits(h)
        for _ in range(6):
            await after._skips(env, timedelta(seconds=61))
        assert head._REPAIRS == [] and gate._READS[0] == 0
        _mended()
        assert (await _lands(env, h)).state is JobState.MERGED
    assert head._REPAIRS == [] and len(_RAN) == 1 and len(after._TOLD) == 1
    assert _RAN[0].decided["auto_merge"] is True, "the card is told that it lands"


# ── the same order, given on each side of the first look at the main line ──────────────────────────
# The gate is shown before the watch first looks at the main line, so a person can answer in between.
# The watch's first read of the pull request is held until the test says, which sets the order.

BEFORE, AFTER = "before the first look at main", "after the first look at main"


def _holding_the_watch() -> tuple[asyncio.Event, list]:
    released = asyncio.Event()

    @activity.defn(name="check_pr_status")
    async def held(inp: MergeCheckInput) -> str:
        await released.wait()
        return await gate.mock_open(inp)

    mocks = [*(m for m in MOCKS if getattr(
        m, "__temporal_activity_definition").name != "check_pr_status"), held]
    return released, mocks


async def _orders_the_merge(env, h, released: asyncio.Event, when: str) -> None:  # noqa: F811
    await _waits(h)
    assert _LOOKED == []
    if when == AFTER:
        released.set()
        await after._the_clock_runs(env, lambda: _LOOKED)
    await answer_merge_gate(h, "merge", "", "ana")
    released.set()
    await after._the_clock_runs(env, lambda: after._ASKED)


@pytest.mark.parametrize("when", [BEFORE, AFTER])
async def test_the_box_is_told_that_an_ordered_merge_lands(env, when):  # noqa: F811
    _COMES_TO[:] = [{"then": GOES_ON, "auto_merge": False}]
    released, mocks = _holding_the_watch()
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await _orders_the_merge(env, h, released, when)
        _mended()
        await after._the_clock_runs(env, lambda: _RAN)
        await h.terminate("done")
    assert _RAN[0].decided["auto_merge"] is True


@pytest.mark.parametrize("when", [BEFORE, AFTER])
async def test_whoever_ordered_the_merge_is_not_told_after_a_day_that_it_is_theirs(
        env, when):  # noqa: F811
    _COMES_TO[:] = [{"then": ""}]
    released, mocks = _holding_the_watch()
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await _orders_the_merge(env, h, released, when)
        gate._CI[0] = GREEN             # only the box is red
        await after._skips(env, timedelta(hours=25))

        async def over():
            g = await after._gate(h)
            return g if g and not g.get("waits_for_main") else None
        said = await gate._until("the wait given up", over)
        await after._skips(env, timedelta(minutes=5))
        assert said["auto"] is True
        assert [n for n in after._NOTICES if n.kind == "needs_action"] == [] and after._TOLD == []
        await h.terminate("done")


@pytest.mark.parametrize("when", [BEFORE, AFTER])
async def test_whoever_ordered_the_merge_hears_that_a_pass_after_the_wait_took_it_back(
        env, when):  # noqa: F811
    _COMES_TO[:] = [{"then": FAILS_ALONE, "validations": head._gates(("test", False))}]
    after._ADJUST_SAYS.update(code_changed=True)
    released, mocks = _holding_the_watch()
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await _orders_the_merge(env, h, released, when)
        _mended()
        await after._the_clock_runs(env, lambda: after._the_tellings())
        assert [t.taken_back for t in after._the_tellings()] == [["order"]]
        await h.terminate("done")


#: A job whose person ordered the merge before the first look, recorded on the code from BEFORE such an
#: order stood (its main-line looks hours apart, to keep it short): its gate became a person's at that
#: look, and a day on they were told that the merge was theirs. It carries no marker of the order.
EARLY_ORDER_RECORDED = (Path(__file__).parent / "fixtures"
                        / "an_early_order_recorded_before_it_stood"
                        / "told_after_a_day_that_the_merge_is_theirs.json")


async def test_a_job_that_met_an_early_order_before_the_order_stood_replays_as_it_ran():
    history = WorkflowHistory.from_json(EARLY_ORDER_RECORDED.stem, EARLY_ORDER_RECORDED.read_text())
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_an_order_a_pass_took_back_stays_taken_back_when_the_card_then_waits(
        env):  # noqa: F811
    """The order was given to the head that the pass replaced: the wait that begins after it does
    not bring it back."""
    after._FIRST.clear()
    after._LANDS[0] = False
    gate._CI[0] = head.QUIET
    after._REPAIRS_SAY[:] = [{"waits_for_main": WAITS, "base_red": list(WAITS.tests),
                              "code_changed": True, "ci": gate.RED}]
    async with after._worker(env, MOCKS):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "merge", "", "ana")
        await after._the_clock_runs(env, lambda: after._ASKED)
        gate._CI[0] = gate.RED
        await after._the_clock_runs(env, lambda: head._REPAIRS)
        await _waits(h)
        assert [t.taken_back for t in after._the_tellings()] == [["order"]]
        _mended()
        await after._the_clock_runs(env, lambda: _RAN)
        await h.terminate("done")
    assert _RAN[0].decided["auto_merge"] is False, "the order came back"


async def test_a_merge_the_policy_leaves_to_a_person_is_theirs_from_then_on(env):  # noqa: F811
    _COMES_TO[:] = [{"then": GOES_ON, "auto_merge": False}]
    after._READING[0] = "holds"     # what the new review reads of the head leaves it to a person
    async with after._worker(env, MOCKS):
        h = await gate._start(env.client)
        await _waits(h)
        assert after._TOLD == []
        _mended()
        await after._the_clock_runs(env, lambda: after._TOLD)
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"

        async def theirs():
            g = await after._gate(h)
            return g.get("auto") is False and not g.get("waits_for_main")
        await after._skips(env, timedelta(minutes=5))
        await gate._until("a person's merge", theirs)
        assert len(after._TOLD) == 1 and after._nothing_merged_by_itself()
        await h.terminate("done")


async def test_a_line_that_is_red_still_is_run_once_there_and_again_after_an_hour(
        env):  # noqa: F811
    _COMES_TO[:] = [{"then": ""}]
    _LINE[0] = MainLook(commit="half", go=True)
    async with after._worker(env, MOCKS):
        h = await gate._start(env.client)
        await after._the_clock_runs(env, lambda: _RAN)
        for _ in range(25):
            await after._skips(env, timedelta(seconds=61))
        assert len(_RAN) == 1 and _LOOKED[-1].waits.commit == "half"
        await after._skips(env, timedelta(minutes=70))
        await after._the_clock_runs(env, lambda: len(_RAN) > 1)
        assert [r.attempt for r in _RAN] == [1, 2], "an advisory is withdrawn without a commit"
        assert _AGAIN == [] and head._REPAIRS == []
        await h.terminate("done")


async def test_what_another_card_found_red_there_is_not_run_again(env):  # noqa: F811
    _LINE[0] = MainLook(commit="half")          # it moved, and it is known to be red
    async with after._worker(env, MOCKS):
        h = await gate._start(env.client)
        await after._the_clock_runs(env, lambda: len(_LOOKED) > 2)
        assert _LOOKED[-1].waits.commit == "half" and _RAN == []
        await h.terminate("done")


async def test_the_old_red_is_not_read_while_the_forge_refuses_to_run_it_again(env):  # noqa: F811
    _REFUSALS[:] = ["HTTP 403"] * 5
    async with after._worker(env, MOCKS):
        h = await gate._start(env.client)
        _mended()
        done = await _lands(env, h)
    assert done.state is JobState.MERGED and len(_AGAIN) == 6 and head._REPAIRS == []
    assert _CARD == ["build.expired.card"], "told once, to whoever can run it by hand"
    # the one about the build nobody can run again, and the one that the merge is a person's now
    assert len([n for n in after._NOTICES if n.kind == "needs_action"]) == 2


async def test_a_run_that_breaks_is_tried_again_and_the_operators_hear_it_once(env):  # noqa: F811
    """It says nothing of the card, so nobody pays for it, and nobody is asked to merge it."""
    _COMES_TO[:] = [RuntimeError("the box did not start")]
    async with after._worker(env, MOCKS):
        h = await gate._start(env.client)
        _mended()
        await after._the_clock_runs(env, lambda: len({r.attempt for r in _RAN}) > 4)
        notice = [n.text for n in after._NOTICES if n.kind == "needs_action"]
        assert len(notice) == 1 and "broke 3 times in a row" in notice[0]
        assert "the box did not start" in notice[0]
        assert after._TOLD == [] and head._REPAIRS == [] and gate._READS[0] == 0
        _COMES_TO[:] = [{"then": GOES_ON, "auto_merge": True}]
        assert (await _lands(env, h)).state is JobState.MERGED


@pytest.mark.parametrize("pushed", [True, False])
async def test_lines_that_both_changed_get_the_pass_a_conflict_gets(env, pushed):  # noqa: F811
    """One that pushed is read and decided on as any; one that did not leaves the question to a
    person, and the old red is not read for either."""
    _COMES_TO[:] = [{"then": IN_CONFLICT}]
    after._ADJUST_SAYS.update(code_changed=pushed)

    @activity.defn(name="adjust_pr")
    async def settles(inp: AdjustInput) -> RunResult:
        if pushed:
            gate._CI[0] = head.QUIET    # a new head, and nothing said of it yet
        return await after.mock_adjust(inp)

    mocks = [*(m for m in MOCKS if getattr(
        m, "__temporal_activity_definition").name != "adjust_pr"), settles]
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        _mended()
        await after._the_clock_runs(env, lambda: head._ADJUSTS)
        for _ in range(8):
            await after._skips(env, timedelta(seconds=61))
        assert head._ADJUSTS[0].source == THE_BASE_MOVED and len(head._ADJUSTS) == 1
        assert head._REPAIRS == [] and (pushed or gate._READS[0] == 0)
        await h.terminate("done")


async def test_what_is_the_cards_own_is_mended_with_the_line_brought_in(env):  # noqa: F811
    """Once. What is left after it is read from the build that pass started, as of any card."""
    _COMES_TO[:] = [{"then": FAILS_ALONE, "validations": head._gates(("test", False))}]
    async with after._worker(env, MOCKS):
        h = await gate._start(env.client)
        _mended()
        await after._the_clock_runs(env, lambda: head._ADJUSTS)
        asked = head._ADJUSTS[0]
        assert asked.source == THE_BASE_MOVED and "`tests/test_a.py::test_a`" in asked.instruction
        await after._the_clock_runs(env, lambda: gate._READS[0])
        assert _AGAIN == [] and len(head._ADJUSTS) == 1
        await h.terminate("done")


async def test_what_is_its_own_and_no_pass_is_left_for_is_repaired_from_the_new_build(
        env):  # noqa: F811
    _COMES_TO[:] = [{"then": FAILS_ALONE, "validations": head._gates(("test", False))}]
    async with after._worker(env, MOCKS):
        h = await after._start_with(env, adjust_passes=0)
        _mended()
        await after._the_clock_runs(env, lambda: _AGAIN)
        assert head._REPAIRS == [] and head._ADJUSTS == []
        gate._CI[0] = gate.RED          # the new run
        await after._the_clock_runs(env, lambda: head._REPAIRS)
        await h.terminate("done")


async def test_a_build_a_repair_found_red_for_the_line_makes_the_card_wait(env):  # noqa: F811
    """The line turned red after the card was read: two such builds, and neither is an attempt."""
    after._FIRST.clear()
    head._AUTO[0] = True
    wait = {"waits_for_main": WAITS, "base_red": list(WAITS.tests), "code_changed": False,
            "ci": gate.RED}
    after._REPAIRS_SAY[:] = [dict(wait), dict(wait), dict(wait), {"code_changed": False}]
    _COMES_TO[:] = [{"then": FAILS_ALONE}, {"then": FAILS_ALONE}, {"then": GOES_ON}]

    async with after._worker(env, MOCKS):
        h = await after._start_with(env, adjust_passes=0)
        for n in range(1, 4):
            await _waits(h)
            assert len(head._REPAIRS) == n and head._REPAIRS[-1].attempt == 1
            _LINE[0] = MainLook(commit=f"green{n}", go=True)
            await after._the_clock_runs(env, lambda n=n: len(_AGAIN) == n)
            _LINE[0] = MainLook(commit="red")       # …and it turns red again
            if n < 3:
                gate._CI[0] = gate.RED
                await after._the_clock_runs(env, lambda n=n: len(head._REPAIRS) > n)
        assert (await _lands(env, h)).state is JobState.MERGED, "the merge that was decided stands"


async def test_a_build_of_the_line_as_it_was_is_run_again_and_no_repair_is_paid(env):  # noqa: F811
    """A card from before this rule, whose merge a person ordered once the line was mended. Twice
    in a job: a line that moves all day keeps no real failure from its repair."""
    after._FIRST.clear()
    after._LANDS[0] = False
    old = {"code_changed": False, "ci": gate.RED, "waits_for_main": MainLine(
        base="main", commit="green", then=GOES_ON)}
    after._REPAIRS_SAY[:] = [dict(old), dict(old), {"code_changed": False}]
    gate._CI[0] = head.QUIET

    async with after._worker(env, MOCKS):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        gate._CI[0] = gate.RED
        await answer_merge_gate(h, "merge", "", "ana")
        for n in (1, 2):
            await after._the_clock_runs(env, lambda n=n: len(_AGAIN) == n)
            assert [(r.attempt, r.may_be_old) for r in head._REPAIRS] == [(1, True)] * n
            gate._CI[0] = gate.RED
        await after._the_clock_runs(env, lambda: len(head._REPAIRS) == 3)
        assert (head._REPAIRS[2].attempt, head._REPAIRS[2].may_be_old) == (1, False)
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        assert (await head._merged(h)).state is JobState.MERGED, "the order stands"


@pytest.mark.parametrize("forge", ["it passes there", "it is red there", "it cannot be read"])
async def test_a_line_red_in_the_box_alone_is_not_waited_for_for_ever(env, forge):  # noqa: F811
    """A test that fails only where the factory runs it may never turn green by itself."""
    mocks, _COMES_TO[:] = MOCKS, [{"then": ""}]
    if "cannot" in forge:
        @activity.defn(name="read_ci_checks")
        async def unread(inp: MergeCheckInput) -> CiDecision:
            raise RuntimeError("the forge did not answer")
        mocks = [*(m for m in MOCKS if getattr(
            m, "__temporal_activity_definition").name != "read_ci_checks"), unread]
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await _waits(h)
        if "passes" in forge:
            gate._CI[0] = GREEN
        await after._skips(env, timedelta(hours=23))
        assert after._TOLD == []
        await after._skips(env, timedelta(hours=2))
        if "passes" in forge:
            await after._the_clock_runs(env, lambda: after._TOLD)
            notice = [n.text for n in after._NOTICES if n.kind == "needs_action"]
            assert len(notice) == 1 and "its merge is yours" in notice[0]
            assert (await after._gate(h))["auto"] is False
        else:
            # TOLD ONCE, WHATEVER THE FORGE SAYS (the last review of the merge); a red check of its
            # own ends the wait for the watch to correct, one that cannot be read keeps it
            told = [n.text for n in after._NOTICES if n.kind == "needs_action"]
            assert after._TOLD == [] and len(told) == 1 and "more than a day" in told[0]
            if "red" in forge:
                assert not (await after._gate(h)).get("waits_for_main")
            else:
                assert (await _waits(h))["auto"] is True
        await h.terminate("done")


# ── the worker's three questions ────────────────────────────────────────────────────────────────

@pytest.fixture
def _line_at(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path))
    monkeypatch.setattr(acts, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda name: SimpleNamespace(name=name)))
    monkeypatch.setattr(acts, "_ref_repo", lambda project, issue: ("o/app", issue))
    monkeypatch.setattr("beeverforge.credentials.forge_token_for", lambda p: "")
    monkeypatch.setattr("beeverforge.credentials.deployment_forge_token", lambda p: "")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda p, repo, token="": f"https://forge/{repo}")

    def at(tip):
        monkeypatch.setattr("beeverforge.preview.demand.ls_remote",
                            lambda url, branch: tip if branch == "main" else "other")
    return at


def _look() -> MainLook:
    return asyncio.run(acts.look_at_the_main_line(
        MainLookInput(project="p", issue="7", waits=WAITS)))


def test_the_card_is_run_where_the_line_moved_and_nobody_found_it_red(_line_at):
    for tip, go in (("red", False), (None, False), ("new", True)):
        _line_at(tip)
        assert _look() == MainLook(commit=tip or "", go=go)
    base_red_hold.raise_hold("p", base="new", seen=[("g", "another")], card="#1")
    assert _look().go, "another test's red says nothing of this card's"
    base_red_hold.raise_hold("p", base="new", seen=[("g", WAITS.tests[0])], card="#1")
    assert _look() == MainLook(commit="new", go=False)
    _line_at("newer")
    assert _look().go


class _Azure:
    """A forge that builds a pull request on today's base by itself."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def rerun_failed(self, *, pr):
        self.asked.append("failed")
        said = self.answers.pop(0)
        if isinstance(said, Exception):
            raise said
        return said

    def run_expired_again(self, *, pr):
        self.asked.append("expired")

    def update_branch(self, *, pr):
        raise AssertionError("the branch was moved where it need not be")


class _GitHub:
    def __init__(self, updated, *answers):
        self.updated, self.answers, self.asked = updated, list(answers), []

    def update_branch(self, *, pr):
        self.asked.append("update")
        return self.updated

    def rerun_failed(self, *, pr):
        self.asked.append("failed")
        return self.answers.pop(0)


class _NoChecks:
    def update_branch(self, *, pr):
        return False


@pytest.mark.parametrize(("forge", "asked", "said"), [
    (_Azure(Reran(["a", "b"], left=["c"]), Reran(["c"])), ["failed", "failed", "expired"], ""),
    (_Azure(Reran([], left=["c"])), ["failed", "expired"], ""),
    (_Azure(RerunRefused("HTTP 403")), ["failed"], "HTTP 403"),
    (_GitHub(True), ["update"], ""), (_GitHub(False, Reran(["a"])), ["update", "failed"], ""),
    (_NoChecks(), None, "")])
def test_the_forges_checks_are_run_on_todays_line(forge, asked, said):
    assert acts._its_checks_run_again(forge, "https://forge/pr/1") == said
    assert getattr(forge, "asked", None) == asked


def test_a_forge_that_breaks_is_one_that_did_not_run_them():
    def breaks(**_):
        raise RuntimeError("the forge did not answer")

    forge = _GitHub(True)
    forge.update_branch = breaks
    assert acts._its_checks_run_again(forge, "https://forge/pr/1") == "the forge did not answer"


def test_a_pass_that_found_the_line_red_has_its_checks_left_for_later():
    """They are run again once the line is green, and not on the red one."""
    waits = RunResult(ticket_id="7", state=JobState.PR_OPEN, code_changed=False,
                      waits_for_main=WAITS)

    forge, inp = _Azure(Reran(["a"])), SimpleNamespace(pr_url="https://forge/pr/1")
    back = acts._rerun_after_a_pass_that_changed_nothing(lambda: forge, inp, waits, human=False)
    assert back is waits and forge.asked == [], "its checks were run on the red line again"


def test_a_remote_box_runs_the_card_on_the_line_and_no_agent(monkeypatch, tmp_path):
    """The same question on a box of its own: what it is launched with is what it dispatches on."""
    from beeverforge.runtime import boxed_job

    asked, launched = [], {}

    class _Runner:
        def after_main(self, issue, pr_url, decided):
            asked.append((issue, pr_url, decided, self.a_watch_follows))
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN, waits_for_main=WAITS)

    def launch(project, kind, box, **kw):
        launched.update(kw)
        for name, value in kw["extra_env"].items():
            monkeypatch.setenv(name, value)
        return boxed_job.run_after_main(SimpleNamespace(issue="7"), workdir=tmp_path, token=None)

    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(
        get=lambda name: SimpleNamespace(name=name)))
    monkeypatch.setattr(acts, "_ref_repo", lambda project, issue: ("o/app", issue))
    monkeypatch.setattr(acts, "installed_box_traits", lambda kind: SimpleNamespace(remote=True))
    monkeypatch.setattr(acts, "_remote_launch", launch)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda project, issue: tmp_path / "e")
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *a, **k: None)
    monkeypatch.setattr(boxed_job, "_register", lambda cfg, workdir, token: SimpleNamespace())
    monkeypatch.setattr(boxed_job, "_of_the_change", lambda cfg: {})
    monkeypatch.setattr("beeverforge.factory.build_runner", lambda *a, **k: _Runner())
    decided = {"ticket_id": "7", "waits_for_main": WAITS.model_dump()}

    back = acts._run_after_main(AfterMainInput(
        project="p", issue="7", pr_url="https://forge/pr/1", decided=decided), "run-1")

    assert asked == [("7", "https://forge/pr/1", decided, True)] and back.waits_for_main == WAITS
    assert launched["extra_env"]["BEEVERFORGE_AFTER_MAIN"] == "1" and launched["run_id"] == "run-1"
    assert not {"BEEVERFORGE_CI_REPAIR", "BEEVERFORGE_ADJUST"} & set(launched["extra_env"])


def test_the_box_is_dispatched_on_it_before_any_pass_that_writes():
    import ast
    import inspect

    from beeverforge.runtime import boxed_job

    tree = ast.parse(inspect.getsource(boxed_job.main))
    at = {n.value: n.lineno for n in ast.walk(tree) if isinstance(n, ast.Constant)
          and n.value in ("BEEVERFORGE_AFTER_MAIN", "BEEVERFORGE_CI_REPAIR")}
    assert at["BEEVERFORGE_AFTER_MAIN"] < at["BEEVERFORGE_CI_REPAIR"]


# ── what everybody else is shown of it ──────────────────────────────────────────────────────────

def test_no_surface_says_that_it_merges_itself_or_that_somebody_is_needed():
    """A card that waits for the main line is not waiting on its own checks, and not on a person."""
    from beeverforge.techlead.comments import held_reply
    from tests.test_the_floor_is_a_platform_capability import floor, world

    note = "nobody has to do anything: the product's main line is red since yesterday"
    action = {"kind": "merge_wait", "auto": True, "waits_for_main": True, "note": note,
              "pr_url": "https://forge/pr/1"}
    job = {"project": "acme", "issue": "7", "status": "running", "state": "merging",
           "wedged": False, "action": action}

    got = floor.state(world(jobs=[job], inbox=None), "acme")
    assert got.word == "Waiting on a clock" and "main line, which is red" in got.line
    assert held_reply("7", {"state": "merging", "action": action}) == (
        f"#7 (https://forge/pr/1): {note}.")
