"""An agreed requirement is turned into cards by the Tech Lead's turn, whichever door asked for it
(ADR-0061): the conversation's yes, the page's "Break down", its Accept, the command line.

What is held here is the turn itself: what it is told, what it may write, a part it leaves out or
that waits for a person, a list refused whole, a round cut by its worker and run again. What the
person reads when it ends is the product role's to say, and is held where that is
(`test_the_tech_lead_writes_the_cards_of_a_session_project.py`).

The activity is run whole, on the real module and the local board, with a harness of this test's
that holds a session.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import asyncio
import dataclasses
import fcntl
import subprocess
import threading
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from temporalio.testing import ActivityEnvironment

from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts.run import AgentRunResult
from beeverforge.memory import store
from beeverforge.memory.ledger import DELIVERY, waiting
from beeverforge.product import breaking, door, stop, unfiled
from beeverforge.product.authoring import NOT_WAITING, WriteResult
from beeverforge.product.board import forget_board
from beeverforge.product.corpus import Requirement
from beeverforge.product.module import ProductModule, _Filing
from beeverforge.product.role import IssueDraft, ProductAnswer, RequirementDraft
from beeverforge.registry import ProjectRegistry
from beeverforge.roles import breakdown, factory_turn, news, places
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import ProductBreakdownInput
from beeverforge.runtime.temporal.workflow import _ROUND_CEILING
from tests.a_product_session import ADMIN, OUTSIDER, git_bed, session  # noqa: F401
from tests.a_scripted_session import Scripted

ROOM = "room"
AGREED = 1
TITLES = ("Closing pack: collect the ledger lines", "Closing pack: one PDF of the month")


def card(title: str = TITLES[0], **more) -> dict:
    return {"title": title, "objective": "Finance gets every ledger line of the month.",
            "criteria": [{"must": "collecting a month with 3 lines returns 3 lines",
                          "proof": "test"}], **more}


@pytest.fixture
def world(session, monkeypatch):
    """The product set to a session, its harness, the conversation's announcements, and one way to
    run the breakdown as its workflow does."""
    ProjectRegistry().set_conversation("acme", "session")
    harness, product, told = Scripted(), Scripted(), []

    async def announce(project, *, id, conversation, text, room="", **_k):
        told.append((conversation, text))

    monkeypatch.setattr(door, "announce", announce)
    # THE TECH LEAD'S HARNESS WRITES THE CARDS (`harness`); the product role's only tells the
    # person when the work is ready
    monkeypatch.setattr("beeverforge.adapters.agent.build_product", lambda project: product)
    monkeypatch.setattr("beeverforge.adapters.agent.build_asker",
                        lambda project, role="": harness if role == "techlead" else product)

    def run(*plans, **given):
        harness.plans += plans
        given = {"number": AGREED, "actor": ADMIN, "asked_for": True, "conversation": ROOM,
                 "room": ROOM, **given}
        forget_board()
        return asyncio.run(_its_activity().run(
            activities.product_role_break_down, ProductBreakdownInput(project="acme", **given)))

    return SimpleNamespace(run=run, harness=harness, told=told, session=session,
                           project=ProjectRegistry().get("acme"))


def _its_activity() -> ActivityEnvironment:
    """The breakdown's activity, with the time its workflow gives it."""
    env = ActivityEnvironment()
    env.info = dataclasses.replace(env.info, start_to_close_timeout=_ROUND_CEILING,
                                   started_time=datetime.now(UTC))
    return env


def by_hand(project, title: str, **filing) -> str:
    """A card of requirement 1 that this breakdown did not write; its ref."""
    module = ProductModule(project, via="api")
    made = module._file_one(
        IssueDraft(title=title, objective="x", acceptance_criteria=["y"], proves_with=["test"],
                   cites=AGREED), module.context().corpus.by_number(AGREED), module._tracker(),
        module._board(), filing=_Filing(**filing))
    assert made.ok, made.detail
    forget_board()
    return str(made.ref).lstrip("#")


