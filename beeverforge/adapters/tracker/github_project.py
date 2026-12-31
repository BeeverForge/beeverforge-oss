"""GitHub Projects v2 board integration — align the card's Status with the job state.

The framework's states must be reflected on the real board the human watches, not
just as issue labels. This moves the item's single-select **Status** field via the
`gh project` CLI. Project/field/option/item ids are resolved once and cached.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import datetime

from beeverforge.adapters import github_host, github_spend
from beeverforge.adapters.board.columns import CANONICAL_COLUMNS, legacy_spellings
from beeverforge.adapters.github_cli import LoginRefused, credential_of, nothing_named, refused
from beeverforge.adapters.rate_limit import RateLimited, rate_limited
from beeverforge.adapters.tracker.base import Budget, BudgetUnreadable
from beeverforge.contracts import JobState
from beeverforge.contracts.in_part import (
    WHOLE_BOARD_MAX,
    ListInPart,
    list_of,
    map_of,
    stopped_at,
    why_in_part,
)
from beeverforge.contracts.refs import qualify_ref, ref_number, split_repo_ref
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.tracker.github_project")

#: How many cards the CLI's own listing is asked for. Not a setting, and not higher: it spends one
#: request of the credential's hourly 5,000 per card, for every read, on the credential every job
#: shares. Reached only by a board neither GraphQL root answers, and past it the read is in part.
_CLI_MAX = 800

#: The DEFAULT column names — what a board created by the platform's own template uses. A client
#: whose board says "A Fazer" / "Fazendo" overrides them per key in the registry's tracker
#: options (`columns:`), exactly the model the Jira adapter has always used (`status_map`); the
#: STATES stay closed, only the LABELS open (C-14, ADR-0022 §4).
#:
#: THE PLATFORM'S VOCABULARY, READ FROM ITS NEUTRAL HOME (`adapters/board/columns.py`) rather than
#: spelled again here. This board's defaults ARE the canonical columns because the platform
#: creates this board; the Azure row's are its own (`adapters/board/azure_devops.py`), which is
#: what a vendor whose board already exists is entitled to. A copy is taken so a caller mutating
#: this dict cannot reach the table every other axis reads.
#:
#: SO A NAME HERE IS NOT A COLUMN THE BOARD HAS (#753). `needs_review` joined the vocabulary in
#: 0.7, which puts "Needs Review" in this map on every deployment, including every board created
#: before it with six Status options. "Mapped" on this row is therefore read off the board's own
#: options (`set_status`), never off this dict.
DEFAULT_COLUMNS: dict[str, str] = dict(CANONICAL_COLUMNS)

_PARK = CANONICAL_COLUMNS["needs_action"]

# framework state -> board Status option name — the DEFAULT rendering, kept because callers and
# tests read it as the canonical answer for an unconfigured board.
STATUS_MAP: dict[JobState, str] = {
    JobState.TODO: "TO-DO",
    JobState.READY: "TO-DO",
    JobState.SPEC_VALIDATION: "In progress",
    JobState.PREPARING: "In progress",
    JobState.PLANNING: "In progress",
    JobState.IMPLEMENTING: "In progress",
    JobState.VALIDATING: "In progress",
    JobState.REPAIRING: "In progress",
    JobState.REVIEWING: "In review",
    JobState.PR_OPEN: "In review",
    # Parked waiting on a HUMAN decision → a dedicated column, NOT Backlog: a ticket that needs
    # you must never hide among the ones you haven't started. The "why" is in the ticket's
    # comment. (A rate-limit PAUSED job auto-resumes and isn't mapped here — it stays "In
    # progress".) Falls back to Backlog if the board has no such column (set_status no-ops).
    JobState.NEEDS_REFINEMENT: _PARK,
    JobState.ON_HOLD: _PARK,
    JobState.BLOCKED: _PARK,  # parked on a DecisionRequest — options are in the ticket
    JobState.FAILED: _PARK,
    JobState.NEEDS_WORKFLOW_CHANGE: _PARK,  # a person applies the dropped workflow patch
    JobState.MERGED: "In review",  # merged → deploying/verifying, still overseen
    JobState.STAGING_VERIFYING: "In review",
    # A PRODUCTION GATE IS A PERSON (#166) — `view.ATTENTION_STATES` has always named it, so the
    # floor said "Needs you" while this board said "In review" about the one gesture that puts
    # software in front of real users. Kept in step with `STATE_KEYS` by the guard that caught
    # this edit one-sided.
    JobState.AWAITING_PROD_APPROVAL: _PARK,
    JobState.PROD_RELEASING: "In review",  # approved, being tagged and watched, like the next
    JobState.PROD_VERIFYING: "In review",
    JobState.ROLLING_BACK: "In review",  # still the platform's to do; a park follows
    JobState.DONE: "Done",
    # A human took it off the floor. Open work nobody is working on — not shipped, not waiting.
    JobState.SKIPPED: "Backlog",
}


#: What `gh` says when it cannot decide whether a `--owner` login is a user or an organisation.
#: It resolves both in one GraphQL document, and a token without `read:org` — which a PERSONAL
#: account has no reason to carry — fails the organisation half and takes the whole answer with
#: it. Measured in the pilot (2026-08-13): a board this platform had just CREATED for
#: `solo-dev` could not be read back, while creation succeeded because that path asks our own
#: GraphQL and falls through to the user query.
_UNKNOWN_OWNER = "unknown owner type"


def _as_me(args: list[str]) -> list[str] | None:
    """The same command addressed at `@me`, or None when it names no `--owner`."""
    if "--owner" not in args:
        return None
    retry = list(args)
    retry[retry.index("--owner") + 1] = "@me"
    return retry


def credential_key(token: str | None) -> str:
    """Who a GraphQL budget belongs to, as a key that is safe to keep: a hash of the credential,
    never the secret itself (a log line or a repr of the hold must not carry a token). No token is
    the machine's own login, one more credential. A re-minted App token is a new key, which costs
    one refusal to learn again, never a hold on a credential that is not spent."""
    return hashlib.sha256((token or "").encode()).hexdigest()


class _GraphqlHold:
    """GitHub's GraphQL budget, spent: that CREDENTIAL's GraphQL calls wait for the reset (#728).

    The budget is the INSTALLATION's, shared by every worker and lane on the token, and REST
    `/rate_limit` cannot see it spent (it reported 1,947 of 5,000 while GraphQL answered
    `graphql_rate_limit`). So the only witness is the refusal itself: it is kept here until its
    reset, KEYED BY CREDENTIAL (a worker serves several installations, and one spent must not hold
    the others), and the calls made meanwhile are answered from here, without spending a call."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._until: dict[str, float] = {}
        self._lock = threading.Lock()

    def hold(self, token: str | None, reset_at: float) -> None:
        key = credential_key(token)
        with self._lock:
            self._until[key] = max(self._until.get(key, 0.0), reset_at)

    def until(self, token: str | None) -> float | None:
        """The epoch second this credential's hold ends, or None when it is not held."""
        key = credential_key(token)
        with self._lock:
            until = self._until.get(key, 0.0)
            if until > self._clock():
                return until
            self._until.pop(key, None)
            return None

    def clear(self) -> None:
        with self._lock:
            self._until.clear()


class _MetaCache:
    """The board metadata of this process, per `(owner, project number)`, for `ttl` seconds (#728).

    Every activity builds its own tracker and board, so the per-instance memo never helped: each
    one paid for the project and its fields again. One fetch serves them all until the entry ages
    out, which is also when a renamed column is noticed. The lock makes two lanes that miss at
    once fetch once; a failed fetch caches nothing."""

    def __init__(self, ttl: float = 300.0, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl
        self._clock = clock
        self._entries: dict[tuple[str, str], tuple[float, tuple[str, list[dict]]]] = {}
        self._lock = threading.Lock()

    def _fresh(self, key: tuple[str, str]) -> tuple[str, list[dict]] | None:
        entry = self._entries.get(key)
        if entry and self._clock() - entry[0] < self._ttl:
            return entry[1]
        return None

    def get_or_fetch(self, key: tuple[str, str],
                     fetch: Callable[[], tuple[str, list[dict]]]) -> tuple[str, list[dict]]:
        with self._lock:
            meta = self._fresh(key)
            if meta is None:
                meta = fetch()
                self._entries[key] = (self._clock(), meta)
            return meta

    def put(self, key: tuple[str, str], meta: tuple[str, list[dict]]) -> None:
        with self._lock:
            self._entries[key] = (self._clock(), meta)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


#: How long one board read made only to SHOW the board serves this process's other such readers
#: (#1472), in seconds. A read that decides a write never takes it: `columns()` and
#: `items_in_status` always ask GitHub, `columns()` whether the board changed (`_KeptBoards`).
BOARD_SHARED_FOR_S = 30.0

#: How long this process keeps what GraphQL said is left of its own budget (#1472), in seconds:
#: asking costs a point, and the panel's two readers asked about twice a minute.
RATE_SHARED_FOR_S = 300.0


class _Shared:
    """Answers of this process, each kept for `ttl` seconds under its key.

    `drop` forgets them all, and also discards the answer of a fetch that was in flight when it
    was called: that one may predate the write. Two readers that miss at once fetch once."""

    def __init__(self, ttl: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl
        self._clock = clock
        self._entries: dict = {}
        self._locks: dict = {}
        self._generation = 0
        self._lock = threading.Lock()

    def get(self, key, fetch: Callable, keep: Callable) -> object:
        """The kept answer for `key`, else `fetch()`, kept when `keep` says it is one to keep."""
        with self._lock:
            fetching = self._locks.setdefault(key, threading.Lock())
        with fetching:
            with self._lock:
                entry = self._entries.get(key)
                if entry and self._clock() - entry[0] < self._ttl:
                    return copy.copy(entry[1])
                generation = self._generation
            value = fetch()
            with self._lock:
                if generation == self._generation and keep(value):
                    self._entries[key] = (self._clock(), value)
            return copy.copy(value)

    def drop(self) -> None:
        with self._lock:
            self._generation += 1
            self._entries.clear()


_HOLD = _GraphqlHold()
_META_CACHE = _MetaCache()
_SHARED_BOARD = _Shared(BOARD_SHARED_FOR_S)
_SHARED_RATE = _Shared(RATE_SHARED_FOR_S)


#: A whole board kept is not taken again after this long, in seconds, whatever its date says: a
#: repository renamed moves no card, and its cards carry its name.
BOARD_KEPT_FOR_S = 600.0

#: A board that changed this recently, in seconds, is not kept. Its date is written to the second,
#: by GitHub's clock: a card moved in the second of the read would carry the date already seen.
BOARD_SETTLED_S = 60.0


class _KeptBoards:
    """The last whole read of each board, and what the board said of itself when it was read
    (`_BOARD_SAYS`): the date of its last change, how many cards it holds, its columns.

    NEVER AN ANSWER BY ITSELF. A reader asks the board what it says now, and takes the kept cards
    only when that is word for word what it said then (#948): five pages on a board of four hundred
    cards, one after another, became one question. A write of this process drops them all."""

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], float] = time.time) -> None:
        self._clock, self._now = clock, now
        self._kept: BoundedDict = BoundedDict(64)
        self._generation = 0
        self._lock = threading.Lock()

    def begun(self) -> int:
        """Hold this from before a read to `keep`: a write in between makes the read an old one."""
        with self._lock:
            return self._generation

    def of(self, key) -> tuple[str, dict, list[dict]] | None:
        """`(root, what it said, its cards)`, or None when there is none to ask about."""
        with self._lock:
            kept = self._kept.get(key)
            if kept is None or self._clock() - kept[0] >= BOARD_KEPT_FOR_S:
                return None
            return kept[1]

    def keep(self, key, begun: int, root: str, said: dict, cards: list[dict]) -> None:
        try:
            changed = datetime.fromisoformat(str(said.get("updatedAt") or "")).timestamp()
        except ValueError:
            return      # a board that does not say when it changed cannot be asked whether it did
        if self._now() - changed < BOARD_SETTLED_S:
            return
        with self._lock:
            if begun == self._generation:
                self._kept[key] = (self._clock(), (root, said, cards))

    def drop(self) -> None:
        with self._lock:
            self._generation += 1
            self._kept.clear()


