"""An OpenFactory 0.7 deployment's environment is read under BeeverForge's names until 1.1 (#264).

A deployment running 0.7 has an environment full of `OPENFACTORY_*`, and must upgrade without
editing anything first. What is held here:

  · THE RULE, on `former_names.carry_over`: an `OPENFACTORY_<SUFFIX>` is read as
    `BEEVERFORGE_<SUFFIX>` when the new name is unset; the new name wins when both are set; only
    that exact prefix is read, its suffix verbatim; and the old name leaves the environment.
  · THE WARNING: one line naming the old names and the remedy, never a value — many of these
    variables are credentials.
  · THE BOX: a credential set under its old name is withheld from a worktree workload, through
    the real entry point and the real `_scrubbed_env`, with no deny list naming the old spelling.
  · EVERY ENTRY: the command line (every command, `serve` and `worker` among them), the panel's
    `.env`, the worker's own start, the boxed job, and the two engine scripts carry the old names
    over — DRIVEN where a test can run the entry, and read off the tree where it cannot, with
    every module a process can be started from accounted for.
"""

from __future__ import annotations

import ast
import asyncio
import json
import logging
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from beeverforge import environ, former_names
from beeverforge.adapters.sandbox.worktree import _FORGE_CRED_VARS, _scrubbed_env
from beeverforge.observability import logs
from tests.test_every_process_the_deployment_starts_logs_with_a_time_a_level_and_a_name import (
    _a_fresh_process,
)
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "beeverforge"

#: Obviously not a credential: what a test sets wherever a value is needed.
FAKE = "fake-value-for-someone"


def _absent(monkeypatch, *names: str) -> None:
    """Each name unset for this test, and put back as it was afterwards — set first, so the
    monkeypatch records it even when it was not there to begin with."""
    for name in names:
        monkeypatch.setenv(name, "placeholder")
        monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def _a_process_that_has_said_nothing(monkeypatch):
    """`warn` remembers, per process, what it has said; each test is a process of its own."""
    monkeypatch.setattr(former_names, "_REPORTED", set(), raising=False)
    monkeypatch.setattr(former_names, "_WITHHELD", set(), raising=False)
    monkeypatch.setattr(former_names, "_SAID_ASIDE", set(), raising=False)


# ── the rule ────────────────────────────────────────────────────────────────────────────────────

def test_an_old_name_alone_is_read_under_the_new_one_and_leaves():
    env = {"OPENFACTORY_GH_APP_ID": "12345", "PATH": "/bin"}

    done = former_names.carry_over(env)

    assert env == {"BEEVERFORGE_GH_APP_ID": "12345", "PATH": "/bin"}
    assert done.carried == ("OPENFACTORY_GH_APP_ID",) and done.ignored == ()


def test_the_new_name_wins_when_both_are_set_and_the_old_one_is_named():
    env = {"OPENFACTORY_SANDBOX": "worktree", "BEEVERFORGE_SANDBOX": "container"}

    done = former_names.carry_over(env)

    assert env == {"BEEVERFORGE_SANDBOX": "container"}
    assert done.ignored == ("OPENFACTORY_SANDBOX",) and done.carried == ()


def test_an_empty_new_name_still_wins():
    """`BEEVERFORGE_APPROVERS=` is how the approvers command withholds the variable from a child
    (`approvals.py`): set and empty is set."""
    env = {"OPENFACTORY_APPROVERS": '{"someone": "fake-hash"}', "BEEVERFORGE_APPROVERS": ""}

    former_names.carry_over(env)

    assert env == {"BEEVERFORGE_APPROVERS": ""}


def test_the_same_value_under_both_names_says_nothing():
    """A deployment that already renamed, or a `.env` read a second time by the same process:
    nothing was ignored, so nothing is said — and the old name still leaves."""
    env = {"OPENFACTORY_SANDBOX": "worktree", "BEEVERFORGE_SANDBOX": "worktree"}

    done = former_names.carry_over(env)

    assert env == {"BEEVERFORGE_SANDBOX": "worktree"}
    assert not done and done.sentence() == ""


