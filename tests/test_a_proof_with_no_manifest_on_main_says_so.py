"""`box prove` on a repository whose main line has no manifest yet is a state, not a fault: it says in
one sentence that there is nothing to prove, names the open pull request that brings the manifest
when there is one, and logs no traceback."""

from __future__ import annotations

import logging

import the_git_bed
from the_git_bed import a_repository_with_files

from beeverforge import box_prove
from beeverforge.contracts.project import Project, ProviderRef

git_bed = the_git_bed.git_bed
PR = "https://forge.example/acme/ledger/pullrequest/3361"


def _the_run(tmp_path, monkeypatch, git_bed, *, open_pr: str | None):
    root = a_repository_with_files(git_bed, tmp_path / "ledger", {"README.md": "x"})
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path / "proofs"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    where = ProviderRef(kind="github", repo="acme/ledger")
    project = Project(name="ledger", repo_path=str(root), tracker=where, forge=where)
    monkeypatch.setattr(box_prove, "_the_open_proposal", lambda view: open_pr)
    return box_prove.prove_the_box(project, sandbox="worktree")


def test_no_manifest_is_one_sentence_that_names_the_open_pull_request(
        tmp_path, monkeypatch, git_bed, caplog):
    with caplog.at_level(logging.DEBUG):
        run = _the_run(tmp_path, monkeypatch, git_bed, open_pr=PR)

    assert run.proof is None and not run.busy
    assert "no manifest" in run.refused and PR in run.refused
    assert "env apply" not in run.refused, "the remedy is the pull request, not a command to run"
    assert "Traceback" not in caplog.text and not [r for r in caplog.records if r.exc_info]


def test_no_manifest_and_no_pull_request_says_how_one_is_made(tmp_path, monkeypatch, git_bed):
    run = _the_run(tmp_path, monkeypatch, git_bed, open_pr="")

    assert "no manifest" in run.refused and "env apply" in run.refused


def test_a_forge_that_cannot_be_asked_still_gives_the_sentence(tmp_path, monkeypatch, git_bed):
    run = _the_run(tmp_path, monkeypatch, git_bed, open_pr=None)

    assert "no manifest" in run.refused and "env apply" in run.refused


def test_the_open_proposal_is_the_pull_request_the_forge_has_for_the_onboarding_branch(
        monkeypatch):
    asked: list = []

    class Forge:
        def pr_for_head(self, branch, repo=""):
            asked.append((branch, repo))
            return PR

        def pr_status(self, pr, repo=""):
            return "active"

    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", lambda *a, **k: Forge())
    where = ProviderRef(kind="github", repo="acme/ledger")
    project = Project(name="ledger", repo_path="/r", tracker=where, forge=where)

    assert box_prove._the_open_proposal(project) == PR
    assert asked and asked[0][1] == "acme/ledger"


def test_a_forge_that_cannot_be_asked_is_no_answer_and_no_failure(monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("no route")

    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", broken)
    where = ProviderRef(kind="github", repo="acme/ledger")

    assert box_prove._the_open_proposal(
        Project(name="ledger", repo_path="/r", tracker=where, forge=where)) is None
