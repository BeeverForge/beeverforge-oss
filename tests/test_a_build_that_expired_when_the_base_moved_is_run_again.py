"""A merge that waits on a required build is not left waiting for a build nobody runs.

WHAT HAPPENED. A person pressed Merge, another change landed on the base three seconds later while
this one's build was starting, and that build ended green for the OLD base. The forge read its
result as expired, had already run it again by itself once, and started no other. The card said
"waiting for CI / the merge" with nothing running, and nobody was told.

THE RULE PINNED HERE (`JobWorkflow._an_expired_build_is_run_again`):

  * the forge's row says which result expired, read from the evaluations the watch already reads,
    and only for a build of which no other run has started;
  * the job asks for it again at the SECOND look that reads the same, for every merge that is
    landing, the factory's or a person's, and while a person decides, so that they read a true
    result; there it arms and merges nothing, and the watch keeps the gate's own pace;
  * while a person decides, on the first base that moved and on no other: when it moves again the
    gate says that the order asks for that build, and the order does;
  * at most three times for one head on one base and six for one head, then a person is told, once,
    what they can do; another order asks afresh, and what was read before it is no first look;
  * the gate says what the card waits for, in the project's language;
  * a card whose build stands is asked nothing more (the calls themselves are pinned by
    `test_a_card_no_pass_touched_asks_the_forge_and_the_box_what_it_always_did`).
"""
# ruff: noqa: F811 — fixtures, imported by name

from __future__ import annotations

import asyncio
import re
from datetime import timedelta

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh  # noqa: F401
from test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once import (  # noqa: F401
    _ours,
)

from beeverforge.adapters.azure_devops import AzureDevOpsError
from beeverforge.contracts import JobState, checks
from beeverforge.contracts.checks import CiDecision, decide
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import MergeCheckInput, WhoActsInput
from beeverforge.runtime.temporal.workflow import (
    _A_PERSONS_GATE_ASKS_ONCE,
    _A_PERSONS_GATE_ASKS_TOO,
    _AN_ORDER_FORGETS_THE_READING,
    JobWorkflow,
)
from beeverforge.techlead.voice import NARRATION
from tests.test_only_a_blocking_build_failure_is_broken_code import (
    BUILD,
    PR,
    PR_OPEN,
    STATUS,
    WORK_ITEMS,
    _record,
)
from tests.test_the_ado_forge import forge as ado_forge

#: the watch's tests start their own engine, in this process, and throw it away
pytestmark = pytest.mark.owns_its_engine


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()

HEAD, MERGE = "47a547d7" + "0" * 32, "0cf520bd" + "0" * 32


# ── what the forge's row says ───────────────────────────────────────────────────────────────────

def _expired(status="queued", *, policy=BUILD, blocking=True, config_id=3, **context):
    """The evaluation as it was read on the card that waited for ever."""
    record = _record(policy, status, blocking=blocking, build_id=90, name="ci",
                     config_id=config_id)
    record["context"] |= {"lastMergeSourceCommitId": HEAD, "lastMergeCommitId": MERGE,
                          "buildIsNotCurrent": True, "isExpired": True, "wasAutoRequeued": True,
                          **context}
    return record


def _ado(*evaluations, raises=None):
    ids = [f"policy/evaluations/{e['evaluationId']}" for e in evaluations]
    return ado_forge({"GET git/pullrequests/7": PR_OPEN,
                      "GET policy/evaluations": {"value": list(evaluations)},
                      **{f"PATCH {i}": {"status": "queued"} for i in ids}},
                     {f"PATCH {i}": raises for i in ids} if raises else None)


NOT_EXPIRED = {
    "a build about to start": _expired(isExpired=False),
    "its new run, started": _expired("running"),
    "a build that passed": _expired("approved"),
    "an optional build": _expired(blocking=False),
    "a status somebody posts": _expired(policy=STATUS),
    "a rule only a person settles": _expired(policy=WORK_ITEMS),
}