def test_only_the_exact_prefix_is_read_and_the_suffix_is_kept_verbatim():
    others = {"OPENFACTORYX_TOKEN": "a", "MY_OPENFACTORY_TOKEN": "b", "openfactory_token": "c",
              "OPENFACTORY_": "d"}
    env = {**others, "OPENFACTORY_GH_APP_INSTALLATION_ID": "7"}

    former_names.carry_over(env)

    assert env == {**others, "BEEVERFORGE_GH_APP_INSTALLATION_ID": "7"}


def test_the_process_environment_is_the_default(monkeypatch):
    _absent(monkeypatch, "BEEVERFORGE_REPOS_DIR")
    monkeypatch.setenv("OPENFACTORY_REPOS_DIR", "/srv/someone/repos")

    former_names.carry_over()

    assert os.environ.get("BEEVERFORGE_REPOS_DIR") == "/srv/someone/repos"
    assert "OPENFACTORY_REPOS_DIR" not in os.environ


# ── the logins are never read (#739) ────────────────────────────────────────────────────────────

#: The panel's and the product role's logins under 0.7's names, each with a sentinel value.
LOGINS = {"OPENFACTORY_PANEL_TOKEN": "sentinel-login-a-for-someone",
          "OPENFACTORY_PANEL_TOKENS": "sentinel-login-b-for-someone:someone:Someone",
          "OPENFACTORY_PRODUCT_TOKEN": "sentinel-login-c-for-someone",
          "OPENFACTORY_PRODUCT_TOKENS": "sentinel-login-d-for-someone:someone:Someone"}
OWN_LOGIN = "sentinel-own-login-for-someone"


def test_a_panel_or_product_token_under_its_old_name_is_never_read_and_leaves():
    """A login is a deployment's own: another install's, read under the new name, would let its
    people in. None is carried, all leave, and a login already set under the new name stays."""
    env = {**LOGINS, "OPENFACTORY_GH_APP_ID": "12345"}

    done = former_names.carry_over(env)

    assert sorted(env) == ["BEEVERFORGE_GH_APP_ID"], sorted(env)
    assert done.withheld == tuple(sorted(LOGINS)), done.withheld
    assert done.carried == ("OPENFACTORY_GH_APP_ID",) and done.ignored == ()

    env = {**LOGINS, "BEEVERFORGE_PANEL_TOKEN": OWN_LOGIN}
    done = former_names.carry_over(env)

    assert sorted(env) == ["BEEVERFORGE_PANEL_TOKEN"], sorted(env)
    assert env["BEEVERFORGE_PANEL_TOKEN"] == OWN_LOGIN, "the deployment's own login was changed"
    assert done.withheld == tuple(sorted(LOGINS)) and done.ignored == ()


def test_the_warning_names_the_withheld_logins_and_what_to_set_and_no_value(caplog):
    env = {**LOGINS, "OPENFACTORY_SANDBOX": "worktree"}

    with caplog.at_level(logging.WARNING, logger="beeverforge.environment"):
        former_names.warn(former_names.carry_over(env))

    said = [r.getMessage() for r in caplog.records if r.name == "beeverforge.environment"]
    assert len(said) == 1, f"{len(said)} warnings"
    line = said[0]
    for old in LOGINS:
        assert old in line, f"{old} is not named"
        assert f"BEEVERFORGE_{old[len('OPENFACTORY_'):]}" in line, f"no name to set for {old}"
    assert "not read" in line and "OPENFACTORY_SANDBOX" in line
    assert not [old for old, value in LOGINS.items() if value in line], "a login's value was said"


def test_every_login_that_closes_the_panel_is_withheld_under_its_0_7_name():
    """Not a list of four: every variable `identity/local.py` closes the panel with, the board's
    included, and one added there later, is a login this deployment never takes from 0.7."""
    from beeverforge.identity.local import CLOSING_ENVS

    olds = sorted("OPENFACTORY_" + name[len("BEEVERFORGE_"):] for name in CLOSING_ENVS)
    assert "OPENFACTORY_BOARD_TOKEN" in olds and "OPENFACTORY_BOARD_TOKENS" in olds
    env = {old: f"sentinel-{i}-for-someone" for i, old in enumerate(olds)}

    done = former_names.carry_over(env)

    assert env == {}, sorted(env)
    assert done.withheld == tuple(olds) and done.carried == () and done.ignored == ()


