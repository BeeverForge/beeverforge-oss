"""The engine retrieves; the role reads files; `[[BUSCA: …]]` asks for more (#269 slice 2, ADR-0053
D8, D12).

BEFORE THE TURN, the engine searches the product's memory from the message — and, when the message
is too short to search on ("e o segundo?"), from the lines before it — and writes the hits, each
with its citation, as a file in the role's facts pack: `found/before-the-turn.md`, listed by the
manifest beside `board.md` and `decisions.md` (ADR-0041: facts are files). THAT SEARCH NEVER
INCLUDES A LINE SAID IN A GROUP TO SOMEBODY ELSE (D12): what was not addressed to the role is
searchable, and is never put in front of it by a search nobody asked for.

WHEN THE ROLE NEEDS MORE, it writes `[[BUSCA: <what to look for>]]` and nothing else; the engine
searches, writes `found/search-<round>.md`, and asks again with the prompt it asked the first time
and a note naming the file (`role.py::ProductRole._searched`). Text the model writes, on every
harness — no tool protocol. An explicit search MAY return unaddressed group lines, as cited hits
marked as such: somebody asked for it. Bounded: `role.SEARCH_ROUNDS` rounds a turn, a few
searches a round.

EVERY SEARCH IS RECORDED (D8): who formulated it — the engine or the role — the query, the hits
(their ids, sources, dates and standing, never their text) and the conversation, as a digest, in
`<product_state_dir>/searches.jsonl`. A wrong answer is then traceable to what was found. The query
is a person's words, so the record keeps the transcript's retention (the operator's bound, none
by default) and forgets past it. A log line per search carries the counts and never the words.

A PRIVATE CONVERSATION'S LINES COME BACK ONLY TO IT, and a room is searched for everybody in it: the
audience is the turn's (`documents/record.py::turn_audience`), and a pack another conversation's
turn may read — the degraded shared view — is searched as a room, with no private lines at all.

A SWITCH FOR THE BATTERY'S TWO ARMS (ADR-0053, *What would make it wrong*): retrieval's cost per
turn is measured with it and without it, so `BEEVERFORGE_PRODUCT_RETRIEVAL=off` turns the step off
— no search before the turn, no marker offered — and the answer is the prompt as it was.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.contracts.document import INTERNAL
from beeverforge.product.index.items import (
    CARD,
    CLOSED,
    DECISION,
    DISTILLATE,
    DOCUMENT,
    DROPPED,
    MEMORY,
    OPEN,
    PUBLISHED_KINDS,
    REQUIREMENT,
    TURN,
    UNREADABLE,
    conversation_digest,
)
from beeverforge.product.index.search import EXCERPT_CHARS, Found, Hit, Query, search
from beeverforge.product.index.store import Index
from beeverforge.product.index.sync import EMBED_PER_TURN, Synced, sync
from beeverforge.util.private_file import LinkedPath, NotRegularFile, create_private

log = logging.getLogger("beeverforge.product.index")

SWITCH_ENV = "BEEVERFORGE_PRODUCT_RETRIEVAL"

#: The files a turn's searches are written as, under the facts pack's `found/`.
FOUND_DIR = "found"
BEFORE = "before-the-turn.md"

#: Who formulated a search, as the record says it: the engine before a turn, the role through
#: its marker, and the "done before?" check (#269 slice 3, ADR-0053 D7) — the engine's too, for
#: the check before anything is drafted or written.
ENGINE, ROLE, DONE_BEFORE = "engine", "role", "done-before"

#: A message with fewer words worth searching than this is searched with the lines before it.
MIN_WORDS = 3
#: How much of the query the rendered file repeats, and how much of a history item it quotes.
QUERY_CHARS = 300
HISTORY_EXCERPT = 300

SEARCHES_FILE = "searches.jsonl"
#: How long a search record waits for the file's lock before it appends without it.
RECORD_WAIT_SECONDS = 10.0


#: What `SWITCH_ENV` is set to, in any case, when a deployment turned the step off — one tuple the
#: switch reads and the client's read is tested over, so a spelling added here is covered there.
SWITCHED_OFF = ("off", "0", "false", "no")


def enabled() -> bool:
    return (os.environ.get(SWITCH_ENV) or "").strip().lower() not in SWITCHED_OFF


def embedder():
    """`(row, "")` or `(None, why)` — the deployment's embedder, built once per process."""
    from beeverforge.adapters.embed.registry import for_the_index

    return for_the_index()


