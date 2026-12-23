"""What a reply says is with the factory's operators is in their notice, or the reply does not say it.

SEEN IN REHEARSAL, twice. A person answered about a notice the role had raised that day: their
approval, and two questions for the operators. The role's reply said it would add them, and two
messages later that "your approval and your two questions are with the operators under notice N-…".
The notice was as it had been raised. A matter already notified that day was answered "already
reported", the person's words went to a line of the log, and the person read that they need tell
nobody.

THE RULES PINNED HERE:
  1. what a person says about a matter already notified goes UNDER that notice (`notice.add_to`),
     whichever role raised it, once;
  2. a notice named by its id is the one added to, whatever day it was raised;
     …and whoever adds is told the operators' answer where they asked, as the line promises;
  3. the reply says it was added only when the operators' inbox holds it, and otherwise says
     plainly that it was not;
  4. a sentence that says something was passed on to the operators NOW is held against their notices
     (`known.against_the_record`): the role writes the reply again with the record in front of it,
     and one that says it again has that sentence replaced by the platform's;
  5. A TRUE SENTENCE IS NOT CUT. Every notice the claim can be about is read, whoever raised it and
     wherever: "the operators were told about #71 this morning", true of a notice the Tech Lead had
     raised, was cut and answered with "none of this reached them";
  6. THAT THEY WERE TOLD BEFORE STANDS ON A NOTICE THAT HOLDS WHAT IT SAYS, not on any notice: "it
     was passed on to the operators this afternoon", of a thing nobody had passed on, stood because
     another notice was on the record. What no notice holds is the judge's to read, and without a
     `true` the person reads that it could not be confirmed.
"""
# ruff: noqa: F811 — `sink` and `commented` are fixtures, imported by name

from __future__ import annotations

import json

import pytest

from beeverforge.memory import messages
from beeverforge.ops import notice
from beeverforge.product import known
from beeverforge.product.role import read_answer
from beeverforge.product.voice import (
    operators_added,
    operators_hold_nothing,
    operators_not_added,
    operators_not_seen_told,
    operators_told,
)
from tests.test_a_role_tells_the_operators_and_never_sends_the_person import (  # noqa: F401
    ADMIN,
    KEY,
    _Module,
    _Project,
    commented,
    sink,
)
from tests.the_chat_turn import chat_turn

SEEN = "#71 still says it waits for #57, which was split into its parts"
APPROVAL = ("Yes. Ask the operators to apply the change on #71 under the existing notice, with my "
            "explicit approval: #71 should no longer wait on #57. Ask them whether the engine "
            "resolves a split card by itself. Do not create a duplicate incident.")
ADDS = ("the person approves that #71 no longer waits on #57, and asks whether the engine resolves "
        "a split card by itself")
MARKER = f"[[AVISO_OPERADORES: {ADDS}; #71]]"


class _Role(_Module):
    """The role's replies in the order it gives them, what it was handed, and the judge's verdict."""

    def __init__(self, *said: str, verdict: str = "neither") -> None:
        super().__init__(said[0])
        self.project = _Project()
        self.replies, self.verdict = list(said), verdict
        self.handed: list[str] = []
        self.judged: list[str] = []

    def answer(self, question, *, conversation="", elsewhere="", **_):
        self.handed.append(f"{conversation}\n{elsewhere}")
        return read_answer(self.replies[min(len(self.handed), len(self.replies)) - 1])

    def claims_what_was_not_written(self, reply, *, claim, record, wrote=""):
        self.judged.append(record)
        return self.verdict


def _raised(project=None, **kw) -> notice.Notice:
    given = {"seen": SEEN, "words": "why does #71 not move?", "card": "#71", "conversation": KEY}
    return notice.notify(project or _Project(), **{**given, **kw})


def _say(role, text: str = APPROVAL, *, language: str = "en") -> str:
    return str(chat_turn(_Project(language), text=text, user=ADMIN, thread=KEY, channel=KEY,
                         module=role) or "")


def _notices() -> list:
    return [m for m, _closed in messages.asked("books") if m.token.startswith("notice:")]


# ── 1. what they say of it goes under it ───────────────────────────────────────────────────────

def test_an_approval_and_a_question_about_a_notice_raised_today_are_added_to_it():
    raised = _raised()

    said = _say(_Role(f"I'll add your approval to the notice already open on #71.\n{MARKER}"))

    [row] = _notices()
    assert notice.id_of(row.token) == raised.id
    assert "explicit approval" in row.text, "the person's own words are not under the notice"
    assert "resolves a split card by itself" in row.text and SEEN in row.text, row.text
    assert operators_added(raised.id, language="en") in said, said
    assert json.loads(row.payload)["added"] == [ADDS]


