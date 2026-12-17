"""A Claude Code project on Microsoft Foundry runs with no API key anywhere (#1236).

Defender for Cloud asks a Foundry resource to disable local authentication, which leaves Entra ID as
the only way in. Claude Code takes an Entra ID access token as `ANTHROPIC_FOUNDRY_AUTH_TOKEN`, read
once at start, and the factory had nothing to put there. The worker now mints one for the Foundry
audience from the machine's own identity (or its `az` login) and hands it to a box as a VALUE for
one pass, the way #373 hands a remote box the Azure DevOps token. The box never sees the identity.

THE PROJECT CHOOSES IT, BY NAMING THE VARIABLE IN `box.env`. A project that names the key keeps the
key: the CLI sends the token in preference to the key, so a token handed to a key project would move
it onto the identity without anybody having said so.

The metadata endpoint, the login and the clock are faked at the seams the suite closes
(`foundry._identity_mint`, `foundry._login_mint`, `time.time`).
"""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import pytest

from beeverforge.adapters.credential import foundry
from beeverforge.adapters.sandbox import container
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.timeouts import TIMEOUT_EXIT, timed_out
from beeverforge.adapters.sandbox.worktree import _PROVIDER_ROUTE_VARS, _scrubbed_env

TOKEN = foundry.AUTH_TOKEN_ENV
KEY = foundry.API_KEY_ENV
SWITCH = "CLAUDE_CODE_USE_FOUNDRY"

#: The real mints, kept before the suite's autouse fixture closes the seams.
_REAL_IDENTITY_MINT = foundry._identity_mint
_REAL_LOGIN_MINT = foundry._login_mint


def _jwt(expires_in: float) -> str:
    """A compact JWT whose `exp` is `expires_in` seconds from now — the only claim read."""
    def part(obj) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none'})}.{part({'exp': int(time.time() + expires_in)})}.sig"


def _identity(monkeypatch, *, expires_in: float = 3600.0, answers: bool = True,
              minted: list | None = None, source: str = "identity") -> str:
    """The machine answers for the Foundry audience: `source` is `identity` (the platform's) or
    `login` (an `az` session). Every mint is appended to `minted`."""
    token = _jwt(expires_in)

    def mint(*args):
        if minted is not None:
            minted.append(args)
        return (token, time.time() + expires_in) if answers else None

    monkeypatch.setattr(foundry, "_identity_mint", mint if source == "identity" else lambda *a: None)
    monkeypatch.setattr(foundry, "_login_mint", (lambda: mint()) if source == "login"
                        else (lambda: None))
    return token


def _workspace() -> Workspace:
    return Workspace(path=Path("/workspace"), branch="b", base_branch="main")


# ── 1. the token is the Foundry audience's, from the identity first and the login second ────────

def test_the_token_comes_from_the_platform_identity_when_it_answers(monkeypatch):
    token = _identity(monkeypatch)

    assert foundry.token() == token
    assert foundry.source() == "the identity the platform gave this machine"


def test_the_token_comes_from_the_az_login_when_no_identity_answers(monkeypatch):
    token = _identity(monkeypatch, source="login")

    assert foundry.token() == token
    assert foundry.source() == "this machine's `az` login"


def test_the_platform_identity_is_asked_before_the_login_and_the_login_not_at_all(monkeypatch):
    """Both answer: the identity wins, and the login is not even spawned (`az` is a subprocess)."""
    asked: list = []
    monkeypatch.setattr(foundry, "_identity_mint", lambda *a: ("from-identity", time.time() + 3600))
    monkeypatch.setattr(foundry, "_login_mint",
                        lambda: asked.append("login") or ("from-login", time.time() + 3600))

    assert foundry.token() == "from-identity" and asked == []


def test_no_source_answering_is_no_token_and_never_an_error(monkeypatch):
    _identity(monkeypatch, answers=False)

    assert foundry.token() is None
    assert foundry.source() == ""


def test_a_machine_that_answered_nothing_is_not_asked_again_at_every_command(monkeypatch):
    """A box asks for its environment at every command, and a machine with no identity answers an
    ask by timing out. One ask finds it out; the next minute's are not made."""
    asked: list = []
    monkeypatch.setattr(foundry, "_identity_mint", lambda *a: asked.append("identity") or None)
    monkeypatch.setattr(foundry, "_login_mint", lambda: asked.append("login") or None)

    assert [foundry.token() for _ in range(5)] == [None] * 5

    assert asked == ["identity", "login"], asked


def test_a_machine_that_answered_nothing_is_asked_again_when_the_minute_has_passed(monkeypatch):
    asked: list = []
    monkeypatch.setattr(foundry, "_identity_mint", lambda *a: asked.append("identity") or None)
    monkeypatch.setattr(foundry, "_login_mint", lambda: None)
    foundry.token()
    monkeypatch.setattr(foundry, "_FAILED_AT", time.time() - foundry.RETRY_SECONDS - 1)

    foundry.token()

    assert asked == ["identity", "identity"]


def test_a_machine_that_answers_after_the_minute_is_trusted_and_held(monkeypatch):
    token = _jwt(3600)
    minted: list = []
    monkeypatch.setattr(foundry, "_identity_mint", lambda *a: None)
    monkeypatch.setattr(foundry, "_login_mint", lambda: None)
    assert foundry.token() is None
    monkeypatch.setattr(foundry, "_FAILED_AT", time.time() - foundry.RETRY_SECONDS - 1)
    monkeypatch.setattr(foundry, "_identity_mint",
                        lambda *a: minted.append(1) or (token, time.time() + 3600))

    assert foundry.token() == token and foundry.token() == token
    assert minted == [1], "the token was held, not asked for at every command"


def test_the_identity_is_asked_for_the_foundry_audience_with_no_proxy(monkeypatch):
    """A worker on a corporate network carries `http_proxy`, and `urlopen` honours it: the
    identity's request would leave the machine for a proxy that cannot answer for it."""
    import urllib.request

    seen: dict = {}
    answer = _jwt(3600)

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps({"access_token": answer,
                               "expires_on": str(int(time.time()) + 3600)}).encode()

    class Opener:
        def open(self, request, timeout=None):
            seen["url"] = request.full_url
            seen["metadata"] = request.get_header("Metadata")
            return Response()

    def build_opener(*handlers):
        seen["handlers"] = handlers
        return Opener()

    monkeypatch.setenv("http_proxy", "http://proxy.corp:3128")
    monkeypatch.setenv(foundry.CLIENT_ID_ENV, "aaaa")
    monkeypatch.setattr(urllib.request, "build_opener", build_opener)
    got = _REAL_IDENTITY_MINT("aaaa")

    assert got is not None and got[0] == answer and got[1] > time.time()
    assert seen["url"].startswith("http://169.254.169.254/metadata/identity/oauth2/token")
    assert "resource=https%3A%2F%2Fai.azure.com" in seen["url"], seen["url"]
    assert "client_id=aaaa" in seen["url"]
    assert seen["metadata"] == "true"
    proxies = [h for h in seen["handlers"] if isinstance(h, urllib.request.ProxyHandler)]
    assert proxies and all(not h.proxies for h in proxies)


