"""What one Temporal namespace owns — one namespace is one deployment.

The namespace is the boundary: its task queue, its schedules and its floor live inside it and are
not shared with any other namespace. The ids are fixed names rather than namespace-prefixed, which
is safe for that same reason; two deployments on two namespaces neither share a floor nor collide on
a schedule id. A deployment owns one namespace — never register two deployments in one namespace.
"""

from __future__ import annotations

from dataclasses import dataclass

from beeverforge.runtime.temporal import (
    FORMER_TASK_QUEUE,
    TASK_QUEUE,
    max_concurrent_jobs,
)
from beeverforge.runtime.temporal.connection import namespace
from beeverforge.runtime.temporal.schedule import (
    CARD_QUESTION_SCHEDULE_PREFIX,
    COMMENTS_SCHEDULE_ID,
    METRICS_BACKUP_SCHEDULE_ID,
    METRICS_PURGE_SCHEDULE_ID,
    OKF_SCHEDULE_PREFIX,
    PREVIEW_REAP_SCHEDULE_ID,
    PRODUCT_SCHEDULE_PREFIX,
    SCHEDULE_ID,
    WATCH_SCHEDULE_PREFIX,
    WORK_HISTORY_SCHEDULE_ID,
)

#: The deployment-wide schedules this code creates by exact id.
SINGLETON_SCHEDULES = (
    SCHEDULE_ID,
    PREVIEW_REAP_SCHEDULE_ID,
    METRICS_PURGE_SCHEDULE_ID,
    METRICS_BACKUP_SCHEDULE_ID,
    WORK_HISTORY_SCHEDULE_ID,
    COMMENTS_SCHEDULE_ID,
)

#: The per-project schedule ids, each `<prefix>-<project>`.
PER_PROJECT_SCHEDULE_PREFIXES = (
    PRODUCT_SCHEDULE_PREFIX,
    WATCH_SCHEDULE_PREFIX,
    CARD_QUESTION_SCHEDULE_PREFIX,
    OKF_SCHEDULE_PREFIX,
)


@dataclass(frozen=True)
class DeploymentScope:
    """Everything one deployment owns in its Temporal namespace, read now."""

    namespace: str
    task_queue: str
    former_task_queue: str
    schedules: tuple[str, ...]
    per_project_schedules: tuple[str, ...]
    floor: int


def deployment_scope() -> DeploymentScope:
    """This process's namespace and what belongs to it: its task queue, its schedules and its
    floor, all namespace-scoped."""
    return DeploymentScope(
        namespace=namespace(),
        task_queue=TASK_QUEUE,
        former_task_queue=FORMER_TASK_QUEUE,
        schedules=SINGLETON_SCHEDULES,
        per_project_schedules=PER_PROJECT_SCHEDULE_PREFIXES,
        floor=max_concurrent_jobs(),
    )
