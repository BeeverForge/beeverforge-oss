"""An image the daemon does not hold is pulled in a step of its own, with or without a pull
credential, under the pull's own limit — not inside `docker run`'s 120 s."""

from __future__ import annotations

import subprocess

import pytest

import beeverforge.adapters.sandbox.container as container
import beeverforge.adapters.sandbox.pull as pulling
from beeverforge.adapters.sandbox.pull import PullCredential

IMAGE = "registry.example/sandbox:9"
CREDENTIAL = PullCredential("file:registry", "ci-bot")


class _Daemon:
    def __init__(self, holds: bool, pull_rc: int = 0, hang: bool = False) -> None:
        self.holds, self.pull_rc, self.hang = holds, pull_rc, hang
        self.calls: list[tuple[list[str], int]] = []

    def __call__(self, argv, timeout=container._HOST_TIMEOUT, env=None):
        self.calls.append((list(argv), timeout))
        if argv[:3] == ["docker", "image", "inspect"]:
            return (0 if self.holds else 1), ""
        if self.hang:
            raise subprocess.TimeoutExpired(argv, timeout)
        return self.pull_rc, "denied" if self.pull_rc else ""

    def pulls(self):
        return [c for c in self.calls if "pull" in c[0]]


@pytest.fixture
def credentialed_pulls(monkeypatch):
    seen: list[dict] = []

    def fake(image, cred, *, timeout=900, **kw):
        seen.append({"image": image, "timeout": timeout})
        return True, ""

    monkeypatch.setattr(pulling, "pull", fake)
    return seen


def test_an_absent_image_is_pulled_on_its_own_with_no_credential_and_the_same_limit(
        monkeypatch, credentialed_pulls):
    daemon = _Daemon(holds=False)
    monkeypatch.setattr(container, "_host", daemon)
    container.ContainerSandbox(image=IMAGE)._pull_if_absent()
    [(argv, timeout)] = daemon.pulls()
    assert argv[-1] == IMAGE and "--config" not in argv
    container.ContainerSandbox(image=IMAGE, pull_credential=CREDENTIAL)._pull_if_absent()
    assert timeout == credentialed_pulls[0]["timeout"] > container._HOST_TIMEOUT


@pytest.mark.parametrize("credential", [None, CREDENTIAL])
def test_an_image_the_daemon_holds_is_not_pulled_again(monkeypatch, credentialed_pulls,
                                                       credential):
    daemon = _Daemon(holds=True)
    monkeypatch.setattr(container, "_host", daemon)
    container.ContainerSandbox(image=IMAGE, pull_credential=credential)._pull_if_absent()
    assert daemon.pulls() == [] and credentialed_pulls == []


@pytest.mark.parametrize("fault", [{"pull_rc": 1}, {"hang": True}])
def test_a_pull_that_fails_or_runs_out_of_time_names_the_image_and_not_docker_info(
        monkeypatch, fault):
    monkeypatch.setattr(container, "_host", _Daemon(holds=False, **fault))
    with pytest.raises(RuntimeError) as stopped:
        container.ContainerSandbox(image=IMAGE)._pull_if_absent()
    message = str(stopped.value)
    assert IMAGE in message and "did not finish" in message and "docker info" not in message


def test_the_pull_through_a_timeout_in_prepare_does_not_send_the_person_to_docker_info(
        monkeypatch, tmp_path):
    monkeypatch.setattr(container, "_host", _Daemon(holds=False, hang=True))
    with pytest.raises(RuntimeError) as stopped:
        container.ContainerSandbox(image=IMAGE).prepare(
            repo_path=tmp_path, base_branch="main", branch="b")
    assert IMAGE in str(stopped.value) and "docker info" not in str(stopped.value)


def test_the_pull_without_a_credential_uses_the_docker_clients_own_login(monkeypatch):
    daemon = _Daemon(holds=False)
    monkeypatch.setattr(container, "_host", daemon)
    container.ContainerSandbox(image=IMAGE)._pull_if_absent()
    [(argv, _)] = daemon.pulls()
    assert argv[:2] == ["docker", "pull"] and "--config" not in argv
