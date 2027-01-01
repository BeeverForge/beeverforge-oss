"""Session-wide guarantees for the test suite.

The one that matters: **a test can never hold a credential that acts on something real.**

This is not hypothetical. `beeverforge/cli.py` used to call `load_dotenv()` at module import time, so any
test that imported it — directly or transitively — pulled the whole of `.env` into the process:
live GitHub App credentials for a client's repository, a Slack bot token, a Temporal API key, a
Claude OAuth token. Under `pytest-randomly` the tests that ran afterwards inherited them, and two
of them made a real authenticated HTTPS call to GitHub, surfacing as a `ReadTimeout` that vanished
in isolation.

The import-time load is fixed at its source. This is the floor underneath it, because the fix and
the floor fail differently: the fix can be undone by the next person who adds a convenience import
of `load_dotenv`, and nothing about that change would look dangerous in review.
"""

from __future__ import annotations

import asyncio
import gc
import inspect
import os
import re
import shutil
import signal
import tempfile
import threading
import time
import traceback
import uuid
from pathlib import Path

import pytest

from tests.the_checkout_stays_clean import the_guard_for
from tests.the_runners_trust import CHECKOUT_ROOT, the_runners_trust_in_the_checkout
from tests.the_tree_read_once import forget as forget_the_trees

#: Everything that would let a test ACT on real infrastructure. Deliberately not "every secret" —
#: the criterion is authority, not confidentiality.
LIVE_CREDENTIALS = (
    # the forge: create issues, comment, push, merge
    "BEEVERFORGE_GH_APP_ID",
    "BEEVERFORGE_GH_APP_INSTALLATION_ID",
    "BEEVERFORGE_GH_APP_KEY",
    "BEEVERFORGE_GH_APP_KEY_CONTENT",
    "BEEVERFORGE_BOT_TOKEN",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    # the channel: post to a client's workspace
    "SLACK_BOT_TOKEN",
    "SLACK_APP_TOKEN",
    "SLACK_SIGNING_SECRET",
    # the durable engine: start and signal real workflows
    "TEMPORAL_API_KEY",
    "TEMPORAL_TLS_CERT",
    "TEMPORAL_TLS_KEY",
    # the harness: spend money
    "CLAUDE_CODE_OAUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    # the cloud: launch tasks, write telemetry
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_PROFILE",
)


def _axis_overrides() -> tuple[str, ...]:
    """The deployment's OPINIONS about which harness, model and auth route to use.

    Not credentials — configuration — and it leaks by the same route and does the same damage. A
    `.env` carrying `BEEVERFORGE_EXECUTOR_MODEL=opus` reaches the session through any entry point that
    loads it, outlives the test that called one, and then every later test resolves a model the
    developer's machine chose rather than the one the test declared. Assertions about the harness
    axis silently measure `.env`; under `pytest-randomly` a different set each run.

    It surfaced when the OpenCode adapter started refusing a model with no `provider/` prefix:
    29 tests failed on a random seed and none on a fixed one, which is the signature of a leak
    rather than a flake — the same signature the credential half of this file was written for.

    DERIVED from the registries rather than listed, so a new role or a new override cannot join
    the axis and quietly stay out of the strip."""
    from beeverforge.adapters.agent.registry import ROLE_MODELS, ROLES
    from beeverforge.adapters.embed.local import DIGEST_ENV, MODEL_ENV
    from beeverforge.adapters.embed.registry import KIND_ENV

    return (*ROLES.values(), *ROLE_MODELS.values(), "BEEVERFORGE_PLANNER_MODEL",
            # what `routes.py` reads to decide where the harness talks
            "BEEVERFORGE_HARNESS_ENDPOINT", "ANTHROPIC_BASE_URL",
            "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
            # which model makes the product index's vectors (#269 slice 2): a developer's local
            # model must not decide whether a test's search ran by meaning
            KIND_ENV, MODEL_ENV, DIGEST_ENV)


def _strip() -> None:
    """Delete rather than blank: `os.environ["X"] = ""` still satisfies `"X" in os.environ`, and
    several call sites test membership rather than truthiness."""
    import os

    for name in (*LIVE_CREDENTIALS, *_axis_overrides()):
        os.environ.pop(name, None)


@pytest.fixture(autouse=True, scope="session")
def _a_busy_machine_fails_no_workflow() -> None:
    """THE ENGINE GIVES ONE STEP OF A WORKFLOW TWO SECONDS OF THE WALL CLOCK, and fails the step
    past them. On a machine busy with the rest of the suite a step of a second takes more, so a
    test failed or passed by what ran beside it. A minute still ends a workflow that never
    yields."""
    from temporalio.worker import _workflow

    made = _workflow._WorkflowWorker.__init__

    def patient(self, *args, **kwargs) -> None:
        made(self, *args, **kwargs)
        if self._deadlock_timeout_seconds is not None:
            self._deadlock_timeout_seconds = 60

    _workflow._WorkflowWorker.__init__ = patient


@pytest.fixture(autouse=True, scope="session")
def _no_live_credentials_at_import() -> None:
    """Strip before anything is collected.

    Session scope is what catches an IMPORT-time loader — the failure that started this. A
    function-scoped fixture runs after every module has already been imported, by which time the
    damage is done.
    """
    _strip()


#: THE OPERATOR'S OWN WORLD, captured ONCE before anything here redirects it (#365). A real
#: BeeverForge deployment lives under `~/.beeverforge/` — the generated `env`, `registry.yaml`,
#: `board.db`, `metrics.db` — and it exports its configuration into the shell that launches the
#: suite (`BEEVERFORGE_BOARD_DB`, `BEEVERFORGE_OWN_WORK`, `TEMPORAL_ADDRESS`, …). ADR-0049 puts
#: that deployment on the very machine a contributor works on, so the suite read BOTH: a default
#: with no override falls to `namespace.operator_path` — `Path.home()/.beeverforge/…`, the
#: operator's live files — and the box kind, the engine address and `own_work` read the loaded
#: shell. A suite whose meaning, and whose WRITES, depend on who runs it is the leak the credential
#: floor and the registry floor above are earlier halves of. `tests/test_the_suite_reads_no_
#: operators_beeverforge.py` is the guard.
_OPERATOR_HOME: Path | None = None
#: name → sha256 of the value. DIGESTS, NEVER VALUES: these are the operator's secrets (a panel
#: token, a bot token), and the point of taking them away is that no test can read them — a copy
#: kept for the guard to compare against would be one more place to read them from.
_OPERATOR_ENV: dict[str, str] = {}

#: HOW AN xdist WORKER LEARNS WHAT THE CONTROLLER TOOK AWAY. Workers are spawned after the
#: controller's `pytest_configure` has already stripped the variables and re-homed `HOME`, so a
#: worker capturing for itself would capture the controller's suite home and an empty environment,
#: and every check against them would be vacuous under `-n`. The controller hands both down in
#: xdist's own `workerinput` (`_HandDown`) — NOT through the environment, which every nested pytest
#: a test starts would inherit and mistake for its own operator.
_HANDED_DOWN = "beeverforge_suite_operator"


class _HandDown:
    """Registered on the controller only when xdist is installed: an unknown `pytest_*` hook in a
    conftest is an error where the plugin is absent."""

    @staticmethod
    def pytest_configure_node(node) -> None:
        node.workerinput[_HANDED_DOWN] = {"home": str(_OPERATOR_HOME), "env": dict(_OPERATOR_ENV)}

#: The two prefixes a deployment's environment carries. Everything the platform reads by
#: configuration is `BEEVERFORGE_*` (`environ.ENV_PREFIX`), and the durable engine adds `TEMPORAL_*`
#: — both are the operator's when they arrive in the shell, and both are stripped so no test reads
#: them. The suite SETS its own under `BEEVERFORGE_*` (a registry, a log dir, a cache); those are
#: written back AFTER this strip, by the fixtures and hooks that own them. `OPENFACTORY_*` is the
#: third (#264): an OpenFactory 0.7 deployment's names, which every entry point now reads as their
#: `BEEVERFORGE_*` twins — so a contributor who also runs 0.7 would otherwise hand a test that
#: calls an entry point that deployment's live credentials under the new names.
OPERATOR_PREFIXES = ("BEEVERFORGE_", "TEMPORAL_", "OPENFACTORY_")

#: THE SUITE'S OWN LOCALE, for every test and every subprocess one starts. A tool speaks the
#: machine's language: under `LANG=pt_BR.UTF-8` git said `Permissão negada` where
#: `test_a_file_the_scan_could_not_READ_is_never_reported_as_a_CREDENTIAL` looks for
#: `Permission denied`, and that test was red on an untouched tree — and the next test that reads a
#: tool's sentence would fail the same way. `C.UTF-8` is English messages with UTF-8 text; where a
#: libc lacks it, the C library falls back to `C`, still English. `LANGUAGE` is deleted beside it,
#: because GNU gettext reads it AHEAD of `LC_ALL` for its message catalogues: a pinned `LC_ALL`
#: under the shell's `LANGUAGE=pt_BR` still speaks Portuguese.
#: `tests/test_the_suite_pins_its_own_locale.py` is the guard.
SUITE_LOCALE = "C.UTF-8"
#: The operator's own `LC_ALL`/`LANGUAGE` (None when unset), put back by `pytest_unconfigure`.
#: Locale names, not secrets, so the values themselves are kept.
_OPERATOR_LOCALE: dict[str, str | None] = {}


#: What the platform itself sets in a box, not the operator: the test guard's limits and marks.
#: Stripped, they would send a pytest the suite starts back to a guard that knows nothing of its run.
_BOX_SET_PREFIX = "BEEVERFORGE_TEST_"
_BOX_SET_NAMES = ("BEEVERFORGE_COMMAND_MARK", "BEEVERFORGE_JOB_MARK")


def _is_set_by_the_box(name: str) -> bool:
    return name.startswith(_BOX_SET_PREFIX) or name in _BOX_SET_NAMES


