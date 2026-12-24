"""A card that stopped with nothing delivered is not started again unchanged; refining a card is the
product owner's, never the lane's; and the roles are told the lane, not the floor.

WHAT WAS MEASURED (one project, one afternoon). A card asked for an analysis whose source material
was not in the code repository. Its run changed nothing and the card PARKED "needs refinement"; a
person skipped it; it came back to TO-DO with its text unchanged, ran again, changed nothing again,
parked again for the same reason, and as a parked job held its project's ONE lane for hours while
five cards waited behind it. Asked why nothing moved, the product owner role said "it is not a
capacity problem: the card holds one of the three build slots, the other two are free" — the floor
is three, the project's lane is one, and the role had only ever been told the floor.

THE RULE THIS FILE HOLDS:
  * a run that finds the card needs refinement does not park: the job ends, the lane frees, the
    card goes back to the backlog awaiting refinement through its door with the run's own finding,
    and the product owner takes it to the requester — to the product admins when it comes back
    twice unchanged;
  * an ending without delivery (a refinement, a skip, a stop) is recorded on the card's record with
    the reason, when, and a digest of what the next run would read;
  * every start door — pickup, scan, start by name, ask to queue — refuses a card whose last
    endings nothing lifted, whose digest is the same and on which no person commented since: it is
    turned away to the backlog with ONE comment per (card, digest), and never takes the lane; a
    product admin may force it, recorded; a history that cannot be read is said by name and the
    card is judged as it always was;
  * a former build's parked refinements are ended once by an operator command that lists them;
  * the product owner role and the Tech Lead are told the project's lane — its size, how many run,
    which card holds it and since when, what waits behind it, what frees it — and the floor only
    as the deployment's ceiling; a card awaiting refinement is said as that, never as a lane holder.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket, WaitsDecision
from beeverforge.lifecycle.record import History, Row
from beeverforge.runtime import endings, lanes

FINDING = ("the rules analysis needs the spreadsheet of the pricing rules, which is not in the "
           "repository; I looked in docs/ and src/pricing and found no source of the rules")
ADMIN = "po-admin-12"
ASKER = "ana-asked-77"


# ── the parts ───────────────────────────────────────────────────────────────────────────────────

def card(ref: str = "67", **more) -> Ticket:
    base = {"id": ref, "title": "Write the pricing rules analysis",
            "objective": "An analysis of the pricing rules", "repo": "acme",
            "acceptance_criteria": [AcceptanceCriterion(text="every rule is listed")],
            "raw": "## Objective\n\nAn analysis of the pricing rules\n"}
    base.update(more)
    return Ticket(**base)


def row(seq: int, event: str, *, facts: dict | None = None,
        ts: str = "2026-12-08T10:00:00+00:00", by: str = "the workflow") -> Row:
    return Row(card="67", seq=seq, event_id=f"e{seq}", event=event, by=by, facts=facts or {}, ts=ts)


def ended(outcome: str = endings.REFINEMENT, *, reason: str = FINDING, the_digest: str | None = None,
          at: str = "2026-12-08T10:00:00+00:00") -> dict:
    return {endings.ENDED: endings.stamp(
        outcome, reason, endings.digest(card()) if the_digest is None else the_digest, at=at)}


def said(author: str, body: str, at: str) -> SimpleNamespace:
    return SimpleNamespace(author=author, body=body, created_at=at)


def anyone(said: dict) -> bool:
    """The door's rule for who lifts a hold (`endings._who_lifts`), for a judgement about WHEN a
    comment lifts it: everybody may. Who may is `test_a_comment_lifts_a_hold_only_when_its_author_
    may.py`'s."""
    return True


def refined_history(*after: Row) -> History:
    return History(rows=(row(1, "promoted"), row(2, "refused", facts=ended()), *after))


# ── the digest: what the next run would read ────────────────────────────────────────────────────

def test_the_digest_reads_what_the_next_run_would_read_and_not_its_whitespace():
    same = endings.digest(card())
    assert endings.digest(card(title="Write  the pricing\trules analysis")) == same
    for changed in (card(title="Write the pricing rules analysis from the spreadsheet"),
                    card(objective="An analysis of the pricing rules, from the spreadsheet"),
                    card(acceptance_criteria=[AcceptanceCriterion(text="every rule is listed",
                                                                  verified_by="a review")]),
                    card(acceptance_criteria=[AcceptanceCriterion(text="every rule is named")]),
                    card(deliverable="document"),
                    card(depends_on=[], waits_decided=WaitsDecision(by="ana")),
                    card(depends_on=["12"], waits_decided=WaitsDecision(by="ana")),
                    card(raw="## Objective\n\nAn analysis of the pricing rules\n\n"
                             "The spreadsheet is in the shared drive.\n")):
        assert endings.digest(changed) != same


# ── the judgement, from the card's record and its thread ────────────────────────────────────────

def test_a_card_unchanged_since_its_run_needed_refinement_is_held_with_the_finding_and_its_date():
    held = endings.judge("67", refined_history(), card(), thread=[])

    assert held is not None and held.refinement and not held.said
    text = endings.said(held, language="en")
    assert text.startswith("Not started: this card is awaiting refinement with the product owner.")
    assert "on 2026-12-08" in text and FINDING in text
    assert "Nothing on the card changed since." in text and "force=yes" in text
    assert "holds" not in text and "lane" not in text


def test_a_card_whose_text_changed_starts():
    assert endings.judge("67", refined_history(), card(title="Write the analysis from the "
                                                              "spreadsheet"), thread=[]) is None


@pytest.mark.parametrize("lifted_by", ["edited", "resumed", "question_answered", "pr_opened",
                                       "delivered", "reopened"])
def test_a_change_an_answer_or_a_resume_through_the_platform_lifts_it(lifted_by):
    """A corrected split or waits decision and a correction of the card are `edited`; a resume
    instruction is `resumed`; an answer that landed is `question_answered`."""
    history = refined_history(row(3, lifted_by, ts="2026-12-09T09:00:00+00:00"))

    assert endings.judge("67", history, card(), thread=[]) is None


@pytest.mark.parametrize("neutral", ["promoted", "reordered", "promised"])
def test_a_move_between_the_columns_or_a_promise_lifts_nothing(neutral):
    history = refined_history(row(3, neutral, ts="2026-12-09T09:00:00+00:00"))

    assert endings.judge("67", history, card(), thread=[]) is not None


