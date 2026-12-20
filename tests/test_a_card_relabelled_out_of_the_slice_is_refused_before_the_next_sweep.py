"""A card relabelled out of a project's Jira slice is refused before the next full sweep (#122).

THE GAP. The product role's board is swept once and then refreshed with
`list_tickets(updated_since=…)` within the project's scope (`product/board.py::_refresh`). A card
relabelled out of the slice IS updated, but the scoped search no longer returns it, and Jira's
`removed_since` answers `[]`, so the card stays in the snapshot until the full sweep
(`_FULL_AFTER`, six hours). In that window `_close_one` (and `withdraw_card` through it) and
`correct_card` treated it as this project's card; `promote` did not, because it asks `holds`.

WHAT IS HELD HERE. The real `read_board`, with its snapshot, over an in-memory scoped tracker: a
card relabelled between two reads is still in the snapshot (the window is real), and the close,
the removal and the correction then ask the board's `holds` and refuse it by name. A slice that
could not be asked — `holds` answering `None`, or a board that could not be built — is a failure,
never "inside", answered as `promote` answers it; a card still in the slice is acted on as before,
and so is a card on a project with no board at all (tickets only).

THE REFINE AND THE ALIGNMENT TOO (#377). Both rewrite a card of the same snapshot by key and
comment on it, so both ask before the model is called and before the person is asked for a yes.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.tracker.base import TicketSummary
from beeverforge.contracts import AgentRunResult
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.ops import impediment
from beeverforge.product import board as board_module
from beeverforge.product.authoring import NOT_REFUSED, NOT_WAITING, ticket_body
from beeverforge.product.config import ProductLink
from beeverforge.product.corpus import Corpus, Requirement
from beeverforge.product.loader import ProductContext
from beeverforge.product.module import ProductModule
from beeverforge.product.triage import Ticket
from beeverforge.product.voice import board_move_said

ADMIN = "U0PO"
TODO = "A Fazer"
API, WEB = "bf-api", "bf-web"
FIRST, LATER = "2026-10-01T10:00:00.000+0000", "2026-10-02T10:00:00.000+0000"


class _Tracker:
    """A Jira project shared by two platform projects: every read is narrowed to `bf-api`.

    It has no removal of its own, so `removed_since` answers `[]`, exactly as the Jira row does.
    It records every write the card's door asks of it."""

    def __init__(self, labels: dict[str, str]) -> None:
        self.labels = labels
        self.updated = {ref: FIRST for ref in labels}
        self.closed: list[str] = []
        self.comments: list[tuple[str, str]] = []
        self.bodies: list[tuple[str, str]] = []
        self.listed: list[str | None] = []

    def relabel(self, ref: str, label: str) -> None:
        """What a person does in Jira: the label changes, and so does the card's `updated`."""
        self.labels[ref] = label
        self.updated[ref] = LATER

    def _summary(self, ref: str) -> TicketSummary:
        return TicketSummary(
            ref=ref, title=f"Card {ref}", labels=[self.labels[ref]],
            body=ticket_body(described=f"o pedido {ref}", reported_by=f"<@{ADMIN}>",
                             source="chat"),
            updated_at=self.updated[ref])

    def list_tickets(self, *, state: str = "open", updated_since: str | None = None,
                     limit: int = 0, **_kw) -> list[TicketSummary]:
        self.listed.append(updated_since)
        return [self._summary(ref) for ref, label in self.labels.items()
                if label == API and (updated_since is None or self.updated[ref] >= updated_since)]

    def get_ticket(self, ref: str):
        ref = str(ref).lstrip("#")
        if ref not in self.labels:
            raise KeyError(ref)
        s = self._summary(ref)
        return Ticket(number=ref, title=s.title, body=s.body, column=TODO,
                      state="closed" if ref in self.closed else "open")

    def close_ticket(self, ref: str, reason: str, *, delivered: bool = True) -> None:
        self.closed.append(str(ref).lstrip("#"))

    def comment(self, ref: str, body: str) -> None:
        self.comments.append((str(ref), body))

    def update_body(self, ref: str, body: str) -> None:
        self.bodies.append((str(ref), body))


