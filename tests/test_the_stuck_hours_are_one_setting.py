"""#1436: how long a job may run at no gate before it is called stuck is one setting, and the Stop
offer and the tech lead's rounds read the same value.

WHAT WAS WRONG: `LONG_RUNNING_HOURS = 10` was a constant in `techlead/watch.py`, read by the panel's
`view.is_wedged` (whether a job is offered Stop) and by the rounds (how long an armed auto-merge
waits for its build before it is mentioned). A deployment whose jobs take minutes waited ten hours
before a hung one was offered Stop, and a browser test could not make a real job stuck without
waiting that long: the suite reached the rule only by forging `start_time` in a dict.

WHAT IS HELD HERE:
  · unset, the value is 10 hours, as it was;
  · `BEEVERFORGE_STUCK_AFTER_HOURS` sets it, in hours, fractions included;
  · a value that is not a finite number above zero is refused by name in the log, once, and the
    default stands: it is never read as 0, which would call every job stuck the moment it starts;
  · the Stop offer and the rounds change together with it, in the same process, with no restart;
  · nothing in `beeverforge/` reads the constant but the function that reads the setting, so a new
    reader cannot ignore the setting by importing the default.
"""

from __future__ import annotations

import ast
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from beeverforge.runtime.temporal import view as tv
from beeverforge.techlead import watch as w
from beeverforge.techlead.watch import (
    GATE_WAIT_HOURS,
    LONG_RUNNING_HOURS,
    STUCK_AFTER_ENV,
    WAITING,
    AtAGate,
    FloorState,
    long_running_hours,
    watch,
)
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parent.parent
LOG = "beeverforge.techlead"


@pytest.fixture(autouse=True)
def _nothing_set_and_nothing_said_yet(monkeypatch):
    """Each test starts with the setting unset and no unreadable value already said: the warning is
    once per process, so a test that follows another would otherwise see none."""
    monkeypatch.delenv(STUCK_AFTER_ENV, raising=False)
    monkeypatch.setattr(w, "_STUCK_AFTER_SAID", set())


def _running_for(hours: float) -> dict:
    """A live job at no gate that started `hours` ago, as `view.is_wedged` reads a row."""
    started = datetime.now(UTC) - timedelta(hours=hours)
    return {"action": None, "start_time": started.isoformat()}


def _waiting_for_its_build(hours: float):
    """What the rounds say about an armed auto-merge that has waited `hours` for its build."""
    return watch(FloorState(at_a_gate=[AtAGate(ticket="87", hours=hours, gate="ci")]))


def _said(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if STUCK_AFTER_ENV in r.getMessage()]


# ── 1. the value ────────────────────────────────────────────────────────────────────────────────

def test_unset_it_is_ten_hours_as_it_was():
    assert long_running_hours() == 10.0
    assert isinstance(long_running_hours(), float)
    assert LONG_RUNNING_HOURS == 10, "the default moved: say so in the release note and the docs"


@pytest.mark.parametrize("raw,hours", [("0.5", 0.5), ("36", 36.0), ("  2  ", 2.0), ("0.01", 0.01)])
def test_a_deployment_sets_the_hours(raw, hours, monkeypatch):
    monkeypatch.setenv(STUCK_AFTER_ENV, raw)

    assert long_running_hours() == hours


@pytest.mark.parametrize("raw", ["", "   "])
def test_an_empty_setting_is_an_unset_one_and_says_nothing(raw, monkeypatch, caplog):
    monkeypatch.setenv(STUCK_AFTER_ENV, raw)

    with caplog.at_level(logging.WARNING, logger=LOG):
        assert long_running_hours() == 10.0

    assert _said(caplog) == []


@pytest.mark.parametrize("raw", ["0", "-3", "-0.5", "soon", "10h", "1,5", "nan", "inf", "-inf"])
def test_a_value_that_is_not_hours_above_zero_is_refused_by_name_and_never_read_as_zero(
        raw, monkeypatch, caplog):
    """THE EXPENSIVE DIRECTION. Zero would call every job stuck as it starts, and `view.is_wedged`
    would offer to terminate work that is delivering; `inf` would never offer Stop at all."""
    monkeypatch.setenv(STUCK_AFTER_ENV, raw)

    with caplog.at_level(logging.WARNING, logger=LOG):
        hours = long_running_hours()

    assert hours == 10.0, f"{raw!r} was read as {hours}"
    said = _said(caplog)
    assert len(said) == 1, f"the refusal of {raw!r} was said {len(said)} times: {said}"
    assert repr(raw) in said[0], "the refusal does not show the value it refused"


