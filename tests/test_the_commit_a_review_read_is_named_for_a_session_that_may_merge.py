"""Where a project's Tech Lead is a session, every result says the commit its review read and what
holds its merge; every other project's box is asked nothing more for it.

WHY. A session decides a merge later than the walk, on the pull request as it then stands, and may
let in only what an independent review read AT THAT COMMIT. So the walk and each re-review name it,
from the checkout before the reviewer runs: what the reviewer itself commits there was read by
nobody.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.contracts.run import MergeHold
from beeverforge.runtime import boxed_job
from tests import test_a_conflict_gets_a_builder_pass_before_anybody_is_called as at_the_merge
from tests.test_the_walk_names_the_commit_its_review_read import (  # noqa: F401
    Reviewer,
    _a_git_that_knows_nobody,
    _job,
    git_bed,
    world,
)

PR = "https://forge/pr/1"


def _project(mode: str) -> Project:
    return Project(name="acme", repo_path="", tracker=ProviderRef(kind="github", repo="o/app"),
                   tech_lead={"mode": mode})


def _walked(tmp_path, world, mode: str, **more):
    reviewer = Reviewer(writes=more.pop("writes", False))
    runner, box, forge, _, origin = _job(tmp_path, world, reviewer=reviewer,
                                         takes=False, **more)
    runner.project = _project(mode)
    runner.manifest = runner.manifest.model_copy(update={"merge_policy": "human"})
    asked: list[str] = []
    real = box.run
    box.run = lambda **kw: asked.append(kw["command"]) or real(**kw)
    return runner, reviewer, origin, asked, runner.run("#41")


def test_the_walk_names_what_the_review_read_and_not_what_the_reviewer_wrote(tmp_path, world):
    _, reviewer, origin, _, result = _walked(tmp_path / "a", world, "session")
    assert result.read_at == reviewer.read_at[-1] == at_the_merge._branch_tip(origin)
    assert result.read_commit is None, "the project merges the branch, as it did"

    _, reviewer, origin, _, result = _walked(tmp_path / "b", world, "session", writes=True)
    assert result.read_at == reviewer.read_at[-1] != at_the_merge._branch_tip(origin)


def test_a_re_review_names_the_commit_it_read(tmp_path, world):
    runner, _, origin, _, first = _walked(tmp_path, world, "session")
    again = Reviewer()
    runner.reviewer = again

    read = runner.review_pr("#41", pr_url=PR, decided_from=first.decision_inputs())

    assert read.read_at == again.read_at[0] == at_the_merge._branch_tip(origin)
    assert read.read_commit == read.read_at, "every reading names the commit it read"


@pytest.mark.parametrize("mode", ["off", "on"])
def test_no_other_projects_box_is_asked_for_it(tmp_path, world, mode):
    _, _, _, asked, result = _walked(tmp_path / mode, world, mode)
    assert result.read_at == ""
    _, _, _, more, _ = _walked(tmp_path / "session", world, "session")
    assert len(more) == len(asked) + 1, "a session's box is asked one thing more, and it is that"


def test_the_result_says_what_holds_its_merge_and_a_re_review_says_it_again(tmp_path, world):
    runner, _, _, _, first = _walked(tmp_path, world, "off")
    assert first.held_by == MergeHold(kind="policy")

    read = runner.review_pr("#41", pr_url=PR, decided_from=first.decision_inputs())
    assert read.held_by == MergeHold(kind="policy") and read.auto_merge is False

    runner.manifest = runner.manifest.model_copy(update={"merge_policy": "auto"})
    read = runner.review_pr("#41", pr_url=PR, decided_from=first.decision_inputs())
    assert read.held_by is None and read.auto_merge is True
    # …and one that was handed nothing to decide on names no hold of the reading before it
    runner._held_again = MergeHold(kind="policy")
    assert runner.review_pr("#41", pr_url=PR).held_by is None


# ── a box on another machine, which is told of its project by its launcher ─────────────────────

@pytest.mark.parametrize("mode", ["session", "on"])
def test_a_remote_box_is_told_that_the_tech_lead_is_a_session(monkeypatch, mode):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import ReviewPassInput, RunJobInput

    launched: list[dict] = []
    monkeypatch.setattr(acts, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda n: _project(mode)))
    monkeypatch.setattr(acts, "_ref_repo", lambda p, i: ("o/app", i))
    monkeypatch.setattr(acts, "installed_box_traits", lambda s: SimpleNamespace(remote=True))
    monkeypatch.setattr(acts, "_remote_launch", lambda *a, **k: launched.append(
        k["extra_env"]) or RunResult(ticket_id="9", state=JobState.PR_OPEN))
    monkeypatch.setattr(acts, "_tracker_for_the_card", lambda p, i: None)
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *a, **k: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *a, **k: "events")

    acts._run_remote(RunJobInput(project="acme", issue="9", sandbox="aca"))
    acts._run_review_pass(ReviewPassInput(project="acme", issue="9", pr_url=PR, sandbox="aca"))

    assert len(launched) == 2
    for env in launched:
        assert env.get("BEEVERFORGE_TECH_LEAD", "") == ("session" if mode == "session" else "")
        cfg = boxed_job.config_from_env({**env, "BEEVERFORGE_PROJECT": "acme",
                                         "BEEVERFORGE_ISSUE": "9", "BEEVERFORGE_REPO": "o/app"})
        assert boxed_job._project_for(cfg, repo_dir=None).tech_lead.mode == (
            "session" if mode == "session" else "off")
