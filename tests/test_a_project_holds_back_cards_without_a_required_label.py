"""A project can hold back TO-DO cards that carry none of a set of required labels.

`pickup_priority` orders the column but admits every card in it, so a team that wants a card
classified before work starts had no way to keep an unclassified card out of pickup.
`pickup_requires_any` is a list of labels on the project, empty by default: with one, a scan admits
only the cards that carry at least one of them. A card that carries none stays in TO-DO, untouched,
for a person to triage.

What is driven here:

  * the rule (`runtime.pickup_order.carries_any`): one listed label is enough, matched without
    regard to case or surrounding space, and an empty list admits every card;
  * the poller's own read, `activities.scan_todo`, on the local row with real cards: the hold is
    applied before the free-slot cut and before `pickup_priority`'s ordering;
  * a held card is not moved, commented on or labelled, and the scan only READS the board;
  * with the setting empty a scan makes the calls it always made; with it set the labels ride in
    the one column read;
  * the log names a held card once while it stays held, and again if it is released and held anew;
  * the setting is read and changed through the catalogue, reported by `/api/projects` and `doctor`.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from tests.test_a_project_picks_up_chosen_labels_first import ROOM, _free, _local, _scan

# ── the rule ─────────────────────────────────────────────────────────────────────────────────────


def test_a_card_with_one_of_the_listed_labels_is_admitted_and_one_with_none_is_not():
    from beeverforge.runtime.pickup_order import carries_any

    assert carries_any(["bug", "origin:client"], ["origin:client", "origin:team"])
    assert not carries_any(["bug"], ["origin:client", "origin:team"])
    assert not carries_any([], ["origin:client"])


def test_with_nothing_required_every_card_is_admitted():
    from beeverforge.runtime.pickup_order import carries_any

    assert carries_any([], [])
    assert carries_any(["bug"], [])


@pytest.mark.parametrize("theirs", ["ORIGIN", "  Origin ", "origin\t"])
def test_labels_match_without_regard_to_case_or_surrounding_space(theirs):
    from beeverforge.runtime.pickup_order import carries_any

    assert carries_any([theirs], [" Origin"])


# ── the scan ─────────────────────────────────────────────────────────────────────────────────────


def _required(monkeypatch, tmp_path, required, *, priority=None, cards=()):
    queue = _local(monkeypatch, tmp_path, priority=priority, cards=cards)
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().set_pickup_requires_any(ROOM, required)
    return queue


def test_one_free_slot_starts_the_labelled_card_below_an_unlabelled_one(monkeypatch, tmp_path):
    queue = _required(monkeypatch, tmp_path, ["origin"], cards=[
        ("Unclassified", "x", []), ("Classified", "x", ["origin"])])
    _free(monkeypatch, 1)

    assert _scan(queue) == ["2"]


def test_the_hold_comes_before_the_order_and_the_order_still_ranks_what_is_left(monkeypatch,
                                                                                tmp_path):
    queue = _required(monkeypatch, tmp_path, ["origin"], priority=["hotfix"], cards=[
        ("Hotfix without origin", "x", ["hotfix"]), ("Plain", "x", ["Origin"]),
        ("Urgent", "x", ["origin", "hotfix"])])
    _free(monkeypatch, 1)

    assert _scan(queue) == ["3"], "the card without the label took the slot, or the order was lost"
    _free(monkeypatch, 5)
    assert _scan(queue) == ["3", "2"], "the hold reordered, or let the unlabelled card through"


def test_a_held_card_is_only_read_never_moved_commented_or_labelled(monkeypatch, tmp_path):
    import beeverforge.adapters.board as board_pkg
    import beeverforge.runtime.temporal.activities as acts

    queue = _required(monkeypatch, tmp_path, ["origin"], cards=[
        ("Unclassified", "x", ["bug"]), ("Classified", "x", ["origin"])])
    _free(monkeypatch, 5)
    calls: list[str] = []
    real_board, real_tracker = board_pkg.build_board, acts._tracker_for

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

    monkeypatch.setattr(board_pkg, "build_board",
                        lambda *a, **kw: _Counted(real_board(*a, **kw), "board"))
    monkeypatch.setattr(acts, "_tracker_for", lambda p: _Counted(real_tracker(p), "tracker"))

    assert _scan(queue) == ["2"]

    writes = [c for c in calls if any(w in c for w in (
        "set_column", "add_label", "remove_label", "comment", "create", "update", "close"))]
    assert writes == [], writes
    # ONE column read, with its labels — never a read of labels per card
    assert [c for c in calls if c.startswith("board.")] == ["board.items_in_status_with_labels"]
    # and the held card is where it was, with the labels it had
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.registry import ProjectRegistry

    project = ProjectRegistry().get(ROOM)
    assert "1" in build_board(project).items_in_status(queue)
    assert [x for x in build_tracker(project).get_ticket("1").labels] == ["bug"]


def test_with_the_setting_empty_a_scan_makes_the_same_calls_it_always_made(monkeypatch, tmp_path):
    import beeverforge.adapters.board as board_pkg
    import beeverforge.runtime.temporal.activities as acts

    queue = _local(monkeypatch, tmp_path, cards=[
        ("One", "x", ["origin"]), ("Two", "x", []), ("Three", "x", [])])
    _free(monkeypatch, 5)
    calls: list[str] = []
    real_board, real_tracker = board_pkg.build_board, acts._tracker_for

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

    monkeypatch.setattr(board_pkg, "build_board",
                        lambda *a, **kw: _Counted(real_board(*a, **kw), "board"))
    monkeypatch.setattr(acts, "_tracker_for", lambda p: _Counted(real_tracker(p), "tracker"))

    assert _scan(queue) == ["1", "2", "3"]
    assert calls == ["board.items_in_status"] + ["tracker.get_ticket"] * 6, calls


def test_a_held_card_is_named_once_while_it_stays_held(monkeypatch, tmp_path, caplog):
    queue = _required(monkeypatch, tmp_path, ["origin"], cards=[
        ("One", "x", []), ("Two", "x", []), ("Three", "x", ["origin"])])
    _free(monkeypatch, 5)
    from beeverforge.runtime.temporal import activities as acts

    acts._held_for_labels_said.clear()
    with caplog.at_level(logging.INFO):
        assert _scan(queue) == ["3"]
        assert _scan(queue) == ["3"]

    lines = [r.getMessage() for r in caplog.records if "BEEVERFORGE_PICKUP_HELD" in r.getMessage()]
    assert len(lines) == 2, lines
    assert any("#1" in x for x in lines) and any("#2" in x for x in lines)
    assert all("pickup_requires_any" in x for x in lines), lines


def test_a_card_released_and_held_again_is_named_again(monkeypatch, tmp_path, caplog):
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import activities as acts

    queue = _required(monkeypatch, tmp_path, ["origin"], cards=[("One", "x", [])])
    _free(monkeypatch, 5)
    acts._held_for_labels_said.clear()
    tracker = build_tracker(ProjectRegistry().get(ROOM))
    with caplog.at_level(logging.INFO):
        assert _scan(queue) == []
        tracker.add_label("1", "origin")
        assert _scan(queue) == ["1"]
        tracker.remove_label("1", "origin")
        assert _scan(queue) == []

    lines = [r.getMessage() for r in caplog.records if "BEEVERFORGE_PICKUP_HELD" in r.getMessage()]
    assert len(lines) == 2, lines


# ── the setting ──────────────────────────────────────────────────────────────────────────────────


def test_a_project_holds_nothing_back_by_default():
    from beeverforge.contracts.project import Project

    assert Project(name="a", repo_path="x").pickup_requires_any == []


def test_the_list_is_trimmed_and_an_entry_that_is_not_a_label_is_dropped():
    from beeverforge.contracts.project import Project

    p = Project(name="a", repo_path="x", pickup_requires_any=[" origin ", "", "ORIGIN", 3, "bug"])
    assert p.pickup_requires_any == ["origin", "bug"]
    assert Project(name="a", repo_path="x", pickup_requires_any="a, b").pickup_requires_any == [
        "a", "b"]
    assert Project(name="a", repo_path="x", pickup_requires_any=5).pickup_requires_any == []



@pytest.fixture
def held(tmp_path, monkeypatch):
    from beeverforge.contracts.project import Project
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    ProjectRegistry().add(Project(name="acme", repo_path="https://github.com/o/r.git"))
    return tmp_path / "registry.yaml"


def _act(by=None, **params):
    from beeverforge import actions

    params.setdefault("project", "acme")
    by = by or actions.Actor(id="rob", via="panel", admin=True)
    return asyncio.run(actions.perform("pickup_requires_any", by=by, **params))


def _stored():
    from beeverforge.registry import ProjectRegistry

    return ProjectRegistry().get("acme").pickup_requires_any


def test_set_writes_the_list_and_answers_it(held):
    out = _act(labels=["origin", "Triaged"])

    assert out.ok, out
    assert _stored() == ["origin", "Triaged"]
    assert out.data["pickup_requires_any"] == ["origin", "Triaged"]


def test_asked_without_labels_it_answers_and_changes_nothing(held):
    _act(labels="origin")
    before = held.read_bytes()

    out = _act()

    assert out.ok and out.data["pickup_requires_any"] == ["origin"] and not out.data["changed"]
    assert held.read_bytes() == before


def test_an_empty_list_clears_it(held):
    _act(labels=["origin"])

    assert _act(labels=[]).data["pickup_requires_any"] == []
    assert _stored() == []


def test_a_label_that_is_not_text_is_refused_and_nothing_is_written(held):
    from beeverforge import actions

    before = held.read_bytes()

    assert _act(labels=["origin", 3]).code == actions.INVALID
    assert held.read_bytes() == before


def test_it_is_the_administrators_row_and_is_audited(held, caplog):
    from beeverforge import actions
    from beeverforge.actions import catalog

    spec = catalog.CATALOG["pickup_requires_any"]
    assert spec.installation and spec.needs_admin
    assert spec.required == ("project",) and spec.optional == ("labels",)
    out = _act(by=actions.Actor(id="eve", via="panel", admin=False), labels=["origin"])
    assert out.code == actions.DENIED and _stored() == []

    with caplog.at_level(logging.INFO, logger="beeverforge.actions"):
        _act(labels=["origin"])
    line = next(r.getMessage() for r in caplog.records
                if "action=pickup_requires_any" in r.getMessage())
    assert "rob" in line and "origin" in line, line


def test_the_shell_verb_runs_the_row(held):
    from typer.testing import CliRunner

    from beeverforge.cli import app

    assert CliRunner().invoke(app, ["project", "pickup-requires-any", "acme", "origin,bug"]
                              ).exit_code == 0
    assert _stored() == ["origin", "bug"]
    shown = CliRunner().invoke(app, ["project", "pickup-requires-any", "acme"])
    assert shown.exit_code == 0 and "origin" in shown.output and _stored() == ["origin", "bug"]
    assert CliRunner().invoke(app, ["project", "pickup-requires-any", "acme", "--clear"]
                              ).exit_code == 0
    assert _stored() == []


def test_the_projects_read_model_carries_it(held, monkeypatch):
    from beeverforge.api import app as panel
    from beeverforge.api import read_models

    _act(labels=["origin"])
    monkeypatch.setattr(panel, "_box_health", lambda p: None)

    rows = panel.list_projects()

    assert rows[0]["pickup_requires_any"] == ["origin"], rows
    assert read_models.ProjectsRead.model_validate(rows).root[0].pickup_requires_any == ["origin"]


def test_doctor_says_the_requirement_and_how_many_cards_it_holds(held):
    from beeverforge import doctor
    from beeverforge.registry import ProjectRegistry
    from tests.test_doctor_checks_the_product_link import _probes

    _act(labels=["origin"])
    probes = doctor.probes_for(ProjectRegistry().get("acme"))
    assert probes.pickup_requires_any() == ["origin"]

    def line(**probe):
        doc = doctor.as_document(doctor.diagnose(_probes(**probe)), project="acme")
        return next(c for c in doc["checks"] if c["id"] == "pickup_requires_any")

    held_two = line(pickup_requires_any=lambda: ["origin"], pickup_held=lambda: 2)
    assert held_two["result"] == "ok" and "origin" in held_two["detail"], held_two
    assert "holds 2 " in held_two["detail"], held_two

    unread = line(pickup_requires_any=lambda: ["origin"], pickup_held=lambda: None)
    assert "origin" in unread["detail"] and "holds" not in unread["detail"], unread

    def unreadable():
        raise RuntimeError("the column could not be read")

    failed = line(pickup_requires_any=lambda: ["origin"], pickup_held=unreadable)
    assert failed["result"] != "ok" and "could not be read" in failed["detail"], failed

    plain = line(pickup_requires_any=lambda: [])
    assert plain["result"] == "ok" and "every card" in plain["detail"], plain


def test_the_real_doctor_probe_counts_the_held_cards_of_the_local_column(monkeypatch, tmp_path):
    """No `_probes` stub: `probes_for(project).pickup_held()` reads the local board's column with
    labelled and unlabelled cards in it, and counts the ones the requirement holds."""
    from beeverforge import doctor
    from beeverforge.registry import ProjectRegistry

    _required(monkeypatch, tmp_path, ["origin"], cards=[
        ("Unclassified", "x", ["bug"]), ("Classified", "x", ["Origin"]),
        ("Bare", "x", []), ("Also classified", "x", [" origin "])])

    probes = doctor.probes_for(ProjectRegistry().get(ROOM))

    assert probes.pickup_requires_any() == ["origin"]
    assert probes.pickup_held() == 2


def test_the_real_doctor_probe_asks_nothing_of_a_project_that_requires_nothing(monkeypatch,
                                                                                tmp_path):
    from beeverforge import doctor
    from beeverforge.registry import ProjectRegistry

    _local(monkeypatch, tmp_path, cards=[("Bare", "x", [])])

    assert doctor.probes_for(ProjectRegistry().get(ROOM)).pickup_held() is None


_WAITS_ON_ONE = '---\ndepends_on: ["#1"]\n---\n## Objective\nafter the first'


@pytest.mark.parametrize("priority", [None, ["hotfix"]])
def test_a_card_that_waits_on_a_held_card_is_held_with_it(monkeypatch, tmp_path, priority):
    """#1 carries no required label; #2 waits on it and carries one. #1 stays in the column, so
    #2 is not started before it — with `pickup_priority` empty and set alike."""
    queue = _required(monkeypatch, tmp_path, ["origin"], priority=priority, cards=[
        ("Unclassified", "x", []), ("Classified, waits", _WAITS_ON_ONE, ["origin", "hotfix"]),
        ("Free", "x", ["origin"])])
    _free(monkeypatch, 5)

    assert _scan(queue) == ["3"], "a card started ahead of the held card it waits on"