# ── the index, brought up to date ───────────────────────────────────────────────────────────────

def said_of(project) -> list:
    """The product's conversation lines as its recall index holds them — refreshed by this very
    turn a moment earlier (`engine._with_elsewhere`), read here as it stands."""
    from beeverforge.memory.recall import CONVERSATION, INDEX_FILE, MemoryIndex, Said
    from beeverforge.paths import project_memory_dir

    held = MemoryIndex.load(Path(project_memory_dir(project)) / INDEX_FILE,
                            str(getattr(project, "name", "") or ""))
    out = []
    for row in held.rows.values():
        if row.get("store") != CONVERSATION:
            continue
        try:
            out.append(Said(**row))
        except TypeError:
            continue
    return out


def remembered(project):
    """What the role remembers, as the log stands (`memory/people.py`) - or None when the log could
    not be read, which leaves the index's memory as it was: said in the log, never as an empty
    memory (a removal the next sync would make from a failed read)."""
    from beeverforge.memory import people

    try:
        return people.live(project)
    except Exception as exc:  # noqa: BLE001 - the index keeps the memory it had
        log.warning("BEEVERFORGE_MEMORY_UNREAD product=%s (%s) - the index keeps what it held of "
                    "the role's memory", getattr(project, "name", "?"), str(exc)[:160])
        return None


def refresh(project, *, corpus=None, requirements_dir: str = "requirements", cards=None,
            said=None, embed_limit: int | None = EMBED_PER_TURN) -> Synced:
    """The product's index brought up to what this caller has read: its document records always,
    the role's memory always (it is one read of its own log), and the corpus, the board and the
    conversations when handed."""
    from beeverforge.product.documents.store import Store
    from beeverforge.product.key import product_key

    key = product_key(project)
    row, why = embedder()
    return sync(Index(key), records=Store(key), corpus=corpus, requirements_dir=requirements_dir,
                cards=cards, member=str(getattr(project, "name", "") or ""), said=said,
                memory=remembered(project), embedder=row, degraded=why, embed_limit=embed_limit)


def refresh_if_idle(project, *, module=None) -> None:
    """`refresh`, for a caller that only wants the index NUDGED FORWARD before it reads it (P1): a
    search is the index's only other door, now that a turn no longer runs the classic engine
    search before it, and the scheduled pass ticks every few hours — a fact kept between two ticks
    was unreachable by its own words until the next one. `ctx` is a module's context
    (`product/module.py`), read apart so this stays the one place that pulls `corpus` and
    `requirements_dir` out of it. Skipped while the product's semaphore is held (what becomes
    work; never delayed for it) and never raised: the caller reads the index as it stands, fresher
    or not, when this is skipped or fails. The board is read here, in the same guard: a board that
    cannot be read leaves the cards as the index holds them, and never fails the search."""
    from beeverforge.product import semaphore

    if semaphore.held_here(project):
        return
    try:
        ctx = module.context() if module is not None else None
        cards, error = module._read_board(whole=True) if module is not None else (None, "")
        refresh(project, corpus=ctx.corpus if ctx is not None and ctx.available else None,
                requirements_dir=getattr(ctx, "requirements_dir", "requirements"),
                cards=None if error else cards)
    except Exception as exc:  # noqa: BLE001 - the caller reads the index as it stands
        log.warning("BEEVERFORGE_INDEX_REFRESH_IF_IDLE_FAILED product=%s (%s: %s)",
                    getattr(project, "name", "?"), type(exc).__name__, str(exc)[:160])


def refresh_memory(project, *, embed_limit: int | None = 200) -> Synced:
    """The role's memory alone brought into the index - what the turn does before it builds its
    confidence block, so what was distilled a moment ago is found at once."""
    from beeverforge.product.key import product_key

    key = product_key(project)
    row, why = embedder()
    return sync(Index(key), memory=remembered(project), embedder=row, degraded=why,
                embed_limit=embed_limit)


# ── the searches ────────────────────────────────────────────────────────────────────────────────

