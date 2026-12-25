"""What was said before, looked up and read by the product role itself (ADR-0060).

THE ROLE IS THE PROJECT'S MEMORY, NOT A WINDOW OF IT. A session that opens on a conversation is
handed the newest lines that fit its prompt; a real conversation holds millions of characters, and
the other people's requests are in other conversations altogether. Before this, no tool could look
up a line of a conversation (`retrieval.search_knowledge` publishes documents, requirements and
cards, never a line), so "I do not remember" and "you did not tell me" were said over a record the
role could not open. `look` finds what was said about something; `passage` reads a stretch of one
conversation whole, so that the role reads what was said and not an excerpt.

WHO MAY READ WHAT IS NOT ASKED OF THE MODEL: `recall.may_read` is the rule — the one the recall
block of every turn already applies (ADR-0060, #1094) — and it is applied INSIDE the search, before
the best lines are cut to a limit, and again before a conversation is opened. A handle that is made
up, one of somebody else's private conversation, one of a needs-action conversation that is not
this one, and one that holds no line, all end in the same `Unreadable`: whether another private
conversation exists is not something the answer can say.

WORDS FROM THE RECORD, WHICH IS COMPLETE. The words come from `recall.refresh`, which is paged
from the whole table and holds every line whole up to what the store itself keeps
(`transcript.TEXT_CEILING`, said on a cut line). With sealing on, that reading is made now and in
memory and a line has no meaning to be found by (ADR-0070): `note` says so. With sealing off the
meaning comes from the product's hybrid index (`product/index`) when the deployment has an
embedder, over the lines that already have a vector: what it does not cover yet is said in `note`.

NOBODY IS NAMED ACROSS CONVERSATIONS (ADR-0051 D9). A line says whether the person or the role said
it, and a person's name only where the line was said in the conversation the role is in — which
everybody who reads it is in already.
"""

from __future__ import annotations

import functools
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from beeverforge.memory import recall, sealed, transcript
from beeverforge.memory.recall import CONVERSATION, Said, may_read
from beeverforge.product.conversation import is_private, owner_of, person_of

log = logging.getLogger("beeverforge.memory.said_before")

#: How many hits a look returns by default, and at most.
DEFAULT_LIMIT = 8
MAX_LIMIT = 25
#: How many lines a listing without words gives (`Opened.listing`); it says how many there are.
LISTING_LIMIT = 80
#: How many candidates each stage hands to the fusion (the product index's own number).
CANDIDATES = 100
RRF_K = 60
#: How many lines without a vector one look makes vectors for: a batch, so a look stays fast on a
#: record that has never been embedded; the turns of the engine make the rest.
EMBED_PER_LOOK = 128
#: How much of a line a hit shows — enough to judge it, never the whole line.
EXCERPT_CHARS = 500
#: …and how much of the piece of a long line that matched BY MEANING: the piece whole, because the
#: question's own words are not in it to say where in it the answer is.
PIECE_CHARS = 1_300
#: What a page of a conversation holds at most, in lines and in characters; a line is never cut to
#: fit, so the first line of a page is given whole even when it alone is over the budget.
PAGE_LINES = 20
MAX_PAGE_LINES = 60
PAGE_CHARS = 12_000

#: What the record holds and nobody was told: what a stopped turn left, and a step of the work kept
#: for the session (`transcript.STEP`). Handed back as "you said", it would be an invented promise.
_NOT_SAID = (transcript.STOPPED, transcript.STEP)

#: Said on every look while a line of a conversation is in no index (ADR-0070).
WORDS_ALONE = ("found by words only: what was said is not searched by meaning, so try the words "
               "the person would use")

#: The one sentence for every handle that cannot be read — made up, somebody else's, or empty.
NOT_READABLE = "There is no conversation with that handle that you may read."


