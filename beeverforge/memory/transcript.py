"""What was said — layer 0 and layer 1 of ADR-0024.

THE AGENT HAD NO WORKING MEMORY AT ALL. `product_channel` called `module.answer(text)` with one
argument, `ProductModule` was constructed fresh for every message, and `_PENDING` held a single
staged draft per thread. So every message was turn 1: the product role could not answer "e o
segundo?", did not know it had asked a question when the answer arrived, and could not take a
correction. That is not a degraded PO — it is a different thing wearing the name.

TWO LAYERS, ONE MODULE, AND THE DISTINCTION MATTERS:

  * `record()` writes the RAW LOG. Every message, verbatim, always, whether or not anything reads
    it. It is the substrate the other layers are derived from — change the summarisation strategy
    and you reprocess the log; keep only the distillate and the change is irreversible. It is also
    the only way to ever answer "why did she say that?".
  * `recent()` + `render()` build WORKING MEMORY for one thread: the last turns, verbatim, inside a
    token budget.

WHY THE THREAD AND NOT THE CHANNEL. Slack already draws the boundary a conversation has. A channel
is a room; a thread is an exchange. Keying on the room would mix two people's unrelated questions
into one history and make the agent answer the wrong one confidently.

WHY VERBATIM AND NOT SUMMARISED. The recent turns are exactly what the model needs word-for-word to
keep the thread of an argument. Summarising them is what makes an agent sound like a polite
amnesiac — it knows a conversation happened and cannot follow it.

WHY THIS TABLE. Same append-only telemetry table as everything else (ADR-0021's reasoning): a
transcript with its own infrastructure is a second thing to provision, secure and forget — and
forgetting looks exactly like an agent with nothing to remember.

RETENTION. These are real client conversations. Rows are partitioned by the PRODUCT, which is our
client boundary, so a deletion request is a bounded query rather than a hunt. Nothing here is
written outside that partition.

ONE MEMORY PER PRODUCT, NOT PER REGISTRY PROJECT (ADR-0051 D2, #266 slice 3). The partition was
the registry project until 2026-09-24, so two registry projects pointing at one context repository
— a product built from two repositories — had two memories of one conversation, and a person who
talked to the role from both pages was remembered by halves. Rows are now written under the
product's key (`product/key.py`), and each carries that key in its own `extra` as well: the mark is
what tells a row this code wrote from a row the registry-project partition held before, whatever
the partition's name, so a registry project an operator happened to name like a product key can
never leak its rows into that product's memory.

NO HISTORY IS LOST TO THE MOVE, AND NOTHING IS COPIED. The rows written before it stay where they
are, under each registry project's name, and every read of a product reads them through — the
product's own rows (marked) and each member registry project's old ones (unmarked), merged by
time. Nothing is migrated: a copy would be a second set of a client's words that retention and a
deletion both have to find. The read-through retires itself: once no
unmarked row is left to read, and reading the members' partitions can go.
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from beeverforge.memory import sealed
from beeverforge.observability.metrics import ForgettingSink

log = logging.getLogger("beeverforge.memory")

#: The telemetry `kind` these rows carry. Must be in `MetricKind` — an unlisted kind writes rows
#: that nothing queries, which already cost the product sweep its memory once.
TRANSCRIPT_KIND = "message"

#: What of a row is the words themselves, and rests sealed (ADR-0070): the text, and what repeats
#: or names it. Who said it, when and in which conversation stay readable.
SEALED_FIELDS = ("text", "see_all", "attachments", "filed", "performed", "folds")


def _place(name: str) -> str:
    return "message" if name == "text" else f"message.{name}"


def _sealed_extra(extra: dict, scope: str, thread: str) -> dict:
    """`extra` as it is stored: every field of `SEALED_FIELDS` as `sealed.seal` gives it. With
    sealing off a field that is not a text stays as it is."""
    out = dict(extra)
    for name in SEALED_FIELDS:
        value = out.get(name)
        if not value:
            continue
        if name != "text" and sealed.sealing_on():
            value = json.dumps(value, ensure_ascii=False)
        if isinstance(value, str):
            out[name] = sealed.seal(scope, thread, value, place=_place(name))
    return out


def sealed_row(row: dict, scope: str) -> dict:
    """A readable row as the store keeps it, for whoever writes rows back (an import)."""
    extra = row.get("extra") or {}
    return {**row, "extra": _sealed_extra(extra, str(extra.get(PRODUCT_MARK) or scope),
                                          str(row.get("ticket", "")))}


def opened(found: list[dict], scope: str) -> list[dict]:
    """Rows as they are read. A line whose key is gone is a line that is no longer there.

    RAISES `sealed.NoInstallationKey`: a key that cannot be had is not a conversation that is
    empty."""
    openers: dict[tuple[str, str], sealed.Opener] = {}
    out: list[dict] = []
    gone = 0
    for row in found:
        extra = row.get("extra") or {}
        marked = [n for n in SEALED_FIELDS if sealed.is_marked(extra.get(n))]
        if not marked:
            out.append(row)
            continue
        whose = (str(extra.get(PRODUCT_MARK) or scope), str(row.get("ticket", "")))
        opener = openers.get(whose) or openers.setdefault(whose, sealed.Opener(*whose))
        plain = dict(extra)
        try:
            for name in marked:
                value = opener.text(extra[name], place=_place(name))
                # a field that is not a text was made one only to be sealed; what was not sealed
                # comes back the very value it was, and is what was written
                plain[name] = value if name == "text" or value is extra[name] \
                    or not sealed.is_sealed(extra[name]) else json.loads(value)
        except sealed.Unopenable:
            gone += 1
            continue
        out.append({**row, "extra": plain})
    if gone:
        log.warning("BEEVERFORGE_SEALED_LINES_UNREADABLE product=%s lines=%d - their key is gone "
                    "or they were moved; they are read as no lines", scope, gone)
    return out

#: How many characters of prior conversation to render. A budget in CHARACTERS, not messages,
#: because one message can be five characters or five thousand — counting messages budgets nothing.
#: ~6k chars ≈ 1.5k tokens: enough for a real exchange, small next to the repositories she reads.
DEFAULT_BUDGET = 6000

#: How many recent rows of this project to look through when rebuilding one thread. The GSI is
#: keyed by (project, kind#ts#…) so a thread's turns cannot be range-queried directly; they are
#: found by walking back through recent messages, which is cheap precisely because a live thread's
#: turns ARE recent. Revisit when one channel exceeds this in a day — see ADR-0024's threshold.
SCAN_ROWS = 300

#: The operator's bound on how long a conversation is kept, in days. UNSET IS FOR GOOD (lot 6,
#: ADR-0053 amended 2026-12-09): the role's memory of a person is worth what it has gathered, and
#: the controls are the person's own delete (`product/sessions.delete`) and a stated backup age
#: (`backup.keep_days`). A client whose contract names a limit sets it here; only conversation rows
#: carry it - the platform's operational memory and every other kind of row keep their own periods.
CONVERSATION_RETENTION_ENV = "BEEVERFORGE_CONVERSATION_RETENTION_DAYS"

#: What the constant was before conversations were kept for good - 180 days. Read by nothing but
#: the docs and the tests that say what the upgrade changed.
FORMER_RETENTION_DAYS = 180

#: The last value refused, so a misspelt bound is said once and not on every turn. One string.
_REFUSED_BOUND = ""


def retention_days() -> int | None:
    """How many days a conversation row is kept - `None`, the default, is for good.

    ONE PLACE FOR EVERY ENFORCEMENT (the stamp on a write, the recall index, the product index, the
    search record). `BEEVERFORGE_CONVERSATION_RETENTION_DAYS` must be a positive whole number;
    anything else is refused in the log, once per value, and READ AS FOR GOOD: a typo that deleted
    a client's conversations would be the worse mistake, and the log says which line to fix."""
    global _REFUSED_BOUND
    import os

    raw = (os.environ.get(CONVERSATION_RETENTION_ENV) or "").strip()
    if not raw:
        return None
    try:
        days = int(raw)
    except ValueError:
        days = 0
    if days < 1:
        if raw != _REFUSED_BOUND:
            _REFUSED_BOUND = raw
            log.warning("%s=%r is not a positive whole number of days - conversations are kept "
                        "for good", CONVERSATION_RETENTION_ENV, raw)
        return None
    return days


def retention_cutoff(now: datetime) -> datetime | None:
    """The moment before which a conversation line is past the operator's bound, or `None`."""
    days = retention_days()
    return None if days is None else now - timedelta(days=days)


def _expiry(said: datetime) -> int | None:
    """The `expires_at` a row said at `said` is stamped with: none, unless the operator bounded."""
    days = retention_days()
    return None if days is None else int((said + timedelta(days=days)).timestamp())


