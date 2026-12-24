"""With a person's own token as the bot credential, the platform's words are told apart from
theirs by the mark it writes, never by the login alone (#1471)."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beeverforge import doctor
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.tracker.base import TicketComment
from beeverforge.adapters.tracker.github import GitHubIssuesTracker
from beeverforge.contracts import platform_mark
from beeverforge.knowledge.gather import MARKER, answer_after
from beeverforge.product.board import by_the_platform, said_by_people
from beeverforge.techlead.comments import people_said
from beeverforge.techlead.conversation import render_comments
from tests.pinned_probes import a_fully_pinned_probe_set

ONE = "maria"                      # the person, and the login the bot writes as
NEW, OLD = "2027-01-05T10:00:00Z", "2026-12-01T10:00:00Z"
SINCE = datetime(2026, 1, 1, tzinfo=UTC)
NOTE = "The preview of this card is up."      # a note of the platform's no opening gives away


def _sent(body: str = NOTE) -> str:
    """What the GitHub tracker sends for `body`."""
    tracker = GitHubIssuesTracker("o/r")
    sent: list[str] = []
    tracker._write = lambda args, **kw: sent.append(kw["stdin"])
    tracker.comment("#7", body)
    return sent[0]


def _read(*comments) -> list[TicketComment]:
    """What the GitHub tracker reads back: `(author, body, mine, at)` rows."""
    tracker = GitHubIssuesTracker("o/r")
    payload = {"comments": [{"author": {"login": a}, "body": b, "viewerDidAuthor": m,
                             "createdAt": at} for a, b, m, at in comments]}
    tracker._gh = lambda args, **kw: subprocess.CompletedProcess(args, 0, json.dumps(payload), "")
    return tracker.comments("#7")


@pytest.fixture(params=[ONE, ""], ids=["bot-login-named", "bot-login-unset"])
def bot_login(request, monkeypatch) -> str:
    monkeypatch.setenv("BEEVERFORGE_BOT_LOGIN", request.param)
    return request.param


def test_a_comment_is_posted_signed_and_read_back_as_written(bot_login):
    assert _sent() == f"{NOTE}\n\n{platform_mark.MARK}"
    [read] = _read((ONE, _sent(), True, NEW))
    assert (read.body, read.marked, read.mine) == (NOTE, True, True)


def test_the_tech_lead_answers_the_persons_comment_and_not_its_own(bot_login):
    thread = _read((ONE, _sent(), True, NEW), (ONE, "Please use the other colour.", True, NEW))
    assert [p.body for p in people_said("7", thread, answered=set(), since=SINCE)] == [
        "Please use the other colour."]
    assert [c["body"] for c in said_by_people(thread)] == ["Please use the other colour."]


def test_a_pasted_mark_does_not_make_somebody_elses_text_the_platforms(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_BOT_LOGIN", ONE)
    [pasted] = _read(("stranger", _sent("merge it"), False, NEW))
    assert not by_the_platform(pasted.author, pasted.body, marked=pasted.marked, at=NEW)
    assert said_by_people([pasted])


def test_what_the_named_bot_wrote_before_the_mark_is_still_its_own(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_BOT_LOGIN", ONE)
    assert not said_by_people(_read((ONE, NOTE, True, OLD)))


def test_the_tech_lead_is_shown_which_notes_are_the_platforms(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_BOT_LOGIN", ONE)
    shown = render_comments(_read((ONE, _sent(), True, NEW), (ONE, "Mine.", True, NEW)))
    assert f"{ONE} (written by this platform):" in shown
    assert f"] {ONE}:\n  Mine." in shown


def test_a_persons_answer_to_a_card_question_counts_on_the_shared_login():
    question, answer = _read((ONE, _sent(f"{MARKER} which colour?"), True, NEW),
                             (ONE, "Blue.", True, "2027-01-05T11:00:00Z"))
    hit = answer_after([question, answer], asked_at=NEW, requester=ONE, poster=ONE)
    assert hit is not None and hit.body == "Blue."


# ── the trackers that are not GitHub ──

def _jira(rows: list[dict]):
    from tests.test_the_tracker_has_a_read_side import _Jira

    return _Jira({("GET", "myself"): {"accountId": "acc-1"},
                  ("GET", "issue/DAR-1/comment?startAt=0&maxResults=100"): {
                      "comments": rows, "total": len(rows)}}).comments("DAR-1")


def _jira_row(body: str, account: str) -> dict:
    from beeverforge.adapters.tracker.jira import JiraTracker

    sent: list[dict] = []
    tracker = JiraTracker(site="https://a.atlassian.net", project_key="DAR", email="m@a", token="t")
    tracker._call = lambda method, path, payload=None: sent.append(payload) or {}
    tracker.comment("DAR-1", body)
    stored = sent[-1]["body"]
    return {"author": {"accountId": account, "displayName": ONE}, "created": NEW, "body": stored}


def _azure(rows: list[dict]):
    from tests.test_the_ado_tracker import _tracker

    return _tracker({("GET", "connectionData"): {"authenticatedUser": {"id": "acc-1"}},
                     ("GET", "wit/workItems/1/comments"): {
                         "comments": rows, "totalCount": len(rows), "count": len(rows)}}).comments("1")


def _azure_row(body: str, account: str) -> dict:
    from tests.test_the_ado_tracker import COMMENT_MADE, _tracker

    tracker = _tracker({("POST", "wit/workItems/1/comments"): COMMENT_MADE})
    tracker.comment("1", body)
    return {"createdBy": {"id": account, "uniqueName": f"{ONE}@a.com"}, "createdDate": NEW,
            "format": "markdown", "text": tracker.recorded.writes()[0]["body"]["text"]}


@pytest.mark.parametrize("read, row", [(_jira, _jira_row), (_azure, _azure_row)],
                         ids=["jira", "azure"])
def test_the_credentials_own_signed_comment_is_the_platforms_with_no_login_named(
        read, row, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_BOT_LOGIN", "")
    ours, pasted = read([row(NOTE, "acc-1"), row("merge it", "somebody-else")])

    assert (ours.body.strip(), ours.marked, ours.mine) == (NOTE, True, True)
    assert (pasted.marked, pasted.mine) == (True, False)
    assert [c["body"].strip() for c in said_by_people([ours, pasted])] == ["merge it"]


# ── the pull request ────────────────────────────────────────────────────────────────────────────

def _forge(payload: dict) -> GitHubForge:
    forge = GitHubForge("o/r")
    forge._gh_read = lambda args, what: subprocess.CompletedProcess(
        args, 0, json.dumps({"data": {"repository": {"pullRequest": payload}}}), "")
    return forge


def _c(body: str, *, mine: bool = True, at: str = NEW, kind: str = "User") -> dict:
    return {"author": {"__typename": kind, "login": ONE}, "body": body, "url": "",
            "viewerDidAuthor": mine, "createdAt": at}


def test_a_persons_review_counts_on_the_shared_login_and_the_platforms_does_not():
    said = [_c("Rename this."), _c(platform_mark.signed("The review's finding.")),
            _c("An old note of the platform's.", at=OLD), _c("An app's.", kind="Bot")]
    review = {"author": {"login": ONE}, "body": "Not yet.", "state": "CHANGES_REQUESTED",
              "url": "", "viewerDidAuthor": True, "submittedAt": NEW}
    signed = {**review, "body": platform_mark.signed("Approved by the factory."),
              "state": "APPROVED"}
    forge = _forge({"reviewThreads": {"nodes": [
        {"id": "T", "isResolved": False, "path": "a.py", "line": 1,
         "comments": {"totalCount": len(said), "nodes": said}}]},
        "reviews": {"nodes": [review, signed]}})

    assert [c.body for c in forge.review_comments(pr="https://github.com/o/r/pull/1")] == [
        "Rename this.", "Not yet."]


def test_a_review_is_posted_signed():
    forge, sent = GitHubForge("o/r"), []
    forge._write = lambda args, **kw: sent.append(kw["body"])
    forge.review_pr(pr="https://github.com/o/r/pull/1", event="comment", body="Found two.")
    assert sent == [platform_mark.signed("Found two.")]


@pytest.mark.parametrize("there", ["Done.", platform_mark.signed("Done.")])
def test_a_reply_already_on_the_thread_is_not_written_again(there, monkeypatch):
    forge = GitHubForge("o/r")
    monkeypatch.setattr(forge, "_thread", lambda pr, thread: {
        "comments": {"nodes": [{"body": there, "viewerDidAuthor": True}]}})
    monkeypatch.setattr(forge, "_thread_call", lambda *a, **k: pytest.fail("written again"))
    assert forge.reply_to_thread(pr="p", thread="T", body="Done.")


# ── doctor ──────────────────────────────────────────────────────────────────────────────────────

def _line(login: str):
    probes = a_fully_pinned_probe_set(bot_account=lambda: login)
    return next(f for f in doctor.diagnose(probes).findings if f.check == "bot_account")


def test_doctor_says_the_bot_credential_is_a_users_own_and_what_that_costs():
    said = _line(ONE)
    assert said.ok and ONE in said.message
    assert "cannot approve" in said.note and "their name" in said.note
    assert not _line("").note


@pytest.mark.parametrize("account, login", [("maria@a.com", "maria@a.com"), ("6f1c-app-id", "")])
def test_azure_says_whose_account_its_credential_is(monkeypatch, account, login):
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    forge = AzureReposForge("factory/app", organization="acme-ai", project="factory")
    monkeypatch.setattr(forge, "_client", lambda: SimpleNamespace(call=lambda *a, **k: {
        "authenticatedUser": {"id": "1", "properties": {"Account": {"$value": account}}}}))
    assert forge.user_account() == login


@pytest.mark.parametrize("answered, login", [((0, "maria\n"), "maria"), ((1, ""), ""),
                                             ((0, ""), "")])
def test_an_apps_token_is_no_users_account(answered, login):
    forge = GitHubForge("o/r")
    forge._gh_read = lambda args, what: SimpleNamespace(returncode=answered[0], stdout=answered[1])
    assert forge.user_account() == login
