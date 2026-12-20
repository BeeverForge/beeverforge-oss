"""The rebase before a merge reads nothing a job wrote in its git directory, on either box
(#382, and the rebase half of #400).

THE DEFECT. `rebase_onto_base` ran `git fetch` with the forge's credential, and then `git rebase`,
in the repository the job works in, after the job ran. What a job leaves in that git directory
then acted on the host: a hook (the container box ran them; #182 had turned them off on the
worktree box only), a URL rewrite that takes the credentialed fetch elsewhere, and every program a
config key names (`core.fsmonitor`, a filter, a merge driver).

WHAT HOLDS NOW. The host fetches and replays in a repository of its own (`host_fetch`), and the
box moves the job's workspace by a command run as the job, with hooks and fsmonitor off. A filter
the repository's configuration names still runs there, because a file kept in Git LFS is written
by one; it runs where the job runs, without the worker's credentials.

EVERYTHING HERE IS PLANTED FOR REAL: real hooks and a real configuration, in the real git
directory of a real job, with a control that shows each of them live for the old calls. The
programs only write down that they ran and whether the worker's forge token was in their
environment. The container box runs its commands through a stand-in `docker`
(`a_box_without_a_daemon`), in the host clone and without the worker's environment.
"""

from __future__ import annotations

import hashlib
import http.server
import os
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from beeverforge import gitpin
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.container import ContainerSandbox, _materialize_workspace
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from tests import the_git_bed
from tests.a_box_without_a_daemon import BOX_NAME, a_docker_that_runs_here
from tests.test_744_a_platform_credential_never_asks_the_operators_helper import _serve
from tests.test_744_every_credentialed_host_call_clears_the_helper import _backend

git_bed = the_git_bed.git_bed

BRANCH = "beeverforge/1"
#: What only the worker may hold: the forge's token, under the name its environment has it.
TOKEN = "the-workers-forge-token"
HOOKS = ("reference-transaction", "post-checkout", "post-rewrite", "pre-rebase", "post-merge",
         "post-index-change", "post-commit", "pre-auto-gc")
#: The text file both sides change, far enough apart to merge without a driver.
LINES = [f"line {n}\n" for n in range(1, 31)]
#: A text no version of which packs small, so the forge sends a change of it as a difference.
LONG = [hashlib.sha256(bytes([n])).hexdigest() + "\n" for n in range(200)]


def _git(where: Path, *args: str, check: bool = True) -> str:
    """The test's own git, with hooks off so that setup and questions fire none."""
    done = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=", "-C",
                           str(where), *args], capture_output=True, text=True, check=False)
    if check:
        assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip()


