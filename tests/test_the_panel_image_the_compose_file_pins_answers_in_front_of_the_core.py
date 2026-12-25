"""The panel image the compose file pins answers, in front of the core.

BeeverForge/beeverforge-panel#9, #20 and #21. ADR-0059 D4: a core release is tested with the panel digest its compose file names, and a core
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

  2. THE SERVICE, AS THE COMPOSE FILE WRITES IT. ONE RUNNING STACK, brought up by `docker compose`
     as shipped, run without the panel by the override the guide shows
     (`docs/reference/building-a-front-end.md`, read from it here) and returned, on the same host
     port throughout, because what can go wrong is one service taking a port the other still holds.
     Without the panel its image is given a name no registry answers for, so an `up` that pulled it
     would fail. As shipped, through the panel: its page on the deployment's host at every address
     the core's old page had, never framed; every other path to the core as it was asked; a host
     under the preview domain to the core whole. Those are the image's promises (ADR-0059 D4), and
     they hold only if this file wires it to the core the way the image expects: by the core's
     service name, over the compose network's DNS, with the core's preview domain.

THE CORE ITSELF RUNS THERE TOO, from the worker image CI builds of this tree and names in
`TEST_WORKER_IMAGE`: as shipped, over a file that still holds the rows that went back to its old
page, and without the panel. Without that variable its test skips, because the image is several
gigabytes.

A STAND-IN FOR THE CORE says what the core cannot: what reached it. Under the core's own service
name it answers every request with the path, the Host and the X-Forwarded-Proto it was asked with.
It runs on `python:3.12-slim`, which the suite's other Docker tests already need, so the rest of this
module runs on any machine with a daemon.

Needs a Docker daemon and is skipped without one; where `TEST_REQUIRE_DOCKER` is set (CI's
integration job) it runs regardless, and fails rather than skipping.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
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
GUIDE = ROOT / "docs/reference/building-a-front-end.md"

#: The panel's service, and the core's: the name the image finds the core by.
PANEL, CORE = "panel", "core"
#: The worker image of this tree, which the core runs from, where CI built one.
WORKER_IMAGE = os.environ.get("TEST_WORKER_IMAGE", "")
#: What the stand-in core runs on.
STAND_IN_IMAGE = "python:3.12-slim"
#: How long one image may take to pull, where this machine does not hold it yet.
PULL_WITHIN_S = 600.0
#: How long the panel's image may take to answer once its container is up.
READY_WITHIN_S = 60.0
#: A host under the preview domain the compose file gives both services, as a browser sends it.
PREVIEW_HOST = "web--acme--7.preview.localhost"

#: The rows that went back to the core's old page for one release, as a file may still hold them.
#: The core's port is the one the way back asked for: 8786 was every file's, and is not named.
LEFT_FROM_THE_WAY_BACK = {"BEEVERFORGE_PANEL_REPLICAS": "0", "BEEVERFORGE_PANEL_PULL": "never",
                          "BEEVERFORGE_CORE_PAGE": "on", "BEEVERFORGE_CORE_PORT": "8787",
                          "BEEVERFORGE_DEFAULT_FRONT_END": "off"}
#: The addresses the core's old page had: in a bookmark, a card's comment, a chat.
KEPT_ADDRESSES = ["/", "/p/acme", "/p/acme/board", "/p/acme/card/acme%2Fweb%2312", "/p/acme/pr/12",
                  "/p/acme/preview/acme%2Fweb%2312", "/logs", "/logs/acme", "/logs/acme/12",
                  "/product/acme"]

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
    """`(repository, tag, digest)` of the image the compose file pins for the panel."""
    image = SERVICES[PANEL]["image"]
    named, _, digest = image.partition("@")
    repository, _, tag = named.rpartition(":")
    assert repository and tag and digest.startswith("sha256:"), (
        f"the panel's image is {image!r}, not `<repository>:<tag>@sha256:<digest>`")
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
class Seen:
    """One state of the stack: the panel's containers, and who answers on its port."""

    containers: list[str]
    page: Answer
    #: `/healthz` on that port: what `install.sh` waits on.
    healthz: Answer
    #: The host ports Docker gave the core's container.
    the_cores_ports: list[str]


@dataclass
class Stack:
    #: The one host port, the same in every state.
    port: int = 0
    #: As shipped, without the panel, and returned.
    states: dict[str, Seen] = field(default_factory=dict)
    #: `/` and `/healthz` on the port while the panel runs and the core is stopped.
    core_stopped: dict[str, Answer] = field(default_factory=dict)