def test_carrying_the_environment_loads_no_identity_provider():
    """Every process entry loads `former_names` first; learning which names are logins must not
    load the identity package, its registry or the plugins, nor tie the two modules in a cycle."""
    import subprocess
    import sys

    probe = ("import sys, beeverforge.former_names as f; "
             "print(' '.join(sorted(m for m in sys.modules if m.startswith('beeverforge')))); "
             "print(len(f.NEVER_CARRIED))")
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                         check=True).stdout.split("\n")
    loaded = out[0].split()

    assert [m for m in loaded if m.startswith("beeverforge.identity")] == [], loaded
    assert "beeverforge.plugins" not in loaded, loaded
    assert out[1] == "6"


def test_the_login_names_are_one_leaf_both_modules_read():
    """`identity/local.py` and `former_names` read the panel's logins from one module that
    imports nothing, so neither needs the other to know them, and `CLOSING_ENVS` is unchanged."""
    from beeverforge import login_names
    from beeverforge.identity import local

    tree = parsed(login_names.__file__)
    assert [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))] == []
    assert local.CLOSING_ENVS is login_names.CLOSING_ENVS
    assert set(local.CLOSING_ENVS) == {
        "BEEVERFORGE_PANEL_TOKENS", "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS",
        "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_BOARD_TOKENS", "BEEVERFORGE_BOARD_TOKEN"}
    source = Path(former_names.__file__).read_text(encoding="utf-8")
    assert "beeverforge.identity" not in source


def _no_login_but(monkeypatch, **env: str) -> None:
    """A process whose environment holds no login but `env`, and has said nothing yet."""
    from beeverforge.identity.local import CLOSING_ENVS

    _absent(monkeypatch, "BEEVERFORGE_IDENTITY", *CLOSING_ENVS,
            *("OPENFACTORY_" + n[len("BEEVERFORGE_"):] for n in CLOSING_ENVS))
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    former_names.warn(former_names.carry_over())


@pytest.mark.parametrize("old", ["OPENFACTORY_PANEL_TOKEN", "OPENFACTORY_PRODUCT_TOKENS",
                                 "OPENFACTORY_BOARD_TOKEN"])
def test_a_withheld_login_alone_keeps_the_panel_closed_and_refuses_every_request(
        monkeypatch, old):
    """Carried, the 0.7 login closed the panel; withheld and counted as nothing, it would have
    left a panel open to everyone. It counts as configured and unusable, as a refused one does."""
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app
    from beeverforge.identity import build_identity
    from beeverforge.identity.local import LocalIdentity

    login = "sentinel-old-login-for-someone"
    _no_login_but(monkeypatch, **{old: f"{login}:someone:Someone" if old.endswith("S") else login})
    new = "BEEVERFORGE_" + old[len("OPENFACTORY_"):]
    assert old not in os.environ and new not in os.environ

    provider = LocalIdentity()
    assert provider.open_to_everyone() is False, "a withheld login opened the panel"
    assert provider.identify(credential=login) is None
    why = provider.misconfiguration()
    assert old in why and new in why, why
    assert login not in why, "a login's value was said"
    assert "credential store" not in why, "a withheld login was said to be the store's refusal"
    with pytest.raises(ValueError, match=old):
        build_identity()

    client = TestClient(app)
    for path in ("/api/projects", "/api/whoami"):
        answered = client.get(path)
        assert answered.status_code == 503, (path, answered.status_code)
        assert login not in answered.text
    assert client.get("/api/whoami",
                      headers={"Authorization": f"Bearer {login}"}).status_code == 503


