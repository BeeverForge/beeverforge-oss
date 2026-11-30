"""#704 — the first run keeps an error's cause and its own remedy instead of cutting at 300.

A long path leading an error's text filled the 300-character cut before git's reason appeared, and
an error that carried its own remedy (`gitowner.Refused`) was handed the rehearsal's leftover-
container remedy. One test per place, driving the rehearsal's own code with the fakes of
`test_onboarding_firstrun.py`; no Docker.
"""

from __future__ import annotations

import pytest

from beeverforge import gitowner
from beeverforge.adapters.reviewer.fit import ReviewRecordsUnreadable
from beeverforge.onboarding import firstrun as fr
from tests.test_onboarding_firstrun import APPROVED, FakeAgent, FakeBox, FakeReviewer, _probes

REASON = "fatal: detected dubious ownership in repository"
LONG_PATH = "/srv/" + "very/long/path/" * 40  # well past 300 characters
LEADING = f"{LONG_PATH} — {REASON}"
REMEDY = "run `git config --global --add safe.directory` as the owner"


def _stage(run, name):
    return next(s for s in run.stages if s.name == name)


def _refused() -> gitowner.Refused:
    return gitowner.Refused(f"git refused {REASON}", REMEDY, LONG_PATH)


def _box_fails(p):
    def _explode():
        raise RuntimeError(LEADING)
    p.build_box = _explode


def _workspace_fails(p):
    p.build_box = lambda: FakeBoxRaising(RuntimeError(LEADING))


class FakeBoxRaising(FakeBox):
    def __init__(self, exc):
        super().__init__()
        self.exc = exc

    def prepare(self, **_kw):
        raise self.exc


class RaisingAgent(FakeAgent):
    def execute(self, **_kw):
        raise RuntimeError(LEADING)


class RaisingReviewer(FakeReviewer):
    def review(self, **_kw):
        raise RuntimeError(LEADING)


def _gates_fail(monkeypatch):
    from beeverforge.orchestrator.machine import JobRunner

    def _raise(*_a, **_kw):
        raise RuntimeError(LEADING)
    monkeypatch.setattr(JobRunner, "_run_validations", staticmethod(_raise))


def _records_fail(monkeypatch):
    import beeverforge.adapters.reviewer.fit as fit

    def _raise(*_a, **_kw):
        raise ReviewRecordsUnreadable(LEADING)
    monkeypatch.setattr(fit, "records_for", _raise)


def _run(place, monkeypatch):
    if place == "box":
        p, _ = _probes(reviewer=FakeReviewer())
        _box_fails(p)
        return _stage(fr.rehearse(p, consent=APPROVED), "workspace")
    if place == "workspace":
        p, _ = _probes(reviewer=FakeReviewer())
        _workspace_fails(p)
        return _stage(fr.rehearse(p, consent=APPROVED), "workspace")
    if place == "agent":
        p, _ = _probes(agent=RaisingAgent(), reviewer=FakeReviewer())
        return _stage(fr.rehearse(p, consent=APPROVED), "agent")
    if place == "gates":
        _gates_fail(monkeypatch)
        p, _ = _probes(reviewer=FakeReviewer())
        return _stage(fr.rehearse(p, consent=APPROVED), "gates")
    if place == "records":
        _records_fail(monkeypatch)
        p, _ = _probes(reviewer=FakeReviewer())
        return _stage(fr.rehearse(p, consent=APPROVED), "review")
    p, _ = _probes(reviewer=RaisingReviewer())
    return _stage(fr.rehearse(p, consent=APPROVED), "review")


PLACES = ["box", "workspace", "agent", "gates", "records", "reviewer"]


@pytest.mark.parametrize("place", PLACES)
def test_a_long_path_leading_the_error_does_not_cut_its_cause(place, monkeypatch):
    stage = _run(place, monkeypatch)
    assert not stage.ok
    assert REASON in stage.message, stage.message


