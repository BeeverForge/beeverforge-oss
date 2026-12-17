"""A person allowed to accept that a card is verified by hand says so in the conversation, and it is
recorded on the card — who and when, once.

SEEN ON A DEPLOYMENT: a card with a criterion a person verifies was held at its start until
somebody accepted that. Its requester said they accepted in the product owner's conversation,
and nothing could record it: the question is staged only for a card the product owner has just
written itself. So the product owner asked again, and again.

THE RULE:
  * the requester's "I accept" about such a card (`[[ACEITE: #N]]`, the act a person's yes about a
    card already is) stages the acceptance for their one yes, whoever wrote the card;
  * the yes writes `manual_verify_accepted_by` and `manual_verify_accepted_at` on the card, once:
    a card already accepted is said to be so, and nothing is written again;
  * anybody else is told who may, and nothing is staged.

ONE MESSAGE THAT ACCEPTS AND ASKS TO QUEUE (seen live): the acceptance was staged alone while the
reply promised the queue too, and the card was not queued. What a proposal SAYS it does and what
its yes WRITES are the same set:
  * "I accept, then put it in the queue" is ONE proposal of two writes, the acceptance first;
    one yes writes both, the queue by the person who said yes;
  * an acceptance alone queues nothing;
  * a queue that cannot be staged with it is named as not done, with why, and never promised;
  * a card the person did not ask to queue is never queued.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.product import readiness
from tests.test_the_requester_asks_for_another_pass import (  # noqa: F401
    ASKER,
    KEY,
    STRANGER,
    board,
    deployment,
    tracker,
)

CRITERION = "The printed report reads well on paper"
BODY = ("---\n"
        f"requester: \"{ASKER}\"\n"
        "manual_verify: true\n"
        "proves_with: [\"manual-verify\"]\n"
        "---\n"
        "## Objective\n\nA printable report of the month\n\n"
        f"## Acceptance criteria\n\n- {CRITERION}\n")
PLAIN = ("---\n"
         f"requester: \"{ASKER}\"\n"
         "proves_with: [\"test\"]\n"
         "---\n"
         "## Objective\n\nAnother\n\n## Acceptance criteria\n\n- It works\n")
SAYS = "Noted — you will check the printout yourself."


class _Role:
    """The product role's reading of the message, scripted: the person's yes about the card."""

    def __init__(self, module, *, card: str) -> None:
        self.module, self.card = module, card

    def __getattr__(self, name):
        return getattr(self.module, name)

    def context(self):
        return SimpleNamespace(available=True, reason="")

    def settle_acceptance(self, text, **_):
        return None

    def close_decisions_answered(self, **_):
        return 0

    def confirmed(self, reply, *, proposal):
        return "neither"

    def claims_what_was_not_written(self, reply, **_):
        # SCRIPTED TOO: "Noted" reads as a claim of a write, and the real judge would stage the
        # role's prompt for a model under the working directory
        return "neither"

    def answer(self, question, **_):
        from beeverforge.product.role import ProductAnswer

        return ProductAnswer(ok=True, text=SAYS, gesture="accept", gesture_card=self.card)


def _held(tracker, board, *, column: str = "TO-DO") -> str:
    """A card the product owner did not write, held at its start for a person's acceptance."""
    ref = tracker.create_ticket(title="The monthly report", body=BODY, requester=ASKER)
    board.set_column(issue=ref, issue_url="", name=column)
    return ref.lstrip("#")


def _say(project, ref: str, text: str, *, who: str = ASKER) -> str:
    from beeverforge.product.module import ProductModule
    from tests.the_chat_turn import chat_turn

    return str(chat_turn(project, text=text, user=who, thread=KEY,
                         module=_Role(ProductModule(project, via="panel"), card=ref)))


def _staged(project, who: str = ASKER):
    return pc.find_waiting(KEY, KEY, project=project, person=who)[1]


