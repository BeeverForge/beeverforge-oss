"""What a card's REAL state is — one function, from facts, never from the column's name (T1).

SEEN ON A DEPLOYMENT: a card returned by a start check that no longer exists sat in Needs Action
for a day with NO job behind it. "Retry from the top" answered that it was not parked; "send back
to work" that it was not stopped waiting on a person; recording what it waits for that the factory
had picked it up and worked from the text it read when it started — and nothing had picked it up.
Only an operator's drag freed it. Each door read the column, and "in Needs Action" meant "a job is
parked on it" to some and "a job has started it" to others; with no job, every door refused for a
different false reason and none offered what the person meant: put it back in the queue with what
I said.

ONE ANSWER, IN THIS ORDER, each a fact:

  1. THE ENGINE: a job live on the card — `running`, or `parked` on a person (on what, and the
     verb that answers it). An engine that could not be asked is `unreadable`, never "no job".
  2. THE CARD'S RECORD (ADR-0055), when no job is live: `merged` (its change merged and its
     delivery still to come — a deploy watched, a stage), `awaiting_refinement` with the product
     owner, `ended` without delivering (skipped, stopped), `asked` (a question put on it before
     its plan waits for an answer).
  3. BEFORE "NOT STARTED", EVERY OTHER FACT (seen on a deployment: two cards merged weeks before
     the record existed were taken for "not started" by a silent record, and moved to the
     Backlog): the tracker's own state (`closed`), the platform's own notes on the card (the merge
     and the held deploy say so, `after_merge.says_merged`) and the pull request of the card's
     branch on the forge (`merged`). What these do not settle — one could not be read, or an open
     pull request with no job — is `unknown`, with what could not be read: never a guess.
  A JOB AT ITS MERGE IS ASKED ONE THING MORE (`merged_at_its_gate`): whether that pull request has
  merged since. The job goes on answering "I wait for a merge" through its last steps, and until it
  looks at the forge again — minutes after a person merged it, the record and the forge both said
  so, and every reader of the job said the card held the lane waiting for a person. The record
  answers first, then the forge, asked now; a forge that cannot be asked changes nothing.
  `read_now` is that reading over a list of jobs, for the readers of the whole floor.
  4. ELSE `not_started`: no job ever took it, or the one that did is gone and left nothing open.

`live` and `started` are the doors' question — whether a job holds the card. A card that is not
started may be decided about and corrected; "retry", "resume with an instruction" and "send back to
work" put it back in the queue through the start doors (`techlead_asks.ask_queue`). `stranded` is a
card a needs-action column holds with nothing behind it: it is moved to its real state
(`settle`), never left there.

NEVER RAISES: what could not be read is said (`unreadable`, `why`), and the caller keeps its own
refusal rather than guess.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger("beeverforge.runtime.card_state")

RUNNING, PARKED = "running", "parked"
MERGED, AWAITING_REFINEMENT, ENDED, ASKED = "merged", "awaiting_refinement", "ended", "asked"
NOT_STARTED, UNREADABLE = "not_started", "unreadable"
CLOSED, UNKNOWN = "closed", "unknown"
#: A CARD A WORK COLUMN HOLDS WITH NO JOB IN THIS ENGINE, WHOSE CLAIM ANOTHER DEPLOYMENT HOLDS (a
#: shared board, `runtime/claims.py`): its job runs in that deployment's engine. Never stranded.
HELD_ELSEWHERE = "held_elsewhere"
#: A CARD HELD FOR A PERSON'S ACCEPTANCE OF VERIFYING IT BY HAND (`readiness.MANUAL_UNACCEPTED`):
#: not started, not refined, not ended — it waits for its requester or a product admin to accept.
AWAITING_ACCEPTANCE = "awaiting_acceptance"
#: A CARD WHOSE JOB ENDED BECAUSE NOBODY ANSWERED (ADR-0065, `runtime/unanswered.py`): it waits with
#: the people, its work kept. Never stranded: only a person's act moves it.
LEFT = "left_unanswered"
KINDS = (RUNNING, PARKED, MERGED, AWAITING_REFINEMENT, ENDED, ASKED, NOT_STARTED, UNREADABLE,
         CLOSED, UNKNOWN, AWAITING_ACCEPTANCE, LEFT, HELD_ELSEWHERE)

#: The log line of a state that could not be read.
UNREAD = "BEEVERFORGE_CARD_STATE_UNREAD"

#: The record's states after which a card's delivery is still to come, though no job is live: the
#: deploy watch and a stage are workflows of their own.
_DELIVERY_TO_COME = frozenset({"merged", "staged"})


@dataclass(frozen=True)
class CardState:
    """One card's real state — see the module."""

    ref: str
    kind: str
    #: the column the card sits in and its stage key (`""` unread or off the board)
    column: str = ""
    stage: str = ""
    #: a live job's own state (`on_hold`, `awaiting_your_merge`…), and for a parked one what it
    #: waits on and the verb that answers it
    job_state: str = ""
    waiting_on: str = ""
    answer_it: str = ""
    #: what holds a parked job, as the one definition names it (`briefing.held_at`): `decision`,
    #: `merge`, `approval`, `rate_limit`, `wedged` or `impediment`; "" when it was not read
    gate: str = ""
    #: the record's last ending without delivery (`endings.Ending`), or None
    ending: object | None = None
    #: why the card is where it is, as its record says it (the latest move's reason)
    why: str = ""
    #: the deployment whose claim holds the card (`HELD_ELSEWHERE`)
    held_by: str = ""

    @property
    def live(self) -> bool:
        """Whether a job holds the card — the one question a door asks before it refuses a card as
        started or offers to answer a park."""
        return self.kind in (RUNNING, PARKED)

    @property
    def started(self) -> bool:
        """Whether the factory holds the card: a live job, here or in the deployment whose claim
        holds it, or a change merged whose delivery is still to come. A card that is not started
        may be decided about and corrected."""
        return self.live or self.kind in (MERGED, HELD_ELSEWHERE)

    @property
    def stranded(self) -> bool:
        """A card a needs-action column, or a column a job works in, holds with nothing behind it —
        no job, no question waiting, no delivery to come: it belongs in the backlog.

        A WORK COLUMN IS STRANDED ON THE ENGINE'S WORD ONLY (seen on a deployment: a job was
        stopped, its card stayed In progress, and every door refused it for a different false
        reason while only a drag freed the lane). `kind` is NOT_STARTED, ENDED or
        AWAITING_REFINEMENT only after `of` asked the engine and found no job on the card — a job
        running or parked is RUNNING or PARKED, an engine that could not be asked is UNREADABLE, a
        merged change whose delivery is to come is MERGED and an open pull request with no job is
        UNKNOWN: none of them is stranded, so a card being built is never taken from under its
        job."""
        from beeverforge.adapters.board.columns import WAITING_ON_A_PERSON_KEYS, WORK_KEYS

        return (self.stage in (*WAITING_ON_A_PERSON_KEYS, *WORK_KEYS)
                and self.kind in (NOT_STARTED, ENDED, AWAITING_REFINEMENT))

    def facts(self) -> dict:
        """The state as data, for a reader that draws it (the product card, the board)."""
        ending = self.ending
        return {"kind": self.kind, "live": self.live, "started": self.started,
                "stranded": self.stranded, "column": self.column, "stage": self.stage,
                "job_state": self.job_state, "waiting_on": self.waiting_on,
                "held_by": self.held_by, "answer_it": self.answer_it, "gate": self.gate,
                "why": self.why,
                "ended": None if ending is None else {
                    "outcome": getattr(ending, "outcome", ""), "at": getattr(ending, "at", ""),
                    "reason": getattr(ending, "reason", ""), "by": getattr(ending, "by", "")}}


