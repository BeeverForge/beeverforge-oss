"""A stop that ended and stands again is told to the tech lead in a turn of its own (#1623)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beeverforge.paths import journal_stem
from beeverforge.roles import techlead_session as session
from beeverforge.roles import techlead_tools
from beeverforge.roles.wakes import Wake
from tests.test_the_tech_lead_is_told_what_stopped import STOP as STOPPED
from tests.test_the_tech_lead_is_told_what_stopped import project  # noqa: F401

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


# ── through the session itself ──────────────────────────────────────────────────────────────────

@pytest.fixture
def written(project, monkeypatch):  # noqa: F811
    """How many times the session's one tool really wrote."""
    done: list[str] = []
    [tool] = session._tools()

    def put_aside(desk, number: str):
        done.append(number)
        return tool.run(desk, number)

    monkeypatch.setattr(session, "_tools", lambda: (replace(tool, run=put_aside),))
    return done


def _a_look_finds_nothing_stopped(project, *, later: timedelta = timedelta()) -> None:  # noqa: F811
    assert session.next_stop(project, now=datetime.now(UTC) + later, jobs=[], cards=[]) is None


def _a_turn_that_is_cut(project, monkeypatch) -> None:  # noqa: F811
    """Its worker dies after the tool wrote and before the turn was put down as ended."""
    with monkeypatch.context() as patched:
        patched.setattr(session, "_end", lambda *a, **k: (_ for _ in ()).throw(SystemExit()))
        with pytest.raises(SystemExit):
            session.wake(project, STOPPED, module=project.module)


def test_the_second_standing_of_a_stop_can_write(project, written):  # noqa: F811
    session.wake(project, STOPPED, module=project.module)
    _a_look_finds_nothing_stopped(project)

    session.wake(project, STOPPED, module=project.module)

    assert written == ["7", "7"], "the second telling was given the first one's write"


def test_a_cut_turn_writes_once_when_a_look_found_its_stop_gone(
        project, written, monkeypatch):  # noqa: F811
    _a_turn_that_is_cut(project, monkeypatch)
    _a_look_finds_nothing_stopped(project)
    _a_look_finds_nothing_stopped(project)

    session.wake(project, STOPPED, again=True, module=project.module)

    assert written == ["7"], "the turn run again made its write twice"
    _a_look_finds_nothing_stopped(project)
    kept = session._read(session.home(project))
    assert not kept["told"] and not kept.get("cut"), "an ended turn's row was kept"


def test_a_stop_that_stands_again_after_a_cut_turn_is_a_turn_of_its_own(
        project, written, monkeypatch):  # noqa: F811
    _a_turn_that_is_cut(project, monkeypatch)
    _a_look_finds_nothing_stopped(project)

    session.wake(project, STOPPED, module=project.module)

    assert written == ["7", "7"]


def test_the_row_of_a_cut_turn_nobody_ran_again_goes_in_a_day(
        project, written, monkeypatch):  # noqa: F811
    _a_turn_that_is_cut(project, monkeypatch)
    _a_look_finds_nothing_stopped(project)
    assert session._read(session.home(project))["cut"]

    _a_look_finds_nothing_stopped(project, later=timedelta(days=2))

    assert not session._read(session.home(project)).get("cut")


@pytest.mark.parametrize("looks", [0, 1, 2])
def test_a_cut_turn_writes_once_when_its_stop_was_given_up_before_it_was_run_again(
        project, written, monkeypatch, looks):  # noqa: F811
    """The stop stands again and a person is told of it, and more looks come before the retry."""
    _a_turn_that_is_cut(project, monkeypatch)
    _a_look_finds_nothing_stopped(project)
    at_home = session.home(project)
    session._row(at_home, STOPPED, lambda row: {**row, "given_up": datetime.now(UTC).isoformat()})
    with monkeypatch.context() as patched:
        patched.setattr(session, "stops", lambda *a, **k: ([STOPPED], {}))
        for _ in range(looks):
            session.next_stop(project, jobs=[], cards=[])

    session.wake(project, STOPPED, again=True, module=project.module)

    assert written == ["7"], "the turn run again made its write twice"
    assert session._read(at_home)["told"][STOPPED.key]["given_up"], "what a person was told stays"
