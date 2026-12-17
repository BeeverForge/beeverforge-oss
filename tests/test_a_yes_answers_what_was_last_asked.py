"""A "yes" answers the question that was just asked — never another one that happens to be waiting
(K2 of the call of 2026-12-11; ADR-0025 and ADR-0028 as amended).

WHAT HAPPENED. The role asked "Should #320 come off the queue until #310 and #315 are delivered?".
The person said "yes". In four seconds the platform answered "Great — I will consider it closed,
then (requirement 21)": an ACCEPTANCE was open for that person (did the delivery of requirement 21
work?), and deterministic code read the bare assent as the verdict of the newest open acceptance
(`followup.acceptance_verdict`) before the role saw the message — although the last thing asked in
that conversation was another question, the role's own. The acceptance was RECORDED as "worked".

THE RULE PINNED HERE. One conversation has one "what was last asked here" (`product/last_asked.py`),
read from the newest line the role or the platform said in it, which says what it asked: a staged
act's confirmation, a platform question (an acceptance), a card's held question, or nothing the
platform settles. A bare assent or refusal settles ONLY that; an older waiting question is settled
when the person names it, or when it is asked again. Every deterministic settler goes through that
one check. And what a mistaken settle did can be undone: the role has an act to reopen an
acceptance, and the operators a command.

  1. the incident, as it happened: the acceptance stays open and the role gets the yes;
  2. the acceptance asked last is settled by a yes — the one asked last, not the newest;
  3. one named is settled whatever was asked last;
  4. every other settler: a staged act, its refusal, a lapsed draft, an expired notice, a card's
     held question, the decisions a reply closes;
  5. reopening: the function, the operator's command, the role's act;
  6. the receipt under a message is said in the message's language (K6).
"""
# ruff: noqa: F811 — `table` and `ledger` are the pinned suite's fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.memory.ledger import ACCEPTANCE, DECISION, fold, open_loop
from beeverforge.memory.transcript import ASKS_MARK, TRANSCRIPT_KIND
from beeverforge.product import door, followup, last_asked, staging, voice
from beeverforge.product.key import product_key
from beeverforge.product.role import ProductAnswer, read_answer
from tests.test_the_conversation_is_pinned import (  # noqa: F401 — fixtures, by name
    ADMIN,
    AGENT,
    ASKED_FOR,
    CLIENT,
    DRAFTED,
    LANG,
    OTHER,
    PLAIN,
    REQUEST,
    ROOM,
    _age_out,
    _asking,
    _Conversation,
    _project,
    _staged,
    _token,
    ledger,
    table,
)
from tests.test_the_conversation_is_pinned import _Module as _PinnedModule

QUESTION_320 = "O #320 deve sair da fila até o #310 e o #315 serem entregues?"


class _Module(_PinnedModule):
    """The pinned suite's module, its acceptance verbs taking what the engine hands them — the
    conversation the reply was written in, and what was last asked there — as the real one does."""

    def settle_acceptance(self, text, **kw):
        self._record("settle_acceptance", text=text)
        from beeverforge.product.module import ProductModule

        return ProductModule.settle_acceptance(self, text, **kw)

    def _judge_acceptance(self, text, **kw):
        from beeverforge.product.module import ProductModule

        return ProductModule._judge_acceptance(self, text, **kw)
ASKS_ABOUT_320 = "e o #320? ele depende do #310 e do #315"


def _acceptance(ledger, subject: str = "21", ts: str = "2026-12-11T09:00:00+00:00"):
    loop = open_loop(ACCEPTANCE, subject, owner=followup.OWNER, about=ROOM, ts=ts,
                     context={"asked_by": CLIENT, "conversation": ROOM})
    ledger.append(loop)
    return loop


def _the_platform_asks(monkeypatch, project, loop, *, thread: str = ROOM) -> None:
    """The platform asks "did it work?" the way it does — through the door's announcement, which
    records the line and what it asks (`door.announce`); the engine behind the door stands in."""
    async def _taken(message, **_kw):
        return door.Ack(accepted=True, id=message.id, conversation=message.conversation)

    monkeypatch.setattr(door, "_admit", _taken)
    assert door.announce_now(project, id=f"delivered-{loop.subject}-{loop.ts}",
                             conversation=thread,
                             text=followup.acceptance_question(loop, agent_name=AGENT,
                                                               language=LANG),
                             asks=last_asked.mark(last_asked.ACCEPTANCE, loop.subject))


