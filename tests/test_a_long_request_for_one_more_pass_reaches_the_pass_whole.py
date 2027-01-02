"""A request typed at the merge gate for one more pass may be as long as what a pass takes from the
review comments, and arrives whole at every door.

SEEN IN USE. Somebody wrote what should change in 3,010 characters (the commit, the run, five named
checks and the tests wanted) and was refused: the limit was 2,000.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from temporalio import activity

from beeverforge.contracts import JobState, RunResult
from beeverforge.runtime.temporal.io import AdjustedInput, AdjustInput
from tests import test_the_requester_asks_for_another_pass as bed
from tests.a_product_session import git_bed, session  # noqa: F401
from tests.test_an_act_that_spends_is_done_on_an_order_or_on_a_yes_to_what_was_shown import _cards
from tests.test_the_requester_asks_for_another_pass import (  # noqa: F401
    ASKER,
    PR,
    _act,
    _Job,
    _nothing_staged,
    _sealed,
    _waiting_card,
    board,
    deployment,
    engine,
    env,
    tracker,
)


def _request(chars: int) -> str:
    """A request of exactly `chars` characters, lines and a last word of its own."""
    lines = "".join(f"- check {n}: the export keeps row {n}, and a test says so\n"
                    for n in range(chars // 40 + 1))
    return lines[: chars - 4].rstrip().ljust(chars - 4, ".") + " END"


LONG, LONGEST, TOO_LONG = _request(3010), _request(12_000), _request(12_001)


@pytest.fixture
def floor(monkeypatch, engine):
    """The floor's rows reach the same jobs the product side does."""
    from beeverforge.runtime.temporal import view as tv

    async def _connect():
        return engine

    monkeypatch.setattr(tv, "connect", _connect)
    return engine


# ── every door takes it, and the pass is handed all of it ───────────────────────────────────────

@pytest.mark.parametrize("request_of", [LONG, LONGEST], ids=["3010", "12000"])
def test_the_floors_adjust_takes_a_long_request_whole(deployment, tracker, board, floor,
                                                      request_of):
    ref = _waiting_card(tracker, board)
    job = floor.holds(ref, _Job())

    out = _act("adjust", who="op-1", product=False, admin=True, project="acme", issue=ref,
               instruction=request_of)

    assert out.ok, out.message
    [(answer, instruction, _by, _seal)] = job.signals
    assert (answer, instruction) == ("adjust", request_of)


def test_the_command_line_takes_a_long_request_whole(deployment, tracker, board, floor):
    from typer.testing import CliRunner

    from beeverforge.cli import app

    ref = _waiting_card(tracker, board)
    job = floor.holds(ref, _Job())

    ran = CliRunner().invoke(app, ["act", "adjust", "-p", "acme", "-i", ref,
                                   "--param", f"instruction={LONG}"])

    assert ran.exit_code == 0, ran.output
    [(_, instruction, _by, _seal)] = job.signals
    assert instruction == LONG


def test_the_cards_own_control_takes_a_long_request_whole(deployment, tracker, board, engine):
    ref = _waiting_card(tracker, board)
    job = engine.holds(ref, _Job())

    out = _act("product_adjust", who=ASKER, project="acme", number=ref, instruction=LONGEST)

    assert out.ok, out.message
    assert _sealed(job, ref, by=ASKER) == (LONGEST, "")


def test_the_conversation_sends_a_3010_character_request_on_whole(session, monkeypatch):
    from beeverforge.product import adjust

    [card] = _cards(session, "Rates: read the published table")
    _waits_for_their_merge(session, card)
    sent: list[str] = []
    monkeypatch.setattr(adjust, "pass_gate_of",
                        lambda *_a, **_k: adjust.Gate(card=card, pr_url=PR, passes=2, left=2))
    monkeypatch.setattr(adjust, "send_back",
                        lambda *_a, instruction, **_k: sent.append(instruction) or "")
    session.wrote(LONG)

    text, refused = session.call(session.desk(), "send_card_on", number=card, instruction=LONG)

    assert not refused, text
    if not sent:     # shown to them first: their yes sends it
        session.yes(session.desk())
    assert sent == [LONG], text


def _waits_for_their_merge(session, card: str) -> None:
    _in_column(session, card, "In review")


def _in_column(session, card: str, column: str) -> None:
    from beeverforge.adapters.board import build_board
    from beeverforge.product.board import forget_board

    assert build_board(session.project).set_column(issue=card, issue_url="", name=column)
    forget_board()


# ── one character past it is refused, with both numbers, before anything is sent ────────────────

@pytest.mark.parametrize("act, who", [
    ("adjust", {"who": "op-1", "product": False, "admin": True}),
    ("product_adjust", {"who": ASKER})], ids=["floor", "card"])