def _behind(index) -> str:
    """What is said of an index that is not the record as it stands: "" when it is. With nothing in
    hand the answer is no answer, and must not read as a record where nothing was said."""
    if not index.stale:
        return ""
    return ("the record may be behind: " if index.rows else
            "the record could not be read, so this is not that nothing was said: ") + index.stale


class Unreadable(Exception):
    """The handle names nothing this conversation may read — whatever the reason."""


class BadBound(ValueError):
    """A date or a speaker the role gave that is not one; the message says what is."""


@dataclass(frozen=True)
class Line:
    """One hit: what was said, when, in which conversation, and how it was found."""

    said: Said
    excerpt: str
    #: `words`, `meaning` or `words and meaning`
    found_by: str


@dataclass
class Looked:
    lines: list[Line] = field(default_factory=list)
    #: what the answer does not cover, in the words the role reads — "" when it covers all
    note: str = ""
    #: how many lines this conversation may read at all, and how long the look took
    readable: int = 0
    took_ms: int = 0
    by_meaning: bool = False


@dataclass(frozen=True)
class Turn:
    when: str
    role: str
    actor: str
    text: str
    addressed: bool
    kind: str


@dataclass
class Page:
    turns: list[Turn]
    #: 1-based positions of the first and last line given, and how many lines the conversation has
    first: int
    last: int
    total: int
    #: the stamp to pass as `before` for the lines before this page / `after` for those after it
    earlier: str = ""
    later: str = ""
    #: lines left out of the page to keep it within its budget
    trimmed: int = 0


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}"
                   r"(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?$")
BY_PERSON, BY_ROLE = "person", "you"


def _bound(value: str, name: str) -> str:
    value = str(value or "").strip()
    if value and not _DATE.match(value):
        raise BadBound(f"`{name}` is a date or a moment as 2026-11-30 or 2026-11-30T14:00, not "
                       f"“{value[:40]}”. Nothing was searched.")
    return value


