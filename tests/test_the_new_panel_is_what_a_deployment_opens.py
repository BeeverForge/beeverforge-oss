"""The compose stack serves the new panel, and four rows go back to the core's own page.

BeeverForge/beeverforge-panel#20, ADR-0059 D7. A `.env.compose` that writes nothing about it gets the
panel's image on PANEL_PORT, with the core behind it on a port of its own and the core's page off. For
one release four rows go back: no panel image is started or pulled, and the core takes PANEL_PORT with
its page on. They go together, and a file with part of them is refused by name wherever a file passes:
`beeverforge init` (every upgrade through the installer), `beeverforge preflight`, and the core when
it starts.

Held here from the parsed compose file, from the rows `.env.compose.example` shows, and from the three
callers. That a running stack takes the way back and returns is
`test_the_panel_image_the_compose_file_pins_answers_in_front_of_the_core.py`, on a Docker daemon.
"""

from __future__ import annotations

import itertools
import logging
import re
import socket

import dockerfiles
import pytest
import yaml
from typer.testing import CliRunner

from beeverforge import envfile, preflight, way_back
from beeverforge.listeners import CORE, PANEL

SERVICES: dict[str, dict] = yaml.safe_load(
    (dockerfiles.ROOT / "docker-compose.yml").read_text())["services"]
EXAMPLE = (dockerfiles.ROOT / ".env.compose.example").read_text(encoding="utf-8")

WAY_BACK = {"BEEVERFORGE_PANEL_REPLICAS": "0", "BEEVERFORGE_PANEL_PULL": "never",
            "BEEVERFORGE_CORE_PAGE": "on", "BEEVERFORGE_CORE_PORT": "8787"}
#: How a deployment turned the new panel on before it was the default (#1116).
OPTED_IN = {"BEEVERFORGE_PANEL_REPLICAS": "1", "BEEVERFORGE_PANEL_PULL": "missing",
            "BEEVERFORGE_CORE_PORT": "8786"}


def _runs(rows: dict[str, str]) -> dict:
    """What the compose file makes of a `.env.compose` holding `rows`."""
    def read(value: object) -> str:
        return dockerfiles.interpolate(str(value), rows)

    def port(service: str) -> int:
        (mapping,) = SERVICES[service]["ports"]
        return int(read(mapping).split(":")[-2])

    return {"replicas": int(read(SERVICES["panel"]["deploy"]["replicas"])),
            "pull": read(SERVICES["panel"]["pull_policy"]),
            "page": read(SERVICES["core"]["environment"]["BEEVERFORGE_DEFAULT_FRONT_END"]),
            "panel": port("panel"), "core": port("core")}


# ── what a file gets ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("rows, panel, core", [
    ({}, 8787, 8786),
    ({"PANEL_PORT": "9000"}, 9000, 8786),
    ({"BEEVERFORGE_CORE_PORT": "9001"}, 8787, 9001),
    (OPTED_IN, 8787, 8786),
    # `init` wrote this row before the switch: it is not how the way back is asked for
    ({"BEEVERFORGE_DEFAULT_FRONT_END": "on"}, 8787, 8786),
], ids=["nothing written", "a moved panel", "a moved core", "turned on before the switch",
        "the row init used to write"])
def test_a_file_that_asks_for_no_way_back_gets_the_new_panel(rows, panel, core):
    assert _runs(rows) == {"replicas": 1, "pull": "missing", "page": "off",
                           "panel": panel, "core": core}
    assert way_back.refusal(rows) == ""


@pytest.mark.parametrize("rows, port", [
    (WAY_BACK, 8787),
    ({**WAY_BACK, "PANEL_PORT": "9000", "BEEVERFORGE_CORE_PORT": "9000"}, 9000),
], ids=["as the example shows it", "on a moved port"])
def test_the_four_rows_go_back_to_the_cores_own_page(rows, port):
    """`never` BESIDE THE ZERO: measured for ADR-0059 D7, zero replicas alone still pulls the image,
    and a machine that cannot reach the registry could not go back."""
    runs = _runs(rows)
    assert (runs["replicas"], runs["pull"], runs["page"], runs["core"]) == (0, "never", "on", port)
    assert way_back.refusal(rows) == ""


