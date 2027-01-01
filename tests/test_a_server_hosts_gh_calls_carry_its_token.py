"""On a GitHub Enterprise Server, `gh` is handed the token under the name it reads for that host,
the App is asked on that host's own API, and the push goes to that host (#524, #151).

WHAT HAPPENED. `GH_HOST=github.example.com` was honoured where a URL was built and nowhere else.
Every `gh` call carried the token as `GH_TOKEN`, which `gh` reads only for github.com and a tenant
of ghe.com, so each was refused with HTTP 401. The App's token was asked of api.github.com, which
answers `404 Integration not found` for a Server's App. And `push_remote` named github.com, so the
Server's token was sent there.

MEASURED with gh 2.83.2 on 2026-12-19, no login and no network: for `GH_HOST=github.example.invalid`
it finds no token in `GH_TOKEN` and finds the one in `GH_ENTERPRISE_TOKEN`, and it asks
`https://github.example.invalid/api/v3/rate_limit`; for `acme.ghe.com` it is the reverse, and it
asks `https://api.acme.ghe.com/rate_limit`.

The `gh` here is a real program on PATH that records the environment it was started with; what a
real Server answers is not proven by this file.
"""

from __future__ import annotations

import os

import httpx
import pytest

from beeverforge.adapters import github_app, github_host
from beeverforge.adapters.environment.github_actions import GitHubActionsObserver
from beeverforge.adapters.forge.github import GitHubForge, discover_token
from beeverforge.adapters.tracker import github_board_setup, github_project
from beeverforge.adapters.tracker.github import GitHubIssuesTracker

TOKEN = "ghs_FictitiousServerToken0001"
SERVER = "github.example.com"
READ = ("GH_HOST", "GH_TOKEN", "GH_ENTERPRISE_TOKEN")

GH = """#!/bin/sh
echo "$GH_HOST|$GH_TOKEN|$GH_ENTERPRISE_TOKEN" >> "$GH_SEEN"
if [ -n "$GH_REFUSES" ]; then echo "$GH_REFUSES" >&2; exit 1; fi
echo '{"data": {}}'
"""