def test_a_user_assigned_identity_is_asked_by_its_client_id(monkeypatch):
    minted: list = []
    _identity(monkeypatch, minted=minted)
    monkeypatch.setenv(foundry.CLIENT_ID_ENV, "bbbb")

    foundry.token()

    assert minted == [("bbbb",)]


def test_the_login_is_asked_for_the_foundry_resource(monkeypatch):
    answer = _jwt(3600)
    seen: dict = {}

    class Done:
        returncode = 0
        stdout = json.dumps({"accessToken": answer, "expires_on": int(time.time()) + 3600})

    def run(argv, **kw):
        seen["argv"] = argv
        return Done()

    monkeypatch.setattr(foundry.subprocess, "run", run)
    got = _REAL_LOGIN_MINT()

    assert got is not None and got[0] == answer and got[1] > time.time() + 3000
    assert seen["argv"][:3] == ["az", "account", "get-access-token"]
    assert seen["argv"][seen["argv"].index("--resource") + 1] == "https://ai.azure.com"


def test_a_login_that_names_no_expiry_is_held_until_the_tokens_own(monkeypatch):
    answer = _jwt(1200)

    class Done:
        returncode = 0
        stdout = json.dumps({"accessToken": answer})

    monkeypatch.setattr(foundry.subprocess, "run", lambda argv, **kw: Done())

    assert abs(_REAL_LOGIN_MINT()[1] - (time.time() + 1200)) < 5


def test_an_identity_that_names_no_expiry_is_held_until_the_tokens_own(monkeypatch):
    import urllib.request

    answer = _jwt(1200)

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps({"access_token": answer}).encode()

    class Opener:
        def open(self, request, timeout=None):
            return Response()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: Opener())

    assert abs(_REAL_IDENTITY_MINT("")[1] - (time.time() + 1200)) < 5


def test_a_login_that_fails_or_is_absent_answers_nothing(monkeypatch):
    class Failed:
        """A command that failed is not a credential, whatever it printed before it did."""
        returncode = 1
        stdout = json.dumps({"accessToken": _jwt(3600), "expires_on": int(time.time()) + 3600})

    monkeypatch.setattr(foundry.subprocess, "run", lambda argv, **kw: Failed())
    assert _REAL_LOGIN_MINT() is None

    def missing(argv, **kw):
        raise FileNotFoundError("az")

    monkeypatch.setattr(foundry.subprocess, "run", missing)
    assert _REAL_LOGIN_MINT() is None


def test_a_token_is_held_and_minted_again_only_inside_the_margin(monkeypatch):
    minted: list = []
    _identity(monkeypatch, minted=minted, expires_in=3600)
    foundry.token()
    foundry.token()
    assert len(minted) == 1, "a token with an hour left was minted again"

    foundry._HELD.forget()
    minted.clear()
    _identity(monkeypatch, minted=minted, expires_in=foundry.MARGIN_SECONDS - 60)
    foundry.token()
    foundry.token()
    assert len(minted) == 2, "a token inside the margin was reused for another pass"


@pytest.mark.parametrize("raw", ["", "not-a-jwt", "a.b.c", "a." + "!!!" + ".c"])
def test_a_token_that_is_not_a_readable_jwt_has_no_expiry(raw):
    assert foundry.expires_at(raw) is None


def test_the_expiry_is_the_exp_claim():
    assert abs(foundry.expires_at(_jwt(600)) - (time.time() + 600)) < 5


# ── 2. the project chooses it, and only the project that chose gets it ──────────────────────────

def test_a_project_that_names_the_token_is_handed_a_minted_one_by_the_container_box(monkeypatch):
    token = _identity(monkeypatch)

    box = container.ContainerSandbox(image="img", extra_env=(TOKEN,))

    assert box._passthrough()[TOKEN] == token


def test_the_job_box_and_the_proof_box_are_handed_the_token_by_the_same_knobs(monkeypatch):
    """`box prove` and a job build their box from `factory.box_knobs`, so a project that names the
    token is handed one in both, and the proof proves the box the job will run in."""
    from beeverforge.adapters.sandbox.registry import build_sandbox
    from beeverforge.contracts.project import BoxConfig, Project
    from beeverforge.factory import box_knobs

    token = _identity(monkeypatch)
    project = Project(name="acme", repo_path="/tmp/acme",
                      box=BoxConfig(image="python:3.12", env=["CLAUDE_CODE_USE_FOUNDRY", TOKEN]))
    monkeypatch.setenv("CLAUDE_CODE_USE_FOUNDRY", "1")

    knobs = box_knobs(project)
    proof_box = build_sandbox("container", image="python:3.12", project="acme-prove", **knobs)
    job_box = build_sandbox("container", image="python:3.12", project="acme", **knobs)

    assert TOKEN in knobs["extra_env"]
    assert proof_box._passthrough()[TOKEN] == job_box._passthrough()[TOKEN] == token


def test_the_minted_token_rides_dockers_environment_never_its_command_line(monkeypatch):
    token = _identity(monkeypatch)
    box = container.ContainerSandbox(image="img", extra_env=(TOKEN,))
    box._container = "beeverforge-acme-1"
    seen: dict = {}

    def popen(argv, **kw):
        seen.update(argv=argv, env=kw.get("env"))
        return object()

    monkeypatch.setattr(container.subprocess, "Popen", popen)
    monkeypatch.setattr(container, "run_and_stream", lambda proc, **kw: (0, ""))
    box.run(workspace=_workspace(), command="true", timeout=5)

    assert TOKEN in seen["argv"] and "-e" in seen["argv"]
    assert not any(token in part for part in seen["argv"]), "the token rode on the command line"
    assert seen["env"][TOKEN] == token


def test_a_project_that_names_the_key_is_never_handed_a_token(monkeypatch):
    """The CLI sends the token in preference to the key, so a token handed to a key project would
    move it onto the identity unasked."""
    minted: list = []
    _identity(monkeypatch, minted=minted)
    monkeypatch.setenv(KEY, "the-key")

    box = container.ContainerSandbox(image="img", extra_env=(KEY,))

    assert TOKEN not in box._passthrough()
    assert minted == [], "the identity was asked for a project that named only the key"
    assert TOKEN not in _scrubbed_env((KEY,))
    assert minted == []


