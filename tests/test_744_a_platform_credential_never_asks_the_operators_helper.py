"""A host git call made with the platform's own forge credential never asks the operator's
credential helper (#744).

THE DEFECT. On macOS the Command Line Tools' system gitconfig sets `credential.helper=osxkeychain`.
The repo cache's clone and fetch, and the boxes' forge fetches, carry the deployment's token in the
URL (or through `url.<credentialed>.insteadOf`) with the person's system and user config in effect,
so git asked that helper to `store` the token after a call that authenticated, `erase` it after one
that did not, and `get` one the deployment never chose. `GIT_TERMINAL_PROMPT=0` (#45) stops a
prompt; it does not stop a configured helper from being asked.

HOW IT IS MEASURED. A recording helper in a temp global config (`credential.helper = !sh <script>`)
appends the action git asks of it to a file. A loopback https forge answers 401 to everything, so a
credentialed call has git reject the URL's credential, which asks every helper to `erase` it: on the
base the record holds `erase`, and with the helper list cleared it stays empty. A second forge
serves a ref advertisement once a credential is shown, so the call authenticates and git asks every
helper to `store` the token: the issue's own case, measured the same way. The ambient push
(the person's own credential, no forge URL) keeps the person's helper, so git asks it to `get`.
"""

from __future__ import annotations

import base64
import contextlib
import http.server
import os
import subprocess
from pathlib import Path

import pytest

from tests import the_git_bed
from tests.a_box_without_a_daemon import BOX_NAME, a_docker_that_runs_here
from tests.test_every_source_is_mounted import _certificate

git_bed = the_git_bed.git_bed

SECRET = "s3cr3t-744"
#: what every box step says when the forge refused its fetch, and nothing else failed first
REFUSED = "Authentication failed for 'https://127.0.0.1:"


