"""The box starts with the capabilities a set-up needs and no way to gain others, unless the
operator's registry asks for Docker's own defaults (`box.privileges: docker`)."""

from __future__ import annotations

import pytest
import test_walking_skeleton as skeleton

import beeverforge.adapters.sandbox.container as container
from beeverforge import box_prove, factory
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