def writes(*cards, then: str = "Done."):
    """A run that writes `cards` in one call and ends."""
    def plan(_turn, call) -> str:
        text, refused = call("write_cards", cards=list(cards))
        plan.answers.append((text, refused))
        return then

    plan.answers = []
    return plan


def refs(rows) -> list[str]:
    return [str(r["ref"]).lstrip("#") for r in rows]


# ── the cards, and who writes them ──────────────────────────────────────────────────────────────

def test_the_cards_are_in_the_backlog_each_citing_its_requirement_and_what_it_builds_on(world):
    rows = world.run(writes(card(), card(TITLES[1], builds_on=[1])))
    assert [(r["ok"], r["front"]) for r in rows] == [(True, TITLES[0]), (True, TITLES[1])]
    one, two = world.session.board()
    assert refs(rows) == [str(one.number), str(two.number)]
    assert {one.column, two.column} == {"Backlog"} and one.title == TITLES[0]
    assert "REQ-0001" in one.body and f"#{one.number}" in two.body


def test_it_is_told_whose_yes_it_is_and_the_requirement_whole(world):
    world.run(writes(card()))
    message = world.harness.runs[0].message
    assert "This is NOT a person talking to you: ana asked" in message
    assert "REQ-0001 “Seed”, whole:" in message and "the seed holds" in message
    assert "No card was written for it yet." in message and ", in en, in the order" in message
    assert world.harness.runs[0].seconds == breakdown.SECONDS


def test_it_can_read_write_this_requirements_cards_and_nothing_else(world):
    answers = []

    def reaches(_turn, call) -> str:
        answers.append(call("start_work", cards=["1"]))
        answers.append(call("write_cards", cards=[card()], requirement_number=2))
        return writes(card())(_turn, call)

    world.run(reaches)
    assert world.harness.runs[0].tools == [
        *(t.name for t in news.reading_tools()), "write_cards", "no_card_for"]
    assert "There is no tool `start_work`" in answers[0][0]
    assert answers[1][1] and "`requirement_number` is not something this tool takes" in answers[1][0]


def test_a_list_with_something_wrong_is_refused_whole_and_mended_in_the_same_turn(world):
    plan = []

    def mends(_turn, call) -> str:
        plan.append(call("write_cards", cards=[card(), card(TITLES[1], waits_for=["#99"])]))
        plan.append(call("write_cards", cards=[card(), card(TITLES[1])]))
        return "Done."

    rows = world.run(mends)
    assert plan[0][1] and "no such card on the board" in plan[0][0] and not plan[1][1]
    assert len(rows) == 2 == len(world.session.board())


def test_cards_written_in_two_calls_are_one_breakdown_and_none_is_a_stranger(world):
    def twice(_turn, call) -> str:
        first, _ = call("write_cards", cards=[card()])
        second, refused = call("write_cards", cards=[card(TITLES[1])])
        assert not refused, second
        return "Done."

    assert [r["front"] for r in world.run(twice)] == list(TITLES)


# ── what has no card is said, and kept ──────────────────────────────────────────────────────────

def test_a_part_a_card_covers_already_is_said_with_the_card_and_no_other_is_written(world):
    world.run(writes(card()))
    [there] = world.session.board()
    answers = []

    def covers(_turn, call) -> str:
        answers.append(call("no_card_for", part="Collecting a month", card="#99"))
        answers.append(call("no_card_for", part="Collecting a month", card=f"#{there.number}"))
        return "Done."

    [row] = world.run(covers)
    assert (row["ok"], row["existed"], refs([row])) == (True, True, [str(there.number)])
    assert row["criterion"] == "collecting a month with 3 lines returns 3 lines"
    assert answers[0][1] and "There is no card #99" in answers[0][0]
    assert f"- #{there.number} [Backlog] {TITLES[0]}" in world.harness.runs[-1].message
    assert len(world.session.board()) == 1
    tracker = ProductModule(world.project)._tracker()
    assert not any("also" in c.body.lower() for c in tracker.comments(str(there.number))), (
        "a card of this very requirement was told that it serves it too")


