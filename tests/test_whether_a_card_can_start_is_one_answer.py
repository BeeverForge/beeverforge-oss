"""Whether a card can start now is ONE answer, and every surface that says "ready" says it.

WHAT HAPPENED. A selection said in words ("every ready card whose waits are delivered, at the end")
listed four cards the board itself showed as not ready — two of them refused by the start check
minutes before, for a question their text leaves open — and they were refused only after the yes.
Asked what still needed an approval, the product owner read eighteen cards as ready to approve, and
five of them could not start: refused by the start check, awaiting refinement, a wait that names no
card. Each surface read "ready" its own way, and none read what the factory had recorded.

THE RULES.
  1. One function says whether a card can start now and every reason it does not, from the board
     and the card's record (`runtime/startable.py`).
  2. A proposal lists a card that cannot start apart, with its reason, before the yes; the others
     still go. Only a wait for a card lets a card go in the queue.
  3. `board.md`'s cards ready to approve, the board page and the queue's numbers say the same.
  4. A refusal of another text, or one taken in shadow, holds nothing; a record that could not be
     read is not known, never "nothing holds it".
"""
# ruff: noqa: F811 — `deployment` and friends are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import contract
from beeverforge.product.board import forget_board
from beeverforge.runtime import endings, ready, startable
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    _board,
    _refined,
    _tracker,
    deployment,
)
from tests.test_a_person_queues_exactly_the_cards_they_name import _card, _said
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import (  # noqa: F401
    QUEUE,
    _nothing_staged,
    _staged,
    cards,
)
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import (
    ready as start_check,  # noqa: F401
)

QUESTION = "Which currency are the monthly totals in?"


def _refuse(project, ref: str, *, shadow: bool = False, digest: str | None = None) -> None:
    """The start check refused `ref` as it reads now, for a question its text leaves open."""
    card = _tracker(project).get_ticket(ref)
    asked = contract.Missing(needed=f"an answer to: {QUESTION}", kind=contract.UNCLEAR,
                             what=(("question", QUESTION),))
    ready.record(project, ready.Verdict(
        card=ref, digest=endings.digest(card) if digest is None else digest, ready=False,
        kind=ready.CONTRACT, missing=(asked.as_dict(),), said=contract.sentence([asked], "en"),
        shadow=shadow))


def _awaiting(project, title: str) -> str:
    ref = _card(project, title, column=QUEUE)
    _refined(project, ref)
    forget_board()
    return ref


# ── 1. the proposal ────────────────────────────────────────────────────────────────────────────

def test_a_selection_in_words_lists_apart_what_cannot_start_and_queues_the_rest(
        deployment, cards, start_check):
    free = _card(deployment, "Free to start")
    refused = _card(deployment, "Refused by the start check")
    _refuse(deployment, refused)
    refined = _awaiting(deployment, "Awaiting refinement")

    said = _said(deployment, "every ready card whose waits are delivered, at the end",
                 "These.\n[[FILA: todos; esperas entregues; no fim]]")

    assert _staged(deployment)["numbers"] == [free], said
    question = said.index("spends money")
    assert -1 < said.index(f"#{refused}") < question and QUESTION in said, said
    assert -1 < said.index(f"#{refined}") < question, said
    assert "awaiting refinement" in said, said


def test_a_card_a_person_names_that_cannot_start_is_said_with_why_and_the_others_go(
        deployment, cards, start_check):
    free = _card(deployment, "Free to start")
    refused = _card(deployment, "Refused by the start check")
    _refuse(deployment, refused)

    said = _said(deployment, "queue both", f"Ok.\n[[FILA: {refused}, {free}; no fim]]")

    assert _staged(deployment)["numbers"] == [free], said
    assert f"#{refused}" in said and QUESTION in said, said
    assert said.index(QUESTION) < said.index("spends money"), said