def test_the_example_shows_the_four_rows_as_one_block_that_works():
    """A PERSON GOES BACK BY UNCOMMENTING WHAT THE EXAMPLE SHOWS, under the rows the file already
    has: so the block is uncommented here, in place, and read as Compose reads it."""
    block = "".join(f"# {name}={value}\n" for name, value in WAY_BACK.items())
    assert EXAMPLE.count(block) == 1, "the four rows are not one commented block"
    shipped = envfile.parse(EXAMPLE)
    gone_back = envfile.parse(EXAMPLE.replace(block, block.replace("# ", "")))

    assert shipped["BEEVERFORGE_CORE_PORT"] == str(CORE.default_port)
    assert _runs(shipped)["replicas"] == 1 and way_back.refusal(shipped) == ""
    assert _runs(gone_back)["core"] == _runs(gone_back)["panel"] == PANEL.default_port
    assert way_back.refusal(gone_back) == ""
    assert way_back.serves(gone_back) == "the core's own page, by the way back"


def test_the_panel_reaches_the_core_by_its_service_name_and_holds_no_secret():
    """The image's own default for the core's address was the core's old name, `panel`: left unsaid,
    every request would come back to itself. And a container that serves files is handed its two
    settings, never the file that holds every credential."""
    command = SERVICES["core"]["command"]
    environment = SERVICES["panel"]["environment"]
    assert environment["BEEVERFORGE_CORE_URL"] == f"http://core:{command[command.index('--port') + 1]}"
    assert environment["BEEVERFORGE_PREVIEW_DOMAIN"] == (
        SERVICES["core"]["environment"]["BEEVERFORGE_PREVIEW_DOMAIN"])
    assert set(environment) == {"BEEVERFORGE_CORE_URL", "BEEVERFORGE_PREVIEW_DOMAIN"}
    assert "env_file" not in SERVICES["panel"]


# ── part of the way back ─────────────────────────────────────────────────────────────────────────

#: Every choice of one, two or three of the four rows.
_PARTS = [dict(some) for many in (1, 2, 3) for some in itertools.combinations(WAY_BACK.items(), many)]


@pytest.mark.parametrize("rows", _PARTS, ids=lambda rows: "+".join(
    name.removeprefix("BEEVERFORGE_") for name in rows))
def test_every_part_of_the_way_back_is_refused_and_names_what_is_missing(rows):
    why = way_back.refusal(rows)

    assert why, f"accepted: {rows}"
    for name, value in WAY_BACK.items():
        assert f"`{name}={value}`" in why, f"{name} is not named: {why}"
    has, lacks = why.split(" and not ")
    assert all(f"`{name}=" in has for name in rows), why
    assert all(f"`{name}=" in lacks.split(". ")[0] for name in WAY_BACK if name not in rows), why


def test_no_page_at_all_is_a_choice_once_it_is_written():
    """#561: a deployment with screens of its own serves the API and no page. Left out, the same
    row is the one somebody forgot."""
    rows = {**WAY_BACK, "BEEVERFORGE_CORE_PAGE": "off"}
    assert way_back.refusal(rows) == ""
    assert way_back.serves(rows) == "the core alone, with no page"
    assert _runs(rows)["page"] == "off" and _runs(rows)["replicas"] == 0
    del rows["BEEVERFORGE_CORE_PAGE"]
    assert "`BEEVERFORGE_CORE_PAGE=on`" in way_back.refusal(rows)


@pytest.mark.parametrize("no_page", ["BEEVERFORGE_CORE_PAGE", "BEEVERFORGE_DEFAULT_FRONT_END"])
@pytest.mark.parametrize("held", [["BEEVERFORGE_PANEL_REPLICAS"], ["BEEVERFORGE_CORE_PORT"],
                                  ["BEEVERFORGE_PANEL_REPLICAS", "BEEVERFORGE_PANEL_PULL"]],
                         ids="+".join)
def test_part_of_a_stack_with_no_page_is_completed_with_no_page(held, no_page):
    """Told to write `BEEVERFORGE_CORE_PAGE=on`, it would have got the old page (reviews of #1504).
    Whether it says no page by the row of today or by the one from before the switch."""
    rows = {**{name: WAY_BACK[name] for name in held}, no_page: "off"}
    why = way_back.refusal(rows)
    lacks = dict(re.findall(r"`(BEEVERFORGE_\w+)=(\w+)`", why.split(" and not ")[1]))

    assert "a stack that serves no page" in why and "BEEVERFORGE_CORE_PAGE=on" not in why
    assert set(lacks) == set(WAY_BACK) - set(rows)
    assert way_back.refusal({**rows, **lacks}) == ""
    assert way_back.serves({**rows, **lacks}) == "the core alone, with no page"


