"""`box prove` names a provider switch this machine sets and the box withholds (#472).

THE DEFECT. The worktree box hands a provider switch to the harness only when the project's
`box.env` names it. `box prove` reads its route from this machine's environment
(`routes.resolve_route`), so on a machine that sets `CLAUDE_CODE_USE_BEDROCK` the route is
`bedrock`, and in the box of a project that does not name the switch the route's first requirement
is missing. On a box that runs no image the `harness auth` station passed that with the sentence
written for a token variable: "no CLAUDE_CODE_USE_BEDROCK inside the box, and this box needs
none … if one IS set the harness uses it". For a switch both halves are false: one is set, and the
harness in the box does not use it.

WHAT THE PROOF CANNOT KNOW is whose switch it is. On a person's own machine it is theirs, and their
jobs leave the route they chose without a word. On a deployment that serves several projects it is
another project's, and this project is right not to name it: that is the case the scrub was changed
for, and a failure here would refuse its pickup. So the station says what is true as an advisory
finding and names `box.env`, and does not fail. Where the harness then cannot sign in, the
`harness answer` station does fail, and its remedy names the switch before the login.
"""

from __future__ import annotations

import re
import shlex

import pytest

from beeverforge.adapters.agent.routes import resolve_route
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.registry import build_sandbox
from beeverforge.box_prove import Probes, presence_script, prove
from beeverforge.contracts.project import Project
from beeverforge.factory import box_knobs

BEDROCK, VERTEX = "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"

#: What a machine's environment holds for each route, as `resolve_route` reads it.
ON_BEDROCK = {BEDROCK: "1", "AWS_REGION": "eu-west-2"}
ON_VERTEX = {VERTEX: "1", "CLOUD_ML_REGION": "europe-west1"}


def _project(env: tuple[str, ...] = ()) -> Project:
    return Project(name="p", repo_path="/tmp/p", box={"image": "python:3.12", "env": list(env)})


def _probes(**over) -> Probes:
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
    )
    base.update(over)
    return Probes(**base)


def _without(switch: str, machine: dict[str, str]):
    """What the box answers when it holds everything the machine does except the switch."""
    return lambda names: {name: "1" for name in names if name in machine and name != switch}


def _the(proof, station: str):
    return next(f for f in proof.findings if f.check == station)


# ── the station says what is true of a switch ───────────────────────────────────────────────────

@pytest.mark.parametrize("machine, switch, route_name", [
    (ON_BEDROCK, BEDROCK, "bedrock"),
    (ON_VERTEX, VERTEX, "vertex"),
])
def test_a_switch_the_box_withholds_is_named_and_not_called_unneeded(machine, switch, route_name):
    route = resolve_route(_project(), env=machine)

    proof = prove("p", "", _probes(auth_route=lambda: route,
                                   env_in_box=_without(switch, machine)))

    auth = _the(proof, "harness auth")
    assert not auth.ok and auth.advisory, f"the station passed in silence: {auth.message}"
    assert switch in auth.message and f"the {route_name} route" in auth.message
    assert "needs none" not in auth.message, "a switch this machine sets was called unneeded"
    assert "the harness uses it" not in auth.message, "the harness in the box does not use it"
    assert "box.env" in auth.remedy and switch in auth.remedy


def test_another_projects_switch_does_not_refuse_this_projects_pickup():
    """The deployment the scrub was changed for: the switch is another project's, this project
    does not name it, and its harness answers on its own route."""
    route = resolve_route(_project(), env=ON_BEDROCK)

    proof = prove("p", "", _probes(auth_route=lambda: route,
                                   env_in_box=_without(BEDROCK, ON_BEDROCK)))

    assert proof.ok, [f.message for f in proof.failures()]
    assert _the(proof, "harness auth") in proof.advisories()
    assert _the(proof, "harness answer").ok


