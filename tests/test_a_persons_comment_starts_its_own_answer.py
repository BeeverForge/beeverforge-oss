"""A person's comment starts its own answer, whatever the size of the board.

SEEN ON A DEPLOYMENT. Comments were answered by an hourly round that read the threads of at most
thirty cards and answered at most five. On a board of 255 cards each round left 126 cards unread: a
person wrote "so you can start the card" and heard nothing for hours, and an instruction on a card
waiting for its merge — "address criterion 3 … I authorise the fix" — went unanswered the same day.

THE RULES, held here on the real board, the real ledger and the real action layer; what is stood in
for is what leaves the machine (the model, the job on the engine). The same on a real engine is in
`test_ten_comments_on_a_board_of_250_cards_are_answered_in_minutes.py`:
  * what is read follows what was written, never the board;
  * a comment is told at once that it was read and when the answer comes, with no model;
  * the bound is a pace: what is past it waits for its turn, is told when, and is said to the
    operators; nothing is left out (how the turns are given between projects is in
    `test_comment_answers_take_turns_between_projects.py`);
  * never twice, after a restart, with two workers, with a ledger that cannot be written;
  * an order in the comment is carried out under its writer's own permission, or refused with its
    reason — the card's "send back for another pass", and "queue it";
  * one model call for an answer, at most.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state
from beeverforge.techlead import comment_watch, comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    BODY,
    _board,
    _tracker,
    deployment,
)

PR = "https://github.com/acme/app/pull/15"
ORDER = "Address criterion 3: the total must include tax. I authorise the fix immediately."


@pytest.fixture(autouse=True)
def _a_worker_that_has_just_started(monkeypatch):
    from beeverforge.ops import notice
    from beeverforge.runtime.temporal import card_comments

    comment_watch.forget()
    notice._reset_for_tests()
    monkeypatch.setattr(card_comments, "_STARTED", None)
    card_comments._HELD_TOLD.clear()
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    yield
    comment_watch.forget()


def _card(project, title: str = "A monthly report", requester: str = ASKER) -> str:
    return _tracker(project).create_ticket(title=title, body=BODY, requester=requester).lstrip("#")


def _only(look) -> comments.Pending:
    [one] = look.comments
    return one


def _world(**more) -> comments.World:
    base = {"state_of": lambda card: SimpleNamespace(kind=card_state.NOT_STARTED),
            "lifted": lambda card, p: False,
            "reply": lambda prompt, can: ("Understood.", "")}
    return comments.World(**{**base, **more})


def answered_whole(project, tracker, *, world=None) -> list[dict]:
    """Every new comment taken from its reading to its reply, as the workflow's steps do it."""
    look = comment_watch.new(project, tracker)
    out = []
    for one in look.comments:
        comments.acknowledge(project, tracker, one.card, one.id)
        got = comments.answer(project, tracker, one.card, one.id, world=world)
        if got["state"] == comments.DONE:
            comments.post_reply(project, tracker, one.card, one.id, got["text"], got["outcome"])
        out.append({**got, "card": one.card, "id": one.id})
    comment_watch.taken(project, look)
    return out


def _replies(tracker, card: str) -> list[str]:
    return [c.body for c in tracker.comments(card) if comments.is_a_reply(c.body)]


# ── what is read follows what was written ──────────────────────────────────────────────────────

class _Counting:
    """The real tracker, its thread reads counted and its whole-board read refused."""

    def __init__(self, inner):
        self._inner, self.threads = inner, []

    def comments(self, ref, **kw):
        self.threads.append(str(ref))
        return self._inner.comments(ref, **kw)

    def list_tickets(self, **_kw):
        raise AssertionError("the whole board was read to find a comment")

    def __getattr__(self, name):
        return getattr(self._inner, name)


def test_on_a_board_of_250_cards_the_ten_commented_are_found_and_no_other_is_opened(deployment):
    tracker = _tracker(deployment)
    cards = [_card(deployment, title=f"Card {n}") for n in range(250)]
    said = cards[::25]
    for card in said:
        tracker.say(card, "So you can start the card.", author=ASKER)
    tracker.comment(cards[1], "The job started.")          # the platform's own, nobody's to answer
    counting = _Counting(tracker)

    look = comment_watch.new(deployment, counting)

    assert len(said) == 10 and {p.card for p in look.comments} == set(said)
    assert sorted(counting.threads, key=int) == said, "a card nobody wrote on was opened"