def _state(ledger, subject: str):
    """The newest acceptance of `subject`: a reopened one is a new loop beside the closed one."""
    loop = max((x for x in fold(ledger) if x.kind == ACCEPTANCE and x.subject == subject),
               key=lambda x: str(x.ts))
    return loop.state, loop.outcome


def _role_asking_about_320(project, **kw) -> _Module:
    return _Module(project, replies={"#320": ProductAnswer(ok=True, text=QUESTION_320)}, **kw)


# ── 1. the incident ────────────────────────────────────────────────────────────────────────────

def test_the_incident_a_yes_to_the_roles_question_leaves_the_acceptance_open(table, ledger,
                                                                            monkeypatch):
    project = _project()
    loop = _acceptance(ledger)
    _the_platform_asks(monkeypatch, project, loop)
    module = _role_asking_about_320(project)
    talk = _Conversation(project, module)
    assert talk.say(ASKS_ABOUT_320, user=CLIENT) == QUESTION_320

    reply = talk.say("yes", user=CLIENT)

    assert _state(ledger, "21")[0] != "closed", "the yes closed an acceptance nobody had just asked"
    assert module.asked("answer")[-1]["question"] == "yes", "the role never got the yes"
    assert reply == PLAIN.text


def test_every_line_the_role_says_records_what_it_asked(table, ledger, monkeypatch):
    """The record says what each line asked: the platform's acceptance by its subject, the role's
    own answer as nothing the platform settles."""
    project = _project()
    _the_platform_asks(monkeypatch, project, _acceptance(ledger))
    talk = _Conversation(project, _role_asking_about_320(project))
    talk.say(ASKS_ABOUT_320, user=CLIENT)

    rows = [r for r in table.of_kind(product_key(project), TRANSCRIPT_KIND)
            if r["role"] != "person"]
    assert [r["extra"].get(ASKS_MARK) for r in rows] == [
        last_asked.mark(last_asked.ACCEPTANCE, "21"), last_asked.SAID]


# ── 2. the acceptance asked last is settled — that one ─────────────────────────────────────────

def test_a_yes_right_after_the_acceptance_was_asked_settles_it(table, ledger, monkeypatch):
    project = _project()
    loop = _acceptance(ledger)
    module = _role_asking_about_320(project)
    talk = _Conversation(project, module)
    talk.say(ASKS_ABOUT_320, user=CLIENT)
    _the_platform_asks(monkeypatch, project, loop)

    reply = talk.say("sim", user=CLIENT)

    assert _state(ledger, "21") == ("closed", "worked")
    assert reply == followup.accepted_text(loop, agent_name=AGENT, language=LANG)


def test_the_acceptance_settled_is_the_one_asked_last_not_the_newest(table, ledger, monkeypatch):
    project = _project()
    newest = _acceptance(ledger, "7", ts="2026-12-11T10:00:00+00:00")
    asked_last = _acceptance(ledger, "21", ts="2026-12-11T09:00:00+00:00")
    _the_platform_asks(monkeypatch, project, newest)
    _the_platform_asks(monkeypatch, project, asked_last)
    talk = _Conversation(project, _Module(project))

    talk.say("sim", user=CLIENT)

    assert _state(ledger, "21") == ("closed", "worked")
    assert _state(ledger, "7")[0] != "closed"


# ── 3. one named is settled whatever was asked last ────────────────────────────────────────────

@pytest.mark.parametrize("said", ["sim, funcionou", "funcionou", "o requisito 21 funcionou"])
def test_an_acceptance_the_person_names_is_settled_after_the_roles_own_question(
        table, ledger, monkeypatch, said):
    project = _project()
    _the_platform_asks(monkeypatch, project, _acceptance(ledger))
    talk = _Conversation(project, _role_asking_about_320(project))
    talk.say(ASKS_ABOUT_320, user=CLIENT)

    talk.say(said, user=CLIENT)

    assert _state(ledger, "21") == ("closed", "worked")


#: ORDINARY SENTENCES a person says to the role's own question, in every language the platform
#: speaks. None of them says how a delivery went, so none may settle one.
ORDINARY = [
    "Yes, that works.", "yes, I'm working on it", "Yes — the export is broken too",
    "yes, it is fixed on my side", "sim, pode quebrar o requisito 9", "sim, pode quebrar o REQ-9",
    "Sim, resolvido", "sim, isso funciona para mim", "sim, está resolvido", "como funciona a fila?",
    "sim, o requisito 21 pode esperar", "Sim, isso funciona assim mesmo", "sim, fica a funcionar",
    "sí, así funciona", "sí, el requisito 9 está bien", "oui, ça marche", "ja, requirement 9 ok",
]


