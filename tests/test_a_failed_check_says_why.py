"""A failed check says why it failed, in the forge's own words, wherever a person reads it.

WHAT HAPPENED (2026-12-28, on this platform's own repository). Every check of a pull request went
red: "The job was not started because your account is locked due to a billing issue." No step ran
and there was no log. The merge gate said the checks were "failing", the panel drew them red, and
the one sentence that explained it stayed on the forge.

GitHub's answers are in the shape recorded from that pull request and its neighbours on 2026-12-29.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from temporalio.testing import ActivityEnvironment

from beeverforge.adapters.forge.azure_devops import AzureReposForge
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.contracts import checks
from beeverforge.contracts.checks import Check, CiDecision, advisory_note, as_said, decide, read
from beeverforge.contracts.forge_capabilities import cannot
from beeverforge.runtime.failure_evidence import scrubbed
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import view
from beeverforge.runtime.temporal.io import MergeCheckInput

PR = "https://github.com/acme/x/pull/7"
LOCKED = "The job was not started because your account is locked due to a billing issue."
NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


def _job(name: str, *, notes=(), steps: int = 5, ended: datetime = NOW, title=None, summary=None,
         link: str = "") -> dict:
    return {"__typename": "CheckRun", "name": name, "title": title, "summary": summary,
            "detailsUrl": link or f"https://github.com/acme/x/actions/runs/523/job/{len(name)}77",
            "completedAt": ended.isoformat().replace("+00:00", "Z"),
            "steps": {"totalCount": steps},
            "annotations": {"nodes": [{"annotationLevel": level, "message": said}
                                      for level, said in notes]}}


class _Gh:
    """`gh` over one pull request whose checks all failed, none of them required."""

    def __init__(self, *nodes: dict, described: str = "", required: tuple[str, ...] = (),
                 log: str = "") -> None:
        self.nodes, self.described, self.required, self.log = nodes, described, required, log
        self.asked_why: list[str] = []
        self.within: list[int] = []
        self.answers = None         # what it answers instead, when it is asked why

    def __call__(self, args, timeout=120, *, stdin=None):
        if args[:2] == ["pr", "checks"]:
            rows = [{"name": n["name"], "bucket": "fail", "state": "FAILURE",
                     "link": n["detailsUrl"], "workflow": "ci", "description": self.described}
                    for n in self.nodes if "--required" not in args or n["name"] in self.required]
            return subprocess.CompletedProcess(args, 1, json.dumps(rows) if rows else "",
                                               "" if rows else "no required checks reported")
        if args[:2] == ["run", "view"]:
            return subprocess.CompletedProcess(args, 0, self.log, "")
        query = next(a for a in args if a.startswith("query="))
        assert "annotations" in query, args
        self.asked_why.append(query)
        self.within.append(timeout)
        if self.answers is not None:
            return self.answers(args)
        return subprocess.CompletedProcess(args, 0, json.dumps({"data": {
            "rateLimit": {"cost": 2}, "repository": {"pullRequest": {"commits": {"nodes": [
                {"commit": {"statusCheckRollup": {"contexts": {"nodes": list(self.nodes)}}}}]}}}}}),
            "")


def _forge(gh: _Gh) -> GitHubForge:
    forge = GitHubForge("acme/x", token="t")
    vars(forge)["_gh"] = gh
    forge.clock = lambda: NOW.timestamp()
    return forge


def _read(*nodes: dict, **scene) -> list[Check]:
    return read(_forge(_Gh(*nodes, **scene)), PR, clean=scrubbed)


# ─── the reason, and a check that never started ──────────────────────────────────────────────────

def test_a_check_with_no_step_and_no_log_takes_its_annotations_words():
    [found] = _read(_job("test", steps=0, notes=[("FAILURE", LOCKED)]))
    assert (found.reason, found.no_reason, found.never_started) == (LOCKED, "", True)


def test_a_check_that_ran_and_failed_is_not_one_that_never_started():
    [found] = _read(_job("lint", notes=[
        ("WARNING", "Node.js 20 is deprecated."),
        ("FAILURE", "Process completed with exit code 1."),
        ("FAILURE", "F401 `os` imported but unused")]))
    assert (found.reason, found.never_started) == ("F401 os imported but unused", False)

    [found] = _read(_job("unit", notes=[("FAILURE", "Process completed with exit code 1.")]))
    assert found.reason == "Process completed with exit code 1.", "it is what the forge says"


@pytest.mark.parametrize("node, scene, reason", [
    (_job("cov", steps=0, title="Coverage fell to 71%", link="https://cov.example/1"), {},
     "Coverage fell to 71%"),
    (_job("cov", steps=0, summary="## Report\n\n**3** files lost coverage\nmore",
          link="https://cov.example/1"), {}, "3 files lost coverage"),
    (_job("cla", steps=0, link="https://cla.example/1"), {"described": "Ana has not signed"},
     "Ana has not signed"),
    # one a workflow publishes itself, linked to the job that published it
    (_job("report", steps=0, title="3 tests failed"), {}, "3 tests failed"),
])
def test_another_apps_check_says_it_in_its_own_place_and_is_never_called_not_started(
        node, scene, reason):
    [found] = _read(node, **scene)
    assert (found.reason, found.never_started) == (reason, False)


def test_an_old_job_whose_steps_github_forgot_is_not_said_to_have_never_started():
    """GitHub answers 0 steps for a job of 95 days ago that ran five (seen 2026-12-29)."""
    [found] = _read(_job("test", steps=0, ended=NOW - timedelta(days=95),
                         notes=[("FAILURE", "Label error")]))
    assert (found.reason, found.never_started) == ("Label error", False)


# ─── the kinds of nothing ────────────────────────────────────────────────────────────────────────

def test_a_forge_that_gives_none_is_not_one_that_cannot_be_asked():
    [none] = _read(_job("test"))
    assert (none.reason, none.no_reason) == ("", "not-given")

    class _Azure(AzureReposForge):
        def pr_checks(self, *, pr):
            return [{"name": "Build", "bucket": "fail", "blocking": False, "kind": "code"}]

    azure = _Azure("api", organization="acme", project="Desk", token="t")
    [cannot_ask] = read(azure, PR, clean=scrubbed)
    assert (cannot_ask.reason, cannot_ask.no_reason) == ("", "not-supported")
    assert "cannot read why a check failed" in cannot(azure, "check_reasons")


def _refused(args):
    return subprocess.CompletedProcess(args, 1, "", "gh: Resource not accessible by integration")


def _limited(args):
    return subprocess.CompletedProcess(args, 1, "", "gh: API rate limit exceeded for user ID 1")


def _hangs(args):
    raise subprocess.TimeoutExpired(args, 20)


@pytest.mark.parametrize("answers", [
    _refused, _limited, _hangs,
    lambda args: subprocess.CompletedProcess(args, 0, "<html>", ""),
    lambda args: subprocess.CompletedProcess(args, 0, '{"data": {"repository": null}}', "")])
def test_a_reason_that_cannot_be_read_never_fails_the_checks_read(answers):
    gh = _Gh(_job("test", notes=[("FAILURE", LOCKED)]))
    gh.answers = answers
    found = read(_forge(gh), PR, clean=scrubbed)
    assert [(c.name, c.failing, c.reason, c.no_reason) for c in found] == [
        ("test", True, "", "unread")]
    assert decide(found).advisory_said == advisory_note(["test"])
    assert gh.within == [20], "the watch's look at the checks has two minutes in all"


def test_an_add_on_that_answers_nonsense_is_unread_too():
    row = [{"name": "ci", "bucket": "fail", "blocking": False}]
    addon = SimpleNamespace(checks_are_typed=True, pr_checks=lambda *, pr: row,
                            check_reasons=lambda *, pr, checks: ["not", "a", "mapping"])
    assert [c.no_reason for c in read(addon, PR, clean=scrubbed)] == ["unread"]


# ─── what it costs ───────────────────────────────────────────────────────────────────────────────

def test_nothing_is_asked_when_a_log_says_it_or_nobody_is_told():
    gh = _Gh(_job("unit"), required=("unit",), log="unit\ttests\tFAILED test_sum\n")
    [found] = read(_forge(gh), PR, clean=scrubbed)
    assert "FAILED test_sum" in found.evidence and gh.asked_why == []

    # the repair's own look at the checks says them to nobody, and hands no `clean`
    gh = _Gh(_job("test", notes=[("FAILURE", LOCKED)]))
    [found] = read(_forge(gh), PR)
    assert (found.reason, found.no_reason, gh.asked_why) == ("", "", [])


def test_a_status_that_came_with_its_words_costs_no_request():
    gh = _Gh(_job("cla", link="https://cla.example/1"), described="Ana has not signed")
    [found] = read(_forge(gh), PR, clean=scrubbed)
    assert found.reason == "Ana has not signed" and gh.asked_why == []


def test_many_failed_checks_are_one_request_and_a_job_is_asked_about_once():
    gh = _Gh(*(_job(n * "x", steps=0, notes=[("FAILURE", LOCKED)]) for n in range(1, 20)))
    for _poll in range(3):          # a new adapter each time, as the watch builds one
        found = read(_forge(gh), PR, clean=scrubbed)
        assert {c.reason for c in found} == {LOCKED}
    assert len(gh.asked_why) == 1


def test_another_apps_check_is_asked_about_again_because_its_address_may_not_change():
    gh = _Gh(_job("cov", title="Coverage fell to 71%", link="https://cov.example/latest"))
    forge = _forge(gh)
    read(forge, PR, clean=scrubbed)
    gh.nodes = (_job("cov", title="Coverage fell to 68%", link="https://cov.example/latest"),)
    forge.clock = lambda: NOW.timestamp() + 121
    [found] = read(forge, PR, clean=scrubbed)
    assert found.reason == "Coverage fell to 68%" and len(gh.asked_why) == 2


def test_a_job_that_gave_no_reason_yet_is_asked_again():
    """GitHub may write a job's annotation after the job ended."""
    gh = _Gh(_job("test", steps=0))
    forge = _forge(gh)
    [found] = read(forge, PR, clean=scrubbed)
    assert found.no_reason == "not-given"
    gh.nodes = (_job("test", steps=0, notes=[("FAILURE", LOCKED)]),)
    [found] = read(forge, PR, clean=scrubbed)
    assert found.no_reason == "not-given" and len(gh.asked_why) == 1, "not at every look"
    forge.clock = lambda: NOW.timestamp() + 121
    [found] = read(forge, PR, clean=scrubbed)
    assert found.reason == LOCKED