def test_a_switch_that_reaches_the_box_is_a_complete_route():
    """The positive twin: named in `box.env`, the switch arrives and nothing is said of it."""
    route = resolve_route(_project(), env=ON_BEDROCK)

    proof = prove("p", "", _probes(auth_route=lambda: route,
                                   env_in_box=lambda names: {n: "1" for n in names
                                                             if n in ON_BEDROCK}))

    auth = _the(proof, "harness auth")
    assert auth.ok and "complete" in auth.message


def test_a_missing_token_variable_is_still_proven_on_the_login():
    """What the sentence was written for, unchanged: no variable withheld, the login stands in."""
    route = resolve_route(_project(), env={})

    proof = prove("p", "", _probes(auth_route=lambda: route, env_in_box=lambda names: {}))

    auth = _the(proof, "harness auth")
    assert auth.ok and "login on this machine" in auth.message
    assert "box.env" not in auth.message


def test_a_box_that_isolates_still_fails_for_the_switch_it_does_not_hold():
    """Unchanged: there the switch reaches the box only through `box.env`, and its absence is the
    failure the station was written for."""
    route = resolve_route(_project(), env=ON_BEDROCK)

    proof = prove("p", "an-image", _probes(honours_image=True, auth_route=lambda: route,
                                           env_in_box=_without(BEDROCK, ON_BEDROCK)))

    auth = _the(proof, "harness auth")
    assert not auth.ok and not auth.advisory
    assert "INSIDE the box" in auth.message and not proof.ok


# ── and the station that fails names the switch before the login ────────────────────────────────

NOT_SIGNED_IN = (False, "not signed in — Not logged in · Please run /login", "auth")


def test_a_harness_that_cannot_sign_in_is_told_of_the_withheld_switch_first():
    """On a person's own machine the harness answers them through the switch their shell exports,
    so "run it yourself and sign in" sends them to a login that is not what is missing."""
    route = resolve_route(_project(), env=ON_BEDROCK)

    proof = prove("p", "", _probes(auth_route=lambda: route,
                                   env_in_box=_without(BEDROCK, ON_BEDROCK),
                                   harness_answers=lambda: NOT_SIGNED_IN))

    assert not proof.ok
    answer = _the(proof, "harness answer")
    assert BEDROCK in answer.remedy and "box.env" in answer.remedy
    assert answer.remedy.index(BEDROCK) < answer.remedy.index("sign in"), answer.remedy
    assert "die on the same line" in answer.remedy


def test_with_nothing_withheld_the_sign_in_remedy_names_no_switch():
    route = resolve_route(_project(), env={})

    proof = prove("p", "", _probes(auth_route=lambda: route, env_in_box=lambda names: {},
                                   harness_answers=lambda: NOT_SIGNED_IN))

    answer = _the(proof, "harness answer")
    assert "sign in" in answer.remedy and "box.env" not in answer.remedy


# ── through the real box, as the proof builds it ────────────────────────────────────────────────

def _in_the_real_box(project: Project, tmp_path):
    """`env_in_box` over the worktree box the proof would build for `project`: the same builder,
    the same knobs and the same presence script as `box_prove.box_probes`."""
    box = build_sandbox("worktree", root=tmp_path / "boxes", **box_knobs(project))
    workspace = Workspace(path=tmp_path, branch="b", base_branch="main")

    def env_in_box(names: tuple[str, ...]) -> dict[str, str] | None:
        code, out = box.run(workspace=workspace, timeout=30,
                            command=f"sh -lc {shlex.quote(presence_script(names))}")
        if code != 0:
            return None
        return {line.strip(): "1" for line in out.splitlines() if line.strip() in names}

    return env_in_box


