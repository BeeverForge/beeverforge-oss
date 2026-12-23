"""Every door that asks the forge about a card asks it in the repository the card's change is in
(C-18, #1288).

A pipeline, its runs, the branch of a change, the rules of a merge and who may release are one
repository's. Asked of the project's own for a card of another one, each answered something true of
the wrong code: the watched pipeline "never ran" and the card was held for a person, the project's
named check could settle a merge under a policy the other repository does not declare, and a card's
pull request was looked for on a branch of the wrong repository.

Over the local rows, and over the two hosted forges' own addresses where the address is the
question.
"""
# ruff: noqa: F811 — `git_bed` is a fixture, imported by name

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge import namespace
from beeverforge.adapters.forge.local import LocalForge
from beeverforge.runtime import card_repo
from beeverforge.runtime.card_repo import branch_of
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import (
    DeployFailureInput,
    DeployStatusInput,
    DeployWatchInput,
    RunContentsInput,
)
from tests.several_repositories import API, LIB, MANIFEST, OWN, commit, git
from tests.several_repositories import shelf as _shelf
from tests.the_git_bed import git_bed  # noqa: F401 — the fixture, by name

pytestmark = pytest.mark.usefixtures("an_idle_engine_for_pickup")


@pytest.fixture
def shelf(tmp_path, monkeypatch, git_bed):
    return _shelf(tmp_path, monkeypatch, git_bed)


def _merged(shelf, *, belongs_to: str = API) -> tuple[str, str]:
    """`(card, pull request)` of a card whose change merged in `belongs_to`."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.runtime.card_repo import _runner_view

    ref = shelf.card("the list", belongs_to=belongs_to)
    pr = _opened(shelf, ref, belongs_to or OWN)
    build_forge(_runner_view(shelf.project, ref)[0]).merge_pr(pr=pr)
    return ref, pr


def _opened(shelf, ref: str, repo: str) -> str:
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.runtime.card_repo import _runner_view

    where, branch = shelf.paths[repo], branch_of(shelf.project, ref)
    git(where, "checkout", "-q", "-b", branch)
    commit(where, {"list.py": "print('the books')\n"}, "the list")
    git(where, "checkout", "-q", "main")
    return build_forge(_runner_view(shelf.project, ref)[0]).open_pr(
        head=branch, base="main", title="the list", body="")


class _Asked:
    """The forges the activities build, each with the repository it stands in, over a pipeline that
    ran green in `ran_in` alone."""

    def __init__(self, ran_in: str, monkeypatch):
        self.ran_in, self.asked = ran_in, []
        monkeypatch.setattr(acts, "_forge_for", self)

    def __call__(self, project):
        from beeverforge.adapters.forge.registry import repo_of

        at, asked, ran = repo_of(project), self.asked, self.ran_in

        class _Forge:
            def merge_commit_sha(self, *, pr):
                return "a" * 40

            def deploy_run_status(self, *, sha, workflow):
                asked.append(at)
                return ("success", "https://ci/77") if at == ran else ("none", None)

            def run_artefacts(self, *, run):
                asked.append(at)
                return [{"name": "drop"}] if at == ran else []

            def artefact_files(self, *, run, artefact, timeout):
                return []

            def deploy_failure(self, *, run):
                asked.append(at)
                return {"stage": "publish", "url": "u", "excerpt": "e"}

        return _Forge()


# ── the watch ───────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("belongs_to", [API, ""])
def test_TODAYS_RUN_the_deploy_watch_reads_the_pipeline_of_the_cards_repository(
        shelf, monkeypatch, belongs_to):
    ref = shelf.card("the list", belongs_to=belongs_to)
    forges = _Asked(belongs_to or OWN, monkeypatch)

    read = asyncio.run(acts.check_deploy_status(DeployStatusInput(
        project=OWN, issue=ref, pr_url="x", workflow="publish")))
    detail = asyncio.run(acts.deploy_failure_detail(DeployFailureInput(
        project=OWN, issue=ref, pr_url="x", workflow="publish")))

    assert read["status"] == "success" and detail["status"] == "success"
    assert set(forges.asked) == {belongs_to or OWN}


def test_what_the_green_run_published_is_read_there_too(shelf, monkeypatch):
    from beeverforge.contracts.run import ExpectedArtefact

    ref = shelf.card("the list", belongs_to=API)
    _Asked(API, monkeypatch)

    seen = asyncio.run(acts.run_contents(RunContentsInput(
        project=OWN, issue=ref, run_url="https://github.com/acme/api/actions/runs/77",
        expected=[ExpectedArtefact(criterion=1, names=["drop"])])))

    assert seen["ok"], seen


def test_the_watch_names_its_card_to_the_reader(monkeypatch):
    """A watch started before the input carried the card reads as it did."""
    from beeverforge.runtime.temporal import workflow as wf

    asked: list[DeployStatusInput] = []

    async def execute(fn, inp, **kw):
        if isinstance(inp, DeployStatusInput):
            asked.append(inp)
            return {"status": "success", "run_url": None}

    class _Workflow:
        logger = SimpleNamespace(warning=lambda *a, **k: None)

        def __getattr__(self, name):
            from datetime import UTC, datetime

            return {"now": lambda: datetime(2026, 1, 1, tzinfo=UTC), "execute_activity": execute,
                    "patched": lambda marker: True}[name]

    monkeypatch.setattr(wf, "workflow", _Workflow())
    asyncio.run(wf.DeployWatchWorkflow().run(DeployWatchInput(
        project=OWN, issue="12", pr_url="x", workflow="publish")))

    assert [(i.project, i.issue) for i in asked] == [(OWN, "12")]
    assert DeployStatusInput(project=OWN, pr_url="x", workflow="w").issue == ""


# ── the rules of its merge ──────────────────────────────────────────────────────────────────────

_NAMES_A_CHECK = MANIFEST + "merge_policy: auto\nmerge_verified_by: the-review\n"


@pytest.mark.parametrize(("belongs_to", "passed"), [(API, False), ("", True)])
def test_a_check_the_project_names_settles_no_merge_of_another_repository(
        shelf, monkeypatch, belongs_to, passed):
    """THE RULE THAT NEVER BREAKS: the other repository's manifest says a person merges, and the
    project's own named check passing on that head must not answer for them."""
    commit(shelf.paths[OWN], {namespace.MANIFEST: _NAMES_A_CHECK}, "a check settles a merge here")
    ref = shelf.card("the list", belongs_to=belongs_to)
    pr = _opened(shelf, ref, belongs_to or OWN)
    monkeypatch.setattr("beeverforge.adapters.forge.base.head_check_of",
                        lambda *a, **kw: "success")
    # on a forge that can merge the commit it passed on: no other is asked about the check
    monkeypatch.setattr(LocalForge, "force_merge_pinned", lambda *a, **kw: None, raising=False)

    assert acts._the_named_check_passed(OWN, pr) is passed


