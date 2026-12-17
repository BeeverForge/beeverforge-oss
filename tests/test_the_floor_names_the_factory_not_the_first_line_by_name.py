"""The whole floor's headline does not name the first stopped line by its name.

A deployment of twelve lines had seven with pickup off, four armed and one holding a card for a
person. Its floor said

    Stopped — pickup for financeportal-ab-net is off — a card in TO-DO will not be taken, ...

and `financeportal-ab-net` was in the sentence for one reason: the ladder sorts by `(rung,
project)`, so of seven rung-4 causes the first by NAME led. It was not the worst line or the oldest
one. The word was wrong too: `Stopped` is "no card will be picked up", and four lines would take
theirs. The action under the sentence turned on one line of seven.

THE RULE. In the whole-floor scope a cause that stops ONE line (`pickup_off`, `box_gate`) leads only
when no line can take a card. While one can, they are pinned beside the headline, each under its
line, and the headline is what the rest of the floor says. When every line of a deployment of
several is stopped, one counted cause leads and names none of them. A cause that stops every line
(the poller, the engine) is not a line's and still leads. A line's own scope is its own floor: it
is Stopped, as before.
"""

from __future__ import annotations

from beeverforge import floor
from tests.test_the_floor_is_a_platform_capability import world

PROVEN = {"state": "proven", "gate": "", "detail": ""}


def line(name: str, **over) -> dict:
    return {"name": name, "enabled": True, "box": dict(PROVEN), **over}


def off(name: str) -> dict:
    return line(name, enabled=False)


def refused(name: str) -> dict:
    return line(name, box={"state": "unproven", "gate": "never_proven",
                           "detail": f"the box for {name} has never been proven"})


def causes_of(got: floor.FloorState, cause: str) -> list[dict]:
    return [c for c in got.also if c["cause"] == cause]


# ── 1. a line that stops does not stop the factory while another line takes cards ───────────────

def test_a_line_with_pickup_off_does_not_make_the_factory_Stopped_while_another_is_armed():
    got = floor.state(world(projects=[line("alpha"), off("borea"), line("cedar")]))
    assert (got.word, got.cause) == ("Armed", "armed"), got.line
    assert "borea" not in got.clause, "the headline names a line the others do not share"
    off_lines = causes_of(got, "pickup_off")
    assert [(c["project"], c["pinned"]) for c in off_lines] == [("borea", True)], (
        "the stopped line must stay beside the headline, under its own name")
    assert got.also_more == 0


def test_the_stopped_lines_are_not_ranked_by_their_names_when_a_card_is_in_production():
    got = floor.state(world(
        projects=[off("aardvark"), line("borea"), off("cedar")],
        jobs=[{"project": "borea", "issue": "7", "status": "running", "title": "Add a login"}]))
    assert (got.word, got.cause) == ("Working", "running"), got.line
    assert sorted(c["project"] for c in causes_of(got, "pickup_off")) == ["aardvark", "cedar"]


def test_a_person_waited_for_leads_over_lines_that_are_off():
    got = floor.state(world(
        projects=[off("aardvark"), line("borea")],
        inbox=[{"project": "borea", "issue": "9", "kind": "merge", "title": "A change"}]))
    assert (got.word, got.cause) == ("Needs you", "needs_you"), got.line
    assert [c["project"] for c in causes_of(got, "pickup_off")] == ["aardvark"]


def test_a_box_that_would_be_refused_on_one_line_does_not_stop_the_others_either():
    got = floor.state(world(projects=[line("alpha"), refused("borea")]))
    assert (got.word, got.cause) == ("Armed", "armed"), got.line
    gated = causes_of(got, "box_gate")
    assert [(c["project"], c["cmd"]) for c in gated] == [("borea", "beeverforge box prove borea")]