@pytest.mark.parametrize("how", ["another-text", "shadow"])
def test_a_refusal_of_another_text_or_taken_in_shadow_holds_nothing(deployment, cards,
                                                                    start_check, how):
    refused = _card(deployment, "Refused once")
    _refuse(deployment, refused, shadow=how == "shadow",
            digest="0" * 24 if how == "another-text" else None)

    said = _said(deployment, "queue it", f"Ok.\n[[FILA: {refused}; no fim]]")

    assert _staged(deployment)["numbers"] == [refused], said
    assert QUESTION not in said, said


# ── 2. board.md, the board page, the queue ─────────────────────────────────────────────────────

def test_the_roles_board_never_lists_as_ready_to_approve_a_card_that_cannot_start(
        deployment, cards):
    from beeverforge.product.model import _board_of, _render_board

    free = _card(deployment, "Free to start")
    refused = _card(deployment, "Refused by the start check")
    _refuse(deployment, refused)
    refined = _awaiting(deployment, "Awaiting refinement")
    words = _card(deployment, "Waits in words", waits="'the list of the third card'")
    model = SimpleNamespace(gaps=[], key="acme", members=["acme"], history={}, now={})
    model.history["acme"] = {"board": _board_of(deployment, model)}
    text = _render_board(model, SimpleNamespace(requester=lambda who: who))

    def part(name: str) -> str:
        return text.split(f"#### {name}", 1)[1].split("####", 1)[0] if f"#### {name}" in text \
            else ""

    ready_ones, not_ready = part("Ready, and not approved"), part("Not ready")
    for held in (refused, refined, words):
        assert f"#{held} " not in ready_ones, ready_ones
        assert f"#{held} " in not_ready, not_ready
    assert QUESTION in not_ready and "awaiting refinement" in not_ready, not_ready
    assert f"#{free} " not in not_ready


def test_the_board_page_says_the_same(deployment, cards):
    from beeverforge.product import board_view

    refused = _card(deployment, "Refused by the start check")
    _refuse(deployment, refused)
    refined = _awaiting(deployment, "Awaiting refinement")

    board = board_view.product_board(deployment, language="en")

    at = {c["ref"]: c for c in board["columns"]["backlog"]}
    assert at[refused]["ready"] is False and QUESTION in at[refused]["reason"], at[refused]
    assert at[refined]["ready"] is False and "awaiting refinement" in at[refined]["reason"]


def test_a_queued_card_the_start_doors_will_turn_away_has_no_number(deployment, cards):
    from beeverforge.product.model import _queue_lines, _queue_of
    from beeverforge.techlead import sight

    queued, _one = cards
    _refuse(deployment, queued[0])

    found = sight.queue(deployment, from_the_board=True)

    assert found.place(queued[0]).position is None
    assert QUESTION in found.place(queued[0]).turned_away
    assert found.place(queued[1]).position == 1
    lines = "\n".join(_queue_lines({"queue": _queue_of(deployment, SimpleNamespace(gaps=[]),
                                                       found)}))
    assert f"#{queued[0]}" in lines and "it has no number" in lines, lines
    told = sight.render_queue(found.cards, {}, places=found.places)
    [line] = [x for x in told.splitlines() if x.startswith(f"- #{queued[0]} ")]
    assert "it has no number" in line and "ready to start" not in line, line


# ── 3. the one function ────────────────────────────────────────────────────────────────────────

def _reading(**over) -> startable.Reading:
    return startable.Reading(**over)


def test_only_a_wait_for_a_card_lets_a_card_into_the_queue():
    waits = startable.judge("7", _reading(waits={"7": (["#3"], [])}))
    assert not waits.can and waits.queueable and "#3" in waits.said()

    for reading in (_reading(waits={"7": ([], ["the list"])}),
                    _reading(circles={"7": ["#7", "#8", "#7"]}),
                    _reading(fronts={"7": "The export"}),
                    _reading(questions={"7": "room:1"}),
                    _reading(vague={"7"}), _reading(persons={"7"}),
                    _reading(checked={"7": SimpleNamespace(reason="no check can prove it")})):
        found = startable.judge("7", reading)
        assert not found.can and not found.queueable and found.said(), reading


