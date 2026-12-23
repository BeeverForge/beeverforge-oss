"""Whether every commit since the one first read is the factory's (#1303, F2) — the owner's order
asked, pure: what the factory already recorded pushing itself, then the forge's own matched
account, and only then git's raw author/committer fields, which anybody with push access sets by
hand and which the module's docstring says prove nothing by themselves.

The forge adapter's own reading of a pull request's commits (`GitHubForge.commits`, the one real
`--jq` filter over a fake REST answer) is pinned beside it, the way
`test_a_file_renamed_away_on_github_is_a_change_to_the_old_name_too.py` pins `changed_files`.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from beeverforge.adapters.forge import base as forges
from beeverforge.adapters.forge.base import CommitHand
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.orchestrator.only_the_factory_pushed import all_the_factorys

BOT = CommitHand(sha="aaa111", author_login="bf-bot", committer_login="bf-bot",
                 author_name="BeeverForge Bot", author_email="bot@example.com",
                 committer_name="BeeverForge Bot", committer_email="bot@example.com")


# ═══ the pure rule ══════════════════════════════════════════════════════════════════════════════

def test_nothing_pushed_since_the_first_read_is_the_factorys_alone():
    assert all_the_factorys([BOT], first_read="aaa111") is True


def test_a_persons_push_with_no_matched_account_is_not_the_factorys():
    person = CommitHand(sha="bbb222", author_name="Jane Human", author_email="jane@example.com",
                        committer_name="Jane Human", committer_email="jane@example.com")
    assert all_the_factorys([BOT, person], first_read="aaa111") is False


def test_a_persons_push_matched_to_their_own_account_is_not_the_factorys():
    jane = CommitHand(sha="eee555", author_login="jane", committer_login="jane",
                      author_name="Jane Human", author_email="jane@example.com",
                      committer_name="Jane Human", committer_email="jane@example.com")
    assert all_the_factorys([BOT, jane], first_read="aaa111") is False


def test_a_matched_account_is_asked_before_raw_fields_spoofed_to_look_like_the_factorys():
    """The forge's own account, checked FIRST: a commit matched to a real account that is not the
    factory's still is not, even where its raw name and email were set to the bot's own — which
    anybody with push access can do, and which tier two is asked before so that it never has the
    final word."""
    spoofed = CommitHand(sha="eee555", author_login="someone-else", committer_login="someone-else",
                         author_name="BeeverForge Bot", author_email="bot@example.com",
                         committer_name="BeeverForge Bot", committer_email="bot@example.com")
    assert all_the_factorys([BOT, spoofed], first_read="aaa111") is False


def test_a_name_that_looks_like_the_factorys_with_a_different_email_is_not_the_factorys():
    """Git's raw fields, read last of all: the email decides before the name does, so a person
    named the same as the bot, with their own address, is still not it."""
    same_name = CommitHand(sha="eee555", author_name="BeeverForge Bot",
                           author_email="person@example.com", committer_name="BeeverForge Bot",
                           committer_email="person@example.com")
    assert all_the_factorys([BOT, same_name], first_read="aaa111") is False


def test_the_base_merged_in_by_a_persons_button_is_not_the_factorys():
    """GitHub's own "Update branch": committed by the platform's own account, authored by
    whoever clicked it — neither is the factory's."""
    update_branch = CommitHand(sha="fff666", author_login="jane", committer_login="web-flow",
                               author_name="Jane Human", author_email="jane@example.com",
                               committer_name="GitHub", committer_email="noreply@github.com")
    assert all_the_factorys([BOT, update_branch], first_read="aaa111") is False


def test_a_second_pass_of_the_factorys_matched_to_its_own_account_is_the_factorys():
    again = CommitHand(sha="ccc333", author_login="bf-bot", committer_login="bf-bot",
                       author_name="BeeverForge Bot", author_email="bot@example.com",
                       committer_name="BeeverForge Bot", committer_email="bot@example.com")
    assert all_the_factorys([BOT, again], first_read="aaa111") is True


