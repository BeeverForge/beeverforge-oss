"""One queue order, said the same everywhere (T6).

SEEN ON A DEPLOYMENT: the product owner role said "Queued, in this order: #145, #146, #67, #89,
#129. The factory starts with the first." The board showed #145 at the top labelled "No. 5 in the
queue" and #129 at the bottom labelled "Next to start". The factory started #145. After an ask to
put a card before another, the read gave positions the pickup did not follow either.

WHICH SIDE WAS INVERTED, PROVED HERE: the board read. The queue confirmed in that order is ranked
in that order on the board, and the pickup (`activities.scan_todo`) starts its first card. The read
the board, the Tech Lead and the asks used (`sight.todo_cards`) took its refs from the TRACKER's
listing — the most recently updated card first — so the last card queued was read as first, and an
ask to move a card "before" another wrote that inverted order back onto the board.

THE RULE: ONE function gives the order cards will start in — the pickup's own
(`pickup_order.start_order`, read by `sight.queue`) — and everything says it: the board read's
`position` (1 starts next) and the order it lists the column in, the Tech Lead's queue, the
product owner role's board, and the reorder asks ("before" and "after" mean that order). A card
that waits for another has no number and says what it waits for (`held_by`).

Driven on the local row: a real board, a real tracker, the role's real pen confirming the queue,
and the pickup's own activity.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge.product import staging
from tests.test_the_queue_runs_in_the_order_a_person_approved import QUEUE, ROOM, _local, _pen, _yes

pytestmark = pytest.mark.usefixtures("an_idle_engine_for_pickup")

#: The order a person confirmed: neither by number nor by when each card was last touched.
CONFIRMED = ["5", "1", "3", "2", "4"]


@pytest.fixture(autouse=True)
def _clean():
    staging._PENDING.clear()
    yield
    staging._PENDING.clear()


@pytest.fixture
def local(monkeypatch, tmp_path):
    """The local row with #1–#4 filed (#4 already queued) and #5 filed too, then the queue
    confirmed as `CONFIRMED`. The pickup may start any card: a worktree box proves nothing."""
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.product.board import forget_board

    project, board = _local(monkeypatch, tmp_path)
    tracker = build_tracker(project)
    assert tracker.create_ticket(title="Cinco", body="x") == "#5"
    assert board.set_column(issue="4", issue_url="", name="Backlog") is True
    forget_board(ROOM)
    _yes(project, _pen(project, tmp_path), CONFIRMED)
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_JOBS", "9")
    # A LANE WIDER THAN THE QUEUE: these rows are about the order, and the lane cuts its tail
    monkeypatch.setattr("beeverforge.runtime.lanes.lane_of", lambda _project: 9)
    return SimpleNamespace(project=project, board=board, tracker=tracker)


def _picked() -> list[str]:
    """What the pickup starts, in the order it starts them — the workflow takes `issues[:slots]`."""
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.runtime.temporal.io import ScanInput

    return asyncio.run(acts.scan_todo(ScanInput(project=ROOM, board_owner="", board_number="",
                                                pickup_status=QUEUE)))


def _board(project) -> dict:
    from beeverforge.product import board_view
    from beeverforge.product.board import forget_board

    forget_board(ROOM)
    return board_view.product_board(project, jobs=[], language="en")


def _queue_read(project) -> list[tuple[str, int | None]]:
    todo = _board(project)["columns"]["todo"]
    return [(c["ref"], c["position"]) for c in todo]


# ── the board read says what the pickup does ────────────────────────────────────────────────────

def test_the_card_the_board_numbers_1_is_the_card_the_pickup_starts(local):
    picked = _picked()
    assert picked == CONFIRMED, picked
    read = _queue_read(local.project)
    assert read == [(ref, n) for n, ref in enumerate(CONFIRMED, start=1)], read
    assert read[0] == (picked[0], 1), "the board numbers 1 a card the pickup does not start next"


def test_the_order_is_not_the_order_the_cards_were_last_touched(local):
    """The inversion itself: the card queued LAST is the most recently updated one, and the read
    listed it first. Touching a card does not move it in the queue, and does not move it on the
    board read either."""
    from beeverforge.product.board import forget_board

    local.tracker.comment(CONFIRMED[-1], "a note, which updates the card")
    forget_board(ROOM)
    assert _picked() == CONFIRMED
    assert [r for r, _ in _queue_read(local.project)] == CONFIRMED


def test_the_tech_leads_queue_is_the_same_order_with_the_same_numbers(local):
    from beeverforge.techlead import sight

    found = sight.queue(local.project)
    assert [str(c.id).lstrip("#") for c in found.cards] == CONFIRMED
    assert {r: found.place(r).position for r in CONFIRMED} == {
        r: n for n, r in enumerate(CONFIRMED, start=1)}
    text = sight.render_queue(found.cards, {}, places=found.places)
    lines = [line for line in text.splitlines() if line.startswith("- #")]
    assert [line.split()[1] for line in lines] == [f"#{r}" for r in CONFIRMED], text
    assert "No. 1;" in lines[0] and "No. 5;" in lines[-1], text


def test_the_product_owner_roles_board_says_the_same_order(local):
    from beeverforge.product.model import _queue_lines, _queue_of

    model = SimpleNamespace(gaps=[])
    queue = _queue_of(local.project, model)
    assert model.gaps == []
    assert [(c["ref"], c["position"]) for c in queue] == [
        (r, n) for n, r in enumerate(CONFIRMED, start=1)]
    lines = _queue_lines({"queue": queue})
    assert f"- No. 1: #{CONFIRMED[0]} — Cinco" in lines, lines


# ── a card that waits says so instead of a number ───────────────────────────────────────────────

def test_a_card_that_waits_has_no_number_and_says_what_it_waits_for(local):
    """#1 is decided to wait for #2, which is behind it in the queue: the pickup does not start #1
    before #2, so #1 has no number — and the numbers are the cards that will start, in order."""
    from beeverforge.product.board import forget_board

    local.tracker.update_body("1", "---\ndepends_on: ['#2']\n---\nx")
    forget_board(ROOM)
    picked = _picked()
    assert "1" not in picked, picked
    todo = _board(local.project)["columns"]["todo"]
    by_ref = {c["ref"]: c for c in todo}
    assert by_ref["1"]["position"] is None and by_ref["1"]["held_by"] == ["#2"], by_ref["1"]
    numbered = [c["ref"] for c in sorted((c for c in todo if c["position"]),
                                         key=lambda c: c["position"])]
    assert numbered == picked, (numbered, picked)
    assert [c["position"] for c in todo if c["position"]] == [1, 2, 3, 4]


