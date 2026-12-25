"""The index brought up to its sources — only what changed, one group at a time (#269 slice 2).

FOUR SOURCES, EACH READ WHERE IT ALREADY IS, NONE READ TWICE:

  - the DOCUMENTS as slice 1 recorded them (`product/documents/store.py`): the store's index says
    which version each path holds, and a group whose version — the record's digest, and whether a
    model's reading of it is still pending — has not moved is not touched. A path gone from the
    repository leaves the index. A requirement file is left to the corpus, which reads it with its
    status: indexed twice, a superseded requirement would come back once as a plain document;
  - the REQUIREMENTS as the corpus parsed them — the curated truth, with status and successor;
  - the CARDS of the board the turn already read, open and closed, each with its body (#567). A
    card this read does not include is kept as it was last read: the board a turn reads is a
    window, and the index is what remembers past it. A card that opened or closed since is
    replaced, its state with it;
  - the CONVERSATIONS as the caller read them (`memory/recall.py`), ONLY WITH SEALING OFF: then a
    line is an item (ADR-0053 D5), and one older than the transcript's retention leaves the index
    as it leaves the store (D6). With sealing on no line is an item and none has a vector
    (ADR-0070): what a person says rests in the record alone, and the lines an index already
    holds are removed by its next sync, whatever that sync reads;
  - WHAT THE ROLE REMEMBERED (lot 6, ADR-0060): the append-only `memory` events of the metrics
    store (`memory/people.py`), folded into one item per live entry. They are a source of truth of
    their own, so the index holds nothing of them that a rebuild cannot make again - the marks
    (origin, person, conversation) are written into the events themselves.

EVERY SOURCE IS THE PRODUCT'S OWN. The documents come from the store keyed by the product, which
reads back only records of that product; the corpus and the board from the product's own checkout
and tracker; the conversations from the product's partition. And the index refuses an item of
another product whatever it is handed (`store.py`).

ONE SYNC AT A TIME PER PRODUCT, under the index's own lock — never the product's semaphore, which
is for what becomes work. A sync that cannot have it in a moment is skipped, and the search reads
the index as it stands: slightly behind is a better answer than a turn that waits.

THE VECTORS ARE MADE LAST, AND BOUNDED. A new item is searchable by its words at once and by its
meaning once it has a vector; a turn embeds at most `EMBED_PER_TURN` items, and the scheduled pass
after the documents' ingestion (`runtime/temporal/activities.py`) embeds the rest. Vectors made by
another model are forgotten and made again: a cosine across two models means nothing.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import PurePosixPath

from beeverforge.memory import sealed
from beeverforge.product.index.items import (
    digest_of,
    from_card,
    from_memory,
    from_record,
    from_requirement,
    from_turn,
    from_turn_pieces,
    piecing,
)
from beeverforge.product.index.meaning_record import note_sync
from beeverforge.product.index.store import Index

log = logging.getLogger("beeverforge.product.index")

#: How long a sync waits for another one of the same product before it lets the search read the
#: index as it stands.
SYNC_WAIT_SECONDS = 3.0
#: How many items a turn's sync embeds; the scheduled pass is unbounded (None).
EMBED_PER_TURN = 2000
EMBED_BATCH = 128
#: How long a turn's sync spends cutting again a source that was cut by an older way (a long line,
#: a requirement held whole under one vector, until pieces): the rest waits for the next turn, or
#: for the scheduled pass, which is unbounded. Measured on an index of 5,400 items and 5 million
#: characters of conversation, re-cutting all of it is 1.8 s, which is a person waiting; until a
#: source is re-cut its old rows - whole, with the vector they had - serve every search.
RECUT_SECONDS = 0.5

_REQUIREMENT_FILE = re.compile(r"^\d{4}-[a-z0-9][a-z0-9-]*\.md$")


@dataclass
class Synced:
    """What one sync did — the log line's words."""

    changed: int = 0
    removed: int = 0
    forgotten: int = 0
    #: lines of conversations an index held from before they were sealed, removed by this sync
    lines_removed: int = 0
    embedded: int = 0
    unembedded: int = 0
    #: items written to REPLACE a source that was already in the index - a source cut again, by
    #: a newer cutter or because its text grew: its vectors are made in this sync, not the next
    recut: int = 0
    busy: bool = False
    #: why the documents could not be read this time — the index keeps what it had
    documents_unread: str = ""
    #: why no vector was made — "" when an embedder was there and worked
    degraded: str = ""
    #: sources left to be cut again by a later sync, and the moment this one stops cutting again
    deferred: int = 0
    until: float | None = field(default=None, repr=False)

    def late(self) -> bool:
        """Whether this sync has spent what it may on sources cut by an older way - the old rows
        stand for the others, and the next sync takes them."""
        return self.until is not None and time.monotonic() > self.until

    def sentence(self) -> str:
        if self.busy:
            return "another sync of this product was running — the index was read as it stood"
        said = [f"{self.changed} group(s) changed", f"{self.removed} removed"]
        if self.forgotten:
            said.append(f"{self.forgotten} line(s) past retention forgotten")
        if self.lines_removed:
            said.append(f"{self.lines_removed} line(s) of conversations removed: they rest in "
                        f"the record alone")
        if self.deferred:
            said.append(f"{self.deferred} source(s) left to be cut into pieces by the next sync")
        said.append(f"{self.embedded} embedded, {self.unembedded} without a vector yet")
        if self.documents_unread:
            said.append(f"documents not read ({self.documents_unread})")
        if self.degraded:
            said.append(f"semantic stage off ({self.degraded})")
        return ", ".join(said)


