"""#1235: `env rehearse` on a key-based Foundry project gives its box what the harness needs.

The rehearsal box is built with `extra_env` reduced to the NAMES of the harness's own route
(`box_prove._route_names(resolve_route(project))`), and two defects left that list without the
Foundry credential:

  1. `BEEVERFORGE_HARNESS_ENDPOINT` made `resolve_route` return `declared` BEFORE it looked at the
     harness, with no `requires`, so the list was empty: the box held no provider variable, Claude
     Code called the Anthropic API, and that API refused the Foundry deployment's name. A deployment
     that set the override before #245 gave Foundry its own route still has it.
  2. The `foundry` route requires its switch and its resource, and not its key (Entra ID credentials
     inside the box authenticate with no variable), so the key was never on the list either.

A real ticket was never affected: the job box receives the whole of `box.env`. Only the rehearsal
box, which carries the route's names and nothing else, had the problem.
"""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import pytest

from beeverforge.adapters.agent.routes import ENDPOINT_OVERRIDE, resolve_route
from beeverforge.box_prove import _route_names
from beeverforge.contracts.project import BoxConfig, Project, ProviderRef
from beeverforge.contracts.run import AgentRunResult
from beeverforge.onboarding import firstrun as fr
from tests.test_onboarding_firstrun import APPROVED, FakeBox, FakeReviewer, _manifest, _probes

HOST = "https://acme-ai.services.ai.azure.com"
FOUNDRY = {"CLAUDE_CODE_USE_FOUNDRY": "1", "ANTHROPIC_FOUNDRY_RESOURCE": "acme-ai"}
KEY = "ANTHROPIC_FOUNDRY_API_KEY"
MODELS = ("ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
          "ANTHROPIC_DEFAULT_HAIKU_MODEL")
DEPLOYMENT = "acme-sonnet-deployment"


def _project(**kw) -> Project:
    return Project(name="acme", repo_path="/tmp/acme", **kw)


# ── defect 1: the override replaces the endpoint and nothing else ────────────────────────────────

#: One environment per route the override can sit on top of. The harness is `claude_code` unless
#: the row says otherwise.
ROUTES = [
    pytest.param({}, {}, id="anthropic"),
    pytest.param({"ANTHROPIC_BASE_URL": "https://llm.corp.internal/v1"}, {}, id="gateway"),
    pytest.param({"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-2"}, {}, id="bedrock"),
    pytest.param({"CLAUDE_CODE_USE_VERTEX": "1", "CLOUD_ML_REGION": "europe-west4"}, {},
                 id="vertex"),
    pytest.param(FOUNDRY, {}, id="foundry"),
    pytest.param({}, {"harness": "opencode", "model": "azure/acme"}, id="opencode-azure"),
    pytest.param({}, {"harness": "codex"}, id="codex"),
]


@pytest.mark.parametrize("env, kw", ROUTES)
def test_the_override_replaces_only_the_endpoint(env, kw):
    """`declared` is the route the harness would take, with the operator's host in place of the one
    this module would have guessed. MUTATION: return `AuthRoute(name="declared", ...)` with no
    `requires` again, before the harness is read, and every row goes red by name."""
    project = _project(**kw)
    under = resolve_route(project, env=env)

    declared = resolve_route(project, env={**env, ENDPOINT_OVERRIDE: "https://vpce.example.net"})

    assert declared.name == "declared"
    assert declared.endpoint == "https://vpce.example.net"
    assert declared.requires == under.requires
    assert declared.unresolved == ()
    assert _route_names(declared) == _route_names(under)
    assert declared.missing({}) == under.missing({})


def test_a_route_that_could_not_name_its_host_is_not_unresolved_once_declared():
    """The override IS the host, so the variable the route could not resolve it from is no longer
    missing. MUTATION: keep `unresolved` from the underlying route and this goes red."""
    bare = {"CLAUDE_CODE_USE_FOUNDRY": "1"}
    assert resolve_route(_project(), env=bare).unresolved == ("ANTHROPIC_FOUNDRY_RESOURCE",)

    declared = resolve_route(_project(), env={**bare, ENDPOINT_OVERRIDE: HOST})

    assert declared.unresolved == ()
    assert declared.endpoint == HOST


def test_a_declared_foundry_route_still_asks_for_its_switch_and_resource():
    """The refusal a key-less box earned before the override is not lost to it."""
    declared = resolve_route(_project(), env={**FOUNDRY, ENDPOINT_OVERRIDE: HOST})

    assert declared.missing({}) == ["CLAUDE_CODE_USE_FOUNDRY",
                                    "ANTHROPIC_FOUNDRY_RESOURCE or ANTHROPIC_FOUNDRY_BASE_URL"]
    assert declared.missing(FOUNDRY) == []


def test_a_declared_gateway_still_carries_the_gateways_url():
    """The gateway is chosen by its URL, which no requirement lists: `_route_names` adds it by the
    route's name, and `declared` is not named `gateway`. MUTATION: key that on `route.name` alone
    and this goes red — the rehearsal box would call Anthropic with the gateway's key."""
    env = {"ANTHROPIC_BASE_URL": "https://llm.corp.internal/v1"}

    declared = resolve_route(_project(), env={**env, ENDPOINT_OVERRIDE: "https://vpce.example.net"})

    assert "ANTHROPIC_BASE_URL" in _route_names(declared)


