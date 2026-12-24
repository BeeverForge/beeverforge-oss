# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.runtime import test_evidence as evidence
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (
    ASKER,
    _tracker,
)

PR = "https://github.com/acme/app/pull/15"


MERGE = "c0ffee" * 6 + "beef"


REVOKED = "tests/test_revocation.py::test_a_live_connection_is_cut"


BODY = ("## Objective\n\nRevoked access ends at once.\n\n## Acceptance criteria\n\n"
        "- a live connection is cut\n- a new one is refused\n\n"
        "```yaml\nacceptance_criteria:\n  - a live connection is cut\n  - a new one is refused\n"
        "```\n")


class Forge:
    """A forge that answers what it is told to. `runs`: `{id: what test_run answers}`."""

    def __init__(self, runs=None, *, checks=("77",), trunk=(), latest=None, down=False):
        self.runs, self.checks, self.trunk = runs or {}, checks, list(trunk)
        self.latest, self.down = latest or [], down
        self.dispatched: list[tuple[str, str]] = []

    def _ask(self):
        if self.down:
            raise ConnectionError("the forge did not answer")

    def pr_for_head(self, head, repo=""):
        self._ask()
        return PR

    def merge_commit_sha(self, *, pr):
        return MERGE

    def pr_checks(self, *, pr):
        return [{"name": "ci", "url": f"https://github.com/acme/app/actions/runs/{i}/job/1"}
                for i in self.checks]

    def deploy_runs(self, *, workflow, branch, limit=20):
        return self.trunk

    def contains(self, *, sha, commit):
        return None if commit == "unknown" else commit != "before"

    def test_run(self, *, run, timeout):
        found = self.runs[run]
        if isinstance(found, Exception):
            raise found
        return found

    def latest_run(self, *, workflow):
        return self.latest.pop(0) if len(self.latest) > 1 else self.latest[0]

    def dispatch_workflow(self, *, workflow, ref):
        self._ask()
        self.dispatched.append((workflow, ref))


def _run(run="77", *, tests=(), status="success", **more) -> dict:
    return {"id": run, "name": "checks", "url": f"https://github.com/acme/app/actions/runs/{run}",
            "sha": "abc1234567890def", "branch": "feat/15", "at": "2026-12-13T20:05:00Z",
            "status": status, "tests": None if tests is None else
            [{"name": n, "result": r} for n, r in tests], **more}


@pytest.fixture
def given(deployment, monkeypatch):
    """`given(forge, job=…, deploy=…)`: the card, and what the forge and the engine answer."""
    monkeypatch.setenv("TEMPORAL_ADDRESS", "engine.test:7233")

    def make(forge, *, job=None, deploy="deploy.yml", e2e=None, named=True):
        card = _tracker(deployment).create_ticket(
            title="Revoked access", body=BODY, requester=ASKER).lstrip("#")
        manifest = SimpleNamespace(
            base_branch="main", e2e_workflow=e2e,
            post_merge_deploy=SimpleNamespace(workflow=deploy, env="dev") if deploy else None)
        monkeypatch.setattr(evidence, "_the_forge", lambda project, card: (forge, manifest))
        if named and job is None:
            job = {}
        if named:
            job = {**job, "named_tests": job.get("named_tests") or [
                {"criterion": 1, "test": REVOKED, "found": True, "collected": True}]}

        def engine(project, ref):
            if isinstance(job, Exception):
                raise job
            return job or {}

        monkeypatch.setattr(evidence, "_on_the_engine", engine)
        return card

    return make