def test_the_declared_checks_are_those_of_its_repository(shelf, monkeypatch):
    declared: list[str] = []
    ref = shelf.card("the list", belongs_to=API)
    pr = _opened(shelf, ref, API)
    monkeypatch.setattr(acts, "_worker_checkout",
                        lambda project, repo: declared.append(repo) or (None, None, "", ""))
    monkeypatch.setattr(acts, "tell_declared_checks", lambda forge, manifest: forge)
    from beeverforge.adapters.forge.local import LocalForge

    monkeypatch.setattr(LocalForge, "check_findings_why", lambda self: "", raising=False)
    acts._forge_reading_declared_checks(shelf.project, pr)

    assert declared == [API]


@pytest.mark.parametrize(("forge", "url", "repository"), [
    ("github", "https://github.com/acme/api/pull/7", "acme/api"),
    ("github", "https://code.acme.example/acme/api/pull/7", "acme/api"),
    ("github", "", ""),
    ("azure", "https://dev.azure.com/acme/the%20shelves/_git/api/pullrequest/7",
     "the shelves/api"),
    ("azure", "7", "")])
def test_a_pull_requests_address_names_its_repository(forge, url, repository):
    from beeverforge.adapters.forge.azure_devops import AzureReposForge
    from beeverforge.adapters.forge.base import repository_of_change
    from beeverforge.adapters.forge.github import GitHubForge

    row = (GitHubForge("acme/web") if forge == "github" else
           AzureReposForge("web", organization="acme", project="the shelves"))

    assert repository_of_change(row, url) == repository
    assert repository_of_change(object(), url) == "", "a row that cannot say"


# ── the actions ─────────────────────────────────────────────────────────────────────────────────

