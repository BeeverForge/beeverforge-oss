"""A card authorised to start waits in the queue for the cards it needs, and starts when they are
DELIVERED — not when one is closed, not when one is merged, and not because one could not be found.

Observed on a deployment: a person wanted to authorise a chain of cards ahead, so each would start
when the one before it was delivered. A card waiting for a card somebody had withdrawn was told
"it does not wait for it any more and starts now", and built without what it needed. And a forge
closes a card's issue when its pull request merges, which the pickup read as delivered on projects
whose deploy had still to run.

On REAL parts: the local board and tracker, the SQLite record, and the pickup's own `scan_todo`.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge.lifecycle import CardEvent, transition
from beeverforge.product.authoring import with_depends_on
from beeverforge.runtime import authorised, predecessors
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    BODY,
    _board,
    _column,
    _comments,
    _history,
    _tracker,
    deployment,
    engine,
)

STRANGER = "somebody-else-3"
PR = "https://forge.example/acme/pull/9"


# ── the parts ───────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def pickup(deployment, monkeypatch):
    """`scan()`: the pickup's own scan over the real board, and the refs whose job runs."""
    from beeverforge import box_prove
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import ScanInput

    running: list[str] = []

    class Engine:
        async def list_workflows(self, query):
            for ref in running:
                yield SimpleNamespace(id=f"beeverforge-acme-{ref}")

    async def free():
        return 5

    monkeypatch.setattr(acts, "engine_client", lambda: Engine())
    monkeypatch.setattr(acts, "_floor_free", free)
    monkeypatch.setattr(box_prove, "gate_reason", lambda *a, **k: None)
    monkeypatch.setattr(authorised, "_engine_says", None, raising=False)
    acts._WAITS_SAID.clear()
    acts._UNREAD_LOOKS.clear()

    def scan() -> list[str]:
        return asyncio.run(acts.scan_todo(ScanInput(
            project="acme", board_owner="", board_number="",
            pickup_status=_board(deployment).pickup_column())))

    return SimpleNamespace(scan=scan, running=running)


def _filed(project, title: str, *waits: str) -> str:
    """A card in the backlog, as a breakdown files it, its waits decided on it."""
    body = with_depends_on(BODY, [f"#{w}" for w in waits], by="tech-lead",
                           at="2026-12-14T09:00Z", because="it needs it") if waits else BODY
    ref = _tracker(project).create_ticket(title=title, body=body, requester=ASKER)
    return ref.lstrip("#")


def _delivered(project, ref: str) -> None:
    moved = transition(project, ref, CardEvent.DELIVERED, by="the workflow", facts={
        "note": "done", "deploy": {"status": "success", "run_sha": "a" * 40,
                                   "merge_sha": "b" * 40}},
        tracker=_tracker(project), board=_board(project))
    assert not moved.refused, moved.refused


def _authorised(project, *refs: str) -> None:
    given = authorised.authorise(project, refs, actor=ADMIN)
    assert [(g.card, g.ok) for g in given] == [(r, True) for r in refs], given


def _waiting_comment(project, ref: str) -> str:
    said = _comments(project, ref)
    assert said, f"#{ref} is held and nobody was told why"
    return said[-1]


# ── the chain ───────────────────────────────────────────────────────────────────────────────────

def test_a_chain_authorised_at_once_starts_each_card_after_the_one_before_is_delivered(
        deployment, pickup):
    first = _filed(deployment, "The list")
    second = _filed(deployment, "The filter", first)
    third = _filed(deployment, "The export", second)
    _authorised(deployment, first, second, third)

    assert pickup.scan() == [first]
    assert [_column(deployment, r) for r in (second, third)] == ["todo", "todo"]
    assert f"#{first}" in _waiting_comment(deployment, second)

    _delivered(deployment, first)
    assert pickup.scan() == [second], "no second approval is asked for"
    _delivered(deployment, second)
    assert pickup.scan() == [third]


