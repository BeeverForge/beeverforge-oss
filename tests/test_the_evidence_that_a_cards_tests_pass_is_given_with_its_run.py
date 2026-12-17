"""Asked for the evidence that a card's tests pass, the factory gives the run, its commit, the tests
and their results.

SEEN ON A DEPLOYMENT: to close a requirement's condition a person asked the product owner for the
record of a passing run of two cards' tests — the run, the commit, the date, the test names and
results, and which environment it ran in. The role could read none of it and handed the request to
the operators.

THE RULES, held here on the real board, the real journal and the real forge adapters (what is stood
in for is the forge's answers, the engine's job and the model):
  * the answer is the run with its link, its commit, its date, its environment and each named test
    with its result — from the project's pipeline, and from the job's own run of the checks;
  * what no check reports is said as that: a check that passed is not each test's own result;
  * what could not be read is said as such, never as "there is none";
  * when no run holds each result, a run of the pipeline on the current version is offered, one
    that deploys never; it runs only after a yes of somebody who may, and its result is told in the
    same words.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from beeverforge.runtime import test_evidence as evidence
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    _tracker,
    deployment,
)

PR = "https://github.com/acme/app/pull/15"
RUN_URL = "https://github.com/acme/app/actions/runs/77"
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


HELD = _run(tests=[("tests.test_revocation.test_a_live_connection_is_cut", "passed"),
                   ("tests.test_revocation.test_a_new_one_is_refused", "passed"),
                   ("tests.test_other.test_export", "skipped")])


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
        monkeypatch.setattr(evidence, "_the_forge", lambda project: (forge, manifest))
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


GATES = [{"name": "lint", "command": "ruff check .", "passed": True},
         {"name": "test", "command": "pytest -q", "passed": True}]


# ── the run, its commit, its date, its environment and its tests ────────────────────────────────

def test_the_pipelines_run_is_given_with_its_link_commit_date_and_each_named_test(
        deployment, given):
    card = given(Forge({"77": HELD}), job={"validations": GATES, "pr_url": PR,
                                           "ended": "2026-12-13T19:40:11+00:00"})
    found = evidence.of_card(deployment, card)
    text = evidence.told(found, language="en")
    assert f"The tests it names: `{REVOKED}`." in text
    assert ("**The project's pipeline `checks`**, run 77, on 2026-12-13 20:05 UTC, on commit "
            "`abc123456789` of `feat/15`: it passed. 2 tests passed, 0 failed, 1 skipped. "
            f"{RUN_URL}\n- `{REVOKED}`: passed") in text, text
    # THE JOB'S OWN RUN, FOR WHAT IT IS: where it ran, the change, and what a check does not say
    assert "in the factory's isolated environment, on the change before its merge" in text
    assert "on 2026-12-13 19:40 UTC" in text and f"({PR} (merged as commit `c0ffeec0ffee`))" in text
    assert "`lint` passed, `test` passed" in text
    assert "the check does not report each test's own result" in text
    assert found.whole and not found.offers and "I can run" not in text


def test_a_failed_test_is_said_failed_and_so_is_one_nobody_named(deployment, given):
    card = given(Forge({"77": _run(status="failure", tests=[
        ("tests.test_revocation.test_a_live_connection_is_cut", "passed"),
        ("tests.test_revocation.test_a_live_connection_is_cut[tls]", "failed"),
        ("tests.test_other.test_export", "failed")])}))
    text = evidence.told(evidence.of_card(deployment, card), language="en")
    assert f"- `{REVOKED}`: FAILED" in text, "one failed case of a test was read as a pass"
    assert "it failed. 1 tests passed, 2 failed" in text
    assert "Failed: `tests.test_other.test_export`" in text


def test_the_newest_run_on_the_default_branch_that_contains_the_merge_comes_first(
        deployment, given):
    trunk = [{"id": "90", "sha": "later", "status": "pending"},
             {"id": "88", "sha": "after", "status": "success"},
             {"id": "80", "sha": "before", "status": "success"}]
    card = given(Forge({"77": HELD, "88": _run("88", tests=[], branch="main")}, trunk=trunk))
    found = evidence.of_card(deployment, card)
    assert [r.id for r in found.runs] == ["88", "77"]
    text = evidence.told(found, language="en")
    assert "of `main`: it passed. It published no test results." in text


def test_a_run_from_before_the_merge_is_never_given_for_the_change(deployment, given):
    trunk = [{"id": "80", "sha": "before", "status": "success"}]
    card = given(Forge({"77": HELD, "80": _run("80", branch="main")}, trunk=trunk))
    found = evidence.of_card(deployment, card)
    assert [r.id for r in found.runs] == ["77"] and not found.unread
    # …and one nobody could place is not given either, and said as not read
    trunk = [{"id": "81", "sha": "unknown", "status": "success"}]
    card = given(Forge({"77": HELD, "81": _run("81", branch="main")}, trunk=trunk))
    found = evidence.of_card(deployment, card)
    assert [r.id for r in found.runs] == ["77"] and found.unread == ("pipeline",)


def test_a_card_that_names_no_test_is_answered_with_the_whole_runs_counts(deployment, given):
    card = given(Forge({"77": HELD}), named=False)
    found = evidence.of_card(deployment, card)
    assert found.whole and found.named == ()
    assert "The card names no test of its own" in evidence.told(found, language="en")


def test_the_job_is_read_from_its_journal_when_the_engine_no_longer_keeps_it(deployment, given):
    from beeverforge.paths import events_file

    card = given(Forge(checks=()), named=False)
    path = events_file(deployment, card)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps({"kind": kind, "message": said, "ts": ts}) for
                              kind, said, ts in [
        ("validation", "test: FAIL", "2026-12-01T09:00:00+00:00"),
        ("note", "the \"validation\" starts again", "2026-12-01T09:01:00+00:00"),
        ("validation", "test: PASS", "2026-12-01T09:10:00+00:00")]), encoding="utf-8")
    found = evidence.of_card(deployment, card)
    assert found.job.checks == (("test", "passed"),), "an earlier attempt's result was given"
    assert "on 2026-12-01 09:10 UTC" in evidence.told(found, language="en")


@pytest.mark.parametrize(("named", "result", "same"), [
    ("tests/test_revocation.py::test_cut", "tests.test_revocation.test_cut", True),
    ("tests/test_revocation.py::test_cut", "tests/test_revocation.py::test_cut[tls]", True),
    ("tests/test_revocation.py::test_cut", "test_cut", True),
    ("tests/test_revocation.py::test_cut", "tests.test_revocation.test_cut_twice", False),
    ("tests/test_revocation.py::test_cut", "tests.test_export.test_cut", False),
    ("tests/Access/RevocationTests.cs", "ACM.Access.RevocationTests.CutsALiveConnection", True),
    ("tests/Access/RevocationTests.cs", "ACM.Access.RevocationTestsOld.Cuts", False),
    # …A NAME WRITTEN AS A SENTENCE: another test that only begins with it is another test
    ("web/session.test.ts::signs out", "session signs out", True),
    ("web/session.test.ts::signs out", "web/session.test.ts.session > signs out", True),
    ("web/session.test.ts::session > signs out", "session signs out", True),
    ("web/session.test.ts::signs out (by hand)", "session signs out (by hand)", True),
    ("web/session.test.ts::signs out", "session signs out twice", False),
    ("web/session.test.ts::signs out", "session out signs", False),
    ("tests/Access/RevocationTests.cs::Cuts", "ACM.Access.RevocationTests.Cuts(user: \"a b\")",
     True),
])
def test_a_named_test_is_found_by_its_own_name_however_the_runner_writes_it(named, result, same):
    assert evidence.holds(named, result) is same


# ── what could not be read ─────────────────────────────────────────────────────────────────────

def test_what_could_not_be_read_is_said_and_never_that_there_is_none(deployment, given):
    card = given(Forge(down=True), job=ConnectionError("no engine"), named=False)
    found = evidence.of_card(deployment, card)
    assert found.unread == ("engine", "forge")
    text = evidence.told(found, language="en")
    assert "in what I could read" in text and "I found no run" not in text
    assert "The factory's engine could not be asked" in text
    assert "repository service did not answer" in text and "I can run" not in text


def test_results_nobody_could_open_are_not_no_results(deployment, given):
    card = given(Forge({"77": _run(tests=None)}))
    found = evidence.of_card(deployment, card)
    text = evidence.told(found, language="en")
    assert "Its test results could not be read." in text and "no test results" not in text
    card = given(Forge({"77": RuntimeError("403")}))
    assert evidence.of_card(deployment, card).unread == ("pipeline",)


def test_none_is_said_only_when_everything_answered(deployment, given):
    card = given(Forge(checks=()), named=False)
    text = evidence.told(evidence.of_card(deployment, card), language="pt-BR")
    assert "Não encontrei nenhuma execução que os tenha" in text


def test_the_sentences_exist_in_every_language_with_the_same_places():
    import string

    def places(table):
        return {k: places(v) if isinstance(v, dict) else
                {f for _t, f, _s, _c in string.Formatter().parse(v) if f} for k, v in table.items()}

    assert places(evidence._SAID["en"]) == places(evidence._SAID["pt-BR"])


# ── the pipelines' own answers ─────────────────────────────────────────────────────────────────

def test_azure_devops_gives_a_builds_tests_with_their_results():
    from beeverforge.adapters.forge.azure_devops import AzureReposForge
    from beeverforge.adapters.forge.base import test_run_of as read

    forge = AzureReposForge.__new__(AzureReposForge)
    pages = []

    class _Client:
        def call(self, method, path, *, params=None, timeout=60, **_k):
            assert path == "build/builds/41"
            return {"id": 41, "definition": {"name": "web-ci"}, "sourceVersion": "abc",
                    "sourceBranch": "refs/heads/main", "finishTime": "2026-12-13T20:05:00Z",
                    "status": "completed", "result": "succeeded",
                    "_links": {"web": {"href": "https://dev.azure.com/a/b?buildId=41"}}}

        def values(self, path, *, params=None, timeout=60, **_k):
            if path == "test/runs":
                assert params["buildUri"] == "vstfs:///Build/Build/41"
                return [{"id": 9}]
            assert path == "test/Runs/9/results"
            pages.append(params["$skip"])
            return [] if int(params["$skip"]) else [
                {"automatedTestName": "ACM.RevocationTests.Cuts", "outcome": "Passed"},
                {"automatedTestName": "ACM.RevocationTests.Tls", "outcome": "Failed"},
                {"testCaseTitle": "by hand", "outcome": "NotExecuted"}]

    forge._client = lambda: _Client()
    got = read(forge, run="41", timeout=5)
    assert (got["name"], got["sha"], got["branch"], got["status"]) == ("web-ci", "abc", "main",
                                                                       "success")
    assert [(t["name"], t["result"]) for t in got["tests"]] == [
        ("ACM.RevocationTests.Cuts", "passed"), ("ACM.RevocationTests.Tls", "failed"),
        ("by hand", "skipped")]


JUNIT = ('<?xml version="1.0"?><testsuites><testsuite name="s">'
         '<testcase classname="tests.test_revocation" name="test_cut"/>'
         '<testcase classname="tests.test_revocation" name="test_tls"><failure/></testcase>'
         '<testcase classname="tests.test_revocation" name="test_old"><skipped/></testcase>'
         "</testsuite></testsuites>")


def _github(monkeypatch, files: dict[str, str] | None):
    from beeverforge.adapters.forge.github import GitHubForge

    forge = GitHubForge.__new__(GitHubForge)
    forge.repo = "acme/app"

    def gh(args, timeout=120, *, stdin=None):
        body = ({"id": 77, "name": "checks", "path": ".github/workflows/ci.yml", "head_sha": "abc",
                 "head_branch": "main", "updated_at": "2026-12-13T20:05:00Z",
                 "status": "completed", "conclusion": "success", "html_url": RUN_URL}
                if args[1].endswith("/runs/77") else
                {"total_count": 1, "artifacts": [{"id": 1, "name": "junit", "size_in_bytes": 9}]})
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(body))

    def zipped(args, timeout):
        if files is None:
            return None
        held = io.BytesIO()
        with zipfile.ZipFile(held, "w") as z:
            for name, text in files.items():
                z.writestr(name, text)
        return held.getvalue()

    monkeypatch.setattr(forge, "_gh", gh, raising=False)
    monkeypatch.setattr(forge, "_gh_bytes", zipped, raising=False)
    return forge


def test_github_gives_the_tests_a_run_published_as_a_report(monkeypatch):
    from beeverforge.adapters.forge.base import test_run_of as read

    got = read(_github(monkeypatch, {"out/junit.xml": JUNIT, "out/coverage.xml": "<coverage/>"}),
               run="77", timeout=5)
    assert (got["name"], got["sha"], got["url"]) == ("ci.yml", "abc", RUN_URL)
    assert [(t["name"], t["result"]) for t in got["tests"]] == [
        ("tests.test_revocation.test_cut", "passed"), ("tests.test_revocation.test_tls", "failed"),
        ("tests.test_revocation.test_old", "skipped")]


@pytest.mark.parametrize("files", [
    None, {"junit.xml": "<testsuite><testcase"},
    {"junit.xml": '<!DOCTYPE x [<!ENTITY a "b">]><testsuite>&a;</testsuite>'}])
def test_a_report_that_cannot_be_opened_is_unread_and_never_an_empty_one(monkeypatch, files):
    from beeverforge.adapters.forge.base import test_run_of as read

    assert read(_github(monkeypatch, files), run="77", timeout=5)["tests"] is None


def test_a_forge_that_keeps_no_such_read_is_unread():
    from beeverforge.adapters.forge.base import test_run_of as read

    assert read(SimpleNamespace(), run="77", timeout=5) is None


# ── the run a person may ask for ───────────────────────────────────────────────────────────────

def test_a_run_is_offered_when_none_holds_the_tests_and_never_one_that_deploys(deployment, given):
    silent = {"77": _run(tests=[])}
    found = evidence.of_card(deployment, given(Forge(silent)))
    assert found.offers and (found.pipeline, found.branch) == ("checks", "main")
    assert "I can run the project's pipeline `checks` on `main`" in evidence.told(found)
    found = evidence.of_card(deployment, given(Forge(silent), deploy="checks"))
    assert not found.offers and "one that deploys is never run" in evidence.told(found, language="en")
    found = evidence.of_card(deployment, given(Forge(silent), deploy="checks", e2e="e2e.yml"))
    assert found.pipeline == "e2e.yml", "the one the project declares for its tests comes first"


def _act(by, card: str):
    from beeverforge import actions

    return asyncio.run(actions.perform("run_card_tests", project="acme", issue=card, by=by))


def _actor(who: str, **more):
    from beeverforge import actions

    return actions.Actor(id=who, via="panel", **more)


def test_who_may_not_spend_the_projects_pipeline_starts_nothing(deployment, given, monkeypatch):
    from beeverforge.runtime.temporal import card_tests

    started: list = []

    async def start(client, inp):
        started.append(inp)
        return True

    async def client():
        return object()

    monkeypatch.setattr(card_tests, "start", start)
    monkeypatch.setattr("beeverforge.product.release.client", client)
    card = given(Forge({"77": _run(tests=[])}))
    out = _act(_actor("rui-stranger", admin=True, scopes=frozenset({"product"})), card)
    assert not out.ok and started == [], out.message
    out = _act(_actor("ops-7", admin=True, scopes=None), card)
    assert out.ok and [(i.card, i.pipeline, i.branch, i.by) for i in started] == [
        (card, "checks", "main", "ops-7")]
    assert "is asked to run on `main`" in out.message
    # A CARD WHOSE RESULTS ARE ALREADY HELD is answered with them, and nothing is spent
    out = _act(_actor("ops-7", admin=True, scopes=None), given(Forge({"77": HELD})))
    assert len(started) == 1 and f"- `{REVOKED}`: passed" in out.message


def test_a_run_that_could_not_be_asked_for_is_said_as_nothing_ran(deployment, given):
    from beeverforge.runtime.temporal import card_tests
    from beeverforge.runtime.temporal.io import CardTestsTold

    card = given(Forge(down=True))
    text = card_tests._tell(CardTestsTold(project="acme", card=card, pipeline="checks",
                                          branch="main", language="en"))
    assert "could not be started" in text and "Nothing ran." in text
    text = card_tests._tell(CardTestsTold(project="acme", card=card, pipeline="checks",
                                          branch="main", language="en", asked=True))
    assert "was not seen to end in 90 minutes" in text


# ── the two roles ──────────────────────────────────────────────────────────────────────────────

def test_the_tech_leads_answer_carries_the_evidence_and_can_stage_the_run(deployment, given):
    from beeverforge.techlead import conversation

    card = given(Forge({"77": _run(tests=[])}))
    said = f"Here is what the runs hold.\n[[TEST_EVIDENCE: #{card}]]"
    text, [held], proposed = conversation.with_the_test_evidence(deployment, said,
                                                                 can=("run_card_tests",))
    assert text == "Here is what the runs hold." and proposed == ("run_card_tests", card)
    assert held.startswith(f"The evidence of #{card}'s tests") and "I can run the project's" in held
    _t, [held], proposed = conversation.with_the_test_evidence(deployment, said, can=("resume",))
    assert proposed is None and "may ask me to run" in held, "an act the asker may not do"
    plain = "Nothing was asked of it."
    assert conversation.with_the_test_evidence(deployment, plain) == (plain, [], None)


def test_the_tech_lead_may_propose_the_run_to_who_may_start_it():
    from beeverforge import actions

    assert "run_card_tests" in actions.proposable(_actor("ops-7", admin=True, scopes=None))
    assert "run_card_tests" not in actions.proposable(_actor(
        "ana", admin=True, scopes=frozenset({"product"})))


def test_a_typed_order_to_run_a_cards_tests_is_read_in_both_languages():
    from beeverforge.actions.floor_intents import match_floor_intent

    for said in ("run the tests of #55", "please run the tests for #55", "roda os testes do #55",
                 "pode executar os testes do cartão #55"):
        matched = match_floor_intent(said)
        assert matched == ("tests", {"ref": "55"}), (said, matched)
    for said in ("did the tests of #55 run?", "não roda os testes do #55",
                 "the tests of #55 ran yesterday"):
        assert (match_floor_intent(said) or ("", {}))[0] != "tests", said


def _turn(project, user: str, reply: str):
    """One reply of the product owner's, its acts done (`engine._acted`)."""
    from beeverforge.product import engine
    from beeverforge.product.role import read_answer

    ex = SimpleNamespace(
        project=project, module=SimpleNamespace(project=project), lang="en", user=user,
        thread=f"person:{user}", key=f"person:{user}", channel="panel", source="", text="?",
        conversation="", context={}, seen=0, replacing=None, ask_again=None, on_it=None,
        intake=None)
    return engine._acted(ex, read_answer(reply))