def test_a_card_waiting_for_a_card_open_elsewhere_has_no_number(local):
    """A card that waits for a card still in the backlog is held by the pickup, and the read says
    so — a card closed holds nothing."""
    from beeverforge.product.board import forget_board

    six = local.tracker.create_ticket(title="Seis", body="x").lstrip("#")
    local.tracker.update_body("3", f"---\ndepends_on: ['#{six}']\n---\nx")
    forget_board(ROOM)
    assert "3" not in _picked()
    by_ref = {c["ref"]: c for c in _board(local.project)["columns"]["todo"]}
    assert by_ref["3"]["position"] is None and by_ref["3"]["held_by"] == [f"#{six}"]
    local.tracker.close_ticket(six, "delivered")
    forget_board(ROOM)
    assert "3" in _picked()
    by_ref = {c["ref"]: c for c in _board(local.project)["columns"]["todo"]}
    assert by_ref["3"]["position"] == 3 and by_ref["3"]["held_by"] == []


# ── "before" and "after" mean the order the cards will start in ────────────────────────────────

def _ask_reorder(local, card: str, **side) -> dict:
    from beeverforge.actions.catalog import _LiveWorld
    from beeverforge.adapters.board import build_board
    from beeverforge.product import techlead_asks

    world = _LiveWorld(local.project, local.tracker, build_board(local.project),
                       SimpleNamespace(id="ana-requester-77"))
    return asyncio.run(techlead_asks.ask_reorder(world, card, by="ana-requester-77", **side))


