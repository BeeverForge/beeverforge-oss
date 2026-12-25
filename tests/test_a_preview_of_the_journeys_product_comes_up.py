"""On a REAL daemon (#29, part of #21): a change across two repositories of the journey's synthetic
product comes up as one preview — web, the booking service and its database — and the product's
pipeline deploys staging, which answers which commit it runs.

GATED like the other live preview tests: a daemon and the compose plugin, or a skip that says so.
The preview is taken through the steps its workflow calls; nothing is pulled but the two bases."""

from __future__ import annotations

import subprocess
from urllib.request import urlopen

import pytest

from beeverforge import preview
from tests import the_synthetic_product as bed
from tests.journey import product as synthetic
from tests.one_live_preview import (
    _docker_and_compose,
    explained,
    one_at_a_time,
    require_images,
)

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(not _docker_and_compose(),
                       reason="needs a Docker daemon and the compose plugin"),
    # one daemon, one test at a time (`one_live_preview`)
    pytest.mark.xdist_group("docker"),
]

IMAGES = ("python:3.12-slim", "postgres:16")


def _inside(container: str, code: str) -> str:
    done = subprocess.run(["docker", "exec", container, "python", "-c", code],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


#: a shipper books through the web front end, which passes it to the service and its database
BOOK = """
import json
from urllib.request import urlopen
def ask(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    return json.load(urlopen("http://127.0.0.1:3000" + path, data, timeout=30))
quote = ask("/api/quotes", {"shipper": "ines o'neill", "kilograms": 100})
ask("/api/quotes/accept", {"quote": quote["id"]})
ask("/api/bookings", {"quote": quote["id"], "sailing": "LIS-SSZ-01"})
print(ask("/api/bookings")[0]["shipper"], ask("/api/health")["changed"])
print(urlopen("http://127.0.0.1:3000/").read().decode())
"""


def test_a_change_across_two_repositories_comes_up_as_one_preview(tmp_path, monkeypatch):
    from beeverforge.adapters.preview.compose import ComposeRuntime
    from beeverforge.preview import steps
    from beeverforge.preview.plan import Refused

    require_images(*IMAGES)
    product = synthetic.generate(tmp_path / "scratch")
    project, token = bed.a_change_across_two_repositories(product, tmp_path, monkeypatch)
    runtime = ComposeRuntime(reach="network", panel_container="", settle_seconds=5,
                             poll_seconds=0.5, start_timeout=600)
    world = steps.World()
    cp = preview.compose_project(project.name, token)
    with one_at_a_time():
        workdir = str(tmp_path / "work" / cp)
        try:
            layout = steps.materialise(project, token, runtime=runtime, world=world)
            assert not isinstance(layout, Refused), layout.reasons
            planned = steps.plan(project, token, layout, runtime=runtime, world=world)
            assert not isinstance(planned, Refused), planned.reasons
            up = steps.up(project, token, planned, runtime=runtime, world=world)
            assert up.ok, explained(up.why, up.log_dir)

            live = preview.latest(project.name, token)
            assert live.state == preview.LIVE
            assert live.from_change == {"api": True, "web": True, "db": False}
            said = _inside(f"{cp}-web-1", BOOK)
            assert "ines o'neill api" in said, "the change to the service is not running"
            assert "Harbourline bookings, changed" in said, "the change to the page is not running"
        finally:
            runtime.down(cp, workdir)
    left = subprocess.run(["docker", "ps", "-aq", "--filter",
                           f"label=com.docker.compose.project={cp}"],
                          capture_output=True, text=True, timeout=60)
    assert not left.stdout.strip(), "the preview left containers on the daemon"


def test_staging_is_deployed_and_answers_the_commit_it_runs(tmp_path):
    require_images(*IMAGES)
    product = synthetic.generate(tmp_path / "scratch")
    with one_at_a_time():
        try:
            record = product.deploy("staging")
            assert product.running("staging") == {
                name: product.repositories[name].head()
                for name in ("harbourline", "harbourline-web")}
            with urlopen(f"{record['urls']['web']}/api/bookings", timeout=30) as answered:
                assert answered.read() == b"[]"
        finally:
            product.take_down("staging")
    assert product.record("staging") is None
    left = subprocess.run(["docker", "ps", "-aq", "--filter",
                           f"label=com.docker.compose.project={record['compose_project']}"],
                          capture_output=True, text=True, timeout=60)
    assert not left.stdout.strip(), "staging left containers on the daemon"