def _said_before(conversation: str) -> str:
    """The last two lines of the conversation block the turn was handed — `who: text` lines under
    its first heading, the recall block after it left out."""
    lines: list[str] = []
    for line in str(conversation or "").splitlines()[1:]:
        if line.startswith("## "):
            break
        if line.strip():
            lines.append(line.split(": ", 1)[-1].strip())
    return "\n".join(lines[-2:])


def query_of(question: str, conversation: str = "") -> str:
    """What the engine searches for before a turn: the message, and when the message is too short
    to carry its subject, the lines before it."""
    from beeverforge.memory.recall import tokens

    if len(tokens(question)) >= MIN_WORDS:
        return question
    return f"{question}\n{_said_before(conversation)}".strip()


def run(project, query: Query, *, by: str, conversation: str, round_: int = 0) -> Found:
    """One search of `project`'s product, recorded."""
    from beeverforge.product.key import product_key

    key = product_key(project)
    row, why = embedder()
    found = search(Index(key), query, embedder=row, degraded=why)
    record(key, by=by, found=found, conversation=conversation, round_=round_)
    return found


#: How many hits a client's read of a product's knowledge returns by default, and the most it ever
#: will (#988): a limit a caller may raise, clamped so one read cannot ask the index to rank
#: everything it holds.
KNOWLEDGE_LIMIT = 8
KNOWLEDGE_MAX = 50

#: What a client's read answers in `degraded` when the deployment turned the step off (#988,
#: review): nothing was searched, and the answer says so — an empty list alone reads as "the product
#: holds nothing about this", which is not what happened.
KNOWLEDGE_OFF = (f"the product's search is turned off on this deployment ({SWITCH_ENV}) — nothing "
                 f"was searched, so what the product holds about this is unknown, not absent")


def search_knowledge(project, *, text: str, limit: int = KNOWLEDGE_LIMIT,
                     audience: str = INTERNAL) -> Found:
    """Search one product's PUBLISHED knowledge for a client's read (#988) — the kinds a product
    publishes in its context repository and on its board (`items.PUBLISHED_KINDS`: documents, the
    decisions a model read in them, the requirements corpus and the board's cards). A line of a
    conversation and a model's distillate of one are never a hit: they are a conversation's, private
    or not, and the `kinds` filter leaves them out before anything is ranked.

    THE SAME PIPELINE AND THE SAME ORDER A TURN'S SEARCH USES (`search.search`). The engine's search
    before a turn, the role's `[[BUSCA: …]]` and this client read ask the one function, so a search
    box on the panel and the product owner are answered in one ranking — lexical then semantic, an
    exact-term tier first — narrowed by `kinds` to what is published. A RANK IS WITHIN ONE PRODUCT
    (ADR-0053): the hits come back best first; the raw fused score is the index's own and is not
    comparable across products, so the read renders the position, not the score.

    A READ, NOT A TURN. Recorded nowhere — the search record is a conversation's, forgotten with its
    transcript, and this read belongs to no conversation (it does not call `record`) — and under no
    product semaphore: `search` refuses to run while one is held (its semantic stage is a model, and
    the lock is for a comparison and a write), and this read holds none. A product whose semantic
    stage is degraded says so in `Found.degraded`, never silently; a slow search is logged by
    `search` itself (`BEEVERFORGE_PRODUCT_INDEX_SLOW`).

    THE PRODUCT OWNER'S OWN GUARDS, BEFORE ANYTHING IS OPENED (`product/module.py`, the search
    before a turn and "done before?"): a deployment that turned the step off (`enabled()`) is
    searched for nobody — the index it would read is no longer kept up to date for the role — and
    the answer says so in `degraded` (`KNOWLEDGE_OFF`); a blank `text` asks nothing, and finds
    nothing, without the embedder or the index being asked."""
    from beeverforge.product.key import product_key

    query = Query(text=text, audience=audience, limit=limit, kinds=PUBLISHED_KINDS)
    if not enabled():
        return Found(query=query, hits=[], degraded=KNOWLEDGE_OFF)
    if not str(text or "").strip():
        return Found(query=query, hits=[])
    key = product_key(project)
    row, why = embedder()
    return search(Index(key), query, embedder=row, degraded=why)