def test_the_watch_reads_which_result_expired_with_no_call_of_its_own():
    f = _ado(_expired())
    made = decide(checks.read(f, PR))
    assert made.expired == f"{HEAD}..{MERGE}" and made.verdict == "pending"
    assert [(m, p) for m, p, _b, _q in f.fake.calls] == [("GET", "git/pullrequests/7"),
                                                         ("GET", "policy/evaluations")]


@pytest.mark.parametrize("which", NOT_EXPIRED)
def test_nothing_else_reads_as_expired_and_nothing_else_is_run_again(which):
    f = _ado(NOT_EXPIRED[which])
    assert decide(checks.read(f, PR)).expired == ""
    f.run_expired_again(pr=PR)
    assert f.fake.paths("PATCH") == []


def test_only_the_build_that_expired_is_run_again():
    gone, stands = _expired(config_id=4), _expired(config_id=5, isExpired=False)
    f = _ado(stands, gone)
    f.run_expired_again(pr=PR)
    assert f.fake.paths("PATCH") == [f"policy/evaluations/{gone['evaluationId']}"]


@pytest.mark.parametrize("said", [None, True, 1, ["x"]])
def test_a_row_that_does_not_name_a_result_has_none_that_expired(said):
    assert checks.from_row({"name": "build", "expired": said}).expired == ""


@pytest.mark.parametrize("refusal", [None, "PATCH policy/evaluations/1 → 403 Forbidden: scope"])
def test_the_job_hears_the_forges_answer_and_never_an_exception(monkeypatch, refusal):
    f = _ado(_expired(), raises=AzureDevOpsError(refusal) if refusal else None)
    monkeypatch.setattr(acts, "_forge_for", lambda project: f)
    monkeypatch.setattr(acts, "ProjectRegistry",
                        lambda: type("R", (), {"get": lambda s, n: n})())
    assert asyncio.run(acts.run_the_expired_build_again(
        MergeCheckInput(project="p", pr_url=PR))) == (refusal or "")


# ── the watch ───────────────────────────────────────────────────────────────────────────────────

def _moved(n: int = 1, head_: str = "a" * 40) -> CiDecision:
    """What a look reads once the base has moved for the n-th time under this head."""
    return CiDecision(verdict="pending", expired=f"{head_}..merge{n}")


_ASKS: list[MergeCheckInput] = []
#: what each request is answered (then "taken"), and whether a build starts when it is
_ANSWERS: list[str] = []
_STARTS = [True]
_CARD: list[WhoActsInput] = []


@activity.defn(name="run_the_expired_build_again")
async def mock_run_again(inp: MergeCheckInput) -> str:
    _ASKS.append(inp)
    said = _ANSWERS.pop(0) if _ANSWERS else ""
    if not said and _STARTS[0]:
        gate._CI[0] = head.QUIET
    return said


@activity.defn(name="say_who_acts")
async def mock_who_acts(inp: WhoActsInput) -> bool:
    _CARD.append(inp)
    return True


MOCKS = [*after.MOCKS, mock_run_again, mock_who_acts]


@pytest.fixture(autouse=True)
def _a_merge_is_landing(_fresh, _ours):
    for kept in (_ASKS, _ANSWERS, _CARD):
        kept.clear()
    _STARTS[0] = True
    gate._CI[0], gate._MSTATE[0], head._AUTO[0] = _moved(), "blocked", True


def _worker(env):
    return after._worker(env, MOCKS)


async def _note(h) -> str:
    return (await after._gate(h)).get("note") or ""


async def _looks(env, minutes: int) -> None:
    for _ in range(minutes):
        await after._skips(env, timedelta(seconds=61))


def _words(key: str, language: str, **kw) -> str:
    return NARRATION[key][language].format(**kw)


def _notices() -> list[str]:
    return [n.text for n in after._NOTICES if n.kind == "needs_action"]


LANGUAGES = pytest.mark.parametrize("language", ["en", "pt-BR"])


