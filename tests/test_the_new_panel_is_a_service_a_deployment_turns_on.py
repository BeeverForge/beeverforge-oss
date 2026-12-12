"""The new panel is a service of the compose file, off until a deployment turns it on.

BeeverForge/beeverforge-panel#9. The panel rebuilt in React (ADR-0059) reaches a deployment as an
image of its own, the `panel` service: nginx serving its files in front of the core, on the same
origin. The core, the service called `panel` before it, is `core`, and its container is
`beeverforge-core`. Until the switch (BeeverForge/beeverforge-panel#20) the new panel is opt-in. A
deployment that writes
nothing gets the core's page on PANEL_PORT exactly as before, and never downloads the panel's image.
Three rows of `.env.compose` turn it on (ADR-0059 D7's rows, with the way back as their default):

    BEEVERFORGE_PANEL_REPLICAS=1   BEEVERFORGE_PANEL_PULL=missing   BEEVERFORGE_CORE_PORT=<free port>

Held here, from the parsed file and from what Compose itself makes of it:

  · as shipped, the new panel is neither started nor pulled, and the core keeps PANEL_PORT, even
    for an older file that moved PANEL_PORT and has never heard of BEEVERFORGE_CORE_PORT;
  · turned on, it takes PANEL_PORT and the core moves to BEEVERFORGE_CORE_PORT;
  · the rows the example file shows, uncommented, are the rows that turn it on;
  · it finds the core by the core's service name and container port, holds the core's preview
    domain by the same expression, and is handed its two settings and no row of `.env.compose`;
  · the core's container has a name the service `panel` never held, which is what lets an
    installation upgrade across the rename in one `up -d`.

Whether the image it names answers in front of a core is
`test_the_panel_image_the_compose_file_pins_answers_in_front_of_the_core.py`.
"""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import dockerfiles
import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SERVICES: dict[str, dict] = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
EXAMPLE = ROOT / ".env.compose.example"

#: The new panel's service, and the core's: the name the image finds the core by.
NEW_PANEL, CORE = "panel", "core"
#: The three rows that turn it on.
ON = {"BEEVERFORGE_PANEL_REPLICAS": "1", "BEEVERFORGE_PANEL_PULL": "missing",
      "BEEVERFORGE_CORE_PORT": "8786"}


def _replicas(env: dict[str, str]) -> int:
    return int(dockerfiles.interpolate(str(SERVICES[NEW_PANEL]["deploy"]["replicas"]), env))


def _pull(env: dict[str, str]) -> str:
    return dockerfiles.interpolate(str(SERVICES[NEW_PANEL]["pull_policy"]), env)


def _published(service: str, env: dict[str, str]) -> tuple[str, int, int]:
    """`(host address, published port, container port)` of the service's one mapping."""
    (mapping,) = SERVICES[service]["ports"]
    host, published, container = dockerfiles.interpolate(str(mapping), env).split(":")
    return host, int(published), int(container)


def test_as_shipped_the_new_panel_is_neither_started_nor_pulled():
    """ZERO REPLICAS ALONE STILL PULLS IT. Measured for ADR-0059 D7 with Docker Compose v5.7.1, over
    a panel image that could not be pulled: `deploy.replicas: 0` or `scale: 0` alone made `up` pull
    it, and only `pull_policy: never` beside it let `up` and `pull` start the core alone. A
    deployment that did not ask must not download a panel, nor fail on a registry it cannot reach."""
    assert (_replicas({}), _pull({})) == (0, "never")


def test_turned_on_it_is_started_and_pulled():
    assert (_replicas(ON), _pull(ON)) == (1, "missing")


@pytest.mark.parametrize("env, core, new_panel", [
    ({}, 8787, 8787),
    ({"PANEL_PORT": "9000"}, 9000, 9000),
    (ON, 8786, 8787),
    ({**ON, "PANEL_PORT": "9000"}, 8786, 9000),
], ids=["as shipped", "an older file that moved PANEL_PORT", "turned on", "turned on, moved"])
def test_the_core_keeps_the_persons_port_until_the_new_panel_takes_it(env, core, new_panel):
    """ONE OWNER FOR THE ADDRESS A PERSON TYPES. Off, the core answers PANEL_PORT, as it did before
    the new panel existed, including for a file written before BEEVERFORGE_CORE_PORT did. On, the
    new panel answers it and the core moves aside to the port the row names. Both stay on
    PANEL_BIND, which `test_nothing_is_published_beyond_this_machine` holds."""
    assert _published(CORE, env)[1] == core
    assert _published(NEW_PANEL, env)[1] == new_panel
    if _replicas(env):
        assert core != new_panel, "the core and the new panel would publish one host port"


def test_it_reaches_the_core_by_the_cores_service_name_and_its_container_port():
    """WRITTEN HERE, AND THE IMAGE'S DEFAULT WOULD BE WRONG. That default is `http://panel:8787`
    (BeeverForge/beeverforge-panel's `docker/Dockerfile`), the core's name before the new panel
    took it, so left unsaid every request would come back to the new panel itself. Held to what
    the core listens on: inside the compose network a client dials the CONTAINER's port."""
    url = SERVICES[NEW_PANEL]["environment"]["BEEVERFORGE_CORE_URL"]
    command = [str(part) for part in SERVICES[CORE]["command"]]
    listens = int(command[command.index("--port") + 1])

    assert url == f"http://{CORE}:{listens}"
    assert _published(CORE, {})[2] == listens