def _isolate_the_operator(suite_home: Path, workerinput: dict | None = None) -> None:
    """Capture the operator's home and ambient `BEEVERFORGE_*`/`TEMPORAL_*`, then take both away:
    point `HOME` at a directory of the suite's own and delete every one of those variables, except the names the platform sets in a
    box (`BEEVERFORGE_TEST_*`, `BEEVERFORGE_COMMAND_MARK`, `BEEVERFORGE_JOB_MARK`). Pin
    the locale too (`SUITE_LOCALE`), so a tool's sentence reads the same on every machine.

    Called from `pytest_configure`, BEFORE collection — the same window the registry hook below
    runs in, and for the same reason: a module or a module-scoped fixture that resolves a default
    at import would otherwise read the operator's home first. Captured before it is changed, so the
    guard can prove what a test no longer sees."""
    global _OPERATOR_HOME

    handed_down = (workerinput or {}).get(_HANDED_DOWN)
    if handed_down:
        # an xdist worker: the controller has already captured and stripped — take its capture
        _OPERATOR_HOME = Path(handed_down["home"])
        _OPERATOR_ENV.update(handed_down["env"])
    else:
        _OPERATOR_HOME = Path(os.environ.get("HOME") or Path.home()).resolve()
        _OPERATOR_ENV.update({name: _digest(value) for name, value in os.environ.items()
                              if name.startswith(OPERATOR_PREFIXES)
                              and not _is_set_by_the_box(name)})
    for name in [n for n in os.environ if n.startswith(OPERATOR_PREFIXES)
                 and not _is_set_by_the_box(n)]:
        os.environ.pop(name, None)
    suite_home.mkdir(parents=True, exist_ok=True)
    _carry_dockers_plugins(suite_home)
    os.environ["HOME"] = str(suite_home)
    # AND THE `gh` CLI'S OWN LOGIN, which is not only under `HOME`: `GH_CONFIG_DIR`, else
    # `XDG_CONFIG_HOME/gh`, else `~/.config/gh`. Re-homing hid it only while neither variable was
    # set in the operator's shell, and with it found, a test whose project names no repository
    # commented on the repository the suite runs from (`adapters/github_cli.py`, 31 times on
    # `beeverforge-oss#12`). Pointed at an empty directory of the suite's own, whatever was set.
    gh_config = suite_home / ".config" / "gh"
    gh_config.mkdir(parents=True, exist_ok=True)
    os.environ["GH_CONFIG_DIR"] = str(gh_config)
    _pin_the_locale()


def _pin_the_locale() -> None:
    """`SUITE_LOCALE` for everything the suite starts, whatever the shell had (`SUITE_LOCALE`
    says why). A constant, so an xdist worker pins it for itself and nothing is handed down."""
    for name in ("LC_ALL", "LANGUAGE"):
        _OPERATOR_LOCALE.setdefault(name, os.environ.get(name))
    os.environ["LC_ALL"] = SUITE_LOCALE
    os.environ.pop("LANGUAGE", None)


def _digest(value: str) -> str:
    import hashlib

    return hashlib.sha256(value.encode()).hexdigest()


def _carry_dockers_plugins(home: Path) -> None:
    """Link the operator's `~/.docker/cli-plugins` into `home`, when there is one.

    DOCKER'S OWN PER-USER CONFIGURATION IS NOT THE DEPLOYMENT THIS FIXTURE HIDES. Docker Desktop
    installs `docker compose` per user, at `~/.docker/cli-plugins/docker-compose`, and the preview
    runtime finds it through `HOME` (`compose.docker_config()` falls back to `~/.docker`). An empty
    home took the plugin away, and the real-daemon preview tests went red on a maintainer's Mac:
    `unknown shorthand flag: 'p' in -p` is `docker` failing to find `compose` (review of #454).

    THE PLUGINS AND NOTHING ELSE: `~/.docker/config.json` can hold the operator's registry logins,
    which no test may read."""
    if _OPERATOR_HOME is None:
        return
    plugins = _OPERATOR_HOME / ".docker" / "cli-plugins"
    link = home / ".docker" / "cli-plugins"
    if plugins.is_dir() and not link.exists() and not link.is_symlink():
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(plugins, target_is_directory=True)


def operators_real_home() -> Path:
    """The home the shell that launched the suite named — the one no test may read (#365)."""
    assert _OPERATOR_HOME is not None, "pytest_configure has not captured the operator's home yet"
    return _OPERATOR_HOME


def operators_ambient_environment() -> dict[str, str]:
    """The `BEEVERFORGE_*`/`TEMPORAL_*` the shell that launched the suite carried, name → sha256
    of the value (`_digest`) — the deployment's own configuration, which no test may read (#365).
    The same under `-n`: a worker reads the controller's capture."""
    return dict(_OPERATOR_ENV)


def ambient_digest(value: str) -> str:
    """The digest `operators_ambient_environment` holds for `value`, to compare against."""
    return _digest(value)


_a_test_leaves_no_metrics_store_in_the_checkout = the_guard_for(CHECKOUT_ROOT)


@pytest.fixture(autouse=True)
def _a_board_publication_scheduled_by_a_test_ends_with_it(monkeypatch):
    """A card action schedules its board and requirements publications on the process's one worker
    (#640, #1180): one that a test caused must have run before that test's patches are undone, not
    after them or in the next one. Depending on `monkeypatch` puts the drain before its undo."""
    yield
    from beeverforge.observability import board_publication

    board_publication.drain()


@pytest.fixture
def an_idle_engine_for_pickup(monkeypatch, request, tmp_path_factory):
    """FOR THE TESTS THAT RUN THE PICKUP PATH AND DO NOT CARE ABOUT THE ENGINE: ask for it with
    `pytestmark = pytest.mark.usefixtures("an_idle_engine_for_pickup")`.

    Every pickup reads the project's lane, which counts the jobs the engine lists, and leaves what
    waits for the board under the state directory. This gives such a test an engine that runs
    nothing and a state directory of its own. NOT AUTOUSE, on purpose: a test that expects
    `NoEngineClientHere`, or counts real workflows, must meet the real client. A test that says what
    runs patches `engine_client` itself afterwards and wins."""
    import hashlib

    from beeverforge.runtime.temporal import activities

    own = hashlib.sha1(request.node.nodeid.encode()).hexdigest()[:12]
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path_factory.getbasetemp() / "state" / own))

    class _Idle:
        async def list_workflows(self, query: str):
            return
            yield  # an async generator that lists nothing

    monkeypatch.setattr(activities, "engine_client", lambda: _Idle())


@pytest.fixture(autouse=True)
def _a_limit_is_counted_where_its_test_is(monkeypatch, request, tmp_path_factory) -> None:
    """A limit a test reaches is counted in a directory of that test, unless the test says where
    (`BEEVERFORGE_STATE_DIR`): on a machine that can write the deployment's own state directory,
    the counts of one test were read by the health answer of the next."""
    import hashlib

    from beeverforge.observability import limits

    own = hashlib.sha1(request.node.nodeid.encode()).hexdigest()[:12]
    where, named = tmp_path_factory.getbasetemp() / "limits" / own, limits._path
    monkeypatch.setattr(limits, "_path", lambda project: (
        named(project) if os.environ.get("BEEVERFORGE_STATE_DIR") else where / f"{project}.json"))


@pytest.fixture(autouse=True)
def _a_place_given_is_counted_where_its_test_is(monkeypatch, request, tmp_path_factory) -> None:
    """The place one test's card took in the lane is not the next test's, unless the test says where
    (`BEEVERFORGE_STATE_DIR`): it is written in the state directory and stands for minutes, so on a
    machine that can write the deployment's own, a card of another test held the lane."""
    import hashlib

    from beeverforge.runtime import lane_places

    own = hashlib.sha1(request.node.nodeid.encode()).hexdigest()[:12]
    where, named = tmp_path_factory.getbasetemp() / "places" / own, lane_places._path
    monkeypatch.setattr(lane_places, "_path", lambda: (
        named() if os.environ.get("BEEVERFORGE_STATE_DIR") else where / "lane-places.json"))


@pytest.fixture(autouse=True)
def _the_boards_process_state_starts_empty() -> None:
    """The board metadata cache and the GraphQL hold live for the process (#728): a test that
    filled one must not hand the next its columns, or its spent budget."""
    from beeverforge.adapters.forge import github as github_forge
    from beeverforge.adapters.tracker import github_project, parse
    from beeverforge.product import criterion_kinds
    from beeverforge.runtime import ready

    github_forge._REASONS.clear()       # why a check failed, by an address the tests share
    # …nor a card the door turned away: it is remembered by project and number, which the tests
    # share, and the next test's pickup put its own card of that number last
    ready._TURNED_AWAY.clear()
    ready._TRIED.clear()
    ready._UNCHECKED.clear()
    ready._SPENT.clear()
    criterion_kinds.HELD.clear()        # …nor one held for its plan, said as released on the next
    criterion_kinds.WHY_NOT.clear()
    parse._UNREAD.clear()               # …nor a fence the log has already named
    github_project._META_CACHE.clear()
    github_project._HOLD.clear()
    github_project._SHARED_BOARD.drop()
    github_project._KEPT_BOARDS.drop()
    github_project._SHARED_RATE.drop()
    github_project.github_spend.SPEND.clear()


@pytest.fixture(autouse=True)
def _a_home_of_its_own(monkeypatch, tmp_path_factory, request) -> None:
    """`HOME` is a directory of THIS test's own, so `Path.home()` — and every `~/.beeverforge/…`
    a default resolves to (`namespace.operator_path`, `board_db.db_path`, `gate_seal`) — lands
    there and never at the operator's real deployment (#365).

    Named after the node id and created empty, like the journals and registries above: a test
    starts from nothing, and a test that wants its own home still sets `HOME` and wins, because
    this runs first as an autouse fixture does. The session-wide strip in `pytest_configure` has
    already re-homed `HOME` for the import window; this narrows it to one directory per test so a
    file one test writes under its home is never the next test's."""
    import hashlib

    own = hashlib.sha1(request.node.nodeid.encode()).hexdigest()[:12]
    home = tmp_path_factory.getbasetemp() / "homes" / own
    home.mkdir(parents=True, exist_ok=True)
    _carry_dockers_plugins(home)
    monkeypatch.setenv("HOME", str(home))


@pytest.fixture
def a_temp_directory_of_its_own(monkeypatch, tmp_path_factory) -> Path:
    """The temp directory is THIS test's own, for this process and for the ones it starts.

    FOR A TEST THAT HAS A RED GATE COMPARED WITH THE BASE. The base is checked out into a folder
    named after the project, the job, the branch and the base's name (`base_red._checkout_dir`): one
    per job, and the jobs of a test file are all `beeverforge/9` on `main`. Two of them on two
    xdist workers shared the folder, `git worktree add` refused it, and one to three tests failed
    in every parallel run."""
    import tempfile

    own = tmp_path_factory.mktemp("tmp")
    monkeypatch.setenv("TMPDIR", str(own))
    monkeypatch.setattr(tempfile, "tempdir", str(own))
    return own


