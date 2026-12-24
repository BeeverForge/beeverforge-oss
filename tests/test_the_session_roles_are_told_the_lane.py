"""The product owner and the Tech Lead, as sessions, read the project's lane in their tools: how
many cards it builds at once, which card holds it, since when, what frees it, and the floor only as
the deployment's ceiling."""
from __future__ import annotations

from a_product_session import git_bed, session  # noqa: F401 -- the fixtures
from a_techlead_session import floor  # noqa: F401 -- the fixture

from beeverforge.lifecycle import record
from beeverforge.roles import product_tools, techlead_tools
from beeverforge.runtime import endings

SINCE = "2026-12-10T10:00:00+00:00"
THE_REAL_JOBS = techlead_tools._jobs      # before the fixture `floor` puts its own in its place


def _working(card: str) -> dict:
    return {"project": "acme", "issue": card, "status": "running", "state": "running",
            "start_time": SINCE, "action": None}


def test_the_product_owner_reads_who_holds_the_lane(session, monkeypatch):  # noqa: F811
    monkeypatch.setattr("beeverforge.product.parked._jobs", lambda: [_working("66")])

    text = product_tools.overview(session.desk())

    assert "acme's lane: it builds one card at a time" in text
    assert f"#66 holds a place in the lane since {SINCE}" in text
    assert "it is not acme's limit" in text


def test_a_lane_nobody_could_read_counts_no_free_place(session, monkeypatch):  # noqa: F811
    monkeypatch.setattr("beeverforge.product.parked._jobs", lambda: None)

    text = product_tools.overview(session.desk())

    assert "The project's lane could not be read" in text
    assert "there is room in the lane" not in text


def test_the_tech_lead_reads_who_holds_the_lane(floor):  # noqa: F811
    floor.jobs[:] = [_working("66")]

    text, refused = floor.call("floor")

    assert not refused, text
    assert "acme's lane: it builds one card at a time" in text
    assert f"#66 holds a place in the lane since {SINCE}" in text


def test_the_tech_lead_reads_a_lane_with_room_when_no_job_runs(floor):  # noqa: F811
    floor.jobs[:] = []

    text, refused = floor.call("floor")

    assert not refused, text
    assert "acme's lane: it builds one card at a time" in text
    assert "It could not be read" not in text


def test_the_tech_lead_is_told_of_a_lane_nobody_read(floor, monkeypatch):  # noqa: F811
    def away(_run):
        raise ConnectionError("no engine")

    monkeypatch.setattr("beeverforge.runtime.temporal.standing.from_a_thread", away)
    monkeypatch.setattr(techlead_tools, "_jobs", THE_REAL_JOBS)

    text, refused = floor.call("floor")

    assert not refused, text
    assert "they could not be read: this is not `none`" in text
    assert "never count the floor's slots as room for it" in text
    assert "it builds one card at a time" not in text


def test_the_facts_of_an_answer_count_the_lane_from_every_job_and_say_when_nobody_read_them(
        floor):  # noqa: F811
    from beeverforge.techlead import conversation

    project = floor.session.project
    about_another_card, _, _ = conversation._whole_factory(project, [], every=[_working("66")])
    away, _, _ = conversation._whole_factory(project, [], every=None)

    assert f"#66 holds a place in the lane since {SINCE}" in about_another_card["holds.md"]
    assert "lane could not be read" in away["holds.md"]
    assert "the jobs could not be read, so what is stopped is not known" in away["holds.md"]


def test_both_read_a_card_awaiting_refinement_as_that(floor):  # noqa: F811
    ref = floor.a_card()
    project = floor.session.project
    tracker = floor.session.desk().module()._tracker()
    done = endings.refinement_end(project, ref, reason="the pricing table is not in the code",
                                  tracker=tracker, event_id="refused-1", box_said=False)
    assert done.moved.recorded and record.read(record.keyed_sink(), "acme", ref).rows

    po = product_tools.read_card(floor.session.desk(), ref)
    lead, refused = floor.call("look", number=ref)

    assert "awaiting refinement" in po.lower()
    assert not refused and "awaiting refinement" in lead.lower()


def test_the_tech_lead_searches_what_the_product_holds(floor):  # noqa: F811
    ref = floor.a_card("Reports keep the total filter")

    text, refused = floor.call("search", text="total filter")

    assert not refused, text
    assert "Reports keep the total filter" in text, ref
