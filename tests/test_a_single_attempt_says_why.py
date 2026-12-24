"""#1297 — an activity tried once says why: a worker that goes away ends it and the work with it.

`attempts.once` is the one way to a single attempt, and it refuses a name with no reason in the
table. The rest is held on the workflows' own objects: no module of theirs keeps a single-attempt
policy, and no function of theirs builds a policy of its own.
"""

from __future__ import annotations

import dis
import importlib
import inspect
import pkgutil
import sys
from itertools import pairwise
from types import CodeType

import pytest
from temporalio.common import RetryPolicy

from beeverforge.runtime import temporal
from beeverforge.runtime.temporal import attempts, worker

ACTIVITIES = {getattr(a, "__temporal_activity_definition").name for a in worker.WORKER_ACTIVITIES}


def _holds_a_workflow(name: str) -> bool:
    return any(inspect.isclass(v) and "__temporal_workflow_definition" in vars(v)
               for v in vars(importlib.import_module(name)).values())


MODULES = [m.name for m in pkgutil.iter_modules(temporal.__path__, f"{temporal.__name__}.")
           if _holds_a_workflow(m.name)]


def _codes(value: object):
    """The code of a function, or of every method of a class, and of what each defines inside."""
    if inspect.isclass(value):
        for member in vars(value).values():
            yield from _codes(member)
        return
    value = getattr(value, "__func__", value)
    code = getattr(inspect.unwrap(value) if callable(value) else value, "__code__", None)
    stack = [code] if code else []
    while stack:
        code = stack.pop()
        yield code
        stack.extend(c for c in code.co_consts if isinstance(c, CodeType))


def test_every_reason_is_of_an_activity_the_worker_runs():
    assert set(attempts.MUST_NOT_RUN_TWICE) <= ACTIVITIES, (
        set(attempts.MUST_NOT_RUN_TWICE) - ACTIVITIES)
    assert all(why.strip() for why in attempts.MUST_NOT_RUN_TWICE.values())


def test_a_single_attempt_with_no_reason_is_refused():
    assert attempts.once("run_job").maximum_attempts == 1
    with pytest.raises(KeyError):
        attempts.once("the_claim_id")


@pytest.mark.parametrize("name", MODULES)
def test_every_single_attempt_a_workflow_asks_for_has_its_reason(name):
    """One with none is refused inside the workflow, which would leave the job stuck there."""
    asked = set()
    for value in vars(sys.modules[name]).values():
        if getattr(value, "__module__", None) != name:
            continue
        for code in _codes(value):
            names = [i.argval for i in dis.get_instructions(code) if i.opname == "LOAD_GLOBAL"]
            asked |= {after for one, after in pairwise(names) if one == "once"}
    assert asked <= set(attempts.MUST_NOT_RUN_TWICE), asked - set(attempts.MUST_NOT_RUN_TWICE)


@pytest.mark.parametrize("name", MODULES)
def test_no_workflow_has_a_single_attempt_of_its_own(name):
    module = sys.modules[name]
    kept = [n for n, v in vars(module).items()
            if isinstance(v, RetryPolicy) and v.maximum_attempts == 1]
    assert kept == [], f"{name} keeps a single attempt with no reason: {kept}"
    built = [code.co_name for value in vars(module).values()
             if getattr(value, "__module__", None) == name
             for code in _codes(value) if "RetryPolicy" in code.co_names]
    assert built == [], f"{name} builds a retry policy inside {built}: name it in the module, or "\
                        f"ask `attempts.once`"
