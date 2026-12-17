"""A queue proposal adds to the queue: it is not cut at five, it never reorders what was authorised, and
a question about the queue is answered, never turned into a proposal.

WHAT HAPPENED. A backlog of about 175 cards was proposed five at a time, for a day, each proposal mixed
with cards already authorised and in another order — and its yes put the five above them. Independently,
the queue every surface reads stopped at its fortieth card: one past it had no place, and was said not
to be there. And "what is still to be approved?" was answered with one more proposal.

THE RULES.
  1. The proposal is made of cards not yet authorised; its yes appends them, and the cards already in
     the queue keep their order.
  2. It is as long as one yes holds, and says how many ready cards it leaves out and how to have them.
  3. The queue has no length past which a card is not there: the board, the Tech Lead and the product
     owner role say the same order and the same totals.
  4. A question about the queue reaches the role, which is told three lists apart — authorised, ready and
     not approved, not ready or not checked — with their totals.
"""
# ruff: noqa: F811 — `deployment` and friends are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import acts, staging
from beeverforge.product.board import forget_board
from beeverforge.product.intents import match_intent
from beeverforge.product.module import ProductModule
from beeverforge.product.queue import PROPOSED_AT_ONCE
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    _board,
    _tracker,
    deployment,
)
from tests.test_a_person_queues_exactly_the_cards_they_name import READY, _card
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import (  # noqa: F401
    KEY,
    QUEUE,
    _asked,
    _column_order,
    _nothing_staged,
    _refs,
    _Role,
    _staged,
    _yes,
    cards,
    ready,
)


@pytest.fixture
def proposes(monkeypatch):
    """The model that orders the proposal answers with every candidate it was given, the last one
    first; what it was asked is kept."""
    import re

    prompts: list[str] = []

    class _Model:
        def ask_json(self, *, prompt, **_kw):
            prompts.append(prompt)
            listed = prompt.split("## Candidates", 1)[1].split("\n## ", 1)[0]
            refs = re.findall(r"^- #(\d+):", listed, re.MULTILINE)
            return {"items": [{"ticket": r, "why": "it is owed"} for r in reversed(refs)],
                    "held_back": [], "note": ""}

    monkeypatch.setattr(_Role, "_role", lambda self: _Model(), raising=False)
    monkeypatch.setattr(_Role, "_workspace", lambda self: (None, None), raising=False)
    return prompts


def _many(project, n: int, *, column: str = "", first: int = 1) -> list[str]:
    tracker, board = _tracker(project), _board(project)
    refs = [tracker.create_ticket(title=f"Card {i}", body=READY).lstrip("#")
            for i in range(first, first + n)]
    for ref in refs if column else ():
        assert board.set_column(issue=ref, issue_url="", name=column)
    forget_board()
    return refs


# ── 1. and 2. the proposal ─────────────────────────────────────────────────────────────────────

def test_ten_cards_added_to_five_keep_the_order_of_the_five(deployment, ready, proposes):
    five = _many(deployment, 5, column=QUEUE)
    ten = _many(deployment, 10, first=6)

    said = _asked(deployment, "let us go on with the work", "Ok.\n[[FILA]]")
    assert _staged(deployment)["numbers"] == ten[::-1], said
    reply = _yes(deployment)

    assert _column_order(deployment, QUEUE) == [*five, *ten[::-1]]
    assert f"The queue now, in the order the cards start: {_refs(*five, *ten[::-1])}." in reply, reply
    assert "starts with the first" not in reply, reply


def test_a_card_already_authorised_is_never_proposed_again(deployment, ready, proposes):
    queued = _many(deployment, 3, column=QUEUE)
    new = _many(deployment, 2, first=4)

    _asked(deployment, "let us go on with the work", "Ok.\n[[FILA]]")

    candidates = proposes[0].split("## Candidates", 1)[1]
    assert not any(f"- #{r}:" in candidates for r in queued), candidates
    assert _staged(deployment)["numbers"] == new[::-1]
    assert _refs(*queued).replace(", ", " · ").split(" · ")[0] in proposes[0].splitlines()[0]