# ── the engine ─────────────────────────────────────────────────────────────────────────────────

def _engine_rows() -> list[dict] | None:
    """The engine's live jobs (`parked._jobs`, the read every product-side reader of a park
    makes), `[]` on a deployment with no engine at all — an answer, not a failure
    (`--no-engine`, #243) — and None when it could not be asked.

    NOTHING HERE IMPORTS THE ENGINE'S CLIENT: on an install without the runtime extra the job list
    is unread (`parked._jobs` answers None and says why), and whether an engine is declared at all
    is the listener's word (`listeners.ENGINE`), which costs no `temporalio`."""
    from beeverforge.listeners import ENGINE
    from beeverforge.product import parked

    rows = parked._jobs()
    if rows is not None:
        return rows
    return [] if not ENGINE.declared() else None


#: The seam the engine is read through; a test hands its own rows.
running_jobs: Callable[[], list[dict] | None] = _engine_rows


def _forge_pull_request(project, ref: str) -> tuple[str, str] | None:
    """`(status, url)` of the pull request the card's own branch opened, in the repository its
    change is in — `status` "merged", "open" or "closed", `("", "")` when none was ever opened — or
    None when the forge could not be asked. NEVER RAISES."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.runtime.job_branch import pull_request_of

    try:
        forge = build_forge(project, token=forge_token_for(project)
                            or deployment_forge_token(project))
        url, _ = pull_request_of(project, ref, forge)
        if url is None:
            return None
        if not url:
            return "", ""
        return str(forge.pr_status(pr=url) or ""), str(url)
    except Exception as exc:  # noqa: BLE001 — said by the caller as a fact it could not read
        log.info("the forge could not be asked about %s's pull request (%s)", ref,
                 str(exc)[:160])
        return None


#: The seam the forge is asked through; a test hands its own answer.
pull_request_of: Callable[[object, str], tuple[str, str] | None] = _forge_pull_request


def _forge_status(project, url: str) -> str | None:
    """`merged`, `open` or `closed` for the pull request `url`, asked now — None when the forge
    could not be asked. NEVER RAISES."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.credentials import deployment_forge_token, forge_token_for

    try:
        forge = build_forge(project, token=forge_token_for(project)
                            or deployment_forge_token(project))
        return str(forge.pr_status(pr=url) or "") or None
    except Exception as exc:  # noqa: BLE001 — the gate is then said as the job says it
        log.info("the forge could not be asked whether %s merged (%s)", url, str(exc)[:160])
        return None