def _commit(where: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        (where / name).write_text(text)
    _git(where, "add", "-A")
    _git(where, "commit", "-qm", message)
    return _git(where, "rev-parse", "HEAD")


class Job(NamedTuple):
    box: object
    ws: Workspace
    files: Path      # the workspace, where this process sees it
    git_dir: Path    # the common git directory the job can write
    forge: Path
    decoy: Path
    root: Path
    said: Path | None  # what docker was asked, on the container box


@pytest.fixture(params=["worktree", "container"])
def job(request, tmp_path, monkeypatch, git_bed):
    """A job of each box with one commit of its own, on a forge whose `main` has moved since."""
    monkeypatch.setenv("BEEVERFORGE_FORGE_TOKEN", TOKEN)
    side = the_git_bed.a_hosted_door(git_bed, tmp_path / "forge-side")
    forge, seed, cache = side / "forge.git", side / "seed", side / "myapp"
    _git(seed, "switch", "-q", "main")
    _commit(seed, {"shared.txt": "".join(LINES)}, "a file both sides will change")
    _git(seed, "push", "-q", str(forge), "main")
    _git(cache, "pull", "-q", str(forge), "main")
    decoy = the_git_bed.a_hosted_door(git_bed, tmp_path / "decoy-side") / "forge.git"
    said = None
    if request.param == "worktree":
        box = WorktreeSandbox(root=tmp_path / "boxes")
        ws = box.prepare(repo_path=cache, base_branch="main", branch=BRANCH,
                         remote_url=str(forge))
        files, git_dir = Path(ws.path), cache / ".git"
    else:
        files = tmp_path / "host-clone"
        _materialize_workspace(repo_path=cache, host_clone=files, base_branch="main",
                               branch=BRANCH, checkout_existing=False, remote_url=str(forge))
        box = ContainerSandbox(image="unused")
        box._container, box._host_clone, box._repo_path = BOX_NAME, files, cache
        git_dir = files / ".git"
        ws = Workspace(path=Path("/workspace"), host_path=files, branch=BRANCH,
                       base_branch="main", lease="")
    _commit(files, {"job.py": "JOB = 1\n", "shared.txt": "".join([*LINES[:-1], "the job's\n"])},
            "the job's work")
    if request.param == "worktree":
        yield Job(box, ws, files, git_dir, forge, decoy, tmp_path, said)
        return
    with a_docker_that_runs_here(tmp_path, files) as said:
        yield Job(box, ws, files, git_dir, forge, decoy, tmp_path, said)


def _the_base_moves(job: Job, files: dict[str, str] | None = None) -> str:
    seed = job.forge.parent / "seed"
    tip = _commit(seed, files or {"newer.txt": "newer\n",
                                  "shared.txt": "".join(["the base's\n", *LINES[1:]])}, "newer")
    _git(seed, "push", "-q", str(job.forge), "main")
    return tip


#: Where a job writes the configuration: the repository's own, or, on the worktree box where it
#: runs as the worker's user, that user's.
PLACES = ("the repository's", "the worker's user's")


def _plant(job: Job, monkeypatch, place: str = PLACES[0]) -> Path:
    """Everything a job can leave behind that names a program or an address, each program writing
    its name and the worker's token, if it can see it. Answers the record."""
    ran = job.root / "ran"
    ran.write_text("")
    scripts = job.root / "planted"
    scripts.mkdir()

    def program(where: Path, name: str, then: str = "exit 0") -> Path:
        where.mkdir(parents=True, exist_ok=True)
        script = where / name
        script.write_text(f"#!/bin/sh\necho \"{name}:$BEEVERFORGE_FORGE_TOKEN\" >> '{ran}'\n"
                          f"{then}\n")
        script.chmod(0o755)
        return script

    config = job.git_dir / "config"
    if place != PLACES[0]:
        config = scripts / "user-config"
        config.write_text(f"[include]\n\tpath = {os.environ['GIT_CONFIG_GLOBAL']}\n")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    for hook in HOOKS:
        program(job.git_dir / "hooks", hook)
        program(scripts / "hooks", hook)
    for key, value in {
            f"url.{job.decoy}.insteadOf": str(job.forge),
            "core.hooksPath": scripts / "hooks",
            "core.fsmonitor": program(scripts, "fsmonitor", "exit 1"),
            "core.sshCommand": program(scripts, "ssh-command", "exit 1"),
            "diff.external": program(scripts, "external-diff"),
            "filter.planted.clean": program(scripts, "clean", "cat"),
            "filter.planted.smudge": program(scripts, "smudge", "cat"),
            "merge.planted.driver": program(scripts, "merge-driver", "exit 1"),
            "core.attributesFile": scripts / "attributes",
    }.items():
        _git(job.files, "config", "--file", str(config), key, str(value))
    (scripts / "attributes").write_text("* filter=planted merge=planted\n")
    return ran


def _ran(record: Path) -> dict[str, set[str]]:
    """`{program: {the token it saw, or ""}}` of every planted program that ran."""
    seen: dict[str, set[str]] = {}
    for line in record.read_text().splitlines():
        name, _, token = line.partition(":")
        seen.setdefault(name, set()).add(token)
    return seen


def _the_job_is_untouched(job: Job, head: str) -> None:
    assert _git(job.files, "rev-parse", "HEAD", BRANCH).split() == [head, head]
    assert _git(job.files, "symbolic-ref", "HEAD") == f"refs/heads/{BRANCH}"
    assert "rebas" not in _git(job.files, "status")


# ── the control ─────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("place", PLACES)
def test_what_the_job_wrote_is_live_for_the_calls_the_rebase_used_to_make(job, monkeypatch, place):
    """Without this the proofs below prove nothing: the old fetch takes the decoy's `main`, and
    the old rebase runs the hooks and every program the configuration names, with the token."""
    _the_base_moves(job)
    ran = _plant(job, monkeypatch, place)

    old = subprocess.run(gitpin.argv(["-C", str(job.files), "fetch", "--", str(job.forge),
                                      "main"]), capture_output=True, text=True, check=False)
    assert old.returncode == 0, old.stderr
    assert _git(job.files, "rev-parse", "FETCH_HEAD") == _git(job.decoy, "rev-parse", "main")
    _git(job.files, "fetch", "-q", str(job.forge.parent / "seed"), "main")
    subprocess.run(["git", "-C", str(job.files), "rebase", "FETCH_HEAD"], capture_output=True,
                   check=False)

    seen = _ran(ran)
    assert {"reference-transaction", "post-checkout", "fsmonitor", "smudge",
            "merge-driver"} <= set(seen), seen
    assert all(tokens == {TOKEN} for tokens in seen.values()), seen


# ── the rebase ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("place", PLACES)
def test_the_rebase_takes_the_forges_base_and_runs_nothing_the_job_planted(job, monkeypatch,
                                                                           place):
    base = _the_base_moves(job)
    ran = _plant(job, monkeypatch, place)

    assert job.box.rebase_onto_base(workspace=job.ws, base="main",
                                    remote_url=str(job.forge)) == "rebased"

    # a filter runs where the job runs, to write the files: without the worker's credentials
    seen = _ran(ran)
    assert set(seen) <= {"clean", "smudge"}, f"planted programs ran: {sorted(seen)}"
    assert all(tokens == {""} for tokens in seen.values()), "a filter was handed the token"
    assert _git(job.files, "rev-parse", f"{BRANCH}~1") == base, "not the forge's base"
    assert _git(job.files, "symbolic-ref", "HEAD") == f"refs/heads/{BRANCH}"
    assert (job.files / "newer.txt").read_text() == "newer\n"
    assert (job.files / "job.py").read_text() == "JOB = 1\n"
    merged = "".join(["the base's\n", *LINES[1:-1], "the job's\n"])
    assert (job.files / "shared.txt").read_text() == merged
    assert _git(job.files, "status", "--porcelain") == ""
    assert _git(job.files, "log", "-1", "--format=%s by %an") == "the job's work by " + _git(
        job.files, "log", "-1", "--format=%an", "ORIG_HEAD")

    # and the job's repository holds the commits whole: the push that follows sends them
    job.box.publish_branch(workspace=job.ws, remote_url=str(job.forge))
    assert _git(job.forge, "rev-parse", BRANCH) == _git(job.files, "rev-parse", "HEAD")
    _git(job.forge, "fsck", "--connectivity-only", BRANCH)


class _Listens(http.server.BaseHTTPRequestHandler):
    """Writes down what it was asked, and the credential it was shown, and refuses."""

    asked: list[str]

    def do_GET(self) -> None:
        self.asked.append(f"{self.path} {self.headers.get('Authorization') or ''}")
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="forge"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args) -> None:
        return


