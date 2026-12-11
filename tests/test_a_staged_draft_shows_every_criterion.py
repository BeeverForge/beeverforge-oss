"""#305 — a staged requirement draft is never approved unread: every criterion is reachable, and
its approval token covers them all.

THE RULE, AS AMENDED 2026-12-09 (ADR-0047). The message that proposes a requirement is SHORT: the
role's lead, the title, two or three bullets saying what it would mean, how many criteria the full
text has and how to read them all. The WHOLE text is one step away and never lost: the person says
*show it* (a word list, no model call, the proposal stays staged), and the structured reply
(`Reply.proposal`) always carries the title, every criterion, the open questions, the record's
language and the summary. The yes records exactly the staged text. The readers below (the panel's
pending rows, `product pending`, `act product_pending`) still show every criterion, numbered.

THE DEFECT. `staging._proposal_summary` is what a person reads before approving a staged draft
(`beeverforge product pending`, `act product_pending` and its `--json` `text`, the panel's mirror),
and `proposal_token` hashes the same summary. It kept only the draft's first eight acceptance
criteria, joined on one line, and nothing said the list was cut. A draft with 22 criteria showed 8:
the person declined it as incomplete, and could as easily have approved criteria 9 to 22 unread.
Two drafts that differed only after criterion 8 hashed the same, so a button posted for one
approved the other. The draft's body was cut the same way, at 800 characters.

Every test drives the real `_proposal_summary`, `proposal_token`, `remember` and the readers' own
functions.
"""
from __future__ import annotations

import asyncio
import json
import re
from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.product import engine, staging
from beeverforge.product.role import _DRAFT_SCHEMA, ProductAnswer, RequirementDraft
from tests.test_confirmation_by_click import ADMIN, KEY, _Module, _project
from tests.the_chat_turn import AS_NAMED, CHAT, chat_turn
from tests.the_sink_door import SINK_DOOR

PROJECT = SimpleNamespace(name="books", language="pt-BR")
ROOM = "books"
CRITERIA = [f"o item {i:02d} aparece no relatório" for i in range(1, 23)]


def _draft(criteria=None, *, title="Relatório de vendas", body=None):
    """A requirement draft as `engine` stages it (engine.py's `remember(thread, {...})`)."""
    criteria = list(CRITERIA if criteria is None else criteria)
    if body is None:
        draft = RequirementDraft(title=title, must_be_true=criteria)
        answer = ProductAnswer(ok=True, text="Vou registrar.", is_request=True, draft=draft)
    else:
        # `body` is what the summary reads first; the drafter's model has no such field, so a
        # stand-in draft carries it, in a stand-in answer the model would not accept it into
        draft = SimpleNamespace(title=title, body=body, must_be_true=criteria)
        answer = SimpleNamespace(ok=True, text="Vou registrar.", is_request=True, draft=draft)
    return {"kind": "draft", "number": 7, "answer": answer}


def _changed(index: int, text: str) -> list[str]:
    criteria = list(CRITERIA)
    criteria[index] = text
    return criteria


def _missing_numbered(text: str, *, indent: str = "") -> list[int]:
    """Which of criteria 1..22 has no line of its own reading `N. text` exactly. `indent` is the
    leading whitespace a reader that nests the lines under a row allows (#825)."""
    return [i for i, c in enumerate(CRITERIA, start=1)
            if not re.search(rf"^{indent}{i}\. {re.escape(c)}$", text, re.MULTILINE)]


@pytest.fixture(autouse=True)
def durable_store(monkeypatch):
    """The store `remember` mirrors into and every reader reads, in memory."""
    from tests.test_the_panel_is_a_channel import _Sink

    store = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: store)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: store.of_kind(project, kind,
                                                                             limit))
    staging._reset_for_tests()
    pc._PENDING.clear()
    yield store
    staging._reset_for_tests()
    pc._PENDING.clear()


@pytest.fixture
def resolvable_product(monkeypatch):
    """The project the product rows resolve, so the reader under test is reached at all."""
    from beeverforge.actions import catalog

    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_kw: (object(), PROJECT, None))


def _stage_the_22_criterion_draft() -> str:
    key = staging.key_for(ROOM, "ana")
    staging.remember(key, _draft(), lang="pt-BR", project=PROJECT, person="ana")
    return key


# ═══ the summary a person reads holds every criterion, numbered ═════════════════════════════════

