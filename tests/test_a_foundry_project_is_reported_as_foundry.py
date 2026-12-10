"""#245: Claude Code reaches Claude on Microsoft Foundry natively, and the routes now say so.

Before, `CLAUDE_CODE_USE_FOUNDRY` was read by nobody, so a Foundry project fell through to the
last branch and was reported as `anthropic` — the worker proved `api.anthropic.com`, and the panel
told the operator their Anthropic subscription was paying.
"""

from __future__ import annotations

from beeverforge.adapters.agent.routes import declared_route, resolve_route
from beeverforge.contracts.project import Project

FOUNDRY = {"CLAUDE_CODE_USE_FOUNDRY": "1", "ANTHROPIC_FOUNDRY_RESOURCE": "acme-ai"}


def _project(**kw) -> Project:
    return Project(name="p", repo_path="/tmp/p", **kw)


def test_foundry_resolves_to_the_resources_host_even_with_an_oauth_token():
    route = resolve_route(_project(), env={**FOUNDRY, "CLAUDE_CODE_OAUTH_TOKEN": "t"})
    assert route.name == "foundry"
    assert route.endpoint == "https://acme-ai.services.ai.azure.com"


def test_a_base_url_is_the_endpoint():
    route = resolve_route(_project(), env={
        **FOUNDRY, "ANTHROPIC_FOUNDRY_BASE_URL": "https://acme-ai.example.net/anthropic"})
    assert route.name == "foundry"
    assert route.endpoint == "https://acme-ai.example.net/anthropic"


def test_a_base_url_alone_is_enough():
    route = resolve_route(_project(), env={
        "CLAUDE_CODE_USE_FOUNDRY": "1", "ANTHROPIC_FOUNDRY_BASE_URL": "https://h.example.net"})
    assert route.endpoint == "https://h.example.net"
    assert route.unresolved == ()


def test_a_falsey_flag_is_not_foundry():
    route = resolve_route(_project(), env={**FOUNDRY, "CLAUDE_CODE_USE_FOUNDRY": "0"})
    assert route.name == "anthropic"


def test_a_box_without_the_resource_is_refused_by_name():
    route = resolve_route(_project(), env={"CLAUDE_CODE_USE_FOUNDRY": "1"})
    assert route.endpoint == "" and route.unresolved == ("ANTHROPIC_FOUNDRY_RESOURCE",)
    assert route.missing({"CLAUDE_CODE_USE_FOUNDRY": "1"}) == [
        "ANTHROPIC_FOUNDRY_RESOURCE or ANTHROPIC_FOUNDRY_BASE_URL"]
    assert route.missing({}) == ["CLAUDE_CODE_USE_FOUNDRY",
                                 "ANTHROPIC_FOUNDRY_RESOURCE or ANTHROPIC_FOUNDRY_BASE_URL"]
    assert route.missing(FOUNDRY) == []


def test_without_a_key_the_remedy_says_entra_id_and_the_route_is_not_refused():
    route = resolve_route(_project(), env=FOUNDRY)
    assert route.missing(FOUNDRY) == []
    assert "ANTHROPIC_FOUNDRY_API_KEY" in route.remedy
    assert "Entra ID" in route.remedy


def test_declared_route_reads_foundry_from_box_env():
    project = _project(box={"env": ["CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_FOUNDRY_RESOURCE"]})
    assert declared_route(project) == "foundry"


def test_the_panels_auth_line_renders_foundry(monkeypatch):
    from tests.test_the_panel_says_which_harness import _axes, _registered

    _registered(monkeypatch, box={"env": ["CLAUDE_CODE_USE_FOUNDRY"]})
    assert _axes("p")[2] == "foundry"


def test_the_proof_probes_the_foundry_host(monkeypatch):
    from beeverforge import box_prove as bp
    from tests.test_the_harness_endpoint_is_the_clients import _probes

    route = resolve_route(_project(), env=FOUNDRY)
    proof = bp.prove("p", "img", _probes(auth_route=lambda: route,
                                         harness_reachable=lambda: (False, "000")))
    net = [f for f in proof.findings if f.check == "network"][0]
    assert "acme-ai.services.ai.azure.com" in net.message
    assert "api.anthropic.com" not in net.message