def test_before_puts_the_card_right_before_the_other_in_the_order_the_pickup_starts(local):
    answer = _ask_reorder(local, "4", before="1")
    assert answer["ok"] and answer["outcome"] == "moved", answer
    expected = ["5", "4", "1", "3", "2"]
    assert _picked() == expected
    assert [r for r, _ in _queue_read(local.project)] == expected
    assert answer["position"] == 2, answer
    assert "número 2" in answer["said"], answer["said"]


def test_after_puts_the_card_right_after_the_other_in_the_order_the_pickup_starts(local):
    answer = _ask_reorder(local, "5", after="2")
    assert answer["ok"], answer
    expected = ["1", "3", "2", "5", "4"]
    assert _picked() == expected
    assert [(r, n) for r, n in _queue_read(local.project)] == [
        (r, n) for n, r in enumerate(expected, start=1)]
    assert answer["position"] == 4


def test_an_ask_to_queue_says_the_number_the_board_shows(local):
    """The card is queued at the bottom of the column: its number is the last."""
    from beeverforge.product import techlead_asks

    class _Ready:
        """The live world, with the start check answered ready: this row is about the number."""

        def __init__(self, world):
            self._w = world

        def __getattr__(self, name):
            return getattr(self._w, name)

        def verdict(self, _card):
            return None

        def unchanged(self, _card):
            return ""

        async def move_to_todo(self, ref):
            self._w._queue = None
            moved = local.board.set_column(issue=ref, issue_url="", name=QUEUE)
            from beeverforge.product.board import forget_board

            forget_board(ROOM)
            return moved, ""

    from beeverforge.actions.catalog import _LiveWorld
    from beeverforge.adapters.board import build_board

    six = local.tracker.create_ticket(title="Seis", body="x").lstrip("#")
    world = _Ready(_LiveWorld(local.project, local.tracker, build_board(local.project),
                              SimpleNamespace(id="ana-requester-77")))
    answer = asyncio.run(techlead_asks.ask_queue(world, six, by="ana-requester-77"))
    assert answer["outcome"] == "queued", answer
    read = dict(_queue_read(local.project))
    assert answer["position"] == read[six] == 6, (answer, read)
    assert _picked()[-1] == six


# ── the order itself, pure ─────────────────────────────────────────────────────────────────────

def _card(ref, depends_on=(), title="A card"):
    return SimpleNamespace(id=f"#{ref}", title=title, depends_on=list(depends_on))


def test_places_number_the_cards_that_will_start_and_name_what_the_others_wait_for():
    from beeverforge.runtime.pickup_order import places

    read = {"1": _card(1), "2": _card(2, ["#1"]), "3": _card(3, ["#9"]), "4": _card(4, ["#8"])}
    found = places(["1", "2", "3", "4"], read, open_elsewhere=["9"])
    assert [(p.position, p.held_by) for p in found.values()] == [
        (1, ()), (None, ("#1",)), (None, ("#9",)), (2, ())]


def test_two_cards_that_wait_on_each_other_have_no_number_as_the_pickup_starts_neither():
    from beeverforge.runtime.pickup_order import places

    read = {"1": _card(1, ["#2"]), "2": _card(2, ["#1"])}
    assert [p.position for p in places(["1", "2"], read).values()] == [None, None]


def test_the_start_order_puts_a_card_after_the_card_of_the_column_it_waits_for():
    from beeverforge.runtime.pickup_order import start_order

    read = {"1": _card(1, ["#3"]), "2": _card(2), "3": _card(3)}
    assert start_order([("1", []), ("2", []), ("3", [])], [], read) == ["2", "3", "1"]


def test_the_start_order_follows_the_projects_pickup_priority():
    from beeverforge.runtime.pickup_order import start_order

    read = {r: _card(r) for r in ("1", "2", "3")}
    column = [("1", []), ("2", ["urgent"]), ("3", [])]
    assert start_order(column, ["urgent"], read) == ["2", "1", "3"]