@pytest.fixture
def helper(tmp_path, monkeypatch) -> Path:
    """A credential helper in a temp global config that records every action git asks of it. The
    suite's own global config is included, so the bed's commits keep their identity."""
    record = tmp_path / "helper-record"
    record.write_text("")
    script = tmp_path / "recording-helper.sh"
    script.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$1\" >> '{record}'\ncat >/dev/null\n")
    config = tmp_path / "operator-gitconfig"
    suites = os.environ.get("GIT_CONFIG_GLOBAL", "")
    config.write_text((f"[include]\n\tpath = {suites}\n" if suites else "")
                      + f"[credential]\n\thelper = !sh '{script}'\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "credential.helper")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"!sh '{script}'")
    # …and every one of those git calls is handed its sign-in by its environment
    with handed_by_its_environment(tmp_path / "started", monkeypatch):
        yield record


@contextlib.contextmanager
def handed_by_its_environment(started: Path, monkeypatch):
    """Every git call made meanwhile is handed its sign-in by its environment: read off git's own
    trace, kept in `started`."""
    monkeypatch.setenv("GIT_TRACE2_EVENT", str(started))
    monkeypatch.setenv("GIT_TRACE2_REDACT", "0")
    yield
    said = started.read_text(encoding="utf-8") if started.exists() else ""
    encoded = base64.b64encode(f"x-access-token:{SECRET}".encode()).decode()
    assert SECRET not in said and encoded not in said, \
        "git is handed its sign-in by its environment (`gitcredential.signed`)"


def untraced() -> dict[str, str]:
    """The environment of a control, which is not the platform's call."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_TRACE2")}


def _pkt(line: str) -> bytes:
    return f"{len(line) + 4:04x}{line}".encode()


#: The ref advertisement of a repository whose HEAD is `main`, as a smart-HTTP forge serves it.
_ADVERTISED = (_pkt("# service=git-upload-pack\n") + b"0000"
               + _pkt(f"{'a' * 40} HEAD\0symref=HEAD:refs/heads/main\n")
               + _pkt(f"{'a' * 40} refs/heads/main\n") + b"0000")


class _Refuses(http.server.BaseHTTPRequestHandler):
    """401 to every request, so git rejects the URL's credential and asks helpers to `erase` it."""

    def _no(self) -> None:
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="forge"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST = _no

    def log_message(self, *args) -> None:
        return


class _Accepts(_Refuses):
    """401 until a credential is shown, then the advertisement: the call authenticates, so git
    asks helpers to `store` the credential that worked."""

    def do_GET(self) -> None:
        if not self.headers.get("Authorization"):
            self._no()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/x-git-upload-pack-advertisement")
        self.send_header("Content-Length", str(len(_ADVERTISED)))
        self.end_headers()
        self.wfile.write(_ADVERTISED)


def _serve(handler, tmp_path, monkeypatch):
    """A loopback https forge answering with `handler`; yields its port."""
    import ssl
    import threading

    cert, key = _certificate(tmp_path)
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file:https")
    monkeypatch.setenv("GIT_SSL_CAINFO", str(cert))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    server = http.server.HTTPServer(("127.0.0.1", 0), handler)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def forge(tmp_path, monkeypatch):
    """A loopback https forge that answers 401 to every request; yields its port."""
    yield from _serve(_Refuses, tmp_path, monkeypatch)


@pytest.fixture
def accepting_forge(tmp_path, monkeypatch):
    """A loopback https forge that serves a ref advertisement to a credentialed request."""
    yield from _serve(_Accepts, tmp_path, monkeypatch)


def _credentialed(port: int) -> str:
    return f"https://x-access-token:{SECRET}@127.0.0.1:{port}/o/r.git"


def _asked(record: Path) -> list[str]:
    return record.read_text().split()


def _git(where: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True,
                          check=False, env=untraced())
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


# ── the environment entries ─────────────────────────────────────────────────────────────────────

def test_a_deployments_own_config_entries_are_kept_beside_the_cleared_helper(monkeypatch,
                                                                              tmp_path):
    from beeverforge.runtime import repo_cache

    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "beeverforge.probe")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "kept")
    url = "https://x-access-token:s@127.0.0.1:1/o/r.git"

    public, env = repo_cache._credential_env(url)

    assert public == "https://127.0.0.1:1/o/r.git"
    # the environment the call runs in still holds the deployment's entry 0, as it was
    run = {**os.environ, **env}
    assert (run["GIT_CONFIG_KEY_0"], run["GIT_CONFIG_VALUE_0"]) == ("beeverforge.probe", "kept")
    assert (env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_VALUE_1"]) == ("credential.helper", "")
    assert env["GIT_CONFIG_COUNT"] == "5"
    # and git reads them so: the deployment's key, and a helper list holding only the empty reset
    probe = subprocess.run(["git", "config", "--get", "beeverforge.probe"], cwd=tmp_path,
                           capture_output=True, text=True, env=run, check=False)
    assert probe.stdout == "kept\n"
    helpers = subprocess.run(["git", "config", "--get-all", "credential.helper"], cwd=tmp_path,
                             capture_output=True, text=True, env=run, check=False)
    assert helpers.stdout == "\n"


# ── the repo cache ──────────────────────────────────────────────────────────────────────────────

def test_a_credentialed_sparse_sync_never_asks_the_operators_helper(helper, forge, tmp_path):
    from beeverforge.runtime.repo_cache import SparseRepoCache

    SparseRepoCache(tmp_path / "cache").sync("p", _credentialed(forge), "main")

    assert _asked(helper) == []


def test_a_credentialed_clone_through_the_repo_cache_never_asks_the_operators_helper(
        helper, forge, tmp_path):
    from beeverforge.runtime.repo_cache import RepoCache

    assert RepoCache(tmp_path / "cache").sync("p", _credentialed(forge), base_branch="main") is None

    assert _asked(helper) == []


def test_a_credentialed_fetch_through_the_repo_cache_never_asks_the_operators_helper(
        helper, forge, tmp_path, git_bed):
    from beeverforge.runtime.repo_cache import RepoCache

    master = the_git_bed.a_card_repository(git_bed, tmp_path / "master")

    assert RepoCache._reset(master, "main", _credentialed(forge)) is False
    assert _asked(helper) == []


def test_the_remotes_head_asked_with_a_credential_never_asks_the_operators_helper(helper, forge):
    from beeverforge.runtime.repo_cache import remote_default_branch

    assert remote_default_branch(_credentialed(forge)) == ""
    assert _asked(helper) == []


def test_a_call_that_authenticates_never_asks_the_operators_helper_to_store_the_token(
        helper, accepting_forge, tmp_path):
    """The issue's own case: the call succeeds with the deployment's token, which is when git asks
    every helper to `store` it."""
    from beeverforge.runtime.repo_cache import remote_default_branch

    url = _credentialed(accepting_forge)
    # the forge does make git store the token: the same call, with the person's config in effect
    _git(tmp_path, "ls-remote", "--symref", url, "HEAD")
    assert "store" in _asked(helper)
    helper.write_text("")

    assert remote_default_branch(url) == "main"
    assert _asked(helper) == []


# ── the boxes ───────────────────────────────────────────────────────────────────────────────────

def test_the_worktree_boxs_forge_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                        git_bed):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    box = WorktreeSandbox(root=tmp_path / "boxes")

    with pytest.raises(RuntimeError, match=REFUSED):
        box.prepare(repo_path=repo, base_branch="main", branch="sdlc/1",
                    remote_url=_credentialed(forge))
    assert _asked(helper) == []