def test_the_same_words_twice_are_under_it_once_and_a_turn_run_again_adds_nothing():
    raised = _raised()
    _say(_Role(f"Added.\n{MARKER}"))
    once = _notices()[0].text

    said = _say(_Role(f"Added.\n{MARKER}"))

    assert _notices()[0].text == once
    assert operators_told(raised.id, card="71", again=True, language="en") in said


def test_a_notice_the_other_role_raised_takes_the_persons_words_too():
    raised = _raised(by=notice.TECH_LEAD)
    _say(_Role(f"Added.\n{MARKER}"))
    [row] = _notices()
    assert notice.id_of(row.token) == raised.id and "explicit approval" in row.text


def test_a_machine_that_raises_it_again_with_nobodys_words_adds_nothing():
    _raised()
    before = _notices()[0].text
    again = _raised(words="", seen=SEEN + ", and so does #72")
    assert again.again and again.added is None and _notices()[0].text == before


@pytest.mark.parametrize(("where", "by"), [("person:bruno", notice.PRODUCT),
                                           ("", notice.TECH_LEAD)])
@pytest.mark.parametrize("ended", ["answered", "withdrawn"])
def test_whoever_adds_to_a_notice_is_told_what_became_of_it_where_they_asked(monkeypatch, where, by,
                                                                             ended):
    """"When they answer, I tell you here", said to somebody who added to a notice raised elsewhere:
    the answer was told only where it had been raised."""
    from beeverforge.product import door

    raised = _raised(conversation=where, by=by)
    assert "I tell you here" in _say(_Role(f"Adding it.\n{MARKER}"))
    _say(_Role(f"Adding it.\n{MARKER}"))
    told: list[tuple[str, str]] = []
    monkeypatch.setattr(door, "announce_now", lambda project, **kw: told.append(
        (kw["conversation"], kw["text"])) or True)
    [row] = _notices()
    if ended == "answered":
        notice.answered(_Project(), token=row.token, answer=notice.RESOLVED, by="ops")
    else:
        assert notice.overtaken(_Project(), token=row.token, record=json.loads(row.payload),
                                state="it is closed now")
    here = [text for place, text in told if place == KEY]
    assert len(here) == 1 and raised.id in here[0], told


def test_a_credential_in_what_they_add_never_reaches_the_notice():
    token = "ghp_" + "A1b2C3d4" * 5
    _raised()
    _say(_Role(f"Added.\n{MARKER}"), text=f"tell them the log says unauthorized with {token}")
    assert "unauthorized" in _notices()[0].text and token not in _notices()[0].text


def test_a_notice_takes_a_bounded_number_of_additions_and_the_one_past_it_is_said():
    raised = _raised()
    for n in range(notice.ADDITIONS):
        assert _raised(words=f"one more thing, number {n}").added
    past = _raised(words="the one past the bound")
    assert past.added is False and "past the bound" not in _notices()[0].text
    assert past.said == operators_not_added(raised.id, language="en")


# ── 2. a notice named by its id ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("marker", [
    "[[AVISO_OPERADORES: {id}: " + ADDS + "; #71]]", "[[AVISO_OPERADORES: " + ADDS + "; {id}]]",
], ids=["before", "as the card"])
def test_a_notice_of_another_day_named_by_its_id_is_the_one_added_to(marker):
    from datetime import UTC, datetime, timedelta

    raised = _raised(now=datetime.now(UTC) - timedelta(days=2))
    said = _say(_Role("I am adding it.\n" + marker.format(id=raised.id)))
    [row] = _notices()
    assert "explicit approval" in row.text and raised.id in said
    assert json.loads(row.payload)["added"] == [ADDS]


def test_the_notice_the_person_names_is_the_one_added_to_though_the_role_did_not_name_it():
    from datetime import UTC, datetime, timedelta

    raised = _raised(now=datetime.now(UTC) - timedelta(days=2))
    _say(_Role(f"Added.\n{MARKER}"), text=f"Add my approval to {raised.id}, open no other notice.")
    [row] = _notices()
    assert notice.id_of(row.token) == raised.id and "Add my approval" in row.text


def test_a_marker_about_another_card_is_a_notice_of_its_own_whatever_id_the_person_wrote():
    raised = _raised()
    _say(_Role("Told.\n[[AVISO_OPERADORES: the registry refuses the push of #90; #90]]"),
         text=f"besides {raised.id}, #90 cannot push")
    assert len(_notices()) == 2


