"""A tracker write that fails on the forge's rate limit is queued, then applied after `reset_at`
(#699) — in order, at most once, and with the newest state per ticket winning.

The clock is injected and the tracker is a fake: nothing here waits or touches a forge.
"""

from __future__ import annotations

import logging
import threading
from types import SimpleNamespace

import pytest

from beeverforge.adapters.rate_limit import RateLimited
from beeverforge.adapters.tracker import deferred
from beeverforge.adapters.tracker.deferred import DeferringTracker
from beeverforge.contracts import JobState
from beeverforge.locks import lock_for

RESET = 1_000.0


class _Clock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class _Forge:
    """A tracker whose writes raise `RateLimited` until `limited` is cleared."""

    def __init__(self) -> None:
        self.limited = True
        self.applied: list[tuple] = []
        self.current: dict[str, list[str]] = {}

    def _write(self, *call) -> None:
        if self.limited:
            raise RateLimited("API rate limit exceeded", reset_at=RESET)
        self.applied.append(call)

    def set_state(self, ref, state, reason=None, *, needs_person=None):
        self._write("state", ref, state, needs_person)
        return True

    def comment(self, ref, body):
        self._write("comment", ref, body)

    def add_label(self, ref, label):
        self._write("add_label", ref, label)

    def remove_label(self, ref, label):
        self._write("remove_label", ref, label)

    def set_assignees(self, ref, logins):
        self._write("assignees", ref, tuple(logins))
        self.current[ref] = list(logins)

    def assignees(self, ref):
        return list(self.current.get(ref, ["someone"]))


def _tracker(tmp_path=None):
    forge, clock = _Forge(), _Clock()
    path = (tmp_path / "queue.json") if tmp_path else None
    return forge, clock, DeferringTracker(forge, clock=clock, path=path)


def test_a_queue_lock_that_cannot_be_had_leaves_this_copy_to_work_alone(tmp_path, monkeypatch,
                                                                         caplog):
    """The fallback promised by `_held`: when another writer holds the queue lock past the wait,
    this copy works on its own copy — it does not raise while releasing a lock it never took."""
    forge, clock, t = _tracker(tmp_path)
    path = tmp_path / "queue.json"
    held = lock_for(path.with_suffix(".lock"), key=f"deferred-tracker:{path}")
    ready, release = threading.Event(), threading.Event()
    monkeypatch.setattr(deferred, "QUEUE_LOCK_SECONDS", 0.05)

    def hold() -> None:
        with held.held(timeout=5):
            ready.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert ready.wait(5)
        t.comment("#1", "hello")
    finally:
        release.set()
        thread.join(5)

    assert "could not be taken" in caplog.text
    assert forge.applied == []


def test_a_failed_effect_is_queued_not_dropped_and_applied_after_reset():
    forge, clock, t = _tracker()
    assert t.set_state("#1", JobState.VALIDATING) is False
    t.comment("#1", "diagnosis")
    t.add_label("#1", "bot")
    t.set_assignees("#1", ["bot"])
    assert forge.applied == []
    forge.limited = False
    clock.now = RESET - 1
    t.flush()
    assert forge.applied == []  # not yet
    clock.now = RESET
    t.flush()
    assert [c[0] for c in forge.applied] == ["state", "comment", "add_label", "assignees"]


def test_each_effect_is_applied_at_most_once():
    forge, clock, t = _tracker()
    t.comment("#1", "hello")
    forge.limited = False
    clock.now = RESET
    t.flush()
    t.flush()
    assert forge.applied == [("comment", "#1", "hello")]


def test_only_the_newest_state_per_ticket_is_applied():
    forge, clock, t = _tracker()
    t.set_state("#1", JobState.PLANNING)
    t.set_state("#2", JobState.PLANNING)
    t.set_state("#1", JobState.IMPLEMENTING)
    t.set_state("#1", JobState.VALIDATING)
    forge.limited = False
    clock.now = RESET
    t.flush()
    assert forge.applied == [("state", "#2", JobState.PLANNING, None),
                             ("state", "#1", JobState.VALIDATING, None)]


def test_the_newest_label_operation_wins():
    forge, clock, t = _tracker()
    t.add_label("#1", "bot")
    t.remove_label("#1", "bot")
    forge.limited = False
    clock.now = RESET
    t.flush()
    assert forge.applied == [("remove_label", "#1", "bot")]


def test_a_write_after_the_reset_drains_the_queue_first_and_keeps_order():
    forge, clock, t = _tracker()
    t.comment("#1", "first")
    forge.limited = False
    clock.now = RESET
    t.comment("#1", "second")
    assert [c[2] for c in forge.applied] == ["first", "second"]


def test_still_limited_after_the_reset_keeps_the_entry_for_the_next_reset():
    forge, clock, t = _tracker()
    t.comment("#1", "x")
    clock.now = RESET
    t.flush()  # forge still limited
    assert forge.applied == []
    forge.limited = False
    clock.now = RESET + 1
    t.flush()
    assert len(forge.applied) == 1


def test_unrecorded_names_the_entry_and_a_later_line_says_when_it_was_recorded(caplog):
    forge, clock, t = _tracker()
    with caplog.at_level(logging.INFO):
        t.set_state("#7", JobState.VALIDATING)
        forge.limited = False
        clock.now = RESET + 5
        t.flush()
    unrecorded = [r.getMessage() for r in caplog.records
                  if "BEEVERFORGE_TICKET_STATE_UNRECORDED" in r.getMessage()]
    recorded = [r.getMessage() for r in caplog.records
                if "BEEVERFORGE_TICKET_STATE_RECORDED" in r.getMessage()]
    assert len(unrecorded) == 1 and len(recorded) == 1
    entry = unrecorded[0].split("entry=")[1].split()[0]
    assert f"entry={entry}" in recorded[0]
    assert f"at={RESET + 5}" in recorded[0]  # when it was recorded, by the injected clock


def test_the_queue_survives_a_restart(tmp_path):
    forge, clock, t = _tracker(tmp_path)
    t.comment("#1", "kept")
    t.set_state("#1", JobState.VALIDATING)

    again = DeferringTracker(forge, clock=clock, path=tmp_path / "queue.json")
    forge.limited = False
    clock.now = RESET
    again.flush()
    assert [c[0] for c in forge.applied] == ["comment", "state"]
    # and applied once: a third process finds nothing left
    third = DeferringTracker(forge, clock=clock, path=tmp_path / "queue.json")
    third.flush()
    assert len(forge.applied) == 2


def test_other_failures_still_raise_and_reads_pass_through():
    class Broken(_Forge):
        def comment(self, ref, body):
            raise RuntimeError("boom")

    t = DeferringTracker(Broken(), clock=_Clock())
    try:
        t.comment("#1", "x")
    except RuntimeError as exc:
        assert "boom" in str(exc)
    else:
        raise AssertionError("a non-rate-limit failure must propagate")
    assert t.assignees("#1") == ["someone"]