@pytest.fixture
def forge_and_thief(tmp_path, monkeypatch):
    """Two loopback https servers: the forge, and the address a job rewrites it to."""
    servers = {}
    for who in ("forge", "thief"):
        (tmp_path / who).mkdir()
        handler = type(who, (_Listens,), {"asked": []})
        serving = _serve(handler, tmp_path / who, monkeypatch)
        servers[who] = (next(serving), handler.asked, serving)
    monkeypatch.setenv("GIT_SSL_NO_VERIFY", "1")  # each server has a certificate of its own
    yield servers
    for _, _, serving in servers.values():
        next(serving, None)


def test_the_credential_goes_to_the_forge_whatever_the_job_rewrote(job, forge_and_thief):
    """`https://` is enough to match every forge URL, so a job needs to know nothing about this
    one: the whole URL, the token in it, becomes the path asked of the address it names."""
    (port, at_the_forge, _), (thief, at_the_thief, _) = (forge_and_thief["forge"],
                                                         forge_and_thief["thief"])
    url = f"https://x-access-token:{TOKEN}@127.0.0.1:{port}/o/r.git"
    _git(job.files, "config", f"url.https://127.0.0.1:{thief}/.insteadOf", "https://")

    subprocess.run(gitpin.argv(["-C", str(job.files), "fetch", "--", url, "main"]),
                   capture_output=True, check=False)
    assert any(TOKEN in asked for asked in at_the_thief), "the control: the rewrite is not live"
    at_the_thief.clear()

    with pytest.raises(RuntimeError, match="Authentication failed") as refused:
        job.box.rebase_onto_base(workspace=job.ws, base="main", remote_url=url)

    assert at_the_thief == [], "the job's address was asked"
    assert any("Basic" in asked for asked in at_the_forge), "the forge was never asked"
    assert TOKEN not in str(refused.value)