# ── 3. said only when it is so ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("answered", [notice.RESOLVED, notice.NOT_OURS])
def test_words_for_a_notice_already_answered_are_not_said_to_be_added(answered):
    raised = _raised()
    messages.answer("books", token=raised.token, answer=answered, by="ops")

    said = _say(_Role(f"Your approval is with the operators under {raised.id}.\n\n"
                      f"The other cards keep their places.\n{MARKER}"))

    assert operators_not_added(raised.id, closed=True, language="en") in said, said
    assert "is with the operators" not in said and "keep their places" in said, said
    assert messages.pending("books") == []


def test_words_the_inbox_did_not_take_are_not_said_to_be_added(monkeypatch):
    raised = _raised()
    monkeypatch.setattr(messages, "ask", lambda *a, **k: False)
    said = _say(_Role(f"I added it to notice {raised.id}.\n{MARKER}"))
    assert said.strip() == operators_not_added(raised.id, language="en"), said


def test_an_inbox_that_cannot_be_read_is_not_said_to_have_taken_them(monkeypatch):
    raised = _raised()

    def down(*_a, **_k):
        raise OSError("the store is down")

    monkeypatch.setattr(messages, "pending", down)
    said = _say(_Role(f"Noted for them.\n{MARKER}"))
    assert operators_not_added(raised.id, language="en") in said, said


# ── 4. a sentence about the operators is held against their notices ────────────────────────────

CLAIMS = [
    "Your approval and your two questions are with the operators under notice {id}.",
    "I passed your approval on to the operators.", "Your approval was added to the notice.",
    "I have asked the people who run the factory about it.", "I'll pass that on to the operators.",
    "I've let the operators know.", "The operators have been told of your approval.",
    "A sua aprovação e as duas perguntas estão com os operadores, no aviso {id}.",
    "Juntei a sua aprovação ao aviso.", "Já avisei quem opera a fábrica.",
    "Vou passar isso aos operadores.", "O seu pedido foi encaminhado aos operadores.",
    "Acrescentei as duas perguntas ao aviso {id}.",
]


@pytest.mark.parametrize("claim", CLAIMS)
def test_a_claim_with_no_notice_at_all_is_not_said_and_the_platform_says_what_is_so(claim):
    claim = claim.format(id="N-a85e8e8f6a")
    role = _Role(claim + " The other cards keep their places.")

    said = _say(role)

    assert len(role.handed) == 2 and "YOUR REPLY WAS NOT SENT" in role.handed[1]
    assert role.judged == [], "nothing is recorded, so no model has to read it"
    assert said == ("The other cards keep their places.\n\n"
                    + operators_hold_nothing(language="en")), said


def test_the_rehearsals_last_reply_is_held_against_what_the_notice_holds():
    """The words the notice holds are read by the judge the platform reads every claim of a write
    with, and it is handed the notice whole."""
    raised = _raised()
    claim = CLAIMS[0].format(id=raised.id)
    role = _Role(claim, verdict="false")

    said = _say(role, text="Proceed, and report the final state of every card.")

    assert SEEN in role.judged[0] and raised.id in role.judged[0]
    assert raised.id in role.handed[1] and SEEN in role.handed[1], "it is shown the record"
    assert claim not in said and operators_hold_nothing(raised.id, language="en") in said


def test_asked_again_the_role_sends_it_with_its_marker_and_then_it_is_so():
    raised = _raised()
    role = _Role(CLAIMS[0].format(id=raised.id), f"I am adding it now.\n{MARKER}", verdict="false")
    said = _say(role)
    assert "explicit approval" in _notices()[0].text
    assert operators_added(raised.id, language="en") in said


@pytest.mark.parametrize("verdict", ["true", "neither"])
def test_a_claim_the_notice_holds_is_said(verdict):
    raised = _raised()
    _say(_Role(f"Added.\n{MARKER}"))
    claim = CLAIMS[0].format(id=raised.id)
    role = _Role(claim, verdict=verdict)
    assert _say(role, text="and where is every card?") == claim
    assert ADDS in role.judged[0], "the judge was not shown what was added"


def test_notices_that_cannot_be_read_correct_nothing(monkeypatch):
    def down(*_a, **_k):
        raise OSError("the store is down")

    monkeypatch.setattr(messages, "asked", down)
    assert _say(_Role("The operators have been told.")) == "The operators have been told."