def test_a_sized_record_after_an_ending_lifts_nothing():
    """The sizer's `sized` row is a record-only fact on the card, like `picked_up` and `amended`:
    it does not move the card, and it must not stand for a change that lifts the ending."""
    history = refined_history(row(3, "sized", ts="2026-12-09T09:00:00+00:00",
                                  facts={"verdict": "fit"}))

    held = endings.judge("67", history, card(), thread=[])

    assert held is not None and held.refinement


def test_a_persons_comment_after_the_end_lifts_it_and_the_platforms_never_does():
    after = said(ASKER, "the spreadsheet is in the shared drive, folder pricing",
                 "2026-12-09T09:00:00+00:00")
    before = said(ASKER, "please write the analysis", "2026-12-07T09:00:00+00:00")
    platform = said("beeverforge[bot]", "the job started", "2026-12-09T09:00:00+00:00")

    assert endings.judge("67", refined_history(), card(), thread=[before, after],
                         may_lift=anyone) is None
    assert endings.judge("67", refined_history(), card(), thread=[before, platform],
                         may_lift=anyone) is not None


def test_a_comment_before_the_newest_run_that_needed_refinement_lifts_nothing():
    """A run after the comment already read it: the comment that lifts is one after the NEWEST
    run that ended needing refinement, never after the oldest."""
    history = refined_history(row(3, "refused", facts=ended(at="2026-12-10T10:00:00+00:00")))
    between = said(ASKER, "look in the shared drive", "2026-12-09T09:00:00+00:00")

    assert endings.judge("67", history, card(), thread=[between], may_lift=anyone) is not None


def test_a_skip_after_the_refinement_quotes_the_runs_finding_and_its_date():
    history = refined_history(row(3, "skipped", facts=ended(
        endings.SKIPPED, reason="", at="2026-12-09T15:00:00+00:00")))
    held = endings.judge("67", history, card(), thread=[])

    text = endings.said(held, language="en")
    assert FINDING in text and "on 2026-12-08" in text
    assert "Then it was skipped on 2026-12-09." in text


def test_a_skip_alone_says_its_reason_its_date_and_what_lets_it_run():
    history = History(rows=(row(1, "skipped", facts=ended(
        endings.SKIPPED, reason="the review was rejected twice",
        at="2026-12-09T15:00:00+00:00")),))
    held = endings.judge("67", history, card(), thread=[])

    text = endings.said(held, language="en")
    assert not held.refinement
    assert text.startswith("Not started: nothing on this card changed since its last run ended "
                           "without delivering anything.")
    assert "On 2026-12-09 it was skipped: “the review was rejected twice”." in text
    assert "resumed with an instruction" in text and "force=yes" in text


def test_it_is_said_in_the_projects_language_and_portugal_reads_its_own():
    held = endings.judge("67", refined_history(), card(), thread=[])

    assert endings.said(held, language="pt-BR").startswith(
        "Não iniciado: este cartão está aguardando refinamento com o PO.")
    assert "Não iniciado" in endings.said(held, language="pt-PT")


def test_an_ending_recorded_with_no_digest_or_a_thread_that_cannot_be_read_holds_nothing():
    no_digest = History(rows=(row(1, "refused", facts=ended(the_digest="")),))
    with pytest.raises(endings.Unread):
        endings.judge("67", no_digest, card(), thread=[])
    with pytest.raises(endings.Unread):
        endings.judge("67", refined_history(), card(), thread=None)


def test_a_thread_that_cannot_be_read_is_said_once_by_name_and_the_card_starts(caplog):
    tracker = SimpleNamespace(comments=lambda ref: None)
    project = SimpleNamespace(name="acme-unread-thread", language="en")

    with caplog.at_level(logging.WARNING, logger="beeverforge.endings"):
        for _ in range(10):
            assert endings.held_for(project, card(), tracker=tracker,
                                    history=refined_history()) is None

    said_lines = [r.getMessage() for r in caplog.records if endings.UNREAD in r.getMessage()]
    assert len(said_lines) == 1 and "acme-unread-thread 67" in said_lines[0], said_lines


def test_a_record_that_cannot_be_read_is_said_once_by_name_and_the_card_starts(monkeypatch,
                                                                               caplog):
    from beeverforge.lifecycle import record

    monkeypatch.setattr(record, "keyed_sink", lambda: object())

    def _down(*_a, **_kw):
        raise OSError("the store did not answer")

    monkeypatch.setattr(record, "read", _down)
    project = SimpleNamespace(name="acme-unread-record", language="en")
    tracker = SimpleNamespace(comments=lambda ref: [])
    with caplog.at_level(logging.WARNING, logger="beeverforge.endings"):
        for _ in range(10):
            assert endings.held_for(project, card(), tracker=tracker) is None

    said_lines = [r.getMessage() for r in caplog.records if endings.UNREAD in r.getMessage()]
    assert len(said_lines) == 1 and "acme-unread-record 67" in said_lines[0], said_lines
    assert "the store did not answer" in said_lines[0]


# ── on real parts: the local board, the SQLite store a deployment runs ─────────────────────────

@pytest.fixture
def deployment(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path), language="en", lane=1,
                         tracker=ProviderRef(kind="local", repo="acme", options={}),
                         product=ProductConfig(docs_repo="acme/docs", admins=[ADMIN])))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    yield project
    forget_board()


def _tracker(project):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(project)


def _board(project):
    from beeverforge.adapters.board import build_board

    return build_board(project)


def _column(project, ref: str) -> str:
    from beeverforge.adapters.board.base import stage_key
    from beeverforge.contracts.refs import canonical_ref

    board = _board(project)
    return stage_key(board, (board.columns() or {}).get(canonical_ref(ref), ""))


BODY = ("## Objective\n\nAn analysis of the pricing rules\n\n## Acceptance criteria\n\n"
        "- every rule is listed\n")


def _queued(project, title: str = "Write the pricing rules analysis") -> str:
    ref = _tracker(project).create_ticket(title=title, body=BODY, requester=ASKER)
    _board(project).set_column(issue=ref, issue_url="", name="TO-DO")
    return ref.lstrip("#")


def _instructs(project, ref: str, words: str, *, author: str) -> None:
    """A person's instruction on the card AS THE TECH LEAD READS IT: the comment, and its reading
    as an instruction on the card's record (`endings.read_as_an_instruction`) — what a start door
    lifts a hold by, never the comment's raw words (a question lifts nothing:
    `test_a_question_on_a_held_card_lifts_nothing.py`)."""
    from beeverforge.techlead.comments import comment_id

    tracker = _tracker(project)
    tracker.say(ref, words, author=author)
    said = [c for c in tracker.comments(ref) if c.body == words and c.author == author][-1]
    assert endings.read_as_an_instruction(project, ref, comment=comment_id(said), author=author,
                                          at=said.created_at, by=author, tracker=tracker)


