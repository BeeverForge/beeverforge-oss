"""A check that names a path and then says in words what it checks is that path.

SEEN ON A DEPLOYMENT: a card was refused on every round of a breakdown for a criterion whose check
was `new test: tests/test_x.py checks that every row matches` — the words after the path matched
none of what may follow it (a test id, a bracket, a dash), so the check "named nothing this project
can run" and the operators were told. The path is what is verified; the words are its description.
A check that names no place at all is still refused, and the refusal says what to write.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import pytest

from beeverforge.product import contract
from tests import the_git_bed
from tests.test_a_card_is_a_checkable_contract import (  # noqa: F401
    a_project,
    code,
    context,
    missing_of,
    reach_of,
    written,
)

pytestmark = pytest.mark.the_door
git_bed = the_git_bed.git_bed


def _at_writing(project, card, code):
    return contract.validate(card, reach_of(project, card, code), writing=True).missing


def test_words_after_the_path_are_read_as_its_description(context, code, tmp_path):
    card = written("Every rule is mapped.", needs=[[]], proves=["gate:test"], pin=context.pin)
    reach = reach_of(a_project(tmp_path), card, code)

    for check in ("new test: tests/test_mapping.py checks that every row matches the rules",
                  "new test: `tests/test_mapping.py` checks every row",
                  "tests/test_engine.py checks the rounding",
                  "test: tests/test_engine.py covers the three refusals (criterion 2)"):
        assert contract.executable(check, card, reach) is True, check
    assert contract.executable("new test: tests/test_mapping.py checks that every row matches",
                               card, reach) is True
    assert contract.executable("tests/test_engine.py checks the rounding", card, reach) is True
    assert contract.checked_file("new test: tests/test_mapping.py checks that every row") == (
        "tests/test_mapping.py")
    assert contract.checked_file("tests/test_engine.py checks the rounding") == (
        "tests/test_engine.py")


def test_a_check_that_names_no_place_is_still_refused(context, code, tmp_path):
    card = written("Every rule is mapped.", needs=[[]], proves=["gate:test"], pin=context.pin)
    reach = reach_of(a_project(tmp_path), card, code)

    for check in ("new test: checks that every row matches", "the reviewer will look at it",
                  "new test: ../elsewhere/test_mapping.py checks the rows",
                  "tests/test_never_written.py checks the rows", "e.g. the rounding"):
        assert contract.executable(check, card, reach) is False, check


def test_a_refusal_that_still_happens_says_what_to_write_instead(context, code, tmp_path):
    project = a_project(tmp_path)
    nowhere = written("Every rule is mapped.", needs=[[]],
                      proves=["new test: ../elsewhere/test_mapping.py checks every row"],
                      pin=context.pin)
    [item] = _at_writing(project, nowhere, code)
    assert item.kind == contract.CHECK_NOT_EXECUTABLE
    assert "`new test: tests/test_<what it checks>.py`" in item.proposed
    assert "../elsewhere/test_mapping.py" in item.proposed, "it names the path it read"

    nothing = written("Every rule is mapped.", needs=[[]], proves=["it will be looked at"],
                      pin=context.pin)
    [item] = [m for m in _at_writing(project, nothing, code)
              if m.kind == contract.CHECK_NOT_EXECUTABLE]
    assert "`new test: <path>`" in item.proposed and "`read: <path>`" in item.proposed
    assert "after the path" in item.proposed