@pytest.mark.parametrize("said", ORDINARY)
def test_an_ordinary_sentence_names_no_acceptance(said):
    """The word list stays silent on ordinary sentences in every supported language."""
    assert followup.names_an_acceptance(said) is False


@pytest.mark.parametrize("said", ["sim, funcionou", "funcionou", "o requisito 21 funcionou",
                                  "it worked", "yes, it worked", "sim, resolveu", "não funcionou"])
def test_a_verdict_in_the_persons_own_words_names_an_acceptance(said):
    assert followup.names_an_acceptance(said) is True


@pytest.mark.parametrize("said", ORDINARY)
def test_an_ordinary_answer_to_the_roles_question_leaves_the_acceptance_open(
        table, ledger, monkeypatch, said):
    project = _project()
    _the_platform_asks(monkeypatch, project, _acceptance(ledger))
    module = _role_asking_about_320(project)
    talk = _Conversation(project, module)
    talk.say(ASKS_ABOUT_320, user=CLIENT)

    talk.say(said, user=CLIENT)

    assert _state(ledger, "21")[0] != "closed", f"{said!r} closed an acceptance nobody had asked"
    assert module.asked("answer")[-1]["question"] == said


def test_a_yes_to_an_acceptance_that_is_no_longer_open_settles_no_other_one(table, ledger,
                                                                           monkeypatch):
    """What was last asked of the client was acceptance 21, and somebody else closed it. Their
    "sim" is not an answer to acceptance 7, which was asked days before."""
    project = _project()
    older = _acceptance(ledger, "7", ts="2026-12-10T09:00:00+00:00")
    asked_last = _acceptance(ledger, "21", ts="2026-12-11T09:00:00+00:00")
    _the_platform_asks(monkeypatch, project, older)
    _the_platform_asks(monkeypatch, project, asked_last)
    from beeverforge.memory import store
    from beeverforge.memory.ledger import REPLIED, close_by_observation

    store.write(project.name, close_by_observation([asked_last], {
        (ACCEPTANCE, "21", ROOM): REPLIED}))
    module = _role_asking_about_320(project)
    talk = _Conversation(project, module)

    talk.say("sim", user=CLIENT)

    assert _state(ledger, "7")[0] != "closed"
    assert module.asked("answer")[-1]["question"] == "sim"


def test_a_bare_no_to_the_roles_own_question_rejects_no_delivery(table, ledger, monkeypatch):
    project = _project()
    _the_platform_asks(monkeypatch, project, _acceptance(ledger))
    module = _role_asking_about_320(project)
    talk = _Conversation(project, module)
    talk.say(ASKS_ABOUT_320, user=CLIENT)

    talk.say("não", user=CLIENT)

    assert _state(ledger, "21")[0] != "closed"
    assert module.asked("answer")[-1]["question"] == "não"


# ── 4. every other settler goes through the same check ─────────────────────────────────────────

def _a_staged_draft(project):
    module = _Module(project, replies={"PDF": ASKED_FOR}, drafted=DRAFTED)
    talk = _Conversation(project, module)
    talk.say(REQUEST, user=CLIENT)
    assert _staged() is not None
    return module, talk


def test_a_yes_after_the_roles_own_answer_does_not_confirm_a_proposal_still_staged(table, ledger):
    project = _project()
    module, talk = _a_staged_draft(project)
    talk.say("quanto tempo isso leva", user=CLIENT)

    talk.say("sim", user=CLIENT)

    assert not module.asked("propose"), "a yes to another question recorded the proposal"
    assert _staged() is not None, "the proposal is still staged, for its own yes"
    assert module.asked("answer")[-1]["question"] == "sim"


def test_a_yes_right_after_the_proposal_confirms_it(table, ledger):
    """The requester's own yes, right after the line that offered their proposal — which records
    that it asked it — records it."""
    project = _project()
    module, talk = _a_staged_draft(project)

    talk.say("sim", user=CLIENT)

    assert module.asked("propose"), "the yes to the proposal just made recorded nothing"


def test_a_yes_after_the_platform_asked_did_it_work_answers_that_not_the_proposal(
        table, ledger, monkeypatch):
    project = _project()
    module, talk = _a_staged_draft(project)
    _the_platform_asks(monkeypatch, project, _acceptance(ledger))

    talk.say("sim", user=CLIENT)

    assert _state(ledger, "21") == ("closed", "worked")
    assert not module.asked("propose") and _staged() is not None


def test_a_no_after_the_roles_own_answer_does_not_destroy_the_proposal(table, ledger):
    project = _project()
    _module, talk = _a_staged_draft(project)
    talk.say("quanto tempo isso leva", user=CLIENT)

    talk.say("não", user=CLIENT)

    assert _staged() is not None


