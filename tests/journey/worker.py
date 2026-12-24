"""The deployment's own worker, with the scripted harness in its registry and A FAST CLOCK: the
looks it takes every few minutes come every few seconds, and a worker that died is missed after
forty. Nothing else differs."""

import asyncio
import dataclasses
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from temporalio.worker import Interceptor, WorkflowInboundInterceptor, WorkflowOutboundInterceptor  # noqa: E402
from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner, SandboxRestrictions  # noqa: E402

from tests.journey import model  # noqa: E402

model.register()
from beeverforge.roles import places  # noqa: E402
from beeverforge.runtime.temporal import worker, workflow  # noqa: E402

#: a pass says it is alive every 30 s, so a dead one is known after a little more
MISSED_AFTER = timedelta(seconds=40)
workflow._CI_POLL = workflow._CI_SLOW_POLL = timedelta(seconds=3)
workflow._MAIN_IS_ASKED_AGAIN = workflow._DEPLOY_POLL = timedelta(seconds=3)
sys.modules["beeverforge.techlead.classify"].ONE_TRY_SECONDS = 3
#: a session is refused beside a box with no walls, where a job could read it: here every job is
#: the journey's own
places.why_no_session = lambda project=None: ""
_remedy_for = workflow.remedy_for


def _soon(*args, **given):
    """What the factory tries again by itself, tried in seconds and not in a quarter of an hour."""
    remedy = _remedy_for(*args, **given)
    return dataclasses.replace(remedy, wait_seconds=min(remedy.wait_seconds, 3))


workflow.remedy_for = _soon


class _Out(WorkflowOutboundInterceptor):
    def start_activity(self, input):
        if input.heartbeat_timeout and input.heartbeat_timeout > MISSED_AFTER:
            input = dataclasses.replace(input, heartbeat_timeout=MISSED_AFTER)
        return super().start_activity(input)


class _In(WorkflowInboundInterceptor):
    def init(self, outbound):
        super().init(_Out(outbound))


class FastClock(Interceptor):
    def workflow_interceptor_class(self, input):
        return _In


_real = worker.Worker


def _with_the_fast_clock(*args, **given):
    given["interceptors"] = [*(given.get("interceptors") or ()), FastClock()]
    # the workflows see the module above, not a second copy of it with the long clock
    given["workflow_runner"] = SandboxedWorkflowRunner(
        restrictions=SandboxRestrictions.default.with_passthrough_modules("beeverforge", "tests"))
    return _real(*args, **given)


worker.Worker = _with_the_fast_clock

if __name__ == "__main__":
    # the door both of the platform's entry points come through: it sets the log up, so that each
    # line carries its level
    asyncio.run(worker.born())
