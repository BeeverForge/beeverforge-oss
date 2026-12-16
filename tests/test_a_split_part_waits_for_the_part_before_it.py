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


class _Forge:
    """The forge as the pickup asks it: `pr_for_head` (URL, "" for none, None unreadable) and
    `pr_status` ("merged" | "closed" | "open"). A branch with no entry has no pull request."""

    def __init__(self) -> None:
        self.prs: dict[str, tuple[str, str]] = {}      # branch -> (url, state)
        self.unreadable: set[str] = set()              # branches whose read raises
        self.asked: list[str] = []

    def pr_for_head(self, head, *, repo=""):
        self.asked.append(head)
        if head in self.unreadable:
            raise RuntimeError("forge down")
        return self.prs.get(head, ("", ""))[0]

    def pr_status(self, *, pr, repo=""):
        return next(state for url, state in self.prs.values() if url == pr)

    def pr(self, ref, state):
        self.prs[f"beeverforge/{ref.lstrip('#')}"] = (f"https://forge/pr/{ref.lstrip('#')}", state)


@pytest.fixture
def board(monkeypatch):
    tracker = InMemoryTracker()
    tracker.forge = _Forge()
    monkeypatch.setattr(acts, "_forge_for", lambda p: tracker.forge)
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


class _Engine:
    """The engine's list of running jobs: the refs given are running (parked, waiting)."""

    def __init__(self) -> None:
        self.running: list[str] = []

    async def list_workflows(self, query):
        for ref in self.running:
            yield SimpleNamespace(id=f"beeverforge-acme-{ref.lstrip('#')}")


class _Board:
    """The vendor's board, as `scan_todo` reads it: the pickup column of the in-memory tracker,
    in the spelling `spell` gives each card."""

    def __init__(self, tracker, spell) -> None:
        self.tracker, self.spell = tracker, spell

    def items_in_status(self, status):
        return [self.spell(n) for n in self.tracker.items_in_status(status)]


class _Thread:
    """A tracker whose `comments(ref, limit=)` reads the thread back, as a real one does."""

    def __init__(self, tracker) -> None:
        self._t = tracker

    def __getattr__(self, name):
        return getattr(self._t, name)

    @staticmethod
    def _bare(ref):
        return str(ref).rsplit("#", 1)[-1]

    def get_ticket(self, ref):
        return self._t.get_ticket(self._bare(ref))

    def comment(self, ref, body):
        self._t.comment(self._bare(ref), body)

    def comments(self, ref, limit=30):
        return [SimpleNamespace(body=b) for r, b in self._t.comments
                if self._bare(r) == self._bare(ref)][-limit:]


@pytest.fixture
def lanes(board, monkeypatch, tmp_path):
    """`scan_todo` itself, over `board`, on a floor of two free slots."""
    import beeverforge.adapters.board as board_pkg
    from beeverforge import box_prove

    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path))
    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path)
    monkeypatch.setattr("beeverforge.credentials.tracker_token_for", lambda p: "tok")
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **kw: None)
    engine = _Engine()
    spell = {"how": lambda n: n}
    tracker = _Thread(board)

    async def free():
        return 2

    monkeypatch.setattr(acts, "_floor_free", free)
    monkeypatch.setattr(acts, "engine_client", lambda: engine)
    monkeypatch.setattr(acts, "_tracker_for", lambda p: tracker)
    monkeypatch.setattr(board_pkg, "build_board",
                        lambda *a, **kw: _Board(board, lambda n: spell["how"](n)))
    project = acts.ProjectRegistry().get("acme")
    project.tracker.options.update({"board_owner": "acme", "board_number": "1"})

    def scan():
        from beeverforge.runtime.temporal.io import ScanInput

        return asyncio.run(acts.scan_todo(ScanInput(project="acme", board_owner="acme",
                                                    board_number="1", pickup_status="TO-DO")))

    scan.engine, scan.spell = engine, spell
    return scan


def _park(board, ref, engine):
    """`ref` picked and parked: its workflow runs, waiting for a person, in no pickup column."""
    board._tickets[ref.lstrip("#")]["column"] = "Blocked"
    engine.running.append(ref)


def test_with_two_free_lanes_part_b_waits_until_part_a_is_merged(board, lanes):
    a, b, c = _split(board, NO_FRONT)
    bare = lambda r: r.lstrip("#")  # noqa: E731
    # the queue takes (a) and leaves the others in TO-DO
    assert lanes() == [bare(a)]
    # (a) is picked and parked: a running workflow waiting for a person
    _park(board, a, lanes.engine)
    assert lanes() == []
    # (a)'s pull request is open
    board.forge.pr(a, "open")
    assert lanes() == []
    # (a)'s pull request is merged: its workflow ends and its issue closes as delivered
    lanes.engine.running.clear()
    board.forge.pr(a, "merged")
    board.coded(a)
    assert lanes() == [bare(b)]


