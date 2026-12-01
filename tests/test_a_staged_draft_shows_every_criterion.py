"""#305 — a staged requirement draft shows every criterion, and its approval token covers them all.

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
from beeverforge.product import staging
from beeverforge.product.role import ProductAnswer, RequirementDraft
from tests.test_confirmation_by_click import ADMIN, KEY, _Module, _project
from tests.the_chat_turn import AS_NAMED, CHAT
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
