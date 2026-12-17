"""The product owner role says a card's state from the same reading as the Tech Lead and the board, made
at the moment of the answer: a pull request merged by hand is merged.

WHAT HAPPENED. A person completed a pull request on the forge. The factory recorded the merge within two
minutes, and the job that had stood at the merge went on for ten more: its last steps. Through all of
it the job still answered "I wait for a merge", so the product owner role said the card held the lane
waiting for a person, that a merge done outside the factory is not picked up, and that they should ask
the Tech Lead to merge it; it raised a notice to the operators on that reading. The Tech Lead, asked in
the same minute, read the card's record and said it was merged.

THE RULES.
  1. ONE READING (`runtime/card_state.py`): a job at its merge whose pull request is merged — the card's
     record says so, or the forge does, asked now — is a merged card to every reader: the role's files,
     its prompt and its briefing, the Tech Lead's snapshot, the lane, the board.
  2. Each card the factory has taken is in the role's files with the one sentence of that reading, above
     its column, and the role is told what it may say of how the factory works: what is written there.
  3. A notice to the operators is raised on a state read again at that moment. One whose card was merged
     or closed meanwhile is not sent; one sent while the card waited for its merge is withdrawn, with one
     line, when it is merged.
"""
# ruff: noqa: F811 — the bed's fixtures are imported by name

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge import after_merge
from beeverforge.contracts import JobState
from beeverforge.product import acts, engine
from beeverforge.product import model as read_model
from beeverforge.product.role import read_answer
from beeverforge.runtime import card_state
from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (  # noqa: F401
    ADMIN,
    DEPLOY,
    PR,
    ROOM,
    _asked_for,
    _settle,
    board,
    deployment,
    told,
    tracker,
)

GATE = {"kind": "merge_wait", "pr_url": PR, "note": "a person merges this one", "auto": False}


def _at_its_merge(ref: str, **more) -> dict:
    """The row of a job that still answers that it waits for a person to merge."""
    return {"project": ROOM, "issue": ref, "status": "running", "state": "awaiting_your_merge",
            "action": dict(GATE), "attention": True, "need": "merge", "options": [], "deploy": None,
            "wedged": False, "title": "Export", "start_time": "2026-12-13T20:00:00+00:00", **more}


@pytest.fixture
def forge(monkeypatch):
    """What the forge answers for a pull request, asked now: `open` until a test says otherwise;
    None is a forge that could not be asked. Each question is counted."""
    answers = SimpleNamespace(status="open", asked=0)

    def _status(project, url):
        answers.asked += 1
        return answers.status

    monkeypatch.setattr(card_state, "pull_request_status", _status)
    def _of(project, ref):
        answers.asked += 1
        return None if answers.status is None else (answers.status, PR)

    monkeypatch.setattr(card_state, "pull_request_of", _of)
    return answers


@pytest.fixture
def card(deployment, tracker, board, told):
    return _asked_for(deployment, tracker, board)


def _merge_is_recorded(ref: str) -> None:
    assert _settle(ref, JobState.MERGED, after_merge.delivered_when_deployed(DEPLOY)) == "merged"


# ── 1. one reading ─────────────────────────────────────────────────────────────────────────────

def test_a_job_at_its_merge_whose_record_says_merged_is_a_merged_card(deployment, card, forge):
    waiting = card_state.of(deployment, card, rows=[_at_its_merge(card)])
    assert (waiting.kind, waiting.waiting_on) == (card_state.PARKED, "a merge")

    _merge_is_recorded(card)
    now = card_state.of(deployment, card, rows=[_at_its_merge(card)])

    assert now.kind == card_state.MERGED and now.started and not now.live, now


def test_a_pull_request_completed_on_the_forge_is_merged_before_the_factory_records_it(
        deployment, card, forge):
    forge.status = "merged"

    now = card_state.of(deployment, card, rows=[_at_its_merge(card)])

    assert now.kind == card_state.MERGED, now


def test_the_engine_asked_about_one_card_gives_the_same_answer(deployment, card, forge):
    """The doors ask the engine about the one card (`live`); they read the same merge."""
    _merge_is_recorded(card)

    now = card_state.of(deployment, card, live={"running": True, "parked": True,
                                                "waiting_on": "a person's merge",
                                                "answer_it": "merge"})

    assert now.kind == card_state.MERGED, now