def _requeued(project, ref: str) -> None:
    """A person drags the card back to TO-DO, its text unchanged."""
    _board(project).set_column(issue=ref, issue_url="", name="TO-DO")


def _comments(project, ref: str) -> list[str]:
    return [c.body for c in _tracker(project).comments(ref) or []]


def _history(project, ref: str):
    from beeverforge.lifecycle import record

    return record.read(record.keyed_sink(), project.name, ref)


def _refined(project, ref: str, *, event_id: str = "refused-1") -> endings.Refined:
    return endings.refinement_end(project, ref, reason=FINDING, tracker=_tracker(project),
                                  event_id=event_id, box_said=False)


def _admitted(project, refs: list[str], *, by: str = "the workflow") -> list[str]:
    from beeverforge.runtime.temporal import activities as acts

    return asyncio.run(acts.not_unchanged_since_it_ended(
        project, list(refs), {}, tracker=_tracker(project), board=_board(project), by=by))


def test_a_run_that_found_the_card_needs_refinement_puts_it_back_in_the_backlog_with_its_finding(
        deployment):
    ref = _queued(deployment)

    done = _refined(deployment, ref)

    assert done.moved.ok and done.moved.recorded and not done.twice
    assert _column(deployment, ref) == "backlog"
    [note] = _comments(deployment, ref)
    assert "awaiting refinement with the product owner" in note and FINDING in note
    [stamped] = [r for r in _history(deployment, ref).rows if endings.ENDED in r.facts]
    assert stamped.event == "refused" and stamped.after == "backlog"
    assert stamped.facts[endings.ENDED]["outcome"] == endings.REFINEMENT
    assert stamped.facts[endings.ENDED]["digest"] == endings.digest(_tracker(deployment)
                                                                    .get_ticket(ref))


def test_the_pickup_turns_an_unchanged_card_away_once_and_the_next_card_starts(deployment):
    first, second = _queued(deployment), _queued(deployment, "Fix the export totals")
    _refined(deployment, first)
    _requeued(deployment, first)
    before = len(_comments(deployment, first))

    assert _admitted(deployment, [first, second]) == [second]
    assert _column(deployment, first) == "backlog"
    turned = _comments(deployment, first)[before:]
    assert len(turned) == 1, turned
    assert turned[0].startswith("_Not started: this card is awaiting refinement with the product "
                                "owner._") and FINDING in turned[0]

    for _ in range(10):  # ten polls of a card dragged back each time: never said again
        _requeued(deployment, first)
        assert _admitted(deployment, [first]) == []
    assert len(_comments(deployment, first)) == before + 1
    assert _column(deployment, first) == "backlog"


def test_two_doors_turning_one_card_away_at_once_say_it_once(deployment):
    ref = _queued(deployment)
    _refined(deployment, ref)
    _requeued(deployment, ref)
    tracker = _tracker(deployment)
    ticket = tracker.get_ticket(ref)
    pickup = endings.held_for(deployment, ticket, tracker=tracker)
    scan = endings.held_for(deployment, ticket, tracker=tracker)   # read before either wrote
    before = len(_comments(deployment, ref))

    assert endings.turn_away(deployment, pickup, tracker=tracker, board=_board(deployment))
    endings.turn_away(deployment, scan, tracker=tracker, board=_board(deployment))

    assert len(_comments(deployment, ref)) == before + 1


def test_the_box_handing_back_a_refusal_records_the_ending_with_its_digest(deployment):
    from beeverforge.contracts import JobState, RunResult
    from beeverforge.contracts.run import HandedBack
    from beeverforge.lifecycle import handed_back

    ref = _queued(deployment)
    result = RunResult(ticket_id=ref, state=JobState.NEEDS_REFINEMENT, note=FINDING,
                       handed_back=[HandedBack(state=JobState.NEEDS_REFINEMENT, reason=FINDING)])

    [moved] = handed_back.apply(deployment, ref, result, event_id="run-1",
                                tracker=_tracker(deployment))

    assert moved.ok and _column(deployment, ref) == "backlog"
    stamp = moved.facts[endings.ENDED]
    assert stamp["outcome"] == endings.REFINEMENT and stamp["reason"] == FINDING
    assert stamp["digest"] == endings.digest(_tracker(deployment).get_ticket(ref))
    _requeued(deployment, ref)
    assert _admitted(deployment, [ref]) == []


def test_the_poller_asks_before_the_lane_and_the_floor_count_it(monkeypatch, tmp_path):
    from beeverforge.runtime.temporal import activities as acts
    from tests.test_a_card_waits_for_the_cards_it_depends_on import _floor, _world
    from tests.test_a_card_waits_for_the_cards_it_depends_on import _scan as _poll

    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    _world(monkeypatch, tmp_path, cards=[("1", []), ("2", [])], lane=1)
    _floor(monkeypatch, 2)
    asked: list[list[str]] = []

    async def _turned_away(project, admitted, read, **_kw):
        asked.append(list(admitted))
        return [r for r in admitted if r != "1"]

    monkeypatch.setattr(acts, "not_unchanged_since_it_ended", _turned_away)

    assert _poll() == ["2"]
    assert asked == [["1", "2"]]


def test_a_card_whose_text_changed_since_starts(deployment):
    ref = _queued(deployment)
    _refined(deployment, ref)
    _requeued(deployment, ref)
    _tracker(deployment).update_body(ref, BODY + "\nThe spreadsheet is in the shared drive.\n")

    assert _admitted(deployment, [ref]) == [ref]


def test_a_card_a_person_commented_on_since_starts(deployment):
    """A person's word since: an instruction, as the Tech Lead read it."""
    ref = _queued(deployment)
    _refined(deployment, ref)
    _requeued(deployment, ref)
    _instructs(deployment, ref, "the spreadsheet is in the shared drive, folder pricing",
               author=ASKER)

    assert _admitted(deployment, [ref]) == [ref]


def test_a_card_corrected_through_its_door_starts(deployment):
    from beeverforge.lifecycle import CardEvent, transition

    ref = _queued(deployment)
    _refined(deployment, ref)
    moved = transition(deployment, ref, CardEvent.EDITED, by=ASKER,
                       facts={"note": "_Edited by ana._"})
    assert moved.ok
    _requeued(deployment, ref)

    assert _admitted(deployment, [ref]) == [ref]


def test_a_refinement_that_comes_back_twice_unchanged_is_said_twice(deployment):
    ref = _queued(deployment)
    assert not _refined(deployment, ref, event_id="refused-1").twice
    _requeued(deployment, ref)            # forced, ran again, found the same

    assert _refined(deployment, ref, event_id="refused-2").twice


