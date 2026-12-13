"""The board the product owner SEES (#1032).

THE PRODUCT AREA HAD NO VIEW OF THE BOARD. The product owner could not see, beside the requirements,
what waited in Backlog, what was queued, what was being built and what stopped. This is that read,
and it is COMPOSED FROM READS THAT EXIST — the board (`product/board.py`), the Tech Lead's start
check (`techlead/sight.py::judge`), what a card waits for (`runtime/waits.py`), the lane
(`runtime/lanes.py::reading`) and the needs-action conversations — with no store of its own.

SIX COLUMNS, in the order a person reads them: `backlog`, `todo` (the queue, in the order the
factory takes it), `building`, `review`, `needs_action`, `done`. A column is a STAGE KEY read
through the board's own answer (`board.stages_for`), never a column name: a board whose
deployment renamed its columns reads the same.

WHAT A QUEUED CARD WAITS FOR is its decision (`depends_on`), never a card its text names (#1025):
`waits_for` keeps its list shape, and `waits_cause` beside it says who decided it, when, from which
sentence and how a person changes it — None for a card nobody decided for.

WHAT IT DOES NOT DO: put a card in To do. The product owner sees; the Tech Lead says what is ready
(`techlead_asks.py`).

THREE ANSWERS TRAVEL, as on the floor's board: a board that could not be read is `read: False` with
the reason — never six empty columns — and a card nobody checked is `ready: None`, never a yes.
"""

from __future__ import annotations

import logging

log = logging.getLogger("beeverforge.product.board_view")

#: The columns, in reading order, and the neutral stage keys each one is (`adapters/board/columns`).
COLUMNS = ("backlog", "todo", "building", "review", "needs_action", "done")
_COLUMN_OF_STAGE = {"backlog": "backlog", "todo": "todo", "in_progress": "building",
                    "in_review": "review", "needs_review": "review", "needs_action": "needs_action",
                    "done": "done"}
#: How many finished cards the read carries — the newest; `counts` says how many there are.
MAX_DONE = 30
#: How many of the backlog the readiness check is asked about (the Tech Lead's own bound).
MAX_CHECKED = 40


def _shown(ref) -> str:
    """A card as a person writes it: `#146`, `acme/web#4`, and a Jira key bare (`DAR-7`)."""
    from beeverforge.contracts.refs import ref_label

    return ref_label(ref)


def _requirement(body: str) -> int | None:
    from types import SimpleNamespace

    from beeverforge.product.readiness import requirement_of

    return requirement_of(SimpleNamespace(raw=body or ""))


def _number(ref: str) -> int:
    digits = "".join(c for c in str(ref) if c.isdigit())
    return int(digits) if digits else 0


def _empty() -> dict:
    return {name: [] for name in COLUMNS}


def unread(why: str, project, *, language: str | None = None) -> dict:
    """The answer for a board that could not be read — said, and not six empty columns."""
    return {"project": str(getattr(project, "name", "") or ""), "read": False,
            "why": str(why)[:240], "columns": _empty(), "counts": dict.fromkeys(COLUMNS, 0),
            "lane": None, "gaps": [], "language": language or ""}


def compose(project, *, tickets, stages, verdicts, todo, sessions=None, asking=(), lane=None,
            language: str | None = None, gaps=()) -> dict:
    """The board as the product area draws it. Pure: everything it needs is handed in.

    `tickets` are the board's cards (`triage.Ticket`), `stages` the board's `{column: stage key}`,
    `verdicts` the start check of the backlog cards (`{ref: NotReady | None}`; a ref with no entry
    was not checked), `todo` the queued cards as contract `Ticket`s IN QUEUE ORDER (what each waits
    for is read from them), `sessions` `{card ref: needs-action conversation}` and `asking` the
    refs with an ask to the Tech Lead in flight."""
    from beeverforge.runtime.waits import cause_of, waits_of

    sessions = dict(sessions or {})
    columns = _empty()
    by_ref = {}
    for ticket in tickets:
        stage = _COLUMN_OF_STAGE.get(stages.get(ticket.column, "") if ticket.column else "", "")
        if not stage:
            continue
        if stage != "done" and ticket.state == "closed":
            continue
        card = {"ref": str(ticket.number), "shown": _shown(ticket.number),
                "title": str(ticket.title or ""), "requirement": _requirement(ticket.body),
                "stage": stage, "column": str(ticket.column or "")}
        by_ref[card["ref"]] = card
        columns[stage].append(card)
    for card in columns["backlog"]:
        if card["ref"] in verdicts:
            verdict = verdicts[card["ref"]]
            card["ready"] = verdict is None
            card["reason"] = "" if verdict is None else verdict.reason
        else:
            card["ready"], card["reason"] = None, ""
    # THE QUEUE, IN THE ORDER THE FACTORY TAKES IT: the Tech Lead's read first, then any queued
    # card it could not read, in the board's own order
    order = [str(c.id).lstrip("#") for c in todo]
    waits = {str(c.id).lstrip("#"): [_shown(w) for w in waits_of(c)] for c in todo}
    # BESIDE THE LIST, ITS CAUSE (#1025): who decided it, when, from which sentence, and how a
    # person changes it — None for a card nobody decided for, which waits for nothing
    causes = {str(c.id).lstrip("#"): cause_of(c, language=language) for c in todo}
    queued = {c["ref"]: c for c in columns["todo"]}
    columns["todo"] = ([queued[r] for r in order if r in queued]
                       + [c for r, c in queued.items() if r not in order])
    asking = {str(a).lstrip("#") for a in asking}
    for place, card in enumerate(columns["todo"], start=1):
        card["position"] = place
        card["waits_for"] = waits.get(card["ref"], [])
        card["waits_cause"] = causes.get(card["ref"])
        card["ask_in_flight"] = card["ref"] in asking
    for card in columns["needs_action"]:
        card["session"] = str(sessions.get(card["ref"], "") or "")
    counts = {name: len(cards) for name, cards in columns.items()}
    columns["done"] = sorted(columns["done"], key=lambda c: _number(c["ref"]),
                             reverse=True)[:MAX_DONE]
    return {"project": str(getattr(project, "name", "") or ""), "read": True, "why": "",
            "columns": columns, "counts": counts, "lane": lane, "gaps": list(gaps),
            "language": language or ""}


