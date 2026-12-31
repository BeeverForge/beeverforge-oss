"""A notice to the operators is answered by the same row, under the same rule, through both doors.

`POST /api/act/notice_answer` asks for an operator. The messages' own door took the same answer, by
the notice's token, as `ask`, which a viewer may run: somebody who may change nothing settled the
notice and whoever raised it was told that an operator had answered."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from beeverforge.memory import messages
from beeverforge.observability import audit, query
from beeverforge.ops import notice
from tests import test_a_waiting_question_names_the_row_its_answer_takes as waiting
from tests import test_two_writes_are_decided_by_the_policy as writes

deployment = writes.deployment
_clean = writes._clean
_no_notice_raised_yet = waiting._no_notice_raised_yet


def _open(project, token: str) -> bool:
    [found] = [one for one in notice.raised(project) if one["token"] == token]
    return found["open"]


def _by_the_act(client: TestClient, bearer: str, token: str):
    return client.post("/api/act/notice_answer", headers=writes._as(bearer),
                       json={"params": {"project": "demo", "id": notice.id_of(token),
                                        "answer": "resolved"}})


def _audited() -> list[tuple[str, str]]:
    """The action and outcome code of each durable audit record."""
    rows = query.records_of_kind(audit.PARTITION, audit.KIND)
    return [(row["extra"]["action"], row["extra"]["code"]) for row in rows]


@pytest.mark.parametrize("word", ["approve", "reject"])
def test_a_viewer_is_refused_a_notice_on_the_messages_door_as_on_the_act_door(
        deployment, word):
    client, project, tokens = deployment
    token = waiting._notice(project)
    before = messages.read("demo")

    said = waiting._answer(client, tokens["viewer"], token, word)
    acted = _by_the_act(client, tokens["viewer"], token)

    assert said.status_code == acted.status_code == 403, (said.text, acted.text)
    assert _audited() == [("notice_answer", "denied")] * 2
    assert _open(project, token)
    assert messages.read("demo") == before      # no answer recorded, and nobody told of one


def test_an_operator_answers_a_notice_on_the_messages_door_as_notice_answer(deployment):
    client, project, tokens = deployment
    token = waiting._notice(project)
    rows = len(messages.read("demo"))

    said = waiting._answer(client, tokens["operator"], token, "approve")

    assert said.status_code == 200, said.text
    assert _audited() == [("notice_answer", "")]
    assert not _open(project, token)
    assert [m.kind for m in messages.read("demo")[rows:]] == [messages.ANSWERED, messages.SAID]


def test_a_page_is_told_before_the_press_who_may_answer_a_notice(deployment):
    client, project, tokens = deployment
    token = waiting._notice(project)

    for role, allowed in (("viewer", False), ("operator", True)):
        question = waiting._read(client, tokens[role], token)

        assert (question["action"], question["issue"]) == ("notice_answer", "")
        assert waiting._may(client, tokens[role], question) is allowed


def test_a_plain_question_is_still_anybodys_to_answer(deployment):
    client, project, tokens = deployment
    token = waiting._plain(project)

    said = waiting._answer(client, tokens["viewer"], token, "approve")

    assert said.status_code == 200, said.text
    assert _audited() == [("ask", "")]