def test_a_skip_and_a_stop_are_recorded_as_endings_with_their_digest(deployment):
    from beeverforge.actions import catalog

    ref = _queued(deployment)
    for outcome in (endings.SKIPPED, endings.STOPPED):
        facts = catalog._ended(deployment, ref, _tracker(deployment), outcome, by="rob",
                               why="the review was rejected twice")
        stamp = facts[endings.ENDED]
        assert stamp["outcome"] == outcome and stamp["by"] == "rob"
        assert stamp["reason"] == "the review was rejected twice"
        assert stamp["digest"] == endings.digest(_tracker(deployment).get_ticket(ref))


def test_the_jobs_own_skip_records_its_ending_and_the_next_start_is_turned_away(deployment):
    from beeverforge.contracts import JobState
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.ON_HOLD)
    asyncio.run(acts.settle_ticket(HoldSyncInput(
        project="acme", issue=ref, state="skipped",
        note="Skipped from the operator's surface. What it was skipped from: a red check")))
    assert _column(deployment, ref) == "backlog"
    _requeued(deployment, ref)

    assert _admitted(deployment, [ref]) == []
    turned = _comments(deployment, ref)[-1]
    assert turned.startswith("_Not started: nothing on this card changed since its last run "
                             "ended without delivering anything._")
    assert "it was skipped" in turned and "a red check" in turned


@pytest.mark.parametrize("state, sandbox, removed", [
    ("skipped", "container", ["beeverforge-acme-{n}-2"]),
    ("on_hold", "container", []),       # parked: it may be resumed, and the next start cleans up
    ("skipped", "worktree", []), ("skipped", "", [])])
def test_a_skipped_job_leaves_no_box_on_the_host(deployment, monkeypatch, state, sandbox, removed):
    """A worker that dies in the middle of a build leaves the box running. The daemon that cannot
    be asked is named in the log, and the skip stands."""
    import beeverforge.adapters.sandbox.container as box_mod
    from beeverforge.contracts import JobState
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    gone: list[str] = []
    monkeypatch.setattr(box_mod, "_host", lambda cmd, timeout=120: (
        gone.append(cmd[-1]) if cmd[:3] == ["docker", "rm", "-f"] else None, (0, "id"))[1])
    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.ON_HOLD)
    asyncio.run(acts.settle_ticket(HoldSyncInput(project="acme", issue=ref, state=state,
                                                 note="so", sandbox=sandbox, change=1)))

    assert gone == [name.format(n=ref.lstrip("#")) for name in removed]


def test_a_skip_stands_whatever_its_box_is(deployment, monkeypatch, caplog):
    """A kind of box this worker does not know, from an add-on that is not installed here."""
    from beeverforge.contracts import JobState
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.ON_HOLD)
    asyncio.run(acts.settle_ticket(HoldSyncInput(project="acme", issue=ref, state="skipped",
                                                 note="so", sandbox="a-box-of-an-add-on")))

    assert _column(deployment, ref) == "backlog"
    assert "BEEVERFORGE_BOX_LEFT_BEHIND" in caplog.text


def test_a_daemon_that_does_not_finish_does_not_hold_the_skip(deployment, monkeypatch, caplog):
    """The card is settled first, and the removal has a bound of its own, under the step's."""
    import threading

    from beeverforge.contracts import JobState
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    ref, seen, let_go = _queued(deployment), [], threading.Event()

    def stuck(*_a, **_k):
        seen.append(_column(deployment, ref))
        let_go.wait(20)

    monkeypatch.setattr(acts, "_no_box_outlives_a_skip", stuck)
    monkeypatch.setattr(acts, "_A_BOX_GOES_WITHIN", 0.2)
    _tracker(deployment).set_state(ref, JobState.ON_HOLD)

    async def settled():
        try:
            return await asyncio.wait_for(acts.settle_ticket(HoldSyncInput(
                project="acme", issue=ref, state="skipped", note="so", sandbox="container")), 10)
        finally:
            let_go.set()

    assert asyncio.run(settled()) == "skipped"
    assert seen == ["backlog"], "the box was asked for before the card was settled"
    assert "BEEVERFORGE_BOX_LEFT_BEHIND" in caplog.text


def test_the_box_of_a_card_of_another_repository_is_the_one_its_job_had(monkeypatch):
    """The walk names its box by the card's own number; the skip asked for one that carried the
    repository's name too, and removed nothing."""
    from types import SimpleNamespace

    from beeverforge.adapters.sandbox import registry
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    asked: list[str] = []
    monkeypatch.setattr(acts, "_runner_view", lambda project, ref: (project, "acme--web"))
    monkeypatch.setattr(acts, "_resolved_image", lambda project, sandbox: "an-image")
    monkeypatch.setattr(registry, "build_sandbox", lambda kind, **kw: SimpleNamespace(
        remove_a_leftover=lambda branch: asked.append(f"{kw['project']} {branch}")))
    project = SimpleNamespace(name="acme", forge=SimpleNamespace(repo="acme/api"),
                              tracker=SimpleNamespace(repo="acme/api"))

    acts._no_box_outlives_a_skip(project, HoldSyncInput(
        project="acme", issue="acme/web#12", state="skipped", sandbox="container"))

    assert asked == ["acme--web beeverforge/12"]


def test_a_skip_stands_when_the_daemon_cannot_be_asked(deployment, monkeypatch, caplog):
    import beeverforge.adapters.sandbox.container as box_mod
    from beeverforge.contracts import JobState
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    def no_daemon(cmd, timeout=120):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(box_mod, "_host", no_daemon)
    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.ON_HOLD)
    asyncio.run(acts.settle_ticket(HoldSyncInput(project="acme", issue=ref, state="skipped",
                                                 note="so", sandbox="container")))

    assert _column(deployment, ref) == "backlog"
    assert "BEEVERFORGE_BOX_LEFT_BEHIND" in caplog.text


def test_a_persons_skip_of_a_parked_job_records_its_ending(deployment, monkeypatch):
    from beeverforge import actions
    from beeverforge.contracts import JobState
    from tests.test_the_action_layer import _AsyncReturns

    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.ON_HOLD)
    parked = _ParkedEngine(ref)
    parked.parked["state"] = "on_hold"
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(parked))

    out = asyncio.run(actions.perform("skip", by=actions.Actor(id="rob", via="panel", admin=True),
                                      project="acme", issue=ref))

    assert out.ok, out.message
    [skipped] = [r for r in _history(deployment, ref).rows if r.event == "skipped"]
    assert skipped.facts[endings.ENDED]["outcome"] == endings.SKIPPED
    assert skipped.facts[endings.ENDED]["by"] == skipped.by == "rob (via panel)"


