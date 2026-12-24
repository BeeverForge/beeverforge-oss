"""A needs-action conversation settles when what it blocked moved on (K4 of the call of 2026-12-11).

WHAT HAPPENED. An operator gave a card an instruction and queued it, and it started. The person's
needs-action item — "#134 cannot go into To do until this is settled" — stayed in their list with
its red dot: a needs-action conversation was settled only by an answer, in the conversation or on the
card, and the card moving on by another way settled nothing.

THE RULE PINNED HERE. An open needs-action conversation is settled by the platform, with one line
that says why, when the thing it blocked moved on by another way — the card was queued by somebody
who may, started, delivered, closed or dropped; its refinement was lifted by a correction or a
resume; the requirement was accepted or dropped. It leaves the list. It happens AT THE CARD'S DOOR,
the moment the transition is applied (`lifecycle/card.py::transition`), never on a poll: a door
event that does not move the card on — the question being asked, a refusal, a park, a move back
to the backlog — settles nothing.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.lifecycle import CardEvent, transition
from beeverforge.memory import transcript
from beeverforge.product import action_sessions as sessions
from beeverforge.product import shared
from beeverforge.product.key import product_key
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    _board,
    _queued,
    _tracker,
    deployment,
)
from tests.test_a_needs_action_dialogue_ends_in_one_answer_and_every_block_has_a_session import (  # noqa: F401,E501
    _blocked,
)
from tests.test_a_needs_action_is_a_conversation import _items, world  # noqa: F401

QUESTION = "Which source package does the card use?"


def _backlog_card(project) -> str:
    ref = _tracker(project).create_ticket(title="Write the pricing rules analysis",
                                          body="## Objective\n\nAn analysis\n", requester=ASKER)
    return ref.lstrip("#")


def _ask(project, ref: str, *, group: str = sessions.GATE) -> str:
    ticket = _tracker(project).get_ticket(ref)
    return sessions.open_session(project, ticket=ticket, to_person=[QUESTION], requester=ASKER,
                                 group=group, trigger="gate", language="en",
                                 asked_at="2026-12-11T10:00:00+00:00")


def _session(project, thread: str):
    return shared.get(product_key(project), thread)


def _moved(project, ref: str, event: CardEvent, *, by: str = ADMIN, **facts):
    return transition(project, ref, event, by=by, tracker=_tracker(project),
                      board=_board(project), facts=facts or None)


def _last_line(project, thread: str) -> str:
    rows, _ = transcript.rows(project, limit=200)
    mine = sorted((r for r in rows if r.get("ticket") == thread), key=lambda r: r["ts"])
    return str(mine[-1]["extra"]["text"]) if mine else ""


@pytest.mark.parametrize("event, where, facts", [
    (CardEvent.PROMOTED, "queued", {}),
    (CardEvent.EDITED, "corrected", {"note": "the card was corrected"}),
    (CardEvent.CLOSED, "closed", {}),
    (CardEvent.WITHDRAWN, "closed", {}),
], ids=["queued", "corrected", "closed", "withdrawn"])
def test_a_card_that_moved_on_through_its_door_settles_its_needs_action(deployment, event,
                                                                        where, facts):
    ref = _backlog_card(deployment)
    thread = _ask(deployment, ref)

    moved = _moved(deployment, ref, event, **facts)

    assert not moved.refused, moved.refused
    item = _session(deployment, thread)
    assert item.about.get("settled_at"), "the needs-action stayed open"
    assert item.about.get("settled_where") == where
    assert item.about.get("settled_by") == ADMIN
    assert f"#{ref}" in _last_line(deployment, thread)
    assert thread not in sessions.open_by_card(deployment).values()


def _the_job_runs(monkeypatch, project, *, ran: list):
    """`_do_run_job` as the worker runs it: the registry hands the project, the runner is a stub
    that records it was run. What is real is the activity and what it settles."""
    from types import SimpleNamespace

    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.contracts import JobState, RunResult

    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(acts, "_runner_view", lambda _p, _i: (project, ""))
    monkeypatch.setattr(acts, "installed_box_traits", lambda _s: SimpleNamespace(remote=False))

    def runner(*_a, **_kw):
        def run(issue, **kw):
            ran.append(issue)
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)

        return SimpleNamespace(run=run, tracker=object(), knowledge_arm=lambda: None)

    monkeypatch.setattr(acts, "build_runner", runner)
    return acts


def test_a_run_job_settles_the_cards_needs_action_as_started(deployment, monkeypatch):
    """A START IS OBSERVED WHERE THE JOB RUNS — the card's door has no event for it: the run's
    activity settles the card's open needs-action conversations as "started"."""
    from beeverforge.runtime.temporal.io import RunJobInput

    ref = _queued(deployment)
    thread = _ask(deployment, ref, group=sessions.SOON)
    ran: list = []
    acts = _the_job_runs(monkeypatch, deployment, ran=ran)

    acts._do_run_job(RunJobInput(project="p", issue=ref, sandbox="worktree"))  # noqa: SLF001

    assert ran == [ref], "the job did not run"
    item = _session(deployment, thread)
    assert item.about.get("settled_where") == "started"
    assert "#" + ref in _last_line(deployment, thread)