#: The seam one pull request's state is asked through; a test hands its own answer.
pull_request_status: Callable[[object, str], str | None] = _forge_status

#: A live job's states while its pull request has not merged (`view._domain_state`).
AT_ITS_MERGE = frozenset({"awaiting_your_merge", "merging"})


def merged_by_its_record(project: str, ref: str) -> bool:
    """Whether the record of card `ref` says its latest pull request merged. False when it does not,
    and when it could not be read: "could not read" is never a merge."""
    from types import SimpleNamespace

    from beeverforge.lifecycle import reading
    from beeverforge.runtime import endings

    history = endings.history_of(SimpleNamespace(name=project), ref)
    return history is not None and reading.its_pull_request_merged(history)


def merged_at_its_gate(project, ref: str, url: str = "") -> bool:
    """Whether the pull request a live job waits on has merged: by the card's record, else by the
    forge, asked now — `url` when the job names it, else the pull request of the card's branch."""
    if merged_by_its_record(str(getattr(project, "name", "") or ""), ref):
        return True
    if url:
        return pull_request_status(project, url) == "merged"
    return (pull_request_of(project, ref) or ("", ""))[0] == "merged"


def read_now(project, rows: list[dict]) -> list[dict]:
    """`rows` — the engine's jobs — with each job of `project` that stands at a merge which HAS
    happened said as what it is: `merged`, nobody's to answer. Only a job at its merge is asked
    about, so a floor with none costs nothing."""
    name = str(getattr(project, "name", "") or "")
    return [merged_row(r) if (r.get("project") == name and r.get("status") == "running"
                              and r.get("state") in AT_ITS_MERGE and r.get("issue")
                              and merged_at_its_gate(project, str(r["issue"]), str(
                                  (r.get("action") or {}).get("pr_url") or "")))
            else r for r in rows]


def merged_row(row: dict) -> dict:
    """A job's row once its pull request merged: the state, and nothing left for a person."""
    cleared = {"action": None, "attention": False, "need": None, "options": None, "why": ""}
    return {**row, "state": "merged", **{k: v for k, v in cleared.items() if k in row}}


def _beyond_the_record(project, ref: str, *, tracker=None,
                       thread: list | None = None) -> tuple[str, str] | None:
    """`(kind, why)` the facts outside the record settle for a card the record would call "not
    started" — `CLOSED`, `MERGED`, or `UNKNOWN` with what could not be read — and None when every
    fact was read and none says the card was started (see the module, 3)."""
    from beeverforge import after_merge
    from beeverforge.product.board import comment_by_the_platform

    unread: list[str] = []
    if tracker is None:
        from beeverforge.techlead.conversation import tracker_for

        tracker = tracker_for(project)
    if tracker is None:
        unread.append("the tracker")
    else:
        try:
            ticket = tracker.get_ticket(ref)
            if str(getattr(ticket, "state", "") or "open").lower() == "closed":
                return CLOSED, "the tracker has it closed"
        except Exception as exc:  # noqa: BLE001 — said as what could not be read
            log.info("the tracker could not say whether %s is closed (%s)", ref, str(exc)[:120])
            unread.append("the tracker")
        if thread is None:
            try:
                thread = tracker.comments(ref)
            except Exception as exc:  # noqa: BLE001 — said as what could not be read
                log.info("the comments of %s could not be read (%s)", ref, str(exc)[:120])
                thread = None
        if thread is None:
            unread.append("the card's comments")
        else:
            for c in reversed(list(thread)):
                body = str(getattr(c, "body", "") or "")
                if comment_by_the_platform(c) \
                        and after_merge.says_merged(body):
                    return MERGED, " ".join(body.split())[:300]
    pull = pull_request_of(project, ref)
    if pull is None:
        unread.append("the forge")
    elif pull[0] == "merged":
        return MERGED, f"its pull request {pull[1]} is merged"
    elif pull[0] == "open":
        return UNKNOWN, f"its pull request {pull[1]} is open and no job holds it"
    if unread:
        return UNKNOWN, "could not read " + ", ".join(dict.fromkeys(unread))
    return None