def test_an_app_that_may_not_read_actions_is_not_asked_for_the_steps():
    gh = _Gh(_job("test", steps=0, notes=[("FAILURE", LOCKED)]))
    forge = _forge(gh)
    forge._no_actions_read = True
    said = forge.check_reasons(pr=PR, checks=[("test", gh.nodes[0]["detailsUrl"])])
    assert [reason for reason, _never in said.values()] == [LOCKED]
    assert "steps" not in gh.asked_why[0]


# ─── somebody else's text ────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("said, kept", [
    ("\x1b[31mred\x1b[0m\x07 alert\u202e", "red alert"),
    ("<!-- hidden --><img src=x onerror=alert(1)>**bold** `code`", "bold code"),
    ("see [the page](https://evil.example/x) now", "see the page now"),
    ("half a tag <script", "half a tag ‹script"),
    ("ask @acme/admins", "ask @\u200bacme/admins"),
    ("## Heading only", "Heading only"),
    ("", ""),
])
def test_a_reason_is_one_line_with_nothing_a_reader_acts_on(said, kept):
    assert as_said(said, scrubbed) == kept


def test_a_credential_never_leaves_in_a_reason_even_one_the_cut_would_halve():
    token = "ghp_" + "a1B2" * 9
    for before in ("", "x" * (checks.REASON_CHARS - 10) + " "):
        assert "ghp_" not in as_said(f"{before}{token} was refused", scrubbed)
    assert "a1B2" not in as_said(f"ghp_\x1b[0m{token[4:]} was refused", scrubbed)