# ── a start by name, the manual scan and the ask to queue ──────────────────────────────────────

@pytest.fixture
def engine(monkeypatch):
    from tests.test_the_action_layer import _AsyncReturns, _FakeTemporalClient

    client = _FakeTemporalClient(running=[])
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(client))
    monkeypatch.setattr("beeverforge.factory.resolve_box_image",
                        lambda *_a, **_kw: "beeverforge-python")
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_JOBS", "3")
    return client


def _start(ref: str, *, by, **more):
    from beeverforge import actions

    return asyncio.run(actions.perform("start", by=by, project="acme", issue=ref, durable=True,
                                       sandbox="container", **more))


def test_a_start_by_name_of_an_unchanged_card_is_refused_with_the_finding(deployment, engine):
    from beeverforge import actions

    ref = _queued(deployment)
    _refined(deployment, ref)

    out = _start(ref, by=actions.SYSTEM)

    assert out.code == actions.CONFLICT and engine.launched == []
    assert "awaiting refinement with the product owner" in out.message and FINDING in out.message
    assert out.data["awaiting_refinement"] is True


def test_a_product_admins_force_starts_it_as_it_is_and_it_is_recorded(deployment, engine,
                                                                      caplog):
    from beeverforge import actions

    ref = _queued(deployment)
    _refined(deployment, ref)
    admin = actions.Actor(id="cli", via="cli", admin=True)

    with caplog.at_level(logging.WARNING, logger="beeverforge.endings"):
        out = _start(ref, by=admin, force="yes")

    assert out.ok and [wf for wf, _ in engine.launched] == [f"beeverforge-acme-{ref}"]
    assert out.data["forced_unchanged"] is True
    assert "started as it is, unchanged since it last stopped" in out.message
    assert f"{endings.FORCED} acme {ref}" in caplog.text


def test_the_manual_scan_turns_it_away_and_starts_the_next_card(deployment, engine):
    from beeverforge import actions

    first, second = _queued(deployment), _queued(deployment, "Fix the export totals")
    _refined(deployment, first)
    _requeued(deployment, first)

    out = asyncio.run(actions.perform("scan", by=actions.SYSTEM, project="acme"))

    assert out.ok, out.message
    assert [wf for wf, _ in engine.launched] == [f"beeverforge-acme-{second}"]
    assert out.data["turned_away"] == [first] and _column(deployment, first) == "backlog"


def test_the_ask_to_queue_answers_why_and_queues_nothing(deployment):
    from beeverforge.actions.catalog import _LiveWorld
    from beeverforge.product import techlead_asks

    ref = _queued(deployment)
    _refined(deployment, ref)
    world = _LiveWorld(deployment, _tracker(deployment), _board(deployment),
                       SimpleNamespace(id="ana", via="panel"))
    queued: list[str] = []

    async def _never(r):
        queued.append(r)
        return True, ""

    world.move_to_todo = _never
    world.verdict = lambda c: pytest.fail("the start check ran for a card turned away")

    answer = asyncio.run(techlead_asks._queue(world, ref))

    assert answer["ok"] is False and answer["outcome"] == "unchanged"
    assert "awaiting refinement with the product owner" in answer["said"]
    assert queued == [] and _column(deployment, ref) == "backlog"


# ── the product owner takes the refinement up ──────────────────────────────────────────────────

@pytest.fixture
def asked(monkeypatch) -> list[dict]:
    from beeverforge.runtime.temporal import asks

    calls: list[dict] = []

    def _ask_first(project, tracker, ticket, questions, **kw):
        calls.append({"questions": questions, **kw})
        return asks.Asked(outcome=asks.ASKED, asked=1)

    monkeypatch.setattr(asks, "ask_first", _ask_first)
    return calls


def _ask(project, ref: str, *, twice: bool) -> str:
    return endings.ask_the_product_owner(
        project, _tracker(project), _tracker(project).get_ticket(ref), FINDING, twice=twice,
        comment=_tracker(project).comment, now=lambda: "2026-12-10T10:00:00+00:00",
        event_id=lambda name: f"{name}-1")


def test_the_refinement_goes_to_the_product_owner_and_its_requester_never_parked(deployment,
                                                                                asked):
    ref = _queued(deployment)

    assert _ask(deployment, ref, twice=False) == "asked"

    [call] = asked
    assert call["trigger"] == "refinement" and call["park"] is False and call["group"] == "gate"
    assert call["once"] is True and call["asked_of"] == ()
    [question] = call["questions"]
    assert f"#{ref} needs refining before the factory can build it" in question
    assert FINDING in question


def test_a_refinement_that_came_back_twice_goes_to_the_product_admins(deployment, asked):
    ref = _queued(deployment)

    _ask(deployment, ref, twice=True)

    [call] = asked
    assert call["asked_of"] == (ADMIN,)
    assert "came back needing refinement twice" in call["questions"][0]


# ── the parks a former build left on the lanes, ended once ─────────────────────────────────────

class _ParkedEngine:
    """An engine with one job parked as needs refinement: it answers `awaiting_action` until it is
    skipped, and lists the job until then."""

    def __init__(self, ref: str):
        self.wf = f"beeverforge-acme-{ref}"
        self.parked: dict | None = {
            "kind": "impediment", "state": "needs_refinement", "note": FINDING,
            "parked_at": "2026-12-08T10:00:00+00:00", "decision": None}
        self.signals: list = []

    async def list_workflows(self, _query: str):
        if self.parked is not None:
            yield SimpleNamespace(id=self.wf)

    def get_workflow_handle(self, wf_id, **_kw):
        engine = self

        class _Handle:
            async def query(self, *_a, **_kw):
                return engine.parked

            async def signal(self, name, *, args=()):
                engine.signals.append((wf_id, name, list(args)))
                engine.parked = None

        return _Handle()


def test_the_parked_refinements_are_ended_once_and_listed(deployment, asked, monkeypatch):
    from beeverforge import actions
    from beeverforge.contracts import JobState
    from tests.test_the_action_layer import _AsyncReturns

    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.NEEDS_REFINEMENT)
    parked = _ParkedEngine(ref)
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(parked))
    admin = actions.Actor(id="cli", via="cli", admin=True)

    first = asyncio.run(actions.perform("end_refinement_parks", by=admin))

    assert first.ok, first.message
    assert [e["card"] for e in first.data["ended"]] == [ref] and first.data["failed"] == []
    assert f"acme #{ref}: ended, its lane free; back in the backlog awaiting refinement" in \
        first.message
    assert [(getattr(n, "__name__", n), a) for _wf, n, a in parked.signals] == [
        ("act_on_impediment", ["skip", ""])]
    assert _column(deployment, ref) == "backlog"
    assert any(endings.ENDED in r.facts for r in _history(deployment, ref).rows)

    again = asyncio.run(actions.perform("end_refinement_parks", by=admin))

    assert again.ok and again.data["ended"] == [] and "nothing to do" in again.message
    assert len(parked.signals) == 1


