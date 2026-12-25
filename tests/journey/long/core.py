"""STAGES, CHECKS AND THE BUDGET. A stage is an object with a `key`, a `title` and `run(run)`; the
run plays them in order and stops at the first that fails. NOTHING IS RETRIED TO GREEN: an action is
performed once, and what is waited for is a state, never a second attempt."""

from __future__ import annotations

import json
import signal
import traceback
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Protocol

from tests.journey.long.world import World

#: the owner's decision of 2026-10-11 (#21): a run that passes six hours fails, with its evidence
BUDGET_SECONDS = 6 * 3600
#: the whole clean-up, whatever hangs in it: less than the workflow's `timeout --kill-after`, with
#: room left for the report
CLEANUP_SECONDS = 20 * 60
PASSED, FAILED, NOT_RUN = "passed", "failed", "not run"


class StageFailed(Exception):
    """A stage cannot go on: what was expected did not happen."""


class BudgetExceeded(StageFailed):
    pass


class Interrupted(KeyboardInterrupt):
    """Ctrl-C or SIGTERM."""


class Stage(Protocol):
    key: str
    title: str

    def run(self, run: Run) -> None: ...


#: an invariant reads the whole run and returns its breaches; asked after every stage, a failed
#: one too: what a person was shown is evidence either way
Invariant = Callable[["Run"], list[str]]


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class StageResult:
    key: str
    title: str
    verdict: str = NOT_RUN
    seconds: float = 0.0
    started: str = ""
    why: str = ""
    checks: list[Check] = field(default_factory=list)


@dataclass
class Run:
    """Everything one run knows, and everything its report says."""

    world: World
    candidate: str
    budget: float = BUDGET_SECONDS
    stages: list[StageResult] = field(default_factory=list)
    #: `(who, text)` in the order it was said
    transcript: list[tuple[str, str]] = field(default_factory=list)
    #: name → a record as the platform's reader answered it
    records: dict[str, object] = field(default_factory=dict)
    verdicts: list[dict] = field(default_factory=list)
    #: source → each call's cost; None is a call whose cost nobody said
    costs: dict[str, list[float | None]] = field(default_factory=dict)
    commands: list[str] = field(default_factory=list)
    logs: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    #: what the teardown could not take down
    left_behind: list[str] = field(default_factory=list)
    #: `(where, text)` of every refusal a person or the operator was given
    refusals: list[tuple[str, str]] = field(default_factory=list)
    #: what a stage hands a later one
    state: dict = field(default_factory=dict)
    #: values that no page and no file of the report may carry
    secrets: set[str] = field(default_factory=set)
    interrupted: bool = False
    #: when the clean-up ends, once it has started
    cleanup_until: float | None = None

    def __post_init__(self) -> None:
        self.started = self.world.stamp()
        self.deadline = self.world.now() + self.budget

    # ── the budget ──
    def remaining(self) -> float:
        """Seconds left, as the timeout of the next call; raises when there are none."""
        left = self.deadline - self.world.now()
        if left <= 0:
            raise BudgetExceeded(f"the run passed its budget of {self.budget / 3600:g} hours")
        return left

    def start_cleanup(self) -> None:
        self.cleanup_until = self.world.now() + CLEANUP_SECONDS

    def within(self, cap: float) -> float:
        """The timeout of one call of the clean-up: its own cap, or what is left of the whole."""
        left = self.cleanup_until - self.world.now()
        if left <= 0:
            raise BudgetExceeded(f"the clean-up's {CLEANUP_SECONDS // 60} minutes are spent")
        return min(cap, left)

    def wait_for(self, what: str, probe: Callable[[], object], *, within: float,
                 every: float = 10) -> object:
        """What `probe` answers once it is truthy. It waits for a state; a probe that raises
        ends the stage."""
        until = self.world.now() + within
        while True:
            self.remaining()
            if found := probe():
                return found
            if self.world.now() >= until:
                raise StageFailed(f"{what}: not within {within / 60:.0f} minutes")
            self.world.sleep(every)

    # ── what was found ──
    def check(self, name: str, ok: object, detail: object = "") -> bool:
        """A fact about the stage in course. All of a stage's facts are read; a false one fails it
        when the stage ends."""
        self.stages[self._at].checks.append(Check(name, bool(ok), str(detail)[:2000]))
        return bool(ok)

    def require(self, name: str, ok: object, detail: object = "") -> None:
        """A fact the rest of the stage stands on."""
        if not self.check(name, ok, detail):
            raise StageFailed(f"{name}: {str(detail)[:500]}" if detail else name)

    def said(self, who: str, text: str) -> None:
        self.transcript.append((who, text))

    def refused(self, where: str, text: str) -> None:
        if (where, text) not in self.refusals:
            self.refusals.append((where, text))

    def cost(self, source: str, usd: float | None) -> None:
        self.costs.setdefault(source, []).append(usd)

    @property
    def passed(self) -> bool:
        return (bool(self.stages) and all(s.verdict == PASSED for s in self.stages)
                and not self.left_behind and not self.interrupted)