def test_a_write_for_a_ticket_with_entries_waiting_joins_behind_them():
    forge, clock, t = _tracker()
    t.comment("#1", "first")
    forge.limited = False  # the forge would take a write now, but "first" waits for its reset
    clock.now = RESET - 1
    t.comment("#1", "second")
    t.comment("#2", "other ticket")
    assert forge.applied == [("comment", "#2", "other ticket")]
    clock.now = RESET
    t.flush()
    assert [c[2] for c in forge.applied] == ["other ticket", "first", "second"]


def test_an_entry_that_fails_for_another_reason_is_dropped_and_the_next_applied(caplog):
    forge, clock, t = _tracker()
    t.comment("#1", "broken")
    t.comment("#1", "fine")
    forge.limited = False
    real = forge.comment

    def comment(ref, body):
        if body == "broken":
            raise RuntimeError("422 unprocessable")
        real(ref, body)

    forge.comment = comment
    clock.now = RESET
    with caplog.at_level(logging.ERROR):
        t.flush()
    assert forge.applied == [("comment", "#1", "fine")]
    assert t.pending == []
    assert any("BEEVERFORGE_QUEUED_EFFECT_DROPPED" in r.getMessage() for r in caplog.records)


# -- review of #708: one file shared by several trackers --

def test_two_trackers_on_one_path_lose_no_entry(tmp_path):
    forge, clock = _Forge(), _Clock()
    path = tmp_path / "queue.json"
    a = DeferringTracker(forge, clock=clock, path=path)
    b = DeferringTracker(forge, clock=clock, path=path)
    a.comment("#1", "from a")
    b.comment("#2", "from b")
    forge.limited = False
    clock.now = RESET
    DeferringTracker(forge, clock=clock, path=path).flush()
    assert sorted(c[2] for c in forge.applied) == ["from a", "from b"]


def test_an_entry_a_live_tracker_applied_is_not_applied_again_by_another(tmp_path):
    forge, clock = _Forge(), _Clock()
    path = tmp_path / "queue.json"
    a = DeferringTracker(forge, clock=clock, path=path)
    a.comment("#1", "once")
    b = DeferringTracker(forge, clock=clock, path=path)  # loaded a's entry
    forge.limited = False
    clock.now = RESET
    a.flush()
    b.flush()
    assert forge.applied == [("comment", "#1", "once")]


# -- review of #708: who drains --

def _built_runner(tmp_path, monkeypatch, forge, issue="#1"):
    from beeverforge import factory
    from beeverforge.contracts.project import Project

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                        lambda *a, **k: forge)
    monkeypatch.setattr("beeverforge.loader.load_manifest", lambda *a, **k: SimpleNamespace(
        environments={}, post_merge_deploy=None, base_branch="main", setup=[], validation={}))
    project = Project(name="someone", repo_path=str(tmp_path))
    return factory.build_runner(project, issue, sandbox="worktree", image="", review=False)


def test_a_runner_from_build_runner_queues_and_drains_when_its_job_ends(tmp_path, monkeypatch):
    forge, clock = _Forge(), _Clock()
    runner = _built_runner(tmp_path, monkeypatch, forge)
    assert isinstance(runner.tracker, DeferringTracker)
    runner.tracker._clock = clock
    runner.tracker.comment("#1", "late")
    assert [e["kind"] for e in runner.tracker.pending] == ["comment"]

    def get_ticket(ref):  # the reset passes while the job runs, and the job then fails
        forge.limited = False
        clock.now = RESET
        raise RuntimeError("no such ticket")

    forge.get_ticket = get_ticket
    with pytest.raises(RuntimeError):
        runner.run("#1")
    assert forge.applied == [("comment", "#1", "late")]
    assert runner.tracker.pending == []


def test_a_later_runner_drains_what_a_finished_job_left_when_it_starts(tmp_path, monkeypatch):
    forge, clock = _Forge(), _Clock()
    first = _built_runner(tmp_path, monkeypatch, forge, "#1")
    first.tracker._clock = clock
    first.tracker.comment("#1", "left behind")  # the job ends before the reset
    forge.limited = False
    clock.now = RESET
    second = _built_runner(tmp_path, monkeypatch, forge, "#2")
    second.tracker._clock = clock
    seen: list = []

    def get_ticket(ref):  # the first thing a job reads: what was applied by now?
        seen.extend(forge.applied)
        raise RuntimeError("no such ticket")

    forge.get_ticket = get_ticket
    with pytest.raises(RuntimeError):
        second.run("#2")
    assert seen == [("comment", "#1", "left behind")]


# -- second review of #708 (hcristia): the measured cases, each red on 82c8f06 --

@pytest.fixture(autouse=True)
def _no_card_record(monkeypatch, tmp_path):
    """No deployment store and no registered projects here: the card's record is one this module
    hands in, case by case."""
    from beeverforge.lifecycle import record

    def unrecordable():
        raise record.Unrecordable("no store in this test")

    monkeypatch.setattr(record, "keyed_sink", unrecordable)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "no-registry.json"))


def _a_card_runner(tmp_path, monkeypatch, forge, card="#1", *, tracker_repo="acme/api"):
    """`build_runner` for `card` of the product `acme`, whose default repository is `acme/api`
    (or `tracker_repo`), on the view the worker builds for it (`card_repo._runner_view`): a card
    of another repository of the product keeps the product's tracker, which never moves (C-18)."""
    from beeverforge import factory
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.runtime.card_repo import _runner_view

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                        lambda *a, **k: forge)
    monkeypatch.setattr("beeverforge.loader.load_manifest", lambda *a, **k: SimpleNamespace(
        environments={}, post_merge_deploy=None, base_branch="main", setup=[], validation={}))
    product = Project(name="acme", repo_path=str(tmp_path / "acme" / "api"),
                      tracker=ProviderRef(kind="github", repo=tracker_repo))
    view, key = _runner_view(product, card)
    assert view.tracker.repo == tracker_repo  # the shape production builds
    return factory.build_runner(view, card, sandbox="worktree", image="", review=False,
                                repo_key=key)


def test_trackers_of_two_coordinates_on_one_file_apply_only_their_own(tmp_path):
    forge_a, forge_b, clock = _Forge(), _Forge(), _Clock()
    path = tmp_path / "queue.json"
    a = DeferringTracker(forge_a, clock=clock, path=path, scope="acme/api")
    b = DeferringTracker(forge_b, clock=clock, path=path, scope="acme/other")
    a.set_state("#1", JobState.VALIDATING)
    forge_a.limited = forge_b.limited = False
    clock.now = RESET
    b.comment("#1", "b's own")
    assert forge_b.applied == [("comment", "#1", "b's own")]
    a.flush()
    assert forge_a.applied == [("state", "#1", JobState.VALIDATING, None)]