_KEPT_BOARDS = _KeptBoards()

#: What a board says of itself, asked with its cards and by itself: its id, when anything on it last
#: changed (a card added, moved or given a value), and its columns.
_BOARD_SAYS = """id updatedAt
            field(name:"Status") {
              ... on ProjectV2SingleSelectField { id options { id name } }
            }"""


def _said_by(project: dict) -> dict:
    """What a board said of itself in an answer, how many cards it holds included: one taken off it
    leaves no date anywhere."""
    return {**{name: project.get(name) for name in ("id", "updatedAt", "field")},
            "totalCount": (project.get("items") or {}).get("totalCount")}


def _writes(args: list[str]) -> bool:
    """Can this `gh` call change what a board read answers? Unsure counts as a write: that costs
    one more read, the other mistake shows a card where it no longer is."""
    if args[:2] == ["api", "graphql"]:
        return any(a.startswith("query=") and a[6:].lstrip().startswith("mutation") for a in args)
    if args[:1] == ["api"]:
        for flag in ("-X", "--method"):
            if flag in args[:-1]:
                return args[args.index(flag) + 1].upper() != "GET"
        return any(a in ("-f", "-F", "--field", "--raw-field", "--input") for a in args)
    return args[1:2] not in (["view"], ["list"], ["item-list"], ["field-list"], ["checks"],
                             ["diff"], ["status"])


def drop_shared_board_after(args: list[str]) -> None:
    """Called after every `gh` call of this process's GitHub adapters: a write, whether or not it
    answered well, drops the shared board reads."""
    if _writes(args):
        _SHARED_BOARD.drop()
        _KEPT_BOARDS.drop()


def _is_graphql(args: list[str]) -> bool:
    """Does this `gh` call spend the GraphQL budget? `gh project`, `gh issue` and `gh pr` are
    GraphQL underneath."""
    return args[:2] == ["api", "graphql"] or args[:1] in (["project"], ["issue"], ["pr"])


def _held(args: list[str], until: float) -> subprocess.CompletedProcess:
    """The answer to a GraphQL call made while the budget is spent: a refusal that names the hold
    and carries its reset, so `rate_limited` raises it as `RateLimited` like the forge's own."""
    when = datetime.fromtimestamp(until).astimezone().isoformat(timespec="seconds")
    log.warning("BEEVERFORGE_GITHUB_GRAPHQL_HELD gh %s held until %s", " ".join(args[:2]), when)
    return subprocess.CompletedProcess(
        ["gh", *args], 1, stdout="",
        stderr=("BEEVERFORGE_GITHUB_GRAPHQL_HELD: GitHub's GraphQL rate limit is spent "
                f"(graphql_rate_limit); this credential's GitHub calls are held until {when} "
                "and no call was made.\n"
                f"x-ratelimit-reset: {int(until) + 1}\n"))


def held_call(args: list[str], token: str | None) -> subprocess.CompletedProcess | None:
    """The refusal a GraphQL call gets while its credential's budget is spent, or None to go on.
    Shared by the board and the issue tracker: one hold, whoever asks."""
    until = _HOLD.until(token) if _is_graphql(args) else None
    return _held(args, until) if until else None


def note_refusal(args: list[str], p: subprocess.CompletedProcess, token: str | None) -> bool:
    """Hold this credential's GraphQL calls when `p` says its budget is spent; True if it did."""
    if not _is_graphql(args) or p.returncode == 0:
        return False
    spent = rate_limited(p)
    if spent is None:
        return False
    _HOLD.hold(token, spent.reset_at)
    log.warning("BEEVERFORGE_GITHUB_GRAPHQL_HELD the GraphQL budget is spent — holding "
                "this credential's GitHub calls until epoch %d", int(spent.reset_at))
    return True