@pytest.mark.parametrize("status", ["open", None, "closed"])
def test_a_forge_that_does_not_say_merged_leaves_the_gate_as_it_is(deployment, card, forge, status):
    """An approval alone, a forge that could not be asked, an abandoned pull request: none of them
    is a merge."""
    forge.status = status
    rows = [_at_its_merge(card)]

    assert card_state.read_now(deployment, rows) == rows
    assert card_state.of(deployment, card, rows=rows).kind == card_state.PARKED


def test_a_new_pull_request_after_a_merge_is_not_the_merged_one(deployment, card, forge):
    from beeverforge.lifecycle import transition

    _merge_is_recorded(card)
    transition(deployment, f"#{card}", "pr_opened", by="the workflow",
               facts={"pr_url": f"{PR}9"})

    assert card_state.of(deployment, card, rows=[_at_its_merge(card)]).kind == card_state.PARKED


def test_only_a_job_at_its_merge_costs_a_question(deployment, card, forge):
    rows = [_at_its_merge(card, state="running", action=None), _at_its_merge("9", project="other"),
            _at_its_merge("8", status="closed")]

    assert card_state.read_now(deployment, rows) == rows and forge.asked == 0


async def test_the_engines_own_list_says_it_to_every_reader(deployment, card, monkeypatch):
    """The floor, the inbox and the board read the list the engine answers: the row is merged there
    too, with its deploy read, and it is nobody's to answer."""
    from beeverforge.runtime.temporal import view

    async def _gate(client, wf):
        return "awaiting_your_merge", dict(GATE), True

    async def _deploy(client, project, issue):
        return "deploying"

    async def _title(wf):
        return "Export"

    monkeypatch.setattr(view, "_domain_state", _gate)
    monkeypatch.setattr(view, "_deploy_state", _deploy)
    monkeypatch.setattr(view, "_memo_title", _title)
    monkeypatch.setattr(view, "_row", lambda wf, ns, known=None: {
        "project": ROOM, "issue": card, "status": "running", "workflow_id": "w",
        "start_time": "2026-01-01T00:00:00+00:00"})
    wf = SimpleNamespace(id="w", run_id="r")

    before = await view._enriched(None, wf, "ns")
    assert before["state"] == "awaiting_your_merge" and before["attention"] is True
    await asyncio.to_thread(_merge_is_recorded, card)
    after = await view._enriched(None, wf, "ns")

    assert (after["state"], after["deploy"], after["attention"], after["need"]) == (
        "merged", "deploying", False, None), after
    assert after["wedged"] is False, "hours spent waiting for a person are no reason to stop it"


def test_the_lane_says_a_merged_card_is_finishing_and_never_waits_for_a_person(deployment, card,
                                                                                forge):
    from beeverforge.runtime import lanes

    forge.status = "merged"
    jobs = card_state.read_now(deployment, [_at_its_merge(card)])
    lane = lanes.told(ROOM, 1, jobs, {"9": [card]}, slots=3)
    text = "\n".join(lanes.told_lines(lane))

    assert "its change is merged" in text and "being built" not in text, text
    assert "waiting on a person" not in text, text
    assert lanes.reading(ROOM, 1, jobs, {}, language="en")["parked"] == []


# ── 2. what the role and the Tech Lead are handed ──────────────────────────────────────────────

def _model(project, rows, *, detail=None):
    def engine_reads(names):
        return {"error": "", "floors": {}, "jobs": [dict(r) for r in rows],
                "details": {(r["project"], r["issue"]): detail for r in rows}}

    return read_model.build(project, engine=engine_reads)