def test_a_card_of_another_repository_is_its_own_ticket_in_the_queue(tmp_path, monkeypatch):
    forge, clock = _Forge(), _Clock()
    web = _a_card_runner(tmp_path, monkeypatch, forge, "acme/web#1")
    api = _a_card_runner(tmp_path, monkeypatch, forge, "#1")
    web.tracker._clock = api.tracker._clock = clock
    web.tracker.set_state("#1", JobState.VALIDATING)  # the job writes its card's bare id
    forge.limited = False
    api.tracker.comment("#1", "api's own")  # nothing of acme/api#1 is waiting
    assert forge.applied == [("comment", "#1", "api's own")]
    forge.limited = True
    api.tracker.set_state("#1", JobState.IMPLEMENTING)  # another card's state replaces nothing
    assert [e["payload"]["state"] for e in api.tracker.pending] == ["validating", "implementing"]


def test_the_end_of_a_card_of_another_repository_drops_only_its_own_marks(tmp_path, monkeypatch):
    forge, clock = _Forge(), _Clock()
    web = _a_card_runner(tmp_path, monkeypatch, forge, "acme/web#1")
    api = _a_card_runner(tmp_path, monkeypatch, forge, "#1")
    web.tracker._clock = api.tracker._clock = clock
    api.tracker.set_state("#1", JobState.IMPLEMENTING)  # acme/api#1's job, still running
    forge.get_ticket = lambda ref: (_ for _ in ()).throw(RuntimeError("no such ticket"))
    with pytest.raises(RuntimeError):
        web.run("acme/web#1")
    assert [e["payload"]["state"] for e in api.tracker.pending] == ["implementing"]


def _iso(epoch: float) -> str:
    from datetime import UTC, datetime

    return datetime.fromtimestamp(epoch, UTC).isoformat()


def _a_card_record(monkeypatch, moves: dict[str, list[tuple[str, float]]]):
    """The card's record, as the door wrote it: per card, its moves as (event, when)."""
    from beeverforge.lifecycle import record

    monkeypatch.setattr(record, "keyed_sink", lambda: object())

    def read(sink, project, card):
        return record.History(rows=tuple(
            record.Row(card=card, seq=n, event_id=f"e{n}", event=event, by="the workflow",
                       ts=_iso(when))
            for n, (event, when) in enumerate(moves.get(card, []), start=1)))

    monkeypatch.setattr(record, "read", read)


def test_a_queued_state_is_not_applied_over_a_move_the_card_record_holds_since(
        tmp_path, monkeypatch, caplog):
    forge = _Forge()
    clock = _Clock(now=100.0)
    runner = _a_card_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    runner.tracker.set_state("#1", JobState.VALIDATING)
    runner.tracker.add_label("#1", "beeverforge:working")
    runner.tracker.set_assignees("#1", ["bot"])
    runner.tracker.comment("#1", "what the job said")
    _a_card_record(monkeypatch, {"1": [("delivered", 500.0)]})  # the door wrote DONE after
    forge.limited = False
    clock.now = RESET
    with caplog.at_level(logging.INFO):
        runner.tracker.flush()
    assert forge.applied == [("comment", "#1", "what the job said")]
    assert runner.tracker.pending == []
    assert sum("BEEVERFORGE_QUEUED_EFFECT_SUPERSEDED" in r.getMessage()
               for r in caplog.records) == 3


def test_a_card_of_another_repository_is_judged_by_its_own_record(tmp_path, monkeypatch):
    forge = _Forge()
    clock = _Clock(now=100.0)
    web = _a_card_runner(tmp_path, monkeypatch, forge, "acme/web#1")
    web.tracker._clock = clock
    web.tracker.set_state("#1", JobState.VALIDATING)
    # acme/web#1 was delivered after; acme/api#1, card `1`, never moved
    _a_card_record(monkeypatch, {"acme/web#1": [("delivered", 500.0)]})
    forge.limited = False
    clock.now = RESET
    web.tracker.flush()
    assert forge.applied == [] and web.tracker.pending == []


def test_a_move_recorded_before_the_entry_was_queued_supersedes_nothing(tmp_path, monkeypatch):
    forge = _Forge()
    clock = _Clock(now=600.0)
    runner = _a_card_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    runner.tracker.set_state("#1", JobState.VALIDATING)
    _a_card_record(monkeypatch, {"1": [("picked_up", 500.0)]})
    forge.limited = False
    clock.now = RESET
    runner.tracker.flush()
    assert forge.applied == [("state", "#1", JobState.VALIDATING, None)]


def test_a_job_that_ends_drops_its_own_queued_progress_marks(tmp_path, monkeypatch):
    forge, clock = _Forge(), _Clock()
    runner = _built_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    runner.tracker.set_state("#1", JobState.VALIDATING)
    runner.tracker.comment("#1", "late")

    def get_ticket(ref):  # the reset passes while the job runs, and the job then ends
        forge.limited = False
        clock.now = RESET
        raise RuntimeError("no such ticket")

    forge.get_ticket = get_ticket
    with pytest.raises(RuntimeError):
        runner.run("#1")
    # the outcome the job hands back to the card's door is the card's newest state
    assert forge.applied == [("comment", "#1", "late")]
    assert runner.tracker.pending == []


def test_a_job_that_ends_keeps_a_queued_state_that_is_not_a_progress_mark(tmp_path, monkeypatch):
    forge, clock = _Forge(), _Clock()
    runner = _built_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    runner.tracker.set_state("#1", JobState.DONE)  # no outcome the job hands back stands for it

    def get_ticket(ref):
        forge.limited = False
        clock.now = RESET
        raise RuntimeError("no such ticket")

    forge.get_ticket = get_ticket
    with pytest.raises(RuntimeError):
        runner.run("#1")
    assert forge.applied == [("state", "#1", JobState.DONE, None)]


def test_a_stopped_job_applies_nothing_it_queued(tmp_path, monkeypatch):
    from beeverforge.adapters.sandbox.stopping import JobStopped, Stop

    forge, clock = _Forge(), _Clock()
    runner = _built_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    runner.tracker.set_state("#1", JobState.VALIDATING)
    forge.limited = False
    clock.now = RESET
    stop = Stop()
    stop.request("a person stopped it")
    runner.hears(stop)
    forge.get_ticket = lambda ref: (_ for _ in ()).throw(RuntimeError("no such ticket"))
    with pytest.raises((JobStopped, RuntimeError)):
        runner.run("#1")
    assert forge.applied == []
    assert [e["kind"] for e in runner.tracker.pending] == ["state"]


def test_a_queued_assignee_change_is_dropped_when_a_person_changed_them_meanwhile():
    forge, clock, t = _tracker()
    forge.limited = False
    t.set_assignees("#1", ["bot"])  # the claim lands
    forge.limited = True
    t.set_assignees("#1", ["owner"])  # the hand-back meets the limit
    forge.current["#1"] = ["a-person"]  # somebody reassigned the ticket meanwhile
    forge.limited = False
    clock.now = RESET
    t.flush()
    assert forge.applied == [("assignees", "#1", ("bot",))]
    assert t.pending == []


