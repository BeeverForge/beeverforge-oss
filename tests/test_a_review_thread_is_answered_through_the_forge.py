"""#1272: the platform can reply on a review thread, and resolve it.

ONE CONTRACT, TWO FORGES. Every test in the first part runs on the GitHub adapter, over a `gh` that
answers in GitHub's shape, and on the fake the merge loop's tests use (`a_forge_with_threads.py`):
a fake that behaves better than the forge proves nothing about the factory.
"""

from __future__ import annotations

import json
import logging
import subprocess
from types import SimpleNamespace

import pytest

from beeverforge.adapters.forge.base import ThreadAct, reply_to_thread_of, resolve_thread_of
from beeverforge.adapters.forge.github import GitHubForge
from tests.a_forge_with_threads import FORGES, ME, PR, Thread

SAID = "Fixed in 1a2b3c4."


@pytest.fixture(params=FORGES, ids=lambda f: f.__name__)
def forge(request):
    return request.param(Thread("T1", [("ana", "guard the empty cart")]),
                         Thread("T2", [("ana", "elsewhere")], pr=PR.replace("/7", "/8")))


def _reply(forge, thread="T1", body=SAID) -> ThreadAct:
    return reply_to_thread_of(forge, pr=PR, thread=thread, body=body)


def _resolve(forge, thread="T1") -> ThreadAct:
    return resolve_thread_of(forge, pr=PR, thread=thread)


# ═══ the contract ═══════════════════════════════════════════════════════════════════════════════

def test_a_reply_is_left_on_the_thread_and_repeating_it_leaves_one(forge):
    assert _reply(forge) == ThreadAct("done")
    assert _reply(forge) == ThreadAct("done")

    assert forge.threads["T1"].comments == [("ana", "guard the empty cart"), (ME, SAID)]
    assert forge.threads["T1"].resolved is False, "a reply does not resolve the thread"


def test_another_reply_is_another_reply_and_somebody_elses_words_are_not_ours(forge):
    forge.threads["T1"].comments.append(("ana", SAID))
    assert _reply(forge).done and _reply(forge, body="Fixed in 9f8e7d6.").done
    assert [who for who, _body in forge.threads["T1"].comments] == ["ana", "ana", ME, ME]


def test_a_thread_is_resolved_and_resolving_it_again_is_done(forge):
    assert _resolve(forge) == ThreadAct("done")
    assert forge.threads["T1"].resolved is True
    assert _resolve(forge) == ThreadAct("done")


@pytest.mark.parametrize("act, ask", [("reply", _reply), ("resolve", _resolve)])
def test_a_failed_act_is_a_value_that_is_logged_and_never_a_success(forge, act, ask, caplog):
    forge.broken.add(act)
    with caplog.at_level(logging.WARNING):
        got = ask(forge)

    assert got.outcome == "failed" and not got.done
    assert "the forge is down" in got.why
    assert any("T1" in r.getMessage() and "the forge is down" in r.getMessage()
               for r in caplog.records)
    assert forge.threads["T1"].comments == [("ana", "guard the empty cart")]
    assert forge.threads["T1"].resolved is False


@pytest.mark.parametrize("thread", ["T2", "T9"])
@pytest.mark.parametrize("ask", [_reply, _resolve])
def test_a_thread_of_another_pull_request_is_left_alone(forge, ask, thread):
    got = ask(forge, thread=thread)

    assert got.outcome == "failed" and "not a review thread of" in got.why
    assert forge.threads["T2"].comments == [("ana", "elsewhere")]
    assert forge.threads["T2"].resolved is False


def test_an_empty_reply_is_refused(forge):
    assert _reply(forge, body=" \n").outcome == "failed"
    assert len(forge.threads["T1"].comments) == 1


# ═══ a forge without it ═════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("ask", [_reply, _resolve])
def test_a_forge_without_it_is_unsupported_and_not_a_failure(ask, caplog):
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    azure = AzureReposForge.__new__(AzureReposForge)
    with caplog.at_level(logging.INFO):
        got = ask(azure)

    assert got.outcome == "unsupported" and not got.done
    assert "Azure" in got.why
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize("ask, method", [(_reply, "reply_to_thread"), (_resolve, "resolve_thread")])
def test_an_answer_that_is_not_yes_is_not_a_success(ask, method):
    """A double answers anything with something truthy; only a row's own `True` is a success."""
    for said in (None, SimpleNamespace(), 1):
        row = SimpleNamespace(**{method: lambda _said=said, **_kw: _said})
        assert ask(row).outcome == "failed"


# ═══ what GitHub can answer that the fake cannot ═══════════════════════════════════════════════

def _github(*answers) -> GitHubForge:
    forge = GitHubForge("acme/shop", token="t")
    left = list(answers)
    forge._gh = lambda args, timeout=120, *, stdin=None: subprocess.CompletedProcess(
        args, 0, json.dumps({"data": left.pop(0)}), "")
    return forge


_THREAD = {"node": {"isResolved": False, "comments": {"nodes": []},
                    "pullRequest": {"number": 7, "repository": {"nameWithOwner": "Acme/Shop"}}}}


@pytest.mark.parametrize("ask, answer", [
    (_reply, {"addPullRequestReviewThreadReply": {"comment": None}}),
    (_resolve, {"resolveReviewThread": {"thread": {"isResolved": False}}}),
    (_resolve, {"resolveReviewThread": None})])
def test_githubs_silence_about_the_act_is_not_a_success(ask, answer):
    assert ask(_github(_THREAD, answer)).outcome == "failed"


def test_a_reply_github_stored_with_its_own_line_ends_is_the_same_reply():
    stored = {"node": {**_THREAD["node"], "comments": {"nodes": [
        {"body": "one\r\ntwo", "viewerDidAuthor": True}]}}}
    assert _reply(_github(stored), body="one\ntwo").done


def test_a_gh_that_cannot_be_run_is_a_failed_act():
    forge = GitHubForge("acme/shop", token="t")

    def gone(args, timeout=120, *, stdin=None):
        raise subprocess.TimeoutExpired("gh", timeout)

    forge._gh = gone
    assert _reply(forge).outcome == _resolve(forge).outcome == "failed"
