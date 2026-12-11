"""The panel image the compose file pins answers, in front of the core (BeeverForge/beeverforge-panel#9).

ADR-0059 D4: a core release is tested with the panel digest its compose file names, and a core
release cut when no panel release has passed the core's tests keeps the digest the previous release
named. This module is that test. CI's integration job runs it on every pull request and every push
to `main`, and the nightly release cuts only a `main` whose CI is green, so the digest a release's
page names (`scripts/release-page-body.sh`) is a digest this module pulled and served through.

TWO HALVES.

  1. THE REGISTRY. The reference is `<tag>@sha256:<digest>`, and Docker pulls by the digest and
     reads the tag as a comment. So the digest must be the panel's MULTI-ARCH INDEX, holding
     `linux/amd64` and `linux/arm64` (one platform's manifest would make every other machine run
     it emulated, or not at all), and the tag must still name that digest, or the version a reader
     sees in the file is not the one that runs.

  2. THE SERVICE, AS THE COMPOSE FILE WRITES IT. This file's own `front-end` service, brought up by
     `docker compose` twice: first as shipped, when no container of it may start, then with the
     three rows that turn it on, when it runs beside a core still answering on a port of its own
     (which of the two holds PANEL_PORT is read from the file, by
     `test_the_new_panel_is_a_service_a_deployment_turns_on.py`, and Docker picks every port
     here). Through it: the panel's page on the deployment's host, never framed;
     every other path to the core as it was asked; a host under the preview domain to the core
     whole. Those are the image's promises (ADR-0059 D4), and they hold only if this file wires it
     to the core the way the image expects: by the core's service name, over the compose network's
     DNS, with the core's preview domain.

A STAND-IN FOR THE CORE, under the core's own service name `panel`. The core runs from the worker
image, several gigabytes that a pull request does not build, and what is under test here is the
panel's image and this file's wiring of it. The stand-in answers every request with what reached
it: the path, the Host and the X-Forwarded-Proto. It runs on `python:3.12-slim`, which the suite's
other Docker tests already need. The core's own answers through the image are
BeeverForge/beeverforge-panel's browser suite, run against a core in its CI.

Needs a Docker daemon and is skipped without one; where `TEST_REQUIRE_DOCKER` is set (CI's
integration job) it runs regardless, and fails rather than skipping.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "docker-compose.yml"
SERVICES: dict[str, dict] = yaml.safe_load(COMPOSE.read_text())["services"]

#: The new panel's service, and the core's: the name the image finds the core by.
NEW_PANEL, CORE = "front-end", "panel"
#: What the stand-in core runs on.
STAND_IN_IMAGE = "python:3.12-slim"
#: How long one image may take to pull, where this machine does not hold it yet.
PULL_WITHIN_S = 600.0
#: How long the panel's image may take to answer once its container is up.
READY_WITHIN_S = 60.0
#: A host under the preview domain the compose file gives both services, as a browser sends it.
PREVIEW_HOST = "web--acme--7.preview.localhost"

#: The stand-in core: every request answered with what reached it, as JSON. No `$` in it, because
#: Compose interpolates the override file this is written into.
STAND_IN = """
import http.server, json
class Answer(http.server.BaseHTTPRequestHandler):
    def answer(self):
        body = json.dumps({"stand_in": "core", "path": self.path,
                           "host": self.headers.get("Host"),
                           "proto": self.headers.get("X-Forwarded-Proto")}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    do_GET = do_POST = do_HEAD = answer
    def log_message(self, *args):
        pass
http.server.ThreadingHTTPServer(("0.0.0.0", 8787), Answer).serve_forever()
"""


def _docker() -> bool:
    """A Docker daemon answers. Where `TEST_REQUIRE_DOCKER` is set it answers yes regardless, so a
    CI that lost its daemon fails here instead of skipping in silence."""
    if os.environ.get("TEST_REQUIRE_DOCKER"):
        return True
    if not shutil.which("docker"):
        return False
    try:
        daemon = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                                capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return daemon.returncode == 0


pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(not _docker(), reason="needs a Docker daemon"),
    pytest.mark.xdist_group("docker"),
]


def _cannot(reason: str) -> None:
    """Skip with `reason`, or fail with it where `TEST_REQUIRE_DOCKER` says this must run."""
    if os.environ.get("TEST_REQUIRE_DOCKER"):
        pytest.fail(reason)
    pytest.skip(reason)


def _run(*argv: str, timeout: float = 120.0) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(list(argv), cwd=ROOT, capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"`{' '.join(argv[:4])} …` did not answer in {timeout:g}s") from None


def _pulled(image: str) -> None:
    """`image` on this machine, pulled in a step of its own and bounded, so a slow or unreachable
    registry is said as itself and never as a panel that did not answer."""
    if _run("docker", "image", "inspect", image, timeout=60).returncode == 0:
        return
    try:
        done = subprocess.run(["docker", "pull", image], capture_output=True, text=True,
                              timeout=PULL_WITHIN_S)
    except subprocess.TimeoutExpired:
        _cannot(f"pulling {image} took longer than {PULL_WITHIN_S:g}s")
    if done.returncode != 0:
        _cannot(f"{image} could not be pulled: {done.stderr.strip()[-300:]}")


def _reference() -> tuple[str, str, str]:
    """`(repository, tag, digest)` of the image the compose file pins for the new panel."""
    image = SERVICES[NEW_PANEL]["image"]
    named, _, digest = image.partition("@")
    repository, _, tag = named.rpartition(":")
    assert repository and tag and digest.startswith("sha256:"), (
        f"the new panel's image is {image!r}, not `<repository>:<tag>@sha256:<digest>`")
    return repository, tag, digest


def _manifest(reference: str) -> bytes:
    """The manifest the registry holds for `reference`, as the registry sent it."""
    done = subprocess.run(["docker", "buildx", "imagetools", "inspect", "--raw", reference],
                          capture_output=True, timeout=120)
    if done.returncode != 0:
        said = done.stderr.decode(errors="replace").strip()[-300:]
        if "buildx" in said and ("not a docker command" in said or "unknown" in said):
            _cannot(f"`docker buildx` is not installed, so the registry cannot be read: {said}")
        _cannot(f"the registry did not answer for {reference}: {said}")
    return done.stdout


# ── 1. the registry ──────────────────────────────────────────────────────────────────────────────

def test_the_digest_is_the_panels_multi_arch_index():
    repository, _, digest = _reference()
    index = json.loads(_manifest(f"{repository}@{digest}"))

    assert index.get("mediaType") in ("application/vnd.oci.image.index.v1+json",
                                      "application/vnd.docker.distribution.manifest.list.v2+json"), (
        f"{digest} is a {index.get('mediaType')}, one platform's image, not the multi-arch index: "
        f"take the digest the panel's release page gives")
    platforms = {f"{m['platform']['os']}/{m['platform']['architecture']}"
                 for m in index.get("manifests", []) if "platform" in m}
    assert {"linux/amd64", "linux/arm64"} <= platforms, (
        f"{digest} holds {sorted(platforms)}: an arm64 or amd64 machine would have no image of its own")


def test_the_tag_still_names_the_digest_it_is_written_beside():
    """The registry's answer for the tag, hashed as it came, is the digest the tag names today."""
    repository, tag, digest = _reference()
    named = "sha256:" + hashlib.sha256(_manifest(f"{repository}:{tag}").rstrip(b"\n")).hexdigest()

    assert named == digest, (
        f"{repository}:{tag} names {named} and the compose file pins {digest}: the version a reader "
        f"sees is not the image that runs. Take both from one release page of the panel.")


# ── 2. the service, as the compose file writes it ────────────────────────────────────────────────

@dataclass
class Answer:
    status: int
    headers: dict[str, str]
    body: bytes

    def stand_in(self) -> dict | None:
        """What the stand-in core says reached it, or None when the core did not answer this."""
        try:
            said = json.loads(self.body)
        except ValueError:
            return None
        return said if isinstance(said, dict) and said.get("stand_in") == "core" else None


def _ask(port: int, path: str, headers: dict[str, str] | None = None) -> Answer:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", path, headers=headers or {})
        response = connection.getresponse()
        return Answer(response.status, {k.lower(): v for k, v in response.getheaders()},
                      response.read())
    finally:
        connection.close()


@dataclass
class Stack:
    #: The host ports Docker gave the new panel and the core, turned on.
    panel_port: int = 0
    core_port: int = 0
    #: Which containers of the new panel ran, as shipped and turned on.
    off_containers: list[str] = field(default_factory=list)
    on_containers: list[str] = field(default_factory=list)
    #: What answered on the core's port as shipped.
    off_core: Answer | None = None


def _override(where: Path) -> Path:
    """The core's service replaced by the stand-in: its image and command, and nothing of the core
    that the stand-in has no use for (its build, its name on the host, its dependencies, its probe,
    its env file and volumes). Its ports and its service name stay the compose file's own."""
    assert "$" not in STAND_IN
    text = f"""services:
  {CORE}:
    image: {STAND_IN_IMAGE}
    build: !reset null
    command: ["python", "-u", "-c", {json.dumps(STAND_IN)}]
    container_name: !reset null
    depends_on: !reset []
    healthcheck: !reset null
    env_file: !reset []
    volumes: !reset []
    pull_policy: never
"""
    path = where / "stand-in.yml"
    path.write_text(text)
    return path


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    """The compose file's own `front-end` and a stand-in core, up as shipped, then turned on."""
    for image in (STAND_IN_IMAGE, SERVICES[NEW_PANEL]["image"]):
        _pulled(image)
    here = tmp_path_factory.mktemp("new-panel")
    project = f"bf-panel9-{uuid.uuid4().hex[:8]}"
    held = Stack()
    # PORT 0: DOCKER PICKS A FREE ONE AND `docker compose port` SAYS WHICH. A port this process
    # finds free and hands over can be taken before Docker binds it, and under Docker Desktop a
    # port its proxy still holds looks free from here: the stack then failed to start, now and
    # then, for a reason that was never the panel's. Which service takes PANEL_PORT is what
    # `test_the_new_panel_is_a_service_a_deployment_turns_on.py` reads from the file.
    example = (ROOT / ".env.compose.example").read_text()
    off = here / "off.env"
    off.write_text(f"{example}\nPANEL_PORT=0\n")
    on = here / "on.env"
    on.write_text(f"{example}\nPANEL_PORT=0\nBEEVERFORGE_PANEL_REPLICAS=1\n"
                  f"BEEVERFORGE_PANEL_PULL=missing\nBEEVERFORGE_CORE_PORT=0\n")
    files = ["-f", str(COMPOSE), "-f", str(_override(here))]

    def compose(env_file: Path, *argv: str, timeout: float = 180.0) -> str:
        done = _run("docker", "compose", "-p", project, "--project-directory", str(ROOT), *files,
                    "--env-file", str(env_file), *argv, timeout=timeout)
        assert done.returncode == 0, (
            f"docker compose {' '.join(argv)} failed:\n{done.stderr.strip()[-1500:]}")
        return done.stdout

    def containers(env_file: Path) -> list[str]:
        return compose(env_file, "ps", "-a", "-q", NEW_PANEL).split()

    def published(env_file: Path, service: str, port: int) -> int:
        """The host port Docker gave `service`'s `port`, from `127.0.0.1:<port>`."""
        return int(compose(env_file, "port", service, str(port)).strip().rsplit(":", 1)[1])

    try:
        compose(off, "up", "-d", NEW_PANEL, CORE)
        held.off_containers = containers(off)
        held.off_core = _ready(published(off, CORE, 8787), want_core=True)
        compose(on, "up", "-d", NEW_PANEL, CORE)
        held.on_containers = containers(on)
        held.panel_port = published(on, NEW_PANEL, 8080)
        held.core_port = published(on, CORE, 8787)
        _ready(held.panel_port, want_core=False)
        yield held
    except AssertionError as failed:
        logs = _run("docker", "compose", "-p", project, *files, "--env-file", str(on), "logs",
                    "--tail", "40", timeout=60)
        raise AssertionError(f"{failed}\n--- the stack's log ---\n{logs.stdout[-4000:]}") from None
    finally:
        _run("docker", "compose", "-p", project, "--project-directory", str(ROOT), *files,
             "--env-file", str(off), "down", "-v", "--remove-orphans", "--timeout", "2",
             timeout=120)


def _ready(port: int, *, want_core: bool) -> Answer:
    """The first answer on `port` from the one that should hold it: the core, or the new panel."""
    deadline = time.monotonic() + READY_WITHIN_S
    said: object = None
    while time.monotonic() < deadline:
        try:
            answer = _ask(port, "/")
            if (answer.stand_in() is not None) == want_core:
                return answer
            said = f"{answer.status} from the {'new panel' if want_core else 'core'}"
        except OSError as exc:
            said = exc
        time.sleep(0.5)
    raise AssertionError(f"port {port} was not answered by the {'core' if want_core else 'new panel'} "
                         f"within {READY_WITHIN_S:g}s: {said}")


def test_as_shipped_no_container_of_the_new_panel_starts_and_the_core_answers(stack):
    assert stack.off_containers == [], "the new panel started on a file that did not turn it on"
    assert stack.off_core is not None and stack.off_core.stand_in() is not None


def test_turned_on_the_new_panel_runs_and_the_core_keeps_a_port_of_its_own(stack):
    assert len(stack.on_containers) == 1, stack.on_containers
    assert stack.core_port != stack.panel_port
    beside = _ask(stack.core_port, "/a/path")
    assert beside.stand_in() == {"stand_in": "core", "path": "/a/path",
                                 "host": f"127.0.0.1:{stack.core_port}", "proto": None}


def test_the_page_is_the_panels_and_it_is_never_framed(stack):
    page = _ask(stack.panel_port, "/")

    assert page.status == 200 and page.stand_in() is None, (page.status, page.body[:200])
    assert page.headers["content-type"].startswith("text/html"), page.headers
    assert b'<div id="root">' in page.body, page.body[:400]
    assert page.headers.get("x-frame-options") == "DENY", page.headers
    assert "frame-ancestors 'none'" in page.headers.get("content-security-policy", ""), page.headers


def test_every_other_path_reaches_the_core_as_it_was_asked(stack):
    """By the core's service name, over the compose network's own DNS: the wiring this file gives
    the image. The Host and the X-Forwarded-Proto are the ones the request arrived with, because
    the core reads the second to tell whether its cookie may be `__Host-` (ADR-0059 D4)."""
    host = f"127.0.0.1:{stack.panel_port}"
    answer = _ask(stack.panel_port, "/api/v1/floor?since=1", {"X-Forwarded-Proto": "https"})

    assert answer.stand_in() == {"stand_in": "core", "path": "/api/v1/floor?since=1",
                                 "host": host, "proto": "https"}, (answer.status, answer.body[:300])


def test_a_host_under_the_preview_domain_reaches_the_core_whole(stack):
    """A preview runs code nobody reviewed yet, on a sibling host: the panel's page is never served
    there, even at `/`, which on the deployment's host is the panel's own."""
    host = f"{PREVIEW_HOST}:{stack.panel_port}"
    answer = _ask(stack.panel_port, "/", {"Host": host})

    assert answer.stand_in() == {"stand_in": "core", "path": "/", "host": host, "proto": None}, (
        answer.status, answer.body[:300])
