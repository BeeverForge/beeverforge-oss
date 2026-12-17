"""A refresh of the code map ends inside its own limit, with what it finished published.

The cause of the two refreshes cancelled at ten minutes: a merge makes the concepts that cite the
changed files stale, and the refresh re-authors each with an agent pass — up to the project's budget
of them, one after another, and each bounded only by the AGENT's wall, which is hours. Nothing in
the round knew the ten minutes existed, and everything it had written was published in one commit at
the very end, so a round that ran out lost all of it and the next one began the same list again.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest

from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.knowledge import rounds
from beeverforge.knowledge.okf import read_manifest
from beeverforge.onboarding import onboard
from beeverforge.onboarding.concepts import propose_concepts
from beeverforge.onboarding.renew import STALE_GAP, renew_concepts
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
from tests.test_knowledge_pipeline import _client_repo, _context_repo, _patch_activity, _word
from tests.test_the_merge_re_authors_what_it_invalidated import _published, _survey


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _answer(title: str, cite: str) -> str:
    return json.dumps({"type": "policy", "title": title, "what_it_does": "x",
                       "business_rules": [{"text": "r", "cites": [cite]}]})


def test_the_authoring_ends_well_before_the_refresh_s_own_limit():
    """Whatever the limit — including the ten minutes a job begun before this still gives it."""
    for limit in (timedelta(minutes=10), rounds.ROUND_CEILING):
        left = limit.total_seconds() - rounds.authoring_seconds(limit)
        assert left >= 5 * 60, f"{limit}: {left}s to survey, publish and derive the system layer"
    assert rounds.PASS_SECONDS < rounds.authoring_seconds(rounds.ROUND_CEILING), (
        "one stuck pass takes the whole round's time, every round")


def test_no_new_agent_pass_starts_once_the_round_s_time_is_gone(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.py").write_text("x = 1\n")
    clock = Clock()
    asked: list[str] = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        clock.now += 400
        return _answer(f"c{len(asked)}", "a/x.py:1")

    survey = _survey(tmp_path, "a", "b", "c", "d")
    round_ = rounds.Round(900, clock=clock)
    with rounds.running(round_):
        concepts, _ = propose_concepts(survey, ask=ask, budget=4, modules=survey.modules)
    assert len(asked) == 2 and len(concepts) == 2, "what was written before the end is kept"
    assert round_.ran_out
    # and outside a round — an onboarding — nothing bounds it, as before
    asked.clear()
    propose_concepts(survey, ask=ask, budget=4, modules=survey.modules)
    assert len(asked) == 4


def test_what_the_round_did_not_reach_is_recorded_for_the_next_one(tmp_path, monkeypatch):
    repo, bundle, _ = _published(tmp_path)
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n")
    monkeypatch.setattr(onboard, "semantic_pass_for",
                        lambda project, source: (lambda p: pytest.fail("a pass started"), "h"))
    clock = Clock()
    round_ = rounds.Round(0, clock=clock)
    with rounds.running(round_):
        done = renew_concepts(SimpleNamespace(name="p", language=None), bundle, repo,
                              commit="c2", generated_at="t")
    assert (done.broken, done.rewritten, done.left) == (1, 0, 1) and done.wrote
    [gap] = [g for g in read_manifest(bundle).gaps if g.kind == STALE_GAP]
    assert "ran out" in gap.detail and "next round" in gap.detail, gap.detail


def test_a_pass_that_does_not_end_is_stopped_with_everything_it_started(tmp_path):
    """Through the real box: the agent's wall is hours, and this pass ends in about a second."""
    box = WorktreeSandbox(root=tmp_path)
    workspace = Workspace(path=tmp_path, branch="main", base_branch="main")

    def ask(prompt: str) -> str:
        return box.run(workspace=workspace, command="sleep 60 & sleep 60", timeout=3600)[1]

    bounded = rounds.bounded(ask, box, workspace)
    began = time.monotonic()
    with rounds.running(rounds.Round(60, pass_seconds=1)):
        with pytest.raises(rounds.PassOutOfTime):
            bounded("describe it")
    assert time.monotonic() - began < 20
    # the box is not left stopped: the next pass runs
    with rounds.running(rounds.Round(60)):
        bounded_ok = rounds.bounded(
            lambda p: box.run(workspace=workspace, command="echo fine", timeout=60)[1],
            box, workspace)
        assert "fine" in bounded_ok("describe it")
    assert list(tmp_path.parent.glob(f".{tmp_path.name}.*.tmp")) == [], "a temporary was left"