def test_a_declared_gateways_url_is_named_when_the_box_withholds_it():
    """The same reading in `box prove`: a box that runs no image hands the harness the gateway's URL
    only when `box.env` names it, and the proof says so by name. Under `declared` it said nothing,
    because the URL was asked for by the route's name. MUTATION: key `_withheld_not_in` on
    `route.name` and this goes red."""
    from beeverforge.box_prove import _withheld_not_in

    worker = {"ANTHROPIC_BASE_URL": "https://llm.corp.internal/v1", "ANTHROPIC_API_KEY": "k",
              ENDPOINT_OVERRIDE: "https://vpce.example.net"}
    declared = resolve_route(_project(), env=worker)

    needed, _others = _withheld_not_in(declared, present={}, worker=worker)

    assert needed[0] == ("ANTHROPIC_BASE_URL",), needed


def test_an_override_names_what_to_do_when_the_route_it_replaces_is_incomplete():
    """`declared`'s remedy used to say only that the override names an endpoint, which answers
    nothing once the route is missing a variable inside the box."""
    declared = resolve_route(_project(), env={**FOUNDRY, ENDPOINT_OVERRIDE: HOST})

    assert ENDPOINT_OVERRIDE in declared.remedy
    assert "CLAUDE_CODE_USE_FOUNDRY" in declared.remedy


# ── defect 2: the Foundry route carries the credential in use, and the model names ───────────────

def test_foundry_carries_its_key_and_its_model_names_without_requiring_them():
    """OPTIONAL: Entra ID credentials inside the box authenticate with no variable set, and
    demanding one would refuse that deployment (`resolve_route`'s own comment). CARRIED: a name
    costs nothing where no value answers, and a key held in a mounted file (#742) has no variable
    on the worker for a check on the worker to find.
    MUTATION: drop the key from the route's optional names and this goes red."""
    route = resolve_route(_project(), env=FOUNDRY)

    carried = _route_names(route)
    assert KEY in carried
    assert all(name in carried for name in MODELS)
    assert all(KEY not in group and not set(MODELS) & set(group) for group in route.requires)
    assert route.missing(FOUNDRY) == []


