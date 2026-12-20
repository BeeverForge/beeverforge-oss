"""A job's worktree marker outlasts the longest job the CONFIGURED timeouts allow (#94).

`JOB_MARKER_MAX_AGE` was a fixed day, longer than the default `ACTIVITY_CEILING` (4 h 30 then). An
operator who raises `BEEVERFORGE_AGENT_TIMEOUT` past about 23.5 h made the marker expire while the
job still ran, and the next sync swapped its `.git`. The bound is now derived from the ceiling: the
larger of a day and the ceiling plus a margin.

Environment is set and the modules reloaded; the marker's age is its mtime. No sleeping.
"""

from __future__ import annotations

import importlib
import os
import time

import pytest

from beeverforge.adapters import gitworktrees
from beeverforge.adapters.sandbox import timeouts
from beeverforge.runtime.repo_cache import RepoCache
from tests.test_a_cache_sync_never_pulls_the_git_directory_out_from_under_a_running_job import (
    Origin,
    _head,
    _job,
    _marker,
)

DAY = 24 * 60 * 60
HOUR = 60 * 60


@pytest.fixture
def raised_timeout(monkeypatch):
    """`BEEVERFORGE_AGENT_TIMEOUT` of 30 h, modules reloaded; restored afterwards. Only the
    variable is undone, never the autouse fixtures' patches on the same `monkeypatch`."""
    try:
        with monkeypatch.context() as raised:
            raised.setenv("BEEVERFORGE_AGENT_TIMEOUT", str(30 * HOUR))
            importlib.reload(timeouts)
            importlib.reload(gitworktrees)
            yield
    finally:
        importlib.reload(timeouts)
        importlib.reload(gitworktrees)


def test_with_the_default_timeouts_the_job_markers_bound_outlasts_the_ceiling():
    expected = timeouts.job_marker_max_age()
    assert expected == max(DAY, timeouts.ACTIVITY_CEILING + timeouts.JOB_MARKER_MARGIN)
    assert gitworktrees.JOB_MARKER_MAX_AGE == expected


def test_the_bound_is_a_day_until_the_ceiling_plus_the_margin_passes_it():
    assert timeouts.job_marker_max_age(ceiling=DAY - timeouts.JOB_MARKER_MARGIN) == DAY
    assert timeouts.job_marker_max_age(ceiling=DAY) == DAY + timeouts.JOB_MARKER_MARGIN


def test_a_raised_agent_timeout_raises_the_bound_past_the_ceiling(raised_timeout):
    assert timeouts.ACTIVITY_CEILING > DAY
    assert gitworktrees.JOB_MARKER_MAX_AGE > timeouts.ACTIVITY_CEILING


def test_a_marker_younger_than_a_raised_ceiling_still_holds_the_cache(tmp_path, raised_timeout):
    origin = Origin(tmp_path)
    cache = RepoCache(root=tmp_path / "cache")
    served = cache.sync("p", origin.url, "main")
    before = _head(served)
    _, ws = _job(tmp_path, served, origin)
    marker = _marker(ws.path)
    assert marker.exists()
    then = time.time() - (timeouts.ACTIVITY_CEILING - 60)
    assert timeouts.ACTIVITY_CEILING - 60 > DAY
    os.utime(marker, (then, then))

    origin.advance()
    cache.sync("p", origin.url, "main")

    assert _head(served) == before, "a marker younger than the configured ceiling did not hold"


def test_a_turns_marker_keeps_its_own_shorter_bound(raised_timeout):
    assert gitworktrees.TURN_MARKER_MAX_AGE == 30 * 60