def test_the_actions_read_the_manifest_and_the_forge_of_the_cards_repository(shelf):
    """The deploy check asked again, a release, who may approve it."""
    from beeverforge.actions import catalog

    commit(shelf.paths[API], {namespace.MANIFEST: MANIFEST + "prod_approvers: [bea]\n"
                              "post_merge_deploy:\n  workflow: publish-the-api\n"}, "its own")
    ref, pr = _merged(shelf)
    own = shelf.card("the page")

    project, manifest, forge = catalog._its_forge_and_manifest(OWN, ref)

    assert manifest.post_merge_deploy.workflow == "publish-the-api"
    assert project.name == OWN and forge.pr_for_head(branch_of(project, ref)) == pr
    assert forge.merge_commit_sha(pr=pr)
    assert catalog._prod_allowlist(shelf.project, ref) == ["bea"]
    assert catalog._its_forge_and_manifest(OWN, own)[1].post_merge_deploy is None
    assert catalog._prod_allowlist(shelf.project, own) == []


@pytest.mark.parametrize("has_a_manifest", [True, False])
def test_the_release_dialog_suggests_the_version_after_its_repositorys_last(shelf, monkeypatch,
                                                                           has_a_manifest):
    """With no manifest to read there, as on a panel that holds no checkout, still never the last
    version of the project's own code."""
    from beeverforge.api.app import promote_info

    monkeypatch.setattr("beeverforge.actions.catalog._env_prod_approvers", lambda: ["bea"])
    git(shelf.paths[OWN], "tag", "v1.0.0")
    git(shelf.paths[API], "tag", "v3.2.0")
    if not has_a_manifest:
        git(shelf.paths[API], "rm", "-q", namespace.MANIFEST)
        git(shelf.paths[API], "commit", "-qm", "no manifest")

    assert promote_info(OWN, shelf.card("the list", belongs_to=API))["latest_tag"] == "v3.2.0"


def test_a_merged_card_is_seen_merged(shelf):
    """What settles a card no job holds, and what the Tech Lead's tools read."""
    from beeverforge.roles import techlead_tools as tools
    from beeverforge.runtime.card_state import _forge_pull_request

    ref, pr = _merged(shelf)
    desk = SimpleNamespace(project=shelf.project)

    assert _forge_pull_request(shelf.project, ref) == ("merged", pr)
    assert tools._where(desk, ref) == (API, card_repo.branch_id(shelf.project, ref))
    assert tools._pr_of(desk, ref, {}) == pr
    assert tools._is_its_own(desk, ref, branch_of(shelf.project, ref))
    assert tools._is_its_own(desk, ref, branch_of(shelf.project, ref, 2))
    assert not tools._is_its_own(desk, ref, f"beeverforge/{ref}")


def test_the_evidence_of_its_tests_is_read_there(shelf):
    from beeverforge.lifecycle import delivered
    from beeverforge.runtime import test_evidence

    commit(shelf.paths[API], {namespace.MANIFEST: MANIFEST + "validate:\n  contract: make it\n"
                                                             "docs:\n  architecture: handbook/how.md\n"},
           "its own")
    ref, pr = _merged(shelf)

    forge, manifest = test_evidence._the_forge(shelf.project, ref)

    assert forge.pr_for_head(branch_of(shelf.project, ref)) == pr
    assert "contract" in manifest.validation, "the manifest read is another repository's"
    assert delivered._docs_folders(shelf.project, ref) != delivered._docs_folders(
        shelf.project, shelf.card("the page"))


def test_a_parked_card_is_diagnosed_on_its_own_code(shelf):
    from beeverforge.techlead import diagnosis

    ref = shelf.card("the list", belongs_to=API)
    _opened(shelf, ref, API)

    where, cloned = diagnosis._checkout(shelf.project, f"#{ref}",
                                        branch=branch_of(shelf.project, ref))

    assert cloned and (where / "list.py").exists()


def test_when_its_branch_last_moved_is_read_there(shelf):
    from beeverforge.runtime import ready

    ref = shelf.card("the list", belongs_to=API)
    ticket = shelf.tracker().get_ticket(ref)
    assert ready.branch_tip_time(shelf.project, ticket) == ""

    _opened(shelf, ref, API)

    assert ready.branch_tip_time(shelf.project, ticket)