def test_a_queue_staged_before_this_rule_does_not_move_the_cards_already_there(deployment, ready):
    """An entry of the version before holds queued cards too: its yes adds the new one alone."""
    queued = _many(deployment, 3, column=QUEUE)
    [new] = _many(deployment, 1, first=4)
    staging.remember(KEY, {"kind": "queue", "channel": "", "numbers": [queued[2], new, queued[0]]},
                     project=deployment)

    _yes(deployment)

    assert _column_order(deployment, QUEUE) == [*queued, new]


def test_a_proposal_past_one_yes_says_the_total_and_how_to_have_the_rest(deployment, ready, proposes):
    total = PROPOSED_AT_ONCE + 43
    _many(deployment, total)

    said = _asked(deployment, "let us go on with the work", "Ok.\n[[FILA]]")

    assert len(_staged(deployment)["numbers"]) == PROPOSED_AT_ONCE > 5
    assert f"{PROPOSED_AT_ONCE} of the {total} cards" in said and "43" in said, said
    assert "all of them" in said, said


def test_every_ready_card_can_be_proposed_however_many_there_are(deployment, ready, proposes):
    """The model was shown the first forty alone, so the forty-first could never be proposed."""
    refs = _many(deployment, 45)

    _asked(deployment, "let us go on with the work", "Ok.\n[[FILA]]")

    assert all(f"- #{r}: " in proposes[0] for r in refs)
    assert _staged(deployment)["numbers"][0] == refs[-1], "the last candidate was not proposable"


def test_a_queue_that_cannot_be_read_first_is_not_written_over(deployment, ready, monkeypatch):
    """WHICH CARD IS LAST IS NOT KNOWN: the card is queued, nothing is put above the others, and the
    reply does not say that its place was kept."""
    from beeverforge.adapters.board.local import LocalBoard

    queued = _many(deployment, 2, column=QUEUE)
    [new] = _many(deployment, 1, first=3)
    staging.remember(KEY, {"kind": "queue", "channel": "", "numbers": [new]}, project=deployment)
    real = LocalBoard.items_in_status

    def _fails(self, name):
        if name == QUEUE:
            raise RuntimeError("429")
        return real(self, name)

    monkeypatch.setattr(LocalBoard, "items_in_status", _fails)
    reply = _yes(deployment)
    monkeypatch.setattr(LocalBoard, "items_in_status", real)

    assert _column_order(deployment, QUEUE) == [*queued, new]
    assert f"#{new}" in reply and "could not read it again" in reply, reply


# ── 3. the queue has no length ─────────────────────────────────────────────────────────────────

@pytest.fixture
def with_checks(monkeypatch):
    """The project's checks can be read, so a card the start check clears is judged."""
    from beeverforge.techlead import sight

    monkeypatch.setattr(sight, "_manifest_of", lambda project: SimpleNamespace(
        validation={"test": "pytest"}, components={}))


@pytest.fixture
def a_long_board(deployment):
    """Forty-five cards authorised, ninety not, as a large backlog has them."""
    queued = _many(deployment, 45, column=QUEUE)
    return queued, _many(deployment, 90, first=46)


def test_a_card_past_the_fortieth_has_its_place_on_every_surface(deployment, a_long_board,
                                                                 with_checks):
    from beeverforge.product import board_view
    from beeverforge.product.model import _board_of, _render_board
    from beeverforge.techlead import sight

    queued, backlog = a_long_board
    found = sight.queue(deployment, tracker=_tracker(deployment))
    assert [str(c.id).lstrip("#") for c in found.cards] == queued and found.why == "", found.why

    page = board_view.product_board(deployment, jobs=[], language="en")
    on_the_page = {c["ref"]: c["position"] for c in page["columns"]["todo"]}
    model = SimpleNamespace(gaps=[], key="acme", members=["acme"], history={}, now={})
    model.history["acme"] = {"board": _board_of(deployment, model)}
    text = _render_board(model, SimpleNamespace(requester=lambda who: who))

    for at, ref in enumerate(queued, start=1):
        assert found.place(ref).position == on_the_page[ref] == at
        assert f"- No. {at}: #{ref} " in text
    assert page["counts"]["todo"] == 45 and "45 cards are authorised" in text, text[:3000]
    last = backlog[-1]
    ready_on_the_page = {c["ref"] for c in page["columns"]["backlog"] if c["ready"]}
    listed = text.split("#### Ready, and not approved", 1)[1].split("####", 1)[0]
    assert ready_on_the_page == set(backlog) and f"#{last} " in listed and "(90)" in listed, listed