def test_THE_DEFECT_the_requesters_word_is_recorded_on_a_card_nobody_here_wrote(
        deployment, tracker, board):
    ref = _held(tracker, board)
    assert readiness._manual(tracker.get_ticket(ref)) == (CRITERION,), "the card is not held"

    asked = _say(deployment, ref, "I accept: I will check the printout myself.")

    staged = _staged(deployment)
    assert staged is not None and staged["kind"] == "manual_verify", asked
    assert staged["card"].lstrip("#") == ref and staged["criteria"] == [CRITERION]
    assert CRITERION in asked

    said = _say(deployment, ref, "yes")

    card = tracker.get_ticket(ref)
    assert card.manual_verify_accepted_by == ASKER, said
    assert str(card.manual_verify_accepted_at or "").startswith("20"), "when is not recorded"
    assert readiness._manual(card) == (), "the card is still held at its start"
    assert _staged(deployment) is None


def test_the_acceptance_is_written_once(deployment, tracker, board):
    ref = _held(tracker, board)
    _say(deployment, ref, "I accept.")
    _say(deployment, ref, "yes")
    once = tracker.get_ticket(ref).raw

    again = _say(deployment, ref, "I accept.")

    assert tracker.get_ticket(ref).raw == once, "the acceptance was written twice"
    assert _staged(deployment) is None and "already" in again, again


def test_somebody_who_did_not_ask_for_the_card_is_told_who_may(deployment, tracker, board):
    ref = _held(tracker, board)

    said = _say(deployment, ref, "I accept.", who=STRANGER)

    assert _staged(deployment, STRANGER) is None
    assert "Only the person who asked for this work" in said, said
    assert tracker.get_ticket(ref).manual_verify_accepted_by is None


def test_the_written_acceptance_says_who_and_when_and_is_never_written_over():
    body = "---\nmanual_verify: true\n---\n## Objective\n\nx\n"

    once = readiness.accept_manual_verify(body, "ana", at="2026-12-15T10:00:00Z")

    assert 'manual_verify_accepted_by: "ana"' in once
    assert 'manual_verify_accepted_at: "2026-12-15T10:00:00Z"' in once
    assert readiness.accept_manual_verify(once, "rui", at="2026-12-16T10:00:00Z") == once


# ── the queue asked in the same message ────────────────────────────────────────────────────────

ACCEPT_AND_QUEUE = "I accept checking the printout myself. Then put #{ref} in the queue."


class _Promises(_Role):
    """A role whose reply promises the queue, with or without the marker that would stage it."""

    def __init__(self, module, *, card: str, marker: bool = True, who_asked: str = "",
                 too: str = "") -> None:
        super().__init__(module, card=card)
        self.marker, self.asked, self.too = marker, who_asked or card, too

    def answer(self, question, **_):
        from beeverforge.product.role import read_answer

        said = (f"Noted. I will record your acceptance on #{self.card} and then put "
                f"#{self.asked} in the queue.\n[[ACEITE: #{self.card}]]")
        cards = f"{self.asked}, {self.too}" if self.too else self.asked
        return read_answer(said + (f"\n[[FILA: {cards}]]" if self.marker else ""))


def _may_queue(project) -> None:
    """The requester is also one of the people whose yes authorises the queue."""
    project.product.admins = [*project.product.admins, ASKER]


def _say_as(project, role_for, text: str, *, who: str = ASKER) -> str:
    from beeverforge.product.module import ProductModule
    from tests.the_chat_turn import chat_turn

    return str(chat_turn(project, text=text, user=who, thread=KEY,
                         module=role_for(ProductModule(project, via="panel"))))


@pytest.fixture
def queue(monkeypatch, tracker, board):
    """The Tech Lead's half of the yes, doubled: a card put in the queue moves to TO-DO, and what
    the tracker held of it, and who asked, at that moment is kept."""
    from beeverforge.product import queueing

    puts: list[dict] = []

    def _put(project, numbers, *, place, anchor, by, language):
        for n in numbers:
            puts.append({"card": n, "by": by,
                         "accepted": tracker.get_ticket(n).manual_verify_accepted_by})
            board.set_column(issue=f"#{n}", issue_url="", name="TO-DO")
        return [queueing.Outcome(ref=n, queued=True, moved=True) for n in numbers]

    monkeypatch.setattr(queueing, "put_in_queue", _put)
    monkeypatch.setattr(queueing, "queue_said", lambda project, language, about=(): "Queue now.")
    return puts


def _queued(puts: list[dict], ref: str) -> bool:
    return any(p["card"].lstrip("#") == ref for p in puts)


