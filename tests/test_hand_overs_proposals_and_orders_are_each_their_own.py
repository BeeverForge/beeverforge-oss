"""Rows are not found by matching and acts are not tied to one another (the review of the join):
each hand-over has its own id and `take_back` names ids; each proposal is performed by its own
handle whatever the others are; an order is done at once and never touches a proposal that waits;
nothing is tied to a proposal; a yes whose write fails goes back to waiting."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

from beeverforge.product.module import ProductModule
from beeverforge.roles import outbox, waiting
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (
    TERMS,
    _the_start_check_is_ready,  # noqa: F401
    call,
    hand,
    handed,  # noqa: F401
    world,  # noqa: F401
)

T2 = {"title": "Export in colour", "why": "They print it.",
      "must_be_true": ["the export has colour"]}


def _rows(world):
    return [(r["id"], r["state"], r["order"]["said"]) for r in outbox.rows(world.project)
            if r.get("kind") == outbox.HANDED]


def test_two_faults_on_one_requirement_are_two_hand_overs_with_two_ids(handed):
    hand(handed, "the total is wrong", fault=True, requirement_number=1)
    hand(handed, "and the date is in american format", fault=True, requirement_number=1)
    assert len(handed.orders) == 2 and len({o["id"] for o in handed.orders}) == 2
    assert len(_rows(handed)) == 2


def test_taking_back_names_ids_and_without_one_takes_nothing(handed):
    for said in ("the export has no VAT column", "the login page is slow", "the logo is blurred"):
        hand(handed, said, fault=True, requirement_number=1)
    ids = {said: i for i, _s, said in _rows(handed)}
    handed.session.wrote("leave the logo")
    desk = handed.session.desk(turn="tb")
    text, refused = call(handed, desk, "take_back")
    assert not refused and "NOTHING WAS TAKEN BACK" in text and all(i in text for i in ids.values())
    assert {s for _i, s, _w in _rows(handed)} == {outbox.BEGUN}
    text, refused = call(handed, desk, "take_back", ids=[ids["the logo is blurred"]])
    assert not refused
    state = {said: s for _i, s, said in _rows(handed)}
    assert state["the logo is blurred"] == outbox.LET_GO
    assert state["the login page is slow"] == outbox.BEGUN
    text, refused = call(handed, desk, "take_back", ids=["no-such-id"])
    assert refused and "No hand-over of theirs has the id" in text


def _kept(world, desk, terms, **more):
    text, refused = call(world, desk, "propose_requirement", **terms, build=True, **more)
    assert not refused and "KEPT as" in text, text
    return waiting.waiting(world.project, desk.person, desk.conversation)[-1]["id"]


def _reqs(world):
    return {r.title for r in ProductModule(world.project).context(refresh=True).corpus.requirements}


def test_two_proposals_of_two_turns_then_yes_to_both_writes_both(world):
    world.session.wrote("I need the pack")
    one = world.session.desk(turn="p1")
    first = _kept(world, one, TERMS)
    waiting.mark_shown(one.project, one.turn, one._now().timestamp())
    world.session.wrote("good, and the export in colour?")
    two = world.session.desk(turn="p2")
    second = _kept(world, two, T2)
    waiting.mark_shown(two.project, two.turn, two._now().timestamp())
    world.session.wrote("yes to both")
    later = world.session.desk(turn="m3")
    text, refused = call(world, later, "confirm", which=[first, second])
    assert not refused and text.count(": DONE.") == 2, text
    assert {TERMS["title"], T2["title"]} <= _reqs(world)


def test_three_proposals_of_one_reply_the_first_and_third_then_the_second(world):
    world.session.wrote("three things")
    desk = world.session.desk(turn="p1")
    t3 = {"title": "Pack in Spanish", "why": "A branch asks.", "must_be_true": ["it reads Spanish"]}
    ids = [_kept(world, desk, t) for t in (TERMS, T2, t3)]
    waiting.mark_shown(desk.project, desk.turn, desk._now().timestamp())
    world.session.wrote("the first and the third")
    later = world.session.desk(turn="m2")
    text, refused = call(world, later, "confirm", which=[ids[0], ids[2]])
    assert not refused and "NOT DONE" not in text, text
    assert _reqs(world) >= {TERMS["title"], t3["title"]} and T2["title"] not in _reqs(world)
    world.session.wrote("and the second")
    last = world.session.desk(turn="m3")
    text, refused = call(world, last, "confirm", which=[ids[1]])
    assert not refused and "DONE" in text, text
    assert T2["title"] in _reqs(world)


def test_what_waits_has_no_clock_and_a_proposal_never_touches_another(world):
    world.session.wrote("pack")
    one = world.session.desk(turn="p1")
    first = _kept(world, one, TERMS)
    waiting.mark_shown(one.project, one.turn, one._now().timestamp())
    row = waiting.get(world.project, first)
    waiting._write(world.project, {**row, "at": row["at"] - 10 * 86400})
    world.session.wrote("colour")
    two = world.session.desk(turn="p2")
    _kept(world, two, T2)
    assert {r["id"] for r in waiting.waiting(world.project, ADMIN, one.conversation)} >= {first}


def test_one_of_two_fails_and_is_tried_again_in_the_same_turn(world, monkeypatch):
    world.session.wrote("both")
    desk = world.session.desk(turn="p1")
    ids = [_kept(world, desk, t) for t in (TERMS, T2)]
    waiting.mark_shown(desk.project, desk.turn, desk._now().timestamp())
    world.session.wrote("yes to both")
    later = world.session.desk(turn="m2")
    real = ProductModule.propose
    broke = {"on": True}

    def propose(self, *a, **k):
        if broke["on"] and T2["title"] in repr((a, k)):
            from beeverforge.product.authoring import WriteResult
            return WriteResult(ok=False, detail="the forge did not answer")
        return real(self, *a, **k)

    monkeypatch.setattr(ProductModule, "propose", propose)
    text, _ = call(world, later, "confirm", which=ids)
    assert text.count(": DONE.") == 1 and "FAILED" in text, text
    assert [r["id"] for r in waiting.waiting(world.project, ADMIN, later.conversation)] == [ids[1]]
    broke["on"] = False
    text, refused = call(world, later, "confirm", which=[ids[1]])
    assert not refused and "DONE" in text and T2["title"] in _reqs(world), text


def test_a_yes_in_the_turn_that_proposed_it_or_by_another_person_does_nothing(world):
    world.session.wrote("pack")
    desk = world.session.desk(turn="p1")
    one = _kept(world, desk, TERMS)
    text, _ = call(world, desk, "confirm", which=[one])
    assert "NOT DONE" in text and TERMS["title"] not in _reqs(world), text
    waiting.mark_shown(desk.project, desk.turn, desk._now().timestamp())
    world.session.wrote("yes", person="bruno")
    other = world.session.desk(turn="m2", person="bruno")
    text, _ = call(world, other, "confirm", which=[one])
    assert "NOT DONE" in text and TERMS["title"] not in _reqs(world), text


def test_a_proposal_of_another_conversation_is_not_shown_to_another_admin(world):
    world.session.wrote("I need the pack", conversation="person:ana")
    desk = world.session.desk(turn="p1", person="ana", conversation="person:ana")
    one = _kept(world, desk, TERMS)
    world.session.wrote("show me what ana proposed", person=ADMIN, conversation="room:x")
    other = world.session.desk(turn="r1", person=ADMIN, conversation="room:x")
    text, refused = call(world, other, "show_proposal", proposal=one)
    assert refused and "Monthly closing pack" not in text


def test_an_order_beside_a_yes_never_touches_the_proposal(handed):
    handed.session.wrote("I need the pack")
    desk = handed.session.desk(turn="p1")
    one = _kept(handed, desk, TERMS)
    made = ProductModule(handed.project, via="api").file_ticket(
        title="Export: VAT", described="x", reported_by=ADMIN,
        card="## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] y\n")
    ref = str(made.ref).lstrip("#")
    waiting.mark_shown(desk.project, desk.turn, desk._now().timestamp())
    handed.session.wrote(f"yes, and close #{ref}")
    later = handed.session.desk(turn="m2")
    closed = call(handed, later, "close_card", number=ref, why="not wanted")
    assert not closed[1], closed
    assert waiting.get(handed.project, one)["state"] == waiting.WAITS
    agreed = call(handed, later, "confirm", which=[one])
    assert not agreed[1], agreed
    assert {a.act for a in later.acts() if a.written} >= {"close", "accept"}


def test_a_hand_over_beside_a_proposal_goes_at_once_and_is_tied_to_nothing(handed):
    handed.session.wrote("the logo is blurred, and I would like a monthly pack")
    desk = handed.session.desk(turn="p1")
    text, refused = call(handed, desk, "hand_to_the_tech_lead",
                         what_they_said="the logo is blurred", fault=True)
    assert not refused and "HANDED OVER" in text, text
    assert len(handed.orders) == 1, "it went in the tool, before the turn ends"
    _kept(handed, desk, TERMS)
    assert [r["state"] for r in outbox.rows(handed.project)] == [outbox.BEGUN]


def test_a_stop_just_after_a_hand_over_says_something_was_recorded(handed):
    from beeverforge.product import stop

    handed.session.wrote("the logo is blurred")
    desk = handed.session.desk(turn="p1")
    halt = stop.TurnStop()
    with stop.holding(halt):
        call(handed, desk, "hand_to_the_tech_lead", what_they_said="the logo is blurred",
             fault=True)
    assert halt.writes >= 1


def test_a_classic_draft_waiting_at_the_switch_is_taken_over_once(world):
    from types import SimpleNamespace

    from beeverforge.product import carried_over, staging
    from beeverforge.product.role import ProductAnswer, RequirementDraft

    key = world.session.desk().conversation
    answer = ProductAnswer(ok=True, draft=RequirementDraft(
        title="Classic pack", why="They asked.", must_be_true=["it exists"]))
    staging.remember(staging.key_for(key, ADMIN), {"kind": "draft", "answer": answer},
                     lang="en", project=world.project, person=ADMIN)
    ex = SimpleNamespace(project=world.project, thread=key, user=ADMIN)
    carried_over.take(ex)
    rows = waiting.waiting(world.project, ADMIN, key)
    assert [r["draft"]["title"] for r in rows] == ["Classic pack"] and rows[0]["shown"]
    assert staging.pending_for(staging.key_for(key, ADMIN), project=world.project) is None
    carried_over.take(ex)
    assert len(waiting.waiting(world.project, ADMIN, key)) == 1


def test_what_they_dictate_is_written_and_agreed_at_once_in_one_commit(world):
    world.session.wrote("regista só isto: o tabuleiro é devolvido em 11 dias, não construir já")
    desk = world.session.desk(turn="w1")
    text, refused = call(world, desk, "write_requirement", **TERMS, build=False)
    assert not refused, text
    corpus = ProductModule(world.project).context(refresh=True).corpus
    written = [r for r in corpus.requirements if r.title == TERMS["title"]]
    assert written and written[0].status == "accepted"
    assert [a.act for a in desk.acts() if a.written][:2] == ["draft", "accept"]


def test_a_yes_written_before_the_proposal_was_heard_does_nothing(world):
    world.session.wrote("we go with the second option")
    desk = world.session.desk(turn="p1")
    one = _kept(world, desk, TERMS)
    early = world.session.wrote("yes, go ahead")         # written while the role was answering
    world.session.clock = early + __import__("datetime").timedelta(seconds=30)
    waiting.mark_shown(desk.project, desk.turn, world.session.clock.timestamp())
    later = world.session.desk(turn="m2")
    text, _ = call(world, later, "confirm", which=[one])
    assert "written before they heard it" in text and TERMS["title"] not in _reqs(world), text


def test_a_refused_proposal_is_dropped_by_its_id_and_a_later_yes_finds_nothing(world):
    world.session.wrote("pack")
    desk = world.session.desk(turn="p1")
    one = _kept(world, desk, TERMS)
    waiting.mark_shown(desk.project, desk.turn, desk._now().timestamp())
    world.session.wrote("no, forget it")
    later = world.session.desk(turn="m2")
    text, refused = call(world, later, "drop_proposal", ids=[one])
    assert not refused and "DROPPED" in text, text
    world.session.wrote("yes to all")
    last = world.session.desk(turn="m3")
    text, _ = call(world, last, "confirm", which=[one])
    assert "NOT DONE" in text and TERMS["title"] not in _reqs(world), text


def test_asking_again_to_prepare_opens_a_row_that_was_let_go_and_keeps_one_that_runs(handed):
    from beeverforge.roles import outbox

    row_id = outbox.breakdown_id(handed.project, 2)
    outbox.begin_anew(handed.project, {"kind": outbox.BREAKDOWN, "id": row_id, "number": 2})
    outbox.let_go(handed.project, row_id, "failed")
    assert outbox.stopped(handed.project, row_id)
    outbox.begin_anew(handed.project, {"kind": outbox.BREAKDOWN, "id": row_id, "number": 2})
    assert not outbox.stopped(handed.project, row_id)
    before = outbox.get(handed.project, row_id)["since"]
    outbox.begin_anew(handed.project, {"kind": outbox.BREAKDOWN, "id": row_id, "number": 2})
    assert outbox.get(handed.project, row_id)["since"] == before


def test_what_one_person_asked_in_one_private_conversation_is_told_whole_in_another_of_theirs(
        world):
    from beeverforge.roles.product_memory_tools import _proposals_like

    world.session.wrote("pack", conversation="person:ana")
    desk = world.session.desk(turn="p1", person="ana", conversation="person:ana")
    _kept(world, desk, TERMS)
    mine = world.session.desk(turn="r1", person="ana", conversation="person:ana~k3f9")
    other = world.session.desk(turn="r2", person="bruno", conversation="person:bruno")
    room = world.session.desk(turn="r3", person="ana", conversation="room:x")
    wish = TERMS["title"]
    assert [r["whole"] for r in _proposals_like(mine, wish, skip=0)[0]] == [True]
    assert [r["whole"] for r in _proposals_like(other, wish, skip=0)[0]] == [False]
    assert [r["whole"] for r in _proposals_like(room, wish, skip=0)[0]] == [False]


def test_show_again_by_id_in_another_private_conversation_of_the_same_person(world):
    world.session.wrote("pack", conversation="person:ana")
    desk = world.session.desk(turn="p1", person="ana", conversation="person:ana")
    one = _kept(world, desk, TERMS)
    mine = world.session.desk(turn="r1", person="ana", conversation="person:ana~k3f9")
    text, refused = call(world, mine, "show_proposal", proposal=one)
    assert not refused and TERMS["title"] in text, text
    other = world.session.desk(turn="r2", person="bruno", conversation="person:bruno")
    text, refused = call(world, other, "show_proposal", proposal=one)
    assert refused and TERMS["title"] not in text


def test_a_deleted_conversation_takes_its_waiting_proposals_with_it(world):
    from beeverforge.roles import places

    world.session.wrote("pack")
    desk = world.session.desk(turn="p1")
    one = _kept(world, desk, TERMS)
    places.forget(world.project, desk.conversation)
    assert waiting.get(world.project, one) is None


def test_what_somebody_outside_must_do_belongs_to_who_asked_for_it(world):
    from beeverforge.product import outside

    mine, other = "person:ana", "person:bruno"
    ask = outside.needed(world.project, what="Sign the lease", by="ana", conversation="")[0]
    assert outside.is_theirs(ask, person="ana", conversation=mine, admin=False)
    assert not outside.is_theirs(ask, person="bruno", conversation=other, admin=True)
    assert not outside.is_theirs(ask, person="ana", conversation="room:x", admin=False)
    nobody = outside.needed(world.project, what="Open the port", by="", conversation="")[0]
    assert outside.is_theirs(nobody, person="bruno", conversation=other, admin=True)
    assert not outside.is_theirs(nobody, person="bruno", conversation=other, admin=False)


def test_a_permission_refusal_is_one_short_sentence_in_the_conversations_language():
    from beeverforge.roles.door_says import did, no_permission
    from beeverforge.roles.tool import Act

    refused = Act("refused", "", False, no_permission("withdraw"), why=no_permission("withdraw"))
    assert did(refused, "pt-BR") == "✗ Sem permissão para retirar requisitos neste produto."
    assert did(refused, "en") == "✗ Not allowed to withdraw requirements in this product."
    assert "withdraw requirements" in no_permission("withdraw")