@LANGUAGES
async def test_it_is_asked_for_at_the_second_look_and_the_merge_goes_in_when_it_passes(
        env, language):
    async with _worker(env):
        h = await after._start_with(env, language=language)

        async def first():
            return _words("build.expired", language) in await _note(h)
        await gate._until("the gate saying that the build expired", first)
        assert _ASKS == [], "a build the forge may be about to start was asked for"

        await after._the_clock_runs(env, lambda: _ASKS)
        await _looks(env, 5)
        assert len(_ASKS) == 1, "a build already running was asked for again"
        # it says what it waits for, and since when, for as long as that build runs
        before, _, after_ = NARRATION["build.expired.asked"][language].partition("{at}")
        assert re.search(re.escape(before) + r"\d\d:\d\d" + re.escape(after_), await _note(h))
        assert _CARD == [] and _notices() == []

        gate._CI[0], gate._MSTATE[0] = CiDecision(verdict="success"), "clean"
        done = await head._merged(h)
    assert done.state is JobState.MERGED


@LANGUAGES
async def test_a_person_reads_a_true_result_before_they_decide(env, language):
    """Their gate stood beside a build that would never be green, until they pressed Merge."""
    head._AUTO[0] = False
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await head._at_the_gate(h)
        theirs = "waiting for your review and merge"
        assert await _note(h) == f"{theirs} — {_words('build.expired', language)}"
        assert _ASKS == [], "a build the forge may be about to start was asked for"

        await after._the_clock_runs(env, lambda: _ASKS)
        await _looks(env, 5)
        assert len(_ASKS) == 1 and await _note(h) == theirs, "that build runs: nothing to say"

        gate._CI[0] = CiDecision(verdict="success")
        await after._it_reads_clean_for(env)
        assert after._nothing_merged_by_itself() and (await after._gate(h))["auto"] is False
        assert _CARD == [] and _notices() == []
        await answer_merge_gate(h, "merge", "", "ana")
        assert (await head._merged(h)).state is JobState.MERGED
    assert len(after._ASKED) == 1 and len(_ASKS) == 1


async def test_at_a_persons_gate_three_requests_that_settle_nothing_are_told_once(env):
    _STARTS[0], head._AUTO[0] = False, False
    async with _worker(env):
        h = await gate._start(env.client)
        await after._the_clock_runs(env, lambda: _CARD)
        await _looks(env, 8)
        assert len(_ASKS) == 3 and _words("build.expired.yours", "en") in await _note(h)
        for n in (2, 3):
            gate._CI[0] = _moved(n)
            await _looks(env, 12)
            assert len(_ASKS) == 3, "a base that moved again was asked about before the order"
        assert len(_CARD) == 1 and len(_notices()) == 1 and after._nothing_merged_by_itself()
        await h.terminate("done")


@LANGUAGES
async def test_while_a_person_decides_one_heads_build_runs_again_once_and_the_order_asks_for_it(
        env, language):
    """Every change that landed had the waiting card's build run again, and the next card stood in
    line behind it for a machine."""
    head._AUTO[0], after._LANDS[0] = False, False
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await after._the_clock_runs(env, lambda: _ASKS)
        for n in range(2, 7):
            gate._CI[0] = _moved(n)
            await _looks(env, 12)
            assert len(_ASKS) == 1, "a build nobody was about to merge on was asked for"
            assert _words("build.expired.at_the_order", language) in await _note(h)
        assert _CARD == [] and _notices() == [] and after._nothing_merged_by_itself()

        await answer_merge_gate(h, "merge", "", "ana")
        assert await _asked_after(env) < 300
        for n in (7, 8):
            gate._CI[0] = _moved(n)         # …and the order stands while it lands: each move asks
            before = len(_ASKS)
            await _looks(env, 12)
            assert len(_ASKS) > before, "the order was given, and the expired build was left"
        await h.terminate("done")


async def test_another_head_at_a_persons_gate_has_its_own_build_run_again(env):
    head._AUTO[0] = False
    async with _worker(env):
        h = await gate._start(env.client)
        await after._the_clock_runs(env, lambda: _ASKS)
        gate._CI[0] = _moved(2)
        await _looks(env, 12)
        gate._CI[0] = _moved(1, "b" * 40)
        await after._the_clock_runs(env, lambda: len(_ASKS) == 2)
        await h.terminate("done")