def keep_forever() -> int:
    """THE MIGRATION: re-stamp the conversation rows written before conversations were kept for
    good, which carry `expires_at` 180 days after they were said, so the daily purge does not
    delete them on their date. How many rows were changed.

    IDEMPOTENT (a row without an expiry is not touched), and RUN BEFORE EVERY PURGE
    (`purge_expired_records`), so the first one after the upgrade finds nothing of a conversation to
    delete. It does nothing while the operator has set a bound: those rows keep the period they
    were written with. RAISES what the store raises - a purge must not run after a migration that
    did not."""
    if retention_days() is not None:
        return 0
    from beeverforge.observability.registry import deployment_metrics_sink

    sink = deployment_metrics_sink()
    restamp = getattr(sink, "keep_forever", None)
    if not callable(restamp):
        log.info("BEEVERFORGE_CONVERSATIONS_KEPT_FOR_GOOD kind=%s - this store does not expire "
                 "rows from this process (its own TTL does); a TTL set on conversation rows there "
                 "is the operator's to remove", type(sink).__name__)
        return 0
    changed = int(restamp(TRANSCRIPT_KIND))
    if changed:
        log.warning("BEEVERFORGE_CONVERSATIONS_KEPT_FOR_GOOD rows=%d - conversation rows written "
                    "with an expiry no longer expire", changed)
    return changed


#: The key in a row's `extra` that marks it as written under a PRODUCT's partition, naming which.
PRODUCT_MARK = "product"

#: The key in a row's `extra` that marks it as NOT ADDRESSED TO THE ROLE (#266 slice 6, ADR-0051
#: D14): said in a group, to somebody else. Written only as `False`, so every row written before it
#: — and every row addressed to the role — reads as addressed.
ADDRESSED_MARK = "addressed"

#: The kind of the two lines a stopped turn leaves (#1016, `product.engine.STOPPED`): the words
#: the person had been shown, and the platform's line. Neither is an answer the role gave, and no
#: read that hands a model what the role said hands it these: the conversation's prompt and its
#: summary, the distillation, the recall across conversations, the product's index.
STOPPED = "stopped"

#: The kind of a STEP of the work kept for the conversation's session and SAID TO NOBODY (#1292,
#: `product/door.py::keep`). It is not a line of the conversation as the people in it know it: their
#: page and their list do not show it, it is not the role's last answer, and it asks nothing.
STEP = "step"


def unsaid(row: dict) -> bool:
    """Whether a row is a step nobody was told (`STEP`)."""
    return str((row.get("extra") or {}).get(KIND_MARK) or "") == STEP


#: The key in a row's `extra` that marks WHAT KIND OF REPLY a role line was (#457): the model's
#: answer, or one of the platform's own sentences — a crash reply, an unavailable, a hand-off. The
#: distillation reads only an answer as the role's; a platform sentence is handed to no model and
#: never becomes a distillate. Written only when it is NOT `ANSWER`, so every row written before it
#: — and every real answer — reads as an answer.
KIND_MARK = "kind"
ANSWER = "answer"

#: The keys in a row's `extra` that say how long the conversation took (#1017, ADR-0024
#: amended 2026-12-09). An ANSWER carries `took_s`: the seconds from the person's message being
#: received to the reply being written. A PERSON'S line carries `after_s`: the seconds since the
#: role's previous answer in the same conversation - `None` for the first message and when the line
#: before it is a person's own, which is a measured "nothing to measure" and not an unknown. A row
#: written before this has neither KEY, and every reader says unknown for it, never zero.
TOOK_MARK = "took_s"
AFTER_MARK = "after_s"

#: The key in a role's or the platform's row that says WHAT THE LINE ASKED (K2 of the call of
#: 2026-12-11, `product/last_asked.py`): a staged act's confirmation (`staged:<token>`), a platform
#: question (`acceptance:<subject>`), a card's held question (`card`), or nothing the platform
#: settles (`said`, what every such row written without one says). The one thing a bare "yes"
#: answers is what the newest of these asked. Never on a person's row; a row written before this
#: has none, and a reader reads "the record cannot say".
ASKS_MARK = "asks"
ASKS_NOTHING = "said"

#: The key in a role's row that says WHAT THE LINE FILED into the product's documents (K3): each
#: document's id, as the Documents rows give it, the title the person agreed to, and the cards the
#: filing was cited on. A row that filed nothing has none. At most `FILED_MAX` documents.
FILED_MARK = "filed"
FILED_MAX = 20


def filed_rows(filed) -> list[dict]:
    """`filed` as the rows a turn carries — `{id, name, cards}` each, an entry without an id
    dropped, bounded — from dicts or from models that dump to one."""
    out: list[dict] = []
    for one in filed if isinstance(filed, (list, tuple)) else ():
        got = one.model_dump() if hasattr(one, "model_dump") else one
        if not isinstance(got, dict):
            continue
        ident = str(got.get("id") or "").strip()
        if not ident:
            continue
        out.append({"id": ident[:64], "name": str(got.get("name") or "")[:300],
                    "cards": [str(c)[:40] for c in (got.get("cards") or [])][:10]})
    return out[:FILED_MAX]

#: The key in a role's row that says WHERE THE PROPOSALS APPENDED WHOLE BEGIN AND END in its text
#: (`product/engine.py::Fold`): `{title, start, end, terms, out, decided}` each, `start`/`end` in
#: code points of the stored text. A row without it has none, and its text is one message: every
#: row written before this, and every classic project's, reads exactly as it did.
FOLDS_MARK = "folds"


def fold_rows(folds, *, length: int | None = None) -> list[dict]:
    """`folds` as the rows a turn carries, from dicts or models that dump to one: anything that is
    not a span inside the text (`length`, when it is known) is dropped, in the order they lie, so a
    reader never cuts a message in a place it does not have."""
    out: list[dict] = []
    for one in folds if isinstance(folds, (list, tuple)) else ():
        got = one.model_dump() if hasattr(one, "model_dump") else one
        if not isinstance(got, dict):
            continue
        try:
            start, end = int(got.get("start")), int(got.get("end"))
        except (TypeError, ValueError):
            continue
        if not 0 <= start < end or (length is not None and end > length) \
                or (out and start < out[-1]["end"]):
            continue
        out.append({"title": str(got.get("title") or "")[:300], "start": start, "end": end,
                    **{k: max(0, int(got.get(k) or 0)) for k in ("terms", "out", "decided")}})
    return out


#: The key in a role's row that holds THE WHOLE BEHIND ITS SHORT TEXT (`product/engine.py::SeeAll`):
#: `{label, parts: [{kind, title, items, text}], line_start, line_end}`, the line's span in code
#: points of the stored text. A row without it has none, and reads as it always did.
SEE_ALL_MARK = "see_all"


def see_all_row(see_all, *, shift: int = 0, length: int | None = None) -> dict | None:
    """`see_all` as the row a turn carries, from a dict or a model that dumps to one; the span of
    its plain line moved by `shift` and dropped when it is not inside the text (`length`). Anything
    that opens nothing is none."""
    got = see_all.model_dump() if hasattr(see_all, "model_dump") else see_all
    if not isinstance(got, dict) or not str(got.get("label") or "").strip():
        return None
    parts = [{"kind": str(p.get("kind") or "")[:20], "title": str(p.get("title") or "")[:200],
              "items": [str(i) for i in p.get("items") or ()][:200],
              "text": str(p.get("text") or "")}
             for p in got.get("parts") or () if isinstance(p, dict)
             and (p.get("items") or str(p.get("text") or "").strip())]
    if not parts:
        return None
    try:
        start, end = int(got.get("line_start", -1)) - shift, int(got.get("line_end", -1)) - shift
    except (TypeError, ValueError):
        start = end = -1
    if not 0 <= start < end or (length is not None and end > length):
        start = end = -1
    return {"label": str(got["label"])[:200], "parts": parts, "line_start": start,
            "line_end": end}


#: The key in a role's row that says WHAT A PERSON'S YES PERFORMED, card by card (the sandbox check
#: of 2026-12-12): `{act, card, written, said}` each — the act, the card as the board spells it
#: ("" for an act on no card), whether it was written, and the executor's own sentence for it. The
#: row is the PLATFORM's record of a write, and the role reads it as such at its next turn
#: (`render_lines`): written as an ordinary line of the role, "Feito: 2 de 2" was retracted by the
#: role that believed it had said it. At most `PERFORMED_MAX` rows, each sentence `PERFORMED_SAID`.
PERFORMED_MARK = "performed"
PERFORMED_MAX = 40
PERFORMED_SAID = 400


def performed_rows(performed) -> list[dict]:
    """`performed` as the rows a turn carries — `{act, card, written, unchanged, said}` each, from
    dicts or models that dump to one; anything else dropped; bounded. A row stored before
    `unchanged` was a field reads as it was written."""
    out: list[dict] = []
    for one in performed if isinstance(performed, (list, tuple)) else ():
        got = one.model_dump() if hasattr(one, "model_dump") else one
        if not isinstance(got, dict):
            continue
        out.append({"act": str(got.get("act") or "")[:40], "card": str(got.get("card") or "")[:80],
                    "written": got.get("written") is True,
                    "unchanged": got.get("unchanged") is True,
                    "said": " ".join(str(got.get("said") or "").split())[:PERFORMED_SAID],
                    # WHOSE YES IT WAS, when the row says it (one stored before does not)
                    **({"by": str(got["by"])[:120]} if got.get("by") else {})})
    return out[:PERFORMED_MAX]


#: How many characters of one turn the raw log keeps (#713). It was a bare `text[:8000]`, an
#: arbitrary number that cut a long reply mid-word, silently, on the page and in the role's own
#: copy. The bound that has to stay is the stores': a row must stay far under the item-size limit
#: of what the sink seam targets — DynamoDB's 400 KB per item, at up to 4 bytes per character.
TEXT_CEILING = 64_000

