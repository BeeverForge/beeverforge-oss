"""What this process's own `gh` calls spent of a GitHub GraphQL budget that falls fast (#1472).

Every place the GitHub adapters run `gh` notes the call here, by KIND only: never an argument's
value, a token, a repository or a card. Each real read of the budget is compared with the one
before it, and a fast fall is said once in the log with those counts beside it. NOTHING HERE CALLS
GITHUB or adds a field to a query: a cost is used only when the answer already states it.

One process's calls: the worker and the panel server each count and judge their own."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from beeverforge.adapters import github_host

log = logging.getLogger("beeverforge.tracker.github_spend")

#: Points an hour above which a fall is said, scaled to the time between two reads. The whole
#: factory's own spend was computed at about 374 an hour (`docs/operations.md`) and the fall that
#: opened #1472 was about 4,700: 1,500 is four times the first and under a third of the second.
FAST_FALL_PER_HOUR = 1500

#: No fall is judged over less, in seconds: one costly call would read as a rate. Reads are five
#: minutes apart while there is plenty left; a little under that, so those are judged.
MIN_SPAN_S = 240

#: Two reads whose reset is this close, in seconds, are of ONE window: windows are an hour apart,
#: and an answer that rounds its reset the other way is not a new one.
SAME_WINDOW_S = 60

#: The most kinds one tally names (the rest are "other"), and the most credentials remembered.
MAX_KINDS = 32
MAX_CREDENTIALS = 32

#: The words a kind may be made of. Anything else is an argument's value and is never kept.
_GROUPS = frozenset({"api", "auth", "cache", "issue", "label", "pr", "project", "release",
                     "repo", "ruleset", "run", "search", "secret", "variable", "workflow"})
_VERBS = frozenset({"checks", "close", "comment", "create", "delete", "diff", "download", "edit",
                    "field-create", "field-list", "item-add", "item-delete", "item-edit",
                    "item-list", "link", "list", "merge", "ready", "reopen", "rerun", "review",
                    "run", "set", "status", "update-branch", "view", "watch"})


def kind_of(args: list[str]) -> str:
    """`pr view`, `api graphql`, `api rest`: what a `gh` call is, with nothing it was given."""
    if args[:1] == ["api"]:
        if "graphql" in args[1:]:
            return "api graphql"
        return "api rate_limit" if args[1:2] == ["rate_limit"] else "api rest"
    if not args or args[0] not in _GROUPS:
        return "other"
    return f"{args[0]} {args[1]}" if args[1:2] and args[1] in _VERBS else args[0]


def _spends_graphql(kind: str) -> bool:
    return kind in ("api graphql", "repo view") or kind.split()[0] in ("issue", "pr", "project")


def _stated_cost(args: list[str], p) -> int | None:
    """The `rateLimit { cost }` a GraphQL answer already carries, or None."""
    if kind_of(args) != "api graphql" or p is None or p.returncode != 0:
        return None
    try:
        return int(json.loads(p.stdout)["data"]["rateLimit"]["cost"])
    except (ValueError, KeyError, TypeError):
        return None


@dataclass
class _Kind:
    calls: int = 0
    points: int = 0
    unstated: int = 0  # calls counted as 1 point because no answer said what they cost


@dataclass
class _Budget:
    """One credential: the read a fall is measured from, and the calls made since."""

    at: float = 0.0
    remaining: int = 0
    reset: int = 0  # 0: no read yet
    tally: dict[str, _Kind] = field(default_factory=dict)
    said: bool = False  # this window has had its warning
    fast: bool = False  # the last judged read was a fast fall


class Spend:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._budgets: dict[str, _Budget] = {}  # least recently used first
        self._installations: dict[str, str] = {}
        self._lock = threading.Lock()

    def minted(self, token: str, installation: str) -> None:
        """An App's budget is the INSTALLATION's and every mint is a new token: its tokens are
        counted together."""
        with self._lock:
            self._installations[_hashed(token)] = f"installation:{installation}"
            while len(self._installations) > 8 * MAX_CREDENTIALS:
                del self._installations[next(iter(self._installations))]

    def _of(self, token: str | None) -> _Budget:
        # no token: `gh` takes the environment's, else its own login
        hashed = _hashed(token or os.environ.get(github_host.token_variable()) or "")
        key = self._installations.get(hashed, hashed)
        budget = self._budgets.pop(key, None) or _Budget()
        self._budgets[key] = budget
        while len(self._budgets) > MAX_CREDENTIALS:
            del self._budgets[next(iter(self._budgets))]
        if budget.reset and self._clock() >= budget.reset:
            budget = self._budgets[key] = _Budget()
        return budget

    def note(self, token: str | None, args: list[str], p=None) -> None:
        """One `gh` call that was run, and its answer when there is one."""
        kind, cost = kind_of(args), _stated_cost(args, p)
        spends = _spends_graphql(kind)  # of the call itself: "other" would say it spends nothing
        with self._lock:
            tally = self._of(token).tally
            if kind not in tally and len(tally) >= MAX_KINDS:
                kind = "other"
            entry = tally.setdefault(kind, _Kind())
            entry.calls += 1
            if cost is not None:
                entry.points += cost
            elif spends:
                entry.points += 1
                entry.unstated += 1

    def read(self, token: str | None, *, remaining: int, limit: int, reset: int) -> None:
        """A budget GitHub has just answered. Says a fast fall since the read before it."""
        with self._lock:
            budget = self._of(token)
            now = self._clock()
            if not reset:
                return
            another = abs(reset - budget.reset) > SAME_WINDOW_S
            if another or remaining > budget.remaining:  # a new window: no fall
                if another:
                    budget.said = budget.fast = False
                budget.at, budget.remaining, budget.reset = now, remaining, reset
                budget.tally = {}
                return
            span = now - budget.at
            if span < MIN_SPAN_S:
                return
            fell = budget.remaining - remaining
            fast = fell * 3600 > FAST_FALL_PER_HOUR * span
            say = fast and (budget.fast or not budget.said)
            tally = budget.tally
            budget.at, budget.remaining, budget.tally = now, remaining, {}
            budget.fast, budget.said = fast, budget.said or fast
        if say:
            _warn(fell, span, remaining, limit, tally)

    def clear(self) -> None:
        with self._lock:
            self._budgets.clear()
            self._installations.clear()


def _hashed(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _warn(fell: int, span: float, remaining: int, limit: int, tally: dict[str, _Kind]) -> None:
    ordered = sorted(tally.items(), key=lambda kv: (-kv[1].points, -kv[1].calls, kv[0]))
    calls = ", ".join(f"{kind} x{k.calls} ({k.points} points)" for kind, k in ordered) or "none"
    own = sum(k.points for k in tally.values())
    if own >= fell:
        rest = f"They account for all of it ({own} points)."
    else:
        rest = (f"They account for {own} points; the other {fell - own} were spent by something "
                "else using the same credential: an agent's own `gh` inside a job, another tool "
                "or deployment on the same account, or this deployment's other processes, which "
                "count only their own calls.")
    if any(k.unstated for k in tally.values()):
        rest += " A call whose answer states no cost is counted as 1 point and may have cost more."
    log.warning("BEEVERFORGE_GITHUB_BUDGET_FALLING GitHub's GraphQL budget fell %d points in %d "
                "minutes (%d of %d left). This process's own `gh` calls in that time: %s. %s",
                fell, round(span / 60), remaining, limit, calls, rest)


SPEND = Spend()
