"""A person's comment on a card is answered on the card (T2).

SEEN ON A DEPLOYMENT: a person was told "say it on the card — a job that resumes reads its
comments", wrote their decision as a comment on the card, and nobody answered. It had happened
before.

THE RULE, held here:
  * every comment a person writes on a card gets ONE reply on the card from the Tech Lead, in the
    language of the comment: what it understood, what it changed (a hold lifted and the card
    queued) or that it changed nothing and why, and what happens next;
  * a comment on a card whose job waits on a person stays the answer it is today;
  * never a reply to the platform's own comments; one reply per comment, idempotent by the
    comment's id. When each is answered, and how many in a minute, is held in
    `test_a_persons_comment_starts_its_own_answer.py`.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state, endings
from beeverforge.techlead import comment_watch, comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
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

SINCE = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)


def said(author: str, body: str, at: str = "2026-12-11T10:00:00+00:00"):
    return SimpleNamespace(author=author, body=body, created_at=at)


class _World:
    """The Tech Lead's acts, scripted and recorded."""

    def __init__(self, *, parked=(), lifted=(), queued_ok=True, answer="Understood.",
                 orders=comments.Orders(go_on=True)):  # noqa: B008 — frozen
        self.asked: list[str] = []
        self.queued: list[str] = []
        self._parked, self._lifted = set(parked), set(lifted)
        self._ok, self._answer = queued_ok, answer
        self._orders, self.needs = orders, []

    def world(self) -> comments.World:
        def state_of(card):
            kind = card_state.PARKED if card in self._parked else card_state.NOT_STARTED
            return SimpleNamespace(kind=kind)

        def start(pending):
            self.queued.append(pending.card)
            return self._ok, "Queued. It is number 1 in the queue."

        def answer(prompt, can):
            self.asked.append(prompt)
            return self._answer, ""

        def orders(pending, need, question, options):
            self.needs.append(need)
            return self._orders

        return comments.World(state_of=state_of, lifted=lambda card, p: card in self._lifted,
                              reply=answer, orders=orders, may=lambda pending, act: "",
                              start=start)


def _reply(world, body: str, *, card: str = "12") -> list[str]:
    """The reply to one comment of ana's, and its outcome."""
    [one] = comments.people_said(card, [said("ana", body)], answered=set(), since=SINCE)
    return list(comments.reply_to(SimpleNamespace(name="acme", language="en"), world.world(),
                                  one)[:2])


def test_a_persons_comment_gets_one_reply_from_the_tech_leads_own_read():
    world = _World(answer="I understood you want the March file used. Nothing changed yet.")
    text, outcome = _reply(world, "Please use the March file for this card.")
    assert text == "I understood you want the March file used. Nothing changed yet."
    assert outcome == "answered"
    prompt = world.asked[0]
    assert "Please use the March file" in prompt and "language of the comment (en)" in prompt
    assert "what you understood" in prompt and "what happens next" in prompt


def test_a_comment_that_lifts_a_hold_queues_the_card_and_says_so():
    world = _World(lifted={"12"})
    text, outcome = _reply(world, "Use the records the two other cards delivered.")
    assert world.queued == ["12"] and outcome == "queued"
    assert "the hold is lifted and I asked for it to be queued" in text
    assert "Queued. It is number 1 in the queue." in text and world.asked == []


def test_a_question_on_a_card_whose_run_ended_is_answered_and_the_card_stays_held():
    """SEEN: a person asked about a card that cites a plan nobody has. Every comment lifted the
    hold, so they were told "your comment is that change", nothing of what they asked was answered
    and the card that could not be built went back to the queue as ready."""
    world = _World(lifted={"12"}, orders=comments.Orders(), answer="You ask which plan it cites.")
    text, outcome = _reply(world, "Which plan does this card cite, and who has it?")

    assert world.needs == ["ended"] and world.queued == [] and outcome == "answered"
    assert text.startswith("You ask which plan it cites.") and "lifted" not in text
    assert "The card stays where it is" in text, text


def test_a_comment_nobody_could_tell_apart_lifts_nothing_and_says_so():
    world = _World(lifted={"12"}, orders=None)
    text, outcome = _reply(world, "Use the March file.")

    assert world.queued == [] and outcome == "held"
    assert "I did nothing" in text and "The card stays where it is" in text, text