def test_a_row_that_cannot_name_what_was_commented_is_asked_what_changed_since_its_own_stamp():
    thread = {"CONT-4": [SimpleNamespace(author="ana", body="Is this next?", created_at=_now())],
              "CONT-9": []}
    asked: list[tuple] = []
    opened: list[str] = []
    stamp = [_now()]

    class _Jira:
        def list_tickets(self, *, state="all", updated_since="", limit=0):
            asked.append((updated_since, limit))
            return [SimpleNamespace(ref="CONT-4", updated_at=stamp[0]),
                    SimpleNamespace(ref="CONT-9", updated_at="2020-01-01T00:00:00Z")]

        def comments(self, ref):
            opened.append(ref)
            return thread[ref]

    project = SimpleNamespace(name="hosted", language="en")
    look = comment_watch.new(project, _Jira())
    comment_watch.taken(project, look)
    assert _only(look).card == "CONT-4" and opened == ["CONT-4"], "an old card was opened"
    assert asked == [("", comment_watch.FIRST_LOOK)]

    assert comment_watch.new(project, _Jira()).comments == ()
    assert asked[1] == (stamp[0], 0), "the watermark goes back in the row's own spelling"
    assert opened == ["CONT-4"], "a card that did not change was opened again"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def test_a_read_that_failed_is_never_nobody_wrote(deployment, caplog):
    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)

    down = SimpleNamespace(commented_since=lambda since: None)
    with pytest.raises(comments.CouldNotTell):
        comment_watch.new(deployment, down)

    class _OneThreadDown(_Counting):
        def comments(self, ref, **kw):
            return None

    later = datetime.now(UTC) + timedelta(hours=1)
    look = comment_watch.new(deployment, _OneThreadDown(tracker), now=later)
    comment_watch.taken(deployment, look)
    assert look.comments == () and look.unread == (card,)
    assert comment_watch.UNREAD in caplog.text

    # OWED: read again at the next look, though nobody wrote since and the look has moved past it
    assert _only(comment_watch.new(deployment, tracker, now=later)).card == card


def test_the_look_moves_on_only_when_its_comments_were_taken(deployment):
    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    later = datetime.now(UTC) + timedelta(hours=1)
    look = comment_watch.new(deployment, tracker, now=later)
    assert _only(comment_watch.new(deployment, tracker, now=later)).card == card
    comment_watch.taken(deployment, look, left=[card])       # the engine would not take it
    assert _only(comment_watch.new(deployment, tracker, now=later)).card == card
    comment_watch.taken(deployment, look)
    assert comment_watch.new(deployment, tracker, now=later).comments == ()


def test_github_is_asked_once_for_the_repository_and_a_pull_requests_comment_is_no_cards():
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker

    calls: list[list[str]] = []

    def gh(args, timeout=60, **_kw):
        calls.append(args)
        return SimpleNamespace(returncode=0, stderr="", stdout=(
            "https://api.github.com/repos/acme/web/issues/12\n"
            "https://api.github.com/repos/acme/web/issues/12\n"
            "https://api.github.com/repos/acme/web/issues/7\n"))

    tracker = GitHubIssuesTracker(repo="acme/web")
    tracker._gh = gh
    assert tracker.commented_since("2026-12-14T09:10:00+00:00") == ["12", "7"]
    [args] = calls
    assert "since=2026-12-14T09%3A10%3A00%2B00%3A00" in args[2] and "/pull/" in " ".join(args)
    tracker._gh = lambda *a, **k: SimpleNamespace(returncode=1, stderr="rate limit", stdout="")
    assert tracker.commented_since("2026-12-14T09:10:00+00:00") is None


# ── acknowledged at once, with no model ────────────────────────────────────────────────────────

def test_a_comment_is_told_it_was_read_and_when_the_answer_comes_once(deployment):
    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Pode começar o cartão, por favor, já está tudo decidido.", author=ASKER)
    one = _only(comment_watch.new(deployment, tracker))

    assert comments.acknowledge(deployment, tracker, card, one.id) is True
    [said] = _replies(tracker, card)
    # nothing is ahead of it: no number, never a fixed promise of minutes
    assert said.startswith(f"Li o seu comentário no #{card}. A resposta chega aqui, neste cartão, "
                           f"em instantes.")
    assert "minuto" not in said
    assert comments.acknowledge(deployment, tracker, card, one.id) is False, "said twice"
    assert len(_replies(tracker, card)) == 1


def test_nothing_is_acknowledged_under_an_answer_already_there(deployment):
    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    one = _only(comment_watch.new(deployment, tracker))
    comments.post_reply(deployment, tracker, card, one.id, "Yes.", "answered")
    assert comments.acknowledge(deployment, tracker, card, one.id) is False
    assert len(_replies(tracker, card)) == 1