def test_what_a_person_said_while_the_card_was_parked_counts_after_the_parks_are_ended(
        deployment, asked, monkeypatch):
    """THE ENDING IS DATED WHEN THE RUN STOPPED, NOT WHEN THE OPERATOR ENDED THE PARK. A person who
    answered on the card while it sat parked — after the run stopped, before the parks were ended —
    gave the instruction the next run reads. Dated at the operator's command, the ending came
    AFTER their words, the card was held as unchanged and the person was asked again what they
    had already said (seen on a deployment, on a card parked for a day)."""
    from beeverforge import actions
    from beeverforge.contracts import JobState
    from tests.test_the_action_layer import _AsyncReturns

    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.NEEDS_REFINEMENT)
    _instructs(deployment, ref, "the spreadsheet is in the shared drive, folder pricing",
               author=ASKER)
    parked = _ParkedEngine(ref)
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(parked))

    first = asyncio.run(actions.perform("end_refinement_parks",
                                        by=actions.Actor(id="cli", via="cli", admin=True)))

    assert first.ok, first.message
    [ended] = [r.facts[endings.ENDED] for r in _history(deployment, ref).rows
               if endings.ENDED in r.facts]
    assert ended["at"] == "2026-12-08T10:00:00+00:00", ended
    _requeued(deployment, ref)
    assert _admitted(deployment, [ref]) == [ref], "what the person said after the run stopped lifts it"


@pytest.mark.parametrize("parked_at", ["2099-01-01T00:00:00+00:00", "yesterday", ""],
                         ids=["in the future", "unreadable", "missing"])
def test_a_park_dated_in_the_future_or_unreadably_is_ended_now_and_a_later_comment_lifts_it(
        deployment, asked, monkeypatch, parked_at):
    """A worker whose clock ran ahead, or a malformed moment, dates the ending now: a future one
    would come after every comment and hold the card as unchanged for good, a hold no person's
    words could lift."""
    from beeverforge import actions
    from beeverforge.contracts import JobState
    from tests.test_the_action_layer import _AsyncReturns

    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.NEEDS_REFINEMENT)
    parked = _ParkedEngine(ref)
    parked.parked["parked_at"] = parked_at
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(parked))
    before = datetime.now(UTC)

    first = asyncio.run(actions.perform("end_refinement_parks",
                                        by=actions.Actor(id="cli", via="cli", admin=True)))

    assert first.ok, first.message
    [ended] = [r.facts[endings.ENDED] for r in _history(deployment, ref).rows
               if endings.ENDED in r.facts]
    stamped = datetime.fromisoformat(ended["at"])
    assert before <= stamped <= datetime.now(UTC), ended["at"]
    _requeued(deployment, ref)
    assert _admitted(deployment, [ref]) == [], "nothing was said yet: the card is held unchanged"
    _instructs(deployment, ref, "the spreadsheet is in the shared drive, folder pricing",
               author=ASKER)
    assert _admitted(deployment, [ref]) == [ref], "a comment after the ending lifts the hold"


# ── the roles are told the lane, never "the other slots are free" ─────────────────────────────

_FREE_SLOTS = re.compile(r"slots? (?:are|is) free|other (?:\w+ )?(?:slots?|ones?) (?:are|is) "
                         r"free|holds one of (?:this|the) deployment", re.IGNORECASE)


def _parked_job(issue: str = "67") -> dict:
    return {"project": "acme", "issue": issue, "status": "running", "state": "needs_refinement",
            "attention": True, "wedged": False, "title": "Write the pricing rules analysis",
            "start_time": "2026-12-10T09:00:00+00:00",
            "action": {"kind": "impediment", "state": "on_hold", "note": "a red check",
                       "parked_at": "2026-12-10T09:30:00+00:00",
                       "wakes_at": "2026-12-13T09:30:00+00:00", "at_deadline": "ends"}}


def _lane_of_one_on_a_floor_of_three() -> dict:
    """#67 waits for a person, #66 is at work, and two cards wait behind #66."""
    jobs = [_parked_job(), {"project": "web", "issue": "3", "status": "running"},
            {"project": "acme", "issue": "66", "status": "running", "state": "running",
             "start_time": "2026-12-10T10:00:00+00:00"}]
    return lanes.told("acme", 1, jobs, {"68": ["66"], "69": ["66"]}, slots=3)


def test_the_role_is_told_the_lane_its_holder_since_when_what_waits_and_what_frees_it():
    """Until ADR-0065 it was told the parked card held the place, and that an answer to it freed
    the lane."""
    from beeverforge.product import model

    text = "\n".join(model._render_job("acme", _parked_job(), live=True,
                                       lane=_lane_of_one_on_a_floor_of_three()))

    assert ("acme's lane: it builds one card at a time, and 1 of its cards are at work now — the "
            "lane is full") in text
    assert ("#67 (this card) waits for a person and holds no place in the lane, since "
            "2026-12-10T09:30:00+00:00: other cards start meanwhile") in text
    assert "#66 holds a place in the lane since 2026-12-10T10:00:00+00:00" in text
    assert "waiting behind it: #68, #69" in text
    assert ("what frees the lane: the card at work merging, stopping or waiting for a person — "
            "never an answer to a card that waits") in text
    assert ("the floor is the deployment's ceiling — 3 jobs at once over every project, 2 at work "
            "now; it is not acme's limit") in text
    assert not _FREE_SLOTS.search(text), _FREE_SLOTS.search(text)


def test_a_lane_that_could_not_be_read_is_said_and_no_slot_is_counted_for_it():
    from beeverforge.product import model

    text = "\n".join(model._render_job("acme", _parked_job(), live=True, lane=None))

    assert "its project's lane could not be read" in text
    assert not _FREE_SLOTS.search(text)