def test_carrying_the_environment_alone_keeps_a_withheld_login_closing_the_panel(monkeypatch):
    """The panel stays closed whether or not the entry said what it carried: `carry_over` records
    the login it withheld from this process's environment, so a future entry that only carries
    cannot reopen the panel by never calling `warn`."""
    from beeverforge.identity.local import CLOSING_ENVS, LocalIdentity

    _absent(monkeypatch, "BEEVERFORGE_IDENTITY", *CLOSING_ENVS,
            *("OPENFACTORY_" + n[len("BEEVERFORGE_"):] for n in CLOSING_ENVS))
    monkeypatch.setenv("OPENFACTORY_PANEL_TOKEN", "sentinel-old-login-for-someone")

    former_names.carry_over()

    assert former_names.withheld() == ("OPENFACTORY_PANEL_TOKEN",)
    assert LocalIdentity().open_to_everyone() is False, "carried without a warning, it opened"


def test_a_mapping_of_its_own_carried_records_no_login_this_process_withheld():
    """A mapping that is not this process's environment (a measurement, a file read aside) says
    nothing about who may sign in here: carrying it closes no panel."""
    env = {"OPENFACTORY_PANEL_TOKEN": FAKE}

    done = former_names.carry_over(env)

    assert done.withheld == ("OPENFACTORY_PANEL_TOKEN",) and env == {}
    assert former_names.withheld() == ()


class _NobodyRegistered:
    """A people store that answers, and holds nobody: a new install's."""

    def has_people(self) -> bool:
        return False


def test_saying_a_mapping_of_its_own_records_no_login_and_leaves_the_panel_as_it_was(
        monkeypatch, caplog):
    """Only `carry_over` on this process's environment records a withheld login. `warn` says what
    a carry did, each login once, and records nothing: saying a measurement closes no panel."""
    from beeverforge.identity.local import CLOSING_ENVS, LocalIdentity

    _absent(monkeypatch, "BEEVERFORGE_IDENTITY", *CLOSING_ENVS,
            *("OPENFACTORY_" + n[len("BEEVERFORGE_"):] for n in CLOSING_ENVS))
    assert LocalIdentity(store=_NobodyRegistered()).open_to_everyone() is True

    with caplog.at_level(logging.WARNING, logger="beeverforge.environment"):
        former_names.warn(former_names.carry_over(dict(LOGINS)))
        former_names.warn(former_names.carry_over(dict(LOGINS)))

    said = [r.getMessage() for r in caplog.records if r.name == "beeverforge.environment"]
    assert len(said) == 1 and all(old in said[0] for old in LOGINS), said
    assert former_names.withheld() == () and former_names.found() == ()
    provider = LocalIdentity(store=_NobodyRegistered())
    assert provider.open_to_everyone() is True, "saying a mapping of its own closed the panel"
    assert provider.misconfiguration() == ""


# #769: a mapping of its own, said first, never silences the process's own withheld login.

def test_a_mapping_said_first_never_silences_the_process_own_withheld_login(monkeypatch, caplog):
    """A measurement carried and said first is not this process's environment: when this
    process's own `carry_over` later withholds the same login, it is still said (#769)."""
    from beeverforge.login_names import CLOSING_ENVS

    _absent(monkeypatch, "BEEVERFORGE_IDENTITY", *CLOSING_ENVS,
            *("OPENFACTORY_" + n[len("BEEVERFORGE_"):] for n in CLOSING_ENVS))
    former_names.warn(former_names.carry_over({"OPENFACTORY_PANEL_TOKEN": FAKE}))
    monkeypatch.setenv("OPENFACTORY_PANEL_TOKEN", FAKE)
    caplog.clear()

    with caplog.at_level(logging.WARNING, logger="beeverforge.environment"):
        former_names.warn(former_names.carry_over())

    said = [r.getMessage() for r in _environment_records(caplog)]
    assert len(said) == 1, said
    assert "OPENFACTORY_PANEL_TOKEN" in said[0] and "BEEVERFORGE_PANEL_TOKEN" in said[0], said
    assert FAKE not in said[0]