@pytest.fixture(autouse=True)
def _no_host(monkeypatch):
    for name in (*READ, "GITHUB_HOST", "GITHUB_TOKEN", "GITHUB_ENTERPRISE_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(github_project, "_OWNER_KIND", {})


@pytest.fixture
def seen(monkeypatch, tmp_path):
    """Each start of `gh`, as the three variables it was handed."""
    program = tmp_path / "bin" / "gh"
    program.parent.mkdir()
    program.write_text(GH)
    program.chmod(0o755)
    record = tmp_path / "seen"
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_SEEN", str(record))

    def read() -> list[dict[str, str]]:
        lines = record.read_text().splitlines() if record.exists() else []
        return [dict(zip(READ, line.split("|"), strict=True)) for line in lines]

    return read


#: Every place the package starts `gh` with a credential, each through the function that starts it.
DOORS = {
    "the forge": lambda: GitHubForge("acme/shop", token=TOKEN)._gh(["api", "rate_limit"]),
    "the forge's bytes": lambda: GitHubForge("acme/shop", token=TOKEN)._gh_bytes(["api", "x"], 30),
    "the tracker": lambda: GitHubIssuesTracker("acme/shop", token=TOKEN)._gh(["api", "x"]),
    "a card's body": lambda: GitHubIssuesTracker("acme/shop", token=TOKEN).update_body("1", "b"),
    "the board": lambda: github_project._run_gh(["api", "rate_limit"], TOKEN),
    "a board's owner": lambda: github_project._owner_kind("acme", lambda: TOKEN),
    "the board's creation": lambda: github_board_setup._gh_graphql("query { x }", TOKEN),
    "the CI observer": lambda: GitHubActionsObserver("acme/shop", token=TOKEN)._api("x"),
}

HOSTS = [
    pytest.param({}, {"GH_HOST": "", "GH_TOKEN": TOKEN, "GH_ENTERPRISE_TOKEN": ""},
                 id="github.com"),
    pytest.param({"GH_HOST": SERVER},
                 {"GH_HOST": SERVER, "GH_TOKEN": "", "GH_ENTERPRISE_TOKEN": TOKEN}, id="a server"),
    # `gh` does not read `GITHUB_HOST`, so the call has to be told
    pytest.param({"GITHUB_HOST": SERVER},
                 {"GH_HOST": SERVER, "GH_TOKEN": "", "GH_ENTERPRISE_TOKEN": TOKEN},
                 id="a server named by GITHUB_HOST"),
    pytest.param({"GH_HOST": "acme.ghe.com"},
                 {"GH_HOST": "acme.ghe.com", "GH_TOKEN": TOKEN, "GH_ENTERPRISE_TOKEN": ""},
                 id="a tenant of ghe.com"),
]


@pytest.mark.parametrize("named, handed", HOSTS)
@pytest.mark.parametrize("door", DOORS)
def test_gh_is_handed_the_token_under_the_name_it_reads_for_the_host(
        monkeypatch, seen, door, named, handed):
    for name, value in named.items():
        monkeypatch.setenv(name, value)

    DOORS[door]()

    assert seen() == [handed]


def test_the_boards_second_try_as_me_carries_the_same_token(monkeypatch, seen):
    monkeypatch.setenv("GH_HOST", SERVER)
    monkeypatch.setenv("GH_REFUSES", "unknown owner type")

    github_project._run_gh(["project", "view", "3", "--owner", "acme"], TOKEN)

    assert [s["GH_ENTERPRISE_TOKEN"] for s in seen()] == [TOKEN, TOKEN]


def test_the_persons_own_login_is_asked_of_the_host_the_deployment_names(monkeypatch, seen):
    """With `GITHUB_HOST` alone, `gh auth token` answered the login on github.com."""
    monkeypatch.setenv("GITHUB_HOST", SERVER)

    discover_token()

    assert [s["GH_HOST"] for s in seen()] == [SERVER]


@pytest.mark.parametrize("named", [None, "github.com", "GitHub.com", " "])
def test_on_github_com_the_environment_is_what_it_was(monkeypatch, named):
    if named is not None:
        monkeypatch.setenv("GH_HOST", named)

    assert github_host.gh_env(TOKEN) == {**os.environ, "GH_TOKEN": TOKEN}
    assert github_host.gh_env(None) == dict(os.environ)


# ── the App ─────────────────────────────────────────────────────────────────────────────────────

BASES = [(None, "https://api.github.com"), ("www.github.com", "https://api.github.com"),
         (SERVER, f"https://{SERVER}/api/v3"), ("GitHub.example.com", f"https://{SERVER}/api/v3"),
         ("acme.ghe.com", "https://api.acme.ghe.com")]


@pytest.mark.parametrize("named, base", BASES)
def test_the_app_is_asked_on_the_api_of_its_own_host(monkeypatch, named, base):
    """The mint and both reads: three calls, one address."""
    asked: list[tuple[str, str]] = []

    def answering(method, body):
        def call(url, **_kw):
            asked.append((method, url))
            return httpx.Response(200, json=body, request=httpx.Request(method, url))
        return call

    monkeypatch.setattr(github_app, "_app_jwt", lambda *_a: "signed")
    monkeypatch.setattr(github_app.httpx, "post", answering(
        "POST", {"token": TOKEN, "expires_at": "2099-01-01T00:00:00Z"}))
    monkeypatch.setattr(github_app.httpx, "get", answering(
        "GET", {"account": {"login": "acme"}, "permissions": {"checks": "read"}}))
    if named:
        monkeypatch.setenv("GH_HOST", named)
    app = {"app_id": "1", "private_key": "k", "installation_id": "55"}

    assert github_app.mint_installation_token(**app)[0] == TOKEN
    assert github_app.installation_permissions(**app) == {"checks": "read"}
    assert github_app.installation_account(**app) == ("acme", "")

    record = f"{base}/app/installations/55"
    assert asked == [("POST", f"{record}/access_tokens"), ("GET", record), ("GET", record)]


def test_the_local_stand_in_is_asked_over_plain_http_as_gh_asks_it(monkeypatch):
    monkeypatch.setenv("GH_HOST", "github.localhost")

    assert github_host.api_base() == "http://api.github.localhost"
    assert github_host.api_address() == "api.github.localhost"


@pytest.mark.parametrize("named, address", [(None, "reaches api.github.com —"),
                                            (SERVER, f"reaches {SERVER}/api/v3 —")])
def test_the_doctors_remedy_names_the_api_that_was_asked(monkeypatch, named, address):
    from beeverforge.registry import installation_scope_line

    if named:
        monkeypatch.setenv("GH_HOST", named)
    ok, _said, remedy = installation_scope_line({}, (None, "404 Integration not found"))

    assert not ok and address in remedy


# ── where else the token goes ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("named, host", [(None, "github.com"), (SERVER, SERVER)])
def test_the_push_goes_to_the_host_that_issued_the_token(monkeypatch, named, host):
    if named:
        monkeypatch.setenv("GH_HOST", named)

    assert GitHubForge("acme/shop", token=TOKEN).push_remote() == (
        f"https://x-access-token:{TOKEN}@{host}/acme/shop.git")


def test_a_board_on_a_server_is_created_on_the_variable_gh_reads_there(monkeypatch, seen):
    """`GH_TOKEN` is another host's credential there: it is not sent, and nothing is asked."""
    monkeypatch.setenv("GH_HOST", SERVER)
    monkeypatch.setenv("GH_TOKEN", "ghp_FictitiousPublicToken")
    with pytest.raises(github_board_setup.BoardSetupError, match="no tracker credential"):
        github_board_setup.create_board(owner="acme", title="t")
    assert seen() == []

    monkeypatch.setenv("GH_ENTERPRISE_TOKEN", TOKEN)
    monkeypatch.setenv("GH_REFUSES", "HTTP 401: Bad credentials")
    with pytest.raises(github_board_setup.BoardSetupError) as refused:
        github_board_setup.create_board(owner="acme", title="t")

    assert {s["GH_ENTERPRISE_TOKEN"] for s in seen()} == {TOKEN}
    assert f"{SERVER}/settings/tokens" in str(refused.value)
    assert TOKEN not in str(refused.value)


@pytest.mark.parametrize("name", ["GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"])
def test_the_servers_names_are_withheld_wherever_the_public_ones_are(monkeypatch, name):
    from beeverforge.adapters.sandbox.worktree import _scrubbed_env
    from beeverforge.certify.redact import credential_names
    from beeverforge.contracts.project import preview_name_refused

    monkeypatch.setenv(name, TOKEN)

    assert name not in _scrubbed_env(), "an agent's workspace holds the push credential"
    assert preview_name_refused(name) == "a credential of the factory's own"
    assert name in credential_names()
