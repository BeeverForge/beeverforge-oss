"""The factory comes back by itself after a crash or a reboot, and stays down when a person says so.

A worker died of SIGBUS (exit 135) and, with no restart policy on any service, stayed dead until a
person noticed. Every long-running service of the stack is `restart: unless-stopped`:

  - a crash restarts it, and so does a machine that comes back from a reboot;
  - a person's `docker stop` or `docker compose stop` keeps it stopped, which `always` would not
    across a daemon restart;
  - a loop of crashes is bounded by Docker's own back-off (100 ms doubling to one minute, reset
    after ten seconds up), so it cannot spin the machine.

The services that only build an image, under the `build` profile, run once and exit, so for them
a restart would be a loop: they stay `"no"`.
"""

from __future__ import annotations

import pathlib

import yaml

COMPOSE = pathlib.Path(__file__).resolve().parent.parent / "docker-compose.yml"

LONG_RUNNING = {"temporal-db", "temporal", "temporal-ui", "worker", "core", "panel"}


def _services() -> dict[str, dict]:
    return yaml.safe_load(COMPOSE.read_text())["services"]


def test_the_guard_sees_every_long_running_service():
    """The scope is asserted, so a renamed service cannot empty the guard."""
    assert LONG_RUNNING <= set(_services()), sorted(_services())


def test_every_long_running_service_restarts_unless_a_person_stopped_it():
    wrong = {name: svc.get("restart") for name, svc in _services().items()
             if "build" not in svc.get("profiles", []) and svc.get("restart") != "unless-stopped"}
    assert not wrong, f"these services would stay dead after a crash or a reboot: {wrong}"


def test_a_service_is_never_always_restarted():
    """`always` brings a service a person stopped back at the next daemon start."""
    always = [name for name, svc in _services().items() if svc.get("restart") == "always"]
    assert not always, always


def test_a_service_that_only_builds_an_image_is_never_restarted():
    builders = {name: svc.get("restart") for name, svc in _services().items()
                if "build" in svc.get("profiles", [])}
    assert builders, "no build-profile service found: the guard looks at nothing"
    assert set(builders.values()) == {"no"}, builders
