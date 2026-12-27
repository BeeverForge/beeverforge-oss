"""The compose stack serves the panel's image, and the core serves no page.

BeeverForge/beeverforge-panel#20 and #21, ADR-0059. The panel is an image of its own on PANEL_PORT, in
front of the core, which answers inside the stack's network alone. The page the core used to serve,
and the rows that went back to it for one release, are gone. A file that still holds one of those rows
is refused by nobody: `beeverforge init` (every upgrade through the installer) and the core's log name
the row and say it is no longer read, and the stack runs.

A deployment with screens of its own runs without the panel by a compose override, which the guide
shows: read here from the guide as Compose reads it. That a running stack takes it is
`test_the_panel_image_the_compose_file_pins_answers_in_front_of_the_core.py`, on a Docker daemon.
"""

from __future__ import annotations

import logging
import re
import socket
import subprocess
from types import SimpleNamespace

import dockerfiles
import pytest
import yaml
from typer.testing import CliRunner

from beeverforge import envfile, preflight
from beeverforge.listeners import PANEL
from beeverforge.onboarding.retired_rows import no_longer_read

COMPOSE = (dockerfiles.ROOT / "docker-compose.yml").read_text(encoding="utf-8")
SERVICES: dict[str, dict] = yaml.safe_load(COMPOSE)["services"]
EXAMPLE = (dockerfiles.ROOT / ".env.compose.example").read_text(encoding="utf-8")
GUIDE = (dockerfiles.ROOT / "docs/reference/building-a-front-end.md").read_text(encoding="utf-8")

#: The rows that said which page answered, each with a value that asked for what is gone.
ASKED = {"BEEVERFORGE_PANEL_REPLICAS": "0", "BEEVERFORGE_PANEL_PULL": "never",
         "BEEVERFORGE_CORE_PAGE": "on", "BEEVERFORGE_CORE_PORT": "8787",
         "BEEVERFORGE_DEFAULT_FRONT_END": "off"}
#: The same rows with the value that asked for what every deployment has now.
AS_SHIPPED = {"BEEVERFORGE_PANEL_REPLICAS": "1", "BEEVERFORGE_PANEL_PULL": "missing",
              "BEEVERFORGE_CORE_PAGE": "off", "BEEVERFORGE_CORE_PORT": "8786",
              "BEEVERFORGE_DEFAULT_FRONT_END": "on"}


# ── what the stack runs ──────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("rows, port", [({}, "8787"), ({"PANEL_PORT": "9000"}, "9000"),
                                        ({**ASKED, "PANEL_PORT": "9000"}, "9000")],
                         ids=["nothing written", "a moved panel", "the rows of the way back"])
def test_the_panel_answers_on_its_port_and_the_core_publishes_none(rows, port):
    (mapping,) = SERVICES["panel"]["ports"]

    assert dockerfiles.interpolate(mapping, rows) == f"127.0.0.1:{port}:8080"
    assert "ports" not in SERVICES["core"], "the core publishes a port beside the panel's"
    assert "deploy" not in SERVICES["panel"] and "pull_policy" not in SERVICES["panel"], (
        "a row can still keep the panel from starting")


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


@pytest.mark.parametrize("row", ASKED)
def test_no_file_a_deployment_is_given_offers_a_row_nobody_reads(row):
    """`BEEVERFORGE_CORE_URL` is the panel's own, and none of these is a part of it."""
    from beeverforge.onboarding.deployment import Answers, render

    assert row not in COMPOSE and row not in EXAMPLE
    for runtime in ("compose", "local"):
        assert row not in render(Answers(runtime=runtime, forge="github", tracker="github")).text


@pytest.mark.parametrize("path", ["/", "/p/acme", "/p/acme/board", "/p/acme/card/12", "/p/acme/pr/12",
                                  "/p/acme/preview/12", "/logs", "/logs/acme", "/logs/acme/12",
                                  "/product/acme"])
def test_the_core_serves_no_page(path):
    """The addresses of its old page, which are the panel's now."""
    from fastapi.testclient import TestClient

    from beeverforge.api import app

    answer = TestClient(app.app).get(path)

    assert answer.status_code == 404
    assert "html" not in answer.headers["content-type"], answer.text[:200]


