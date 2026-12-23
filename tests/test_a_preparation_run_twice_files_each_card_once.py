"""A preparation cut by a worker and run again, while the first run still writes, files each card
once: the second run is told of what the first filed and writes only what it leaves out.

SEEN. The work of one requirement was written at 17:02:38 (six cards) and again at 17:03:11 (five
others), both into the queue: the second run had read the board before the first wrote, then waited
for the session, and took the first's cards, kept in the place both share, for its own."""
# ruff: noqa: F811 — fixtures imported by name
from __future__ import annotations

from beeverforge.product.board import forget_board
from beeverforge.roles import breakdown
from tests.a_product_session import ADMIN, ROOM, git_bed, session  # noqa: F401
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    AGREED,
    TITLES,
    _the_start_check_is_ready,
    card,
    world,
)

OTHERS = ("Closing pack: an export of the lines", "Closing pack: the month's totals")


def _a_run(world, run: str):
    from beeverforge.product.module import ProductModule

    module = ProductModule(world.project, via="api")
    requirement = module.context().corpus.by_number(AGREED)
    forget_board()
    work = breakdown._Work(world.project, module, requirement, actor=ADMIN, asked_for=False,
                           conversation=ROOM, requester=ADMIN, run=run)
    work.place.home.mkdir(parents=True, exist_ok=True)
    return work, world.session.desk(turn=f"t-{run}", person=ADMIN)


def _titles(world):
    forget_board()
    return sorted(t.title for t in world.session.board())


def test_a_run_that_began_before_the_first_filed_is_told_what_it_filed(world):
    first, desk_one = _a_run(world, "same-run")
    second, desk_two = _a_run(world, "same-run")        # …begun, and waiting for the session
    first._write(desk_one, [card(TITLES[0]), card(TITLES[1])])

    said, refused = None, None
    try:
        second._write(desk_two, [card(OTHERS[0]), card(OTHERS[1])])
    except Exception as no:  # noqa: BLE001 — a Refused is what the tool says
        said, refused = str(no), True
    assert refused and "somebody wrote" in said
    assert _titles(world) == sorted(TITLES)


def test_the_second_run_may_write_what_the_first_left_out_after_reading_it(world):
    first, desk_one = _a_run(world, "same-run")
    second, desk_two = _a_run(world, "same-run")
    first._write(desk_one, [card(TITLES[0])])
    try:
        second._write(desk_two, [card(OTHERS[0])])
    except Exception:  # noqa: BLE001 — told once, then it reads and calls again
        pass
    second._write(desk_two, [card(OTHERS[0])])
    assert _titles(world) == sorted([TITLES[0], OTHERS[0]])


def test_a_hand_over_run_again_is_told_what_the_first_run_filed(world):
    from beeverforge.product.module import ProductModule
    from beeverforge.roles import techlead_orders
    from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import ORDER

    def one():
        module = ProductModule(world.project, via="api")
        forget_board()
        work = techlead_orders._Order(world.project, module, {**ORDER, "id": "o9",
                                                              "actor": ADMIN}, run="same-run")
        work.place.home.mkdir(parents=True, exist_ok=True)
        return work, world.session.desk(turn="t", person=ADMIN)

    first, desk_one = one()
    second, desk_two = one()
    first._write(desk_one, [card(TITLES[0])])
    try:
        second._write(desk_two, [card(OTHERS[0])])
        raise AssertionError("the second run filed over the first")
    except techlead_orders.Refused as no:
        assert "another run" in str(no)
    forget_board()
    assert [t.title for t in world.session.board()] == [TITLES[0]]
