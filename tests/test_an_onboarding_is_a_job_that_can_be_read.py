"""An onboarding leaves a record of where it is, read while it runs and after it is gone (#215).

How far a run of hours had got was lines on the terminal that started it. Real here: the record's
file, its lock, a process that is killed, and the repositories and clones of the run that is
onboarded end to end. The forge, the box's proof and the context half are stood in for.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading

import pytest
import test_onboard_proposes_a_measured_setup as measured

from beeverforge.onboarding import job
from beeverforge.onboarding import onboard as ob
from beeverforge.util.filelock import FileLock

wired = measured.wired


@pytest.fixture(autouse=True)
def _logs(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))


def _job(run: str = "r1", **over) -> job.Job:
    return job.Job(measured._project(), run, **{
        "repos": ["acme/api", "acme/web"], "steps": ob.STEPS, "context": True, **over})


def _states(said: dict, repo: str) -> dict[str, str]:
    row = next(r for r in said["repos"] if r["repo"] == repo)
    return {"": row["state"], **{s["step"]: s["state"] for s in row["steps"]}}


def _onboard(monkeypatch, source, **over) -> dict:
    monkeypatch.setattr(ob, "onboard_source_repo", source)
    return ob.onboard_the_product(measured._project(), **{
        "repos": ["acme/api", "acme/web"], "skip_context": True,
        "create_context": lambda _name: None, **over})


def _fine(_project, repo, **_kw):
    return ob.RepoOutcome(repo=repo, ok=True, proof="proven", pr=f"https://forge/{repo}/1")


# ── while it runs ───────────────────────────────────────────────────────────────────────────────

def test_a_repository_s_steps_are_read_while_it_is_onboarded(wired, monkeypatch, tmp_path):
    """The real walk of one repository, read from outside at the moment its box is proven."""
    wired[0].update({"acme/api": measured._origin(tmp_path, "api"),
                     "acme/gone": tmp_path / "gone.git"})
    seen: list[dict] = []
    prove = ob._prove_in_box

    def proving(*a, **kw):
        seen.append(job.read_record(measured._project()))
        return prove(*a, **kw)

    monkeypatch.setattr(ob, "_prove_in_box", proving)
    document = ob.onboard_the_product(
        measured._project(), repos=["acme/api", "acme/gone"], skip_context=True,
        create_context=lambda _name: None)

    at = seen[0]
    assert at["state"] == "running" and at["id"] == document["run"]
    assert at["doing"] == "acme/api: proving the box on its own manifest"
    assert _states(at, "acme/api") == {
        "": "running", "read": "done", "manifest": "done", "proof": "running", "map": "waiting",
        "pull_request": "waiting"}
    assert set(_states(at, "acme/gone").values()) == {"waiting"}


def test_a_preview_in_course_is_the_step_that_is_running(monkeypatch):
    """Its proposal asks the forge, and while it did the status still said `pull_request` was
    running. What ran before it says what it came to, a failed proof included."""
    from beeverforge.onboarding import preview_propose

    seen: list[dict] = []

    def declared(_project, repo, **_kw):
        return ob.RepoOutcome(repo=repo, proof="failed", manifest_already_there=True,
                              detail="its box is not proven")

    def open_preview(project, _repo):
        seen.append(job.read_record(project))
        return preview_propose.Outcome(ok=True, url="https://forge/acme/api/2")

    _onboard(monkeypatch, declared, repos=["acme/api"], with_preview=True,
             open_preview=open_preview)

    at = _states(seen[0], "acme/api")
    assert [s for s, state in at.items() if state == "running"] == ["", "preview"], at
    assert at["proof"] == "failed", at


def test_the_context_is_part_of_what_is_waited_for(monkeypatch):
    seen: list[dict] = []

    def context(project, **_kw):
        seen.append(job.read_record(project))
        return ob.ContextOutcome(docs_repo="acme/ctx", ok=True, pr="https://forge/ctx/1")

    monkeypatch.setattr(ob, "onboard_product_context", context)
    monkeypatch.setattr(ob, "_a_context_repository_for", lambda p, *_a: (p, False, ""))
    _onboard(monkeypatch, _fine, skip_context=False)

    assert seen[0]["context"]["state"] == "running"
    assert job.read_record(measured._project())["context"] == {
        "repo": "acme/ctx", "state": "done", "pr": "https://forge/ctx/1", "steps": []}


# ── after it ────────────────────────────────────────────────────────────────────────────────────

def test_a_run_that_ended_says_each_repository_and_its_last_word(monkeypatch):
    def source(project, repo, **kw):
        return _fine(project, repo) if repo == "acme/api" else ob.RepoOutcome(
            repo=repo, detail="could not clone acme/web: no such repository")

    document = _onboard(monkeypatch, source)
    said = job.read_record(measured._project(), document["run"])

    assert said["state"] == "failed" and said["ended"] and said["doing"] == ""
    assert said["detail"] == document["detail"]
    assert _states(said, "acme/api")[""] == "done" and _states(said, "acme/web") == {
        "": "failed", "read": "failed", "manifest": "skipped", "proof": "skipped",
        "map": "skipped", "pull_request": "skipped"}
    assert [r["pr"] for r in said["repos"]] == ["https://forge/acme/api/1", ""]


def test_a_run_the_worker_gave_up_is_stopped_with_what_had_ended(monkeypatch):
    gone = threading.Event()

    def source(project, repo, **_kw):
        gone.set()
        return _fine(project, repo)

    document = _onboard(monkeypatch, source, abandoned=gone)
    said = job.read_record(measured._project())

    assert said["state"] == "stopped" and said["detail"] == document["detail"]
    assert [r["state"] for r in said["repos"]] == ["done", "waiting"]


@pytest.mark.parametrize("raised,state", [(TypeError, "failed"), (KeyboardInterrupt, "stopped")])
def test_a_run_that_raised_is_not_left_running(monkeypatch, raised, state):
    def source(_project, repo, *, stream, **_kw):
        stream("step", "read")
        stream("start", f"{repo}: cloning")
        raise raised("no")

    with pytest.raises(raised):
        _onboard(monkeypatch, source)

    said = job.read_record(measured._project())
    assert said["state"] == state
    assert said["detail"] == f"it ended on {raised.__name__}, at: acme/api: cloning"
    at = _states(said, "acme/api")
    assert (at[""], at["read"], at["manifest"]) == (state, state, "waiting"), "it is still running"
    assert set(_states(said, "acme/web").values()) == {"waiting"}


def test_a_run_whose_process_was_killed_is_read_as_stopped(tmp_path):
    """It cannot write its own end. The kernel lets its lock go, and the reader sees that."""
    child = subprocess.Popen([sys.executable, "-c", (
        "import sys, time\n"
        "sys.path[:0] = sys.argv[1:]\n"
        "import test_onboard_proposes_a_measured_setup as measured\n"
        "from beeverforge.onboarding import job\n"
        "with job.Job(measured._project(), 'r1', repos=['acme/api'], steps=('read',),\n"
        "             context=False).running() as run:\n"
        "    run.at('acme/api', 'read')\n"
        "    run.doing('acme/api: cloning')\n"
        "    print('up', flush=True)\n"
        "    time.sleep(600)\n"), *[p for p in sys.path if p]], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "up"
        assert job.read_record(measured._project())["state"] == "running"
    finally:
        child.send_signal(signal.SIGKILL)
        child.wait(timeout=30)

    said = job.read_record(measured._project())
    assert said["state"] == "stopped" and said["ended"] == said["updated"]
    assert _states(said, "acme/api") == {"": "stopped", "read": "stopped"}
    assert "at: acme/api: cloning" in said["detail"] and "Ask for the onboarding again" in (
        said["detail"])


def test_an_onboarding_the_worker_refused_has_a_record_too():
    document = ob.not_started(measured._project(), "the box is unknown")

    said = job.read_record(measured._project(), document["run"])
    assert said["state"] == "failed" and "it did not start: the box is unknown" in said["detail"]


# ── the records ─────────────────────────────────────────────────────────────────────────────────

def test_the_latest_run_is_read_and_an_older_one_by_its_id():
    for run in ("r1", "r2"):
        with _job(run).running() as one:
            one.end(job.DONE, run)

    assert job.read_record(measured._project())["detail"] == "r2"
    assert job.read_record(measured._project(), "r1")["detail"] == "r1"
    assert job.read_record(measured._project(), "../r1") is None


def test_the_oldest_records_are_removed_and_a_run_in_course_never_is(monkeypatch):
    monkeypatch.setattr(job, "KEPT", 3)
    with _job("first").running():
        for n in range(6):
            with _job(f"r{n}").running() as one:
                one.end(job.DONE, "")

        kept = {p.stem for p in job._folder(measured._project()).glob("*.json")}
        assert kept == {"first", "r3", "r4", "r5"}
        assert job.read_record(measured._project(), "first")["state"] == "running"
    assert not list(job._folder(measured._project()).glob("r0*")), "its lock file stayed"


def test_an_old_record_that_cannot_be_removed_never_stops_the_onboarding(monkeypatch, caplog):
    """A folder where a record should be: removing it as a file is refused, on any system."""
    monkeypatch.setattr(job, "KEPT", 1)
    stuck = job._folder(measured._project()) / "stuck.json"
    stuck.mkdir(parents=True)
    os.utime(stuck, (1, 1))

    document = _onboard(monkeypatch, _fine)

    assert document["ok"] and stuck.is_dir(), document["detail"]
    assert job.read_record(measured._project(), document["run"])["state"] == "done"
    assert "stuck.json could not be removed" in caplog.text


def test_a_record_that_cannot_be_written_never_stops_the_onboarding(monkeypatch, caplog):
    def full(*_a):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(job, "replace_atomically", full)

    document = _onboard(monkeypatch, _fine)

    assert document["ok"], document["detail"]
    assert caplog.text.count("the record of the onboarding") == 1, "it was said once for each write"


def test_a_run_with_no_lock_leaves_no_record_rather_than_a_false_one(monkeypatch, caplog):
    """Its lock is how a reader tells it is alive: without one it was read as stopped."""
    def refused(_self, timeout=None):
        raise OSError(37, "No locks available")

    seen = []
    with monkeypatch.context() as broken:
        broken.setattr(FileLock, "acquire", refused)

        def source(project, repo, **_kw):
            seen.append(job.read_record(project))
            return _fine(project, repo)

        document = _onboard(broken, source)

    assert document["ok"] and seen == [None, None], seen
    assert caplog.text.count("has no record: its lock could not be taken") == 1
