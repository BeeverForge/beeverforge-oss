"""A pre-flight answer that carries a plan the platform can verify — for the tests that drive the
pre-flight about something else (the waits question, the sizing, the asks) and need its answer to
plan every criterion, as the one pre-flight call now does (ready-before-the-lane).

NOT A TEST FILE, so no shard owns it (CONTRIBUTING.md, "The shard table").

THE PLAN IS ONE ANY TREE VERIFIES: each criterion is proven by a new test at the repository's root,
which needs no folder and cites nothing a fixture's tree might lack.
"""

from __future__ import annotations

import json


def plan_for(criteria: int) -> list[dict]:
    """One step per criterion, each proven by a new test at the root of the code repository."""
    return [{"criterion": n, "reads": [], "changes": [],
             "creates": [f"test_criterion_{n}.py"], "check": f"new test: test_criterion_{n}.py"}
            for n in range(1, criteria + 1)]


def planned(verdict: dict | str, criteria: int = 1) -> dict | str:
    """`verdict` (a dict, or its JSON) with a plan for `criteria` criteria, unless it carries one."""
    data = json.loads(verdict) if isinstance(verdict, str) else dict(verdict)
    if "plan" not in data and "missing" not in data:
        data = {**data, "plan": plan_for(criteria), "missing": []}
    return json.dumps(data) if isinstance(verdict, str) else data