def test_a_token_the_operator_supplies_wins_over_a_minted_one(monkeypatch):
    minted: list = []
    _identity(monkeypatch, minted=minted)
    monkeypatch.setenv(TOKEN, "supplied-by-the-operator")

    assert container.ContainerSandbox(image="img", extra_env=(TOKEN,))._passthrough()[TOKEN] == (
        "supplied-by-the-operator")
    assert _scrubbed_env((TOKEN,))[TOKEN] == "supplied-by-the-operator"
    assert minted == []


def test_a_credential_the_store_refuses_is_not_replaced_by_a_minted_one(monkeypatch):
    """A refusal is the answer: the variable of the same name is not its fallback, and neither is
    an identity nobody was asked about."""
    from beeverforge.adapters.credential_store.registry import STORE_VAR

    minted: list = []
    _identity(monkeypatch, minted=minted)
    monkeypatch.setenv(STORE_VAR, "vault")  # a store nobody installed refuses every name

    assert TOKEN not in container.ContainerSandbox(image="img", extra_env=(TOKEN,))._passthrough()
    assert TOKEN not in _scrubbed_env((TOKEN,))
    assert minted == []


def test_an_identity_that_does_not_answer_hands_the_box_nothing(monkeypatch):
    _identity(monkeypatch, answers=False)

    assert TOKEN not in container.ContainerSandbox(image="img", extra_env=(TOKEN,))._passthrough()
    assert TOKEN not in _scrubbed_env((TOKEN,))


def test_a_worktree_role_call_is_handed_a_minted_token_when_its_project_names_it(monkeypatch):
    token = _identity(monkeypatch)

    assert _scrubbed_env((TOKEN,))[TOKEN] == token


def test_another_projects_worktree_box_never_receives_the_token(monkeypatch):
    """The name is on the provider scrub list: a worker that holds one for a project reaches no
    project that does not name it."""
    token = _identity(monkeypatch)
    monkeypatch.setenv(TOKEN, token)

    assert TOKEN in _PROVIDER_ROUTE_VARS and _PROVIDER_ROUTE_VARS[TOKEN].strip()
    assert TOKEN not in _scrubbed_env()
    assert TOKEN not in _scrubbed_env(("SOMETHING_ELSE",))
    assert _scrubbed_env((TOKEN,))[TOKEN] == token


def test_a_remote_box_is_handed_the_minted_token_as_a_value(monkeypatch):
    from beeverforge.contracts.project import BoxConfig, Project
    from beeverforge.credentials import box_launch_credentials

    token = _identity(monkeypatch)
    project = Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[TOKEN]))

    env, references = box_launch_credentials(project, "fargate", object())

    assert env[TOKEN] == token and references == {}


def test_a_remote_box_of_a_project_that_names_no_token_is_handed_none(monkeypatch):
    from beeverforge.contracts.project import BoxConfig, Project
    from beeverforge.credentials import box_launch_credentials

    minted: list = []
    _identity(monkeypatch, minted=minted)

    env, _ = box_launch_credentials(
        Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[KEY])), "fargate", object())

    assert TOKEN not in env and minted == []


def test_a_remote_box_is_handed_a_token_the_operator_supplies_and_nothing_is_minted(monkeypatch):
    from beeverforge.contracts.project import BoxConfig, Project
    from beeverforge.credentials import box_launch_credentials

    minted: list = []
    _identity(monkeypatch, minted=minted)
    monkeypatch.setenv(TOKEN, "supplied-by-the-operator")

    env, _ = box_launch_credentials(
        Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[TOKEN])), "fargate",
        object())

    assert TOKEN not in env and minted == [], "the box's own launcher forwards the supplied name"


def test_a_remote_box_is_handed_nothing_for_a_name_the_store_refuses(monkeypatch):
    from beeverforge.adapters.credential_store.registry import STORE_VAR
    from beeverforge.contracts.project import BoxConfig, Project
    from beeverforge.credentials import box_launch_credentials

    minted: list = []
    _identity(monkeypatch, minted=minted)
    monkeypatch.setenv(STORE_VAR, "vault")

    env, _ = box_launch_credentials(
        Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[TOKEN])), "fargate",
        object())

    assert TOKEN not in env and minted == []


def test_a_remote_box_launches_nothing_when_the_identity_does_not_answer(monkeypatch):
    """A box launched without its credential fails inside with a sentence about the wrong thing."""
    from beeverforge.contracts.project import BoxConfig, Project
    from beeverforge.credentials import CredentialUnavailable, box_launch_credentials

    _identity(monkeypatch, answers=False)

    with pytest.raises(CredentialUnavailable, match="Foundry"):
        box_launch_credentials(
            Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[TOKEN])), "fargate",
            object())


# ── 3. a pass that would outlive the token is bounded, and says why ─────────────────────────────

def test_a_pass_is_bounded_to_the_life_the_token_has_left():
    timeout, note = foundry.bound_pass(4 * 3600, _jwt(1800))

    assert 1800 - foundry.SAFETY_SECONDS - 5 <= timeout <= 1800 - foundry.SAFETY_SECONDS
    assert "token" in note and "expires" in note


def test_a_pass_that_fits_inside_the_token_keeps_its_own_wall():
    assert foundry.bound_pass(300, _jwt(3600)) == (300, "")


@pytest.mark.parametrize("token", [None, "", "not-a-jwt"])
def test_a_token_with_no_readable_expiry_bounds_nothing(token):
    assert foundry.bound_pass(4 * 3600, token) == (4 * 3600, "")


def test_a_spent_token_bounds_nothing_so_the_harness_says_what_it_refused():
    """Nothing here renews a token a box holds; a pass of a second would only hide the refusal."""
    assert foundry.bound_pass(4 * 3600, _jwt(-30)) == (4 * 3600, "")
    assert foundry.bound_pass(4 * 3600, _jwt(-1))[0] == 4 * 3600


def test_a_token_nearly_spent_still_bounds_the_pass_to_what_it_has_left():
    """A source can hand back a token it cached with a minute to run. A pass that began on it and
    was not bounded would fail half way with a 401; one that is bounded ends and is continued."""
    timeout, note = foundry.bound_pass(4 * 3600, _jwt(foundry.SAFETY_SECONDS - 10))
    assert timeout == foundry.MIN_PASS_SECONDS and foundry.TOKEN_WALL in note

    timeout, note = foundry.bound_pass(4 * 3600, _jwt(20))
    assert 15 <= timeout <= 21 and foundry.TOKEN_WALL in note, "a pass longer than the token"

    timeout, _ = foundry.bound_pass(4 * 3600, _jwt(foundry.SAFETY_SECONDS + 600))
    assert 595 <= timeout <= 601, "a token with eleven minutes left is held to ten"


