"""A person's comment is answered ONCE, and never with the Tech Lead's own failure (T2, review).

One try of the answer on real parts: the real board, the real tracker, the real ledger (the SQLite
store a deployment runs), the real `card_state.of`, the real `conversation.answer`. The only doubles
are what leaves the machine: the engine's job list, the repository checkout and the agent process.

THE RULES, held here:
  * a ledger that could not be READ answers nothing — an outage is not "never asked";
  * a ledger that could not be WRITTEN is said by name, and the mark on the card keeps the comment
    from being answered again;
  * the Tech Lead's failure is never posted on the card as its answer, never carries the
    exception's text, and leaves the comment to be tried again (a bounded number of times, then
    said as given up: `test_ten_comments_on_a_board_of_250_cards_are_answered_in_minutes.py`);
  * a card a job is working on is not told "the hold is lifted"; one whose engine could not be
    asked is tried again, never answered over a park;
  * the Tech Lead's own reply is the platform's whatever identity posted it.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import logging
from types import SimpleNamespace

from beeverforge.runtime import card_state
from beeverforge.techlead import comment_watch, comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    _queued,
    _refined,
    _tracker,
    deployment,
)
from tests.test_a_persons_comment_starts_its_own_answer import (  # noqa: F401
    _a_worker_that_has_just_started,
    answered_whole,
)

SECRET_HOST = "api.internal.corp:443"


def _replies(tracker, ref: str) -> list[str]:
    return [c.body for c in tracker.comments(ref) if comments.is_a_reply(c.body)]


def _a_comment(deployment, monkeypatch, *, text="Please use the March file here."):
    ref = _queued(deployment)
    tracker = _tracker(deployment)
    tracker.say(ref, text, author=ASKER)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    return ref, tracker


def _one(project, tracker) -> str:
    [one] = comment_watch.new(project, tracker).comments
    return one.id


def _try(project, tracker, ref: str, *, words: str = "") -> dict:
    """One try at the answer to the card's one comment: with the Tech Lead's real read, or with
    `words` for its model's."""
    thread = tracker.comments(ref)
    [ident] = [comments.comment_id(c) for c in thread if not comments.is_a_reply(c.body)
               and c.author == ASKER]
    world = comments.live_world(project, tracker,
                                reply=(lambda prompt, can: (words, "")) if words else None)
    return comments.answer(project, tracker, ref, ident, world=world)


def _the_agent(monkeypatch, tmp_path, *, raises: Exception | None = None, text="Understood."):
    """The Tech Lead's real `conversation.answer`, over a harness that fails or answers; only the
    checkout and the job list (what leaves the machine) are stood in for."""
    import beeverforge.adapters.agent as agent_registry
    from beeverforge.contracts.run import AgentRunResult
    from beeverforge.techlead import conversation
    from beeverforge.util import scratch

    calls: list[str] = []

    class _Harness:
        def chat(self, *, sandbox, workspace, question, context):
            calls.append(question)
            if raises is not None:
                raise raises
            return AgentRunResult(ok=True, summary=text)

    monkeypatch.setattr(conversation, "gather_jobs", lambda p: [])
    monkeypatch.setattr(conversation, "clone_repo", lambda p: (scratch.make("test-round"), False))
    monkeypatch.setattr(conversation, "comment_digest", lambda jobs: "")
    monkeypatch.setattr(conversation, "answer_text", lambda res: res.summary)
    monkeypatch.setattr(conversation, "_record_chat_spend", lambda *a, **k: None)
    monkeypatch.setattr(agent_registry, "build_techlead", lambda p: _Harness())
    return calls


# ── B1: the ledger ─────────────────────────────────────────────────────────────────────────────

