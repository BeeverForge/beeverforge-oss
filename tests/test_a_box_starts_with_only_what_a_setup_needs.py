"""The box starts with the capabilities a set-up needs and no way to gain others, unless the
operator's registry asks for Docker's own defaults (`box.privileges: docker`)."""

from __future__ import annotations

import os

import pytest
import test_onboarding_firstrun as rehearsal
import test_the_builder_mends_a_workspace_it_cannot_prepare as mending
import test_the_readiness_check_runs_the_restore as readiness
import test_walking_skeleton as skeleton

import beeverforge.adapters.sandbox.container as container
from beeverforge import box_prove, factory
from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.contracts.manifest import Manifest
from beeverforge.contracts.project import BoxConfig, Project, ProviderRef
from beeverforge.onboarding import firstrun

repo = skeleton.repo
IMAGE = "registry.example/ci:1"
KEPT = {"CHOWN", "DAC_OVERRIDE", "FOWNER", "KILL", "SETGID", "SETUID", "NET_BIND_SERVICE"}


@pytest.fixture(autouse=True)
def _a_deployment(monkeypatch, tmp_path):
    monkeypatch.delenv("BEEVERFORGE_TOOLBOX_VOLUME", raising=False)
    monkeypatch.delenv("BEEVERFORGE_WORK_DIR", raising=False)
    monkeypatch.delenv("BEEVERFORGE_BOX_CA_FILE", raising=False)
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path / "proofs"))
    # The proof runs a command in the box it started. A `docker` that answers stands in for the
    # client, which the box a job's own tests run in does not have.
    client = tmp_path / "client" / "docker"
    client.parent.mkdir()
    client.write_text("#!/bin/sh\nexit 0\n")
    client.chmod(0o755)
    monkeypatch.setenv("PATH", f"{client.parent}{os.pathsep}{os.environ['PATH']}")


@pytest.fixture
def started(monkeypatch) -> list[list[str]]:
    """Every command handed to the daemon, answered as a daemon with no leftover box would."""
    asked: list[list[str]] = []

    def host(argv, timeout=container._HOST_TIMEOUT, env=None):
        asked.append(list(argv))
        return (1 if argv[:2] == ["docker", "inspect"] else 0), ""

    monkeypatch.setattr(container, "_host", host)
    monkeypatch.setattr(container, "_materialize_workspace", lambda **_kw: None)
    return asked


def _project(repo, privileges) -> Project:
    return Project(name="acme", repo_path=str(repo),
                   tracker=ProviderRef(kind="github", repo="acme/widgets"),
                   forge=ProviderRef(kind="github", repo="acme/widgets"),
                   box=BoxConfig(image=IMAGE, privileges=privileges))


def _a_job(project, repo, monkeypatch):
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_kw: repo)
    monkeypatch.setattr("beeverforge.loader.load_manifest",
                        lambda *_a, **_kw: Manifest(validate={"test": "true"}))
    box = factory.build_runner(project, "#1", sandbox="container", image=IMAGE,
                               review=False).sandbox
    box.prepare(repo_path=repo, base_branch="main", branch="beeverforge/1")


def _a_proof(project, repo, _monkeypatch):
    with box_prove.box_probes(project, IMAGE, repo_path=repo,
                              manifest=Manifest(version=1, base_branch="main"), key="acme",
                              sandbox="container", start_from="main") as probes:
        probes.run_in_box("true")


def _a_rehearsal(project, repo, _monkeypatch):
    firstrun.probes_for(project).build_box().prepare(
        repo_path=repo, base_branch="main", branch="beeverforge/1")


def _values(run: list[str], flag: str) -> list[str]:
    return [run[i + 1] for i, word in enumerate(run) if word == flag]


def _the_run(asked: list[list[str]]) -> list[str]:
    [run] = [a for a in asked if a[:3] == ["docker", "run", "-d"]]
    return run


DOORS = pytest.mark.parametrize("door", [_a_job, _a_proof, _a_rehearsal],
                                ids=["job", "proof", "rehearsal"])