def test_on_one_machine_the_proof_names_the_switch_only_for_the_project_that_does_not_name_it(
        monkeypatch, tmp_path):
    """`tests/conftest.py` strips the switches before every test, so the machine's are set here."""
    monkeypatch.setenv(BEDROCK, "1")
    monkeypatch.setenv("AWS_REGION", "eu-west-2")
    on_bedrock, elsewhere = _project((BEDROCK, "AWS_REGION")), _project()

    named = prove("p", "", _probes(auth_route=lambda: resolve_route(on_bedrock),
                                   env_in_box=_in_the_real_box(on_bedrock, tmp_path)))
    unnamed = prove("p", "", _probes(auth_route=lambda: resolve_route(elsewhere),
                                     env_in_box=_in_the_real_box(elsewhere, tmp_path)))

    assert _the(named, "harness auth").ok and "complete" in _the(named, "harness auth").message
    auth = _the(unnamed, "harness auth")
    assert not auth.ok and auth.advisory and BEDROCK in auth.message
    assert unnamed.ok, [f.message for f in unnamed.failures()]


# ── the rest of the provider's variables (#885) ─────────────────────────────────────────────────

def test_a_gateway_url_the_box_withholds_is_named():
    machine = {"ANTHROPIC_BASE_URL": "https://gw.example", "ANTHROPIC_AUTH_TOKEN": "t"}
    route = resolve_route(_project(), env=machine)

    proof = prove("p", "", _probes(auth_route=lambda: route, env_in_box=lambda names: {}))

    auth = _the(proof, "harness auth")
    assert not auth.ok and auth.advisory
    assert "ANTHROPIC_BASE_URL" in auth.message and "box.env" in auth.remedy


def _a_box_holding(*held: str):
    return lambda names: {n: "1" for n in names if n in held}


def _worker(**env: str):
    return lambda: dict(env)


def test_a_bedrock_box_holding_the_switch_but_no_region_names_the_region():
    machine = {**ON_BEDROCK, "AWS_DEFAULT_REGION": "eu-west-2"}
    route = resolve_route(_project(), env=machine)

    proof = prove("p", "", _probes(auth_route=lambda: route,
                                   worker_env=_worker(**machine),
                                   env_in_box=_a_box_holding(BEDROCK)))

    auth = _the(proof, "harness auth")
    assert not auth.ok and auth.advisory
    assert "AWS_REGION" in auth.message and "AWS_REGION" in auth.remedy
    assert "box.env" in auth.remedy


def test_a_gateway_box_with_the_url_but_no_token_names_the_token():
    machine = {"ANTHROPIC_BASE_URL": "https://gw.example", "ANTHROPIC_AUTH_TOKEN": "t"}
    route = resolve_route(_project(), env=machine)

    proof = prove("p", "", _probes(auth_route=lambda: route, worker_env=_worker(**machine),
                                   env_in_box=_a_box_holding("ANTHROPIC_BASE_URL")))

    auth = _the(proof, "harness auth")
    assert not auth.ok and auth.advisory
    assert "ANTHROPIC_AUTH_TOKEN" in auth.remedy and "box.env" in auth.remedy


@pytest.mark.parametrize("name", [
    "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_FOUNDRY_RESOURCE", "ANTHROPIC_FOUNDRY_BASE_URL",
    "ANTHROPIC_FOUNDRY_API_KEY", "ANTHROPIC_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_VERTEX_PROJECT_ID", "AWS_BEARER_TOKEN_BEDROCK",
    "GOOGLE_APPLICATION_CREDENTIALS",
])
def test_a_provider_variable_set_on_the_worker_and_not_in_the_box_is_named(name):
    """On the anthropic route none of these is in `requires`: the proof must still say so, and
    say it of the machine, not of the route. A variable only the worker sets (its own SDK's
    region, say) does not select the anthropic route, and naming it does nothing for a project
    that reaches its model through anthropic (review of CORE!990)."""
    route = resolve_route(_project(), env={})

    proof = prove("p", "", _probes(auth_route=lambda: route, worker_env=_worker(**{name: "x"}),
                                   env_in_box=lambda names: {}))

    auth = _the(proof, "harness auth")
    assert not auth.ok and auth.advisory
    assert name in auth.message and name in auth.remedy and "box.env" in auth.remedy
    assert f"this machine sets {name}" in auth.message, auth.message
    assert "selects the anthropic route" not in auth.message, auth.message
    assert "through anthropic" not in auth.remedy, auth.remedy


