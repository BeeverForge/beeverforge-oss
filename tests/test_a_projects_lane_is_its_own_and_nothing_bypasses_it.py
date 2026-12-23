# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts.project import Project, ProviderRef
from tests.test_the_action_layer import _AsyncReturns, _FakeTemporalClient

FLOOR = "BEEVERFORGE_MAX_CONCURRENT_JOBS"


def _project(name: str = "tar", **more) -> Project:
    return Project(name=name, repo_path="/tmp/" + name,
                   tracker=ProviderRef(kind="github", repo=f"o/{name}"), **more)


class _Engine(_FakeTemporalClient):
    pass


@pytest.fixture
def start(monkeypatch):
    """`start --durable` on a project `tar`, its engine listing `running`, a floor of `floor`."""
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import start_scope

    monkeypatch.setattr(start_scope, "refusal", lambda project, ref: "")

    def _set(running: list[str], *, lane: int | None = None, floor: int = 3, language: str = "en"):
        project = _project(lane=lane, language=language)
        monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
        monkeypatch.setattr(ProjectRegistry, "list", lambda self: [project])
        monkeypatch.setattr("beeverforge.factory.resolve_box_image",
                            lambda *_a, **_kw: "beeverforge-python")
        monkeypatch.setenv(FLOOR, str(floor))
        monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
        client = _Engine(running=running)
        monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                            lambda: _AsyncReturns(client))
        return client
    return _set


class _Handle:
    result_run_id = "run-1"

    async def result(self):
        return SimpleNamespace(model_dump_json=lambda indent=2: "{}")


class _CommandLineEngine(_FakeTemporalClient):
    async def start_workflow(self, workflow_type, params, *, id, task_queue, **_kw):  # noqa: A002
        await super().start_workflow(workflow_type, params, id=id, task_queue=task_queue)
        return _Handle()


@pytest.fixture
def command_line(monkeypatch):
    """`python -m beeverforge.runtime.temporal.starter acme <argv>`, its engine listing `running`,
    a floor of `floor`."""
    from beeverforge.runtime.temporal import starter

    def _set(running: list[str], *, argv: list[str], lane: int | None = None, floor: int = 3):
        project = _project(name="acme", lane=lane)
        registry = SimpleNamespace(get=lambda name: project, list=lambda: [project])
        monkeypatch.setattr(starter, "ProjectRegistry", lambda: registry)
        monkeypatch.setattr(starter, "resolve_box_image", lambda *_a, **_kw: "beeverforge-python")
        monkeypatch.setattr(starter, "shared_board", lambda project: False)
        monkeypatch.setattr(starter, "load_dotenv", lambda *_a, **_kw: None)
        monkeypatch.setenv(FLOOR, str(floor))
        client = _CommandLineEngine(running=running)
        monkeypatch.setattr(starter, "connect_at_birth", lambda: _AsyncReturns(client))
        monkeypatch.setattr("sys.argv", ["starter", "acme", *argv])
        return client
    return _set


@pytest.fixture
def spawned(monkeypatch, tmp_path):
    """The detached `beeverforge run`, spied: what `start` without `durable` would have spawned."""
    import subprocess

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    argvs: list = []
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **_kw: argvs.append(argv))
    return argvs
