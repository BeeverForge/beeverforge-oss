"""An instruction written on a card is the person's own words, and every reader gets them (K3,
live defect of 2026-12-12).

WHAT HAPPENED (names and the card made neutral). A person wrote in a project room: "Yes. Record the
following decision on card #11 under my name and ask the Tech Lead to queue and start #11 only.",
followed by the decision — nine lines. The role staged it again, in its own words ("I've taken it
this way: your decision goes on #11 as yours…"). The person answered: "Yes, confirm. Record my
decision on #11 as stated in my previous message and ask the Tech Lead to queue and start #11
only." Eight seconds later the role said "I wrote your instruction for its next run on #11". The
comment on the card read, in full: "Instruction for the next run, given by <person> in a
conversation with the product owner." — and nothing after it. The Tech Lead's triage later noticed
the comment arrived without its content.

THE CAUSES, read in the code:

  1. the staged text is the role's own line inside its act (`[[INSTRUIR: <card>; <text>]]`, one
     line, `role._THEIR_WORDS`) — a nine-line decision can only reach it as the role's rendering of
     it, and the yes that confirms it writes that rendering;
  2. the yes said "as stated in my previous message", and nothing resolved it: a yes confirms what
     was staged (K2), never what the person pointed at;
  3. the door's comment carried a header and no words (`voice.instruction_note`): the words went to
     the card's body section only — and a comment the platform writes is never counted as a
     person's (`board.by_the_platform`), so the next run's reader (K7) left it out.

THE RULES PINNED HERE.

  · An empty or whitespace instruction is refused with its sentence; nothing says "I wrote".
  · What is written is the person's own words: the text they confirmed, or — when their yes says
    "as stated in my previous message" — that message's text, taken from the conversation.
  · The reply says what was written: its first words.
  · The comment carries the words, and it is the person's for every reader: `said_by_people` reads it
    as said by them, and the next run is handed it (`endings.instruction_for`, K7).
"""
# ruff: noqa: F811 — `table`, `ledger` and `deployment` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product import shared_files
from beeverforge.product.role import read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    _queued,
    _refined,
    _requeued,
    _tracker,
    deployment,
)
from tests.test_the_conversation_is_pinned import ADMIN as PERSON
from tests.test_the_conversation_is_pinned import (  # noqa: F401
    _Conversation,
    _project,
    ledger,
    table,
)
from tests.test_what_a_person_shares_is_filed_on_their_word import _Module

FIRST = ("Yes. Record the following decision on card #11 under my name and ask the Tech Lead to "
         "queue and start #11 only.\n\n"
         "Decision on the source of the rates:\n"
         "1. The rates come from the published schedule, version 3.\n"
         "2. A rate missing from the schedule is written as 'not provided'.\n"
         "3. No rate is estimated.\n"
         "4. The schedule's own identifiers are kept.\n"
         "5. Rounding follows the schedule.\n"
         "6. Where two versions disagree, version 3 wins.\n"
         "7. The previous mapping is kept for reference only.")
RESTATED = ("Yes, confirm. Record my decision on #11 as stated in my previous message and ask the "
            "Tech Lead to queue and start #11 only. Keep #4–#10 in their current states.")
PARAPHRASE = "the decision on the source of the rates, as recorded above"


@pytest.fixture
def written(monkeypatch):
    """What the act writes, and what it asks of the Tech Lead — the card's door stood in for."""
    out: dict = {"written": [], "asked": []}
    monkeypatch.setattr(shared_files, "instruct_card",
                        lambda project, card, text, *, by, conversation="": out["written"].append(
                            (card, text, by)) or shared_files.Written(ok=True))
    monkeypatch.setattr(shared_files, "ask_to_queue",
                        lambda project, card, *, by: out["asked"].append((card, by)) or
                        shared_files.Written(ok=True, said="Queued: #11 is in To do."))
    return out


def _staged_as_the_role_rendered_it(project):
    said = read_answer("I've taken it this way: your decision goes on #11 as yours, and I ask the "
                       f"Tech Lead to queue it.\n[[INSTRUIR: #11; {PARAPHRASE}]]")
    module = _Module(project, replies={"Record the following decision": said})
    talk = _Conversation(project, module)
    talk.say(FIRST, user=PERSON)
    return module, talk


# ── the transcript of the stop ─────────────────────────────────────────────────────────────────

def test_a_yes_that_points_at_the_previous_message_writes_that_message(table, ledger, written):
    project = _project()
    module, talk = _staged_as_the_role_rendered_it(project)
    module.verdict = "approve"

    reply = talk.say(RESTATED, user=PERSON)

    [(card, text, by)] = written["written"]
    assert (card, by) == ("11", PERSON)
    assert text == FIRST, "what was written is not the person's message"
    assert written["asked"] == [("11", PERSON)]
    assert "Yes. Record the following decision" in reply, (
        "the reply does not say what was written")


def test_a_bare_yes_writes_the_text_the_person_confirmed(table, ledger, written):
    project = _project()
    _module, talk = _staged_as_the_role_rendered_it(project)

    reply = talk.say("yes", user=PERSON)

    assert [t for _c, t, _b in written["written"]] == [PARAPHRASE]
    assert PARAPHRASE[:40] in reply