def test_a_comment_on_a_card_that_is_not_held_is_not_asked_what_it_changes():
    world = _World()
    text, _ = _reply(world, "Which file is this about?")
    assert world.needs == [] and "The card stays where it is" not in text


def test_the_reply_is_in_the_language_of_the_comment():
    text, _ = _reply(_World(lifted={"12"}), "Usem os registros que os outros dois cartões "
                                            "entregaram, por favor, e não esperem pelo resto.")
    assert text.startswith("Li o seu comentário no #12.")


def test_a_comment_on_a_card_whose_job_waits_on_a_person_says_what_holds_it():
    """The card of 2026-12-12: the reply says what holds the card, who releases it and with which
    words — never "the job reads your comment when it is answered" to a person it asked nothing
    (`tests/test_a_reply_on_a_held_card_says_what_holds_it.py` pins each gate)."""
    world = _World(parked={"12"})
    text, outcome = _reply(world, "Go ahead with option B.")
    assert outcome == "held" and world.asked == []
    assert "the job reads your comment when it is answered" not in text
    assert '"resume #12"' in text, text


def test_never_a_reply_to_the_platforms_own_comments_nor_twice_to_one():
    person = said("ana", "Is this card next?")
    thread = [said("beeverforge[bot]", "The job started."), person]
    assert [p.body for p in comments.people_said("12", thread, answered=set(), since=SINCE)] == [
        "Is this card next?"]
    assert comments.people_said("12", thread, answered={comments.comment_id(person)},
                                since=SINCE) == []
    reply = said("beeverforge", f"I read your comment.\n\n{comments.MARK}")
    assert comments.people_said("12", [reply], answered=set(), since=SINCE) == [], \
        "the Tech Lead's own reply is never answered"


def test_one_reply_per_comment_through_the_ledger(deployment):
    from beeverforge.memory import store as loop_store

    ref = _queued(deployment)
    tracker = _tracker(deployment)
    tracker.say(ref, "Is this card next?", author=ASKER)
    [first] = answered_whole(deployment, tracker, world=_World().world())
    assert first["state"] == comments.DONE
    assert first["id"] in comments.answered_ids(loop_store.read("acme"))
    comment_watch.forget()
    assert answered_whole(deployment, tracker, world=_World().world()) == []


def _asked_for_the_queue(monkeypatch) -> list[str]:
    asked: list[str] = []
    import beeverforge.product.techlead_asks as asks

    async def fake_ask(world, card, *, by):
        asked.append(card)
        return {"ok": True, "said": "Queued."}

    monkeypatch.setattr(asks, "ask_queue", fake_ask)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    return asked


def _live(project, tracker, words: str) -> comments.World:
    return comments.live_world(project, tracker, reply=lambda prompt, can: (words, ""))


@pytest.fixture
def asked_of_the_model(monkeypatch):
    """What the live world asks of a comment on a held card, and the answer it gets."""
    from beeverforge.adapters.agent import registry
    from beeverforge.contracts.run import AgentRunResult

    asked = SimpleNamespace(prompts=[], says='{"go_on": true}')

    def ask(*, sandbox, workspace, prompt, phase):
        asked.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=asked.says)

    monkeypatch.setattr(registry, "build_asker",
                        lambda project, role="techlead": SimpleNamespace(name="stub", ask=ask))
    return asked


def test_a_question_after_the_ending_is_judged_over_the_reason_the_run_ended(
        deployment, monkeypatch, asked_of_the_model):
    ref = _queued(deployment)
    _refined(deployment, ref)
    tracker = _tracker(deployment)
    reason = endings.streak(endings.history_of(deployment, ref))[0].reason
    tracker.say(ref, "Which spreadsheet is meant here?", author=ASKER)
    asked = _asked_for_the_queue(monkeypatch)
    asked_of_the_model.says = '{"go_on": false}'
    [out] = answered_whole(deployment, tracker, world=_live(deployment, tracker, "You ask which."))

    assert asked == [] and out["outcome"] == "answered", out
    [prompt] = asked_of_the_model.prompts
    assert reason[:40] in prompt and "Which spreadsheet is meant here?" in prompt, prompt