def test_a_longer_request_is_refused_with_both_sizes_and_nothing_is_sent(
        deployment, tracker, board, floor, act, who):
    ref = _waiting_card(tracker, board)
    job = floor.holds(ref, _Job())
    named = {"issue": ref} if act == "adjust" else {"number": ref}

    out = _act(act, **who, project="acme", instruction=TOO_LONG, **named)

    assert not out.ok and "12001" in out.message and "12000" in out.message, out.message
    assert job.signals == []


# ── a stopped card no pass can hear: the next attempt reads it from the card ────────────────────

def test_a_stopped_cards_next_attempt_reads_the_whole_instruction(session, monkeypatch):
    """The park does not hear `adjust`, so the words are written on the card and the job is
    resumed. What the attempt is handed is the card and what was said on it since its last run."""
    from beeverforge.adapters.agent.base import AgentContext, CardComment, ticket_brief
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.product import parked
    from beeverforge.runtime import endings
    from tests.a_product_session import ADMIN

    [card] = _cards(session, "Rates: read the published table")
    _in_column(session, card, "In progress")
    monkeypatch.setattr(parked, "_jobs", lambda: [{
        "project": "acme", "issue": card, "status": parked.LIVE, "state": "on_hold",
        "action": {"kind": "impediment", "state": "on_hold"}}])
    resumed: list[str] = []
    monkeypatch.setattr(parked, "resume", lambda _project, ref, **_k: resumed.append(ref) or "")
    tracker = build_tracker(session.project)
    before = tracker.get_ticket(card).raw

    refused = _act("product_resume_parked", who=ADMIN, project="acme", number=card,
                   instruction=TOO_LONG)

    assert not refused.ok and "12001" in refused.message and "12000" in refused.message
    assert tracker.get_ticket(card).raw == before and resumed == []

    out = _act("product_resume_parked", who=ADMIN, project="acme", number=card,
               instruction=LONGEST)

    assert out.ok, out.message
    assert resumed == [card]
    said = [CardComment.of(one) for one in
            endings.instruction_for(session.project, card, tracker=tracker)]
    brief = ticket_brief(AgentContext(ticket=tracker.get_ticket(card), said_since=said))
    assert LONGEST in brief


def test_a_stopped_cards_view_says_how_long_the_instruction_may_be(session, monkeypatch):
    """The page's box for what the next attempt should do takes what the door takes: the stopped
    card's view carries the number, as the view of one more pass does."""
    from beeverforge.product import parked
    from tests.a_product_session import ADMIN

    [card] = _cards(session, "Rates: read the published table")
    _in_column(session, card, "In progress")
    monkeypatch.setattr(parked, "_jobs", lambda: [{
        "project": "acme", "issue": card, "status": parked.LIVE, "state": "on_hold",
        "action": {"kind": "impediment", "state": "on_hold"}}])

    view = _act("product_board", who=ADMIN, project="acme", card=card).data["card"]["parked"]

    assert view["offered"] and view["limit"] == 12_000


# ── the page is given the number, and the card quotes the person whole ──────────────────────────

def test_the_card_view_says_how_long_the_request_may_be(deployment, tracker, board, engine):
    ref = _waiting_card(tracker, board)
    engine.holds(ref, _Job())

    view = _act("product_board", who=ASKER, project="acme", card=ref).data["card"]["adjust"]

    assert view["offered"] and view["limit"] == 12_000


def _the_note_after_a_pass(deployment, tracker, ref: str, *, by: str,
                           request: str = LONGEST) -> str:
    from beeverforge.runtime.temporal import activities as acts

    asyncio.run(acts.card_adjusted(AdjustedInput(project="acme", issue=ref, pr_url=PR,
                                                 pass_number=1, by=by, instruction=request)))
    return "\n".join(c.body for c in tracker.comments(f"#{ref}"))


def test_the_card_quotes_the_whole_request_of_a_person(deployment, tracker, board):
    ref = _waiting_card(tracker, board)

    assert LONGEST.splitlines() == [
        line.removeprefix("> ")
        for line in _the_note_after_a_pass(deployment, tracker, ref, by=ASKER).split("\n\n", 1)[1]
        .splitlines()]


def test_a_request_of_several_lines_is_on_the_card_as_a_quotation(deployment, tracker, board):
    ref = _waiting_card(tracker, board)
    head = "Please change these:\n\n# the export\n- keep every row\n"
    request = head + _request(3010 - len(head))
    assert len(request) == 3010

    note = _the_note_after_a_pass(deployment, tracker, ref, by=ASKER, request=request)

    quoted = note.split("\n\n", 1)[1].splitlines()
    assert all(line == ">" or line.startswith("> ") for line in quoted), quoted[:6]
    assert [line[2:] for line in quoted] == request.splitlines()


def test_the_card_keeps_the_factorys_own_instruction_short(deployment, tracker, board):
    from beeverforge.runtime.temporal.workflow import THE_TECH_LEAD

    ref = _waiting_card(tracker, board)
    words = "settle criterion 2 " * 40

    said = _the_note_after_a_pass(deployment, tracker, ref, by=THE_TECH_LEAD, request=words)

    assert words[:280].strip() in said and words[:300] not in said