def test_a_queued_assignee_change_is_applied_when_nobody_changed_them():
    forge, clock, t = _tracker()
    forge.limited = False
    t.set_assignees("#1", ["bot"])
    forge.limited = True
    t.set_assignees("#1", ["owner"])
    forge.limited = False
    clock.now = RESET
    t.flush()
    assert forge.applied == [("assignees", "#1", ("bot",)), ("assignees", "#1", ("owner",))]


def test_an_entry_is_claimed_in_the_file_while_it_is_applied(tmp_path):
    import json

    forge, clock, t = _tracker(tmp_path)
    t.comment("#1", "once")
    seen: list = []
    real = forge.comment

    def comment(ref, body):  # what another runner reads and does, at the moment of the apply
        seen.append([bool(e.get("claimed")) for e in
                     json.loads((tmp_path / "queue.json").read_text())])
        if _the_lock_is_free(tmp_path / "queue.json"):  # never wait on a lock the test holds
            DeferringTracker(forge, clock=clock, path=tmp_path / "queue.json").flush()
        real(ref, body)

    forge.comment = comment
    forge.limited = False
    clock.now = RESET
    t.flush()
    assert seen == [[True]] and forge.applied == [("comment", "#1", "once")]
    assert t.pending == []


def test_a_claim_its_runner_left_is_dropped_never_applied_again(tmp_path):
    import json

    forge, clock, t = _tracker(tmp_path)
    t.comment("#1", "once")
    path = tmp_path / "queue.json"
    left = json.loads(path.read_text())
    left[0].update(claimed="a runner that stopped", claimed_at=RESET)
    path.write_text(json.dumps(left))
    forge.limited = False
    clock.now = RESET + 1
    t.flush()
    assert forge.applied == [] and len(t.pending) == 1  # still being applied, for all we know
    clock.now = RESET + 601
    t.flush()
    assert forge.applied == [] and t.pending == []


def _the_lock_is_free(path) -> bool:
    """Whether another runner could take the queue's lock right now (never waits)."""
    import fcntl
    import os

    fd = os.open(path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    finally:
        os.close(fd)
    return True


def test_the_queue_lock_is_not_held_across_the_forge_call(tmp_path):
    forge, clock, t = _tracker(tmp_path)
    path = tmp_path / "queue.json"
    free: list[bool] = []
    real = forge.comment

    def comment(ref, body):  # the forge call: up to a minute of `gh`, retries included
        free.append(_the_lock_is_free(path))
        real(ref, body)

    forge.comment = comment
    t.comment("#1", "queued")  # limited: queued
    forge.limited = False
    clock.now = RESET
    t.flush()  # the queued entry's apply
    t.comment("#2", "direct")  # a write that goes straight to the forge
    assert free == [True, True, True]
    assert [c[2] for c in forge.applied] == ["queued", "direct"]


def test_an_entry_a_failed_save_could_not_write_is_kept_and_saved_again(tmp_path, monkeypatch):
    from beeverforge.adapters.tracker import deferred

    forge, clock, t = _tracker(tmp_path)
    real = deferred.os.replace
    fails = [True]

    def replace(src, dst):
        if fails and fails.pop():
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(deferred.os, "replace", replace)
    t.comment("#1", "kept")  # queued; its save fails
    assert [e["payload"]["body"] for e in t.pending] == ["kept"]  # the next operation keeps it
    again = DeferringTracker(forge, clock=clock, path=tmp_path / "queue.json")
    assert [e["payload"]["body"] for e in again.pending] == ["kept"]  # and it reached the file


def test_an_entry_whose_claim_could_not_be_saved_is_not_applied(tmp_path, monkeypatch):
    from beeverforge.adapters.tracker import deferred

    forge, clock, t = _tracker(tmp_path)
    t.comment("#1", "once")
    forge.limited = False
    clock.now = RESET
    monkeypatch.setattr(deferred.os, "replace",
                        lambda src, dst: (_ for _ in ()).throw(OSError("disk full")))
    t.flush()  # the file still holds it: applying now could apply it twice
    assert forge.applied == []
    assert [e["payload"]["body"] for e in t.pending] == ["once"]


def _a_github_row_whose_board_move_is_limited(monkeypatch):
    """The real GitHub row over a project board, `gh` stubbed: the board's mutation meets the
    secondary rate limit, and every other call (a label, a comment) is accepted and listed."""
    import subprocess

    from beeverforge.adapters.tracker import github as row
    from beeverforge.adapters.tracker import github_project as board_row

    tracker = row.GitHubIssuesTracker("acme/api", board_owner="acme", board_number=1,
                                      token="t")
    board = tracker.board
    monkeypatch.setattr(board, "_ensure_meta", lambda: None)
    monkeypatch.setattr(board, "_item_id", lambda *a, **k: "item")
    board._option_ids = {name: f"o-{name}" for name in board._columns.values() if name}
    board._status_field_id, board._project_id = "field", "project"
    monkeypatch.setattr(board_row, "_run_gh", lambda argv, token=None, **k:
                        subprocess.CompletedProcess(argv, 1, "", "was submitted too quickly"))
    accepted: list = []
    monkeypatch.setattr(row.time, "sleep", lambda s: None)
    monkeypatch.setattr(row.subprocess, "run", lambda argv, *a, **k: (
        accepted.append(argv), subprocess.CompletedProcess(argv, 0, '{"labels": []}', ""))[1])
    return tracker, accepted


def test_a_rate_limited_board_move_on_the_github_row_is_queued(monkeypatch):
    tracker, labelled = _a_github_row_whose_board_move_is_limited(monkeypatch)
    t = DeferringTracker(tracker, clock=_Clock())
    assert t.set_state("#1", JobState.VALIDATING) is False
    assert [e["kind"] for e in t.pending] == ["state"]
    assert labelled == []  # not answered with the label, as if the move had been refused


def test_the_hourly_drain_applies_every_cards_entries(tmp_path, monkeypatch):
    from beeverforge import factory

    forge = _Forge()
    api = _a_card_runner(tmp_path, monkeypatch, forge, "#1")
    web = _a_card_runner(tmp_path, monkeypatch, forge, "acme/web#1")
    api.tracker._clock = web.tracker._clock = _Clock()
    api.tracker.comment("#1", "for api")
    web.tracker.comment("#1", "for web")  # both jobs end; no next job comes
    forge.limited = False
    factory.drain_queued_effects(api.project, tracker_for=lambda p: forge,
                                 clock=lambda: RESET - 1)
    assert forge.applied == []
    factory.drain_queued_effects(api.project, tracker_for=lambda p: forge, clock=lambda: RESET)
    assert sorted(c[2] for c in forge.applied) == ["for api", "for web"]


def test_the_hourly_round_drains_what_a_finished_job_left(tmp_path, monkeypatch):
    from beeverforge import lifecycle
    from beeverforge.runtime.temporal import activities

    forge = _Forge()
    runner = _a_card_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = _Clock()
    runner.tracker.comment("#1", "left behind")
    forge.limited = False
    monkeypatch.setattr(lifecycle, "observe", lambda project: [])
    monkeypatch.setattr(lifecycle, "converge", lambda project: [])
    monkeypatch.setattr(activities, "_tracker_for", lambda project: forge)
    monkeypatch.setattr(activities.activity, "logger", logging.getLogger("test.activity"))
    activities._converge_card_transitions(runner.project)
    assert forge.applied == [("comment", "#1", "left behind")]


def test_the_diagnosis_a_rate_limit_refuses_is_queued_for_after_the_reset(tmp_path, monkeypatch):
    import beeverforge.contracts as contracts
    from beeverforge import factory
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import HoldSyncInput
    from beeverforge.techlead import diagnosis

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    forge = _Forge()
    forge.ticket_url = lambda ref: "https://example.test/1"
    project = Project(name="acme", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="github", repo="acme/api"))
    monkeypatch.setattr(activities.ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(activities, "_tracker_for", lambda p: forge)
    monkeypatch.setattr(activities.activity, "logger", logging.getLogger("test.activity"))
    monkeypatch.setattr(diagnosis, "diagnose", lambda *a, **k: object())
    monkeypatch.setattr(contracts, "handoff_to_markdown", lambda ho, raw_note="": "the diagnosis")
    monkeypatch.setattr(contracts, "handoff_to_plain", lambda ho, ref="": "the diagnosis")
    monkeypatch.setattr(factory, "notifier_for_project",
                        lambda p: SimpleNamespace(notify=lambda **k: None))
    # THE INPUT IS THE ACTIVITY'S OWN TYPE (lesson §5): a stand-in missed every field added since
    activities._do_diagnose(HoldSyncInput(project="acme", issue="#1", state="on_hold",
                                          note="it broke"))
    assert (tmp_path / "logs" / "acme" / "queued-tracker-effects.json").exists()
    forge.limited = False
    factory.drain_queued_effects(project, tracker_for=lambda view: forge, clock=lambda: RESET)
    assert forge.applied == [("comment", "#1", "the diagnosis")]


def test_every_comment_the_worker_posts_goes_through_the_queue():
    """The worker's own comments on a card, read off the module: each `.comment(` is called on
    `_queued(...)`, or on a name the same function bound to it."""
    import ast
    from pathlib import Path

    from beeverforge.runtime.temporal import activities
    from tests.the_tree_read_once import parsed

    tree = parsed(Path(activities.__file__))
    bare = []
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        queued = {t.id for n in ast.walk(fn) if isinstance(n, ast.Assign)
                  and isinstance(n.value, ast.Call) and getattr(n.value.func, "id", "") == "_queued"
                  for t in n.targets if isinstance(t, ast.Name)}
        for call in ast.walk(fn):
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and call.func.attr == "comment"):
                continue
            on = call.func.value
            if isinstance(on, ast.Name) and on.id == "live":  # the preview's text, not a write
                continue
            if isinstance(on, ast.Call) and getattr(on.func, "id", "") == "_queued":
                continue
            if isinstance(on, ast.Name) and on.id in queued:
                continue
            bare.append(f"{fn.name}:{call.lineno}")
    assert sorted(set(bare)) == [], bare