def _stamp(value: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def _moment(ts: str) -> float:
    when = _stamp(str(ts or ""))
    return when.timestamp() if when is not None else 0.0


def _within(ts: str, since: str, until: str) -> bool:
    """Whether the moment `ts` falls in [since, until]. A bound given as a day covers the whole of
    that day, the end's included: `until="2026-11-30"` keeps what was said at 23:59."""
    at = _moment(ts)
    if since and at < (_stamp(since) or datetime.min.replace(tzinfo=UTC)).timestamp():
        return False
    if until:
        end = _stamp(until)
        if end is not None:
            limit = end.timestamp() + (86400 if len(until) == 10 else 0)
            if at >= limit:
                return False
    return True


def _excerpt(text: str, query: str, *, most: int = EXCERPT_CHARS) -> str:
    """The part of a line a hit shows: around the first word of the question it carries."""
    text = " ".join(str(text or "").split())
    if len(text) <= most:
        return text
    low = text.lower()
    at = min((i for i in (low.find(w) for w in re.findall(r"\w{3,}", str(query).lower()))
              if i >= 0), default=0)
    start = max(0, min(at - most // 4, len(text) - most))
    end = start + most
    return ("… " if start else "") + text[start:end] + (" …" if end < len(text) else "")


def _keeper(readable, by: str, since: str, until: str, *, overheard: bool,
            without: frozenset[str]):
    """The predicate a line of the index must pass to be a hit: readable by this conversation
    (`readable(where)`), one that somebody said (a stopped turn's leavings are nobody's), by who was
    asked for, in the time asked for, said to the role unless `overheard`, and not one of `without`
    (ids the caller has already). Asked before the best lines are cut to the limit."""
    def keep(row: dict) -> bool:
        if row.get("store") != CONVERSATION or not readable(str(row.get("where", ""))):
            return False
        if row.get("kind") in _NOT_SAID or row.get("id") in without:
            return False
        if not overheard and row.get("addressed") is False:
            return False
        if by == BY_PERSON and row.get("role") == "agent":
            return False
        if by == BY_ROLE and row.get("role") != "agent":
            return False
        return _within(str(row.get("ts", "")), since, until)
    return keep


def look(project, own: str, text: str, *, since: str = "", until: str = "", by: str = "",
         limit: int = DEFAULT_LIMIT, index_dir=None, partition=None) -> Looked:
    """What was said about `text` in everything the conversation `own` may read: this one from its
    first line, the person's own other conversations, the room and the shared ones.

    RAISES `BadBound` for a date or a speaker that is not one, and what the stores raise is not
    raised: an index that could not be brought up to date answers as it stands and SAYS SO."""
    started = time.monotonic()
    asked = _asked(since, until, by)            # before the record is opened: nothing was searched
    out = Opened(project, own, index_dir=index_dir, partition=partition).look(
        text, since=asked[0], until=asked[1], by=asked[2], limit=limit)
    out.took_ms = round((time.monotonic() - started) * 1000)
    return out


def listing(project, own: str, *, since: str = "", until: str = "", by: str = "",
            limit: int = 80, index_dir=None, partition=None) -> Looked:
    """`Opened.listing`, with the record opened for it."""
    return Opened(project, own, index_dir=index_dir, partition=partition).listing(
        since=since, until=until, by=by, limit=limit)


def done_on(project, own: str, *, since: str = "", until: str = "", index_dir=None,
            partition=None) -> list[tuple[str, str, str]]:
    """`Opened.done`, with the record opened for it."""
    return Opened(project, own, index_dir=index_dir, partition=partition).done(
        since=since, until=until)


def _asked(since: str, until: str, by: str) -> tuple[str, str, str]:
    """The bounds of a look, read; RAISES `BadBound` for one that is not one."""
    since, until = _bound(since, "since"), _bound(until, "until")
    by = str(by or "").strip().lower()
    if by and by not in (BY_PERSON, BY_ROLE):
        raise BadBound(f"`by` is `{BY_PERSON}` (what people said) or `{BY_ROLE}` (what you said), "
                       f"not “{by[:20]}”. Nothing was searched.")
    return since, until, by


class Opened:
    """THE RECORD OPENED ONCE, FOR ONE CONVERSATION, AND ASKED SEVERAL TIMES. Bringing both indexes
    up to the stores is most of what a look costs, and what a message is handed (`roles/
    said_on_this.py`) takes three or four looks: opened for each, they were 0.9 s where the first
    alone was 0.27.

    `entries` also brings what the role remembered (`memory/people.py`) into the product's index, so
    that `remembered` finds what was distilled a moment ago. `whole` is False when a part of it
    could not be read or brought up to date: what was found stands, and is not all there may be."""

    def __init__(self, project, own: str, *, index_dir=None, partition=None,
                 entries: bool = False) -> None:
        if index_dir is None:
            from beeverforge.paths import project_memory_dir

            index_dir = project_memory_dir(project)
        if partition is None:
            partition = transcript.partition(project)
        self.project, self.own = project, own
        self.index = recall.refresh(str(getattr(project, "name", "") or ""), index_dir,
                                    partition=partition)
        self.whole = not self.index.stale
        #: THE RULE ASKED ONCE FOR EACH CONVERSATION, not for each of its lines at each question
        self._readable = functools.cache(lambda where: may_read(where, own))
        self._behind = ""
        self._entries: dict[str, object] = {}
        #: the product's index with its embedder, or None and why the words answer alone
        self._store, self._embedder, self._why = self._brought_up(entries)

    def _brought_up(self, entries: bool):
        """`(index, embedder, why)`: the product's index brought up to the record. Never raises: the
        words still answer."""
        from beeverforge.product.index import retrieval
        from beeverforge.product.index.store import Index
        from beeverforge.product.index.sync import sync
        from beeverforge.product.key import product_key

        if not retrieval.enabled():
            return None, None, retrieval.KNOWLEDGE_OFF
        try:
            if sealed.sealing_on() and not entries:
                return None, None, WORDS_ALONE  # no line is in the index: nothing to bring up
            row, why = retrieval.embedder()
            store = Index(product_key(self.project))
            if row is None and not entries:
                return None, None, f"found by words only ({why})"
            said = None if sealed.sealing_on() else \
                [Said(**r) for r in self.index.rows.values() if r.get("store") == CONVERSATION]
            held = retrieval.remembered(self.project) if entries else None
            if entries and held is None:
                self.whole = False
            self._entries = {f"mem:{e.id}": e for e in held or ()}
            self._behind = sync(store, said=said, embedder=row, degraded=why, memory=held,
                                embed_limit=EMBED_PER_LOOK).degraded
            return store, row, "" if row is not None else f"found by words only ({why})"
        except Exception as exc:  # noqa: BLE001 - the words answer; the loss is said, never silent
            return None, None, self._meaning_lost(exc)

    def _meaning_lost(self, exc: Exception) -> str:
        self.whole = False
        log.warning("BEEVERFORGE_RECALL_MEANING_UNAVAILABLE project=%s (%s: %s)",
                    getattr(self.project, "name", "?"), type(exc).__name__, str(exc)[:160])
        return "found by words only (the search by meaning could not run just now)"

    def look(self, text: str, *, since: str = "", until: str = "", by: str = "",
             limit: int = DEFAULT_LIMIT, overheard: bool = True,
             without: frozenset[str] = frozenset()) -> Looked:
        """One question to the record as it was opened. `overheard=False` leaves out what was said
        in a group to somebody else: for a look nobody asked for (ADR-0051 D14)."""
        started = time.monotonic()
        since, until, by = _asked(since, until, by)
        limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
        index = self.index
        keep = _keeper(self._readable, by, since, until, overheard=overheard, without=without)
        words = [hit.said for hit in index.search(text, limit=CANDIDATES, keep=keep)]
        meaning, why, pieces = self._by_meaning(text, keep, overheard=overheard)
        ranked: dict[str, float] = {}
        how: dict[str, set[str]] = {}
        for stage, found in (("words", words), ("meaning", meaning)):
            for rank, said in enumerate(found, start=1):
                ranked[said.id] = ranked.get(said.id, 0.0) + 1.0 / (RRF_K + rank)
                how.setdefault(said.id, set()).add(stage)
        chosen = sorted(ranked, key=lambda i: (-ranked[i], -_moment(index.rows[i]["ts"])))[:limit]
        out = Looked(by_meaning=bool(meaning) or not why, took_ms=0)
        for i in chosen:
            said = Said(**index.rows[i])
            # A LONG LINE IS FOUND AT A PIECE OF IT: what is shown is the piece that matched, not
            # the place where some word of the question first appears
            shown = (_excerpt(pieces[i], text, most=PIECE_CHARS) if i in pieces
                     else _excerpt(said.text, text))
            out.lines.append(Line(said=said, excerpt=shown,
                                  found_by=" and ".join(s for s in ("words", "meaning")
                                                        if s in how[i])))
        notes = [n for n in (_behind(index),
                             why) if n]
        out.note = "; ".join(notes)
        out.readable = sum(1 for row in index.rows.values() if keep(row))
        out.took_ms = round((time.monotonic() - started) * 1000)
        return out

    def listing(self, *, since: str = "", until: str = "", by: str = "",
                limit: int = LISTING_LIMIT) -> Looked:
        """EVERY LINE of the time and the speaker asked for that this conversation may read, oldest
        first, no words to match: "all I asked of you today". `readable` says how many there are
        and `lines` gives the newest `limit` of them."""
        since, until, by = _asked(since, until, by)
        keep = _keeper(self._readable, by, since, until, overheard=True, without=frozenset())
        rows = sorted((r for r in self.index.rows.values() if keep(r)),
                      key=lambda r: _moment(r["ts"]))
        out = Looked(readable=len(rows), by_meaning=False)
        for row in rows[-max(1, min(int(limit or LISTING_LIMIT), LISTING_LIMIT)):]:
            said = Said(**row)
            out.lines.append(Line(said=said, excerpt=_excerpt(said.text, ""), found_by="time"))
        out.note = _behind(self.index) or out.note
        return out

    def done(self, *, since: str = "", until: str = "") -> list[tuple[str, str, str]]:
        """What this conversation may read that the role's replies SAID WAS DONE, from the receipt
        as they were recorded with each, oldest first: `(when, where, the line)`."""
        from beeverforge.memory import transcript

        since, until, _by = _asked(since, until, "")
        found, _full = transcript.rows(self.project)
        out = []
        for row in found:
            where, ts = str(row.get("ticket", "") or ""), str(row.get("ts", "") or "")
            if not self._readable(where) or not _within(ts, since, until):
                continue
            out += [(ts, where, str(one["said"])) for one in transcript.performed_rows(
                (row.get("extra") or {}).get(transcript.PERFORMED_MARK)) if one.get("written")]
        return out

    def remembered(self, text: str, *, limit: int) -> list:
        """What the role remembered that bears on `text` (`memory.people.Entry`), best first, as
        this conversation may be told it. Never raises: a part that cannot be read is not `whole`.

        WHOSE AN ENTRY IS IS READ TWICE. The search's own filter keeps another person's private
        entry out before anything is ranked. Then the conversation each was distilled from must be
        one the record knows and `may_read` allows: an entry whose conversation is named by
        nothing (erased since, or never written), or whose mark says otherwise than its
        conversation does, has no origin anybody can vouch for, and is left out."""
        from beeverforge.product.index.items import MEMORY
        from beeverforge.product.index.search import Query, search

        if self._store is None:
            return []
        try:
            found = search(self._store, Query(text=text, own=self.own, limit=MAX_LIMIT,
                                              kinds=(MEMORY,)),
                           embedder=self._embedder, degraded=self._why)
        except Exception as exc:  # noqa: BLE001 - the words answer; the loss is said, never silent
            self._meaning_lost(exc)
            return []
        held = [self._entries[hit.grp] for hit in found.hits if hit.grp in self._entries]
        where = self._where_from()
        return [e for e in held if self._may_be_told(e, where)][:limit]

    def _where_from(self) -> dict[str, str]:
        """`digest -> key` of every conversation of the record, in the two lengths an entry is
        marked with: the index's (a distilled one) and the speaker's seal (one the role kept)."""
        from beeverforge.product.speaker import sealed

        by_digest, _also = self._digests
        return {**by_digest, **{sealed(key): key for key in by_digest.values()}}

    def _may_be_told(self, entry, where_from: dict[str, str]) -> bool:
        from beeverforge.memory import people

        if entry.origin_kind == people.PRODUCT:
            return not entry.conversation
        where = where_from.get(entry.conversation)
        if not where or entry.origin_kind not in people.ORIGINS:
            return False
        if is_private(where) != (entry.origin_kind == people.PRIVATE):
            return False
        return self._readable(where)

    @functools.cached_property
    def _digests(self) -> tuple[dict[str, str], tuple[str, ...]]:
        """`({digest: key}, the digests of the person's OTHER private conversations)` — over the
        conversations the index holds. The second is what the product index's filter is told besides
        this conversation's own, and only keys `may_read` allows are in it."""
        from beeverforge.product.index.items import conversation_digest

        keys = {str(row.get("where", "")) for row in self.index.rows.values()
                if row.get("store") == CONVERSATION}
        by_digest = {conversation_digest(k): k for k in keys if k}
        also = tuple(d for d, k in by_digest.items()
                     if k != self.own and is_private(k) and self._readable(k))
        return by_digest, also

    def _by_meaning(self, text: str, keep, *, overheard: bool
                    ) -> tuple[list[Said], str, dict[str, str]]:
        """The lines whose MEANING is the question's, best first, what is not covered, and the piece
        of each line that matched (`index/items.py::in_pieces`): `([], why, {})` when the deployment
        has no embedder or the stage failed, a why that says how many lines have no vector yet when
        the index is catching up. Never raises: the words still answer."""
        from beeverforge.product.index.items import TURN
        from beeverforge.product.index.search import Query, search

        if sealed.sealing_on():
            return [], WORDS_ALONE, {}
        if self._embedder is None:
            return [], self._why, {}
        try:
            by_digest, also = self._digests
            found = search(self._store, Query(text=text, own=self.own, overheard=overheard,
                                              kinds=(TURN,), limit=CANDIDATES, also=also),
                           embedder=self._embedder)
        except Exception as exc:  # noqa: BLE001 - the words answer; the loss is said, never silent
            return [], self._meaning_lost(exc), {}
        index = self.index
        out: list[Said] = []
        pieces: dict[str, str] = {}
        for hit in sorted((h for h in found.hits if h.semantic is not None),
                          key=lambda h: h.semantic):
            # THE GROUP IS THE LINE (`turn:<digest>:<ts>`); the id of a later piece says more
            parts = hit.grp.split(":", 2)
            where = by_digest.get(parts[1]) if len(parts) == 3 else None
            row_ = index.rows.get(f"t:{where}:{parts[2]}") if where else None
            if row_ is not None and keep(row_):
                out.append(Said(**row_))
                if hit.extra.get("pieces"):
                    pieces[out[-1].id] = hit.text
        note = ""
        if found.degraded:
            note = f"by meaning: {found.degraded}"
        elif self._behind:
            note = f"by meaning: {self._behind}"
        return out, note, pieces


# ── reading one conversation ────────────────────────────────────────────────────────────────────

def passage(project, own: str, handle: str, *, around: str = "", before: str = "",
            after: str = "", lines: int = PAGE_LINES) -> Page:
    """A stretch of the conversation `handle`, whole lines, oldest first.

    `around` a moment (the `at` of a hit): the lines on both sides of it; `before` / `after` a
    moment: the lines just before / after it; none: the newest. RAISES `Unreadable` for any handle
    this conversation may not read or that holds nothing — one answer for every reason — and
    `BadBound` for a moment that is not one."""
    handle = str(handle or "").strip()
    around, before, after = (_bound(v, n) for v, n in ((around, "around"), (before, "before"),
                                                       (after, "after")))
    if sum(1 for v in (around, before, after) if v) > 1:
        raise BadBound("Give one of `around`, `before` or `after`, or none for the newest lines. "
                       "Nothing was read.")
    lines = max(1, min(int(lines or PAGE_LINES), MAX_PAGE_LINES))
    if not handle or not may_read(handle, own):
        raise Unreadable(NOT_READABLE)
    try:
        rows = transcript.rows_of(project, handle)
    except Exception as exc:  # noqa: BLE001 - said to the role; an unread record is not an empty one
        log.warning("BEEVERFORGE_RECALL_PASSAGE_UNREAD project=%s (%s: %s)",
                    getattr(project, "name", "?"), type(exc).__name__, str(exc)[:160])
        raise OSError("The record could not be read just now. Say so, do not guess, and try "
                      "again in a moment.") from exc
    every = []
    for r in rows:
        extra = r.get("extra") or {}
        if extra.get(transcript.KIND_MARK) in _NOT_SAID:
            continue
        text = transcript._text_of(extra)
        if text and str(r.get("ts", "")):
            every.append(Turn(when=str(r["ts"]), role=str(r.get("role") or "person"),
                              actor=str(extra.get("actor", "") or ""), text=text,
                              addressed=extra.get(transcript.ADDRESSED_MARK) is not False,
                              kind=str(extra.get(transcript.KIND_MARK) or transcript.ANSWER)))
    if not every:
        raise Unreadable(NOT_READABLE)
    total = len(every)
    stamps = [_moment(t.when) for t in every]
    if around:
        mark = _stamp(around).timestamp() if _stamp(around) else 0.0
        at = next((i for i, s in enumerate(stamps) if s >= mark), total - 1)
        start = max(0, min(at - lines // 2, total - lines))
        end = min(total, start + lines)
        anchor = "middle"
        keep_at = at
    elif before:
        mark = _stamp(before).timestamp() if _stamp(before) else 0.0
        upto = sum(1 for s in stamps if s < mark)
        start, end, anchor, keep_at = max(0, upto - lines), upto, "end", upto - 1
    elif after:
        mark = _stamp(after).timestamp() if _stamp(after) else 0.0
        from_ = sum(1 for s in stamps if s <= mark)
        start, end, anchor, keep_at = from_, min(total, from_ + lines), "start", from_
    else:
        start, end, anchor, keep_at = max(0, total - lines), total, "end", total - 1
    if start >= end:
        # the end of the conversation that way: not an error, a page with nothing on it
        return Page(turns=[], first=0, last=0, total=total)
    # THE BUDGET TRIMS THE FAR SIDE, never a line: whole lines or none, the first one always
    spent = sum(len(every[i].text) for i in range(start, end))
    trimmed = 0
    while end - start > 1 and spent > PAGE_CHARS:
        drop_first = (anchor == "end" or (anchor == "middle"
                                          and keep_at - start >= end - 1 - keep_at))
        if drop_first:
            spent -= len(every[start].text)
            start += 1
        else:
            end -= 1
            spent -= len(every[end].text)
        trimmed += 1
    page = Page(turns=every[start:end], first=start + 1, last=end, total=total, trimmed=trimmed)
    if start > 0:
        page.earlier = every[start].when
    if end < total:
        page.later = every[end - 1].when
    return page


def who_said(turn_role: str, actor: str, *, where: str, own: str) -> str:
    """How a line names its speaker: the role as `you`; a person as `the person you are talking to`
    in a private conversation of theirs; in a room, by their own name when it is the room this
    conversation is in, as `the person you are talking to` when it is `own`'s own person said
    anywhere (Q5: their day summary must include and recognise their own room lines), otherwise
    `someone` — never a name from outside this conversation (ADR-0051 D9, ADR-0060 slice 4)."""
    if turn_role == "agent":
        return "you"
    if is_private(where):
        return ("the person you are talking to" if owner_of(where) == owner_of(own)
                else "someone")
    if where == own:
        return actor or "someone"
    return "the person you are talking to" if actor and actor == person_of(own) else "someone"


def live_facts(module) -> list:
    """`module.context().domain.live()`, or `[]` when this module carries no domain (a thin test
    double, or a context that could not be read): the search this feeds still answers, and the
    facts beside it are skipped rather than breaking it — logged, never silently."""
    try:
        return list(module.context().domain.live())
    except Exception as exc:  # noqa: BLE001 - the search still answers; the facts are skipped
        log.warning("BEEVERFORGE_LIVE_FACTS_UNREAD (%s: %s)", type(exc).__name__, str(exc)[:160])
        return []


def facts_in_force(module) -> str:
    """"" or the business facts in force now, listed ONCE beside what was said (Q1): a line looked
    up here may be older than the record, and the record is what is in force. Every fact, tied to
    no line: which line is about which fact is the role's to read, never a match of the words
    people wrote (ADR-0067 D3, ADR-0068)."""
    facts = live_facts(module)
    return ("\n\nON RECORD NOW, the facts of the business in force (a line above may be older "
            "than them):\n" + "\n".join(f"- “{f.term}” ({f.learned_on}): "
                                         + f.body.split("\n\n**", 1)[0].strip()
                                         for f in facts)) if facts else ""


__all__ = [
    "BY_PERSON", "BY_ROLE", "BadBound", "Line", "Looked", "NOT_READABLE", "Opened", "Page", "Turn",
    "Unreadable", "facts_in_force", "look", "passage", "who_said",
]