#: The key in a row's `extra` that marks a turn cut at `TEXT_CEILING` when stored (#713):
#: `{"kept": N, "of": M}`. Written only on a cut row, so every row written before reads as before.
CUT_MARK = "cut"

#: The line a cut turn ends with, wherever it is read — the page, a reload, the role's prompt —
#: saying that the turn was cut at this point and how much of it was kept.
CUT_MARKER = "[… cut here when stored: kept {kept:,} of {of:,} characters]"

#: The line under a rendered conversation's heading naming what its budget left out, in
#: ADR-0056's "kept N of M" form: how many turns it kept of how many, and the earlier turns and
#: characters it left out.
LEFT_OUT_LINE = ("[Kept {kept} of {of} turns for this block's budget; left out {turns} earlier "
                 "turn(s), {chars:,} characters]")


@dataclass(frozen=True)
class Turn:
    """One thing somebody said. `role` is "person" or "agent" — not a Slack concept, because the
    prompt needs to know who is who and a user id does not say that.

    `id` is the message's own id and `in_reply_to` the one it answers (#266 slice 4, ADR-0051 D1,
    D13): a person's turn answers whatever they were replying to, and the role's turn answers the
    person's message — so in a room where several people write at once, a reply names the message
    it answers after it is recorded, not only on its way out. Empty for a turn recorded without
    one (the proactive posts, the rows written before).

    `addressed` is False for a line said in a group to somebody else, kept but never a turn
    (#266 slice 6, ADR-0051 D14) — it is read only by a caller that asks for it (`recent`)."""

    role: str
    text: str
    ts: str = ""
    actor: str = ""
    id: str = ""
    in_reply_to: str = ""
    #: What kind of reply a role line was (`KIND_MARK`): `ANSWER`, or what the row was marked as.
    kind: str = ANSWER
    addressed: bool = True
    #: The files the line carried (#336): `{id, name, type, size}` each.
    attachments: tuple = ()
    #: The documents the line filed (K3): `{id, name, cards}` each.
    filed: tuple = ()
    #: WHAT A PERSON'S YES PERFORMED, when this line is the platform's record of it
    #: (`PERFORMED_MARK`): `{act, card, written, said}` each.
    performed: tuple = ()
    #: WHERE THE PROPOSALS APPENDED WHOLE ARE in `text` (`FOLDS_MARK`), `()` for a row without.
    folds: tuple = ()
    #: THE WHOLE BEHIND THE SHORT TEXT (`SEE_ALL_MARK`), `None` for a row without.
    see_all: dict | None = None
    #: HOW LONG THE ROLE'S ANSWER TOOK, in seconds (#1017): from the person's message to the
    #: moment the reply was written. `None` for a line that is not an answer, and for every row
    #: written before it was measured - unknown, never zero.
    took_s: float | None = None
    #: What a role's or the platform's line asked, as its row recorded it (`ASKS_MARK`); "" for a
    #: person's line and for a row that does not say.
    asks: str = ""


@dataclass(frozen=True)
class Partition:
    """Where one product's conversations are kept, and where its older rows still are.

    `key` is the partition every row is written under — the product's key, or, for a caller that
    names a partition outright (a test, an operator's tool), that name. `members` are the registry
    projects of the product: their own partitions held its rows before the move, and are read
    through and never written. `marked` says whether rows under `key` carry the product mark: a
    product's do, a partition named outright holds rows exactly as the old code wrote them.
    `shadowed` names the partitions somebody ELSE also writes under — a registry project outside
    the product NAMED like its key, or another product KEYED like one of its members' names. Reads
    are safe from it by the mark; a deletion by partition is not, and `forget` refuses it."""

    key: str
    members: tuple[str, ...] = field(default=())
    marked: bool = False
    shadowed: tuple[str, ...] = ()


def _key_of(project) -> str:
    """`product_key`, and a product of one for a stand-in without the registry's shape — as a
    project with no `product:` section is (`product_key`'s own rule)."""
    from beeverforge.product.key import product_key

    try:
        return product_key(project)
    except AttributeError:
        return f"project:{getattr(project, 'name', '') or ''}"


def partition(project, *, registry=None) -> Partition:
    """The partition of the product `project` belongs to — its key, and every registry project of
    the same product whose old partition is read through.

    THE MEMBERS ARE READ FROM THE REGISTRY, because a project does not know its siblings: two
    registry projects are one product when they point at one context repository, and only the list
    of every project says which others do. A registry that cannot be read costs the siblings and
    never the project's own history — it is always a member of its own product."""
    name = str(getattr(project, "name", "") or "")
    key = _key_of(project)
    everyone: list = []
    try:
        if registry is None:
            from beeverforge.registry import ProjectRegistry

            registry = ProjectRegistry()
        # one this version refuses for a word is a member all the same: a deletion that left its
        # rows behind would be reported as done
        everyone = list(getattr(registry, "all_registered", registry.list)())
    except Exception as exc:  # noqa: BLE001 — the siblings are a read, the project's own is not
        log.warning("[%s] could not read the registry for the product's other projects (%s)",
                    name, exc)
    listed = [(str(getattr(p, "name", "") or ""), _key_of(p)) for p in everyone]
    members = [name] if name else []
    members += [n for n, k in listed if k == key and n and n not in members]
    shadowed = sorted({n for n, _k in listed if n == key and n not in members}
                      | {k for _n, k in listed if k != key and k in members})
    return Partition(key=key, members=tuple(members), marked=True, shadowed=tuple(shadowed))


def _where(project, *, members: bool = True) -> Partition:
    """What a caller handed: a `Partition` as it is, a string as a partition named outright, and a
    registry project as its product's partition — with its members read from the registry only
    when they are needed, which a write never does: a row is written under the product's key
    alone."""
    if isinstance(project, Partition):
        return project
    if isinstance(project, str):
        return Partition(key=project)
    if not members:
        return Partition(key=_key_of(project), marked=True)
    return partition(project)


def clock() -> datetime:
    """THE MOMENT NOW, in UTC - the one clock a row is stamped by and an answer's duration is
    measured on, so a test that sets it knows every second the log says."""
    return datetime.now(UTC)


def seconds_between(earlier: str | datetime, later: str | datetime) -> float | None:
    """Seconds from `earlier` to `later` (each an ISO moment or a datetime), to the millisecond -
    or `None` when either is not a moment or `later` is before `earlier`: a duration that cannot be
    said is unknown, never zero and never negative."""
    first = earlier if isinstance(earlier, datetime) else _said_at(earlier)
    last = later if isinstance(later, datetime) else _said_at(later)
    if first is None or last is None or last < first:
        return None
    return round((last - first).total_seconds(), 3)