def test_the_card_read_shows_the_answer_and_no_longer_the_note_before_it(deployment):
    from beeverforge.actions.catalog import _people_comments

    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    one = _only(comment_watch.new(deployment, tracker))
    comments.acknowledge(deployment, tracker, card, one.id)
    shown = _people_comments(tracker, card)
    assert [c["role"] for c in shown] == ["person", "techlead"]
    assert "<!--" not in shown[1]["body"] and "on this card, shortly" in shown[1]["body"]
    comments.post_reply(deployment, tracker, card, one.id, "Yes, it is number 1.", "answered")
    assert [c["body"] for c in _people_comments(tracker, card)] == ["Is this next?",
                                                                   "Yes, it is number 1."]


# ── never twice ────────────────────────────────────────────────────────────────────────────────

def test_the_platforms_notes_and_the_tech_leads_own_start_nothing(deployment):
    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.comment(card, "The job started.")
    tracker.say(card, "Is this next?", author=ASKER)
    assert len(answered_whole(deployment, tracker, world=_world())) == 1
    comment_watch.forget()
    assert answered_whole(deployment, tracker, world=_world()) == [], "it answered itself"


def test_a_comment_answered_is_not_answered_again_by_a_worker_whose_ledger_lost_it(
        deployment, monkeypatch, caplog):
    """The mark on the card is enough on its own: the ledger could not be written, the worker
    restarted, and a second worker had already worked the same answer out."""
    import beeverforge.observability.registry as registry

    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    one = _only(comment_watch.new(deployment, tracker))

    class _Down:
        def record(self, rec):
            raise OSError("the store refuses writes")

    with monkeypatch.context() as m:
        m.setattr(registry, "deployment_metrics_sink", lambda: _Down())
        assert comments.post_reply(deployment, tracker, card, one.id, "Yes.", "answered") is True
    assert comments.UNRECORDED in caplog.text
    comment_watch.forget()
    assert comment_watch.new(deployment, tracker).comments == ()
    assert comments.answer(deployment, tracker, card, one.id, world=_world()) == {
        "state": comments.NOTHING}
    assert comments.post_reply(deployment, tracker, card, one.id, "Yes.", "answered") is False
    assert len(_replies(tracker, card)) == 1


def test_what_the_release_before_answered_is_not_answered_again(deployment):
    """Its replies carry no comment's id, and the ledger is read only so far back: on a busy
    project every comment of the last days would be answered a second time after the upgrade."""
    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    tracker.comment(card, f"Yes, it is number 1.\n\n{comments.MARK}")
    assert comment_watch.new(deployment, tracker).comments == ()
    tracker.say(card, "And after it?", author=ASKER)
    assert _only(comment_watch.new(deployment, tracker)).body == "And after it?"