@pytest.fixture(autouse=True)
def _the_suite_never_borrows_this_machines_az_login(monkeypatch) -> None:
    """A LIVE CREDENTIAL THAT `_strip()` CANNOT REACH, because it lives behind a subprocess.

    `adapters/azure_devops.token_for` falls back to minting a JWT from the machine's `az` login
    when the variable a project names is empty — and in this suite that variable is ALWAYS empty,
    because `_strip()` deletes it. So on a developer's laptop, signed into a real tenant, every
    test that builds an Azure adapter without an explicit token would quietly acquire a working
    credential and could reach dev.azure.com; the same test on a CI runner with no Azure CLI gets
    None. That is a suite whose meaning depends on who runs it, which is the exact failure the
    credential strip at the top of this file was written for.

    Neutralised at `_az_mint` rather than at `az_token` on purpose: the caching, the refresh margin
    and the refusal to evict a live token on a failed refresh are real behaviour with guards of
    their own, so they must stay reachable. A test that wants the minter supplies its own
    `_az_mint`, which lands after this fixture and wins.

    The cache is reset with it — it is a module global, so a token one test mints would otherwise
    still be held by the next one, and under `pytest-randomly` that is a different next one each
    run."""
    from beeverforge.adapters import azure_devops as _ado

    monkeypatch.setattr(_ado, "_az_mint", lambda: None)
    _ado._AZ_LOGIN.forget()
    # THE MACHINE'S OWN IDENTITY, for the same reason (#373): a developer on a cloud VM holds a
    # live one, and a laptop would wait out a timeout on an endpoint that is not there.
    monkeypatch.setattr(_ado, "_workload_mint", lambda client_id="": None)
    monkeypatch.setattr(_ado, "_WORKLOAD", {})
    # …AND FOR FOUNDRY (#1236): the same identity and the same login, asked for another audience.
    # The held token and the source it came from are module globals, reset with the seams.
    from beeverforge.adapters.credential import foundry as _foundry

    monkeypatch.setattr(_foundry, "_identity_mint", lambda client_id="": None)
    monkeypatch.setattr(_foundry, "_login_mint", lambda: None)
    monkeypatch.setattr(_foundry, "_SOURCE", "")
    monkeypatch.setattr(_foundry, "_FAILED_AT", 0.0)
    _foundry._HELD.forget()


@pytest.fixture(autouse=True, scope="session")
def _git_asks_this_suite_who_it_is() -> object:
    """The suite commits as ITSELF, never as whoever happens to own the machine.

    Dozens of tests build a real repository and commit into it. Thirty-one of them pass
    `-c user.name=… -c user.email=…`; six do not, and those six borrowed the developer's global
    git config. On a machine that has no identity — a fresh CI runner, a container, a new
    contributor's laptop before their first commit — git refuses with *"Please tell me who you
    are"* and exits 128. It passed here for the same reason everything else did: this machine has
    an identity, so the dependency was invisible.

    A CONFIG FILE, NOT `GIT_AUTHOR_*`. The environment variables would win over a test's own
    `-c user.email=…`, and `test_product_authoring.py` reads `%an <%ae>` back to prove the bot
    signed a commit — that assertion must keep measuring what the product does, not what this
    fixture does. `GIT_CONFIG_GLOBAL` sits below command-line config, which is exactly the rank a
    default should have.

    It also cuts the OTHER ambient dependencies in the same stroke: a developer with
    `commit.gpgsign = true` cannot run this suite at all, and `init.defaultBranch` differs between
    machines — both are the machine leaking into the measurement.

    AND NO GIT MAINTENANCE RUNS BEHIND A TEST'S BACK (#592). A commit, and a push into a bare
    repository, end with `git maintenance run --auto`, DETACHED: it repacks the repository in the
    background after the command has returned. Newer git (the CI runner's 2.55) repacks on far less
    than the old `gc --auto` thresholds, so the fixture repositories this suite builds get repacked
    while the next line clones them — and a clone of a local path copies the objects directory file
    by file. It met a pack being written (`hardlink different from source at
    …/objects/pack/tmp_idx_…`) or a loose object just packed away (`failed to copy file to
    …/objects/5b/908c…: No such file or directory`), about one CI run in ten, a different test
    each time. Which git the machine runs is the machine leaking into the measurement too."""
    config = Path(tempfile.mkdtemp(prefix="beeverforge-suite-git")) / "gitconfig"
    config.write_text(
        "[user]\n\tname = BeeverForge Suite\n\temail = suite@beeverforge.invalid\n"
        "[commit]\n\tgpgsign = false\n"
        "[tag]\n\tgpgsign = false\n"
        "[gpg]\n\tformat = openpgp\n"
        "[maintenance]\n\tauto = false\n"
        "[gc]\n\tauto = 0\n"
        "[receive]\n\tautogc = false\n"
        + the_runners_trust_in_the_checkout(CHECKOUT_ROOT)
    )
    patch = pytest.MonkeyPatch()
    patch.setenv("GIT_CONFIG_GLOBAL", str(config))
    patch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    forget_the_runners_git_config(patch)
    yield
    patch.undo()
    shutil.rmtree(config.parent, ignore_errors=True)


def forget_the_runners_git_config(patch) -> None:
    """Remove the git configuration the RUNNER's environment carries (#748): `GIT_CONFIG_COUNT`,
    every `GIT_CONFIG_KEY_<n>` and `GIT_CONFIG_VALUE_<n>`, and `GIT_CONFIG_PARAMETERS` — never only
    the count set to `0` with the keys and values left behind.

    WHY IN THE SUITE AND NOT THE CODE. The platform's own (unswitched) git inherits the deployment's
    environment-set configuration on purpose (`repo_cache._credential_env` keeps the entries a
    deployment set through `GIT_CONFIG_COUNT`). A runner that marks its directories safe that way
    — a container setting `safe.directory` through `GIT_CONFIG_KEY_<n>` — must not be read as the
    platform adding it: `test_no_changed_call_passes_safe_directory` failed 4 of 16 there."""
    for name in list(os.environ):
        if name in ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS") or name.startswith(
                ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")):
            patch.delenv(name, raising=False)


#: A CACHE ROOT PER WORKER (#185). `RepoCache()` built with no root asks `default_root()`, whose
#: fallback is ONE fixed `/tmp` directory — so a `-n auto` run has several workers cloning
#: different repositories into the same tree and swapping it under one another. The loser's
#: pre-flight degrades with "clone: could not reach the repo — proceeding UNSIZED", which is
#: indistinguishable from the live #37 bug the offline harness exists to catch. It cost most of a
#: day of intermittency wearing two different masks — `test_local_flow` and `test_preflight`,
#: never the same one twice, roughly one run in three.
#:
#: SET ONLY WHEN NOBODY ELSE DID, so a test that wants its own root still says so and wins.
@pytest.fixture(autouse=True)
def _repo_cache_is_not_shared_between_workers(monkeypatch, tmp_path_factory, request) -> None:
    if os.environ.get("BEEVERFORGE_REPO_CACHE"):
        return
    worker = getattr(getattr(request.config, "workerinput", None), "get", lambda *_: None)(
        "workerid") or os.environ.get("PYTEST_XDIST_WORKER") or "main"
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE",
                       str(tmp_path_factory.getbasetemp() / f"repo-cache-{worker}"))


@pytest.fixture(autouse=True)
def _the_suite_never_reads_the_operators_registry(monkeypatch, tmp_path_factory) -> None:
    """Every test's registry is a file of its own that does not exist until the test writes it.

    THE PRODUCT'S MEMORY READS THE REGISTRY (#266 slice 3). A registry project does not know its
    siblings, so every read of a conversation asks the registry which other registry projects
    belong to the same product (`memory/transcript.py::partition`). With no registry named, that is
    `~/.beeverforge/registry.yaml` — the OPERATOR's, on whatever machine runs the suite — and on
    the machine this was written on it logged an ERROR on every conversational turn of every test,
    because that registry spans two organisations. A suite whose memory reads depend on who runs it
    is the leak this file exists to close, so the name is set for every test: a test or fixture that
    names its own registry still wins, because it sets the variable after this runs."""
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(
        tmp_path_factory.getbasetemp() / "registries" / f"{uuid.uuid4().hex}.yaml"))


def _the_door_a_project_that_says_nothing_meets() -> str:
    from beeverforge.runtime import ready

    return ready.DEFAULT_DOOR


#: How the door stands for a project that says nothing, AS THE CODE SHIPS IT — read when the suite
#: is collected, before any test's fixture sets the suite's own (`the_door_as_it_ships`).
_SHIPPED_DOOR = _the_door_a_project_that_says_nothing_meets()


@pytest.fixture
def the_door_as_it_ships(monkeypatch,
                         _a_card_is_verified_before_the_lane_unless_the_test_meets_the_door) -> str:
    """The door's default as the code ships it, put back for this test (the suite runs its
    projects against a gate). Returns it."""
    from beeverforge.runtime import ready

    monkeypatch.setattr(ready, "DEFAULT_DOOR", _SHIPPED_DOOR)
    return _SHIPPED_DOOR


