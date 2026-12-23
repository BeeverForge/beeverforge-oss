"""A refusal that comes AFTER a write says what was written: a batch of cards that stops half way
names the cards in the queue and the one that was not (the acts made stay in the turn's record),
and a question that reached nobody after its card was set aside leaves the skip on the record."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.actions.base import Outcome
from beeverforge.roles import limits, techlead_tools
from beeverforge.runtime.temporal import asks
from tests.a_techlead_session import floor, git_bed  # noqa: F401


def _declines(floor, monkeypatch, *, only: str = ""):
    """The catalogue's own answer for a card the Tech Lead decided not to queue: `ok`, with the
    decision in `data` (`catalog._product_ask_queue`: `done(said, **answer)`)."""
    def perform(desk, name, **params):
        floor.performed.append((name, params))
        if name in ("product_ask_queue", "product_ask_reorder") and (
                not only or params.get("card") == only):
            return Outcome(ok=True, message=f"#{params['card']} needs refinement first.",
                           data={"ok": False, "outcome": "refused", "said": "needs refinement"})
        return Outcome(ok=True, message=f"#{params.get('card')} is in the queue.",
                       data={"ok": True, "outcome": "queued"})

    monkeypatch.setattr(techlead_tools, "_perform", perform)


def test_a_batch_that_stops_half_way_says_which_cards_are_in_the_queue(floor, monkeypatch):
    one = floor.a_card()
    two = floor.a_card("Closing pack: the export names its month")
    _declines(floor, monkeypatch, only=two)
    desk = floor.desk()

    text, refused = floor.call("start", desk, cards=[one, two], why="the main line is repaired")

    assert not refused
    assert "Only some of the cards were queued" in text
    assert f"#{two} was NOT queued" in text and "Nothing was changed" not in text
    assert [(a.on, a.written) for a in desk.acts()] == [(f"#{one}", True), (f"#{two}", False)]
    assert [r["card"] for r in limits.rows(desk)] == [one]


def test_a_question_that_reached_nobody_after_the_lane_was_freed_leaves_the_skip_on_the_record(
        floor, monkeypatch):
    card = floor.a_card()
    floor.parked(card)
    monkeypatch.setattr(techlead_tools, "_put_to_a_person", lambda desk, ref, words:
                        SimpleNamespace(outcome=asks.NOBODY, degraded="nobody to ask", note=""))
    desk = floor.desk()

    text, refused = floor.call("ask_person", desk, number=card, question="Which limit?",
                               you_would_pick="ten")

    assert refused and "reached nobody" in text
    assert [r["act"] for r in limits.rows(desk, card)] == ["put_aside"]
    assert floor.acts("skip")