def test_a_tickets_later_entry_never_overtakes_one_still_waiting():
    forge, clock, t = _tracker()
    t.comment("#1", "first")
    t.comment("#1", "second")  # joins behind, due at the same reset
    clock.now = RESET
    real = forge.comment

    def again(ref, body):
        raise RateLimited("spent", reset_at=RESET + 500)

    forge.comment = again
    t.flush()  # "first" meets the limit again and goes back, due at RESET + 500; "second" is not
    assert [e["reset_at"] for e in t.pending] == [RESET + 500, RESET]
    forge.comment = real
    forge.limited = False
    clock.now = RESET + 1
    t.flush()
    assert forge.applied == []  # "second" is due, and still waits behind "first"
    clock.now = RESET + 500
    t.flush()
    assert [c[2] for c in forge.applied] == ["first", "second"]


def test_a_long_queued_comment_is_applied_whole():
    forge, clock, t = _tracker()
    body = "x" * 30_060
    t.comment("#1", body)
    forge.limited = False
    clock.now = RESET
    t.flush()
    assert [len(c[2]) for c in forge.applied] == [30_060]


def test_the_queued_line_names_the_comment_and_never_its_words(caplog):
    forge, clock, t = _tracker()
    with caplog.at_level(logging.INFO):
        t.comment("#1", "pushed to https://x-access-token:ghs_SECRETVALUE@github.com/acme/api")
    said = "\n".join(r.getMessage() for r in caplog.records)
    assert "BEEVERFORGE_EFFECT_QUEUED" in said
    assert "ghs_SECRETVALUE" not in said and "x-access-token" not in said


def test_the_queue_file_is_readable_by_its_owner_only(tmp_path):
    forge, clock, t = _tracker(tmp_path)
    t.comment("#1", "words")
    assert (tmp_path / "queue.json").stat().st_mode & 0o077 == 0


def test_a_malformed_entry_is_dropped_by_name_and_the_rest_still_works(tmp_path, caplog):
    import json

    (tmp_path / "queue.json").write_text(json.dumps([{"id": "x"}]))
    forge, clock, t = _tracker(tmp_path)
    forge.limited = False
    with caplog.at_level(logging.ERROR):
        t.comment("#1", "a")
        t.set_state("#2", JobState.VALIDATING)
    assert [c[0] for c in forge.applied] == ["comment", "state"]
    assert any("BEEVERFORGE_QUEUED_EFFECT_UNREADABLE" in r.getMessage() and "x" in r.getMessage()
               for r in caplog.records)


def test_one_tickets_wait_does_not_hold_another_tickets_due_entry():
    forge, clock, t = _tracker()
    real = forge._write

    def write(*call):
        if forge.limited:
            raise RateLimited("spent", reset_at=3600.0 if call[1] == "#1" else 60.0)
        real(*call)

    forge._write = write
    t.comment("#1", "late")
    t.comment("#2", "soon")
    forge.limited = False
    clock.now = 61.0
    t.flush()
    assert forge.applied == [("comment", "#2", "soon")]


def test_a_copy_of_the_tracker_does_not_recurse():
    import copy

    forge, clock, t = _tracker()
    assert copy.copy(t).assignees("#1") == ["someone"]


# -- hcristia's five guards from the first review of #708, as he wrote them --

