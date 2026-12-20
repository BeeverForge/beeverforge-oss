"""A card is not started while a card it `depends_on` is still open (#874).

On a floor of one slot ADR-0010's single line keeps this by construction. On a floor of several,
`scan_todo` admitted by board order and the box gate only, so a card could start beside the card
it waits on. Driven here through `scan_todo`, on real `Ticket`s read through a tracker double:

  * two slots, B waits on A, both in the column: only A starts;
  * A held by its repository's box gate: B is not admitted;
  * A in progress (its job runs): B is not admitted until A closes;
  * A closed: B is admitted;
  * a split's parts on a two-slot floor start one at a time;
  * a dependency off this board does not hold a card, and a cycle holds every card in it;
  * the check adds no forge read: it uses the column read and the floor's running jobs.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import beeverforge.runtime.temporal.activities as acts

WEB = "acme/web#9"


def _floor(monkeypatch, slots: int) -> None:
    async def free():
        return slots

    monkeypatch.setattr(acts, "_floor_free", free)


def _world(monkeypatch, tmp_path, *, cards, running=(), unproven=(), closed=(), titles=None,
           lane=5):
    """A product on one board whose pickup column holds `cards` — `(ref, depends_on)` — in that
    order, with no `pickup_priority`. `running` are refs whose job runs, `closed` refs whose issue
    is closed (a closed card is not in the column). The project's lane is wide (`lane`), so the
    floor and the dependencies are what decide: the lane's own cut is in
    `test_a_projects_lane_is_its_own_and_nothing_bypasses_it.py`."""
    import beeverforge.adapters.board as board_pkg
    from beeverforge import box_prove
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.contracts.ticket import Ticket

    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path))
    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path)
    project = Project(name="dsk", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="github", repo="acme/api",
                                          options={"board_owner": "acme", "board_number": "1"}),
                      forge=ProviderRef(kind="github", repo="acme/api"), lane=lane,
                      hold_overlap=False)  # these rows are about waits, not about areas (#1163)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    titles = titles or {}
    tickets = {ref: Ticket(id=ref, title=titles.get(ref, f"Card {ref}"), objective="x",
                           repo="acme/api",
                           state="closed" if ref in closed else "open", depends_on=list(waits))
               for ref, waits in cards}
    reads: list[str] = []

    class _Board:
        def items_in_status(self, status):
            return [ref for ref, _ in cards]

    class _Tracker:
        def get_ticket(self, ref):
            reads.append(ref)
            return tickets[ref]

    class _Engine:
        async def list_workflows(self, query):
            for ref in running:
                yield SimpleNamespace(id=f"beeverforge-dsk-{ref}")

    def _gate(project, *, sandbox, repo="", may_recheck=False):
        return f"the box for {repo} has never been proven" if repo in unproven else None

    monkeypatch.setattr(board_pkg, "build_board", lambda *a, **kw: _Board())
    monkeypatch.setattr(acts, "_tracker_for", lambda p: _Tracker())
    monkeypatch.setattr(acts, "engine_client", lambda: _Engine())
    monkeypatch.setattr(acts, "ProjectRegistry",
                        type("R", (), {"get": lambda self, n: project,
                                       "list": lambda self: [project]}))
    monkeypatch.setattr("beeverforge.credentials.tracker_token_for", lambda p: "tok")
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", _gate)
    return reads


def _scan() -> list[str]:
    from beeverforge.runtime.temporal.io import ScanInput

    return asyncio.run(acts.scan_todo(ScanInput(project="dsk", board_owner="acme",
                                                board_number="1", pickup_status="TO-DO")))


def test_two_slots_b_waits_on_a_both_in_the_column_only_a_starts(monkeypatch, tmp_path):
    _world(monkeypatch, tmp_path, cards=[("1", []), ("2", ["#1"])])
    _floor(monkeypatch, 2)

    assert _scan() == ["1"]


def test_a_card_held_by_the_box_gate_holds_the_card_that_waits_on_it(monkeypatch, tmp_path):
    plain = _world(monkeypatch, tmp_path, cards=[(WEB, []), ("2", []), ("3", []), ("4", [])],
                   unproven=("acme/web",))
    _floor(monkeypatch, 5)
    _scan()
    reads = _world(monkeypatch, tmp_path,
                   cards=[(WEB, []), ("2", [WEB]), ("3", ["2"]), ("4", [])],
                   unproven=("acme/web",))

    assert _scan() == ["4"]
    assert sorted(reads) == sorted(plain), "a card the column holds was asked about again"


def test_a_card_waits_while_its_prerequisite_runs_and_starts_when_it_closes(monkeypatch, tmp_path):
    _world(monkeypatch, tmp_path, cards=[("2", ["1"])], running=["1"])
    _floor(monkeypatch, 2)

    assert _scan() == []

    _world(monkeypatch, tmp_path, cards=[("2", ["1"]), ("1", [])], closed=("1",))

    assert _scan() == ["2"]


def test_a_dependency_delivered_holds_nothing_and_one_nobody_finds_does(monkeypatch, tmp_path):
    """A card that is not found used to hold nothing, and the card started without it: not found
    is not delivered (`runtime/predecessors.py`)."""
    cards = [("1", []), ("5", ["1"]), ("6", ["1", "other/repo#7"])]
    _world(monkeypatch, tmp_path, cards=cards, closed=("1",))
    _floor(monkeypatch, 2)

    assert _scan() == ["5"]


def test_a_splits_parts_on_two_slots_start_one_at_a_time(monkeypatch, tmp_path):
    cards = [("11", []), ("12", ["11"]), ("13", ["11", "12"])]
    titles = {ref: f"Part {ref} [auto-split of #9]" for ref, _ in cards}
    _world(monkeypatch, tmp_path, cards=cards, titles=titles)
    _floor(monkeypatch, 2)

    assert _scan() == ["11"]


def test_a_cycle_of_waits_holds_both_cards_until_a_person_corrects_it(monkeypatch, tmp_path):
    """They used to start together, each beside the card it waits for; what is said of them is in
    `test_no_circle_of_waits_is_filed_nor_started.py`."""
    _world(monkeypatch, tmp_path, cards=[("1", ["2"]), ("2", ["1"])])
    _floor(monkeypatch, 2)

    assert _scan() == []


def test_the_check_makes_no_forge_read_of_its_own(monkeypatch, tmp_path):
    """The same column read with and without `depends_on` reads the same cards the same number of
    times: what a card waits on comes from the read the open check already makes."""
    plain = _world(monkeypatch, tmp_path, cards=[("1", []), ("2", [])], running=["9"])
    _floor(monkeypatch, 2)
    _scan()
    waiting = _world(monkeypatch, tmp_path, cards=[("1", []), ("2", ["1", "7"])], running=["9"])
    _scan()

    assert sorted(waiting) == sorted(plain), f"the waits read more cards: {waiting} vs {plain}"


@pytest.mark.parametrize("slots", [1, 2])
def test_a_card_that_waits_on_nothing_is_never_held(monkeypatch, tmp_path, slots):
    _world(monkeypatch, tmp_path, cards=[("1", []), ("2", [])])
    _floor(monkeypatch, slots)

    assert _scan() == ["1", "2"][:slots]


@pytest.mark.parametrize("error", [OSError("engine unreachable"), RuntimeError("closed"),
                                    TimeoutError("slow"), ValueError("odd answer")])
def test_running_jobs_that_cannot_be_listed_fail_the_scan_closed(monkeypatch, tmp_path, error):
    """The running jobs are unknown, so a card waiting on a card outside the column must not be
    admitted: the error reaches the activity (which retries), whatever its type."""
    _world(monkeypatch, tmp_path, cards=[("1", []), ("2", ["1"]), ("3", ["9"])])
    _floor(monkeypatch, 3)

    class _Down:
        def list_workflows(self, query):
            return self

        def __aiter__(self):
            raise error

    monkeypatch.setattr(acts, "engine_client", lambda: _Down())

    with pytest.raises(type(error)):
        _scan()


def test_a_parked_prerequisite_holds_its_dependent(monkeypatch, tmp_path):
    """A parked job is a workflow still running; its card may even be dragged back to TO-DO or
    left in a column the scan does not read. Its dependent waits."""
    _world(monkeypatch, tmp_path, cards=[("2", ["1"]), ("3", [])], running=["1"])
    _floor(monkeypatch, 2)

    assert _scan() == ["3"]


@pytest.mark.parametrize("wait", ["acme/api#1", "#acme/api#1", "1"])
def test_a_dependency_is_the_same_card_however_qualified(monkeypatch, tmp_path, wait):
    """`acme/api#1` and `1` are one card on the default repository, in the column or running."""
    _world(monkeypatch, tmp_path, cards=[("1", []), ("2", [wait])])
    _floor(monkeypatch, 2)

    assert _scan() == ["1"]

    _world(monkeypatch, tmp_path, cards=[("2", [wait])], running=["1"])

    assert _scan() == []


def test_a_qualified_card_in_the_column_is_matched_by_its_bare_spelling(monkeypatch, tmp_path):
    _world(monkeypatch, tmp_path, cards=[("acme/api#1", []), ("2", ["1"])])
    _floor(monkeypatch, 2)

    assert _scan() == ["acme/api#1"]