def record(project, *, thread: str, role: str, text: str, actor: str = "",
           channel: str = "", message_id: str = "", in_reply_to: str = "",
           addressed: bool = True, attachments: list | None = None, at: str = "",
           kind: str = ANSWER, received: str = "", asks: str = "",
           filed: list | None = None, performed: list | None = None,
           folds: list | None = None, see_all=None) -> str:
    """Append one turn; returns the `ts` it was written under, or "" when nothing was.

    `at` is WHEN IT WAS SAID — the moment the message arrived, stamped once where it came in
    (`engine.Message.at`) and carried with it (#394). A TURN RETRIED AFTER A WORKER LOSS RECORDED
    THE PERSON'S MESSAGE AGAIN: the row's key is `<ts>#<ticket>#<role>` and the `ts` was the
    moment of the WRITE, so the second attempt's write was a second row, five seconds after the
    new worker took the turn, six minutes after the person spoke — and every later turn read the
    person saying it twice. Written under the moment it was SAID, a second write of the same turn
    puts the same key, and both sinks' put REPLACES on that key (`sqlite_metrics.py`, DynamoDB's
    `put_item`): one row, however many times the activity runs. Empty — a caller with no arrival
    to name, or one that is not parseable — is the moment of the write, as it always was.

    `message_id` is the id of the message this turn is, `in_reply_to` the id of the one it answers
    (#266 slice 4) — kept on the row, so the record says which reply answers which message.

    `addressed=False` is a line said in a group to somebody else (#266 slice 6, ADR-0051 D14):
    kept like every other, marked (`ADDRESSED_MARK`), and left out of every read that builds a
    prompt.

    `kind` is WHAT KIND OF REPLY a role line was (#457): `ANSWER` — the default and what every row
    written before this carries — or one of the platform's own sentences (`broke`, `unavailable`, a
    `handoff`). Marked (`KIND_MARK`) only when it is not an answer, so the distillation hands no
    platform sentence to a model and a span whose only role lines are platform sentences becomes no
    distillate.

    `received` is the moment the person's message was received - the `ts` `record` returned for it
    - on the role's ANSWER to it (#1017): the row says how long it took (`TOOK_MARK`), from that
    moment to the one this row is written under. A person's line says how long after the role's
    previous answer it came (`AFTER_MARK`), read from the conversation. Either that cannot be
    measured is left off the row and said in the log: unknown, never zero.

    `asks` is WHAT A ROLE'S OR THE PLATFORM'S LINE ASKED (`ASKS_MARK`, K2): a row that is not a
    person's always carries it, `said` when its writer names nothing.

    `project` is the registry project the turn was said on — recorded under its PRODUCT's
    partition, with the mark (see the module's docstring) — or a partition named outright.

    Best-effort and loud on failure, like every other write to this table: a transcript that
    quietly stops recording is indistinguishable from a quiet channel. The returned `ts` is what
    lets a handler that records the incoming message ON ARRIVAL exclude that same turn from the
    history it renders one moment later — without it, the current message shows up twice in the
    prompt (once as history, once as the question)."""
    lead = len(text or "") - len((text or "").lstrip())
    text = (text or "").strip()
    if not text or not thread:
        return ""
    where = _where(project, members=False)
    try:
        from beeverforge.observability.metrics import MetricRecord
        from beeverforge.observability.registry import deployment_metrics_sink

        said = _said_at(at) or clock()
        ts = said.isoformat()
        extra = {**_stored_text(text, where.key, thread), "actor": actor, "channel": channel}
        extra.update(_durations(project, thread=thread, role=role, said=said, received=received,
                                addressed=addressed))
        if message_id:
            extra["id"] = str(message_id)
        if in_reply_to:
            extra["in_reply_to"] = str(in_reply_to)
        if not addressed:
            extra[ADDRESSED_MARK] = False
        if kind and kind != ANSWER:
            # THE PLATFORM'S OWN VOICE, NOT THE ROLE'S ANSWER (#457): marked only when it is not an
            # answer, so a row written before this change reads as one.
            extra[KIND_MARK] = kind
        if role != "person":
            # WHAT THE LINE ASKED (K2): the one thing a bare "yes" after it answers
            extra[ASKS_MARK] = str(asks or ASKS_NOTHING)[:200]
        if attachments:
            # WHICH FILES THE LINE CARRIED (#336) — their names and ids, never their bytes, so a
            # reload shows them where they were sent
            extra["attachments"] = [{k: a.get(k) for k in ("id", "name", "type", "size")}
                                    for a in attachments if isinstance(a, dict)][:20]
        if filed:
            # WHAT THE LINE FILED INTO THE PRODUCT'S DOCUMENTS (K3): each document's id, the title
            # the person agreed to and the cards it was cited on, so a reload links them
            extra[FILED_MARK] = filed_rows(filed)
        if performed and role != "person":
            # WHAT A YES PERFORMED, card by card: the platform's record of a write, never the
            # role's words (the sandbox check of 2026-12-12)
            extra[PERFORMED_MARK] = performed_rows(performed)
        if folds and role != "person":
            # WHERE THE PROPOSALS APPENDED WHOLE ARE in the text, for a page that draws them closed
            # (the text itself stays whole): only spans that lie inside what is kept
            kept = fold_rows([{**f, "start": f["start"] - lead, "end": f["end"] - lead}
                              for f in fold_rows(folds)], length=len(extra["text"]))
            if kept:
                extra[FOLDS_MARK] = kept
        if see_all and role != "person":
            # THE WHOLE BEHIND THE SHORT TEXT, for a page that opens it in one click, kept with the
            # row so a conversation opened again draws the same
            if kept := see_all_row(see_all, shift=lead, length=len(extra["text"])):
                extra[SEE_ALL_MARK] = kept
        if where.marked:
            extra[PRODUCT_MARK] = where.key
        deployment_metrics_sink().record(MetricRecord(
            project=where.key,
            ticket=thread,
            ts=ts,
            kind=TRANSCRIPT_KIND,
            role=role,
            expires_at=_expiry(said),
            extra=_sealed_extra(extra, where.key, thread),
        ))
        return ts
    except Exception as exc:  # noqa: BLE001 — never fail a reply because the log did
        log.warning("[%s] could not record a turn of thread %s (%s)", where.key, thread, exc)
        return ""


def _durations(project, *, thread: str, role: str, said: datetime, received: str,
               addressed: bool) -> dict:
    """The duration a row carries (#1017): an answer's `took_s` when it is given the moment of
    the message it answers, a person's `after_s` when it is addressed to the role - and nothing
    else. A duration that cannot be measured is left off, and the log says why."""
    if role == "agent" and received:
        took = seconds_between(received, said)
        if took is None:
            log.warning("[%s] could not measure how long the answer took in thread %s: it was "
                        "received at %r and written at %s - a reply cannot be said before the "
                        "message it answers, so it says nothing of its duration", _key_of(project),
                        thread, received, said.isoformat())
            return {}
        return {TOOK_MARK: took}
    if role == "person" and addressed:
        try:
            return {AFTER_MARK: _since_the_answer(project, thread, said)}
        except Exception as exc:  # noqa: BLE001 — the line is kept; its wait is unknown
            log.warning("[%s] could not measure how long after the answer a message of thread %s "
                        "came (%s) - its row says nothing of it", _key_of(project), thread, exc)
    return {}


#: How many of a conversation's newest rows are read to find the line before a new one: the
#: withdrawn and the empty ones are skipped, so a handful is plenty.
BEFORE_ROWS = 8


def _since_the_answer(project, thread: str, said: datetime) -> float | None:
    """Seconds from the role's previous answer in `thread` to `said`, or `None` when the line right
    before `said` is not the role's: the first message of a conversation, or a person writing
    twice (their own line, or another person's in a room, is not an answer to wait for)."""
    previous = None
    for row in newest_rows(project, thread, limit=BEFORE_ROWS):
        when = _said_at(str(row.get("ts", "")))
        if unsaid(row):
            continue        # a step the person was never told is no answer of the role's
        if when is None or when >= said or not str((row.get("extra") or {}).get("text", "")
                                                    ).strip():
            continue
        if previous is None or when >= previous[0]:
            previous = (when, row)
    if previous is None or str(previous[1].get("role", "")) != "agent":
        return None
    return seconds_between(previous[0], said)


def newest_rows(project, thread: str, *, limit: int) -> list[dict]:
    """The newest `limit` rows of one conversation, oldest first, read BY ITS KEY across the
    product's partitions by the same rule as every read of it (`rows`) - withdrawn lines
    included. RAISES what the store raises."""
    from beeverforge.observability.metrics import TicketReadingSink
    from beeverforge.observability.registry import deployment_metrics_sink

    where = _where(project)
    sink = deployment_metrics_sink()
    if not isinstance(sink, TicketReadingSink):
        found = _rows_of_conversation(project, thread)
    else:
        found = opened([row for name in _partitions_of(where)
                        for row in sink.records_of_ticket(name, TRANSCRIPT_KIND, thread,
                                                          before="", limit=limit)
                        if _of_this_product(where, name, row)], where.key)
    found.sort(key=lambda r: (str(r.get("ts", "")), str(r.get("sk", ""))))
    return found[-limit:]


def _partitions_of(where: Partition) -> tuple[str, ...]:
    """The partitions a product's conversations are read from: its own and its members'."""
    return tuple(dict.fromkeys((where.key, *where.members))) if where.marked else (where.key,)


def rows_of(project, thread: str) -> list[dict]:
    """EVERY row of one conversation, oldest first, with its `extra` - the read that measures a
    conversation (`product/time_spent.py`). RAISES what the store raises."""
    return sorted(_once_each(_rows_of_conversation(project, thread)),
                  key=lambda r: (str(r.get("ts", "")), str(r.get("sk", ""))))


def _stored_text(text: str, key: str, thread: str) -> dict:
    """The text a row keeps — whole up to `TEXT_CEILING`, and past it cut there WITH the mark
    saying so (#713): a bound that stays is said, never a silent slice (ADR-0024 layer 0)."""
    stored: dict = {"text": text[:TEXT_CEILING]}
    if len(text) > TEXT_CEILING:
        stored[CUT_MARK] = {"kept": TEXT_CEILING, "of": len(text)}
        log.warning("[%s] a turn of thread %s was cut when stored: kept %s of %s characters",
                    key, thread, TEXT_CEILING, len(text))
    return stored


def _said_at(at: str) -> datetime | None:
    """The moment `at` names, in UTC — or None when it names none. A time without a zone is UTC,
    the zone every stamp of this module is written in."""
    try:
        when = datetime.fromisoformat(str(at or "").strip())
    except ValueError:
        return None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def supersede(project, *, thread: str, answering: str) -> int:
    """Withdraw what the role said in `thread` as the answer to the message `answering` — the
    number of lines withdrawn. Called by a turn run AGAIN before it records its own answer (#394).

    THE ANSWER A RETRY GIVES IS THE ONE THE PERSON SEES. A turn whose worker died after it
    recorded its answer and before the engine heard back is run again, answers again — the model
    does not repeat itself word for word — and the conversation publishes the SECOND answer only.
    Kept, the first is an answer the person never read, in front of the role for every later turn
    as something it said. So it is withdrawn, the way `erase` withdraws a line: written again
    under its own key with no text — the store replaces on the key — and every reader skips a line
    with no text. Marked `superseded`, not erased: nobody deleted it; a later answer took its
    place. Only the role's lines, only in this conversation, only those naming this message.

    Best-effort and loud: a withdrawal that could not be made costs a duplicate answer in memory,
    never the answer itself."""
    thread, answering = str(thread or "").strip(), str(answering or "").strip()
    if not thread or not answering:
        return 0
    where = _where(project, members=False)
    try:
        from beeverforge.observability.metrics import MetricRecord
        from beeverforge.observability.registry import deployment_metrics_sink

        found, _full = rows(project)
        sink = deployment_metrics_sink()
        withdrawn = 0
        for row in found:
            extra = row.get("extra") or {}
            if (str(row.get("ticket", "")) != thread or str(row.get("role", "")) != "agent"
                    or str(extra.get("in_reply_to", "")) != answering
                    or not str(extra.get("text", "")).strip()):
                continue
            kept = {SUPERSEDED_MARK: True, "text": "", "in_reply_to": answering}
            if extra.get(PRODUCT_MARK):
                kept[PRODUCT_MARK] = extra[PRODUCT_MARK]
            sink.record(MetricRecord(
                project=str(row.get("project") or row.get("pk") or where.key), ticket=thread,
                ts=str(row.get("ts", "")), kind=TRANSCRIPT_KIND, role="agent",
                expires_at=row.get("expires_at"), extra=kept))
            withdrawn += 1
        return withdrawn
    except Exception as exc:  # noqa: BLE001 — never fail a reply because the log did
        log.warning("[%s] could not withdraw an earlier answer to %s in thread %s (%s)",
                    where.key, answering, thread, exc)
        return 0