def test_a_yes_does_not_bring_back_a_lapsed_draft_the_role_did_not_just_offer(table, ledger,
                                                                              monkeypatch):
    project = _project()
    module, talk = _a_staged_draft(project)
    _age_out(monkeypatch)
    talk.say("quanto tempo isso leva", user=CLIENT)     # hears, once, that the draft lapsed
    talk.say("e para o outro relatório", user=CLIENT)   # the role's own answer, nothing staged
    drafts = len(module.asked("draft"))

    reply = talk.say("sim", user=CLIENT)

    assert reply == PLAIN.text, "a bare yes brought back a draft the role was not asking about"
    assert len(module.asked("draft")) == drafts


def test_a_yes_right_after_the_line_that_a_draft_lapsed_brings_it_back(table, ledger,
                                                                       monkeypatch):
    project = _project()
    _module, talk = _a_staged_draft(project)
    _age_out(monkeypatch)
    talk.say("quanto tempo isso leva", user=CLIENT)     # the line says it lapsed, and how back

    reply = talk.say("sim", user=CLIENT)

    assert "Exportar o extrato em PDF" in reply, reply


def test_a_yes_after_the_roles_own_answer_hears_no_expiry_notice(table, ledger, monkeypatch):
    """An expired proposal's notice answers a late yes to THAT proposal — the role's own question
    asked since is answered by the role."""
    project = _project()
    key = staging.key_for(ROOM, CLIENT)
    staging.remember(key, {"kind": "reorder", "numbers": [4, 5], "channel": ROOM},
                     lang=LANG, project=project, person=CLIENT)
    _age_out(monkeypatch)
    assert staging.pending_for(key, project=project) is None       # expired, tombstoned
    module = _role_asking_about_320(project)
    talk = _Conversation(project, module)
    talk.say(ASKS_ABOUT_320, user=CLIENT)

    reply = talk.say("sim", user=CLIENT)

    assert reply != voice.proposal_expired(language=LANG)
    assert module.asked("answer")[-1]["question"] == "sim"


@pytest.mark.parametrize("asked_since, taken", [(False, True), (True, False)],
                         ids=["the-cards-question-last", "another-question-since"])
def test_a_cards_held_question_is_answered_only_while_it_is_what_was_last_asked(
        table, ledger, monkeypatch, asked_since, taken):
    from types import SimpleNamespace

    from beeverforge.memory import transcript
    from beeverforge.product import cards

    project = _project()
    held = SimpleNamespace(request="um card", draft=SimpleNamespace(title="t"), ask="qual tela?",
                           findings=[], kind="ticket", extra={})
    monkeypatch.setattr(cards, "held_question", lambda key, project=None: held)
    monkeypatch.setattr(cards, "close_question", lambda key, project=None: None)
    composed: list = []
    module = _Module(project)
    module.compose_card = lambda **kw: composed.append(kw) or SimpleNamespace(
        ok=False, draft=None, ask="")
    transcript.record(project, thread=ROOM, role="agent", text="Qual tela o card muda?",
                      asks=last_asked.CARD)
    if asked_since:
        transcript.record(project, thread=ROOM, role="agent", text=QUESTION_320,
                          asks=last_asked.SAID)

    _Conversation(project, module).say("a tela de extrato", user=CLIENT)

    assert bool(composed) is taken


def test_a_reply_to_the_platforms_question_closes_no_decision_the_role_asked(table, ledger,
                                                                            monkeypatch):
    project = _project()
    module = _Module(project)
    module.record_decisions(["fechar ou não os cards em Review"], channel=ROOM)
    _the_platform_asks(monkeypatch, project, _acceptance(ledger))
    talk = _Conversation(project, module)

    talk.say("deixa eu olhar com calma amanhã", user=CLIENT)

    [decision] = [x for x in fold(ledger) if x.kind == DECISION]
    assert decision.state != "closed", "a reply to the platform's question closed a decision"


def test_a_conversation_whose_record_cannot_say_keeps_the_order_it_had(table, ledger):
    """No line the role said here is in the record (written before this, or not read): the record
    cannot say what was last asked, and the settlers keep the order they had."""
    project = _project()
    loop = _acceptance(ledger)
    talk = _Conversation(project, _Module(project))

    reply = talk.say("sim", user=CLIENT)

    assert reply == followup.accepted_text(loop, agent_name=AGENT, language=LANG)