def test_only_the_foundry_route_carries_the_foundry_names():
    """The other routes' lists did not move: a gateway's box is not handed Foundry's key."""
    for env in ({}, {"ANTHROPIC_BASE_URL": "https://gw/v1"},
                {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-2"}):
        carried = _route_names(resolve_route(_project(), env=env))
        assert KEY not in carried and not set(MODELS) & set(carried), (env, carried)


# ── the rehearsal box, built the way the live wiring builds it ───────────────────────────────────

def _foundry_project(tmp_path: Path, **kw) -> Project:
    repo = tmp_path / "app"
    repo.mkdir(exist_ok=True)
    return Project(
        name="acme", repo_path=str(repo), model=DEPLOYMENT,
        tracker=ProviderRef(kind="github", repo="acme/app"),
        box=BoxConfig(image="python:3.12", env=["CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_FOUNDRY_RESOURCE",
                                                KEY, *MODELS, "SYSTEM_ACCESSTOKEN"]),
        **kw)


def _worker_on_foundry(monkeypatch, *, override: bool, key: bool = True) -> None:
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.delenv("BEEVERFORGE_TOOLBOX_VOLUME", raising=False)
    for name, value in FOUNDRY.items():
        monkeypatch.setenv(name, value)
    if key:
        monkeypatch.setenv(KEY, "k-from-the-worker")
    for name in MODELS:
        monkeypatch.setenv(name, DEPLOYMENT)
    if override:
        monkeypatch.setenv(ENDPOINT_OVERRIDE, HOST)


@pytest.mark.parametrize("override", [True, False], ids=["override-set", "override-empty"])
def test_the_rehearsal_box_carries_the_foundry_route_and_its_key(monkeypatch, tmp_path, override):
    """The probe in the issue, answered through the live wiring: the box is built with the Foundry
    switch, the resource, the credential in use and the model names, whether or not the worker
    still carries the override — and with nothing else the client named.
    MUTATION: in `probes_for._build_box`, pass `extra_env=()` and this goes red."""
    _worker_on_foundry(monkeypatch, override=override)
    p = fr.probes_for(_foundry_project(tmp_path), image="python:3.12")

    box = p.build_box()

    carried = set(getattr(box, "extra_env", ()))
    assert {"CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_FOUNDRY_RESOURCE", KEY, *MODELS} <= carried
    assert "SYSTEM_ACCESSTOKEN" not in carried, carried
    assert carried == set(p.route_env_names())


def test_the_model_the_job_box_is_told_is_the_one_the_rehearsal_executor_is_told(
        monkeypatch, tmp_path):
    """The registry `model:` reaches the harness as `--model`, and the rehearsal builds its executor
    with the same `build_executor` a job does: the deployment's name is the same on both sides, and
    what the issue's round lacked was the provider switch the name only means anything under."""
    _worker_on_foundry(monkeypatch, override=True)
    project = _foundry_project(tmp_path)
    p = fr.probes_for(project, image="python:3.12")

    from beeverforge.adapters.agent.registry import build_executor, model_for

    assert model_for(project, "executor") == DEPLOYMENT
    assert p.executor().executor_model == build_executor(project).executor_model == DEPLOYMENT


# ── what the report says ─────────────────────────────────────────────────────────────────────────

def test_a_name_the_route_carries_is_not_reported_as_withheld():
    """`workspace` listed EVERY name in `box.env` as withheld, carried or not. It was true while the
    route carried nothing; once it carries the key it would say the opposite of what the box holds.
    MUTATION: report `client_box_env()` whole again and this goes red."""
    p, _ = _probes(
        client_env=("CLAUDE_CODE_USE_FOUNDRY", KEY, "GITHUB_TOKEN", "SYSTEM_ACCESSTOKEN"),
        route_env=("CLAUDE_CODE_USE_FOUNDRY", KEY), reviewer=FakeReviewer())

    stage = next(s for s in fr.rehearse(p, consent=APPROVED).stages if s.name == "workspace")

    assert "2 name(s) from this project's `box.env` were WITHHELD" in stage.message, stage.message
    assert "GITHUB_TOKEN" in stage.message and "SYSTEM_ACCESSTOKEN" in stage.message
    assert KEY not in stage.message and "CLAUDE_CODE_USE_FOUNDRY" not in stage.message
    assert "carrying only the harness route's 2 variable name(s)" in stage.message


def test_a_round_whose_box_env_is_all_carried_says_nothing_was_withheld():
    p, _ = _probes(client_env=("CLAUDE_CODE_USE_FOUNDRY", KEY),
                   route_env=("CLAUDE_CODE_USE_FOUNDRY", KEY), reviewer=FakeReviewer())

    stage = next(s for s in fr.rehearse(p, consent=APPROVED).stages if s.name == "workspace")

    assert "WITHHELD" not in stage.message, stage.message


# ── the round, end to end, with a harness that behaves as Claude Code did ────────────────────────

class FoundryHarness:
    """A stub that answers as the real Claude Code answered in the issue, from what crosses into
    its box: the names `extra_env` lists, whose values the worker holds (the container box passes a
    name only when a value answers — `ContainerSandbox._passthrough`)."""

    max_turns = 200

    def __init__(self) -> None:
        self.model = DEPLOYMENT

    def execute(self, *, sandbox, workspace, context):  # noqa: ARG002
        crossing = {n for n in getattr(sandbox, "extra_env", ()) if os.environ.get(n)}
        if "CLAUDE_CODE_USE_FOUNDRY" not in crossing:
            return AgentRunResult(
                ok=False, summary=f"There's an issue with the selected model ({self.model}). It "
                                  f"may not exist or you may not have access to it.")
        if KEY not in crossing:
            return AgentRunResult(ok=False, summary="Foundry refused the request: no credential")
        return AgentRunResult(ok=True, summary="added one test", cost_usd=0.2, num_turns=5)


class BoxThatKnowsItsEnv(FakeBox):
    def __init__(self, extra_env=()) -> None:
        super().__init__()
        self.extra_env = tuple(extra_env)


@pytest.mark.parametrize("override", [True, False], ids=["override-set", "override-empty"])
def test_a_round_on_a_key_based_foundry_project_reaches_the_diff(monkeypatch, tmp_path, override):
    """`env rehearse --yes` stopped at `agent` in under three seconds and never reached `diff`.
    The pieces under test are the live ones — `probes_for`, its route and its box — and what is
    faked is docker, the harness and the dollar. MUTATION: either defect back and the round stops at
    `agent` again, with the message the issue printed."""
    _worker_on_foundry(monkeypatch, override=override)
    boxes: list[BoxThatKnowsItsEnv] = []

    def _build_sandbox(*_args, **kw):
        boxes.append(BoxThatKnowsItsEnv(kw.get("extra_env", ())))
        return boxes[-1]

    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.build_sandbox", _build_sandbox)
    live = fr.probes_for(_foundry_project(tmp_path), image="python:3.12")
    p = dataclasses.replace(
        live, box_ready=lambda: (True, "proven", ""), gates_already_proven=lambda: True,
        manifest=lambda: _manifest(), executor=FoundryHarness, reviewer=FakeReviewer,
        context=lambda ticket, ws: object(),  # noqa: ARG005
        past_runs=lambda: None, bot=lambda: type("_Bot", (), {"name": "B", "email": "b@x"})(),
        turn_cap_enforced=lambda: True)

    run = fr.rehearse(p, consent=APPROVED)

    stages = {s.name: s for s in run.stages}
    assert stages["agent"].ok, stages["agent"].message
    assert stages["diff"].ok and stages["diff"].reached, stages["diff"].message
    assert boxes and set(boxes[0].extra_env) >= {"CLAUDE_CODE_USE_FOUNDRY", KEY}
