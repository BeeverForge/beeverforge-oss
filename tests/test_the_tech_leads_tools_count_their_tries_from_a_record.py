"""The Tech Lead's limits are counted from a record on the desk's home, never from what the model
remembers: three attempts per card per day, the same act on the same card twice, five cards of its own
a day. Past a card's attempts nothing puts it back to work; the exits are always left (put aside, ask
a person, report the platform).

Each refusal says what to do instead, and is made before anything is written: the fake catalogue is
asked nothing once a limit says no.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from tests.a_techlead_session import CARD_TEXT, Floor, floor, git_bed  # noqa: F401


def _stopped(floor: Floor) -> str:
    card = floor.a_card()
    floor.parked(card)
    return card


def test_a_fourth_attempt_in_a_day_is_refused_and_says_which_acts_are_left(floor):
    card = _stopped(floor)
    for turn, act, given in (
            ("t1", "carry_on", {"why": "the cause is gone"}),
            ("t2", "give_back", {"instruction": "fix the total", "why": "wrong sum"}),
            ("t3", "run_checks_again", {"why": "a test that fails by chance"})):
        text, refused = floor.call(act, floor.desk(turn), number=card, **given)
        assert not refused, text
    asked = len(floor.performed) + len(floor.forge.calls)

    text, refused = floor.call("carry_on", floor.desk("t4"), number=card, why="once more")

    assert refused and "went back to work 3 times today" in text and "3 is the most" in text
    assert "put_aside" in text and "ask_person" in text and "platform_fault" in text
    assert len(floor.performed) + len(floor.forge.calls) == asked   # nothing was asked of anyone


def test_the_same_act_a_third_time_on_the_same_card_says_the_cause_is_another(floor):
    card = _stopped(floor)
    for turn in ("t1", "t2"):
        text, refused = floor.call("give_back", floor.desk(turn), number=card,
                                   instruction=f"the total is wrong ({turn})", why="sum skips one")
        assert not refused, text

    text, refused = floor.call("give_back", floor.desk("t3"), number=card,
                               instruction="the total is wrong (t3)", why="sum skips one")

    assert refused and "was already made 2 times" in text and "the cause is another one" in text
    assert "platform_fault" in text and "ask_person" in text and "put_aside" in text
    assert len(floor.acts("product_resume_parked")) == 2


def test_past_the_same_act_limit_another_act_may_still_remove_the_cause(floor):
    card = _stopped(floor)
    for turn in ("t1", "t2"):
        floor.call("give_back", floor.desk(turn), number=card, instruction=f"fix {turn}", why="x")

    text, refused = floor.call("carry_on", floor.desk("t3"), number=card, why="it is mended now")

    assert not refused, text


def test_past_the_days_attempts_a_finished_change_still_goes_in(floor):
    """The third attempt is the one that worked: refusing its merge would undo all three."""
    card = _stopped(floor)
    for turn, act, given in (("t1", "carry_on", {"why": "a"}),
                             ("t2", "give_back", {"instruction": "fix", "why": "b"}),
                             ("t3", "run_checks_again", {"why": "c"})):
        floor.call(act, floor.desk(turn), number=card, **given)
    floor.stopped_at_the_merge(card)
    floor.call("read_change", floor.desk("t4"), number=card)

    text, refused = floor.call("merge", floor.desk("t5"), number=card, why="green and read",
                               checked=["read the change against the two criteria"])

    assert not refused, text


def test_it_writes_so_many_cards_a_day_and_no_more(floor, monkeypatch):
    from beeverforge.roles import limits

    monkeypatch.setattr(limits, "CARDS_A_DAY", 2)
    card = {**CARD_TEXT, "title": "The closing test no longer depends on the clock"}
    for n in range(2):
        text, refused = floor.call("write_cards", floor.desk(f"t{n}"), cards=[
            {**card, "title": f"{card['title']} {n}"}], fault=True)
        assert not refused, text
    before = len(floor.session.board())
    text, refused = floor.call("write_cards", floor.desk("t9"), cards=[
        {**card, "title": "One more"}], fault=True)
    assert refused and "2 is the most" in text and "platform_fault" in text
    assert len(floor.session.board()) == before


def test_the_exits_are_always_left(floor, monkeypatch):
    from beeverforge.runtime.temporal import asks

    monkeypatch.setattr(asks, "ask_first", lambda *a, **k: asks.Asked(asks.ASKED))
    card = _stopped(floor)
    for turn, act, given in (("t1", "carry_on", {"why": "a"}),
                             ("t2", "give_back", {"instruction": "fix", "why": "b"}),
                             ("t3", "run_checks_again", {"why": "c"})):
        floor.call(act, floor.desk(turn), number=card, **given)

    text, refused = floor.call("put_aside", floor.desk("t4"), number=card, why="not the change",
                               what_is_needed="a decision on the rounding rule")
    assert not refused, text
    text, refused = floor.call("ask_person", floor.desk("t5"), number=card,
                               question="Should the total round up?",
                               you_would_pick="Round half up, as the invoices do")
    assert not refused, text
    text, refused = floor.call("platform_fault", floor.desk("t6"), number=card,
                               what="the card went back to the same stop",
                               evidence="two passes, no builder started",
                               way_around="set it aside")
    assert not refused, text


def test_the_count_survives_a_new_process_because_it_is_on_the_disk(floor):
    card = _stopped(floor)
    for turn, act, given in (("t1", "carry_on", {"why": "a"}),
                             ("t2", "give_back", {"instruction": "fix", "why": "b"}),
                             ("t3", "run_checks_again", {"why": "c"})):
        text, refused = floor.call(act, floor.desk(turn), number=card, **given)
        assert not refused, text

    reborn = floor.session.desk(turn="after-a-restart", person="techlead",
                                conversation="techlead")
    text, refused = floor.call("carry_on", reborn, number=card, why="again")

    assert refused and "went back to work 3 times today" in text


def test_attempts_are_counted_per_card_and_not_across_days(floor):
    one, other = floor.a_card(), floor.a_card("Closing pack: write the CSV")
    floor.jobs[:] = [{"issue": c, "status": "running", "state": "parked", "attention": True,
                      "action": {"pr_url": "u"}} for c in (one, other)]
    floor.call("give_back", floor.desk("t1"), number=one, instruction="fix", why="a")
    floor.call("run_checks_again", floor.desk("t2"), number=one, why="b")
    floor.call("start", floor.desk("t3"), cards=[one], why="c")
    text, refused = floor.call("carry_on", floor.desk("t3b"), number=one, why="d")
    assert refused and "3 times today" in text

    text, refused = floor.call("give_back", floor.desk("t4"), number=other, instruction="fix",
                               why="another card")
    assert not refused, text

    floor.session.clock = floor.session.clock.replace(day=floor.session.clock.day + 1)
    text, refused = floor.call("carry_on", floor.desk("t5"), number=one, why="a new day")
    assert not refused, text


def test_a_project_that_grants_fewer_tries_is_held_to_its_number(floor):
    from beeverforge.contracts.tech_lead import TechLeadAuthority

    card = _stopped(floor)
    floor.session.project.tech_lead = TechLeadAuthority(tries_per_card_per_day=1)
    text, refused = floor.call("carry_on", number=card, why="the cause is gone")
    assert not refused, text

    text, refused = floor.call("give_back", floor.desk("t2"), number=card, instruction="fix it",
                               why="again")

    assert refused and "1 is the most" in text


def test_a_start_of_a_card_nobody_stopped_costs_no_try(floor):
    from beeverforge.roles import limits

    card = floor.a_card()
    text, refused = floor.call("start", cards=[card], why="a repair card")
    assert not refused, text

    assert limits.tries_today(floor.desk("t9"), card) == 0


def test_a_refused_act_is_not_counted(floor):
    card = _stopped(floor)
    floor.refuses["resume"] = "the job is not parked"
    for turn in ("t1", "t2", "t3", "t4"):
        text, refused = floor.call("carry_on", floor.desk(turn), number=card, why="try")
        assert refused and "did not do `resume`" in text
    floor.refuses.clear()

    text, refused = floor.call("carry_on", floor.desk("t5"), number=card, why="now it is parked")

    assert not refused, text