def test_a_file_that_had_turned_the_page_off_is_told_what_serves_none_now():
    """And what it is told to write is accepted, serves no page, and ends the telling."""
    rows = {"BEEVERFORGE_DEFAULT_FRONT_END": "off", "PANEL_PORT": "9000"}
    assert way_back.refusal(rows) == "" and _runs(rows)["replicas"] == 1
    told = way_back.a_page_comes_back(rows)
    written = dict(re.findall(r"`(BEEVERFORGE_\w+)=(\w+)`", told.split("To serve no page")[1]))

    assert set(written) == set(WAY_BACK)
    assert way_back.refusal({**rows, **written}) == way_back.a_page_comes_back({**rows, **written}) == ""
    assert way_back.serves({**rows, **written}) == "the core alone, with no page"
    assert _runs({**rows, **written}) == {"replicas": 0, "pull": "never", "page": "off",
                                          "panel": 9000, "core": 9000}
    for said_nothing in ({}, {"BEEVERFORGE_DEFAULT_FRONT_END": "on"}, WAY_BACK):
        assert way_back.a_page_comes_back(said_nothing) == ""


def test_a_panel_moved_onto_the_cores_default_port_is_told_which_row_to_write():
    why = way_back.refusal({"PANEL_PORT": str(CORE.default_port)})
    assert "set `BEEVERFORGE_CORE_PORT` to a free port" in why and "way back" not in why
    assert way_back.refusal({"PANEL_PORT": "8786", "BEEVERFORGE_CORE_PORT": "8790"}) == ""
    # and never onto a port the same file gives to something else
    assert way_back.core_port_to_write({"PANEL_PORT": "8786"}) == "8785"
    assert way_back.core_port_to_write({"PANEL_PORT": "8786", "TEMPORAL_UI_PORT": "8785"}) == "8784"
    for not_moved in ({}, WAY_BACK, {"PANEL_PORT": "9000"}, {**WAY_BACK, "PANEL_PORT": "8786"}):
        assert way_back.core_port_to_write(not_moved) == ""


def test_a_page_that_is_neither_on_nor_off_is_refused_by_name():
    assert "`BEEVERFORGE_CORE_PAGE=onn`" in way_back.refusal({"BEEVERFORGE_CORE_PAGE": "onn"})


def test_on_and_off_are_read_as_the_core_reads_them():
    from beeverforge import frontend

    assert set(frontend._ON) - {""} == way_back.ON
    assert set(frontend._OFF) == way_back.OFF


# ── the three places that refuse it ──────────────────────────────────────────────────────────────

PART = {"BEEVERFORGE_PANEL_REPLICAS": "0", "BEEVERFORGE_PANEL_PULL": "never"}


def _finding(monkeypatch, tmp_path, rows: dict[str, str], check: str):
    """`check` as `beeverforge preflight` reports it for a `.env.compose` of `rows`, on this machine."""
    monkeypatch.chdir(tmp_path)
    for name in {*WAY_BACK, *(variable for _w, variable, _d in preflight.PUBLISHED_PORTS)}:
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env.compose").write_text("".join(f"{k}={v}\n" for k, v in rows.items()))
    probes = preflight.probes_for_this_machine()
    return {"way_back": preflight._way_back, "ports": preflight._ports}[check](probes)


def test_preflight_refuses_part_of_it_and_says_what_answers_otherwise(monkeypatch, tmp_path):
    refused = _finding(monkeypatch, tmp_path, PART, "way_back")
    assert not refused.ok and "`BEEVERFORGE_CORE_PAGE=on`" in refused.message
    assert "THE WAY BACK" in refused.remedy and "THE WAY BACK" in EXAMPLE

    assert "the panel, in front of the core" in _finding(monkeypatch, tmp_path, {}, "way_back").message
    assert "by the way back" in _finding(monkeypatch, tmp_path, WAY_BACK, "way_back").message
    collides = _finding(monkeypatch, tmp_path, {"PANEL_PORT": "8786"}, "way_back")
    assert not collides.ok and "BEEVERFORGE_CORE_PORT=8785" in collides.remedy
    no_page = _finding(monkeypatch, tmp_path, {"BEEVERFORGE_DEFAULT_FRONT_END": "off"}, "way_back")
    assert no_page.ok and "`BEEVERFORGE_CORE_PAGE=off`" in no_page.message


