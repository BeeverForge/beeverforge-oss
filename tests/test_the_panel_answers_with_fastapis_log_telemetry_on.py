"""The panel answers while FastAPI writes its log telemetry (#925).

WHAT BROKE. fastapi requires opentelemetry-api for the telemetry it carries, with no upper bound.
opentelemetry-api 1.46.0 (2026-12-04) made `get_logger`'s arguments after the name keyword-only
and moved `ProxyLoggerProvider` out of `opentelemetry._logs._internal`. fastapi still recognises
the unconfigured provider by that old path, so on 1.46 it took it for a configured one, turned its
log telemetry on for every request and called `_logs.get_logger("fastapi", version, provider,
schema_url=...)` by position. That raises `TypeError` inside the app, and every route of a fresh
install or image answered 500 with no OpenTelemetry configured at all. An environment made the day
before kept 1.45 and kept working, so nothing on an existing machine showed it.

THE RULES THIS FILE HOLDS:

  · the package bounds opentelemetry-api below 1.46, and still admits the release before it;
  · the opentelemetry-api installed here is one that bound admits;
  · the panel answers a request with 200 while FastAPI's log telemetry runs. The test hands
    FastAPI a configured logger provider of its own, the case a deployment that sets one up meets,
    so the call runs on every opentelemetry-api, not only where fastapi's version-dependent check
    turns it on by mistake. On 1.46.0 the same request raises the `TypeError` above.
"""

from __future__ import annotations

import tomllib
from importlib.metadata import version
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from beeverforge.observability import health

ROOT = Path(__file__).resolve().parent.parent

#: The first release whose `get_logger` refuses fastapi's positional call.
BROKEN = "1.46.0"
#: The release before it, which a fresh install resolved until 2026-12-04.
WORKING = "1.45.3"


def _telemetry_requirement() -> Requirement:
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    found = [r for r in map(Requirement, declared)
             if canonicalize_name(r.name) == "opentelemetry-api"]
    assert len(found) == 1, (
        f"pyproject.toml declares opentelemetry-api {len(found)} times among the package's own "
        f"dependencies, so nothing bounds the release fastapi passes arguments to: {declared}")
    return found[0]


def test_the_package_bounds_the_telemetry_api_below_the_release_that_broke_every_request():
    specifier = _telemetry_requirement().specifier
    assert not specifier.contains(BROKEN), (
        f"opentelemetry-api {BROKEN} is admitted ({specifier or 'no bound'}): a fresh install "
        f"resolves it, and fastapi's positional `get_logger` call answers every request with a 500")
    assert specifier.contains(WORKING), (
        f"the bound {specifier} refuses opentelemetry-api {WORKING} too, the release a fresh "
        f"install resolved before {BROKEN}; fastapi asks for 1.44 or later")


def test_the_telemetry_api_installed_here_is_one_the_bound_admits():
    installed = version("opentelemetry-api")
    specifier = _telemetry_requirement().specifier
    assert specifier.contains(installed), (
        f"opentelemetry-api {installed} is installed, and the package's bound {specifier} refuses "
        f"it: this environment was made without the bound, and its panel answers every request "
        f"with a 500. Install again with `make install`.")


@pytest.fixture
def client(tmp_path: Path, monkeypatch) -> TestClient:
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    from beeverforge.api.app import app

    return TestClient(app)


def test_the_panel_answers_a_request_while_fastapis_log_telemetry_runs(client, monkeypatch):
    pytest.importorskip("fastapi.telemetry",
                        reason="this fastapi carries no telemetry, so it never calls get_logger")
    from opentelemetry import _logs

    class ConfiguredLoggerProvider(_logs.LoggerProvider):
        """A provider set up by somebody: neither the proxy nor the no-op one."""

        def get_logger(self, name, version=None, schema_url=None, attributes=None):
            return _logs.NoOpLoggerProvider().get_logger(name, version=version,
                                                         schema_url=schema_url,
                                                         attributes=attributes)

    provider = ConfiguredLoggerProvider()
    asked: list[tuple] = []
    get_logger = _logs.get_logger

    def counted(*args, **kwargs):
        asked.append(args)
        return get_logger(*args, **kwargs)

    monkeypatch.setattr(_logs, "get_logger_provider", lambda: provider)
    monkeypatch.setattr(_logs, "get_logger", counted)

    answer = client.get(health.LIVE_PATH)

    assert answer.status_code == 200, answer.text
    assert asked, (
        "FastAPI served the request without asking opentelemetry for a logger, so this test no "
        "longer runs the call the bound in pyproject.toml exists for. Read that bound's comment: "
        "it may be time to lift it.")