def test_a_card_that_started_settles_the_question_it_was_expected_to_stop_on(deployment):
    from beeverforge.runtime.temporal import activities

    ref = _queued(deployment)
    thread = _ask(deployment, ref, group=sessions.SOON)

    assert activities._a_job_started(deployment, ref) == [thread]  # noqa: SLF001

    assert _session(deployment, thread).about.get("settled_where") == "started"


def test_a_delivered_card_settles_its_needs_action(deployment):
    ref = _queued(deployment)
    thread = _ask(deployment, ref, group=sessions.SOON)

    _moved(deployment, ref, CardEvent.CLOSED, delivered=True)

    assert _session(deployment, thread).about.get("settled_where") == "delivered"


@pytest.mark.parametrize("event, facts", [
    (CardEvent.REORDERED, {}),
    (CardEvent.FILED, {}),
], ids=["moved-back-to-the-backlog", "filed"])
def test_a_door_event_that_does_not_move_the_card_on_settles_nothing(deployment, event, facts):
    ref = _backlog_card(deployment)
    thread = _ask(deployment, ref)

    _moved(deployment, ref, event, **facts)

    assert not _session(deployment, thread).about.get("settled_at")


@pytest.mark.parametrize("who", ["tech-lead", "observed", "beeverforge[bot]"])
def test_an_edit_the_platform_made_settles_no_needs_action(deployment, who):
    """The Tech Lead's own write of a waits decision, or an annotation, is an `edited` too: only
    a PERSON's correction of the card settles what it was blocked on."""
    ref = _backlog_card(deployment)
    thread = _ask(deployment, ref)

    moved = _moved(deployment, ref, CardEvent.EDITED, by=who, note="the platform wrote")

    assert not moved.refused, moved.refused
    assert not _session(deployment, thread).about.get("settled_at")


def test_an_observed_promotion_settles_no_needs_action(deployment):
    """A drag on the vendor's board is not somebody who may having queued the card: nobody
    checked who, so the gate's question stays open (and the start check judges the card again)."""
    from beeverforge.lifecycle import OBSERVED

    ref = _backlog_card(deployment)
    thread = _ask(deployment, ref)

    _moved(deployment, ref, CardEvent.PROMOTED, by=OBSERVED)

    assert not _session(deployment, thread).about.get("settled_at")


def test_an_observed_close_still_settles_it(deployment):
    from beeverforge.lifecycle import OBSERVED

    ref = _backlog_card(deployment)
    thread = _ask(deployment, ref)

    _moved(deployment, ref, CardEvent.CLOSED, by=OBSERVED)

    assert _session(deployment, thread).about.get("settled_where") == "closed"


def test_a_settled_needs_action_is_not_settled_again_and_says_it_once(deployment):
    ref = _backlog_card(deployment)
    thread = _ask(deployment, ref)
    _moved(deployment, ref, CardEvent.PROMOTED)
    first = _session(deployment, thread).about.get("settled_at")
    lines = len([r for r in transcript.rows(deployment, limit=500)[0]
                 if r.get("ticket") == thread])

    _moved(deployment, ref, CardEvent.CLOSED)

    assert _session(deployment, thread).about.get("settled_at") == first
    assert len([r for r in transcript.rows(deployment, limit=500)[0]
                if r.get("ticket") == thread]) == lines


def test_a_registry_that_cannot_be_read_never_fails_the_transition(deployment, monkeypatch,
                                                                   caplog):
    ref = _backlog_card(deployment)
    _ask(deployment, ref)

    def _broken(_product):
        raise OSError("the registry is gone")

    monkeypatch.setattr(shared, "listed", _broken)

    moved = _moved(deployment, ref, CardEvent.PROMOTED)

    assert not moved.refused
    assert any("BEEVERFORGE_NEEDS_ACTION_NOT_SETTLED" in r.getMessage() for r in caplog.records)


