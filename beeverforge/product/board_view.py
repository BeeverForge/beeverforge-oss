"""The board the product owner SEES (#1032).

THE PRODUCT AREA HAD NO VIEW OF THE BOARD. The product owner could not see, beside the requirements,
what waited in Backlog, what was queued, what was being built and what stopped. This is that read,
and it is COMPOSED FROM READS THAT EXIST — the board (`product/board.py`), the Tech Lead's start
check (`techlead/sight.py::judge`), what a card waits for (`runtime/waits.py`), the lane
(`runtime/lanes.py::reading`), the cards awaiting refinement with the product owner
(`runtime/endings.py`) and the needs-action conversations — with no store of its own.

SIX COLUMNS, in the order a person reads them: `backlog`, `todo` (the queue, in the order its
cards will start — the pickup's own, `pickup_order.start_order`, with `position` 1 for the card
that starts next and None, with `held_by`, for a card that waits), `building`, `review`,
`needs_action`, `done`. A column is a STAGE KEY read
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

from beeverforge.contracts.refs import ref_label

log = logging.getLogger("beeverforge.product.board_view")

#: The columns, in reading order, and the neutral stage keys each one is (`adapters/board/columns`).
COLUMNS = ("backlog", "todo", "building", "review", "needs_action", "done")
_COLUMN_OF_STAGE = {"backlog": "backlog", "todo": "todo", "in_progress": "building",
                    "in_review": "review", "needs_review": "review", "needs_action": "needs_action",
                    "done": "done"}
#: How many finished cards the read carries — the newest; `counts` says how many there are.
MAX_DONE = 30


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


def delivers_document(ref: str, body: str, *, delivered: dict) -> dict | None:
    """The document a card delivers (T4): `{id, name, delivered: True}` for the document its job
    filed (`provenance.json`, `source: delivered`, `card` — `delivered` is `{card: (id, name)}`,
    an unmoved project's code-repository records included), `{id: "", name: "", delivered: False}`
    for a card whose front matter says it delivers documents (`Ticket.delivers`, T7) and has not
    yet, else None."""
    found = delivered.get(str(ref))
    if found is not None:
        return {"id": found[0], "name": found[1], "delivered": True}
    try:
        from beeverforge.adapters.tracker.parse import parse_ticket_body

        card = parse_ticket_body(id=str(ref), title="", body=body or "", repo="")
    except Exception as exc:  # noqa: BLE001 — a card that cannot be read delivers nothing known
        log.info("card %s could not be read for what it delivers (%s)", ref, str(exc)[:120])
        return None
    if str(getattr(card, "delivers", "") or "") in ("documents", "both"):
        return {"id": "", "name": "", "delivered": False}
    return None


def _empty() -> dict:
    return {name: [] for name in COLUMNS}


def unread(why: str, project, *, language: str | None = None) -> dict:
    """The answer for a board that could not be read — said, and not six empty columns."""
    return {"project": str(getattr(project, "name", "") or ""), "read": False,
            "why": str(why)[:240], "columns": _empty(), "counts": dict.fromkeys(COLUMNS, 0),
            "lane": None, "gaps": [], "language": language or "", "windows": None}


def windows_of(counts: dict, shown: dict, *, offset: int, show_all: bool,
               done: dict | None = None) -> dict:
    """What each column of the read shows and how many there are in all (T5): `{shown, total,
    days, offset, more, at_most, said}` per stage key. `days` is None — this read is not a window in
    time. DONE IS NOT COUNTED HERE: a delivered card is closed and off the board's columns, so this
    read's own Done column never held one (seen on a deployment: "0 in all" over fifty delivered
    cards). Done's window is `done`, the floor's own (`floor/delivered.done_of`) — and with none,
    there is no window for Done, never a zero."""
    out = {}
    if done is not None:
        out["done"] = dict(done)
    for name in COLUMNS:
        if name == "done":
            continue
        total, seen = counts.get(name, 0), shown.get(name, 0)
        cut = name == "done" and not show_all
        more = name == "done" and offset + seen < total
        said = (f"the {seen} newest of {total}" if cut and seen < total
                else f"{seen} of {total}, from number {offset + 1}" if name == "done" and offset
                else f"{total} in all")
        out[name] = {"shown": seen, "total": total, "days": None, "offset": offset if
                     name == "done" else 0, "more": more,
                     "at_most": MAX_DONE if cut else None, "said": said}
    return out


def compose(project, *, tickets, stages, verdicts, todo, sessions=None, asking=(), lane=None,
            language: str | None = None, gaps=(), awaiting=None, live=None,
            done_offset: int = 0, show_all: bool = False, delivered=None,
            done: tuple[list[dict], dict | None] | None = None, places=None,
            refusals=None, repositories=None) -> dict:
    """The board as the product area draws it. Pure: everything it needs is handed in.

    `tickets` are the board's cards (`triage.Ticket`), `stages` the board's `{column: stage key}`,
    `verdicts` the start check of the backlog cards (`{ref: NotReady | None}`; a ref with no entry
    was not checked), `todo` the queued cards as contract `Ticket`s IN QUEUE ORDER (what each waits
    for is read from them), `sessions` `{card ref: needs-action conversation}` and `asking` the
    refs with an ask to the Tech Lead in flight. `awaiting` is `{ref: Ending}`, the backlog
    cards AWAITING REFINEMENT WITH THE PRODUCT OWNER (`runtime/endings.py`) — said on the card as
    that, never as a card that holds the lane — or None when the record could not be read.
    `live` is the refs a job holds now (the engine's running jobs), or None when they were not
    read: a needs-action card says whether a job is behind it (`has_job`, T1) — None when that
    is not known, never a guess.

    `refusals` is `{ref: ready.Verdict}`, the start check's newest recorded verdicts
    (`ready.newest_of`), or None when they were not read: a refusal of the card's text as it reads
    now holds it (`runtime/startable.py`).

    `repositories` is `{ref: card_repo.NotRunHere}`, the backlog cards of a repository no job of
    this board works (`startable.repositories_of`).

    `places` IS THE QUEUE'S OWN NUMBERING (`sight.queue`, `Queue.places`) — the one the Tech Lead,
    the role and the asks read. Left out, it is computed here over `tickets` and `todo`, which is
    right only when they are what the queue was read from."""
    from beeverforge.runtime import circles, endings, pickup_order, startable
    from beeverforge.runtime.pickup_order import said_needs_label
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
                "stage": stage, "column": str(ticket.column or ""),
                # THE DOCUMENT IT DELIVERS (T4), openable in Documents once delivered
                "delivers_document": delivers_document(str(ticket.number), ticket.body or "",
                                                       delivered=delivered or {}),
                # THE REPOSITORY ITS CHANGE IS IN, when its board keeps it beside a number that
                # does not say it (#1288): "" for the project's own
                "repository": str(getattr(ticket, "repo", "") or "")}
        by_ref[card["ref"]] = card
        columns[stage].append(card)
    repo = circles.repo_of(project)
    graph, labels = circles.of_the_board(tickets, default_repo=repo), {
        circles.key(t.number, repo): ref_label(t.number) for t in tickets}
    for ref, card in by_ref.items():
        # THE CIRCLE OF WAITS IT IS IN, OR WAITS ON, card by card and back to the first: [] for none
        card["circle"] = [labels.get(k, k) for k in circles.ahead_of(graph, circles.key(ref, repo))]
    # WHETHER EACH BACKLOG CARD CAN START, BY THE ONE READING (`runtime/startable.py`): its record
    # (refused by the start check and unchanged since, awaiting refinement, a question open), its
    # waits (a circle, a part with no card, words that name no card) and the start check's verdict
    # — what the role's board and the queue's proposal say of it too. What the platform's parser
    # reads off a card's text alone is the start check's to judge here, which this page shows
    reading = startable.reading(project, tickets, [c["ref"] for c in columns["backlog"]],
                                stages=stages, checked=verdicts, awaiting=awaiting,
                                refusals=refusals, questions=sessions,
                                repositories=repositories)
    for card in columns["backlog"]:
        found = (awaiting or {}).get(card["ref"])
        # WHAT WAS FOUND, AS DATA: the reason sentence, and the builder's finding part by part
        # when it gave one (what it needed, where it looked, what would unblock it), with its
        # cause and whether the start check found it before any run
        card["awaiting_refinement"] = (None if found is None else {
            "since": found.at, "finding": found.reason, "cause": found.cause,
            "found_by": found.found_by or "run", "parts": found.finding,
            "said": endings.said_awaiting(found, language=language)})
        if found is not None:
            card["session"] = str(sessions.get(card["ref"], "") or "")
        if card["ref"] in verdicts:
            verdict = verdicts[card["ref"]]
            card["ready"] = verdict is None
            card["reason"] = "" if verdict is None else verdict.reason
        else:
            card["ready"], card["reason"] = None, ""
        judged = startable.judge(card["ref"], reading, language=language)
        held = [w for w in judged.holds if w.kind not in startable.GUESSED]
        card["cannot_start"] = [{"kind": w.kind, "said": w.said} for w in held]
        # A WAIT IN WORDS THAT NAME NO CARD IS NOT KNOWN TO BE READY: which card they mean is
        # asked at its start. Every other reason is known: the card does not start as it is
        if held and all(w.kind == startable.WAIT_UNREAD for w in held):
            if card["ready"]:
                card["ready"], card["reason"] = None, "; ".join(w.said for w in held)
        elif held:
            card["ready"], card["reason"] = False, "; ".join(w.said for w in held)
    # THE QUEUE, IN THE ORDER ITS CARDS WILL START — the pickup's own (`sight.queue`, through
    # `pickup_order.start_order`): `position` 1 starts next, and a card that waits for a card
    # still open has no number and says what it waits for (`held_by`), numbered by the same
    # function (`pickup_order.places`) the Tech Lead and the asks read. Then any queued card the
    # Tech Lead's read could not read, unnumbered: its place is not known
    order = [str(c.id).lstrip("#") for c in todo]
    read = {str(c.id).lstrip("#"): c for c in todo}
    waits = {ref: [_shown(w) for w in waits_of(c)] for ref, c in read.items()}
    # BESIDE THE LIST, ITS CAUSE (#1025): who decided it, when, from which sentence, and how a
    # person changes it — None for a card nobody decided for, which waits for nothing
    causes = {ref: cause_of(c, language=language) for ref, c in read.items()}
    queued = {c["ref"]: c for c in columns["todo"]}
    columns["todo"] = ([queued[r] for r in order if r in queued]
                       + [c for r, c in queued.items() if r not in order])
    open_elsewhere = [t.number for t in tickets
                      if str(t.state or "open").lower() == "open" and str(t.number) not in queued]
    placed = (places if places is not None
              else pickup_order.places(order, read, open_elsewhere=open_elsewhere,
                                       undelivered=pickup_order.undelivered_of(tickets)))
    asking = {str(a).lstrip("#") for a in asking}
    for card in columns["todo"]:
        place = placed.get(card["ref"])
        card["position"] = None if place is None else place.position
        card["held_by"] = [] if place is None else [_shown(w) for w in place.held_by]
        # WHAT A START DOOR WILL TURN IT AWAY FOR, as it is (`runtime/startable.py`): no number
        card["turned_away"] = (startable.said_again(place, language) or None
                               if place is not None else None)
        # HELD BACK FOR A LABEL: no number, and why, in the pickup's own words
        lacks = () if place is None else tuple(place.needs_label)
        card["needs_label"] = list(lacks)
        card["held_back"] = said_needs_label(lacks) if lacks else None
        card["waits_for"] = waits.get(card["ref"], [])
        card["waits_cause"] = causes.get(card["ref"])
        card["ask_in_flight"] = card["ref"] in asking
    live = None if live is None else {str(r).lstrip("#") for r in live}
    for card in columns["needs_action"]:
        card["session"] = str(sessions.get(card["ref"], "") or "")
        # WHETHER A JOB IS BEHIND IT (T1): a card here with none is not started, and its way out
        # is the queue ("send back to the queue", `product_resume_parked`), never "resume"
        card["has_job"] = None if live is None else card["ref"] in live
    # DONE IS THE FLOOR'S DONE (T5, `floor/delivered.done_of`): the cards closed as delivered and
    # off the board's columns, with the floor's window — after any card its board still places
    # there (the newest `MAX_DONE` of those). `done` None: the caller read no delivered cards, and
    # Done says no window
    offset = max(0, int(done_offset or 0))
    counts = {name: len(cards) for name, cards in columns.items()}
    placed_done = sorted(columns["done"], key=lambda c: _number(c["ref"]), reverse=True)
    columns["done"] = placed_done[:MAX_DONE]
    window = None
    if done is not None:
        cards, window = done
        on_board = {c["ref"] for c in columns["done"]}
        columns["done"] += [_a_delivered_card(c, delivered=delivered or {}) for c in cards
                            if str(c.get("ref") or "") not in on_board]
        counts["done"] = len({c["ref"] for c in placed_done + columns["done"]})
    shown = {name: len(cards) for name, cards in columns.items()}
    return {"project": str(getattr(project, "name", "") or ""), "read": True, "why": "",
            "columns": columns, "counts": counts, "lane": lane, "gaps": list(gaps),
            "language": language or "",
            "windows": windows_of(counts, shown, offset=offset, show_all=show_all,
                                  done=window)}


def _refusals(project, refs, gaps: list[str]) -> dict | None:
    """The start check's newest recorded verdicts of `refs` (`ready.newest_of`), one read — None,
    with a gap, when they could not be read."""
    from beeverforge.runtime import ready

    found = ready.newest_of(project, refs)
    if found is None:
        gaps.append("what the start check recorded about the backlog's cards could not be read")
    return found


def _a_delivered_card(card: dict, *, delivered: dict) -> dict:
    """One card of the floor's Done read (`floor/delivered.delivered_cards`), as this read draws a
    card: its number, title, column and the document it delivered."""
    ref = str(card.get("ref") or "")
    return {"ref": ref, "shown": _shown(ref), "title": str(card.get("title") or ""),
            "requirement": None, "stage": "done", "column": str(card.get("column") or ""),
            "delivers_document": delivers_document(ref, "", delivered=delivered)}


def _the_floors_done(project, tracker, tickets, *, token: str | None, show_all: bool,
                     done_offset: int) -> tuple[list[dict], dict | None] | None:
    """Done as the floor's board reads it (`floor/delivered.done_of`) — the same cards, window and
    pages — or None when the board or the delivered cards could not be read. NEVER RAISES."""
    from beeverforge.adapters.board import build_board
    from beeverforge.floor.delivered import done_of
    from beeverforge.product.board import _credential

    name = str(getattr(project, "name", "") or "")
    try:
        board = build_board(project, token=_credential(project, token))
        placed = board.columns()
        names = board.column_names()
    except Exception as exc:  # noqa: BLE001 — said: Done then says no window
        log.warning("BEEVERFORGE_PRODUCT_BOARD_DONE_UNREAD project=%s — the board could not be "
                    "read for its Done (%s)", name, str(exc)[:160])
        return None
    if placed is None or tracker is None:
        return None
    cards, window = done_of(project, board, tracker, placed=placed, names=names,
                            # the open cards alone, as the floor's read says it: a closed card
                            # the board still places is one of Done's, counted in its window
                            # (`compose` draws it once)
                            shown={str(t.number) for t in tickets if t.state != "closed"},
                            everything=bool(show_all),
                            offset=max(0, int(done_offset or 0)))
    return None if window is None else (cards, window)


def _what_cards_delivered(project) -> tuple[dict, list[str]]:
    """`({card: (document id, name)}, gaps)` — the document each card delivered: its job's filing
    into the context repository (`provenance.json`, T7), and an unmoved project's design records in
    its code repository (`design_records.listed`)."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product import design_records
    from beeverforge.product.documents import provenance
    from beeverforge.product.documents_view import doc_id
    from beeverforge.product.key import product_key

    out: dict[str, tuple[str, str]] = {}
    gaps: list[str] = []
    try:
        lines = provenance.read(product_key(project))
    except (OSError, ValueError) as exc:
        log.warning("BEEVERFORGE_DOCUMENT_PROVENANCE_UNREAD product (%s)", str(exc)[:120])
        gaps.append("which documents the cards delivered could not be read")
        lines = {}
    for path, line in sorted(lines.items()):
        card = canonical_ref(str(line.get("card") or ""))
        if line.get("source") == provenance.DELIVERED and card:
            out.setdefault(card, (doc_id(path), str(line.get("title") or "")
                                  or path.rsplit("/", 1)[-1]))
    rows, said = design_records.listed(project)
    gaps += said
    for row in rows:
        if row.get("delivered_by"):
            out.setdefault(str(row["delivered_by"]), (row["id"], row["name"]))
    return out, gaps


def lane_of(project, jobs, *, language: str | None = None) -> dict:
    """The project's lane as `lanes.reading` says it; with the jobs unread, the lane's size and
    `read: False` — a running count of a list nobody could read would be a claim."""
    from beeverforge.runtime import lanes

    size = lanes.lane_of(project)
    if jobs is None:
        return {"lane": size, "running": None, "cards": [], "waiting": [], "turns": [],
                "parked": [], "read": False, **lanes.hot_paths_shown(project.name, size)}
    waits = lanes.recorded(project.name)
    return {**lanes.reading(project.name, size, jobs, waits, language=language,
                            overlaps=lanes.recorded_overlaps(project.name)), "read": True}


def product_board(project, *, jobs=None, tracker=None, token: str | None = None,
                  sessions=None, language: str | None = None, done_offset: int = 0,
                  show_all: bool = False) -> dict:
    """The board of `project` for the product area — see `compose`. NEVER RAISES: what could not be
    read is `read: False` with why, or a named gap beside what could.

    `jobs` are the rows of `view.list_jobs` (None: not read). The start check runs on every card of
    the backlog with the project's gates, exactly as the Tech Lead's seam runs it for the queue
    (`sight.checked`)."""
    try:
        return _product_board(project, jobs=jobs, tracker=tracker, token=token,
                              sessions=sessions, language=language, done_offset=done_offset,
                              show_all=show_all)
    except Exception as exc:  # noqa: BLE001 — the stage map, the tracker, the check: a reader degrades
        name = str(getattr(project, "name", "") or "")
        log.warning("BEEVERFORGE_PRODUCT_BOARD_UNREAD project=%s (%s)", name, str(exc)[:160])
        return unread(f"the board could not be read ({str(exc)[:120]})", project,
                      language=language)


def _product_board(project, *, jobs, tracker, token, sessions, language, done_offset: int,
                   show_all: bool) -> dict:
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CARD_QUESTION, waiting
    from beeverforge.product import techlead_asks
    from beeverforge.product.board import read_board, stages_for
    from beeverforge.runtime import card_state, startable
    from beeverforge.techlead import sight

    # A JOB AT A MERGE THAT HAPPENED IS A MERGED CARD, as the two roles read it
    jobs = None if jobs is None else card_state.read_now(project, jobs)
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
    # THE CARDS ARE THE BOARD READ'S, which this request just took: asking the tracker for each
    # one again was a round trip per card (#948)
    queue_found = sight.queue(project, tracker=tracker, read_first=True)
    todo, why = queue_found.cards, queue_found.why
    if todo is None:
        gaps.append(why)
        todo = []
    elif why:
        gaps.append(why)
    backlog_refs = [t.number for t in tickets
                    if _COLUMN_OF_STAGE.get(stages.get(t.column, ""), "") == "backlog"
                    and t.state != "closed"]
    found = sight.checked(project, tickets, backlog_refs, todo=todo, language=language)
    cards, verdicts = found.cards, found.verdicts
    if found.unread:
        gaps.append(f"{len(found.unread)} backlog card(s) could not be read and were not checked")
    if not found.asked:
        gaps.append("the readiness check is not available on this deployment")
    # ONLY A CONCLUSIVE VERDICT IS A VERDICT (review of #1059, fourth round). A card `judge` cleared
    # without the project's checks (the manifest could not be read) is in `verdicts` as None and
    # not in `judged`: read as it stood, it was drawn as ready. It is handed on as a card nobody
    # checked, which `compose` draws as `ready: None`, and the read says how many.
    if found.unjudged:
        gaps.append(f"{len(found.unjudged)} backlog card(s) were not checked: the project's checks "
                    f"could not be read")
    from beeverforge.runtime import endings

    try:
        awaiting = endings.awaiting_in(project, {str(c.id).lstrip("#"): c for c in cards})
    except endings.Unreadable as exc:
        log.warning("BEEVERFORGE_PRODUCT_BOARD_NO_RECORD project=%s (%s)", name, exc)
        gaps.append("which cards await refinement could not be read")
        awaiting = None
    try:
        ledger = list(loop_store.read(name))
        asking = (techlead_asks.in_flight(ledger, now=techlead_asks.stamp())
                  | {str(x.subject).lstrip("#") for x in waiting(ledger, kind=CARD_QUESTION)})
    except Exception as exc:  # noqa: BLE001 — the board stands without it, and says so
        log.warning("BEEVERFORGE_PRODUCT_BOARD_NO_LEDGER project=%s (%s)", name, str(exc)[:120])
        gaps.append("whether an ask is in flight could not be read")
        asking = set()
    delivered, said = _what_cards_delivered(project)
    gaps += said
    done = _the_floors_done(project, tracker, tickets, token=token, show_all=show_all,
                            done_offset=done_offset)
    if done is None:
        gaps.append("the cards delivered could not be read, so Done says no window")
    live = None if jobs is None else {
        str(r.get("issue") or "").lstrip("#") for r in jobs
        if r.get("project") == name and str(r.get("status") or "") == "running"}
    if live is None:
        # `has_job` IS NULL, AND SAID: the engine's jobs were not read (no engine reachable, or an
        # install without its client), so whether a job is behind a needs-action card is not known
        gaps.append("whether a job is behind a card that needs action could not be read")
    return compose(project, tickets=tickets, stages=stages, verdicts=verdicts, todo=todo,
                   sessions=sessions, asking=asking, lane=lane_of(project, jobs, language=language),
                   language=language, gaps=gaps, awaiting=awaiting, live=live,
                   done_offset=done_offset, show_all=show_all, delivered=delivered,
                   done=done, places=queue_found.places if todo else None,
                   refusals=_refusals(project, backlog_refs, gaps),
                   repositories=startable.repositories_of(project, {
                       str(c.id).lstrip("#"): c for c in cards}))