@pytest.mark.parametrize("how", ["recorded", "on the forge"])
def test_THE_MINUTE_AFTER_the_role_and_the_tech_lead_both_say_merged(deployment, card, forge, how,
                                                                     monkeypatch):
    from beeverforge.product import briefing
    from beeverforge.techlead import conversation

    if how == "recorded":
        _merge_is_recorded(card)
    else:
        forge.status = "merged"
    row = _at_its_merge(card)
    model = _model(deployment, [row], detail={
        "state": "awaiting_your_merge", "action": dict(GATE), "pr_url": PR,
        "why": "A person merges this one."})
    files = read_model.render(model)
    said = card_state.said(card_state.CardState(ref=card, kind=card_state.MERGED), language="en")

    assert said in files["now.md"] and said in files["board.md"], files["now.md"]
    assert said in files[f"cards/{ROOM}-{card}.md"]
    for text in files.values():
        assert "a person to merge its pull request" not in text
        assert "awaiting_your_merge" not in text and "A person merges this one." not in text, text
    lines = briefing.render(model).text
    assert f"#{card} (merged" in lines and "waits on a person to merge" not in lines, lines

    monkeypatch.setattr("beeverforge.runtime.temporal.standing.from_a_thread",
                        lambda _run: ([dict(row)], {}))
    snapshot = conversation.state_snapshot(conversation.gather_jobs(deployment))
    assert "merged" in snapshot and "awaiting_your_merge" not in snapshot, snapshot


def test_the_prompts_own_board_says_it_beside_the_column(deployment, card, forge):
    from beeverforge.product.corpus import Corpus
    from beeverforge.product.role import ProductRole
    from beeverforge.product.triage import Ticket

    role = ProductRole(None, corpus=Corpus(requirements=[]), cards=[
        Ticket(number=card, title="Export", state="open", column="In review")])
    role.states = {card: f"#{card}'s change is merged and its delivery is still to come"}

    text = "\n".join(role._board_section())

    assert f"- #{card} [now: #{card}'s change is merged" in text, text


def test_the_module_hands_the_role_the_states_its_files_say(deployment, card, forge):
    from beeverforge.product.module import _hand_the_role_its_states

    forge.status = "merged"
    role = SimpleNamespace()
    module = SimpleNamespace(project=deployment, _product_model=_model(deployment,
                                                                       [_at_its_merge(card)]))

    _hand_the_role_its_states(role, module)

    assert "merged" in role.states[card], role.states


def test_a_card_in_the_backlog_or_the_queue_is_not_asked_about(deployment, tracker, board, forge):
    """Its column and the queue say it whole; asking the forge of each would be a call per card."""
    for name in ("Backlog", "TO-DO"):
        ref = tracker.create_ticket(title=name, body="x").lstrip("#")
        board.set_column(issue=ref, issue_url="", name=name)

    model = _model(deployment, [])

    assert model.now[ROOM]["states"] == {} and forge.asked == 0


def test_a_state_that_could_not_be_read_is_said_as_that(deployment, card, forge, monkeypatch):
    def _engine_down(names):
        return {"error": "no answer", "floors": {}, "jobs": None, "details": {}}

    model = read_model.build(deployment, engine=_engine_down)
    text = read_model.render(model)["now.md"]

    assert f"whether a job holds #{card} could not be read just now" in text, text


def test_the_role_is_told_to_say_only_what_is_written_of_how_the_factory_works(deployment, card,
                                                                                forge):
    text = read_model.render(_model(deployment, [_at_its_merge(card)]))["now.md"]

    assert "not known yet" in text and "never a guess" in text, text[:1500]
    assert "completes or abandons a pull request on the forge" in text, text[:1500]
    report = acts.procedure("report")
    assert "`now.md`" in report and "NOT READ" in report, report


# ── 3. a notice is raised on a state read again ────────────────────────────────────────────────

@pytest.fixture
def notices(monkeypatch):
    """Every notice filed, and the inbox they are in."""
    from beeverforge.memory import messages
    from beeverforge.ops import notice

    notice._reset_for_tests()
    rows: list = []
    monkeypatch.setattr(messages, "read", lambda project, scan=None: list(rows))
    monkeypatch.setattr(messages, "write", lambda project, new, **kw: rows.extend(new) or len(new))
    yield rows
    notice._reset_for_tests()


def _exchange(project, *replies: str, given: str = "", state=None):
    """A turn whose role answers `replies`, one per asking, over a read model that said `state` of
    the card `given`."""
    said = iter(replies)
    model = SimpleNamespace(now={ROOM: {"states": {given: {"kind": state, "said": "?"}}}})
    module = SimpleNamespace(project=project, _product_model=model,
                             record_decisions=lambda *_a, **_k: None)
    ex = engine.Exchange(project, engine.Message(project=ROOM, conversation="c1", speaker=ADMIN,
                                                 text="is it merged?"), module=module)
    asked: list[str] = []
    ex.ask_again = lambda note: (asked.append(note), read_answer(next(said)))[1]
    return ex, asked


