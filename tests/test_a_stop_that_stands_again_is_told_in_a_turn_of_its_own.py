"""A stop that ended and stands again is told to the tech lead in a turn of its own (#1623)."""

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.paths import journal_stem
from beeverforge.roles import techlead_session as session
from beeverforge.roles import techlead_tools
from beeverforge.roles.wakes import Wake

STOP = Wake(key="idle:5", text="nothing is being built")


def _told(at_home, *, again: bool = False, before: int = 0) -> str:
    session._begin(at_home, STOP, again=again)
    return session._turn_of(at_home, STOP, before)


def _the_stop_ends(at_home) -> None:
    """What `next_stop` does with a stop that no longer stands: its row goes."""
    session._write(at_home, {**session._read(at_home), "told": {}})


def test_a_stop_that_ended_and_stands_again_is_told_in_a_turn_of_its_own(tmp_path):
    first = _told(tmp_path)
    _the_stop_ends(tmp_path)

    again = _told(tmp_path)

    assert again != first
    assert journal_stem(again) != journal_stem(first), "what its tools did is kept apart"


def test_a_turn_cut_and_run_again_keeps_its_name(tmp_path):
    first = _told(tmp_path)

    assert _told(tmp_path, again=True) == first


def test_a_stop_told_again_before_it_was_ever_answered_keeps_its_name(tmp_path):
    first = _told(tmp_path)

    assert _told(tmp_path) == first


def test_each_answer_has_a_turn_of_its_own_and_the_stop_is_read_from_its_name(tmp_path):
    names = {_told(tmp_path, before=n) for n in range(3)}

    assert len(names) == 3
    for name in names:
        assert techlead_tools._what_it_was_told_of(SimpleNamespace(turn=name)) == STOP.key