def test_preflight_checks_that_the_cores_port_is_free(monkeypatch, tmp_path):
    with socket.socket() as taken, socket.socket() as other:
        taken.bind(("127.0.0.1", 0))
        taken.listen(1)
        other.bind(("127.0.0.1", 0))
        port, free = taken.getsockname()[1], other.getsockname()[1]
        other.close()
        rows = {"BEEVERFORGE_CORE_PORT": str(port), "PANEL_PORT": str(free)}
        finding = _finding(monkeypatch, tmp_path, rows, "ports")

    assert not finding.ok and f"{port} (core)" in finding.message
    assert "BEEVERFORGE_CORE_PORT=<free port>" in finding.remedy


def test_preflight_counts_one_port_on_the_way_back(monkeypatch, tmp_path):
    """There the core holds the panel's port and no panel is started: asked for twice, a taken port
    would be reported as two, with a row to move that must not move."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(preflight, "_settings", lambda: dict(WAY_BACK))
    assert [what for what, _ in preflight._probe_ports()] == ["panel", "engine UI", "engine"]
    monkeypatch.setattr(preflight, "_settings", dict)
    assert (CORE.name, CORE.default_port) in preflight._probe_ports()


_INIT = ["init", "--runtime", "compose", "--forge", "github", "--tracker", "github", "--github-auth",
         "token", "--harness", "claude_code", "--claude-auth", "subscription", "--channel", "panel",
         "--panel-local", "--force"]


def _init_over(monkeypatch, tmp_path, rows: dict[str, str]):
    from beeverforge import cli

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setattr("beeverforge.credentials.discover_forge_token", lambda _kind: None)
    file = tmp_path / ".env.compose"
    file.write_text("".join(f"{k}={v}\n" for k, v in rows.items()))
    before = file.read_text()
    done = CliRunner().invoke(cli.app, [*_INIT, "--out", str(file)])
    return done, before, file.read_text()


def test_init_refuses_part_of_it_and_leaves_the_file_as_it_was(monkeypatch, tmp_path):
    done, before, after = _init_over(monkeypatch, tmp_path, PART)

    assert done.exit_code == 2, done.output
    said = " ".join(done.output.split())
    assert "BEEVERFORGE_CORE_PAGE=on" in said and "Nothing was changed" in said
    assert after == before


@pytest.mark.parametrize("rows", [WAY_BACK, OPTED_IN], ids=["the way back", "turned on before"])
def test_init_keeps_a_whole_answer(monkeypatch, tmp_path, rows):
    done, _, after = _init_over(monkeypatch, tmp_path, rows)

    assert done.exit_code == 0, done.output
    written = envfile.parse(after)
    assert {name: written.get(name) for name in rows} == rows
    # the row that decides nothing on this stack is not offered any more
    assert "BEEVERFORGE_DEFAULT_FRONT_END" not in written


def test_a_panel_already_on_the_cores_port_upgrades_with_nothing_written_by_hand(monkeypatch, tmp_path):
    """#1500: a file written before the switch works unchanged. 8786 was any free port then."""
    done, _, after = _init_over(monkeypatch, tmp_path, {"PANEL_PORT": "8786"})
    written = envfile.parse(after)

    assert done.exit_code == 0, done.output
    assert "`BEEVERFORGE_CORE_PORT=8785`" in " ".join(done.output.split())
    assert way_back.refusal(written) == ""
    assert _runs(written) == {"replicas": 1, "pull": "missing", "page": "off",
                              "panel": 8786, "core": 8785}

    again, _, twice = _init_over(monkeypatch, tmp_path, written)
    assert again.exit_code == 0 and "8785" not in again.output, again.output
    assert twice.count("BEEVERFORGE_CORE_PORT=8785") == 1