def test_each_card_s_record_says_who_authorised_it_and_when(deployment, pickup):
    ref, left = _filed(deployment, "The list"), _filed(deployment, "The filter")
    [given] = authorised.authorise(deployment, [ref], actor=ADMIN)

    found = authorised.standing(deployment, ref)
    assert found is not None and found.by == ADMIN and found.at.startswith("20")
    assert (given.by, given.at) == (found.by, found.at)
    assert authorised.standing(deployment, left) is None


def test_a_card_filed_later_under_the_same_requirement_is_not_authorised(deployment, pickup):
    named = "The list [REQ-0003]"
    ref = _filed(deployment, named)
    _authorised(deployment, ref)
    later = _filed(deployment, "The filter [REQ-0003]")

    assert authorised.standing(deployment, later) is None
    assert _column(deployment, later) == "backlog"
    assert pickup.scan() == [ref]


@pytest.mark.parametrize("given", ["REQ-0003", "every card of the list", "requirement 3"])
def test_what_names_no_card_authorises_nothing(deployment, pickup, given):
    ref = _filed(deployment, "The list [REQ-0003]")
    [answer] = authorised.authorise(deployment, [given], actor=ADMIN)
    assert not answer.ok and given in answer.detail
    assert "never for cards filed later" in answer.detail, answer.detail
    assert authorised.standing(deployment, ref) is None and _column(deployment, ref) == "backlog"


def test_only_who_may_approve_authorises(deployment, pickup):
    ref = _filed(deployment, "The list")
    [answer] = authorised.authorise(deployment, [ref], actor=STRANGER)
    assert not answer.ok and answer.detail
    assert _column(deployment, ref) == "backlog" and _history(deployment, ref).latest_move is None


# ── a predecessor that is not a delivery ────────────────────────────────────────────────────────

def _held_on(deployment, pickup, *, end) -> tuple[str, str, str]:
    """`(the predecessor, the card that waits for it, an independent card)`, all but the first
    queued, after `end(predecessor)`."""
    before = _filed(deployment, "The list")
    waits = _filed(deployment, "The filter", before)
    free = _filed(deployment, "The colours")
    _authorised(deployment, waits, free)
    end(before)
    return before, waits, free


def test_a_withdrawn_predecessor_keeps_the_card_blocked_and_the_others_go_on(deployment, pickup):
    before, waits, free = _held_on(deployment, pickup, end=lambda ref: transition(
        deployment, ref, CardEvent.CLOSED, by=ADMIN, why="not needed", facts={"delivered": False},
        tracker=_tracker(deployment), board=_board(deployment)))

    assert pickup.scan() == [free]
    said = _waiting_comment(deployment, waits)
    assert f"#{before}" in said and "closed without being delivered" in said, said
    assert "starts now" not in said and "does not wait for" in said, said
    # nothing was taken off the card and nobody's place moved
    assert _tracker(deployment).get_ticket(waits).depends_on == [f"#{before}"]
    assert [_column(deployment, r) for r in (waits, free)] == ["todo", "todo"]
    # …and it is said once, however many times the queue is looked at
    told = len(_comments(deployment, waits))
    assert pickup.scan() == [free] and len(_comments(deployment, waits)) == told


def test_a_person_s_word_ends_the_wait(deployment, pickup):
    before, waits, free = _held_on(deployment, pickup, end=lambda ref: _tracker(
        deployment).close_ticket(ref, "dropped", delivered=False))
    assert pickup.scan() == [free]
    _tracker(deployment).update_body(waits, with_depends_on(
        BODY, [], by=ADMIN, at="2026-12-14T10:00Z", because="it is not needed"))
    assert waits in pickup.scan() or pickup.scan()[:1] == [waits]


def test_a_predecessor_nobody_can_find_keeps_the_card_blocked(deployment, pickup):
    waits, free = _filed(deployment, "The filter", "977"), _filed(deployment, "The colours")
    _authorised(deployment, waits, free)
    assert pickup.scan() == [free]
    said = _waiting_comment(deployment, waits)
    assert "#977" in said and "was not found" in said and "starts now" not in said, said