def test_a_ledger_that_could_not_be_read_answers_nothing(deployment, monkeypatch):
    import pytest

    from beeverforge.observability import query

    ref, tracker = _a_comment(deployment, monkeypatch)
    asked: list[str] = []

    def down(*a, **k):
        raise query.StoreUnreadable("the metrics table throttles")

    monkeypatch.setattr(query, "records_of_kind", down)
    from beeverforge.memory.store import LedgerUnreadable

    with pytest.raises(LedgerUnreadable):
        comment_watch.new(deployment, tracker)
    world = comments.live_world(deployment, tracker,
                                reply=lambda prompt, can: asked.append(prompt) or ("Yes.", ""))
    ident = comments.comment_id(tracker.comments(ref)[0])
    assert comments.answer(deployment, tracker, ref, ident, world=world) == {
        "state": comments.AGAIN}
    assert asked == [] and _replies(tracker, ref) == [], "answered with no memory"


def test_a_ledger_that_could_not_be_written_is_said_and_the_comment_is_not_answered_again(
        deployment, monkeypatch, caplog):
    import beeverforge.observability.registry as registry

    ref, tracker = _a_comment(deployment, monkeypatch)
    ident = _one(deployment, tracker)

    class _Down:
        def record(self, rec):
            raise OSError("the store refuses writes")

    monkeypatch.setattr(registry, "deployment_metrics_sink", lambda: _Down())
    with caplog.at_level(logging.WARNING):
        comments.post_reply(deployment, tracker, ref, ident, "Understood.", "answered")
    assert "BEEVERFORGE_TL_COMMENT_UNRECORDED" in caplog.text
    assert _try(deployment, tracker, ref, words="Understood.") == {"state": comments.NOTHING}
    assert len(_replies(tracker, ref)) == 1, "the same comment was answered again"


def test_a_ledger_write_that_lands_is_reported_recorded(deployment, monkeypatch):
    ref, tracker = _a_comment(deployment, monkeypatch)
    one = comments.Pending(card=ref, id="0" * 16, author=ASKER, body="x", at="")
    assert comments._remember("acme", one, "answered") is True
    from beeverforge.memory import store as loop_store

    assert comments.answered_ids(loop_store.read("acme")) == {one.id}


# ── B2: a failure is never the answer ──────────────────────────────────────────────────────────

def test_the_tech_leads_failure_is_never_posted_nor_closes_the_comment(deployment, monkeypatch,
                                                                       tmp_path, caplog):
    ref, tracker = _a_comment(deployment, monkeypatch, text="Por favor use o arquivo de março.")
    _the_agent(monkeypatch, tmp_path, raises=ConnectionError(f"{SECRET_HOST} refused"))
    with caplog.at_level(logging.WARNING):
        assert _try(deployment, tracker, ref) == {"state": comments.AGAIN}
    everything = " ".join(c.body for c in tracker.comments(ref))
    assert SECRET_HOST not in everything and "Sorry" not in everything
    assert "BEEVERFORGE_TL_COMMENT_UNANSWERED" in caplog.text
    from beeverforge.memory import store as loop_store

    assert comments.answered_ids(loop_store.read("acme")) == set(), "closed on a failure"


def test_an_agent_that_wrote_nothing_is_not_an_answer_either(deployment, monkeypatch, tmp_path):
    ref, tracker = _a_comment(deployment, monkeypatch)
    _the_agent(monkeypatch, tmp_path, text="")
    assert _try(deployment, tracker, ref) == {"state": comments.AGAIN}


def test_a_comment_whose_failure_clears_is_answered_at_the_next_try(deployment, monkeypatch,
                                                                    tmp_path):
    ref, tracker = _a_comment(deployment, monkeypatch)
    _the_agent(monkeypatch, tmp_path, raises=RuntimeError("down"))
    _try(deployment, tracker, ref)
    calls = _the_agent(monkeypatch, tmp_path, text="I read it; nothing changed yet.")
    got = _try(deployment, tracker, ref)
    # the platform's own line about where the card is goes under the reply (`_with_the_platform`)
    assert got["outcome"] == "answered"
    assert got["text"].startswith("I read it; nothing changed yet.\n\n")
    assert len(calls) == 1, "more than one model call for one answer"