def test_a_note_that_answers_no_comment_hides_none(deployment, monkeypatch):
    """What came of an authorised merge, and of a run of the tests, is posted under comments that
    are still to be answered."""
    from beeverforge.runtime.temporal import card_tests
    from beeverforge.runtime.temporal.io import CardTestsTold

    came, _asked, said, card = _look(deployment, monkeypatch, _merge_gate(adjusts_left=3))
    tracker = _tracker(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    comments.look_at_the_merge(deployment, tracker, card, comments.comment_id(
        tracker.comments(card)[0]), 3, world=_world(gate_of=lambda ref: _merge_gate(
            adjusts_left=2)))
    card_tests._tell(CardTestsTold(project="acme", card=card, pipeline="checks", branch="main",
                                   language="en"))
    assert "Is this next?" in [p.body for p in comment_watch.new(deployment, tracker).comments]
    for c in tracker.comments(card):
        assert "<!--" not in comments.without_marks(c.body)


def test_a_comment_written_with_the_shared_credential_is_answered_too(deployment, monkeypatch):
    """The panel's own token names nobody: what is written with it is still a person's, admitted
    as an operator by the door that wrote it — and a comment nobody's door vouches for is not."""
    from beeverforge import actions

    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Who wrote this is not known.", author="")
    assert comment_watch.new(deployment, tracker).comments == ()
    by = actions.Actor(id="", display="panel", via="panel", admin=True, scopes=None)
    assert asyncio.run(actions.perform("card_comment", project="acme", issue=card,
                                       message="Merge it.", by=by)).ok
    _board(deployment).set_column(issue=card, issue_url="", name="In review")
    seen = _at_a_gate(monkeypatch, _merge_gate(review=MET), model=MERGE)
    [got] = answered_whole(deployment, tracker, world=_live(deployment, tracker, seen))
    assert got["outcome"] == "merge_asked" and len(seen.answered) == 1


# ── the bound is a pace ────────────────────────────────────────────────────────────────────────

def test_the_bound_is_a_pace_and_every_comment_has_its_turn():
    """`PER_MINUTE` turns after a quiet minute, then one every `60 / PER_MINUTE` seconds: nothing
    is refused, and a quiet hour does not buy more than `PER_MINUTE` at once."""
    now = [0.0]
    line = comments.the_line(clock=lambda: now[0])
    asked = [f"c{n}" for n in range(10)]
    for ident in asked:
        line.arrive("acme", ident)

    def started() -> list[str]:
        got = [c for c in asked if line.enter("acme", c) is None]
        for c in got:
            asked.remove(c)
            line.leave()
        return got

    assert started() == ["c0", "c1", "c2", "c3"]
    assert started() == [], "a fifth started in the same instant"
    now[0] += 60 / comments.PER_MINUTE
    assert started() == ["c4"], "one more turn every fifteen seconds"
    now[0] += 60
    assert started() == ["c5", "c6", "c7", "c8"], "a minute's turns, never more"
    now[0] += 3600
    assert started() == ["c9"]
    for ident in ("d0", "d1", "d2", "d3", "d4"):
        line.arrive("acme", ident)
    asked += ["d0", "d1", "d2", "d3", "d4"]
    assert started() == ["d0", "d1", "d2"], "a quiet hour bought more than a minute's turns"


def test_what_waits_is_said_to_the_operators_once_and_every_card_is_named(deployment, caplog):
    from beeverforge.memory import messages

    for _ in range(2):
        comments.tell_what_waits(deployment, [("12", 1), ("13", 2)])
    assert comments.LEFT in caplog.text and "#12 in 1 min, #13 in 2 min" in caplog.text
    told = [m for m, _closed in messages.asked("acme") if "answered in the order" in m.text]
    assert len(told) == 1, "the same thing said twice in one day"


def test_a_worker_with_no_room_says_so_and_asks_no_model(deployment):
    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    one = _only(comment_watch.new(deployment, tracker))
    asked: list[str] = []
    world = _world(reply=lambda prompt, can: asked.append(prompt) or ("Yes.", ""))
    held = [comments._ROOM.enter("other", f"held{n}") for n in range(comments.AT_ONCE)]
    try:
        assert held == [None] * comments.AT_ONCE
        got = comments.answer(deployment, tracker, card, one.id, world=world)
        assert got["state"] == comments.BUSY and asked == []
    finally:
        for _ in held:
            comments._ROOM.leave()
        comments._ROOM.leave_the_line(deployment.name, one.id)
    assert comments.answer(deployment, tracker, card, one.id, world=world)["state"] == comments.DONE


# ── an order in the comment ────────────────────────────────────────────────────────────────────

MET = {"decision": "approved", "evidence_checked": True, "acceptance": [
    {"criterion": f"criterion {n}", "status": "passed", "executed_by": "test"} for n in (1, 2, 3)]}
UNMET = {**MET, "acceptance": [*MET["acceptance"][:2],
                               {"criterion": "criterion 3", "status": "unknown"}]}


def _merge_gate(*, review=UNMET, **action) -> dict:
    return {"status": "running", "state": "awaiting_your_merge", "review": review,
            "action": {"kind": "merge_wait", "pr_url": PR, "auto": False, **action}}


def _at_a_gate(monkeypatch, gate: dict, *, model: str | None, why: str = ""):
    """The card's job waits for a person at `gate`. Stood in for: the engine's gate, the model and
    the engine's own side of the two doors. Returns what each was asked."""
    from beeverforge.actions import catalog
    from beeverforge.adapters.agent import registry
    from beeverforge.contracts.run import AgentRunResult
    from beeverforge.product import adjust

    seen = SimpleNamespace(model=[], sent=[], answered=[], gate=gate)

    class _Harness:
        name = "stub"

        def ask(self, *, sandbox, workspace, prompt, phase):
            seen.model.append(prompt)
            return AgentRunResult(ok=model is not None, summary=model or "")

    async def answer_gate(*, project, issue, by, answer, instruction=""):
        seen.answered.append((answer, issue, by.id))
        return {"pr_url": PR}, None

    monkeypatch.setattr(registry, "build_asker", lambda project, role="techlead": _Harness())
    monkeypatch.setattr(adjust, "pass_gate_of", lambda project, card: adjust.Gate(
        card=card, pr_url=PR, passes=5, left=4, why=why))
    monkeypatch.setattr(adjust, "send_back", lambda project, card, *, instruction, by, merged:
                        seen.sent.append((card, instruction, by)) or "")
    monkeypatch.setattr(catalog, "_answer_gate", answer_gate)
    return seen


def _live(project, tracker, seen) -> comments.World:
    from dataclasses import replace

    return replace(comments.live_world(project, tracker),
                   state_of=lambda card: SimpleNamespace(kind=card_state.PARKED,
                                                         waiting_on="a merge"),
                   gate_of=lambda card: seen.gate)


def _ordered(deployment, monkeypatch, *, author: str, operator: bool = False, body: str = ORDER,
             model: str | None = '{"change": true, "merge": false}', gate: dict | None = None,
             why: str = ""):
    tracker = _tracker(deployment)
    card = _card(deployment)
    _board(deployment).set_column(issue=card, issue_url="", name="In review")
    tracker.say(card, body, author=author, operator=operator)
    seen = _at_a_gate(monkeypatch, gate or _merge_gate(), model=model, why=why)
    seen.world = _live(deployment, tracker, seen)
    [got] = answered_whole(deployment, tracker, world=seen.world)
    return card, seen, got


#: A comment seen on a card held at its merge, answered after 66 minutes with three commands to
#: type — by somebody who may do the act and had said exactly what to do.
STEPS = (
    "Please address review criterion 3 on the pull request. First check whether an existing test "
    "already exercises this scenario under another name, and if it does, cite it. If it is "
    "missing, have the gap built: I authorise the fix to be queued immediately. The test must show "
    "the three reads: before the change, during it and after it. Then re-review, and merge when "
    "all criteria pass.")


def test_THE_LIVE_COMMENT_the_pass_is_sent_with_every_word_and_the_merge_waits_for_its_review(
        deployment, monkeypatch):
    card, seen, got = _ordered(deployment, monkeypatch, author=ADMIN, operator=True, body=STEPS,
                               model='{"change": true, "merge": true}')
    assert seen.sent == [(card, STEPS, ADMIN)], "the pass carries every step, in their own words"
    assert got["outcome"] == "sent_back" and len(seen.model) == 1
    assert f"Sent #{card} back for pass 2 of 5" in got["text"]
    assert "When that pass ends I merge it, as you authorised, if the review finds every " \
           "criterion met" in got["text"]
    for command in ('"adjust', '"merge', '"discard', "say to the Tech Lead"):
        assert command not in got["text"], "a person who may do it was told a command to type"
    assert seen.answered == [], "merged before anybody reviewed what the pass leaves"
    assert got["merge_at"] == 3, "the authorisation is for what THIS pass leaves"


@pytest.mark.parametrize(("author", "operator"), [(ADMIN, False), (ASKER, False),
                                                  ("ops-7", True)])
def test_an_instruction_on_a_card_at_its_merge_is_sent_back_by_who_the_button_lets(
        deployment, monkeypatch, author, operator):
    """A product admin, the person who asked for the card, and an operator — the button's three."""
    card, seen, got = _ordered(deployment, monkeypatch, author=author, operator=operator)
    assert seen.sent == [(card, ORDER, author)], got
    assert got["outcome"] == "sent_back" and ORDER[:40] in got["text"]
    assert f"\n\nSent #{card} back for pass 2 of 5" in got["text"], got["text"]
    assert got["merge_at"] == -1 and len(seen.model) == 1


def test_the_same_instruction_by_anybody_else_is_refused_and_says_who_may(deployment, monkeypatch):
    _card_, seen, got = _ordered(deployment, monkeypatch, author="rui-stranger", body=STEPS,
                                 model='{"change": true, "merge": true}')
    assert seen.sent == [] and got["outcome"] == "not_sent_back" and got["merge_at"] == -1
    assert "only the person who asked for" in got["text"] and ADMIN in got["text"]
    assert '"adjust' not in got["text"]


def test_a_pass_the_gate_cannot_take_is_refused_with_its_reason(deployment, monkeypatch):
    _card_, seen, got = _ordered(deployment, monkeypatch, author=ADMIN, why="spent")
    assert seen.sent == [] and "has had the 5 extra passes" in got["text"], got["text"]


def test_who_may_send_it_back_and_not_merge_it_is_told_who_merges(deployment, monkeypatch):
    """A product admin the board's door did not admit as an operator: the pass is theirs to ask
    for, the merge is not (the floor's own list)."""
    _card_, seen, got = _ordered(deployment, monkeypatch, author=ADMIN, body=STEPS,
                                 model='{"change": true, "merge": true}')
    assert len(seen.sent) == 1 and got["merge_at"] == -1
    assert "is for an operator of the project" in got["text"], got["text"]


@pytest.mark.parametrize(("model", "undecided"), [
    ('{"change": false, "merge": false}', False), (None, True),
    ('{"change": "maybe", "merge": false}', True), ('{"change": false}', True)])
def test_a_comment_that_orders_nothing_does_nothing_and_not_being_able_to_tell_is_said(
        deployment, monkeypatch, model, undecided):
    _c, seen, got = _ordered(deployment, monkeypatch, author=ADMIN, operator=True,
                             body="Why does it wait?", model=model)
    assert seen.sent == seen.answered == [] and got["outcome"] == "held" and PR in got["text"]
    assert ("could not tell whether your comment asks" in got["text"]) is undecided


# ── the merge a comment orders ─────────────────────────────────────────────────────────────────

MERGE = '{"change": false, "merge": true}'


def test_an_order_to_merge_is_done_through_the_buttons_door_when_every_criterion_is_met(
        deployment, monkeypatch):
    card, seen, got = _ordered(deployment, monkeypatch, author="ops-7", operator=True,
                               body="Merge it.", model=MERGE, gate=_merge_gate(review=MET))
    assert seen.answered == [("merge", card, "ops-7")] and got["outcome"] == "merge_asked"


@pytest.mark.parametrize("review", [UNMET, {**MET, "stale": "a pass pushed"}, {},
                                    {**MET, "decision": "rejected"},
                                    {**MET, "acceptance": [*MET["acceptance"], {
                                        "criterion": "seen live", "status": "unknown",
                                        "proof": "after-merge"}]}])
def test_nothing_is_merged_over_a_criterion_the_review_did_not_find_met(deployment, monkeypatch,
                                                                        review):
    _c, seen, got = _ordered(deployment, monkeypatch, author="ops-7", operator=True,
                             body="Merge it.", model=MERGE, gate=_merge_gate(review=review))
    assert seen.answered == [] and "I did not merge it: " in got["text"], got["text"]


def test_an_order_to_merge_by_who_may_not_merges_nothing_and_says_who_may(deployment, monkeypatch):
    for author in (ADMIN, ASKER, "rui-stranger"):
        _c, seen, got = _ordered(deployment, monkeypatch, author=author, body="Merge it.",
                                 model=MERGE, gate=_merge_gate(review=MET))
        assert seen.answered == [] and "Who may: " in got["text"], (author, got["text"])
    assert comments._operators_named(SimpleNamespace(admins=["ana"]), "en") == "Who may: ana."


def _look(deployment, monkeypatch, gate, *, operator: bool = True, last: bool = False):
    """One look at the merge the live comment authorised, with 3 passes left after its own."""
    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, STEPS, author=ADMIN, operator=operator)
    [one] = [p for p in comment_watch.new(deployment, tracker).comments if p.card == card]
    seen = _at_a_gate(monkeypatch, gate, model=None)
    came = comments.look_at_the_merge(deployment, tracker, card, one.id, 3, last=last,
                                      world=_live(deployment, tracker, seen))
    return came, seen.answered, " ".join(_replies(tracker, card)), card


