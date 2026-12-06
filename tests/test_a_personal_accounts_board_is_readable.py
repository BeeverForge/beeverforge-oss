"""A board this platform CREATED must be readable by this platform (pilot, 2026-08-13/14).

Twice now the same board — `solo-dev/1`, created by `beeverforge project init` and confirmed
by the operator — answered `unknown owner type` on every read, so `doctor` reported it
unreadable and the poller would never have picked anything up.

WHY IT SURVIVED THE FIRST FIX. `gh project view --owner <login>` asks gh to TYPE the login, and
gh resolves organisation and user in one document: a token without `read:org` — which a
personal account has no reason to carry, and which this platform's own guide does not ask for —
fails the organisation half and takes the whole answer down. The first fix retried the same
command as `@me`; when that retry ALSO failed, `_run_gh` returned the first result and the
retry's own error was swallowed, so the field could not tell "the fix did not run" from "the
fix ran and did not help".

Board CREATION never had this problem: it asks our own GraphQL, organisation first and user
second, treating a failed org probe as "not an org". The read path now does the same — and since #728 it is the ONLY path: one query of ours, one
point, where `gh project view` and `field-list` cost a hundred and typed the owner themselves.

  1. a personal-account board resolves through the user root, columns and all;
  2. an organisation board still resolves through the organisation root;
  3. when NEITHER answers, every attempt's own error is in the message — a swallowed retry is a
     fix nobody can confirm;
  4. a board that is neither's says so.
"""

from __future__ import annotations

import json

import pytest

from beeverforge.adapters.tracker import github_project as gp


class _Run:
    def __init__(self, stdout: str = "", stderr: str = "", returncode: int = 0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


def _board(monkeypatch, *, answer):
    """A board whose `gh api graphql` is answered by `answer(root)` — a `_Run` for the query that
    asks `organization` or `user` (#728: the metadata is one query of ours, never `gh project`,
    which types the owner itself and demands `read:org`)."""
    calls: list[list[str]] = []

    def fake_run(args, capture_output=True, text=True, timeout=60, env=None, check=False):
        calls.append(list(args))
        assert args[1:3] == ["api", "graphql"], f"a call that is not our own GraphQL: {args[:3]}"
        query = next(a for a in args if a.startswith("query="))
        return answer("organization" if "organization(login:" in query else "user")

    monkeypatch.setattr(gp.subprocess, "run", fake_run)
    return gp.GitHubProjectBoard(owner="solo-dev", number="1", token="ghp_pat"), calls


def _project_payload(root: str) -> _Run:
    return _Run(json.dumps({"data": {root: {"projectV2": {
        "id": "PVT_kw", "field": {"id": "PVTSSF_x", "options": [
            {"id": "o1", "name": "Backlog"}, {"id": "o2", "name": "TO-DO"},
            {"id": "o3", "name": "Done"}]}}}}}))


def test_a_personal_accounts_board_resolves_through_the_user_root(monkeypatch):
    def answer(root):
        if root == "organization":
            return _Run(returncode=1, stderr="the tracker token is missing `read:org`")
        return _project_payload("user")

    board, _ = _board(monkeypatch, answer=answer)

    assert board.column_names() == ["Backlog", "TO-DO", "Done"], (
        "the board this platform created is still unreadable by it")


def test_an_organisation_board_still_resolves_through_the_organisation_root(monkeypatch):
    def answer(root):
        assert root == "organization", "the org root was not tried first"
        return _project_payload("organization")

    board, calls = _board(monkeypatch, answer=answer)

    assert board.column_names() == ["Backlog", "TO-DO", "Done"]
    assert len(calls) == 1


def test_when_nothing_answers_every_attempt_is_in_the_message(monkeypatch):
    board, _ = _board(monkeypatch, answer=lambda root: _Run(
        returncode=1, stderr=f"HTTP 403 refusing the {root} query"))

    with pytest.raises(RuntimeError) as err:
        board._ensure_meta()

    text = str(err.value)
    assert "as a organization: HTTP 403 refusing the organization query" in text, text
    assert "as a user: HTTP 403 refusing the user query" in text, (
        f"a swallowed attempt is a fix nobody can confirm: {text}")


def test_a_board_that_is_nobodys_says_so(monkeypatch):
    board, _ = _board(monkeypatch, answer=lambda root: _Run(json.dumps(
        {"data": {root: None}})))

    with pytest.raises(RuntimeError, match="no project 1 is visible"):
        board._ensure_meta()


# ── the property is the PRODUCT's, not GitHub's ────────────────────────────────────────────────

def test_the_board_contract_makes_every_vendor_answer_the_same_question():
    """Twice in four days the same defect surfaced on GitHub, and twice the fix landed in the
    GitHub adapter while nothing asked Azure DevOps or Jira the same question. The three-state
    answer (`[names]` / `None` / never a raise) is now part of the contract `beeverforge
    conformance-adapter` holds EVERY board to."""
    from beeverforge.adapters.board.base import BoardAdapter
    from beeverforge.conformance.adapters import check_board

    class _Board(BoardAdapter):
        def __init__(self, columns):
            self._columns = columns

        def column_names(self):
            if isinstance(self._columns, Exception):
                raise self._columns
            return self._columns

        def items_in_status(self, status):
            return []

        def set_column(self, *, issue, issue_url, name):
            return False

        def pickup_column(self):
            return "TO-DO"

    rules = lambda board: {f.rule for f in check_board(board)}  # noqa: E731

    assert not rules(_Board(["Backlog", "TO-DO"])), "a healthy board was faulted"
    assert not rules(_Board(None)), "None is the legitimate 'could not read' answer"
    assert "board.columns-unreadable-is-None" in rules(_Board([])), (
        "an empty list still passes as a board with no columns — the shape that let doctor "
        "report a permissions failure as a healthy setup")
    assert "board.columns-unreadable-is-None" in rules(_Board(RuntimeError("401"))), (
        "a raise still escapes into doctor as a traceback instead of a finding")
