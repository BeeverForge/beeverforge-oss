# ruff: noqa
"""Six ways a stop of the Tech Lead's ended in silence, or an act went on after "leave it":
each by behaviour, on the real desk, the real outbox, and the real job."""
from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beeverforge.contracts import tech_lead as authority
from beeverforge.memory import messages
from beeverforge.ops import notice
from beeverforge.product.module import ProductModule
from beeverforge.roles import (
    handed_cards,
    handed_over,
    outbox,
    prepared,
    places,
    stop_waiting,
    techlead_session as ts,
    what_stopped,
)
from beeverforge.roles.running import Said
from beeverforge.roles.tool import Act
from beeverforge.roles.wakes import AGAIN_SLOW, MOST_SLOW, Wake, about_of, stops
from beeverforge.runtime.temporal import activities, view
from beeverforge.runtime.temporal.io import ProductBreakdownInput, TechLeadCardsInput  # noqa: F401
from beeverforge.runtime.temporal.vocabulary import GIVES_UP, LEAD_ASKED, LEAD_HAS_IT, LOOKED, LOOKING
import tests.test_the_tech_lead_hears_of_a_stop_before_any_person as T
from tests.a_product_session import ADMIN, ROOM, git_bed, session  # noqa: F401
from tests.a_techlead_session import floor  # noqa: F401
from tests.test_the_tech_lead_hears_of_a_stop_before_any_person import (  # noqa: F401
    PEOPLE,
    W,
    _at_its_merge,
    _open,
    _start,
    _worker,
    env,
    owns,
)
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    AGREED,
    ORDER,
    _its_activity,
    _run_order,
    _the_start_check_is_ready,
    call,
    card,
    world,
    writes,
)

MAINRED = Wake("main:ci:901", "The main line (main) is red: the pipeline ci failed https://ci/901",
               run="901", again=AGAIN_SLOW, most=MOST_SLOW)


@pytest.fixture()
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(places, "shelf", lambda project: tmp_path / "shelf")
    monkeypatch.setattr(what_stopped, "red_deploys", lambda *a: [])
    monkeypatch.setattr(what_stopped, "red_main", lambda *a, **k: [MAINRED])
    monkeypatch.setattr(what_stopped, "red_in_the_box", lambda *a, **k: [])
    monkeypatch.setattr(what_stopped, "red_setup", lambda *a, **k: [])
    monkeypatch.setattr(what_stopped, "open_notices", lambda project: [])
    return SimpleNamespace(name="acme", language="en", shared_board=False, enabled=True,
                           tech_lead=authority.TechLeadAuthority(mode="session"))


@pytest.fixture()
def people(monkeypatch):
    told = []
    monkeypatch.setattr(handed_over, "to_people",
                        lambda project, stop, tried: told.append((stop.key, tried)) or "people")
    return told


def _watch(project, people, *, start, hours, on_due, jobs=()):
    """Looks every 3 minutes: the minutes at which a person is told."""
    at, heard = start, []
    while at <= start + timedelta(hours=hours):
        before = len(people)
        due = ts.next_stop(project, now=at, jobs=list(jobs), cards=[], stages={})
        if len(people) > before:
            heard.append(round((at - start).total_seconds() / 60))
        if due is not None:
            on_due(at, *due)
        at += timedelta(minutes=3)
    return heard