def is_requirement_file(path: str, requirements_dir: str) -> bool:
    """Whether `path` is a requirement the corpus reads — `NNNN-slug.md` directly under the
    requirements folder, exactly the files `corpus.load_corpus` parses."""
    where = PurePosixPath(path)
    folder = PurePosixPath(requirements_dir or "requirements")
    return where.parent == folder and bool(_REQUIREMENT_FILE.match(where.name))


def sync(index: Index, *, records=None, corpus=None, requirements_dir: str = "requirements",
         cards=None, member: str = "", said=None, memory=None, embedder=None, degraded: str = "",
         embed_limit: int | None = EMBED_PER_TURN, now: datetime | None = None,
         wait: float = SYNC_WAIT_SECONDS) -> Synced:
    """Bring `index` up to the sources handed in — a source left as None is not read this time.
    `records` is the product's document store, `corpus` its requirements, `cards` the board as a
    turn read it (None: not read), `said` the conversations' lines (`recall.Said`). Raises only
    what the index file itself raises; a source that cannot be read is said in the result."""
    from beeverforge.util.filelock import Waited, lock_beside

    done = Synced(degraded=degraded,
                  until=None if embed_limit is None else time.monotonic() + RECUT_SECONDS)
    lock = lock_beside(index.path)
    index.path.parent.mkdir(parents=True, exist_ok=True)
    try:
        lock.acquire(timeout=wait)
    except Waited:
        done.busy = True
        log.info("[%s] %s", index.key, done.sentence())
        return done
    try:
        with index.open() as con:
            if records is not None:
                _documents(index, con, records, requirements_dir, done)
            if corpus is not None:
                _requirements(index, con, corpus, requirements_dir, done)
            if cards is not None:
                _cards(index, con, cards, member, done)
            if sealed.sealing_on():
                _no_lines(index, con, done)
            elif said is not None:
                _said(index, con, said, done)
            if memory is not None:
                _memory(index, con, memory, done)
            _forget(con, now or datetime.now(UTC), done)
            if embedder is not None:
                # WHAT WAS CUT AGAIN IS EMBEDDED IN THE SAME SYNC, over the turn's own allowance
                _embed(con, embedder, None if embed_limit is None else embed_limit + done.recut,
                       done)
            total, with_vector = Index.counts(con)
            done.unembedded = total - with_vector
    finally:
        lock.release()
    log.info("BEEVERFORGE_PRODUCT_INDEX_SYNC product=%s %s", index.key, done.sentence())
    # HOW MUCH OF THE INDEX CAN BE FOUND BY MEANING, where the health answer reads it
    # (`meaning_record.py`) — after the index's lock is let go, and never raising
    note_sync(index, embedder=embedder, items=total, with_vector=with_vector)
    return done


def remove_lines(index: Index, *, wait: float = SYNC_WAIT_SECONDS) -> tuple[int, bool]:
    """`_no_lines` outside a sync, under the sync's own lock: `(lines removed, whether their
    bytes are still to be scrubbed)`. RAISES `filelock.Waited` past `wait`."""
    from beeverforge.util.filelock import lock_beside

    done = Synced()
    lock = lock_beside(index.path)
    lock.acquire(timeout=wait)
    try:
        with index.open() as con:
            _no_lines(index, con, done)
            due = bool(Index.meta(con, "scrub_due"))
    finally:
        lock.release()
    return done.lines_removed, due