async def test_a_job_that_asked_for_more_at_its_gate_replays_them_and_asks_no_more(
        env, monkeypatch):
    from temporalio import workflow as tw

    head._AUTO[0], real = False, tw.patched
    first = f"{_A_PERSONS_GATE_ASKS_ONCE}-1"
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: name != first and real(name))
        async with _worker(env):
            h = await gate._start(env.client)
            for n in (1, 2):                                # the second as it was before the rule
                gate._CI[0] = _moved(n)
                await after._the_clock_runs(env, lambda n=n: len(_ASKS) == n)
            gate._CI[0] = _moved(3)
            await _looks(env, 12)
            assert len(_ASKS) == 2
            await h.terminate("done")
        history = await h.fetch_history()
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(history)
    after._patched_as(monkeypatch, True, _A_PERSONS_GATE_ASKS_ONCE)
    with pytest.raises(Exception, match="(?i)determinis|TMPRL1100"):
        await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                       ).replay_workflow(history)


async def test_a_base_that_moves_all_day_does_not_keep_a_persons_gate_quick(env):
    """A look costs the job's history, and a gate stands for days."""
    gate._CI[0], head._AUTO[0] = head.QUIET, False
    async with _worker(env):
        h = await gate._start(env.client)
        await env.sleep(timedelta(hours=2, minutes=5))      # between two of the slow looks
        before = len(after._LOOKS)
        for n in range(12):
            gate._CI[0] = _moved(n)
            await after._skips(env, timedelta(minutes=15))
        assert 10 <= len(after._LOOKS) - before <= 14
        await h.terminate("done")


async def test_what_was_asked_is_not_said_again_at_a_look_that_reads_nothing(env):
    read, head._AUTO[0] = [], False

    @activity.defn(name="read_ci_checks")
    async def mock_read(inp: MergeCheckInput) -> CiDecision:
        if not _ASKS:
            return _moved()
        read.append(1)
        if len(read) == 1:
            return head.QUIET               # it runs
        raise RuntimeError("the forge did not answer")

    mocks = [m for m in MOCKS
             if getattr(m, "__temporal_activity_definition").name != "read_ci_checks"]
    async with after._worker(env, [*mocks, mock_read]):
        h = await gate._start(env.client)
        await after._the_clock_runs(env, lambda: len(read) > 6)    # every attempt of that look
        assert "expired" not in await _note(h)
        await h.terminate("done")


async def test_a_job_already_at_its_gate_replays_its_looks_and_asks_at_the_next(env, monkeypatch):
    from temporalio import workflow as tw

    _STARTS[0], head._AUTO[0] = False, False
    real, asked = tw.patched, []

    def before_the_rule(name: str) -> bool:
        if not name.startswith(_A_PERSONS_GATE_ASKS_TOO):
            return real(name)
        asked.append(name.rpartition("-")[2])
        return asked[-1] not in "12" and real(name)

    with monkeypatch.context() as m:
        m.setattr(tw, "patched", before_the_rule)
        async with _worker(env):
            h = await gate._start(env.client)
            await head._at_the_gate(h)
            assert "expired" not in await _note(h)
            await after._the_clock_runs(env, lambda: _CARD)
            await h.terminate("done")
        history = await h.fetch_history()
    assert asked == ["1", "2", "3"], "a look under the rule records no marker of its own"
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(history)
    after._patched_as(monkeypatch, True, _A_PERSONS_GATE_ASKS_TOO)
    with pytest.raises(Exception, match="(?i)determinis|TMPRL1100"):
        await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                       ).replay_workflow(history)


async def test_a_build_the_forge_starts_by_itself_is_not_asked_for(env):
    async with _worker(env):
        h = await gate._start(env.client)

        async def first():
            return _words("build.expired", "en") in await _note(h)
        await gate._until("the gate saying that the build expired", first)
        gate._CI[0] = head.QUIET
        await _looks(env, 6)
        assert _ASKS == []
        await h.terminate("done")


