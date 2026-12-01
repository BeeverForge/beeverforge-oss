"""#823 — the first run's later stages keep a git refusal's remedy, and an error's remedy is said once.

After #822 a `gitowner.Refused` is said by its reason and detail, its remedy left to the stage's
own field; but only the box and workspace start stages took the remedy from the error. The agent,
the gate loop and the review stages gave their fixed remedy, so a refusal's remedy was said
nowhere. And an error other than a `Refused` whose text carries its own `remedy` said it twice:
once in the message, once as the remedy. Driven through the rehearsal's own code with the fakes of
`test_onboarding_firstrun.py`; no Docker.
"""

from __future__ import annotations

import pytest

from beeverforge import gitowner
from beeverforge.adapters.reviewer.fit import ReviewRecordsUnreadable
from beeverforge.onboarding import firstrun as fr
from tests.test_onboarding_firstrun import APPROVED, FakeAgent, FakeBox, FakeReviewer, _probes

REASON = "fatal: detected dubious ownership in repository"
REMEDY = "run `git config --global --add safe.directory` as the owner"
DETAIL = "cloning /srv/repo"
CAUSE = "the harness could not open its session file"


class _UnreadableRefusal(ReviewRecordsUnreadable, gitowner.Refused):
    """What the records path catches, carrying a refusal's reason, remedy and detail."""


class _CarriesRemedy(RuntimeError):
    """An error that is not a `Refused` but carries a `remedy` its text also says."""

    def __init__(self, cause: str, remedy: str):
        super().__init__(f"{cause} — {remedy}")
        self.remedy = remedy


def _refusal(kind=gitowner.Refused):
    return kind(f"git refused {REASON}", REMEDY, DETAIL)


def _stage(run, name):
    return next(s for s in run.stages if s.name == name)


class _FakeBoxRaising(FakeBox):
    def __init__(self, exc):
        super().__init__()
        self.exc = exc

    def prepare(self, **_kw):
        raise self.exc


def _agent_raising(exc):
    class _Agent(FakeAgent):
        def execute(self, **_kw):
            raise exc
    return _Agent()


def _reviewer_raising(exc):
    class _Reviewer(FakeReviewer):
        def review(self, **_kw):
            raise exc
    return _Reviewer()


def _raiser(exc):
    def _raise(*_a, **_kw):
        raise exc
    return _raise


def _run(place, exc, monkeypatch):
    """The stage `place` reports when `exc` is raised there."""
    if place == "box":
        p, _ = _probes(reviewer=FakeReviewer())
        p.build_box = _raiser(exc)
        return _stage(fr.rehearse(p, consent=APPROVED), "workspace")
    if place == "agent":
        p, _ = _probes(agent=_agent_raising(exc), reviewer=FakeReviewer())
        return _stage(fr.rehearse(p, consent=APPROVED), "agent")
    if place == "gates":
        from beeverforge.orchestrator.machine import JobRunner

        monkeypatch.setattr(JobRunner, "_run_validations", staticmethod(_raiser(exc)))
        p, _ = _probes(reviewer=FakeReviewer())
        return _stage(fr.rehearse(p, consent=APPROVED), "gates")
    if place == "records":
        import beeverforge.adapters.reviewer.fit as fit

        monkeypatch.setattr(fit, "records_for", _raiser(exc))
        p, _ = _probes(reviewer=FakeReviewer())
        return _stage(fr.rehearse(p, consent=APPROVED), "review")
    p, _ = _probes(reviewer=_reviewer_raising(exc))
    return _stage(fr.rehearse(p, consent=APPROVED), "review")


LATER = ["agent", "gates", "records", "reviewer"]


@pytest.mark.parametrize("place", LATER)
def test_a_refusal_raised_in_a_later_stage_shows_its_remedy(place, monkeypatch):
    exc = _refusal(_UnreadableRefusal if place == "records" else gitowner.Refused)
    stage = _run(place, exc, monkeypatch)
    assert not stage.ok
    assert f"git refused {REASON}" in stage.message, stage.message
    assert REMEDY not in stage.message, stage.message
    assert stage.remedy == REMEDY, stage.remedy


OWN_REMEDY = {
    "agent": "this is the harness itself",
    "gates": "the platform's own validation runner",
    "records": "check the paths `docs.constraints` names",
    "reviewer": "the reviewer is its own harness pass",
}


@pytest.mark.parametrize("place", LATER)
def test_any_other_error_in_a_later_stage_keeps_the_stages_own_remedy(place, monkeypatch):
    exc = ReviewRecordsUnreadable(CAUSE) if place == "records" else RuntimeError(CAUSE)
    stage = _run(place, exc, monkeypatch)
    assert not stage.ok
    assert CAUSE in stage.message, stage.message
    assert OWN_REMEDY[place] in stage.remedy, stage.remedy


@pytest.mark.parametrize("place", ["box", "agent"])
def test_an_errors_carried_remedy_is_said_once(place, monkeypatch):
    stage = _run(place, _CarriesRemedy(CAUSE, REMEDY), monkeypatch)
    assert not stage.ok
    assert CAUSE in stage.message, stage.message
    assert REMEDY not in stage.message, stage.message
    assert stage.remedy == REMEDY, stage.remedy


def test_cause_leaves_out_a_remedy_its_text_carries():
    said = fr._cause(_CarriesRemedy(CAUSE, REMEDY))
    assert said == CAUSE, said
    leading = fr._cause(_leading_remedy())
    assert leading == CAUSE, leading
    long = "HEAD-" + "x" * 5000 + "-TAIL"
    bounded = fr._cause(_CarriesRemedy(long, REMEDY))
    assert REMEDY not in bounded, bounded
    assert len(bounded) <= fr.CAUSE_LIMIT, len(bounded)
    assert bounded.startswith("HEAD-") and bounded.endswith("-TAIL"), bounded


def _leading_remedy():
    exc = RuntimeError(f"{REMEDY} — {CAUSE}")
    exc.remedy = REMEDY
    return exc


def test_a_remedy_the_text_does_not_carry_leaves_the_cause_whole():
    elsewhere = RuntimeError(CAUSE)
    elsewhere.remedy = REMEDY
    assert fr._cause(elsewhere) == CAUSE
    trailing = RuntimeError(f"{CAUSE} — ")
    trailing.remedy = REMEDY
    assert fr._cause(trailing) == f"{CAUSE} — "
    blank = RuntimeError(f"{CAUSE} —  ")
    blank.remedy = "  "
    assert fr._cause(blank) == f"{CAUSE} —  "
    only = RuntimeError(REMEDY)
    only.remedy = REMEDY
    assert fr._cause(only) == REMEDY
