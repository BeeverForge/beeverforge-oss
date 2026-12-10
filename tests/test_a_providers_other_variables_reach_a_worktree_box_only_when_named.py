"""The rest of a provider's variables reach a worktree box only when `box.env` names them (#885).

#472 withheld the switches. The gateway URL, Foundry's resource and endpoint, the regions, the model
ids and the credentials `_scrubbed_env` did not already remove still passed from the worker's
environment to every project's box, so a project on one provider received another's gateway, region
and model ids. The Foundry switch itself is a switch the routes read (#245), so it is on
`_PROVIDER_SWITCH_VARS` and its test is the switches' own.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.sandbox.worktree import _PROVIDER_ROUTE_VARS, _scrubbed_env

EXPECTED = (
    "ANTHROPIC_BASE_URL", "ANTHROPIC_FOUNDRY_RESOURCE",
    "ANTHROPIC_FOUNDRY_BASE_URL", "ANTHROPIC_FOUNDRY_API_KEY",
    "AWS_REGION", "AWS_DEFAULT_REGION", "CLOUD_ML_REGION", "VERTEX_REGION",
    "ANTHROPIC_VERTEX_PROJECT_ID",
    "ANTHROPIC_MODEL", "ANTHROPIC_SMALL_FAST_MODEL", "ANTHROPIC_SMALL_FAST_MODEL_AWS_REGION",
    "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_AUTH_TOKEN", "AWS_BEARER_TOKEN_BEDROCK", "GOOGLE_APPLICATION_CREDENTIALS",
)


def test_the_list_holds_every_expected_variable_with_a_reason():
    assert set(EXPECTED) <= set(_PROVIDER_ROUTE_VARS)
    for name, why in _PROVIDER_ROUTE_VARS.items():
        assert why.strip(), f"{name} is listed with no reason"


def test_the_harness_login_is_never_on_the_list():
    # the container box passes these by default; a subscription login must keep reaching the box
    assert "ANTHROPIC_API_KEY" not in _PROVIDER_ROUTE_VARS
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in _PROVIDER_ROUTE_VARS


@pytest.mark.parametrize("name", EXPECTED)
def test_a_variable_the_project_does_not_name_does_not_reach_the_box(name, monkeypatch):
    monkeypatch.setenv(name, "from-the-worker")

    assert name not in _scrubbed_env()
    assert name not in _scrubbed_env(("SOMETHING_ELSE",))


@pytest.mark.parametrize("name", EXPECTED)
def test_a_variable_the_project_names_reaches_the_box(name, monkeypatch):
    monkeypatch.setenv(name, "from-the-worker")

    assert _scrubbed_env((name,))[name] == "from-the-worker"
