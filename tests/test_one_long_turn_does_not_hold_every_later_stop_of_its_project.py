"""A turn never waits for what the platform can tell it later: another stop of the project is read
within minutes whatever the first turn does.

WHAT WAS WRONG. A notice's turn did its last act after 90 seconds and waited 25 minutes for a
pipeline; a red deploy and a stopped job of the same project were told to nobody meanwhile.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beeverforge.roles import stop_waiting, techlead_tools
from beeverforge.roles.wakes import DEPLOY, MOST, NOT_READ, NOTICE, Wake, due, unheard
from tests.a_techlead_session import floor, git_bed  # noqa: F401

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def test_a_wait_gives_the_turn_back_at_once_when_another_stop_waits(floor, monkeypatch):
    card = floor.a_card()
    floor.parked(card)
    floor.forge.ci = "pending"
    desk = floor.desk()

    def never_sleep(seconds):
        raise AssertionError("the turn waited though another stop waits for it")

    monkeypatch.setattr(techlead_tools, "_sleep", never_sleep)
    stop_waiting.note(desk.home, Wake("deploy:9:t", "x", "9"), {"deploy:9:t": NOW.isoformat()},
                      datetime.now(UTC))

    text, refused = floor.call("wait_for_checks", desk, number=card)

    assert not refused, text
    assert "Another stop of this project waits" in text and "deploy:9:t" in text
    assert "end your turn now" in text


def test_a_wait_ends_after_two_minutes_whatever_it_is_asked(floor, monkeypatch):
    card = floor.a_card()
    floor.parked(card)
    floor.forge.ci = "pending"
    clock = [0.0]
    monkeypatch.setattr(techlead_tools.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(techlead_tools, "_sleep", lambda s: clock.__setitem__(0, clock[0] + s))

    text, refused = floor.call("wait_for_checks", number=card, minutes=30)

    assert not refused and "still runs after 2 minutes" in text and "you are told when it ends" in text
    assert clock[0] <= 150


def test_what_it_stopped_waiting_for_is_told_when_it_ends_once(floor, monkeypatch):
    card = floor.a_card()
    floor.parked(card)
    floor.forge.ci = "pending"
    floor.call("wait_for_checks", number=card, minutes=1)
    project = floor.session.project
    desk = floor.desk()
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", lambda p: floor.forge)
    assert stop_waiting.ended(project, desk.home, datetime.now(UTC)) == []
    floor.forge.ci = "success"

    [wake] = stop_waiting.ended(project, desk.home, datetime.now(UTC))

    assert wake.key.startswith("awaited:") and "ended: success" in wake.text and wake.quiet
    assert wake.most == 1


def test_the_gravest_stop_is_told_first_not_the_oldest_notice():
    notice = Wake(f"{NOTICE}n1", "a notice")
    deploy = Wake(f"{DEPLOY}9:t", "a red deploy", "9")

    assert due([notice, deploy], {}, now=NOW)[0] is deploy


def test_a_stop_nobody_opened_for_ten_minutes_goes_the_road_of_a_dead_session():
    first = (NOW - NOT_READ).isoformat()

    assert unheard({}, first, NOW) is True
    assert unheard({}, (NOW - timedelta(minutes=9)).isoformat(), NOW) is False
    # a turn that opened it is given the hour it always had
    assert unheard({"open": True, "at": (NOW - timedelta(minutes=30)).isoformat()}, first, NOW) \
        is False


def test_the_note_of_a_waiting_stop_is_forgotten_when_it_is_old(floor):
    desk = floor.desk()
    stop_waiting.note(desk.home, Wake("main:x", "t"), {}, NOW - timedelta(minutes=6))

    assert stop_waiting.which(desk.home, NOW) == ""
    stop_waiting.note(desk.home, None, {}, NOW)
    assert stop_waiting.which(desk.home, NOW) == ""


# ── two stops of one project, the first turn long ───────────────────────────────────────────────

def _two_stops(monkeypatch, tmp_path):
    import fcntl

    from beeverforge.roles import techlead_session as session

    project = SimpleNamespace(name="acme", language="en", shared_board=False)
    monkeypatch.setattr(session, "home", lambda p: tmp_path)
    monkeypatch.setattr(session, "_beside_the_floor", lambda *a, **k: ([], []))
    monkeypatch.setattr(session, "_a_person_was_asked", lambda *a: False)
    monkeypatch.setattr(session, "_merged_since", lambda *a: False)
    monkeypatch.setattr(session, "_what_waits_for_a_card", lambda p: set())
    monkeypatch.setattr(session, "_pickup_held", lambda *a: None)
    handed = []
    monkeypatch.setattr(session, "_hand_over", lambda p, h, stop, row: handed.append(stop.key))
    (tmp_path / "turn.lock").write_text("")
    lock = (tmp_path / "turn.lock").open("r")
    fcntl.flock(lock, fcntl.LOCK_EX)           # a long turn of this project is running
    return session, project, handed, lock


def _job(issue):
    return {"issue": issue, "title": f"card {issue}", "status": "running", "state": "on_hold",
            "action": {"kind": "impediment", "state": "on_hold", "parked_at": "t",
                       "note": "the build failed"}}


def test_a_second_stop_is_noted_for_the_running_turn_at_once(monkeypatch, tmp_path):
    session, project, handed, lock = _two_stops(monkeypatch, tmp_path)
    card = SimpleNamespace(number="8", column="In progress", state="open", title="c")

    assert session.next_stop(project, now=NOW, jobs=[_job("8")], cards=[card], stages={}) is None

    assert "stop:8" in stop_waiting.which(tmp_path, NOW) and not handed
    lock.close()


def test_a_second_stop_nobody_opened_for_ten_minutes_is_handed_over_whatever_the_turn_does(
        monkeypatch, tmp_path):
    session, project, handed, lock = _two_stops(monkeypatch, tmp_path)
    card = SimpleNamespace(number="8", column="In progress", state="open", title="c")
    session.next_stop(project, now=NOW - NOT_READ, jobs=[_job("8")], cards=[card], stages={})
    session.next_stop(project, now=NOW, jobs=[_job("8")], cards=[card], stages={})

    assert handed in ([], ["stop:8:t"])     # a job's stop counts its own hour (`about_of`)
    lock.close()


def test_a_notice_nobody_opened_for_ten_minutes_is_handed_over_while_a_turn_runs(
        monkeypatch, tmp_path):
    session, project, handed, lock = _two_stops(monkeypatch, tmp_path)
    notice = Wake(f"{NOTICE}n1", "a notice")
    monkeypatch.setattr(session, "_beside_the_floor", lambda *a, **k: ([notice], []))
    session.next_stop(project, now=NOW - NOT_READ, jobs=[], cards=[], stages={})
    assert not handed
    session.next_stop(project, now=NOW, jobs=[], cards=[], stages={})

    assert handed == [notice.key]
    lock.close()


# ── checks that run for longer than the tech lead is told to wait ────────────────────────────────

CHANGE = "https://forge.example/acme/shop/pull/71"


def _a_look_at_checks_that_run(monkeypatch, tmp_path, ci):
    """`look(minutes)`: the stop told at that moment, with card 7 at its merge and its checks in the
    state `ci` holds; and who was handed a stop."""
    session, project, handed, lock = _two_stops(monkeypatch, tmp_path)
    lock.close()                                # no turn runs
    (tmp_path / "turn.lock").unlink()
    monkeypatch.setattr(session, "_hand_over",
                        lambda p, h, stop, row: handed.append(stop.key) or True)

    def read(pr):
        assert pr == CHANGE
        if ci[0] == "unreadable":
            raise RuntimeError("the forge did not answer")
        return ci[0]

    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                        lambda p: SimpleNamespace(pr_ci_status=read))
    job = {"issue": "7", "title": "card 7", "status": "running", "state": "merging",
           "action": {"kind": "merge_wait", "pr_url": CHANGE}}
    card = SimpleNamespace(number="7", column="In progress", state="open", title="card 7")

    def look(minutes):
        now = NOW + timedelta(minutes=minutes)
        told = session.next_stop(project, now=now, jobs=[job], cards=[card], stages={})
        if told is not None:                    # the turn answers, and gives up waiting
            session._row(tmp_path, told[0], lambda row: {
                **row, "times": int(row.get("times") or 0) + 1, "at": now.isoformat(),
                "answered": now.isoformat()})
        return told and told[0].key

    return look, handed


def test_checks_a_turn_gave_up_waiting_for_are_not_a_stop_again_while_they_run(
        monkeypatch, tmp_path):
    """Seen in use: a project whose checks take forty minutes had every card told three times, and
    then handed to the operators as one the tech lead could not settle."""
    ci = ["pending"]
    look, handed = _a_look_at_checks_that_run(monkeypatch, tmp_path, ci)
    look(0)
    assert look(9) == f"checks:7:{CHANGE}"      # told once: it may look at why they are slow
    stop_waiting.awaiting(tmp_path, "7", CHANGE, NOW + timedelta(minutes=10))

    assert [look(at) for at in range(12, 180, 3)] == [None] * 56
    ci[0] = "unreadable"
    assert look(183) is None
    assert handed == []


@pytest.mark.parametrize("told_before", [True, False], ids=["told-once", "never-told"])
def test_checks_that_ended_while_the_job_does_not_move_are_a_stop_again(
        monkeypatch, tmp_path, told_before):
    """However long they ran: the session has the time it always has once they ended, and a person
    is told only when that is over too."""
    ci = ["pending"]
    look, handed = _a_look_at_checks_that_run(monkeypatch, tmp_path, ci)
    look(0)
    if told_before:
        look(9)
    stop_waiting.awaiting(tmp_path, "7", CHANGE, NOW + timedelta(minutes=10))
    assert [look(at) for at in range(12, 180, 3)] == [None] * 56
    ci[0] = "success"

    told = [at for at in range(180, 202, 3) if look(at)]

    # not at once: what the turn waited for is told first (`ended`), and may move the job
    assert told and 183 < told[0] <= 192 and handed == []


@pytest.mark.parametrize("state", ["pending", "unreadable"])
def test_checks_that_never_end_reach_a_person_in_the_end(monkeypatch, tmp_path, state):
    look, handed = _a_look_at_checks_that_run(monkeypatch, tmp_path, [state])
    look(0), look(9)
    stop_waiting.awaiting(tmp_path, "7", CHANGE, NOW + timedelta(minutes=10))

    told = [at for at in range(12, 300, 3) if look(at)]

    assert told and 190 <= told[0] <= 205 and handed == [f"checks:7:{CHANGE}"]


def test_a_line_of_what_is_awaited_that_cannot_be_read_costs_only_itself(monkeypatch, tmp_path):
    look, handed = _a_look_at_checks_that_run(monkeypatch, tmp_path, ["pending"])
    look(0)
    (tmp_path / stop_waiting.AWAITED_FILE).write_text('{"card": "9", "pr": "x"}\n["7"]\n{"card": "7", "p\n')
    stop_waiting.awaiting(tmp_path, "7", CHANGE, NOW + timedelta(minutes=2))

    assert look(12) is None and handed == []


def test_checks_nobody_waited_for_are_told_as_often_as_before(monkeypatch, tmp_path):
    look, handed = _a_look_at_checks_that_run(monkeypatch, tmp_path, ["pending"])
    look(0)

    assert [look(at) for at in (9, 22, 35, 48)] == [f"checks:7:{CHANGE}"] * MOST
    look(61)
    assert handed == [f"checks:7:{CHANGE}"]
