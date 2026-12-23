"""A project can ask that its `setup:` starts from an environment that holds no package.

WHAT WENT WRONG. The box image carries a Python with the platform's own packages in it. A project
whose requirements name no version kept the copy the image carries, its pipeline installed the
newest, and a gate was red in the box on a correct file: the builder took the correct line out to
pass it, and the forge then failed for the line that was missing.

THE TWO HALVES BELOW. A project that asks (`setup_environment: clean`) has every command of its box
run in an environment of its own; one that does not ask runs exactly as it always did, and `box
prove` tells it what the image carries — held by nothing.

The "image" here is a Python environment with a package of its own in it, first on PATH, as the
image's is. The box is the real worktree box on a real repository.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.box_prove import _hash_commands, prove
from beeverforge.contracts import AcceptanceCriterion, Manifest, Ticket
from beeverforge.orchestrator import clean_environment as env
from beeverforge.orchestrator.setup_failure import SetupFailed
from tests import the_git_bed
from tests.test_box_prove import _probes
from tests.test_walking_skeleton import FakeTracker, _runner

git_bed = the_git_bed.git_bed

CARRIED = "carried-by-the-image"
IMPORTS = 'python3 -c "import carried_by_the_image"'


def _a_ticket() -> Ticket:
    return Ticket(id="#1", title="t", objective="o", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text="it works")])


@pytest.fixture
def image_python(tmp_path, monkeypatch) -> Path:
    """A Python first on PATH whose environment already holds one package, as the image's does."""
    root = tmp_path / "image"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(root)], check=True)
    site = next((root / "lib").glob("python*/site-packages"))
    (site / "carried_by_the_image.py").write_text("")
    info = site / "carried_by_the_image-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {CARRIED}\nVersion: 1.0\n")
    monkeypatch.setenv("PATH", f"{root / 'bin'}:{os.environ['PATH']}")
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    return root


@pytest.fixture
def a_box(git_bed, tmp_path, image_python):
    repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "repo", {"app.py": "x = 1\n"})
    box = WorktreeSandbox(root=tmp_path / "wt")
    ws = box.prepare(repo_path=repo, base_branch="main", branch="job/1")
    yield box, ws, repo
    box.cleanup(workspace=ws)


def _job(repo: Path, tmp_path: Path, box, **manifest):
    runner = _runner(repo, FakeTracker(_a_ticket()), Manifest(validate={"test": "true"}, **manifest),
                     tmp_path, sandbox=box)
    return runner


# ═══ the box ════════════════════════════════════════════════════════════════════════════════════

def test_a_project_that_does_not_ask_keeps_the_image_s_own_environment(a_box, tmp_path):
    box, ws, repo = a_box
    _job(repo, tmp_path, box, setup=[IMPORTS])._run_setup(_a_ticket(), ws)  # noqa: SLF001
    assert box.run(workspace=ws, command=IMPORTS, timeout=60)[0] == 0
    assert box.prologue == ""


def test_a_project_that_asks_starts_its_setup_from_nothing(a_box, tmp_path):
    """Every later command too: the gates and the builder's own run in the same environment."""
    box, ws, repo = a_box
    with pytest.raises(SetupFailed):
        _job(repo, tmp_path, box, setup=[IMPORTS],
             setup_environment="clean")._run_setup(_a_ticket(), ws)  # noqa: SLF001
    assert box.run(workspace=ws, command=IMPORTS, timeout=60)[0] != 0
    assert env.packages(*box.run(workspace=ws, command=env.LIST, timeout=60)) == []


def test_the_clean_environment_is_in_no_commit_and_is_made_anew(a_box, tmp_path):
    box, ws, _ = a_box
    assert env.enter(box, ws) == (0, "")
    box.run(workspace=ws, command='touch "$VIRTUAL_ENV/left-by-the-first"', timeout=60)
    assert box.run(workspace=ws, command="git status --porcelain --ignored", timeout=60)[1] == ""
    assert env.enter(box, ws) == (0, "")
    assert box.run(workspace=ws, command='ls "$VIRTUAL_ENV"', timeout=60)[1].find("left-by") < 0