def _override(where: Path) -> Path:
    """The core's service replaced by the stand-in: its image and command, and nothing of the core
    that the stand-in has no use for (its build, its name on the host, its dependencies, its probe,
    its env file and volumes). Its service name, and the ports it has not, stay the compose file's
    own."""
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


def _no_such_panel(where: Path) -> Path:
    """The panel's image under a name nothing serves (port 1 of this machine): any pull fails."""
    path = where / "no-such-panel.yml"
    path.write_text(f"services:\n  {PANEL}:\n    image: 127.0.0.1:1/no-such-panel:v0\n")
    return path


def _without_the_panel(where: Path, name: str = "without-the-panel.yml") -> Path:
    """What the guide says to write beside the compose file to run no panel."""
    (shown,) = [block for block in re.findall(r"```yaml\n(.*?)```", GUIDE.read_text(encoding="utf-8"),
                                              flags=re.S) if "replicas" in block]
    path = where / name
    path.write_text(shown)
    return path


def _host_ports(container: str) -> list[str]:
    """The ports of this machine that lead to `container`."""
    told = _run("docker", "inspect", "--format", "{{json .NetworkSettings.Ports}}", container)
    assert told.returncode == 0, told.stderr
    return [bound["HostPort"] for each in (json.loads(told.stdout) or {}).values() for bound in each or []]


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    """The compose file's own `panel` and a stand-in core: as shipped, without the panel, returned."""
    for image in (STAND_IN_IMAGE, SERVICES[PANEL]["image"]):
        _pulled(image)
    here = tmp_path_factory.mktemp("panel")
    project = f"bf-panel9-{uuid.uuid4().hex[:8]}"
    held = Stack()
    # PORT 0 FIRST: DOCKER PICKS A FREE ONE AND `docker compose port` SAYS WHICH. A port this
    # process finds free and hands over can be taken before Docker binds it, and under Docker Desktop
    # a port its proxy still holds looks free from here: the stack then failed to start, now and
    # then, for a reason that was never the panel's. The states are run on that one, by number.
    example = (ROOT / ".env.compose.example").read_text()

    def env(name: str, **rows: object) -> Path:
        path = here / f"{name}.env"
        path.write_text(example + "\n" + "".join(f"{key}={value}\n" for key, value in rows.items()))
        return path

    files = ["-f", str(COMPOSE), "-f", str(_override(here))]
    without = ("-f", str(_without_the_panel(here)), "-f", str(_no_such_panel(here)))
    any_port = env("any-port", PANEL_PORT=0)

    def compose(env_file: Path, *argv: str, more: tuple[str, ...] = (),
                timeout: float = 180.0) -> str:
        done = _run("docker", "compose", "-p", project, "--project-directory", str(ROOT), *files,
                    *more, "--env-file", str(env_file), *argv, timeout=timeout)
        assert done.returncode == 0, (
            f"docker compose {' '.join(argv)} failed:\n{done.stderr.strip()[-1500:]}")
        return done.stdout

    def reach(state: str, *, page_from_core: bool, more: tuple[str, ...] = ()) -> None:
        # EVERY SERVICE THE STACK HAS HERE, by one `up -d` and nothing else: what a person runs.
        compose(numbered, "up", "-d", PANEL, CORE, more=more)
        page = _ready(held.port, "/", want_core=page_from_core)
        # THE CORE IS UP BEFORE `/healthz` IS ASKED, by a path of its API, so that a `/healthz` the
        # panel does not pass on is said by its test and not by a wait here.
        _ready(held.port, "/api/v1/floor", want_core=True)
        (core,) = compose(numbered, "ps", "-q", CORE, more=more).split()
        held.states[state] = Seen(compose(numbered, "ps", "-a", "-q", PANEL).split(), page,
                                  _ask(held.port, "/healthz"), _host_ports(core))

    try:
        compose(any_port, "up", "-d", PANEL, CORE)
        held.port = int(compose(any_port, "port", PANEL, "8080").strip().rsplit(":", 1)[1])
        numbered = env("numbered", PANEL_PORT=held.port)
        reach("shipped", page_from_core=False)
        compose(numbered, "stop", "--timeout", "2", CORE)
        held.core_stopped = {path: _ask(held.port, path) for path in ("/", "/healthz")}
        reach("without", page_from_core=True, more=without)
        reach("returned", page_from_core=False)
        yield held
    except AssertionError as failed:
        logs = _run("docker", "compose", "-p", project, *files, "--env-file", str(any_port), "logs",
                    "--tail", "40", timeout=60)
        raise AssertionError(f"{failed}\n--- the stack's log ---\n{logs.stdout[-4000:]}") from None
    finally:
        _run("docker", "compose", "-p", project, "--project-directory", str(ROOT), *files,
             "--env-file", str(any_port), "down", "-v", "--remove-orphans", "--timeout", "2",
             timeout=120)