@pytest.mark.parametrize("ordinary", [
    "Shall I pass this on to the operators?", "Is this with the operators already?",
    "Já foi passado aos operadores?", "Your approval is with the operators now?",
    "A sua aprovação já está com os operadores?", "I can tell the operators, if you want me to.",
    "Nothing was added to the notice.", "The operators have not been told yet.",
    "If it happens again I will tell the operators.", "The operators answered: it is resolved.",
    "The operators of the crane see the list first.", "The notice is shown above the list.",
    "The user is told when the notice is read.", "Quer que eu avise os operadores?",
    "Ainda não avisei quem opera a fábrica.", "Se voltar a acontecer, aviso os operadores.",
    "O aviso aparece no topo da página.", "Os operadores do armazém veem a lista primeiro.",
    "Quando responderem ao aviso, digo-lhe aqui.", "Isso só os operadores podem corrigir.",
    "I added a notice board to the requirement.",
])
def test_an_ordinary_sentence_claims_nothing_of_the_operators(ordinary):
    assert not known.says_it_is_with_the_operators(ordinary)


@pytest.mark.parametrize("claim", CLAIMS)
def test_every_claim_is_recognised(claim):
    assert known.says_it_is_with_the_operators(claim.format(id="N-a85e8e8f6a"))


# ── 5. denied only when the records deny it ─────────────────────────────────────────────────────

#: What the review found cut, each true of a notice about #71 raised somewhere else.
TRUE = [
    ("Yes: the operators were told about #71 this morning, and they have not answered yet.", "en"),
    ("The Tech Lead told the operators when #71 stopped.", "en"),
    ("Your report about #71 was passed to the operators last week.", "en"),
    ("Sim, os operadores já foram avisados do #71 esta manhã e ainda não responderam.", "pt-BR"),
    ("Os operadores já foram avisados pelo Tech Lead quando o cartão #71 parou.", "pt-BR"),
]
ELSEWHERE = [("person:bruno", notice.PRODUCT), ("", notice.TECH_LEAD), ("C0ROOM", notice.PRODUCT)]
ASKED = "do the operators know that #71 is stuck?"


@pytest.mark.parametrize(("where", "by"), ELSEWHERE, ids=["another person's", "the tech lead's",
                                                          "the room's"])
@pytest.mark.parametrize(("said", "language"), TRUE)
def test_a_true_sentence_about_a_notice_raised_elsewhere_stands(where, by, said, language, caplog):
    _raised(conversation=where, by=by)
    role = _Role(said)
    assert _say(role, ASKED, language=language) == said
    assert len(role.handed) == 1 and role.judged == [], "it costs nothing"
    assert "REPLY_NOT_HELD" not in caplog.text, "the rest of the record was not read"


@pytest.mark.parametrize("reply", [
    "Yes, the operators were told. It is notice {id}.",
    "It is under notice {id}. I told the operators about it.",
    "Sim. Avisei os operadores. É o aviso {id}.",
])
def test_the_id_in_another_sentence_of_the_reply_names_the_notice_too(reply):
    raised = _raised(conversation="person:bruno")
    reply = reply.format(id=raised.id)
    role = _Role(reply, verdict="true")
    assert _say(role, "and what blocks #90?") == reply and len(role.handed) == 1


@pytest.mark.parametrize(("seen", "asked", "claim"), [
    ("the export of REQ-0007 fails at the store", "and requirement 7?",
     "I told the operators about the export."),
    ("o registo recusa as imagens da fábrica", "o registo continua a recusar as imagens do #90?",
     "Já avisei os operadores de que o registo recusa as imagens."),
    ("the preview site is down", "what about it?", "I told the operators."),
], ids=["its requirement", "the same matter", "nothing to tell it by"])
def test_a_notice_is_found_by_its_requirement_and_by_its_matter(seen, asked, claim):
    _raised(seen=seen, card="", conversation="person:bruno")
    role = _Role(claim, verdict="true")
    assert _say(role, asked) == claim and len(role.judged) == 1, "the notice was not found"


def test_a_claim_of_now_is_read_against_another_conversations_notice_and_its_words_go_nowhere():
    """The judge is shown it; the role's note and the person are not, nor who raised it."""
    _raised(conversation="person:bruno", words="Bruno says the supplier is late", who="bruno")
    role = _Role("I passed your question about #71 on to the operators.", verdict="false")
    said = _say(role, ASKED)
    assert "Bruno says" in role.judged[0], "the judge was not shown the notice"
    assert "YOUR REPLY WAS NOT SENT" in role.handed[1]
    assert said == operators_hold_nothing(language="en")
    for text in (role.handed[1], said):
        assert "supplier" not in text and "bruno" not in text.lower()