@pytest.fixture(autouse=True)
def _a_card_is_verified_before_the_lane_unless_the_test_meets_the_door(monkeypatch,
                                                                        request) -> None:
    """EVERY START DOOR ASKS THE DOOR BEFORE THE LANE (ready-before-the-lane, `runtime/ready.py`):
    the pickup, the scan, a start by name, the ask to queue and the attended run. It brings up the
    card's checkout, reads the product's documents and may ask a model — none of which a test of
    the lane, the box, the merge or the refinement routing is about. Such a test starts its cards
    as verified, and its job's pre-flight reads them as verified, with no plan.

    A TEST OF THE DOOR ITSELF CARRIES `@pytest.mark.the_door` and meets the real one: the files
    that prove it (`test_a_card_is_*`, `test_readiness_*`, `test_an_escape_*`) carry it whole."""
    from beeverforge.runtime import ready

    # WHAT A DOOR REMEMBERS IN THIS PROCESS STARTS EMPTY: two tests' repositories made in the same
    # second have the same head, and a verdict one left would answer the next one's door
    for memory in (ready._LATEST, ready._TRIED, ready._UNCHECKED, ready._SPENT, ready._TOLD,
                   ready._SAID):
        memory.clear()
    # THE SUITE'S PROJECTS MEET THE DOOR AS A GATE unless one says otherwise: what the door and
    # the pre-flight HOLD is what most of these tests are about, and their projects were written
    # before a project could say how its door stands. The default AS IT SHIPS is SHADOW — a
    # project that says nothing is held for nothing new — and
    # `tests/test_a_new_gate_starts_as_a_witness.py` holds that on the shipped value
    # (`the_door_as_it_ships`), and what shadow does on a project that says so.
    monkeypatch.setattr(ready, "DEFAULT_DOOR", ready.GATE)
    if request.node.get_closest_marker("the_door"):
        return
    from beeverforge.runtime import authorised
    from beeverforge.runtime.temporal.io import PreflightVerdict

    # …and the card read once more after its check reads open: most of these starts name no card
    monkeypatch.setattr(authorised, "_closed", lambda project, card, tracker=None: False)

    monkeypatch.setattr(ready, "before_the_lane",
                        lambda project, ref, *, by="the workflow": ready.Ready(
                            ok=True, card=str(ref), kind="verified-by-the-suite"))
    monkeypatch.setattr(ready, "in_the_job", lambda project, issue: PreflightVerdict(
        verdict="fit", reasons="verified-by-the-suite"))


@pytest.fixture(autouse=True)
def _a_test_waits_for_no_turn_the_tests_before_it_took(monkeypatch) -> None:
    """The line comments stand in for their answer lives for the process
    (`techlead.comments._ROOM`), and its pace runs on the real clock: four turns, then one every
    fifteen seconds. A test that answers a comment would be told it is not its turn yet because of
    the comments the tests before it answered, and one that only acknowledges a comment would leave
    it standing in the next test's line, counted as an answer ahead. So every test has a line of
    its own with no pace; the pace is proven on a line whose clock the test moves
    (`test_comment_answers_take_turns_between_projects.py`, `comments.the_line`)."""
    from beeverforge.techlead import comment_room, comments

    monkeypatch.setattr(comments, "_ROOM", comment_room.Room(comments.AT_ONCE))


@pytest.fixture(autouse=True)
def _the_streams_box_memo_starts_empty() -> None:
    """The panel stream's box-health memo (`api.app._box_memo`, #86) is module state: a stream test
    that ticks leaves a project's verdict behind for a minute of the next test's fake clock, and
    under random order that test is served a box it never read. Emptied before and after each."""
    import sys

    app = sys.modules.get("beeverforge.api.app")
    if app is not None:
        app._box_memo.clear()
        app._SHOWN.clear()
    yield
    # A CARD ACTION'S BOARD PUBLICATION (#640) imports `beeverforge.api.app` on its own worker
    # thread (`board_publication.publish_project`). This teardown runs before the one that drains
    # that worker, so in a process that had not imported the panel yet it read the module half
    # initialised — `AttributeError: … has no attribute '_box_memo'`, an ERROR at teardown of
    # whichever test moved a card first (measured on 2026-12-07, two files, `-n 4`). Drained first.
    from beeverforge.observability import board_publication

    board_publication.drain()
    app = sys.modules.get("beeverforge.api.app")
    if app is not None:
        app._box_memo.clear()
        app._SHOWN.clear()


@pytest.fixture(autouse=True)
def _no_tree_pollution_by_url_paths() -> None:
    """Fail the test that treats a clone URL as a filesystem path in the repository root.

    Found as debris, not as a failure: `https:/github.com/acme/demo.git/knowledge/*.yaml` and
    `https:/…/.sdlc-logs/…` sitting untracked in the repo root (2026-08-02, -06, -13) — some
    caller handed `Path("https://…")` to a writer, the write SUCCEEDED into a directory literally
    named `https:`, and every suite run stayed green. The polluter fires rarely (ordering-
    dependent; four full-suite spy runs could not reproduce the 08-13 write), which is exactly
    why absence-of-debris cannot be the check: this trips inside the polluting test itself, the
    one time it runs.
    """
    yield
    for stray in ("https:", "http:"):
        if os.path.exists(stray):
            found = [str(p) for p in Path(stray).rglob("*") if p.is_file()][:5]
            shutil.rmtree(stray, ignore_errors=True)  # keep ONE test red, not every test after
            pytest.fail(
                f"this test wrote through a clone URL treated as a path: ./{stray} now exists "
                f"(e.g. {found}) — find the Path(url) and route it through resolve_repo_path"
            )


@pytest.fixture(autouse=True)
def _a_case_does_not_outlive_its_test(monkeypatch, tmp_path_factory, request) -> None:
    """The intake store is a module global keyed by PROJECT NAME (`product/case.py::_CASES`), and
    twenty-five test files name their project `books` and hold their conversation in `C1`. A case
    one test opens is therefore the next test's "latest open case in this conversation" — and
    `proposed()` picks its target by conversation, not by person.

    MEASURED ON CI, TWICE IN ONE AFTERNOON (2026-09-06), on commits that did not touch the store:
    `test_after_a_rejection_the_prompt_no_longer_claims_a_pending_proposal` failed with
    `answer() got an unexpected keyword argument 'intake'`. A leftover open case of the same
    person made `block_for` non-empty; the intake block is passed only when there is one, so a
    fake that predates the intake broke on a case it never opened. Green on every laptop and on
    the same file run alone, because WHICH leftovers exist depends on the set and order of the
    tests that ran before. Reproduced by seeding two open cases on `books`/`C1` — one by that
    person, a later one by another — ahead of that one test.

    Cleared BEFORE each test, not after: what a test leaves behind is its own business, and
    clearing before is what makes the next one start from nothing whatever came earlier.

    AND THE DISK HALF (the review of #66). Clearing `_LOADED` makes the bucket RELOAD its
    `cases.json` on the next touch, so on a machine where the default journal directory is
    writable — root, or `/work` — a case written by an EARLIER RUN came back through the clear:
    opened hours before, still open, `block_for` non-empty, the very shape of the CI red. So the
    journals of every test go to a directory of that test's own, named but not created (the code
    creates it on its first write); a test about the default location unsets the variable and
    wins, a test that wants a directory of its own sets one and wins. It also stops the suite
    writing `/work/.beeverforge-logs` on the machines where it could (issue #57's shape).

    ONE FUNCTION: `case._reset_for_tests` is what the two files that reset by hand already call.
    A copy of its three lines here would drift the day a fourth global is added there."""
    import hashlib

    from beeverforge.product import case as _case

    _case._reset_for_tests()
    own = hashlib.sha1(request.node.nodeid.encode()).hexdigest()[:12]
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR",
                       str(tmp_path_factory.getbasetemp() / "beeverforge-logs" / own))


@pytest.fixture(autouse=True)
def _a_staged_proposal_does_not_outlive_its_test() -> None:
    """The SAME SHAPE as the fixture above, one module across: `product/staging.py::_PENDING` is a
    process-wide dict keyed by CONVERSATION, and those same twenty-five files hold theirs in `C1`.

    A proposal one test stages is therefore the next test's "proposal awaiting approval", and
    `find_waiting` even scans by channel so it is found from outside the thread too. What that
    costs is a model call nobody asked for, attributed to the wrong sentence: the reply is judged
    as a confirmation of the leftover before it is read as anything else.

    MEASURED ON CI (2026-09-21, PR #261 run 502, on a change that touches none of this):
    `test_the_chat_s_own_gesture_IS_an_explicit_request` failed `2 == 1` — a person typed `quebra
    o requisito 12 em tarefas`, it was judged against a stale proposal first (the breakdown
    fixture's JSON arriving where a one-word verdict was expected, logged as unparseable), and the
    breakdown was the SECOND call. Green on every laptop, green on that file alone under twelve
    seeds, and reproduced in one second by staging a single entry under `C1` ahead of it.

    Eight fixtures already rebind `_PENDING` to isolate themselves, which is the tell: isolation
    that every file has to remember is isolation most files will not have. Cleared BEFORE each
    test, for the reason the fixture above gives: what a test leaves behind is its own business,
    and clearing before is what makes the next one start from nothing."""
    from beeverforge.product import staging as _staging

    _staging._reset_for_tests()


@pytest.fixture(autouse=True)
def _a_floor_read_does_not_outlive_its_test() -> None:
    """Clear both memos in `beeverforge/floor/reading.py` — the intake window (GitHub issue #146)
    and the budget one that has been there all along.

    THE SAME SHAPE AS THE POOL BELOW, and the same reason. Both are module globals, and the floor
    is driven by a great many test files with a fake client apiece: an `intake` answer one test's
    double produced would otherwise be the NEXT test's floor for ten seconds of wall clock, and a
    budget one for a minute. Which tests that hits depends on the set and order of what ran before
    — under `pytest-randomly` a different set every run, and under `-n auto` a different worker.
    That is a state leak, not flake.

    `_budget_memo` was already exposed to this and had no reset: two files monkeypatch it to
    `None` by hand (`test_public_core_names_no_forge.py`, `test_the_floor_is_a_platform_
    capability.py`), which is the tell that the need was real and met one call site at a time.
    Clearing it here is a fix, not a widening — the hand-written resets stay correct and redundant.

    Cleared BEFORE each test, for the reason the rest of this file gives: what a test leaves behind
    is its own business; clearing before is what makes the next one start from nothing whatever
    came earlier.
    """
    from beeverforge.floor import reading as _reading

    _reading._intake_memo = None
    _reading._budget_memo = None
    # …and the read IN FLIGHT (#166), the same module global one step earlier. A read left
    # registered by a test whose loop is gone would never be JOINED — a reader joins only on its
    # own loop — but this file's rule is that a test starts from nothing, not from something inert.
    # ASKED WITH `getattr`, because this file also runs against a tree that has neither seam:
    # a red-first check points the suite at an older `beeverforge/`, and a reset that explodes
    # there would report a fixture error where a guard's own claim should be speaking.
    for slot in ("_intake_read", "_budget_read"):
        shared = getattr(_reading, slot, None)
        if shared is not None:
            shared.forget()