def _run_gh(args: list[str], token: str | None):
    """One `gh` call, retried once as `@me` when gh cannot type the owner.

    THE RETRY IS THE PERSONAL-ACCOUNT PATH, not a workaround for a broken credential: `@me` is
    gh's own spelling for "the authenticated user", and it needs no organisation scope. It is
    tried ONLY on that one error string, so a real permission failure still surfaces as itself
    rather than being retried into a confusing second message."""
    # NEVER A GUESSED OWNER (`adapters/github_cli.py`): an empty `--owner` is the logged-in
    # account's projects, not the client's, and is answered as a failed call before `gh` runs
    why = nothing_named(args)
    if why:
        log.warning("BEEVERFORGE_GH_NOTHING_NAMED %s", why)
        return refused(args, why)
    held = held_call(args, token)
    if held is not None:
        return held
    p = None
    try:
        p = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60,
                           env=github_host.gh_env(token))
    except FileNotFoundError:
        raise RuntimeError(
            "the `gh` CLI is not installed — the GitHub board speaks through it. Install it "
            "(https://cli.github.com) and run `gh auth login`.") from None
    finally:
        drop_shared_board_after(args)  # a write that timed out may still have landed
        github_spend.SPEND.note(token, args, p)
    note_refusal(args, p, token)
    if p.returncode != 0 and _UNKNOWN_OWNER in (p.stderr or "").lower():
        retry = _as_me(args)
        if retry is not None:
            log.info("gh could not type the owner of this board — retrying as `@me` (a personal "
                     "account's board needs no organisation scope)")
            second = None
            try:
                second = subprocess.run(["gh", *retry], capture_output=True, text=True,
                                        timeout=60, env=github_host.gh_env(token))
            except FileNotFoundError:  # pragma: no cover — the first call would have raised
                return p
            finally:
                drop_shared_board_after(retry)
                github_spend.SPEND.note(token, retry, second)
            if second.returncode == 0:
                return second
    return p


def _gh_json(args: list[str], token: str | None = None) -> dict:
    p = _run_gh(args, token)
    if p.returncode != 0:
        message = f"gh {' '.join(args)} failed: {p.stderr}"
        raise rate_limited(p, message) or RuntimeError(message)
    return json.loads(p.stdout)


class BoardUnreadable(RuntimeError):
    """The board could not be READ — as opposed to living under a different root, or being empty.

    Its own type because the caller's answer differs: a wrong root is retried under the other one,
    an unreadable board is reported. Never turned into an empty list — a board nobody could read
    is not a board with no cards, which is the conflation this codebase pays for everywhere."""


#: What the FORGE says when the root we guessed is simply the wrong one. A project owned by a
#: person answers `organization(login:)` with NOT_FOUND, and an org's answers `user(login:)` the
#: same way — that is an ANSWER, and the caller's move is to try the other root.
#:
#: Everything NOT in this list is the call FAILING: a 502/503, a timeout, a revoked token, a
#: rate-limit. None of those is evidence about which root owns the board.
_WRONG_ROOT = ("not_found", "could not resolve to an organization",
               "could not resolve to a user", "type_mismatch")


def _is_wrong_root(message: str) -> bool:
    """Does this error mean "the board is not under this root", or that the call failed? (#132)

    Matched on the FORGE's own words, and TEXT NOBODY RECOGNISES IS READ AS A FAILURE, not as a
    wrong root: the safe direction is refusing to buy the hundredfold read, because the cost of
    guessing wrong in the other direction is the quota disappearing on the worst possible day."""
    said = (message or "").lower()
    return any(marker in said for marker in _WRONG_ROOT)


#: Below this many API calls left, the poller stops taking cards. GITHUB'S OWN NUMBER, kept here:
#: a board scan plus a job start spend a handful of calls, so the cushion keeps real work alive
#: while polls stop; the hourly reset restores it. It travels on `Budget.floor` and the core
#: carries no copy — `poller._RATE_FLOOR` and the doctor's `max(200, limit // 10)` were two
#: thresholds for one behaviour, and the second said "nearly gone" at a level the first was
#: still scanning through.
BUDGET_FLOOR = 200


def _graphql_budget(token: str | None) -> Budget | None:
    """The GraphQL pool as GraphQL itself reports it, or None when this read could not tell."""
    try:
        data = _gh_json(["api", "graphql", "-f",
                         "query=query { rateLimit { cost limit remaining resetAt } }"],
                        token).get("data") or {}
    except RateLimited as spent:
        return Budget(resource="graphql", remaining=0, reset_epoch=int(spent.reset_at),
                      floor=BUDGET_FLOOR, vendor="GitHub")
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        # REST still answers; this read is only the extra witness
        log.info("could not read the GraphQL rate limit (%s)", str(exc)[:200])
        return None
    rate = data.get("rateLimit") or {}
    if "remaining" not in rate:
        return None
    seen = Budget(resource="graphql", remaining=int(rate["remaining"]),
                  limit=int(rate.get("limit", 0)),
                  reset_epoch=int(_epoch_of(rate.get("resetAt")) or 0),
                  floor=BUDGET_FLOOR, vendor="GitHub")
    # only what GitHub just said: a shared copy and a refusal are not a second reading
    github_spend.SPEND.read(token, remaining=seen.remaining, limit=seen.limit,
                            reset=seen.reset_epoch)
    return seen


def _witnessed_budget(token: str | None) -> Budget | None:
    """`_graphql_budget`, shared for `RATE_SHARED_FOR_S` while there is plenty left. A held
    credential, a budget near the floor and an unread one are asked every time."""
    if _HOLD.until(token):
        return _graphql_budget(token)  # answers zero from the hold, with no call
    return _SHARED_RATE.get(credential_key(token), lambda: _graphql_budget(token),
                            keep=lambda b: b is not None and b.remaining > 4 * BUDGET_FLOOR)


def github_rate(token: str | None = None) -> Budget:
    """The GitHub API budget for the MOST-constrained of graphql/core (the board scan spends
    graphql, issue ops spend core), as the port's `Budget`. Reached through
    `GitHubIssuesTracker.budget()` — the floor, the poller, the doctor and the cockpit ask the
    PORT, so a deployment whose tracker is not GitHub never runs this. Cheap: /rate_limit costs
    nothing against the quota it reports.

    RAISES `BudgetUnreadable` ON ANY FAILURE, where it used to return `None`. `None` was also
    what a vendor with no budget would answer, and the doctor rendered both as ok; the callers
    that fail open (the poller scans anyway) still do — they catch the error and say "unread",
    which is the honest word for a safety net that is not there right now."""
    try:
        d = _gh_json(["api", "rate_limit"], token).get("resources", {})
    except Exception as exc:  # noqa: BLE001 — every failure shape is the same answer: unreadable
        raise BudgetUnreadable(
            f"could not read the GitHub rate limit ({str(exc)[:200]})") from exc
    worst: Budget | None = None
    for res in ("graphql", "core"):
        r = d.get(res)
        if not r:
            continue
        cand = Budget(resource=res, remaining=int(r.get("remaining", 0)),
                      limit=int(r.get("limit", 0)), reset_epoch=int(r.get("reset", 0)),
                      floor=BUDGET_FLOOR, vendor="GitHub")
        if worst is None or cand.remaining < worst.remaining:
            worst = cand
    # REST CANNOT SEE THE INSTALLATION'S GRAPHQL COUNTER (#728): it showed 1,947 of 5,000 while
    # GraphQL answered `graphql_rate_limit`. The GraphQL `rateLimit` is asked too, and the worse
    # of the two answers wins; a GraphQL that is spent (or held) is answered as zero, not failed.
    seen = _witnessed_budget(token)
    if seen is not None and (worst is None or seen.remaining < worst.remaining):
        worst = seen
    if worst is None:
        raise BudgetUnreadable("the GitHub rate-limit answer named neither graphql nor core")
    return worst


#: login → `"orgs"` or `"users"`, for the process. The answer cannot change for a login and the
#: panel renders the board link on every load.
_OWNER_KIND: dict[str, str] = {}