def test_a_preview_of_a_requirement_finds_each_cards_change_in_its_repository(shelf):
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.preview import demand, siblings
    from beeverforge.product.board import read_board

    cited = ("## Objective\n\nList.\n\n## Source\n\nExecutes **REQ-0004** in `books-context` — "
             "`requirements/0004-filter.md`.\n")
    there, here = (shelf.card("the list", belongs_to=API, body=cited),
                   shelf.card("the page", body=cited))
    urls = {API: _opened(shelf, there, API), OWN: _opened(shelf, here, OWN)}
    forge = build_forge(shelf.project)
    tickets, _error = read_board(shelf.project, limit=0)

    unit = siblings.of_requirement(4, tickets, sources=[OWN, API, LIB], default_repo=OWN,
                                   forge=forge, project=shelf.project)

    assert {c.repo: c.url for c in unit.open} == urls, unit
    assert demand.branches_of(there, None, forge, project=shelf.project)[0] == {
        urls[API]: branch_of(shelf.project, there)}


# ── the split of a card, the floor and the claim ────────────────────────────────────────────────

def test_a_part_is_delivered_by_the_pull_request_of_its_own_repository(shelf):
    """The part after it starts when the forge does not show its pull request closed unmerged."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.contracts.refs import SPLIT_CHILD_MARK

    title = "part {} — the list " + SPLIT_CHILD_MARK + "9]"
    first = shelf.card(title.format(1), belongs_to=API)
    after = shelf.card(title.format(2), column="todo",
                       body=f"---\nbelongs_to: {API}\ndepends_on: ['#{first}']\n---\n\n"
                            "## Objective\n\no\n")
    pr = _opened(shelf, first, API)
    build_forge(shelf.project).close_pr(pr=pr)
    shelf.tracker().close_ticket(first, "", delivered=True)
    read = {after: shelf.tracker().get_ticket(after)}

    started = asyncio.run(acts._not_while_a_prerequisite_is_open(
        OWN, [after], [after], read, tracker=shelf.tracker()))

    assert started == [], "its pull request was closed unmerged, in the other repository"


def test_two_cards_of_two_repositories_never_wait_on_each_others_files(shelf):
    """With a lane above one: their areas may be called the same, or be unknown."""
    from beeverforge.runtime import overlap

    project = shelf.project
    here, there, beside = (shelf.card("the page"), shelf.card("the list", belongs_to=API),
                           shelf.card("another list", belongs_to=API))
    read = {r: shelf.tracker().get_ticket(r) for r in (here, there, beside)}

    kept, held = asyncio.run(acts.not_beside_an_overlapping_card(
        project, 3, [here], [there, beside], read, tracker=shelf.tracker(),
        queue_map=acts._QueueMap({}, [], [], {})))

    assert kept == [there], "nothing of the page's is in it"
    assert held[beside] == overlap.Hold(behind=there, area="unknown"), "two of one repository wait"


def test_the_projects_area_map_names_nothing_of_another_repository(shelf, monkeypatch):
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **kw: None)
    commit(shelf.paths[OWN], {namespace.MANIFEST: MANIFEST + "areas:\n  shop: ['src/shop/**']\n"},
           "its areas")
    body = "## Objective\n\nChange src/shop/list.py.\n\n## Acceptance criteria\n\n- it lists\n"
    here = shelf.card("the page", body=body, column="todo")
    there = shelf.card("the list", belongs_to=API, body=body, column="todo")

    shelf.queued()

    assert "shop" in shelf.tracker().get_ticket(here).raw.split("## Objective")[0]
    assert "shop" not in shelf.tracker().get_ticket(there).raw.split("## Objective")[0]


def test_a_card_is_claimed_as_the_card_of_its_board(shelf):
    """Two deployments share the board; a sibling project's card of the same number, in the
    repository this one belongs to, is another card."""
    from beeverforge.runtime import claims

    mine = shelf.card("the list", belongs_to=API)
    theirs = shelf.card("the api's own", name=API)
    assert mine == theirs

    assert claims._where(shelf.project, mine) == ("", mine)


def test_what_waits_for_a_card_names_it_by_its_number(shelf):
    """`#4` is one card, whichever repository it is of: in a wait, a circle, the running jobs."""
    from beeverforge.runtime import circles

    ref = shelf.card("the list", belongs_to=API)

    assert circles.keys_of(shelf.project)(f"#{ref}") == ref