def test_the_agent_pass_the_renewal_builds_is_the_bounded_one(tmp_path, monkeypatch):
    """The seam every authoring goes through (`semantic_pass_for`) hands out the bounded ask."""
    import shutil

    from beeverforge.adapters import agent
    from beeverforge.adapters.agent import registry, routes
    from beeverforge.contracts import AgentRunResult

    class Harness:
        def ask(self, *, sandbox, workspace, prompt, phase="ask"):
            code, out = sandbox.run(workspace=workspace, command="sleep 60", timeout=3600)
            return AgentRunResult(ok=code == 0, summary=out)

    monkeypatch.setattr(agent, "build_asker", lambda project: Harness())
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/true")
    monkeypatch.setattr(registry, "harness_refusals", lambda kind: {})
    monkeypatch.setattr(registry, "harness_credential", lambda kind, env: "x")
    monkeypatch.setattr(routes, "resolve_route",
                        lambda project, role: SimpleNamespace(requires=[], name="r",
                                                              missing=lambda env: []))
    from beeverforge.contracts.project import Project

    ask, mode = onboard.semantic_pass_for(Project(name="p", repo_path=str(tmp_path)), tmp_path)
    assert ask is not None, mode
    began = time.monotonic()
    with rounds.running(rounds.Round(60, pass_seconds=1)), pytest.raises(rounds.PassOutOfTime):
        ask("describe it")
    assert time.monotonic() - began < 20


# ── the activity ─────────────────────────────────────────────────────────────────────────────────

def _refresh(project: str = "p") -> str:
    return asyncio.run(acts.refresh_knowledge(KnowledgeRefreshInput(project=project)))


def test_a_refresh_that_failed_says_so_to_the_engine_with_its_cause(tmp_path, monkeypatch):
    """It answered the word "failed" and completed, so nothing was tried again and the reason was a
    traceback in a log."""
    from temporalio.exceptions import ApplicationError

    from beeverforge.knowledge import pipeline

    remote, _ = _client_repo(tmp_path)
    _patch_activity(monkeypatch, tmp_path, remote, _context_repo(tmp_path, with_docs=False))
    monkeypatch.setattr(acts, "_refresh_the_system_layer", lambda inp: "published")
    monkeypatch.setattr(pipeline, "publish_bundle", lambda *a, **k: False)
    with pytest.raises(ApplicationError, match="context repository"):
        _refresh()

    def boom(*a, **k):
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(pipeline, "publish_bundle", boom)
    with pytest.raises(ApplicationError, match="the disk is full"):
        _refresh()


def test_a_code_repository_that_cannot_be_read_is_a_failure_never_a_project_without_one(
        tmp_path, monkeypatch):
    acts_ = _patch_activity(monkeypatch, tmp_path, tmp_path / "gone.git",
                            _context_repo(tmp_path, with_docs=False))
    said = acts_._do_refresh_knowledge(KnowledgeRefreshInput(project="p"))
    assert _word(said) == "failed" and "could not be checked out" in said, said


def test_the_refresh_reads_a_checkout_of_its_own(tmp_path, monkeypatch):
    """It runs beside the next job now, and it stages its bundle inside the tree it maps: the job's
    checkout is never the one it writes in, nor one a job's sync replaces under it."""
    remote, _ = _client_repo(tmp_path)
    acts_ = _patch_activity(monkeypatch, tmp_path, remote,
                            _context_repo(tmp_path, with_docs=False))
    assert _word(acts_._do_refresh_knowledge(KnowledgeRefreshInput(project="p"))) == "published"
    assert not (tmp_path / "cache" / "p").exists()
    assert (tmp_path / "cache" / rounds.cache_key("p")).is_dir()