def test_the_product_owner_gives_the_evidence_and_asks_before_anything_runs(
        deployment, given, monkeypatch):
    from beeverforge.product import confirm, staging

    started: list = []
    monkeypatch.setattr(evidence, "start", lambda project, card, **more: started.append(
        (card, more)) or (True, "The project's pipeline is asked to run."))
    card = given(Forge({"77": _run(tests=[])}))
    said = _turn(deployment, ADMIN, f"Here it is.\n[[TESTES: #{card}]]")
    text = said if isinstance(said, str) else said.text
    assert text.startswith(f"Here it is.\n\nThe evidence of #{card}'s tests")
    assert "Shall I run it?" in text and said.options is not None and started == []

    entry = staging.pending_for(f"person:{ADMIN}", project=deployment)
    assert (entry["kind"], entry["number"], entry["pipeline"]) == ("tests", card, "checks")
    answer = confirm._EXECUTORS["tests"](deployment, entry, module=None, user=ADMIN, lang="en")
    assert answer == "The project's pipeline is asked to run."
    [(ran, more)] = started
    assert ran == card and (more["pipeline"], more["branch"], more["by"]) == ("checks", "main",
                                                                              ADMIN)


def test_who_may_not_say_yes_reads_the_evidence_and_is_told_who_may_run_it(deployment, given):
    from beeverforge.product import staging

    card = given(Forge({"77": _run(tests=[])}))
    said = _turn(deployment, "rui-stranger", f"[[TESTES: #{card}]]")
    assert isinstance(said, str) and "run 77" in said and "A product admin or an operator" in said
    assert staging.pending_for("person:rui-stranger", project=deployment) is None