def test_a_predecessor_that_cannot_be_read_keeps_the_card_and_says_so_when_it_lasts(
        deployment, pickup, monkeypatch):
    from beeverforge.adapters.tracker.local import LocalTracker

    before, waits, free = _held_on(deployment, pickup, end=lambda ref: None)
    real, down = LocalTracker.get_ticket, [True]

    def get_ticket(self, ref):
        if down and str(ref).lstrip("#") == before:
            raise ConnectionError("the tracker did not answer")
        return real(self, ref)

    monkeypatch.setattr(LocalTracker, "get_ticket", get_ticket)
    assert pickup.scan() == [free]
    assert _comments(deployment, waits) == [], "one read that failed is not worth a comment"
    for _ in range(4):
        assert pickup.scan() == [free]
    [said] = _comments(deployment, waits)
    assert f"#{before}" in said and "could not be read" in said, said

    down.clear()
    _delivered(deployment, before)
    assert pickup.scan() == [waits]


def test_a_closed_predecessor_whose_record_cannot_be_read_is_not_called_delivered(
        deployment, pickup, monkeypatch):
    from beeverforge.lifecycle import record

    _before, waits, free = _held_on(deployment, pickup, end=lambda ref: _delivered(
        deployment, ref))
    real = record.read

    def read(sink, project, ref):
        if ref == _before:
            raise OSError("the store did not answer")
        return real(sink, project, ref)

    with monkeypatch.context() as m:
        m.setattr(record, "read", read)
        assert pickup.scan() == [free]
    assert pickup.scan() == [waits]


# ── a merge is not a delivery where a deploy is watched ─────────────────────────────────────────

def _merged(project, ref: str, *, deploy: bool) -> None:
    """The job's two hands at the merge, and the forge closing the issue its pull request fixes."""
    tracker, board = _tracker(project), _board(project)
    board.set_column(issue=ref, issue_url="", name="In progress")
    if deploy:
        transition(project, ref, CardEvent.MERGED, by="the workflow",
                   facts={"job_state": "merged", "note": "in review for its deploy"},
                   tracker=tracker, board=board)
    transition(project, ref, CardEvent.MERGED, by="the workflow",
               facts={"pr_url": PR, "stages_follow": deploy, "note": ""},
               tracker=tracker, board=board)
    tracker.close_ticket(ref, "fixed by its pull request")


def test_a_merge_is_not_a_delivery_while_its_watched_deploy_is_still_to_come(deployment, pickup):
    before, waits, free = _held_on(deployment, pickup,
                                   end=lambda ref: _merged(deployment, ref, deploy=True))
    assert _tracker(deployment).get_ticket(before).state == "closed"
    assert pickup.scan() == [free]
    said = _waiting_comment(deployment, waits)
    assert f"#{before}" in said and "merged" in said and "deploy" in said, said
    _delivered_after_merge(deployment, before)
    assert pickup.scan() == [waits]


def _delivered_after_merge(project, ref: str) -> None:
    """The watch's green run: the row the later green deploy writes."""
    from beeverforge.lifecycle import record
    from beeverforge.lifecycle.record import Row

    history = _history(project, ref)
    assert record.write(record.keyed_sink(), project.name, Row(
        card=ref, seq=history.next_seq, event_id="green", event="delivered", by="the workflow",
        before="merged", after="delivered"))


def test_a_merge_is_the_delivery_where_the_project_declares_nothing_after_it(deployment, pickup):
    _before, waits, _free = _held_on(deployment, pickup,
                                     end=lambda ref: _merged(deployment, ref, deploy=False))
    assert pickup.scan() == [waits]


# ── a card split into others ────────────────────────────────────────────────────────────────────

def test_a_split_predecessor_is_delivered_when_every_part_of_it_is(deployment, pickup):
    """Its parent is closed as not delivered by the split itself, which is nobody withdrawing it."""
    parts: list[str] = []

    def split(ref: str) -> None:
        parts.extend(_filed(deployment, f"Part {n} [auto-split of #{ref}]") for n in (1, 2))
        transition(deployment, ref, CardEvent.CLOSED, by="the workflow", why="too large",
                   facts={"delivered": False, "split_into": ", ".join(f"#{p}" for p in parts),
                          "note": "split"}, tracker=_tracker(deployment), board=_board(deployment))

    before, waits, free = _held_on(deployment, pickup, end=split)
    assert pickup.scan() == [free]
    said = _waiting_comment(deployment, waits)
    assert f"#{before}" in said and "without being delivered" not in said, said
    _delivered(deployment, parts[0])
    assert pickup.scan() == [free]
    _delivered(deployment, parts[1])
    assert pickup.scan() == [waits]