def test_init_tells_a_deployment_that_had_no_page_and_keeps_its_row(monkeypatch, tmp_path):
    done, _, after = _init_over(monkeypatch, tmp_path, {"BEEVERFORGE_DEFAULT_FRONT_END": "off"})

    assert done.exit_code == 0, done.output
    assert "`BEEVERFORGE_CORE_PAGE=off`" in " ".join(done.output.split())
    assert envfile.parse(after)["BEEVERFORGE_DEFAULT_FRONT_END"] == "off"


def _in_the_container(rows: dict[str, str]) -> dict[str, str]:
    """What the core's container is handed for a `.env.compose` of `rows`: the file, by `env_file:`,
    and the service's `environment:` over it."""
    return {**rows, **{name: dockerfiles.interpolate(str(value), rows)
                       for name, value in SERVICES["core"]["environment"].items()}}


@pytest.mark.parametrize("rows", [*_PARTS, WAY_BACK, {}, {**WAY_BACK, "BEEVERFORGE_CORE_PAGE": "off"}],
                         ids=lambda rows: "+".join(rows) or "nothing")
def test_the_core_says_what_init_and_preflight_say_of_the_same_file(rows):
    """Compose hands the core `BEEVERFORGE_DEFAULT_FRONT_END=off` where the file has no
    `BEEVERFORGE_CORE_PAGE`, and it was read as somebody asking for no page (reviews of #1504)."""
    handed = _in_the_container(rows)
    assert handed["BEEVERFORGE_DEFAULT_FRONT_END"] == (rows.get("BEEVERFORGE_CORE_PAGE") or "off")
    assert way_back.refusal_in_the_core(handed) == way_back.refusal(rows)


def _serve(monkeypatch, environ: dict[str, str]):
    """`beeverforge serve` in a process that holds `environ`, with the server itself captured."""
    import uvicorn

    from beeverforge import cli, namespace
    from beeverforge.observability import logs

    started = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **_: started.append(app))
    monkeypatch.setattr(namespace, "announce_build", lambda _role: None)
    monkeypatch.setattr(logs, "configure", lambda: None)
    for name in WAY_BACK:
        monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    return CliRunner().invoke(cli.app, ["serve"]).exit_code, started


def test_the_core_does_not_start_on_part_of_it_and_its_log_says_why(monkeypatch, caplog):
    """THE ONLY CHECK A PERSON MEETS who edits the file and runs `docker compose up -d`: Compose
    exits 0 on it, and nothing answers on the panel's port."""
    with caplog.at_level(logging.ERROR):
        code, started = _serve(monkeypatch, _in_the_container(PART))

    assert (code, started) == (2, [])
    assert re.search(r"BEEVERFORGE_WAY_BACK_REFUSED .* and not `BEEVERFORGE_CORE_PAGE=on`", caplog.text)


@pytest.mark.parametrize("environ", [
    _in_the_container({}),
    _in_the_container(WAY_BACK),
    # `beeverforge up` is not the compose stack: its panel is the core, on whatever port it was given
    {"PANEL_PORT": "8786"},
], ids=["as shipped", "on the way back", "outside the compose stack"])
def test_the_core_starts_on_every_whole_answer(monkeypatch, environ):
    code, started = _serve(monkeypatch, environ)
    assert (code, len(started)) == (0, 1)


# ── what waits for it ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("script", ["install.sh", "scripts/e2e-verify.sh"])
def test_the_installer_waits_for_the_core_and_not_for_the_panels_files(monkeypatch, script):
    """The panel's image serves `/` from the moment it starts, with no core behind it: asked for
    that, the installer said "installed" about a panel that could show nothing. THE PATH IS THE
    CORE'S, answered here by the core itself with its page off, as the compose stack runs it. That
    the pinned image passes it on, and answers an error while there is no core, is asked of the
    image in `test_the_panel_image_the_compose_file_pins_answers_in_front_of_the_core.py`."""
    from fastapi.testclient import TestClient

    from beeverforge.api import app

    asked = re.findall(r'curl -fsS "http://localhost:\$\{(?:port|PORT)\}(/\S*)"',
                       (dockerfiles.ROOT / script).read_text(encoding="utf-8"))
    assert asked == ["/healthz"]
    monkeypatch.setenv("BEEVERFORGE_DEFAULT_FRONT_END", "off")
    core = TestClient(app.app)
    assert core.get(asked[0]).status_code == 200 and core.get("/").status_code == 404