def test_a_second_pass_the_forge_could_not_match_is_read_by_its_raw_fields_last():
    unmatched = CommitHand(sha="ddd444", author_name="BeeverForge Bot",
                           author_email="bot@example.com", committer_name="BeeverForge Bot",
                           committer_email="bot@example.com")
    assert all_the_factorys([BOT, unmatched], first_read="aaa111") is True


def test_what_the_factory_already_recorded_pushing_is_asked_before_anything_else():
    """`known` (tier one) answers for a commit even where its raw fields alone would read as a
    person's: the factory does not ask the forge or git to confirm what it already wrote down."""
    looks_like_a_person = CommitHand(sha="bbb222", author_name="Jane Human",
                                     author_email="jane@example.com",
                                     committer_name="Jane Human", committer_email="jane@example.com")
    assert all_the_factorys([BOT, looks_like_a_person], first_read="aaa111",
                            known=["bbb222"]) is True


def test_a_commit_first_read_not_among_the_pull_requests_commits_cannot_be_told():
    """A rebase, a squash, a listing with a gap: nothing here says which commits are left to
    compare, so this is a person's by the same rule an unreadable branch always got."""
    person = CommitHand(sha="bbb222", author_name="Jane Human", author_email="jane@example.com",
                        committer_name="Jane Human", committer_email="jane@example.com")
    assert all_the_factorys([BOT, person], first_read="zzz999") is None
    assert all_the_factorys([BOT, person], first_read="") is None
    assert all_the_factorys([], first_read="aaa111") is None


# ═══ the forge's own reading ════════════════════════════════════════════════════════════════════

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="the jq filter needs jq")

PULL = "https://github.com/acme/shop/pull/92"
COMMITS = [
    {"sha": "aaa111", "author": {"login": "bf-bot"}, "committer": {"login": "bf-bot"},
     "commit": {"author": {"name": "BeeverForge Bot", "email": "bot@example.com"},
                "committer": {"name": "BeeverForge Bot", "email": "bot@example.com"}}},
    {"sha": "bbb222", "author": None, "committer": None,
     "commit": {"author": {"name": "Jane Human", "email": "jane@example.com"},
                "committer": {"name": "Jane Human", "email": "jane@example.com"}}},
]


def _forge(monkeypatch) -> GitHubForge:
    forge = GitHubForge.__new__(GitHubForge)
    forge.repo = "acme/shop"

    def gh(args, timeout=120, *, stdin=None):
        expression = args[args.index("--jq") + 1]
        ran = subprocess.run(["jq", "-r", expression], input=json.dumps(COMMITS), text=True,
                             capture_output=True)
        return subprocess.CompletedProcess(args, ran.returncode, ran.stdout, ran.stderr)

    monkeypatch.setattr(forge, "_gh", gh, raising=False)
    return forge


def test_the_forges_own_matched_account_and_its_raw_fields_both_come_back(monkeypatch):
    found = forges.commits_of(_forge(monkeypatch), pr=PULL)

    assert found == [
        CommitHand(sha="aaa111", author_login="bf-bot", committer_login="bf-bot",
                   author_name="BeeverForge Bot", author_email="bot@example.com",
                   committer_name="BeeverForge Bot", committer_email="bot@example.com"),
        CommitHand(sha="bbb222", author_name="Jane Human", author_email="jane@example.com",
                   committer_name="Jane Human", committer_email="jane@example.com"),
    ]
    assert all_the_factorys(found, first_read="aaa111") is False


def test_a_forge_that_cannot_list_the_commits_answers_none(monkeypatch):
    forge = _forge(monkeypatch)
    monkeypatch.setattr(forge, "_gh", lambda *a, **k: subprocess.CompletedProcess([], 1, "", "nope"))
    assert forges.commits_of(forge, pr=PULL) is None


def test_a_row_that_answers_something_that_is_no_list_of_commits_is_read_as_unread():
    """A row from outside this repository may answer anything: a bare string is not a list, and a
    list of something else is not one of `CommitHand` — neither is "nothing was pushed"."""
    forge = type("_Row", (), {"commits": staticmethod(lambda *, pr: "not a list")})()
    assert forges.commits_of(forge, pr=PULL) is None
    forge = type("_Row", (), {"commits": staticmethod(lambda *, pr: [{"sha": "x"}])})()
    assert forges.commits_of(forge, pr=PULL) is None