def test_a_text_made_to_be_slow_to_clean_is_not():
    began = time.monotonic()
    as_said("<!--" * 16_000, str)
    assert time.monotonic() - began < 1, "3 s before the text was bounded (2026-12-29)"


def test_a_long_reason_ends_at_a_sentence_or_says_it_was_cut():
    first = "The hosted runner lost communication with the server."
    assert as_said(f"{first} Anything in your workflow {'that ' * 40}", scrubbed) == first
    cut = as_said("x" * 5000, scrubbed)
    assert len(cut) == checks.REASON_CHARS and cut.endswith("…")


# ─── the merge gate's sentence ───────────────────────────────────────────────────────────────────

def _failed(name: str, reason: str = "", *, never: bool = False, blocking: bool = False) -> Check:
    return Check(name=name, bucket="fail", blocking=blocking, kind="code", reason=reason,
                 never_started=never)


def test_the_advisory_sentence_says_why_and_does_not_call_failing_what_never_started():
    said = decide([_failed("test", LOCKED, never=True)]).advisory_said
    assert said == (f"'test' did not start (\"{LOCKED}\") and cannot stop this merge — advisory, "
                    f"so nothing is repaired for it")
    said = decide([_failed("lint", "F401 os imported but unused")]).advisory_said
    assert said == ("'lint' is failing (\"F401 os imported but unused\") and cannot stop this "
                    "merge — advisory, so nothing is repaired for it")