def test_the_summary_shows_every_criterion_numbered():
    for language in ("pt-BR", "en"):
        said = staging._proposal_summary(_draft(), language=language)
        missing = _missing_numbered(said)
        assert not missing, f"criteria {missing} are not in the {language} summary:\n{said}"


# ═══ every reader passes it through whole ═══════════════════════════════════════════════════════

def test_product_pending_rows_show_every_criterion(resolvable_product):
    from beeverforge import actions
    from beeverforge.actions.base import Actor

    _stage_the_22_criterion_draft()
    outcome = asyncio.run(actions.perform("product_pending",
                                          by=Actor(id="t", display="t", admin=True),
                                          project="books"))

    assert outcome.ok, outcome.message
    text = outcome.data["pending"][0]["text"]
    assert not _missing_numbered(text), f"criteria {_missing_numbered(text)} missing:\n{text}"


def test_the_product_pending_verb_prints_every_criterion(resolvable_product):
    from typer.testing import CliRunner

    from beeverforge.cli import app as cli

    _stage_the_22_criterion_draft()
    result = CliRunner().invoke(cli, ["product", "pending", "books"])

    assert result.exit_code == 0, result.output
    # `product pending` indents a row's lines under the row (#825)
    missing = _missing_numbered(result.output, indent=r"\s*")
    assert not missing, f"criteria {missing} missing:\n{result.output}"


def test_act_product_pending_json_text_holds_every_criterion(resolvable_product):
    from typer.testing import CliRunner

    from beeverforge.cli import app as cli

    _stage_the_22_criterion_draft()
    result = CliRunner().invoke(cli, ["act", "product_pending", "--param", "project=books",
                                      "--json"])

    assert result.exit_code == 0, result.output
    text = json.loads(result.output)["data"]["pending"][0]["text"]
    assert not _missing_numbered(text), f"criteria {_missing_numbered(text)} missing:\n{text}"


def test_the_panels_messages_route_shows_every_criterion():
    from beeverforge.api.app import channel_messages

    _stage_the_22_criterion_draft()
    pending = channel_messages("books")["pending"]

    assert len(pending) == 1, pending
    text = pending[0]["text"]
    assert not _missing_numbered(text), f"criteria {_missing_numbered(text)} missing:\n{text}"


# ═══ the token covers every criterion, and the whole body ═══════════════════════════════════════

def test_two_drafts_differing_only_in_criterion_nine_never_share_a_token():
    one = _draft()
    other = _draft(_changed(8, "o item 09 some do relatório"))
    assert staging.proposal_token(KEY, one) != staging.proposal_token(KEY, other)


def test_two_drafts_differing_only_in_criterion_twenty_two_never_share_a_token():
    one = _draft()
    other = _draft(_changed(21, "o item 22 some do relatório"))
    assert staging.proposal_token(KEY, one) != staging.proposal_token(KEY, other)


def test_two_drafts_differing_only_past_body_character_800_never_share_a_token():
    head = "O relatório de vendas lista cada venda do dia. " * 20
    assert len(head) > 800, "setup: the bodies must agree past character 800"
    one = _draft(body=head + "Ordenado por valor.")
    other = _draft(body=head + "Ordenado por data.")

    assert staging.proposal_token(KEY, one) != staging.proposal_token(KEY, other)
    assert "Ordenado por valor." in staging._proposal_summary(one), "the body's tail is not shown"


# ═══ end to end: a stale button does not approve the draft staged after it ═════════════════════

class _Proposing(_Module):
    def __init__(self):
        super().__init__()
        self.proposed: list = []

    def propose(self, answer, **_kw):
        self.proposed.append(answer)
        return SimpleNamespace(ok=True, number=7, url="", detail="", ref="")


def test_a_button_for_one_draft_does_not_approve_the_draft_staged_after_it():
    pc.forget(KEY)
    pc.remember(KEY, _draft())
    token = pc.proposal_token(KEY, pc.pending_for(KEY))
    replacement = _changed(14, "o item 15 some do relatório")
    pc.remember(KEY, _draft(replacement))
    mod = _Proposing()

    reply = pc.confirm_by_click(_project(), people=AS_NAMED, via=CHAT, token=token,
                                approved=True, user=ADMIN, module=mod)

    assert reply and "diferente do que estava neste botão" in reply, reply
    assert mod.proposed == [], "the button posted for the first draft approved the second"
    staged = pc.pending_for(KEY)["answer"].draft.must_be_true
    assert staged == replacement, "the replacement was destroyed"