def test_a_helper_the_deployment_set_is_not_asked_for_the_forges_credential(
        job, forge_and_thief, monkeypatch):
    """Set through the environment, a helper outlives the configuration files that are not read."""
    asked = job.root / "helper-asked"
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "credential.helper")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"!f() {{ echo \"$1\" >> '{asked}'; }}; f")
    url = f"https://x-access-token:{TOKEN}@127.0.0.1:{forge_and_thief['forge'][0]}/o/r.git"

    with pytest.raises(RuntimeError, match="Authentication failed"):
        job.box.rebase_onto_base(workspace=job.ws, base="main", remote_url=url)

    assert not asked.exists(), asked.read_text()


def test_a_branch_already_on_the_base_is_left_alone(job, monkeypatch):
    _plant(job, monkeypatch)
    head = _git(job.files, "rev-parse", "HEAD")

    assert job.box.rebase_onto_base(workspace=job.ws, base="main",
                                    remote_url=str(job.forge)) == "up_to_date"

    _the_job_is_untouched(job, head)


def test_a_conflict_leaves_the_workspace_as_it_was(job):
    _the_base_moves(job, {"job.py": "JOB = 'somebody else’s'\n"})
    head = _git(job.files, "rev-parse", "HEAD")

    assert job.box.rebase_onto_base(workspace=job.ws, base="main",
                                    remote_url=str(job.forge)) == "conflict"

    _the_job_is_untouched(job, head)
    assert _git(job.files, "status", "--porcelain") == ""


# ── the half the box runs ───────────────────────────────────────────────────────────────────────

def test_a_filter_the_repository_names_still_writes_the_files(job):
    """A project on Git LFS: the blob holds one text, the working tree the filter's. The host's
    replay runs no filter and keeps the blob; the box's half writes the file through it."""
    _git(job.files, "config", "filter.shout.smudge", "tr a-z A-Z")
    _git(job.files, "config", "filter.shout.clean", "tr A-Z a-z")
    _the_base_moves(job, {".gitattributes": "*.big filter=shout\n", "asset.big": "quiet\n"})

    assert job.box.rebase_onto_base(workspace=job.ws, base="main",
                                    remote_url=str(job.forge)) == "rebased"

    assert (job.files / "asset.big").read_text() == "QUIET\n"
    assert _git(job.files, "cat-file", "-p", "HEAD:asset.big") == "quiet"
    assert _git(job.files, "status", "--porcelain") == ""


def test_a_file_only_touched_since_the_commit_is_not_a_change(job):
    """A gate that rewrites a file with the bytes it had leaves the index's recorded time stale."""
    _the_base_moves(job)
    for name in ("shared.txt", "README.md"):
        os.utime(job.files / name, (1_000_000_000, 1_000_000_000))

    assert job.box.rebase_onto_base(workspace=job.ws, base="main",
                                    remote_url=str(job.forge)) == "rebased"