def test_a_limit_met_again_keeps_the_order_the_new_reset_and_whom_the_state_waits_on():
    forge, clock, t = _tracker()
    t.set_state("#1", JobState.VALIDATING, needs_person=True)
    t.comment("#1", "a")
    clock.now = RESET
    t.comment("#1", "b")  # still limited: joins behind, never overtakes
    assert [e["kind"] for e in t.pending] == ["state", "comment", "comment"]
    forge.limited = False
    t.flush()
    assert [c[0] for c in forge.applied] == ["state", "comment", "comment"]
    assert forge.applied[0][3] is True
    assert [c[2] for c in forge.applied[1:]] == ["a", "b"]


def test_a_write_before_the_reset_joins_behind_its_tickets_queue():
    forge, clock, t = _tracker()
    t.comment("#1", "a")
    forge.limited = False  # the forge would take it now; the ticket's order would be lost
    t.comment("#1", "b")
    t.comment("#2", "c")
    assert forge.applied == [("comment", "#2", "c")]
    assert [e["payload"]["body"] for e in t.pending] == ["a", "b"]


def test_a_limit_met_again_moves_the_entry_to_the_new_reset():
    forge, clock, t = _tracker()
    t.comment("#1", "a")
    clock.now = RESET

    def again(ref, body):
        raise RateLimited("spent", reset_at=RESET + 500)

    forge.comment = again
    t.flush()
    assert t.pending[0]["reset_at"] == RESET + 500


def test_an_entry_refused_for_another_reason_is_dropped_and_the_next_is_applied():
    forge, clock, t = _tracker()
    t.add_label("#1", "bot")
    t.comment("#2", "kept")
    forge.limited = False

    def gone(ref, label):
        raise RuntimeError("404")

    forge.add_label = gone
    clock.now = RESET
    t.flush()
    assert forge.applied == [("comment", "#2", "kept")] and t.pending == []


def test_the_runner_the_factory_composes_queues_in_the_projects_log_directory(
        tmp_path, monkeypatch):
    import subprocess

    from beeverforge import factory, namespace
    from beeverforge.adapters.tracker import github as row
    from beeverforge.contracts.project import Project, ProviderRef
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    repo = tmp_path / "repo"
    (repo / namespace.MANIFEST).parent.mkdir(parents=True)
    (repo / namespace.MANIFEST).write_text("{}\n")
    project = Project(name="acme", repo_path=str(repo),
                      tracker=ProviderRef(kind="github", repo="acme/api"),
                      forge=ProviderRef(kind="github", repo="acme/api"))
    monkeypatch.setattr(row.time, "sleep", lambda s: None)
    monkeypatch.setattr(row.subprocess, "run", lambda argv, *a, **k: subprocess.CompletedProcess(
        argv, 1, "", "API rate limit exceeded"))
    runner = factory.build_runner(project, "#1", sandbox="worktree", image="img", review=False)
    runner.tracker.comment("#1", "kept")
    assert len(runner.tracker.pending) == 1
    assert list((tmp_path / "logs" / "acme").glob("queued-tracker-effects.json"))


# -- third review of #708 (hcristia, at 1b19c23), and the semantic review's finding A --

def test_a_parked_jobs_hand_back_and_label_removal_are_applied_after_the_park(
        tmp_path, monkeypatch):
    from beeverforge.orchestrator.machine import _BOT_WORKING_LABEL

    forge = _Forge()
    clock = _Clock(now=100.0)
    runner = _a_card_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    forge.current["#1"] = ["bot"]
    assert runner.tracker.assignees("#1") == ["bot"]  # read at the pickup, as `_owner_of` does
    runner.tracker.set_assignees("#1", ["owner"])  # the park's hand-back meets the limit
    runner.tracker.remove_label("#1", _BOT_WORKING_LABEL)  # and so does the label's removal
    _a_card_record(monkeypatch, {"1": [("parked", 500.0)]})  # the door records the park after
    forge.limited = False
    clock.now = RESET
    runner.tracker.flush()
    assert forge.applied == [("assignees", "#1", ("owner",)),
                             ("remove_label", "#1", _BOT_WORKING_LABEL)]
    assert runner.tracker.pending == []


def test_a_working_label_queued_at_the_pickup_is_not_added_after_the_card_moved(
        tmp_path, monkeypatch):
    from beeverforge.orchestrator.machine import _BOT_WORKING_LABEL

    forge = _Forge()
    clock = _Clock(now=100.0)
    runner = _a_card_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    runner.tracker.add_label("#1", _BOT_WORKING_LABEL)  # the pickup's mark meets the limit
    _a_card_record(monkeypatch, {"1": [("stopped", 500.0)]})  # a person stopped the job after
    forge.limited = False
    clock.now = RESET
    runner.tracker.flush()
    assert forge.applied == [] and runner.tracker.pending == []


def test_a_card_of_a_repository_written_with_capitals_is_judged_by_its_own_record(
        tmp_path, monkeypatch):
    forge = _Forge()
    clock = _Clock(now=100.0)
    web = _a_card_runner(tmp_path, monkeypatch, forge, "Acme/Web#1")
    web.tracker._clock = clock
    web.tracker.set_state("#1", JobState.VALIDATING)
    # the door keys a card's record by the ref as it is written (`canonical_ref`), capitals kept
    _a_card_record(monkeypatch, {"Acme/Web#1": [("delivered", 500.0)]})
    forge.limited = False
    clock.now = RESET
    web.tracker.flush()
    assert forge.applied == [], "a delivered card was marked validating again"
    assert web.tracker.pending == []


def test_a_promotion_goes_on_when_the_board_refuses_its_progress_mark(monkeypatch, caplog):
    from beeverforge.contracts import Environment, Manifest
    from beeverforge.orchestrator.promotion import PromotionRunner

    class Tags:
        def __init__(self) -> None:
            self.tags: list[str] = []

        def create_tag(self, *, tag, ref):
            self.tags.append(tag)

    class Healthy:
        def deploy_status(self, *, env, ref):
            return "success"

        def health(self, *, url, timeout=10):
            return True

    tracker, _ = _a_github_row_whose_board_move_is_limited(monkeypatch)
    forge = Tags()
    promotion = PromotionRunner(  # its tracker is the bare row: nothing queues its marks
        tracker=tracker, forge=forge, observer=Healthy(),
        manifest=Manifest(environments={"prod": Environment(health_url="http://p/h")},
                          prod_approvers=["a"]))
    with caplog.at_level(logging.ERROR):
        result = promotion.release_prod("#1", version="1.0", approver="a")
    # the tag was pushed, and production was then verified: the mark is bookkeeping
    assert forge.tags == ["v1.0"] and result.state is JobState.DONE
    # `prod_releasing` has no column on this board and its label is accepted; `prod_verifying`
    # is the move the limit refuses, after the tag
    unrecorded = [r.getMessage() for r in caplog.records
                  if "BEEVERFORGE_TICKET_STATE_UNRECORDED" in r.getMessage()]
    assert len(unrecorded) == 1 and "-> prod_verifying" in unrecorded[0]


