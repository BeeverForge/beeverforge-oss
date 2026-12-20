"""A local box's `setup:` may be handed a token minted from the machine's identity, and nothing
else in the box may hold it (#570).

WHAT HAPPENED. On a deployment that stores no token, a repository whose `setup:` restores from a
private package source could not be installed in a local box: the only way to the feed was a stored
credential, which such a deployment forbids.

THE RULE. `box.setup_identity_env` names the variable `setup:` reads. The token is minted when
`setup:` starts, reaches that process alone, and the job stops before any agent pass unless it is
shown to be gone from the box: its files and its processes.

The boxes are real: a container box on a real daemon, and the worktree box. The identity provider
is faked where the suite closes it (`azure_devops._workload_mint`) and mints a token that can be
recognised. The sweep of a worktree box's processes reads `/proc`, so those rows run on Linux.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
import uuid
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import pytest

from beeverforge import box_prove, credentials, factory, namespace
from beeverforge.adapters import agent as agents
from beeverforge.adapters import azure_devops as ado
from beeverforge.adapters.credential import registry as rows
from beeverforge.adapters.forge import registry as forges
from beeverforge.adapters.preview.compose import UTILITY_IMAGE
from beeverforge.adapters.sandbox import WorktreeSandbox, stopping
from beeverforge.adapters.sandbox import setup_credential as sc
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.registry import build_sandbox
from beeverforge.adapters.tracker import registry as trackers
from beeverforge.contracts import JobState, Manifest
from beeverforge.contracts.project import BoxConfig, Project, ProviderRef
from beeverforge.contracts.run import FROM_THE_FORGE
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import RunJobInput
from tests.one_live_preview import _docker_and_compose, require_images
from tests.test_a_pass_that_changed_nothing import _pr_branch
from tests.test_box_prove_remembers_which_tests_are_red_on_base import _probes
from tests.test_the_builder_mends_a_workspace_it_cannot_prepare import CHECK, Builder, _ticket
from tests.test_walking_skeleton import FakeForge, FakeTracker, _git, _runner

pytest_plugins = ["tests.test_walking_skeleton",
                  "tests.test_the_builder_mends_a_workspace_it_cannot_prepare"]

NAME = "ACME_FEED_TOKEN"
IDENTITY = {"organization": "acme", "project": "Desk", "identity": "workload"}
LEAVES_A_PROCESS = "sleep 300 >/dev/null 2>&1 &"


def _docker(*argv, **kw):
    return subprocess.run(["docker", *argv], capture_output=True, text=True, timeout=120, **kw)


on_a_daemon = [pytest.mark.slow, pytest.mark.xdist_group("docker"),
               pytest.mark.skipif(not _docker_and_compose(), reason="no Docker daemon here")]
CONTAINER = pytest.param("container", marks=on_a_daemon)
WORKTREE = pytest.param("worktree", marks=pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="the worktree box's sweep reads /proc"))
both_boxes = pytest.mark.parametrize("kind", [CONTAINER, WORKTREE])


@pytest.fixture
def token(monkeypatch, tmp_path) -> str:
    """What the machine's identity mints in this test; `/` and `+` are spelled otherwise in a URL.
    `HOME` and the shared directories are the test's, so nothing else on this machine is read."""
    value = f"SYNTHETIC-570/{uuid.uuid4().hex}+{'payload' * 6}.signature"
    monkeypatch.setattr(ado, "_workload_mint", lambda client_id="": (value, time.time() + 3600))
    monkeypatch.setattr(ado, "_WORKLOAD", {})
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text("[user]\n name = t\n email = t@t.dev\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(sc.tempfile, "tempdir", str(tmp_path / "home"))
    monkeypatch.setattr(sc, "_SHARED", ())
    monkeypatch.setattr(sc, "GRACE_SECONDS", 1)
    return value


def _project(name=NAME, options=IDENTITY, **box):
    return SimpleNamespace(
        name="acme", box=BoxConfig(setup_identity_env=name, **box),
        forge=ProviderRef(kind="azure_devops", repo="api", options=dict(options)),
        tracker=ProviderRef(kind="azure_devops", options=dict(options)))


@pytest.fixture(scope="module")
def image():
    """The utility image with a `git` that answers the one call `prepare` makes in a box."""
    require_images(UTILITY_IMAGE)
    tag = f"beeverforge-570-{uuid.uuid4().hex[:8]}"
    made = _docker("build", "-q", "-t", tag, "-", input=(
        f"FROM {UTILITY_IMAGE}\nRUN printf '#!/bin/sh\\n' > /usr/local/bin/git && "
        "chmod +x /usr/local/bin/git\n"))
    assert made.returncode == 0, made.stderr
    yield tag
    _docker("rmi", "-f", tag)


@pytest.fixture
def opened(request, repo, tmp_path):
    """A box of `kind`, built the way the job and the proof build theirs, and its workspace."""
    boxes = []

    def build(kind, project):
        made = request.getfixturevalue("image") if kind == "container" else "unused"
        box = build_sandbox(kind, image=made, project=f"acme-{uuid.uuid4().hex[:8]}",
                            root=tmp_path / "wt", **factory.box_knobs(project))
        ws = box.prepare(repo_path=repo, base_branch="main", branch="beeverforge/570")
        boxes.append((box, ws))
        return box, ws

    yield build
    for box, ws in boxes:
        box.cleanup(workspace=ws)


def _in(box, ws, command, **kw):
    return box.run(workspace=ws, command=command, timeout=60, **kw)


# ── 1. `setup:` sees it, and nothing after it does ─────────────────────────────────────────────

@both_boxes
def test_setup_reads_the_token_and_a_process_started_after_it_does_not(kind, token, opened):
    box, ws = opened(kind, _project())
    on_a_command_line = ("printf '%s\\n' \"$" + NAME + "\" > ../p$$; cat /proc/[0-9]*/cmdline "
                         "2>/dev/null | tr '\\0' '\\n' | grep -cF -f ../p$$; rm ../p$$")

    with sc.lent(box, ws) as handed:
        assert handed == NAME
        _rc, read = _in(box, ws, f'printf %s "${NAME}" | sha256sum')
        _rc, counted = _in(box, ws, on_a_command_line)
        _rc, printed = _in(box, ws, f'echo "got ${NAME}"')
        written_down = (_docker("inspect", box._container).stdout if kind == "container" else "")

    assert read.split()[0] == hashlib.sha256(token.encode()).hexdigest()
    assert counted.strip() == "0", "the token is on a command line in the box"
    assert printed == f"got {sc.WITHHELD}\n"
    assert token not in written_down, "`docker inspect` shows the token"
    rc, env = _in(box, ws, "env")
    assert rc == 0 and NAME not in env and token not in env and sc.MARK_VAR not in env


@both_boxes
@pytest.mark.parametrize("command, named", [
    (f'echo "_authToken=${NAME}" > "$HOME/.npmrc"', ".npmrc"),
    (f'printf "ci:%s" "${NAME}" | base64 | tr -d "\\n" > auth.json', "auth.json"),
    (f'printf "a\\0%s\\0b" "${NAME}" > cache.dat; touch -t 200001010000 cache.dat', "cache.dat"),
    (LEAVES_A_PROCESS, "sleep (pid "),
    (f'echo "${NAME}" > "$HOME/.npmrc"; exit 7', ".npmrc"),
], ids=["a file", "base64", "binary, dated back", "a live process", "a setup that failed"])
def test_a_token_left_in_the_box_stops_what_follows(kind, command, named, token, opened):
    box, ws = opened(kind, _project())

    with pytest.raises(sc.StillHeld) as stopped, sc.lent(box, ws):
        mark = box.handed.mark
        _in(box, ws, command)

    # a container's goes with its box; on this machine it would outlive the job
    assert not stopping._marked(f"{sc.MARK_VAR}={mark}".encode())
    assert named in str(stopped.value) and f"${NAME}" in str(stopped.value)
    assert token not in str(stopped.value)
    assert box.handed is None, "the next command would be handed it again"


def test_a_token_an_earlier_job_left_in_the_home_directory_is_found(token, repo, tmp_path,
                                                                   monkeypatch):
    (tmp_path / "home" / ".npmrc").write_text(token)
    box, ws, _ = _with_the_credential(repo, tmp_path)
    hour_later = time.time() + 3600
    monkeypatch.setattr(sc.time, "time", lambda: hour_later)

    with pytest.raises(sc.StillHeld, match=".npmrc"), sc.lent(box, ws):
        pass


@both_boxes
def test_a_token_setup_removed_itself_stops_nothing(kind, token, opened):
    box, ws = opened(kind, _project())

    with sc.lent(box, ws):
        _in(box, ws, f'echo "${NAME}" > "$HOME/.npmrc"; rm "$HOME/.npmrc"; (sleep 0.2 &)')


@pytest.mark.parametrize("kind", [CONTAINER])
def test_the_boxs_own_process_is_known_where_the_daemon_gave_it_no_init(kind, image):
    """There the keep-alive is the first process, and what `setup:` left is the next one."""
    cname, handed = f"beeverforge-570-{uuid.uuid4().hex[:8]}", sc.Handed(NAME, "t" * 40)
    _docker("run", "-d", "--name", cname, "--entrypoint", "sleep", image, "infinity")
    try:
        clean = sc.left_in_the_container(cname, handed)
        _docker("exec", "-d", cname, "sleep", "infinity")
        left = sc.left_in_the_container(cname, handed)
    finally:
        _docker("rm", "-f", cname)

    assert clean == "" and "still running" in left and "sleep (pid " in left


def test_a_box_that_could_not_be_looked_through_is_not_called_clean(monkeypatch):
    """The container's look is a second container, and one that did not run says nothing."""
    real = subprocess.Popen
    monkeypatch.setattr(sc.subprocess, "Popen", lambda argv, **kw: real(
        ["sh", "-c", "echo no such image >&2; exit 125"], **kw))

    said = sc.left_in_the_container("box-1", sc.Handed(NAME, "t" * 40))

    assert "could not be confirmed" in said and "125" in said and "no such image" in said


def test_a_look_that_does_not_end_is_stopped_at_its_wall_and_is_not_called_clean(monkeypatch):
    real, asked = subprocess.Popen, []

    def hangs(argv, **kw):
        asked.append(argv)
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    monkeypatch.setattr(sc, "LOOK_SECONDS", 0.2)
    monkeypatch.setattr(sc.subprocess, "Popen", lambda argv, **kw: real(["sleep", "30"], **kw))
    monkeypatch.setattr(sc.subprocess, "run", hangs)

    said = sc.left_in_the_container("box-1", sc.Handed(NAME, "t" * 40))

    assert "could not be confirmed" in said
    assert asked == [["docker", "rm", "-f", "box-1-setup-look"]], "its container was left running"


def test_a_file_of_this_users_that_cannot_be_read_is_not_called_clean(token, tmp_path, monkeypatch):
    kept = tmp_path / "home" / "kept"
    kept.write_text("x")

    def refused(path, *a, **kw):
        raise PermissionError(13, "denied", str(path))

    monkeypatch.setattr(sc, "open", refused, raising=False)

    said = sc.left_on_this_machine(sc.Handed(NAME, token), ())

    assert "could not be confirmed" in said and "could not be read" in said


# ── 2. it is withheld from everything that is kept or shown ────────────────────────────────────

def test_what_setup_prints_is_kept_and_shown_without_the_token(token, repo, tmp_path):
    box, ws, shown = _with_the_credential(repo, tmp_path)

    with sc.lent(box, ws):
        rc, out = _in(box, ws, f'echo "401 for ${NAME}"; exit 1', on_output=shown.append)

    assert rc == 1 and out == "401 for ***\n"
    assert shown == ["401 for ***"] and box.tail() == ["401 for ***\n"]


def test_the_token_is_spelled_as_tools_write_it():
    import base64
    import urllib.parse

    value = "SYNTHETIC/570+" + "ab" * 20
    handed = sc.Handed(NAME, value)

    assert handed.withhold(urllib.parse.quote(value, safe="")) == sc.WITHHELD
    for before in ("", "u", "us", "use", "user"):
        encoded = base64.b64encode(f"{before}{value}tail".encode()).decode()
        assert sc.WITHHELD in handed.withhold(encoded), before
    assert value not in repr(handed) and value not in repr(sc.SetupCredential(NAME, lambda: value))


# ── 3. the job ─────────────────────────────────────────────────────────────────────────────────

def _with_the_credential(repo, tmp_path, mint=None):
    """A real worktree box handed the credential after it is built, so these rows run on a machine
    with no `/proc` too: their claims are about files, output and what the job does next."""
    box = WorktreeSandbox(root=tmp_path / "wt")
    made = credentials.setup_credential_of(_project())
    box.setup_credential = replace(made, mint=mint) if mint else made
    ws = box.prepare(repo_path=repo, base_branch="main", branch="beeverforge/570")
    return box, ws, []


class _Journal:
    def __init__(self):
        self.lines: list[str] = []

    def emit(self, event):
        self.lines.append(event.model_dump_json())


def _job(repo, tmp_path, agent, setup, mint=None, **ticket):
    box, ws, _ = _with_the_credential(repo, tmp_path, mint)
    box.cleanup(workspace=ws)
    journal, tracker = _Journal(), FakeTracker(_ticket().model_copy(update=ticket))
    runner = _runner(repo, tracker, Manifest(setup=[setup], validate={"test": "true"}),
                     tmp_path, agent=agent, forge=FakeForge(), sandbox=box, events=journal)
    result = runner.run("#1")
    return result, "\n".join([*journal.lines, *tracker.comments, result.model_dump_json()])


class Curious(Builder):
    def execute(self, *, sandbox, workspace, context):
        self.env = sandbox.run(workspace=workspace, command="env", timeout=60)[1]
        return super().execute(sandbox=sandbox, workspace=workspace, context=context)


def test_the_job_goes_on_when_the_token_is_gone_and_the_agent_never_had_it(token, repo, tmp_path):
    agent = Curious()

    result, record = _job(repo, tmp_path, agent, f'test -n "${NAME}"')

    assert result.state is JobState.PR_OPEN and agent.order == ["execute"], result.note
    assert NAME not in agent.env and token not in agent.env
    assert f"`setup:` is handed a credential minted from this machine's identity as `${NAME}`" \
        in record
    assert token not in record


@pytest.mark.parametrize("then", ["true", "exit 1"])
def test_a_token_left_behind_stops_the_job_before_any_agent_pass(then, token, repo, tmp_path):
    agent = Builder()

    result, record = _job(repo, tmp_path, agent, f'echo "${NAME}" > "$HOME/.npmrc"; {then}')

    assert agent.order == [] and result.state is JobState.FAILED and result.operators_only
    assert ".npmrc" in result.note and "no agent pass starts in this box" in result.note
    assert token not in record


def test_a_setup_that_fails_with_the_token_is_not_the_builders_to_mend(token, broken, tmp_path):
    """The same failure is the builder's on a project that hands `setup:` nothing
    (`test_a_lockfile_out_of_step_is_mended_by_the_builder_and_the_job_goes_on`)."""
    agent = Builder({"package-lock.json": "v2\n"})

    result, record = _job(broken, tmp_path, agent, f'echo "asked with ${NAME}"; {CHECK}')

    assert agent.order == [] and result.state is JobState.FAILED and result.operators_only
    assert "asked with ***" in result.note and token not in record


def test_an_identity_that_does_not_answer_stops_the_job_before_setup(token, repo, tmp_path,
                                                                     monkeypatch):
    monkeypatch.setattr(ado, "_workload_mint", lambda client_id="": None)
    agent = Builder()

    result, _record = _job(repo, tmp_path, agent, f"touch {tmp_path}/ran")

    assert agent.order == [] and not (tmp_path / "ran").exists()
    assert "did not answer on the worker" in result.note


@pytest.mark.parametrize("at_base, base", [(False, "main"), (True, "beeverforge/12")],
                         ids=["a repair or a resume", "a card stacked on another"])
def test_a_checkout_of_unmerged_commits_is_not_handed_it(at_base, base, token, repo, tmp_path):
    minted, journal = [], _Journal()
    box, ws, _ = _with_the_credential(repo, tmp_path, mint=lambda: minted.append(1) or token)
    runner = _runner(repo, FakeTracker(_ticket()), Manifest(setup=[f'test -z "${NAME}"']),
                     tmp_path, sandbox=box, events=journal)

    runner._run_setup(_ticket(), ws.model_copy(update={"base_branch": base}), at_base=at_base)

    assert minted == [] and f"is not handed `${NAME}`" in "\n".join(journal.lines)


@pytest.mark.parametrize("entry", ["a resume", "a CI repair"])
def test_the_real_resume_and_ci_repair_run_setup_without_it(entry, token, repo, tmp_path):
    """THE ENTRIES, not `_run_setup` called with the flag: each checks out a branch an agent
    wrote on, and neither mints a token nor hands one."""
    _pr_branch(repo, "beeverforge/1")
    minted, journal = [], _Journal()
    box, ws, _ = _with_the_credential(repo, tmp_path, mint=lambda: minted.append(1) or token)
    box.cleanup(workspace=ws)
    runner = _runner(repo, FakeTracker(_ticket()),
                     Manifest(setup=[f'test -z "${NAME}"'], validate={"test": "true"}), tmp_path,
                     agent=Builder(), forge=FakeForge(), sandbox=box, events=journal)

    result = (runner.run("#1", resume_handle=FROM_THE_FORGE) if entry == "a resume"
              else runner.repair_ci("#1", "CI failed: test_x broke", "https://forge/pr/1"))

    assert result.state is JobState.PR_OPEN, result.note
    assert minted == [] and f"is not handed `${NAME}`" in "\n".join(journal.lines)


@pytest.fixture
def composed(repo, tmp_path, monkeypatch):
    """A registered project whose job `factory.build_runner` composes as the worker's does, with a
    real box. The forge, the tracker and the model are fakes."""
    (repo / namespace.MANIFEST).parent.mkdir(parents=True, exist_ok=True)
    (repo / namespace.MANIFEST).write_text(
        f"setup: ['printf %s \"${NAME}\" | sha256sum > ../saw']\nvalidate: {{test: 'true'}}\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "the manifest"], repo)
    _git(["push", "origin", "main"], repo)
    agent = Curious()
    for module, builder, made in ((agents, "build_executor", agent),
                                  (forges, "build_forge", FakeForge()),
                                  (trackers, "build_tracker", FakeTracker(_ticket()))):
        monkeypatch.setattr(module, builder, lambda *_a, made=made, **_kw: made)
    fields = {k: v for k, v in vars(_project()).items() if k != "name"}
    return Project(name="acme", repo_path=str(repo), **fields), agent


@both_boxes
def test_the_box_of_the_jobs_own_runner_hands_it_to_setup(kind, token, composed, repo, request):
    project, _agent = composed
    made = request.getfixturevalue("image") if kind == "container" else ""
    runner = factory.build_runner(project, "#1", sandbox=kind, image=made, review=False)
    box = runner.sandbox
    ws = box.prepare(repo_path=repo, base_branch="main", branch="beeverforge/570")
    try:
        runner._run_setup(_ticket(), ws, at_base=True)
        saw = _in(box, ws, "cat ../saw")[1]
        after = _in(box, ws, "env")[1]
    finally:
        box.cleanup(workspace=ws)

    assert saw.split()[0] == hashlib.sha256(token.encode()).hexdigest() and NAME not in after


@pytest.mark.parametrize("kind", [WORKTREE])
def test_the_workers_activity_runs_the_whole_job_that_way(kind, token, composed, tmp_path,
                                                          monkeypatch):
    """THE DURABLE PATH. The workflow hands the activity names alone (`RunJobInput`), and the box,
    with who mints the token, is built inside the activity: neither crosses into a history."""
    project, agent = composed
    monkeypatch.setattr(activities, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda _name: project))
    monkeypatch.setattr(activities, "_runner_view", lambda _project, _issue: (project, ""))

    result = activities._do_run_job(
        RunJobInput(project="acme", issue="#1", sandbox=kind, review=False))

    assert result.state is JobState.PR_OPEN and agent.order == ["execute"], result.note
    [saw] = tmp_path.rglob("saw")
    assert saw.read_text().split()[0] == hashlib.sha256(token.encode()).hexdigest()
    assert NAME not in agent.env and token not in agent.env
    assert token not in result.model_dump_json()


# ── 4. the proof ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("command, ok", [
    (f'echo "got ${NAME}"', True), (f'echo "${NAME}" > "$HOME/.npmrc"', False),
    (f'echo "${NAME}" > "$HOME/.npmrc"; echo "got ${NAME}"; exit 1', False)])