def test_what_the_pass_left_is_merged_once_the_review_finds_every_criterion_met(deployment,
                                                                                monkeypatch):
    came, asked, said, card = _look(deployment, monkeypatch, _merge_gate(review=MET,
                                                                         adjusts_left=3))
    assert (came, asked) == (comments.OVER, [("merge", card, ADMIN)])
    assert f"The pass you asked for on #{card} ended. The review finds every criterion met" in said


def test_a_criterion_still_not_met_after_the_pass_merges_nothing_and_is_said(deployment,
                                                                             monkeypatch):
    came, asked, said, _c = _look(deployment, monkeypatch, _merge_gate(adjusts_left=3))
    assert (came, asked) == (comments.OVER, [])
    assert "1 of its 3 criteria could not be executed" in said, said


def test_the_authorisation_is_for_that_head_only(deployment, monkeypatch):
    came, asked, said, _c = _look(deployment, monkeypatch, _merge_gate(review=MET, adjusts_left=2))
    assert (came, asked) == (comments.OVER, []) and "Another pass was asked for" in said


def test_the_permission_is_asked_again_when_the_pass_ends(deployment, monkeypatch):
    came, asked, said, _c = _look(deployment, monkeypatch, operator=False,
                                  gate=_merge_gate(review=MET, adjusts_left=3))
    assert (came, asked) == (comments.OVER, []) and "Who may: " in said