def _owner_kind(owner: str, credential: Callable[[], str | None] = lambda: None) -> str:
    """`"orgs"` or `"users"` for a GitHub login — asked, never assumed.

    A FAILED PROBE ANSWERS `users`, because that is the shape which also works for a personal
    account and the one this platform got wrong. Cached for the process: the answer cannot change
    for a login, and the panel asks on every cockpit load.
    """
    cached = _OWNER_KIND.get(owner)
    if cached:
        return cached
    # the board's own credential, read only when the answer is not cached: a refused one raises
    # `LoginRefused` here, before `gh`, and nothing is cached
    token = credential()
    kind = "users"
    try:
        import subprocess

        out = subprocess.run(["gh", "api", f"users/{owner}", "--jq", ".type"],
                             capture_output=True, text=True, timeout=15, check=False,
                             env=github_host.gh_env(token))
        github_spend.SPEND.note(token, ["api", "users"], out)
        if out.returncode == 0 and (out.stdout or "").strip().lower() == "organization":
            kind = "orgs"
    except Exception as exc:  # noqa: BLE001 — a link is never worth failing a page over
        log.info("could not type the board owner %r (%s) — linking as a user", owner, exc)
    _OWNER_KIND[owner] = kind
    return kind


def _meta_query(root: str, number: int) -> str:
    """The board's metadata as ONE query of one point: no connection is asked (`first:`/`last:`
    are what bill a call by its fan-out), and the Status field is asked by name. `rateLimit` is
    free and says what the call cost and what is left (#728)."""
    return (
        f"query($login: String!) {{ rateLimit {{ cost remaining resetAt }} "
        f"{root}(login: $login) {{ projectV2(number: {int(number)}) {{ id "
        'field(name: "Status") { ... on ProjectV2SingleSelectField '
        "{ id options { id name } } } } } }"
    )


def _epoch_of(stamp: str | None) -> float | None:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _note_graphql_budget(rate: dict | None, token: str | None) -> None:
    """A GraphQL answer that says nothing is left holds the board's calls until its `resetAt`."""
    if not rate or int(rate.get("remaining", 1)) > 0:
        return
    reset = _epoch_of(rate.get("resetAt"))
    if reset is not None:
        _HOLD.hold(token, reset)