def test_the_live_answer_lifts_a_hold_with_a_comment_after_the_ending(
        deployment, monkeypatch, asked_of_the_model):
    """The live world: a card that needed refinement, a product admin's comment after it — the
    thread is read, the hold seen lifted and the card asked for the queue in their name. Whoever
    may not start work is held in `test_every_act_a_comment_causes_asks_one_rule.py`."""
    ref = _queued(deployment)
    _refined(deployment, ref)
    tracker = _tracker(deployment)
    tracker.say(ref, "Use the spreadsheet in the shared folder.", author=ADMIN)
    asked = _asked_for_the_queue(monkeypatch)
    [out] = answered_whole(deployment, tracker, world=_live(deployment, tracker, "unused"))
    assert asked == [ref] and out["outcome"] == "queued", out
    replies = [c.body for c in tracker.comments(ref) if out["text"] in c.body]
    assert len(replies) == 1


def test_the_card_read_shows_the_tech_leads_reply_as_the_tech_leads():
    from beeverforge.actions.catalog import _people_comments

    thread = [said("ana", "Is this next?"),
              said("beeverforge", f"Yes, it is number 1.\n\n{comments.MARK}",
                   "2026-12-11T11:00:00+00:00"),
              said("beeverforge[bot]", "The job started.", "2026-12-11T12:00:00+00:00")]
    shown = _people_comments(SimpleNamespace(comments=lambda ref: thread), "12")
    assert [(c["role"], c["body"]) for c in shown] == [
        ("person", "Is this next?"), ("techlead", "Yes, it is number 1.")]


def test_a_comment_written_before_the_ending_lifts_nothing(deployment, monkeypatch):
    """Only what a person said AFTER the card's last run ended lifts its hold — the rule the start
    door counts by; an older comment is answered, and the card is not asked for the queue."""
    import time

    ref = _queued(deployment)
    tracker = _tracker(deployment)
    tracker.say(ref, "Use the spreadsheet in the shared folder.", author=ASKER)
    time.sleep(1.1)
    _refined(deployment, ref)
    asked = _asked_for_the_queue(monkeypatch)
    [out] = answered_whole(deployment, tracker, world=_live(
        deployment, tracker, "I read it; nothing changed yet."))
    assert asked == [] and out["outcome"] == "answered", out


# ── the card read says whether its comments are answered ───────────────────────────────────────

@pytest.fixture
def a_product(tmp_path, monkeypatch):
    """`make(rounds=)`: a registered local project with a product role, its board created, and one
    card on it — its ref."""
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    def make(*, rounds: str = "on") -> str:
        registry = ProjectRegistry()
        registry.add(Project(name="acme", repo_path=str(tmp_path), language="en", rounds=rounds,
                             tracker=ProviderRef(kind="local", repo="acme", options={}),
                             product=ProductConfig(docs_repo="acme/docs", admins=["U0ADMIN"])))
        project = registry.get("acme")
        LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
        forget_board()
        return build_tracker(project).create_ticket(title="A monthly report", body="x")

    yield make
    forget_board()


def _card_read(ref: str) -> dict:
    import asyncio

    from beeverforge import actions
    from beeverforge.policy.authz import PRODUCT

    by = actions.Actor(id="U0ADMIN", display="U0ADMIN", via="panel", admin=True,
                       scopes=frozenset({PRODUCT}))
    out = asyncio.run(actions.perform("product_board", by=by, project="acme", card=ref))
    assert out.ok, out.message
    return out.data["card"]


def test_the_card_read_says_its_comments_are_answered_where_the_rounds_run(a_product):
    """The page tells a person "the Tech Lead will answer here" only when the core says so."""
    card = _card_read(a_product())
    assert card["comments_answered"] is True and card["comments"] == [], card


def test_with_the_rounds_off_the_card_read_promises_no_answer(a_product):
    """A project whose rounds another deployment runs, or nobody does: no round answers here."""
    assert _card_read(a_product(rounds="off"))["comments_answered"] is False
    # the pickup is not read (2026-12-13): the round that answers runs wherever the rounds are on
    assert comments.answered_here(SimpleNamespace(enabled=False, rounds="on")) is True
