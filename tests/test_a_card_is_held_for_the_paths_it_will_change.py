# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from beeverforge.runtime.temporal import activities as act

LANE = "BEEVERFORGE_JOBS_PER_PROJECT"


FLOOR = "BEEVERFORGE_MAX_CONCURRENT_JOBS"


QUEUE = "TO-DO"


class _Engine:
    def __init__(self, running: list[str]) -> None:
        self.running = running

    async def list_workflows(self, query: str):
        for wid in self.running:
            yield SimpleNamespace(id=wid)


class _Forge:
    """The forge as its contract says it: the pull request of a job's branch, the files of one.
    `files` maps a card's number to the files its pull request touches; `fail` raises from the
    lookup, `files_fail` from the list of files."""

    def __init__(self, files: dict[str, list[str]] | None = None, fail: str = "",
                 files_fail: str = "", unreadable_pr: bool = False) -> None:
        self.files, self.fail, self.asked = files or {}, fail, []
        self.files_fail, self.unreadable_pr = files_fail, unreadable_pr

    def pr_for_head(self, head: str, *, repo: str = ""):
        self.asked.append(head)
        if self.fail:
            raise RuntimeError(self.fail)
        if self.unreadable_pr:
            return None
        number = head.rsplit("/", 1)[-1]
        return f"https://forge/pr/{number}" if number in self.files else ""

    def changed_files(self, *, pr: str):
        from beeverforge.adapters.forge.base import ChangedFile

        if self.files_fail:
            raise RuntimeError(self.files_fail)
        return [ChangedFile(path=p, how="changed") for p in self.files[pr.rsplit("/", 1)[-1]]]


def _body(text: str, *, areas_: list[str] | None = None) -> str:
    fence = "" if areas_ is None else "---\nareas: [" + ", ".join(areas_) + "]\n---\n"
    return (fence + "## Objective\n" + text
            + "\n## Acceptance Criteria\n- it works\n")


def _a_project(monkeypatch, tmp_path, *, running: dict[str, str] | None = None,
               in_todo: dict[str, str] | None = None, manifest: str = "",
               forge=None, lane: str = "2", language: str = "en", **extra):
    """`shop` on a real local board with a real manifest (`manifest` appended to `version: 1`);
    `running` and `in_todo` map a title to the card's body, the running cards' jobs listed by the
    engine, the only other double."""
    from beeverforge import namespace
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    (tmp_path / namespace.DIR).mkdir(exist_ok=True)
    (tmp_path / namespace.MANIFEST).write_text("version: 1\n" + manifest)
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv(LANE, lane)
    monkeypatch.setenv(FLOOR, "6")
    registry = ProjectRegistry()
    registry.add(Project(name="shop", repo_path=str(tmp_path), language=language,
                         tracker=ProviderRef(kind="local", repo="shop", options={}), **extra))
    project = registry.get("shop")
    LocalBoardSetup().create(project=project, owner="", title="shop", token=None)
    tracker, board = build_tracker(project), build_board(project)
    running, in_todo = running or {}, in_todo or {}
    refs: dict[str, str] = {}
    for title, body in [*running.items(), *in_todo.items()]:
        refs[title] = tracker.create_ticket(title=title, body=body).lstrip("#")
    for title in in_todo:
        assert board.set_column(issue=refs[title], issue_url="", name=QUEUE) is True
    monkeypatch.setattr(act, "engine_client",
                        lambda: _Engine([f"beeverforge-shop-{refs[t]}" for t in running]))
    monkeypatch.setattr(act, "_forge_for", lambda p: forge if forge is not None else _Forge())
    return SimpleNamespace(refs=refs, tracker=tracker, project=project,
                           forge=forge if forge is not None else _Forge())


def _scan() -> list[str]:
    from beeverforge.runtime.temporal.io import ScanInput

    return asyncio.run(act.scan_todo(ScanInput(project="shop", board_owner="", board_number="",
                                               pickup_status=QUEUE)))


def _record(shop, title: str, *, touches=(), kind=None, digest: str | None = None,
            code_commit: str = "an-older-code-head", context_commit: str = "an-older-context-head",
            at: str = ""):
    from beeverforge.runtime import endings, ready

    ticket = shop.tracker.get_ticket(shop.refs[title])
    ready.record(shop.project, ready.Verdict(
        card=str(ticket.id), digest=digest if digest is not None else endings.digest(ticket),
        ready=True, kind=kind or ready.REHEARSED, code_commit=code_commit,
        context_commit=context_commit, touches=tuple(touches), at=at))