def test_in_a_room_what_was_last_asked_of_one_person_is_not_what_was_asked_of_another(
        table, ledger, monkeypatch):
    """A room is several conversations with the role at once: the role's line that answered Ana
    asked Ana. The client's yes answers what was last asked OF THEM — here the platform's "did it
    work?", which answered nobody — not the admin's proposal offered since."""
    project = _project()
    loop = _acceptance(ledger)
    module = _Module(project, replies={"PDF": ASKED_FOR}, drafted=DRAFTED)
    talk = _Conversation(project, module)
    _the_platform_asks(monkeypatch, project, loop)
    talk.say("preciso exportar o extrato em PDF também", user=ADMIN)

    talk.say("sim", user=CLIENT)

    assert _state(ledger, "21") == ("closed", "worked")
    assert not module.asked("propose")


def test_which_act_was_asked_is_compared_by_its_token():
    asked = last_asked.Reader(None, "")
    asked._asked = last_asked.parse(last_asked.staged("key-a|f1"))  # noqa: SLF001
    assert asked.answers(last_asked.STAGED, last_asked.staged_ref("key-a|f1"))
    assert not asked.answers(last_asked.STAGED, last_asked.staged_ref("key-b|f2"))
    assert asked.answers(last_asked.STAGED)


def test_a_module_that_takes_no_last_asked_is_never_handed_a_bare_yes_to_another_question(
        table, ledger, monkeypatch):
    """The engine's own gate: a module written before `asked` (an add-on's, a double) is not asked
    to settle an acceptance with a bare yes to the role's question."""
    project = _project()
    _the_platform_asks(monkeypatch, project, _acceptance(ledger))
    module = _PinnedModule(project, replies={"#320": ProductAnswer(ok=True, text=QUESTION_320)})
    talk = _Conversation(project, module)
    talk.say(ASKS_ABOUT_320, user=CLIENT)

    talk.say("sim", user=CLIENT)

    assert _state(ledger, "21")[0] != "closed"
    assert "sim" not in [c["text"] for c in module.asked("settle_acceptance")]


def test_the_module_settles_no_bare_yes_when_another_question_was_asked_last(table, ledger):
    project = _project()
    loop = _acceptance(ledger)
    module = _Module(project)

    other = module.settle_acceptance("sim", asked=last_asked.Asked(kind=last_asked.SAID))
    asked = module.settle_acceptance("sim", asked=last_asked.Asked(kind=last_asked.ACCEPTANCE,
                                                                   ref="21"))

    assert other is None
    assert asked is not None and asked[0] == "worked" and asked[1].subject == loop.subject


def test_the_delivery_announcement_records_that_it_asks_the_acceptance(ledger, monkeypatch,
                                                                      tmp_path):
    from beeverforge.lifecycle import loops
    from beeverforge.memory.ledger import DELIVERY
    from beeverforge.product import events

    project = _project()
    ledger.append(open_loop(DELIVERY, "21", owner=followup.OWNER, about=ROOM,
                            ts="2026-12-11T09:00:00+00:00", context={"issues": "500"}))
    told: list = []
    monkeypatch.setattr(events, "_tell", lambda project, **kw: told.append(kw) or True)
    monkeypatch.setattr(events, "_delivered_elsewhere", lambda project, delivered: set())
    monkeypatch.setattr("beeverforge.paths.project_memory_dir", lambda p: tmp_path / "mem")

    loops.announce(project, delivered={"500", "#500"})

    assert told and told[0]["asks"] == last_asked.mark(last_asked.ACCEPTANCE, "21")


def test_a_typed_yes_after_a_clicked_one_answers_the_act_the_click_staged(table, ledger):
    """THE SECOND YES IS STAGED BY THE FIRST, WHICHEVER WAY THE FIRST WAS GIVEN (ADR-0047). The
    click's reply asked nothing in the record, so the typed "sim" that followed went to the role
    with the acceptance still staged."""
    from beeverforge.product import confirm

    project = _project()
    module = _asking(project, merged=True, cards=("#31",))
    talk = _Conversation(project, module)
    talk.say(REQUEST, user=CLIENT)

    outcome, _said = confirm.answer_staged(project, token=_token(CLIENT), approved=True,
                                           user=ADMIN, module=module)
    assert outcome == "done" and _staged() is not None, "the click staged nothing to say yes to"

    talk.say("sim", user=ADMIN)

    assert module.asked("accept") == [{"number": 5, "actor": ADMIN}]
    assert _staged() is None