def test_the_proof_runs_setup_as_the_job_does_and_records_no_token(command, ok, token, repo,
                                                                   tmp_path):
    box, ws, shown = _with_the_credential(repo, tmp_path)
    ran = []

    def run(cmd):
        ran.append(cmd)
        return _in(box, ws, cmd)

    proof = box_prove.prove("acme", "", _probes(
        run=run, honours_image=False, setup_commands=lambda: [command],
        validate_commands=lambda: {"test": "echo gate"}, setup_credential=lambda: sc.lent(box, ws)),
        on_stage=lambda kind, text: shown.append(text))
    box_prove.save(proof, root=tmp_path / "proofs")

    [said] = [f for f in proof.findings if f.check == "setup credential"]
    assert said.ok is ok and f"${NAME}" in said.message
    assert any("setup credential" in line for line in shown), "the room is told of it as it lands"
    assert ("echo gate" in ran) is ok, "the gates ran in a box that still held the token"
    assert token not in "".join(p.read_text() for p in (tmp_path / "proofs").rglob("*.json"))
    assert token not in json.dumps(shown)


@pytest.mark.parametrize("command, check, ok", [
    (f'test -n "${NAME}"', "setup", True),
    (f'echo "${NAME}" > "$HOME/.npmrc"', "setup credential", False),
    (f'echo "401 for ${NAME}"; exit 1', "setup", False)])