@pytest.mark.parametrize("engine", ["/usr/bin/temporal", None], ids=["the engine", "no engine"])
def test_up_says_the_api_answers_and_no_panel_is_served(monkeypatch, tmp_path, engine):
    """A machine with no engine was told "the panel works" by a command that serves none. The one
    sentence that may name the panel says how to open it."""
    from beeverforge import cli
    from beeverforge.runtime import host

    for var in ("TEMPORAL_ADDRESS", "TEMPORAL_UI_URL", "BEEVERFORGE_PANEL_URL", "TEMPORAL_PORT",
                "TEMPORAL_UI_PORT", "PANEL_PORT"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(host, "the_engine", lambda: engine)
    monkeypatch.setattr(host, "the_client", lambda: True)
    started: list[str] = []
    monkeypatch.setattr(host, "run", lambda plan, **_: started.extend(n for n, _argv in plan) or 0)

    result = CliRunner().invoke(cli.app, ["up"])
    said = " ".join(result.output.split())

    assert result.exit_code == 0, said
    assert started == (["engine", "worker", "core"] if engine else ["core"])
    how = "docs/setup/one-machine.md says how to open the panel on it"
    assert how in said and "with no page of its own" in said
    assert "panel" not in said.replace(how, ""), said


@pytest.mark.parametrize("engine", [True, False], ids=["engine up", "engine down"])
@pytest.mark.parametrize("core", [True, False], ids=["core up", "core down"])
def test_the_doctor_says_that_up_starts_the_core_and_not_a_panel(engine, core):
    from beeverforge import doctor

    found = doctor._processes(SimpleNamespace(processes=lambda: {
        "engine": (engine, "localhost:7233"), "engine UI": (engine, "localhost:8233"),
        "panel": (core, "localhost:8787")}))

    assert found.ok == (engine and core)
    assert "the core" in found.message and "panel" not in f"{found.message} {found.remedy}", found


# ── a file that still holds one of the rows ──────────────────────────────────────────────────────

@pytest.mark.parametrize("row", ASKED)
def test_a_row_that_asks_for_what_is_gone_is_named_with_what_there_is_instead(row):
    said = no_longer_read({row: ASKED[row]})

    assert f"`{row}={ASKED[row]}`: no longer read" in said
    assert not [other for other in ASKED if other != row and other in said], said
    assert f"`{PANEL.port_var}`" in said and "compose override" in said


def test_every_row_that_asks_for_it_is_named_at_once():
    said = no_longer_read(ASKED)

    assert all(f"`{row}={value}`" in said for row, value in ASKED.items()), said


@pytest.mark.parametrize("rows", [{}, AS_SHIPPED, {row: "" for row in ASKED},
                                  {"BEEVERFORGE_DEFAULT_FRONT_END": " ON "}],
                         ids=["none", "as every deployment runs", "empty", "in other letters"])
def test_a_row_that_asked_for_what_there_is_is_not_told(rows):
    """`beeverforge init` wrote `BEEVERFORGE_DEFAULT_FRONT_END=on` for months: told of it at every
    upgrade, whoever never chose it would look for what they did wrong."""
    assert no_longer_read(rows) == ""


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
    done = CliRunner().invoke(cli.app, [*_INIT, "--out", str(file)])
    return done, envfile.parse(file.read_text())


def test_init_finishes_over_the_rows_of_the_way_back_and_says_they_are_not_read(monkeypatch, tmp_path):
    """AN UPGRADE IS NOT STOPPED BY THEM: the stack runs with the panel, and the rows stay where they
    are, as every row of the file does, for the person to delete."""
    done, written = _init_over(monkeypatch, tmp_path, {**ASKED, "PANEL_PORT": "9000"})

    assert done.exit_code == 0, done.output
    said = " ".join(done.output.split())
    assert "`BEEVERFORGE_CORE_PAGE=on`" in said and "no longer read" in said
    assert {row: written.get(row) for row in ASKED} == ASKED and written["PANEL_PORT"] == "9000"


@pytest.mark.parametrize("rows", [{}, AS_SHIPPED, {"PANEL_PORT": "8786"}],
                         ids=["none", "as every deployment runs", "the panel on the core's old port"])
def test_init_says_nothing_of_them_where_nobody_asked(monkeypatch, tmp_path, rows):
    done, written = _init_over(monkeypatch, tmp_path, rows)

    assert done.exit_code == 0, done.output
    assert "no longer read" not in " ".join(done.output.split())
    assert {row: written.get(row) for row in rows} == rows


def _serve(monkeypatch, environ: dict[str, str]):
    """`beeverforge serve` in a process that holds `environ`, with the server itself captured."""
    import uvicorn

    from beeverforge import cli, namespace
    from beeverforge.observability import logs

    started = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **_: started.append(app))
    monkeypatch.setattr(namespace, "announce_build", lambda _role: None)
    monkeypatch.setattr(logs, "configure", lambda: None)
    for name in ASKED:
        monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    return CliRunner().invoke(cli.app, ["serve"]).exit_code, len(started)


def test_the_core_starts_with_them_and_its_log_names_each(monkeypatch, caplog):
    """THE ONLY PLACE A PERSON MEETS THEM who edits the file and runs `docker compose up -d`. Part of
    them stopped the core while the way back existed; now nothing is left for a part to break."""
    with caplog.at_level(logging.WARNING):
        assert _serve(monkeypatch, {"BEEVERFORGE_ROLE": "panel", **ASKED}) == (0, 1)

    (said,) = [r.getMessage() for r in caplog.records
               if "BEEVERFORGE_SETTING_NO_LONGER_READ" in r.getMessage()]
    assert all(f"`{row}={value}`" in said for row, value in ASKED.items()), said