def rows(project, *, limit: int = SCAN_ROWS) -> tuple[list[dict], bool]:
    """Every transcript row of a product, oldest first — its own and those its members' old
    partitions still hold — and whether any partition's window came back full.

    RAISES what the store raises; the readers below decide what an unreadable store costs them.
    ONE RULE FOR EVERY PARTITION READ: a row marked with THIS product's key is its own, wherever it
    sits; a row nobody marked is the product's only when it sits under one of its members' names,
    which is where the old code wrote it. A name that happens to equal a product key therefore
    cannot mix two clients' words in either direction (see the module's docstring). A partition
    named outright is read as it was always read — every row under it."""
    where = _where(project)
    found, full = _stored_rows(where, limit=limit)
    return opened(found, where.key), full


def _stored_rows(project, *, limit: int = SCAN_ROWS) -> tuple[list[dict], bool]:
    """`rows` as the store keeps them, sealed text and all."""
    from beeverforge.observability.query import records_of_kind

    where = _where(project)
    if not where.marked:
        got = records_of_kind(where.key, TRANSCRIPT_KIND, limit=limit)
        return list(got), len(got) >= limit
    merged: list[dict] = []
    full = False
    for name in dict.fromkeys((where.key, *where.members)):
        got = records_of_kind(name, TRANSCRIPT_KIND, limit=limit)
        full = full or len(got) >= limit
        for row in got:
            mark = (row.get("extra") or {}).get(PRODUCT_MARK)
            if mark == where.key or (not mark and name in where.members):
                merged.append(row)
    merged.sort(key=lambda r: str(r.get("ts", "")))
    return merged, full


def said_by(project, actor: str, *, besides: str = "", limit: int = 6) -> list[str]:
    """What `actor` wrote in the product's conversations other than `besides`, newest first, at
    most `limit` lines — the person's own words, never the role's nor anybody else's, read from the
    product's newest rows (`rows`). [] for no actor. RAISES what the store raises."""
    if not actor:
        return []
    found, _full = rows(project, limit=SCAN_ROWS)
    mine = [r for r in found if str(r.get("role", "")) == "person"
            and str((r.get("extra") or {}).get("actor", "")) == actor
            and str(r.get("ticket", "")) != besides and _addressed(r)]
    mine.sort(key=lambda r: str(r.get("ts", "")), reverse=True)
    return [t for t in (_text_of(r.get("extra") or {}) for r in mine) if t.strip()][:limit]


#: How many rows one page of `scan` holds. A page, not a ceiling: the scan goes on until the table
#: is read, and this is only how much of it is in memory at once.
PAGE_ROWS = 2000


def _of_this_product(where: Partition, name: str, row: dict) -> bool:
    """`rows`' one rule for a row of partition `name` (see there)."""
    if not where.marked:
        return True
    mark = (row.get("extra") or {}).get(PRODUCT_MARK)
    return mark == where.key or (not mark and name in where.members)


def scan(project, *, since: str = "", page: int = PAGE_ROWS) -> Iterator[list[dict]]:
    """EVERY transcript row of a product at or after `since` (a row's `ts`; `""` is all of them),
    oldest first within each partition, in pages of at most `page` rows. RAISES what the store
    raises, midway through if it must: a rebuild that read half the table says so and never
    reports a whole one.

    THE READ THAT HAS NO CEILING. `rows` keeps the newest `limit` rows, and a limit is a guess
    about how large a table will be: 32,000 was the recall rebuild's, and a table kept for good
    outgrows any number written here. A store that can page by a cursor (`KindScanningSink`, the
    sqlite one) is read a page at a time and so is complete at any size; one that cannot is read
    by widening `rows` until it comes back short, which is complete and costs its size."""
    where = _where(project)
    for chunk in _stored_pages(where, since=since, page=page):
        if got := opened(chunk, where.key):
            yield got


def _stored_pages(project, *, since: str, page: int) -> Iterator[list[dict]]:
    """`scan` as the store keeps it."""
    from beeverforge.observability.metrics import KindScanningSink
    from beeverforge.observability.registry import deployment_metrics_sink

    page = max(1, page)
    where = _where(project)
    sink = deployment_metrics_sink()
    if not isinstance(sink, KindScanningSink):
        limit = max(page, 4 * SCAN_ROWS)
        while True:
            every, full = _stored_rows(where, limit=limit)
            if not full:
                break
            limit *= 4
        kept = [r for r in every if str(r.get("ts", "")) >= since]
        for start in range(0, len(kept), page):
            yield kept[start:start + page]
        return
    for name in dict.fromkeys((where.key, *where.members)):
        cursor = (since, "")
        while True:
            got = sink.records_of_kind_after(name, TRANSCRIPT_KIND, after=cursor, limit=page)
            if not got:
                break
            cursor = (str(got[-1].get("ts", "")), str(got[-1].get("sk", "")))
            mine = [r for r in got if _of_this_product(where, name, r)]
            if mine:
                yield mine
            if len(got) < page:
                break


def _addressed(row: dict) -> bool:
    """Whether a row was addressed to the role — every row but one marked otherwise."""
    return (row.get("extra") or {}).get(ADDRESSED_MARK) is not False


@dataclass(frozen=True)
class Window:
    """What a budgeted read of one conversation kept, and what it left out (#713, ADR-0056): the
    turns, and how many earlier turns with how many characters the budget did not take."""

    turns: list[Turn]
    left_out_turns: int = 0
    left_out_chars: int = 0


def recent(project, *, thread: str, channel: str = "", budget: int = DEFAULT_BUDGET,
           overheard: bool = False, excluding: str = "") -> list[Turn]:
    """The turns `recent_window` keeps — see it; this is its read for a caller that does not
    name what was left out."""
    return recent_window(project, thread=thread, channel=channel, budget=budget,
                         overheard=overheard, excluding=excluding, keep_last_reply=False).turns


def recent_window(project, *, thread: str, channel: str = "", budget: int = DEFAULT_BUDGET,
                  overheard: bool = False, excluding: str = "",
                  keep_last_reply: bool = True, whole: bool = False,
                  answering: str = "", unread_raises: bool = False) -> Window:
    """The prior turns of one conversation, oldest first, newest-biased within `budget` characters.

    THE ARRIVING MESSAGE IS TAKEN OUT BEFORE THE BUDGET (#713): `excluding` is the ts it was
    recorded under. Taken out after, it took the newest slot, and the role's long reply just
    before it — the one the person asked it to translate — was dropped without a word. And the
    role's most recent reply is kept whole past the budget (`keep_last_reply`): it is what the
    next message is most likely about. What the budget leaves out is counted, for `render` to name.

    A conversation is the THREAD plus, when `channel` is given, the room's own rolling exchange
    (bare messages and the agent's proactive posts are keyed by the room — which is the chat
    add-on's to say, since #266 slice 6). The union is what makes a reply inside a fresh thread
    able to see the question the agent asked at room level a minute earlier: without it, her own
    question is the one turn she cannot remember.

    WHAT A GROUP SAID TO SOMEBODY ELSE IS LEFT OUT BY DEFAULT (#266 slice 6, ADR-0051 D14,
    decision 3): it is kept, and never added to a turn's prompt — and this is the read a prompt is
    built from, so the safe answer is the one a caller gets without asking. `overheard=True` is
    for a caller that SHOWS the conversation to the people in it (the panel's room, the thread
    row), who saw every line of it anyway.

    `project` is the registry project the conversation is held on, and what is read is its
    PRODUCT's memory — the rows of every registry project of that product, old and new; or a
    partition named outright.

    `whole` is the role's read since lot 6 (slice 1): the conversation by its key, every turn of
    it and no budget (`of_conversation`) — what a budget and a summary do with it is
    `memory/thread.py`'s to say. `answering` is the id of the message this turn answers: an
    earlier attempt's answer to it is not history, it is the reply being made again.

    Returns an empty window both when the conversation is new and when the store cannot be read —
    the two are indistinguishable to the caller ON PURPOSE, because the reply must go out either
    way. They are NOT indistinguishable in the log, which is where the difference is recoverable.
    `unread_raises` is for the caller that tells its reader so: what the store raised is raised.
    """
    if not thread and not channel:
        return Window(turns=[])
    if whole:
        try:
            return Window(turns=of_conversation(project, thread, channel=channel,
                                                overheard=overheard, excluding=excluding,
                                                excluding_answer_to=answering))
        except Exception as exc:  # noqa: BLE001
            if unread_raises:
                raise
            log.warning("[%s] could not read the whole of %s (%s)",
                        getattr(project, "name", project), thread, exc)
            return Window(turns=[])
    try:
        found, _full = rows(project, limit=SCAN_ROWS)
    except Exception as exc:  # noqa: BLE001
        if unread_raises:
            raise
        log.warning("[%s] could not read the transcript of %s (%s)",
                    getattr(project, "name", project), thread, exc)
        return Window(turns=[])

    keys = {k for k in (thread, channel) if k}
    mine = sorted((r for r in found if str(r.get("ticket", "")) in keys
                   and (overheard or _addressed(r))
                   and not (excluding and str(r.get("ts", "")) == excluding)),
                  key=lambda r: str(r.get("ts", "")))
    kept, left_turns, left_chars = _budgeted([_turn(r) for r in mine], budget,
                                             keep_last_reply=keep_last_reply)
    return Window(turns=kept, left_out_turns=left_turns, left_out_chars=left_chars)