def test_two_refreshes_of_one_project_never_run_side_by_side(tmp_path, monkeypatch):
    """The schedule's tick and a merge's refresh write in one checkout: the second waits a moment,
    then fails with the reason, and the engine tries it again."""
    remote, _ = _client_repo(tmp_path)
    _patch_activity(monkeypatch, tmp_path, remote, _context_repo(tmp_path, with_docs=False))
    monkeypatch.setattr(acts, "_refresh_the_system_layer", lambda inp: "published")
    monkeypatch.setattr(rounds, "WAIT_FOR_THE_OTHER_SECONDS", 0.2)
    from temporalio.exceptions import ApplicationError

    with rounds.alone("p"), pytest.raises(ApplicationError, match="another refresh"):
        _refresh()
    assert _word(_refresh()) == "published"


async def test_a_refresh_given_up_by_the_engine_publishes_nothing(tmp_path, monkeypatch):
    """A cancelled activity's thread ran on, and published under a retry that had started over."""
    from temporalio.testing import ActivityEnvironment

    from beeverforge.knowledge import pipeline
    from beeverforge.onboarding import renew

    remote, _ = _client_repo(tmp_path)
    _patch_activity(monkeypatch, tmp_path, remote, _context_repo(tmp_path, with_docs=False))
    monkeypatch.setattr(acts, "_refresh_the_system_layer", lambda inp: "published")
    started, published, ended = [], [], []
    real = renew.renew_concepts

    def slow(*a, **k):
        round_ = rounds.current()
        started.append(round_)
        while round_.left() > 0:
            time.sleep(0.02)
        ended.append(True)
        return real(*a, **k)

    monkeypatch.setattr(renew, "renew_concepts", slow)
    monkeypatch.setattr(pipeline, "publish_bundle", lambda *a, **k: published.append(1) or True)
    env = ActivityEnvironment()
    beats: list[str] = []
    env.on_heartbeat = lambda *details: beats.extend(str(d) for d in details)
    running = asyncio.create_task(
        env.run(acts.refresh_knowledge, KnowledgeRefreshInput(project="p")))
    for _ in range(500):
        if started:
            break
        await asyncio.sleep(0.02)
    env.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    for _ in range(500):
        if ended:
            break
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.5)
    assert ended and not published, "a refresh nobody was waiting for published"
    assert beats, "a refresh that says nothing is noticed only at its limit"


def test_the_operators_hear_which_merge_the_map_is_behind_and_why(monkeypatch):
    from beeverforge.runtime import ready
    from beeverforge.runtime.temporal.io import KnowledgeBehindInput

    said: list[str] = []
    monkeypatch.setattr(ready, "tell_the_operators",
                        lambda project, card, sentence: said.append(sentence) or True)
    monkeypatch.setattr(acts.ProjectRegistry, "get",
                        lambda self, name: SimpleNamespace(name=name, language="pt-BR"))
    asyncio.run(acts.tell_the_operators_the_map_is_behind(
        KnowledgeBehindInput(project="p", issue="10", why="the push was refused", tries=3)))
    asyncio.run(acts.tell_the_operators_the_map_is_behind(
        KnowledgeBehindInput(project="p", why="the push was refused", tries=3)))
    assert "#10" in said[0] and "the push was refused" in said[0] and "3" in said[0]
    assert "mapa" in said[0] and "#" not in said[1], said


def test_the_map_s_checkout_never_holds_up_the_schedule():
    """The tick's ceiling holds every try of the map, then its two other passes."""
    from beeverforge.runtime.temporal import schedule as sched
    from beeverforge.runtime.temporal import workflow as wf

    built = sched._okf_schedule("p", sched.OKF_EVERY_HOURS)
    tries = wf._REFRESH_RETRY.maximum_attempts * rounds.ROUND_CEILING
    assert built.action.execution_timeout > tries + timedelta(minutes=20)
    assert built.action.execution_timeout < timedelta(hours=sched.OKF_EVERY_HOURS)


def test_the_worker_registers_the_telling():
    from beeverforge.runtime.temporal.worker import WORKER_ACTIVITIES

    assert acts.tell_the_operators_the_map_is_behind in WORKER_ACTIVITIES