# ── taking it back ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def no_jobs(monkeypatch):
    from beeverforge.runtime import card_state

    rows: list[dict] = []
    monkeypatch.setattr(card_state, "running_jobs", lambda: rows)
    return rows


def test_an_authorisation_taken_back_before_the_pickup_starts_nothing(deployment, pickup,
                                                                      no_jobs):
    first, second = _filed(deployment, "The list"), _filed(deployment, "The colours")
    _authorised(deployment, first, second)

    done = authorised.revoke(deployment, first, actor=ADMIN)

    assert done.ok and done.by == ADMIN and done.at.startswith("20") and f"#{first}" in done.said
    assert _column(deployment, first) == "backlog"
    assert authorised.standing(deployment, first) is None
    assert _history(deployment, first).latest_move.by == ADMIN
    assert pickup.scan() == [second]


def test_only_who_may_authorise_takes_it_back(deployment, pickup, no_jobs):
    ref = _filed(deployment, "The list")
    _authorised(deployment, ref)
    done = authorised.revoke(deployment, ref, actor=STRANGER)
    assert not done.ok and done.said
    assert _column(deployment, ref) == "todo" and pickup.scan() == [ref]


def test_a_card_that_started_is_not_taken_back_and_one_not_queued_has_nothing_to_take(
        deployment, pickup, no_jobs):
    running, idle = _filed(deployment, "The list"), _filed(deployment, "The colours")
    _authorised(deployment, running)
    no_jobs.append({"project": "acme", "issue": running, "status": "running", "state": "coding"})
    done = authorised.revoke(deployment, running, actor=ADMIN)
    assert not done.ok and "already started" in done.said
    assert _column(deployment, running) == "todo"
    assert not authorised.revoke(deployment, idle, actor=ADMIN).ok


def test_a_job_list_that_cannot_be_read_takes_nothing_back_and_says_so(deployment, pickup,
                                                                       monkeypatch):
    from beeverforge.runtime import card_state

    ref = _filed(deployment, "The list")
    _authorised(deployment, ref)
    monkeypatch.setattr(card_state, "running_jobs", lambda: None)
    done = authorised.revoke(deployment, ref, actor=ADMIN)
    assert not done.ok and "could not be read" in done.said
    assert authorised.standing(deployment, ref) is not None


def test_a_card_whose_move_the_board_did_not_take_is_held_by_its_record(deployment, pickup,
                                                                        no_jobs, monkeypatch):
    from beeverforge.adapters.board.local import LocalBoard

    first, second = _filed(deployment, "The list"), _filed(deployment, "The colours")
    _authorised(deployment, first, second)
    with monkeypatch.context() as m:
        m.setattr(LocalBoard, "set_column", lambda self, **k: False)
        m.setattr(LocalBoard, "set_status", lambda self, **k: False)
        done = authorised.revoke(deployment, first, actor=ADMIN)
    assert done.ok and "still shows it in the queue" in done.said
    assert _column(deployment, first) == "todo"
    assert pickup.scan() == [second]


def test_a_card_put_back_by_hand_on_the_board_is_authorised_by_that(deployment, pickup, no_jobs):
    ref = _filed(deployment, "The list")
    _authorised(deployment, ref)
    assert authorised.revoke(deployment, ref, actor=ADMIN).ok
    _board(deployment).set_column(issue=ref, issue_url="", name="TO-DO")
    assert pickup.scan() == [ref]


async def test_a_card_taken_back_while_it_is_being_checked_never_starts(deployment, pickup,
                                                                        no_jobs, monkeypatch):
    """The check before the lane can take minutes, and the scan that chose the card is before it."""
    from beeverforge.runtime import ready
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import ReadyInput

    first, second = _filed(deployment, "The list"), _filed(deployment, "The colours")
    _authorised(deployment, first, second)

    def checked(project, issue, **_kw):
        if issue == first:
            assert authorised.revoke(project, first, actor=ADMIN).ok
        return SimpleNamespace(ok=True)

    async def in_a_thread(fn, detail, **_kw):
        return await asyncio.to_thread(fn)

    monkeypatch.setattr(ready, "before_the_lane", checked)
    monkeypatch.setattr(acts, "_heartbeat_while", in_a_thread)
    assert await acts.ready_to_start(ReadyInput(project="acme", issues=[first, second])) == [second]