#: How many rows one page of the whole-conversation read asks for, and the most turns of one key it
#: will read: a conversation past it is cut at its newest turns and the log says so — a bound that
#: stays is said, never a silent slice.
WHOLE_PAGE = 500
WHOLE_CEILING = 5000


def of_conversation(project, thread: str, *, channel: str = "", overheard: bool = False,
                    excluding: str = "", excluding_answer_to: str = "") -> list[Turn]:
    """EVERY turn of one conversation, oldest first, READ BY ITS KEY — the role's memory of it.

    THE 300-ROW WINDOW WAS THE LOSS (#1035). `recent_window` looks for a conversation in
    the product's newest `SCAN_ROWS` rows of ALL conversations, then cuts it to a character budget:
    a quiet conversation in a busy product lost its first turns before the budget applied. This
    asks the store for the conversation's own rows, through `TicketReadingSink` and its index on
    the ticket (`metrics_by_ticket_key`), a page at a time; a store that cannot is walked as it
    always was (`rows`, `SCAN_ROWS`), and the log says which.

    A conversation is the THREAD plus, when `channel` is given, the room's own rolling exchange
    (see `recent_window`). `excluding` is the ts of the arriving message. `excluding_answer_to` is
    the id of the message being answered: THE ROLE'S OWN ANSWER TO IT, recorded by an earlier
    attempt that did not finish (`engine.turn(again=…)`), is not something the person was told
    before this question, and read back it would be the model answering with its own answer in
    front of it. Lines said to somebody else in a room are left out unless `overheard`.

    RAISES what the store raises: the caller decides what an unreadable memory costs it."""
    keys = [k for k in dict.fromkeys((thread, channel)) if k]
    if not keys:
        return []
    found: list[dict] = []
    for key in keys:
        found.extend(_rows_of_conversation(project, key))
    mine = sorted((r for r in found
                   if (overheard or _addressed(r))
                   and not (excluding and str(r.get("ts", "")) == excluding)
                   and not (excluding_answer_to and str(r.get("role", "")) == "agent"
                            and str((r.get("extra") or {}).get("in_reply_to", ""))
                            == excluding_answer_to)),
                  key=lambda r: (str(r.get("ts", "")), str(r.get("sk", ""))))
    return [t for t in (_turn(r) for r in _once_each(mine)) if t.text]


def _once_each(found: list[dict]) -> list[dict]:
    """The rows with no key twice: a row is `<ts>#<ticket>#<role>`, and a conversation that is also
    the room's own (`thread == channel`, or a key read through two partitions) would hand a turn
    over twice."""
    seen: set[tuple] = set()
    out = []
    for row in found:
        mark = (str(row.get("ts", "")), str(row.get("ticket", "")), str(row.get("role", "")))
        if mark not in seen:
            seen.add(mark)
            out.append(row)
    return out


def _rows_of_conversation(project, ticket: str, *, kind: str = TRANSCRIPT_KIND,
                          ceiling: int | None = None, complete: bool = False) -> list[dict]:
    """Every row of `kind` under one ticket of the product's memory, oldest first, by the same rule
    as every read of it (`rows`): a row marked with this product's key is its own, wherever it
    sits; an unmarked one only under a member's name."""
    where = _where(project)
    return opened(_stored_conversation(where, ticket, kind=kind, ceiling=ceiling,
                                       complete=complete), where.key)


def _stored_conversation(project, ticket: str, *, kind: str = TRANSCRIPT_KIND,
                         ceiling: int | None = None, complete: bool = False) -> list[dict]:
    """`_rows_of_conversation` as the store keeps it: what deletes or copies needs no key to
    find its rows."""
    # `complete`: a reader that must not leave a row behind (`page`, `erase`, `move`) has no ceiling
    ceiling = (sys.maxsize if complete else WHOLE_CEILING) if ceiling is None else ceiling
    from beeverforge.observability.metrics import TicketReadingSink
    from beeverforge.observability.registry import deployment_metrics_sink

    where = _where(project)
    sink = deployment_metrics_sink()
    if not isinstance(sink, TicketReadingSink):
        if kind == TRANSCRIPT_KIND and complete:
            log.info("[%s] the store cannot read %s by its key; walking every row of the "
                     "transcript", where.key, ticket)
            return sorted((r for chunk in _stored_pages(where, since="", page=PAGE_ROWS)
                           for r in chunk
                           if str(r.get("ticket", "")) == ticket),
                          key=lambda r: str(r.get("sk", "") or r.get("ts", "")))
        log.info("[%s] the store cannot read %s by its key; walking the newest %d rows",
                 where.key, ticket, SCAN_ROWS)
        if kind == TRANSCRIPT_KIND:
            every, _full = _stored_rows(where, limit=SCAN_ROWS)
        else:
            from beeverforge.observability.query import records_of_kind

            every = []
            for name in dict.fromkeys((where.key, *where.members)):
                for row in records_of_kind(name, kind, limit=SCAN_ROWS):
                    mark = (row.get("extra") or {}).get(PRODUCT_MARK)
                    if mark == where.key or (not mark and name in where.members) \
                            or not where.marked:
                        every.append(row)
        return [r for r in every if str(r.get("ticket", "")) == ticket]
    names = tuple(dict.fromkeys((where.key, *where.members))) if where.marked else (where.key,)
    out: list[dict] = []
    for name in names:
        before, read = "", 0
        while read < ceiling:
            want = min(WHOLE_PAGE, ceiling - read)
            page = sink.records_of_ticket(name, kind, ticket, before=before, limit=want)
            for row in page:
                mark = (row.get("extra") or {}).get(PRODUCT_MARK)
                if not where.marked or mark == where.key or (not mark and name in where.members):
                    out.append(row)
            read += len(page)
            earlier = str(page[0].get("sk", "")) if page else ""
            if len(page) < want or not earlier:
                break
            if earlier == before:
                # a store that ignores the cursor hands the same page for ever: with no ceiling
                # (`complete`) that is a read that never ends
                log.warning("BEEVERFORGE_TRANSCRIPT_CURSOR_STUCK product=%s thread=%s — the store "
                            "returned the same page for its own cursor; read %d rows and stopped",
                            where.key, ticket, read)
                break
            before = earlier
        else:
            log.warning("BEEVERFORGE_TRANSCRIPT_CONVERSATION_TRUNCATED product=%s thread=%s — read "
                        "the newest %d rows of this conversation and no more", where.key, ticket,
                        ceiling)
    return out


def _text_of(extra: dict) -> str:
    """A row's text as every reader shows it — with the line saying where it was cut when it was
    stored past `TEXT_CEILING` (#713). An empty text (erased, superseded) stays empty."""
    text = str(extra.get("text", "")).strip()
    cut = extra.get(CUT_MARK)
    if text and isinstance(cut, dict):
        text += "\n" + CUT_MARKER.format(kept=int(cut.get("kept") or 0),
                                         of=int(cut.get("of") or 0))
    return text


def _took_of(extra: dict) -> float | None:
    """How long an answer took, as its row says - `None` for a row that does not (unknown)."""
    took = extra.get(TOOK_MARK)
    return float(took) if isinstance(took, (int, float)) and not isinstance(took, bool) else None


def _turn(row: dict) -> Turn:
    """One stored row as the turn it records — the one reading `recent` and `page` share."""
    extra = row.get("extra") or {}
    return Turn(role=str(row.get("role", "")) or "person",
                text=_text_of(extra),
                ts=str(row.get("ts", "")), actor=str(extra.get("actor", "")),
                id=str(extra.get("id", "") or ""),
                in_reply_to=str(extra.get("in_reply_to", "") or ""),
                kind=str(extra.get(KIND_MARK) or ANSWER),
                addressed=_addressed(row),
                attachments=tuple(extra.get("attachments") or ()),
                filed=tuple(filed_rows(extra.get(FILED_MARK))),
                performed=tuple(performed_rows(extra.get(PERFORMED_MARK))),
                took_s=_took_of(extra),
                asks=str(extra.get(ASKS_MARK) or ""),
                folds=tuple(fold_rows(extra.get(FOLDS_MARK), length=len(str(extra.get("text", ""))
                                                                        .strip()))),
                see_all=see_all_row(extra.get(SEE_ALL_MARK),
                                    length=len(str(extra.get("text", "")).strip())))


