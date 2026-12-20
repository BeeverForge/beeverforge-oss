"""#963: a pull request's checks are read when the App may not read GitHub Actions.

`gh pr checks` asks GitHub for the workflow of every check, whatever `--json` names: its one query
carries `checkSuite{workflowRun{workflow{name}}}` (cli/cli v2.83.2, `api/query_builder.go`). An App
without Actions: Read is refused that field, `gh` drops the whole answer, and a pull request with
one GitHub Actions check never read as green or red.

`gh` here is a real program on PATH that answers as GitHub did: it refuses every query that names
`workflowRun`, and answers one that does not.
"""

from __future__ import annotations

import json
import logging
import os
import stat
import sys

import pytest
from temporalio.testing import ActivityEnvironment

from beeverforge.adapters.forge import github
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import MergeCheckInput
from tests.pinned_probes import a_fully_pinned_probe_set

PR = "https://github.com/acme/x/pull/7"

_GH = r'''#!{python}
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
REFUSED = os.environ.get("FAKE_GH_REFUSAL") or (
    "GraphQL: Resource not accessible by integration (node.statusCheckRollup.nodes.0.commit."
    "statusCheckRollup.contexts.nodes.0.checkSuite.workflowRun)")
query = next((a for a in args if a.startswith("query=")), "")
if args[:2] == ["pr", "checks"] or "workflowRun" in query:
    sys.exit(REFUSED)
if args[:2] == ["api", "graphql"]:
    pages = json.load(open(os.environ["FAKE_GH_PAGES"]))
    after = next((a.split("=", 1)[1] for a in args if a.startswith("after=")), "")
    print(json.dumps(pages[int(after or 0)]))
    sys.exit(0)
sys.exit("unexpected: " + " ".join(args))
'''


def _run(name, conclusion="SUCCESS", *, status="COMPLETED", required=True, suite="s1",
         started="2026-12-01T10:00:00Z"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion,
            "startedAt": started, "isRequired": required, "checkSuite": {"id": suite},
            "detailsUrl": f"https://github.com/acme/x/actions/runs/1/job/{name}"}


def _status(context, state="SUCCESS", *, required=True):
    return {"__typename": "StatusContext", "context": context, "state": state,
            "targetUrl": "https://ci.example/1", "isRequired": required}


def _page(nodes, *, following=""):
    return {"data": {"repository": {"pullRequest": {"commits": {"nodes": [{"commit": {
        "statusCheckRollup": None if nodes is None else {"contexts": {
            "pageInfo": {"hasNextPage": bool(following), "endCursor": following},
            "nodes": nodes}}}}]}}}}}


@pytest.fixture
def gh(tmp_path, monkeypatch):
    """`answer(*pages)` sets what GitHub lists; returns the calls made so far."""
    program = tmp_path / "bin" / "gh"
    program.parent.mkdir()
    program.write_text(_GH.replace("{python}", sys.executable))
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_LOG", str(tmp_path / "calls"))
    monkeypatch.setenv("FAKE_GH_PAGES", str(tmp_path / "pages.json"))
    for name in ("GH_HOST", "GITHUB_HOST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(github, "_SAID_NO_ACTIONS_READ", {}, raising=False)

    def answer(*pages):
        (tmp_path / "pages.json").write_text(json.dumps(pages))
        return lambda: [json.loads(line)
                        for line in (tmp_path / "calls").read_text().splitlines()]
    return answer


def _forge() -> GitHubForge:
    return GitHubForge("acme/x", token="t")


def test_every_check_is_listed_with_its_bucket_and_state_when_the_workflow_is_refused(gh):
    gh(_page([_run("test", "FAILURE"), _run("docs", "SKIPPED", required=False),
              _run("slow", None, status="IN_PROGRESS"), _run("old", "CANCELLED"),
              _status("license/cla", "PENDING")]))

    rows = _forge().pr_checks(pr=PR)

    assert [(r["name"], r["bucket"], r["state"], r["blocking"]) for r in rows] == [
        ("test", "fail", "FAILURE", True), ("docs", "skipping", "SKIPPED", False),
        ("slow", "pending", "IN_PROGRESS", True), ("old", "cancel", "CANCELLED", True),
        ("license/cla", "pending", "PENDING", True)]
    assert {r["kind"] for r in rows} == {"unknown"}
    assert rows[0]["url"] == "https://github.com/acme/x/actions/runs/1/job/test"


@pytest.mark.parametrize("conclusion, verdict, action", [
    ("SUCCESS", "success", "wait"), ("FAILURE", "failure", "ask")])
async def test_the_decision_reads_green_and_red_from_those_rows(gh, monkeypatch, conclusion,
                                                                verdict, action):
    gh(_page([_run("test", conclusion)]))
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: {"p": object()})
    monkeypatch.setattr(acts, "_forge_reading_declared_checks", lambda _project, _url: _forge())

    decided = await ActivityEnvironment().run(acts.read_ci_checks,
                                              MergeCheckInput(project="p", pr_url=PR))

    assert (decided.verdict, decided.action) == (verdict, action)


def test_the_aggregate_reads_the_same_checks(gh):
    gh(_page([_run("test"), _run("e2e", "FAILURE", required=False)]))
    assert _forge().pr_ci_status(pr=PR) == "success"