# ── what the readers of the queue say ───────────────────────────────────────────────────────────

def test_the_queue_gives_no_number_to_a_card_whose_predecessor_was_withdrawn(deployment, pickup):
    from beeverforge.product.triage import Ticket as Read
    from beeverforge.runtime import pickup_order

    before, waits, free = _held_on(deployment, pickup, end=lambda ref: _tracker(
        deployment).close_ticket(ref, "dropped", delivered=False))
    tracker = _tracker(deployment)
    read = {r: tracker.get_ticket(r) for r in (waits, free)}
    board = [Read(number=before, title="x", state="closed", state_reason="not_planned")]
    places = pickup_order.places([waits, free], read,
                                 undelivered=pickup_order.undelivered_of(board))
    assert places[waits].position is None and places[waits].undelivered == (f"#{before}",)
    assert places[free].position == 1


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
@pytest.mark.parametrize("kind", sorted({predecessors.WITHDRAWN, predecessors.MISSING,
                                         predecessors.MERGED, predecessors.UNREAD}))
def test_every_reason_is_said_in_every_language_and_never_that_the_card_starts_now(kind,
                                                                                   language):
    from beeverforge.runtime.waits import said_blocked

    said = said_blocked(predecessors.Verdict(kind), "#4", card="12", language=language)
    assert "#4" in said and "{" not in said
    if kind != predecessors.MERGED:         # it ends by itself: there is nothing to tell anybody
        assert "#12" in said
    assert "starts now" not in said and "começa agora" not in said


def test_the_queue_gives_no_number_to_a_card_whose_predecessor_waits_for_its_deploy(deployment,
                                                                                   pickup):
    """The forge closed it at its merge, so the board read alone says it is over."""
    from beeverforge.techlead import sight

    _before, waits, free = _held_on(deployment, pickup,
                                    end=lambda ref: _merged(deployment, ref, deploy=True))
    found = sight.queue(deployment, tracker=_tracker(deployment))
    assert found.places[waits].position is None and found.places[free].position == 1


# ── the button that scans now ───────────────────────────────────────────────────────────────────

def test_the_scan_button_holds_what_the_pickup_holds(deployment, pickup, engine):
    """One rule at both doors, and the answer never says a card that only waits is running."""
    from beeverforge import actions

    _before, waits, free = _held_on(deployment, pickup, end=lambda ref: _tracker(
        deployment).close_ticket(ref, "dropped", delivered=False))
    out = asyncio.run(actions.perform("scan", by=actions.SYSTEM, project="acme"))
    assert out.ok, out.message
    assert [wf for wf, _ in engine.launched] == [f"beeverforge-acme-{free}"]
    assert waits in out.data["skipped"]

    _board(deployment).set_column(issue=free, issue_url="", name="In progress")
    engine.launched.clear()
    out = asyncio.run(actions.perform("scan", by=actions.SYSTEM, project="acme"))
    assert engine.launched == [] and "already running" not in out.message, out.message


def test_the_scan_button_starts_no_card_taken_back_while_it_was_checked(deployment, pickup,
                                                                       engine, no_jobs,
                                                                       monkeypatch):
    from beeverforge import actions
    from beeverforge.runtime import ready

    ref = _filed(deployment, "The list")
    _authorised(deployment, ref)

    def checked(project, issue, **_kw):
        assert authorised.revoke(project, issue, actor=ADMIN).ok
        return SimpleNamespace(ok=True)

    monkeypatch.setattr(ready, "before_the_lane", checked)
    out = asyncio.run(actions.perform("scan", by=actions.SYSTEM, project="acme"))
    assert engine.launched == [] and out.data["started"] == []
    assert "already running" not in out.message, out.message