def test_a_record_that_could_not_be_read_is_not_known_never_free():
    found = startable.judge("7", _reading(awaiting=None))
    assert not found.can and found.unknown == ("record",)
    assert startable.judge("7", _reading()).can


# the check's own words are quoted only in their language, else said to be on the card
# (`test_the_reason_a_card_cannot_start_is_said_in_the_persons_language.py`)
@pytest.mark.parametrize("language, words, quoted", [
    ("en", "the start check", True), ("pt-BR", "checagem de início", False)])
def test_a_refusal_is_said_in_the_readers_language(language, words, quoted):
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    lacks = "the export format is not written on the card"
    card = parse_ticket_body(id="7", title="t", body="## Objective\n\nx", repo="")
    verdict = ready.Verdict(card="7", digest=endings.digest(card), ready=False, said=lacks,
                            at="2026-01-02T03:04:05+00:00")
    found = startable.judge("7", _reading(cards={"7": card}, refusals={"7": verdict}),
                            language=language)
    assert [w.kind for w in found.whys] == [startable.REFUSED]
    assert words in found.said() and "2026-01-02" in found.said()
    assert (lacks in found.said()) is quoted, found.said()


# ── a refusal is never said to stand because the text is unchanged ───────────────────────────────

def _refused_at_commit_a():
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    card = parse_ticket_body(id="7", title="t", body="## Objective\n\nx", repo="")
    verdict = ready.Verdict(card="7", digest=endings.digest(card), ready=False,
                            code_commit="A", context_commit="C1", said="no plan",
                            at="2026-12-21T03:04:05+00:00")
    return card, verdict


@pytest.mark.parametrize("language,asks_again", [
    ("en", "Once its text, the main line, its documents or what was said on it changes, that "
           "refusal no longer stands"),
    ("pt-BR", "Quando mudar o texto dele, a linha principal, os documentos dele ou o que foi dito "
              "nele, essa recusa deixa de valer")])
def test_a_refusal_at_one_commit_for_a_card_unchanged_is_not_said_to_stand_as_if_final(
        language, asks_again):
    """Client feedback: "refused, and its text has not changed since" was read as the factory
    ignoring the code and the dependencies that reached main since — which the check reads too
    (`Verdict.valid_for`). The sentence is true of every card refused, in the queue and out of it, reads
    nothing, and says when the refusal no longer stands — never that the card is checked again by
    itself, which is so in the queue alone (`test_a_refused_card_can_be_asked_for_again_once_what_it_was_refused_for_moved`)."""
    card, verdict = _refused_at_commit_a()

    found = startable.judge("7", _reading(cards={"7": card}, refusals={"7": verdict}),
                            language=language)

    assert [w.kind for w in found.whys] == [startable.REFUSED]
    said = found.said()
    assert asks_again in said and "2026-12-21" in said, said
    assert "not changed" not in said and "não mudou" not in said, said


def test_a_panel_read_of_a_refused_card_asks_no_forge_and_no_git(monkeypatch):
    """The panel reads the queue on every look: what is said of a refusal costs no sync, no
    checkout and no call to the forge."""
    import subprocess

    from beeverforge.runtime import builders_reach, repo_cache

    card, verdict = _refused_at_commit_a()
    calls: list[str] = []

    def no(name):
        def called(*a, **k):
            calls.append(name)
            raise AssertionError(f"{name} was asked on a panel read")
        return called

    monkeypatch.setattr(builders_reach, "served_checkout", no("served_checkout"))
    monkeypatch.setattr(repo_cache.RepoCache, "sync", no("RepoCache.sync"))
    monkeypatch.setattr(subprocess, "run", no("git"))

    found = startable.judge("7", _reading(cards={"7": card}, refusals={"7": verdict}))

    assert [w.kind for w in found.whys] == [startable.REFUSED] and calls == []