def _list_bound() -> int:
    from beeverforge.product import parked

    return int(parked.RUNNING_LIMIT)


def _job_of(rows: list[dict], project: str, ref: str) -> dict | None:
    from beeverforge.contracts.refs import canonical_ref

    want = canonical_ref(ref).upper()
    return next((r for r in rows if r.get("project") == project
                 and str(r.get("status") or "") == "running"
                 and canonical_ref(str(r.get("issue") or "")).upper() == want), None)


def _parked(row: dict) -> bool:
    """Whether a live job holds its card on a person, by the one definition (`briefing.held_at`)."""
    from beeverforge.product.briefing import held_at

    return bool(held_at(row))


#: WHAT A PARKED JOB WAITS ON, by its need (`ladder.need_kind`), and the verb that answers it — in
#: English, as the log, the operators' commands and the roles' facts read it. A person reads the
#: wait in their language (`said_waiting_on`), never this phrase inside a sentence of theirs.
_WAITS = {"decision": ("a decision", "resume with one of its options"),
          "merge": ("a merge", "merge, adjust or discard"),
          "approval": ("a production approval", "approve or reject"),
          "rate_limit": ("the provider's rate limit", "resume"),
          "wedged": ("nothing that can advance it", "stop"),
          "tech_lead": ("the Tech Lead, who is working on it", "nobody: a person is told if the "
                        "Tech Lead cannot settle it"),
          "person": ("a person", "resume or skip")}


def _waiting_on(row: dict) -> tuple[str, str]:
    """What a parked job waits on and the verb that answers it (`ladder.need_kind`)."""
    from beeverforge.floor.ladder import need_kind
    from beeverforge.runtime.temporal.vocabulary import the_lead_has_it

    if the_lead_has_it(row.get("action")):
        return _WAITS["tech_lead"]
    return _WAITS.get(need_kind(row), _WAITS["person"])


#: …AND THE SAME WAITS AS A PERSON READS THEM, by need (the live check of 2026-12-15: a reply on a
#: card said in Portuguese that the job waited on "a decision").
_WAITS_SAID = {
    "en": {kind: on for kind, (on, _how) in _WAITS.items()},
    "pt-BR": {"decision": "uma decisão", "merge": "um merge",
              "approval": "uma aprovação para produção",
              "rate_limit": "o limite de uso do provedor",
              "wedged": "nada que o faça avançar",
              "tech_lead": "o Tech Lead, que está cuidando disso", "person": "uma pessoa"},
}


def said_waiting_on(on: str, language: str | None) -> str:
    """What a parked job waits on (`CardState.waiting_on`, as `_WAITS` writes it) in `language` —
    the phrase as it was written when it is none of this module's, and "a person" for nothing."""
    from beeverforge.product.voice import _pick

    phrase = " ".join(str(on or "").split()) or _WAITS["person"][0]
    kind = next((k for k, (said, _how) in _WAITS.items() if said == phrase), "")
    return _pick(_WAITS_SAID, language).get(kind, phrase) if kind else phrase


# ── the card's record ──────────────────────────────────────────────────────────────────────────

def _from_the_record(project, ref: str, *, tracker=None,
                     thread: list | None = None) -> tuple[str, object | None, str]:
    """`(kind, ending, why)` from the card's record, for a card no job holds — a refinement held
    to the card as it reads now and to what people said on it since (`endings.awaiting_of`, the
    one reading the start door and the board ask), never the record's marker alone."""
    from beeverforge.lifecycle import reading
    from beeverforge.runtime import endings, unanswered

    history = endings.history_of(project, ref)
    if history is None:
        # A RECORD THAT COULD NOT BE READ, OR NONE KEPT, SAYS NOTHING ABOUT THE CARD: never "not
        # started" — the facts outside it may still settle it, and else the card stays where it is
        return UNKNOWN, None, "could not read its record"
    move = history.latest_move
    why = str(getattr(move, "why", "") or "")
    if (move is not None and str(move.after or "") in _DELIVERY_TO_COME) \
            or reading.merged_and_not_delivered(history):
        return MERGED, None, why
    if left := unanswered.left(history):
        return LEFT, None, str(left.get("why") or "") or why
    found = endings.awaiting_of(project, ref, history, thread=thread, tracker=tracker)
    if found is not None:
        return AWAITING_REFINEMENT, found, found.reason or why
    streak = endings.streak(history)
    if streak:
        return ENDED, streak[0], streak[0].reason or why
    return NOT_STARTED, None, why


