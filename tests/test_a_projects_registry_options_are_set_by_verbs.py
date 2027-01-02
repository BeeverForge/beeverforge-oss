"""#213: a project's identity, box and board options are set by verbs, not by editing a file.

The registry stays the operator's file, and the docs stop sending them into the worker container
with `vi`. A forge's options (`identity`, `identity_client_id`, `token_env`), the box's options
besides `image`, and `project add` take them in one command. A dry run shows the diff and writes
nothing. The doctor names the option the model does not know and where each option in effect came
from, and a guard holds every registry key a setup guide tells the reader to write to a verb.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import re

import pytest
import yaml
from typer.testing import CliRunner

from beeverforge import actions, doctor
from beeverforge.actions import catalog

ROOT = pathlib.Path(__file__).resolve().parents[1]
ADMIN = actions.Actor(id="operator", via="panel", admin=True)
DIGEST = "sha256:" + "a" * 64


def _act(name: str, **params):
    return asyncio.run(actions.perform(name, by=ADMIN, **params))


@pytest.fixture
def registered(tmp_path, monkeypatch):
    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.delenv("BEEVERFORGE_SANDBOX_IMAGE", raising=False)
    monkeypatch.delenv("BEEVERFORGE_BOX_IMAGE_NAMESPACES", raising=False)
    out = _act("project_add", project="api",
               repo_path="https://dev.azure.com/acme/Desk/_git/api")
    assert out.ok, out.message
    return path


def _project(name: str = "api"):
    from beeverforge.registry import ProjectRegistry

    return ProjectRegistry().get(name)


def _raw(path: pathlib.Path, name: str = "api") -> dict:
    return yaml.safe_load(path.read_text())["projects"][name]


# ── forge options ───────────────────────────────────────────────────────────────────────────────

def test_the_azure_forge_identity_and_client_id_are_set_by_their_row(registered):
    out = _act("project_set_forge_options", project="api",
               options={"identity": "workload", "identity_client_id": "identity-123"})

    assert out.ok, out.message
    project = _project()
    assert project.forge.options["identity"] == "workload"
    assert project.forge.options["identity_client_id"] == "identity-123"
    assert "identity" not in project.tracker.options, "the tracker axis was changed with the forge"


def test_clearing_a_forge_option_switches_the_credential_without_editing_the_file(registered):
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().set_forge_options("api", {"token_env": "ACME_ADO_PAT"})

    out = _act("project_set_forge_options", project="api",
               options=["token_env=null", "identity=workload"])

    assert out.ok, out.message
    options = _project().forge.options
    assert options["identity"] == "workload" and "token_env" not in options


@pytest.mark.parametrize("asked,word", [
    ({"identty": "workload"}, "identty"),
    ({"identity_client_id": "only-the-id"}, "identity_client_id"),
    ({"identity": "a-flag"}, "identity"),
])
def test_a_bad_forge_option_is_refused_by_name_and_nothing_is_written(registered, asked, word):
    before = registered.read_bytes()

    out = _act("project_set_forge_options", project="api", options=asked)

    assert out.code == actions.INVALID and word in out.message, out
    assert "nothing was changed" in out.message.lower()
    assert registered.read_bytes() == before


def test_forge_options_have_a_dry_run_that_prints_the_diff_and_writes_nothing(registered):
    before = registered.read_bytes()
    from beeverforge import cli

    out = CliRunner().invoke(cli.app, ["project", "set-forge-options", "api",
                                      "identity=workload", "--dry-run"])

    assert out.exit_code == 0, out.output
    assert "forge.options.identity" in out.output and "workload" in out.output
    assert registered.read_bytes() == before
    assert "identity" not in (_project().forge.options or {})


# ── box options ──────────────────────────────────────────────────────────────────────────────────

def test_the_box_options_besides_image_are_set_by_their_row(registered):
    out = _act("project_set_box_options", project="api", options={
        "env": "ANTHROPIC_FOUNDRY_RESOURCE,ACME_SCANNER_TOKEN",
        "cache_volume": "acme_cache", "network": "acme-egress",
        "cpus": "4", "memory": "8g",
        "pull_credential": "file:acme-registry", "pull_username": "ci-bot",
    })

    assert out.ok, out.message
    box = _project().box
    assert box.env == ["ANTHROPIC_FOUNDRY_RESOURCE", "ACME_SCANNER_TOKEN"]
    assert (box.cache_volume, box.network, box.cpus, box.memory) == (
        "acme_cache", "acme-egress", "4", "8g")
    assert (box.pull_credential, box.pull_username) == ("file:acme-registry", "ci-bot")


def test_what_the_box_starts_with_is_set_and_cleared_by_the_row(registered):
    assert _act("project_set_box_options", project="api", options={"privileges": "docker"}).ok
    assert _project().box.privileges == "docker"

    assert _act("project_set_box_options", project="api", options={"privileges": "null"}).ok
    assert _project().box.privileges is None


def test_setup_identity_env_asks_for_the_forge_identity_and_no_cache_volume(registered):
    before = registered.read_bytes()

    refused = _act("project_set_box_options", project="api",
                   options={"setup_identity_env": "ACME_FEED_TOKEN"})

    assert refused.code == actions.INVALID and "identity: workload" in refused.message, refused
    assert registered.read_bytes() == before

    assert _act("project_set_forge_options", project="api",
                options={"identity": "workload"}).ok
    assert _act("project_set_box_options", project="api",
                options={"setup_identity_env": "ACME_FEED_TOKEN"}).ok
    assert _project().box.setup_identity_env == "ACME_FEED_TOKEN"

    clash = _act("project_set_box_options", project="api", options={"cache_volume": "v"})
    assert clash.code == actions.INVALID and "cache_volume" in clash.message, clash
    assert _project().box.cache_volume is None
    assert _act("project_set_box_options", project="api",
                options={"setup_identity_env": "null", "cache_volume": "v"}).ok
    assert _project().box.setup_identity_env is None and _project().box.cache_volume == "v"
    clash = _act("project_set_box_options", project="api",
                 options={"setup_identity_env": "ACME_FEED_TOKEN"})
    assert clash.code == actions.INVALID and "cache_volume" in clash.message, clash


@pytest.mark.parametrize("asked,word", [
    ({"netwrok": "acme-egress"}, "netwrok"),
    ({"env": "NOT A NAME"}, "env"),
    ({"env": "ACME=x"}, "env"),
    ({"pull_credential": "a token value with spaces"}, "pull_credential"),
    ({"cpus": 4}, "cpus"),
    ({"privileges": "root"}, "privileges"),
])
def test_a_bad_box_option_is_refused_by_name_and_nothing_is_written(registered, asked, word):
    before = registered.read_bytes()

    out = _act("project_set_box_options", project="api", options=asked)

    assert out.code == actions.INVALID and word in out.message, out
    assert "nothing was changed" in out.message.lower()
    assert registered.read_bytes() == before


def test_a_credential_shape_in_a_box_option_is_not_echoed(registered):
    secret = "ghp_" + "A" * 36

    out = _act("project_set_box_options", project="api", options={"env": secret})

    assert out.code == actions.INVALID
    assert secret not in out.message and secret not in json.dumps(out.data)


def test_a_box_option_is_cleared_by_null_and_by_an_empty_value(registered):
    assert _act("project_set_box_options", project="api",
                options={"network": "acme-egress", "env": "ACME_TOKEN"}).ok

    assert _act("project_set_box_options", project="api", options={"network": "null"}).ok
    assert _act("project_set_box_options", project="api", options={"env": ""}).ok

    box = _project().box
    assert box.network is None and box.env == []
    raw = _raw(registered)["box"]
    assert raw["network"] is None and raw["env"] == []


def test_box_options_have_a_dry_run_that_prints_the_diff_and_writes_nothing(registered):
    before = registered.read_bytes()
    from beeverforge import cli

    out = CliRunner().invoke(cli.app, ["project", "set-box-options", "api",
                                      "network=acme-egress", "--dry-run"])

    assert out.exit_code == 0, out.output
    assert "box.network" in out.output and "acme-egress" in out.output
    assert registered.read_bytes() == before
    assert _project().box is None or _project().box.network is None


def test_tracker_options_have_a_dry_run_too(registered):
    before = registered.read_bytes()
    from beeverforge import cli

    out = CliRunner().invoke(cli.app, ["project", "set-tracker-options", "api",
                                      "team=Platform", "--dry-run"])

    assert out.exit_code == 0, out.output
    assert "tracker.options.team" in out.output and "Platform" in out.output
    assert registered.read_bytes() == before


def test_tracker_options_can_switch_identity_without_editing_the_file(registered):
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().set_tracker_options("api", {"token_env": "ACME_ADO_PAT"})

    out = _act("project_set_tracker_options", project="api",
               options=["token_env=null", "identity=workload"])

    assert out.ok, out.message
    options = _project().tracker.options
    assert options["identity"] == "workload" and "token_env" not in options


def test_clearing_the_forge_identity_is_refused_while_setup_identity_env_is_set(registered):
    assert _act("project_set_forge_options", project="api",
                options={"identity": "workload"}).ok
    assert _act("project_set_box_options", project="api",
                options={"setup_identity_env": "ACME_FEED_TOKEN"}).ok
    before = registered.read_bytes()

    out = _act("project_set_forge_options", project="api", options={"identity": "null"})

    assert out.code == actions.INVALID and "setup_identity_env" in out.message, out
    assert "nothing was changed" in out.message.lower()
    assert registered.read_bytes() == before
    assert _project().forge.options["identity"] == "workload"


def test_clearing_a_legacy_trackers_identity_is_refused_while_setup_identity_env_is_set(
        tmp_path, monkeypatch):
    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    path.write_text(yaml.safe_dump({"projects": {"legacy": {
        "name": "legacy",
        "repo_path": "https://dev.azure.com/acme/Deskline/_git/api",
        "tracker": {"kind": "azure_devops", "repo": "Deskline",
                    "options": {"organization": "acme", "project": "Deskline",
                                "identity": "workload"}},
        "box": {"setup_identity_env": "ACME_FEED_TOKEN"},
    }}}))
    # the entry is good as it stands: the forge inherits the tracker's identity, and it takes a write
    assert _project("legacy").forge.options["identity"] == "workload"
    assert _act("project_set_tracker_options", project="legacy", options={"team": "Desk"},
                dry_run=True).ok
    before = path.read_bytes()

    out = _act("project_set_tracker_options", project="legacy", options={"identity": "null"})

    assert out.code == actions.INVALID and "setup_identity_env" in out.message, out
    assert path.read_bytes() == before


def test_a_second_box_option_set_names_the_option_again(registered):
    assert _act("project_set_box_options", project="api",
                options={"network": "acme-egress"}).ok
    before = registered.read_bytes()

    again = _act("project_set_box_options", project="api",
                 options={"network": "acme-egress"})

    assert again.ok and again.data["changed"] is False, again
    assert "network" in again.message and "  " not in again.message, again.message
    assert registered.read_bytes() == before
    dry = _act("project_set_box_options", project="api",
               options={"network": "acme-egress"}, dry_run=True)
    assert dry.ok and "network" in dry.message and "  " not in dry.message, dry.message


# ── project add takes the same options ───────────────────────────────────────────────────────────

def test_project_add_takes_tracker_forge_and_box_options_in_one_command(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.setenv("BEEVERFORGE_SANDBOX_IMAGE", "beeverforge-python:sandbox")

    out = _act("project_add", project="api",
               repo_path="https://dev.azure.com/acme/Desk/_git/api",
               options=["tracker.team=Platform", "forge.identity=workload",
                        "box.cpus=4", "box.memory=8g",
                        "box.env=ACME_SCANNER_TOKEN"])

    assert out.ok, out.message
    project = _project()
    assert project.tracker.options["team"] == "Platform"
    assert project.forge.options["identity"] == "workload"
    assert (project.box.cpus, project.box.memory, project.box.env) == ("4", "8g",
                                                                      ["ACME_SCANNER_TOKEN"])
    # The same registration again is the answer it always was.
    again = _act("project_add", project="api",
                 repo_path="https://dev.azure.com/acme/Desk/_git/api",
                 options=["tracker.team=Platform", "forge.identity=workload",
                          "box.cpus=4", "box.memory=8g",
                          "box.env=ACME_SCANNER_TOKEN"])
    assert again.ok and again.data["changed"] is False, again


def test_project_add_cli_takes_the_same_options(tmp_path, monkeypatch):
    from beeverforge import cli

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    out = CliRunner().invoke(cli.app, [
        "project", "add", "api", "https://dev.azure.com/acme/Desk/_git/api",
        "--option", "forge.identity=workload", "--option", "box.cpus=4"])

    assert out.exit_code == 0, out.output
    assert _project().forge.options["identity"] == "workload"
    assert _project().box.cpus == "4"


@pytest.mark.parametrize("options,word", [
    (["box.netwrok=x"], "netwrok"),
    (["team=Platform"], "axis.key=value"),
    (["tracker.team=Platform", "tracker.team=Core"], "twice"),
    (["unknown.key=x"], "unknown"),
])
def test_project_add_refuses_a_bad_option_and_writes_nothing(tmp_path, monkeypatch, options, word):
    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))

    out = _act("project_add", project="api",
               repo_path="https://dev.azure.com/acme/Desk/_git/api", options=options)

    assert out.code == actions.INVALID and word in out.message, out
    assert not path.exists() or "api" not in path.read_text()


def test_a_credential_shape_in_project_add_options_is_not_echoed(tmp_path, monkeypatch):
    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    secret = "ghp_" + "A" * 36

    out = _act("project_add", project="api",
               repo_path="https://dev.azure.com/acme/Desk/_git/api",
               options={secret: "workload"})

    assert out.code == actions.INVALID
    assert secret not in out.message and secret not in json.dumps(out.data)
    assert not path.exists() or "api" not in path.read_text()


def test_project_add_again_is_safe_after_a_box_option_was_set(tmp_path, monkeypatch):
    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    where = "https://dev.azure.com/acme/Desk/_git/api"

    first = _act("project_add", project="api", repo_path=where, options=["box.cpus=4"])
    assert first.ok, first.message
    assert _act("project_set_box_options", project="api",
                options={"network": "acme-egress"}).ok
    assert _act("project_set_box_image", project="api",
                image="ghcr.io/acme/box:1.2").ok
    before = path.read_bytes()

    again = _act("project_add", project="api", repo_path=where, options=["box.cpus=4"])

    assert again.ok and again.data["changed"] is False, again
    assert path.read_bytes() == before
    different = _act("project_add", project="api", repo_path=where, options=["box.cpus=8"])
    assert different.code == actions.CONFLICT and "box" in different.message, different


def test_project_add_refuses_a_box_image_its_box_cannot_honour(tmp_path, monkeypatch):
    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")

    out = _act("project_add", project="api",
               repo_path="https://dev.azure.com/acme/Desk/_git/api",
               options=["box.image=ghcr.io/acme/box:1.2"])

    assert out.code == actions.INVALID and "cannot honour" in out.message, out
    assert not path.exists() or "api" not in path.read_text()
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    ok = _act("project_add", project="api",
              repo_path="https://dev.azure.com/acme/Desk/_git/api",
              options=["box.image=ghcr.io/acme/box:1.2"])
    assert ok.ok, ok.message
    assert _project("api").box.image == "ghcr.io/acme/box:1.2"


def test_project_add_api_takes_the_same_options(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app as panel

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")

    answered = TestClient(panel).post("/api/projects", json={
        "name": "api",
        "repo_path": "https://dev.azure.com/acme/Desk/_git/api",
        "options": ["tracker.team=Platform", "forge.identity=workload", "box.cpus=4"],
    })

    assert answered.status_code == 200, answered.text
    project = _project("api")
    assert project.tracker.options["team"] == "Platform"
    assert project.forge.options["identity"] == "workload"
    assert project.box.cpus == "4"


# ── the doctor says where each option came from and names what it does not know ─────────────────

def test_the_doctor_names_the_registry_option_sources(registered, monkeypatch):
    assert _act("project_set_box_options", project="api",
                options={"network": "acme-egress", "cpus": "4"}).ok
    assert _act("project_set_tracker_options", project="api",
                options={"team": "Platform"}).ok
    monkeypatch.setenv("BEEVERFORGE_SANDBOX_IMAGE", "ghcr.io/acme/box@sha256:" + "b" * 64)

    ok, said, remedy = doctor.project_options_line(_project())

    assert ok, (said, remedy)
    for named in ("box.network", "box.cpus", "tracker.options.team"):
        assert named in said, said
    assert "registry" in said
    assert "BEEVERFORGE_SANDBOX_IMAGE" in said, "box.image came from the environment and is not said"


def test_the_doctor_names_the_default_when_the_box_image_is_not_set(registered):
    ok, said, _ = doctor.project_options_line(_project())

    assert ok
    assert "box.image" in said and "default" in said.lower()


def test_the_doctor_fails_an_option_the_model_does_not_know(registered):
    entries = yaml.safe_load(registered.read_text())
    entries["projects"]["api"]["identty"] = "workload"
    entries["projects"]["api"]["box"] = {"netwrok": "none", "cpus": "2"}
    registered.write_text(yaml.safe_dump(entries))

    ok, said, remedy = doctor.project_options_line(_project())

    assert not ok
    assert "identty" in said and "box.netwrok" in said, said
    assert "ignored" in said.lower()
    assert registered.name in remedy or "registry" in remedy


def test_the_doctor_probe_is_wired_and_green():
    from tests.pinned_probes import a_fully_pinned_probe_set

    probes = a_fully_pinned_probe_set()
    assert probes.project_options is not None
    report = doctor.diagnose(probes)

    assert report.ok
    assert "project_options" in {f.check for f in report.findings}


# ── the docs and the guard over every key they tell the reader to write ───────────────────────────

def test_the_azure_guide_no_longer_sends_the_reader_into_the_registry_file():
    text = (ROOT / "docs/setup/azure-devops.md").read_text(encoding="utf-8")

    assert "exec worker vi" not in text
    assert "set-forge-options" in text
    assert "must still be set separately in the registry" not in text


def test_the_onboarding_guide_names_the_option_verbs():
    text = (ROOT / "docs/ONBOARDING.md").read_text(encoding="utf-8")

    assert "set-forge-options" in text
    assert "set-box-options" in text


def test_no_setup_guide_claims_a_dry_run_the_verb_does_not_have():
    azure = (ROOT / "docs/setup/azure-devops.md").read_text(encoding="utf-8")
    for line in azure.splitlines():
        if "--dry-run" in line:
            assert "set-box-image" not in line, line
    onboarding = (ROOT / "docs/ONBOARDING.md").read_text(encoding="utf-8")
    assert "Each accepts `--dry-run`" not in onboarding


def test_the_onboarding_forge_example_is_valid_for_its_github_address():
    text = (ROOT / "docs/ONBOARDING.md").read_text(encoding="utf-8")

    assert "forge.identity=workload" not in text
    assert "set-forge-options myapp identity=workload" not in text
    assert "--option forge.token_env=ACME_FORGE_TOKEN" in text
    assert "set-forge-options myapp token_env=ACME_FORGE_TOKEN" in text


def test_no_setup_guide_shows_a_box_the_box_would_refuse():
    for guide in [ROOT / "docs/reference/configuration.md", ROOT / "docs/ONBOARDING.md",
                  *sorted((ROOT / "docs/setup").glob("*.md"))]:
        for entry in _registry_sections(guide):
            box = entry.get("box")
            if not isinstance(box, dict) or not box.get("setup_identity_env"):
                continue
            assert not box.get("cache_volume"), f"{guide.name} shows setup beside cache_volume"
            assert box["setup_identity_env"] not in (box.get("env") or []), (
                f"{guide.name} shows setup_identity_env also in box.env")


def _registry_sections(path: pathlib.Path):
    text = path.read_text(encoding="utf-8")
    for block in re.findall(r"```yaml\n(.*?)```", text, re.S):
        try:
            data = yaml.safe_load(block)
        except yaml.YAMLError:
            continue
        if not isinstance(data, dict):
            continue
        entries = data.get("projects")
        if isinstance(entries, dict):
            for entry in entries.values():
                if isinstance(entry, dict):
                    yield entry
        if any(key in data for key in ("box", "tracker", "forge")):
            yield data


def test_every_key_a_setup_guide_tells_the_reader_to_write_has_a_verb():
    from beeverforge.adapters.forge.registry import settable_options as forge_options
    from beeverforge.adapters.tracker.registry import settable_options as tracker_options
    from beeverforge.doors import axes_for
    from beeverforge.project_options import BOX_OPTION_FIELDS

    registered: set[str] = set()
    for url in ("https://dev.azure.com/acme/Desk/_git/api",
                "https://github.com/acme/web.git"):
        axes = axes_for("x", url, token_env="X", work_item_type="Issue",
                        board_owner="owner", board_number="1")
        for axis in ("tracker", "forge"):
            if axis in axes:
                registered |= set(axes[axis].options)
    tracker_written = registered | set(tracker_options("azure_devops")) | set(
        tracker_options("jira"))
    forge_written = registered | set(forge_options("azure_devops")) | set(forge_options("github"))
    box_written = {"image", *BOX_OPTION_FIELDS}

    assert "project_set_box_options" in catalog.CATALOG
    assert "project_set_forge_options" in catalog.CATALOG
    guides = [ROOT / "docs/ONBOARDING.md", *sorted((ROOT / "docs/setup").glob("*.md"))]
    seen = {"box": set(), "tracker": set(), "forge": set()}
    missing = []
    for guide in guides:
        for entry in _registry_sections(guide):
            box = entry.get("box")
            if isinstance(box, dict):
                for key in box:
                    seen["box"].add(key)
                    if key not in box_written:
                        missing.append(f"{guide.name}: box.{key} has no verb that writes it")
            for axis, written in (("tracker", tracker_written), ("forge", forge_written)):
                ref = entry.get(axis)
                options = ref.get("options") if isinstance(ref, dict) else None
                if isinstance(options, dict):
                    for key in options:
                        seen[axis].add(key)
                        if key not in written:
                            missing.append(f"{guide.name}: {axis}.options.{key} has no verb "
                                           f"that writes it")
    assert all(seen.values()), f"the guides no longer show a key for each axis: {seen}"
    assert not missing, "\n  ".join(missing)


# ── what a panel may not hand a box ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("asked", [
    {"env": "BEEVERFORGE_BOT_TOKEN"},
    {"env": "ACME_SCANNER_TOKEN,BEEVERFORGE_GH_APP_KEY_CONTENT"},
    {"env": "AZURE_DEVOPS_PAT"},
    {"env": "GH_TOKEN"},
    {"env": "OPENFACTORY_BOT_TOKEN"},
    {"env": "AWS_REGION,AWS_SECRET_ACCESS_KEY"},
    {"env": "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI"},
    {"env": "IDENTITY_HEADER"},
    {"env": "ACME_FORGE_TOKEN"},
    {"pull_credential": "env:BEEVERFORGE_BOT_TOKEN"},
    {"pull_credential": "file:ACME_FORGE_TOKEN"},
])
def test_a_factory_or_forge_credential_is_never_handed_to_a_box_by_a_verb(registered, asked):
    assert _act("project_set_forge_options", project="api",
                options={"token_env": "ACME_FORGE_TOKEN"}).ok
    before = registered.read_bytes()

    out = _act("project_set_box_options", project="api", options=asked)

    assert out.code == actions.INVALID and next(iter(asked)) in out.message, out
    assert registered.read_bytes() == before


def test_the_names_a_harness_route_needs_are_still_a_boxs(registered):
    names = "CLAUDE_CODE_USE_BEDROCK,AWS_REGION,ANTHROPIC_API_KEY,OPENAI_API_KEY"

    out = _act("project_set_box_options", project="api", options={"env": names})

    assert out.ok, out
    assert _project().box.env == names.split(",")


@pytest.mark.parametrize("asked", [
    {"cache_volume": "/"},
    {"cache_volume": "/var/run/docker.sock"},
    {"cache_volume": "cache:rw"},
    {"network": "host"},
    {"network": "container:beeverforge-worker-1"},
])
def test_a_box_is_given_a_volume_or_a_network_by_name_only(registered, asked):
    before = registered.read_bytes()

    out = _act("project_set_box_options", project="api", options=asked)

    assert out.code == actions.INVALID and next(iter(asked)) in out.message, out
    assert registered.read_bytes() == before


@pytest.mark.parametrize("asked", [
    {"cache_volume": "beeverforge_state"},
    {"cache_volume": "beeverforge_beeverforge_state"},
    {"cache_volume": "acme_temporal_db"},
    {"cache_volume": "beeverforge_beeverforge_repos"},
    {"network": "beeverforge_default"},
])
def test_a_box_is_never_given_the_deployments_own_volume_or_network(registered, asked):
    before = registered.read_bytes()

    out = _act("project_set_box_options", project="api", options=asked)

    assert out.code == actions.INVALID and "deployment's own" in out.message, out
    assert registered.read_bytes() == before
    assert _act("project_set_box_options", project="api", options={
        "cache_volume": "beeverforge_cache", "network": "acme_default"}).ok


@pytest.mark.parametrize("said", ["ACME_TOKEN", "env:ACME_TOKEN"])
@pytest.mark.parametrize("box", [{"env": "ACME_TOKEN"}, {"pull_credential": "env:ACME_TOKEN"}])
def test_a_name_a_box_is_handed_never_becomes_a_credential(registered, box, said):
    """The other order of `test_a_factory_or_forge_credential_is_never_handed_to_a_box_by_a_verb`."""
    assert _act("project_set_box_options", project="api", options=box).ok
    before = registered.read_bytes()

    for name, asked in (
            ("project_set_forge_options", {"project": "api", "options": {"token_env": said}}),
            ("project_set_tracker_options",
             {"project": "api", "options": {"token_env": said}}),
            ("project_update", {"project": "api", "token_env": said}),
            ("project_add", {"project": "web", "token_env": said,
                             "repo_path": "https://dev.azure.com/acme/Desk/_git/web"}),
            ("product_start", {"project": "shop", "token_env": said,
                               "docs_repo": "https://dev.azure.com/acme/Desk/_git/shop-docs"}),
            ("product_first_source", {"project": "api", "token_env": said,
                                      "repo_path": "https://dev.azure.com/acme/Desk/_git/web"})):
        out = _act(name, **asked)
        assert out.code == actions.INVALID and "ACME_TOKEN" in out.message, (name, out)
        assert registered.read_bytes() == before, name


def test_a_credential_named_by_reference_is_no_boxs_either_and_what_stands_is_said_again(registered):
    assert _act("project_set_forge_options", project="api",
                options={"token_env": "env:ACME_FORGE_TOKEN"}).ok
    out = _act("project_set_box_options", project="api", options={"env": "ACME_FORGE_TOKEN"})
    assert out.code == actions.INVALID and "ACME_FORGE_TOKEN" in out.message, out

    # the pair written by hand in the registry is the operator's: naming it again changes nothing
    raw = yaml.safe_load(registered.read_text())
    raw["projects"]["api"]["box"] = {"env": ["ACME_FORGE_TOKEN"]}
    registered.write_text(yaml.safe_dump(raw))
    assert _act("project_set_forge_options", project="api",
                options={"token_env": "env:ACME_FORGE_TOKEN"}).ok
    for again in ("project_add", "project_update"):
        out = _act(again, project="api", token_env="ACME_FORGE_TOKEN",
                   repo_path="https://dev.azure.com/acme/Desk/_git/api")
        assert "is handed" not in out.message, out


def test_project_add_refuses_the_credential_it_names_itself_in_box_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")

    out = _act("project_add", project="web", repo_path="https://github.com/acme/web.git",
               token_env="ACME_WEB_TOKEN", options="box.env=ACME_WEB_TOKEN")

    assert out.code == actions.INVALID and "ACME_WEB_TOKEN" in out.message, out
    assert not (tmp_path / "registry.yaml").exists()


def test_scope_epic_is_a_work_item_number(registered):
    before = registered.read_bytes()

    out = _act("project_set_tracker_options", project="api", options={"scope_epic": "Payments"})

    assert out.code == actions.INVALID and "scope_epic" in out.message, out
    assert registered.read_bytes() == before
    assert _act("project_set_tracker_options", project="api", options={"scope_epic": "4120"}).ok


def test_the_package_feeds_reader_is_set_by_the_box_verb(registered):
    asked = '{"identity": "workload", "identity_client_id": "1111-2222"}'

    assert _act("project_set_box_options", project="api", options={"feeds": asked}).ok
    assert _project().box.feeds == {"identity": "workload", "identity_client_id": "1111-2222"}
    bad = _act("project_set_box_options", project="api", options={"feeds": "a-token"})
    assert bad.code == actions.INVALID and "feeds" in bad.message, bad
    assert _act("project_set_box_options", project="api", options={"feeds": "null"}).ok
    assert _project().box.feeds is None