def test_the_queue_is_read_from_the_tracker_for_the_cards_that_start_next_alone(deployment,
                                                                                a_long_board):
    """What a long queue costs: one tracker read a card for the first of it, the rest from the board
    read it was found with."""
    from beeverforge.techlead import sight

    real, asked = _tracker(deployment), []
    tracker = SimpleNamespace(get_ticket=lambda ref: (asked.append(ref), real.get_ticket(ref))[1])

    sight.queue(deployment, tracker=tracker)

    assert len(asked) == sight.QUEUE_CAP


# ── 4. a question is answered ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "o que entra agora?", "o que entra na fila agora?", "próximos da fila?", "what's next in the queue?",
    "próximas a entrar em todo: quais ainda precisam da minha aprovação?",
    "next up in the queue?"])
def test_a_question_about_the_queue_is_not_the_shortcut_to_a_proposal(text):
    found = match_intent(text)

    assert found is None or found[0] != "queue", text


@pytest.mark.parametrize("text", [
    "monta a fila agora", "sugere a próxima sequência", "propose the next queue",
    "suggest the queue now", "pode começar?", "can we start?"])
def test_asking_for_a_proposal_or_to_start_still_is(text):
    assert match_intent(text) == ("queue", {}), text


def test_a_question_answered_by_the_role_stages_nothing(deployment, cards, ready, monkeypatch):
    def _never(self, **_kw):
        raise AssertionError("a question was answered with a proposal")

    monkeypatch.setattr(ProductModule, "propose_queue", _never)

    said = _asked(deployment, "what's next in the queue?", "#1 starts next; nothing waits for you.")

    assert said == "#1 starts next; nothing waits for you." and _staged(deployment) is None


def test_the_role_is_told_that_a_question_gets_no_marker_and_where_the_three_lists_are():
    told = acts.procedure("queue")

    assert "A QUESTION IS ANSWERED, NEVER TURNED INTO A PROPOSAL" in told and "`board.md`" in told
    line = next(x for x in acts.grammar("facts").splitlines() if "`queue`" in x)
    assert "NOT a question" in line


def test_the_roles_board_says_what_is_authorised_what_is_not_and_what_could_not_be_checked(
        deployment, cards, monkeypatch):
    from beeverforge.product.model import _board_of, _render_board
    from beeverforge.techlead import sight

    queued, vague = cards
    free = _card(deployment, "Free")
    waits = _card(deployment, "Waits", waits=f"'#{queued[0]}'")
    unknown = _card(deployment, "Unknown")
    real = sight.judge

    def _one_not_judged(project, found, *, judged=None, **kw):
        out = real(project, found, judged=judged, **kw)
        judged.update({str(c.id).lstrip("#") for c in found} - {unknown})
        judged.discard(unknown)
        return out

    monkeypatch.setattr(sight, "judge", _one_not_judged)
    model = SimpleNamespace(gaps=[], key="acme", members=["acme"], history={}, now={})
    model.history["acme"] = {"board": _board_of(deployment, model)}
    text = _render_board(model, SimpleNamespace(requester=lambda who: who))

    def part(name: str) -> str:
        return text.split(f"#### {name}", 1)[1].split("###", 1)[0]

    assert "4 cards are authorised" in text
    assert f"#{free} " in part("Ready, and not approved") and "(2)" in part("Ready, and not approved")
    assert f"#{waits} — Waits: once queued it waits for #{queued[0]}" in part("Ready, and not approved")
    assert f"#{vague} " in part("Not ready"), part("Not ready")
    assert f"#{unknown} " in part("Could not be checked")


def test_a_start_check_that_does_not_run_is_never_a_ready_card(deployment, cards, monkeypatch):
    from beeverforge.product.model import _board_of, _render_board
    from beeverforge.techlead import sight

    def _broken(*_a, **_kw):
        raise RuntimeError("no checkout")

    monkeypatch.setattr(sight, "checked", _broken)
    model = SimpleNamespace(gaps=[], key="acme", members=["acme"], history={}, now={})
    model.history["acme"] = {"board": _board_of(deployment, model)}
    text = _render_board(model, SimpleNamespace(requester=lambda who: who))

    assert any("could not be checked" in g for g in model.gaps), model.gaps
    assert "#### Ready" not in text and "Nothing in the backlog" not in text, text