def test_a_card_given_up_covers_nothing(world):
    world.run(writes(card()))
    [there] = world.session.board()
    ProductModule(world.project, via="api").close_card(str(there.number), actor=ADMIN,
                                                       reason="not wanted")
    plan = []

    def covers(_turn, call) -> str:
        plan.append(call("no_card_for", part="Collecting a month", card=f"#{there.number}"))
        return "Done."

    [row] = world.run(covers)
    assert plan[0][1] and "covers nothing" in plan[0][0] and not row["ok"]
    assert "No card was written for it yet." in world.harness.runs[-1].message


def test_a_part_that_waits_for_a_person_is_said_with_the_question_and_kept(world):
    def asks(_turn, call) -> str:
        text, refused = call("no_card_for", part="Closing pack: who signs it",
                             because="nobody said who signs the pack.",
                             question="Who signs the pack?", proposed="the finance lead.")
        assert not refused, text
        return writes(card())(_turn, call)

    rows = world.run(asks)
    assert [(r["front"], r["ok"]) for r in rows] == [
        ("Closing pack: who signs it", False), (TITLES[0], True)]
    [kept] = unfiled.left_out(world.project)[AGREED]
    assert kept["front"] == "Closing pack: who signs it"
    assert kept["why"] == "nobody said who signs the pack"


def test_neither_a_card_nor_a_reason_is_no_answer_for_a_part(world):
    plan = []

    def says_nothing(_turn, call) -> str:
        plan.extend([call("no_card_for", part="Who signs"), call("no_card_for", part="  ",
                                                                 because="x"),
                     call("write_cards", cards=[])])
        return "Done."

    world.run(says_nothing)
    assert [refused for _text, refused in plan] == [True] * 3


def test_a_part_first_left_out_and_then_written_is_the_card(world):
    """The last word on a part is what became of it."""
    def changes_its_mind(_turn, call) -> str:
        call("no_card_for", part=TITLES[0], because="it was not clear")
        return writes(card())(_turn, call)

    [row] = world.run(changes_its_mind)
    assert row["ok"] and row["front"] == TITLES[0]


def test_a_session_that_writes_nothing_where_all_is_there_says_what_is_there(world):
    world.run(writes(card()))
    [row] = world.run("Everything is in that card.")
    assert row["ok"] and row["existed"]


def test_a_session_that_writes_nothing_and_says_nothing_filed_nothing(world):
    [row] = world.run("I had a look.")
    assert not row["ok"] and "recorded nothing" in row["detail"]


# ── the parts a person named, and no other ──────────────────────────────────────────────────────

@pytest.fixture
def named(world):
    """Requirement 1 has one card, and a person confirmed that two parts of it have none."""
    world.run(writes(card()))
    unfiled.name(world.project, AGREED, ["The pack as a PDF", "Who signs the pack"])
    return world


def test_only_the_parts_named_are_written_and_each_is_answered_for(named):
    plan = []

    def only(_turn, call) -> str:
        plan.append(call("write_cards", cards=[card(TITLES[1], completes="The pack as a PDF"),
                                               card("Closing pack: an archive")]))
        plan.append(call("write_cards", cards=[card(TITLES[1], completes="The pack as a PDF")]))
        return "Done."

    rows = named.run(only)
    message = named.harness.runs[-1].message
    assert "ONLY THESE PARTS were asked for" in message and "- “Who signs the pack”" in message
    assert plan[0][1] and "an archive” is none of them" in plan[0][0] and not plan[1][1]
    assert [(r["part"], r["ok"]) for r in rows] == [("The pack as a PDF", True),
                                                    ("Who signs the pack", False)]
    assert len(named.session.board()) == 2, "a card nobody asked for was written"
    [left] = unfiled.left_out(named.project)[AGREED]
    assert left["front"] == "Who signs the pack" and "no card for that part" in left["why"]


