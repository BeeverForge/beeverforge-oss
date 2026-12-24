"""#1472: a GraphQL budget that falls fast is said in the log, with this process's own `gh` calls
by kind beside it. `gh` is a stand-in and the clock is moved: nothing waits."""

from __future__ import annotations

import ast
import json
import logging
import subprocess
from pathlib import Path

import pytest

from beeverforge.adapters import github_app, github_spend
from beeverforge.adapters.board_setup.base import BoardSetupError
from beeverforge.adapters.environment.github_actions import GitHubActionsObserver
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.tracker import github_board_setup
from beeverforge.adapters.tracker import github_project as gp
from beeverforge.adapters.tracker.github import GitHubIssuesTracker

RESET = 10_000
MARK = "BEEVERFORGE_GITHUB_BUDGET_FALLING"


class Clock:
    now = 1_000.0

    def __call__(self) -> float:
        return self.now


class Gh:
    def __init__(self) -> None:
        self.remaining, self.reset, self.cost = 4_600, RESET, 1
        self.calls = 0

    def __call__(self, argv, **kwargs):
        self.calls += 1
        if any("rateLimit" in a for a in argv):
            rate = {"cost": self.cost, "remaining": self.remaining, "limit": 5000,
                    "resetAt": self.reset}
            out = json.dumps({"data": {"rateLimit": rate}})
        else:
            out = "{}"
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")


@pytest.fixture
def gh(monkeypatch):
    stand_in = Gh()
    monkeypatch.setattr(subprocess, "run", stand_in)
    monkeypatch.setattr(gp, "_epoch_of", lambda value: value)
    return stand_in


@pytest.fixture
def clock(monkeypatch):
    moved = Clock()
    monkeypatch.setattr(github_spend, "SPEND", github_spend.Spend(moved))
    return moved


@pytest.fixture
def said(caplog):
    caplog.set_level(logging.WARNING, logger="beeverforge.tracker.github_spend")
    return lambda: [r.getMessage() for r in caplog.records if MARK in r.getMessage()]


def _read(gh, remaining: int, token: str = "t") -> None:
    gh.remaining = remaining
    assert gp._graphql_budget(token).remaining == remaining


def _tracker(token: str = "t") -> GitHubIssuesTracker:
    return GitHubIssuesTracker("acme/shop", token=token)


def test_a_fast_fall_is_said_once_with_the_calls_by_kind(gh, clock, said):
    _read(gh, 4_600)
    _tracker()._gh(["issue", "view", "7", "--repo", "acme/shop"])
    _tracker()._gh(["issue", "view", "8", "--repo", "acme/shop"])
    GitHubForge("acme/shop", token="t")._gh(["pr", "view", "1", "--repo", "acme/shop"])
    clock.now += 600
    calls = gh.calls
    _read(gh, 3_800)
    assert gh.calls == calls + 1, "measuring made a call of its own"
    [line] = said()
    assert "fell 800 points in 10 minutes (3800 of 5000 left)" in line
    assert "issue view x2 (2 points)" in line and "pr view x1 (1 points)" in line
    assert "api graphql x1 (1 points)" in line
    assert "They account for 4 points; the other 796 were spent by something else" in line
    assert "an agent's own `gh` inside a job" in line
    assert "may have cost more" in line


def test_a_fall_the_stated_costs_cover_says_so(gh, clock, said):
    _read(gh, 4_600)
    gh.cost = 399
    _read(gh, 4_600)  # too soon to judge: the read it is measured from stays
    clock.now += 600
    _read(gh, 3_800)
    [line] = said()
    assert "api graphql x2 (798 points)" in line  # 399 twice is just under the fall
    assert "the other 2 were spent" in line
    clock.now += 600
    gh.cost = 900
    _read(gh, 2_900)
    assert "They account for all of it (900 points)." in said()[-1]
    assert "something else" not in said()[-1]


@pytest.mark.parametrize("seconds, remaining", [(600, 4_400), (60, 3_000)],
                         ids=["slow", "too short a span"])
def test_a_fall_that_is_not_fast_says_nothing(gh, clock, said, seconds, remaining):
    _read(gh, 4_600)
    clock.now += seconds
    _read(gh, remaining)
    assert said() == []


def test_a_new_window_is_not_a_fall(gh, clock, said):
    _read(gh, 600)
    clock.now += 600
    _read(gh, 5_000)  # it went up
    gh.reset = RESET + 3600
    clock.now += 600
    _read(gh, 3_000)  # lower, in another window
    clock.now = gh.reset + 1  # the window passed: its tally and its read are dropped
    _read(gh, 100)
    assert said() == []


def test_a_reset_a_second_apart_is_the_same_window(gh, clock, said):
    _read(gh, 4_600)
    clock.now += 600
    gh.reset = RESET + 1
    _read(gh, 3_000)
    assert len(said()) == 1


def test_one_warning_a_window_unless_the_fall_goes_on(gh, clock, said):
    for remaining, lines in [(4_600, 0), (4_000, 1), (3_400, 2), (3_390, 2), (2_800, 2)]:
        _read(gh, remaining)
        assert len(said()) == lines, remaining
        clock.now += 600


def test_two_credentials_do_not_mix(gh, clock, said):
    _read(gh, 4_600, "one")
    _read(gh, 1_000, "two")
    _tracker("two")._gh(["pr", "list", "--repo", "acme/shop"])
    clock.now += 600
    _read(gh, 3_800, "one")
    [line] = said()
    assert "pr list" not in line and "fell 800 points" in line