def _asked(project, ref: str) -> bool | None:
    """Whether a question put on the card before its plan still waits for an answer — None when the
    ledger could not be read: an unread ledger asks nothing of the card and says nothing either."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CARD_QUESTION, waiting

    want = canonical_ref(ref)
    try:
        rows = list(loop_store.read(str(getattr(project, "name", "") or ""), strict=True))
    except Exception as exc:  # noqa: BLE001 — said, and the caller keeps the card where it is
        log.info("%s the ledger could not be read for %s (%s)", UNREAD, ref, str(exc)[:120])
        return None
    return any(canonical_ref(x.subject) == want for x in waiting(rows, kind=CARD_QUESTION))


def _where(project, ref: str, board) -> tuple[str, str]:
    """`(column, stage key)` of the card on its board — `("", "")` when it cannot be said."""
    from beeverforge.adapters.board.base import stage_key
    from beeverforge.contracts.refs import board_key, canonical_ref
    from beeverforge.util.causes import describe_whole

    try:
        if board is None:
            from beeverforge.adapters.board import build_polled_board

            board = build_polled_board(project)
        if board is None:
            return "", ""
        placed = board.columns() or {}
        key = board_key(placed, ref) or canonical_ref(ref)
        column = str(placed.get(key) or "")
        return column, (stage_key(board, column) if column else "")
    except Exception as exc:  # noqa: BLE001 — where it sits is one fact of several
        log.info("%s the column of %s could not be read (%s)", UNREAD, ref,
                 " ".join(describe_whole(exc, limit=200).split()))
        return "", ""


def of(project, ref: str, *, board=None, rows: list[dict] | None = None,
       column: tuple[str, str] | None = None, live: dict | None = None,
       tracker=None, thread: list | None = None) -> CardState:
    """`ref`'s real state on `project` — see the module. CALLED FROM A THREAD (it reads the engine
    on the process's standing loop); an async caller hands it to `asyncio.to_thread`. `rows` are
    the engine's live jobs when the caller already read them, `column` the card's
    `(column, stage)` when it already knows them, and `live` the engine's answer for this one card
    when the caller asked it itself (an action row, through its own client): `{}` for no job,
    `{"unreadable": True}`, or `{"running": True, "parked": bool, "waiting_on", "answer_it"}`."""
    from beeverforge.contracts.refs import canonical_ref

    card = canonical_ref(ref)
    name = str(getattr(project, "name", "") or "")
    where, stage = column if column is not None else _where(project, card, board)
    if live is not None:
        if live.get("unreadable"):
            return CardState(ref=card, kind=UNREADABLE, column=where, stage=stage,
                             why="the engine could not be asked whether a job holds it")
        if live.get("running"):
            if (live.get("parked") and str(live.get("waiting_on") or "").endswith("merge")
                    and merged_at_its_gate(project, card)):
                return _merged_and_finishing(card, where, stage)
            if live.get("parked"):
                return CardState(ref=card, kind=PARKED, column=where, stage=stage,
                                 waiting_on=str(live.get("waiting_on") or ""),
                                 answer_it=str(live.get("answer_it") or ""))
            return CardState(ref=card, kind=RUNNING, column=where, stage=stage)
        rows = []
    if rows is None:
        try:
            rows = running_jobs()
        except Exception as exc:  # noqa: BLE001 — said below, as unreadable
            log.warning("%s %s#%s (%s)", UNREAD, name, card, str(exc)[:160])
            rows = None
    if rows is None:
        log.warning("%s %s#%s — the engine could not be asked whether a job holds it", UNREAD,
                    name, card)
        return CardState(ref=card, kind=UNREADABLE, column=where, stage=stage,
                         why="the engine could not be asked whether a job holds it")
    job = _job_of(rows, name, card)
    if job is None and len(rows) >= _list_bound():
        # A LIST AT ITS BOUND MAY HAVE LEFT THE CARD'S JOB OFF IT: "no job" cannot be said
        log.warning("%s %s#%s — the engine's list of running jobs is at its bound (%d), so the "
                    "card's job may be beyond it", UNREAD, name, card, len(rows))
        return CardState(ref=card, kind=UNREADABLE, column=where, stage=stage,
                         why="the engine's list of running jobs was cut at its bound")
    if job is not None:
        [job] = read_now(project, [job])
        if job.get("state") == "merged":
            return _merged_and_finishing(card, where, stage)
        if job.get("unread"):
            log.warning("%s %s#%s — its job did not answer, so whether it works or waits for a "
                        "person is not known", UNREAD, name, card)
            return CardState(ref=card, kind=UNREADABLE, column=where, stage=stage,
                             why="its job did not answer")
        if _parked(job):
            from beeverforge.product.briefing import held_at

            on, how = _waiting_on(job)
            return CardState(ref=card, kind=PARKED, column=where, stage=stage,
                             job_state=str(job.get("state") or ""), waiting_on=on, answer_it=how,
                             gate=held_at(job))
        return CardState(ref=card, kind=RUNNING, column=where, stage=stage,
                         job_state=str(job.get("state") or ""))
    kind, ending, why = _from_the_record(project, card, tracker=tracker, thread=thread)
    if kind in (NOT_STARTED, UNKNOWN):
        unread_record = why if kind == UNKNOWN else ""
        found = _beyond_the_record(project, card, tracker=tracker, thread=thread)
        if found is not None:
            kind, said = found
            why = f"{unread_record}; {said}" if unread_record and kind == UNKNOWN else said
            if kind == UNKNOWN:
                log.warning("%s %s#%s — %s", UNREAD, name, card, why)
        elif unread_record:
            log.warning("%s %s#%s — %s", UNREAD, name, card, unread_record)
    if kind == NOT_STARTED:
        asked = _asked(project, card)
        if asked is None:
            log.warning("%s %s#%s — the ledger could not be read, so a question waiting on it is "
                        "not known", UNREAD, name, card)
            return CardState(ref=card, kind=UNREADABLE, column=where, stage=stage,
                             why="the ledger of questions could not be read")
        if asked:
            kind = ASKED
    # WHAT A CARD WAITS FOR IS A PERSON'S ACCEPTANCE, whether its last run ended, a question about
    # it waits, it awaits refinement or nothing was ever recorded: it says so, and nothing written
    # on it changes that
    if kind in (NOT_STARTED, ENDED, ASKED, AWAITING_REFINEMENT) and _waits_for_acceptance(
            project, card, tracker):
        kind = AWAITING_ACCEPTANCE
    # NO JOB HERE IS NOT NO JOB: whatever this record or the pull request says, the claim is asked.
    # A pull request open, or merged, is a stage of the holder's own job, and what is left of a
    # merged card is the holder's to finish. Only a card its tracker has closed is past it.
    if kind != CLOSED:
        other = _held_by_another(project, card, stage)
        if other is not None:
            said = other[1]
            if other[0] == UNREADABLE and kind in (MERGED, UNKNOWN) and why:
                said = f"{why}; {said}"
            return CardState(ref=card, kind=other[0], column=where, stage=stage, why=said,
                             held_by=other[2])
    return CardState(ref=card, kind=kind, column=where, stage=stage, ending=ending, why=why)


def _held_by_another(project, card: str, stage: str) -> tuple[str, str, str] | None:
    """`(kind, why, deployment)` for a card of a shared board's work column whose claim another
    deployment holds (`HELD_ELSEWHERE`), or whose claim or its holder could not be told
    (`UNREADABLE`: a failed lookup is unknown, never absence); None when this deployment may treat
    it as unheld — the board is not shared, the card is not in a work column, nobody holds it, or
    this deployment's own claim does. A project that does not share its board reads nothing."""
    from beeverforge.adapters.board.columns import WORK_KEYS
    from beeverforge.runtime import claims

    if not claims.shared_board(project) or stage not in WORK_KEYS:
        return None
    name = str(getattr(project, "name", "") or "")
    try:
        from beeverforge.runtime.temporal.activities import _forge_for

        holder = claims.holder_of(project, card, forge=_forge_for(project))
    except Exception as exc:  # said by name; the card is then not moved
        log.warning("%s %s#%s — its claim could not be read (%s)", UNREAD, name, card,
                    str(exc)[:160])
        return UNREADABLE, "its claim could not be read", ""
    if holder is None:
        return None
    # WHOSE CLAIM IT IS, BY THE ID THE WORKER CLAIMS AS, never by this process's environment: the
    # panel and the command line may name another id, or none, and would read this deployment's
    # own leftover claim as another's. Asked only of a card that is held.
    ours = claims.the_workers_deployment()
    if ours is None:
        return (UNREADABLE, f"its claim is held by {holder.deployment}, and no worker answered "
                            f"whether that is this deployment", "")
    if holder.deployment == ours[0]:
        return None
    return HELD_ELSEWHERE, f"its claim is held by {holder.deployment}", holder.deployment