def test_a_click_that_stages_nothing_records_a_reply_that_asks_nothing(table, ledger):
    from beeverforge.product import confirm

    project = _project()
    module = _asking(project)
    _Conversation(project, module).say(REQUEST, user=CLIENT)

    confirm.answer_staged(project, token=_token(CLIENT), approved=True, user=ADMIN, module=module)

    rows = [r for r in table.of_kind(product_key(project), TRANSCRIPT_KIND)
            if r["role"] != "person"]
    assert rows[-1]["extra"].get(ASKS_MARK) == last_asked.SAID


def _rows_of(*lines):
    """Transcript rows as the record keeps them: `(role, text, ts, extra)`."""
    return [{"role": role, "ts": ts, "extra": {"text": text, **extra}}
            for role, text, ts, extra in lines]


def test_a_record_that_cannot_say_answers_yes_for_an_older_row_and_for_an_unreadable_store(
        monkeypatch, caplog):
    """The settlers keep the order they had when the record cannot say: a line written before
    the record said what it asked, and a store that cannot be read (said in the log)."""
    from beeverforge.memory import transcript

    older = _rows_of(("agent", "Did it work?", "2026-12-11T09:00:00+00:00", {}))
    monkeypatch.setattr(transcript, "newest_rows", lambda *_a, **_k: older)
    asked = last_asked.Reader(None, "room", before="2026-12-11T10:00:00+00:00")
    assert not asked.asked.known and asked.answers(last_asked.ACCEPTANCE)

    def _down(*_a, **_k):
        raise OSError("the store did not answer")

    monkeypatch.setattr(transcript, "newest_rows", _down)
    asked = last_asked.Reader(None, "room", before="2026-12-11T10:00:00+00:00")
    assert not asked.asked.known and asked.answers(last_asked.ACCEPTANCE)
    assert "BEEVERFORGE_LAST_ASKED_UNREAD" in caplog.text


def test_in_a_busy_room_a_person_nothing_was_asked_of_in_the_window_is_not_asked_by_default(
        monkeypatch):
    """The newest rows are the ones other people had with the role. When none of them asked THIS
    person, their yes is the role's to read, not the old order's guess ("known" must not turn
    into "cannot say" because the room is busy)."""
    from beeverforge.memory import transcript

    busy = _rows_of(*[("agent", f"answer {i}", f"2026-12-11T09:{i:02d}:00+00:00",
                       {"in_reply_to": f"m{i}"}) for i in range(30)])
    busy += _rows_of(*[("person", f"question {i}", f"2026-12-11T08:{i:02d}:00+00:00",
                        {"id": f"m{i}", "actor": "U0OTHER"}) for i in range(30)])
    monkeypatch.setattr(transcript, "newest_rows", lambda *_a, **_k: busy)

    asked = last_asked.Reader(None, "room", before="2026-12-11T10:00:00+00:00", speaker=CLIENT)

    assert asked.asked.kind == last_asked.SAID
    assert not asked.answers(last_asked.ACCEPTANCE)


# ── 5. reopening what was settled by mistake ───────────────────────────────────────────────────

def test_an_acceptance_closed_by_mistake_is_reopened_once_and_says_what_it_did(table, ledger,
                                                                               monkeypatch):
    project = _project()
    _acceptance(ledger)
    talk = _Conversation(project, _Module(project))
    talk.say("sim", user=CLIENT)
    assert _state(ledger, "21") == ("closed", "worked")
    told: list = []
    monkeypatch.setattr("beeverforge.product.events._tell",
                        lambda project, **kw: told.append(kw) or True)

    first = followup.reopen_acceptance(project, "21", by=ADMIN, why="closed by a yes to another "
                                                                   "question")
    second = followup.reopen_acceptance(project, "21", by=ADMIN)

    assert first.state == "reopened" and "worked" in first.said
    assert _state(ledger, "21")[0] == "open"
    assert second.state == "open" and "nothing" in second.said.lower()
    [asked] = told
    assert asked["asks"] == last_asked.mark(last_asked.ACCEPTANCE, "21")
    assert asked["conversation"] == ROOM


def test_nothing_to_reopen_and_a_release_are_said_and_change_nothing(table, ledger):
    project = _project()
    assert followup.reopen_acceptance(project, "99", by=ADMIN).state == "none"
    release = open_loop(ACCEPTANCE, "release-12", owner=followup.OWNER, about=ROOM,
                        ts="2026-12-11T09:00:00+00:00",
                        context={"release_issue": "12", "conversation": ROOM})
    ledger.append(release)
    from beeverforge.memory.ledger import close_by_observation

    ledger.extend(close_by_observation(ledger, {(ACCEPTANCE, "release-12", ROOM): "worked"}))
    before = list(ledger)
    assert followup.reopen_acceptance(project, "release-12", by=ADMIN).state == "release"
    assert ledger == before


