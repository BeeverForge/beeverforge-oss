"""The search of the product's memory: what a session of a role, a client of the knowledge read and
the "done before?" check are answered from (#269 slice 2, ADR-0053 D8, D12).

EVERY SEARCH IS RECORDED (D8): who formulated it, the hits (their ids, sources, dates and
standing, never their text) and the conversation, as a digest, in
`<product_state_dir>/searches.jsonl`. A wrong answer is then traceable to what was found. THE WORDS
SEARCHED FOR ARE A PERSON'S, AND ARE NOT KEPT while what a person says rests sealed (ADR-0070);
with sealing off the query is in the record, as it was. The record keeps the transcript's retention
(the operator's bound, none by default) and forgets past it. A log line per search carries the
counts and never the words.

A PRIVATE CONVERSATION'S LINES COME BACK ONLY TO IT, and a room is searched for everybody in it: the
audience is the turn's (`documents/record.py::turn_audience`), and a pack another conversation's
turn may read — the degraded shared view — is searched as a room, with no private lines at all.

A SWITCH (`SWITCH_ENV`): `BEEVERFORGE_PRODUCT_RETRIEVAL=off` turns the retrieval step off.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.contracts.document import INTERNAL
from beeverforge.memory import sealed
from beeverforge.product.index.items import (
    CARD,
    DECISION,
    DISTILLATE,
    DOCUMENT,
    PUBLISHED_KINDS,
    REQUIREMENT,
    conversation_digest,
)
from beeverforge.product.index.search import Found, Hit, Query, search
from beeverforge.product.index.store import Index
from beeverforge.product.index.sync import EMBED_PER_TURN, Synced, sync
from beeverforge.util.private_file import LinkedPath, NotRegularFile, create_private

log = logging.getLogger("beeverforge.product.index")

SWITCH_ENV = "BEEVERFORGE_PRODUCT_RETRIEVAL"

#: Who formulated a search, as the record says it: the engine, and the "done before?" check
#: (#269 slice 3, ADR-0053 D7) — the engine's too, for the check before anything is drafted or
#: written.
ENGINE, DONE_BEFORE = "engine", "done-before"

#: A message with fewer words worth searching than this is searched with the lines before it.
MIN_WORDS = 3
#: How much of a query is kept where it is said back.
QUERY_CHARS = 300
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
    """The product's conversation lines. With sealing on they are read from the record now, in
    memory (ADR-0070), and a record that could not be read RAISES: it is not one with no lines.
    With sealing off, as the recall index on disk holds them."""
    from beeverforge.memory import recall, transcript
    from beeverforge.memory.recall import CONVERSATION, INDEX_FILE, MemoryIndex, Said
    from beeverforge.paths import project_memory_dir

    name = str(getattr(project, "name", "") or "")
    if sealed.sealing_on():
        held = recall.refresh(name, Path(project_memory_dir(project)),
                              partition=transcript.partition(project))
        if held.stale:
            raise OSError(f"the conversations of {name} could not be read: {held.stale}")
    else:
        held = MemoryIndex.load(Path(project_memory_dir(project)) / INDEX_FILE, name)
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
                     audience: str = INTERNAL, kinds: tuple[str, ...] = PUBLISHED_KINDS
                     ) -> Found:
    """Search one product's PUBLISHED knowledge for a client's read (#988) — the kinds a product
    publishes in its context repository and on its board (`items.PUBLISHED_KINDS`: documents, the
    decisions a model read in them, the requirements corpus and the board's cards). A line of a
    conversation and a model's distillate of one are never a hit: they are a conversation's, private
    or not, and the `kinds` filter leaves them out before anything is ranked.

    THE SAME PIPELINE AND THE SAME ORDER A TURN'S SEARCH USES (`search.search`). The engine's search
    the roles' sessions and this client read ask the one function, so a search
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

    # A CALLER NARROWS what is published, and can never widen it: none of its kinds published is
    # nothing to search, never "every kind", which is what an empty filter means to `search`
    narrowed = tuple(k for k in kinds if k in PUBLISHED_KINDS)
    query = Query(text=text, audience=audience, limit=limit, kinds=narrowed)
    if not narrowed:
        return Found(query=query, hits=[])
    if not enabled():
        return Found(query=query, hits=[], degraded=KNOWLEDGE_OFF)
    if not str(text or "").strip():
        return Found(query=query, hits=[])
    key = product_key(project)
    row, why = embedder()
    return search(Index(key), query, embedder=row, degraded=why)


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


# ── what the role reads ─────────────────────────────────────────────────────────────────────────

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
    wordless = sealed.sealing_on()
    line = json.dumps({
        "ts": when.isoformat(timespec="seconds"), "by": by, "round": round_,
        **({} if wordless else {"query": found.query.text}),
        "conversation": conversation_digest(conversation),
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
        # WHAT IT SAYS OF WHO ASKED AND WHAT WAS FOUND is readable by this user alone (#16)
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
            if wordless:
                _drop_words(key, path)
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


def words_kept(key: str) -> tuple[int, int]:
    """`(searches in the record that hold what was searched for, those that do not)`."""
    try:
        lines = searches_path(key).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return 0, 0
    held = sum(1 for raw in lines if _has_words(raw))
    return held, sum(1 for raw in lines if raw.strip()) - held


def drop_words(key: str) -> None:
    """The whole record looked at and written without the words. RAISES `filelock.Waited`."""
    from beeverforge.util.filelock import lock_beside

    path = searches_path(key)
    lock = lock_beside(path)
    lock.acquire(timeout=RECORD_WAIT_SECONDS)
    try:
        _drop_words(key, path, whole=True)
    finally:
        lock.release()


def _drop_words(key: str, path: Path, *, whole: bool = False) -> None:
    """Rewrite the record without the words searched for, when it holds any: written before they
    stopped being kept, or by a process with sealing off. Its first and last lines say so, which
    two reads answer. Under the record's lock."""
    from beeverforge.util.filelock import replace_atomically

    if not whole and not any(_has_words(raw) for raw in _ends_of(path)):
        return
    kept, rewritten = [], 0
    for raw in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(raw)
        except ValueError:
            continue  # a line that says nothing to a reader may still hold the words
        if isinstance(entry, dict) and "query" in entry:
            del entry["query"]
            rewritten += 1
            raw = json.dumps(entry, ensure_ascii=False, sort_keys=True)
        kept.append(raw)
    replace_atomically(path, "".join(f"{raw}\n" for raw in kept))
    log.warning("BEEVERFORGE_PRODUCT_SEARCH_WORDS_REMOVED product=%s searches=%d - the record "
                "keeps what was found, not the words searched for", key, rewritten)


def _ends_of(path: Path) -> tuple[str, ...]:
    """The first and the last line of `path`, () when there is none."""
    try:
        with path.open("rb") as handle:
            first = handle.readline()
            size = handle.seek(0, os.SEEK_END)
            back = 8192
            while True:
                handle.seek(max(0, size - back))
                lines = handle.read().splitlines()
                if len(lines) > 1 or back >= size:
                    break
                back *= 4
    except FileNotFoundError:
        return ()
    return tuple(raw.decode("utf-8", "replace") for raw in (first, *lines[-1:]))


def _has_words(raw: str) -> bool:
    try:
        entry = json.loads(raw)
    except ValueError:
        return bool(raw.strip())
    return isinstance(entry, dict) and "query" in entry


def forget_conversation(key: str, conversation: str) -> int:
    """Drop the searches made in conversation `conversation` from the product's record (#335).
    Under the record's lock; RAISES `Waited`."""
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
    "DONE_BEFORE", "ENGINE", "KNOWLEDGE_LIMIT", "KNOWLEDGE_MAX", "KNOWLEDGE_OFF", "QUERY_CHARS",
    "SWITCHED_OFF", "SWITCH_ENV", "done_before", "embedder", "enabled", "forget_conversations",
    "query_of", "record", "recorded", "refresh", "run", "said_of", "search_knowledge",
]