@pytest.mark.parametrize("gate", [
    None, _merge_gate(review=MET, adjusts_left=4), _merge_gate(review=MET),
    {"status": "running", "state": "repairing", "review": MET,
     "action": {"kind": "merge_wait", "auto": False, "working": True}}])
def test_while_the_pass_goes_nothing_is_merged_and_nothing_said(deployment, monkeypatch, gate):
    came, asked, said, _c = _look(deployment, monkeypatch, gate)
    assert (came, asked, said) == (comments.WAITS, [], "")
    came, asked, said, _c = _look(deployment, monkeypatch, gate, last=True)
    assert (came, asked) == (comments.OVER, []) and "was not seen to end" in said


def test_a_change_that_merged_meanwhile_needs_nothing_more(deployment, monkeypatch):
    for gate in ({"status": "completed", "state": "merged"}, _merge_gate(auto=True)):
        assert _look(deployment, monkeypatch, gate)[:3] == (comments.OVER, [], "")


# ── the work that stopped, and the question it asked ───────────────────────────────────────────

def test_stopped_work_goes_on_with_the_comments_words_for_who_the_button_lets(deployment,
                                                                              monkeypatch):
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.module import ProductModule

    sent: list = []
    monkeypatch.setattr(ProductModule, "_the_park_refused", lambda self, number: None)
    monkeypatch.setattr(ProductModule, "_resumed_through_the_door", lambda self, number, body, *,
                        said, bar, actor: sent.append((said, actor)) or WriteResult(ok=True))
    gate = {"state": "on_hold", "action": {"kind": "impediment", "note": "no access"}}
    words = "The access is granted now. Use the new account."
    _c, seen, got = _ordered(deployment, monkeypatch, author=ADMIN, body=words, gate=gate,
                             model='{"go_on": true}')
    assert sent == [(words, ADMIN)] and got["outcome"] == "went_on"
    assert "sent it back to work with your words" in got["text"]
    _c, seen, got = _ordered(deployment, monkeypatch, author="rui-stranger", body=words, gate=gate,
                             model='{"go_on": true}')
    assert len(sent) == 1 and got["outcome"] == "not_sent_on" and ADMIN in got["text"]