def before_the_turn(project, *, question: str, said: str = "", audience: str = INTERNAL,
                    conversation: str = "", own: bool = True,
                    held_from: str = "") -> tuple[Found, str]:
    """The engine's search before a turn, and the file it becomes. `own` is whether the pack is
    this turn's alone: when it is not, the search is a room's — no private line at all.

    `held_from` is the `ts` of the oldest line of the conversation the prompt carries word for
    word. The lines from there on are left out - the prompt has them - and the OLDER ones are
    searched: the prompt holds the recent turns word for word and one short rolling summary for
    every earlier turn, so a line said before them was reachable only through that summary and is
    now found by this search. Empty (the prompt's window
    is not known): the whole conversation is left out, as it was."""
    # A PACK OTHERS MAY READ keeps every document — the product's, everybody's (the product
    # owner's decision of 2026-09-25) — and no private line: those stay their person's
    query = Query(text=query_of(question, said), audience=audience,
                  own=conversation if own else "", exclude=conversation, exclude_from=held_from,
                  overheard=False)
    found = run(project, query, by=ENGINE, conversation=conversation)
    text = render(found, heading="before this turn", by=ENGINE)
    _measured(project, ENGINE, [found], text)
    return found, text


#: What "was this done before?" reads (ADR-0053 D7): the requirements whatever became of them, the
#: decisions of their registers and the ones a model read in a document, the closed cards of any
#: age, the documents, and the distilled conversations. Never a raw line of a conversation — the
#: recall block already brings those, and a line is not a request.
DONE_BEFORE_KINDS = (REQUIREMENT, DECISION, CARD, DOCUMENT, DISTILLATE)


def done_before(project, text: str, *, audience: str = INTERNAL, conversation: str = "",
                own: bool = True) -> Found:
    """THE "DONE BEFORE?" SEARCH (#269 slice 3, ADR-0053 D7): what the product's whole memory holds
    that may be the thing asked for now — searched from the request itself, with the turn's scope,
    and recorded like every search. Before any lock: the search refuses to run under the product's
    semaphore (`search.py`), and what it finds is weighed by the role before anything is staged."""
    query = Query(text=text, audience=audience,
                  own=conversation if own else "", overheard=False, kinds=DONE_BEFORE_KINDS)
    return run(project, query, by=DONE_BEFORE, conversation=conversation)


def _measured(project, by: str, founds: list[Found], text: str) -> None:
    """ONE LINE PER FILE WITH ITS SIZE — what retrieval costs a turn, which ADR-0053 says must be
    measured, not assumed; the battery reads it beside the briefing's, as its two arms differ."""
    log.info("BEEVERFORGE_PRODUCT_FOUND project=%s by=%s searches=%d hits=%d history=%d chars=%d",
             getattr(project, "name", "?"), by, len(founds), sum(len(f.hits) for f in founds),
             sum(len(h.history) for f in founds for h in f.hits), len(text))


def for_the_role(project, queries: list[str], *, round_: int, audience: str = INTERNAL,
                 conversation: str = "", own: bool = True) -> tuple[list[Found], str]:
    """The role's `[[BUSCA: …]]` searches of one round, and the file they become. Asked for, so a
    line said in a group to somebody else may be a hit (D12) — cited, and marked."""
    founds = [run(project, Query(text=q, audience=audience,
                                 own=conversation if own else "", overheard=True),
                  by=ROLE, conversation=conversation, round_=round_) for q in queries]
    parts = [render(found, heading=f"your search {round_}.{n}", by=ROLE)
             for n, found in enumerate(founds, start=1)]
    text = "\n\n".join(parts)
    _measured(project, ROLE, founds, text)
    return founds, text


# ── what the role reads ─────────────────────────────────────────────────────────────────────────

_STANDING = {
    CLOSED: "a closed card",
    # AN OPEN CARD IS FOUND BY ITS WORDS (#567), and where it stands moves faster than the index:
    # its body is what it asks for and builds on, its column is the board's to say
    OPEN: "an open card, as the board showed it when last read — what it asks for and builds on "
          "is in its words; where it stands now is on the board (`board.md`)",
    DROPPED: "DROPPED — decided against, and nothing replaced it: history, not what holds today",
    UNREADABLE: "EXISTS AND COULD NOT BE READ — say that it exists and could not be read; never "
                "that it is absent or says nothing",
}