def test_a_withheld_login_admits_nobody_not_even_another_login_that_is_set(monkeypatch):
    """As a refused one (review of #822): the deployment meant its 0.7 login to be a way in, so a
    provider that admitted the other logins would be answering what it cannot check."""
    from beeverforge.identity.local import LocalIdentity

    _no_login_but(monkeypatch, OPENFACTORY_PANEL_TOKEN="sentinel-old-login-for-someone",
                  BEEVERFORGE_PRODUCT_TOKEN=OWN_LOGIN)

    provider = LocalIdentity()
    assert provider.identify(credential=OWN_LOGIN) is None
    assert provider.open_to_everyone() is False
    assert "OPENFACTORY_PANEL_TOKEN" in provider.misconfiguration()
    assert OWN_LOGIN not in provider.misconfiguration()


def test_a_withheld_login_beside_its_new_name_lets_the_deployments_own_in(monkeypatch):
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app
    from beeverforge.identity.local import LocalIdentity

    _no_login_but(monkeypatch, OPENFACTORY_PANEL_TOKEN="sentinel-old-login-for-someone",
                  BEEVERFORGE_PANEL_TOKEN=OWN_LOGIN)

    provider = LocalIdentity()
    assert provider.misconfiguration() == ""
    assert provider.open_to_everyone() is False
    assert provider.identify(credential=OWN_LOGIN) is not None
    assert provider.identify(credential="sentinel-old-login-for-someone") is None

    client = TestClient(app)
    assert client.get("/api/whoami").status_code == 401
    assert client.get("/api/whoami",
                      headers={"Authorization": f"Bearer {OWN_LOGIN}"}).status_code == 200


def test_every_other_former_name_is_carried_as_before_beside_a_login():
    env = {"OPENFACTORY_PANEL_TOKEN": FAKE, "OPENFACTORY_GH_APP_ID": "12345",
           "OPENFACTORY_SANDBOX": "worktree", "BEEVERFORGE_SANDBOX": "container"}

    done = former_names.carry_over(env)

    assert env["BEEVERFORGE_GH_APP_ID"] == "12345" and env["BEEVERFORGE_SANDBOX"] == "container"
    assert "OPENFACTORY_GH_APP_ID" in done.carried and done.ignored == ("OPENFACTORY_SANDBOX",)
    assert not [k for k in env if k.startswith("OPENFACTORY_")], sorted(env)


# ── the warning ─────────────────────────────────────────────────────────────────────────────────

def test_one_warning_names_the_old_names_and_the_remedy_and_no_value(caplog):
    secret = "fake-secret-for-someone"
    env = {"OPENFACTORY_BOT_TOKEN": secret, "OPENFACTORY_SANDBOX": "worktree-for-someone",
           "BEEVERFORGE_SANDBOX": "container"}

    with caplog.at_level(logging.WARNING, logger="beeverforge.environment"):
        former_names.warn(former_names.carry_over(env))

    said = [r for r in caplog.records if r.name == "beeverforge.environment"]
    assert len(said) == 1 and said[0].levelno == logging.WARNING, said
    line = said[0].getMessage()
    assert "OPENFACTORY_BOT_TOKEN" in line and "OPENFACTORY_SANDBOX" in line, line
    assert "rename" in line and former_names.LAST_READ_BEFORE in line, line
    assert secret not in line and "worktree-for-someone" not in line, (
        f"the warning printed a value: {line}")


def test_a_deployment_that_asked_for_json_lines_reads_the_warning_as_one(monkeypatch, capsys):
    """Said before any log is set up — the command line's callback runs before `serve` sets up
    the panel's — the warning would reach stderr as a bare line among the JSON ones."""
    _absent(monkeypatch, logs.LEVEL_VARIABLE, logs.DEPLOYMENT_VARIABLE)
    monkeypatch.setenv(logs.FORMAT_VARIABLE, "json")

    with _a_fresh_process():
        former_names.warn(former_names.carry_over({"OPENFACTORY_SANDBOX": "worktree"}))

    lines = [json.loads(line) for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert [(line["level"], line["logger"]) for line in lines] == [
        ("WARNING", "beeverforge.environment")], lines


def test_nothing_carried_is_nothing_said(caplog):
    with caplog.at_level(logging.DEBUG):
        former_names.warn(former_names.carry_over({"BEEVERFORGE_SANDBOX": "container"}))

    assert not [r for r in caplog.records if r.name == "beeverforge.environment"]


def _environment_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "beeverforge.environment"]


