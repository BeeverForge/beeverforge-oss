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
base the record holds `erase`, and with the helper list cleared it stays empty. The ambient push
(the person's own credential, no forge URL) keeps the person's helper, so git asks it to `get`.
"""

from __future__ import annotations

import http.server
import os
import subprocess
from pathlib import Path

import pytest

from tests import the_git_bed
from tests.test_every_source_is_mounted import _certificate

git_bed = the_git_bed.git_bed

SECRET = "s3cr3t-744"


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
    return record


@pytest.fixture
def forge(tmp_path, monkeypatch):
    """A loopback https forge that answers 401 to every request; yields its port."""
    import ssl
    import threading

    class Refuses(http.server.BaseHTTPRequestHandler):
        def _no(self) -> None:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="forge"')
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = _no

        def log_message(self, *args) -> None:
            return

    cert, key = _certificate(tmp_path)
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file:https")
    monkeypatch.setenv("GIT_SSL_CAINFO", str(cert))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    server = http.server.HTTPServer(("127.0.0.1", 0), Refuses)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def _credentialed(port: int) -> str:
    return f"https://x-access-token:{SECRET}@127.0.0.1:{port}/o/r.git"


def _asked(record: Path) -> list[str]:
    return record.read_text().split()


def _git(where: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True,
                          check=False)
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
    assert env.get("GIT_CONFIG_KEY_0", "beeverforge.probe") == "beeverforge.probe"
    assert env.get("GIT_CONFIG_VALUE_0", "kept") == "kept"
    assert env["GIT_CONFIG_KEY_1"] == f"url.{url}.insteadOf"
    assert env["GIT_CONFIG_VALUE_1"] == public
    assert env.get("GIT_CONFIG_KEY_2") == "credential.helper"
    assert env.get("GIT_CONFIG_VALUE_2") == ""
    assert env["GIT_CONFIG_COUNT"] == "3"
    # and git reads them so: the deployment's key, and a helper list holding only the empty reset
    run = {**os.environ, **env}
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


# ── the boxes ───────────────────────────────────────────────────────────────────────────────────

def test_the_worktree_boxs_forge_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                        git_bed):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    box = WorktreeSandbox(root=tmp_path / "boxes")

    with pytest.raises(RuntimeError):
        box.prepare(repo_path=repo, base_branch="main", branch="sdlc/1",
                    remote_url=_credentialed(forge))
    assert _asked(helper) == []


def test_the_worktree_boxs_resume_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                         git_bed):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    box = WorktreeSandbox(root=tmp_path / "boxes")

    with pytest.raises(RuntimeError):
        box.prepare(repo_path=repo, base_branch="main", branch=the_git_bed.CARD_BRANCH,
                    checkout_existing=True, remote_url=_credentialed(forge))
    assert _asked(helper) == []


def test_the_worktree_boxs_review_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                         git_bed):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    box = WorktreeSandbox(root=tmp_path / "boxes")

    with pytest.raises(RuntimeError):
        box.prepare_tip(repo_path=repo, base_branch="main", branch=the_git_bed.CARD_BRANCH,
                        remote_url=_credentialed(forge))
    assert _asked(helper) == []


def test_the_worktree_boxs_rebase_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                         git_bed):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    box = WorktreeSandbox(root=tmp_path / "boxes")
    ws = box.prepare(repo_path=repo, base_branch="main", branch="sdlc/1")

    with pytest.raises(RuntimeError):
        box.rebase_onto_base(workspace=ws, base="main", remote_url=_credentialed(forge))
    assert _asked(helper) == []


def test_the_container_boxs_branch_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                          git_bed):
    from beeverforge.adapters.sandbox import container

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")

    with pytest.raises(RuntimeError):
        container._materialize_workspace(repo_path=repo, host_clone=tmp_path / "clone",
                                         base_branch="main", branch=the_git_bed.CARD_BRANCH,
                                         checkout_existing=True, remote_url=_credentialed(forge))
    assert _asked(helper) == []


def test_the_container_boxs_forge_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                         git_bed):
    from beeverforge.adapters.sandbox import container

    clone = the_git_bed.a_card_repository(git_bed, tmp_path / "clone")

    with pytest.raises(RuntimeError):
        container._read_the_forges_base(clone, "main", _credentialed(forge))
    assert _asked(helper) == []


def test_the_container_boxs_rebase_fetch_never_asks_the_operators_helper(helper, forge, tmp_path,
                                                                          git_bed):
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.container import ContainerSandbox

    clone = the_git_bed.a_card_repository(git_bed, tmp_path / "clone")
    box = ContainerSandbox(image="img", project="p")
    box._host_clone, box._repo_path = clone, clone   # what `prepare` leaves, without a container

    with pytest.raises(RuntimeError):
        box.rebase_onto_base(workspace=Workspace(path=clone, branch="sdlc/1", base_branch="main"),
                             base="main", remote_url=_credentialed(forge))
    assert _asked(helper) == []


# ── the ambient push keeps the person's helper ──────────────────────────────────────────────────

def test_the_ambient_push_still_asks_the_persons_own_helper(helper, forge, tmp_path, git_bed):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    _git(repo, "remote", "add", "origin", f"https://127.0.0.1:{forge}/o/r.git")
    box = WorktreeSandbox(root=tmp_path / "boxes")
    ws = box.prepare(repo_path=repo, base_branch="main", branch="sdlc/1")
    (ws.path / "app.py").write_text("WORK = 744\n")
    _git(ws.path, "add", "-A")
    _git(ws.path, "commit", "-qm", "the pass's work")

    with pytest.raises(RuntimeError):
        box.publish_branch(workspace=ws)
    assert "get" in _asked(helper)