class GitHubProjectBoard:
    def __init__(
        self, owner: str, number: str, *, token: str | None = None, token_provider=None,
        columns: dict[str, str] | None = None, default_repo: str = "", refused: str = ""
    ) -> None:
        self.owner = owner
        self.number = str(number)
        # the client's own column names, keyed by the neutral lifecycle keys; defaults otherwise
        self._columns = {**DEFAULT_COLUMNS, **{k: str(v) for k, v in (columns or {}).items()}}
        # C-18: the repo a BARE ref means. A Projects v2 board is org-level and carries cards
        # from any repository; refs leaving this adapter are qualified (`owner/name#n`) exactly
        # when the card's repo differs from this. Empty = never qualify — today's single-repo
        # behaviour, byte-for-byte.
        self._default_repo = default_repo
        self._static_token = token
        self._token_provider = token_provider  # re-mints a fresh token at use (long jobs)
        #: why the credential store refused the credential this board was meant to use (#742)
        self.refused = refused
        self._project_id: str | None = None
        self._status_field_id: str | None = None
        self._option_ids: dict[str, str] = {}
        self._item_ids: dict[tuple[int, str], str] = {}  # (number, repo) -> project item id

    @property
    def token(self) -> str | None:
        # Resolved at each use, never frozen: App installation tokens last ~1h, and a board
        # write in a job that outlives one must still authenticate (same rule as the forge
        # and the tracker's own issue ops). And never the machine's own login after a refusal.
        return credential_of(self)

    def _meta_key(self) -> tuple[str, str]:
        return (self.owner.lower(), self.number)

    def _ensure_meta(self) -> None:
        """The project id and the Status options, from this process's cache or ONE cheap query.

        `gh project field-list` cost about 101 points a call and every activity built a board
        that asked again (#728); the query below costs one, and `_META_CACHE` is shared by every
        board of the worker until its TTL, which is also when a renamed column is noticed."""
        if self._project_id:
            return
        project_id, fields = _META_CACHE.get_or_fetch(self._meta_key(), self._fetch_meta)
        self._learn_meta(project_id, fields)

    def _learn_meta(self, project_id: str, fields: list[dict]) -> None:
        """Remember the project id and the Status options, from whichever read carried them."""
        for f in fields:
            if f.get("name") == "Status":
                self._status_field_id = f["id"]
                self._option_ids = {o["name"]: o["id"] for o in f.get("options", [])}
        # The early-return key is written LAST: a raise on the fetch must leave the instance
        # untouched so the next call retries, not half-initialised forever (a one-blip rate
        # limit used to poison every subsequent set_column on this instance).
        self._project_id = project_id

    def _fetch_meta(self) -> tuple[str, list[dict]]:
        """`(project id, fields)` in one query of one point, organisation first, user second.

        Both roots are tried because only the owner knows which it is, and the ORG probe may not
        decide the outcome: without `read:org` GitHub FAILS that query rather than answering
        null, which is how a personal account's board became unreadable. A SPENT BUDGET is the
        exception: it is raised as itself, because the user root would meet the same wall. Every
        failure travels into the message if neither root answers."""
        number = int(str(self.number).strip())
        why: list[str] = []
        for root in ("organization", "user"):
            try:
                data = _gh_json(["api", "graphql", "-f", f"query={_meta_query(root, number)}",
                                 "-f", f"login={self.owner}"], self.token).get("data") or {}
            except RateLimited:
                raise
            except RuntimeError as exc:
                # the call's text starts with the long query: the cause follows "failed:"
                why.append(f"as a {root}: {str(exc).split(' failed: ', 1)[-1][:160]}")
                continue
            _note_graphql_budget(data.get("rateLimit"), self.token)
            project = (data.get(root) or {}).get("projectV2")
            if not project:
                why.append(f"as a {root}: no project {number} is visible there")
                continue
            status = project.get("field") or {}
            fields = ([{"name": "Status", "id": status.get("id"),
                        "options": status.get("options") or []}] if status.get("id") else [])
            return project["id"], fields
        raise RuntimeError(
            f"the board {self.owner}/{self.number} could not be read — " + "; ".join(why))

    def add_item(self, *, issue_url: str) -> str | None:
        """Add an issue to the board (idempotent — re-adding is a no-op on GitHub's side).
        Answers the card's item id, the one already there when it was, or None when the answer
        named none.
        It lands with no Status, i.e. the intake column (Backlog on our boards). Raises when it
        could not be done: a card that silently never appears is invisible to everyone who works
        from the board, and the callers' warning paths exist for exactly this failure.

        OUR OWN MUTATION, NOT `gh project item-add` — the FIFTH sighting of the organisation/user
        asymmetry, and the first on the WRITE side (pilot, 2026-08-15). `gh project` types the
        `--owner` login itself, in one document that asks the organisation and the user at once,
        so a token without `read:org` — which a PERSONAL account has no reason to carry and our
        own setup guide does not ask for — fails the whole call with *"unknown owner type"*. The
        reads were moved to our own GraphQL for this exact reason; the writes were left behind,
        so on a user-owned board every card add and every column move failed while the job ran on
        regardless."""
        self._ensure_meta()
        if not self._project_id:
            raise RuntimeError(f"the board {self.owner}/{self.number} could not be identified")
        content_id = self._content_id(issue_url)
        p = _run_gh(["api", "graphql", "-f", "query=" + """
            mutation($project:ID!, $content:ID!) {
              addProjectV2ItemById(input:{projectId:$project, contentId:$content}) {
                item { id } } }""",
                     "-f", f"project={self._project_id}", "-f", f"content={content_id}"],
                    self.token)
        if p.returncode != 0:
            # `gh api graphql` exits non-zero whenever the response carries GraphQL errors, so
            # the code is a reliable verdict.
            message = (f"adding {issue_url} to the board {self.owner}/{self.number} failed: "
                       f"{(p.stderr or '').strip()[:300]}")
            raise rate_limited(p, message) or RuntimeError(message)
        try:
            item = json.loads(p.stdout)["data"]["addProjectV2ItemById"]["item"]["id"]
        except (ValueError, KeyError, TypeError):
            return None
        return str(item) if item else None

    def _content_id(self, issue_url: str) -> str:
        """The issue's own node id — what `addProjectV2ItemById` takes, since a URL is not an id.

        Read from the issue rather than from the board, because the card is precisely what does
        not exist yet."""
        import re as _re

        m = _re.match(r"([^/]+)/([^/]+)/issues/(\d+)", github_host.path_here(issue_url))
        if not m:
            raise RuntimeError(f"{issue_url!r} is not an issue URL on {github_host.host()}, the "
                               f"GitHub this deployment talks to")
        owner, repo, number = m.groups()
        data = _gh_json(["api", "graphql", "-f", "query=" + """
            query($owner:String!, $repo:String!, $number:Int!) {
              repository(owner:$owner, name:$repo) { issue(number:$number) { id } } }""",
                         "-f", f"owner={owner}", "-f", f"repo={repo}", "-F", f"number={number}"],
                        self.token)
        node = (((data.get("data") or {}).get("repository") or {}).get("issue") or {}).get("id")
        if not node:
            raise RuntimeError(f"could not read the id of {issue_url}")
        return str(node)

    def _board_items(self, *, labels: bool = False) -> list[dict]:
        """Every card as `{id, number, status}` — ONE GraphQL page per 100, not one per card.
        With `labels`, each card also carries its issue's `labels`, in the same pages (`Labelled`):
        the pages are asked for them, and the plain read is called exactly as it always was.

        MEASURED, 2026-07-28, on a 256-card board: `gh project item-list` cost **303 GraphQL
        points** per read because the CLI issues a request PER ITEM; the same data through a
        hand-written query costs **~3** (one per page). The poller reads this board every three
        minutes — 20 reads/hour × 303 = 6,060 points against a 5,000/hour ceiling, so the
        installation exhausted its own quota every hour, all by itself, and the poller's own
        low-budget guard then skipped the ticks. The board was unreadable for the product role at
        exactly the moment somebody was talking to it.

        AND THE CHEAP READ ASKED ONLY FOR AN ORGANISATION, so a PERSONAL account never got it.
        A user-owned project answers `organization(login:)` with an ERROR, which landed in the
        fallback below and bought the 303-point read back — every three minutes, silently,
        behind a log line nobody reads. Measured live on the pilot (2026-08-14): 5,000 → 4,688
        points in five minutes, ~300 per tick, and the operator's personal quota went to zero
        while the factory's own App budget sat untouched at 5,600. He asked the right question:
        *"what limit? I never got any warning"*.

        Both roots are tried, in the order that costs least on the common case, exactly as
        `_meta_via_graphql` and board CREATION already do — this is the third sighting of the
        organisation/user asymmetry in one week, so it is now the same shape in all three."""
        # THE FALLBACK IS FOR A SHAPE WE CANNOT ADDRESS, NEVER FOR A CALL THAT FAILED (#132).
        # `_board_items_via_graphql` raises `BoardUnreadable` for the second, and it is deliberately
        # NOT caught here: paying a hundredfold to re-ask a forge that just refused us is the worst
        # possible answer to a 503, and the poller already knows how to skip a tick it cannot read.
        if labels:
            return self._labelled_board_items()
        for root in ("organization", "user"):
            items = self._board_items_via_graphql(root)
            if items is not None:
                return items
        log.warning("board %s/%s could not be read as an organisation OR a user project — "
                    "falling back to the CLI path (100x costlier per read)",
                    self.owner, self.number)
        return self._board_items_via_cli()

    def _labelled_board_items(self) -> list[dict]:
        """`_board_items`, with each issue's labels in the same pages — both roots tried in the
        same order and the same CLI fallback, which reads labels off the CLI's own item shape."""
        for root in ("organization", "user"):
            items = self._board_items_via_graphql(root, labels=True)
            if items is not None:
                return items
        log.warning("board %s/%s could not be read as an organisation OR a user project — "
                    "falling back to the CLI path (100x costlier per read)",
                    self.owner, self.number)
        return self._board_items_via_cli()

    def _board_items_via_graphql(self, root: str, *, labels: bool = False) -> list[dict] | None:
        """One page-per-100 read under `organization` or `user` — or None when the board is not
        under THIS root. RAISES `BoardUnreadable` when the call itself failed (#132).

        THE TWO USED TO BE ONE VALUE, and the expensive branch won. This returned `None` for both,
        its own docstring said so — *"or None when that root is not the right one (or the query
        failed)"* — and `_board_items` reads two `None`s as "neither root owns this board", which
        buys the CLI read at one request PER CARD.

        So on the afternoon GitHub spent 503-ing (measured on the pilot, 2026-08-17), the cheap
        query failed for a reason that had nothing to do with roots, and the platform answered by
        spending a hundredfold more quota — accelerating its own burn at exactly the moment the
        forge was unhealthy and the budget mattered most. The tick then failed anyway, so the
        points bought nothing at all.

        THE LABELS ARE ASKED ONLY WHEN WANTED, so the plain read is the query it always was. Asked,
        they cost nothing per card: GitHub bills a call by the connections it may have to fetch,
        `items(first:100)` plus one `labels(first:20)` per item is 101 requests, which is one point
        a page — the price of the page without them (#728). A card with more than twenty labels is
        read by its first twenty."""
        issue_labels = " labels(first:20) { nodes { name } }" if labels else ""
        query = f"""
        query($owner:String!, $number:Int!, $cursor:String) {{
          {root}(login:$owner) {{ projectV2(number:$number) {{
            {_BOARD_SAYS}
            items(first:100, after:$cursor) {{
              totalCount
              pageInfo {{ hasNextPage endCursor }}
              nodes {{
                id
                content {{
                  ... on Issue {{ number repository {{ nameWithOwner }}{issue_labels} }}
                  ... on PullRequest {{ number repository {{ nameWithOwner }} }}
                }}
                fieldValueByName(name:"Status") {{
                  ... on ProjectV2ItemFieldSingleSelectValue {{ name }}
                }}
              }} }} }} }}
        }}"""
        out: list[dict] = []
        cursor: str | None = None
        begun, said = _KEPT_BOARDS.begun(), []
        while len(out) < WHOLE_BOARD_MAX:
            # `-f` (raw string) for owner and cursor, `-F` (typed) ONLY for number: `-F` infers
            # types, and a purely numeric org login — legal on GitHub — would be coerced to Int
            # against `$owner:String!` and fail a read the old CLI path handled fine.
            args = ["api", "graphql", "-f", f"query={query}",
                    "-f", f"owner={self.owner}", "-F", f"number={self.number}"]
            if cursor:
                args += ["-f", f"cursor={cursor}"]
            try:
                data = _gh_json(args, self.token)
            except RateLimited:
                raise  # a spent budget is neither "wrong root" nor "unreadable"
            except RuntimeError as exc:
                # `gh api graphql` exits non-zero whenever the response carries GraphQL errors,
                # and a project that is not under THIS root arrives exactly that way
                # (`organization: NOT_FOUND` is an error, not a null) — the caller answers that by
                # trying the other root. ANY OTHER failure is the call not working, and reading it
                # as "wrong root" is what bought the hundredfold read on a 503 afternoon (#132).
                if not _is_wrong_root(str(exc)):
                    raise BoardUnreadable(
                        f"could not read board {self.owner}/{self.number} under {root}: "
                        f"{str(exc)[:200]}") from exc
                log.info("board %s/%s is not a %s project (%s)",
                         self.owner, self.number, root, str(exc)[:120])
                return None
            project = ((data.get("data") or {}).get(root) or {}).get("projectV2")
            if not project:
                log.info("board %s/%s: the %s root carried no project",
                         self.owner, self.number, root)
                return None
            # THE COLUMNS THAT EXIST TRAVEL WITH THE CARDS THEY HOLD. The same document that places
            # the cards names the Status options, so a view that wants both (`board_view`) pays
            # for the pages once and `_ensure_meta` has nothing left to fetch.
            self._learn_from(project)
            said.append(_said_by(project))
            items = project.get("items") or {}
            for node in items.get("nodes") or []:
                content = node.get("content") or {}
                field = node.get("fieldValueByName") or {}
                out.append({"id": node.get("id"), "number": content.get("number"),
                            "repo": (content.get("repository") or {}).get("nameWithOwner") or "",
                            "status": field.get("name") or "",
                            "labels": [str(n.get("name")) for n in
                                       ((content.get("labels") or {}).get("nodes") or [])
                                       if n and n.get("name")]})
            page = items.get("pageInfo") or {}
            if not page.get("hasNextPage"):
                # KEPT WHEN EVERY PAGE WAS OF ONE BOARD: it changed between two pages otherwise.
                # Never with the labels: one put on an issue changes nothing on its board
                if not labels and all(s == said[0] for s in said):
                    if key := self._kept_key():
                        _KEPT_BOARDS.keep(key, begun, root, said[0], out)
                return out
            if not page.get("endCursor") or page["endCursor"] == cursor:
                break              # more, and no way to ask for it: a part, said below
            cursor = page["endCursor"]
        log.warning("board %s/%s has more than %d cards — this read stopped there, so the "
                    "queue may be missing items", self.owner, self.number, len(out))
        return ListInPart(out, why=stopped_at(len(out)))

    def _learn_from(self, project: dict) -> None:
        """The columns an answer about the board carried, remembered as `_ensure_meta` would."""
        status = project.get("field") or {}
        if project.get("id") and not self._project_id:
            fields = ([{"name": "Status", "id": status["id"],
                        "options": status.get("options") or []}] if status.get("id") else [])
            self._learn_meta(project["id"], fields)
            # a read that carried the columns is fresher than whatever the cache holds
            _META_CACHE.put(self._meta_key(), (project["id"], fields))

    def _kept_key(self) -> tuple | None:
        """Whose reads of this board may be kept for whom: one credential's, or nobody's."""
        try:
            return credential_key(self.token), *self._meta_key()
        except LoginRefused:
            return None

    def _the_cards_kept(self) -> list[dict] | None:
        """The cards of the last whole read, once the board says that nothing on it changed since
        (`_KeptBoards`): one question of one point. None sends the reader to read it whole, which
        also says in its own words why a board does not answer."""
        key = self._kept_key()
        kept = _KEPT_BOARDS.of(key) if key else None
        if kept is None:
            return None
        root, said, cards = kept
        query = (f"query($owner:String!, $number:Int!) {{ {root}(login:$owner) {{ "
                 f"projectV2(number:$number) {{ {_BOARD_SAYS} items(first:1) {{ totalCount }} "
                 f"}} }} }}")
        try:
            data = _gh_json(["api", "graphql", "-f", f"query={query}", "-f", f"owner={self.owner}",
                             "-F", f"number={self.number}"], self.token)
        except RateLimited:
            raise
        except RuntimeError as exc:
            log.info("board %s/%s did not say whether it changed (%s) - it is read whole",
                     self.owner, self.number, str(exc)[-160:])
            return None
        project = ((data.get("data") or {}).get(root) or {}).get("projectV2") or {}
        if _said_by(project) != said:
            return None
        self._learn_from(project)
        return cards

    def _board_items_via_cli(self) -> list[dict]:
        """The old path, kept only for boards the GraphQL query cannot address (a user-owned
        project). Costs one request PER CARD — see `_board_items` — which is why it stops at
        `_CLI_MAX` cards and answers a part past them."""
        answer = _gh_json(
            ["project", "item-list", self.number, "--owner", self.owner,
             "--format", "json", "--limit", str(_CLI_MAX)],
            self.token,
        )
        items = answer.get("items", [])
        total = answer.get("totalCount")
        more = total > len(items) if isinstance(total, int) else len(items) >= _CLI_MAX
        return list_of(
            [{"id": it.get("id"), "number": (it.get("content") or {}).get("number"),
              "repo": (it.get("content") or {}).get("repository") or "",
              "status": it.get("status") or "",
              "labels": [str(x) for x in (it.get("labels") or []) if x]} for it in items],
            stopped_at(len(items)) if more else "")

    def _item_id(self, issue_number: int, issue_url: str, repo: str = "") -> str | None:
        """The project item id for (number, repo). The repo is part of the identity (C-18): on a
        multi-repo board `…-api#3` and `…-web#3` are two cards, and matching by number alone
        moves whichever the scan met first. A caller without a repo (a pre-C-18 shape, or a
        provider whose items carry none) matches by number, today's behaviour."""
        key = (issue_number, repo)
        if key in self._item_ids:
            return self._item_ids[key]
        try:
            # idempotent: adds the issue to the project if not already there, and answers its
            # card either way, so the board is not read to find it (#1472)
            if item := self.add_item(issue_url=issue_url):
                self._item_ids[key] = item
                return item
        except Exception as exc:  # noqa: BLE001 — the scan below is the authority on presence
            log.warning("BEEVERFORGE_BOARD_ADD_FAILED %s/%s issue=%s (%s) — looking for "
                        "an existing "
                        ""
                        "card",
                        self.owner, self.number, issue_number, str(exc)[:160])
        for it in self._board_items():
            if it.get("number") != issue_number or not it.get("id"):
                continue
            if repo and it.get("repo") and it["repo"].casefold() != repo.casefold():
                continue
            self._item_ids[key] = it["id"]
            return it["id"]
        return None

    def columns(self) -> dict[str, str] | None:
        """`{ticket ref: column}` for the whole board — the BoardAdapter read (see adapters/board).

        `None` when it could not be read, `{}` for a genuinely empty board: three separate bugs in
        this codebase came from collapsing those two into one value.

        STRINGIFIED AT THIS EDGE (C-05). GitHub's own item number IS an integer, and it stays one
        inside this adapter — the conversion happens here, on the way OUT through the port, which
        is the whole point of having a port: the vendor's shape stops at its own boundary.

        QUALIFIED AT THIS EDGE TOO (C-18): a card whose repo is not the default leaves as
        `owner/name#n`, so two same-numbered issues from different repos never collapse into one
        key — a board that thinks two tickets are one moves the wrong card, silently.

        READ WHOLE ONLY WHEN SOMETHING ON IT CHANGED (`_KeptBoards`): the board is always asked."""
        try:
            found = self._the_cards_kept()
            if found is None:
                found = self._board_items()
            return map_of({qualify_ref(it.get("repo") or "", it["number"], self._default_repo):
                           (it.get("status") or "") for it in found if it.get("number")},
                          why_in_part(found))
        except Exception as exc:  # noqa: BLE001
            log.warning("could not read the columns of %s/%s (%s) — the caller must treat this "
                        "as UNREADABLE, never as an empty board", self.owner, self.number, exc)
            return None

    def shared_columns(self) -> dict[str, str] | None:
        """`columns()` for a reader that only SHOWS the board: one read serves them for
        `BOARD_SHARED_FOR_S`, and any write by this process drops it. Never for a read that
        decides a write (`board/base.py::shown_columns`). An unreadable board is not kept."""
        try:
            token = self.token
        except LoginRefused:
            return self.columns()
        key = (credential_key(token), *self._meta_key(), self._default_repo)
        return _SHARED_BOARD.get(key, self.columns, keep=lambda found: found is not None)

    def column_names(self) -> list[str] | None:
        """The Status field's options, in board order — which columns EXIST.

        Free: `_ensure_meta` already resolves them to map a column name to its option id, so this
        exposes a fact the adapter had all along and no caller could reach. That gap is why
        `beeverforge doctor` asked `columns()` instead and reported every empty board as broken."""
        try:
            self._ensure_meta()
        except Exception as exc:  # noqa: BLE001 — unreadable is NOT "has no columns"
            log.warning("could not read the columns of %s/%s (%s) — the caller must treat this as "
                        "UNREADABLE, never as a board without columns", self.owner, self.number,
                        exc)
            return None
        return list(self._option_ids)

    def items_in_status(self, status: str) -> list[str]:
        """Issue refs whose board Status is `status` (e.g. 'TO-DO') — the pickup queue. Order
        follows the board.

        Returns strings, converted here (C-05). Three of this method's four callers already wrote
        `[str(n) for n in ...]` around it, and the in-memory fake in `testing/local_flow.py`
        already declared `list[str]` — the port said `int` and almost nothing believed it.

        Qualified when the card's repo is not the default (C-18) — the pickup queue is where the
        repository starts travelling WITH the ticket, so everything downstream (the clone, the
        tracker call, the board move) acts on the card's own repo."""
        found = self._board_items()
        return list_of([qualify_ref(it.get("repo") or "", it["number"], self._default_repo)
                        for it in found if it.get("status") == status and it.get("number")],
                       why_in_part(found))

    def items_in_status_with_labels(self, status: str) -> list[tuple[str, list[str]]]:
        """`items_in_status`, each card with its issue's labels — read in the same GraphQL pages
        that list the column, so the read costs what the plain one costs (`Labelled`, #728)."""
        found = self._board_items(labels=True)
        return list_of([(qualify_ref(it.get("repo") or "", it["number"], self._default_repo),
                         list(it.get("labels") or []))
                        for it in found if it.get("status") == status and it.get("number")],
                       why_in_part(found))


    def url(self) -> str:
        """`https://<host>/{orgs|users}/{owner}/projects/{n}` — see `BoardAdapter.url`.

        `/orgs/` OR `/users/`, ASKED. A user-owned board lives at `/users/<login>/projects/<n>`
        and the `/orgs/` URL 404s: an operator clicked the panel's Board button and landed on a
        page that does not exist (2026-08-14). The probe lived in `api/app.py` until this method
        existed to hold it — a `gh api` call, in the panel, about one vendor.
        """
        if not (self.owner and self.number):
            return ""
        try:
            # ASKED ON THE BOARD'S OWN CREDENTIAL, never on the machine's login after a refusal
            # (#742): then the link is the shape a failed probe answers, and nothing is cached
            kind = _owner_kind(self.owner, lambda: self.token)
        except LoginRefused as exc:
            log.info("the board's credential is refused (%s) — linking %r as a user", exc,
                     self.owner)
            kind = "users"
        return f"https://{github_host.host()}/{kind}/{self.owner}/projects/{self.number}"

    #: The client's own names arrive in `columns` on this axis (C-14) — see
    #: `board/base.py::Staged` for why the row names the option rather than generic code assuming
    #: every tracker spells it alike.
    stage_option = "columns"

    def stage_key(self, column: str) -> str:
        """Which neutral stage one of this board's Status options is. See `Staged.stage_key`.

        `self._columns` IS ALREADY THE ANSWER — the defaults with the client's `columns` merged
        over them — so this is the inverse of the lookup `set_status` does, read off the same map.
        A second copy of the client's vocabulary here is exactly what `Staged` exists to prevent."""
        from beeverforge.adapters.board.columns import key_for

        return key_for(column, renamed=self._columns)

    def stage_column(self, key: str) -> str:
        """The Status option this board calls the stage `key`. See `Staged.stage_column`.

        `self._columns` again — the lookup `set_status` already does, offered to a caller that
        holds a key and no `JobState` (#496). The product role's filing and queueing are such
        callers, and they asked `set_column` for the platform's names, which a board whose client
        renamed `TO-DO` to `A Fazer` does not carry as an option."""
        from beeverforge.adapters.board.columns import name_for

        return name_for(key, renamed=self._columns)

    def pickup_column(self) -> str:
        """`TO-DO` here, or whatever this client renamed it to. See `BoardAdapter.pickup_column`.

        The platform's own literal happens to match this provider's default, which is exactly why
        the missing question went unnoticed for so long: on the only board anybody tested, the
        guess was right."""
        return self._columns.get("todo") or DEFAULT_COLUMNS["todo"]

    def set_status(self, *, issue: str, issue_url: str, state: JobState,
                   needs_person: bool | None = None) -> bool:
        """Move the card to the Status mapped from `state`. Returns True on success.

        THE FIRST OF `column_keys` WHOSE NAME IS ONE OF THIS BOARD'S STATUS OPTIONS (#753): a
        pull request a person must review goes to "Needs Review" (or the deployment's own name for
        `needs_review`) on a board that has that option, and to Needs Action, the contract's
        `FALLS_BACK_TO`, on one that does not — every board made before 0.7. The options are READ,
        and a board whose options could not be read raises out of `_ensure_meta` as it always
        did: unreadable is not "has no Needs Review", and is never answered with the fallback.
        `needs_review`'s DEFAULT name is no candidate when the deployment gave it to another key
        (`columns.yields_its_name`, the rule `stage_key` reads by), so a card is never moved by
        that default name to a column it then reads back as someone else's. A name the deployment
        wrote is its choice and is taken: `{needs_review: "In review"}` lands there and reads back
        as `in_review`.

        If the last candidate's column doesn't exist on this board either (e.g. 'Needs Action'
        before the owner adds it in the UI — GitHub has no API to create it), `set_column` falls
        back to Backlog so a parked ticket still leaves the active columns instead of getting
        stuck showing 'In progress'."""
        from beeverforge.adapters.board.columns import yields_its_name
        from beeverforge.adapters.tracker.base import column_keys

        # `_columns` merges the defaults, so `needs_review`'s "Needs Review" is a candidate on
        # every board; on one whose `in_review` the deployment called "Needs Review", that option
        # is the factory's review and the card read back as RUNNING (PR #1040's review,
        # 2026-10-21). The default name yields there, as `key_for` reads it.
        names = [name for key, name in ((key, self._columns.get(key, ""))
                                        for key in column_keys(state, needs_person=needs_person))
                 if name and not yields_its_name(key, name, renamed=self._columns)]
        if not names:
            return False
        self._ensure_meta()
        name = next((n for n in names if n in self._option_ids), names[-1])
        if name != names[0]:
            log.info("%s/%s has no %r Status option — issue %s goes to %r instead",
                     self.owner, self.number, names[0], issue, name)
        return self.set_column(issue=issue, issue_url=issue_url, name=name)

    def place_after(self, *, issue: str, issue_url: str, after: str | None, column: str) -> bool:
        """Put the card right after `after` in the project's item order — the top when `after` is
        None — with `updateProjectV2ItemPosition` (see `Rankable`).

        POSITION IS PER PROJECT, NOT PER COLUMN, in Projects v2: the board view groups one ordered
        list by Status, so "first among the Backlog cards" and "first in the project" are the same
        move for a card that is in Backlog. `column` is therefore not consulted here.

        THE ANCHOR IS LOOKED UP, NEVER ADDED. `_item_id` adds the issue to the project before it
        scans, which is right for the card being placed and wrong for its neighbour — the
        neighbour is already on the board or the caller's order is nonsense, and adding it on a
        typo would put a stranger's issue on a client's board."""
        self._ensure_meta()
        repo, bare = split_repo_ref(issue, self._default_repo)
        issue_number = ref_number(bare)
        item = (self._item_id(issue_number, issue_url, repo=repo)
                if issue_number is not None else None)
        after_item = None
        if after:
            arepo, abare = split_repo_ref(after, self._default_repo)
            anumber = ref_number(abare)
            after_item = (self._existing_item_id(anumber, repo=arepo)
                          if anumber is not None else None)
        if not (item and self._project_id) or (after and not after_item):
            why = ("no card for the issue" if not item
                   else f"no card for {after!r} to place it after" if after and not after_item
                   else "the project could not be resolved")
            log.error("BEEVERFORGE_BOARD_RANK_FAILED %s/%s issue=%s after=%r: %s",
                      self.owner, self.number, issue_number, after, why)
            return False
        args = ["api", "graphql", "-f", "query=" + """
            mutation($project:ID!, $item:ID!, $after:ID) {
              updateProjectV2ItemPosition(input:{
                projectId:$project, itemId:$item, afterId:$after})
                { items(first:1) { totalCount } } }""",
                "-f", f"project={self._project_id}", "-f", f"item={item}"]
        if after_item:
            args += ["-f", f"after={after_item}"]
        p = _run_gh(args, self.token)
        if p.returncode != 0:
            log.error("BEEVERFORGE_BOARD_RANK_FAILED %s/%s issue=%s after=%r: %s",
                      self.owner, self.number, issue_number, after, (p.stderr or "")[:300])
            return False
        return True

    def _existing_item_id(self, issue_number: int, *, repo: str = "") -> str | None:
        """The item id of a card ALREADY on the board, by number (and repo, C-18) — or None."""
        key = (issue_number, repo)
        if key in self._item_ids:
            return self._item_ids[key]
        for it in self._board_items():
            if it.get("number") != issue_number or not it.get("id"):
                continue
            if repo and it.get("repo") and it["repo"].casefold() != repo.casefold():
                continue
            self._item_ids[key] = it["id"]
            return it["id"]
        return None

    def _field_meta(self, field: str) -> tuple[str, str] | None:
        """`(id, dataType)` of the project's field named `field`, or None when no field has that
        name. Tries the organisation root and then the user root, as every board read here does;
        raises when neither could be read. One field, asked by name, costs one GraphQL point."""
        number = int(str(self.number).strip())
        query = ("query($login: String!, $number: Int!, $field: String!) { "
                 "rateLimit { cost remaining resetAt } "
                 "ROOT(login: $login) { projectV2(number: $number) { id "
                 "field(name: $field) { ... on ProjectV2FieldCommon { id dataType } } } } }")
        why: list[str] = []
        for root in ("organization", "user"):
            try:
                data = _gh_json(
                    ["api", "graphql", "-f", f"query={query.replace('ROOT', root, 1)}",
                     "-f", f"login={self.owner}", "-F", f"number={number}",
                     "-f", f"field={field}"], self.token).get("data") or {}
            except RateLimited:
                raise
            except RuntimeError as exc:
                why.append(f"as a {root}: {str(exc).split(' failed: ', 1)[-1][:160]}")
                continue
            _note_graphql_budget(data.get("rateLimit"), self.token)
            project = (data.get(root) or {}).get("projectV2")
            if not project:
                why.append(f"as a {root}: no project {number} is visible there")
                continue
            if project.get("id"):
                self._project_id = str(project["id"])
            found = project.get("field")
            if not isinstance(found, dict) or not found.get("id"):
                return None
            return str(found["id"]), str(found.get("dataType") or "")
        raise RuntimeError(
            f"the board {self.owner}/{self.number} could not be read for field {field!r} — "
            + "; ".join(why))

    def _item_date(self, item: str, field: str) -> str | None:
        """The date `field` currently holds on project item `item`, or None when it is empty."""
        query = ("query($item: ID!, $field: String!) { node(id: $item) { "
                 "... on ProjectV2Item { fieldValueByName(name: $field) { "
                 "... on ProjectV2ItemFieldDateValue { date } } } } }")
        data = _gh_json(["api", "graphql", "-f", f"query={query}",
                         "-f", f"item={item}", "-f", f"field={field}"], self.token)
        node = (data.get("data") or {}).get("node") or {}
        value = node.get("fieldValueByName") or {}
        return str(value.get("date") or "") or None

    def write_date_field(self, *, issue: str, issue_url: str, field: str, date: str) -> str:
        """Set `date` in the project's date field `field` on `issue`'s item (#511).

        Answers one of `tracker.base.FORECAST_*`: the field is looked up by name and must be a
        DATE field (never created), the card must already be on the board (never added), and a
        card whose field already holds `date` is answered `unchanged` with no mutation. It never
        posts a comment."""
        from beeverforge.adapters.tracker.base import (
            FORECAST_FIELD_MISSING,
            FORECAST_FIELD_NOT_DATE,
            FORECAST_NO_CARD,
            FORECAST_SET,
            FORECAST_UNCHANGED,
        )

        meta = self._field_meta(field)
        if meta is None:
            return FORECAST_FIELD_MISSING
        field_id, data_type = meta
        if str(data_type).upper() != "DATE":
            return FORECAST_FIELD_NOT_DATE
        repo, bare = split_repo_ref(issue, self._default_repo)
        number = ref_number(bare)
        item = self._existing_item_id(number, repo=repo) if number is not None else None
        if not item:
            return FORECAST_NO_CARD
        if not self._project_id:
            raise RuntimeError(f"the board {self.owner}/{self.number} could not be identified")
        if self._item_date(item, field) == date:
            return FORECAST_UNCHANGED
        p = _run_gh(["api", "graphql", "-f", "query=" + """
            mutation($project:ID!, $item:ID!, $field:ID!, $date:Date!) {
              updateProjectV2ItemFieldValue(input:{
                projectId:$project, itemId:$item, fieldId:$field,
                value:{date:$date}}) { projectV2Item { id } } }""",
                     "-f", f"project={self._project_id}", "-f", f"item={item}",
                     "-f", f"field={field_id}", "-f", f"date={date}"], self.token)
        if p.returncode != 0:
            limited = rate_limited(
                p, f"the date write of issue {number} into {field!r} met the forge's rate limit")
            if limited is not None:
                raise limited
            raise RuntimeError(
                f"writing {date} into {field!r} on issue {number} failed: "
                f"{(p.stderr or '').strip()[:200]}")
        return FORECAST_SET

    def set_column(self, *, issue: str, issue_url: str, name: str) -> bool:
        """Move the card to a column BY NAME. `set_status` is the state-mapped wrapper over this.

        Exists because not every placement comes from a job state: the product module files new
        issues straight into Backlog (ADR-0019), and no `JobState` means "written down, not
        started". Keeping the by-name primitive separate also keeps the money gate honest — a
        caller that may only ever use Backlog passes the literal, and cannot reach TO-DO by
        picking a different state."""
        self._ensure_meta()
        # A board not yet renamed still carries the old spelling of a park's option: found by it.
        option = self._option_ids.get(name) or next(
            (self._option_ids[old] for old in legacy_spellings(name) if old in self._option_ids),
            None) or (
            self._option_ids.get(self._columns["backlog"])
            if name == self._columns["needs_action"] else None)
        # BACK TO GITHUB'S OWN SHAPE, here at the entrance (C-05). The port hands this adapter the
        # provider's ref as a string; `_item_id` matches it against `it["number"]` from GraphQL,
        # which is an int — and `"412" == 412` is False in Python, silently. Without this line
        # every card move would find no item and log BEEVERFORGE_BOARD_MOVE_FAILED "no card for the
        # issue" on a card sitting right there. A GitHub ref is always numeric, so the conversion
        # cannot fail for this provider; `None` would mean somebody handed a GitHub board a Jira
        # ref, which is a configuration error the log below already names.
        #
        # The ref may carry its repository (C-18, `owner/name#n`): split first, and let the
        # (number, repo) pair find the card — on a multi-repo board the number alone is ambiguous.
        repo, bare = split_repo_ref(issue, self._default_repo)
        issue_number = ref_number(bare)
        item = (self._item_id(issue_number, issue_url, repo=repo)
                if issue_number is not None else None)
        if not (option and item and self._status_field_id and self._project_id):
            # A card that silently never moves is indistinguishable from a poller that stopped —
            # every False leaves a trace, so the caller's bool has a WHY next to it in the log.
            why = (f"the board has no {name!r} column" if not option
                   else "no card for the issue" if not item
                   else "the board has no Status field")
            log.error("BEEVERFORGE_BOARD_MOVE_FAILED %s/%s issue=%s -> %r: %s",
                      self.owner, self.number, issue_number, name, why)
            return False
        # OUR OWN MUTATION, for the reason `add_item` states at length: `gh project item-edit`
        # types the owner login and demands `read:org`, which a personal account's token has no
        # reason to carry — so on a user-owned board every move failed with *"missing required
        # scopes"* while the job ran on and the card sat in TO-DO (pilot, 2026-08-15). The reads
        # were moved to GraphQL for this same asymmetry; this is the write half.
        p = _run_gh(["api", "graphql", "-f", "query=" + """
            mutation($project:ID!, $item:ID!, $field:ID!, $option:String!) {
              updateProjectV2ItemFieldValue(input:{
                projectId:$project, itemId:$item, fieldId:$field,
                value:{singleSelectOptionId:$option}}) { projectV2Item { id } } }""",
                     "-f", f"project={self._project_id}", "-f", f"item={item}",
                     "-f", f"field={self._status_field_id}", "-f", f"option={option}"],
                    self.token)
        if p.returncode != 0:
            # A SPENT BUDGET IS RAISED AS ITSELF (#699, review of #708), as the reads above it
            # already are: answered False, the tracker wrote the state's label instead and the
            # move was lost, where the caller's queue would have applied it after the reset
            limited = rate_limited(p, f"the board move of issue {issue_number} to {name!r} met "
                                      "the forge's rate limit")
            if limited is not None:
                raise limited
            log.error("BEEVERFORGE_BOARD_MOVE_FAILED %s/%s issue=%s -> %r: %s",
                      self.owner, self.number, issue_number, name,
                      (p.stderr or "").strip()[:200])
            return False
        return True

