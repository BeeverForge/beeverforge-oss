"""The Foundry route says which credential it runs on, and the proofs prove that one (#1236).

`resolve_route` reported `foundry` and said nothing of how the harness signs in, so a deployment
could not tell a key from an identity, and `box prove` printed "the foundry route is complete" over
a box that held neither. A keyless project names `ANTHROPIC_FOUNDRY_AUTH_TOKEN` in `box.env` and the
worker mints the value, so three more readings follow from it: `env check` must not call that name
"not set at all", `box prove` must say whether the box holds the token, and a refusal from Foundry
must name the role, because a 401 and a 403 are two different repairs.
"""

from __future__ import annotations

import time

import pytest

from beeverforge.adapters.agent.routes import ENDPOINT_OVERRIDE, resolve_route
from beeverforge.adapters.credential import foundry
from beeverforge.box_prove import Probes, _route_names, prove
from beeverforge.contracts.project import BoxConfig, Project
from tests.test_a_foundry_project_runs_with_no_api_key import _identity

TOKEN, KEY = foundry.AUTH_TOKEN_ENV, foundry.API_KEY_ENV
ON_FOUNDRY = {"CLAUDE_CODE_USE_FOUNDRY": "1", "ANTHROPIC_FOUNDRY_RESOURCE": "acme-ai"}


def _project(*names: str) -> Project:
    return Project(name="acme", repo_path="/tmp/acme", box=BoxConfig(env=list(names)))


# ── 1. the route says which credential it takes ──────────────────────────────────────────────────

def test_a_project_that_names_the_token_is_on_an_entra_id_credential():
    route = resolve_route(_project(TOKEN), env=ON_FOUNDRY)

    assert route.name == "foundry" and route.credential == "entra"
    assert TOKEN in route.optional and TOKEN in _route_names(route)


@pytest.mark.parametrize("project, env, credential", [
    (_project(KEY), ON_FOUNDRY, "key"),
    (_project(), ON_FOUNDRY, "ambient"),
])
def test_a_project_that_has_not_chosen_the_identity_is_told_how(project, env, credential):
    route = resolve_route(project, env=env)

    assert route.credential == credential
    assert f"Or name {TOKEN} to have the worker mint an Entra ID token" in route.remedy
    assert "docs/setup/foundry.md" in route.remedy


def test_a_project_that_has_chosen_the_identity_is_not_told_to_choose_it():
    route = resolve_route(_project(TOKEN), env=ON_FOUNDRY)

    assert "docs/setup/foundry.md" not in route.remedy
    assert "Entra ID credentials instead" in route.remedy, "the route's own remedy is kept whole"


def test_a_project_that_names_the_key_is_on_a_key_and_carries_no_token_name():
    route = resolve_route(_project(KEY), env=ON_FOUNDRY)

    assert route.credential == "key"
    assert TOKEN not in route.optional and TOKEN not in _route_names(route)
    assert KEY in _route_names(route)


def test_a_key_only_the_worker_holds_is_no_key_of_a_project_that_does_not_name_it():
    """A job box receives what `box.env` names: `box prove` said "complete, signs in with an API
    key" over a box that holds none."""
    assert resolve_route(_project(), env={**ON_FOUNDRY, KEY: "k"}).credential == "ambient"


def test_a_project_that_names_both_is_on_the_token_as_the_harness_prefers_it():
    assert resolve_route(_project(KEY, TOKEN), env={**ON_FOUNDRY, KEY: "k"}).credential == "entra"


def test_a_project_that_names_neither_holds_what_its_box_holds():
    """No key and no token: the harness uses the SDK's default chain INSIDE the box, which only a
    box with an identity of its own can satisfy. Said as itself, not as a key and not as a token."""
    assert resolve_route(_project(), env=ON_FOUNDRY).credential == "ambient"


def test_a_route_with_no_project_reads_the_workers_own_token():
    assert resolve_route(None, env={**ON_FOUNDRY, TOKEN: "t"}).credential == "entra"
    assert resolve_route(None, env={**ON_FOUNDRY, KEY: "k"}).credential == "key"
    assert resolve_route(None, env=ON_FOUNDRY).credential == "ambient"


def test_a_token_the_worker_holds_is_not_the_projects_unless_the_project_names_it():
    """The box receives only what `box.env` names, so a token on the worker is not a credential of
    a project that did not choose it."""
    assert resolve_route(_project(KEY), env={**ON_FOUNDRY, TOKEN: "t", KEY: "k"}
                         ).credential == "key"


def test_the_declared_endpoint_keeps_the_credential_the_route_takes():
    declared = resolve_route(_project(TOKEN), env={**ON_FOUNDRY, ENDPOINT_OVERRIDE: "https://h"})

    assert declared.name == "declared" and declared.credential == "entra"
    assert TOKEN in _route_names(declared)