@pytest.fixture(autouse=True)
def _a_job_list_does_not_outlive_its_test() -> None:
    """Clear `beeverforge/runtime/temporal/view.py`'s job-list memo and the scan in flight (#754).

    THE FLOOR READ'S SHAPE ABOVE, AND ITS REASON: a list one test's fake engine answered is handed
    to the next reader asking the same question for `LIST_TTL_S`, and the memo holds the loop and
    the client by identity, so only a test reusing that very client and loop could be served it;
    but this file's rule is that a test starts from nothing, not from something inert. Cleared
    BEFORE each test, for the reason the fixtures above give.

    ASKED WITH `getattr` and IMPORTED INSIDE THE FIXTURE, for the two reasons the fixtures on
    either side give: a red-first run points the suite at a tree with no `forget_jobs`, and `view`
    imports `temporalio`, an extra a collection-time import would turn into a suite that collects
    nothing."""
    from beeverforge.runtime.temporal import view as _view

    forget_jobs = getattr(_view, "forget_jobs", None)
    if forget_jobs is not None:
        forget_jobs()


@pytest.fixture(autouse=True)
def _a_note_told_does_not_outlive_its_test() -> None:
    """Clear what `beeverforge/runtime/told_note.py` told of each note: it is kept by its text, and
    the secrets it was cleaned of are the environment of the test that asked first. A tree without
    the module (a red-first run) has nothing to clear."""
    try:
        from beeverforge.runtime import told_note as _told_note
    except ImportError:
        return
    _told_note._told.clear()


@pytest.fixture(autouse=True)
def _a_readiness_answer_does_not_outlive_its_test() -> None:
    """Clear `beeverforge/observability/health.py`'s kept answers, the questions in flight and
    the verdicts its log already said (#681) — the floor's memos' shape, one module over, and the
    same leak: a route sweep that asks `/readyz` against one test's engine double would otherwise
    answer the next test's readiness for `WINDOW_S` of wall clock. A tree without the module (a red-first run
    against an older `beeverforge/`) has nothing to clear, and says nothing here."""
    try:
        from beeverforge.observability import health as _health
    except ImportError:
        return
    _health.forget()


@pytest.fixture(autouse=True)
def _a_product_read_for_the_logs_does_not_outlive_its_test() -> None:
    """Clear `beeverforge/observability/logs.py`'s copy of the products and its read in flight
    (second review of #818) — the same leak one module over: a case that read one registry's
    products would otherwise tag the next case's lines with them for a window, and a read begun
    in one case must not land in the next. A tree without the seam has nothing to clear."""
    from beeverforge.observability import logs as _logs

    forget = getattr(_logs, "forget", None)
    if forget is not None:
        forget()


@pytest.fixture(autouse=True)
def _an_engine_client_does_not_outlive_its_test() -> None:
    """Clear `beeverforge/runtime/temporal/view.py::_CLIENTS` — the pool the panel's read side now
    holds one client per engine target in (GitHub issue #134).

    THE POOL IS A MODULE GLOBAL, so it is exactly the shape the fixture above was written for. Some
    forty test files patch `view.connect` or `connection.connect` with a fake; the ones that patch
    `connection.connect` go through the real pool, which then keeps that fake client keyed by
    whatever `TEMPORAL_ADDRESS` that test set. A later test reading the same target would be served
    the earlier test's object — and it would pass or fail depending on which tests ran before it,
    under `pytest-randomly` a different set each run. That is a state leak, not flake, and this
    file already carries the lesson (see the intake store above).

    Cleared BEFORE each test, for the same reason: what a test leaves behind is its own business;
    clearing before is what makes the next one start from nothing whatever came earlier.

    IMPORTED INSIDE THE FIXTURE, never at module level. `view` imports `temporalio`, which is an
    extra (`pip install -e '.[runtime]'`); a conftest that imports it at collection time would turn
    a missing optional dependency into a suite that collects nothing — and this repository has
    already had CI execute zero tests for fifteen days that way (CONTRIBUTING, 2026-08-06).
    """
    from beeverforge.product import release as _release
    from beeverforge.runtime.temporal import connection as _connection
    from beeverforge.runtime.temporal import view as _view

    _view.reset_clients()
    # AND THE ONE CLIENT `connection.connect()` HOLDS FOR THE PROCESS (#681) — the same shape one
    # door down: a test whose library-level `Client.connect` hands back a double would otherwise
    # hand that double to every later test that connects to the same target.
    _connection.forget()
    # AND THE ONE CLIENT THE RELEASE PATH KEEPS (#201) — the same shape, so the same leak: a test
    # that approves through a patched `connection.connect` leaves its fake engine in a module
    # global, and the next test to approve would deliver its signal to it.
    _release.forget_the_client()


@pytest.fixture(autouse=True)
def _no_live_credentials_per_test() -> None:
    """Strip again before each test, because the session fixture only runs once and the code
    under test puts them back.

    Two ways that happens, both legitimate for the function and poisonous for the session:

        `materialize_app_key` WRITES `BEEVERFORGE_GH_APP_KEY` into `os.environ` — that is its job, and
        `test_fargate_entrypoint` asserts it. The value then outlives the test.

        `load_dotenv()` still lives inside `worker.main`, `starter`, `schedule` and the Slack bot.
        Those are entry points and are right to load it; a test that calls one re-imports the whole
        of `.env` into the session.

    Session-scope alone therefore protects only the tests that run first, which under
    `pytest-randomly` is a different set every time — the exact shape of the bug this file exists
    to end.
    """
    _strip()


@pytest.fixture(autouse=True)
def _the_environment_is_restored_after_every_test():
    """Every test leaves `os.environ` exactly as it found it — whatever the CODE UNDER TEST wrote
    (#426).

    `monkeypatch` restores what the TEST changed through it, and nothing else. A test of
    `cli._load_environment()` exists to watch that function write into `os.environ`; its
    `monkeypatch.delenv("BEEVERFORGE_PANEL_URL", raising=False)` recorded nothing to restore
    because the variable was absent, so the value the function wrote survived the test. In CI,
    which runs the suite in one process, the next test to ask where the panel is (#408's preview
    link, read at call time by design) got `http://localhost:8787` and went red — deterministically,
    by order alone, and invisibly to a `-n` run that put the two in different workers.
    `_no_live_credentials_per_test` above strips the credentials it knows by name; this closes the
    class for every name: a snapshot before, and after the test every key it added is removed and
    every key it changed or removed is put back."""
    before = dict(os.environ)
    yield
    for name in [n for n in os.environ if n not in before]:
        del os.environ[name]
    for name, value in before.items():
        if os.environ.get(name) != value:
            os.environ[name] = value


#: THE REGISTRY A SHELL NAMES IS THE PERSON'S, NEVER THE SUITE'S (#260). `ProjectRegistry()` with
#: no path reads `BEEVERFORGE_REGISTRY` and, when that is unset, the operator's own
#: `~/.beeverforge/registry.yaml` — and the tests that register a project through it wrote into
#: whichever of the two the machine had. MEASURED 2026-09-24: with the variable pointing at a file,
#: the files that touch the registry or the CLI ran green (2789 passed) and left a project `p` in
#: that file, written by `test_the_synchronous_release_asks_the_same_question`. Green, and writing
#: into the registry of whoever ran it: the credential floor's shape exactly, one variable over.
#:
#: CI RUNS THE SUITE AS PARALLEL JOBS, and a test that no job selected would leave the gate green
#: over nothing. So the jobs take their part by an option rather than a list: `--shard I/N` keeps
#: the test FILES of one slice, fixed by test file, so a test added tomorrow lands in exactly one
#: slice with no file to edit. And every job writes the tests it STARTED (`--record-ids`), which CI
#: compares with the whole collection (`scripts/every_test_ran_once.py`): missing, doubled or
#: unknown fails the run.
#:
#: BY FILE, SKIPPED BEFORE IMPORT, BALANCED BY MEASURED TIME (#356). The rule used to keep a test by
#: the CRC32 of its node id, after collection: every worker of every CI job imported and collected
#: all ~880 files (9–10 s each) to throw three quarters away, and the hash left two shards a third
#: heavier than the others. Now a shard never collects a file another shard owns: `_Shard` answers
#: `pytest_ignore_collect`, which pytest asks before it imports the file. Ownership comes from
#: `shard_durations.json` beside this file (`_shard_owners`), and a file the table does not list
#: goes by the CRC32 of its path, so the table only ever costs balance, never a test.
#:
#: OUTSIDE THE TREE, or refused. Written into `test-ids/` at the repository's root, the ids file was
#: read mid-run by `test_no_live_infrastructure_coordinate_is_published`, which scans the tree's
#: `.txt` files: a test id naming a maintainer failed it in one CI slice and not the next, as the
#: random order put the scan before or after that line was written.
#:
#: Stdlib and pytest only, like the rest of this file: the live-engine probe copies it.
def pytest_addoption(parser) -> None:
    group = parser.getgroup("beeverforge", "the suite's own options")
    group.addoption("--shard", default="", metavar="I/N",
                    help="run only the I-th of N slices of the selected tests, fixed by test file")
    group.addoption("--record-ids", default="", metavar="PATH",
                    help="append to PATH the node id of every test this run starts (with "
                         "--collect-only: every test it collects), one per line")
    group.addoption("--test-limit", type=float, default=TEST_LIMIT_SECONDS, metavar="SECONDS",
                    help="fail by name a test whose set-up, call or tear-down runs longer than "
                         "this, and go on with the rest (default: %(default)s; 0: no limit)")


#: Beside this file, so a copied conftest reads the table beside the copy (or none at all).
SHARD_TABLE = Path(__file__).with_name("shard_durations.json")
SHARD_REFRESH = "python -m tests.shard_durations <junit.xml>"


def _shard_table(path: Path) -> dict[str, float]:
    """The measured seconds of each test file, keyed by its path relative to the rootdir. No table
    is an empty one: every file then goes by its path's CRC32, which is balanced only by luck."""
    import json

    if not path.exists():
        return {}
    try:
        table = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        table = None
    if not (isinstance(table, dict) and all(
            isinstance(seconds, (int, float)) and not isinstance(seconds, bool)
            for seconds in table.values())):
        raise pytest.UsageError(
            f"{path} is not a table of test file to seconds, so --shard cannot split the suite; "
            f"rebuild it with `{SHARD_REFRESH}`.")
    return table


def _shard_owners(table: dict[str, float], count: int) -> dict[str, int]:
    """Which of `count` shards (1-based) owns each file the table lists: longest first, ties by
    path, each to the least-loaded shard, ties by lowest index. A pure function of the table and
    the count, so every xdist worker of every CI job computes the same answer, whatever order the
    table, the filesystem or the process hands it over in."""
    loads = [0.0] * count
    owners = {}
    for key, seconds in sorted(table.items(), key=lambda entry: (-entry[1], entry[0])):
        least = min(range(count), key=lambda shard: (loads[shard], shard))
        owners[key] = least + 1
        loads[least] += seconds
    return owners