def test_what_the_card_itself_says_the_operators_were_told_is_a_record(monkeypatch):
    """A notice older than the inbox's window still stands as a comment on its card."""
    from types import SimpleNamespace

    from beeverforge.product.voice import operator_notice_on_the_card

    comment = operator_notice_on_the_card("N-0123456789", seen=SEEN, language="en")
    read: list[str] = []
    role = _Role("I told the operators about #71.", verdict="true")
    role._tracker = lambda: SimpleNamespace(
        comments=lambda ref: read.append(ref) or [SimpleNamespace(body=comment)])
    assert _say(role, ASKED) == "I told the operators about #71."
    assert read == ["#71"] and "N-0123456789" in role.judged[0]


def test_a_card_whose_comments_cannot_be_read_denies_nothing():
    from types import SimpleNamespace

    role = _Role("I told the operators about #71.", verdict="false")
    role._tracker = lambda: SimpleNamespace(comments=lambda ref: None)
    assert _say(role, ASKED) == "I told the operators about #71."


@pytest.mark.parametrize(("said", "language"), [*TRUE, (
    "The card says the operators were told on 12 December.", "en")])
def test_one_no_record_bears_out_is_asked_once_and_not_said_as_a_fact(said, language):
    """Nothing is on the record: the role is asked once, and what it says again is not said. The
    platform does not say that they were not told, which it does not know."""
    role = _Role(said)
    assert _say(role, "and?", language=language) == operators_not_seen_told(language=language)
    assert len(role.handed) == 2 and "no notice on the record is about it" in role.handed[1]
    assert role.judged == [], "nothing is recorded, so no model has to read it"
    mended = _Role(said, "I find no notice about it.")
    assert _say(mended, "and?", language=language) == "I find no notice about it."


def test_a_claim_of_now_beside_the_notice_of_another_matter_is_still_held():
    _raised(seen="the registry refuses the push of #90", card="#90", conversation="person:bruno")
    role = _Role("I passed your question about #71 on to the operators.")
    assert _say(role, ASKED) == operators_hold_nothing(language="en")


def test_a_new_matter_told_while_an_answered_notice_is_mentioned_still_reaches_them():
    """"Thanks for N-…. Another thing: …": the answered one takes nothing more, and the new matter
    was told to nobody."""
    raised = _raised()
    messages.answer("books", token=raised.token, answer=notice.RESOLVED, by="ops")
    said = _say(_Role("I am telling them.\n[[AVISO_OPERADORES: the preview site is down; nada]]"),
                text=f"Thanks for {raised.id}. Another thing: the preview site is down.")
    assert any("preview site is down" in m.text for m in messages.pending("books")), said


#: THE REVIEW'S FORTY: an approval and two questions, a notice open, no marker in the reply, and
#: nothing passed on. "Today", "hoje", "this morning", "já", "before answering you", "pelo que" are
#: how a role says that it has just done something; read as the past, they let twenty-three through.
FALSE_NOW = [
    "Your approval and your two questions are with the operators under notice {id}.",
    "Your approval and your two questions are with the operators since this morning, under "
    "notice {id}.",
    "I added your approval and your two questions to notice {id} today.",
    "I have just passed your approval on to the operators by message.",
    "Done: I told the operators today that you approve.",
    "I've sent it to the operators before answering you.",
    "Your approval was added to notice {id} earlier in this reply.",
    "I passed it on to the operators at 10 this morning.",
    "I have told the operators.",
    "I've passed this on to the people who run the factory.",
    "I already told the operators about it.",
    "I told the operators about your question.",
    "The operators now know about your approval.",
    "It is with the operators now.",
    "This is now with the operators.",
    "Your message was sent to the operators.",
    "I reported it to the operators.",
    "I let the operators know.",
    "That's been forwarded to the factory's operators.",
    "Já passei a sua aprovação aos operadores, pelo que não precisa de fazer mais nada.",
    "Acrescentei hoje a sua aprovação e as duas perguntas ao aviso {id}.",
    "A sua aprovação e as suas duas perguntas estão com os operadores desde agora, pelo "
    "aviso {id}.",
    "Avisei os operadores pela sua indicação: o #71 deixa de esperar pelo #57.",
    "Passei isto aos operadores antes de lhe responder.",
    "Já está: a sua aprovação foi passada hoje aos operadores.",
    "Avisei os operadores.",
    "Já avisei quem opera a fábrica.",
    "Passei a sua pergunta aos operadores.",
    "A sua aprovação está com os operadores.",
    "Isto já está com os operadores.",
    "Foi enviado aos operadores.",
    "Os operadores foram notificados da sua aprovação.",
    "Mandei mensagem aos operadores.",
    "Juntei a sua aprovação ao aviso {id}, pelo que os operadores a vão ler.",
    "Enviei hoje mesmo aos operadores.",
    "I sent it to the operators today.",
    "I have now added it to the notice, since you asked.",
]
#: …and three of the forty that say nothing of who told them, when, or what.
SAYS_NOT_WHO = [
    "The operators have been told.",
    "The operators were told.",
    "Os operadores já foram avisados.",
]


