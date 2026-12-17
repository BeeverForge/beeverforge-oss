"""The Tech Lead answering a comment sees the card the comment is on: its title, its text, its
column and its state.

SEEN ON A LIVE CHECK: a person asked on a card "is the export described here a CSV?", and the Tech
Lead answered that it could not see the card's description. It was asked about the comment alone:
the prompt named the card by its number and carried nothing of it.

THE RULE, held here: the prompt of a reply carries the card as the product owner's own reading of a
card has it (`product.model._card`, `_what_it_says`: the text whole, without a sentence a person's
decision replaced), fenced as data; the card's state is the platform's one reading of it
(`card_state.said`). A card that could not be read is said to be so, and the answer goes out.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.runtime import card_state
from beeverforge.techlead import comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    _queued,
    _tracker,
    deployment,
)
from tests.test_a_persons_comment_starts_its_own_answer import answered_whole

TEXT = "## Objective\nExport the monthly invoices as a CSV, one row per invoice line.\n"


def _live(project, tracker, prompts: list[str]) -> comments.World:
    def reply(prompt, can):
        prompts.append(prompt)
        return "It is a CSV, one row per invoice line.", ""

    return comments.live_world(project, tracker, reply=reply)


def test_the_reply_is_asked_with_the_cards_title_text_column_and_state(deployment, monkeypatch):
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    tracker = _tracker(deployment)
    ref = tracker.create_ticket(title="Export the invoices", body=TEXT,
                                requester=ASKER).lstrip("#")
    tracker.say(ref, "Is the export described here a CSV?", author=ASKER)
    prompts: list[str] = []

    [out] = answered_whole(deployment, tracker, world=_live(deployment, tracker, prompts))

    assert out["outcome"] == "answered", out
    [prompt] = prompts
    assert "Title: Export the invoices" in prompt
    assert "one row per invoice line" in prompt, "the card's text is not in the prompt"
    assert "Column:" in prompt and "State: open" in prompt
    said = card_state.said(card_state.of(deployment, ref), language="en")
    assert f"Now: {said}" in prompt
    assert prompt.index("<<<CARD") < prompt.index("one row per invoice line") < prompt.index(
        "CARD>>>"), "the card's text is fenced as data"


def test_a_card_in_the_queue_is_seen_in_its_column(deployment, monkeypatch):
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    ref = _queued(deployment)
    tracker = _tracker(deployment)
    tracker.say(ref, "When does this start?", author=ASKER)
    prompts: list[str] = []

    answered_whole(deployment, tracker, world=_live(deployment, tracker, prompts))

    [prompt] = prompts
    assert "Column: TO-DO" in prompt, prompt


def test_the_cards_text_is_the_product_owners_reading_whole(deployment, monkeypatch):
    """No bound of its own: the product owner reads a card's text whole, and so does this."""
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    tracker = _tracker(deployment)
    long = TEXT + "".join(f"- rule {n}: a line of the pricing rules\n" for n in range(400))
    ref = tracker.create_ticket(title="Long card", body=long, requester=ASKER).lstrip("#")
    tracker.say(ref, "Does rule 399 apply to refunds?", author=ASKER)
    prompts: list[str] = []

    answered_whole(deployment, tracker, world=_live(deployment, tracker, prompts))

    assert "- rule 399: a line of the pricing rules" in prompts[0]


def test_a_card_that_could_not_be_read_is_said_and_the_answer_still_goes_out(
        deployment, monkeypatch, caplog):
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    tracker = _tracker(deployment)
    ref = tracker.create_ticket(title="Export the invoices", body=TEXT,
                                requester=ASKER).lstrip("#")
    tracker.say(ref, "Is the export a CSV?", author=ASKER)
    prompts: list[str] = []
    world = _live(deployment, tracker, prompts)
    real = tracker.get_ticket

    def unreadable(card):
        if str(card).lstrip("#") == ref:
            raise OSError("the tracker did not answer")
        return real(card)

    monkeypatch.setattr(tracker, "get_ticket", unreadable)
    with caplog.at_level("WARNING"):
        [out] = answered_whole(deployment, tracker, world=world)

    assert out["outcome"] == "answered"
    assert "could not be read just now — say so rather than guess" in prompts[0]
    assert "BEEVERFORGE_TL_COMMENT_CARD_UNREAD" in caplog.text


def test_a_world_without_a_reader_asks_as_before():
    """A test's world, or a front end's, that reads no card: the prompt says nothing was read."""
    prompts: list[str] = []
    world = comments.World(
        state_of=lambda card: SimpleNamespace(kind=card_state.NOT_STARTED),
        lifted=lambda card, pending: False,
        reply=lambda prompt, can: (prompts.append(prompt), ("Fine.", ""))[1])
    pending = comments.Pending(card="9", id="c9", author=ASKER, body="Is this next?", at="")
    comments.reply_to(SimpleNamespace(name="acme", language="en"), world, pending)
    assert "could not be read just now" in prompts[0]