def test_the_container_box_runs_a_pass_inside_the_token_and_says_so_at_the_wall(monkeypatch):
    _identity(monkeypatch, expires_in=900)
    box = container.ContainerSandbox(image="img", extra_env=(TOKEN,))
    box._container = "beeverforge-acme-1"
    seen: dict = {}
    monkeypatch.setattr(container.subprocess, "Popen", lambda argv, **kw: object())

    def stream(proc, **kw):
        seen.update(kw)
        return TIMEOUT_EXIT, "BEEVERFORGE_TIMEOUT: killed after 840s\npartial"

    monkeypatch.setattr(container, "run_and_stream", stream)
    rc, out = box.run(workspace=_workspace(), command="claude -p x", timeout=4 * 3600)

    assert seen["timeout"] <= 900 - foundry.SAFETY_SECONDS
    assert timed_out(rc, out) and "partial" in out
    assert "token" in out and "expires" in out, "the wall said nothing about the token"


def test_a_pass_that_ends_on_its_own_says_nothing_about_the_token(monkeypatch):
    _identity(monkeypatch, expires_in=900)
    box = container.ContainerSandbox(image="img", extra_env=(TOKEN,))
    box._container = "beeverforge-acme-1"
    monkeypatch.setattr(container.subprocess, "Popen", lambda argv, **kw: object())
    monkeypatch.setattr(container, "run_and_stream", lambda proc, **kw: (0, "done"))

    assert box.run(workspace=_workspace(), command="true", timeout=4 * 3600) == (0, "done")


def test_the_worktree_box_runs_a_pass_inside_the_token_and_says_so_at_the_wall(
        monkeypatch, tmp_path):
    from beeverforge.adapters.sandbox import worktree

    _identity(monkeypatch, expires_in=900)
    box = worktree.WorktreeSandbox(root=tmp_path, extra_env=(TOKEN,))
    seen: dict = {}

    class Proc:
        pass

    monkeypatch.setattr(worktree.subprocess, "Popen",
                        lambda command, **kw: seen.update(env=kw["env"]) or Proc())

    def stream(proc, **kw):
        seen["timeout"] = kw["timeout"]
        return TIMEOUT_EXIT, "BEEVERFORGE_TIMEOUT: killed after 840s\npartial"

    monkeypatch.setattr(worktree, "run_and_stream", stream)
    rc, out = box.run(workspace=Workspace(path=tmp_path, branch="b", base_branch="main"),
                      command="claude -p x", timeout=4 * 3600)

    assert seen["timeout"] <= 900 - foundry.SAFETY_SECONDS
    assert seen["env"][TOKEN].count(".") == 2, "the box was not handed the minted token"
    assert timed_out(rc, out) and "expires" in out


# ── 4. the box never receives the machine's identity ────────────────────────────────────────────

#: Everything an Azure SDK or a platform's own agent reads to become the machine: the managed
#: identity endpoints of App Service and Arc, the service principal's secret and certificate, the
#: federated token's file, and the tenant and client the SDK's default chain is told to use.
IDENTITY_VARS = (
    "IDENTITY_ENDPOINT", "IDENTITY_HEADER", "IDENTITY_SERVER_THUMBPRINT",
    "MSI_ENDPOINT", "MSI_SECRET",
    "AZURE_CLIENT_SECRET", "AZURE_CLIENT_CERTIFICATE_PATH", "AZURE_CLIENT_CERTIFICATE_PASSWORD",
    "AZURE_FEDERATED_TOKEN_FILE", "AZURE_USERNAME", "AZURE_PASSWORD",
)


def test_the_box_is_handed_the_foundry_token_and_none_of_the_machines_identity(monkeypatch):
    token = _identity(monkeypatch)
    for name in (*IDENTITY_VARS, "AZURE_CLIENT_ID", "AZURE_TENANT_ID"):
        monkeypatch.setenv(name, "the-machine")

    handed = container.ContainerSandbox(image="img", extra_env=(TOKEN,))._passthrough()
    scrubbed = _scrubbed_env((TOKEN,))

    assert handed == {TOKEN: token}
    for name in IDENTITY_VARS:
        assert name not in scrubbed, f"the worktree box received {name}"


def test_a_project_that_names_an_identity_variable_keeps_it_as_it_does_for_aws(monkeypatch):
    """The scrub is the default, not a wall: what an operator names in `box.env` is theirs to give,
    for the reason `_scrubbed_env` states for every list it keeps."""
    monkeypatch.setenv("AZURE_CLIENT_SECRET", "named-on-purpose")
    monkeypatch.setenv("MSI_SECRET", "not-named")

    scrubbed = _scrubbed_env(("AZURE_CLIENT_SECRET",))

    assert scrubbed["AZURE_CLIENT_SECRET"] == "named-on-purpose"
    assert "MSI_SECRET" not in scrubbed


def test_the_machines_az_session_is_never_mounted_into_a_container_box():
    """`~/.azure` is the `az` login; a box that mounts it IS the person or the machine."""
    source = Path(container.__file__).read_text()

    assert ".azure" not in source and "AZURE_CONFIG_DIR" not in source


def test_the_doctor_asks_whether_a_box_reaches_the_identity_only_of_a_project_that_chose_it(
        monkeypatch):
    from beeverforge.contracts.project import BoxConfig, Project
    from beeverforge.doctor import probes_for

    chose = Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[TOKEN]))
    kept_the_key = Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[KEY]))

    assert probes_for(chose).box_identity is not None
    assert probes_for(kept_the_key).box_identity is None
    assert probes_for(Project(name="acme", repo_path="/tmp/acme")).box_identity is None


def test_a_container_box_that_reaches_the_metadata_endpoint_is_red_with_the_rule_that_closes_it(
        monkeypatch):
    from beeverforge.contracts.project import BoxConfig, Project
    from beeverforge.doctor import probes_for
    from beeverforge.runtime.temporal import io

    monkeypatch.setattr(io, "default_sandbox", lambda: "container")
    monkeypatch.setattr(container, "metadata_reached",
                        lambda network, cut_off=False: (True, "172.18.0.0/16"))

    ok, message, remedy = probes_for(
        Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[TOKEN]))).box_identity()

    assert not ok and "169.254.169.254" in message
    assert "DOCKER-USER -s 172.18.0.0/16" in remedy
    assert "docs/setup/foundry.md" in remedy and "azure-devops.md" not in remedy


def test_the_worktree_box_tells_a_foundry_project_to_name_the_key_instead(monkeypatch):
    from beeverforge.contracts.project import BoxConfig, Project
    from beeverforge.doctor import probes_for
    from beeverforge.runtime.temporal import io

    monkeypatch.setattr(io, "default_sandbox", lambda: "worktree")

    ok, message, remedy = probes_for(
        Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[TOKEN]))).box_identity()

    assert not ok and f"name {KEY} in `box.env` instead of {TOKEN}" in remedy
    assert "identity: workload" not in remedy