def test_an_environment_that_cannot_be_made_stops_the_job_and_leaves_the_box_as_it_was(
        a_box, tmp_path, monkeypatch):
    box, ws, repo = a_box
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "python3").write_text("#!/bin/sh\necho 'ensurepip is not available'\nexit 1\n")
    (broken / "python3").chmod(0o755)
    monkeypatch.setenv("PATH", f"{broken}:{os.environ['PATH']}")
    with pytest.raises(SetupFailed, match="ensurepip is not available"):
        _job(repo, tmp_path, box, setup=["true"],
             setup_environment="clean")._run_setup(_a_ticket(), ws)  # noqa: SLF001
    assert box.prologue == ""


# ═══ what `box prove` says ══════════════════════════════════════════════════════════════════════

def _listing(cmd: str) -> tuple[int, str]:
    return (0, "holds pip 25.0\nholds webframe 0.9\n") if cmd == env.LIST else (0, "")


def _said(proof):
    return next((f for f in proof.findings if f.check == "environment"), None)


def test_a_project_that_installs_into_the_image_s_python_is_told_and_not_held():
    proof = prove("acme", "img:1", _probes(run_in_box=_listing))
    said = _said(proof)
    assert said.ok is False and said.advisory is True and "webframe 0.9" in said.message
    assert "pip 25.0" not in said.message
    assert proof.ok, "a project that works today was stopped by the new check"


@pytest.mark.parametrize("setup", [
    ["npm ci"], ["dotnet restore"], [], ["python3 -m venv .venv && .venv/bin/pip install -e ."],
    [". .venv/bin/activate && pip install -e ."], [".venv/bin/pip install -e ."]])
def test_nothing_is_said_where_nothing_installs_into_the_image_s_python(setup):
    proof = prove("acme", "img:1", _probes(run_in_box=_listing, setup_commands=lambda: setup))
    assert _said(proof) is None and proof.ok


def test_a_project_that_asks_is_proven_only_in_an_environment_that_holds_nothing():
    held: dict = {"list": "holds pip 25.0\n"}
    asks = {"setup_environment": lambda: "clean", "enter_clean": lambda: (0, ""),
            "run_in_box": lambda cmd: (0, held["list"] if cmd == env.LIST else "")}
    clean = prove("acme", "img:1", _probes(**asks))
    assert clean.ok and _said(clean).ok, _said(clean).message
    held["list"] = "holds webframe 0.9\n"
    dirty = prove("acme", "img:1", _probes(**asks))
    assert not dirty.ok and "webframe 0.9" in _said(dirty).message


@pytest.mark.parametrize("enter", [None, lambda: (1, "ensurepip is not available")])
def test_a_clean_environment_that_cannot_be_made_fails_the_proof_before_setup_runs(enter):
    ran: list[str] = []
    proof = prove("acme", "img:1", _probes(
        setup_environment=lambda: "clean", enter_clean=enter,
        run_in_box=lambda cmd: ran.append(cmd) or (0, "")))
    assert not proof.ok and _said(proof).remedy == env.REMEDY
    assert "pip install -q pytest" not in ran


def test_asking_for_it_expires_the_proof_and_not_asking_keeps_every_proof_taken_before():
    before = _hash_commands(["pip install ."], {"test": "pytest"}, {})
    assert _hash_commands(["pip install ."], {"test": "pytest"}, {}, "image") == before
    assert _hash_commands(["pip install ."], {"test": "pytest"}, {}, "clean") != before


def test_the_fingerprint_of_a_project_that_does_not_ask_is_the_one_it_always_had():
    """Written out, so a change of it is seen here and not as every project proven again."""
    assert _hash_commands(["pip install ."], {"test": "pytest"}, {}) == "2b665b208ca91301"


def test_the_container_box_puts_it_before_every_command(monkeypatch, tmp_path):
    """No daemon here: what the box hands `docker exec` is read at the one call that starts it."""
    from beeverforge.adapters.sandbox import container
    from beeverforge.adapters.sandbox.base import Workspace

    started: list[list[str]] = []

    class _Stop(Exception):
        pass

    def popen(argv, **_kw):
        started.append(argv)
        raise _Stop

    box = container.ContainerSandbox(image="img:1")
    box._container = "a-box"  # noqa: SLF001
    box.prologue = "export VIRTUAL_ENV=/e; "
    monkeypatch.setattr(container.subprocess, "Popen", popen)
    with pytest.raises(_Stop):
        box.run(workspace=Workspace(path=tmp_path, branch="b", base_branch="main"),
                command="pytest", timeout=5)
    assert started[0][-1] == "export VIRTUAL_ENV=/e; pytest"