def test_a_question_is_answered_with_the_option_the_comment_chooses(deployment, monkeypatch):
    from beeverforge.runtime.temporal import view

    given: list = []

    async def act_job(client, project, issue, *, action, choice=""):
        given.append((action, choice))

    async def connect():
        return object()

    monkeypatch.setattr(view, "act_job", act_job)
    monkeypatch.setattr(view, "connect", connect)
    gate = {"state": "on_hold", "action": {"kind": "decision", "decision": {
        "question": "Where do the digests go?", "options": [
            {"key": "notes", "label": "the release notes"}, {"key": "file", "label": "a file"}]}}}

    def answered(model, **more):
        return _ordered(deployment, monkeypatch, body="Put them in the notes.", gate=gate,
                        model=model, **more)[1:]

    seen, got = answered('{"option": "notes"}', author="ops-7", operator=True)
    assert given == [("resume", "notes")] and 'with "the release notes"' in got["text"]
    assert "notes: the release notes; file: a file" in seen.model[0]
    _seen, got = answered('{"option": "notes"}', author=ADMIN)
    assert len(given) == 1 and "Who may: " in got["text"], "a floor act on a product admin's word"
    _seen, got = answered('{"option": "a third way"}', author="ops-7", operator=True)
    assert len(given) == 1 and "could not tell" in got["text"], "an option nobody offered"


def test_a_production_approval_is_never_taken_from_a_comment(deployment, monkeypatch):
    _c, seen, got = _ordered(deployment, monkeypatch, author="ops-7", operator=True,
                             body="Approved, release it.", model=MERGE,
                             gate={"state": "awaiting_prod_approval", "action": None})
    assert seen.model == [] and seen.answered == [] and got["outcome"] == "held"


def test_a_name_on_a_hosted_board_orders_only_as_the_person_the_deployment_says_it_is():
    """A login spelled like an approver's id is not the approver."""
    hosted = SimpleNamespace(identity_of=lambda who: "")
    nobody = SimpleNamespace(people={})
    declared = SimpleNamespace(people={"ana-gh": "po-ana", "Two": "x", "two": "y"})
    assert comments.person_of(nobody, hosted, "po-ana") == ""
    assert comments.person_of(declared, hosted, "ana-gh") == "po-ana"
    assert comments.person_of(declared, hosted, "two") == "", "one name declared for two people"
    renamed = SimpleNamespace(identity_of=lambda who: "", signs_with_a_display_name=True)
    assert comments.person_of(declared, renamed, "ana-gh") == ""
    from beeverforge.adapters.tracker.jira import JiraTracker

    assert JiraTracker.signs_with_a_display_name is True


def test_the_comment_keeps_whether_its_door_admitted_an_operator(deployment):
    """Through the real row: `card_comment` writes what it knows of the credential, and no other
    comment says it."""
    from beeverforge import actions

    tracker = _tracker(deployment)
    card = _card(deployment)
    by = actions.Actor(id="ops-7", display="Ops", via="panel", admin=True, scopes=None)
    out = asyncio.run(actions.perform("card_comment", project="acme", issue=card,
                                      message="Go ahead.", by=by))
    assert out.ok, out.message
    tracker.say(card, "Me too.", author="rui-stranger")
    tracker.comment(card, "The job started.")
    assert [c.operator for c in tracker.comments(card)] == [True, False, False]