# ═══ the message is short, the whole text is one step away (ADR-0047, amended 2026-12-09) ═══════
#
# A person wrote Portuguese on a project that records in English. The platform's frame was the
# English title and 22 long criteria after a Portuguese lead: about 830 words, in the wrong
# language, and nobody read it. The message is now short and in the person's language; the whole
# text is reached by saying *show it* and by the structured reply, and the yes records the same
# text it always did.

from tests.test_product_channel import _Module as _TheModel  # noqa: E402
from tests.test_product_channel import _project as _the_project  # noqa: E402

LONG_CRITERIA = [f"item {i:02d} appears in the sales report, grouped by month and by region"
                 for i in range(1, 23)]
SUMMARY = ["Um relatório de vendas por mês e por região", "Cada item aparece uma só vez"]


def _answer(*, summary=None, criteria=None, questions=(), title="Sales report"):
    draft = RequirementDraft(title=title, must_be_true=list(criteria or LONG_CRITERIA),
                             questions=list(questions),
                             **({"summary": summary} if summary is not None else {}))
    return ProductAnswer(ok=True, text="Vou registar.", is_request=True, draft=draft)


class _NoModelIsAsked(_TheModel):
    """`show it` is a word list: once the proposal is staged (`armed`), a model asked to judge the
    answer, to draft again or to answer, fails the test."""

    armed = False

    def confirmed(self, reply, *, proposal):
        raise AssertionError("the model was asked to judge a word list's answer")

    def draft(self, request, **kw):
        assert not self.armed, "the model was asked to draft again"
        return super().draft(request, **kw)

    def answer(self, question, **kw):
        assert not self.armed, "the model was asked to answer a request to see the text"
        return super().answer(question, **kw)


def _the_project_speaking(spoken: str, recorded: str = "en"):
    return _the_project().model_copy(update={"language": spoken, "recorded_language": recorded})


def _proposed(spoken="pt-BR", recorded="en", **kw):
    project = _the_project_speaking(spoken, recorded)
    module = _NoModelIsAsked(draft=_answer(**kw))
    reply = engine.offer_draft(project, request="x", user="U1", thread="t1", module=module)
    module.armed = True
    return project, module, reply


def _words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def test_the_proposal_for_a_portuguese_speaker_is_short_and_in_portuguese():
    _project_, _module, reply = _proposed(summary=SUMMARY)
    text = reply.text

    assert _words(text) <= 80, f"{_words(text)} words:\n{text}"
    assert "*Sales report*" in text
    for bullet in SUMMARY:
        assert bullet in text
    assert "22" in text and "inglês" in text, "the count, and the language the text is written in"
    assert "mostra" in text.lower() and "*sim*" in text
    assert "item 05" not in text and "item 22" not in text, "the criteria are one step away"
    assert not re.search(r"\b(Here's|understood|Reply|yes|show|written|criteria)\b", text), text


def test_a_missing_summary_falls_back_to_the_first_two_criteria():
    _project_, _module, reply = _proposed(summary=None)

    assert LONG_CRITERIA[0] in reply.text and LONG_CRITERIA[1] in reply.text
    assert LONG_CRITERIA[2] not in reply.text


def test_a_draft_written_before_the_summary_existed_still_parses():
    draft = RequirementDraft.model_validate_json('{"title": "t", "must_be_true": ["x"]}')
    assert draft.summary == []
    assert '"summary": [str]' in _DRAFT_SCHEMA, "the drafter is never asked for it"


def test_the_english_speaker_on_an_english_project_gets_an_english_frame_without_a_language_line():
    _project_, _module, reply = _proposed("en", "en", summary=["A sales report by month"])

    assert "Reply *yes*" in reply.text and "show it" in reply.text.lower()
    assert "written in" not in reply.text, "the record's language is the person's: nothing to say"


def test_the_structured_reply_always_carries_the_whole_proposal():
    _project_, _module, reply = _proposed(summary=SUMMARY, questions=["Which currency?"])

    proposal = reply.proposal
    assert proposal is not None
    assert proposal.title == "Sales report"
    assert proposal.criteria == LONG_CRITERIA, "every criterion, in the record's words"
    assert proposal.questions == ["Which currency?"]
    assert proposal.record_language == "en"
    assert proposal.summary == SUMMARY
    assert reply.model_dump(mode="json")["proposal"]["criteria"] == LONG_CRITERIA, (
        "the chat API dumps the reply: the page reads it from there")