async def test_the_second_look_is_two_minutes_after_the_first_however_long_it_has_waited(env):
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        await env.sleep(timedelta(hours=5, minutes=5))      # between two of the slow looks
        gate._CI[0], looks = _moved(), len(after._LOOKS)
        await after._the_clock_runs(env, lambda: len(after._LOOKS) > looks, rounds=40)
        assert _ASKS == [] and await _asked_after(env) < 200
        await h.terminate("done")


async def test_a_look_that_could_not_read_the_checks_changes_nothing(env):
    """Between two looks that read the same, one that read nothing is not "it runs again"."""
    unread = []

    @activity.defn(name="read_ci_checks")
    async def mock_read(inp: MergeCheckInput) -> CiDecision:
        unread.append(1)
        if activity.info().attempt == 1 and len(unread) == 1 or _ASKS:
            return _moved()
        if len(unread) <= 5:            # every attempt of the second look
            raise RuntimeError("the forge did not answer")
        return _moved()

    mocks = [m for m in MOCKS
             if getattr(m, "__temporal_activity_definition").name != "read_ci_checks"]
    async with after._worker(env, [*mocks, mock_read]):
        h = await gate._start(env.client)
        await after._the_clock_runs(env, lambda: _ASKS)
        assert len(unread) == 6, "the third look started the count again"
        await h.terminate("done")


@LANGUAGES
@pytest.mark.parametrize("why", ["it starts nothing", "it is refused"])
async def test_after_three_requests_that_settled_nothing_a_person_is_told_once(
        env, language, why):
    _STARTS[0] = False
    if why == "it is refused":
        _ANSWERS.extend(["403 Forbidden: scope"] * 9)
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await after._the_clock_runs(env, lambda: len(_ASKS) == 1)
        if why == "it is refused":
            said = NARRATION["build.expired.refused"][language].split("{at}")[0]

            async def refused():
                note = await _note(h)
                return said in note and "403 Forbidden: scope" in note
            await gate._until("the refusal at the gate", refused)
        await after._the_clock_runs(env, lambda: _CARD)
        await _looks(env, 10)

        assert len(_ASKS) == 3, "it was asked for for ever"
        assert [c.said for c in _CARD] == ["build.expired.card"]
        assert _notices() == [_words("build.expired.notice", language, issue="12", pr=after.PR)]
        assert _words("build.expired.yours", language) in await _note(h)

        # they run it on the forge's page: the merge that was ordered goes in
        gate._CI[0], gate._MSTATE[0] = CiDecision(verdict="success"), "clean"
        done = await head._merged(h)
    assert done.state is JobState.MERGED


async def test_a_base_that_moves_again_is_another_count_up_to_the_heads_own(env):
    async with _worker(env):
        h = await gate._start(env.client)
        for n in range(1, 7):
            gate._CI[0] = _moved(n)
            await after._the_clock_runs(env, lambda n=n: len(_ASKS) == n)
        assert _CARD == [], "a base that moved six times was taken for one that asks for nothing"
        gate._CI[0] = _moved(7)
        await after._the_clock_runs(env, lambda: _CARD)
        gate._CI[0] = _moved(8)
        await _looks(env, 8)
        assert len(_ASKS) == 6 and len(_CARD) == 1 and len(_notices()) == 1
        await h.terminate("done")


async def test_another_order_asks_afresh_and_another_head_counts_its_own(env):
    _STARTS[0], after._LANDS[0] = False, False
    async with _worker(env):
        h = await gate._start(env.client)
        await after._the_clock_runs(env, lambda: _CARD)
        await answer_merge_gate(h, "merge", "", "ana")
        await after._the_clock_runs(env, lambda: len(_CARD) == 2)
        assert len(_ASKS) == 6

        gate._CI[0] = _moved(1, "b" * 40)
        await after._the_clock_runs(env, lambda: len(_CARD) == 3)
        assert len(_ASKS) == 9
        await h.terminate("done")


