"""#57: an installation from published images is never told to run `up -d --build`.

An installation has `docker-compose.yml` and `.env.compose` and no `docker/` directory, so
`--build` there cannot build anything (ADR-0043 decision 2: plain `up -d` is the installation's
path, `--build` the contributor's). Four surfaces used to say it to everybody: the panel's
build-split banner and its prompts note, the floor's `builds_disagree` cause, `doctor`'s two lines
about a stale half, and `box status`'s no-toolchain line. None of them can tell which it is
speaking to (each runs inside a container), so each names both commands and says whose each is.

Fakes only: node for the panel's own function, no Docker, no sleeps.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

import beeverforge.box_prove as bp
from beeverforge import api, cli, floor
from beeverforge import namespace as ns

PULL = "docker compose --env-file .env.compose pull"
UP = "docker compose --env-file .env.compose up -d"
BUILD = "docker compose --env-file .env.compose --profile build up -d --build"

PANEL = (Path(api.__file__).parent / "panel.html").read_text()


def _installation_part(text: str) -> str:
    """What is said before the checkout's half — the part an installation reads. The checkout's
    half is introduced by the word `checkout`."""
    return text[:text.index("checkout")] if "checkout" in text else text


def _the_checkout_is_told(text: str) -> None:
    assert BUILD in text, "a checkout is not told how to rebuild from its own source"
    assert "checkout" in text[max(0, text.index(BUILD) - 140):text.index(BUILD) + 140], (
        "the build command does not say it is a checkout's")


def _the_installation_is_told(text: str) -> None:
    assert "pull" in text and "up -d" in text
    assert "--build" not in _installation_part(text), "the installation's half names --build"
    assert "published images" in text or "installation" in text, "it does not say who it is for"


# ── the panel ───────────────────────────────────────────────────────────────────────────────────

def _paint(build):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH")
    body = PANEL[PANEL.index("function paintBuildSplit()"):]
    body = body[:body.index("\n}\n") + 3]
    script = ("var el={style:{display:'?'},innerHTML:''};var $=function(){return el};"
              "var esc=function(s){return String(s)};"
              f"var engine={{build:{json.dumps(build)}}};\n" + body
              + "\npaintBuildSplit();console.log(JSON.stringify({html:el.innerHTML}));")
    got = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr[:400]
    return json.loads(got.stdout)["html"]


def test_the_panels_split_banner_tells_an_installation_to_pull_and_up():
    html = _paint({"agree": False, "stamp": "a", "others": {"worker": {"stamp": "b"}}})
    _the_installation_is_told(html)
    assert PULL in html and f"{UP}</code>" in html.replace("<code>", "")


def test_the_panels_split_banner_tells_a_checkout_to_rebuild():
    _the_checkout_is_told(_paint({"agree": False, "stamp": "a",
                                  "others": {"worker": {"stamp": "b"}}}).replace("<code>", "")
                          .replace("</code>", ""))


def _prompts_note() -> str:
    where = PANEL[PANEL.index("They are baked into the worker image"):]
    return re.sub(r"</?code>|</?b>", "", where[:where.index("</dd>")])


def test_the_panels_prompts_note_tells_an_installation_to_pull_and_up():
    note = _prompts_note()
    assert PULL in note and UP in note
    assert "--build" not in _installation_part(note)


def test_the_panels_prompts_note_tells_a_checkout_to_rebuild():
    _the_checkout_is_told(_prompts_note())


# ── the floor ───────────────────────────────────────────────────────────────────────────────────

def _builds_disagree():
    return floor.state(
        floor.FloorInputs(jobs=[], intake={"on": False}, projects=[], inbox=[],
                          budget={"state": "ok"}, connected=True, engine_address="engine:7233",
                          now=datetime(2026, 10, 1, tzinfo=UTC),
                          build={"agree": False, "stamp": "aaa",
                                 "others": {"worker": {"stamp": "bbb"}}}), "")


def test_the_floors_builds_disagree_command_is_the_installations():
    got = _builds_disagree()
    assert got.cause == "builds_disagree"
    assert "--build" not in got.cmd
    assert PULL in got.cmd and UP in got.cmd


def test_the_floors_builds_disagree_detail_names_the_checkouts_rebuild():
    _the_checkout_is_told(_builds_disagree().detail)


# ── doctor ──────────────────────────────────────────────────────────────────────────────────────

def _doctor(monkeypatch, tmp_path, disagreeing):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    assert CliRunner().invoke(cli.app, ["project", "add", "demo", str(tmp_path)]).exit_code == 0
    document = {"ok": True, "checks": [], "build": {"code": "abc", "built": "Mon"}}
    monkeypatch.setattr(cli, "_perform", lambda name, **p: SimpleNamespace(ok=True, data=document))
    monkeypatch.setattr(ns, "build_disagreement", lambda role: disagreeing)
    result = CliRunner().invoke(cli.app, ["doctor", "demo"])
    assert result.exit_code == 0, result.output
    return " ".join(result.output.split())


def test_doctor_tells_an_installation_to_pull_and_up_for_both_of_its_lines(monkeypatch, tmp_path):
    out = _doctor(monkeypatch, tmp_path, {"panel": ("zzz", "Sun")})
    lines = [ln for ln in re.split(r"(?=· )", out) if "build" in ln and "·" in ln]
    assert len(lines) == 2, lines
    for line in lines:
        _the_installation_is_told(line)
        assert PULL in line and UP in line


def test_doctor_tells_a_checkout_to_rebuild_for_both_of_its_lines(monkeypatch, tmp_path):
    out = _doctor(monkeypatch, tmp_path, {"panel": ("zzz", "Sun")})
    lines = [ln for ln in re.split(r"(?=· )", out) if "this worker runs" in ln or "DIFFERENT" in ln]
    assert len(lines) == 2
    for line in lines:
        _the_checkout_is_told(line)


# ── box status ──────────────────────────────────────────────────────────────────────────────────

def _no_toolchain_line() -> str:
    status = bp.BoxStatus(project="acme", repository="", key="acme", state="valid",
                          proof=bp.Proof(project="acme", image="ghcr.io/acme/box:1", ok=True,
                                         digest="sha256:" + "a" * 64, toolchain="", findings=None,
                                         at="2026-10-01T09:00:00Z"))
    return next(ln for ln in status.lines() if "no toolchain line" in ln)


def test_box_status_tells_an_installation_to_pull_the_box_image_by_name():
    """The box image is not a service of the stack (ADR-0043 §2: behind `profiles: ["build"]`), so
    `compose pull` would not fetch it: the installation pulls the very image the proof names."""
    line = _no_toolchain_line()
    assert "`docker pull ghcr.io/acme/box:1`" in _installation_part(line), line
    assert "--build" not in _installation_part(line)


def test_box_status_tells_a_checkout_to_build_the_box_with_its_profile():
    """Without `--profile build`, `up -d --build` leaves the box image as it was (ADR-0043)."""
    line = _no_toolchain_line()
    profiled = "docker compose --env-file .env.compose --profile build up -d --build"
    assert profiled in line, line
    assert "make build" in line
    assert "checkout" in line[:line.index(profiled)]
    assert line.count("up -d --build") == 1, "a --build without the profile is named too"