# ── 5. the harness and the doctor read the Foundry credential the worker will use ────────────────

def _foundry_settings(**held) -> dict[str, str]:
    return {"CLAUDE_CODE_USE_FOUNDRY": "1", **held}


def test_a_foundry_worker_with_a_key_has_a_credential_and_it_is_the_key():
    from beeverforge.adapters.agent.registry import harness_provider_credential

    assert harness_provider_credential("claude_code", _foundry_settings(**{KEY: "k"}))[0] == KEY


def test_a_foundry_worker_with_a_token_supplied_has_a_credential_and_it_is_the_token():
    """The token wins over the key, as it does in the CLI."""
    from beeverforge.adapters.agent.registry import harness_provider_credential

    assert harness_provider_credential("claude_code",
                                    _foundry_settings(**{KEY: "k", TOKEN: "t"}))[0] == TOKEN


def test_a_foundry_worker_with_neither_is_not_a_worker_with_no_credential():
    """A keyless worker holds no variable: the token is minted for the project that names it. It
    was reported as having no agent credential, and refused a pass before one was tried."""
    from beeverforge.adapters.agent.registry import harness_provider_credential

    name, said, repair = harness_provider_credential("claude_code", _foundry_settings())

    assert name == "CLAUDE_CODE_USE_FOUNDRY" and repair == ""
    assert TOKEN in said and "mints" in said


def test_a_switch_that_is_off_is_not_foundry():
    from beeverforge.adapters.agent.claude_code import foundry_credential_in
    from beeverforge.adapters.agent.registry import harness_provider_credential

    assert foundry_credential_in({"CLAUDE_CODE_USE_FOUNDRY": "0", KEY: "k"}) is None
    assert harness_provider_credential("claude_code", {"CLAUDE_CODE_USE_FOUNDRY": "0"}) is None
    assert harness_provider_credential("codex", {"CLAUDE_CODE_USE_FOUNDRY": "1"}) is None


def test_the_installers_preflight_does_not_refuse_a_keyless_foundry_deployment(monkeypatch):
    """It runs before the stack has an identity, and read a worker with no Claude token as one with
    no credential at all: the first line a keyless deployment met, before any pass."""
    from beeverforge import preflight

    monkeypatch.setattr(preflight, "_settings", lambda: _foundry_settings())

    ok, message, *_ = preflight._probe_agent_credential()

    assert ok and "CLAUDE_CODE_USE_FOUNDRY" in message


def test_the_installers_preflight_still_refuses_a_worker_with_no_credential_at_all(monkeypatch):
    from beeverforge import preflight

    monkeypatch.setattr(preflight, "_settings", dict)

    ok, message, repair = preflight._probe_agent_credential()

    assert not ok and "CLAUDE_CODE_OAUTH_TOKEN" in repair


def test_the_foundry_switch_is_not_a_credential_the_store_is_asked_about():
    """`credential_names` is the harness's table, asked of the credential store by name: a switch
    that is no secret does not belong in it."""
    from beeverforge.adapters.agent.registry import credential_names

    assert "CLAUDE_CODE_USE_FOUNDRY" not in credential_names("claude_code")


def _doctor_credential(monkeypatch, project):
    from beeverforge.doctor import probes_for

    monkeypatch.setenv("CLAUDE_CODE_USE_FOUNDRY", "1")
    monkeypatch.setenv("ANTHROPIC_FOUNDRY_RESOURCE", "acme-foundry")
    return probes_for(project).agent_credential()


def test_the_doctor_proves_the_token_the_worker_mints_for_a_project_that_chose_it(monkeypatch):
    from beeverforge.contracts.project import BoxConfig, Project

    _identity(monkeypatch, expires_in=3000)

    ok, message, *_ = _doctor_credential(
        monkeypatch, Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[SWITCH, TOKEN])))

    assert ok
    assert foundry.IDENTITY in message and "https://ai.azure.com" in message
    assert "49 min" in message or "50 min" in message, message


def test_the_doctor_names_the_login_when_that_is_what_answered(monkeypatch):
    from beeverforge.contracts.project import BoxConfig, Project

    _identity(monkeypatch, source="login")

    ok, message, *_ = _doctor_credential(
        monkeypatch,
        Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[SWITCH, TOKEN])))

    assert ok and foundry.LOGIN in message


def test_the_doctor_refuses_a_project_that_chose_the_identity_when_none_answers(monkeypatch):
    """The worker would launch a pass with no credential, and the harness would say a sentence about
    a deployment name. It is said here, with the way out."""
    from beeverforge.contracts.project import BoxConfig, Project

    _identity(monkeypatch, answers=False)

    ok, message, remedy = _doctor_credential(
        monkeypatch,
        Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[SWITCH, TOKEN])))

    assert not ok
    assert "ai.azure.com" in message and "acme" in message
    assert "managed identity" in remedy and "docs/setup/foundry.md" in remedy
    assert "Foundry User" in remedy


def test_the_doctor_asks_the_identity_nothing_of_a_project_that_kept_the_key(monkeypatch):
    from beeverforge.contracts.project import BoxConfig, Project

    minted: list = []
    _identity(monkeypatch, minted=minted)
    monkeypatch.setenv(KEY, "k")

    ok, message, *_ = _doctor_credential(
        monkeypatch,
        Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[SWITCH, KEY])))

    assert ok and KEY in message and minted == []


def test_a_project_that_names_no_credential_is_not_green_because_the_worker_is_on_foundry(
        monkeypatch):
    """The worker's switch is the whole deployment's, and the box receives only what `box.env`
    names. A project that names neither the token nor a key it holds has no credential in its box,
    exactly as before this change: red, and nothing is minted for it."""
    from beeverforge.contracts.project import BoxConfig, Project

    minted: list = []
    _identity(monkeypatch, minted=minted)

    for names in ([], [SWITCH], [SWITCH, KEY]):   # the key is named, and the worker holds none
        ok, message, *_ = _doctor_credential(
            monkeypatch, Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=names)))

        assert not ok, (names, message)

    assert minted == []


def test_a_project_that_does_not_name_the_switch_is_not_on_the_route_whatever_the_worker_says(
        monkeypatch):
    """Its container box receives only what `box.env` names, and the worktree box strips the
    switch: the harness there does not take the Foundry route at all."""
    from beeverforge.contracts.project import BoxConfig, Project

    _identity(monkeypatch)

    ok, message, *_ = _doctor_credential(
        monkeypatch, Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[TOKEN])))

    assert not ok, message