def test_a_paused_jobs_queued_mark_is_kept_when_the_job_ends(tmp_path, monkeypatch):
    forge, clock = _Forge(), _Clock()
    runner = _built_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    runner.tracker.set_state("#1", JobState.PAUSED)  # a mark, and no outcome is handed back for it
    runner._drain_queued_effects("#1", ended=True)
    assert [e["payload"]["state"] for e in runner.tracker.pending] == ["paused"]
    forge.limited = False
    clock.now = RESET
    runner._drain_queued_effects()  # the next drain: the card says the job is paused
    assert forge.applied == [("state", "#1", JobState.PAUSED, None)]


def test_a_limit_met_again_whose_save_failed_is_applied_after_the_new_reset(
        tmp_path, monkeypatch, caplog):
    from beeverforge.adapters.tracker import deferred

    forge, clock, t = _tracker(tmp_path)
    t.comment("#1", "kept")
    clock.now = RESET
    landing = forge.comment

    def again(ref, body):
        raise RateLimited("spent", reset_at=RESET + 500)

    forge.comment = again
    real = deferred.os.replace
    saves: list = []

    def replace(src, dst):
        saves.append(dst)
        if len(saves) == 2:  # the first save is the claim's; the second puts the entry back
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(deferred.os, "replace", replace)
    t.flush()  # claimed, limited again, and the file could not take the entry back
    forge.comment = landing
    forge.limited = False
    clock.now = RESET + 500
    with caplog.at_level(logging.ERROR):
        t.flush()
    assert forge.applied == [("comment", "#1", "kept")]
    assert not any("BEEVERFORGE_QUEUED_EFFECT_DROPPED" in r.getMessage() for r in caplog.records)


# -- what the review of #708 at 1b19c23 found held by no test: each cut below survived --

def test_the_queued_line_redacts_what_the_forge_said(caplog):
    forge, clock, t = _tracker()

    def limited(ref, body):
        raise RateLimited("refused for https://x-access-token:ghs_SECRETVALUE@github.com/acme/api",
                          reset_at=RESET)

    forge.comment = limited
    with caplog.at_level(logging.ERROR):
        t.comment("#1", "words")
    assert "BEEVERFORGE_EFFECT_QUEUED" in caplog.text
    assert "ghs_SECRETVALUE" not in caplog.text


def test_a_queue_file_that_is_not_json_is_an_empty_queue_said(tmp_path, caplog):
    path = tmp_path / "queue.json"
    path.write_text("{not json")
    with caplog.at_level(logging.ERROR):
        t = DeferringTracker(_Forge(), clock=_Clock(), path=path)
    assert t.pending == []
    assert "BEEVERFORGE_QUEUED_EFFECT_UNREADABLE" in caplog.text


def test_an_entry_the_card_record_cannot_judge_is_dropped_not_applied(tmp_path, monkeypatch):
    from beeverforge.lifecycle import record
    from beeverforge.observability.query import StoreUnreadable

    forge, clock = _Forge(), _Clock(now=100.0)
    runner = _a_card_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    runner.tracker.set_state("#1", JobState.VALIDATING)
    monkeypatch.setattr(record, "keyed_sink", lambda: object())

    def unreadable(sink, project, card):
        raise StoreUnreadable("the store did not answer")

    monkeypatch.setattr(record, "read", unreadable)
    forge.limited = False
    clock.now = RESET
    runner.tracker.flush()
    assert forge.applied == [] and runner.tracker.pending == []


def test_a_drain_that_fails_never_fails_the_job(tmp_path, monkeypatch):
    runner = _built_runner(tmp_path, monkeypatch, _Forge())

    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(runner.tracker, "flush", broken)
    runner._drain_queued_effects("#1", ended=True)


def test_a_qualified_ref_of_the_products_own_repository_is_the_bare_refs_ticket(
        tmp_path, monkeypatch):
    forge, clock = _Forge(), _Clock()
    api = _a_card_runner(tmp_path, monkeypatch, forge, "#1")
    api.tracker._clock = clock
    api.tracker.comment("#1", "first")
    forge.limited = False  # the forge would take a write now, but "first" waits for its reset
    api.tracker.comment("Acme/API#1", "second")  # the same card, qualified, in other capitals
    assert forge.applied == []
    assert [e["payload"]["body"] for e in api.tracker.pending] == ["first", "second"]


def test_a_runner_leaves_the_entries_queued_for_another_repository_of_the_tracker(
        tmp_path, monkeypatch):
    forge, clock = _Forge(), _Clock()
    was = _a_card_runner(tmp_path, monkeypatch, forge, "#1")
    was.tracker._clock = clock
    was.tracker.set_state("#1", JobState.VALIDATING)  # queued for acme/api's issue 1
    # the product's tracker names another repository since: its issue 1 is another issue
    now = _a_card_runner(tmp_path, monkeypatch, forge, "#1", tracker_repo="acme/other")
    now.tracker._clock = clock
    forge.limited = False
    clock.now = RESET
    now.tracker.flush()
    assert forge.applied == [] and now.tracker.pending == []
    assert [e["payload"]["state"] for e in was.tracker.pending] == ["validating"]


# -- measured on this branch: the platform's own queued claim read as a person's change --

def _a_claim_another_tracker_applied(tmp_path):
    """A job reads its ticket's owner and claims the ticket, the claim meets the limit, and
    ANOTHER tracker of the project applies it after the reset: a second lane's write or the
    worker's hourly round, which drain every due entry of the file."""
    forge, clock = _Forge(), _Clock()
    path = tmp_path / "queue.json"
    job = DeferringTracker(forge, clock=clock, path=path)
    other = DeferringTracker(forge, clock=clock, path=path)
    forge.current["#1"] = ["owner"]
    assert job.assignees("#1") == ["owner"]  # the pickup reads the owner
    job.set_assignees("#1", ["bot"])  # the claim meets the limit
    forge.limited = False
    clock.now = RESET
    other.flush()
    assert forge.current["#1"] == ["bot"]
    return forge, job


def test_a_hand_back_is_applied_after_another_tracker_applied_the_jobs_queued_claim(tmp_path):
    forge, job = _a_claim_another_tracker_applied(tmp_path)
    forge.limited = True
    job.set_assignees("#1", ["owner"])  # the park's hand-back meets a second limit
    forge.limited = False
    job.flush()
    assert forge.current["#1"] == ["owner"], "the bot stayed assigned to a parked card"
    assert job.pending == []


def test_a_hand_back_is_dropped_when_a_person_changed_the_assignees_after_that_claim(tmp_path):
    forge, job = _a_claim_another_tracker_applied(tmp_path)
    forge.limited = True
    job.set_assignees("#1", ["owner"])
    forge.current["#1"] = ["a-person"]  # somebody reassigned the ticket meanwhile
    forge.limited = False
    job.flush()
    assert forge.current["#1"] == ["a-person"] and job.pending == []


