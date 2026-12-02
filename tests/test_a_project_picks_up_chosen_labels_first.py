"""A project can pick up cards with chosen labels first, in an order it configures.

A project took its TO-DO cards in board order only, so urgent work waited behind whatever a person
had ranked above it, and several deployments sharing one board each had to be re-ranked by hand.
`pickup_priority` is an ordered list of labels on the project: pickup orders the TO-DO column by
the first listed label a card carries, then by board order. It reserves no slot and pre-empts no
job: an urgent card takes the next slot that frees.

What is driven here:

  * the ordering rule itself (`runtime.pickup_order.ordered`): rank by the list, several matching
    labels take the highest, unlisted cards after every listed one, board order breaking every
    tie, labels matched case-insensitively after trimming;
  * the poller's own read, `activities.scan_todo`, on the local row with real cards: one free slot
    starts the `hotfix` card ranked last on the board, ahead of two unlabelled ones;
  * with the setting empty, one scan makes exactly the calls it made before the setting existed;
  * priority never jumps an ordering the platform already holds: a card that waits on another
    (`depends_on`) is not started before it, and a split's parts keep their order.
"""

from __future__ import annotations

import asyncio

import pytest

# ── the rule ─────────────────────────────────────────────────────────────────────────────────────


def _ordered(queue, priority, waits_on=None):
    from beeverforge.runtime.pickup_order import ordered

    return ordered(queue, priority, waits_on=waits_on or {})


def test_with_no_priority_the_board_order_stands():
    queue = [("1", ["urgent"]), ("2", []), ("3", ["bug"])]

    assert _ordered(queue, []) == ["1", "2", "3"]


def test_a_card_ranks_by_the_first_listed_label_it_carries_and_board_order_breaks_ties():
    queue = [("1", []), ("2", ["bug"]), ("3", ["urgent"]), ("4", ["bug"]), ("5", ["urgent"])]

    assert _ordered(queue, ["urgent", "bug"]) == ["3", "5", "2", "4", "1"]


def test_a_card_with_several_listed_labels_takes_the_highest():
    queue = [("1", ["bug"]), ("2", ["bug", "urgent"]), ("3", ["urgent"])]

    assert _ordered(queue, ["urgent", "bug"]) == ["2", "3", "1"]


def test_cards_with_no_listed_label_come_after_every_listed_one_in_board_order():
    queue = [("1", ["docs"]), ("2", []), ("3", ["bug"]), ("4", ["chore"])]

    assert _ordered(queue, ["urgent", "bug"]) == ["3", "1", "2", "4"]


@pytest.mark.parametrize("theirs", ["URGENT", "  Urgent ", "urgent\t"])
def test_labels_match_without_regard_to_case_or_surrounding_space(theirs):
    queue = [("1", []), ("2", [theirs])]

    assert _ordered(queue, [" Urgent"]) == ["2", "1"]


def test_a_card_is_never_put_before_a_card_it_waits_on_and_its_prerequisite_rises_with_it():
    """#4 is urgent and waits on #2: #2 rises with it, ahead of #1, and #4 follows #2."""
    queue = [("1", []), ("2", []), ("3", []), ("4", ["urgent"])]

    assert _ordered(queue, ["urgent"], {"4": ["2"]}) == ["2", "4", "1", "3"]


def test_a_card_above_the_card_it_waits_on_on_the_board_still_follows_it():
    """Board order alone would start #1 first; it waits on #2, so #2 goes first."""
    queue = [("1", ["urgent"]), ("2", []), ("3", [])]

    assert _ordered(queue, ["urgent"], {"1": ["2"]}) == ["2", "1", "3"]
    assert _ordered(queue, [], {"1": ["2"]}) == ["2", "1", "3"]


def test_a_cycle_of_waits_falls_back_to_board_order_and_ends():
    queue = [("1", []), ("2", ["urgent"]), ("3", [])]

    out = _ordered(queue, ["urgent"], {"1": ["2"], "2": ["1"]})

    assert sorted(out) == ["1", "2", "3"] and len(out) == 3


def test_a_wait_on_a_card_outside_the_column_is_not_an_ordering_here():
    queue = [("1", []), ("2", ["urgent"])]

    assert _ordered(queue, ["urgent"], {"2": ["99"]}) == ["2", "1"]


# ── the poller's own read, on the local row ─────────────────────────────────────────────────────

ROOM = "acme"