def test_the_tech_lead_sees_the_same_lane_and_the_cards_awaiting_refinement():
    from beeverforge.techlead import sight

    text = sight.render_holds(
        [{"issue": "67", "title": "Write the pricing rules analysis", "waiting": "a person"}],
        lane=_lane_of_one_on_a_floor_of_three(),
        awaiting={"70": "awaiting refinement with the product owner since 2026-12-08: “x”"})

    assert "acme's lane: it builds one card at a time" in text
    assert "#66 holds a place in the lane since 2026-12-10T10:00:00+00:00" in text
    assert "#67 waits for a person and holds no place in the lane" in text
    assert "waiting behind it: #68, #69" in text
    assert "## Awaiting refinement with the product owner" in text and "- #70: awaiting" in text
    assert not _FREE_SLOTS.search(text)


def test_a_card_awaiting_refinement_is_said_as_that_on_the_board_never_as_a_lane_holder():
    from beeverforge.product import board_view

    ticket = SimpleNamespace(number="67", title="Write the pricing rules analysis", body="",
                             column="Backlog", state="open")
    found = endings.Ending(outcome=endings.REFINEMENT, reason=FINDING,
                           at="2026-12-08T10:00:00+00:00", digest="d")
    board = board_view.compose(SimpleNamespace(name="acme"), tickets=[ticket],
                               stages={"Backlog": "backlog"}, verdicts={}, todo=[],
                               sessions={"67": "action-67"}, language="en",
                               awaiting={"67": found})

    [shown] = board["columns"]["backlog"]
    assert shown["awaiting_refinement"]["said"] == (
        f"awaiting refinement with the product owner since 2026-12-08: “{FINDING}”")
    assert shown["session"] == "action-67"
    assert "lane" not in shown["awaiting_refinement"]["said"]


def test_the_roles_card_file_says_it_awaits_refinement_and_holds_no_lane():
    from beeverforge.product import model

    text = model._render_card("acme", {"ref": "67", "title": "Write the analysis",
                                       "awaiting_refinement": "awaiting refinement with the "
                                                              "product owner since 2026-12-08"},
                              [], [], model.Names(set()))

    assert ("- awaiting refinement with the product owner since 2026-12-08 — it holds no lane"
            in text)


def test_the_role_is_told_to_name_the_whole_chain_and_never_the_floors_free_slots():
    from pathlib import Path

    import beeverforge

    prompt = (Path(beeverforge.__file__).parent / "org_defaults" / "roles"
              / "product_dialogue.md").read_text()

    assert ("Why a card does not start: its wait, its project's lane and what holds it, or its "
            "refinement with you; never the floor's free slots.") in prompt


# ── who may force it: through the product's own admin check, no stand-in ───────────────────────

@pytest.mark.parametrize("who", [
    pytest.param(("po-admin-12", "panel"), id="an-admin-of-the-product-on-the-panel"),
    pytest.param(("po-admin-12", "slack"), id="an-admin-of-the-product-in-chat"),
])
def test_an_admin_on_the_products_list_forces_an_unchanged_card_through_the_real_check(
        deployment, engine, caplog, who):
    from beeverforge import actions

    ref = _queued(deployment)
    _refined(deployment, ref)

    with caplog.at_level(logging.WARNING, logger="beeverforge.endings"):
        out = _start(ref, by=actions.Actor(id=who[0], via=who[1], admin=True,
                                    roles=frozenset({"admin"})), force="yes")

    assert out.ok, out.message
    assert out.data["forced_unchanged"] is True
    assert f"{endings.FORCED} acme {ref}" in caplog.text


@pytest.mark.parametrize("who", [
    pytest.param(("U9", "slack"), id="somebody-not-on-the-list-in-chat"),
    pytest.param(("U9", "panel"), id="somebody-not-on-the-list-on-the-panel"),
    pytest.param(("guest:U9", "slack"), id="a-guest-of-a-channel"),
    pytest.param(("", "panel"), id="nobody-named"),
])
def test_somebody_off_the_products_list_is_refused_the_force_through_the_real_check(
        deployment, engine, who):
    from beeverforge import actions

    ref = _queued(deployment)
    _refined(deployment, ref)

    out = _start(ref, by=actions.Actor(id=who[0], via=who[1], admin=True,
                                    roles=frozenset({"admin"})), force="yes")

    assert out.code == actions.DENIED and engine.launched == []


def test_a_project_with_no_product_admins_lets_nobody_but_the_command_line_force_it(
        deployment, engine):
    from beeverforge import actions
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().set_people("acme", lambda admins, engineers: ([], engineers))
    ref = _queued(deployment)
    _refined(deployment, ref)

    out = _start(ref, by=actions.Actor(id=ADMIN, via="panel", admin=True,
                                    roles=frozenset({"admin"})), force="yes")

    assert out.code == actions.DENIED and engine.launched == []


# ── a comment a run already read does not lift the card again ─────────────────────────────────

def _history_of_a_run_the_comment_started_that_a_person_then_skipped(*, ending: str):
    return refined_history(
        row(3, "picked_up", ts="2026-12-09T10:00:00+00:00"),
        row(4, "parked", ts="2026-12-09T12:00:00+00:00"),
        row(5, "skipped" if ending == endings.SKIPPED else "stopped",
            facts=ended(ending, reason="a red check", at="2026-12-09T15:00:00+00:00"),
            ts="2026-12-09T15:00:00+00:00"))


@pytest.mark.parametrize("ending", [endings.SKIPPED, endings.STOPPED])
def test_a_comment_a_run_already_read_does_not_lift_the_card_when_that_run_is_skipped_or_stopped(
        ending):
    """The requester commented at 09:00, the card started at 10:00 with the comment, the run
    parked and a person ended it at 15:00. Dragged back unchanged, it is held: the comment is the
    one the run read."""
    history = _history_of_a_run_the_comment_started_that_a_person_then_skipped(ending=ending)
    read = said(ASKER, "the spreadsheet is in the shared drive", "2026-12-09T09:00:00+00:00")
    new = said(ASKER, "and use the 2026 prices", "2026-12-10T09:00:00+00:00")

    assert endings.judge("67", history, card(), thread=[read], may_lift=anyone) is not None
    assert endings.judge("67", history, card(), thread=[read, new], may_lift=anyone) is None


def test_a_skip_of_a_job_that_never_ran_keeps_the_older_moment_a_comment_lifts_from():
    """A skip or a stop that ran nothing (no start between) leaves the comment of the in-between
    hours a comment no run has read."""
    history = refined_history(row(3, "skipped", facts=ended(
        endings.SKIPPED, reason="", at="2026-12-10T10:00:00+00:00"), ts="2026-12-10T10:00:00+00:00"))
    between = said(ASKER, "look in the shared drive", "2026-12-09T09:00:00+00:00")

    assert endings.judge("67", history, card(), thread=[between], may_lift=anyone) is None


# ── a stop through the action layer records its ending ─────────────────────────────────────────