@pytest.mark.parametrize("env", [{}, {"ANTHROPIC_BASE_URL": "https://gw"},
                                 {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-2"}])
def test_a_route_that_is_not_foundry_names_no_foundry_credential(env):
    route = resolve_route(_project(TOKEN), env=env)

    assert route.credential == "" and TOKEN not in _route_names(route)


# ── 2. box prove proves the credential in use ────────────────────────────────────────────────────

def _probes(route, **over) -> Probes:
    """A box that runs no image, green everywhere, whose harness answers."""
    base = dict(
        resolve_digest=lambda img: "sha256:" + "a" * 64,
        image_platform=lambda img: ("linux", "amd64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-amd64-glibc", "harnesses": ["claude"]},
        contract=lambda img: {},
        honours_image=False,
        machine_stamp=lambda: "claude 2.1.0",
        run_in_box=lambda cmd: (0, "ok"),
        harness_reachable=lambda: (True, "200"),
        setup_commands=list,
        validate_commands=dict,
        harness_name=lambda: "claude",
        harness_answers=lambda: (True, "READY", ""),
        auth_route=lambda: route,
        worker_env=lambda: dict(ON_FOUNDRY),
        env_in_box=lambda names: {n: "x" for n in names if n in (*ON_FOUNDRY, TOKEN, KEY)},
    )
    base.update(over)
    return Probes(**base)


def _the(proof, station):
    return next(f for f in proof.findings if f.check == station)


def test_the_proof_says_which_credential_the_route_is_complete_with():
    route = resolve_route(_project(TOKEN), env=ON_FOUNDRY)

    auth = _the(prove("acme", "", _probes(route)), "harness auth")

    assert auth.ok and "Entra ID token" in auth.message and "mints" in auth.message


def test_the_proof_says_a_box_that_names_no_credential_holds_its_own():
    route = resolve_route(_project(), env=ON_FOUNDRY)

    auth = _the(prove("acme", "", _probes(route)), "harness auth")

    assert auth.ok and "the box itself holds" in auth.message
    assert "names neither a key nor the token" in auth.message


def test_the_proof_says_a_key_is_a_key():
    route = resolve_route(_project(KEY), env={**ON_FOUNDRY, KEY: "k"})

    auth = _the(prove("acme", "", _probes(route)), "harness auth")

    assert auth.ok and "API key" in auth.message and "Entra ID token" not in auth.message


def test_a_box_that_was_to_be_handed_a_token_and_holds_none_fails_naming_why():
    """The project named the token and the identity did not answer, so the box holds nothing: a
    pass would launch with no credential. The station names the cause, not the route."""
    route = resolve_route(_project(TOKEN), env=ON_FOUNDRY)

    proof = prove("acme", "", _probes(
        route, env_in_box=lambda names: {n: "x" for n in names if n in ON_FOUNDRY}))

    auth = _the(proof, "harness auth")
    assert not auth.ok and not auth.advisory
    assert TOKEN in auth.message and "mint" in auth.message
    assert "managed identity" in auth.remedy and "docs/setup/foundry.md" in auth.remedy


@pytest.mark.parametrize("said", [
    "API Error: 403",
    "Forbidden",
    "PermissionDenied: the principal lacks the required data action",
    "AuthorizationFailed for the client",
    "the identity was permission denied on the resource",
    "authorization failed for the principal",
], ids=["403", "forbidden", "permissiondenied", "authorizationfailed", "permission-denied",
        "authorization-failed"])
def test_a_refusal_for_the_role_names_the_role_and_the_identity(said):
    """Each of the four ways Foundry says it is a MISSING ROLE, on its own: a word dropped from the
    reading must send one of these to the wrong repair."""
    route = resolve_route(_project(TOKEN), env=ON_FOUNDRY)

    proof = prove("acme", "", _probes(route, harness_answers=lambda: (False, said, "auth")))

    answer = _the(proof, "harness answer")
    assert not answer.ok and not answer.advisory
    assert "Foundry User" in answer.remedy and "Cognitive Services User" in answer.remedy
    assert "role" in answer.remedy and "docs/setup/foundry.md" in answer.remedy
    assert "expired" not in answer.remedy


def test_a_refusal_that_names_the_authorization_header_is_not_a_missing_role():
    """"Authorization" is the name of the header a bearer token travels in: a 401 that says it is
    about the token."""
    route = resolve_route(_project(TOKEN), env=ON_FOUNDRY)

    proof = prove("acme", "", _probes(route, harness_answers=lambda: (
        False, "API Error: 401 the Authorization header carries an expired token", "auth")))

    answer = _the(proof, "harness answer")
    assert "Foundry User" not in answer.remedy and "https://ai.azure.com" in answer.remedy


def test_a_refusal_of_the_token_itself_names_the_audience_and_the_expiry():
    route = resolve_route(_project(TOKEN), env=ON_FOUNDRY)

    proof = prove("acme", "", _probes(route, harness_answers=lambda: (
        False, "API Error: 401 Unauthorized: Access denied due to invalid subscription key", "auth")))

    answer = _the(proof, "harness answer")
    assert not answer.ok
    assert "https://ai.azure.com" in answer.remedy and "expire" in answer.remedy
    assert "Foundry User" not in answer.remedy


def test_a_box_that_names_no_credential_is_not_given_a_remedy_for_one_it_does_not_use():
    """`ambient`: neither the key nor the token is named, so neither remedy is about this box."""
    route = resolve_route(_project(), env=ON_FOUNDRY)

    proof = prove("acme", "", _probes(route, harness_answers=lambda: (
        False, "API Error: 403 Forbidden", "auth")))

    answer = _the(proof, "harness answer")
    assert not answer.ok
    assert "Foundry User" not in answer.remedy and "https://ai.azure.com" not in answer.remedy
    assert "ANTHROPIC_FOUNDRY_API_KEY" not in answer.remedy


def test_a_key_projects_refusal_is_not_given_the_roles_remedy():
    """A key has no role: telling a key project to assign one would send it to repair what is not
    broken."""
    route = resolve_route(_project(KEY), env={**ON_FOUNDRY, KEY: "k"})

    proof = prove("acme", "", _probes(route, harness_answers=lambda: (
        False, "API Error: 401 invalid subscription key", "auth")))

    answer = _the(proof, "harness answer")
    assert not answer.ok and "Foundry User" not in answer.remedy
    assert "ANTHROPIC_FOUNDRY_API_KEY" in answer.remedy


# ── 3. env check does not call a minted name unset ───────────────────────────────────────────────

def _env_names(monkeypatch, project, *, minted: bool, environ=None):
    from beeverforge.onboarding.readiness import _env_names as check
    from beeverforge.onboarding.readiness import probes_for

    for name, value in (environ or {}).items():
        monkeypatch.setenv(name, value)
    if minted:
        _identity(monkeypatch)
    probes = probes_for(project)
    finding, _ = check(probes, "worker")
    return finding


def test_a_name_the_worker_mints_is_not_reported_as_not_set(monkeypatch):
    finding = _env_names(monkeypatch, _project(TOKEN, "CLAUDE_CODE_USE_FOUNDRY"), minted=True,
                         environ={"CLAUDE_CODE_USE_FOUNDRY": "1"})

    assert finding.ok, finding.message
    assert TOKEN in finding.message and "mint" in finding.message
    assert foundry.IDENTITY in finding.message


def test_a_minted_name_nothing_can_mint_is_not_set_and_says_so(monkeypatch):
    finding = _env_names(monkeypatch, _project(TOKEN, "CLAUDE_CODE_USE_FOUNDRY"), minted=False,
                         environ={"CLAUDE_CODE_USE_FOUNDRY": "1"})

    assert not finding.ok
    assert TOKEN in finding.message and "no identity" in finding.message


def test_a_name_that_is_not_the_token_is_still_reported_when_unset(monkeypatch):
    """Minting is the token's alone: a variable that merely resembles it is a typo."""
    finding = _env_names(monkeypatch, _project("ANTHROPIC_FOUNDRY_AUTH_TOKN"), minted=True)

    assert not finding.ok and "ANTHROPIC_FOUNDRY_AUTH_TOKN" in finding.message


def test_a_token_the_operator_supplies_is_reported_as_set_and_nothing_is_minted(monkeypatch):
    minted: list = []
    _identity(monkeypatch, minted=minted)
    finding = _env_names(monkeypatch, _project(TOKEN), minted=False,
                         environ={TOKEN: "supplied"})

    assert finding.ok and minted == []
    assert time.time()  # the clock is real; nothing here reads it


# ── 4. the rehearsal box carries the minted token, and the round reaches the diff ───────────────

def _keyless_project(tmp_path):
    from beeverforge.contracts.project import ProviderRef

    repo = tmp_path / "app"
    repo.mkdir(exist_ok=True)
    return Project(
        name="acme", repo_path=str(repo), model="acme-sonnet-deployment",
        tracker=ProviderRef(kind="github", repo="acme/app"),
        box=BoxConfig(image="python:3.12", env=[
            "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_FOUNDRY_RESOURCE", TOKEN, "SYSTEM_ACCESSTOKEN"]))


def _keyless_worker(monkeypatch, *, override: bool) -> None:
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.delenv("BEEVERFORGE_TOOLBOX_VOLUME", raising=False)
    monkeypatch.delenv(KEY, raising=False)
    monkeypatch.delenv(TOKEN, raising=False)
    for name, value in ON_FOUNDRY.items():
        monkeypatch.setenv(name, value)
    if override:
        monkeypatch.setenv(ENDPOINT_OVERRIDE, "https://acme-ai.services.ai.azure.com")


@pytest.mark.parametrize("override", [True, False], ids=["override-set", "override-empty"])
def test_the_rehearsal_box_of_a_keyless_project_carries_the_token_name_and_no_key(
        monkeypatch, tmp_path, override):
    from beeverforge.onboarding import firstrun as fr

    _keyless_worker(monkeypatch, override=override)

    box = fr.probes_for(_keyless_project(tmp_path), image="python:3.12").build_box()

    carried = set(box.extra_env)
    assert TOKEN in carried and {"CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_FOUNDRY_RESOURCE"} <= carried
    assert "SYSTEM_ACCESSTOKEN" not in carried, "the rehearsal box carries the route and no more"


def test_the_rehearsal_box_of_a_key_project_does_not_carry_the_token_name(monkeypatch, tmp_path):
    """A name carried for a key project would move it onto the identity: the CLI sends the token in
    preference to the key. MUTATION: put the token in `FOUNDRY_OPTIONAL` and this goes red."""
    from beeverforge.onboarding import firstrun as fr

    _keyless_worker(monkeypatch, override=False)
    monkeypatch.setenv(KEY, "k")
    project = _keyless_project(tmp_path).model_copy(
        update={"box": BoxConfig(image="python:3.12", env=["CLAUDE_CODE_USE_FOUNDRY",
                                                           "ANTHROPIC_FOUNDRY_RESOURCE", KEY])})

    carried = set(fr.probes_for(project, image="python:3.12").build_box().extra_env)

    assert KEY in carried and TOKEN not in carried


def test_a_round_on_a_keyless_foundry_project_reaches_the_diff(monkeypatch, tmp_path):
    """`env rehearse --yes` on a project with no key anywhere: the box the round builds is handed
    the token the worker mints, and the harness, which signs in with exactly what crosses, gets as
    far as the diff. What crosses is decided by a real container box's own `_passthrough`; what is
    faked is docker, the harness and the dollar. MUTATION: leave the token's name off the route's
    names and the round stops at `agent`, with no credential."""
    import dataclasses

    from beeverforge.adapters.sandbox.container import ContainerSandbox
    from beeverforge.contracts.run import AgentRunResult
    from beeverforge.onboarding import firstrun as fr
    from tests.test_onboarding_firstrun import APPROVED, FakeBox, FakeReviewer, _manifest

    token = _identity(monkeypatch)
    _keyless_worker(monkeypatch, override=True)
    boxes: list = []

    class Box(FakeBox):
        def __init__(self, extra_env=()) -> None:
            super().__init__()
            self.extra_env = tuple(extra_env)
            #: what a real container box would hand the harness for these names, right now
            self.crossing = ContainerSandbox(image="img", extra_env=self.extra_env)._passthrough()

    def build_sandbox(*_args, **kw):
        boxes.append(Box(kw.get("extra_env", ())))
        return boxes[-1]

    class Harness:
        max_turns = 200
        model = "acme-sonnet-deployment"

        def execute(self, *, sandbox, workspace, context):  # noqa: ARG002
            if sandbox.crossing.get(TOKEN) != token:
                return AgentRunResult(ok=False, summary="Foundry refused the request: no credential")
            return AgentRunResult(ok=True, summary="added one test", cost_usd=0.2, num_turns=5)

    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.build_sandbox", build_sandbox)
    live = fr.probes_for(_keyless_project(tmp_path), image="python:3.12")
    p = dataclasses.replace(
        live, box_ready=lambda: (True, "proven", ""), gates_already_proven=lambda: True,
        manifest=lambda: _manifest(), executor=Harness, reviewer=FakeReviewer,
        context=lambda ticket, ws: object(),  # noqa: ARG005
        past_runs=lambda: None, bot=lambda: type("_Bot", (), {"name": "B", "email": "b@x"})(),
        turn_cap_enforced=lambda: True)

    run = fr.rehearse(p, consent=APPROVED)

    stages = {s.name: s for s in run.stages}
    assert stages["agent"].ok, stages["agent"].message
    assert stages["diff"].ok and stages["diff"].reached, stages["diff"].message
    assert boxes and boxes[0].crossing.get(TOKEN) == token