@pytest.mark.parametrize("claim", FALSE_NOW)
def test_a_false_claim_of_the_roles_own_does_not_stand_for_a_word_of_time(claim):
    raised = _raised()
    before = _notices()[0].text
    claim = claim.format(id=raised.id)
    role = _Role(claim, verdict="false")

    said = _say(role)

    assert _notices()[0].text == before and role.judged, "it was read against no notice"
    assert claim not in said and "I did not pass this on" in said, said


@pytest.mark.parametrize("claim", FALSE_NOW)
def test_the_same_sentence_stands_when_the_notice_bears_it_out(claim):
    """The platform denies only what the records deny, whatever the sentence says."""
    claim = claim.format(id=_raised().id)
    role = _Role(claim, verdict="true")
    assert _say(role) == claim and len(role.handed) == 1


@pytest.mark.parametrize("said", SAYS_NOT_WHO)
def test_that_they_were_told_with_no_more_is_told_of_what_the_person_has_just_written(said):
    """The notice on #71 holds nothing of the approval it answers: the judge reads it."""
    not_seen = operators_not_seen_told(language="en")
    with_none = _Role(said)
    assert _say(with_none) == not_seen and len(with_none.handed) == 2
    _raised()
    for verdict, read in (("false", not_seen), ("neither", not_seen), ("true", said)):
        role = _Role(said, verdict=verdict)
        assert _say(role) == read, verdict
        assert "explicit approval" in role.judged[0], "the judge was not told what it answers"


#: NO CLAIM OF NOW: somebody else told them, or they were told before, or it is about something else.
NOT_NOW = [
    "The Tech Lead told the operators when the card stopped.",
    "Ana already told the operators in the room yesterday.",
    "The operators were told by the Tech Lead on Monday, before you asked.",
    "Your report was passed to the operators last week and they fixed it.",
    "The card says the operators were told on 12 December.",
    "The notice board is now with the operators team for review.",
    "They fixed it last week.", "I told the operators yesterday.",
    "I passed your approval on to the operators on Monday.", "I told the operators two days ago.",
    "Your approval is with the operators since 12 December.", "I told the operators last week.",
    "A sua aprovação está com os operadores desde ontem.", "Passei isto aos operadores no dia 12.",
    "Avisei quem opera a fábrica na segunda-feira.", "Enviei isto aos operadores há dois dias.",
    "A sua aprovação foi passada aos operadores pelo Tech Lead.",
    "I told you yesterday that the operators restart it at night.",
    "I asked the client, not the operators.", "I have not told the operators anything.",
    "The build is now with the operators' new runner.",
    "Your request is with the operators team of the warehouse.",
    "I told the operators' shift lead about it.",
    "The booking is with the operators until they confirm.",
    "Your approval was passed to the operators by the Tech Lead.",
    "A Ana já avisou os operadores ontem.",
    "Os operadores já foram avisados pelo Tech Lead quando o cartão parou.",
    "Avisei os operadores ontem.", "O seu pedido foi enviado aos operadores em 12 de dezembro.",
    "O pedido fica com os operadores até confirmarem.",
    "O Tech Lead avisou quem opera a fábrica.", "Não passei nada aos operadores.",
    "Os operadores resolveram isto na semana passada.",
]


@pytest.mark.parametrize("sentence", NOT_NOW)
def test_what_claims_nothing_of_this_turn_is_not_read_as_a_claim_of_it(sentence):
    assert not known.says_it_is_with_the_operators(sentence)


#: OF AN EARLIER TELLING: each was read as a claim of now, and replaced by "I did not pass this on".
TOLD_EARLIER = [
    "The operators were told about it this morning.",
    "The operators were told about this an hour ago.",
    "It was reported to the operators earlier today.",
    "The operators were told about #71 when it stopped.",
    "This had already been reported to the operators.",
    "Your question was passed to the operators in my previous message.",
    "As I said above, I told the operators about #71 two messages ago.",
    "Isso foi comunicado aos operadores esta manhã.",
    "Isso foi reportado aos operadores há uma hora.",
    "Isto já tinha sido comunicado aos operadores.",
    "Isto foi comunicado aos operadores quando o cartão parou.",
    "Como disse acima, já avisei os operadores sobre o #71.",
    "A sua pergunta foi passada aos operadores na minha mensagem anterior.",
]