# ── the role's sentence, and a project that names labels to take first ────────────────────────

def test_with_a_pickup_priority_the_board_and_the_pickup_put_the_labelled_card_first(local):
    """The pickup takes a card labelled with the project's first priority before the board order;
    the board read and the Tech Lead's queue say that order, not the column's."""
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    assert ProjectRegistry().set_pickup_priority(ROOM, ["urgent"])
    local.tracker.add_label("2", "urgent")
    forget_board(ROOM)
    project = ProjectRegistry().get(ROOM)
    picked = _picked()
    assert picked[0] == "2", picked
    assert [r for r, _ in _queue_read(project)] == picked


def test_the_roles_queued_sentence_names_the_cards_in_the_order_they_will_start(monkeypatch,
                                                                                 tmp_path):
    """The queue after the yes is read back from the one order: with a label the project takes
    first, the labelled card is named first, as the pickup starts it — and the board's own order is
    said apart."""
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_JOBS", "9")
    monkeypatch.setattr("beeverforge.runtime.lanes.lane_of", lambda _project: 9)
    project, _board = _local(monkeypatch, tmp_path, lang="en")
    assert ProjectRegistry().set_pickup_priority(ROOM, ["urgent"])
    from beeverforge.adapters.tracker.registry import build_tracker

    build_tracker(project).add_label("1", "urgent")
    project = ProjectRegistry().get(ROOM)
    said = _yes(project, _pen(project, tmp_path), ["3", "1"], lang="en")
    assert said.startswith("Nina: Queued, after the ones already there, in this order: #3, #1.\n"
                           "The queue now, in the order the cards start: #1, "), said
    assert "On the board the queue stands in this order:" in said, said
    assert _picked() == ["1", "4", "3"], "#4 was authorised before this yes"


# ── each reader says it, through its own door ───────────────────────────────────────────────────

def test_the_tech_leads_queue_numbers_the_cards_that_start_not_its_lines(local):
    from beeverforge.product.board import forget_board
    from beeverforge.techlead import sight

    local.tracker.update_body("1", "---\ndepends_on: ['#2']\n---\nx")
    forget_board(ROOM)
    found = sight.queue(local.project)
    text = sight.render_queue(found.cards, {}, places=found.places)
    lines = {line.split()[1]: line for line in text.splitlines() if line.startswith("- #")}
    assert "waits for #2 (no number until then)" in lines["#1"], text
    assert "No. 4;" in lines["#4"], text


def test_the_product_owner_roles_board_file_carries_the_queue_in_start_order(local):
    from beeverforge.product.model import _board_of, _render_board

    model = SimpleNamespace(gaps=[], key=ROOM, members=[ROOM], history={}, now={})
    board = _board_of(local.project, model)
    model.history[ROOM] = {"board": {**board, "cards": []}}
    text = _render_board(model, SimpleNamespace(requester=lambda who: who))
    at = text.index("### The queue, in the order the cards will start")
    numbered = [line for line in text[at:].splitlines() if line.startswith("- No. ")]
    assert [line.split()[3] for line in numbered] == [f"#{r}" for r in CONFIRMED]


def test_a_reorder_answers_where_the_card_stands_read_back_not_where_it_was_written(local):
    """With a label the project takes first, the card labelled starts before any card placed
    above it: "#3 after #2" puts #3 below #2 in the column, and #3 still starts first — the answer
    says number 1, as the pickup starts it, never the line it was written at."""
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    assert ProjectRegistry().set_pickup_priority(ROOM, ["urgent"])
    local.tracker.add_label("3", "urgent")
    forget_board(ROOM)
    local.project = ProjectRegistry().get(ROOM)
    answer = _ask_reorder(local, "3", after="2")
    assert answer["ok"], answer
    picked = _picked()
    assert picked[0] == "3", picked
    assert answer["position"] == 1 == picked.index("3") + 1, answer


