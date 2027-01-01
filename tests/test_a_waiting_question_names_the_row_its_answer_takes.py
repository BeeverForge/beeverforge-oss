"""A question that waits names the catalogue row its answer is admitted as, and the card that row's
decision depends on, so a page asks `GET /api/v1/may` before it offers the buttons.

SEEN IN THE PANEL: the read named neither, so the page asked about `product_answer` for every staged
proposal. An administrator who is no product owner was offered an answer the core then refused.

Driven through the routes: the read, `GET /api/v1/may` and the answer, as the same person."""

from __future__ import annotations

import json
import logging

import pytest
from fastapi.testclient import TestClient

from beeverforge import actions
from beeverforge.memory import messages
from beeverforge.ops import notice
from beeverforge.product import staging
from beeverforge.product.confirm import _EXECUTORS
from tests import test_two_writes_are_decided_by_the_policy as writes
from tests import test_what_a_caller_may_do_on_a_card as cards
from tests.the_sink_door import SINK_DOOR

deployment = writes.deployment
board = cards.board
_clean = writes._clean

ASKER = "req@acme.test"
CARD = "12"


@pytest.fixture(autouse=True)
def _no_notice_raised_yet():
    """A notice raised twice in a day is told once, and the process remembers it across tests."""
    notice._reset_for_tests()
    yield
    notice._reset_for_tests()


def _entry(kind: str, **more) -> dict:
    """A proposal of `kind` about card 12, spelled as the role stages it."""
    if kind == "batch":
        return {"kind": "batch", "of": "close", "items": [{"kind": "close", "number": CARD}], **more}
    if kind == "together":
        return {"kind": "together", "parts": [{"kind": "queue", "numbers": [CARD]}], **more}
    if kind == "manual_verify":
        # as a breakdown asks it: `number` is the REQUIREMENT, and the card is in `card`
        return {"kind": kind, "card": f"#{CARD}", "number": 3, "criteria": ["it looks right"], **more}
    return {"kind": kind, "number": CARD, "instruction": "make it blue", **more}


def _stage(project, entry: dict, *, by: str = ASKER) -> str:
    """Stage it in the project's room for `by`, as a turn does; its token."""
    key = staging.key_for(project.name, by)
    staging.remember(key, entry, lang="en", project=project, person=by)
    return staging.proposal_token(key, staging.pending_for(key, project=project))


def _plain(project) -> str:
    assert messages.ask(project.name, "Go on with the round?", token="round-7", approve="Yes",
                        reject="No", channel=project.name)
    return "round-7"


def _notice(project) -> str:
    """A role's notice to the operators, about card 12."""
    raised = notice.notify(project, seen="the runner has no disk left", card=CARD,
                           on_the_card=False)
    assert raised.inbox, raised
    return raised.token


def _read(client, bearer: str, token: str, project: str = "demo") -> dict:
    said = client.get(f"/api/v1/messages/{project}", headers=writes._as(bearer))
    assert said.status_code == 200, said.text
    [found] = [q for q in said.json()["pending"] if q["token"] == token]
    return found


def _answer(client, bearer: str, token: str, word: str, project: str = "demo"):
    return client.post(f"/api/messages/{project}/answer", headers=writes._as(bearer),
                       json={"token": token, "answer": word})


def _may(client, bearer: str, question: dict, project: str = "demo") -> bool:
    """What `GET /api/v1/may` answers a page that asks with what the question told it."""
    card = f"&card={question['issue']}" if question["issue"] else ""
    said = client.get(f"/api/v1/may?project={project}{card}", headers=writes._as(bearer))
    assert said.status_code == 200, said.text
    return said.json()["actions"][question["action"]]["allowed"]


@pytest.fixture
def performed(monkeypatch):
    """The gate behind the admission, stood in for: this file is about who is let through to it."""
    ran: list[str] = []

    def gate(_project, *, token, **_kw):
        ran.append(token)
        return "done", "recorded"

    monkeypatch.setattr("beeverforge.product.confirm.answer_staged", gate)
    return ran


# ── what the read says ──────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ask, action", [(_plain, "ask"), (_notice, "notice_answer")])
def test_a_question_that_stages_nothing_depends_on_no_card(deployment, ask, action):
    client, project, tokens = deployment

    question = _read(client, tokens["operator"], ask(project))

    # the notice is about card 12 and says so in its text; whether it may be answered does not
    # depend on it, so there is no card to ask about
    assert (question["action"], question["issue"]) == (action, "")