def test_the_tokens_of_one_app_installation_are_one_budget(gh, clock, said):
    for token in ("first", "second", "third"):
        github_spend.SPEND.minted(token, "42")
    _read(gh, 4_600, "first")
    _tracker("second")._gh(["pr", "list", "--repo", "acme/shop"])
    clock.now += 600
    _read(gh, 3_800, "third")
    [line] = said()
    assert "pr list x1" in line


def test_a_real_mint_puts_its_token_in_the_installations_budget(gh, clock, monkeypatch):
    class Minted:
        def __init__(self, token):
            self.token = token

        def raise_for_status(self):
            pass

        def json(self):
            return {"token": self.token, "expires_at": "2026-01-01T00:00:00Z"}

    monkeypatch.setattr(github_app, "_app_jwt", lambda *a: "jwt")
    for token in ("first", "second"):
        monkeypatch.setattr(github_app.httpx, "post", lambda *a, _t=token, **k: Minted(_t))
        github_app.mint_installation_token(app_id="1", private_key="k", installation_id="42")
    _tracker("first")._gh(["pr", "list", "--repo", "acme/shop"])
    assert list(github_spend.SPEND._of("second").tally) == ["pr list"]


def test_the_calls_outside_the_tracker_and_the_forge_are_counted_too(gh, clock, monkeypatch):
    monkeypatch.setattr(gp, "_OWNER_KIND", {})
    GitHubActionsObserver("acme/shop", token="t")._api("repos/acme/shop/actions/runs")
    with pytest.raises(BoardSetupError):  # the stand-in answers nothing it can read
        github_board_setup._gh_graphql("query { viewer { login } }", "t")
    gp._owner_kind("acme", lambda: "t")
    _tracker().update_body("7", "text")
    GitHubForge("acme/shop", token="t")._gh_bytes(["api", "repos/acme/shop/zip"], 5)
    tally = github_spend.SPEND._of("t").tally
    assert {kind: k.calls for kind, k in tally.items()} == {
        "api rest": 3, "api graphql": 1, "issue edit": 1}


@pytest.mark.whole_tree
def test_every_place_the_adapters_run_gh_counts_the_call():
    """A run that is not counted would be said to be somebody else's spend."""
    import beeverforge.adapters as adapters

    def is_gh(node) -> bool:
        return (isinstance(node, ast.List) and bool(node.elts)
                and isinstance(node.elts[0], ast.Constant) and node.elts[0].value == "gh")

    uncounted, seen = [], 0
    root = Path(adapters.__file__).parent
    for path in sorted(root.rglob("*.py")):
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(function, ast.FunctionDef):
                continue
            calls = [n for n in ast.walk(function) if isinstance(n, ast.Call)]
            named = {t.id for n in ast.walk(function) if isinstance(n, ast.Assign) and is_gh(n.value)
                     for t in n.targets if isinstance(t, ast.Name)}
            runs = [c for c in calls if ast.unparse(c.func) == "subprocess.run" and c.args
                    and (is_gh(c.args[0])
                         or (isinstance(c.args[0], ast.Name) and c.args[0].id in named))
                    and "'auth', 'token'" not in ast.unparse(c.args[0])]  # asks GitHub nothing
            counted = [c for c in calls if ast.unparse(c.func) == "github_spend.SPEND.note"]
            seen += len(runs)
            if len(counted) < len(runs):
                uncounted.append(f"{path.relative_to(root)}::{function.name}")
    assert uncounted == []
    assert seen >= 10


def test_no_argument_value_reaches_the_log(gh, clock, said, caplog):
    secret, repo = "ghp_SECRETSECRET1234567890", "private-owner/private-repo"
    _read(gh, 4_600, secret)
    tracker = _tracker(secret)
    tracker._gh(["issue", "comment", "7", "--repo", repo, "--body", secret])
    tracker._gh([secret, repo])
    tracker._gh(["pr", secret])
    tracker._gh(["api", f"repos/{repo}/pulls", "-f", f"token={secret}"])
    tracker._gh(["api", "graphql", "-f", f"query={{ {repo} }}"])
    clock.now += 600
    _read(gh, 3_800, secret)
    [line] = said()
    assert "issue comment x1" in line and "api rest x1 (0 points)" in line
    for record in caplog.records:
        everything = record.getMessage() + repr(record.args)
        assert secret not in everything and "private-" not in everything


def test_what_is_remembered_is_bounded(clock):
    spend = github_spend.SPEND
    for n in range(500):
        spend.note(f"token{n}", ["pr", "view", str(n)])
        spend.note("t", [f"word{n}", "view"])
        spend.minted(f"minted{n}", "1")
    assert len(spend._budgets) <= github_spend.MAX_CREDENTIALS
    assert len(spend._installations) <= 8 * github_spend.MAX_CREDENTIALS
    assert list(spend._of("t").tally) == ["other"]


def test_a_call_past_the_kinds_a_tally_names_still_counts_its_points(clock, monkeypatch):
    monkeypatch.setattr(github_spend, "MAX_KINDS", 2)
    for args in (["pr", "list"], ["pr", "view"], ["issue", "view"], ["run", "list"]):
        github_spend.SPEND.note("t", args)
    other = github_spend.SPEND._of("t").tally["other"]
    assert (other.calls, other.points, other.unstated) == (2, 1, 1)