def test_checks_with_one_reason_say_it_once_and_a_fourth_reason_is_not_quoted():
    said = decide([_failed("a", LOCKED, never=True), _failed("b", LOCKED, never=True),
                   _failed("c")]).advisory_said
    assert said.count(LOCKED) == 1 and said.startswith("'a', 'b' did not start (")
    assert "'c' is failing and cannot stop this merge" in said

    said = decide([_failed(n, f"reason {n}") for n in "abcde"]).advisory_said
    assert [f"reason {n}" in said for n in "abcde"] == [True, True, True, False, False]
    assert "'d', 'e' are failing and" in said


def test_the_sentence_of_a_decision_recorded_before_is_the_one_it_was():
    """A job in flight replays a decision with the names alone, and its note is worded from them."""
    old = CiDecision.model_validate({"verdict": "advisory", "advisory": ["lint", "e2e"]})
    assert old.advisory_said == ""
    assert advisory_note(old.advisory) == (
        "'lint', 'e2e' are failing and cannot stop this merge — advisory, so nothing is repaired "
        "for them")
    assert advisory_note(["lint"]) == (
        "'lint' is failing and cannot stop this merge — advisory, so nothing is repaired for it")
    assert advisory_note([]) == ""


def test_a_person_asked_about_a_required_check_is_told_why_and_the_link_survives_the_cut():
    check = _failed("test", "w" * checks.REASON_CHARS, never=True, blocking=True)
    check.url = "https://github.com/BeeverForge/beeverforge-oss/actions/runs/52305888750/job/161764213692"
    asked = decide([check])
    assert asked.action == "ask" and asked.note.startswith("'test' did not start (\"www")
    assert "is failing" not in asked.note
    assert check.url in asked.note[:400], "the card's note is cut at 400 (`_decide_merge`)"


async def test_the_watchs_look_at_the_checks_records_the_sentence(monkeypatch):
    gh = _Gh(_job("test", steps=0, notes=[("FAILURE", LOCKED)]))
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: {"p": object()})
    monkeypatch.setattr(acts, "_forge_reading_declared_checks", lambda _project, _url: _forge(gh))
    made = await ActivityEnvironment().run(acts.read_ci_checks,
                                           MergeCheckInput(project="p", pr_url=PR))
    assert made.advisory == ["test"] and LOCKED in made.advisory_said
    assert "failing" not in made.advisory_said


