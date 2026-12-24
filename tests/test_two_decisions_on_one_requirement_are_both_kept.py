"""Two people decide on one requirement. A decision that changes what must be true gives
the WHOLE list, and the second list was written from what that conversation had read before: the
first person's criterion went back to what it had been, with both told that theirs was recorded."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

import subprocess

import pytest

from beeverforge.product.authoring import change_criteria
from beeverforge.product.module import ProductModule
from beeverforge.roles import door
from tests.a_product_session import git_bed, session  # noqa: F401

OTHERS = "another-room"


def _body(session) -> str:
    return ProductModule(session.project).context(refresh=True).corpus.by_number(1).body


def _must(session) -> list[str]:
    section = _body(session).split("## What must be true", 1)[1].split("\n## ", 1)[0]
    return [ln[6:] for ln in section.splitlines() if ln.startswith("- [ ] ")]


def _decide(session, desk, decision: str, *criteria: str) -> tuple[str, bool]:
    session.wrote(decision, conversation=desk.conversation)
    return session.call(desk, "record_decision", requirement_number=1, decision=decision,
                        must_be_true=list(criteria))


def _by_hand(session, tmp_path, *criteria: str) -> None:
    """The list changed with no decision: somebody edited the document itself."""
    module = ProductModule(session.project)
    found = module.context(refresh=True).corpus.by_number(1)
    where = tmp_path / f"by-hand-{len(list(tmp_path.iterdir()))}"

    def git(*args):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *args],
                       check=True, capture_output=True)

    git("clone", "-q", module._clone_url("acme/docs"), str(where))
    page = where / module._requirement_path(found)
    page.write_text(change_criteria(page.read_text("utf-8"), list(criteria))[0], "utf-8")
    git("-C", str(where), "commit", "-qam", "by hand")
    git("-C", str(where), "push", "-q")


def test_a_list_changed_by_hand_is_not_written_over_either(session, tmp_path):
    """No decision says it: the list itself is what is compared."""
    bruno = session.desk(turn="b1")
    session.call(bruno, "read_requirement", number=1)
    _by_hand(session, tmp_path, "the seed holds a year")
    text, refused = _decide(session, bruno, "A report goes out.", "the seed holds", "a report")
    assert refused and "- the seed holds a year" in text and "Nothing was written" in text
    assert "`must_be_true`" in text and _must(session) == ["the seed holds a year"]
    text, refused = _decide(session, bruno, "A report goes out.", "the seed holds a year",
                            "a report")
    assert not refused, text
    assert _must(session) == ["the seed holds a year", "a report"]


def test_a_list_changed_by_hand_at_the_same_moment_is_not_written_over(session, tmp_path,
                                                                      monkeypatch):
    desk = session.desk(turn="m1")
    session.call(desk, "read_requirement", number=1)
    real = door.ask

    def late(desk, entry, **more):
        _by_hand(session, tmp_path, "the seed holds a year")
        return real(desk, entry, **more)

    monkeypatch.setattr(door, "ask", late)
    text, _refused = _decide(session, desk, "A report goes out.", "the seed holds", "a report")
    assert _must(session) == ["the seed holds a year"], text
    assert "has changed since" in text or "mudou desde" in text


def test_the_second_is_refused_given_the_list_as_it_is_and_both_are_in_force(session):
    ana = session.desk(turn="a1")
    bruno = session.desk(turn="b1", conversation=OTHERS)
    session.call(ana, "read_requirement", number=1)
    session.call(bruno, "read_requirement", number=1)
    text, refused = _decide(session, ana, "The seed holds for a year.", "the seed holds a year")
    assert not refused, text

    text, refused = _decide(session, bruno, "A report goes out.", "the seed holds", "a report")
    assert refused and "- the seed holds a year" in text and "Nothing was written" in text
    assert _must(session) == ["the seed holds a year"] and "A report goes out" not in _body(session)

    text, refused = _decide(session, bruno, "A report goes out.",
                            "the seed holds a year", "a report")
    assert not refused, text
    assert _must(session) == ["the seed holds a year", "a report"]


def test_what_was_read_in_an_earlier_message_is_not_read_now(session):
    session.call(session.desk(turn="m1"), "read_requirement", number=1)
    text, refused = _decide(session, session.desk(turn="m2"), "Out.", "only this")
    assert refused and "- the seed holds" in text and _must(session) == ["the seed holds"]


def test_what_a_turn_wrote_itself_it_has_read(session):
    desk = session.desk(turn="m1")
    session.call(desk, "read_requirement", number=1)
    assert not _decide(session, desk, "First.", "the seed holds", "a  first\nthing")[1]
    text, refused = _decide(session, desk, "Second.", "the seed holds", "a first thing", "a second")
    assert not refused, text
    assert _must(session) == ["the seed holds", "a first thing", "a second"]


def test_a_decision_that_changes_no_criterion_needs_no_reading(session):
    session.wrote("Ana signs it")
    text, refused = session.call(session.desk(turn="m1"), "record_decision", requirement_number=1,
                                 decision="Ana signs it.")
    assert not refused, text
    assert "Ana signs it." in _body(session) and _must(session) == ["the seed holds"]


def _says(session, desk, decision: str) -> tuple[str, bool]:
    session.wrote(decision, conversation=desk.conversation)
    return session.call(desk, "record_decision", requirement_number=1, decision=decision)


def test_a_decision_is_written_beside_the_ones_its_turn_has_read(session):
    """Of two people, the second one's row said that the rule the first had just changed held."""
    ana, bruno = session.desk(turn="a1"), session.desk(turn="b1", conversation=OTHERS)
    session.call(bruno, "read_requirement", number=1)
    assert not _says(session, ana, "A label has 20 letters.")[1]

    text, refused = _says(session, bruno, "Two labels each, still of 15 letters.")
    assert refused and "- A label has 20 letters." in text and "Nothing was written" in text
    assert "still of 15" not in _body(session)

    text, refused = _says(session, bruno, "Two labels each.")
    assert not refused, text
    assert "A label has 20 letters." in _body(session) and "Two labels each." in _body(session)