def test_the_readiness_check_runs_setup_as_the_job_does(command, check, ok, token, repo, tmp_path,
                                                        monkeypatch):
    """It answers whether the package source still answers, so it asks with what the job asks."""
    box, ws, _ = _with_the_credential(repo, tmp_path)
    monkeypatch.setattr(box_prove, "box_probes", lambda *_a, **_kw: nullcontext(_probes(
        run=lambda cmd: _in(box, ws, cmd), setup_commands=lambda: [command],
        setup_credential=lambda: sc.lent(box, ws))))

    ran = box_prove.restore(_project())

    assert (ran.check, ran.ok) == (check, ok), ran
    assert token not in f"{ran.message}{ran.remedy}"


@both_boxes
def test_the_proofs_own_box_lends_it_to_setup_and_to_nothing_else(kind, token, repo, request,
                                                                  tmp_path, monkeypatch):
    """The command the proof runs `setup:` through (`run_in_box`) reaches the box `lent` marks, and
    not a wrapper of it: the box's own `run` takes the token from the box it is called on."""
    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path / "proofs")
    manifest = SimpleNamespace(base_branch="main", setup=["true"], validation={})
    image = request.getfixturevalue("image") if kind == "container" else ""

    with box_prove.box_probes(_project(), image, repo_path=repo, manifest=manifest,
                              key=f"k{uuid.uuid4().hex[:8]}", sandbox=kind) as probes:
        with probes.setup_credential() as handed:
            assert handed == NAME
            assert probes.run_in_box(f'test -n "${NAME}"')[0] == 0
        assert probes.run_in_box(f'test -z "${NAME}"')[0] == 0