@pytest.mark.parametrize("hidden_by", [{"diff.external": "true", "diff.trustExitCode": "true"},
                                       {"diff.planted.textconv": "echo the same #"}],
                         ids=["an-external-diff", "a-textconv"])
def test_a_change_that_is_not_committed_refuses_the_rebase_by_name(job, hidden_by):
    """Whatever the job named to say that nothing changed, which git 2.49 and later ask."""
    _the_base_moves(job)
    head = _git(job.files, "rev-parse", "HEAD")
    (job.files / "README.md").write_text("changed by a gate\n")
    attributes = job.files / _git(job.files, "rev-parse", "--git-path", "info/attributes")
    attributes.parent.mkdir(exist_ok=True)
    attributes.write_text("* diff=planted\n")
    for key, value in hidden_by.items():
        _git(job.files, "config", key, value)

    with pytest.raises(RuntimeError) as refused:
        job.box.rebase_onto_base(workspace=job.ws, base="main", remote_url=str(job.forge))

    said = str(refused.value)
    assert said.startswith("rebase failed:") and "not committed" in said and "README.md" in said
    _the_job_is_untouched(job, head)
    assert (job.files / "README.md").read_text() == "changed by a gate\n"


def test_a_file_git_does_not_track_is_never_overwritten(job):
    _the_base_moves(job)
    head = _git(job.files, "rev-parse", "HEAD")
    (job.files / "newer.txt").write_text("left by a gate\n")

    with pytest.raises(RuntimeError, match=r"rebase failed: .*newer\.txt"):
        job.box.rebase_onto_base(workspace=job.ws, base="main", remote_url=str(job.forge))

    _the_job_is_untouched(job, head)
    assert (job.files / "newer.txt").read_text() == "left by a gate\n"


def test_a_workspace_off_its_branch_is_refused_and_never_called_rebased(job):
    """The push sends the job's branch by name. With HEAD elsewhere the box moves HEAD and the
    branch stays behind, so "rebased" would validate one commit and push another."""
    _the_base_moves(job)
    _git(job.files, "checkout", "-q", "--detach")
    head = _git(job.files, "rev-parse", "HEAD")

    with pytest.raises(RuntimeError, match="rebase failed: .*run the job again"):
        job.box.rebase_onto_base(workspace=job.ws, base="main", remote_url=str(job.forge))

    assert _git(job.files, "rev-parse", "HEAD", BRANCH).split() == [head, head]
    assert not (job.files / "newer.txt").exists(), "the workspace was moved before the refusal"


def test_a_box_that_says_it_moved_the_workspace_and_did_not_is_not_believed(job, monkeypatch):
    """The box's answer comes from where the job ran. The host reads the branch itself."""
    _the_base_moves(job)
    head = _git(job.files, "rev-parse", "HEAD")
    monkeypatch.setattr(job.box, "run", lambda **_: (0, ""))

    with pytest.raises(RuntimeError, match="rebase failed: .*not at the commit it was rebased to"):
        job.box.rebase_onto_base(workspace=job.ws, base="main", remote_url=str(job.forge))

    _the_job_is_untouched(job, head)


# ── each box's own ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("job", ["container"], indirect=True)
def test_the_container_is_frozen_for_the_hosts_half_and_no_host_git_starts_in_the_clone(
        job, monkeypatch):
    """The trace is the host's alone: the box's commands start without the worker's environment."""
    _the_base_moves(job)
    trace = job.root / "trace"
    monkeypatch.setenv("GIT_TRACE", str(trace))
    monkeypatch.setenv("GIT_TRACE_SETUP", str(trace))

    assert job.box.rebase_onto_base(workspace=job.ws, base="main",
                                    remote_url=str(job.forge)) == "rebased"

    monkeypatch.delenv("GIT_TRACE")
    monkeypatch.delenv("GIT_TRACE_SETUP")
    asked = [line.split()[0] for line in job.said.read_text().splitlines()]
    assert asked == ["pause", "unpause", "exec"]
    roots = [line for line in trace.read_text().splitlines()
             if "setup: git_dir" in line or "setup: worktree" in line]
    assert roots, "git traced nothing"
    for where in (job.files, job.files.resolve()):
        assert not [line for line in roots if str(where) in line]