def test_the_credential_a_project_has_is_the_one_its_box_is_handed():
    from beeverforge.adapters.agent.claude_code import foundry_credential_in

    held = {"CLAUDE_CODE_USE_FOUNDRY": "1", KEY: "k", TOKEN: "t"}

    assert foundry_credential_in(held, [SWITCH, KEY])[0] == KEY
    assert foundry_credential_in(held, [SWITCH, TOKEN, KEY])[0] == TOKEN
    assert foundry_credential_in(held, [KEY]) is None
    assert foundry_credential_in({"CLAUDE_CODE_USE_FOUNDRY": "1"}, [SWITCH, TOKEN])[0] == SWITCH
    assert foundry_credential_in({"CLAUDE_CODE_USE_FOUNDRY": "1"}, [SWITCH]) is None
    assert foundry_credential_in({"CLAUDE_CODE_USE_FOUNDRY": "1", KEY: "k"}, [SWITCH]) is None


# ── 6. a judging role's box, and a pass the token ends ───────────────────────────────────────────

def test_a_judging_roles_box_is_handed_the_token_only_when_its_project_names_it(
        monkeypatch, tmp_path):
    """The sizer, the tech lead and the product role run their harness in `judging_worktree`, built
    from the project's `box.env`. Run through that box, as a role's harness is."""
    from beeverforge.adapters.sandbox.registry import judging_worktree
    from beeverforge.contracts.project import BoxConfig, Project

    token = _identity(monkeypatch)
    command = f'printf "%s" "${{{TOKEN}:-absent}}"'

    def seen_by_the_role(*names: str) -> str:
        box = judging_worktree(
            Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=list(names))),
            root=tmp_path / "boxes")
        rc, out = box.run(workspace=Workspace(path=tmp_path, branch="b", base_branch="main"),
                          command=command, timeout=30)
        assert rc == 0, out
        return out.strip()

    assert seen_by_the_role(SWITCH, TOKEN) == token
    assert seen_by_the_role(SWITCH, KEY) == "absent"
    assert seen_by_the_role() == "absent"


class _ScriptedBox:
    """A box that answers each command with the next scripted `(rc, output)`, and keeps the
    commands it was given."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.commands: list[str] = []

    def harness_path(self, name: str) -> str:
        return name

    def run(self, *, workspace, command: str, timeout: int):  # noqa: ARG002
        self.commands.append(command)
        return self.answers.pop(0)


def _walled_by_the_token(session: str = "s-1") -> tuple[int, str]:
    """What a box returns for a pass `bound_pass` cut: the wall's marker, led by our sentence."""
    _, note = foundry.bound_pass(4 * 3600, _jwt(900))
    started = json.dumps({"type": "system", "subtype": "init", "session_id": session})
    return TIMEOUT_EXIT, f"{note}\nBEEVERFORGE_TIMEOUT: killed after 840s\n{started}\n"


def _answered(session: str = "s-1") -> tuple[int, str]:
    return 0, json.dumps({"type": "result", "subtype": "success", "is_error": False,
                          "result": "done", "session_id": session, "total_cost_usd": 0.01,
                          "num_turns": 2}) + "\n"


def _ask(box):
    from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter

    return ClaudeCodeAdapter().ask(sandbox=box, workspace=_workspace(), prompt="a question")


def test_a_pass_the_token_cut_is_continued_on_a_fresh_one_and_not_parked():
    """The wall's own sentence says the agent hit the four-hour wall and is stuck, and a hold on
    that is read by a person and by the classifier: a pass cut at fifteen minutes by a clock it
    never saw must not become one. It goes on, in the same session."""
    box = _ScriptedBox(_walled_by_the_token("s-9"), _answered("s-9"))

    result = _ask(box)

    assert result.ok and len(box.commands) == 2
    assert "--resume s-9" in box.commands[1] and "--resume" not in box.commands[0]


def test_a_pass_the_token_keeps_cutting_stops_after_a_few_laps_and_says_why():
    from beeverforge.adapters.agent.claude_code import _TOKEN_LAPS
    from beeverforge.techlead.classify import TRANSIENT, classify

    box = _ScriptedBox(*[_walled_by_the_token() for _ in range(_TOKEN_LAPS + 1)])

    result = _ask(box)

    assert not result.ok and len(box.commands) == _TOKEN_LAPS + 1
    assert result.summary.startswith(foundry.TOKEN_WALL)
    assert "four" not in result.summary and "stuck" not in result.summary
    assert result.pause_reason is None and not result.walled
    # …and the sentence is read by the machine that classifies a hold before any person does: it
    # must not be read as a service that will answer again, which spends a whole pass per try
    assert classify(f"agent stopped: {result.summary}").cause != TRANSIENT


def test_a_pass_that_hit_the_real_wall_is_still_the_wall():
    walled = (TIMEOUT_EXIT, "BEEVERFORGE_TIMEOUT: killed after 14400s\npartial")

    result = _ask(_ScriptedBox(walled))

    assert result.walled and "wall-clock wall" in result.summary
    assert not result.summary.startswith(foundry.TOKEN_WALL)


def test_a_wall_whose_output_merely_says_the_marker_somewhere_is_still_the_wall():
    """The output is the stream of a repository's work: a word in it is not ours."""
    walled = (TIMEOUT_EXIT, f"BEEVERFORGE_TIMEOUT: killed after 14400s\nread: {foundry.TOKEN_WALL}")

    assert _ask(_ScriptedBox(walled)).walled


def test_the_tokens_wall_is_recognised_only_where_it_leads_the_output():
    assert foundry.ended_at_the_token(f"{foundry.TOKEN_WALL} this pass was given 10s")
    assert not foundry.ended_at_the_token(f"x\n{foundry.TOKEN_WALL} …")
    assert not foundry.ended_at_the_token("") and not foundry.ended_at_the_token(None)


@pytest.mark.parametrize("said", [
    "API Error: 403 Forbidden",
    "API Error: 403 PermissionDenied: the principal lacks the required data action",
    "API Error: 403 AuthorizationFailed: the client does not have authorization",
])
def test_a_refusal_for_the_role_is_a_credential_stop_a_person_fixes(said):
    """The remedy for a missing role is only reached when the stop is classified as an
    authentication one, and a Foundry 403 was classified as nothing."""
    from beeverforge.adapters.agent.claude_code import _parse_stream

    out = json.dumps({"type": "result", "subtype": "error", "is_error": True, "result": said,
                      "session_id": "s"})

    assert _parse_stream(1, out).pause_reason == "auth"


@pytest.mark.parametrize("said", [
    "EACCES: permission denied, open '/etc/hosts'",
    "the forge answered 403 to `gh pr view`",
    "bash: ./run.sh: Permission denied",
    "git push failed: remote: Permission denied (403)",
    "AuthorizationFailed when listing the storage account in the test",
])
def test_a_403_a_tool_got_is_not_a_credential_of_this_harness(said):
    """These words are on EVERY Claude Code project's error envelopes, not Foundry's: only the
    API's own `API Error: 403` is a credential a person fixes."""
    from beeverforge.adapters.agent.claude_code import _parse_stream

    envelope = json.dumps({"type": "result", "subtype": "error", "is_error": True, "result": said,
                           "session_id": "s"})
    killed_prose = f"{said}\n"

    assert _parse_stream(1, envelope).pause_reason is None
    assert _parse_stream(1, killed_prose).pause_reason is None


