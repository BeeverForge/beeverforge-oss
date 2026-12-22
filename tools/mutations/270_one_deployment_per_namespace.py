"""Mutation plan for #270 — one Temporal namespace is one deployment.

Each row takes one rule away; every row turns its named test red.
"""

TEST = "tests/test_what_a_deployment_owns_in_the_engine.py"
SCOPE = "beeverforge/runtime/temporal/scope.py"
SCHEDULE = "beeverforge/runtime/temporal/schedule.py"
CONNECTION = "beeverforge/runtime/temporal/connection.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
DOCS = "docs/configuration.md"
ENGINE_TEST = "tests/test_the_engine_is_one_deployment_per_namespace.py"
FORMER_TEST = "tests/test_an_openfactory_0_7_deployments_temporal_work_is_picked_up.py"

MUTATIONS = [
    ("the scope reads a namespace nobody configured", SCOPE,
     '        namespace=namespace(),', '        namespace="default",'),

    ("the scope leaves one schedule out", SCOPE,
     '    WORK_HISTORY_SCHEDULE_ID,\n    COMMENTS_SCHEDULE_ID,\n)',
     '    WORK_HISTORY_SCHEDULE_ID,\n)'),

    ("the scope stops reading the configured floor", SCOPE,
     '        floor=max_concurrent_jobs(),', '        floor=1,'),

    ("a schedule the module creates is not named in the scope", SCHEDULE,
     'COMMENTS_SCHEDULE_ID = "beeverforge-card-comments"\n',
     'COMMENTS_SCHEDULE_ID = "beeverforge-card-comments"\n'
     'FAKE_SCHEDULE_ID = "beeverforge-fake"\n'),

    ("the configuration document drops the floor variable from the scope", DOCS,
     "- **The floor's capacity** is `BEEVERFORGE_MAX_CONCURRENT_JOBS`, counted in that "
     "namespace: the",
     "- **The floor's capacity** is `BEEVERFORGE_FLOOR_SIZE`, counted in that namespace: the"),

    ("the connection ignores the configured namespace", CONNECTION,
     '    return os.environ.get("TEMPORAL_NAMESPACE", "default")',
     '    return "default"', ENGINE_TEST),

    ("the floor counts no running job", ACTIVITIES,
     '    return max(0, max_concurrent_jobs() - running)\n\n\nasync def _floor_free',
     '    return max(0, max_concurrent_jobs())\n\n\nasync def _floor_free', ENGINE_TEST),

    ("the scope names the former queue outside its poller", SCOPE,
     'from beeverforge.runtime.temporal import (\n    TASK_QUEUE,\n'
     '    max_concurrent_jobs,\n)',
     'from beeverforge.runtime.temporal import (\n    FORMER_TASK_QUEUE,\n'
     '    TASK_QUEUE,\n    max_concurrent_jobs,\n)',
     FORMER_TEST + "::test_nothing_new_is_started_on_the_former_queue"),
]
