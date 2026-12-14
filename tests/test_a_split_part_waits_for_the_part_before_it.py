"""A split part is not picked until the part before it is delivered (#1160).

Driven through the REAL `_do_split` and the REAL pickup filter `_not_while_a_prerequisite_is_open`
over the harness's in-memory board; only the tracker and the engine's running list are doubles.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import SplitInput
from beeverforge.testing.local_flow import InMemoryTracker, _NoJobsRunning
from beeverforge.util.bounded import BoundedDict

CHILDREN = [
    {"title": f"part {n}", "objective": f"objective {n}", "criteria": [f"criterion {n}"]}
    for n in "abc"
]
WITH_FRONT = "---\nbase_branch: release/2\ndepends_on: ['#7']\n---\n## Objective\nbig\n"
NO_FRONT = "## Objective\nbig\n"


@pytest.fixture
def board(monkeypatch):
    tracker = InMemoryTracker()
    project = Project(name="acme", repo_path="/work/acme", language="en",
                      tracker=ProviderRef(kind="github", repo="acme/app"))
    monkeypatch.setattr(acts, "_tracker_for", lambda p: tracker)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(acts.ProjectRegistry, "list", lambda self: [project])
    import beeverforge.loader
    monkeypatch.setattr(beeverforge.loader, "load_manifest",
                        lambda p: SimpleNamespace(split_to_todo=True))
    monkeypatch.setattr(acts, "_WAITS_SAID", BoundedDict(1000))
    monkeypatch.setattr(acts, "_NOT_A_SPLIT", BoundedDict(1000), raising=False)
    return tracker


def _edges(tracker, ref):
    """What the card's own fence says it waits for, read back with `parse_ticket_body`."""
    t = tracker.get_ticket(ref)
    return list(parse_ticket_body(id=ref, title=t.title, body=t.raw, repo="acme/app").depends_on)


def _split(tracker, body):
    parent = tracker.create("Plan 1123 — big", body, column="TO-DO")
    acts._do_split(SplitInput(project="acme", issue=parent.lstrip("#"), reasons="too big",
                              children=CHILDREN))
    return tracker.children_of(parent)


def _scan(tracker):
    todo = tracker.items_in_status("TO-DO")
    read = {ref: tracker.get_ticket(ref) for ref in todo}
    return asyncio.run(acts._not_while_a_prerequisite_is_open(
        "acme", todo, todo, read, tracker=tracker, engine=_NoJobsRunning())), todo


@pytest.mark.parametrize("body", [NO_FRONT, WITH_FRONT])
def test_every_part_after_the_first_names_the_parts_before_it(board, body):
    a, b, c = _split(board, body)
    kept = ["#7"] if body is WITH_FRONT else []
    edges = [_edges(board, r) for r in (a, b, c)]
    assert edges == [kept, [*kept, a], [*kept, a, b]]
    if body is WITH_FRONT:
        assert board.get_ticket(a).raw.count("base_branch: release/2") == 1


def test_with_two_free_lanes_part_b_waits_until_part_a_is_merged(board):
    a, b, c = _split(board, NO_FRONT)
    board.set_state(a, acts.JobState.TODO)  # part (a) in the queue
    # a is in TO-DO: the queue takes it and leaves the others
    assert _scan(board)[0] == [a.lstrip("#")]
    # a is picked and PARKED (open, in no pickup column): b and c are still not picked
    board._tickets[a.lstrip("#")]["column"] = "Blocked"
    assert _scan(board)[0] == []
    # a's PR is OPEN (in review): same
    board._tickets[a.lstrip("#")]["column"] = "In review"
    assert _scan(board)[0] == []
    # a's PR is MERGED: b is picked, c still waits on a and b
    board.coded(a)
    assert _scan(board)[0] == [b.lstrip("#")]


def test_a_part_whose_predecessor_was_closed_without_delivery_is_not_picked(board):
    a, b, _c = _split(board, NO_FRONT)
    board._tickets[a.lstrip("#")]["column"] = "In review"
    board.close_ticket(a, "discarded", delivered=False)
    started, _ = _scan(board)
    assert started == []
    said = [body for ref, body in board.comments if ref.lstrip("#") == b.lstrip("#")]
    assert len(said) == 1 and a in said[0] and "closed without being delivered" in said[0], said


def test_parts_made_by_the_previous_version_without_depends_on_behave_as_before(board):
    a = board.create("Plan 9 — old (a) [auto-split of #9]", "## Objective\na\n", column="TO-DO")
    b = board.create("Plan 9 — old (b) [auto-split of #9]", "## Objective\nb\n", column="TO-DO")
    assert _edges(board, b) == []
    started, todo = _scan(board)
    assert started == todo == [a.lstrip("#"), b.lstrip("#")]