def test_a_result_that_merely_mentions_a_403_in_its_own_prose_is_no_stop():
    """Pause detection is on an error envelope only: a ticket about a 403 handler is not one."""
    from beeverforge.adapters.agent.claude_code import _parse_stream

    out = json.dumps({"type": "result", "subtype": "success", "is_error": False,
                      "result": "added a handler for a 403 response", "session_id": "s"})

    assert _parse_stream(0, out).pause_reason is None


# ── 7. a box of a project that chose the identity is cut off from the metadata endpoint ──────────

def _the_sidecars_command(cname: str) -> list[str]:
    from beeverforge.adapters.preview.compose import UTILITY_IMAGE

    return ["docker", "run", "--rm", "--network", f"container:{cname}", "--cap-drop", "ALL",
            "--cap-add", "NET_ADMIN", "--security-opt", "no-new-privileges", UTILITY_IMAGE,
            "ip", "route", "add", "blackhole", "169.254.169.254/32"]


def test_the_cut_is_a_sidecar_in_the_boxs_own_network_with_one_capability(monkeypatch):
    """`NET_ADMIN` belongs to the sidecar, which shares the box's network namespace and exits: the
    box itself is never given it, so it cannot remove the route."""
    calls: list = []
    monkeypatch.setattr(container, "_host", lambda argv, **kw: calls.append(argv) or (0, "bridge"))

    assert container.cut_off_from_the_metadata_endpoint("box-1") == ""

    assert calls == [["docker", "inspect", "--format", "{{.HostConfig.NetworkMode}}", "box-1"],
                     _the_sidecars_command("box-1")]


@pytest.mark.parametrize("mode", ["host", "container:0123abcd"])
def test_a_box_whose_network_is_not_its_own_is_never_cut_off_because_the_route_would_be_the_hosts(
        monkeypatch, mode):
    """A sidecar with NET_ADMIN in the HOST's namespace writes the blackhole into the machine's own
    routing table, where it stays: the worker then cannot ask the endpoint for its own identity.
    Asked of the box (what the daemon did), refused by name, and no sidecar is ever started."""
    calls: list = []
    monkeypatch.setattr(container, "_host", lambda argv, **kw: calls.append(argv) or (0, mode))

    said = container.cut_off_from_the_metadata_endpoint("box-1")

    assert "was not started" in said and mode in said and "network namespace" in said
    assert not any("NET_ADMIN" in c for c in calls), "a route was written into a shared namespace"


def test_a_box_whose_network_cannot_be_read_is_not_cut_off_on_a_guess(monkeypatch):
    calls: list = []
    monkeypatch.setattr(container, "_host",
                        lambda argv, **kw: calls.append(argv) or (1, "Error: No such container"))

    said = container.cut_off_from_the_metadata_endpoint("box-1")

    assert "could not say what network" in said and "No such container" in said
    assert not any("NET_ADMIN" in c for c in calls)


@pytest.mark.parametrize("mode", ["bridge", "default", "acme-net", "none", ""])
def test_a_network_of_the_boxs_own_is_cut_where_it_is(monkeypatch, mode):
    monkeypatch.setattr(container, "_host", lambda argv, **kw: (0, mode))

    assert container.cut_off_from_the_metadata_endpoint("box-1") == ""


@pytest.mark.parametrize("network", ["host", "container:abc"])
def test_a_project_that_chose_the_identity_cannot_be_given_a_network_that_is_not_its_own(network):
    with pytest.raises(ValueError, match="cut off from the machine's metadata endpoint"):
        container.ContainerSandbox(image="img", extra_env=(TOKEN,), network=network)

    # a project that kept the key is cut off from nothing, and may use the network it asked for
    assert container.ContainerSandbox(image="img", extra_env=(KEY,), network=network)


def test_the_doctor_does_not_write_a_route_into_the_host_to_measure_one(monkeypatch):
    calls: list = []
    monkeypatch.setattr(container, "_host", lambda argv, **kw: calls.append(argv) or (0, ""))

    reached, why = container.metadata_reached("host", cut_off=True)

    assert reached is None and "cannot be cut off" in why and "host" in why
    assert calls == [], "a container was started on the host's network to be measured"


def test_a_cut_that_cannot_be_made_is_said_in_one_sentence_with_what_docker_said(monkeypatch):
    monkeypatch.setattr(container, "_host",
                        lambda argv, **kw: (125, "pull access denied\nfor alpine"))

    said = container.cut_off_from_the_metadata_endpoint("box-1")

    assert "box-1" in said and "169.254.169.254" in said and "was not started" in said
    assert "pull access denied for alpine" in said and "\n" not in said


def _a_daemon(monkeypatch, tmp_path, *, cut: tuple[int, str] = (0, "")):
    calls: list[list[str]] = []

    def host(cmd, *_, **__):
        calls.append(list(cmd))
        if cmd[:2] == ["docker", "inspect"] and "{{.HostConfig.NetworkMode}}" in cmd:
            return 0, "bridge"
        if cmd[:2] == ["docker", "inspect"]:
            return 1, ""
        if "NET_ADMIN" in cmd:
            return cut
        return 0, ""

    monkeypatch.setattr(container, "_host", host)
    monkeypatch.setattr(container, "_materialize_workspace", lambda **_: "a" * 40)
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    return calls


def _prepare(box, tmp_path):
    return box.prepare(repo_path=tmp_path / "cache", base_branch="main", branch="beeverforge/7")


def test_a_project_that_chose_the_identity_has_its_box_cut_off_before_anything_runs_in_it(
        monkeypatch, tmp_path):
    calls = _a_daemon(monkeypatch, tmp_path)

    _prepare(container.ContainerSandbox(image="img", extra_env=(TOKEN,)), tmp_path)

    started = next(i for i, c in enumerate(calls) if c[:3] == ["docker", "run", "-d"])
    cname = calls[started][calls[started].index("--name") + 1]
    cut = calls.index(_the_sidecars_command(cname))
    first_exec = next(i for i, c in enumerate(calls) if c[:2] == ["docker", "exec"])
    assert started < cut < first_exec, "the box ran something before it was cut off"


def test_a_project_that_did_not_choose_it_has_no_sidecar(monkeypatch, tmp_path):
    calls = _a_daemon(monkeypatch, tmp_path)

    _prepare(container.ContainerSandbox(image="img", extra_env=(KEY,)), tmp_path)

    assert not any("NET_ADMIN" in c for c in calls)