def test_a_region_only_the_worker_sets_is_not_called_the_anthropic_routes():
    """The review's own run: `AWS_REGION` on the worker, the anthropic route, an empty box."""
    route = resolve_route(_project(), env={})

    proof = prove("p", "", _probes(auth_route=lambda: route,
                                   worker_env=_worker(AWS_REGION="eu-west-1"),
                                   env_in_box=lambda names: {}))

    auth = _the(proof, "harness auth")
    assert "route with AWS_REGION" not in auth.message, auth.message
    assert "this machine sets AWS_REGION" in auth.message, auth.message
    assert "if this project uses AWS_REGION" in auth.remedy, auth.remedy


def test_alternatives_the_route_accepts_are_offered_with_or():
    """On Bedrock with only the switch in the box, either region will do: "AWS_REGION and
    AWS_DEFAULT_REGION" asked for both, even of a worker that sets neither."""
    route = resolve_route(_project(), env=ON_BEDROCK)

    proof = prove("p", "", _probes(auth_route=lambda: route, worker_env=_worker(**{BEDROCK: "1"}),
                                   env_in_box=_a_box_holding(BEDROCK)))

    auth = _the(proof, "harness auth")
    assert not auth.ok and auth.advisory
    for text in (auth.message, auth.remedy):
        assert "AWS_REGION or AWS_DEFAULT_REGION" in text, text
        assert "AWS_REGION and AWS_DEFAULT_REGION" not in text, text


def test_a_route_variable_and_a_worker_variable_are_each_said_their_own_way():
    route = resolve_route(_project(), env=ON_BEDROCK)

    proof = prove("p", "", _probes(auth_route=lambda: route,
                                   worker_env=_worker(**ON_BEDROCK, ANTHROPIC_MODEL="m"),
                                   env_in_box=_a_box_holding(BEDROCK)))

    auth = _the(proof, "harness auth")
    assert "the bedrock route" in auth.message and "AWS_REGION or AWS_DEFAULT_REGION" in auth.message
    assert "this machine sets ANTHROPIC_MODEL" in auth.message, auth.message
    assert "route with ANTHROPIC_MODEL" not in auth.message, auth.message


def test_the_names_come_in_the_worktree_lists_order_every_run():
    """They were read off a `set`, so their order changed with `PYTHONHASHSEED`."""
    from beeverforge.adapters.sandbox.worktree import _PROVIDER_ROUTE_VARS

    every = tuple(_PROVIDER_ROUTE_VARS)
    route = resolve_route(_project(), env={})

    proof = prove("p", "", _probes(auth_route=lambda: route,
                                   worker_env=_worker(**{n: "x" for n in every}),
                                   env_in_box=lambda names: {}))

    said = [w for w in re.findall(r"[A-Z][A-Z0-9_]+", _the(proof, "harness auth").message)
            if w in every]
    assert list(dict.fromkeys(said)) == list(every)


def test_a_provider_variable_that_reaches_the_box_is_not_named():
    route = resolve_route(_project(), env={})

    proof = prove("p", "", _probes(auth_route=lambda: route,
                                   worker_env=_worker(ANTHROPIC_MODEL="m"),
                                   env_in_box=_a_box_holding("ANTHROPIC_MODEL")))

    auth = _the(proof, "harness auth")
    assert "ANTHROPIC_MODEL" not in auth.message


def test_a_box_that_isolates_does_not_name_worker_variables_as_withheld():
    route = resolve_route(_project(), env={})

    proof = prove("p", "an-image", _probes(honours_image=True, auth_route=lambda: route,
                                           worker_env=_worker(ANTHROPIC_MODEL="m"),
                                           env_in_box=lambda names: {}))

    assert "ANTHROPIC_MODEL" not in _the(proof, "harness auth").message
