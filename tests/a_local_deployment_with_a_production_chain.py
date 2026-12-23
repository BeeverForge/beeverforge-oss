"""A deployment that runs its jobs on this machine, with a production chain to walk (#1438).

NOT A TEST FILE, so no shard owns it ("a shard never imports a file another shard owns",
CONTRIBUTING.md, "The shard table"): the two files that walk the chain import it, the one that
calls the promotion directly (`test_a_local_box_walks_the_promotion_chain.py`) and the one that
starts the job's workflow and approves it through the panel's route
(`test_a_job_on_a_local_box_is_released_through_the_panels_route.py`).

What is real here: the registry, the local board and its tracker, the local forge, a git repository
holding the project's manifest, and an HTTP answer at the `health_url` of its one stage, `prod`.
What a test may still fake is its own business.

A MODULE USES IT BY REGISTERING THE FIXTURES, which are assignments so no import is left unused:

    git_bed = the_git_bed.git_bed
    world = a_local_deployment_with_a_production_chain.world
"""

from __future__ import annotations

import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
import yaml

from beeverforge import namespace
from tests.the_git_bed import a_repository_with_files


class Health(BaseHTTPRequestHandler):
    """The deployment's own answer at its `health_url`: 200, or 503 while `up` is False."""

    up = True

    def do_GET(self):  # noqa: N802 — the name http.server asks for
        self.send_response(200 if type(self).up else 503)
        self.end_headers()

    def log_message(self, *args):
        pass


def git(repo, *args):
    """`git` in `repo`, its stdout; for reading what the walk left (the tags)."""
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                           "-c", "commit.gpgSign=false", *args], cwd=repo, check=True,
                          capture_output=True, text=True).stdout


@pytest.fixture
def world(tmp_path, monkeypatch, git_bed):
    """A deployment: its registry and local board, the project's repository with a manifest whose
    chain is production alone (`ana` approves it), and a health endpoint that answers."""
    for name, value in {"BEEVERFORGE_BOARD_DB": "board.db", "BEEVERFORGE_REGISTRY": "reg.yaml",
                        "BEEVERFORGE_LOG_DIR": "logs", "BEEVERFORGE_STATE_DIR": "state",
                        "BEEVERFORGE_METRICS_DB": "metrics.db",
                        "BEEVERFORGE_REPO_CACHE": "cache"}.items():
        monkeypatch.setenv(name, str(tmp_path / value))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    Health.up = True
    server = ThreadingHTTPServer(("127.0.0.1", 0), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    repo = a_repository_with_files(git_bed, tmp_path / "acme", {namespace.MANIFEST: yaml.safe_dump({
        "version": 1, "base_branch": "main",
        "validate": {"test": "pytest -q", "security": "true"},
        "environments": {"prod": {"health_url": f"http://127.0.0.1:{server.server_port}/health"}},
        "prod_approvers": ["ana"],
    })})
    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(repo), language="en",
                         tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    card = build_tracker(project).create_ticket(title="a change", body="body", author="ana")
    yield SimpleNamespace(project=project, repo=repo, issue=str(card).lstrip("#"), health=Health)
    server.shutdown()
    forget_board()