def test_a_busy_chat_does_not_hold_a_cards_answer_back(deployment, monkeypatch, tmp_path):
    """The chat's line is two deep (`conversation._ANSWER_SEM`); a card's answer has its own."""
    from beeverforge.techlead import conversation

    ref, tracker = _a_comment(deployment, monkeypatch)
    _the_agent(monkeypatch, tmp_path, text="Yes.")
    held = [conversation._ANSWER_SEM.acquire(blocking=False) for _ in range(2)]
    try:
        assert all(held) and _try(deployment, tracker, ref)["state"] == comments.DONE
    finally:
        for _ in held:
            conversation._ANSWER_SEM.release()


# ── B3: what a card is when the comment arrives ────────────────────────────────────────────────

def _a_skipped_card_with_a_later_comment(deployment, monkeypatch):
    import time

    ref = _queued(deployment)
    tracker = _tracker(deployment)
    _refined(deployment, ref)
    time.sleep(1.1)
    tracker.say(ref, "Also handle the March file, please.", author=ASKER)
    return ref, tracker


def test_a_card_a_job_is_building_is_not_told_its_hold_is_lifted(deployment, monkeypatch, tmp_path):
    ref, tracker = _a_skipped_card_with_a_later_comment(deployment, monkeypatch)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [
        {"project": "acme", "issue": ref, "status": "running", "state": "running"}])
    asked: list[str] = []
    import beeverforge.product.techlead_asks as asks

    async def ask(world, card, *, by):
        asked.append(card)
        return {"ok": False, "said": "not in the backlog"}

    monkeypatch.setattr(asks, "ask_queue", ask)
    out = _try(deployment, tracker, ref, words="The job reads it.")
    assert asked == [], "a running card was asked for the queue"
    assert out["outcome"] == "answered" and "hold is lifted" not in out["text"], out


def test_a_card_whose_engine_could_not_be_asked_is_tried_again(
        deployment, monkeypatch, caplog):
    ref, tracker = _a_skipped_card_with_a_later_comment(deployment, monkeypatch)
    monkeypatch.setattr(card_state, "running_jobs", lambda: None)
    with caplog.at_level(logging.WARNING):
        out = _try(deployment, tracker, ref, words="Understood.")
    assert out == {"state": comments.AGAIN} and _replies(tracker, ref) == [], out
    assert "BEEVERFORGE_TL_COMMENT_UNANSWERED" in caplog.text
    from beeverforge.memory import store as loop_store

    assert comments.answered_ids(loop_store.read("acme")) == set()


# ── B4: the reply is the platform's, whatever identity posted it ───────────────────────────────

def test_the_tech_leads_reply_is_the_platforms_under_any_identity():
    from beeverforge.product.board import by_the_platform, said_by_people

    reply = SimpleNamespace(author="ana@corp.example", body=f"Done.\n\n{comments.MARK}",
                            created_at="2026-12-11T11:00:00+00:00")
    person = SimpleNamespace(author="ana@corp.example", body="Ok, thanks.",
                             created_at="2026-12-11T12:00:00+00:00")
    assert by_the_platform(reply.author, reply.body)
    assert not by_the_platform(person.author, person.body)
    assert [c["body"] for c in said_by_people([reply, person])] == ["Ok, thanks."]


def test_a_reply_under_a_persons_token_does_not_lift_a_hold(deployment, monkeypatch):
    """The start door counts what a person said after the ending (`endings.said_since`): the Tech
    Lead's own reply, posted by the person's token, is not one."""
    from beeverforge.runtime import endings

    ref = _queued(deployment)
    tracker = _tracker(deployment)
    _refined(deployment, ref)
    import time

    time.sleep(1.1)
    tracker.say(ref, f"Nothing changed.\n\n{comments.MARK}", author=ASKER)
    history = endings.history_of(deployment, ref)
    ending = endings.streak(history)[0]
    assert endings.said_since(tracker.comments(ref), ending.at) == [], "the reply lifted the hold"