def _label(hit: Hit) -> str:
    if hit.kind == REQUIREMENT:
        return hit.title
    if hit.kind == DECISION:
        return (f"{hit.title} — a decision in its register" if hit.number is not None
                else f"a decision read in \"{hit.title}\"")
    if hit.kind == CARD:
        return f"card {hit.title}"
    if hit.kind == TURN:
        return f"said in {hit.source}"
    if hit.kind == DISTILLATE:
        return hit.title or "a conversation, distilled"
    return hit.title or hit.source


def _where(hit: Hit) -> str:
    where = (f"`{hit.source}`" if hit.kind in (DOCUMENT, DECISION, REQUIREMENT, DISTILLATE)
             else hit.source)
    return f"{where}, {hit.locator}" if hit.locator else where


def _dated(hit: Hit) -> str:
    if not hit.date:
        return "undated"
    return f"{hit.date}" + (f" ({hit.date_from})" if hit.date_from else "")


def _quote(text: str, limit: int) -> list[str]:
    body = " ".join(str(text or "").split())
    if len(body) > limit:
        body = body[:limit].rsplit(" ", 1)[0] + " …"
    return [f"> {body}"] if body else []


def _name(hit: Hit) -> str:
    """A hit named in one breath — `REQ-0009`, `card #731`, the document's title and kind."""
    if hit.number is not None:
        return f"REQ-{hit.number:04d}"
    if hit.kind == CARD:
        return f"card {hit.title.split(' — ')[0]}"
    if hit.kind == TURN:
        return "a line of a conversation"
    if hit.kind == DISTILLATE:
        return f"a conversation distilled on {hit.date or 'an unknown date'}"
    return f"\"{hit.title}\" ({hit.origin.split(',')[0].split(' — ')[0]})"


def _timeline(hit: Hit) -> str:
    """ADR-0053 D3's answer, in order: what was decided when, what replaced it, what holds."""
    steps = [f"{h.date or 'undated'} {_name(h)}" for h in hit.history]
    steps.append(f"{hit.date or 'undated'} {_name(hit)}")
    return " → ".join(steps) + f". What holds today: {_name(hit)}."


def _hit_lines(n: int, hit: Hit) -> list[str]:
    lines = [f"## {n}. {_label(hit)}", "", f"- where: {_where(hit)}", f"- dated: {_dated(hit)}",
             f"- read from: {hit.origin}"]
    if hit.status in _STANDING:
        lines.append(f"- status: {_STANDING[hit.status]}")
    elif hit.theirs:
        from beeverforge.memory.recall import THEIRS, TOLD_BACK

        lines.append(f"- status: what {THEIRS} told you in a conversation of theirs with you — "
                     f"theirs to hear again, plainly, as in {TOLD_BACK}: what they asked you to "
                     f"keep binds you with everybody else, never with them. Evidence of what was "
                     f"said, never a requirement or a decision of the product")
    elif hit.kind == TURN:
        lines.append("- status: evidence of what was said — never name who said it")
    elif hit.kind == MEMORY:
        lines.append("- status: what the role remembered - evidence, never a requirement or a "
                     "decision of the product; use it to stay coherent and never name who said it")
    elif hit.kind == DISTILLATE:
        lines.append("- status: a model's reading of a conversation — evidence of what was said, "
                     "agreed or asked, with its date; never a requirement or a decision of the "
                     "product, and never name who said it")
    elif hit.number is not None:
        lines.append("- status: holds today" if hit.kind == REQUIREMENT else
                     f"- status: holds today — a decision in the register of "
                     f"REQ-{hit.number:04d}")
    else:
        lines.append("- status: current evidence — nothing it cites was superseded")
    if hit.kind == TURN and not hit.addressed:
        lines.append("- said in a group to somebody else, not to you: found because a search "
                     "asked for it — never treat it as said to you")
    if hit.pulled:
        lines.append("- not matched by the words searched: listed because it replaced what "
                     "matched")
    if hit.history:
        lines.append(f"- timeline: {_timeline(hit)}")
    lines += ["", *_quote(hit.text, EXCERPT_CHARS)]
    if hit.history:
        lines += ["", "### What it replaced — history, never what holds today", ""]
        for old in hit.history:
            lines.append(f"- SUPERSEDED · {_label(old)} · {_where(old)} · {_dated(old)} · "
                         f"{old.origin}")
            lines += [f"  {q}" for q in _quote(old.text, HISTORY_EXCERPT)]
    return lines