def _documents(index: Index, con, records, requirements_dir: str, done: Synced) -> None:
    try:
        lines = records.index().get("paths") or {}
    except (OSError, ValueError) as exc:
        # the index keeps what it had: an unreadable store is not a repository with no documents
        done.documents_unread = str(exc)[:160]
        log.warning("[%s] the document records could not be read (%s) — the index keeps the "
                    "documents it had", index.key, exc)
        return
    wanted: dict[str, tuple[str, str, str]] = {}
    for path, line in lines.items():
        if is_requirement_file(path, requirements_dir):
            continue
        digest = str((line or {}).get("digest") or "")
        if digest:
            wanted[f"doc:{path}"] = (path, digest,
                                     f"{digest}:{(line or {}).get('reading') or ''}")
    known = Index.groups(con, "doc:")
    with con:
        gone = [grp for grp in known if grp not in wanted]
        Index.drop_groups(con, gone)
        done.removed += len(gone)
        for grp, (path, digest, version) in wanted.items():
            if known.get(grp) == version:
                continue
            record = records.get(path, digest)
            if record is None:
                continue  # the store's index outlived the record: the next ingestion reads it
            index.replace_group(con, grp, version, from_record(record))
            done.changed += 1


def _requirements(index: Index, con, corpus, requirements_dir: str, done: Synced) -> None:
    wanted = {}
    for requirement in corpus.requirements:
        grp = f"req:{int(requirement.number):04d}"
        parts = (requirement.body, requirement.status, requirement.superseded_by,
                 requirement.date, requirement.path, requirements_dir)
        # A LONG ONE'S VERSION SAYS IT WAS CUT BY THIS CUTTER: one cut by an older way is cut again
        mark = piecing(str(requirement.body or ""))
        wanted[grp] = (requirement, digest_of(*parts, mark) if mark else digest_of(*parts),
                       digest_of(*parts) if mark else "")
    known = Index.groups(con, "req:")
    with con:
        gone = [grp for grp in known if grp not in wanted]
        Index.drop_groups(con, gone)
        done.removed += len(gone)
        for grp, (requirement, version, uncut) in wanted.items():
            if known.get(grp) == version:
                continue
            if uncut and known.get(grp) == uncut and done.late():
                done.deferred += 1  # only the cutting changed: its old rows serve until the next
                continue
            written = index.replace_group(con, grp, version,
                                          from_requirement(requirement, product=index.key,
                                                           requirements_dir=requirements_dir))
            done.changed += 1
            done.recut += written if grp in known else 0


def _cards(index: Index, con, cards, member: str, done: Synced) -> None:
    known = Index.groups(con, f"card:{member}:")
    with con:
        for card in cards:
            made = from_card(card, product=index.key, member=member)
            if not made:
                continue
            # THE STATE IS PART OF THE VERSION, through `origin`: a card that opened or closed
            # since it was read is a new version of its group, never the old one kept
            # (every piece of a long card, in order: a card cut by an older way is cut again)
            version = digest_of("\x1e".join(i.text for i in made), made[0].origin, made[0].date)
            if known.get(made[0].grp) == version:
                continue
            written = index.replace_group(con, made[0].grp, version, made)
            done.changed += 1
            done.recut += written if made[0].grp in known else 0


def _said(index: Index, con, said, done: Synced) -> None:
    from beeverforge.memory.recall import CONVERSATION
    from beeverforge.memory.transcript import STOPPED
    from beeverforge.product.shared import is_action_key

    known = Index.groups(con, "turn:")
    with con:
        for line in said:
            if getattr(line, "store", CONVERSATION) != CONVERSATION or not str(line.text).strip():
                continue
            if getattr(line, "kind", "") == STOPPED:
                # WHAT A STOPPED TURN LEFT IS NOT SOMETHING THE ROLE SAID (#1016): the words it
                # was cut at are not searched and handed back as an answer
                continue
            if is_action_key(str(line.where or "")):
                # A NEEDS-ACTION CONVERSATION IS NOT THE PRODUCT'S TO SEARCH (#1094): only the
                # person asked and the admins read it, and what it settles is recorded elsewhere
                continue
            item = from_turn(line, product=index.key)
            # THE LINE IS CUT ONLY WHEN IT CHANGED: its version is read off the whole text, and a
            # long one says in it that it was cut by this cutter - a line cut by an older way
            # (held whole, one vector) is cut again, a short one keeps its row and its vector
            version = (digest_of(item.text, item.addressed, piecing(item.text))
                       if piecing(item.text) else digest_of(item.text, item.addressed))
            if known.get(item.grp) == version:
                continue
            if piecing(item.text) and known.get(item.grp) == digest_of(item.text, item.addressed) \
                    and done.late():
                done.deferred += 1  # only the cutting changed: its old row serves until the next
                continue
            written = index.replace_group(con, item.grp, version,
                                          from_turn_pieces(line, product=index.key))
            done.changed += 1
            done.recut += written if item.grp in known else 0