class _Board:
    """The scoped Jira board: `holds` answers from the labels, as the slice's own search would."""

    stage_option = "status_map"

    def __init__(self, tracker: _Tracker) -> None:
        self.tracker = tracker
        self.unreadable = False
        self.asked: list[str] = []

    def holds(self, ref: str) -> bool | None:
        self.asked.append(ref)
        if self.unreadable:
            return None
        return self.tracker.labels.get(str(ref).lstrip("#")) == API

    def stage_key(self, column: str) -> str:
        return {TODO: "todo"}.get(column, "")

    def columns(self) -> dict[str, str]:
        return {ref: TODO for ref, label in self.tracker.labels.items() if label == API}


@pytest.fixture(autouse=True)
def _isolate():
    """The snapshot and the impediment memory are process-global."""
    impediment._LAST.clear()
    board_module.forget_board()
    yield
    impediment._LAST.clear()
    board_module.forget_board()


@pytest.fixture
def world(monkeypatch):
    tracker = _Tracker({"DAR-1": API, "DAR-9": API})
    board = _Board(tracker)
    monkeypatch.setattr(board_module, "_tracker", lambda project, credential: tracker)
    monkeypatch.setattr(board_module, "_columns", lambda project, token: board.columns())
    # the card's door builds its own board for the move; it is this one, never a real site
    monkeypatch.setattr("beeverforge.adapters.board.build_board",
                        lambda project, **kw: board)
    project = Project(name="api", repo_path="/work/api",
                      tracker=ProviderRef(kind="jira", repo="DAR",
                                          options={"scope_jql": 'labels = "bf-api"'}),
                      product=ProductConfig(docs_repo="acme/docs", admins=[ADMIN]))
    module = ProductModule(project, tracker=tracker, board=board)
    return project, tracker, board, module


def _relabelled_between_two_reads(project, tracker) -> None:
    """Read, relabel `DAR-1` out of the slice, read again — the refresh, not a sweep."""
    first, error = board_module.read_board(project)
    assert not error and "DAR-1" in [t.number for t in first]
    tracker.relabel("DAR-1", WEB)
    second, error = board_module.read_board(project)
    assert not error
    assert tracker.listed[-1] == FIRST, "the second read was a sweep, not the refresh"
    assert "DAR-1" in [t.number for t in second]


def _close(module, ref):
    return module._close_one(ref, actor=ADMIN, in_favour_of=None, reason="x")


def _remove(module, ref):
    return module._remove_one(ref, actor=ADMIN, reason="x")


def _correct(module, ref):
    return module.correct_card(ref, actor=ADMIN, text="o pedido corrigido")


ACTS = [pytest.param(_close, id="close"), pytest.param(_remove, id="remove"),
        pytest.param(_correct, id="correct")]


def _nothing_written(tracker) -> bool:
    return tracker.closed == [] and tracker.bodies == [] and tracker.comments == []


def test_the_snapshot_still_holds_a_relabelled_card(world):
    """The window is real: two reads, a relabel between them, and the card is still there."""
    project, tracker, _, _ = world

    _relabelled_between_two_reads(project, tracker)


def test_a_close_of_a_card_relabelled_out_of_the_slice_is_refused_before_the_next_sweep(world):
    project, tracker, board, module = world
    _relabelled_between_two_reads(project, tracker)

    res = _close(module, "DAR-1")

    assert not res.ok
    assert res.refusal == NOT_WAITING
    assert res.detail == board_move_said("outside_the_slice", ref="DAR-1", project="api")
    assert "DAR-1" in board.asked
    assert tracker.closed == [] and tracker.comments == []


def test_a_withdrawal_of_a_card_relabelled_out_of_the_slice_is_refused_too(world):
    """`withdraw_card` closes through `_close_one`, so the card's own control is refused too."""
    project, tracker, _, module = world
    _relabelled_between_two_reads(project, tracker)

    res = module.withdraw_card("DAR-1", actor=ADMIN, reason="x")

    assert not res.ok and res.refusal == NOT_WAITING
    assert tracker.closed == []