def test_a_box_that_cannot_be_cut_off_is_refused_and_not_left_running(monkeypatch, tmp_path):
    """Fail closed: a box on the machine, handed a token for Foundry, and able to ask the endpoint
    for the identity beside it is the thing this exists to prevent."""
    calls = _a_daemon(monkeypatch, tmp_path, cut=(125, "no such image"))
    box = container.ContainerSandbox(image="img", extra_env=(TOKEN,))

    with pytest.raises(RuntimeError, match="could not be cut off"):
        _prepare(box, tmp_path)

    started = next(c for c in calls if c[:3] == ["docker", "run", "-d"])
    assert ["docker", "rm", "-f", started[started.index("--name") + 1]] in calls
    assert box._container is None
    assert not any(c[:2] == ["docker", "exec"] for c in calls), "something ran in the refused box"


def test_the_doctor_measures_a_foundry_projects_box_the_way_it_is_started(monkeypatch):
    """A container on the bridge reaches the endpoint, and a box cut off does not: asking the
    first would send an operator to a host rule the box already makes unnecessary."""
    from beeverforge.contracts.project import BoxConfig, Project
    from beeverforge.doctor import probes_for
    from beeverforge.runtime.temporal import io

    monkeypatch.setattr(io, "default_sandbox", lambda: "container")
    asked: list = []
    monkeypatch.setattr(
        container, "metadata_reached",
        lambda network, cut_off=False: asked.append(cut_off) or (False, "10.0.0.0/16"))

    ok, message, _ = probes_for(
        Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=[TOKEN]))).box_identity()

    assert ok and asked == [True] and "measured now" in message
    # …and the green line is about the job box, which the line says, because the judging roles are
    # not in it
    assert "judging roles" in message and "~/.azure" in message


def test_the_doctor_measures_an_axis_identitys_box_as_it_is_not_cut_off(monkeypatch):
    """Only the box of a project that names the Foundry token cuts itself off. A project that
    declares `identity: workload` on an axis is bounded by the host's rule, and the measurement
    says whether that rule is there: measuring it as a box cut off would call it safe."""
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.doctor import probes_for
    from beeverforge.runtime.temporal import io

    monkeypatch.setattr(io, "default_sandbox", lambda: "container")
    asked: list = []
    monkeypatch.setattr(
        container, "metadata_reached",
        lambda network, cut_off=False: asked.append(cut_off) or (True, "10.0.0.0/16"))
    ref = ProviderRef(kind="azure_devops", repo="api", options={
        "organization": "acme", "project": "Deskline", "identity": "workload"})

    ok, message, remedy = probes_for(Project(
        name="dsk", repo_path="/tmp/dsk", tracker=ref, forge=ref)).box_identity()

    assert not ok and asked == [False] and "DOCKER-USER" in remedy
    assert "judging roles" not in message, "the caveat belongs to the Foundry token"


def test_the_caveat_about_the_judging_roles_is_the_foundry_projects_and_no_other(monkeypatch):
    """A green line about an axis's identity says what it measured, which is the box a host rule
    closes; the sentence about the judging roles is about the Foundry token."""
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.doctor import probes_for
    from beeverforge.runtime.temporal import io

    monkeypatch.setattr(io, "default_sandbox", lambda: "container")
    monkeypatch.setattr(container, "metadata_reached",
                        lambda network, cut_off=False: (False, "10.0.0.0/16"))
    ref = ProviderRef(kind="azure_devops", repo="api", options={
        "organization": "acme", "project": "Deskline", "identity": "workload"})

    ok, message, _ = probes_for(Project(
        name="dsk", repo_path="/tmp/dsk", tracker=ref, forge=ref)).box_identity()

    assert ok and "measured now" in message and "judging roles" not in message


def test_the_probe_of_a_box_cut_off_cuts_it_before_it_asks_and_stops_it_after(monkeypatch):
    calls: list = []

    def host(cmd, **kw):
        calls.append(list(cmd))
        if cmd[:2] == ["docker", "exec"]:
            return 0, "@@end"   # nothing answered: the probe ran to its end and was told nothing
        return 0, ""

    monkeypatch.setattr(container, "_host", host)

    container.metadata_reached("bridge", cut_off=True)

    # the probe container, the cut (asked of the probe's network first), the question, the stop,
    # and then the network's subnet
    assert [c[1] for c in calls] == ["run", "inspect", "run", "exec", "kill", "network"]
    assert "NET_ADMIN" in calls[2] and "NET_ADMIN" not in calls[0], "the probe was given the cap"


def test_the_probe_that_cannot_cut_the_box_off_says_it_could_not_measure(monkeypatch):
    monkeypatch.setattr(container, "_host", lambda cmd, **kw: (
        (125, "no such image") if "NET_ADMIN" in cmd else (0, "")))

    reached, why = container.metadata_reached("bridge", cut_off=True)

    assert reached is None and "could not be cut off" in why


def _a_daemon_answers_with_alpine() -> bool:
    import shutil
    import subprocess

    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "image", "inspect", "alpine:3"], capture_output=True,
                              timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.mark.slow
@pytest.mark.xdist_group("docker")
@pytest.mark.skipif(not _a_daemon_answers_with_alpine(), reason="no daemon with alpine:3 here")
def test_a_real_box_cannot_reach_the_endpoint_or_take_the_cut_off(tmp_path):
    """The thing itself, against a real daemon (the rows above test the words about it): the box
    has the route, a connection to the address fails at once, the box cannot remove the route, and
    an address beside it still answers."""
    import subprocess
    import uuid

    cname = f"beeverforge-cutoff-{uuid.uuid4().hex[:8]}"

    def docker(*argv, timeout=60):
        return subprocess.run(["docker", *argv], capture_output=True, text=True, timeout=timeout)

    assert docker("run", "-d", "--rm", "--name", cname, "alpine:3", "sleep", "60").returncode == 0
    try:
        assert container.cut_off_from_the_metadata_endpoint(cname) == ""

        route = docker("exec", cname, "ip", "route", "show")
        reaches = docker("exec", cname, "sh", "-c",
                         "echo | nc -w 2 169.254.169.254 80 >/dev/null 2>&1; echo $?")
        removes = docker("exec", cname, "ip", "route", "del", "blackhole", "169.254.169.254/32")
        the_loopback = docker("exec", cname, "sh", "-c", "echo | nc -w 2 127.0.0.1 80; echo $?")
    finally:
        docker("kill", cname)

    assert "blackhole 169.254.169.254" in route.stdout, route.stdout
    assert reaches.stdout.strip() != "0", "the box reached the metadata endpoint"
    assert removes.returncode != 0 and "not permitted" in (removes.stdout + removes.stderr).lower()
    assert the_loopback.returncode == 0, "the control could not even run"