def stranded_among(project, cards: list[tuple[str, str, str]], *, tracker=None) -> set[str]:
    """The refs among `cards` — `(ref, column, stage key)` — that a work column holds with no job
    behind them (`CardState.stranded`), canonical. ONE READ OF THE ENGINE for them all, and only
    for cards in a work column. An engine that could not be asked, or a card that could not be read,
    is never "stranded": the set is then smaller, never a guess. NEVER RAISES."""
    from beeverforge.adapters.board.columns import WORK_KEYS
    from beeverforge.contracts.refs import canonical_ref

    work = [(ref, column, key) for ref, column, key in cards if key in WORK_KEYS]
    if not work:
        return set()
    try:
        rows = running_jobs()
    except Exception as exc:  # noqa: BLE001 — said by name; nothing is stranded on a guess
        log.warning("%s the engine could not be asked which work cards have no job (%s)", UNREAD,
                    str(exc)[:160])
        return set()
    if rows is None:
        log.warning("%s the engine could not be asked which work cards have no job", UNREAD)
        return set()
    found: set[str] = set()
    for ref, column, key in work:
        try:
            if of(project, ref, rows=rows, column=(column, key), tracker=tracker).stranded:
                found.add(canonical_ref(ref))
        except Exception as exc:  # noqa: BLE001 — one card that could not be read is not stranded
            log.warning("%s %s#%s could not be read for a missing job (%s)", UNREAD,
                        getattr(project, "name", "?"), ref, str(exc)[:160])
    return found