def test_a_deployment_that_runs_no_job_at_once_is_said_with_a_line_off_beside_it():
    """What stops EVERY line is not the off line's to hide: the headline is the slots, and the line
    that is off stays pinned under its name."""
    got = floor.state(world(projects=[off("aardvark"), line("borea")], slots=0))
    assert got.cause == "slots_held", got.line
    assert [c["project"] for c in causes_of(got, "pickup_off")] == ["aardvark"]


def test_an_unread_line_is_not_a_line_that_takes_cards_it_is_a_line_it_could_not_read():
    """`enabled: None` is its own answer. The headline says what it could not read; the line that
    is off stays pinned, and nothing promises a card will be taken."""
    got = floor.state(world(projects=[off("aardvark"), line("borea", enabled=None)]))
    assert got.word == "Unknown", got.line
    assert "borea takes cards" in got.clause or "borea takes cards" in got.detail
    assert [c["project"] for c in causes_of(got, "pickup_off")] == ["aardvark"]


# ── 2. when no line takes a card the factory says so once, counted ──────────────────────────────

def test_every_line_off_is_one_Stopped_sentence_that_counts_and_names_none():
    got = floor.state(world(projects=[off("alpha"), off("borea"), off("cedar")]))
    assert (got.rung, got.word, got.cause) == (4, "Stopped", "lines_stopped"), got.line
    assert got.clause == ("pickup is off on all 3 lines — a card in TO-DO will not be taken, "
                          "whatever the engine is doing")
    assert got.actions == [], "one button cannot turn on three lines; each line has its switch"
    assert sorted(c["project"] for c in causes_of(got, "pickup_off")) == ["alpha", "borea", "cedar"]
    assert all(c["pinned"] for c in causes_of(got, "pickup_off"))


def test_a_mix_of_off_and_refused_lines_is_counted_by_kind():
    got = floor.state(world(projects=[off("alpha"), refused("borea"), off("cedar")]))
    assert (got.word, got.cause) == ("Stopped", "lines_stopped"), got.line
    assert got.clause == ("none of the 3 lines will take a card — pickup is off on 2, and the box "
                          "of 1 will be refused")
    assert not any(n in got.clause for n in ("alpha", "borea", "cedar"))


def test_every_box_refused_is_counted_without_a_pickup_count():
    got = floor.state(world(projects=[refused("alpha"), refused("borea")]))
    assert got.cause == "lines_stopped", got.line
    assert got.clause == "none of the 2 lines will take a card — the box of each will be refused"


def test_a_deployment_of_one_line_still_names_it_the_floor_and_the_line_are_one():
    got = floor.state(world(projects=[off("alpha")]))
    assert (got.cause, got.word) == ("pickup_off", "Stopped"), got.line
    assert "alpha" in got.clause
    assert any(a["key"] == "enable" and a["project"] == "alpha" for a in got.actions)


# ── 3. what does not move ───────────────────────────────────────────────────────────────────────

def test_a_line_s_own_floor_is_still_Stopped_when_it_is_the_one_that_is_off():
    got = floor.state(world(projects=[line("alpha"), off("borea")]), "borea")
    assert (got.rung, got.word, got.cause) == (4, "Stopped", "pickup_off")
    assert any(a["key"] == "enable" for a in got.actions)
    assert floor.state(world(projects=[line("alpha"), off("borea")]), "alpha").word == "Armed"


def test_a_stop_of_the_whole_deployment_still_leads_over_the_lines():
    got = floor.state(world(projects=[line("alpha"), off("borea")],
                            intake={"on": False, "note": "held for the audit"}))
    assert (got.word, got.cause) == ("Stopped", "poller_paused"), got.line
    assert [c["project"] for c in causes_of(got, "pickup_off")] == ["borea"]


def test_the_census_and_each_line_s_own_verdict_are_the_same_as_before():
    got = floor.state(world(projects=[line("alpha"), off("borea"), off("cedar")]))
    assert got.census["armed"] == 1 and got.census["stopped"] == 2 and got.census["total"] == 3
    assert got.per_project["borea"]["cause"] == "pickup_off"
    assert got.per_project["alpha"]["word"] == "Armed"