#: How many turns one PAGE of a conversation holds, for the people in it (#566): the catch-up a
#: page is handed, and each earlier page it asks for. A count of turns, not of characters: this
#: read builds no prompt, so the prompt's budget (`DEFAULT_BUDGET`) is not its bound.
PAGE_TURNS = 40


def page(project, *, thread: str, before: str = "",
         limit: int | None = None) -> tuple[list[Turn], str]:
    """One page of a conversation, for the PEOPLE IN IT: its newest `limit` turns written before
    `before`, oldest first — every line, the ones the room said to each other included (ADR-0051
    D14) — and the cursor of the page before it, `""` when this one reaches the start.

    THE PAGE'S READ, NOT THE PROMPT'S (#566). The panel's catch-up and `product_thread` read
    `recent`, which keeps the newest turns within the prompt's 6,000 characters out of the
    project's last 300 rows of every conversation: a person reopening their conversation saw its
    last few turns — two replies that carried a card filled the budget — and on a busy project an
    older conversation opened empty. This reads the conversation BY ITS KEY, a page at a time,
    through the store's `TicketReadingSink`; a store without it is walked as `erase` walks it.

    `project` is read as `recent` reads it: the PRODUCT's memory, every partition of it, by the
    same rule (`rows`). The cursor is a row's key (`sk`), unique and ordered as written. RAISES
    what the store raises: the page says "could not read", never an empty conversation."""
    if not thread:
        return [], ""
    limit = PAGE_TURNS if limit is None else limit
    from beeverforge.observability.metrics import TicketReadingSink
    from beeverforge.observability.registry import deployment_metrics_sink

    where = _where(project)
    sink = deployment_metrics_sink()
    if isinstance(sink, TicketReadingSink):
        names = tuple(dict.fromkeys((where.key, *where.members))) if where.marked else (where.key,)
        found = []
        for name in names:
            for row in sink.records_of_ticket(name, TRANSCRIPT_KIND, thread, before=before,
                                              limit=limit + 1):
                mark = (row.get("extra") or {}).get(PRODUCT_MARK)
                if not where.marked or mark == where.key or (not mark and name in where.members):
                    found.append(row)
    else:
        found = [r for r in _stored_conversation(project, thread, complete=True)
                 if not before or str(r.get("sk", "")) < before]
    found.sort(key=lambda r: str(r.get("sk", "") or r.get("ts", "")))
    more = len(found) > limit
    found = found[-limit:] if limit > 0 else []
    cursor = str(found[0].get("sk", "") or found[0].get("ts", "")) if more and found else ""
    return [_turn(r) for r in opened(found, where.key) if not unsaid(r)], cursor


#: The mark an erased line carries when a store cannot delete a conversation's rows outright, and
#: the mark of an answer a retried turn replaced (#394, `supersede`).
ERASED_MARK = "erased"
SUPERSEDED_MARK = "superseded"


def erase(project, *, thread: str) -> tuple[int, bool]:
    """Erase what was said in ONE conversation - `(lines erased, every line was within reach)`.

    A PERSON DELETED THEIR CONVERSATION (#335), and what they said in it must go, not merely leave
    their list. The rows are DELETED OUTRIGHT by the conversation's key (`TicketDeletingSink`): the
    rows never expire now, so a blanked row that waited for its expiry would stay for ever, and a
    delete that read a window of the newest rows (it read 100,000, and said so when the window was
    full) would miss the oldest lines of the conversations that matter most. The delete is
    complete at any size, and the store scrubs the bytes it frees.

    A store that cannot delete by a key is walked page by page (`scan`) and each line is written
    again under its own key with no text and the erased mark, as it always was: a write with the
    same key REPLACES the row, and every reader skips a line with no text.

    The second value is True, always: no read of a window is left to come back full."""
    thread = str(thread or "").strip()
    if not thread:
        return 0, True
    from beeverforge.observability.metrics import MetricRecord, TicketDeletingSink
    from beeverforge.observability.registry import deployment_metrics_sink

    where = _where(project)
    sink = deployment_metrics_sink()
    erased = 0
    if isinstance(sink, TicketDeletingSink):
        for name in dict.fromkeys((where.key, *where.members)):
            if not where.marked:
                erased += sink.delete_ticket(name, TRANSCRIPT_KIND, thread)
            else:
                erased += sink.delete_ticket(name, TRANSCRIPT_KIND, thread, mark=where.key,
                                             unmarked=name in where.members)
    else:
        for row in _stored_conversation(project, thread, complete=True):
            extra = row.get("extra") or {}
            if not str(extra.get("text", "")).strip():
                continue
            kept = {ERASED_MARK: True, "text": ""}
            if extra.get(PRODUCT_MARK):
                kept[PRODUCT_MARK] = extra[PRODUCT_MARK]
            sink.record(MetricRecord(
                project=str(row.get("project") or row.get("pk") or where.key), ticket=thread,
                ts=str(row.get("ts", "")), kind=TRANSCRIPT_KIND, role=str(row.get("role", "")),
                expires_at=row.get("expires_at"), extra=kept))
            erased += 1
    log.warning("ERASED %s lines of one conversation of %s (a person deleted it)", erased,
                where.key)
    return erased, True


def move(project, *, source: str, target: str) -> int:
    """Write every line said in conversation `source` again under `target`, keeping each one's
    moment, role, speaker, ids, files and marks, and return how many (#1023).

    THE FIRST HALF OF SHARING A PRIVATE CONVERSATION: nothing is erased here. A row is keyed by
    `<ts>#<ticket>#<role>`, so the copy is a new row and a retried move writes the same rows
    again. The caller erases `source` (`erase`) once the copy and everything that follows it stand.
    RAISES what the store raises: a copy that did not finish is never reported as one."""
    source, target = str(source or "").strip(), str(target or "").strip()
    if not source or not target or source == target:
        return 0
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink

    found = _rows_of_conversation(project, source, complete=True)
    sink = deployment_metrics_sink()
    where = _where(project, members=False)
    copied = 0
    for row in found:
        extra = row.get("extra") or {}
        if not str(extra.get("text", "")).strip():
            continue
        sink.record(MetricRecord(
            project=str(row.get("project") or row.get("pk") or where.key), ticket=target,
            ts=str(row.get("ts", "")), kind=TRANSCRIPT_KIND, role=str(row.get("role", "")),
            expires_at=row.get("expires_at"),
            # sealed again, with the key of the conversation they are now in
            extra=_sealed_extra(dict(extra), str(extra.get(PRODUCT_MARK) or where.key),
                                target)))
        copied += 1
    return copied


def took_part(project, *, conversation: str) -> bool:
    """Whether the role has SPOKEN in this conversation, as the product's memory holds it — the
    door's evidence, for a reply that nothing else made addressed to the role, that the role takes
    part in the conversation it replies in (#266 slice 6, ADR-0051 D14).

    A memory that cannot be read answers False, and says so in the log: the reply is then kept
    rather than turned, which costs the person a mention and never puts a stranger's words in a
    prompt."""
    if not conversation:
        return False
    try:
        found, _full = _stored_rows(project, limit=SCAN_ROWS)
    except Exception as exc:  # noqa: BLE001 — the door must answer; the reply is only kept
        log.warning("[%s] could not read whether the role spoke in %s (%s) — a reply there "
                    "without a mention is kept, not turned", getattr(project, "name", project),
                    conversation, exc)
        return False
    return any(str(r.get("ticket", "")) == conversation and str(r.get("role", "")) == "agent"
               for r in found)


def _newest_within(turns: list[Turn], budget: int, *,
                   keep_last_reply: bool = False) -> list[Turn]:
    """The tail of a conversation that fits, oldest first.

    NEWEST FIRST WHILE TRIMMING: the opposite keeps the opening of a long conversation and drops
    what was just said, which is the half that carries the thread. Shared by both readers below,
    because two budget implementations is how one of them quietly stops bounding anything.

    `keep_last_reply` keeps the role's most recent reply whole even past the budget (#713) — the
    product role's read-back; off for every other reader, whose output is as it was.
    """
    return _budgeted(turns, budget, keep_last_reply=keep_last_reply)[0]


def _budgeted(turns: list[Turn], budget: int, *,
              keep_last_reply: bool = False) -> tuple[list[Turn], int, int]:
    """`_newest_within`'s one implementation: the turns kept, and how many turns with text — and
    how many characters — the budget left out (ADR-0056: a budget names what it leaves out)."""
    # AN ERASED LINE IS NO LINE (#335): `record` never writes an empty one, so a turn with no
    # text is one a person deleted — kept by the store until its expiry, handed to nobody
    said = [t for t in turns if t.text]
    last_reply = _last_reply_at(said) if keep_last_reply else -1
    kept: list[Turn] = []
    spent, full, left_turns, left_chars = 0, False, 0, 0
    for at in range(len(said) - 1, -1, -1):
        turn = said[at]
        full = full or (spent + len(turn.text) > budget and bool(kept))
        if full and at != last_reply:
            left_turns, left_chars = left_turns + 1, left_chars + len(turn.text)
            continue
        spent += len(turn.text)
        kept.append(turn)
    return list(reversed(kept)), left_turns, left_chars