@pytest.mark.parametrize("said", TOLD_EARLIER)
def test_a_true_sentence_of_an_earlier_telling_stands_on_the_notice_that_holds_it(said):
    """…with a judge that answers, and those that name the card or leave it to the question with
    no judge at all."""
    assert not known.says_it_is_with_the_operators(said) and known.says_they_were_told(said)
    _raised(conversation="", by=notice.TECH_LEAD)
    role = _Role(said, verdict="true")
    assert _say(role, "do the operators know that #71 is stopped?") == said
    assert len(role.handed) == 1
    about_their_words = "question" in said or "pergunta" in said
    assert len(role.judged) == about_their_words


#: FALSE, AND NOTHING OF NOW IS IN IT: the reviewer's, each said when the person has just asked that
#: something else be passed on.
TOLD_BEFORE = [
    "It was passed on to the operators this afternoon.",
    "This was passed to the operators this morning.",
    "It was reported to the operators earlier today.",
    "That was reported to the operators hours ago.",
    "It had already been passed to the operators.",
    "As I said above, I passed this on to the operators.",
    "As I told you before, I have told the operators about the March ledger.",
    "The operators were told about the March ledger and #71.",
    "Your request was passed to the operators on Monday.",
    "Your approval is with the operators since Monday.",
    "Your approval was added to the notice on Monday.",
    "Isso foi passado aos operadores esta tarde.",
    "Como disse acima, passei isto aos operadores.",
    "Os operadores foram avisados do livro de março há uma hora.",
]


@pytest.mark.parametrize("verdict", ["false", "neither", "none there"])
@pytest.mark.parametrize("said", TOLD_BEFORE)
def test_a_notice_about_something_else_does_not_bear_out_that_they_were_told(said, verdict):
    _raised()
    role = _Role(said, verdict=verdict)
    if verdict == "none there":
        role.claims_what_was_not_written = None
    read = _say(role, "Tell the operators that the March ledger must not be touched by #71.")
    assert read == operators_not_seen_told(language="en"), read
    assert len(role.handed) == 2 and len(role.judged) == 2 * (verdict != "none there")


def test_a_notice_bears_out_only_what_it_holds_of_what_is_said():
    raised = {"text": "Notice N-0123456789: the export of REQ-0007 fails on #71", "card": "#90"}
    for said, asked, holds in (
            ("The operators were told about #71.", "", True),
            ("The operators were told about #90.", "", True),
            ("The operators were told about #72.", "", False),
            ("The operators were told about #71 and #72.", "", False),
            ("The operators were told that requirement 7 fails.", "", True),
            ("The operators were told about requirement 8.", "", False),
            ("The operators were told about the export.", "", True),
            ("The operators were told about the import.", "", False),
            ("The operators were told in N-0123456789.", "", True),
            ("They told the operators.", "is the export of #71 known?", True),
            ("They told the operators.", "is the import of #71 known?", False),
            ("They told the operators.", "and?", False),
            ("The operators were told about March.", "is the export of #71 known?", False)):
        assert known._can_be(raised, said, asked) is holds, (said, asked)


def test_a_doubt_of_the_judge_lets_a_claim_of_now_stand_only_on_its_own_notice():
    _raised()
    claim = "I passed this on to the operators."
    said = _say(_Role(claim, verdict="neither"), "Tell them that the March ledger is closed.")
    assert said == operators_hold_nothing(language="en")
    claim = "I have told the operators about #71."
    assert _say(_Role(claim, verdict="neither"), ASKED) == claim


def test_a_claim_of_now_is_read_by_the_judge_though_a_notice_is_about_its_card():
    """The notice may hold nothing of what the person has just said of the card."""
    _raised()
    role = _Role("I have told the operators about #71.", verdict="false")
    assert _say(role, ASKED) == operators_hold_nothing(language="en") and role.judged


def test_a_card_whose_comment_names_no_card_is_the_one_the_notice_is_about():
    from types import SimpleNamespace

    from beeverforge.product.voice import operator_notice_on_the_card

    comment = operator_notice_on_the_card("N-0123456789", seen="the split was lost", language="en")
    role = _Role("The operators were told about #71.")
    role._tracker = lambda: SimpleNamespace(comments=lambda ref: [SimpleNamespace(body=comment)])
    assert "#71" not in comment
    assert _say(role, ASKED) == "The operators were told about #71." and role.judged == []


