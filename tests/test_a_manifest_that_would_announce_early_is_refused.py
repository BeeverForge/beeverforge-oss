# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.contracts import Environment, Manifest
from beeverforge.orchestrator.promotion import PromotionRunner


class _Tracker:
    def __init__(self):
        self.states, self.comments, self.reasons = [], [], []

    def set_state(self, ref, state, reason=None, *, needs_person=None):
        self.states.append(state)
        self.reasons.append(reason)

    def comment(self, ref, body):
        self.comments.append(body)


class _Forge:
    def create_tag(self, *, tag, ref):
        pass


class _Notifier:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def notify(self, *, message, level="info"):
        self.sent.append((level, message))


class _Deploys:
    """Each deploy_ref answers from its own script; the last answer repeats for ever. Every
    health_url answers healthy unless it is in `sick`, and every probe is recorded."""

    def __init__(self, *, sick: frozenset[str] = frozenset(), **scripts: list[str]):
        self.scripts = {k: list(v) for k, v in scripts.items()}
        self.reads: list[str] = []
        self.sick, self.probed = sick, []

    def deploy_status(self, *, env, ref):
        self.reads.append(env)
        script = self.scripts[env]
        return script.pop(0) if len(script) > 1 else script[0]

    def health(self, *, url, timeout=10):
        self.probed.append(url)
        return url not in self.sick


class _Clock:
    """Time that moves only when the runner sleeps."""

    def __init__(self):
        self.now = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def _runner(deploys, environments, promote, *, window=600, poll=60):
    clock = _Clock()
    runner = PromotionRunner(
        tracker=_Tracker(), forge=_Forge(), observer=deploys, notifier=_Notifier(),
        manifest=Manifest(environments=environments, promote=promote, prod_approvers=["alice"]),
        reach_window=window, reach_poll=poll, sleep=clock.sleep, clock=clock)
    return runner, clock


_CHAIN = {"staging": Environment(deploy_ref="staging"), "prod": Environment(deploy_ref="prod")}