def test_a_pointer_to_a_message_that_is_not_there_writes_nothing_and_says_so(
        table, ledger, written, monkeypatch):
    from beeverforge.product import engine

    project = _project()
    module, talk = _staged_as_the_role_rendered_it(project)
    module.verdict = "approve"
    monkeypatch.setattr(engine, "their_previous_message", lambda *_a, **_k: "")

    reply = talk.say(RESTATED, user=PERSON)

    assert written["written"] == [] and written["asked"] == []
    assert "wrote" not in reply.lower() and "#11" in reply


def test_the_previous_message_is_read_from_the_conversation(table, ledger):
    """`their_previous_message` reads the transcript — the speaker's message before the one being
    answered, never anybody else's and never the role's."""
    from beeverforge.memory import transcript
    from beeverforge.product import engine

    project = _project()
    for who, role, text in ((PERSON, "person", "the first thing I said"),
                            ("someone-else", "person", "somebody else's line"),
                            ("", "agent", "the role's line"),
                            (PERSON, "person", "what I said next")):
        transcript.record(project, thread="room:neutral", role=role, text=text, actor=who)
    transcript.record(project, thread="room:neutral", role="person", text=RESTATED, actor=PERSON)

    assert engine.their_previous_message(project, "room:neutral", PERSON) == "what I said next"
    assert engine.their_previous_message(project, "room:neutral", "nobody") == ""


# ── an empty instruction ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", ["", "   ", "\n\t\n"])
def test_an_empty_instruction_is_refused_and_nothing_says_it_was_written(deployment, text):
    from beeverforge.product import confirm

    said = confirm._confirm_instruct(  # noqa: SLF001
        deployment, {"kind": "instruct", "number": "#11", "instruction": text}, module=None,
        user=ASKER, lang="en")

    assert "wrote" not in said.lower() and "could not write" in said.lower()
    assert "it was empty" in said and "in your words" in said, said


@pytest.mark.parametrize("text", ["", "  \n  "])
def test_the_door_refuses_an_empty_instruction_and_writes_nothing(deployment, text):
    from tests.test_a_card_that_stopped_unchanged_is_not_started_again import _history

    ref = _queued(deployment)
    before = len(_tracker(deployment).comments(ref))

    told = shared_files.instruct_card(deployment, ref, text, by=ASKER)

    assert not told.ok and "empty" in told.why
    assert len(_tracker(deployment).comments(ref)) == before
    assert "edited" not in [r.event for r in _history(deployment, ref).rows]


def test_an_empty_act_of_the_role_is_said_and_never_staged(table, ledger, written):
    from beeverforge.product import staging
    from tests.test_the_conversation_is_pinned import ROOM

    project = _project()
    said = read_answer("I'll write it on the card.\n[[INSTRUIR: #11;  ]]")
    module = _Module(project, replies={"write it on": said})
    talk = _Conversation(project, module)

    reply = talk.say("please write it on #11", user=PERSON)

    assert "could not write the instruction" in reply.lower()
    assert staging.pending_for(staging.key_for(ROOM, PERSON), project=project) is None


@pytest.mark.parametrize("text, points", [
    ("Yes, confirm. Record my decision as stated in my previous message.", True),
    ("Yes — use my last message as it is.", True),
    ("Sim, confirmo: registre a decisão como escrevi acima.", True),
    ("Sim, a da minha mensagem anterior.", True),
    ("yes", False), ("Sim, pode registrar.", False)])
def test_a_yes_that_points_at_the_persons_own_message_is_recognised(text, points):
    from beeverforge.product import engine

    assert engine.points_at_their_previous_message(text) is points


# ── the comment carries the words, and they are the person's ──────────────────────────────────

WORDS = ("Use the published schedule, version 3.\n"
         "Write 'not provided' where a rate is missing.")


def test_the_comment_carries_the_persons_words_and_is_read_as_theirs(deployment):
    from beeverforge.product.board import said_by_people

    ref = _queued(deployment)

    told = shared_files.instruct_card(deployment, ref, WORDS, by=ASKER,
                                      conversation="room:abcdef12")

    assert told.ok, told.why
    comments = _tracker(deployment).comments(ref)
    assert "Use the published schedule, version 3." in comments[-1].body
    assert "Write 'not provided' where a rate is missing." in comments[-1].body
    people = said_by_people(comments, limit=50)
    assert [(p["author"], "published schedule" in p["body"]) for p in people][-1:] == [
        (ASKER, True)], "the instruction is not read as the person's"
    card = _tracker(deployment).get_ticket(ref)
    assert "Write 'not provided' where a rate is missing." in card.raw


def test_the_next_run_is_handed_the_persons_instruction(deployment):
    """The K7 reader the worker hands the builder (`activities._said_since`)."""
    from beeverforge.runtime.temporal import activities

    ref = _queued(deployment)
    _refined(deployment, ref)
    _requeued(deployment, ref)
    shared_files.instruct_card(deployment, ref, WORDS, by=ASKER, conversation="room:abcdef12")

    handed = activities._said_since(deployment, ref, _tracker(deployment))  # noqa: SLF001

    assert any(c["author"] == ASKER and "published schedule, version 3" in c["body"]
               for c in handed), handed


def test_the_persons_line_breaks_are_kept(deployment):
    ref = _queued(deployment)

    shared_files.instruct_card(deployment, ref, WORDS, by=ASKER)

    card = _tracker(deployment).get_ticket(ref)
    assert ("Use the published schedule, version 3.\nWrite 'not provided' where a rate is "
            "missing.") in card.raw