def test_THE_DEFECT_one_message_that_accepts_and_queues_is_one_proposal_of_both(
        deployment, tracker, board, queue):
    ref = _held(tracker, board, column="Backlog")
    _may_queue(deployment)

    asked = _say_as(deployment, lambda m: _Promises(m, card=ref), ACCEPT_AND_QUEUE.format(ref=ref))

    staged = _staged(deployment)
    assert staged is not None and staged["kind"] == "together", (staged, asked)
    first, second = staged["parts"]
    assert first["kind"] == "manual_verify" and second["kind"] == "queue", staged
    assert second["numbers"] and second["numbers"][0].lstrip("#") == ref
    assert "queue" in asked and CRITERION in asked, asked

    said = _say_as(deployment, lambda m: _Promises(m, card=ref), "yes")

    card = tracker.get_ticket(ref)
    assert card.manual_verify_accepted_by == ASKER, said
    assert [(p["card"].lstrip("#"), p["by"]) for p in queue] == [(ref, ASKER)], said
    assert queue[0]["accepted"] == ASKER, "the card was queued before the acceptance was written"
    assert _staged(deployment) is None


def test_the_queue_is_staged_even_when_the_reply_wrote_no_marker_for_it(
        deployment, tracker, board, queue):
    ref = _held(tracker, board, column="Backlog")
    _may_queue(deployment)

    _say_as(deployment, lambda m: _Promises(m, card=ref, marker=False),
            ACCEPT_AND_QUEUE.format(ref=ref))

    staged = _staged(deployment)
    assert staged is not None and staged["kind"] == "together", staged


def test_an_acceptance_alone_queues_nothing(deployment, tracker, board, queue):
    ref = _held(tracker, board, column="Backlog")
    _may_queue(deployment)

    _say(deployment, ref, "I accept: I will check the printout myself.")
    _say(deployment, ref, "yes")

    assert tracker.get_ticket(ref).manual_verify_accepted_by == ASKER
    assert not _queued(queue, ref), "a card nobody asked to queue was queued"


def test_a_proposal_never_promises_a_queue_it_did_not_stage(deployment, tracker, board, queue):
    ref = _held(tracker, board, column="Backlog")

    # the person asked to queue, but their yes does not authorise the queue: the acceptance is
    # proposed alone, and the queue is named as not done, with why
    asked = _say_as(deployment, lambda m: _Promises(m, card=ref), ACCEPT_AND_QUEUE.format(ref=ref))

    staged = _staged(deployment)
    assert staged is not None and staged["kind"] == "manual_verify", (staged, asked)
    assert "Not in this proposal" in asked and f"#{ref}" in asked, asked
    assert "then put" not in asked, "the reply still promises the queue"
    _say_as(deployment, lambda m: _Promises(m, card=ref), "yes")
    assert not _queued(queue, ref)


def test_a_card_the_person_did_not_ask_to_queue_is_never_queued(deployment, tracker, board, queue):
    ref = _held(tracker, board, column="Backlog")
    _may_queue(deployment)
    other = tracker.create_ticket(title="Another", body=BODY, requester=ASKER).lstrip("#")
    board.set_column(issue=other, issue_url="", name="Backlog")

    # the reply marks ANOTHER card for the queue; the person asked for none
    _say_as(deployment, lambda m: _Promises(m, card=ref, who_asked=other),
            "I accept checking the printout myself.")
    _say_as(deployment, lambda m: _Promises(m, card=ref, who_asked=other), "yes")

    assert not _queued(queue, other) and not _queued(queue, ref)


def test_a_card_the_reply_adds_to_the_queue_beside_the_one_asked_is_left_out(
        deployment, tracker, board, queue):
    ref = _held(tracker, board, column="Backlog")
    _may_queue(deployment)
    other = tracker.create_ticket(title="Another", body=PLAIN, requester=ASKER).lstrip("#")
    board.set_column(issue=other, issue_url="", name="Backlog")

    _say_as(deployment, lambda m: _Promises(m, card=ref, too=other), ACCEPT_AND_QUEUE.format(ref=ref))
    _say_as(deployment, lambda m: _Promises(m, card=ref, too=other), "yes")

    assert [p["card"].lstrip("#") for p in queue] == [ref], queue