# ── 5. off by default, by name, and only where the identity is the workload's ──────────────────

def test_with_the_setting_off_nothing_is_minted_and_the_command_is_what_it_was(token, monkeypatch):
    monkeypatch.setattr(ado, "_workload_mint", lambda client_id="": pytest.fail("minted"))
    knobs = factory.box_knobs(_project(name=None))
    assert "setup_credential" not in knobs
    box = build_sandbox("container", image="img", **knobs)
    box._container, asked = "box-1", {}

    def popen(argv, **kw):
        asked.update(kw, argv=argv)
        return real(["true"], **{k: v for k, v in kw.items() if k != "env"})

    real = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", popen)
    ws = Workspace(path="/workspace", branch="b", base_branch="main")
    with sc.lent(box, ws) as handed:
        _in(box, ws, "npm ci")

    assert handed == "" and asked["stdin"] is None
    assert asked["argv"][-7:] == ["exec", "-w", "/workspace", "box-1", "sh", "-c", "npm ci"]


@pytest.mark.parametrize("project, said", [
    (_project(options={"organization": "acme", "project": "Desk"}), "identity: workload"),
    (_project(options={**IDENTITY, "token_env": "PAT"}), "has no identity to mint from"),
    (_project(name="FEED TOKEN"), "environment variable NAME"),
    (_project(env=[NAME]), "remove it from `box.env`"),
    (_project(cache_volume="shared"), "`box.cache_volume` is set"),
], ids=["a stored credential", "two credentials", "not a name", "in box.env too",
        "a cache volume the agent writes to"])