# ── the job and the pass ────────────────────────────────────────────────────────────────────────

_PASSED: list[str] = []
_TOLD: list[str] = []


@activity.defn(name="adjust_pr")
async def _adjust_pr(inp: AdjustInput) -> RunResult:
    _PASSED.append(inp.instruction)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=True)


@activity.defn(name="card_adjusted")
async def _card_adjusted(inp: AdjustedInput) -> str:
    _TOLD.append(inp.instruction)
    return "told"


@pytest.mark.owns_its_engine
async def test_the_job_hands_the_pass_and_the_card_the_whole_request(env):
    from gate_answers import SEAL_CHECK, answer_merge_gate
    from temporalio.worker import Worker

    from beeverforge.runtime.temporal.io import JobParams
    from beeverforge.runtime.temporal.workflow import JobWorkflow

    _PASSED.clear(), _TOLD.clear()
    mocks = [m for m in bed._JOB_MOCKS if m is not bed._adjust_pr]
    async with Worker(env.client, task_queue=bed.TQ, workflows=[JobWorkflow],
                      activities=[*mocks, _adjust_pr, _card_adjusted, SEAL_CHECK]):
        h = await env.client.start_workflow(
            "JobWorkflow", JobParams(project="acme", issue="7", merge_deadline_days=3650),
            id=f"wf-{uuid.uuid4()}", task_queue=bed.TQ, result_type=RunResult)

        async def at_the_gate(after: int) -> None:
            for _ in range(400):
                gate = await h.query(JobWorkflow.awaiting_merge)
                if gate and bed._READS[0] > after and not gate.get("working") \
                        and "adjusts_left" in gate:
                    return
                await asyncio.sleep(0.05)
            raise AssertionError("the job never reached its gate")

        await at_the_gate(0)
        read = bed._READS[0]
        await answer_merge_gate(h, "adjust", LONGEST, "ana")
        await at_the_gate(read)
        await answer_merge_gate(h, "discard", "", "ana")
        await h.result()

    assert _PASSED == [LONGEST] and _TOLD == [LONGEST]


def _what_a_harness_shows(monkeypatch, forge) -> str:
    """The longest request, through the pass's own door, as codex, kimi and opencode show it."""
    from beeverforge.adapters.agent.base import failures_shown
    from beeverforge.runtime.temporal import activities as acts
    from tests.test_a_pass_is_given_the_open_review_threads import PR as THEIRS

    given: list[str] = []
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: "p"))
    monkeypatch.setattr(acts, "_forge_for", lambda _p: forge)
    monkeypatch.setattr(acts, "_run_ci_repair",
                        lambda inp, run_id=None, ci_log=None, **_kw: given.append(ci_log))
    acts._run_adjust(AdjustInput(project="p", issue="12", pr_url=THEIRS, attempt=1,
                                 instruction=LONGEST))
    return failures_shown(given[0])


@pytest.mark.parametrize("threads_are", ["none", "open", "unreadable"])
def test_a_request_at_the_bound_reaches_every_harness_uncut(monkeypatch, threads_are):
    from tests.test_a_pass_is_given_the_open_review_threads import ForgeWithThreads, Thread

    forge = ForgeWithThreads(*(Thread(f"T{n}", [("ana", "x" * 60)])
                               for n in range(30 if threads_are == "open" else 0)))
    if threads_are == "unreadable":
        forge.broken.add("list")

    assert _what_a_harness_shows(monkeypatch, forge) == LONGEST


def test_a_shorter_request_keeps_the_threads_that_fit_beside_it(monkeypatch):
    from beeverforge.adapters.agent.base import failures_shown
    from beeverforge.review import threads
    from tests.test_a_pass_is_given_the_open_review_threads import PR as THEIRS
    from tests.test_a_pass_is_given_the_open_review_threads import ForgeWithThreads, Thread

    forge = ForgeWithThreads(*(Thread(f"T{n}", [("ana", "x" * 60)]) for n in range(30)))
    for size in range(9000, 12_001, 7):
        request = _request(size)
        # measured against the prompt's room, and marked so that no harness cuts it again
        roomy = threads.beside(request, lambda: forge, THEIRS, whole=threads.MAX_CHARS)
        assert roomy.words.startswith(request) and roomy.left_out == 0
        assert failures_shown(threads.as_handed(roomy.words, human=True)) == roomy.words
        # where the rest of the prompt could not be measured, within what every harness shows
        handed = threads.beside(request, lambda: forge, THEIRS, whole=threads.MAX_CHARS,
                                around=lambda: None)
        assert handed.words.startswith(request) and failures_shown(handed.words) == handed.words
        if size < 11_000:
            assert handed.carried and "Thread T0" in handed.words