def test_a_board_file_made_before_the_column_gains_it_and_says_nobody_was_an_operator(tmp_path):
    import sqlite3

    from beeverforge.adapters.tracker.local import LocalTracker

    path = tmp_path / "board.db"
    LocalTracker("acme", db_path=path).create_ticket(title="One", body="x")
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE comments")
        conn.execute("CREATE TABLE comments (project TEXT NOT NULL, ref INTEGER NOT NULL, "
                     "seq INTEGER NOT NULL, author TEXT NOT NULL DEFAULT '', body TEXT NOT NULL "
                     "DEFAULT '', created_at TEXT NOT NULL, PRIMARY KEY (project, ref, seq))")
        conn.execute("INSERT INTO comments VALUES ('acme', 1, 1, 'ana', 'Go.', ?)", (_now(),))
    [old] = LocalTracker("acme", db_path=path).comments("1")
    assert old.operator is False and old.body == "Go."


# ── "so you can start the card" ────────────────────────────────────────────────────────────────

def _told_to_start(deployment, monkeypatch, *, author: str, act: str = "product_ask_queue"):
    from dataclasses import replace

    import beeverforge.product.techlead_asks as asks

    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "So you can start the card.", author=author)
    queued: list[tuple[str, str]] = []
    offered: list[tuple] = []

    async def ask(world, ref, *, by):
        queued.append((ref, by))
        return {"ok": True, "said": f"#{ref} is queued. It is number 1 in the queue."}

    monkeypatch.setattr(asks, "ask_queue", ask)
    world = replace(comments.live_world(
        deployment, tracker, reply=lambda prompt, can: offered.append((prompt, can)) or (
            "You want this card to start.", act)), lifted=lambda card, p: False)
    [got] = answered_whole(deployment, tracker, world=world)
    return card, queued, offered, got


def test_an_order_to_start_a_card_queues_it_and_the_reply_says_where_it_stands(
        deployment, monkeypatch):
    card, queued, [(prompt, can)], got = _told_to_start(deployment, monkeypatch, author=ADMIN)
    assert queued == [(card, ADMIN)] and got["outcome"] == "queued"
    assert got["text"] == (f"You want this card to start.\n\n#{card} is queued. It is number 1 in "
                           "the queue.")
    assert can == ("product_ask_queue",) and "do not say that it was started" in prompt


def test_the_same_order_by_somebody_who_may_not_start_work_names_who_may(deployment, monkeypatch):
    _card_, queued, _offered, got = _told_to_start(deployment, monkeypatch, author="rui-stranger")
    assert queued == [] and got["outcome"] == "not_queued" and ADMIN in got["text"], got["text"]


def test_a_comment_that_orders_no_start_queues_nothing(deployment, monkeypatch):
    _card_, queued, _offered, got = _told_to_start(deployment, monkeypatch, author=ADMIN, act="")
    assert queued == [] and got["outcome"] == "answered"


# ── the comment is what starts it ──────────────────────────────────────────────────────────────

def test_a_comment_written_in_the_panel_starts_the_read_at_once(deployment, monkeypatch):
    from beeverforge import actions
    from beeverforge.runtime.temporal import schedule

    now: list[str] = []

    async def read():
        now.append("read")

    monkeypatch.setattr(schedule, "read_the_comments_now", read)
    monkeypatch.setenv("TEMPORAL_ADDRESS", "engine.test:7233")
    by = actions.Actor(id=ASKER, via="panel", admin=True, scopes=None)

    def write():
        return asyncio.run(actions.perform("card_comment", project="acme", issue=_card(deployment),
                                           message="Go ahead.", by=by))

    assert write().ok and now == ["read"]

    async def down():
        raise ConnectionError("no engine")

    monkeypatch.setattr(schedule, "read_the_comments_now", down)
    assert write().ok, "a comment is on the card whatever the engine says"


def test_the_minutes_look_is_scheduled_at_boot_and_run_by_the_worker(monkeypatch):
    from beeverforge.runtime.temporal import card_comments, schedule, worker

    made: dict[str, object] = {}

    class _Client:
        async def create_schedule(self, sid, sched):
            made[sid] = sched

    async def connect():
        return _Client()

    monkeypatch.setattr(schedule, "connect", connect)
    assert asyncio.run(schedule.ensure_card_comments()) == "created beeverforge-card-comments"
    [sched] = made.values()
    assert sched.action.workflow == card_comments.CardCommentsWorkflow.__name__
    assert sched.spec.intervals[0].every == timedelta(minutes=1)
    assert set(card_comments.CARD_COMMENT_ACTIVITIES) <= set(worker.WORKER_ACTIVITIES)


def test_the_hourly_round_answers_no_comment_any_more(deployment, caplog):
    """One producer: the round and the comment's own workflow would answer it twice."""
    from beeverforge.runtime.temporal import activities

    with caplog.at_level(logging.INFO):
        assert not hasattr(activities, "_the_rounds_comments")