class _RunningEngine:
    """An engine with one job running (not parked, no gate): `stop` may end it."""

    def __init__(self, ref: str) -> None:
        self.wf = f"beeverforge-acme-{ref}"
        self.terminated: list[tuple[str, str]] = []

    def get_workflow_handle(self, wf_id, **_kw):
        engine = self

        class _Handle:
            id = wf_id

            async def describe(self):
                from temporalio.client import WorkflowExecutionStatus

                return SimpleNamespace(status=WorkflowExecutionStatus.RUNNING, run_id="run-1",
                                       raw_description=None)

            async def query(self, *_a, **_kw):
                return None

            async def terminate(self, *, reason=""):
                engine.terminated.append((wf_id, reason))

        return _Handle()


def test_a_stop_through_the_action_layer_records_its_ending_and_the_card_is_held_unchanged(
        deployment, monkeypatch):
    """The ending is recorded by the door row `stop` itself, not by the helper: the card is dragged
    back unchanged and a start door turns it away with the stop as the reason."""
    from beeverforge import actions
    from beeverforge.contracts import JobState
    from tests.test_the_action_layer import _AsyncReturns

    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.IMPLEMENTING)
    engine = _RunningEngine(ref)
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(engine))

    out = asyncio.run(actions.perform(
        "stop", by=actions.Actor(id="rob", via="panel", admin=True), project="acme", issue=ref,
        reason="a wedged job"))

    assert out.ok, out.message
    assert [wf for wf, _ in engine.terminated] == [engine.wf]
    [stopped] = [r for r in _history(deployment, ref).rows if r.event == "stopped"]
    stamp = stopped.facts[endings.ENDED]
    assert stamp["outcome"] == endings.STOPPED and stamp["reason"] == "a wedged job"
    assert stamp["digest"] == endings.digest(_tracker(deployment).get_ticket(ref))
    _requeued(deployment, ref)
    assert _admitted(deployment, [ref]) == [], "a stopped card started again unchanged"


# ── the workflow's refinement end, run for real ────────────────────────────────────────────────

@pytest.mark.parametrize("box_handed_it_back", [False, True],
                         ids=["the-workflow-found-it", "the-box-handed-back-a-refusal"])
def test_the_refinement_activity_puts_the_card_back_records_its_ending_and_asks_the_product_owner(
        deployment, asked, monkeypatch, box_handed_it_back):
    """`end_for_refinement` itself (the workflow tests register a double of it): the card goes to
    the backlog awaiting refinement through its door, the ending is recorded with the card's
    digest, and the question goes to the product owner once. A park the box already handed back is
    answered from its row, so the card is not written a second time."""
    from beeverforge.contracts import JobState
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.NEEDS_REFINEMENT)
    event_id = ""
    if box_handed_it_back:
        _refined(deployment, ref, event_id="refused-box")
        event_id = "refused-box"

    said = asyncio.run(acts.end_for_refinement(HoldSyncInput(
        project="acme", issue=ref, state="needs_refinement", note=FINDING, event_id=event_id)))

    assert said == "asked", said
    assert _column(deployment, ref) == "backlog"
    ending = endings.streak(_history(deployment, ref))
    assert ending and ending[0].outcome == endings.REFINEMENT
    assert ending[0].digest == endings.digest(_tracker(deployment).get_ticket(ref))
    assert len(asked) == 1


# ── the command-line starter ───────────────────────────────────────────────────────────────────

class _StarterEngine:
    """Just enough engine for `starter.main`: nothing runs, a start is recorded and answers."""

    def __init__(self) -> None:
        self.started: list[str] = []

    async def list_workflows(self, _query: str):
        return
        yield  # pragma: no cover — an empty async generator

    async def start_workflow(self, _run, _params, *, id, task_queue, **_kw):  # noqa: A002
        self.started.append(id)

        async def result():
            return SimpleNamespace(model_dump_json=lambda indent=0: "{}")

        return SimpleNamespace(result_run_id="run-1", result=result)


def _the_starter(monkeypatch, *args: str) -> _StarterEngine:
    import sys

    from beeverforge.runtime.temporal import starter

    engine = _StarterEngine()

    async def _connected():
        return engine

    monkeypatch.setattr(starter, "connect_at_birth", _connected)
    monkeypatch.setattr(starter, "resolve_box_image", lambda *_a, **_kw: "beeverforge-python")
    monkeypatch.setattr(sys, "argv", ["starter", *args])
    return engine


def test_the_command_line_starter_refuses_a_card_unchanged_since_it_stopped(deployment,
                                                                            monkeypatch):
    from beeverforge.runtime.temporal import starter

    ref = _queued(deployment)
    _refined(deployment, ref)
    engine = _the_starter(monkeypatch, "acme", ref)

    with pytest.raises(SystemExit) as stopped:
        asyncio.run(starter.main())

    assert engine.started == []
    assert "awaiting refinement with the product owner" in str(stopped.value)
    assert "--force" in str(stopped.value)


def test_the_command_line_starter_starts_it_as_it_is_with_force_and_the_log_says_so(
        deployment, monkeypatch, caplog):
    from beeverforge.runtime.temporal import starter

    ref = _queued(deployment)
    _refined(deployment, ref)
    engine = _the_starter(monkeypatch, "acme", ref, "--force")

    with caplog.at_level(logging.WARNING, logger="beeverforge.endings"):
        asyncio.run(starter.main())

    assert engine.started == [f"beeverforge-acme-{ref}"]
    assert f"{endings.FORCED} acme {ref}" in caplog.text


def test_the_command_line_starter_starts_a_card_that_never_ended_unchanged(deployment,
                                                                           monkeypatch):
    from beeverforge.runtime.temporal import starter

    ref = _queued(deployment)
    engine = _the_starter(monkeypatch, "acme", ref)

    asyncio.run(starter.main())

    assert engine.started == [f"beeverforge-acme-{ref}"]


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
@pytest.mark.parametrize("refined", [True, False], ids=["awaiting-refinement", "skipped"])
def test_the_note_the_door_leaves_is_known_as_the_platforms_in_every_language(language, refined):
    """A tracker written through a person's token has no bot login: the platform's own note is
    told from a person's comment by its opening, in the project's language — Portugal's own
    rendering included. Else a requeue reads the door's own note as a person speaking."""
    from beeverforge.product.board import by_the_platform

    history = (refined_history() if refined else History(rows=(
        row(1, "promoted"), row(2, "skipped", facts=ended(endings.SKIPPED, reason="a red check")))))
    held = endings.judge("67", history, card(), thread=[])

    note = endings.said_on_the_card(held, language=language)

    assert by_the_platform("someone", note), (language, note[:80])