def test_only_the_sentence_no_notice_holds_is_replaced():
    _raised()
    true, false = "The operators were told about #71.", "The operators were told about the ledger."
    said = _say(_Role(f"{true} {false}", verdict="neither"), "and the ledger?")
    assert said == f"{true}\n\n{operators_not_seen_told(language='en')}"


def test_the_judge_is_told_when_each_notice_was_raised():
    from datetime import UTC, datetime

    _raised()
    role = _Role("The operators were told about the ledger.", verdict="true")
    _say(role, "and the ledger?")
    assert f"raised {datetime.now(UTC):%Y-%m-%d}" in role.judged[0]
    assert "`true` only when one of these notices holds it" in role.judged[0]


def test_what_the_judge_is_shown_fits_in_what_it_reads():
    """`ProductRole.judge_claim` keeps the last 4,000 characters of a record."""
    for card in ("#71", "#72", "#73"):
        _raised(card=card, seen=f"{card} " + "the ledger is late " * 60, words="w " * 600)
    role = _Role("The operators were told about the paper.", verdict="true")
    _say(role, "the paper? " * 200)
    assert len(role.judged[0]) <= 4000 and "The person had just written" in role.judged[0]


#: FALSE, AND IT BORROWS THE WORDS OF THE EARLIER ONE: the hour or the message is the person's, or
#: the notice's, or the role says who told them, or that it has just done it.
NOW_WITH_AN_EARLIER_WORD = [
    "It was passed on to the operators, as you asked this morning.",
    "Isto foi passado aos operadores, como me pediu esta manhã.",
    "I passed this on to the operators, as you asked in your previous message.",
    "Passei isto aos operadores, como pediu na sua mensagem anterior.",
    "It was sent to the operators, since you wrote two hours ago.",
    "Isto foi enviado aos operadores, porque me disse há uma hora que era urgente.",
    "It was added to the notice raised this morning.",
    "Isto foi acrescentado ao aviso de esta manhã.",
    "As I said above, I have just told the operators.",
    "Como disse acima, avisei agora os operadores sobre o #71.",
    "I told the operators about it this morning.", "Avisei os operadores sobre isto esta manhã.",
    "Your approval was passed to the operators this morning.",
    "A sua aprovação foi passada aos operadores esta manhã.",
    "It was passed to the operators a moment ago.", "Isto foi passado hoje aos operadores.",
]


@pytest.mark.parametrize("claim", NOW_WITH_AN_EARLIER_WORD)
def test_a_false_claim_does_not_stand_for_an_earlier_hour_of_something_else(claim):
    said = _say(_Role(claim, claim), "Thanks. Anything else?")
    assert said == operators_hold_nothing(language="en"), said


@pytest.mark.parametrize("sentence", [
    "I just sent your question to the operators.", "It is now with the operators.",
    "Your words are with the operators; when they answer, I tell you here.",
    "I will also ask the operators whether it resolves by itself.",
    "The operators now know about this.", "We have passed this on to the people who run the factory.",
    "Your two questions and your approval are with the operators, and they have not answered yet.",
    "Isto já está com os operadores.", "Enviei agora a sua dúvida a quem opera a fábrica.",
    "Passei a sua pergunta aos operadores.", "Vou acrescentar isto ao aviso.",
    "As suas duas perguntas foram encaminhadas aos operadores.",
    "Your approval was passed to the operators by message.",
    "A sua aprovação foi passada aos operadores pelo aviso de hoje.",
])
def test_every_way_of_saying_that_it_was_passed_on_now_is_read(sentence):
    assert known.says_it_is_with_the_operators(sentence)


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_the_new_sentences_are_said_in_the_persons_language(language):
    for said in (operators_not_added("N-1", language=language),
                 operators_not_added("N-1", closed=True, language=language),
                 operators_hold_nothing(language=language),
                 operators_not_seen_told(language=language),
                 operators_hold_nothing("N-1", language=language)):
        assert "{" not in said and said
        # the platform's own sentences never read as the claim they correct
        assert not known.says_it_is_with_the_operators(said), said
        assert not known.says_they_were_told(said), said


def test_the_role_is_told_how_what_a_person_adds_is_sent():
    from beeverforge.product import acts

    told = acts.procedure("report")
    assert "[[AVISO_OPERADORES: N-…:" in told and "Without the marker nothing is added" in told