def test_an_ask_is_not_already_there_by_a_list_the_pickup_does_not_follow(local):
    """Live: the tracker's listing put #4 right before #2 while the pickup's order had #4 last;
    "#4 before #2" was answered "already there" and nothing moved. It is judged on the pickup's
    order now, and it moves."""
    answer = _ask_reorder(local, "4", before="2")
    assert answer["ok"] and answer["outcome"] == "moved", answer
    assert _picked() == ["5", "1", "3", "4", "2"]


def test_an_ask_about_one_card_leaves_the_others_in_their_order(local):
    """Live: an ask about one card wrote its whole computed list onto the board, moving a card it
    was not about to the front and swapping two others. Only the asked card moves."""
    answer = _ask_reorder(local, "2", before="1")
    assert answer["ok"], answer
    picked = _picked()
    assert picked == ["5", "2", "1", "3", "4"], picked
    assert [r for r in picked if r != "2"] == [r for r in CONFIRMED if r != "2"]


def test_a_closed_card_left_in_the_column_is_not_queued(monkeypatch):
    """The pickup skips a closed card that sits in its column (`_open_refs`); the queue does too."""
    from beeverforge.contracts import AcceptanceCriterion, Ticket
    from beeverforge.product import board as product_board
    from beeverforge.techlead import sight

    def ticket(ref, state):
        return Ticket(id=f"#{ref}", title="t", repo="acme/app", objective="x", state=state,
                      acceptance_criteria=[AcceptanceCriterion(text="ok")])

    monkeypatch.setattr(product_board, "read_board", lambda *a, **k: ([], ""))
    monkeypatch.setattr(sight, "_pickup_column", lambda *a, **k: ([("1", []), ("2", [])], ""))
    tracker = SimpleNamespace(get_ticket=lambda ref: ticket(ref, "closed" if ref == "2" else
                                                            "open"))
    found = sight.queue(SimpleNamespace(name="acme", tracker=None), tracker=tracker)
    assert [str(c.id) for c in found.cards] == ["#1"], found


def test_an_ask_about_one_card_does_not_rewrite_the_column_of_the_others(local):
    """With a label the project takes first, the column and the start order differ; an ask about
    #4 writes #4's place and nothing else — the others keep their places in the column."""
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    assert ProjectRegistry().set_pickup_priority(ROOM, ["urgent"])
    local.tracker.add_label("3", "urgent")
    forget_board(ROOM)
    local.project = ProjectRegistry().get(ROOM)
    before = [r for r in local.board.items_in_status(QUEUE) if r != "4"]
    answer = _ask_reorder(local, "4", before="5")
    assert answer["ok"], answer
    after = local.board.items_in_status(QUEUE)
    assert [r for r in after if r != "4"] == before, after
    assert after.index("4") == after.index("5") - 1
    assert _picked()[:3] == ["3", "4", "5"]


def test_which_cards_are_queued_is_never_read_as_their_order(local):
    """`readiness().todo` says which cards are queued — sorted by ref, so nothing reads it as the
    order — and the role's queue proposal takes the order from the one function."""
    from beeverforge.product.board import read_board
    from beeverforge.product.module import ProductModule
    from beeverforge.product.queue import readiness

    tickets, error = read_board(local.project, limit=0)
    assert error == ""
    assert readiness(tickets).todo == sorted(CONFIRMED, key=int)
    module = ProductModule(local.project)
    assert module._in_the_order_they_start(sorted(CONFIRMED, key=int)) == CONFIRMED


# ── a value that is not a card reference is never shown as a card ─────────────────────────────

#: AS SEEN LIVE: a card's `depends_on` held a sentence, and the board read showed it as
#: `"#Sibling card for REQ-0001: …"`, as if it were a card. The pickup ignores it: it holds only on
#: cards it can find.
NOT_A_CARD = "Sibling card for REQ-0001: read the … log export and add …"


