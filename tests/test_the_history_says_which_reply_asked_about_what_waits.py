# A page opened again has to know which reply asked about the proposal that waits, to draw its two
# buttons there: the history says it on that row, from what the row recorded when it was written.
from __future__ import annotations

import uuid

import pytest

from beeverforge.api import events, product_chat
from beeverforge.memory import transcript
from beeverforge.product import engine, staging
from beeverforge.product.voice import confirm_labels
from tests.test_the_product_chat_pages_the_whole_conversation import books  # noqa: F401

ANA, BIA = "person:ana", "person:bia"
ROOM = "books"

#: One of each thing a yes is asked for.
EVERY_ASK = {
    "a requirement written whole": {"kind": "session", "act": "proposal", "proposal": 3,
                                    "title": "Export the list", "body": "whole"},
    "cards to queue": {"kind": "queue", "numbers": [4, 5]},
    "a card to close": {"kind": "close", "number": 7, "reason": "done elsewhere"},
    "a card to correct": {"kind": "correct", "number": 7, "new_title": "Export every list"},
    "a batch behind one question": {"kind": "batch", "of": "close", "items": [
        {"kind": "close", "number": 8}, {"kind": "close", "number": 9}]},
}


@pytest.fixture(autouse=True)
def _nothing_staged():
    staging._reset_for_tests()
    yield
    staging._reset_for_tests()


def _stage(project, conversation: str, person: str, entry: dict) -> str:
    key = staging.key_for(conversation, person)
    staging.remember(key, dict(entry), project=project, person=person)
    return staging.proposal_token(key, staging.pending_for(key, project=project))


def _reply(project, conversation: str, text: str, *, token: str = "") -> None:
    """The role's line, recorded by the writer every answer goes through."""
    message = engine.Message(id=uuid.uuid4().hex, project=project.name,
                             conversation=conversation, text="please")
    options = None
    if token:
        approve, reject = confirm_labels(language="en")
        options = engine.Confirmation(token=token, approve=approve, reject=reject, typed="yes")
    reply = engine.Reply(text=text, options=options)
    engine._answered(project, message, reply, again=False,
                     asks=engine._what_it_asks(None, reply))


def _asked(project, conversation: str, person: str, *, before: str = "") -> dict[str, str]:
    """`{the row's text: the token it asked about}`, for the rows of the history that say one."""
    turns, _earlier = product_chat._history(project, conversation, person, before=before)
    return {t["text"]: t["asked"] for t in turns if "asked" in t}


def _waits(project, conversation: str, person: str) -> str:
    return (product_chat.staged_for(project, conversation, person) or {}).get("token", "")


def _answer(project, conversation: str, person: str, *, approved: bool) -> None:
    key = staging.key_for(conversation, person)
    assert staging.consume(key, staging.pending_for(key, project=project), project=project,
                           by=person, approved=approved)


@pytest.mark.parametrize("entry", EVERY_ASK.values(), ids=EVERY_ASK)
def test_the_row_that_asked_says_the_token_that_waits(books, entry):  # noqa: F811
    _reply(books, ANA, "nothing to decide")
    token = _stage(books, ANA, "ana", entry)
    _reply(books, ANA, "shall I?", token=token)
    _reply(books, ANA, "while you think about it")

    assert _asked(books, ANA, "ana") == {"shall I?": token}
    assert _waits(books, ANA, "ana") == token


@pytest.mark.parametrize("approved", [True, False], ids=["accepted", "refused"])
def test_a_row_whose_proposal_was_answered_says_nothing(books, approved):  # noqa: F811
    token = _stage(books, ANA, "ana", EVERY_ASK["a card to close"])
    _reply(books, ANA, "shall I?", token=token)

    _answer(books, ANA, "ana", approved=approved)

    assert _asked(books, ANA, "ana") == {}


def test_only_the_row_of_the_newer_proposal_says_one_after_it_replaced_another(books):  # noqa: F811
    first = _stage(books, ANA, "ana", EVERY_ASK["a card to close"])
    _reply(books, ANA, "close it?", token=first)
    second = _stage(books, ANA, "ana", EVERY_ASK["cards to queue"])

    assert _asked(books, ANA, "ana") == {}, "replaced, and its own question not yet written"

    _reply(books, ANA, "queue them?", token=second)

    assert _asked(books, ANA, "ana") == {"queue them?": second}


def test_the_same_act_asked_again_is_said_by_its_new_row_alone(books):  # noqa: F811
    entry = EVERY_ASK["a card to close"]
    token = _stage(books, ANA, "ana", entry)
    _reply(books, ANA, "close it?", token=token)
    _answer(books, ANA, "ana", approved=False)

    assert _stage(books, ANA, "ana", entry) == token
    assert _asked(books, ANA, "ana") == {}, "the answered row is not the one that waits"

    _reply(books, ANA, "close it after all?", token=token)

    assert _asked(books, ANA, "ana") == {"close it after all?": token}


def test_a_row_whose_proposal_lapsed_says_nothing(books, monkeypatch):  # noqa: F811
    token = _stage(books, ANA, "ana", EVERY_ASK["a card to close"])
    _reply(books, ANA, "shall I?", token=token)

    monkeypatch.setattr(staging, "PROPOSAL_TTL_SECONDS", -1)

    assert _asked(books, ANA, "ana") == {}


def test_a_row_that_recorded_no_question_is_never_picked_by_its_words(books):  # noqa: F811
    _stage(books, ANA, "ana", EVERY_ASK["a requirement written whole"])
    transcript.record(books, thread=ANA, role="agent", text="Export the list. Shall I?")

    assert _asked(books, ANA, "ana") == {}
    assert _waits(books, ANA, "ana")


def test_in_the_room_only_whoever_is_asked_is_told_which_row(books):  # noqa: F811
    token = _stage(books, ROOM, "ana", EVERY_ASK["a card to close"])
    _reply(books, ROOM, "shall I?", token=token)

    assert _asked(books, ROOM, "ana") == {"shall I?": token}
    assert _asked(books, ROOM, "bia") == {} and _waits(books, ROOM, "bia") == ""


def test_an_earlier_page_says_it_on_the_row_it_holds(books, monkeypatch):  # noqa: F811
    token = _stage(books, ANA, "ana", EVERY_ASK["a card to close"])
    _reply(books, ANA, "shall I?", token=token)
    _reply(books, ANA, "meanwhile")
    monkeypatch.setattr(transcript, "PAGE_TURNS", 1)

    turns, earlier = product_chat._history(books, ANA, "ana")

    assert [t["text"] for t in turns] == ["meanwhile"] and "asked" not in turns[0]
    assert _asked(books, ANA, "ana", before=earlier) == {"shall I?": token}


@pytest.mark.parametrize("kind", ["history", "earlier"])
def test_the_frame_with_that_row_is_one_the_published_models_declare(books, kind):  # noqa: F811
    token = _stage(books, ANA, "ana", EVERY_ASK["a card to close"])
    _reply(books, ANA, "shall I?", token=token)
    turns, earlier = product_chat._history(books, ANA, "ana")
    frame = {"kind": kind, "conversation": ANA, "turns": turns, "earlier": earlier,
             **({"staged": product_chat.staged_for(books, ANA, "ana")} if kind == "history"
                else {})}

    told = events.from_frame("/api/product/stream", frame, id="1", at="2000-01-01T00:00:00+00:00",
                             product="p")
    events.validate(told)

    assert [t["asked"] for t in told["data"]["turns"]] == [token]
    assert "asked" in events.Turn.model_json_schema()["properties"]