def lane_of(project, jobs, *, language: str | None = None) -> dict:
    """The project's lane as `lanes.reading` says it; with the jobs unread, the lane's size and
    `read: False` — a running count of a list nobody could read would be a claim."""
    from beeverforge.runtime import lanes

    size = lanes.lane_of(project)
    if jobs is None:
        return {"lane": size, "running": None, "cards": [], "waiting": [], "parked": [],
                "read": False}
    waits = lanes.recorded(project.name)
    return {**lanes.reading(project.name, size, jobs, waits, language=language), "read": True}


def product_board(project, *, jobs=None, tracker=None, token: str | None = None,
                  sessions=None, language: str | None = None) -> dict:
    """The board of `project` for the product area — see `compose`. NEVER RAISES: what could not be
    read is `read: False` with why, or a named gap beside what could.

    `jobs` are the rows of `view.list_jobs` (None: not read). The start check runs on the first
    `MAX_CHECKED` cards of the backlog with the project's gates, exactly as the Tech Lead's seam
    runs it for the queue (`sight.judge`)."""
    try:
        return _product_board(project, jobs=jobs, tracker=tracker, token=token,
                              sessions=sessions, language=language)
    except Exception as exc:  # noqa: BLE001 — the stage map, the tracker, the check: a reader degrades
        name = str(getattr(project, "name", "") or "")
        log.warning("BEEVERFORGE_PRODUCT_BOARD_UNREAD project=%s (%s)", name, str(exc)[:160])
        return unread(f"the board could not be read ({str(exc)[:120]})", project,
                      language=language)


def _product_board(project, *, jobs, tracker, token, sessions, language) -> dict:
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CARD_QUESTION, waiting
    from beeverforge.product import techlead_asks
    from beeverforge.product.board import read_board, stages_for
    from beeverforge.techlead import sight

    name = str(getattr(project, "name", "") or "")
    try:
        tickets, error = read_board(project, token=token, limit=0, tracker=tracker)
    except Exception as exc:  # noqa: BLE001 — a reader degrades; it does not raise
        log.warning("BEEVERFORGE_PRODUCT_BOARD_UNREAD project=%s (%s)", name, str(exc)[:160])
        return unread(f"the board could not be read ({str(exc)[:120]})", project,
                      language=language)
    if error:
        return unread(str(error), project, language=language)
    stages = stages_for(project, tickets, token=token)
    gaps: list[str] = []
    if tracker is None:
        from beeverforge.techlead.conversation import tracker_for

        tracker = tracker_for(project)
    todo, why = sight.todo_cards(project, tracker=tracker)
    if todo is None:
        gaps.append(why)
        todo = []
    elif why:
        gaps.append(why)
    backlog_refs = [t.number for t in tickets
                    if _COLUMN_OF_STAGE.get(stages.get(t.column, ""), "") == "backlog"
                    and t.state != "closed"][:MAX_CHECKED]
    cards, missed = [], 0
    for ref in backlog_refs:
        try:
            cards.append(tracker.get_ticket(ref))
        except Exception as exc:  # noqa: BLE001 — a card that cannot be read is not checked
            missed += 1
            log.info("could not read backlog card %s (%s)", ref, str(exc)[:120])
    if missed:
        gaps.append(f"{missed} backlog card(s) could not be read and were not checked")
    judged: set[str] = set()
    verdicts, asked = sight.judge(project, cards, tracker=tracker, language=language,
                                  siblings=[*todo, *cards], judged=judged)
    if not asked:
        gaps.append("the readiness check is not available on this deployment")
    # ONLY A CONCLUSIVE VERDICT IS A VERDICT (review of #1059, fourth round). A card `judge` cleared
    # without the project's checks (the manifest could not be read) is in `verdicts` as None and
    # not in `judged`: read as it stood, it was drawn as ready. It is handed on as a card nobody
    # checked, which `compose` draws as `ready: None`, and the read says how many.
    unjudged = sorted(set(verdicts) - judged)
    if unjudged:
        gaps.append(f"{len(unjudged)} backlog card(s) were not checked: the project's checks "
                    f"could not be read")
    verdicts = {ref: verdict for ref, verdict in verdicts.items() if ref in judged}
    try:
        ledger = list(loop_store.read(name))
        asking = (techlead_asks.in_flight(ledger, now=techlead_asks.stamp())
                  | {str(x.subject).lstrip("#") for x in waiting(ledger, kind=CARD_QUESTION)})
    except Exception as exc:  # noqa: BLE001 — the board stands without it, and says so
        log.warning("BEEVERFORGE_PRODUCT_BOARD_NO_LEDGER project=%s (%s)", name, str(exc)[:120])
        gaps.append("whether an ask is in flight could not be read")
        asking = set()
    return compose(project, tickets=tickets, stages=stages, verdicts=verdicts, todo=todo,
                   sessions=sessions, asking=asking, lane=lane_of(project, jobs, language=language),
                   language=language, gaps=gaps)
