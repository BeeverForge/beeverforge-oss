"""#86: the panel's stream reads each project's box at most once a minute, not on every tick.

The box health of a project is remembered for a window; a fake clock and a fake box read stand in
for the git and the image check. A proof taken, a project registered, edited or toggled in this
process, makes the next tick read that project again; a project that is gone is not served.
"""
import asyncio
from types import SimpleNamespace

import pytest

import beeverforge.api.app as app_module
from beeverforge.actions import Outcome


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class P:
    def __init__(self, name: str) -> None:
        self.name = name
        self.repo_path = "/x/" + name
        self.enabled = True

        class T:
            kind = "local"
            options: dict = {}

        self.tracker = T()
        self.forge = None
        self.ci = None


@pytest.fixture
def world(monkeypatch):
    clock = Clock()
    names = ["a", "b"]
    calls: list[str] = []

    class Registry:
        def list(self):
            return [P(n) for n in names]

    def box(project):
        calls.append(project.name)
        return {"state": "proven", "n": len(calls)}

    monkeypatch.setattr(app_module, "ProjectRegistry", Registry)
    monkeypatch.setattr(app_module, "_box_health", box)
    monkeypatch.setattr(app_module, "_box_clock", clock)
    app_module._box_memo.clear()
    yield clock, names, calls
    app_module._box_memo.clear()


def tick():
    return app_module._stream_snapshot("")["projects"]


def test_ticks_within_the_window_read_each_box_once(world):
    clock, _, calls = world
    for _ in range(5):
        tick()
        clock.now += 2.0
    assert sorted(calls) == ["a", "b"]


def test_after_the_window_the_next_tick_reads_again(world):
    clock, _, calls = world
    tick()
    clock.now += app_module._BOX_MEMO_WINDOW_S + 1
    tick()
    assert sorted(calls) == ["a", "a", "b", "b"]


def test_the_projects_route_still_reads_directly(world):
    _, _, calls = world
    app_module.list_projects()
    app_module.list_projects()
    assert len(calls) == 4


@pytest.mark.parametrize("name,params", [
    ("box_prove", {"project": "a"}),
    ("project_add", {"project": "a", "repo_path": "/x/a"}),
    ("project_set_model", {"project": "a", "model": "m"}),
    ("enable", {"project": "a", "enabled": False}),
])
def test_an_act_in_this_process_makes_the_next_tick_read_that_project(world, monkeypatch,
                                                                     name, params):
    _, _, calls = world

    async def perform(action, *, by, **p):
        return Outcome(ok=True, message="ok")

    monkeypatch.setattr(app_module.actions, "perform", perform)
    monkeypatch.setattr(app_module, "_actor", lambda request: None)
    tick()
    calls.clear()
    body = app_module.ActRequest(params=params)
    asyncio.run(app_module.act(name, body, None))
    tick()
    assert calls == ["a"]


def test_the_toggle_and_register_routes_forget(world, monkeypatch):
    _, _, calls = world

    async def perform(action, *, by, **p):
        return Outcome(ok=True, message="ok", data={"changed": True})

    monkeypatch.setattr(app_module.actions, "perform", perform)
    monkeypatch.setattr(app_module, "_actor", lambda request: None)
    tick()
    calls.clear()
    asyncio.run(app_module.set_enabled("a", app_module.Toggle(enabled=False), None))
    tick()
    assert calls == ["a"]
    calls.clear()
    asyncio.run(app_module.add_project(app_module.NewProject(name="b", repo_path="/x/b"), None))
    tick()
    assert calls == ["b"]


def test_a_project_removed_from_the_registry_is_not_served(world):
    _, names, _ = world
    tick()
    names.remove("b")
    assert [p["name"] for p in tick()] == ["a"]
    assert "b" not in app_module._box_memo


def test_a_removed_project_added_again_is_read_afresh(world):
    _, names, calls = world
    tick()
    names.remove("b")
    tick()
    names.append("b")
    calls.clear()
    tick()
    assert calls == ["b"]


def test_a_box_read_that_raises_is_unknown_and_not_kept(world, monkeypatch):
    clock, _, _ = world
    seen = []

    def boom(project):
        seen.append(project.name)
        raise RuntimeError("git down")

    monkeypatch.setattr(app_module, "_box_health", boom)
    rows = tick()
    assert rows[0]["box"]["state"] == "unknown"
    tick()
    assert seen == ["a", "b", "a", "b"]


def test_a_proof_taken_while_a_read_is_in_flight_is_not_overwritten_by_it(world, monkeypatch):
    _, _, calls = world
    first = {"state": "stale"}
    landed = []

    def box(project):
        calls.append(project.name)
        if not landed:
            landed.append(True)
            app_module._forget_box(project.name)  # the proof lands mid-read
            return first
        return {"state": "proven"}

    monkeypatch.setattr(app_module, "_box_health", box)
    tick()
    calls.clear()
    rows = {p["name"]: p["box"] for p in tick()}
    assert "a" in calls
    assert rows["a"] == {"state": "proven"}


def test_a_reader_that_edits_its_row_does_not_change_what_the_next_tick_is_served(monkeypatch):
    """Each reader gets its own copy of a remembered verdict (the review of #86): a caller that
    writes into a project's `box` row cannot corrupt the entry for the rest of the window."""
    reads = []

    def read(project):
        reads.append(project.name)
        return {"state": "proven", "detail": "", "gate": "", "image": "", "at": ""}

    monkeypatch.setattr(app_module, "_box_health", read)
    monkeypatch.setattr(app_module, "_box_clock", lambda: 100.0)
    project = SimpleNamespace(name="books")
    first = app_module._stream_box_health(project)       # read, and remembered
    first["state"] = "edited by the first caller"
    served = app_module._stream_box_health(project)      # served from the memo
    served["state"] = "edited by the second caller"

    again = app_module._stream_box_health(project)

    assert again["state"] == "proven", again
    assert reads == ["books"]


def test_the_tick_comment_says_what_a_tick_costs():
    import inspect

    source = inspect.getsource(app_module)
    above = source[:source.index("_STREAM_TICK = 2.0")].rsplit("\n\n", 1)[-1]
    assert "small file, not a query" not in above
    assert "_BOX_MEMO_WINDOW_S" in above


def test_an_unknown_the_box_read_returns_is_asked_again_on_the_next_tick(monkeypatch):
    """Not only a read that raises: a `state: unknown` that `health` returns (a transient git or
    cache failure) is not kept for the window (the review of #800)."""
    reads = []

    def read(project):
        reads.append(project.name)
        return {"state": "unknown", "detail": "git failed", "gate": "", "image": "", "at": ""}

    monkeypatch.setattr(app_module, "_box_health", read)
    monkeypatch.setattr(app_module, "_box_clock", lambda: 100.0)
    project = SimpleNamespace(name="books")

    app_module._stream_box_health(project)
    app_module._stream_box_health(project)

    assert reads == ["books", "books"]


def test_the_memo_starts_empty_in_every_test():
    """conftest empties it: a previous test's verdict is never served to this one."""
    assert app_module._box_memo == {}
