"""What one Temporal namespace owns — written down, and read from the one scope the code exports.

One namespace is one deployment: its task queue, its schedules and its floor live in that
namespace and nowhere else. The ids are fixed names inside it; two deployments on two namespaces
neither share a floor nor collide on a schedule id.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.runtime.temporal import FORMER_TASK_QUEUE, TASK_QUEUE, schedule
from beeverforge.runtime.temporal.scope import (
    PER_PROJECT_SCHEDULE_PREFIXES,
    SINGLETON_SCHEDULES,
    deployment_scope,
)

ROOT = Path(__file__).resolve().parents[1]
CONFIGURATION = ROOT / "docs" / "configuration.md"


def test_the_scope_names_the_namespace_queue_schedules_and_floor(monkeypatch):
    monkeypatch.setenv("TEMPORAL_NAMESPACE", "acme.eu-west")
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_JOBS", "3")

    scope = deployment_scope()

    assert scope.namespace == "acme.eu-west"
    assert scope.task_queue == TASK_QUEUE
    assert scope.former_task_queue == FORMER_TASK_QUEUE
    assert scope.floor == 3
    assert set(scope.schedules) == set(SINGLETON_SCHEDULES)
    assert set(scope.per_project_schedules) == set(PER_PROJECT_SCHEDULE_PREFIXES)


def test_the_scope_includes_every_schedule_the_module_creates():
    """DERIVED from the schedule module's constants, so a schedule added there without being
    written down here and in the document fails this guard."""
    expected = {
        schedule.SCHEDULE_ID,
        schedule.PREVIEW_REAP_SCHEDULE_ID,
        schedule.METRICS_PURGE_SCHEDULE_ID,
        schedule.METRICS_BACKUP_SCHEDULE_ID,
        schedule.WORK_HISTORY_SCHEDULE_ID,
        schedule.COMMENTS_SCHEDULE_ID,
    }
    prefixes = {
        schedule.PRODUCT_SCHEDULE_PREFIX,
        schedule.WATCH_SCHEDULE_PREFIX,
        schedule.CARD_QUESTION_SCHEDULE_PREFIX,
        schedule.OKF_SCHEDULE_PREFIX,
    }

    assert set(SINGLETON_SCHEDULES) == expected
    assert set(PER_PROJECT_SCHEDULE_PREFIXES) == prefixes


def test_the_document_writes_down_what_a_deployment_owns_in_the_engine():
    """Criterion: written down — one namespace, its task queue, its schedules and its floor."""
    text = CONFIGURATION.read_text(encoding="utf-8")
    marker = "### One namespace is one deployment"
    assert marker in text, f"docs/configuration.md has no {marker!r} section"
    section = text[text.index(marker):]
    for stop in ("\n### ", "\n## ", "\n---"):
        if stop in section[1:]:
            section = section[:section.index(stop, 1)]

    for needed in ("TEMPORAL_NAMESPACE", TASK_QUEUE, "BEEVERFORGE_MAX_CONCURRENT_JOBS",
                   *SINGLETON_SCHEDULES, *PER_PROJECT_SCHEDULE_PREFIXES):
        assert f"`{needed}`" in section, f"the written scope does not name `{needed}`"
    assert "one deployment" in section.lower()


@pytest.mark.parametrize("floor,expected", [("1", 1), ("4", 4)])
def test_the_floor_is_the_one_the_environment_declares(monkeypatch, floor, expected):
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_JOBS", floor)

    assert deployment_scope().floor == expected
