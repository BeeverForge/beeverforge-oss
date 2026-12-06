"""#700 — the REAL `split_ticket` activity turns the forge's `RateLimited` into the error the
workflow reads: an `ApplicationError` typed `RateLimited`, the reset as its one detail, refused a
retry by the engine. The workflow tests use a stand-in activity; this is the conversion itself."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from beeverforge.adapters.rate_limit import RateLimited
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import SplitInput

RESET_AT = 1_800_000_000.0


class _Tracker:
    """A tracker whose first write hits the forge's rate limit."""
    body_limit = 60000

    def get_ticket(self, ref):
        return SimpleNamespace(title="Big thing", raw="", ref=ref)

    def find_ticket(self, *, title):
        return None

    def create_ticket(self, *, title, body):
        raise RateLimited("API rate limit exceeded", reset_at=RESET_AT)

    def ticket_url(self, ref):
        return ""

    def __getattr__(self, name):  # any other read the split makes before its first write
        return lambda *a, **k: None


async def test_the_real_split_raises_the_rate_limit_with_its_reset_and_no_retry(
        monkeypatch, tmp_path):
    from beeverforge.adapters.tracker.deferred import DeferringTracker

    project = SimpleNamespace(name="p", language="en", split_to_todo=True)
    # the tracker as the worker holds it: the fake behind the deferring wrapper, which passes a
    # create through (only the writes a card says once are queued)
    tracker = DeferringTracker(_Tracker(), path=tmp_path / "queued.json")
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(acts, "_tracker_for", lambda _p: tracker)

    inp = SplitInput(project="p", issue="37", reasons="two features",
                     children=[{"title": "a", "objective": "o", "criteria": ["c"]}])
    with pytest.raises(ApplicationError) as caught:
        await ActivityEnvironment().run(acts.split_ticket, inp)

    err = caught.value
    assert err.type == "RateLimited"
    assert list(err.details) == [RESET_AT]
    assert err.non_retryable is True