def _shard_of(key: str, owners: dict[str, int], count: int) -> int:
    """CRC32, NOT `hash()`, for a file the table does not list: a string's hash is salted per
    process, and every xdist worker and every CI job has to put a file in the same shard."""
    import zlib

    if key in owners:
        return owners[key]
    return zlib.crc32(key.encode()) % count + 1


def _is_a_test_module(path: Path, patterns: list[str]) -> bool:
    """Only a file pytest would collect as a test module: a directory, a conftest or a helper is
    never skipped, since a skipped conftest takes its fixtures with it."""
    import fnmatch

    return path.suffix == ".py" and path.is_file() and any(
        fnmatch.fnmatch(path.as_posix() if "/" in pattern else path.name, pattern)
        for pattern in patterns)


class _Shard:
    """Registered on every process of a `--shard` run (each xdist worker collects for itself), as
    a plugin and not a conftest hook, so it answers for every test root: `tests/` and
    `addons/*/tests` alike. A file another shard owns is ignored before pytest imports it; every
    other path gets None, never False, because pytest takes the first answer and False would
    override `--ignore`."""

    def __init__(self, index: int, count: int, table: dict[str, float]) -> None:
        self.index, self.count = index, count
        self.owners = _shard_owners(table, count)

    def key(self, path: Path, root: Path) -> str:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            return path.as_posix()

    def pytest_ignore_collect(self, collection_path, config):
        if (_is_a_test_module(collection_path, config.getini("python_files"))
                and _shard_of(self.key(collection_path, config.rootpath), self.owners,
                              self.count) != self.index):
            return True
        return None


def _the_shard(config) -> None:
    spec = config.getoption("--shard", default="")
    if not spec:
        return
    index, _, count = spec.partition("/")
    if not (index.isdigit() and count.isdigit() and 1 <= int(index) <= int(count)):
        raise pytest.UsageError(
            f"--shard {spec} names no slice: expected I/N with 1 <= I <= N, as in --shard=2/4.")
    config.pluginmanager.register(_Shard(int(index), int(count), _shard_table(SHARD_TABLE)),
                                  "beeverforge-suite-shard")


def _without_the_group(nodeid: str) -> str:
    """The node id the collection names. Under `--dist loadgroup` pytest-xdist suffixes a grouped
    test's id with `@<group>` — CI's sixth run reported the four real-daemon tests MISSING and
    their suffixed ids UNKNOWN. Only that suffix matches: a function name cannot hold `@`, and a
    parametrized id ends in `]`."""
    return re.sub(r"@[\w.-]+$", "", nodeid)


class _RecordIds:
    """Registered on the run that REPORTS — the controller under xdist, never a worker, or every
    test would be written twice. One line per SETUP report: every test has exactly one, whether
    it then passes, fails or skips, so a skipped test counts as run and a test a crashed worker
    never started does not."""

    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def pytest_collection_finish(self, session) -> None:
        if session.config.option.collectonly:
            self._write(item.nodeid for item in session.items)

    def pytest_runtest_logreport(self, report) -> None:
        if report.when == "setup":
            self._write([_without_the_group(report.nodeid)])

    def _write(self, ids) -> None:
        with self.path.open("a", encoding="utf-8") as out:
            out.writelines(f"{nodeid}\n" for nodeid in ids)


#: SET, NOT STRIPPED. Deleting the variable would send `ProjectRegistry()` to the operator's home
#: file, which is the other half of the same damage. So the suite names a registry of its own: an
#: empty temporary file per test, which every test that sets its own still overrides.
REGISTRY_VARIABLE = "BEEVERFORGE_REGISTRY"
_SESSION_REGISTRY: dict[str, Path] = {}


def pytest_configure(config) -> None:
    """BEFORE COLLECTION, which a session fixture is not: fixtures run after every test module is
    imported, and a module or a module-scoped fixture that builds a `ProjectRegistry()` would
    resolve the shell's path first. One temporary registry for that window; each xdist worker runs
    this hook too and gets its own."""
    home = Path(tempfile.mkdtemp(prefix="beeverforge-suite-registry"))
    _SESSION_REGISTRY["home"] = home
    # FIRST, so the operator's ambient BEEVERFORGE_* (a shell's BEEVERFORGE_REGISTRY among them) is
    # gone before the suite names its own on the next line, and HOME points nowhere near the real
    # deployment for the whole import window (#365).
    _isolate_the_operator(home / "operator-home", getattr(config, "workerinput", None))
    if config.pluginmanager.hasplugin("xdist") and not hasattr(config, "workerinput"):
        config.pluginmanager.register(_HandDown(), "beeverforge-suite-operator-hand-down")
    os.environ[REGISTRY_VARIABLE] = str(home / "registry.yaml")
    record = config.getoption("--record-ids", default="")
    if record and not hasattr(config, "workerinput"):
        if config.rootpath.resolve() in Path(record).resolve().parents:
            raise pytest.UsageError(
                f"--record-ids {record}: write the ids outside the tree — a test that scans the "
                f"tree reads the file while this run is still writing it")
        config.pluginmanager.register(_RecordIds(record), "beeverforge-suite-record-ids")
    _the_shard(config)


#: A TEST THAT NEVER ENDS FAILS BY NAME, AND THE OTHERS STILL RUN. An await with no limit (a
#: workflow's result that never comes) held the whole run until CI's job was cut, which names no
#: test. The limit is on every run and counts each of set-up, call and tear-down by itself. It is ten
#: times what the slowest honest test takes, and well inside what a CI job has left. Once a phase was
#: cut, what follows of that test gets a tenth: a clean-up behind a hung call often hangs too, and the
#: names are printed only when the run ends. A debugger entered through pytest turns the limit off for
#: the phase; one attached from outside needs `--test-limit=0`.
TEST_LIMIT_SECONDS = 600
_WAS_CUT = pytest.StashKey[bool]()
#: The clock and the alarm the limit is kept with, as they were when this file was read: a test that
#: puts its own `time.monotonic` or `signal.signal` in their place still has them there while its
#: tear-down begins, and the limit would be counting on the test's.
_CLOCK, _ON_SIGNAL, _ALARM_IN = time.monotonic, signal.signal, getattr(signal, "setitimer", None)


def _where_the_tasks_wait(test_file: str) -> list[str]:
    """The await chain of each task of the running loop. An async test that waits leaves nothing of
    itself on the thread's stack, only the event loop, so this is what says where it waited."""
    loop = asyncio._get_running_loop()
    if loop is None:
        return []
    tasks = []
    for task in asyncio.all_tasks(loop):
        said, coroutine = [f"task {task.get_name()}:"], task.get_coro()
        while coroutine is not None:
            # the next step of an async generator (a `yield` fixture, an `async with`) has no frame
            # of its own and no name for the generator: it only holds it
            if type(coroutine).__name__ in ("async_generator_asend", "async_generator_athrow"):
                coroutine = next(filter(inspect.isasyncgen, gc.get_referents(coroutine)), None)
            kind = "ag" if inspect.isasyncgen(coroutine) else "cr"
            if (frame := getattr(coroutine, f"{kind}_frame", None)) is None:
                break
            said.append(f"  {frame.f_code.co_filename}:{frame.f_lineno} in {frame.f_code.co_name}")
            coroutine = getattr(coroutine, f"{kind}_await")
        tasks.append(said)
    # the test's own first: an engine and its worker bring a handful of their own
    tasks.sort(key=lambda said: not any(test_file in line for line in said))
    return [line for said in tasks for line in said]


def _within_the_limit(item, phase: str):
    """One phase of one test under `--test-limit`, by `SIGALRM`: it wakes a main thread that sits
    in the event loop's `select`, a sleep, a lock or a child process. Where there is no such signal
    (Windows) there is no limit."""
    limit = item.config.getoption("--test-limit", default=0)
    if not (limit > 0 and hasattr(signal, "SIGALRM")
            and threading.current_thread() is threading.main_thread()):
        return (yield)
    if item.stash.get(_WAS_CUT, False):
        limit /= 10
    started = _CLOCK()
    failure: list[str] = []

    def over(_signum, frame) -> None:
        if not failure:
            item.stash[_WAS_CUT] = True
            failure.append("\n".join([
                f"{item.nodeid} did not end: its {phase} was still running after "
                f"{_CLOCK() - started:.0f}s (limit {limit:g}s, set by --test-limit).",
                *_where_the_tasks_wait(str(item.path)),
                "the main thread stood at:",
                "".join(traceback.format_stack(frame, limit=8)).rstrip(),
            ]))
        pytest.fail(failure[0], pytrace=False)

    before = _ON_SIGNAL(signal.SIGALRM, over)
    # AND AGAIN, until the phase ends: the event loop logs and drops what is raised inside one of
    # its callbacks, and a clean-up can wait for ever too
    _ALARM_IN(signal.ITIMER_REAL, limit, min(limit, 10))
    try:
        result = yield
    finally:
        _ALARM_IN(signal.ITIMER_REAL, 0)
        _ON_SIGNAL(signal.SIGALRM, before)
    if failure:  # something caught it and went on; the test still did not end in time
        pytest.fail(failure[0], pytrace=False)
    return result


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    item.stash[_WAS_CUT] = False  # a test run again starts with its whole limit
    return (yield from _within_the_limit(item, "set-up"))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    return (yield from _within_the_limit(item, "call"))


@pytest.hookimpl(wrapper=True, specname="pytest_runtest_teardown")
def pytest_runtest_teardown_within_the_limit(item):
    return (yield from _within_the_limit(item, "tear-down"))


def pytest_enter_pdb() -> None:
    """A person at a `breakpoint()` or `--pdb` is not a test that hangs."""
    if hasattr(signal, "SIGALRM"):
        _ALARM_IN(signal.ITIMER_REAL, 0)


def on_the_daemon_and_not_slow(items) -> list[str]:
    """The tests that carry the `docker` group and would still run with the unit tests.

    The group keeps the tests on the real Docker daemon on one worker, one after another, and only
    the run of the slow ones reads it (`--dist loadgroup`). A grouped test that is not `slow` runs
    with the unit tests, spread over every worker, where tests that share a container's name take
    it from each other: five of them failed other pull requests' checks that way, at random."""
    return [item.nodeid for item in items
            if any((mark.args[0] if mark.args else mark.kwargs.get("name")) == "docker"
                   for mark in item.iter_markers("xdist_group"))
            and not item.get_closest_marker("slow")
            and not item.get_closest_marker(OWNS_ITS_ENGINE)]