def _waits_for_acceptance(project, ref: str, tracker=None) -> bool:
    """Whether the card is held for a person's acceptance of verifying it by hand — read from the
    card as it stands (`readiness.awaits_acceptance`), so an answer written on it, or a record that
    calls it "ended", never lifts it. A card that could not be read is not said to be held."""
    from beeverforge.product import readiness

    try:
        if tracker is None:
            from beeverforge.techlead.conversation import tracker_for

            tracker = tracker_for(project)
        return bool(tracker is not None and readiness.awaits_acceptance(tracker.get_ticket(ref)))
    except Exception as exc:  # noqa: BLE001 — what could not be read is not "waits for a person"
        log.info("%s %s#%s — whether it waits for an acceptance could not be read (%s)", UNREAD,
                 getattr(project, "name", "?"), ref, str(exc)[:120])
        return False


def _merged_and_finishing(card: str, column: str, stage: str) -> CardState:
    return CardState(ref=card, kind=MERGED, column=column, stage=stage, job_state="merged",
                     why="its pull request is merged and its job is doing its last steps")


# ── what is said of it ─────────────────────────────────────────────────────────────────────────

_SAID = {
    "en": {
        RUNNING: "a job is working on {card} now",
        PARKED: "the job on {card} is stopped and waits on {on}",
        MERGED: "{card}'s change is merged and its delivery is still to come",
        AWAITING_REFINEMENT: ("{card} has no job: it is not started, and it awaits refinement with "
                              "the product owner"),
        ENDED: "{card} has no job: it is not started (its last run ended without delivering)",
        ASKED: "{card} has no job: it waits for the answer to the question asked on it",
        LEFT: ("{card} has no job: its last one ended because nobody answered what it stopped on; "
               "its work is kept, and an answer starts it again"),
        AWAITING_ACCEPTANCE: ("{card} has no job: it is not started, and it waits for a person to "
                              "accept verifying it by hand"),
        NOT_STARTED: "{card} has no job: it is not started",
        UNREADABLE: "whether a job holds {card} could not be read just now",
        CLOSED: "{card} is closed",
        UNKNOWN: "what happened to {card} could not be settled from what could be read",
        HELD_ELSEWHERE: "{card} has no job here: deployment {holder} holds its claim and works it",
    },
    "pt-BR": {
        RUNNING: "um trabalho está em andamento no {card} agora",
        PARKED: "o trabalho no {card} está parado e espera por {on}",
        MERGED: "a mudança do {card} foi integrada e a entrega dela ainda vai acontecer",
        AWAITING_REFINEMENT: ("o {card} não tem trabalho em andamento: não começou, e aguarda "
                              "refinamento com o product owner"),
        ENDED: ("o {card} não tem trabalho em andamento: não começou (a última execução terminou "
                "sem entregar)"),
        ASKED: ("o {card} não tem trabalho em andamento: espera a resposta à pergunta feita "
                "nele"),
        LEFT: ("o {card} não tem trabalho em andamento: o último terminou porque ninguém respondeu "
               "ao que o parou; o que foi feito está guardado, e uma resposta o retoma"),
        AWAITING_ACCEPTANCE: ("o {card} não tem trabalho em andamento: não começou, e espera uma "
                              "pessoa aceitar verificá-lo à mão"),
        NOT_STARTED: "o {card} não tem trabalho em andamento: não começou",
        UNREADABLE: "não consegui ler agora se há um trabalho no {card}",
        CLOSED: "o {card} está fechado",
        UNKNOWN: "não consegui saber o que aconteceu com o {card} a partir do que deu para ler",
        HELD_ELSEWHERE: ("o {card} não tem trabalho aqui: a implantação {holder} detém a "
                         "reivindicação dele e o executa"),
    },
}