def test_evidence_that_is_whole_asks_nothing(deployment, given):
    card = given(Forge({"77": HELD}))
    said = _turn(deployment, ADMIN, f"Here it is.\n[[TESTES: #{card}]]")
    assert isinstance(said, str) and f"- `{REVOKED}`: passed" in said and "Shall I" not in said


def test_the_marker_is_read_for_three_cards_and_one_that_names_none_is_said_as_not_done():
    from beeverforge.product.role import read_answer

    answer = read_answer("Here.\n[[TESTES: #55, DAR-7 e acme/web#4, #9]]")
    assert answer.tests_of == ["55", "DAR-7", "acme/web#4"] and answer.text == "Here."
    assert read_answer("[[TESTES: #55]]").ok
    lost = read_answer("Here.\n[[TESTES: the ones of yesterday]]")
    assert lost.tests_of == [] and lost.lost_acts == ["tests"]


def test_both_roles_are_taught_to_give_it_and_never_to_say_there_is_none():
    from beeverforge.product import acts
    from beeverforge.techlead import conversation

    assert "[[TESTES: <card>]]" in acts.always("facts") and "acts/tests.md" in acts.always("facts")
    assert "NEVER that there is no evidence" in acts.procedure("tests")
    assert "[[TEST_EVIDENCE: #NN]]" in conversation._guidance()


def test_the_tests_a_card_names_are_its_criterias_own_proofs_and_then_the_builders(deployment):
    from beeverforge.product.authoring import with_proves_with

    tracker = _tracker(deployment)
    ref = tracker.create_ticket(title="x", body=with_proves_with(
        BODY, ["test: tests/test_refusal.py", "reading"]))
    assert evidence.tests_of(tracker.get_ticket(ref), [{"criterion": 1, "test": REVOKED}]) == [
        "tests/test_refusal.py", REVOKED]