def pytest_collection_modifyitems(config, items) -> None:
    loose = on_the_daemon_and_not_slow(items)
    if loose:
        raise pytest.UsageError(
            "in the `docker` group and not `slow`, so it would run beside the unit tests on every "
            "worker at once: mark it @pytest.mark.slow too. " + ", ".join(loose[:5]))


@pytest.hookimpl(trylast=True)
def pytest_runtest_teardown(item, nextitem) -> None:
    """A TEST MODULE'S TREES GO WITH IT (#619). When the next test is in another file, or there is
    none, the tree cache drops what this module parsed and undoes its freezes
    (`tests/the_tree_read_once.forget`). Without it one process running the unit selection ended
    at 1,887 MB, holding every tree any guard had parsed. `trylast`, so the runner's own teardown
    has already released the module's fixtures, and with them any tree a fixture held."""
    if nextitem is None or nextitem.path != item.path:
        forget_the_trees()


def pytest_unconfigure(config) -> None:
    home = _SESSION_REGISTRY.pop("home", None)
    if home is not None:
        shutil.rmtree(home, ignore_errors=True)
    if _OPERATOR_HOME is not None:
        os.environ["HOME"] = str(_OPERATOR_HOME)
    for name, value in _OPERATOR_LOCALE.items():
        os.environ.pop(name, None)
        if value is not None:
            os.environ.setdefault(name, value)


@pytest.fixture(autouse=True)
def _a_registry_of_its_own(monkeypatch, tmp_path_factory, request) -> None:
    """AND AGAIN BEFORE EVERY TEST, for the reason the credential strip above gives: code under
    test writes the variable back (`runtime/boxed_job.py` sets it in `os.environ`), and a registry
    one test filled would otherwise be the next test's — under `pytest-randomly` a different next
    test each run. Named but not created, like the journals above: `ProjectRegistry` makes the
    directory on its first write and reads a missing file as empty.

    `tests/test_the_suite_never_writes_the_registry_your_shell_names.py` is the guard."""
    import hashlib

    own = hashlib.sha1(request.node.nodeid.encode()).hexdigest()[:12]
    monkeypatch.setenv(REGISTRY_VARIABLE,
                       str(tmp_path_factory.getbasetemp() / "registries" / own / "registry.yaml"))


#: THE CREDENTIAL FLOOR ABOVE CANNOT SEE THIS ONE, and the reason is written into its own
#: criterion: *"the criterion is authority, not confidentiality."* A durable engine on
#: `localhost:7233` needs **no credential at all** — `connection.address()` defaults to it and
#: `_auth()` adds nothing — so stripping `TEMPORAL_API_KEY` protects exactly the deployment that
#: was never reachable from a laptop, and none of the ones that are.
#:
#: MEASURED, NOT SUSPECTED (#107). With the OSS `docker compose` stack up — which is the
#: development loop this repository ships and documents — a suite run left a REAL workflow behind:
#:
#:     workflow_id : beeverforge-demo-7
#:     identity    : 40513@Mac.lan          ← the host running pytest
#:     input       : {"project":"demo","issue":"7","sandbox":"worktree", …}
#:     state       : on_hold — KeyError: "project not registered: 'demo'"
#:
#: It parked because `demo` is a test name that no registry has. A project that HAPPENED to exist
#: under that name would have been worked on for real: an agent, a checkout, a client's board.
#: And the suite stayed green throughout, which is what makes it this repository's signature
#: defect rather than a flake — the damage is invisible from inside the run that caused it.
_LIVE_ENGINE = (
    "a test tried to open a REAL connection to a durable engine.\n\n"
    "Nothing in this suite may reach one. `connect()` defaults to localhost:7233 with no auth, so "
    "on any machine running the OSS compose stack this starts real workflows — measured: a suite "
    "run created `beeverforge-demo-7` on a developer's engine (#107).\n\n"
    "Patch the seam the code under test resolves instead — `beeverforge.runtime.temporal.view.connect` "
    "for a row or a route, `beeverforge.runtime.temporal.connection.connect` for the engine itself — and "
    "hand back a double. Every durable test in this suite already does.\n\n"
    "If an integration test one day genuinely needs a live engine, it has to say so here, "
    "deliberately, with the reason — not by deleting this fixture."
)


#: The one legitimate reason to open a real connection: a test that STARTS ITS OWN engine and
#: throws it away. `temporalio.testing.WorkflowEnvironment` does exactly that — an ephemeral
#: server on a port it picked, which is not a deployment's engine in any sense that matters.
#:
#: A MARKER RATHER THAN AN ADDRESS COMPARISON, and the two failure directions are why. Allowing
#: "anything that is not the configured address" reads well and fails silently in the direction
#: that costs — a test that reached some OTHER real engine would sail through. A marker cannot do
#: that: it is declared on the file, it is greppable, and the guard in
#: `test_the_suite_cannot_reach_a_live_engine` proves every file carrying it really does start
#: its own server.
OWNS_ITS_ENGINE = "owns_its_engine"


@pytest.fixture(autouse=True)
def _no_live_durable_engine(request, monkeypatch) -> None:
    """No test may open a connection to a durable engine it did not start itself.

    BLOCKED AT THE LIBRARY, not at our wrapper, and that is the whole point. Six production call
    sites resolve `connect` by four different routes, and **three of them bind it at module
    import** (`worker.py`, `schedule.py`, `starter.py`) — so a `monkeypatch` of
    `connection.connect` would leave those three untouched while looking like a barrier. That is
    this repository's signature defect wearing a guard's clothes: green, and blind to half of what
    it names. `Client.connect` is where a socket is actually opened; below it there is nowhere to
    go.

    A DOUBLE NEVER REACHES THIS. Every durable test patches a seam above it and hands back a fake
    client, so this fixture is invisible to them — it only fires for a call that would have talked
    to a server, which is exactly the set it is written to stop.
    """
    if request.node.get_closest_marker(OWNS_ITS_ENGINE):
        return

    async def _refuse(*_args, **_kwargs):
        raise RuntimeError(_LIVE_ENGINE)

    monkeypatch.setattr("temporalio.client.Client.connect", _refuse)


#: THE ONE LEGITIMATE REASON TO DIAL A NON-LOOPBACK ADDRESS, declared rather than inferred, for
#: the reason `OWNS_ITS_ENGINE` gives: a marker is greppable and cannot let some OTHER real host
#: through by accident.
NETWORK = "network"


def network_refusal(nodeid: str, address: str) -> str:
    """The one sentence a refused connection fails its test with: which test, which address (a
    `host:port` or a git remote's URL), and the two ways out."""
    return (f"{nodeid} tried to connect to {address}, which is not loopback, so patch the "
            f"call that reaches it or mark the test @pytest.mark.{NETWORK} if it must reach the "
            f"real network.")


def _a_local_host(host: object) -> bool:
    """`localhost` by name, or an IP literal on this machine. Any other NAME is not local, and it is
    refused before it is resolved, so a refusal never waits on DNS."""
    import ipaddress

    if not isinstance(host, str):
        return False
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_loopback or ip.is_unspecified


#: THE GIT A REMOTE-REACHING SUBCOMMAND GOES THROUGH in a test without the marker: it writes every
#: remote URL it is handed to the file `$BEEVERFORGE_TEST_GIT_REMOTES` names, then runs the real
#: git. A `git@host:path` address counts too; a `file://` path does not, nor does a value shaped
#: like an option, which a guard hands git to see it refused. Shell, not Python, because every git
#: call of the suite pays for it.
_GIT_SHIM = """#!/bin/sh
sub=
skip=
for a in "$@"; do
  if [ -z "$sub" ]; then
    if [ -n "$skip" ]; then skip=; continue; fi
    case "$a" in -c|-C) skip=1 ;; -*) ;; *) sub=$a ;; esac
    continue
  fi
  case "$sub" in clone|fetch|ls-remote|pull|push|archive) ;; *) break ;; esac
  case "$a" in
    file://*|-*) ;;
    *://*|?*@?*:*) [ -n "$BEEVERFORGE_TEST_GIT_REMOTES" ] &&
                   printf '%s\\n' "$a" >> "$BEEVERFORGE_TEST_GIT_REMOTES" ;;
  esac
done
exec '{real}' "$@"
"""


@pytest.fixture(scope="session")
def _a_git_that_names_its_remotes(tmp_path_factory) -> str | None:
    """The directory holding the `_GIT_SHIM`, put first on `PATH`; None on a machine with no git."""
    real = shutil.which("git")
    if real is None:
        return None
    where = tmp_path_factory.mktemp("git-shim")
    shim = where / "git"
    shim.write_text(_GIT_SHIM.replace("{real}", real.replace("'", "'\\''")), encoding="utf-8")
    shim.chmod(0o755)
    return str(where)


def _a_remote_url_host(url: str) -> str:
    """The host of a git remote, `https://u:p@h:1/x` or `u@h:x`, so a loopback one is let through."""
    from urllib.parse import urlsplit

    if "://" in url:
        return urlsplit(url).hostname or ""
    return url.split("@", 1)[-1].split(":", 1)[0]


def _never_resolves(host: str) -> bool:
    """A name under `.invalid`, which RFC 6761 reserves so that it never resolves: a test naming
    one is asking for a remote that cannot be reached, and git refuses it here before any lookup."""
    return host.rstrip(".").lower().endswith(".invalid")


def _without_userinfo(url: str) -> str:
    """A URL as a refusal may print it: a token before the `@` is not repeated in a test report."""
    head, sep, rest = url.partition("://")
    return head + sep + rest.split("@", 1)[-1] if sep else url