def play(run: Run, stages: Sequence[Stage], invariants: Sequence[Invariant] = ()) -> None:
    """The stages in order. A failed one, the budget or an interrupt ends the run; the rest stay
    `not run`. Never raises: the caller takes down and writes the report either way."""
    run.stages = [StageResult(s.key, s.title) for s in stages]
    for at, stage in enumerate(stages):
        result, run._at = run.stages[at], at
        began, result.started = run.world.now(), run.world.stamp()
        try:
            run.remaining()
            stage.run(run)
            run.remaining()
            wrong = [c.name for c in result.checks if not c.ok]
            if wrong:
                raise StageFailed("not as expected: " + "; ".join(wrong))
            result.verdict = PASSED
        except KeyboardInterrupt:
            run.interrupted = True
            result.verdict, result.why = FAILED, "interrupted"
        except StageFailed as failed:
            result.verdict, result.why = FAILED, str(failed)
        except Exception as exc:  # noqa: BLE001 — the harness's own defect is a failed run too
            if run.world.now() >= run.deadline:
                result.verdict = FAILED
                result.why = f"the run passed its budget of {run.budget / 3600:g} hours ({exc!r})"
            else:
                result.verdict, result.why = FAILED, f"{type(exc).__name__}: {exc}"
                run.logs[f"{stage.key}-traceback"] = traceback.format_exc()
        if not run.interrupted:
            _ask_invariants(run, result, invariants)
        result.seconds = run.world.now() - began
        print(f"{result.verdict:<8} {stage.key} ({result.seconds:.0f}s) {result.why[:300]}",
              flush=True)
        if result.verdict != PASSED:
            return


def _ask_invariants(run: Run, result: StageResult, invariants: Sequence[Invariant]) -> None:
    """Each on its own: one that cannot be asked is a breach, and the others are still asked. A
    breach is checked on the stage, with its evidence and the time, and fails it."""
    breaches = []
    for invariant in invariants:
        try:
            breaches += invariant(run)
        except KeyboardInterrupt:
            # …and the stage did not pass, or the run would go on to the next one and spend more
            run.interrupted = True
            result.verdict = FAILED
            result.why = f"{result.why}; interrupted" if result.why else "interrupted"
            break
        except Exception as exc:  # noqa: BLE001 — not asked is not held
            name = getattr(invariant, "__name__", "invariant")
            breaches.append(f"{name} could not be asked: {exc}")
    for breach in breaches:
        run.check("invariant", False, f"after {result.key}, {run.world.stamp()}: {breach}")
    if breaches:
        result.verdict = FAILED
        said = "invariant: " + "; ".join(b[:300] for b in breaches)
        result.why = f"{result.why}; {said}" if result.why else said


@contextmanager
def interruptible() -> Iterator[None]:
    """The first SIGINT or SIGTERM raises `Interrupted`, so both reach the teardown; the next
    ones are ignored. `timeout` signals the whole group and `make` passes its own on, and a second
    one raised while the first unwinds would get past the teardown."""
    def stop(signum, frame):
        for s in (signal.SIGINT, signal.SIGTERM):
            signal.signal(s, signal.SIG_IGN)
        raise Interrupted(signal.Signals(signum).name)

    before = {s: signal.signal(s, stop) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for s, handler in before.items():
            signal.signal(s, handler)


@contextmanager
def uninterruptible() -> Iterator[None]:
    """A second Ctrl-C does not cut the teardown short. The commands it runs inherit this."""
    before = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for s, handler in before.items():
            signal.signal(s, handler)


def parsed(text: str) -> object:
    """The first JSON document in `text`, past any line a command printed before it."""
    for at, char in enumerate(text):
        if char == "{" and (at == 0 or text[at - 1] == "\n"):
            try:
                return json.JSONDecoder().raw_decode(text[at:])[0]
            except ValueError:
                continue
    raise StageFailed(f"no JSON in: {text[-800:]}")