# ── GitHub: the hold costs no call per card ─────────────────────────────────────────────────────

@pytest.mark.parametrize("cards", [1, 100, 250])
def test_on_github_the_hold_reads_the_column_in_the_same_pages_whatever_the_card_count(
        monkeypatch, tmp_path, cards):
    """A scan of a GitHub board with the hold set sends one GraphQL call per 100 cards, each
    costing one point, and none for any single card: the labels ride in the column's pages. Half
    the cards carry no listed label, so the hold really has cards to hold."""
    import math

    import beeverforge.adapters.board as board_pkg
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge import box_prove
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.contracts.ticket import Ticket
    from tests.test_each_board_reads_labels_with_its_column import _gh_board, _gh_page, _points

    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path))
    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path)
    project = Project(name="dsk", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="github", repo="acme/web",
                                          options={"board_owner": "acme", "board_number": "1"}),
                      forge=ProviderRef(kind="github", repo="acme/web"),
                      pickup_requires_any=["origin"])
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    numbers = list(range(1, cards + 1))

    def pages(query, cursor):
        start = int(cursor or 0)
        more = start + 100 < len(numbers)
        return _gh_page([(n, "TO-DO", ["Origin"] if n % 2 else ["bug"])
                         for n in numbers[start:start + 100]],
                        cursor=str(start + 100) if more else None, more=more)

    board, sent = _gh_board(monkeypatch, pages)

    class _Tracker:
        def get_ticket(self, ref):
            return Ticket(id=ref, title=f"Card {ref}", objective="x", repo="acme/web",
                          state="open")

    monkeypatch.setattr(board_pkg, "build_board", lambda *a, **kw: board)
    monkeypatch.setattr(acts, "_tracker_for", lambda p: _Tracker())
    monkeypatch.setattr("beeverforge.credentials.tracker_token_for", lambda p: "tok")
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **kw: None)
    _free(monkeypatch, 1000)

    from beeverforge.runtime.temporal.io import ScanInput

    got = asyncio.run(acts.scan_todo(ScanInput(project="dsk", board_owner="acme",
                                               board_number="1", pickup_status="TO-DO")))

    assert len(sent) == math.ceil(cards / 100), f"{len(sent)} calls for {cards} cards"
    assert all(_points(q) == 1 for q in sent), [_points(q) for q in sent]
    assert all(int(ref) % 2 for ref in got) and got, "a card without the label was admitted"


# THE PICKUP PATH READS THE LANE, WHICH COUNTS THE ENGINE'S JOBS: this file does not care about the engine
pytestmark = pytest.mark.usefixtures("an_idle_engine_for_pickup")