async def test_the_builds_of_one_head_are_not_counted_against_the_next(env):
    """Four were asked for under the first head, whose base kept moving. The next head's is asked for
    three times, as any, before a person is told."""
    async with _worker(env):
        h = await gate._start(env.client)
        for n in range(1, 5):
            gate._CI[0] = _moved(n)
            await after._the_clock_runs(env, lambda n=n: len(_ASKS) == n)
        _STARTS[0], gate._CI[0] = False, _moved(1, "b" * 40)
        await after._the_clock_runs(env, lambda: _CARD)
        assert len(_ASKS) == 7
        await h.terminate("done")


async def test_what_was_asked_for_is_not_said_of_the_next_order(env):
    after._LANDS[0] = False
    async with _worker(env):
        h = await gate._start(env.client)
        await after._the_clock_runs(env, lambda: _ASKS)
        await answer_merge_gate(h, "merge", "", "ana")
        await _looks(env, 3)
        assert "expired" not in await _note(h)
        await h.terminate("done")


async def _asked_after(env) -> float:
    """How long on the job's clock until the build is asked for again, from now."""
    before, began = len(_ASKS), await env.get_current_time()
    for _ in range(40):
        if len(_ASKS) > before:
            return (await env.get_current_time() - began).total_seconds()
        await after._skips(env, timedelta(seconds=7))
    raise AssertionError("it was never asked for")


async def _ordered_after_one_look(env):
    """A person's card whose build reads expired, and their Merge right after that look."""
    _STARTS[0], after._LANDS[0], head._AUTO[0] = False, False, False
    h = await gate._start(env.client)
    await head._at_the_gate(h)
    await answer_merge_gate(h, "merge", "", "ana")
    return h


async def test_a_look_made_before_the_order_is_not_the_first_of_the_two(env):
    """The forge may start that build because of the order: asked for at once, it was asked for
    beside the one that was starting."""
    async with _worker(env):
        h = await _ordered_after_one_look(env)
        assert await _asked_after(env) >= 110
        await h.terminate("done")


async def test_an_order_given_before_the_rule_replays_and_the_next_one_is_under_it(
        env, monkeypatch):
    from temporalio import workflow as tw

    real, the_first = tw.patched, f"{_AN_ORDER_FORGETS_THE_READING}-0"
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: name != the_first and real(name))
        async with _worker(env):
            h = await _ordered_after_one_look(env)
            assert await _asked_after(env) < 60          # as it was before the rule
            await answer_merge_gate(h, "merge", "", "ana")
            assert await _asked_after(env) >= 110
            await h.terminate("done")
        history = await h.fetch_history()
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(history)
    after._patched_as(monkeypatch, True, _AN_ORDER_FORGETS_THE_READING)
    with pytest.raises(Exception, match="(?i)determinis|TMPRL1100"):
        await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                       ).replay_workflow(history)


async def test_the_job_replays_its_own_history(env):
    _STARTS[0] = False
    async with _worker(env):
        h = await gate._start(env.client)
        await after._the_clock_runs(env, lambda: _CARD)
        gate._CI[0], gate._MSTATE[0] = CiDecision(verdict="success"), "clean"
        await head._merged(h)
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(await h.fetch_history())


@LANGUAGES
def test_the_card_says_what_it_waits_for_and_what_a_person_can_do(monkeypatch, language):
    from types import SimpleNamespace

    said: list[str] = []
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(
        get=lambda n: SimpleNamespace(name=n, language=language)))
    monkeypatch.setattr(acts, "_tracker_for", lambda p: None)
    monkeypatch.setattr(acts, "_queued", lambda p, t: SimpleNamespace(
        comment=lambda ref, body: said.append(body)))
    assert asyncio.run(acts.say_who_acts(WhoActsInput(
        project="acme", issue="9", said="build.expired.card"))) is True
    assert said == [NARRATION["build.expired.card"][language]] and "{" not in said[0]