def test_serve_loading_env_twice_warns_once(monkeypatch, tmp_path, caplog):
    """The real `serve` sequence: the command line's callback, then the panel's own `.env` load.
    The second load puts `.env`'s `OPENFACTORY_SANDBOX` back, the new name is set to another value,
    so both loads find it ignored — and the process says so once."""
    import dotenv.main

    from beeverforge import cli
    from beeverforge.api import app

    env_file = tmp_path / ".env"
    env_file.write_text("OPENFACTORY_SANDBOX=worktree\n")
    monkeypatch.setattr(dotenv.main, "find_dotenv", lambda *_a, **_k: str(env_file))
    _absent(monkeypatch, "OPENFACTORY_SANDBOX")
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")

    with caplog.at_level(logging.WARNING, logger="beeverforge.environment"):
        cli._main()
        app._load_environment()

    said = _environment_records(caplog)
    assert len(said) == 1, [r.getMessage() for r in said]
    assert "OPENFACTORY_SANDBOX" in said[0].getMessage()
    assert os.environ["BEEVERFORGE_SANDBOX"] == "container"
    assert "OPENFACTORY_SANDBOX" not in os.environ, "the second load's old name was not removed"


def test_a_name_said_once_is_not_said_again_and_a_new_one_is(caplog):
    with caplog.at_level(logging.WARNING, logger="beeverforge.environment"):
        former_names.warn(former_names.carry_over({"OPENFACTORY_SANDBOX": "worktree"}))
        former_names.warn(former_names.carry_over({"OPENFACTORY_SANDBOX": "worktree"}))
        assert len(_environment_records(caplog)) == 1

        former_names.warn(former_names.carry_over({"OPENFACTORY_SANDBOX": "worktree",
                                                   "OPENFACTORY_REPOS_DIR": "/srv/someone"}))

    said = [r.getMessage() for r in _environment_records(caplog)]
    assert len(said) == 2, said
    assert "OPENFACTORY_REPOS_DIR" in said[1] and "OPENFACTORY_SANDBOX" not in said[1], said


def test_carrying_stays_idempotent_after_the_warning(caplog):
    """Remembering what was SAID changes nothing about what is READ: every load still carries."""
    former_names.warn(former_names.carry_over({"OPENFACTORY_SANDBOX": "worktree"}))
    env = {"OPENFACTORY_SANDBOX": "worktree"}

    former_names.carry_over(env)

    assert env == {"BEEVERFORGE_SANDBOX": "worktree"}


# ── the box ─────────────────────────────────────────────────────────────────────────────────────

def test_a_credential_under_its_old_name_does_not_reach_a_worktree_workload(monkeypatch):
    """Through the real entry (the command line's callback) and the real scrub. The scrub's deny
    list names the new spelling only; the old one is withheld because the entry removed it."""
    from beeverforge import cli

    forge = "BEEVERFORGE_FORGE_TOKEN"
    assert forge in _FORGE_CRED_VARS
    old = former_names.FORMER_PREFIX + forge.removeprefix(environ.ENV_PREFIX)
    assert old not in _FORGE_CRED_VARS, "a deny list names the old spelling: this measures nothing"
    _absent(monkeypatch, forge)
    monkeypatch.setenv(old, FAKE)

    cli._main()
    env = _scrubbed_env()

    assert old not in env and forge not in env, sorted(k for k in env if k.endswith("_TOKEN"))
    assert os.environ.get(forge) == FAKE, "the entry did not read the old name"


# ── every entry, driven ─────────────────────────────────────────────────────────────────────────