def _turn(project, stop, before, said, acts, at, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at

    monkeypatch.setattr(ts, "datetime", Clock)
    home = ts.home(project)
    home.mkdir(parents=True, exist_ok=True)
    ts._begin(home, stop, again=False)
    ts._end(home, stop, before, said, acts=acts)


# 1. a question about ANOTHER card does not put this stop to anybody
@pytest.mark.parametrize("asked_about,silenced", [("#7", False), ("", True)])
def test_a_question_about_another_card_does_not_silence_the_main_line(
        project, people, monkeypatch, asked_about, silenced):
    def on_due(at, stop, before):
        _turn(project, stop, before, "Asked.", [Act("ask_person", asked_about, True)], at,
              monkeypatch)

    heard = _watch(project, people, start=datetime.now(UTC), hours=72, on_due=on_due)
    if not silenced:
        assert heard, "a person must hear of a main line that stays red"
    else:
        assert not heard, "a question that names no card still puts the stop to somebody"


# 2. the limit after the first answer: a person hears in the end
@pytest.mark.parametrize("pause,retry_in", [("rate_limit", 5 * 24), ("auth", 0)])
def test_the_limit_after_the_first_answer_still_ends_with_a_person(
        project, people, monkeypatch, pause, retry_in):
    def on_due(at, stop, before):
        if before == 0:
            return _turn(project, stop, 0, "I ran it again.",
                         [Act("run_deploy_again", "main:ci", True)], at, monkeypatch)
        retry = (at + timedelta(hours=retry_in)).isoformat() if retry_in else ""
        _turn(project, stop, before, Said.of("", pause, retry), [], at, monkeypatch)

    heard = _watch(project, people, start=datetime.now(UTC), hours=96, on_due=on_due)
    assert heard and heard[0] <= 6 * 60 + 3, heard
    assert "I ran it again." in people[0][1]


# 3. two matters on one card in one day are two notices
def _inbox(project):
    return [p for p in messages.pending(project.name) if p.token.startswith(notice.TOKEN)]


def test_a_second_thing_told_outside_on_a_card_is_a_second_notice(floor, monkeypatch):
    notice._reset_for_tests()
    floor.session.project.tech_lead = authority.TechLeadAuthority(mode="session")
    from beeverforge.lifecycle.ports import Ports
    heard = []
    monkeypatch.setattr(Ports, "comment", lambda self, card, text: heard.append((card, text)))
    project = floor.session.project
    ref = floor.a_card()
    floor.jobs[:] = []
    floor.call("platform_fault", what="The review could not read a document.",
               evidence="log line 12", way_around="none", number=ref)
    floor.call("report_outside", what="The disk of the build machine is full.",
               evidence="No space left on device, run 77", what_must_be_done="Free the disk.",
               number=ref)
    texts = [p.text for p in _inbox(project)]
    notice._reset_for_tests()
    assert len(texts) == 2
    assert any("No space left" in t for t in texts)
    assert any("could not read" in t for t in texts)


def test_two_stops_of_one_card_given_up_in_a_day_reach_people_both(floor, monkeypatch):
    notice._reset_for_tests()
    floor.session.project.tech_lead = authority.TechLeadAuthority(mode="session")
    from beeverforge.lifecycle.ports import Ports
    monkeypatch.setattr(Ports, "comment", lambda self, card, text: None)
    project = floor.session.project
    ref = floor.a_card()
    for when, tried in (("t1", "The box died: no memory."),
                        ("t2", "The licence of the test runner ended.")):
        handed_over.to_people(project, Wake(f"ended:{ref}:{when}", "x", ref), tried)
    texts = [p.text for p in _inbox(project)]
    notice._reset_for_tests()
    assert any("no memory" in t for t in texts) and any("licence" in t for t in texts)


# 4. a merge it asked a person about: after the answer, its giving up reaches people
def _wake(gate, now):
    found, _ = stops([{"issue": "12", "status": "running", "state": "awaiting_your_merge",
                       "title": "x", "attention": True, "action": {"kind": "merge_wait", **gate}}],
                     [], now=now, seen={})
    return found


@owns
async def test_after_the_answer_at_a_merge_its_giving_up_reaches_the_job(env, monkeypatch):
    W.ends = _open()
    async with _worker(env):
        h = await _start(env)
        monkeypatch.setattr(view, "job_handle", lambda client, project, issue: h)
        await _at_its_merge(h, env, LEAD_HAS_IT)
        await h.signal("ask_at_the_gate", "Is the old report still used? I would drop it.")
        asked = await _at_its_merge(h, env, LEAD_ASKED)
        await env.sleep(timedelta(hours=2))
        [again] = _wake(await h.query("awaiting_merge"), await env.get_current_time())
        assert about_of(again.key) == asked["lead_since"]
        assert again.key.endswith("+answered")
        for word in (LOOKING, LOOKED, GIVES_UP):
            who = await view.the_lead_says(env.client, "p", "12", word=word,
                                           about=about_of(again.key),
                                           said="It is theirs: they must merge it.")
            assert who, word
        await env.sleep(timedelta(hours=72))
        gate = await h.query("awaiting_merge")
        assert gate.get("lead") != LEAD_ASKED or [k for k in W.kinds() if k in PEOPLE]
        await h.terminate()


def test_a_merge_it_asked_about_with_a_silent_session_ends_with_a_person(project, people,
                                                                          monkeypatch):
    monkeypatch.setattr(what_stopped, "red_main", lambda *a, **k: [])
    monkeypatch.setattr(ts, "_a_person_was_asked", lambda p, r: False)
    job = {"issue": "12", "title": "x", "status": "running", "state": "awaiting_your_merge",
           "attention": True,
           "action": {"kind": "merge_wait", "lead": "asked",
                      "lead_since": "2026-12-20T10:00:00+00:00", "pr_url": "https://f/1"}}
    t0 = datetime.now(UTC)

    def on_due(at, stop, before):
        _turn(project, stop, before,
              Said.of("", "rate_limit", (t0 + timedelta(days=5)).isoformat()), [], at, monkeypatch)

    heard = _watch(project, people, start=t0, hours=72, on_due=on_due, jobs=[job])
    assert heard, "nobody was told of a merge whose session stayed silent"


# 5. "leave it": what a turn still running does is not kept
def _row(world, order, kind=outbox.HANDED, **more):
    outbox._write(world.project, {"kind": kind, "id": order["id"], "order": order,
                                  "state": outbox.BEGUN, "since": time.time(),
                                  "conversation": ROOM, "room": ROOM, "actor": ADMIN, "why": "",
                                  **more})


def _board(world):
    from beeverforge.product.board import forget_board
    forget_board()
    return [(str(t.number), t.title, t.column, t.state) for t in world.session.board()]


def test_leave_it_while_a_card_is_written_takes_it_off_and_nothing_is_ready(world):
    order = {**ORDER, "build": True, "id": "o1", "actor": ADMIN}
    _row(world, order)

    def plan(_turn, call):
        call("write_cards", cards=[card("Export: the VAT column")])
        handed_cards.take_back(world.session.desk(turn="t9", person=ADMIN), ["o1"])
        call("write_cards", cards=[card("Export: the VAT total")])
        return "Done."

    _run_order(world, plan, order=order)
    assert _board(world) == []
    assert not [t for t in world.told if "ready" in str(t).lower()]
    assert not [r for r in world.product.runs if "work is written" in r.message]


def test_leave_it_then_a_card_is_not_corrected(world):
    made = ProductModule(world.project, via="api").file_ticket(
        title="Export: VAT", described="x", reported_by=ADMIN,
        card="## Objective\n\nold objective\n\n## Acceptance criteria\n\n- [ ] old criterion\n")
    ref = str(made.ref).lstrip("#")
    from beeverforge.adapters.board import build_board
    build_board(world.project).set_column(issue=ref, issue_url="", name="TO-DO")
    order = {**ORDER, "fault": False, "card": ref, "id": "o2", "actor": ADMIN}
    _row(world, order)
    said = []

    def plan(_turn, call):
        handed_cards.take_back(world.session.desk(turn="t9", person=ADMIN), ["o2"])
        said.append(call("correct_card", objective="new objective"))
        return "Done."

    world.product.plans.append("It is corrected.")
    try:
        _run_order(world, plan, order=order)
    except Exception:
        pass
    assert said and said[0][1], said
    assert "new objective" not in world.session.board()[0].body


def test_leave_it_in_the_middle_of_a_breakdown_takes_what_it_wrote_off(world):
    row_id = outbox.breakdown_id(world.project, AGREED)
    outbox._write(world.project, {"kind": outbox.BREAKDOWN, "id": row_id, "number": AGREED,
                                  "state": outbox.BEGUN, "since": time.time(),
                                  "conversation": ROOM, "room": ROOM, "actor": ADMIN, "why": ""})

    def plan(_turn, call):
        call("write_cards", cards=[card("Closing pack: collect the ledger lines")])
        handed_cards.take_back(world.session.desk(turn="t9", person=ADMIN), [row_id])
        return "Done."

    world.product.plans.append("Ready.")
    world.run(plan, run_id="r2", build=True)
    assert _board(world) == []


# 6. "leave it" takes only what this work wrote
def test_leave_it_keeps_the_cards_of_an_earlier_work(world):
    world.product.plans.append("Ready.")
    world.run(writes(card("Closing pack: collect the ledger lines")), run_id="r1", build=False)
    before = _board(world)
    assert before
    world.session.wrote("prepare the part that is missing")
    call(world, world.session.desk(turn="p5"), "prepare_the_work", requirement_number=AGREED)
    [row] = [r for r in outbox.rows(world.project) if r["state"] == outbox.BEGUN]
    world.session.wrote("no, leave it")
    call(world, world.session.desk(turn="p6"), "take_back", ids=[row["id"]])
    assert _board(world) == before


# N5. a card under a builder at a merge is not rewritten
def test_a_card_a_builder_works_on_at_the_merge_is_not_corrected(floor):
    ref = floor.a_card()
    floor.mended_by_a_builder(ref)
    text, refused = floor.call("correct_card", number=ref, why="x", objective="another objective")
    assert refused
    assert "another objective" not in floor.session.board()[0].body


# N8. four waits for the same checks are one turn
def test_four_waits_on_one_change_are_one_turn(project, monkeypatch):
    now = datetime.now(UTC)
    monkeypatch.setattr(what_stopped, "red_main", lambda *a, **k: [])
    home = ts.home(project)
    home.mkdir(parents=True, exist_ok=True)
    for n in range(4):
        stop_waiting.awaiting(home, "7", "https://f/pull/7", now + timedelta(seconds=n))
    forge = SimpleNamespace(pr_ci_status=lambda *, pr: "success")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", lambda p: forge)
    got = stop_waiting.ended(project, home, now + timedelta(minutes=1))
    assert len(got) == 1


# N6. what it said last reaches a person as it wrote it
def test_what_it_said_last_reaches_a_person_whole(tmp_path):
    long = " ".join(f"word{n}" for n in range(1200))
    stop = Wake("main:ci:901", "x")
    got = handed_over.what_it_tried(SimpleNamespace(language="en"), stop,
                                    {"times": 1, "said": long}, tmp_path)
    assert got.endswith("word1199") and "…" not in got


# N1 / N12. the role that understood the answer says whether the card goes on
def _answered(floor, monkeypatch, **said):
    from beeverforge.product import action_sessions
    from beeverforge.runtime.temporal import asks as A

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def consult(self, q, c):
            return None

        def entries(self):
            return []

    monkeypatch.setattr(A, "po_role", lambda p: R())
    project, ref = floor.session.project, floor.a_card()
    floor.parked(ref)
    floor.call("ask_person", number=ref, question="Is the old report still used?",
               you_would_pick="Drop it")
    item = action_sessions.find(action_sessions._product(project), card=ref)
    got = action_sessions.give_answer(
        project, ProductModule(project, via="api"),
        {"thread": item.key, "text": "answer", "settles": [], **said}, by=ADMIN)
    return got, [t.column for t in floor.session.board() if str(t.number) == ref]


def test_an_answer_the_role_says_goes_on_queues_the_card(floor, monkeypatch):
    got, column = _answered(floor, monkeypatch, goes_on=True)
    assert got.ok, got.detail
    assert column != ["Backlog"] and "Ask me to queue" not in got.ack


@pytest.mark.parametrize("said", [{}, {"goes_on": False}])
def test_an_answer_that_does_not_say_it_goes_on_starts_nothing(floor, monkeypatch, said):
    got, column = _answered(floor, monkeypatch, **said)
    assert got.ok, got.detail
    assert column == ["Backlog"]


def test_the_questions_tool_takes_goes_on_to_the_door(world, monkeypatch):
    from beeverforge.roles import open_questions
    from beeverforge.roles.open_questions import Answer

    seen = []
    monkeypatch.setattr(open_questions.door, "ask", lambda desk, entry, **k: seen.append(entry))
    item = SimpleNamespace(key="k", name="n", about={"card": "1", "question": "q"})
    monkeypatch.setattr("beeverforge.product.action_sessions.session_of",
                        lambda project, key: item)
    desk = SimpleNamespace(project=world.project, conversation="c", sent=[], person=ADMIN)
    one = SimpleNamespace(about=("k", "q"))
    open_questions._answer_the_techlead(desk, one, Answer(yes=None, words="no, drop it",
                                                          goes_on=False))
    open_questions._answer_the_techlead(desk, one, Answer(yes=None, words="yes",
                                                          goes_on=True))
    assert [e["goes_on"] for e in seen] == [False, True]


# 7. "leave it" never takes out the card a hand-over is ABOUT
def _a_card_in_the_queue(world):
    made = ProductModule(world.project, via="api").file_ticket(
        title="Export: VAT", described="x", reported_by=ADMIN,
        card="## Objective\n\nold objective\n\n## Acceptance criteria\n\n- [ ] old criterion\n")
    ref = str(made.ref).lstrip("#")
    from beeverforge.adapters.board import build_board
    build_board(world.project).set_column(issue=ref, issue_url="", name="TO-DO")
    return ref


def test_leave_it_after_a_correction_keeps_the_card_the_hand_over_is_about(world):
    ref = _a_card_in_the_queue(world)
    order = {**ORDER, "fault": False, "card": ref, "id": "j1", "actor": ADMIN}
    _row(world, order)

    def plan(_turn, call):
        call("look", do="card", number=ref)
        call("correct_card", objective="new objective")
        handed_cards.take_back(world.session.desk(turn="t9", person=ADMIN), ["j1"])
        return "Done."

    world.product.plans.append("It is corrected.")
    _run_order(world, plan, order=order)
    assert [row[0] for row in _board(world)] == [ref]


def test_leave_it_while_the_news_is_written_keeps_the_card_it_is_about(world):
    from beeverforge.product.authoring import WriteResult

    ref = _a_card_in_the_queue(world)
    order = {**ORDER, "fault": False, "card": ref, "id": "j2", "actor": ADMIN}
    _row(world, order)
    prepared.keep_written(world.project, "handed-j2",
                          [WriteResult(ok=True, ref="#" + ref, front="Export: VAT",
                                       detail="corrected")])
    handed_cards.take_back(world.session.desk(turn="t9", person=ADMIN), ["j2"])
    assert [row[0] for row in _board(world)] == [ref]


# N6, the other half: for a stop with no job a person reads the Tech Lead's last words whole
def test_a_stop_with_no_job_gives_a_person_the_last_words_whole(floor):
    notice._reset_for_tests()
    project = floor.session.project
    project.tech_lead = authority.TechLeadAuthority(mode="session")
    tried = "word " * 500 + "THE LAST WORD: only Ana can end it."
    handed_over.to_people(project, Wake("main:ci:9", "The main line is red https://ci/9"), tried)
    [one] = _inbox(project)
    notice._reset_for_tests()
    assert "THE LAST WORD: only Ana can end it." in one.text


def test_a_held_pickup_is_not_said_to_be_a_session_that_cannot_run():
    stop = Wake("idle:9", "x", most=0, held="The poller is paused (a note). It ends with `go`.")
    for language, word in (("en", "Pickup is held"), ("pt-BR", "retida")):
        said = handed_over.said_to_people(stop, "", language)
        assert word in said and "`go`" in said
        assert "cannot run" not in said and "não roda" not in said
