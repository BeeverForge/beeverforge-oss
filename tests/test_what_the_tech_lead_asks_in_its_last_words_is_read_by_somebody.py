"""A question to a person goes through `ask_person`; a turn that ends in a question and asked nobody
is not run again: the page says it; `correct_card` can change what a card waits for.

WHAT WAS WRONG. A turn ended with a question to the requester in its last words, which nobody reads
until the stop is given up; and no tool could change what a card waits for.
"""
# ruff: noqa: F811 — `floor`, `project` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from pathlib import Path

from beeverforge.roles import techlead_session
from tests.a_techlead_session import floor, git_bed  # noqa: F401
from tests.test_the_tech_lead_is_told_what_stopped import STOP, project  # noqa: F401


def test_a_turn_that_ends_in_a_question_is_not_run_again(project, monkeypatch):
    sent = []
    monkeypatch.setattr(techlead_session, "ask", lambda *a, words, **k: (
        sent.append(words(False, None)) or "May the requester decide this?"))
    monkeypatch.setattr(techlead_session, "_tools", lambda: ())

    said = techlead_session.wake(project, STOP, module=project.module)

    assert len(sent) == 1 and said == "May the requester decide this?"


def test_the_page_sends_every_question_through_ask_person():
    page = (Path(__file__).parents[1] / "beeverforge/roles/instructions/techlead.md").read_text()

    assert "your last words reach nobody until you give the stop up" in page


def test_correct_card_changes_what_a_card_waits_for(floor):
    card, first = floor.a_card(), floor.a_card("The month, part one")
    desk = floor.desk()
    desk.via = "techlead"

    text, refused = floor.call("correct_card", desk, number=card, why="it needs the first part",
                               waits_for=[first])

    assert not refused, text
    assert [str(w).lstrip("#") for w in desk.module(fresh=True).waits_held(card)] == [first]


def test_nobody_but_the_tech_lead_in_its_seat_may_change_waits_in_its_name(floor):
    card, first = floor.a_card(), floor.a_card("The month, part one")
    desk = floor.desk()          # not the Tech Lead's seat

    text, refused = floor.call("correct_card", desk, number=card, why="x", waits_for=[first])

    assert refused and "Nothing" in text


def test_a_refused_change_of_waits_says_why(floor):
    card = floor.a_card()
    desk = floor.desk()
    desk.via = "techlead"

    text, refused = floor.call("correct_card", desk, number=card, why="x", waits_for=["99"])

    assert refused and "the board refused it" not in text


def test_the_pages_and_tools_name_the_projects_own_file_and_not_a_manifest():
    from beeverforge.roles import techlead_tools

    said = " ".join(t.does for t in techlead_tools.TOOLS)
    page = (Path(__file__).parents[1] / "beeverforge/roles/instructions/techlead.md").read_text()

    assert "manifest" not in said.lower() and ".beeverforge/project.yaml" in said
    assert "run it again once" in page and "a second red is what tells you" in page
    assert "ask them all the same" in page and "never he or she" in page


def test_a_wait_the_board_refuses_says_the_boards_reason(floor, monkeypatch):
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.module import ProductModule

    card, other = floor.a_card(), floor.a_card("The month, part one")
    monkeypatch.setattr(ProductModule, "correct_split", lambda self, *a, **k: WriteResult(
        ok=False, detail="that card is closed"))
    desk = floor.desk()
    desk.via = "techlead"

    text, refused = floor.call("correct_card", desk, number=card, why="x", waits_for=[other])

    assert refused and "that card is closed" in text


def test_a_wait_the_board_refuses_is_refused_before_any_of_the_text_is_written(floor):
    card = floor.a_card()
    desk = floor.desk()
    desk.via = "techlead"
    def body():
        return next(t for t in floor.session.board() if t.number == card).body

    before = body()

    text, refused = floor.call("correct_card", desk, number=card, why="x",
                               objective="Finance gets the lines of the month.", waits_for=["99"])

    assert refused and "Nothing was changed" in text
    assert body() == before