def test_a_part_whose_title_is_on_the_board_is_that_card_with_its_criterion(named):
    module = ProductModule(named.project, via="api")
    made = module.file_ticket(title=TITLES[1], described="x", reported_by=ADMIN, card=(
        "## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] the pack is a PDF\n"))
    assert made.ok, made.detail
    forget_board()
    rows = named.run(writes(card(TITLES[1], completes="The pack as a PDF")))
    assert (rows[0]["part"], rows[0]["existed"]) == ("The pack as a PDF", True)
    assert rows[0]["criterion"] == "the pack is a PDF"


def test_an_acceptances_own_breakdown_is_of_the_whole_requirement(named):
    named.run(writes(card(TITLES[1])), asked_for=False)
    message = named.harness.runs[-1].message
    assert "ONLY THESE PARTS" not in message and "Parts of it known to have no card" in message


def test_parts_that_all_have_their_card_ask_no_model(named):
    ran = len(named.harness.runs)
    for title in ("The pack as a PDF", "Who signs the pack"):
        by_hand(named.project, title)
    rows = named.run()
    assert len(named.harness.runs) == ran and all(r["existed"] for r in rows) and len(rows) == 2


def test_a_session_that_cannot_answer_says_it_of_each_part_named(named):
    rows = named.run(lambda _t, _c: AgentRunResult(ok=False, summary="limit", raw_output=""))
    assert [r["part"] for r in rows] == ["The pack as a PDF", "Who signs the pack"]
    assert all("recorded nothing" in r["because"] and not r["ok"] for r in rows)


def test_parts_nobody_can_read_file_nothing(world, monkeypatch):
    def unread(*_a, **_k):
        raise RuntimeError("the ledger is away")

    monkeypatch.setattr(unfiled, "named", unread)
    [row] = world.run()
    assert not row["ok"] and "could not read which parts" in row["detail"]
    assert world.harness.runs == []


# ── what is on the board meanwhile ──────────────────────────────────────────────────────────────

def test_a_card_somebody_wrote_meanwhile_is_told_once_before_anything_is_written(world):
    plan = []

    def meanwhile(_turn, call) -> str:
        by_hand(world.project, "By hand")
        plan.append(call("write_cards", cards=[card()]))
        plan.append(call("write_cards", cards=[card()]))
        return "Done."

    [row] = world.run(meanwhile)
    assert plan[0][1] and "somebody wrote for this requirement" in plan[0][0]
    assert "By hand" in plan[0][0] and not plan[1][1] and row["front"] == TITLES[0]


def test_a_card_that_waited_for_a_part_waits_for_its_card(world):
    by_hand(world.project, "Closing pack: sent by mail", waiting_on="The pack as a PDF")
    [row] = world.run(writes(card(TITLES[1], completes="The pack as a PDF")))
    assert row["part"] == "The pack as a PDF"
    assert "“The pack as a PDF”" in world.harness.runs[0].message
    forget_board()
    waiter = next(t for t in world.session.board() if t.title == "Closing pack: sent by mail")
    from beeverforge.contracts.waiting import title_in

    assert f"#{refs([row])[0]}" in waiter.body and not title_in(waiter.body), waiter.body


def test_the_delivery_is_owed_where_the_requirement_was_asked_and_to_who_asked(world):
    rows = world.run(writes(card()), conversation="person:bruno", requester=OUTSIDER)
    [owed] = waiting(store.read("acme"), kind=DELIVERY)
    assert owed.context["conversation"] == "person:bruno"
    from beeverforge.product.speaker import sealed

    assert owed.context["requester"] == sealed(OUTSIDER), "whoever pressed is not who asked"
    assert refs(rows)[0] in str(owed.context)