def test_a_sentence_in_depends_on_is_not_a_card_and_is_said_by_name(caplog):
    from beeverforge.runtime import waits

    card = SimpleNamespace(id="#2", repo="acme/web",
                           depends_on=["#12", "acme/web#3", "#acme/web#5", "CONT-4", "7",
                                       NOT_A_CARD])
    with caplog.at_level("WARNING"):
        assert waits.waits_of(card) == ["#12", "acme/web#3", "#acme/web#5", "CONT-4", "7"]
    said = [r.getMessage() for r in caplog.records if waits.NOT_A_CARD in r.getMessage()]
    assert len(said) == 1 and "#2" in said[0] and "Sibling card for REQ-0001" in said[0], said
    assert NOT_A_CARD not in said[0], "the value is cut short"
    caplog.clear()
    with caplog.at_level("WARNING"):
        waits.waits_of(card)
    assert not [r for r in caplog.records if waits.NOT_A_CARD in r.getMessage()], \
        "said once, not on every read"


def test_places_never_hold_a_card_on_what_is_not_a_card():
    from beeverforge.runtime.pickup_order import places

    read = {"1": _card("1", depends_on=[NOT_A_CARD]), "2": _card("2")}
    placed = places(["1", "2"], read, open_elsewhere=[NOT_A_CARD])
    assert (placed["1"].position, placed["1"].held_by) == (1, ()), placed["1"]


def test_the_board_read_agrees_with_the_pickup_on_a_wait_that_is_not_a_card(local):
    """The live shape: #2's `depends_on` holds a sentence. The pickup starts #2 in its place, and
    the read shows no wait for it — not in `waits_for`, not in `held_by` — and numbers it."""
    from beeverforge.product.board import forget_board

    local.tracker.update_body("2", f"---\ndepends_on: ['{NOT_A_CARD}']\n---\nx")
    forget_board(ROOM)
    picked = _picked()
    assert "2" in picked, picked
    by_ref = {c["ref"]: c for c in _board(local.project)["columns"]["todo"]}
    two = by_ref["2"]
    assert two["waits_for"] == [] and two["held_by"] == [] and two["position"], two
    numbered = [c["ref"] for c in sorted((c for c in by_ref.values() if c["position"]),
                                         key=lambda c: c["position"])]
    assert numbered == picked, (numbered, picked)


# ── a number means "starts in that place": a card held back for a label has none ────────────────
#
# A project can require a label before a card is picked up (`pickup_requires_any`): the pickup
# leaves a card that carries none of them in its column. Such a card does not start, so it has no
# number either, and every reader says why, in the pickup's own words — driven here against the
# scan activity itself with the requirement, with a `pickup_priority`, and with both.

_HOLDS = {
    "requires": {"requires": ["origin"], "priority": None,
                 "labels": {"5": ["origin"], "3": ["origin"], "2": ["origin"]}},
    "priority": {"requires": None, "priority": ["urgent"], "labels": {"3": ["urgent"]}},
    "both": {"requires": ["origin"], "priority": ["urgent"],
             "labels": {"5": ["origin"], "3": ["origin"], "2": ["origin", "urgent"]}},
}


def _labelled(local, how: str) -> dict:
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    case = _HOLDS[how]
    if case["requires"]:
        assert ProjectRegistry().set_pickup_requires_any(ROOM, case["requires"])
    if case["priority"]:
        assert ProjectRegistry().set_pickup_priority(ROOM, case["priority"])
    for ref, names in case["labels"].items():
        for name in names:
            local.tracker.add_label(ref, name)
    forget_board(ROOM)
    local.project = ProjectRegistry().get(ROOM)
    return case


def _in_number_order(cards: list[dict]) -> list[str]:
    return [c["ref"] for c in sorted((c for c in cards if c["position"]),
                                     key=lambda c: c["position"])]