def test_a_removal_of_a_card_relabelled_out_of_the_slice_is_refused_before_the_next_sweep(world):
    """`_remove_one` reads the same snapshot, so it asks the same question before any write."""
    project, tracker, board, module = world
    _relabelled_between_two_reads(project, tracker)

    res = _remove(module, "DAR-1")

    assert not res.ok
    assert res.refusal == NOT_WAITING
    assert res.detail == board_move_said("outside_the_slice", ref="DAR-1", project="api")
    assert "DAR-1" in board.asked
    assert _nothing_written(tracker)


def test_a_withdrawal_by_removal_of_a_card_relabelled_out_of_the_slice_is_refused_too(world):
    """The card's own "Remove from the board" removes through `_remove_one`."""
    project, tracker, _, module = world
    _relabelled_between_two_reads(project, tracker)

    res = module.withdraw_card("DAR-1", actor=ADMIN, reason="x", remove=True)

    assert not res.ok and res.refusal == NOT_WAITING
    assert _nothing_written(tracker)


def test_a_correction_of_a_card_relabelled_out_of_the_slice_is_refused_before_the_next_sweep(
        world):
    project, tracker, board, module = world
    _relabelled_between_two_reads(project, tracker)

    res = _correct(module, "DAR-1")

    assert not res.ok
    assert res.refusal == NOT_WAITING
    assert res.detail == board_move_said("outside_the_slice", ref="DAR-1", project="api")
    assert "DAR-1" in board.asked
    assert tracker.bodies == [] and tracker.comments == []


@pytest.mark.parametrize("act", ACTS)
def test_a_slice_that_cannot_be_asked_is_a_failure_not_inside(world, act):
    project, tracker, board, module = world
    _relabelled_between_two_reads(project, tracker)
    board.unreadable = True

    res = act(module, "DAR-1")

    assert not res.ok
    assert res.refusal == NOT_REFUSED
    assert res.detail == board_move_said("unreachable")
    assert _nothing_written(tracker)


def _unbuildable(*_a, **_kw):
    raise RuntimeError("the Jira site answered 503")


@pytest.mark.parametrize("act", ACTS)
def test_a_board_that_cannot_be_built_is_a_failure_not_inside(world, monkeypatch, act):
    """The production path: no board injected, and the board's construction raises. The slice
    could not be asked, so the act fails as `promote` does — it never goes on as "inside"."""
    project, tracker, board, _ = world
    _relabelled_between_two_reads(project, tracker)
    monkeypatch.setattr("beeverforge.adapters.board.build_board", _unbuildable)
    module = ProductModule(project, tracker=tracker)

    res = act(module, "DAR-1")

    assert not res.ok
    assert res.refusal == NOT_REFUSED
    assert res.detail == board_move_said("unreachable")
    assert board.asked == []
    assert _nothing_written(tracker)


@pytest.mark.parametrize("act", ACTS[:2])
def test_a_project_with_no_board_at_all_acts_as_before(world, monkeypatch, act):
    """`build_board` answering `None` is a tickets-only project (`adapters/board/factory.py`), a
    configuration and not a failure: there is no slice to leave, as with a board without `holds`.
    Close and remove only: a correction needs the board to tell the card's stage, and refuses
    without one as it did before this guard."""
    project, tracker, _, _ = world
    _relabelled_between_two_reads(project, tracker)
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda project, **kw: None)
    module = ProductModule(project, tracker=tracker)

    res = act(module, "DAR-9")

    assert res.ok, res.detail


@pytest.mark.parametrize("act", ACTS)
def test_a_card_still_in_the_slice_is_acted_on(world, act):
    """The guard is not a blanket refusal: `DAR-9` stayed `bf-api`."""
    project, tracker, board, module = world
    _relabelled_between_two_reads(project, tracker)

    res = act(module, "DAR-9")

    assert res.ok, res.detail
    assert "DAR-9" in board.asked
    assert tracker.closed == ["DAR-9"] or tracker.bodies[0][0].lstrip("#") == "DAR-9"


@pytest.mark.parametrize("act", ACTS)
def test_a_board_that_has_no_slice_acts_as_before(world, monkeypatch, act):
    """A board with no `holds` (the local board, GitHub) has no slice to leave: the act goes on."""
    project, tracker, board, module = world
    _relabelled_between_two_reads(project, tracker)
    monkeypatch.delattr(_Board, "holds")

    res = act(module, "DAR-9")

    assert res.ok, res.detail


# ── the refine and the alignment rewrite a card by key too (#377) ───────────────────────────────