def test_a_delivery_is_owed_for_a_part_found_on_the_board_too_and_its_card_says_so(world):
    module = ProductModule(world.project, via="api")
    made = module.file_ticket(title="An older card", described="x", reported_by=ADMIN,
                              card="## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] y\n")
    assert made.ok, made.detail
    ref = str(made.ref).lstrip("#")

    def covers(_turn, call) -> str:
        call("no_card_for", part="The old part", card=ref)
        return "Done."

    world.run(covers)
    assert any(str(x.subject) == "1" for x in waiting(store.read("acme"), kind=DELIVERY))
    comments = ProductModule(world.project)._tracker().comments(ref)
    assert any("REQ-0001" in c.body for c in comments), "nothing on it says that it serves it"


def test_a_card_found_is_put_in_its_column_when_nobody_ever_did(world, monkeypatch):
    """What a worker that died between the write and the placement leaves: the pen that places one
    is asked, with the board as it was read."""
    ref, asked = by_hand(world.project, "Left by a dead worker"), []
    monkeypatch.setattr(ProductModule, "_place_a_card_never_placed",
                        lambda self, found, **k: asked.append((found, k["on_board"], k["by"])))

    def covers(_turn, call) -> str:
        call("no_card_for", part="The old part", card=ref)
        return "Done."

    world.run(covers)
    assert asked == [(f"#{ref}", {ref: "Backlog"}, ADMIN)]




# ── refused before any model, in the words there were ───────────────────────────────────────────

def _proposed(world) -> int:
    made = ProductModule(world.project, via="api").propose(
        ProductAnswer(ok=True, draft=RequirementDraft(title="Not agreed", why="x",
                                                      must_be_true=["it holds"])),
        actor=ADMIN, asked_by=ADMIN, date="2026-12-18", source="test", on_own_behalf=True)
    return int(made.number)


@pytest.mark.parametrize("case", ["no such requirement", "not agreed", "may not", "unreadable",
                                  "before its code", "read off the code"])
def test_every_refusal_is_one_result_with_its_reason_and_asks_no_model(world, monkeypatch,
                                                                         case):
    given = {"actor": ADMIN, "asked_for": True}
    number = {"no such requirement": 99, "not agreed": 0}.get(case, AGREED) or _proposed(world)
    if case == "may not":
        given["actor"] = OUTSIDER
    known = ProductModule(world.project, via="api").context()
    if case == "unreadable":
        known = SimpleNamespace(available=False, reason="away", link=known.link)
    if case in ("unreadable", "before its code"):
        monkeypatch.setattr(ProductModule, "context", lambda self, **_k: known)
        monkeypatch.setattr("beeverforge.contracts.project.before_its_code",
                            lambda _p: case == "before its code")
    if case == "read off the code":
        given["asked_for"] = False
        monkeypatch.setattr(Requirement, "came_from_the_code", property(lambda self: True))
    ours = breakdown.cards_of(world.project, number, **given)
    assert len(ours) == 1 and not ours[0].ok and ours[0].detail
    assert world.harness.runs == []


def test_a_board_that_would_start_a_new_card_by_itself_gets_none(world, monkeypatch):
    """The classic role drafts first and is refused then; here no model writes a card for it."""
    held = WriteResult(ok=False, detail="a new card would start by itself", refusal=NOT_WAITING)
    monkeypatch.setattr(ProductModule, "_born_in_the_queue", lambda self, *_a, **_k: held)
    assert breakdown.cards_of(world.project, AGREED, actor=ADMIN, asked_for=True) == [held]
    assert world.harness.runs == [] and world.session.board() == []


def test_a_board_nobody_can_read_is_said_and_nothing_is_written(world, monkeypatch):
    monkeypatch.setattr(ProductModule, "_read_board", lambda self, **_k: ([], "it is away"))
    [row] = breakdown.cards_of(world.project, AGREED, actor=ADMIN, asked_for=True)
    assert not row.ok and "could not read the work board" in row.detail
    assert world.harness.runs == []