def test_the_core_says_nothing_where_nobody_asked(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        assert _serve(monkeypatch, {"BEEVERFORGE_ROLE": "panel", **AS_SHIPPED}) == (0, 1)

    assert "BEEVERFORGE_SETTING_NO_LONGER_READ" not in caplog.text


# ── preflight ────────────────────────────────────────────────────────────────────────────────────

def test_preflight_asks_for_no_port_of_the_cores_own(monkeypatch, tmp_path):
    """A row left from before names a port nothing publishes: taken, it holds nobody up."""
    monkeypatch.chdir(tmp_path)
    for _what, variable, _default in preflight.PUBLISHED_PORTS:
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.delenv("BEEVERFORGE_CORE_PORT", raising=False)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen(1)
        (tmp_path / ".env.compose").write_text(f"BEEVERFORGE_CORE_PORT={taken.getsockname()[1]}\n")
        asked = dict(preflight._probe_ports())

    assert set(asked) == {"panel", "engine UI", "engine"}


# ── a stack without the panel ────────────────────────────────────────────────────────────────────

def test_the_guides_override_leaves_the_core_alone_on_the_panels_port():
    """The compose file merged with what the guide says to write beside it: no panel is started or
    downloaded (zero replicas alone still pull the image, measured for ADR-0059 D7), and the core
    takes the very address the panel had, onto the port its command serves."""
    (shown,) = [block for block in re.findall(r"```yaml\n(.*?)```", GUIDE, flags=re.S)
                if "replicas" in block]
    override = yaml.safe_load(shown)["services"]

    assert set(override) == {"panel", "core"}
    assert override["panel"] == {"deploy": {"replicas": 0}, "pull_policy": "never"}
    (theirs,), (ours,) = SERVICES["panel"]["ports"], override["core"]["ports"]
    command = SERVICES["core"]["command"]
    assert ours.rsplit(":", 1) == [theirs.rsplit(":", 1)[0], command[command.index("--port") + 1]]


# ── what waits for it ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("script", ["install.sh", "scripts/e2e-verify.sh"])
def test_the_installer_waits_for_the_core_and_not_for_the_panels_files(script):
    """The panel's image serves `/` from the moment it starts, with no core behind it: asked for
    that, the installer said "installed" about a panel that could show nothing. THE PATH IS THE
    CORE'S, answered here by the core itself. That the pinned image passes it on, and answers an
    error while there is no core, is asked of the image in
    `test_the_panel_image_the_compose_file_pins_answers_in_front_of_the_core.py`."""
    from fastapi.testclient import TestClient

    from beeverforge.api import app

    asked = re.findall(r'curl -fsS "http://localhost:\$\{(?:port|PORT)\}(/\S*)"',
                       (dockerfiles.ROOT / script).read_text(encoding="utf-8"))
    assert asked == ["/healthz"]
    assert TestClient(app.app).get(asked[0]).status_code == 200


# ── what still names it ──────────────────────────────────────────────────────────────────────────

#: The page, the two modules that served it and led back to it, and the five rows.
GONE = re.compile("|".join([r"panel\.html", r"\bfrontend\.py\b", r"\bway_back\b", *ASKED]))
#: What a release said, what was decided, and this removal's note until a release takes it in.
HISTORY = ("CHANGELOG.md", "docs/adr/", "changes/")
#: What tells a person that the rows are no longer read, and the tests that hold the removal.
SAYS_IT_IS_GONE = {
    "beeverforge/onboarding/retired_rows.py",
    "docs/configuration.md",
    "tests/test_the_new_panel_is_what_a_deployment_opens.py",
    "tests/test_the_panel_image_the_compose_file_pins_answers_in_front_of_the_core.py",
    "tests/test_the_wheel_ships_what_the_platform_needs.py",
}


@pytest.mark.whole_tree
def test_no_other_file_names_the_page_its_modules_or_its_rows():
    """A document or a comment that sends somebody to them sends them to nothing."""
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=dockerfiles.ROOT, capture_output=True,
                            text=True, encoding="utf-8", check=True).stdout.split("\0")
    files = [name for name in listed if name and not name.startswith(HISTORY)
             and (dockerfiles.ROOT / name).is_file()]
    named = {name for name in files if GONE.search(
        (dockerfiles.ROOT / name).read_text(encoding="utf-8", errors="replace"))}

    assert "beeverforge/onboarding/retired_rows.py" in named, "nothing was read"
    assert named <= SAYS_IT_IS_GONE, sorted(named - SAYS_IT_IS_GONE)