def _last_reply_at(turns: list[Turn]) -> int:
    """Where the role's most recent reply sits in `turns`, -1 when it has said nothing."""
    return next((i for i in range(len(turns) - 1, -1, -1) if turns[i].role == "agent"), -1)


def of_messages(project: str, *, budget: int = DEFAULT_BUDGET, scan=None) -> list[Turn]:
    """The tech-lead's own thread, from the store the tech-lead actually writes to (#167).

    TWO STORES, AND THE FIRST WIRING READ THE WRONG ONE. `recent()` above reads the observability
    records the product channel writes; the tech-lead's turns go to `memory.messages` through
    `catalog._remember` — the same rows the panel paints. Reading the first for the second is why
    the live floor answered with an empty thread while sixty-four rows sat in the store, and no
    unit guard could see it: they stubbed the reader.

    `told` is a person, `said` is the factory. Anything else in that store — questions with
    tokens, recorded answers — is machinery, not conversation.
    """
    from beeverforge.memory import messages

    # `scan` IS THE STORE'S OWN TEST SEAM, taken rather than invented: a reader with a private
    # way in is a reader whose guards can pass against a store nobody uses — which is exactly how
    # the first version of this shipped reading the wrong one.
    rows = [m for m in messages.read(project, scan=scan)
            if m.kind in (messages.TOLD, messages.SAID)]
    return _newest_within(
        [Turn(role="person" if m.kind == messages.TOLD else "agent",
              text=(m.text or "").strip(), ts=m.ts, actor="") for m in rows],
        budget)


def forget_project(project: str, *, table_name: str | None = None,
                   region: str | None = None) -> int:
    """Delete every recorded turn of one client. Returns how many rows went.

    THE RIGHT TO BE FORGOTTEN IS NOT A FEATURE, IT IS AN OBLIGATION, and it has to exist before
    the first client conversation rather than after the first request for one. The partition key
    IS the client (`pk=<project>`), which is what makes this a bounded delete rather than a hunt
    through a shared table.

    Only `kind="message"` rows go. The platform's operational memory for that project — what the
    tech-lead learned, what jobs ran — is a different thing from what a person said in a channel,
    and conflating them would either under-delete (a promise broken) or over-delete (an agent
    lobotomised by a privacy request).

    IT DELETES THROUGH THE SINK THAT RECORDED, and until recently it did not. Writing went through
    the configured sink; deleting reached for DynamoDB by hand — so a deployment running anything
    else (the OSS compose file says `BEEVERFORGE_METRICS_SINK=sqlite` out loud) recorded a
    client's words
    and could not delete them. The obligation held on the vendor we happen to pay for, which is
    the core following our own deployment rather than the other way round.

    A SINK THAT CANNOT DELETE STILL RAISES, and must. Returning 0 for it would tell an operator
    answering a deletion request in good faith that it is done, about data that is still there.
    """
    sink = _sink_for(table_name=table_name, region=region)
    if not isinstance(sink, ForgettingSink):
        raise NotImplementedError(
            f"cannot forget {project!r}: this deployment's conversation store "
            f"({type(sink).__name__}) does not implement deletion. The turns WERE recorded "
            f"through the configured sink and are still there — nothing was deleted, and nothing "
            f"may be reported as deleted."
        )
    gone = sink.forget(project, kind=TRANSCRIPT_KIND)
    log.warning("FORGOT %s conversation rows for project %s (deletion request)", gone, project)
    return gone


def forget(project, *, table_name: str | None = None, region: str | None = None) -> int:
    """Delete every recorded turn of a PRODUCT: its own partition, and every member's old one.

    THE DELETION FOLLOWS THE KEY (ADR-0051 *Consequences*). Once memory is the product's, a
    request to forget one registry project's conversations is a request about the product's —
    every registry project of it shares them — and the rows written before the move are still
    under each member's name. A deletion that left those would report as done a request whose data
    is still there, so it deletes them too, one partition at a time through `forget_project`, and
    the count is the sum. The CLI names the members BEFORE it asks (`partition().members`).

    REFUSED, NOTHING DELETED, when somebody else writes under one of those partitions
    (`Partition.shadowed`): a deletion by partition cannot tell their rows from these, and a
    deletion request must never take another client's words with it."""
    where = _where(project)
    if where.shadowed:
        raise ValueError(
            f"cannot forget {where.key!r} by partition: {', '.join(where.shadowed)} "
            f"{'is' if len(where.shadowed) == 1 else 'are'} also written under by another "
            f"project or product, and a deletion here would take their conversations too. "
            f"Rename the registry project that collides, then ask again — nothing was deleted.")
    gone = 0
    for name in dict.fromkeys((where.key, *where.members)):
        gone += forget_project(name, table_name=table_name, region=region)
    return gone


def _sink_for(*, table_name: str | None = None, region: str | None = None):
    """The store this deployment records conversations in.

    `table_name`/`region` point the configured sink at a specific table — the two arguments this
    function has always taken, and how an operator aims the deletion. Without them the answer is
    whatever the deployment writes through, which is the whole point: the store that recorded is
    the store that must delete.
    """
    if table_name:
        # REGISTRY-SHAPED, like every other way of reaching a sink: the CONFIGURED kind, pointed
        # at the named table — the vendor's kind is not spelled here, and a deployment whose sink
        # cannot hold a table (or declares none) is refused by name rather than handed a class the
        # core no longer imports.
        from beeverforge.observability.registry import configured_metrics_sink

        return configured_metrics_sink(table=table_name, region=region)
    from beeverforge.observability.registry import deployment_metrics_sink

    return deployment_metrics_sink()


def render(turns: list[Turn], *, agent_name: str = "", heading: str = "",
           you: str = "", somebody: str = "", stamp=None,
           left_out: tuple[int, int] = (0, 0), platform: tuple[str, ...] = ()) -> str:
    """The prompt block, or "" when there is nothing to say.

    Deliberately plain text with no instructions in it: this is EVIDENCE of what was said, and a
    block that also tells the model what to do invites it to follow words a client typed. The
    surrounding prompt gives the orders; this gives the facts.

    THE LABELS ARE THE CALLER'S (#167). They were welded Portuguese, which is right for the
    product role talking to a pt-BR client and wrong for the tech-lead's prompt, whose whole
    surface is English by design. Defaults are English — the system's language — and the product
    channel passes its own.

    `stamp` turns a line's `ts` into when it was said (`product/clock.py::stamp`), printed before
    it: a conversation picked up after five days reads as five days apart, not as one sitting. A
    caller that hands none gets the lines as they always were.

    `left_out` is `(turns, characters)` the budget left out of this block (`Window`, #713): when
    it names any, one line right under the heading says so (ADR-0056) — evidence, not an order.
    """
    if not turns:
        return ""
    lines = render_lines(turns, agent_name=agent_name, you=you, somebody=somebody, stamp=stamp,
                         platform=platform)
    return (heading or "## The conversation so far (oldest first)") + "\n" + "\n".join(
        _left_out_lines(len(lines), left_out) + lines)


def render_lines(turns: list[Turn], *, agent_name: str = "", you: str = "", somebody: str = "",
                 stamp=None, platform: tuple[str, ...] = ()) -> list[str]:
    """One line per turn, as `render` prints them: when, who, what. The one place a turn becomes
    a line, so a block that wraps them (the summary's, `memory/thread.py`) prints them the same.

    A LINE THAT RECORDS WHAT A YES PERFORMED is the PLATFORM's, never the role's (the sandbox
    check of 2026-12-12): `platform` is `(who, written, not written, unchanged)` in the reader's
    language, and such a line is said by `who`, each card's outcome first — "[#27 written; #28 not
    written (why); REQ-0007 unchanged]" — then the sentence. Read as the role's own words, "Feito:
    2 de 2" was retracted at the next turn; and a yes that found its act already done is
    `unchanged`, never `written` (the review of the fix)."""
    me = agent_name or you or "you"
    other = somebody or "somebody"
    who, written, unwritten, unchanged = (
        tuple(platform) if len(tuple(platform)) == 4
        else ("the platform", "written", "not written", "unchanged"))

    def when(t: Turn) -> str:
        said = stamp(t.ts) if stamp else ""
        return f"[{said}] " if said else ""

    def outcome(t: Turn) -> str:
        # ON THE FIRST LINE, before the sentence: a reply of several lines still says, where it
        # starts, which card was written and which was not
        rows = [f"{r.get('card') or r.get('act') or '-'} "
                + (written if r.get("written") else unchanged if r.get("unchanged")
                   else f"{unwritten} ({r.get('said') or '-'})")
                for r in getattr(t, "performed", ())]
        return " [" + "; ".join(rows) + "]" if rows else ""

    # A TURN OF ANOTHER SHAPE — one read before the field, a caller's own — performed nothing
    return [f"{when(t)}{who}{outcome(t)}: {t.text}"
            if t.role == "agent" and getattr(t, "performed", ()) else
            f"{when(t)}{me}: {t.text}" if t.role == "agent" else
            f"{when(t)}{t.actor or other}: {t.text}" for t in turns]


def _left_out_lines(kept: int, left_out: tuple[int, int]) -> list[str]:
    """The one line naming what the budget left out (ADR-0056, #713) — `kept` turns of all it
    read — or none when it left none."""
    turns, chars = left_out
    return [LEFT_OUT_LINE.format(kept=kept, of=kept + turns, turns=turns, chars=chars)
            ] if turns else []
