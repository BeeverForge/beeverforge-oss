"""#792: a dependency written bare in a card's front matter is read as one dependency.

`parse_ticket_body` read `depends_on` with `list(...)`, so `depends_on: '#7'` became `['#', '7']`
and `depends_on: 7` raised `TypeError` inside the parser, which made the whole card unreadable.
A bare string is one ref, a list reads as it always did, and any other shape reads as no
dependency with a warning naming the card and the value.
"""

import logging

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body

LOGGER = "beeverforge.tracker.parse"

SECTIONS = "\n## Objective\nShip it.\n\n## Acceptance criteria\n- It ships.\n"


def _parse(fence: str, card_id: str = "#42"):
    body = f"---\n{fence}\n---\n{SECTIONS}"
    return parse_ticket_body(id=card_id, title="A card", body=body, repo="acme/app")


def _warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.name == LOGGER and r.levelno == logging.WARNING]


def test_a_bare_string_is_read_as_one_dependency():
    ticket = _parse("depends_on: '#7'")

    assert ticket.depends_on == ["#7"]


def test_a_list_is_read_as_today(caplog):
    caplog.set_level(logging.WARNING, logger=LOGGER)

    assert _parse('depends_on: ["#7", "#8"]').depends_on == ["#7", "#8"]
    assert _parse("base_branch: main").depends_on == []
    assert _parse("depends_on:").depends_on == []
    assert _warnings(caplog) == []


def test_a_bare_number_reads_as_no_dependency_and_warns(caplog):
    caplog.set_level(logging.WARNING, logger=LOGGER)

    ticket = _parse("depends_on: 7", card_id="#42")

    assert ticket.depends_on == []
    assert ticket.objective == "Ship it."
    assert [c.text for c in ticket.acceptance_criteria] == ["It ships."]
    messages = _warnings(caplog)
    assert len(messages) == 1
    assert "#42" in messages[0]
    assert "depends_on as 7," in messages[0]


def test_a_mapping_reads_as_no_dependency_and_warns(caplog):
    caplog.set_level(logging.WARNING, logger=LOGGER)

    ticket = _parse("depends_on: {a: b}", card_id="#43")

    assert ticket.depends_on == []
    assert ticket.objective == "Ship it."
    messages = _warnings(caplog)
    assert len(messages) == 1
    assert "#43" in messages[0]
    assert "{'a': 'b'}" in messages[0]


@pytest.mark.parametrize(("value", "shown"), [("0", "0"), ("false", "False"), ("{}", "{}")])
def test_a_falsy_value_of_another_shape_warns_too(caplog, value, shown):
    caplog.set_level(logging.WARNING, logger=LOGGER)

    ticket = _parse(f"depends_on: {value}", card_id="#44")

    assert ticket.depends_on == []
    messages = _warnings(caplog)
    assert len(messages) == 1
    assert "#44" in messages[0]
    assert f"depends_on as {shown}," in messages[0]