def said(state: CardState, *, language: str | None = None) -> str:
    """The state in one clause, in `language` — the product voice's choice of table, so Portugal
    reads its own."""
    from beeverforge.product.voice import _pick

    table = _pick(_SAID, language)
    return table[state.kind].format(card=f"#{state.ref}",
                                    on=said_waiting_on(state.waiting_on, language),
                                    holder=state.held_by)


# ── a card with nothing behind it goes where it belongs ────────────────────────────────────────

#: The fact a settling move carries, so the door says why on the card — once, on that move.
SETTLED = "settled"

_SETTLED = {
    "en": ("No job was behind this card in {column}: it is not started, so it is back in the "
           "Backlog{refine}. {why}"),
    "pt-BR": ("Nenhum trabalho estava por trás deste cartão em {column}: ele não começou, então "
              "voltou para o Backlog{refine}. {why}"),
}
#: …and of one whose job ended with no answer, moved because a person acts on it now
_SETTLED_LEFT = {
    "en": ("The job on this card had ended with no answer. Somebody acts on it now, so it is in "
           "the Backlog; what was done is kept for its next job. {why}"),
    "pt-BR": ("O trabalho neste cartão tinha terminado sem resposta. Alguém mexe nele agora, então "
              "ele está no Backlog; o que foi feito está guardado para o próximo trabalho. {why}"),
}
_SETTLED_REFINE = {"en": ", awaiting refinement with the product owner",
                   "pt-BR": ", aguardando refinamento com o product owner"}
#: What the column is called when the board did not say: the platform's words for the stage.
_A_PARK = {"en": "a Needs Tech Intervention column",
           "pt-BR": "uma coluna Needs Tech Intervention"}
_SETTLED_WHY = {"en": "It was there because: {why}", "pt-BR": "Estava lá porque: {why}"}


def settled_note(state: CardState, *, language: str | None = None) -> str:
    """The one comment on a card moved out of a needs-action column with nothing behind it."""
    from beeverforge.product.voice import _pick

    why = " ".join(str(state.why or "").split())[:300]
    if state.kind == LEFT:
        return " ".join(_pick(_SETTLED_LEFT, language).format(
            why=_pick(_SETTLED_WHY, language).format(why=why) if why else "").split())
    return " ".join(_pick(_SETTLED, language).format(
        column=state.column or _pick(_A_PARK, language),
        refine=_pick(_SETTLED_REFINE, language) if state.kind == AWAITING_REFINEMENT else "",
        why=_pick(_SETTLED_WHY, language).format(why=why) if why else "").split())


def settle(project, state: CardState, *, by: str = "the platform", tracker=None,
           board=None) -> str:
    """Move a STRANDED card — a needs-action column holding it with nothing behind it — to its real
    state, the backlog, through its door (`reordered`), with ONE comment that says why; and a card
    whose job ended with no answer (`LEFT`), which only a person's act brings here. Returns the
    column it is in now, or `""` when nothing moved: it was not stranded, or the door refused or
    failed, which is said in the log by name. IDEMPOTENT: a settled card is in the backlog, and is
    not stranded any more."""
    if not (state.stranded or state.kind == LEFT):
        return ""
    from beeverforge.lifecycle import CardEvent, transition

    name = str(getattr(project, "name", "") or "")
    language = getattr(project, "language", None)
    moved = transition(project, f"#{state.ref}", CardEvent.REORDERED, by=by,
                       why="no job was behind it", tracker=tracker, board=board,
                       facts={SETTLED: state.kind,
                              "note": settled_note(state, language=language)})
    if moved.refused or moved.outcome("place").startswith("failed"):
        log.warning("BEEVERFORGE_CARD_NOT_SETTLED %s#%s stays in %r with nothing behind it (%s)",
                    name, state.ref, state.column, moved.refused or moved.outcome("place"))
        return ""
    log.info("BEEVERFORGE_CARD_SETTLED %s#%s moved from %r to the backlog: %s", name, state.ref,
             state.column, state.kind)
    return backlog_name(board)


def backlog_name(board) -> str:
    """The board's own name for its backlog, else the stage's key: never the platform's literal."""
    from beeverforge.adapters.board.base import stage_column

    try:
        named = stage_column(board, "backlog") if board is not None else ""
    except Exception as exc:  # noqa: BLE001 — the name is only what the answer says
        log.info("the backlog's name could not be read (%s)", str(exc)[:120])
        named = ""
    return named or "backlog"