def test_the_warning_names_the_permission_once_for_a_pull_request(gh, caplog):
    gh(_page([_run("test")]))
    with caplog.at_level(logging.WARNING):
        for _poll in range(3):
            _forge().pr_checks(pr=PR)
        _forge().pr_checks(pr=PR.replace("/7", "/8"))

    said = [r.getMessage() for r in caplog.records if "Actions: Read" in r.getMessage()]
    assert len(said) == 2, said
    assert "/pull/7" in said[0] and "/pull/8" in said[1]
    assert "not repaired from its log" in said[0]


def test_the_refused_read_is_not_repeated_by_one_adapter(gh):
    calls = gh(_page([_run("test")]))
    _forge().pr_checks(pr=PR)
    assert [c[:2] for c in calls()] == [["pr", "checks"], ["api", "graphql"], ["api", "graphql"]]


def test_every_page_of_checks_is_read(gh):
    gh(_page([_run("a")], following="1"), _page([_run("b", "FAILURE")]))
    assert [r["name"] for r in _forge().pr_checks(pr=PR)] == ["a", "b"]


def test_a_check_run_again_counts_once_and_two_workflows_of_one_name_count_apart(gh):
    """The newest of one suite is the check's answer. Two suites may be two workflows, and which
    they are is what GitHub refused to say: neither hides the other."""
    gh(_page([_run("test", "FAILURE"), _run("test", started="2026-12-01T11:00:00Z"),
              _run("test", "FAILURE", suite="s2", started="2026-12-01T09:00:00Z")]))
    assert [r["bucket"] for r in _forge().pr_checks(pr=PR)] == ["pass", "fail"]


def test_a_pull_request_with_no_checks_has_none(gh):
    gh(_page(None))
    assert _forge().pr_checks(pr=PR) == []


@pytest.mark.parametrize("refusal", [
    "GraphQL: Resource not accessible by integration (node.statusCheckRollup)",
    "HTTP 502: Bad Gateway (https://api.github.com/graphql)"])
def test_another_refusal_is_still_an_unreadable_answer(gh, monkeypatch, refusal):
    """Without Checks: Read nothing can be listed, and that is never "no checks"."""
    gh(_page([_run("test")]))
    monkeypatch.setenv("FAKE_GH_REFUSAL", refusal)
    with pytest.raises(RuntimeError, match="gh pr checks failed"):
        _forge().pr_checks(pr=PR)


def test_an_answer_that_is_not_a_list_of_checks_is_unreadable(gh):
    gh({"data": {"repository": {"pullRequest": None}}})
    with pytest.raises(RuntimeError, match="not the pull request's checks"):
        _forge().pr_checks(pr=PR)


# ---- the doctor's line ------------------------------------------------------------------------

@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "code"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
    return root


def _app(granted):
    from beeverforge.adapters.github_app import GitHubAppTokenProvider

    app = GitHubAppTokenProvider.__new__(GitHubAppTokenProvider)
    app.permissions = lambda: granted
    return GitHubForge("acme/x", token_provider=app.token)


def test_the_doctor_warns_that_the_permission_is_missing(checkout):
    from beeverforge import doctor
    from beeverforge.adapters.forge.base import unread_checks_of

    said = unread_checks_of(_app({"checks": "read", "contents": "write"}), checkout)
    report = doctor.diagnose(a_fully_pinned_probe_set(ci_read=lambda: said))

    found = next(f for f in report.findings if f.check == "ci_read")
    assert found.ok and "Actions: Read" in found.note and "not repaired from its log" in found.note
    assert not [f for f in doctor.diagnose(a_fully_pinned_probe_set()).findings
                if f.check == "ci_read"], "a repository with nothing missing has no such line"


@pytest.mark.parametrize("granted", [{"checks": "read", "actions": "read"},
                                     {"checks": "read", "actions": "write"}, None])
def test_the_doctor_says_nothing_of_a_permission_held_or_not_read(checkout, granted):
    from beeverforge.adapters.forge.base import unread_checks_of

    assert unread_checks_of(_app(granted), checkout) == ""


def test_a_repository_without_workflows_needs_no_such_permission(tmp_path):
    from beeverforge.adapters.forge.base import unread_checks_of

    assert unread_checks_of(_app({"checks": "read"}), tmp_path) == ""


def test_a_forge_that_cannot_be_asked_is_a_red_line_and_not_a_traceback(checkout):
    from beeverforge import doctor
    from beeverforge.contracts.project import Project, ProviderRef

    probes = doctor.probes_for(Project(
        name="p", repo_path=str(checkout), tracker=ProviderRef(kind="github", repo="acme/api"),
        forge=ProviderRef(kind="nobodys_forge", repo="acme/api")))
    report = doctor.diagnose(a_fully_pinned_probe_set(ci_read=probes.ci_read))

    found = next(f for f in report.findings if f.check == "ci_read")
    assert not found.ok and "nobodys_forge" in found.message


def test_the_real_doctor_asks_the_projects_forge(checkout, monkeypatch):
    from beeverforge import doctor
    from beeverforge.adapters.forge import registry as forges
    from beeverforge.contracts.project import Project, ProviderRef

    monkeypatch.setattr(forges, "build_forge", lambda *_a, **_k: _app({"checks": "read"}))
    monkeypatch.setattr("beeverforge.factory.resolve_repo_path", lambda _p: str(checkout))
    probes = doctor.probes_for(Project(
        name="p", repo_path=str(checkout), tracker=ProviderRef(kind="github", repo="acme/x")))

    assert "Actions: Read" in probes.ci_read()