@pytest.mark.parametrize("entry, action, issue", [
    pytest.param(_entry("fact", term="close"), "product_note_fact", "", id="about no card"),
    pytest.param(_entry("close"), "product_close_card", "", id="the row does not depend on its card"),
    pytest.param(_entry("adjust"), "product_adjust", CARD, id="another pass"),
    pytest.param(_entry("instruct", number=f"#{CARD}"), "product_adjust", CARD, id="as people type it"),
    pytest.param(_entry("accept_change"), "product_accept_change", CARD, id="that is it"),
    pytest.param(_entry("correct", card="## Problem\n\nthe text"), "product_correct_card", CARD,
                 id="card holds the card's text"),
    pytest.param(_entry("manual_verify"), "product_accept_change", CARD,
                 id="number holds the requirement's"),
    pytest.param(_entry("batch", of="correct", items=[_entry("correct"), _entry("correct")]),
                 "product_correct_card", CARD, id="several decisions about one card"),
    pytest.param(_entry("batch", of="correct", items=[_entry("correct"), _entry("correct", number="13")]),
                 "product_correct_card", "", id="several cards"),
    pytest.param(_entry("together", parts=[_entry("adjust"), _entry("adjust", number="13")]),
                 "product_adjust", "", id="several cards under one yes"),
])
def test_a_staged_proposal_names_its_row_and_the_one_card_its_decision_depends_on(
        deployment, entry, action, issue):
    client, project, tokens = deployment

    question = _read(client, tokens["product-owner"], _stage(project, entry))

    assert (question["action"], question["issue"]) == (action, issue)


def test_a_proposal_that_cannot_be_read_is_named_as_its_answer_is_admitted(deployment, caplog):
    client, project, tokens = deployment
    assert messages.ask("demo", "a proposal", token="demo|abc", approve="Yes", reject="No",
                        payload=json.dumps({"answer": {"__model__": "Gone", "data": {}}}))

    question = _read(client, tokens["requester"], "demo|abc")
    with caplog.at_level(logging.INFO):
        _answer(client, tokens["viewer"], "demo|abc", "approve")

    assert (question["action"], question["issue"]) == ("product_answer", "")
    assert [line.split()[0] for line in writes._audit_lines(caplog)] == ["action=product_answer"]


def test_a_proposal_that_cannot_be_read_neither_hides_the_others_nor_fills_the_log(
        deployment, caplog):
    """THE SOCKET READS THE QUESTIONS EVERY TWO SECONDS: one stored proposal this version cannot
    read is said once, and the questions beside it are still served."""
    from beeverforge.api import app as panel

    _client, project, _tokens = deployment
    for token, payload in (("gone|1", {"answer": {"__model__": "Retired", "data": {}}}),
                           ("odd|1", {"kind": "batch", "of": "correct", "items": 5})):
        assert messages.ask("demo", "a proposal", token=token, approve="Yes", reject="No",
                            payload=json.dumps(payload), channel=token)
    good = _stage(project, _entry("adjust"))

    with caplog.at_level(logging.WARNING):
        reads = [panel._stream_chat("demo") for _ in range(3)]

    named = {q["token"]: (q["action"], q["issue"]) for q in reads[-1]["pending"]}
    assert named == {"gone|1": ("product_answer", ""), "odd|1": ("product_correct_card", ""),
                     good: ("product_adjust", CARD)}
    assert len([r for r in caplog.records if "Retired" in r.getMessage()]) == 1


# ── …is what the answer is admitted as ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("word", ["approve", "reject"])
@pytest.mark.parametrize("kind", ["a plain question", "a notice", *sorted(_EXECUTORS)])
def test_the_row_a_question_names_is_the_row_its_answer_is_admitted_as(
        deployment, performed, monkeypatch, caplog, kind, word):
    """EVERY KIND A YES PERFORMS, read off the table that performs them, and both options."""
    client, project, tokens = deployment
    token = (_plain(project) if kind == "a plain question" else
             _notice(project) if kind == "a notice" else _stage(project, _entry(kind)))
    question = _read(client, tokens["product-owner"], token)
    asked, real = [], actions.admit

    def admit(found, **how):
        asked.append(found.name)
        return real(found, **how)

    monkeypatch.setattr(actions, "admit", admit)
    with caplog.at_level(logging.INFO):
        _answer(client, tokens["product-owner"], token, word)

    assert asked == [question["action"]]
    assert [line.split()[0] for line in writes._audit_lines(caplog)] == [
        f"action={question['action']}"]