class _Agent:
    """The model: answers one set of criteria, and counts the calls somebody would have paid for."""

    name = "counting"

    def __init__(self) -> None:
        self.calls = 0

    def ask(self, **_kw):
        self.calls += 1
        return AgentRunResult(ok=True, summary='{"criteria": ["o total confere"]}')


@pytest.fixture
def writer(world, tmp_path):
    """`world`, with a product context and a model, which the refine and the alignment need."""
    project, tracker, board, _ = world
    agent = _Agent()
    promise = Requirement(number=6, slug="notas", path="0006-notas.md", title="Notas",
                          status="accepted", body="# REQ-0006 — Notas\n\no total confere\n")
    ctx = ProductContext(
        link=ProductLink(active=True, docs_repo="acme/docs", kind="ok", reason="fine"),
        corpus=Corpus(requirements=[promise]), docs_path=str(tmp_path), docs_commit="c0ebc3c6620a",
        requirements_dir="requirements")

    def build(**how) -> ProductModule:
        return ProductModule(project, context=ctx, agent=agent, tracker=tracker, **how)

    return project, tracker, board, agent, build


def _refine(module, ref):
    return module.refine(ref, actor=ADMIN)


def _align(module, ref):
    return module.align_card(ref, requirement=6, actor=ADMIN)


REWRITES = [pytest.param(_refine, id="refine"), pytest.param(_align, id="align")]


@pytest.mark.parametrize("act", REWRITES)
def test_a_rewrite_of_a_card_relabelled_out_of_the_slice_is_refused_before_the_next_sweep(
        writer, act):
    """Refused by name, with nothing written and no model call paid for."""
    project, tracker, board, agent, build = writer
    _relabelled_between_two_reads(project, tracker)

    res = act(build(board=board), "DAR-1")

    assert not res.ok
    assert res.refusal == NOT_WAITING
    assert res.detail == board_move_said("outside_the_slice", ref="DAR-1", project="api")
    assert agent.calls == 0
    assert _nothing_written(tracker)


@pytest.mark.parametrize("act", REWRITES)
def test_a_rewrite_whose_slice_cannot_be_asked_is_a_failure_not_inside(writer, act):
    project, tracker, board, agent, build = writer
    _relabelled_between_two_reads(project, tracker)
    board.unreadable = True

    res = act(build(board=board), "DAR-1")

    assert not res.ok
    assert res.refusal == NOT_REFUSED
    assert res.detail == board_move_said("unreachable")
    assert agent.calls == 0
    assert _nothing_written(tracker)


@pytest.mark.parametrize("act", REWRITES)
def test_a_card_still_in_the_slice_is_rewritten(writer, act):
    """The guard is not a blanket refusal: `DAR-9` stayed `bf-api`."""
    project, tracker, board, _, build = writer
    _relabelled_between_two_reads(project, tracker)

    res = act(build(board=board), "DAR-9")

    assert res.ok, res.detail
    assert [ref.lstrip("#") for ref, _ in tracker.bodies] == ["DAR-9"]
    assert "o total confere" in tracker.bodies[0][1]


@pytest.mark.parametrize("act", REWRITES)
def test_a_project_with_no_board_at_all_rewrites_as_before(writer, monkeypatch, act):
    """Tickets only: there is no slice to leave."""
    project, tracker, _, _, build = writer
    _relabelled_between_two_reads(project, tracker)
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda project, **kw: None)

    res = act(build(), "DAR-9")

    assert res.ok, res.detail


@pytest.mark.parametrize("staged", ["_a_refine_staged", "_an_align_staged"])
def test_the_yes_is_not_asked_for_a_rewrite_of_another_projects_card(writer, staged):
    """Asked before the question is put, so the person never agrees to a rewrite that is then
    refused."""
    project, tracker, board, _, build = writer
    _relabelled_between_two_reads(project, tracker)
    ask = getattr(build(board=board), staged)

    outside = ask({"number": "DAR-1", "requirement": 6})
    inside = ask({"number": "DAR-9", "requirement": 6})

    assert outside is not None and outside.refusal == NOT_WAITING
    assert outside.detail == board_move_said("outside_the_slice", ref="DAR-1", project="api")
    assert inside is None