def _a_free_port() -> int:
    """A port Docker gave a container and took back: free where Docker binds, not only here."""
    name = f"bf-port-{uuid.uuid4().hex[:8]}"
    _pulled(STAND_IN_IMAGE)
    done = _run("docker", "run", "-d", "--rm", "--name", name, "-p", "127.0.0.1:0:1", STAND_IN_IMAGE,
                "sleep", "60")
    assert done.returncode == 0, done.stderr
    try:
        return int(_run("docker", "port", name, "1").stdout.strip().rsplit(":", 1)[1])
    finally:
        _run("docker", "rm", "-f", name)


def _ready(port: int, path: str, *, want_core: bool) -> Answer:
    """The first answer on `port` from the one that should give it: the core, or the panel."""
    deadline = time.monotonic() + READY_WITHIN_S
    said: object = None
    while time.monotonic() < deadline:
        try:
            answer = _ask(port, path)
            if (answer.stand_in() is not None) == want_core:
                return answer
            said = f"{answer.status} from the {'panel' if want_core else 'core'}"
        except OSError as exc:
            said = exc
        time.sleep(0.5)
    raise AssertionError(f"{path} on port {port} was not answered by the "
                         f"{'core' if want_core else 'panel'} within {READY_WITHIN_S:g}s: {said}")


@pytest.mark.parametrize("state", ["shipped", "returned"])
def test_the_panel_answers_and_no_port_of_this_machine_leads_to_the_core(stack, state):
    seen = stack.states[state]
    assert len(seen.containers) == 1, seen.containers
    assert b'<div id="root">' in seen.page.body
    assert seen.the_cores_ports == []


def test_with_the_guides_override_the_core_alone_answers_and_no_panel_is_pulled(stack):
    """A RUNNING STACK TOOK IT, in one `up -d`, with the panel's image under a name no registry
    answers for: a file that asked Compose to pull it would have failed there."""
    seen = stack.states["without"]
    assert seen.containers == [], "a container of the panel is still there"
    assert seen.page.stand_in() is not None
    assert seen.the_cores_ports == [str(stack.port)]


@pytest.mark.skipif(not WORKER_IMAGE, reason="TEST_WORKER_IMAGE names no worker image of this tree")
def test_the_core_itself_runs_over_a_file_that_still_holds_the_rows_and_without_the_panel(tmp_path):
    """AN INSTALLATION'S FOLDER, with the shipped file in it and one `.env.compose` edited in place,
    as a person edits it: the core reads its rows from there (`env_file:`). Nothing a row of the way
    back asks for happens, nothing stops, and the core's log names them. No worker and no engine:
    the core answers without them."""
    _pulled(SERVICES[PANEL]["image"])
    (tmp_path / "docker-compose.yml").write_text(COMPOSE.read_text())
    (tmp_path / "core.yml").write_text(
        f"services:\n  {CORE}:\n    image: {WORKER_IMAGE}\n    pull_policy: never\n"
        f"    build: !reset null\n    container_name: !reset null\n    depends_on: !reset []\n")
    (tmp_path / "repos").mkdir()
    example = (ROOT / ".env.compose.example").read_text()
    port = _a_free_port()
    override = tmp_path / "docker-compose.override.yml"

    def compose(*argv: str) -> str:
        files = [each for each in (tmp_path / "docker-compose.yml", override, tmp_path / "core.yml")
                 if each.exists()]
        done = _run("docker", "compose", "-p", f"bf-panel21-{port}", "--project-directory",
                    str(tmp_path), *(word for each in files for word in ("-f", str(each))),
                    "--env-file", str(tmp_path / ".env.compose"), *argv, timeout=180)
        assert done.returncode == 0, f"docker compose {argv[0]}: {done.stderr.strip()[-1500:]}"
        return done.stdout

    def up(**rows: object) -> None:
        rows = {"BEEVERFORGE_REPOS_DIR": tmp_path / "repos", "PANEL_PORT": port, **rows}
        (tmp_path / ".env.compose").write_text(
            example + "\n" + "".join(f"{name}={value}\n" for name, value in rows.items()))
        compose("up", "-d", PANEL, CORE)

    def answers(path: str, what: str, status: int = 200) -> None:
        """`path` comes to answer `status` with `what` in it."""
        said: object = None
        deadline = time.monotonic() + READY_WITHIN_S
        while time.monotonic() < deadline:
            try:
                answer = _ask(port, path)
                if answer.status == status and what in answer.body.decode(errors="replace"):
                    return
                said = answer.status, answer.body[:200]
            except (OSError, http.client.HTTPException) as exc:
                said = exc
            time.sleep(0.5)
        raise AssertionError(f"{path}: {said}\n{compose('logs', '--tail', '40', CORE)}")

    def the_panel_in_front_of_the_core() -> None:
        answers("/", '<div id="root">')
        answers("/healthz", "")
        answers("/api/v1/version", '"version"')

    try:
        up()
        the_panel_in_front_of_the_core()
        assert "BEEVERFORGE_SETTING_NO_LONGER_READ" not in compose("logs", CORE)

        up(**LEFT_FROM_THE_WAY_BACK)
        the_panel_in_front_of_the_core()
        (named,) = [line for line in compose("logs", "--no-log-prefix", CORE).splitlines()
                    if "BEEVERFORGE_SETTING_NO_LONGER_READ" in line]
        assert all(f"`{row}={value}`" in named for row, value in LEFT_FROM_THE_WAY_BACK.items()), named

        _without_the_panel(tmp_path, override.name)
        up()
        answers("/", "Not Found", status=404)
        answers("/api/v1/version", '"version"')
        assert compose("ps", "-a", "-q", PANEL).split() == []

        override.unlink()
        up()
        the_panel_in_front_of_the_core()
    finally:
        compose("down", "-v", "--remove-orphans", "--timeout", "2")