@pytest.fixture(autouse=True)
def _no_unit_test_reaches_the_network(request, monkeypatch, _a_git_that_names_its_remotes):
    """No test may open a connection to a non-loopback address unless it carries
    `@pytest.mark.network` (#335).

    MEASURED: `test_the_HOURLY_sweep_is_handed_the_forge_it_used_to_run_without` spent `300.11s
    call` for `user 0.57` of CPU waiting on `dev.azure.com`, and then passed. Nothing blocked a
    plain socket, so a unit test that reached the internet was found only by somebody timing it.

    AT `socket.socket.connect`, the class attribute, so `ssl` and `asyncio` go through it too.
    Loopback and AF_UNIX pass: they are the suite's own servers and the Docker daemon.

    AND AT GIT, because that 300 s wait was a `git ls-remote` SUBPROCESS, which no socket patch
    sees. `GIT_ALLOW_PROTOCOL=file` overrides the `-c protocol.*` pin (`beeverforge/gitpin.py`), so
    git refuses a remote at once (`fatal: transport 'https' not allowed`), and the `_GIT_SHIM` first
    on `PATH` records the URL so the test fails by name. A git run with an `env=` that drops the
    environment, a fetch of a remote given by NAME rather than URL (refused, not named), and every
    other subprocess (`gh`, `curl`, `docker`) and the Rust core under `temporalio` are NOT covered.

    A REFUSAL ALSO FAILS THE TEST AT TEARDOWN, because the code it is written for swallows errors:
    the activity that cloned catches every `Exception`, so a raise alone would have stayed green."""
    if request.node.get_closest_marker(NETWORK):
        yield
        return
    import socket

    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    remotes = None
    if _a_git_that_names_its_remotes:
        remotes = Path(_a_git_that_names_its_remotes) / "remotes"
        remotes.unlink(missing_ok=True)
        monkeypatch.setenv("BEEVERFORGE_TEST_GIT_REMOTES", str(remotes))
        monkeypatch.setenv("PATH", _a_git_that_names_its_remotes + os.pathsep
                           + os.environ.get("PATH", ""))
    refused: list[str] = []
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def _refuse_the_internet(sock, address) -> None:
        if sock.family not in (socket.AF_INET, socket.AF_INET6):
            return
        if _a_local_host(address[0]):
            return
        sentence = network_refusal(request.node.nodeid, f"{address[0]}:{address[1]}")
        refused.append(sentence)
        raise ConnectionRefusedError(sentence)

    def _connect(self, address):
        _refuse_the_internet(self, address)
        return real_connect(self, address)

    def _connect_ex(self, address):
        _refuse_the_internet(self, address)
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", _connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _connect_ex)
    yield
    urls = remotes.read_text(encoding="utf-8").split() if remotes and remotes.exists() else []
    refused += [network_refusal(request.node.nodeid, f"{_without_userinfo(url)} (git)")
                for url in urls if not _a_local_host(_a_remote_url_host(url))
                and not _never_resolves(_a_remote_url_host(url))]
    if refused:
        pytest.fail(refused[0], pytrace=False)


@pytest.fixture
def a_remote_that_never_answers(monkeypatch):
    """For a test whose code syncs a repository it names but never stands up (`a/docs`,
    `forge.example/...`): `RepoCache.sync` answers None, which is what it answered when the clone of
    that made-up remote failed, so the test reads as it did without dialling anybody's forge (#335).
    A test whose SUBJECT is the cache failing must not use this; it fails the cache for real."""
    from beeverforge.runtime.repo_cache import RepoCache

    monkeypatch.setattr(RepoCache, "sync", lambda self, project, clone_url, base_branch="": None)


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    """Every failure's NAME survives the run, in a ledger nothing truncates.

    An order-dependent failure hit ONE test in ~18 full-suite runs (2026-08-14) and its name
    was lost — the run's output went through `tail -1`, pytest's `lastfailed` is a palimpsest
    that targeted runs keep rewriting, and the randomly seed had been overwritten by the next
    run. Fifteen full suites were spent hunting a name this hook would have kept for free.

    Appended, never truncated; gitignored; carries the seed so `-p randomly
    --randomly-seed=<n>` can replay the exact order. Reading it costs `tail`.

    KNOWN NOISE, on purpose: tests that spawn an INNER pytest (the live-engine barrier probes)
    make this hook fire in the inner session too, so their deliberate failures appear here
    (`test__live_engine_probe__` and kin) while the outer run stays green. Filtered out would
    mean a list of exemptions this file has to chase; recorded, they are self-explanatory by
    name and cost a `grep -v`."""
    failed = terminalreporter.stats.get("failed", []) + terminalreporter.stats.get("error", [])
    if not failed:
        return
    import datetime as _dt
    from pathlib import Path as _Path

    seed = getattr(config.option, "randomly_seed", None)
    stamp = _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _Path(__file__).with_name(".failures.log").open("a", encoding="utf-8") as fh:
        for rep in failed:
            fh.write(f"{stamp} seed={seed} {rep.nodeid}\n")


#: Where the platform called git past the door that hands it its sign-in, in this test.
_HANDED_OTHERWISE: list[str] = []
_A_SIGN_IN = re.compile(r"://[^/@\s:]+:[^/@\s]+@")


def _watch_every_git_the_platform_starts() -> None:
    """GIT IS HANDED ITS SIGN-IN BY ITS ENVIRONMENT (`gitcredential.signed`), by every call of the
    platform's that any test makes: recorded where the process starts, and said by the fixture
    below, because a caller that tolerates a failed git would hide a raise."""
    import subprocess
    import sys

    real = subprocess.Popen.__init__
    package = os.sep + "beeverforge" + os.sep

    def started(self, args, *more, **how):
        words = [args] if isinstance(args, str | bytes | os.PathLike) else [str(a) for a in args]
        if any(isinstance(w, str) and _A_SIGN_IN.search(w) for w in words) \
                and os.path.basename(str(words[0])) == "git":
            frame = sys._getframe(1)
            while frame is not None and frame.f_code.co_filename == subprocess.__file__:
                frame = frame.f_back
            if frame is not None and package in frame.f_code.co_filename \
                    and f"{os.sep}tests{os.sep}" not in frame.f_code.co_filename:
                _HANDED_OTHERWISE.append(f"{frame.f_code.co_filename}:{frame.f_lineno}")
        real(self, args, *more, **how)

    subprocess.Popen.__init__ = started


_watch_every_git_the_platform_starts()


@pytest.fixture(autouse=True)
def _git_is_handed_its_sign_in_by_its_environment():
    _HANDED_OTHERWISE.clear()
    yield
    assert not _HANDED_OTHERWISE, (
        f"git is handed its sign-in by its environment (`gitcredential.signed`): "
        f"{sorted(set(_HANDED_OTHERWISE))}")


def code_only(source: str) -> str:
    """`source` with every COMMENT and every DOCSTRING removed — the code, and only the code.

    ONE HOME FOR THIS BECAUSE THE HAND-WRITTEN VERSIONS KEEP FAILING THE SAME WAY. A guard that
    asserts "this vendor's name does not appear here" reads the paragraph explaining why it must
    not appear and fails on it. That has now happened with `#135` as a hex colour, an `onclick=`
    example, a `hash(text)` mention inside the note describing the fix, and — writing the guard
    below — the sentence "`x-access-token:<token>@` into ANY https URL" in the docstring of the
    function that stopped doing it.

    Comments were already being stripped by several callers; docstrings were not, and a docstring
    is where the explanation actually lives.
    """
    import ast

    tree = ast.parse(source)
    drop: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = getattr(node, "body", None) or []
        first = body[0] if body else None
        if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            drop.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))

    kept = [("" if n in drop else re.sub(r"(^|\s)#.*$", "", line))
            for n, line in enumerate(source.splitlines(), start=1)]
    # A TRAILING NEWLINE, so `code_only(src).splitlines()` has the SAME length as
    # `src.splitlines()` and line N of one is line N of the other. `"\n".join(...)` alone drops the
    # final element whenever the last line strips to nothing — a trailing comment, a blank line, or
    # the tail of a docstring — which is true of 14 modules in this package including `api/app.py`.
    # A caller aligning two readings of one file (a marker in the raw text, the code with prose
    # gone) would have been silently off by one on exactly the files that matter.
    # …and an EMPTY file stays empty: `"\n".join([]) + "\n"` is one line where the source had none,
    # which is the same off-by-one facing the other way (four `__init__.py` files in this package).
    return ("\n".join(kept) + "\n") if kept else ""


#: WHAT IS INSTALLED IN THIS INTERPRETER IS A FACT ABOUT THE BENCH, NOT ABOUT THE CASE. The
#: repository's own add-on packages under `addons/` are installed by `make install` — which is
#: what CI runs — and NOT by a developer's `pip install -e '.[dev]'`. On 2026-08-26 that one
#: difference was five tests red on CI and green on every laptop: four asserting an exact
#: `FallbackState` and one asserting that `channel: slack` is REFUSED before its row is served.
#: Both read `importlib.metadata.entry_points()`, which answers the truth about the machine.
#:
#: This is the same doctrine as the credential floor above, one axis over: the suite's view of
#: "what is installed" becomes a controlled input. The platform's own declared rows are filtered
#: out of discovery; a test that wants one SERVES it (`vendor_addons.install`, which replaces
#: this function outright and therefore wins), and a stranger's distribution
#: (`stranger_addon.installed`) is untouched, because the filter hides only what the packages
#: under `addons/` declare. In the public tree there is no `addons/`, nothing is declared, and
#: the filter is a no-op — which is correct, since nothing is installed there either.
@pytest.fixture(autouse=True)
def _the_bench_is_not_the_case(monkeypatch) -> None:
    import importlib.metadata as _md

    try:
        import vendor_addons
    except ImportError:  # a context that does not put tests/ on sys.path
        return
    ours = vendor_addons.declared()
    if not ours:
        return

    real = _md.entry_points

    def _filtered(**params):
        points = real(**params)
        return vendor_addons.not_ours(points, ours) if params.get("group") else points

    monkeypatch.setattr(_md, "entry_points", _filtered)
    from beeverforge import plugins as _plugins
    monkeypatch.setattr(_plugins, "_cache", None)


#: THE STAND-IN FORGE STARTS EMPTY IN EVERY TEST: some thirty engine tests borrow the one of
#: `test_the_merge_gate_is_heard_on_every_path`, whose lists live as long as the process. A merge
#: one of them recorded made the next one's job end as merged, in whatever file shared the worker.
@pytest.fixture(autouse=True)
def _the_stand_in_forge_starts_empty() -> None:
    import sys

    name = "test_the_merge_gate_is_heard_on_every_path"
    for loaded in (name, f"tests.{name}"):  # two modules when both spellings are imported
        if bed := sys.modules.get(loaded):
            for left in ("_REPAIRS", "_CLOSED", "_MERGED", "_HOLD_REPAIR", "_HOLD_READ",
                         "_UPDATES", "_AT", "_FORCED"):
                getattr(bed, left).clear()
