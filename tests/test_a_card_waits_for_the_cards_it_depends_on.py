# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import beeverforge.runtime.temporal.activities as acts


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