def test_what_the_installer_waits_on_is_the_cores_answer_passed_on_by_the_panel(stack):
    """`install.sh` says the panel is up when `/healthz` answers on its port (the path is read from
    the script by `test_the_new_panel_is_what_a_deployment_opens.py`). ASKED OF THE PINNED IMAGE,
    because a server of files may answer such a path itself. With the core stopped the panel still
    serves its page, which is why the installer cannot wait on that, and `/healthz` is an error,
    which is what `curl -f` keeps waiting on."""
    assert set(stack.states) == {"shipped", "without", "returned"}
    for state, seen in stack.states.items():
        reached = seen.healthz.stand_in()
        assert seen.healthz.status == 200 and reached is not None, (state, seen.healthz)
        assert reached["path"] == "/healthz", (state, reached)

    page, healthz = stack.core_stopped["/"], stack.core_stopped["/healthz"]
    assert page.status == 200 and b'<div id="root">' in page.body, page
    assert healthz.status >= 500 and healthz.stand_in() is None, healthz


@pytest.mark.parametrize("path", KEPT_ADDRESSES)
def test_every_address_a_person_may_have_kept_lands_on_the_panels_page(stack, path):
    """BeeverForge/beeverforge-panel#20: a bookmark, a link in a card's comment, a link in a chat."""
    answer = _ask(stack.port, path)

    assert answer.status == 200 and b'<div id="root">' in answer.body, (answer.status, answer.body[:200])


def test_the_page_is_the_panels_and_it_is_never_framed(stack):
    page = _ask(stack.port, "/")

    assert page.status == 200 and page.stand_in() is None, (page.status, page.body[:200])
    assert page.headers["content-type"].startswith("text/html"), page.headers
    assert b'<div id="root">' in page.body, page.body[:400]
    assert page.headers.get("x-frame-options") == "DENY", page.headers
    assert "frame-ancestors 'none'" in page.headers.get("content-security-policy", ""), page.headers


def test_every_other_path_reaches_the_core_as_it_was_asked(stack):
    """By the core's service name, over the compose network's own DNS: the wiring this file gives
    the image. The Host and the X-Forwarded-Proto are the ones the request arrived with, because
    the core reads the second to tell whether its cookie may be `__Host-` (ADR-0059 D4)."""
    host = f"127.0.0.1:{stack.port}"
    answer = _ask(stack.port, "/api/v1/floor?since=1", {"X-Forwarded-Proto": "https"})

    assert answer.stand_in() == {"stand_in": "core", "path": "/api/v1/floor?since=1",
                                 "host": host, "proto": "https"}, (answer.status, answer.body[:300])


def test_a_host_under_the_preview_domain_reaches_the_core_whole(stack):
    """A preview runs code nobody reviewed yet, on a sibling host: the panel's page is never served
    there, even at `/`, which on the deployment's host is the panel's own."""
    host = f"{PREVIEW_HOST}:{stack.port}"
    answer = _ask(stack.port, "/", {"Host": host})

    assert answer.stand_in() == {"stand_in": "core", "path": "/", "host": host, "proto": None}, (
        answer.status, answer.body[:300])