@pytest.mark.parametrize("how", sorted(_HOLDS))
def test_every_number_is_the_place_the_pickup_starts_the_card_in(local, how):
    from beeverforge.product.model import _queue_lines, _queue_of
    from beeverforge.runtime.pickup_order import said_needs_label
    from beeverforge.techlead import sight

    case = _labelled(local, how)
    picked = _picked()
    todo = _board(local.project)["columns"]["todo"]
    assert _in_number_order(todo) == picked, (todo, picked)
    held = [c for c in todo if c["position"] is None]
    if case["requires"]:
        assert sorted(c["ref"] for c in held) == ["1", "4"], held
        for card in held:
            assert card["held_by"] == [] and card["needs_label"] == ["origin"], card
            assert card["held_back"] == said_needs_label(["origin"]), card
    else:
        assert held == [], held

    # the Tech Lead's queue: the same numbers on the same cards, and why the others have none
    found = sight.queue(local.project)
    text = sight.render_queue(found.cards, {}, places=found.places)
    lines = {line.split()[1]: line for line in text.splitlines() if line.startswith("- #")}
    for number, ref in enumerate(picked, start=1):
        assert f": No. {number};" in lines[f"#{ref}"], text
    for card in held:
        assert f"no number: it {said_needs_label(['origin'])}" in lines[f"#{card['ref']}"], text

    # the product owner role's board: the same numbers, and the same why
    queue = _queue_of(local.project, SimpleNamespace(gaps=[]))
    assert _in_number_order(queue) == picked, queue
    said = _queue_lines({"queue": queue})
    for card in held:
        line = next(x for x in said if x.startswith(f"- #{card['ref']} "))
        assert line.endswith(f"no number — it {said_needs_label(['origin'])}"), said


def test_the_pickup_says_a_card_it_holds_back_in_the_words_every_reader_says(local, caplog):
    import logging

    from beeverforge.runtime.pickup_order import said_needs_label
    from beeverforge.runtime.temporal import activities as acts

    _labelled(local, "requires")
    acts._held_for_labels_said.clear()  # said once per process: this row reads it afresh
    with caplog.at_level(logging.INFO):
        _picked()
    held = [r.getMessage() for r in caplog.records if "BEEVERFORGE_PICKUP_HELD" in r.getMessage()]
    assert held and all(said_needs_label(["origin"]) in m for m in held), held


def test_a_card_that_waits_for_a_card_held_back_for_a_label_waits_with_it(local):
    """It stays in the column, as the pickup keeps it there: a card that waits for it is held by
    it, and says so instead of a number."""
    from beeverforge.product.board import forget_board

    _labelled(local, "requires")
    local.tracker.update_body("3", "---\ndepends_on: ['#1']\n---\nx")
    forget_board(ROOM)
    picked = _picked()
    assert "3" not in picked, picked
    by_ref = {c["ref"]: c for c in _board(local.project)["columns"]["todo"]}
    assert by_ref["3"]["position"] is None and by_ref["3"]["held_by"] == ["#1"], by_ref["3"]
    assert by_ref["1"]["needs_label"] == ["origin"], by_ref["1"]
    assert _in_number_order(list(by_ref.values())) == picked


def test_an_ask_about_a_card_held_back_for_a_label_says_why_and_gives_no_number(local):
    from beeverforge.actions.catalog import _LiveWorld
    from beeverforge.adapters.board import build_board
    from beeverforge.product import techlead_asks

    _labelled(local, "requires")
    world = _LiveWorld(local.project, local.tracker, build_board(local.project),
                       SimpleNamespace(id="ana-requester-77"))
    answer = asyncio.run(techlead_asks.ask_queue(world, "1", by="ana-requester-77"))
    assert answer["outcome"] == "already" and answer["position"] is None, answer
    assert answer["said"] == techlead_asks._say("board.already-needs-label", world.language,
                                                card="#1", labels="origin"), answer


def test_the_cards_the_pickup_starts_are_said_first_after_a_confirmed_queue(local):
    """"The factory starts with the first" names a card the pickup starts: of a queue confirmed as
    #1, #3, #1 carries none of the required labels and is said after #3."""
    from beeverforge.product.confirm import _read_back
    from beeverforge.product.module import ProductModule

    _labelled(local, "requires")
    assert _read_back(local.project, ["1", "3"]) == (["3", "1"], True)
    assert ProductModule(local.project)._in_the_order_they_start(["1", "3"]) == ["3", "1"]