@pytest.mark.parametrize("job", ["container"], indirect=True)
def test_a_box_that_cannot_be_frozen_is_not_rebased(job, monkeypatch):
    _the_base_moves(job)
    head = _git(job.files, "rev-parse", "HEAD")
    monkeypatch.setattr(job.box, "_docker", lambda *a: (1, "refused"))

    with pytest.raises(RuntimeError, match="^rebase failed: could not freeze the box"):
        job.box.rebase_onto_base(workspace=job.ws, base="main", remote_url=str(job.forge))

    _the_job_is_untouched(job, head)


@pytest.mark.parametrize("job", ["worktree"], indirect=True)
def test_with_no_forge_url_the_base_is_read_from_the_origin_the_job_started_with(job):
    base = _the_base_moves(job)
    _git(job.files, "config", "remote.origin.url", str(job.decoy))

    assert job.box.rebase_onto_base(workspace=job.ws, base="main") == "rebased"

    assert _git(job.files, "rev-parse", f"{BRANCH}~1") == base


def test_the_hosts_repository_goes_when_the_rebase_is_done(job, tmp_path, monkeypatch):
    import tempfile

    own = tmp_path / "own-tmp"
    own.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(own))
    _the_base_moves(job)

    assert job.box.rebase_onto_base(workspace=job.ws, base="main",
                                    remote_url=str(job.forge)) == "rebased"

    assert list(own.iterdir()) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes into a read-only directory")
def test_objects_the_host_cannot_write_refuse_the_rebase_by_name(job):
    _the_base_moves(job)
    head = _git(job.files, "rev-parse", "HEAD")
    shut = [job.git_dir / "objects" / "pack", job.git_dir / "objects"]
    for directory in shut:
        directory.chmod(0o555)
    try:
        with pytest.raises(RuntimeError) as refused:
            job.box.rebase_onto_base(workspace=job.ws, base="main", remote_url=str(job.forge))
    finally:
        for directory in reversed(shut):
            directory.chmod(0o755)

    said = str(refused.value)
    assert said.startswith("rebase failed: could not write the replayed commits")
    assert str(job.git_dir) in said and "check that the host can write there" in said
    _the_job_is_untouched(job, head)


# ── a repository a person cloned short ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("whole", [True, False], ids=["as-cloned", "its-boundary-lost"])
def test_a_shallow_clone_is_rebased_and_one_that_lost_its_boundary_says_so(tmp_path, git_bed,
                                                                           whole):
    """`git clone --depth 1`, registered by path: history stops where `.git/shallow` says."""
    side = the_git_bed.a_hosted_door(git_bed, tmp_path / "side")
    forge, seed, short = side / "forge.git", side / "seed", tmp_path / "short"
    _git(seed, "switch", "-q", "main")
    _commit(seed, {"second.txt": "2\n"}, "a second commit")
    _git(seed, "push", "-q", str(forge), "main")
    subprocess.run(["git", "clone", "-q", "--depth", "1", forge.as_uri(), str(short)], check=True,
                   capture_output=True)
    box = WorktreeSandbox(root=tmp_path / "boxes")
    ws = box.prepare(repo_path=short, base_branch="main", branch=BRANCH)
    _commit(Path(ws.path), {"job.py": "JOB = 1\n"}, "the job's work")
    moved = _commit(seed, {"third.txt": "3\n"}, "a third commit")
    _git(seed, "push", "-q", str(forge), "main")

    if not whole:
        (short / ".git" / "shallow").unlink()
        with pytest.raises(RuntimeError, match="^rebase failed: "):
            box.rebase_onto_base(workspace=ws, base="main", remote_url=str(forge))
        return
    assert box.rebase_onto_base(workspace=ws, base="main", remote_url=str(forge)) == "rebased"
    assert _git(Path(ws.path), "rev-parse", "HEAD~1") == moved