def test_a_notice_overtaken_by_the_merge_is_not_sent_and_the_reply_is_written_again(
        deployment, card, forge, notices, monkeypatch):
    _merge_is_recorded(card)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [_at_its_merge(card)])
    ex, asked = _exchange(deployment, f"#{card} is merged; its deploy is being watched.", given=card,
                          state=card_state.PARKED)
    first = read_answer(f"The factory did not see the merge.\n"
                        f"[[AVISO_OPERADORES: the merge was not registered; #{card}]]")

    reply = str(engine._the_reply(ex, first))

    assert reply == f"#{card} is merged; its deploy is being watched.", reply
    assert notices == [] and "is merged" in asked[0], asked


def test_a_second_reply_that_still_reports_it_is_answered_by_what_was_read(
        deployment, card, forge, notices, monkeypatch):
    _merge_is_recorded(card)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [_at_its_merge(card)])
    marker = f"[[AVISO_OPERADORES: the merge was not registered; #{card}]]"
    ex, _asked = _exchange(deployment, f"Still.\n{marker}", given=card, state=card_state.PARKED)

    reply = str(engine._the_reply(ex, read_answer(f"Not seen.\n{marker}")))

    assert notices == [] and "I did not report" in reply or "Não avisei" in reply, reply


def test_a_notice_about_a_card_that_did_not_move_is_sent_with_the_state_read(
        deployment, card, forge, notices, monkeypatch):
    monkeypatch.setattr(card_state, "running_jobs", lambda: [_at_its_merge(card)])
    ex, asked = _exchange(deployment, given=card, state=card_state.PARKED)

    engine._the_reply(ex, read_answer(
        f"I told them.\n[[AVISO_OPERADORES: the forge refuses the credential; #{card}]]"))

    assert asked == [] and len(notices) == 1
    assert '"state": "parked"' in notices[0].payload and "a merge" in notices[0].payload


def test_a_notice_raised_while_it_waited_for_the_merge_is_withdrawn_with_one_line(
        deployment, tracker, card, forge, notices, monkeypatch):
    monkeypatch.setattr(card_state, "running_jobs", lambda: [_at_its_merge(card)])
    ex, _asked = _exchange(deployment, given=card, state=card_state.PARKED)
    engine._the_reply(ex, read_answer(
        f"I told them.\n[[AVISO_OPERADORES: the merge was not registered; #{card}]]"))
    _merge_is_recorded(card)

    later, _ = _exchange(deployment, given=card, state=card_state.MERGED)
    reply = str(engine._the_reply(later, read_answer("It is merged.")))

    from beeverforge.memory import messages

    assert messages.pending(ROOM) == [], "the operators still have it to answer"
    assert reply.startswith("It is merged.") and "N-" in reply and reply.count("\n\n") == 1, reply
    once_more, _ = _exchange(deployment, given=card, state=card_state.MERGED)
    assert str(engine._the_reply(once_more, read_answer("Yes."))) == "Yes."


def test_a_notice_about_something_else_is_never_withdrawn_by_the_merge(
        deployment, card, forge, notices, monkeypatch):
    """Raised while the card was being built: what it says was not read off its merge."""
    from beeverforge.memory import messages

    monkeypatch.setattr(card_state, "running_jobs", lambda: [
        _at_its_merge(card, state="running", action=None)])
    ex, _asked = _exchange(deployment, given=card, state=card_state.RUNNING)
    engine._the_reply(ex, read_answer(
        f"I told them.\n[[AVISO_OPERADORES: the box has no disk left; #{card}]]"))
    _merge_is_recorded(card)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [_at_its_merge(card)])

    later, _ = _exchange(deployment, given=card, state=card_state.MERGED)
    engine._the_reply(later, read_answer("It is merged."))

    assert len(messages.pending(ROOM)) == 1


def test_a_state_that_cannot_be_read_again_never_stops_a_notice(deployment, card, forge, notices,
                                                                monkeypatch):
    def _fails(*_a, **_k):
        raise RuntimeError("no answer")

    monkeypatch.setattr(card_state, "of", _fails)
    ex, _asked = _exchange(deployment, given=card, state=card_state.PARKED)

    engine._the_reply(ex, read_answer(
        f"I told them.\n[[AVISO_OPERADORES: the forge refuses the credential; #{card}]]"))

    assert len(notices) == 1