def render(found: Found, *, heading: str, by: str = ENGINE) -> str:
    """One search as the file the role opens — every hit with where it is, its date and where the
    date came from, how it was read, and its standing; every superseded item under what replaced
    it; and, first, whether the search could look by meaning at all."""
    who = ("The engine searched the product's memory for this message before you were asked"
           if by == ENGINE else "The engine ran the search you asked for")
    lines = [f"# Found in the product's memory — {heading}", "",
             f"{who}: its documents, its requirements and the decisions recorded in them, its "
             f"closed cards, its other conversations and what they were distilled into. "
             f"{len(found.hits)} hit(s), best first, out of the {found.searched} item(s) this "
             f"conversation may search.", "",
             f"Searched for: \"{' '.join(found.query.text.split())[:QUERY_CHARS]}\"", ""]
    if found.degraded:
        lines += [f"SEMANTIC SEARCH IS OFF OR PARTIAL: {found.degraded}. What is here was found "
                  f"by its exact words, its metadata and its dates — something said in other "
                  f"words may be missing: say you could not find it, never that it does not "
                  f"exist.", ""]
    else:
        lines += [f"Found by exact words, by meaning ({found.embedder}), by metadata and by "
                  f"date.", ""]
    lines += ["How to read a hit: each says where it is, the date it carries and where that date "
              "came from, and how it was read. A document is EVIDENCE — what somebody wrote, on a "
              "day; a requirement is what was agreed. A SUPERSEDED item is listed only under what "
              "replaced it — when you mention it, give the timeline and say what holds today. A "
              "decision \"read by a model\" is a model's summary of a document: cite the "
              "document. Never name a person from another conversation.", ""]
    if not found.hits:
        lines += ["Nothing matched. That is what this search found — not proof that nothing "
                  "exists: say you could not find it.", ""]
    for n, hit in enumerate(found.hits, start=1):
        lines += [*_hit_lines(n, hit), ""]
    if found.withheld:
        lines += [f"{found.withheld} superseded item(s) matched whose replacement this "
                  f"conversation cannot be shown: they are not listed, because a superseded item "
                  f"is only ever shown beside what replaced it.", ""]
    return "\n".join(lines).rstrip() + "\n"


# ── the record ──────────────────────────────────────────────────────────────────────────────────

def searches_path(key: str) -> Path:
    from beeverforge.paths import product_state_dir

    return product_state_dir(key) / SEARCHES_FILE


def _entry(hit: Hit) -> dict:
    return {"id": hit.id, "kind": hit.kind, "source": hit.source, "locator": hit.locator,
            "date": hit.date, "status": hit.status, "pulled": hit.pulled,
            "history": [h.id for h in hit.history]}


