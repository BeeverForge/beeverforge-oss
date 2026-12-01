"""A job that parks at its own merge says which pull request it parked on.

The workflow ends a job whose pull request a person merged or closed while it waited, at its next
pass — and it can read only a pull request it was told about. The rebase-conflict hold carried the
branch and not the pull request, so after a person merged it by hand a `resume` ran the whole job
again from `spec_validation`. Driven through `JobRunner._auto_merge` itself, with a box and a forge
that answer what the deployment's did.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import JobState, RunResult
from beeverforge.orchestrator.machine import JobRunner

PR = "https://github.com/acme/app/pull/12"


def _runner(rebase: str):
    def hold(ticket, owner, reason, state, **extra):
        return RunResult(ticket_id=ticket.id, state=state, note=reason, **extra)

    return SimpleNamespace(
        sandbox=SimpleNamespace(rebase_onto_base=lambda **_k: rebase),
        forge=SimpleNamespace(push_remote=lambda: "origin"),
        _hold=hold, _emit=lambda *a, **k: None, _set_state=lambda *a, **k: None,
        _validate=lambda ws, ticket: (
            [], [SimpleNamespace(passed=False, advisory=False, name="test")]))


@pytest.mark.parametrize("rebase", ["conflict", "rebased"])
def test_a_hold_after_the_rebase_names_the_pull_request(rebase):
    ticket = SimpleNamespace(id="10")
    held = JobRunner._auto_merge(_runner(rebase), ticket, None, PR, "main", "beeverforge/10",
                                 RunResult(ticket_id="10", state=JobState.PR_OPEN, pr_url=PR),
                                 None)
    assert held is not None and held.state == JobState.ON_HOLD, held
    assert held.pr_url == PR, f"the {rebase} hold does not say which pull request: {held.note}"


@pytest.mark.parametrize(("said", "who"), [
    ('{"mergedBy": {"login": "hermes"}}', "hermes"),
    ('{"mergedBy": null}', ""),
    ("not json", ""),
])
def test_github_names_who_merged_a_pull_request(monkeypatch, said, who):
    """Who ended it is what the note on the card names; a forge that cannot say answers `""`."""
    import subprocess

    from beeverforge.adapters.forge.github import GitHubForge

    asked: list[list[str]] = []

    def gh(self, args, *a, **k):
        asked.append(args)
        return subprocess.CompletedProcess(["gh", *args], 0, said, "")

    monkeypatch.setattr(GitHubForge, "_gh", gh)
    assert GitHubForge("acme/app", token="t").pr_ended_by(pr=PR) == who
    assert asked and "mergedBy" in asked[0], asked