def test_it_holds_the_cores_preview_domain_by_the_same_expression():
    """A HOST UNDER THE PREVIEW DOMAIN GOES TO THE CORE WHOLE (ADR-0059 D4), and the image can only
    tell which hosts those are from this setting. The two must resolve to one value for every
    `.env.compose`, so they are one expression, written twice: the panel's page would otherwise
    answer a preview's address, or a preview the panel's."""
    mine = SERVICES[NEW_PANEL]["environment"]["BEEVERFORGE_PREVIEW_DOMAIN"]
    assert mine == SERVICES[CORE]["environment"]["BEEVERFORGE_PREVIEW_DOMAIN"]
    assert dockerfiles.interpolate(mine) == "preview.localhost"


def test_it_is_handed_its_two_settings_and_no_row_of_the_env_file():
    """The image reads two settings. `.env.compose` holds the panel's tokens and every forge's key,
    which have no business in a container that serves files and passes requests on."""
    service = SERVICES[NEW_PANEL]
    assert "env_file" not in service
    assert set(service["environment"]) == {"BEEVERFORGE_CORE_URL", "BEEVERFORGE_PREVIEW_DOMAIN"}


def test_the_cores_container_has_a_name_the_service_panel_never_held():
    """MEASURED 2026-12-11, Docker Compose v5.7.1, a running stack whose core was the service
    `panel` with the container `beeverforge-panel`, upgraded to this file: with the core's container
    still named `beeverforge-panel`, `up -d` stopped the old one, could not create the new one under
    a name still taken, exited 1 and left nothing answering. With a name of its own, one `up -d`
    replaced it. And the name the worker connects to each preview is that same one, which `init`
    writes and rewrites from the old value (`deployment.carry_over`)."""
    from beeverforge.onboarding.deployment import _FORMER_DEFAULTS, CORE_CONTAINER

    named = SERVICES[CORE]["container_name"]
    assert named == CORE_CONTAINER
    assert named not in _FORMER_DEFAULTS["BEEVERFORGE_PANEL_CONTAINER"]
    assert dockerfiles.interpolate(
        SERVICES["worker"]["environment"]["BEEVERFORGE_PANEL_CONTAINER"]) == named
    assert "container_name" not in SERVICES[NEW_PANEL], (
        "the new panel holds a fixed container name: as `beeverforge-panel` it would collide with "
        "the core's old container during an upgrade, and a file still naming that container in "
        "BEEVERFORGE_PANEL_CONTAINER would have the worker join it to every preview's network")


def _example_rows() -> dict[str, str]:
    """The rows the example file shows commented out, `# NAME=value`, by name."""
    return dict(re.findall(r"^#\s*(BEEVERFORGE_[A-Z_]+)=(\S+)\s*$", EXAMPLE.read_text(), re.M))


def test_the_rows_the_example_shows_turn_it_on():
    """A PERSON TURNS IT ON BY UNCOMMENTING WHAT THE EXAMPLE SHOWS, so what it shows is measured
    here: the three rows, as written there, start it, pull it, and move the core off its port."""
    shown = {name: value for name, value in _example_rows().items() if name in ON}
    assert set(shown) == set(ON), f".env.compose.example shows {sorted(shown)} of {sorted(ON)}"

    assert _replicas(shown) >= 1
    assert _pull(shown) != "never"
    assert _published(CORE, shown)[1] != _published(NEW_PANEL, shown)[1]


# ── the same, asked of Compose ───────────────────────────────────────────────────────────────────
#
# SKIPPED AT RUN TIME AND NEVER AT COLLECTION, as the other `docker compose config` tests are: the
# CLI reads the file and needs no daemon.

_HAS_DOCKER = shutil.which("docker") is not None


def _config(env_file: pathlib.Path) -> dict:
    done = subprocess.run(["docker", "compose", "--env-file", str(env_file), "config",
                           "--format", "json"], cwd=ROOT, capture_output=True, text=True,
                          timeout=120)
    if done.returncode != 0 and "unknown flag: --format" in done.stderr:
        pytest.skip("this docker compose cannot print its configuration as JSON")
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout)["services"]


def _what_compose_runs(services: dict) -> dict:
    new_panel, core = services[NEW_PANEL], services[CORE]
    return {"replicas": new_panel.get("deploy", {}).get("replicas"),
            "pull": new_panel.get("pull_policy"),
            "new panel on": int(new_panel["ports"][0]["published"]),
            "core on": int(core["ports"][0]["published"])}


@pytest.mark.skipif(not _HAS_DOCKER, reason="docker is not installed on this machine")
def test_compose_itself_reads_the_example_file_as_off():
    assert _what_compose_runs(_config(EXAMPLE)) == {
        "replicas": 0, "pull": "never", "new panel on": 8787, "core on": 8787}


@pytest.mark.skipif(not _HAS_DOCKER, reason="docker is not installed on this machine")
def test_compose_itself_reads_the_three_rows_as_on(tmp_path):
    turned_on = tmp_path / "on.env"
    turned_on.write_text(EXAMPLE.read_text() + "".join(f"{k}={v}\n" for k, v in ON.items()))

    assert _what_compose_runs(_config(turned_on)) == {
        "replicas": 1, "pull": "missing", "new panel on": 8787, "core on": 8786}
