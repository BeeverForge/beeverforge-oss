"""At the end of a turn the platform lays under the reply one line per act that really happened and
one per act a tool refused, from the record of the turn and nothing else (ADR-0066, point 4)."""

# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from tests.a_product_session import ADMIN, Session, git_bed, session  # noqa: F401
from tests.test_a_sessions_reply_is_held_against_what_happened import Scripted, turn

MINE = f"person:{ADMIN}"


def _two_acts(session, language):
    session.project = session.project.model_copy(update={"language": language})
    harness = Scripted({"calls": [
        ("remember", {"fact": "prefers short answers", "kind": "preference"}),
        ("withdraw_requirement", {"number": 999, "why": "not wanted"})],
        "say": "Done, both."})
    return turn(session, harness, "I like short answers; and drop requirement 999",
                conversation=MINE)


def test_an_act_that_happened_and_one_that_was_refused_are_both_said(session):
    reply = _two_acts(session, "en")
    print("\n== EN ==\n" + "\n".join(row.said for row in reply.performed))
    lines = [row.said for row in reply.performed]
    assert any(line.startswith("✔ ") for line in lines), lines
    assert any(line.startswith("✗ Not done") for line in lines), lines
    assert "Done, both." in reply.text


def test_the_same_in_portuguese(session):
    session.project = session.project.model_copy(update={"language": "pt-BR"})
    harness = Scripted({"calls": [
        ("remember", {"fact": "prefers short answers", "kind": "preference"}),
        ("withdraw_requirement", {"number": 999, "why": "not wanted"})],
        "say": "Feito."})
    reply = turn(session, harness, "gosto de respostas curtas; e retira o requisito 999",
                 conversation=MINE)
    lines = [row.said for row in reply.performed]
    print("\n== PT ==\n" + "\n".join(lines))
    assert any(line.startswith("✔ ") for line in lines)
    assert any(line.startswith("✗ Não ficou feito") for line in lines), lines


def test_a_refusal_in_the_receipt_is_never_the_tools_english_in_a_portuguese_conversation(session):
    session.project = session.project.model_copy(update={"language": "pt-BR"})
    harness = Scripted({"calls": [("withdraw_requirement", {"number": 999, "why": "not wanted"})],
                        "say": "Feito."})
    reply = turn(session, harness, "retira o requisito 999", conversation=MINE)
    [line] = [row.said for row in reply.performed if row.said.startswith("✗")]
    assert line.startswith("✗ Não ficou feito") and "999" not in line.replace("0999", "")
    assert "not" not in line.lower().replace("não", "") and "requirement" not in line.lower()