def test_the_worktree_boxs_resume_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                         git_bed):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    box = WorktreeSandbox(root=tmp_path / "boxes")

    with pytest.raises(RuntimeError, match=REFUSED):
        box.prepare(repo_path=repo, base_branch="main", branch=the_git_bed.CARD_BRANCH,
                    checkout_existing=True, remote_url=_credentialed(forge))
    assert _asked(helper) == []


def test_the_worktree_boxs_review_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                         git_bed):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    box = WorktreeSandbox(root=tmp_path / "boxes")

    with pytest.raises(RuntimeError, match=REFUSED):
        box.prepare_tip(repo_path=repo, base_branch="main", branch=the_git_bed.CARD_BRANCH,
                        remote_url=_credentialed(forge))
    assert _asked(helper) == []


def test_the_worktree_boxs_rebase_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                         git_bed):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    box = WorktreeSandbox(root=tmp_path / "boxes")
    ws = box.prepare(repo_path=repo, base_branch="main", branch="sdlc/1")

    with pytest.raises(RuntimeError, match=REFUSED):
        box.rebase_onto_base(workspace=ws, base="main", remote_url=_credentialed(forge))
    assert _asked(helper) == []


def test_the_container_boxs_branch_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                          git_bed):
    from beeverforge.adapters.sandbox import container

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")

    with pytest.raises(RuntimeError, match=REFUSED):
        container._materialize_workspace(repo_path=repo, host_clone=tmp_path / "clone",
                                         base_branch="main", branch=the_git_bed.CARD_BRANCH,
                                         checkout_existing=True, remote_url=_credentialed(forge))
    assert _asked(helper) == []


def test_the_container_boxs_forge_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                         git_bed):
    from beeverforge.adapters.sandbox import container

    clone = the_git_bed.a_card_repository(git_bed, tmp_path / "clone")

    with pytest.raises(RuntimeError, match=REFUSED):
        container._read_the_forges_base(clone, "main", _credentialed(forge))
    assert _asked(helper) == []


def test_the_container_boxs_rebase_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                          git_bed):
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.container import ContainerSandbox

    clone = the_git_bed.a_card_repository(git_bed, tmp_path / "clone")
    box = ContainerSandbox(image="img", project="p")
    # what `prepare` leaves, without a container
    box._container, box._host_clone, box._repo_path = BOX_NAME, clone, clone
    ws = Workspace(path=clone, branch=the_git_bed.CARD_BRANCH, base_branch="main")

    with (a_docker_that_runs_here(tmp_path, clone),
          pytest.raises(RuntimeError, match=REFUSED)):
        box.rebase_onto_base(workspace=ws, base="main", remote_url=_credentialed(forge))
    assert _asked(helper) == []


# ── the ambient push and the ambient rebase keep the person's helper ────────────────────────────

def test_the_container_boxs_rebase_on_a_persons_origin_still_asks_their_own_helper(
        helper, forge, tmp_path, git_bed):
    """An address that names its user and nothing more, as a forge prints one to copy."""
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.container import ContainerSandbox

    clone = the_git_bed.a_card_repository(git_bed, tmp_path / "clone")
    _git(clone, "remote", "add", "origin", f"https://someone@127.0.0.1:{forge}/o/r.git")
    box = ContainerSandbox(image="img", project="p")
    box._container, box._host_clone, box._repo_path = BOX_NAME, clone, clone

    with (a_docker_that_runs_here(tmp_path, clone),
          pytest.raises(RuntimeError, match="fetch failed")):
        box.rebase_onto_base(workspace=Workspace(path=clone, branch=the_git_bed.CARD_BRANCH,
                                                 base_branch="main"), base="main")
    assert "get" in _asked(helper)


def test_the_ambient_push_still_asks_the_persons_own_helper(helper, forge, tmp_path, git_bed):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    _git(repo, "remote", "add", "origin", f"https://127.0.0.1:{forge}/o/r.git")
    box = WorktreeSandbox(root=tmp_path / "boxes")
    ws = box.prepare(repo_path=repo, base_branch="main", branch="sdlc/1")
    (ws.path / "app.py").write_text("WORK = 744\n")
    _git(ws.path, "add", "-A")
    _git(ws.path, "commit", "-qm", "the pass's work")

    with pytest.raises(RuntimeError, match="push failed"):
        box.publish_branch(workspace=ws)
    assert "get" in _asked(helper)
