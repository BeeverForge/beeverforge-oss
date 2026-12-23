"""A writer of a card's text changes what it changed, on the card as it is at that moment, and
never puts back what the card said when it was read.

SEEN BY A READING OF THE CODE: the step that records what a card waits for, the one that writes what
the record answered and the ones where a model rewrites the card held the text they had read, a
minute old and more, and wrote it back whole: a person's correction made in between was gone, and
they had been told that it was done.
"""
from __future__ import annotations

import threading

import pytest

from beeverforge.adapters.tracker.local import LocalTracker
from beeverforge.product import card_text
from beeverforge.product.card_text import CardChanged, over, write

HEAD = "---\nrequester: ana\nwaits_for: ['#2']\n---\n"
READ = HEAD + "## Objective\n\nShow 5 titles.\n\n## Acceptance criteria\n\n- [ ] 5 are shown\n"
THEIRS = READ.replace("Show 5 titles.", "Show 3 titles.")


def test_a_text_is_the_parts_it_is_read_in():
    for text in (READ, "", "no section\n", "## A\n```\n## not one\n```\n## B\nx", "---\nno end\n",
                 HEAD, "## A\r\nx\r\n## a\r\ny\r\n"):
        assert "".join(card_text._parts(text).values()) == text


@pytest.mark.parametrize("made, says", [
    # another section, a key that changes, one that is added, one that goes, a section that is added
    (READ.replace("5 are shown", "5 are shown, once each"),
     THEIRS.replace("5 are shown", "5 are shown, once each")),
    (READ.replace("['#2']", "['#2', '#3']"), THEIRS.replace("['#2']", "['#2', '#3']")),
    (READ.replace("waits_for", "areas: web\nwaits_for"),
     THEIRS.replace("waits_for", "areas: web\nwaits_for")),
    (READ.replace("waits_for: ['#2']\n", ""), THEIRS.replace("waits_for: ['#2']\n", "")),
    (READ + "\n## Answered\n\n> yes\n", THEIRS + "\n## Answered\n\n> yes\n"),
    (READ.replace("## Acceptance", "## Context\n\nThe API.\n\n## Acceptance"),
     THEIRS.replace("## Acceptance", "## Context\n\nThe API.\n\n## Acceptance")),
    (READ, THEIRS), (THEIRS, THEIRS),
])
def test_what_a_writer_changed_is_put_on_the_card_as_it_is_now(made, says):
    assert over(READ, made, THEIRS) == says


@pytest.mark.parametrize("made, now", [
    (READ.replace("5 titles", "7 titles"), THEIRS),
    (READ.replace("['#2']", "['#3']"), READ.replace("['#2']", "['#4']")),
    (READ.split("## Objective")[0] + "## Acceptance criteria\n\n- [ ] 5 are shown\n", THEIRS),
    (READ + "\n## Answered\n\n> yes\n", READ + "\n## Answered\n\n> no\n"),
    (READ.replace("['#2']", "['#3']"), READ.replace("waits_for: ['#2']\n", "")),
])
def test_the_same_part_changed_by_both_is_nobodys_to_write_over(made, now):
    with pytest.raises(CardChanged):
        over(READ, made, now)


@pytest.fixture
def board(tmp_path):
    tracker = LocalTracker(project="acme", db_path=tmp_path / "board.db")
    ref = tracker.create_ticket(title="Titles", body=READ)
    return tracker, str(ref).split("#")[-1]


def _says(board) -> str:
    return board[0].get_ticket(board[1]).raw


def test_a_correction_made_meanwhile_stays_and_so_does_what_was_added(board):
    tracker, ref = board
    read = _says(board)
    tracker.update_body(ref, read.replace("Show 5 titles.", "Show 3 titles."))
    write(tracker, ref, read, read + "\n## Answered\n\n> yes\n")
    assert "Show 3 titles." in _says(board) and "> yes" in _says(board)


def test_a_text_decided_over_another_one_is_not_written(board):
    tracker, ref = board
    read = _says(board)
    tracker.update_body(ref, read.replace("Show 5 titles.", "Show 3 titles."))
    with pytest.raises(CardChanged):
        write(tracker, ref, read, read.replace("Show 5 titles.", "Show 9 titles."))
    assert "Show 3 titles." in _says(board)


def test_a_change_between_the_last_reading_and_the_write_is_not_lost(board, monkeypatch):
    tracker, ref = board
    read, real, raced = _says(board), tracker.update_body_over, []

    def someone_first(*args, **kw):
        if not raced:
            raced.append(1)
            tracker.update_body(ref, read.replace("Show 5 titles.", "Show 3 titles."))
        return real(*args, **kw)

    monkeypatch.setattr(tracker, "update_body_over", someone_first)
    write(tracker, ref, read, read + "\n## Answered\n\n> yes\n")
    assert "Show 3 titles." in _says(board) and "> yes" in _says(board)


def test_ten_writers_at_once_each_leave_theirs(board):
    tracker, ref = board
    read, failed = _says(board), []

    def one(n):
        try:
            write(LocalTracker(project="acme", db_path=tracker._db), ref, read,
                  read + f"\n## Answer {n}\n\n> {n}\n")
        except Exception as exc:  # noqa: BLE001
            failed.append(exc)

    several = [threading.Thread(target=one, args=(n,)) for n in range(10)]
    [t.start() for t in several], [t.join() for t in several]
    assert not failed
    assert all(f"> {n}\n" in _says(board) + "\n" for n in range(10))


def test_a_board_that_changes_at_every_try_is_said(board, monkeypatch):
    tracker, ref = board
    monkeypatch.setattr(tracker, "update_body_over", lambda *_a, **_k: False)
    with pytest.raises(CardChanged):
        write(tracker, ref, READ, READ + "\n## Answered\n\n> yes\n")


def test_a_board_that_cannot_write_over_what_it_says_is_read_again_and_written(board, monkeypatch):
    tracker, ref = board
    read = _says(board)
    tracker.update_body(ref, read.replace("Show 5 titles.", "Show 3 titles."))
    monkeypatch.setattr(LocalTracker, "update_body_over", None)
    write(tracker, ref, read, read + "\n## Answered\n\n> yes\n")
    assert "Show 3 titles." in _says(board) and "> yes" in _says(board)
