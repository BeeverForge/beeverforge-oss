# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

import pytest

from beeverforge.contracts.run import AgentRunResult

ENVELOPE = '{"does": [], "vocabulary": [], "entities": [], "invariants": [], "questions": []}'


RESULT = AgentRunResult(ok=True, summary=ENVELOPE, cost_usd=0.5, model="opus", harness="fake",
                        num_turns=3, input_tokens=100, output_tokens=20)


UNPRICED = AgentRunResult(ok=True, summary=ENVELOPE)


class _Sink:
    def __init__(self):
        self.rows = []

    def record(self, row):
        self.rows.append(row)


class _Agent:
    def __init__(self, result=RESULT):
        self.result = result
        self.prompts: list[str] = []

    def ask(self, *, sandbox, workspace, prompt, phase):
        self.prompts.append(prompt)
        return self.result


@pytest.fixture
def sink(monkeypatch) -> _Sink:
    s = _Sink()
    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink", lambda: s)
    return s


def _harness_present(monkeypatch, agent: _Agent) -> None:
    import shutil

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(shutil, "which", lambda b: "/usr/local/bin/" + b)
    monkeypatch.setattr("beeverforge.adapters.agent.build_asker", lambda p: agent)
    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.judging_worktree",
                        lambda *a, **k: object())