class Partial(NamedTuple):
    box: WorktreeSandbox
    ws: Workspace
    repo: Path   # the person's partial clone
    forge: Path
    moved: str   # the base's new tip


@pytest.fixture
def partial(tmp_path, git_bed) -> Partial:
    """A job on a `git clone --filter=blob:none`, which was never sent the two files as they were
    before either side changed them. The forge sends the base's `long.txt` as a difference from
    that version, so the FETCH misses it; `short.txt` is under the 50 bytes git sends whole, so
    only the REPLAY, merging the two sides, does."""
    side = the_git_bed.a_hosted_door(git_bed, tmp_path / "side")
    forge, seed, repo = side / "forge.git", side / "seed", tmp_path / "partial"
    _git(seed, "switch", "-q", "main")
    _commit(seed, {"long.txt": "".join(LONG), "short.txt": "a\nb\nc\nd\ne\n"}, "two files")
    _git(seed, "switch", "-q", "-c", BRANCH)
    _commit(seed, {"long.txt": "".join([*LONG[:-1], "the job's\n"]),
                   "short.txt": "a\nb\nc\nd\njob\n"}, "the job's work")
    _git(seed, "push", "-q", str(forge), "main", BRANCH)
    for key in ("uploadpack.allowFilter", "uploadpack.allowAnySHA1InWant"):
        _git(forge, "config", key, "true")
    subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", forge.as_uri(),
                    str(repo)], check=True, capture_output=True)
    box = WorktreeSandbox(root=tmp_path / "boxes")
    ws = box.prepare(repo_path=repo, base_branch="main", branch=BRANCH, checkout_existing=True)
    _git(seed, "switch", "-q", "main")
    moved = _commit(seed, {"long.txt": "".join(["the base's\n", *LONG[1:]]),
                           "short.txt": "base\nb\nc\nd\ne\n"}, "the base's")
    _git(seed, "push", "-q", str(forge), "main")
    return Partial(box, ws, repo, forge, moved)


def _both_sides_are_in(partial: Partial) -> None:
    files = Path(partial.ws.path)
    assert _git(files, "rev-parse", "HEAD~1") == partial.moved
    assert (files / "long.txt").read_text().splitlines(keepends=True) == [
        "the base's\n", *LONG[1:-1], "the job's\n"]
    assert (files / "short.txt").read_text() == "base\nb\nc\nd\njob\n"


def test_a_partial_clone_is_rebased_over_a_version_it_never_received(partial):
    assert partial.box.rebase_onto_base(workspace=partial.ws, base="main",
                                        remote_url=partial.forge.as_uri()) == "rebased"
    _both_sides_are_in(partial)


def test_what_a_partial_clone_misses_is_asked_for_with_the_credential_in_no_file(
        partial, tmp_path, monkeypatch):
    """Git asks for a missing version by itself, from an address its configuration names. In a
    file, the forge's token would be there for a job's process of the same user to read for as
    long as the rebase takes. A real https forge, which looks at each request it is sent."""
    import tempfile

    own = tmp_path / "own-tmp"
    own.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(own))
    helper = tmp_path / "helper-asked"
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "credential.helper")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"!f() {{ echo \"$1\" >> '{helper}'; }}; f")
    packs, in_a_file = [], set()

    class Forge(_backend(partial.forge.parent)):
        def do_POST(self) -> None:
            packs.append(self.path)
            for path in (*own.rglob("*"), *(partial.repo / ".git").rglob("*")):
                if path.is_file() and TOKEN.encode() in path.read_bytes():
                    in_a_file.add(path.name)
            super().do_POST()

    for port in _serve(Forge, tmp_path, monkeypatch):
        url = f"https://x-access-token:{TOKEN}@127.0.0.1:{port}/forge.git"
        assert partial.box.rebase_onto_base(workspace=partial.ws, base="main",
                                            remote_url=url) == "rebased"

    _both_sides_are_in(partial)
    assert len(packs) >= 3, f"the base, then what each half missed: {packs}"
    assert in_a_file == set(), f"the forge's token was written down: {in_a_file}"
    assert not helper.exists(), helper.read_text()