# ── when it does not end ────────────────────────────────────────────────────────────────────────

def test_a_session_that_cannot_be_asked_filed_nothing_and_says_so(world, monkeypatch, caplog):
    monkeypatch.setattr("beeverforge.adapters.agent.build_asker",
                        lambda project, role="": SimpleNamespace(name="other"))
    [row] = world.run()
    assert not row["ok"] and "recorded nothing" in row["detail"]
    assert "BEEVERFORGE_ROLE_SESSION_UNAVAILABLE" in caplog.text


def test_one_that_failed_after_a_write_did_not_finish_and_is_never_told_as_done(world):
    def fails(_turn, call) -> AgentRunResult:
        call("write_cards", cards=[card()])
        return AgentRunResult(ok=False, summary="the model went away", raw_output="")

    with pytest.raises(factory_turn.CannotBeAsked, match="the model went away"):
        world.run(fails)
    assert world.told == [] and len(world.session.board()) == 1
    assert not list((places.shelf(world.project) / "roles").glob("factory_*"))


def test_a_card_that_could_not_be_written_says_why_in_the_persons_words(world, monkeypatch):
    def breaks(self, *_a, **_k):
        raise RuntimeError("the tracker is away")

    monkeypatch.setattr(ProductModule, "_file_one", breaks)
    [row] = world.run(writes(card()))
    assert not row["ok"] and row["front"] == TITLES[0]
    assert "I could not record it just now" in row["because"] and "tracker" not in row["detail"]
    [kept] = unfiled.left_out(world.project)[AGREED]
    assert kept["front"] == TITLES[0]