def test_a_command_reads_the_old_names_from_the_deployments_env_file(monkeypatch, tmp_path):
    """`beeverforge project list`, end to end: the registry is named ONLY by the old name, and only
    in `~/.beeverforge/env`, which the command line loads before it carries — so it is read."""
    registry = tmp_path / "registry.yaml"
    registry.write_text(f"projects:\n  someone-app:\n    name: someone-app\n"
                        f"    repo_path: {tmp_path}\n")
    _absent(monkeypatch, "BEEVERFORGE_REGISTRY", "OPENFACTORY_REGISTRY")
    host_env = Path(os.environ["HOME"]) / ".beeverforge" / "env"
    host_env.parent.mkdir(parents=True, exist_ok=True)
    host_env.write_text(f"OPENFACTORY_REGISTRY={registry}\n")

    from beeverforge.cli import app

    result = CliRunner().invoke(app, ["project", "list"])

    assert result.exit_code == 0, result.output
    assert "someone-app" in result.output, result.output
    assert "OPENFACTORY_REGISTRY" not in os.environ


def test_the_panel_carries_what_its_own_env_load_finds(monkeypatch):
    """`serve` loads `.env` again for the panel; what is there under an old name is carried."""
    import uvicorn

    from beeverforge import cli

    _absent(monkeypatch, "BEEVERFORGE_PLATFORM_NAME")
    monkeypatch.setenv("OPENFACTORY_PLATFORM_NAME", "Someone's Factory")
    monkeypatch.setattr(uvicorn, "run", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.namespace.announce_build", lambda *_a, **_k: None)

    with _a_fresh_process():
        cli.serve(host="127.0.0.1", port=8787)

    assert os.environ.get("BEEVERFORGE_PLATFORM_NAME") == "Someone's Factory"
    assert "OPENFACTORY_PLATFORM_NAME" not in os.environ


def test_the_worker_carries_before_its_log_is_set_up_and_says_so_in_it(monkeypatch, capsys):
    """`OPENFACTORY_LOG_FORMAT=json` is how a 0.7 worker asked for JSON lines. Carried before the
    log is set up, the worker writes JSON; said after it, the warning is one of those lines."""
    from beeverforge.runtime.temporal import worker

    _absent(monkeypatch, logs.FORMAT_VARIABLE, logs.LEVEL_VARIABLE, logs.DEPLOYMENT_VARIABLE)
    monkeypatch.setenv("OPENFACTORY_LOG_FORMAT", "json")

    async def _up() -> None:
        pass

    monkeypatch.setattr(worker, "main", _up)
    with _a_fresh_process():
        asyncio.run(worker.born())

    lines = [json.loads(line) for line in capsys.readouterr().err.splitlines() if line.strip()]
    warned = [line for line in lines if line["logger"] == "beeverforge.environment"]
    assert len(warned) == 1 and warned[0]["level"] == "WARNING", lines
    assert "OPENFACTORY_LOG_FORMAT" in warned[0]["message"], warned


# ── every entry, read off the tree ──────────────────────────────────────────────────────────────

#: Where each process this package can be started as carries the old names: `(module, function)`.
#: The command line's environment is loaded by the callback that runs before every command, so
#: `serve`, `worker`, `worker --with-panel` and `up` are all behind it; the panel's own `.env` load
#: (`api/app.py`) is `serve`'s second one.
ENTRIES = {
    ("cli.py", "_load_environment"),
    ("api/app.py", "_load_environment"),
    ("runtime/temporal/worker.py", "born"),
    ("runtime/temporal/worker.py", "main"),
    ("runtime/boxed_job.py", "main"),
    ("runtime/temporal/schedule.py", "main"),
    ("runtime/temporal/starter.py", "main"),
}

#: The modules a process can be started from that read no deployment configuration of their
#: own, and why — a module that gains a `__main__` must land in one of these two tables.
NOT_ENTRIES = {
    "observability/health.py": "a container's healthcheck: reads its port from its arguments, "
                               "and runs every few seconds",
    "api/openapi.py": "writes the panel's API description from a checkout",
    "api/events.py": "writes the event schema from a checkout",
    "api/vocabulary.py": "writes the server's committed words from a checkout",
    "adapters/extract/pdf.py": "a child of the worker, started with the worker's carried "
                               "environment",
    "runtime/host.py": "the reaper a supervisor leaves behind, a child of a carried process",
    "product/evaluation/__main__.py": "a contributor's battery, run from a checkout",
}


def _function(tree: ast.Module, name: str) -> ast.AST:
    found = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
             and n.name == name]
    assert len(found) == 1, f"no top-level function {name}"
    return found[0]