# ── the requirement ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("how", ["accepted", "dropped"])
def test_a_requirement_accepted_or_dropped_settles_its_open_needs_action(deployment, how):
    thread = sessions.open_session(deployment, ticket=None, requirement=12,
                                   to_person=["Which currency?"], requester=ASKER,
                                   group=sessions.NOW, language="en", title="Pricing")

    sessions.settle_requirement(deployment, 12, how=how, by=ADMIN, language="en")

    item = _session(deployment, thread)
    assert item.about.get("settled_where") == f"requirement-{how}"
    assert "REQ-0012" in _last_line(deployment, thread)


def _module_over(project, monkeypatch, *, written):
    """The product module, its forge layer replaced by the result of the write it would make: what
    is real is `accept` / `drop`, their gate and what they settle once the write landed."""
    from types import SimpleNamespace

    from beeverforge.product.module import ProductModule

    module = ProductModule.__new__(ProductModule)
    module.project, module._via = project, "product"
    req = SimpleNamespace(status="proposed", path="requirements/0012.md", asked_by="", body="",
                          came_from_the_code=False)
    ctx = SimpleNamespace(available=True, link=SimpleNamespace(docs_repo="a/b"),
                          corpus=SimpleNamespace(by_number=lambda n: req if n == 12 else None))
    monkeypatch.setattr(module, "context", lambda **_k: ctx, raising=False)
    monkeypatch.setattr(module, "_checked_write", lambda **_k: written, raising=False)
    monkeypatch.setattr(module, "_corpus_changed", lambda result: result, raising=False)
    monkeypatch.setattr(module, "_requirement_path", lambda _r: "requirements/0012.md",
                        raising=False)
    monkeypatch.setattr(module, "_clone_url", lambda repo: repo, raising=False)
    return module


def _a_gate(project) -> str:
    return sessions.open_session(project, ticket=None, requirement=12,
                                 to_person=["Which currency?"], requester=ASKER,
                                 group=sessions.NOW, language="en", title="Pricing")


#: what each verb takes beside who asks
TAKES = {"accept": {"force": True}, "drop": {}, "supersede": {"by": 13}}


@pytest.mark.parametrize("verb, how", [("accept", "accepted"), ("drop", "dropped"),
                                       ("supersede", "replaced")])
def test_an_accept_or_drop_that_landed_settles_the_requirements_conversation(
        deployment, monkeypatch, verb, how):
    from beeverforge.product.authoring import WriteResult

    thread = _a_gate(deployment)
    module = _module_over(deployment, monkeypatch, written=WriteResult(ok=True, ref="r"))

    result = getattr(module, verb)(12, actor=ADMIN, **TAKES[verb])

    assert result.ok
    assert _session(deployment, thread).about.get("settled_where") == f"requirement-{how}"


@pytest.mark.parametrize("verb", ["accept", "drop", "supersede"])
def test_an_accept_or_drop_whose_write_failed_settles_nothing(deployment, monkeypatch, verb):
    from beeverforge.product.authoring import WriteResult

    thread = _a_gate(deployment)
    module = _module_over(deployment, monkeypatch,
                          written=WriteResult(ok=False, detail="the repository did not answer"))

    result = getattr(module, verb)(12, actor=ADMIN, **TAKES[verb])

    assert not result.ok
    assert not _session(deployment, thread).about.get("settled_at")


def test_a_block_that_returns_after_a_settle_by_a_move_is_asked_again(world):
    """The conversation was settled because the card MOVED (here: it started), not because a
    person answered; the run ended without delivery, the card is queued again and the same block
    returns: the question is asked again, as one settled as "cleared" always was."""
    from beeverforge.lifecycle import CardEvent

    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    [item] = _items(world)
    sessions.after_the_card_moved(world.project, "41", CardEvent.PICKED_UP, by="the factory",
                                  language="en")
    assert shared.get(product_key(world.project), item.key).about["settled_where"] == "started"

    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")

    assert not shared.get(product_key(world.project), item.key).about.get("settled_at")


def test_a_block_a_person_answered_is_not_asked_again(world):
    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")
    [item] = _items(world)
    sessions._settle(world.project, shared.get(product_key(world.project), item.key),  # noqa: SLF001
                     where="conversation", by="ana", answer="")

    sessions.sync_expected(world.project, [_blocked()], [world.ticket], language="en")

    assert shared.get(product_key(world.project), item.key).about.get("settled_at")