def test_the_setting_is_refused_by_name_where_it_cannot_be_honoured(project, said):
    with pytest.raises(ValueError, match="box.setup_identity_env") as refused:
        factory.box_knobs(project)
    assert said in str(refused.value)


def test_a_remote_box_is_not_handed_it_and_that_is_said(token, caplog):
    env, _references = credentials.box_launch_credentials(_project(), "acme-cloud", object())

    assert NAME not in env and "only a local box's `setup:` is handed that token" in caplog.text


def test_a_worktree_box_that_cannot_look_for_processes_refuses_the_setting(tmp_path, monkeypatch):
    monkeypatch.setattr(stopping, "_PROC", tmp_path / "no-proc")

    with pytest.raises(ValueError, match="no /proc"):
        build_sandbox("worktree", root=tmp_path, **factory.box_knobs(_project()))


def test_a_vendor_that_mints_for_its_package_service_is_asked_for_that_token_alone(token,
                                                                                   monkeypatch):
    narrow = {"token": "for-packages-only"}
    row = replace(rows._azure_devops(), packages=lambda options: lambda: narrow["token"])
    monkeypatch.setitem(rows.CREDENTIALS, "azure_devops", lambda: row)

    assert credentials.setup_credential_of(_project()).mint() == "for-packages-only"
    narrow["token"] = None
    with pytest.raises(credentials.CredentialUnavailable):
        credentials.setup_credential_of(_project()).mint()