# ─── the panel's read of a job ───────────────────────────────────────────────────────────────────

@pytest.fixture
def the_panel(monkeypatch):
    """`view._pr_checks` over a `gh`, as `GET /api/v1/jobs/{project}/{issue}/detail` calls it."""
    monkeypatch.setattr("beeverforge.registry.ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda _n: SimpleNamespace(name="p")))
    monkeypatch.setattr("beeverforge.credentials.forge_token_for", lambda _p: "tok")

    def over(gh):
        monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                            lambda *_a, **_kw: _forge(gh))
        return lambda: view._pr_checks("p", PR)
    return over


async def test_the_panels_row_carries_the_reason(the_panel):
    [row] = await the_panel(_Gh(_job("test", steps=0, notes=[("FAILURE", LOCKED)])))()
    assert (row["reason"], row["no_reason"], row["never_started"]) == (LOCKED, "", True)
    assert row["name"] == "test" and row["bucket"] == "fail", "and what it said before"


async def test_a_slow_reason_is_not_waited_for_and_is_in_the_next_read(the_panel, monkeypatch):
    """Past its deadline the whole detail is lost and the engine is taken for silent, so the reason
    may not spend it."""
    monkeypatch.setenv("BEEVERFORGE_ENGINE_DEADLINE", "0.4")
    gh, let_go = _Gh(_job("test", steps=0, notes=[("FAILURE", LOCKED)])), threading.Event()

    def slow(args):
        let_go.wait(20)
        gh.answers = None
        return gh(args)
    gh.answers = slow
    read_it = the_panel(gh)

    [row] = await asyncio.wait_for(read_it(), 5)
    assert (row["reason"], row["no_reason"], row["never_started"]) == ("", "not-yet", False)

    let_go.set()
    await asyncio.gather(*view._REASONS_BEING_READ)
    asked = len(gh.asked_why)
    [row] = await read_it()
    assert (row["reason"], row["no_reason"]) == (LOCKED, "") and len(gh.asked_why) == asked


async def test_an_unread_reason_still_shows_the_checks(the_panel):
    gh = _Gh(_job("test"))
    gh.answers = _refused
    [row] = await the_panel(gh)()
    assert (row["name"], row["no_reason"]) == ("test", "unread")


def test_the_versioned_read_answers_the_three_fields(the_panel, monkeypatch):
    from starlette.testclient import TestClient

    from beeverforge.api import app

    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS", "BEEVERFORGE_IDENTITY",
                "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS"):
        monkeypatch.delenv(var, raising=False)
    its_checks = the_panel(_Gh(_job("test", steps=0, notes=[("FAILURE", LOCKED)])))

    async def connect():
        return None

    async def job_detail(_client, project, issue, _namespace):
        return {"project": project, "issue": issue, "ci_checks": await its_checks()}

    engine = SimpleNamespace(connect=connect, job_detail=job_detail)
    monkeypatch.setattr(app, "_temporal", lambda: (engine, "", "default"))
    got = TestClient(app.app).get("/api/v1/jobs/p/1/detail")
    [row] = got.json()["ci_checks"]
    assert (row["reason"], row["no_reason"], row["never_started"]) == (LOCKED, "", True), got.text


def test_the_words_the_api_page_lists_are_the_ones_the_read_answers():
    from pathlib import Path

    page = (Path(__file__).resolve().parents[1] / "docs/reference/the-front-end-api.md").read_text(
        encoding="utf-8")
    said = page.split("**Why a check failed.**", 1)[1].split("\n**", 1)[0]
    for word in (checks.NOT_GIVEN, checks.NOT_SUPPORTED, checks.UNREAD, checks.NOT_YET,
                 *(k for k in checks.as_rows([Check()])[0] if "reason" in k or "started" in k)):
        assert f"`{word}`" in said, word
    assert f"at most {checks.REASON_CHARS} characters" in said