def test_a_round_waits_for_the_one_before_it_to_let_go(world):
    """An attempt given up for dead may still be ending: two of them on one session fork it."""
    place = factory_turn.Place.of(world.project, f"techlead-breakdown:{AGREED}:run-1")
    place.home.mkdir(parents=True)
    world.harness.plans.append(writes(card()))
    rows: list = []
    work = threading.Thread(target=lambda: rows.extend(breakdown.cards_of(
        world.project, AGREED, actor=ADMIN, asked_for=True, run="run-1")))
    with (place.home / "turn.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        work.start()
        work.join(timeout=8)
        assert work.is_alive() and world.harness.runs == []
    work.join(timeout=60)
    assert [r.ok for r in rows] == [True]


def test_ending_without_a_word_after_the_cards_is_ending(world):
    """Its last line is read by nobody, so one that never came costs nothing."""
    [row] = world.run(writes(card(), then=""))
    assert row["ok"]


def test_a_round_cut_by_its_worker_goes_on_where_it_was_and_writes_nothing_twice(world):
    def cut(_turn, call) -> str:
        call("write_cards", cards=[card()])
        stop.current().cancel("the worker went away")
        return "never read"

    again = []

    def goes_on(_turn, call) -> str:
        again.append(call("write_cards", cards=[card()]))
        again.append(call("write_cards", cards=[card(TITLES[1])]))
        again.append(call("write_cards", cards=[card(TITLES[1])]))
        return "Done."

    given = {"actor": ADMIN, "asked_for": True, "run": "run-1"}
    world.harness.plans += [cut, goes_on]
    with stop.holding(stop.TurnStop()), pytest.raises(stop.TurnCancelled):
        breakdown.cards_of(world.project, AGREED, **given)
    forget_board()
    rows = breakdown.cards_of(world.project, AGREED, **given)
    first, second = world.harness.runs
    assert second.session == first.session and "cut by a restart" in second.message
    assert "cut by a restart" not in first.message
    assert "This was already done" in again[0][0] and "Look at the board" in again[1][0]
    assert [r.front for r in rows] == list(TITLES) and len(world.session.board()) == 2
    assert not second.home.exists() and not second.ground.exists()


def _place(world, run):
    """The home of the turn `run` was: the harness is given the folder it is open in."""
    from beeverforge.roles import places

    return places.shelf(world.project) / "roles" / run.home.name


def test_a_round_whose_session_is_lost_too_is_told_what_was_written(world):
    def cut(_turn, call) -> str:
        call("write_cards", cards=[card()])
        stop.current().cancel("the worker went away")
        return "never read"

    world.harness.plans += [cut, "Done."]
    given = {"actor": ADMIN, "asked_for": True, "run": "run-1"}
    with stop.holding(stop.TurnStop()), pytest.raises(stop.TurnCancelled):
        breakdown.cards_of(world.project, AGREED, **given)
    (_place(world, world.harness.runs[0]) / "session.sealed").unlink()     # the session is lost
    forget_board()
    [row] = breakdown.cards_of(world.project, AGREED, **given)
    message = world.harness.runs[1].message
    assert "Already done in this turn, by your tools" in message and "The product is" in message
    assert message.count(TITLES[0]) >= 2 and row.front == TITLES[0]


def test_a_part_written_in_the_first_of_two_calls_is_answered_for_once(world):
    """The board read at the second call holds the first one's card: it is not told twice."""
    def leaves_one(_turn, call) -> str:
        call("no_card_for", part=TITLES[0], because="it was not clear")
        return "Done."

    def twice(_turn, call) -> str:
        assert not call("write_cards", cards=[card()])[1]
        assert not call("write_cards", cards=[card(TITLES[1])])[1]
        return "Done."

    world.run(leaves_one)
    assert [(r["front"], r["existed"]) for r in world.run(twice)] == [
        (TITLES[0], False), (TITLES[1], False)]
    assert AGREED not in unfiled.left_out(world.project)


def test_a_round_run_again_after_its_last_part_was_written_asks_nobody_and_leaves_no_place(named):
    def cut(_turn, call) -> str:
        call("write_cards", cards=[card(TITLES[1], completes="The pack as a PDF"),
                                   card("Who signs the pack")])
        call("write_cards", cards=[card("The pack as a PDF")])
        stop.current().cancel("the worker went away")
        return "never read"

    named.harness.plans.append(cut)
    given = {"actor": ADMIN, "asked_for": True, "run": "run-1"}
    with stop.holding(stop.TurnStop()), pytest.raises(stop.TurnCancelled):
        breakdown.cards_of(named.project, AGREED, **given)
    ran = len(named.harness.runs)
    place = _place(named, named.harness.runs[-1])
    assert place.exists(), "its place is what a round run again goes on from"
    forget_board()
    rows = breakdown.cards_of(named.project, AGREED, **given)
    assert len(named.harness.runs) == ran and {r.part for r in rows} == {
        "The pack as a PDF", "Who signs the pack"}
    assert not place.exists()


def test_the_activity_given_up_ends_the_session_with_it(world):
    began, ended = threading.Event(), []

    def waits(_turn, _call) -> str:
        halt = stop.current()
        began.set()
        ended.append(halt._gone.wait(20))
        return ""

    async def cancelled() -> None:
        task = asyncio.ensure_future(_its_activity().run(
            activities.product_role_break_down,
            ProductBreakdownInput(project="acme", number=AGREED, actor=ADMIN, asked_for=True)))
        while not began.is_set() and not task.done():
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    world.harness.plans.append(waits)
    asyncio.run(cancelled())
    assert ended == [True], "the session ran on for nobody"


# ── what it writes is read by everybody ─────────────────────────────────────────────────────────



def test_people_are_told_in_the_conversations_language_and_the_cards_are_the_projects(world):
    from beeverforge.product.language import speaking_in

    world.harness.plans.append(writes(card()))
    breakdown.cards_of(speaking_in(world.project, "pt-BR"), AGREED, actor=ADMIN, asked_for=True)
    message = world.harness.runs[0].message
    assert ", in en, in the order they must be built" in message


# ── the doors ───────────────────────────────────────────────────────────────────────────────────

class _Engine:
    def __init__(self) -> None:
        self.started: list = []

    async def start_workflow(self, name, inp, **_k):
        self.started.append((name, inp))


@pytest.mark.parametrize("button", ["break down", "accept"])
def test_the_pages_two_buttons_start_it_and_the_session_writes(world, monkeypatch, button):
    """The row, the progress and the answer are one code for both buttons; the activity's session
    writes."""
    engine = _Engine()

    async def the_engine():
        return engine

    async def nobody_running(*_a, **_k):
        return ""

    monkeypatch.setattr(door, "_engine", the_engine)
    monkeypatch.setattr(breaking, "former_running", nobody_running)
    by = Actor(id=ADMIN, via="panel", admin=True)
    number = AGREED if button == "break down" else _proposed(world)
    act = catalog._product_break_down if button == "break down" else catalog._product_accept
    out = asyncio.run(act(project="acme", number=str(number), by=by, yes=True))
    assert out.ok and out.data["running"] is True and out.data["filed"] == []
    assert f"The cards for requirement {number} are being written now" in out.message
    [(name, inp)] = engine.started
    assert name == "ProductBreakdownWorkflow" and inp.actor == ADMIN and inp.conversation
    # …AND WHAT THE WORKER DOES WITH IT
    world.harness.plans.append(writes(card()))
    forget_board()
    asyncio.run(_its_activity().run(activities.product_role_break_down, inp))
    assert world.harness.runs




def test_it_is_told_where_the_repositorys_declared_written_rules_are(world, monkeypatch, tmp_path):
    # ITS OWN CACHE: a checkout another test brought up moments ago would be served as it was
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "repo-cache"))
    code = Path(world.project.repo_path)
    (code / "docs" / "adr").mkdir(parents=True)
    (code / "docs" / "guidelines.md").write_text("Money is kept in cents.\n")
    (code / "docs" / "adr" / "0001-one-ledger.md").write_text("# One ledger\n")
    (code / ".beeverforge" / "project.yaml").write_text(
        'version: 1\nsetup: []\nvalidate:\n  test: "true"\n'
        "docs:\n  constraints: docs/adr/*.md\n  guidelines: [docs/guidelines.md, docs/gone.md]\n")
    for args in (("add", "-A"), ("commit", "-qm", "rules")):
        subprocess.run(["git", "-C", str(code), *args], check=True)
    there = []

    def looks(turn, call) -> str:
        ground = world.harness.runs[-1].ground
        there.extend(p.relative_to(ground).as_posix()
                     for p in Path(ground).glob("src/*/docs/guidelines.md"))
        return writes(card())(turn, call)

    world.run(looks)
    message = world.harness.runs[0].message
    [guideline] = there
    records = guideline.replace("guidelines.md", "adr/*.md")
    assert f"written rules: {guideline}; decision records: {records}." in message
    assert "gone.md" not in message and "Money is kept" not in message


def test_a_guideline_that_cannot_be_resolved_hides_no_other_written_rule(tmp_path):
    """A link to itself among the declared guidelines: the others are still named."""
    from beeverforge.product import sizing

    (tmp_path / "docs" / "adr").mkdir(parents=True)
    (tmp_path / "docs" / "a.md").write_text("A rule.\n")
    (tmp_path / "docs" / "adr" / "0001-one.md").write_text("# One\n")
    (tmp_path / "docs" / "loop.md").symlink_to("loop.md")
    (tmp_path / ".beeverforge").mkdir()
    (tmp_path / ".beeverforge" / "project.yaml").write_text(
        'version: 1\nsetup: []\nvalidate:\n  test: "true"\n'
        "docs:\n  constraints: docs/adr/*.md\n  guidelines: [docs/loop.md, docs/a.md]\n")
    assert sizing.written_rules(tmp_path) == (["docs/a.md"], "docs/adr/*.md")

