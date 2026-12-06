"""The board's metadata spends the installation's GraphQL budget honestly (#728).

`gh project field-list` costs about 101 points a call, and every activity built a board that read
it again. The metadata is one hand-written query of one point, kept per process for a while, and a
GraphQL budget that ran out holds the board's calls until its reset instead of failing a job.
"""

from __future__ import annotations

import json
import re
import subprocess
import time

import pytest

from beeverforge.adapters.rate_limit import RateLimited
from beeverforge.adapters.tracker import github_project as gp

_STATUS = {"id": "F1", "options": [{"id": "o1", "name": "Backlog"}, {"id": "o2", "name": "Done"}]}


def _meta_answer(options=None) -> str:
    status = {**_STATUS, "options": options or _STATUS["options"]}
    return json.dumps({"data": {
        "rateLimit": {"cost": 1, "remaining": 4000, "resetAt": "2030-01-01T00:00:00Z"},
        "organization": {"projectV2": {"id": "PVT_1", "field": status}}}})


class _Clock:
    def __init__(self) -> None:
        self.now = time.time()  # near the real wall: a reset in the past is not trusted

    def __call__(self) -> float:
        return self.now


class _Gh:
    """A stubbed `gh`: records every call and answers GraphQL with `answer`."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout=self.answer, stderr="")


@pytest.fixture
def clock(monkeypatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(gp, "_META_CACHE", gp._MetaCache(ttl=300.0, clock=fake))
    monkeypatch.setattr(gp, "_HOLD", gp._GraphqlHold(clock=fake))
    return fake


def _install(monkeypatch, answer: str) -> _Gh:
    gh = _Gh(answer)
    monkeypatch.setattr(subprocess, "run", gh)
    return gh


# ── the query ────────────────────────────────────────────────────────────────────────────────


def test_the_metadata_query_is_one_point_and_names_no_connection():
    """A GraphQL call is billed by the connections it may fetch: `fields(first:N)` and `items`
    are what made `gh project field-list` cost 101. The Status field is asked by name."""
    for root in ("organization", "user"):
        query = gp._meta_query(root, 7)
        assert re.search(r'\b(first|last)\s*:', query) is None, "a connection is more than 1 point"
        assert "items" not in query and "fields" not in query
        assert f"{root}(login: $login)" in query and "projectV2(number: 7)" in query
        assert 'field(name: "Status")' in query and "ProjectV2SingleSelectField" in query
        assert "rateLimit { cost remaining resetAt }" in query
        assert "mutation" not in query


def test_the_metadata_is_one_graphql_call_and_never_gh_project(monkeypatch, clock):
    gh = _install(monkeypatch, _meta_answer())

    board = gp.GitHubProjectBoard("acme", "7", token="t")
    board._ensure_meta()

    assert len(gh.calls) == 1
    assert gh.calls[0][1:3] == ["api", "graphql"], gh.calls
    assert "project" not in gh.calls[0][1:2]
    assert board._project_id == "PVT_1" and board._option_ids == {"Backlog": "o1", "Done": "o2"}


# ── the cache ────────────────────────────────────────────────────────────────────────────────


def test_n_boards_across_n_activities_fetch_the_metadata_once(monkeypatch, clock):
    gh = _install(monkeypatch, _meta_answer())

    for _ in range(12):  # one board per activity, as `_tracker_for` builds them
        gp.GitHubProjectBoard("acme", "7", token="t")._ensure_meta()

    assert len(gh.calls) == 1, f"{len(gh.calls)} metadata fetches for one board"


def test_the_cache_is_keyed_by_owner_and_project(monkeypatch, clock):
    gh = _install(monkeypatch, _meta_answer())

    gp.GitHubProjectBoard("acme", "7", token="t")._ensure_meta()
    gp.GitHubProjectBoard("acme", "8", token="t")._ensure_meta()
    gp.GitHubProjectBoard("other", "7", token="t")._ensure_meta()

    assert len(gh.calls) == 3


def test_a_renamed_column_is_picked_up_after_the_ttl_and_not_before(monkeypatch, clock):
    gh = _install(monkeypatch, _meta_answer())
    gp.GitHubProjectBoard("acme", "7", token="t")._ensure_meta()

    gh.answer = _meta_answer([{"id": "o1", "name": "Ideas"}, {"id": "o2", "name": "Done"}])
    clock.now += 299
    early = gp.GitHubProjectBoard("acme", "7", token="t")
    early._ensure_meta()
    assert "Backlog" in early._option_ids and len(gh.calls) == 1

    clock.now += 2
    late = gp.GitHubProjectBoard("acme", "7", token="t")
    late._ensure_meta()
    assert "Ideas" in late._option_ids and "Backlog" not in late._option_ids
    assert len(gh.calls) == 2


def test_a_failed_fetch_is_not_cached(monkeypatch, clock):
    def failing(argv, **kw):
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="HTTP 502")

    monkeypatch.setattr(subprocess, "run", failing)
    with pytest.raises(RuntimeError):
        gp.GitHubProjectBoard("acme", "7", token="t")._ensure_meta()

    gh = _install(monkeypatch, _meta_answer())
    gp.GitHubProjectBoard("acme", "7", token="t")._ensure_meta()
    assert len(gh.calls) == 1


# ── the guard ────────────────────────────────────────────────────────────────────────────────

_SPENT = {"errors": [{"type": "RATE_LIMIT", "code": "graphql_rate_limit",
                      "message": "API rate limit already exceeded for installation ID 1."}]}


def _spent_gh(monkeypatch) -> _Gh:
    """A `gh` whose GraphQL is spent: exit 1, the error on stdout, as gh prints it."""
    gh = _Gh(json.dumps(_SPENT))

    def run(argv, **kw):
        gh.calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 1, stdout=gh.answer, stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    return gh


def test_a_spent_graphql_budget_holds_every_board_call_until_the_reset(monkeypatch, clock, caplog):
    gh = _spent_gh(monkeypatch)
    board = gp.GitHubProjectBoard("acme", "7", token="t")

    with pytest.raises(RateLimited) as first:
        board._ensure_meta()
    assert len(gh.calls) == 1
    reset = first.value.reset_at
    assert reset > clock.now

    # held: a read and a write are answered without spending a call, and say why by name
    with pytest.raises(RateLimited) as held:
        gp.GitHubProjectBoard("acme", "7", token="t")._ensure_meta()
    with pytest.raises(RateLimited):
        board.add_item(issue_url="https://github.com/acme/web/issues/1")
    assert len(gh.calls) == 1, "a held board still spent calls"
    assert "BEEVERFORGE_GITHUB_GRAPHQL_HELD" in str(held.value)
    assert held.value.reset_at == pytest.approx(reset)

    # the reset passes: the board asks again
    clock.now = reset + 1
    with pytest.raises(RateLimited):
        board._ensure_meta()
    assert len(gh.calls) == 2


def test_the_hold_does_not_stop_the_free_rest_budget_read(monkeypatch, clock):
    _spent_gh(monkeypatch)
    with pytest.raises(RateLimited):
        gp.GitHubProjectBoard("acme", "7", token="t")._ensure_meta()

    rest = json.dumps({"resources": {"core": {"remaining": 4000, "limit": 5000, "reset": 1},
                                     "graphql": {"remaining": 1947, "limit": 5000, "reset": 1}}})

    def run(argv, **kw):
        assert "graphql" not in argv, "the budget read went through the held GraphQL"
        return subprocess.CompletedProcess(argv, 0, stdout=rest, stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    got = gp.github_rate("t")

    assert got.resource == "graphql" and got.remaining == 0, (
        "REST said 1947 left while GraphQL was spent: the guard must say 0")
    assert got.reset_epoch > clock.now


def test_the_guard_reads_the_graphql_rate_limit_not_only_rest(monkeypatch, clock):
    rest = json.dumps({"resources": {"core": {"remaining": 4000, "limit": 5000, "reset": 1},
                                     "graphql": {"remaining": 1947, "limit": 5000, "reset": 1}}})
    graphql = json.dumps({"data": {"rateLimit": {
        "cost": 1, "limit": 5000, "remaining": 12, "resetAt": "2030-01-01T00:00:00Z"}}})

    def run(argv, **kw):
        out = graphql if "graphql" in argv else rest
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    got = gp.github_rate("t")

    assert got.resource == "graphql" and got.remaining == 12
    assert got.reset_epoch == 1893456000  # 2030-01-01T00:00:00Z


def test_a_graphql_answer_that_is_spent_makes_the_guard_say_so_not_fail(monkeypatch, clock):
    rest = json.dumps({"resources": {"core": {"remaining": 4000, "limit": 5000, "reset": 1},
                                     "graphql": {"remaining": 1947, "limit": 5000, "reset": 1}}})

    def run(argv, **kw):
        if "graphql" in argv:
            return subprocess.CompletedProcess(argv, 1, stdout=json.dumps(_SPENT), stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout=rest, stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    got = gp.github_rate("t")

    assert got.remaining == 0 and got.reset_epoch > clock.now


def test_an_answer_that_says_nothing_is_left_holds_the_next_call_until_its_reset(
        monkeypatch, clock):
    reset = clock.now + 600
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(reset))
    answer = json.loads(_meta_answer())
    answer["data"]["rateLimit"] = {"cost": 1, "remaining": 0, "resetAt": stamp}
    gh = _install(monkeypatch, json.dumps(answer))

    gp.GitHubProjectBoard("acme", "7", token="t")._ensure_meta()  # this one still answered
    with pytest.raises(RateLimited) as held:
        gp.GitHubProjectBoard("acme", "8", token="t")._ensure_meta()

    assert len(gh.calls) == 1 and "BEEVERFORGE_GITHUB_GRAPHQL_HELD" in str(held.value)
    assert abs(held.value.reset_at - reset) <= 2


def test_the_graphql_rate_limit_code_alone_is_a_refusal():
    """The error body GitHub prints names the code; its free text is not what is trusted."""
    from beeverforge.adapters.rate_limit import rate_limited

    body = json.dumps({"errors": [{"type": "RATE_LIMIT", "code": "graphql_rate_limit"}]})
    spent = rate_limited(subprocess.CompletedProcess(["gh"], 1, stdout=body, stderr=""))

    assert isinstance(spent, RateLimited)


@pytest.mark.parametrize("failure", [RuntimeError("502"), subprocess.TimeoutExpired("gh", 60),
                                     json.JSONDecodeError("bad", "x", 0)])
def test_an_unreadable_graphql_budget_is_unknown_not_an_error(monkeypatch, failure):
    def boom(args, token=None):
        raise failure

    monkeypatch.setattr(gp, "_gh_json", boom)
    assert gp._graphql_budget("t") is None


# ── the hold is per credential, and the tracker goes through it ───────────────────────────────


def _two_credentials_gh(monkeypatch, spent_token: str) -> list[tuple[str, list[str]]]:
    """A `gh` where the credential `spent_token` has no GraphQL budget left and every other works."""
    calls: list[tuple[str, list[str]]] = []

    def run(argv, **kw):
        token = (kw.get("env") or {}).get("GH_TOKEN", "")
        calls.append((token, list(argv)))
        if token == spent_token:
            return subprocess.CompletedProcess(argv, 1, stdout=json.dumps(_SPENT), stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout=_meta_answer(), stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_one_spent_credential_does_not_hold_another_credentials_calls(monkeypatch, clock):
    calls = _two_credentials_gh(monkeypatch, spent_token="spent")

    with pytest.raises(RateLimited):
        gp.GitHubProjectBoard("acme", "7", token="spent")._ensure_meta()
    with pytest.raises(RateLimited) as held:  # the same credential is held, without a call
        gp.GitHubProjectBoard("acme", "8", token="spent")._ensure_meta()
    assert "BEEVERFORGE_GITHUB_GRAPHQL_HELD" in str(held.value)
    assert len(calls) == 1

    other = gp.GitHubProjectBoard("acme", "9", token="fine")
    other._ensure_meta()  # another installation's budget is not spent: it is not held
    assert other._project_id == "PVT_1"
    assert [t for t, _ in calls] == ["spent", "fine"]


def test_the_hold_never_holds_the_secret_in_the_clear(monkeypatch, clock):
    _two_credentials_gh(monkeypatch, spent_token="ghs_SECRET")
    with pytest.raises(RateLimited):
        gp.GitHubProjectBoard("acme", "7", token="ghs_SECRET")._ensure_meta()
    assert "ghs_SECRET" not in repr(vars(gp._HOLD))


def _tracker(token: str):
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker

    return GitHubIssuesTracker("acme/web", token=token)


def test_tracker_calls_are_held_while_their_credential_is_spent(monkeypatch, clock):
    calls = _two_credentials_gh(monkeypatch, spent_token="spent")
    monkeypatch.setattr("time.sleep", lambda s: None)

    spent = _tracker("spent")
    with pytest.raises(RateLimited):
        spent.comment("acme/web#1", "hello")  # the refusal puts the hold on this credential
    made = len(calls)
    assert made == 1, "a spent GraphQL budget was retried instead of held"

    with pytest.raises(RateLimited) as held:  # a write is held, no call made
        spent.comment("acme/web#2", "hello")
    assert "BEEVERFORGE_GITHUB_GRAPHQL_HELD" in str(held.value)
    assert spent.comments("acme/web#1") is None or len(calls) == made  # a read is held too
    assert len(calls) == made

    # the board of that credential is held by the same hold; another credential's tracker is not
    with pytest.raises(RateLimited):
        gp.GitHubProjectBoard("acme", "7", token="spent")._ensure_meta()
    _tracker("fine").comments("acme/web#1")
    assert calls[-1][0] == "fine"


def test_the_tracker_hold_ends_at_the_reset(monkeypatch, clock):
    calls = _two_credentials_gh(monkeypatch, spent_token="spent")
    monkeypatch.setattr("time.sleep", lambda s: None)
    spent = _tracker("spent")
    with pytest.raises(RateLimited) as first:
        spent.comment("acme/web#1", "hello")
    clock.now = first.value.reset_at + 1
    with pytest.raises(RateLimited):
        spent.comment("acme/web#1", "hello")
    assert len(calls) == 2


def test_a_spent_budget_printed_on_stderr_is_held_not_slept_on(monkeypatch, clock):
    """gh prints `API rate limit already exceeded … graphql_rate_limit` on stderr too: that is the
    primary limit, minutes away, so the tracker neither retries after a pause nor stays unheld."""
    calls: list[list[str]] = []
    slept: list[float] = []

    def run(argv, **kw):
        calls.append(list(argv))
        return subprocess.CompletedProcess(
            argv, 1, stdout="", stderr="GraphQL: API rate limit already exceeded for installation "
            "ID 1. (graphql_rate_limit)")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr("time.sleep", slept.append)
    spent = _tracker("spent")
    with pytest.raises(RateLimited):
        spent.comment("acme/web#1", "hello")
    with pytest.raises(RateLimited) as held:
        spent.comment("acme/web#1", "hello")

    assert len(calls) == 1 and not slept
    assert "BEEVERFORGE_GITHUB_GRAPHQL_HELD" in str(held.value)
