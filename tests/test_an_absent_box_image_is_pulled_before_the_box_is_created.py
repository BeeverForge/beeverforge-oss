"""An image the daemon does not hold is pulled in a step of its own, with or without a pull
credential, under the pull's own limit — not inside `docker run`'s 120 s."""

from __future__ import annotations

import subprocess

import pytest

import beeverforge.adapters.sandbox.container as container
import beeverforge.adapters.sandbox.pull as pulling
from beeverforge.adapters.sandbox.base import DaemonTimedOut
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


#: More than 300 characters, less than `SAID_MAX`: quoted whole, first line and last.
LONG = "\n".join(["FIRST: a layer was refused", *["still pulling a layer"] * 40, "LAST: denied"])


def _a_docker_that_says(monkeypatch, said: str = "", *, hang: bool = False):
    """The docker client itself, for the pull with a credential and the one without."""
    def run(argv, timeout=None, **kw):
        if argv[:3] == ["docker", "image", "inspect"]:
            return subprocess.CompletedProcess(argv, 1, "", "")
        if hang:
            raise subprocess.TimeoutExpired(argv, timeout)
        return subprocess.CompletedProcess(argv, 1, "", said)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(pulling.pull, "__kwdefaults__", {**pulling.pull.__kwdefaults__, "run": run})
    monkeypatch.setattr("beeverforge.adapters.credential_store.registry.resolve",
                        lambda reference: "fictitious-secret")


def _refused(credential) -> Exception:
    with pytest.raises(RuntimeError) as stopped:
        container.ContainerSandbox(image=IMAGE, pull_credential=credential)._pull_if_absent()
    return stopped.value


@pytest.mark.parametrize("credential", [None, CREDENTIAL])
def test_a_refused_pull_quotes_the_daemon_and_says_what_to_do(monkeypatch, credential):
    _a_docker_that_says(monkeypatch, LONG)
    message = str(_refused(credential))
    assert "FIRST: a layer was refused" in message and "LAST: denied" in message
    assert IMAGE in message and "did not finish" in message and "then resume" in message
    assert ("file:registry" in message) == (credential is not None)
    assert "check that the daemon answers" in message

    _a_docker_that_says(monkeypatch, "\n".join(["a layer"] * 5000 + ["LAST: denied"]))
    message = str(_refused(credential))
    assert "LAST: denied" in message and len(message) < container.SAID_MAX + 1000


@pytest.mark.parametrize("credential", [None, CREDENTIAL])
def test_a_refused_pull_quotes_no_credential_the_client_printed(monkeypatch, credential):
    said = "denied by https://ci-bot:hunter2@proxy.example/v2/"
    if credential is not None:
        said += "\nlogin fictitious-secret was refused"
    _a_docker_that_says(monkeypatch, said)
    message = str(_refused(credential))
    assert "denied by https://***@proxy.example/v2/" in message
    assert "hunter2" not in message and "fictitious-secret" not in message
    assert ("login *** was refused" in message) == (credential is not None)


@pytest.mark.parametrize("credential", [None, CREDENTIAL])
def test_a_pull_that_runs_out_of_time_holds_the_job_as_any_slow_start_does(
        monkeypatch, credential):
    """`DaemonTimedOut` is what the machine parks the job on, with the sentence: a plain error
    would be tried again, each time for the whole limit."""
    _a_docker_that_says(monkeypatch, hang=True)
    stopped = _refused(credential)
    assert isinstance(stopped, DaemonTimedOut)
    assert f"{container._PULL_TIMEOUT} s" in str(stopped)
    assert f"docker pull {IMAGE}" in str(stopped) and "then resume" in str(stopped)


@pytest.mark.parametrize("credential", [None, CREDENTIAL])
def test_a_missing_docker_client_is_said_by_name(monkeypatch, credential):
    def absent(argv, **kw):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(subprocess, "run", absent)
    assert "docker is not installed" in str(_refused(credential))