def test_a_very_long_error_is_still_bounded_and_cut_in_the_middle():
    long = "HEAD-" + "x" * 5000 + "-TAIL"
    said = fr._cause(RuntimeError(long))
    assert len(said) <= fr.CAUSE_LIMIT, len(said)
    assert said.startswith("HEAD-") and said.endswith("-TAIL")
    assert fr._cause(RuntimeError("short")) == "short"


@pytest.mark.parametrize("place", ["box", "workspace"])
def test_a_refusal_that_carries_its_own_remedy_is_not_given_the_rehearsals(place):
    p, _ = _probes(reviewer=FakeReviewer())
    if place == "box":
        def _explode():
            raise _refused()
        p.build_box = _explode
    else:
        p.build_box = lambda: FakeBoxRaising(_refused())
    stage = _stage(fr.rehearse(p, consent=APPROVED), "workspace")
    assert f"git refused {REASON}" in stage.message
    assert REMEDY in stage.remedy

    assert "docker ps -a" not in stage.remedy and "leftover container" not in stage.remedy


@pytest.mark.parametrize("place", ["box", "workspace"])
def test_a_refusals_remedy_is_said_once_as_the_remedy(place):
    """`str(Refused)` joins reason, remedy and detail. Short here, so no cut hides a second copy:
    the message carries the reason and the detail, and the remedy is the stage's own field."""
    short = gitowner.Refused(f"git refused {REASON}", REMEDY, "cloning /srv/repo")
    p, _ = _probes(reviewer=FakeReviewer())
    if place == "box":
        def _explode():
            raise short
        p.build_box = _explode
    else:
        p.build_box = lambda: FakeBoxRaising(short)
    stage = _stage(fr.rehearse(p, consent=APPROVED), "workspace")
    assert f"git refused {REASON}" in stage.message and "cloning /srv/repo" in stage.message
    assert REMEDY not in stage.message, stage.message
    assert stage.remedy == REMEDY, stage.remedy


@pytest.mark.parametrize("place", ["box", "workspace"])
def test_a_refusal_whose_cause_was_not_identified_is_told_it_is_gits(place):
    """`Refused.remedy` is empty where `gitowner` did not identify the cause: that is still a git
    refusal, and the leftover-container remedy fits it no better."""
    bare = gitowner.Refused(f"git refused {REASON}", "", LONG_PATH)
    p, _ = _probes(reviewer=FakeReviewer())
    if place == "box":
        def _explode():
            raise bare
        p.build_box = _explode
    else:
        p.build_box = lambda: FakeBoxRaising(bare)
    stage = _stage(fr.rehearse(p, consent=APPROVED), "workspace")
    assert f"git refused {REASON}" in stage.message
    assert stage.remedy == fr._START_REFUSED_BY_GIT_REMEDY, stage.remedy
    # its own words, not #331's remedy for git refusing the workspace inside the box after the diff
    assert "not the box" in stage.remedy, stage.remedy
    assert stage.remedy != fr._GIT_REFUSED_REMEDY
    assert "make git usable on this workspace" not in stage.remedy


def test_a_refusals_long_reason_is_kept_before_its_detail():
    """`container.py` builds `Refused(words, detail=what)`, `words` being git's whole output. A
    reason longer than a middle cut's head keeps its end, the cause, and the detail gives way."""
    reason = ("git clone exited 128\nhint: " + "h" * 150 + "\n" + REASON)
    said = fr._cause(gitowner.Refused(reason, "", LONG_PATH))
    assert REASON in said, said
    assert said.startswith("git clone exited 128"), said
    assert len(said) <= fr.CAUSE_LIMIT, len(said)
    short = fr._cause(gitowner.Refused(f"git refused {REASON}", "", LONG_PATH))
    assert short.startswith(f"git refused {REASON} — "), short
    assert len(short) <= fr.CAUSE_LIMIT, len(short)


@pytest.mark.parametrize("place", ["box", "workspace"])
def test_any_other_start_error_still_gets_the_rehearsals_remedy(place):
    p, _ = _probes(reviewer=FakeReviewer())
    if place == "box":
        _box_fails(p)
    else:
        _workspace_fails(p)
    stage = _stage(fr.rehearse(p, consent=APPROVED), "workspace")
    assert "`docker ps -a`" in stage.remedy