def test_a_refusal_is_said_once_not_on_every_read_of_the_job_list(monkeypatch, caplog):
    """`is_wedged` asks for the value once per row, on every stream tick."""
    monkeypatch.setenv(STUCK_AFTER_ENV, "soon")

    with caplog.at_level(logging.WARNING, logger=LOG):
        for _ in range(5):
            long_running_hours()
        assert len(_said(caplog)) == 1

        monkeypatch.setenv(STUCK_AFTER_ENV, "later")
        long_running_hours()

    assert len(_said(caplog)) == 2, "a second unreadable value is a second thing to say"


# ── 2. the two readers ──────────────────────────────────────────────────────────────────────────

def test_the_stop_offer_and_the_rounds_read_the_same_value_and_follow_it_without_a_restart(
        monkeypatch):
    """A job at no gate for an hour, and an armed auto-merge that has waited an hour for its build:
    stuck on a deployment that says 0.5, busy on one that says nothing or says 20. The setting
    changes between the calls, in this process, because it is read on every call and never at
    import."""
    assert tv.is_wedged(_running_for(1.0), live=True) is False
    assert _waiting_for_its_build(1.0) == []

    monkeypatch.setenv(STUCK_AFTER_ENV, "0.5")
    assert tv.is_wedged(_running_for(1.0), live=True) is True
    assert [f.kind for f in _waiting_for_its_build(1.0)] == [WAITING]
    assert tv.is_wedged(_running_for(0.4), live=True) is False, "a job under the limit is stuck"

    monkeypatch.setenv(STUCK_AFTER_ENV, "20")
    assert tv.is_wedged(_running_for(12.0), live=True) is False, (
        "the Stop offer still reads ten hours")
    assert _waiting_for_its_build(12.0) == [], "the rounds still read ten hours"


def test_a_gate_a_person_holds_keeps_its_own_patience_whatever_the_setting_says(monkeypatch):
    """The setting is how long a job may RUN. A pull request waiting for its author is not running,
    and it is mentioned after `GATE_WAIT_HOURS`, on its own clock (`test_a_gate_is_not_a_stall`)."""
    def at_the_merge_gate(hours: float):
        return watch(FloorState(at_a_gate=[AtAGate(ticket="87", hours=hours, gate="merge")]))

    assert [f.kind for f in at_the_merge_gate(GATE_WAIT_HOURS + 1)] == [WAITING]

    monkeypatch.setenv(STUCK_AFTER_ENV, "20")
    assert [f.kind for f in at_the_merge_gate(GATE_WAIT_HOURS + 1)] == [WAITING], (
        "a person's gate waits for the stuck hours")

    monkeypatch.setenv(STUCK_AFTER_ENV, "0.5")
    assert at_the_merge_gate(1.0) == [], "a person's gate is chased on the stuck clock"


def test_the_stop_offer_asks_the_rounds_for_its_number(monkeypatch):
    """Not a number of its own that happens to agree: whatever the rounds' reader answers is what
    the offer uses, so a third reader cannot be added in one and not the other."""
    monkeypatch.setattr(w, "long_running_hours", lambda: 3.0)

    assert tv._wedged_after() == 3.0


# ── 3. no reader of the default ─────────────────────────────────────────────────────────────────

@pytest.mark.whole_tree
def test_nothing_reads_the_default_but_the_function_that_reads_the_setting():
    """A reader of `LONG_RUNNING_HOURS` ignores the setting, and the button and the alarm disagree
    again for the deployment that set one. The AST, not the text: a comment may name it."""
    watch_path = ROOT / "beeverforge" / "techlead" / "watch.py"
    reader = next(n for n in parsed(watch_path).body
                  if isinstance(n, ast.FunctionDef) and n.name == "long_running_hours")
    inside = range(reader.lineno, reader.end_lineno + 1)

    readers = []
    for path in sorted((ROOT / "beeverforge").rglob("*.py")):
        for node in ast.walk(parsed(path)):
            named = (
                (isinstance(node, ast.Name) and node.id == "LONG_RUNNING_HOURS"
                 and isinstance(node.ctx, ast.Load))
                or (isinstance(node, ast.Attribute) and node.attr == "LONG_RUNNING_HOURS")
                or (isinstance(node, ast.alias) and node.name == "LONG_RUNNING_HOURS"))
            if not named:
                continue
            line = getattr(node, "lineno", None)
            if path == watch_path and line in inside:
                continue
            readers.append(f"{path.relative_to(ROOT).as_posix()}:{line}")

    assert readers == [], (
        f"these read the default and so ignore BEEVERFORGE_STUCK_AFTER_HOURS: {readers}")
