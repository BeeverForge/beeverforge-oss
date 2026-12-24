"""`start` queues cards through the catalogue's `product_ask_queue`, which answers `ok` whatever the
Tech Lead decided and carries the decision in its data. A card that was not queued is not said to
be, nothing is written on it, and no try is spent; and a batch that stops half way says which cards
are in the queue and which are not (the acts already made stay in the turn's record)."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

from beeverforge.actions.base import Outcome
from beeverforge.roles import limits, techlead_tools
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


def test_a_card_the_tech_lead_declined_to_queue_is_refused_written_nowhere_and_costs_nothing(
        floor, monkeypatch):
    card = floor.a_card()
    floor.parked(card)
    _declines(floor, monkeypatch)
    desk = floor.desk()

    text, refused = floor.call("start", desk, cards=[card], why="its cause is gone")

    assert refused and "did not do `product_ask_queue`" in text and "Nothing was changed" in text
    said = [c.body for c in desk.module(fresh=True)._tracker().comments(card, limit=30) or []]
    assert not any("I put this card in the queue" in b for b in said)
    assert limits.rows(desk, card) == [] and limits.tries_today(desk, card) == 0


#: the catalogue's own act, taken before the bed replaces it
REAL = techlead_tools._perform


def test_a_card_the_real_catalogue_act_did_not_queue_is_not_said_to_be(floor, monkeypatch):
    """Against the catalogue's real `product_ask_queue`: a card that does not stand in the backlog
    is not queued, whatever the act's own `ok` says."""
    card = floor.a_card()
    board = floor.session.desk().module(fresh=True)._board()
    assert board.set_column(issue=f"#{card}", issue_url="", name="In progress")
    answers = []

    def perform(desk, name, **params):
        answers.append(REAL(desk, name, **params))
        return answers[-1]

    monkeypatch.setattr(techlead_tools, "_perform", perform)
    desk = floor.desk()

    text, refused = floor.call("start", desk, cards=[card], why="its cause is gone")

    assert answers and answers[0].data.get("ok") is False, "the real act did not decline it"
    assert refused and "Nothing was changed" in text
    said = [c.body for c in desk.module(fresh=True)._tracker().comments(card, limit=30) or []]
    assert not any("I put this card in the queue" in s for s in said)
    assert limits.rows(desk, card) == []