def test_a_turn_that_read_the_requirement_or_wrote_the_decision_writes_the_next_at_once(session):
    assert not _says(session, session.desk(turn="a1"), "A label has 20 letters.")[1]
    desk = session.desk(turn="a2")
    session.call(desk, "read_requirement", number=1)
    assert not _says(session, desk, "Two labels each.")[1]
    text, refused = _decide(session, desk, "Three | labels\neach.", "the seed holds", "3 labels")
    assert not refused, text
    text, refused = _says(session, desk, "Blue ones.")
    assert not refused, text


def test_a_decision_that_only_begins_like_one_that_was_read_is_not_read(session):
    desk = session.desk(turn="b1")
    assert not _says(session, session.desk(turn="a1", conversation=OTHERS), "Two labels each.")[1]
    session.call(desk, "read_requirement", number=1)
    other = session.desk(turn="a2", conversation=OTHERS)
    session.call(other, "read_requirement", number=1)
    assert not _says(session, other, "Two labels each. Three on Sundays.")[1]
    text, refused = _says(session, desk, "Always two, on Sundays too.")
    assert refused and "- Two labels each. Three on Sundays." in text


def test_a_decision_taken_at_the_same_moment_is_seen_before_the_write(session, monkeypatch):
    desk = session.desk(turn="m1")
    session.call(desk, "read_requirement", number=1)
    real = door.ask

    def late(desk, entry, **more):
        monkeypatch.setattr(door, "ask", real)
        assert not _says(session, session.desk(turn="o1", conversation=OTHERS), "20 letters.")[1]
        return real(desk, entry, **more)

    monkeypatch.setattr(door, "ask", late)
    text, _refused = _says(session, desk, "Two labels, still of 15 letters.")
    assert "still of 15" not in _body(session) and "20 letters." in _body(session)
    assert "has changed since" in text or "mudou desde" in text


def test_a_requirement_with_no_such_section_is_said_and_never_told_as_changed(session, monkeypatch):
    desk = session.desk(turn="m1")
    from beeverforge.roles import product_tools

    real = product_tools._requirement

    def bare(desk, number):
        found = real(desk, number)
        object.__setattr__(found, "body", found.body.replace("## What must be true", "## Notes"))
        return found

    monkeypatch.setattr(product_tools, "_requirement", bare)
    session.call(desk, "read_requirement", number=1)
    text, refused = _decide(session, desk, "Out.", "only this")
    assert refused and "without `must_be_true`" in text and "Out." not in _body(session)


def test_a_list_changed_between_the_reading_and_the_write_is_not_written_over(session, monkeypatch):
    """At the same moment: the first lands after the second read and before it writes."""
    desk = session.desk(turn="m1")
    session.call(desk, "read_requirement", number=1)
    real = door.ask

    def late(desk, entry, **more):
        monkeypatch.setattr(door, "ask", real)
        other = session.desk(turn="o1", conversation=OTHERS)
        session.call(other, "read_requirement", number=1)
        assert not _decide(session, other, "A year.", "the seed holds a year")[1]
        return real(desk, entry, **more)

    monkeypatch.setattr(door, "ask", late)
    text, _refused = _decide(session, desk, "A report goes out.", "the seed holds", "a report")
    assert _must(session) == ["the seed holds a year"], text
    assert "A report goes out" not in _body(session)
    assert "has changed since" in text or "mudou desde" in text


@pytest.mark.parametrize("section, items", [
    ("- [ ] it holds for\n  the whole year\n- it is signed", ["it holds for the whole year",
                                                            "it is signed"]),
    ("- it holds for\nthe whole year\n\nOnly in Porto.\n", ["it holds for the whole year",
                                                          "Only in Porto."]),
    ("1. it holds\n2) it is signed\n* it is kept", ["it holds", "it is signed", "it is kept"]),
    ("\n", []),
])
def test_the_list_that_is_given_back_is_whole(section, items):
    """The refusal gives the list to be written again: half an item of it was half an item lost."""
    text = f"## What must be true\n\n{section}\n\n## Notes\n\nx\n"
    changed, was = change_criteria(text, ["new"])
    assert was == items
    assert [line for line in changed.splitlines() if line] == [
        "## What must be true", "- [ ] new", "## Notes", "x"]