def test_who_the_named_row_admits_is_who_may_answer(deployment, performed):
    """AN ADMINISTRATOR WHO IS NO PRODUCT OWNER is told no before the press, and was told yes by
    the row the page used to ask about."""
    client, project, tokens = deployment
    seen = set()
    for kind in ("fact", "accept", "close"):
        token = _stage(project, _entry(kind))
        for role, bearer in tokens.items():
            question = _read(client, bearer, token)
            said = _answer(client, bearer, token, "approve")
            assert said.status_code in (200, 403), said.text
            allowed = _may(client, bearer, question)
            assert allowed is (said.status_code == 200), (kind, role, said.text)
            seen.add((kind, role, allowed))

    assert ("accept", "admin", False) in seen and ("accept", "product-owner", True) in seen
    assert _may(client, tokens["admin"], {"action": "product_answer", "issue": ""}) is True


@pytest.fixture
def told_and_admitted(board, performed, monkeypatch):
    """Another pass on the card ASKER asked for, staged for whoever is named: for each person, what
    `GET /api/v1/may` answers of the row and card the question names, and whether the answer is let
    through."""
    client, project, tokens, own, _other = board
    sink = writes._Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: sink)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: sink.of_kind(project, kind, limit))

    def ask(staged_for: str) -> dict[str, tuple[bool, bool]]:
        token = _stage(project, _entry("adjust", number=own), by=staged_for)
        got = {}
        for who, bearer in tokens.items():
            question = _read(client, bearer, token, "acme")
            assert (question["action"], question["issue"]) == ("product_adjust", own)
            said = _answer(client, bearer, token, "approve", "acme")
            assert said.status_code in (200, 403), said.text
            got[who] = (_may(client, bearer, question, "acme"), said.status_code == 200)
        return got

    return ask


def test_with_the_card_it_names_a_person_is_told_what_their_answer_gets(told_and_admitted):
    assert told_and_admitted(cards.ASKER) == {
        cards.ASKER: (True, True), cards.OTHER: (False, False), cards.PO: (True, True),
        cards.VOUCHED: (True, True), cards.VIEW: (False, False)}


def test_a_proposal_staged_for_somebody_else_is_the_one_case_the_two_differ(told_and_admitted):
    """THE READ DECIDES BY WHOSE CARD IT IS, THE ANSWER BY WHOSE PROPOSAL, as the reference says:
    if one of them changes, what the reference tells a page to expect changes with it."""
    assert told_and_admitted(cards.OTHER) == {
        cards.ASKER: (True, False), cards.OTHER: (False, True), cards.PO: (True, True),
        cards.VOUCHED: (True, True), cards.VIEW: (False, False)}


# ── who is told what ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("entry", [
    *(_entry(kind) for kind in ("adjust", "instruct", "accept_change", "correct", "manual_verify")),
    _entry("batch", of="correct", items=[_entry("correct"), _entry("correct")]),
], ids=lambda entry: entry["kind"])
def test_the_row_and_the_card_say_nothing_the_question_did_not_say_already(deployment, entry):
    client, project, tokens = deployment

    question = _read(client, tokens["viewer"], _stage(project, entry))

    # the kind and the card are in the words a person reads; who asked is in neither
    assert question["issue"] == CARD
    assert f"kind: {entry['kind']}" in question["text"] and CARD in question["text"]
    assert ASKER not in json.dumps(question)
    assert set(question) == {"token", "text", "ts", "action", "issue", "options", "answer"}


def test_a_product_credential_is_refused_the_read_as_it_was(monkeypatch, tmp_path):
    from beeverforge.api.app import app

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.delenv("BEEVERFORGE_IDENTITY", raising=False)
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", "op-secret:ana:Ana")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKENS", "ba-secret:bia:Bia")

    said = TestClient(app).get("/api/v1/messages/demo", headers=writes._as("ba-secret"))

    assert said.status_code == 403 and set(said.json()) == {"detail"}, said.text


def test_the_socket_carries_the_question_as_the_read_does(deployment):
    from beeverforge.api import app as panel

    client, project, tokens = deployment
    token = _stage(project, _entry("adjust"))

    [pushed] = panel._stream_chat("demo")["pending"]

    assert pushed == _read(client, tokens["operator"], token)
    assert (pushed["action"], pushed["issue"]) == ("product_adjust", CARD)