async def test_the_operators_command_reopens_it_and_is_idempotent(table, ledger, monkeypatch):
    from beeverforge import actions
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor

    project = _project()
    _acceptance(ledger)
    _Conversation(project, _Module(project)).say("sim", user=CLIENT)
    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_k: (object(), project, None))
    monkeypatch.setattr("beeverforge.product.events._tell", lambda project, **kw: True)
    operator = Actor(id="ops", via="cli", admin=True)

    done = await actions.perform("reopen_acceptance", by=operator, project=PROJECT_NAME,
                                 requirement="21")
    again = await actions.perform("reopen_acceptance", by=operator, project=PROJECT_NAME,
                                  requirement="REQ-0021")

    assert done.ok and "reopened" in done.message.lower(), done.message
    assert again.ok and "nothing to do" in again.message.lower(), again.message
    assert _state(ledger, "21")[0] == "open"
    assert done.data["state"] == "reopened" and again.data["state"] == "open"


PROJECT_NAME = "books"


def test_the_role_reopens_an_acceptance_it_settled_by_mistake_with_its_act(table, ledger,
                                                                           monkeypatch):
    project = _project()
    _acceptance(ledger)
    monkeypatch.setattr("beeverforge.product.events._tell", lambda project, **kw: True)
    said = ("Entendi — o sim era para o #320, não para o requisito 21. Reabro a pergunta sobre o "
            "requisito 21. [[REABRIR_ACEITE: 21]]")
    module = _Module(project, replies={"não era isso": read_answer(said)})
    talk = _Conversation(project, module)
    talk.say("sim", user=CLIENT)
    assert _state(ledger, "21") == ("closed", "worked")

    reply = talk.say("não era isso, o sim era para o #320", user=CLIENT)

    assert _state(ledger, "21")[0] == "open"
    assert "[[" not in reply and "requisito 21" in reply


def test_the_act_is_read_from_the_roles_answer():
    answer = read_answer("Reabro. [[REABRIR_ACEITE: 21]]")
    assert answer.reopen == ["21"] and "[[" not in answer.text


# ── 6. the receipt follows the message's language (K6) ─────────────────────────────────────────

async def test_the_receipt_under_a_message_is_in_the_messages_language(monkeypatch, tmp_path):
    """The project speaks Portuguese; the person writes in English: the door's "working on it"
    is in English, the language the turn answers in (`product/language.py`)."""
    from beeverforge.product.engine import Message
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    project = _project()
    ProjectRegistry().add(project)

    class _Engine:
        async def start_workflow(self, *_a, **_kw):
            return None

        def get_workflow_handle(self, _wid):
            class _Handle:
                async def query(self, *_a, **_kw):
                    return {"state": "queued", "ahead": 0}

            return _Handle()

    said = "Could you check whether the export still works after the last change?"
    ack = await door.receive(Message(project=project.name, conversation="person:ana",
                                     speaker="ana", text=said), project=project, client=_Engine())

    assert ack.text == voice.on_it(language="en", agent_name=AGENT, seed=said)
    assert ack.language == "en"


# ── 5b. reopening says only what happened ──────────────────────────────────────────────────────

class _DownSink:
    """The telemetry store at its lowest layer: it raises when read and when written, as the
    real store's sinks do (`query.StoreUnreadable`). `down=False` lets reads through."""

    def __init__(self, *, reads: bool = False, writes: bool = False):
        self.reads, self.writes = reads, writes
        self.written: list = []

    def records_of_kind(self, *_a, **_kw):
        if self.reads:
            from beeverforge.observability.query import StoreUnreadable

            raise StoreUnreadable("the store did not answer")
        return []

    def record(self, row):
        if self.writes:
            raise OSError("the store did not take the row")
        self.written.append(row)


def _store_down(monkeypatch, **kw) -> _DownSink:
    """The REAL `memory.store` over a sink that is down: nothing of the ledger is doubled."""
    sink = _DownSink(**kw)
    monkeypatch.setattr("beeverforge.api.metrics_view._configured_sink",
                        lambda *a, **k: sink)
    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda *a, **k: sink)
    return sink


def test_a_ledger_that_cannot_be_read_is_unread_never_nothing_to_reopen(monkeypatch):
    project = _project()
    _store_down(monkeypatch, reads=True)

    done = followup.reopen_acceptance(project, "21", by=ADMIN)

    assert done.state == followup.UNREAD and "could not be read" in done.said