def _local(monkeypatch, tmp_path, *, priority=None, cards=()):
    """A local project whose TO-DO column holds `cards` — `(title, body, labels)` — in that board
    order. Returns the board's pickup column."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    # A WORKTREE BOX HAS NOTHING TO PROVE (ADR-0037 D5), so no proof gates this pickup
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    extra = {"pickup_priority": list(priority)} if priority is not None else {}
    registry = ProjectRegistry()
    registry.add(Project(name=ROOM, repo_path=str(tmp_path),
                         tracker=ProviderRef(kind="local", repo=ROOM, options={}), **extra))
    project = registry.get(ROOM)
    LocalBoardSetup().create(project=project, owner="", title=ROOM, token=None)
    tracker = build_tracker(project)
    board = build_board(project)
    queue = board.pickup_column()
    for title, body, labels in cards:
        ref = tracker.create_ticket(title=title, body=body)
        for label in labels:
            tracker.add_label(ref, label)
        assert board.set_column(issue=ref.lstrip("#"), issue_url="", name=queue) is True
    return queue


def _free(monkeypatch, slots: int) -> None:
    import beeverforge.runtime.temporal.activities as acts

    async def free():
        return slots

    monkeypatch.setattr(acts, "_floor_free", free)


def _scan(queue: str) -> list[str]:
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.runtime.temporal.io import ScanInput

    return asyncio.run(acts.scan_todo(ScanInput(project=ROOM, board_owner="", board_number="",
                                                pickup_status=queue)))


def test_one_free_slot_starts_the_hotfix_card_ranked_last_on_the_board(monkeypatch, tmp_path):
    queue = _local(monkeypatch, tmp_path, priority=["hotfix"], cards=[
        ("One", "x", []), ("Two", "x", []), ("Fix prod", "x", ["hotfix"])])
    _free(monkeypatch, 1)

    assert _scan(queue) == ["3"]


def test_with_every_slot_free_the_whole_queue_is_answered_in_priority_order(monkeypatch,
                                                                            tmp_path):
    queue = _local(monkeypatch, tmp_path, priority=["hotfix", "bug"], cards=[
        ("One", "x", []), ("Two", "x", ["Bug"]), ("Fix prod", "x", ["HotFix"])])
    _free(monkeypatch, 5)

    assert _scan(queue) == ["3", "2", "1"]


def test_a_hotfix_that_waits_on_an_unfinished_card_is_not_started_before_it(monkeypatch,
                                                                            tmp_path):
    queue = _local(monkeypatch, tmp_path, priority=["hotfix"], cards=[
        ("One", "x", []), ("Two", "x", []),
        ("Fix prod", '---\ndepends_on: ["#2"]\n---\n## Objective\nfix it', ["hotfix"])])
    _free(monkeypatch, 1)

    assert _scan(queue) == ["2"], "the hotfix jumped the card it waits on"


def test_a_split_keeps_its_parts_in_order_whatever_their_labels(monkeypatch, tmp_path):
    queue = _local(monkeypatch, tmp_path, priority=["hotfix"], cards=[
        ("Other", "x", []),
        ("Part one [auto-split of #9]", "x", []),
        ("Part two [auto-split of #9]", "x", ["hotfix"])])
    _free(monkeypatch, 1)

    assert _scan(queue) == ["2"], "a later part of a split ran before an earlier one"


def test_with_the_setting_empty_a_scan_makes_the_same_calls_it_always_made(monkeypatch,
                                                                           tmp_path):
    """The calls of one scan, counted at the board and the tracker: with no `pickup_priority` the
    queue is read as it always was (one column read, then each card's own reads), and nothing
    asks for labels."""
    import beeverforge.adapters.board as board_pkg
    import beeverforge.runtime.temporal.activities as acts

    queue = _local(monkeypatch, tmp_path, cards=[
        ("One", "x", ["hotfix"]), ("Two", "x", []), ("Three", "x", [])])
    _free(monkeypatch, 5)
    calls: list[str] = []

    class _Counted:
        def __init__(self, real, side):
            self._real, self._side = real, side

        def __getattr__(self, name):
            got = getattr(self._real, name)
            if not callable(got):
                return got

            def counted(*a, **kw):
                calls.append(f"{self._side}.{name}")
                return got(*a, **kw)
            return counted

    real_board, real_tracker = board_pkg.build_board, acts._tracker_for
    monkeypatch.setattr(board_pkg, "build_board",
                        lambda *a, **kw: _Counted(real_board(*a, **kw), "board"))
    monkeypatch.setattr(acts, "_tracker_for", lambda p: _Counted(real_tracker(p), "tracker"))

    assert _scan(queue) == ["1", "2", "3"]
    # THE BASELINE, measured on the tree before the setting existed: one column read, then each
    # card read once to know it is open and once to know which repository it belongs to
    assert calls == ["board.items_in_status"] + ["tracker.get_ticket"] * 6, calls