def test_a_part_whose_predecessor_was_closed_without_delivery_is_not_picked(board):
    a, b, _c = _split(board, NO_FRONT)
    board._tickets[a.lstrip("#")]["column"] = "In review"
    board.close_ticket(a, "discarded", delivered=False)
    started, _ = _scan(board)
    assert started == []
    said = [body for ref, body in board.comments if ref.lstrip("#") == b.lstrip("#")]
    assert len(said) == 1 and a in said[0] and "closed without being delivered" in said[0], said


def _said_on(board, ref):
    return [body for r, body in board.comments if r.lstrip("#") == ref.lstrip("#")]


@pytest.mark.parametrize("closed_as", ["completed", "", "not_planned"])
def test_a_predecessor_closed_beside_a_pull_request_closed_unmerged_holds_the_next_part(
        board, monkeypatch, closed_as):
    a, b, _c = _split(board, NO_FRONT)
    board.coded(a)                     # the issue is closed as `closed_as`, whatever the PR says
    real = board.get_ticket
    monkeypatch.setattr(board, "get_ticket", lambda ref: _reason(real(ref), closed_as))
    board.forge.pr(a, "closed")
    started, _ = _scan(board)
    assert started == []
    said = _said_on(board, b)
    assert len(said) == 1 and a in said[0] and "closed without being delivered" in said[0], said


def _reason(ticket, reason):
    return ticket.model_copy(update={"state_reason": reason}) if ticket.state == "closed" else ticket


def test_a_predecessor_still_open_whose_pull_request_was_closed_says_why(board):
    a, b, _c = _split(board, NO_FRONT)
    board._tickets[a.lstrip("#")]["column"] = "Blocked"        # parked, no workflow, issue open
    board.forge.pr(a, "closed")
    started, _ = _scan(board)
    assert started == []
    said = _said_on(board, b)
    assert len(said) == 1 and a in said[0] and "closed without being delivered" in said[0], said


def test_a_predecessor_whose_pull_request_is_merged_starts_the_next_part(board):
    a, b, _c = _split(board, NO_FRONT)
    board.coded(a)
    board.forge.pr(a, "merged")
    assert _scan(board)[0] == [b.lstrip("#")]
    assert _said_on(board, b) == []


def test_a_pull_request_that_cannot_be_read_holds_the_part_and_says_nothing(board, caplog):
    a, b, _c = _split(board, NO_FRONT)
    board.coded(a)
    board.forge.unreadable.add(f"beeverforge/{a.lstrip('#')}")
    with caplog.at_level("INFO"):
        started, _ = _scan(board)
    assert started == []
    assert _said_on(board, b) == []
    board.forge.unreadable.clear()
    board.forge.pr(a, "merged")                                # read again the next tick
    assert _scan(board)[0] == [b.lstrip("#")]


def test_a_predecessor_closed_as_completed_with_no_pull_request_behaves_as_before(board):
    a, b, _c = _split(board, NO_FRONT)
    board.coded(a)
    assert _scan(board)[0] == [b.lstrip("#")]
    assert _said_on(board, b) == []


def test_the_sentence_is_said_once_across_scans_and_a_restart_of_the_process(board, lanes):
    a, b, _c = _split(board, NO_FRONT)
    board._tickets[a.lstrip("#")]["column"] = "In review"
    board.close_ticket(a, "discarded", delivered=False)
    board.forge.pr(a, "closed")
    assert lanes() == [] and lanes() == []
    assert len(_said_on(board, b)) == 1
    acts._WAITS_SAID.clear()                                   # a restart: the process forgets
    assert lanes() == []
    assert len(_said_on(board, b)) == 1, "said again after a restart: the thread was not read"


@pytest.mark.parametrize("spelling", ["bare", "qualified"])
def test_the_hold_finds_the_card_whatever_the_board_spells_(board, lanes, spelling):
    """The board answers `1` or `acme/app#1`, and a card's `depends_on` is spelled `#1`: the one
    key the scan uses everywhere finds the part's own card in both."""
    a, b, c = _split(board, NO_FRONT)
    lanes.spell["how"] = (lambda n: n) if spelling == "bare" else (lambda n: f"acme/app#{n}")
    board.coded(a)
    board.forge.pr(a, "closed")
    assert lanes() == []                                        # b and c wait on a
    assert len(_said_on(board, b)) == 1


def test_parts_made_by_the_previous_version_without_depends_on_behave_as_before(board):
    a = board.create("Plan 9 — old (a) [auto-split of #9]", "## Objective\na\n", column="TO-DO")
    b = board.create("Plan 9 — old (b) [auto-split of #9]", "## Objective\nb\n", column="TO-DO")
    assert _edges(board, b) == []
    started, todo = _scan(board)
    assert started == todo == [a.lstrip("#"), b.lstrip("#")]