def test_a_reopening_the_ledger_did_not_take_is_not_said_reopened(table, ledger, monkeypatch):
    """The loop's row did not land (the store's write answers 0): nothing is open again, nothing
    is asked, and the person is told so — never "reopened"."""
    project = _project()
    _acceptance(ledger)
    _Conversation(project, _Module(project)).say("sim", user=CLIENT)
    assert _state(ledger, "21") == ("closed", "worked")
    told: list = []
    monkeypatch.setattr("beeverforge.product.events._tell",
                        lambda project, **kw: told.append(kw) or True)
    from beeverforge.memory import store

    monkeypatch.setattr(store, "write", lambda project, loops, **_k: 0)

    done = followup.reopen_acceptance(project, "21", by=ADMIN)

    assert done.state == followup.NOT_WRITTEN and done.loop is None
    assert "nothing was reopened" in done.said and "Reopened" not in done.said
    assert told == [], "a question was asked that no open loop backs"
    assert _state(ledger, "21")[0] == "closed"


def test_a_question_that_could_not_be_asked_again_is_said_reopened_but_not_asked(
        table, ledger, monkeypatch):
    project = _project()
    _acceptance(ledger)
    _Conversation(project, _Module(project)).say("sim", user=CLIENT)
    monkeypatch.setattr("beeverforge.product.events._tell", lambda project, **kw: False)

    done = followup.reopen_acceptance(project, "21", by=ADMIN)

    assert done.state == followup.REOPENED and done.asked is False
    assert _state(ledger, "21")[0] == "open"
    assert "asked again" not in done.said.replace("could not be asked again", "")
    assert "could not be asked again" in done.said


def test_the_sentence_does_not_date_the_close_by_when_it_was_asked(table, ledger, monkeypatch):
    """The only time the loop carries is when it was OPENED: that is not when it was closed."""
    project = _project()
    _acceptance(ledger, ts="2026-12-01T09:00:00+00:00")
    _Conversation(project, _Module(project)).say("sim", user=CLIENT)
    monkeypatch.setattr("beeverforge.product.events._tell", lambda project, **kw: True)

    done = followup.reopen_acceptance(project, "21", by=ADMIN)

    assert done.state == followup.REOPENED and "2026-12-01" not in done.said


async def test_the_operators_row_is_for_a_product_admin_and_refuses_anybody_else(
        table, ledger, monkeypatch):
    from beeverforge import actions
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor

    project = _project()
    _acceptance(ledger)
    _Conversation(project, _Module(project)).say("sim", user=CLIENT)
    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_k: (object(), project, None))
    monkeypatch.setattr("beeverforge.product.events._tell", lambda project, **kw: True)

    refused = await actions.perform("reopen_acceptance", by=Actor(id=CLIENT, via="api"),
                                    project=PROJECT_NAME, requirement="21")
    allowed = await actions.perform("reopen_acceptance", by=Actor(id=ADMIN, via="api"),
                                    project=PROJECT_NAME, requirement="21")

    assert not refused.ok and refused.code == "denied", refused.message
    assert allowed.ok and allowed.data["state"] == "reopened"


def _reopening_role(project):
    said = ("Entendi — o sim era para o #320, não para o requisito 21. Reabro a pergunta sobre o "
            "requisito 21. [[REABRIR_ACEITE: 21]]")
    return _Module(project, replies={"não era isso": read_answer(said)})


def test_somebody_not_asked_cannot_have_the_role_undo_another_persons_answer(
        table, ledger, monkeypatch):
    """The acceptance was asked of the client; a member of the room who is neither the client
    nor a product admin tells the role "that yes was for something else": the answer stands."""
    project = _project()
    _acceptance(ledger)
    monkeypatch.setattr("beeverforge.product.events._tell", lambda project, **kw: True)
    talk = _Conversation(project, _reopening_role(project))
    talk.say("sim", user=CLIENT)
    assert _state(ledger, "21") == ("closed", "worked")

    reply = talk.say("não era isso, o sim era para o #320", user=OTHER)

    assert _state(ledger, "21") == ("closed", "worked")
    assert "Reabro" not in reply, "the role said it reopened what was refused"
    assert "requisito 21" in reply


def test_a_product_admin_may_have_the_role_reopen_it(table, ledger, monkeypatch):
    project = _project()
    _acceptance(ledger)
    monkeypatch.setattr("beeverforge.product.events._tell", lambda project, **kw: True)
    talk = _Conversation(project, _reopening_role(project))
    talk.say("sim", user=CLIENT)

    talk.say("não era isso, o sim era para o #320", user=ADMIN)

    assert _state(ledger, "21")[0] == "open"