def _no_lines(index: Index, con, done: Synced) -> None:
    """The lines of conversations an index holds, removed, with their vectors, and their bytes
    with them (ADR-0070). That the bytes are still to be scrubbed is kept in the index itself, so
    a sync that died or found a reader in the way is finished by a later one."""
    held = Index.groups(con, "turn:")
    if held:
        with con:
            Index.drop_groups(con, held)
            Index.set_meta(con, "scrub_due", "1")
        done.lines_removed = len(held)
        log.warning("BEEVERFORGE_PRODUCT_INDEX_LINES_REMOVED product=%s lines=%d - a line of a "
                    "conversation is no item of the index while what a person says rests sealed",
                    index.key, len(held))
    if not Index.meta(con, "scrub_due"):
        return
    try:
        scrubbed = index._scrub(con)
    except sqlite3.OperationalError as exc:
        log.warning("BEEVERFORGE_INDEX_SCRUB_PENDING path=%s (%s) - the next sync tries again",
                    index.path, exc)
        return
    if scrubbed:
        with con:
            Index.set_meta(con, "scrub_due", "")


def _memory(index: Index, con, memory, done: Synced) -> None:
    """The role's memory folded into items: one group per live entry, and a group whose entry was
    corrected, withdrawn or erased leaves the index with it - which is how a deleted conversation
    and a person's correction reach the vectors."""
    wanted = {}
    for entry in memory:
        item = from_memory(entry, product=index.key)
        wanted[item.grp] = (item, digest_of(item.text, item.origin_kind, item.person,
                                            item.conversation))
    known = Index.groups(con, "mem:")
    with con:
        gone = [grp for grp in known if grp not in wanted]
        Index.drop_groups(con, gone)
        done.removed += len(gone)
        for grp, (item, version) in wanted.items():
            if known.get(grp) == version:
                continue
            index.replace_group(con, grp, version, [item])
            done.changed += 1


def _forget(con, now: datetime, done: Synced) -> None:
    """The lines the transcript has forgotten, forgotten here too (ADR-0053 D6) - which, with no
    bound set by the operator, is none: a conversation is kept until a person deletes it."""
    from beeverforge.memory.transcript import retention_cutoff

    bound = retention_cutoff(now)
    if bound is None:
        return
    cutoff = bound.isoformat()
    old = [str(r[0]) for r in con.execute(
        "SELECT DISTINCT grp FROM items WHERE kind = 'turn' "
        "AND json_extract(extra, '$.ts') < ?",
        (cutoff,))]
    if old:
        with con:
            Index.drop_groups(con, old)
        done.forgotten += len(old)


def _embed(con, embedder, limit: int | None, done: Synced) -> None:
    """The vectors the index is missing, `limit` at most — made by `embedder`, and the vectors of
    any other model forgotten first. A model that fails costs the vectors, never the sync."""
    from beeverforge.product.semaphore import refuse_a_model_here

    refuse_a_model_here("product_index_embed")
    if Index.meta(con, "embedder") != embedder.id:
        with con:
            Index.forget_vectors(con)
            Index.set_meta(con, "embedder", embedder.id)
            Index.set_meta(con, "dims", str(embedder.dims))
    left = limit
    while left is None or left > 0:
        batch = Index.without_vectors(con, EMBED_BATCH if left is None else min(EMBED_BATCH,
                                                                                    left))
        if not batch:
            return
        try:
            vectors = embedder.embed([f"{row['title']}\n{row['text']}" for row in batch])
        except Exception:  # noqa: BLE001 — the words are still searchable
            done.degraded = f"the {embedder.id} row failed (the reason is in the platform's log)"
            log.warning("[embed] %s", done.degraded, exc_info=True)
            return
        if len(vectors) != len(batch) or any(len(v) != embedder.dims for v in vectors):
            done.degraded = (f"the {embedder.id} row answered {len(vectors)} vector(s) for "
                             f"{len(batch)} text(s), or of the wrong size — none were kept")
            log.warning("[embed] %s", done.degraded)
            return
        with con:
            Index.set_vectors(con, [(int(row["rowid"]), vector)
                                    for row, vector in zip(batch, vectors, strict=True)])
        done.embedded += len(batch)
        if left is not None:
            left -= len(batch)