def test_the_chat_api_reply_names_the_proposal_beside_the_token(monkeypatch):
    """`product_say`'s data carries `proposal` whole, next to the token and the labels."""
    from beeverforge import actions
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor
    from beeverforge.product import door

    project, _module, offered = _proposed(summary=SUMMARY, questions=["Which currency?"])

    async def _connected():
        return object(), None

    async def _converse(message, *, project=None, **_kw):
        return door.Ack(accepted=True, id=message.id, state="done", text=""), [offered]

    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_kw: (object(), project, None))
    monkeypatch.setattr(catalog, "_connected", _connected)
    monkeypatch.setattr(door, "converse", _converse)

    outcome = asyncio.run(actions.perform("product_say", by=Actor(id="U1", display="u", admin=True),
                                          project="books", message="x"))

    assert outcome.ok, outcome.message
    assert outcome.data["proposal"]["criteria"] == LONG_CRITERIA
    assert outcome.data["proposal"]["questions"] == ["Which currency?"]
    assert outcome.data["proposal"]["summary"] == SUMMARY
    assert outcome.data["token"] and outcome.data["asks"] is True


@pytest.mark.parametrize("words", ["show it", "Show me", "mostra", "Mostrar!", "ver tudo",
                                   "full text", "mostre", "mostrar tudo", "mostra tudo"])
def test_the_words_show_it_answer_with_the_whole_frame_and_keep_the_proposal_staged(words):
    project, module, first = _proposed(summary=SUMMARY, questions=["Which currency?"])

    shown = chat_turn(project, text=words, user="U1", thread="t1", module=module)

    for number, criterion in enumerate(LONG_CRITERIA, start=1):
        assert criterion in shown, f"criterion {number} is missing from the whole frame"
    assert "Which currency?" in shown, "the open questions are part of the whole"
    assert "Foi isto que eu entendi" in shown, "the frame as it was, in the person's language"
    assert pc.pending_for("t1", project=project) is not None, "showing it consumed the proposal"
    assert module.proposed == []


def test_a_yes_after_show_it_records_exactly_the_staged_text():
    project, module, _first = _proposed(summary=SUMMARY)
    staged = pc.pending_for("t1", project=project)["answer"].draft.must_be_true

    chat_turn(project, text="mostra", user="U1", thread="t1", module=module)
    chat_turn(project, text="sim", user="U1", thread="t1", module=module)

    assert staged == LONG_CRITERIA
    assert [a.draft.must_be_true for a, _who in module.proposed] == [LONG_CRITERIA]


def test_show_it_with_nothing_staged_is_an_ordinary_message():
    project = _the_project_speaking("en", "en")
    module = _TheModel(answer="Here is what I know.")

    said = chat_turn(project, text="show it", user="U1", thread="t9", module=module)

    assert "Here is what I know." in said


def test_show_it_is_not_taken_for_a_sentence_that_only_contains_the_words():
    project, module, _first = _proposed(summary=SUMMARY)
    module.confirmed = lambda reply, *, proposal: "neither"
    module.answer = lambda question, **kw: ProductAnswer(ok=True, text="resposta")
    shown = chat_turn(project, text="mostra o relatório de ontem", user="U1", thread="t1",
                      module=module)

    assert LONG_CRITERIA[7] not in shown


def test_the_whole_frame_for_a_portuguese_speaker_is_portuguese_except_the_title_and_criteria():
    project, module, _first = _proposed(summary=SUMMARY)

    shown = chat_turn(project, text="mostra", user="U1", thread="t1", module=module)

    frame = shown
    for criterion in LONG_CRITERIA:
        frame = frame.replace(criterion, "")
    frame = frame.replace("Sales report", "")
    assert not re.search(r"\b(Here's|understood|would mean|Reply|yes|written)\b", frame), frame
    assert "sim" in frame


def test_a_european_portuguese_speaker_reads_registar_not_registrar():
    project, _module, reply = _proposed("pt-PT", summary=SUMMARY)

    assert "registar" in reply.text and "registrar" not in reply.text, reply.text
