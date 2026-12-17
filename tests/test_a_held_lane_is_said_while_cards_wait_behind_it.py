"""A pull request a person holds is said while cards wait behind it on the lane (the stop of
2026-12-12).

WHAT HAPPENED. A card's pull request waited at its merge gate for a person and held the project's
only lane for fourteen hours, five cards queued behind it, until an operator merged it by hand. The
requester was told once, when the wait began (`events.ready_for_you`); the only other telling,
`events.pull_requests_at_the_gate`, waits 48 hours and says nothing of the lane — so nothing
fired.

THE RULE PINNED HERE. The Tech Lead's round, which sees every gate a person holds, tells the card's
requester and the operators when cards have waited behind it on the lane for more than a set time
— `BEEVERFORGE_LANE_HELD_TELL_AFTER_HOURS`, default 4, bounded 1 to 72 — and again every 24 hours
while the wait lasts, at most 7 times per wait, the seventh saying it is the last. The requester
hears how many cards wait behind, the first three by reference, and the one thing they can do:
accept the change, or say what to change. The operators read it on the card. A gate with no card
behind it is not said here.
"""
# ruff: noqa: F811 — `registry`, `ledger` and `told` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product import events
from beeverforge.runtime import lanes
from tests.test_events_and_the_agenda import (  # noqa: F401
    ROOM,
    ledger,
    registry,
    told,
)

PR = "https://forge/pr/1"
GATE = [("500", PR)]
T0 = 1_000_000.0
HOUR = 3600.0


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("BEEVERFORGE_LANE_HELD_TELL_AFTER_HOURS", raising=False)


def _behind(*cards: str) -> None:
    lanes.record(ROOM, {c: ["500"] for c in cards})


def _round(registry, hours: float) -> list[dict]:
    return events.lanes_held_at_the_gate(registry, GATE, now=T0 + hours * HOUR)


# ── the knob ───────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("set_to, hours", [(None, 4.0), ("6", 6.0), ("0", 1.0), ("0.5", 1.0),
                                           ("500", 72.0), ("soon", 4.0), ("", 4.0)])
def test_the_knob_has_a_default_and_its_bounds(monkeypatch, set_to, hours):
    if set_to is not None:
        monkeypatch.setenv("BEEVERFORGE_LANE_HELD_TELL_AFTER_HOURS", set_to)

    assert lanes.held_tell_after_hours() == hours


def test_the_cards_behind_a_card_are_read_from_the_lanes_record():
    lanes.record(ROOM, {"13": ["500"], "14": ["#500", "13"], "15": ["499"]})

    assert lanes.behind(ROOM, "#500") == ["13", "14"]
    assert lanes.behind(ROOM, "600") == []


# ── the telling ────────────────────────────────────────────────────────────────────────────────

def test_nothing_is_said_before_the_set_time(registry, ledger, told):
    _behind("13")

    assert _round(registry, 0) == [] and _round(registry, 3.9) == []
    assert told == []


def test_past_the_set_time_the_requester_hears_what_waits_behind_and_what_to_do(registry, ledger,
                                                                                 told):
    _behind("13", "14", "15", "16")
    _round(registry, 0)

    [telling] = _round(registry, 4.1)

    assert (telling["card"], telling["pr"], telling["behind"]) == ("500", PR, ["13", "14", "15",
                                                                               "16"])
    [said] = told
    text = said["text"]
    assert "4" in text and "#13" in text and "#14" in text and "#15" in text
    assert "#16" not in text, "more than the first three were named"
    assert "aceit" in text.lower() and "mud" in text.lower(), text  # accept, or say what to change


def test_a_gate_with_no_card_behind_it_is_not_said_here(registry, ledger, told):
    _round(registry, 0)

    assert _round(registry, 10) == [] and told == []


def test_it_is_said_again_every_day_at_most_seven_times_and_the_last_says_so(registry, ledger,
                                                                            told):
    _behind("13")
    _round(registry, 0)
    said_at = []
    for hours in [4.1, 5, 27, 28.2, 52, 52.3, 76.4, 100.5, 124.6, 148.7, 172.8, 196.9, 400]:
        if _round(registry, hours):
            said_at.append(hours)

    assert said_at == [4.1, 28.2, 52.3, 76.4, 100.5, 124.6, 148.7], said_at
    assert len(told) == 7
    last = told[-1]["text"].lower()
    assert "último" in last or "ultimo" in last or "last" in last, told[-1]["text"]
    assert all(t["text"] != told[-1]["text"] for t in told[:-1])


def test_the_knob_moves_the_first_telling(registry, ledger, told, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_LANE_HELD_TELL_AFTER_HOURS", "1")
    _behind("13")
    _round(registry, 0)

    assert _round(registry, 1.2)


# ── the operators, on the card ─────────────────────────────────────────────────────────────────

def test_the_round_says_it_on_the_card_for_the_operators(registry, monkeypatch, caplog):
    from types import SimpleNamespace

    from beeverforge.runtime.temporal import activities as acts

    comments: list[tuple[str, str]] = []
    monkeypatch.setattr(acts, "_tracker_for", lambda project: None)
    monkeypatch.setattr(acts, "_queued", lambda project, tracker: SimpleNamespace(
        comment=lambda ref, body: comments.append((ref, body))))
    monkeypatch.setattr(acts, "_ready_to_try", lambda *a, **k: False)
    monkeypatch.setattr(events, "pull_requests_at_the_gate", lambda *a, **k: [])
    monkeypatch.setattr(events, "lanes_held_at_the_gate", lambda project, gates, **k: [
        {"card": "500", "pr": PR, "behind": ["13", "14"], "hours": 5, "last": False}])

    acts._pull_requests_waiting(registry, GATE)  # noqa: SLF001

    [(card, body)] = comments
    assert card == "500" and "#13" in body and PR in body
    assert any("BEEVERFORGE_LANE_HELD" in r.getMessage() for r in caplog.records)