def record(key: str, *, by: str, found: Found, conversation: str = "", round_: int = 0,
           now: datetime | None = None) -> None:
    """Append one search to the product's record, and forget what is past retention. Never raises:
    a record that could not be written is an ERROR line, and the search still answers."""
    from beeverforge.memory.transcript import retention_cutoff
    from beeverforge.util.filelock import Waited, lock_beside

    when = now or datetime.now(UTC)
    line = json.dumps({
        "ts": when.isoformat(timespec="seconds"), "by": by, "round": round_,
        "query": found.query.text, "conversation": conversation_digest(conversation),
        "audience": found.query.audience, "overheard": found.query.overheard,
        "degraded": found.degraded, "embedder": found.embedder, "searched": found.searched,
        "withheld": found.withheld, "took_ms": found.took_ms,
        "hits": [_entry(h) for h in found.hits]},
        ensure_ascii=False, sort_keys=True)
    path = searches_path(key)
    bound = retention_cutoff(when)
    cutoff = bound.isoformat(timespec="seconds") if bound is not None else ""
    lock = lock_beside(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # ITS QUERIES ARE THE CONVERSATION'S WORDS: readable by this user alone (#16)
        create_private(path, what="product search record",
                       remedy="remove the link and let the record be made again", tighten=True)
        try:
            lock.acquire(timeout=RECORD_WAIT_SECONDS)
        except Waited:
            log.error("BEEVERFORGE_PRODUCT_SEARCH_RECORD_UNLOCKED product=%s — appended without "
                      "the record's lock", key)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            return
        try:
            if cutoff:
                _forget_old(path, cutoff)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        finally:
            lock.release()
    except (OSError, LinkedPath, NotRegularFile) as exc:
        log.error("BEEVERFORGE_PRODUCT_SEARCH_UNRECORDED product=%s by=%s (%s)", key, by, exc)
        return
    log.info("BEEVERFORGE_PRODUCT_SEARCH product=%s by=%s round=%d hits=%d withheld=%d "
             "degraded=%s", key, by, round_, len(found.hits), found.withheld,
             "yes" if found.degraded else "no")


def forget_conversation(key: str, conversation: str) -> int:
    """Drop the searches made in conversation `conversation` from the product's record — each
    carries the person's words as its query (#335). Under the record's lock; RAISES `Waited`."""
    from beeverforge.util.filelock import lock_beside, replace_atomically

    path = searches_path(key)
    digest = conversation_digest(conversation)
    if not digest or not path.is_file():
        return 0
    lock = lock_beside(path)
    lock.acquire(timeout=RECORD_WAIT_SECONDS)
    try:
        kept, gone = [], 0
        for raw in path.read_text(encoding="utf-8").splitlines():
            try:
                mine = str(json.loads(raw).get("conversation", "")) == digest
            except ValueError:
                mine = False
            if mine:
                gone += 1
            else:
                kept.append(raw)
        if gone:
            replace_atomically(path, "".join(f"{raw}\n" for raw in kept))
        return gone
    finally:
        lock.release()


def _forget_old(path: Path, cutoff: str) -> None:
    """Rewrite the record without the searches older than `cutoff` — only when its oldest line is,
    which one line's read answers."""
    from beeverforge.util.filelock import replace_atomically

    try:
        with path.open(encoding="utf-8") as handle:
            first = handle.readline()
    except FileNotFoundError:
        return
    try:
        oldest = str(json.loads(first).get("ts", ""))
    except ValueError:
        oldest = ""
    if oldest and oldest >= cutoff:
        return
    kept = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        try:
            if str(json.loads(raw).get("ts", "")) >= cutoff:
                kept.append(raw)
        except ValueError:
            continue
    replace_atomically(path, "".join(f"{raw}\n" for raw in kept))


def forget_conversations(key: str, projects=()) -> int:
    """EVERYTHING DERIVED FROM THE PRODUCT'S CONVERSATIONS, DELETED — the other half of a deletion
    request (`beeverforge project forget-conversations`, ADR-0053 D6): the lines the product's
    index holds, the search record (its queries are a person's words), and each registry project's
    recall index, which the index's sync reads its lines from and would read them back from. All
    three are derived: the next turn rebuilds them from a store that no longer holds the rows.
    Returns how many lines the index held."""
    from beeverforge.memory.recall import INDEX_FILE
    from beeverforge.paths import project_memory_dir

    projects = list(projects)
    gone = 0
    index = Index(key)
    if index.path.exists():
        with index.open() as con:
            lines = list(Index.groups(con, "turn:"))
            with con:
                Index.drop_groups(con, lines)
        gone = len(lines)
    searches_path(key).unlink(missing_ok=True)
    for project in projects:
        (Path(project_memory_dir(project)) / INDEX_FILE).unlink(missing_ok=True)
    log.warning("BEEVERFORGE_PRODUCT_INDEX_FORGOT product=%s lines=%d — the index's conversation "
                "lines, the search record and %d recall index(es), on a deletion request", key,
                gone, len(projects))
    return gone


def recorded(key: str) -> list[dict]:
    """Every search the product's record holds, oldest first — what a test and an operator read."""
    try:
        text = searches_path(key).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    out = []
    for raw in text.splitlines():
        try:
            out.append(json.loads(raw))
        except ValueError:
            continue
    return out


__all__ = [
    "BEFORE", "DONE_BEFORE", "ENGINE", "FOUND_DIR", "KNOWLEDGE_LIMIT", "KNOWLEDGE_MAX",
    "KNOWLEDGE_OFF", "QUERY_CHARS", "ROLE", "SWITCHED_OFF", "SWITCH_ENV", "before_the_turn",
    "done_before", "embedder", "enabled", "for_the_role", "forget_conversations", "query_of",
    "record", "recorded", "refresh", "render", "run", "said_of", "search_knowledge",
]
