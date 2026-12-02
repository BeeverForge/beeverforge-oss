"""#58: every command that tells a checkout to build its own images carries `--profile build`.

ADR-0043 puts `base-image` and `sandbox-image` behind `profiles: ["build"]`, so `up -d --build`
without the profile builds the worker and the panel and leaves a fresh checkout with no box image.
Each surface that names the checkout's build says the profile (or `make build`); each
installation's command still has no `--build`. Fakes only: node for the panel's own function, no
Docker, no sleeps.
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

from beeverforge import api, cli, floor
from beeverforge import namespace as ns

ROOT = Path(__file__).resolve().parent.parent
PROFILED = "docker compose --env-file .env.compose --profile build up -d --build"
PANEL = (Path(api.__file__).parent / "panel.html").read_text()


def _a_build_without_the_profile(text: str) -> list[str]:
    """Every `docker compose … up -d --build` in `text` that does not carry `--profile build`."""
    flat = re.sub(r"</?code>|`", "", text)
    return [m.group(0) for m in re.finditer(r"docker compose [^\n.;]*?up -d --build", flat)
            if "--profile build" not in m.group(0)]


def _the_checkout_is_told_the_profile(text: str) -> None:
    flat = re.sub(r"</?code>|`", "", text)
    assert PROFILED in flat or "make build" in flat, f"no profile for a checkout: {text!r}"
    assert not _a_build_without_the_profile(text), _a_build_without_the_profile(text)


# ── init ────────────────────────────────────────────────────────────────────────────────────────

def test_init_names_the_profile_before_up_for_a_mounted_destination():
    line = cli._where_to_start("/out/.env.compose", " --build")
    assert "--env-file .env.compose --profile build up -d --build`" in line, line


def test_init_names_no_profile_and_no_build_for_an_installation():
    line = cli._where_to_start("/out/.env.compose", "")
    assert line.endswith("up -d`") and "--profile" not in line and "--build" not in line, line


# ── doctor ──────────────────────────────────────────────────────────────────────────────────────

def test_doctors_checkout_command_carries_the_profile(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    assert CliRunner().invoke(cli.app, ["project", "add", "demo", str(tmp_path)]).exit_code == 0
    document = {"ok": True, "checks": [], "build": {"code": "abc", "built": "Mon"}}
    monkeypatch.setattr(cli, "_perform", lambda name, **p: SimpleNamespace(ok=True, data=document))
    monkeypatch.setattr(ns, "build_disagreement", lambda role: {"panel": ("zzz", "Sun")})
    result = CliRunner().invoke(cli.app, ["doctor", "demo"])
    assert result.exit_code == 0, result.output
    out = " ".join(result.output.split())
    _the_checkout_is_told_the_profile(out)
    assert "--build" not in out[:out.index("checkout")]


# ── the floor ───────────────────────────────────────────────────────────────────────────────────

def test_the_floors_checkout_command_carries_the_profile():
    got = floor.state(
        floor.FloorInputs(jobs=[], intake={"on": False}, projects=[], inbox=[],
                          budget={"state": "ok"}, connected=True, engine_address="engine:7233",
                          now=datetime(2026, 10, 1, tzinfo=UTC),
                          build={"agree": False, "stamp": "aaa",
                                 "others": {"worker": {"stamp": "bbb"}}}), "")
    assert got.cause == "builds_disagree"
    _the_checkout_is_told_the_profile(got.detail)
    assert "--build" not in got.cmd


# ── the panel ───────────────────────────────────────────────────────────────────────────────────

def test_the_panels_split_banner_carries_the_profile_for_a_checkout():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH")
    body = PANEL[PANEL.index("function paintBuildSplit()"):]
    body = body[:body.index("\n}\n") + 3]
    build = {"agree": False, "stamp": "a", "others": {"worker": {"stamp": "b"}}}
    script = ("var el={style:{display:'?'},innerHTML:''};var $=function(){return el};"
              "var esc=function(s){return String(s)};"
              f"var engine={{build:{json.dumps(build)}}};\n" + body
              + "\npaintBuildSplit();console.log(JSON.stringify({html:el.innerHTML}));")
    got = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr[:400]
    _the_checkout_is_told_the_profile(json.loads(got.stdout)["html"])


def test_the_panels_prompts_note_carries_the_profile_for_a_checkout():
    where = PANEL[PANEL.index("They are baked into the worker image"):]
    _the_checkout_is_told_the_profile(where[:where.index("</dd>")])


# ── the docs ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("doc", ["docs/ONBOARDING.md", "docs/operations.md"])
def test_a_checkouts_build_command_in_the_docs_carries_the_profile(doc):
    text = (ROOT / doc).read_text()
    bare = [ln.strip() for ln in text.splitlines()
            if re.search(r"docker compose\b.*\bup -d --build", ln) and "--profile build" not in ln]
    assert not bare, f"{doc} tells a checkout to build without --profile build: {bare}"