@DOORS
@pytest.mark.parametrize("privileges", [None, "reduced"])
def test_the_box_keeps_only_what_a_setup_needs(door, privileges, repo, started, monkeypatch):
    door(_project(repo, privileges), repo, monkeypatch)
    run = _the_run(started)
    assert _values(run, "--cap-drop") == ["ALL"]
    assert set(_values(run, "--cap-add")) == KEPT
    assert _values(run, "--security-opt") == ["no-new-privileges"]
    assert run.index("--security-opt") < run.index(IMAGE), "a flag of docker's, not of the image"


@DOORS
def test_docker_in_the_registry_is_dockers_own_defaults(door, repo, started, monkeypatch):
    door(_project(repo, "docker"), repo, monkeypatch)
    run = _the_run(started)
    assert not {"--cap-drop", "--cap-add", "--security-opt", "--privileged"} & set(run)


@pytest.mark.parametrize("written", ["Docker", "privileged", False])
def test_a_value_that_is_neither_loads_the_project_and_is_refused_by_the_box(written, repo):
    project = _project(repo, written)
    with pytest.raises(ValueError, match="box.privileges"):
        container.ContainerSandbox(**factory.box_knobs(project), image=IMAGE)


# ── a set-up that is refused a privilege names the switch ───────────────────────────────────────

#: What `sudo` prints in a box that starts as this one does.
SUDO_REFUSED = ('sudo: The "no new privileges" flag is set, which prevents sudo from running as '
                "root.")
KERNEL_REFUSED = "mknod: /dev/x: Operation not permitted"
SWITCH = "privileges=docker"


def _prove(out: str, **given):
    return box_prove.prove("shop", "img", readiness._probes(
        setup_commands=lambda: ["sudo apt-get update"],
        run_in_box=lambda cmd: (1, out) if cmd.startswith("sudo") else (0, ""), **given))


def _proved(out: str, few: bool = True) -> str:
    return next(f for f in _prove(out, honours_image=few).findings if f.check == "setup").remedy


def _rehearsed(out: str, few: bool = True) -> str:
    box = rehearsal.FakeBox(setup_rc=1)
    box.privileges = "reduced" if few else "docker"
    run = box.run
    box.run = lambda **kw: (1, out) if "pip install" in kw["command"] else run(**kw)
    probes, _ = rehearsal._probes(box=box, reviewer=rehearsal.FakeReviewer())
    ran = firstrun.rehearse(probes, consent=rehearsal.APPROVED)
    return next(s for s in ran.stages if s.name == "setup").remedy


@pytest.mark.parametrize("door", [_proved, _rehearsed], ids=["the proof", "the rehearsal"])
def test_a_setup_that_is_refused_a_privilege_is_told_of_the_switch_before_the_usual_causes(door):
    usual = door("npm error code EINTEGRITY")

    assert SWITCH not in usual
    for refused in (SUDO_REFUSED, KERNEL_REFUSED):
        switch, _, rest = door(refused).partition(". Otherwise, ")
        assert SWITCH in switch and rest == usual
        assert door(refused, few=False) == usual, "a box that started with them all"


def test_the_line_that_says_why_the_pickup_is_held_names_the_whole_command():
    assert SWITCH in box_prove._the_failure_said(_prove(SUDO_REFUSED, honours_image=True), "prove")


@pytest.mark.parametrize("out,turns", [(SUDO_REFUSED, []), (KERNEL_REFUSED, ["repair"])])
def test_a_job_whose_setup_is_refused_a_privilege_names_it_and_sudo_spends_no_builder_turn(
        out, turns, repo, tmp_path):
    agent, box = mending.Builder(), WorktreeSandbox(root=tmp_path / "ws")
    box.privileges = "reduced"

    _runner, result = mending._job(repo, tmp_path, agent, sandbox=box,
                                   setup=(f"echo '{out}'; exit 1",))

    assert agent.order == turns and SWITCH in result.note