def test_a_queued_set_of_nobody_another_tracker_applied_is_the_platforms_own_too(tmp_path):
    forge, clock = _Forge(), _Clock()
    path = tmp_path / "queue.json"
    job = DeferringTracker(forge, clock=clock, path=path)
    other = DeferringTracker(forge, clock=clock, path=path)
    forge.current["#1"] = ["bot"]
    assert job.assignees("#1") == ["bot"]
    job.set_assignees("#1", [])  # handed back to nobody, and the limit is met
    forge.limited = False
    clock.now = RESET
    other.flush()
    forge.limited = True
    job.set_assignees("#1", ["bot"])  # claimed again, and a second limit is met
    forge.limited = False
    job.flush()
    assert forge.current["#1"] == ["bot"] and job.pending == []


# -- the semantic review of #708 at 75e069d --

def test_a_claim_queued_at_the_pickup_is_not_applied_after_the_card_stopped(
        tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("BEEVERFORGE_BOT_LOGIN", "bot")  # who the platform assigns at a pickup
    forge = _Forge()
    clock = _Clock(now=100.0)
    runner = _a_card_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    forge.current["#1"] = ["owner"]
    assert runner.tracker.assignees("#1") == ["owner"]  # read at the pickup, as `_owner_of` does
    runner.tracker.set_assignees("#1", ["bot"])  # the claim meets the limit
    _a_card_record(monkeypatch, {"1": [("stopped", 500.0)]})  # a person stopped the job after
    forge.limited = False
    clock.now = RESET
    with caplog.at_level(logging.WARNING):
        runner.tracker.flush()
    assert forge.applied == [], "the platform was assigned to a card a person had stopped"
    assert runner.tracker.pending == []
    assert sum("BEEVERFORGE_QUEUED_EFFECT_SUPERSEDED" in r.getMessage()
               for r in caplog.records) == 1


def test_a_hand_back_to_the_owner_is_applied_after_the_park_whoever_the_platform_is(
        tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_BOT_LOGIN", "bot")
    forge = _Forge()
    clock = _Clock(now=100.0)
    runner = _a_card_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = clock
    forge.current["#1"] = ["bot"]
    assert runner.tracker.assignees("#1") == ["bot"]
    runner.tracker.set_assignees("#1", ["owner"])  # hands the ticket to somebody else: no claim
    _a_card_record(monkeypatch, {"1": [("parked", 500.0)]})
    forge.limited = False
    clock.now = RESET
    runner.tracker.flush()
    assert forge.applied == [("assignees", "#1", ("owner",))]


def test_a_claim_made_late_in_a_long_flush_is_not_taken_for_one_its_runner_left(
        tmp_path, caplog):
    forge, clock, t = _tracker(tmp_path)
    path = tmp_path / "queue.json"
    other = DeferringTracker(forge, clock=clock, path=path)  # another runner of the project
    t.comment("#1", "first")
    t.comment("#2", "second")
    real = forge.comment
    waiting: list[int] = []

    def comment(ref, body):  # each apply takes minutes: `gh`, its retries, a slow forge
        if body == "first":
            clock.now += 400
        else:  # 650 s after the flush started, 250 s after this entry was claimed
            clock.now += 250
            if _the_lock_is_free(path):  # never wait on a lock the test holds
                other.flush()
            waiting.append(len(other.pending))
        real(ref, body)

    forge.comment = comment
    forge.limited = False
    clock.now = RESET
    with caplog.at_level(logging.ERROR):
        t.flush()
    assert [c[2] for c in forge.applied] == ["first", "second"]
    assert waiting == [1], "a claim still being applied was dropped as its runner's leftover"
    assert not any("BEEVERFORGE_QUEUED_EFFECT_DROPPED" in r.getMessage() for r in caplog.records)


def test_the_doors_move_a_limited_board_refuses_is_a_failed_effect_and_nothing_else_is_written(
        monkeypatch):
    """Every caller of the GitHub row's `set_state` outside the job's queue: the promotion (its
    own test above) and the card's door, whose executor records what an effect raised and whose
    hourly sweep applies it again."""
    from beeverforge.lifecycle import executor, record
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.lifecycle.table import Column

    tracker, accepted = _a_github_row_whose_board_move_is_limited(monkeypatch)
    ports = Ports(SimpleNamespace(name="acme"), tracker=tracker, board=tracker.board, columns={})
    row = record.Row(card="1", seq=1, event_id="e1", event="delivered", by="the workflow")
    done = executor.apply(ports, row, (Column("done"),))  # never raises
    assert [outcome.split(":")[0] for _, outcome in done] == [executor.FAILED]
    assert "rate limit" in done[0][1]
    assert accepted == []  # neither the state's label nor the close: the sweep applies all of it


def test_a_close_stands_when_the_board_refuses_to_move_the_closed_card(monkeypatch, caplog):
    """The third caller of the GitHub board's move outside the job's queue (`_off_the_queue`):
    the issue is closed, and the column that did not follow is said by name."""
    tracker, accepted = _a_github_row_whose_board_move_is_limited(monkeypatch)
    with caplog.at_level(logging.ERROR):
        tracker.close_ticket("#1", "", delivered=True)  # never raises
    assert [argv[1:3] for argv in accepted] == [["issue", "close"]]
    not_moved = [r.getMessage() for r in caplog.records
                 if "BEEVERFORGE_CLOSED_CARD_NOT_MOVED" in r.getMessage()]
    assert len(not_moved) == 1 and "rate limit" in not_moved[0]


def test_a_claim_is_one_for_a_drain_that_does_not_know_the_platforms_login(
        tmp_path, monkeypatch, caplog):
    """The runner that queues a claim knows whom the platform assigns; the process that drains
    the file later (the worker's hourly round, a job of another shell) may not."""
    from beeverforge import factory

    monkeypatch.setenv("BEEVERFORGE_BOT_LOGIN", "bot")
    forge = _Forge()
    runner = _a_card_runner(tmp_path, monkeypatch, forge)
    runner.tracker._clock = _Clock(now=100.0)
    forge.current["#1"] = ["owner"]
    assert runner.tracker.assignees("#1") == ["owner"]
    runner.tracker.set_assignees("#1", ["bot"])  # the claim meets the limit
    _a_card_record(monkeypatch, {"1": [("stopped", 500.0)]})  # a person stopped the job after
    forge.limited = False
    monkeypatch.delenv("BEEVERFORGE_BOT_LOGIN")  # the draining process was told no login
    with caplog.at_level(logging.WARNING):
        applied = factory.drain_queued_effects(runner.project, tracker_for=lambda p: forge,
                                               clock=lambda: RESET)
    assert (applied, forge.applied) == (0, []), "the platform was assigned to a stopped card"
    assert sum("BEEVERFORGE_QUEUED_EFFECT_SUPERSEDED" in r.getMessage()
               for r in caplog.records) == 1