def _calls(node: ast.AST, attr: str, owner: str | None = None) -> list[int]:
    """The lines `owner.attr(...)` (or a bare `attr(...)` when `owner` is None) is called on."""
    lines = []
    for n in ast.walk(node):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        if owner is None and isinstance(f, ast.Name) and f.id == attr:
            lines.append(n.lineno)
        elif (isinstance(f, ast.Attribute) and f.attr == attr and isinstance(f.value, ast.Name)
              and f.value.id == owner):
            lines.append(n.lineno)
    return lines


def _starts_a_process(tree: ast.Module) -> bool:
    for n in tree.body:
        if isinstance(n, ast.If):
            for c in ast.walk(n.test):
                if isinstance(c, ast.Constant) and c.value == "__main__":
                    return True
    return False


@pytest.mark.whole_tree
def test_every_module_a_process_starts_from_is_accounted_for():
    starts = {p.relative_to(PACKAGE).as_posix() for p in sorted(PACKAGE.rglob("*.py"))
              if _starts_a_process(parsed(p))}
    assert starts, "the scan found no `__main__` module — it has stopped scanning"

    accounted = {m for m, _ in ENTRIES} | set(NOT_ENTRIES)

    assert starts - accounted == set(), (
        f"{sorted(starts - accounted)} can be started as a process: carry the old names there "
        f"(`former_names.carry_over`) or say in NOT_ENTRIES why it reads no configuration")
    assert set(NOT_ENTRIES) - starts == set(), f"{sorted(set(NOT_ENTRIES) - starts)} start no process"


@pytest.mark.parametrize("module,function", sorted(ENTRIES))
def test_each_entry_carries_the_old_names_and_says_so(module, function):
    body = _function(parsed(PACKAGE / module), function)

    carried = _calls(body, "carry_over", "former_names")
    said = _calls(body, "warn", "former_names")

    assert carried, f"{module}:{function} does not carry the old names over"
    assert said, f"{module}:{function} carries the old names over and says nothing"
    loaded = _calls(body, "load_dotenv")
    assert not loaded or max(carried) > max(loaded), (
        f"{module}:{function} carries before it loads `.env`, so a 0.7 `.env` is not carried")


@pytest.mark.whole_tree
def test_every_function_that_loads_an_env_file_carries_after_it():
    """Derived, not listed: a new place that loads `.env` is a new place an old name arrives."""
    missing = []
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = parsed(path)
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            loaded = _calls(fn, "load_dotenv")
            carried = _calls(fn, "carry_over", "former_names")
            if loaded and not (carried and max(carried) > max(loaded)):
                missing.append(f"{path.relative_to(ROOT)}:{fn.name}")
    assert missing == [], f"these load `.env` and do not carry its old names after: {missing}"


def test_the_worker_carries_before_its_log_is_set_up():
    body = _function(parsed(PACKAGE / "runtime/temporal/worker.py"), "born")

    carried = _calls(body, "carry_over", "former_names")
    configured = _calls(body, "configure", "logs")

    assert carried and configured and min(carried) < min(configured), (
        "the worker sets up its log before it reads `OPENFACTORY_LOG_FORMAT`")


def test_the_boxed_job_carries_before_it_reads_the_environment():
    body = _function(parsed(PACKAGE / "runtime/boxed_job.py"), "main")

    carried = _calls(body, "carry_over", "former_names")
    reads = [n.lineno for n in ast.walk(body) if isinstance(n, ast.Attribute)
             and n.attr == "environ"]

    assert carried and reads and min(carried) < min(reads)


# ── no add-on may take the old prefix ───────────────────────────────────────────────────────────

def test_an_add_on_may_not_name_its_variable_under_the_old_prefix():
    """Its variable would be read under the platform's name and gone before the add-on looked."""
    why = environ.reserved(former_names.FORMER_PREFIX + "SOMEONE_MODEL")

    assert why and former_names.FORMER_PREFIX in why, why
    assert environ.reserved("SOMEONE_ADDON_MODEL") is None  # the twin: a free name stays free
