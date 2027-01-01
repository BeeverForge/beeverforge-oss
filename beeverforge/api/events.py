"""One typed event, for every stream the API pushes (#679, slice a).

Four streams carry frames today, each in a shape of its own: the floor's socket (`/api/stream`), the
product chat's socket (`/api/product/stream`), the durable jobs' state (`/api/temporal/stream`) and
one run's log (`/api/jobs/{project}/{issue}/stream`). A screen of one's own had to read another
screen's code to learn any of them. This module describes them ONCE:

  · an ENVELOPE — `kind`, `id`, `at`, `project`, `product` when one applies, and `data`;
  · a DATA MODEL PER KIND, which is what each stream's frame of that kind carries today.

`from_frame` maps a frame of today's streams onto the envelope, and `validate` reads an envelope as
its kind's model. The description is committed beside the OpenAPI one, generated, never edited:

    python -m beeverforge.api.events

writes `docs/reference/events.schema.json` again, and a test fails when it is apart from these.

A DESCRIPTION, NOT YET A STREAM. Nothing sends this envelope today: the four streams send their
frames as they always did, and this module is what a stream that sends the envelope will be built
on. Its test reads the emitters' code: a kind, or a key written in a socket's or the temporal
stream's frame, in a dict that frame spreads, or in a turn or what waits, that is not named here
fails it.

THE KINDS ARE ONE NAMESPACE. A frame's `kind` names what it says, not which stream said it: the two
sockets' `hello` and `bye` are one kind each, and the two event streams' `ended` is one kind. The
temporal stream's unnamed frame is `jobs`, and a run's journal line is `log` — whose own `kind`
(`state`, `review`…) stays in `data`, where it always was.

`product` IS THE CONVERSATION'S, OR WHAT AN ANSWER WAS ABOUT. The kinds a product chat
subscription emits (`PRODUCT_KINDS`) are about one product's conversation, and always carry its
key (`product_key`). `ack` and `refused` (`ANSWER_KINDS`) answer what the page sent on the socket,
and carry the product only when what they answer was about one: an `ack` of a message sent into
the subscribed conversation, a `refused` of a conversation of a product the credential may read.
Before any subscription — "open a conversation before writing in it", "there is no product role
to talk to" — there is no product to name, and none is named. Every other kind carries none.

THE DATA MODELS FOLLOW `read_models`' FIRST RULE: each allows what it does not name, so a key a
producer adds tomorrow reaches a reader as it does today. A field a producer always writes is
required; one it writes only sometimes is optional.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, get_args

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter

from beeverforge.api.read_models import EngineJob, MessagesRead, Number, ProjectRow
from beeverforge.observability.events import EventKind

#: What the published schema says it is. NOT the module's first line, which names the card it
#: came from: the schema is read by whoever builds a front end of their own, who cannot open the
#: tracker a card id points to (`tests/test_no_card_id_reaches_a_stranger.py`).
DESCRIPTION = "One typed event, for every stream the API pushes."

#: Where the description is committed, from the repository's root — beside `openapi.json`.
COMMITTED = Path("docs") / "reference" / "events.schema.json"

#: What writes it again — said by the test that finds it stale.
COMMAND = "python -m beeverforge.api.events"

#: The SSE event name a stream ends on; every other SSE frame is unnamed.
ENDED = "ended"

#: Every kind, in the order the description lists them.
Kind = Literal["hello", "update", "bye", "subscribed", "history", "earlier", "said", "reply",
               "reply_partial", "status", "staged", "presence", "ack", "refused", "resync",
               "jobs", "log", "ended"]
KINDS: tuple[str, ...] = get_args(Kind)

#: The kinds that answer what a page sent on the product chat's socket, and carry the `product`
#: it was about only when it was about one — the socket's own frame names it (#1088).
ANSWER_KINDS = ("ack", "refused")

#: The kinds that are about one product's conversation, and so carry its `product`.
PRODUCT_KINDS = ("subscribed", "history", "earlier", "said", "reply", "reply_partial", "status",
                 "staged", "presence", "resync")

#: Which kinds each of today's streams emits. A socket's frame names its kind; an event stream's
#: does not, so its unnamed frame is the first kind here and its named `ended` event the second.
STREAMS: dict[str, tuple[str, ...]] = {
    "/api/stream": ("hello", "update", "bye", "refused"),
    "/api/product/stream": ("hello", "subscribed", "history", "earlier", "said", "reply",
                            "reply_partial", "status", "staged", "presence", "ack", "refused",
                            "resync", "bye"),
    "/api/temporal/stream": ("jobs", ENDED),
    "/api/jobs/{project}/{issue}/stream": ("log", ENDED),
}

#: The streams whose frames are server-sent events, and so carry no `kind` of their own.
_EVENT_STREAMS = ("/api/temporal/stream", "/api/jobs/{project}/{issue}/stream")


class EventData(BaseModel):
    """What one kind of event carries: its named fields, and whatever else it carries."""

    model_config = ConfigDict(extra="allow")


class ConversationData(EventData):
    """A frame of the product chat's socket about one conversation: `conversation` is its key
    (#239)."""

    conversation: str


class AnswerData(EventData):
    """An answer to what the page sent: `conversation` is the key of the conversation it was about,
    absent when it was about none - before any subscription."""

    conversation: str | None = None


# ── a stream's own life ─────────────────────────────────────────────────────────────────────────

class HelloData(EventData):
    """A socket opened. The floor's says how often it re-reads (`tick`, seconds); the chat's says
    nothing more. A confined caller's hello carries `confined_to`, its projects sorted."""

    tick: Number | None = None
    confined_to: list[str] | None = None


# The gate's answer since #208; `login` since #33. Ids stay in comments: a docstring here is a
# published description.
class EndedData(EventData):
    """Why a stream stopped: the gate's answer to the credential it was opened with — `why` and
    `status`, beside the refusal's own body. Every refusal says `detail`; a 401 from a provider
    with a login page also names it (`login`), so the page can send the browser there."""

    why: Literal["signed_out", "not_allowed", "unavailable"]
    status: int
    detail: str
    login: str | None = None


class ByeData(EventData):
    """A socket is closing. `ended` is there when the credential stopped opening it; without it,
    `reason` is what broke."""

    reason: str
    ended: EndedData | None = None


# ── the floor ───────────────────────────────────────────────────────────────────────────────────

class UpdateData(EventData):
    """What changed for the project the floor's socket follows — only the sections that changed.
    A section the store could not read is `null`, never empty. `projects` is what `/api/projects`
    answers, and `chat` what `/api/messages/{project}` answers."""

    projects: list[ProjectRow] | None = None
    chat: MessagesRead | None = None


# `ui_base` and `ui_hint` since #183.
class JobsData(EventData):
    """The durable jobs' state (`/api/temporal/stream`). `jobs` is ALWAYS sent, and is `null` when
    the engine could not be read — never `[]`, which is an engine that answered with nothing.
    A connected frame says where the engine's UI is (`ui_base`), and the sentence that stands in
    for the link when nobody said (`ui_hint`, `""` when `ui_base` is known)."""

    connected: bool
    jobs: list[EngineJob] | None
    address: str | None = None
    ui_base: str | None = None
    ui_hint: str | None = None
    error: str | None = None
    intake: dict[str, Any] | None = None
    build: dict[str, Any] | None = None
    #: the projects a confined caller's jobs and schedules are cut to, sorted; absent for an
    #: unconfined caller
    confined_to: list[str] | None = None


class LogData(EventData):
    """One line of a run's log, as the journal wrote it (`observability.events.JobEvent`)."""

    ts: str
    job_id: str
    ticket_id: str
    correlation_id: str = ""
    kind: EventKind
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


# ── the product chat ────────────────────────────────────────────────────────────────────────────

class Filed(EventData):
    """One document a turn filed into the product's documents (K3): `id` is the document's id as
    the Documents rows give it, `name` the title the person agreed to, `cards` the cards the filing
    was cited on (empty when none)."""

    id: str
    name: str
    cards: list[str]


class Fold(EventData):
    """Where one proposal appended whole lies in a reply's text, in the units a page counts
    (UTF-16 code units): `text[start:end]` is the proposal's own words, and the counts say what is
    inside it without reading it."""

    title: str
    start: int
    end: int
    terms: int
    out: int
    decided: int


class SeeAllPart(EventData):
    """One part of the whole a page opens under a short text: `kind` (`rules`, `out`, `decided`,
    `cards`, or `text` for a whole text said as it is), its heading in the person's language, its
    lines, and the words of a `text` part."""

    kind: str
    title: str
    items: list[str]
    text: str


class SeeAll(EventData):
    """THE WHOLE BEHIND A SHORT TEXT, one click away: `label` is the quiet line the page draws
    ("See everything · 12 rules"), `parts` what it opens. `line_start`/`line_end` say where the
    plain line that names the same step lies in `text` (UTF-16 code units, `-1` when none): a page
    that draws the control leaves that line out."""

    label: str
    parts: list[SeeAllPart]
    line_start: int
    line_end: int


class Performed(EventData):
    """One act a person's yes performed, as the platform records it: the act, what it was on (the
    card as the board spells it, a requirement as `REQ-NNNN`, or ""), whether it was written now,
    whether it was found UNCHANGED — already so, or waiting for the code, with nothing new written
    — and the sentence the platform said for it. Neither `written` nor `unchanged` is a refusal."""

    act: str
    card: str
    written: bool
    unchanged: bool = False
    said: str
    #: the person whose yes it was; "" on a row recorded without it
    by: str = ""


class Turn(EventData):
    """One turn of a conversation, as the transcript keeps it. `id` and `in_reply_to` are `""` for
    a turn recorded without them; `attachments` is there only when the turn carried files. An entry
    marked `waiting` is not in the transcript yet: a message that was taken and whose turn has not
    begun."""

    role: str
    actor: str
    text: str
    ts: str
    id: str
    in_reply_to: str
    mine: bool
    overheard: bool
    attachments: list[dict[str, Any]] | None = None
    #: How long the role's answer took, in seconds: from the person's message to the written reply
    #: (#1017). `null` for a line that is not an answer and for one written before it was
    #: measured - unknown, never zero.
    took_s: float | None
    #: What the turn filed into the product's documents (K3); there only when it filed any.
    filed: list[Filed] | None = None
    #: What a person's yes performed, card by card, when this turn is the platform's record of it;
    #: there only when it performed any.
    performed: list[Performed] | None = None
    #: Where the proposals appended whole to this answer lie in its text; there only when it has
    #: any, so a row without them is as it always was.
    folds: list[Fold] | None = None
    #: The whole behind this answer's short text, one click away; there only when it has one.
    see_all: SeeAll | None = None
    #: `true` on a message that was taken and whose turn has not begun; absent on a recorded turn.
    #: Its `id` is the one its `said` frame carried, `ts` is `""`, and a long `text` is only its
    #: beginning. Messages of one speaker answered in one turn are recorded as one line under the
    #: last one's `id`, so the others' ids are not in a later history.
    waiting: bool | None = None
    #: The token of the proposal that waits for this reader's answer, on the one turn that asked
    #: about it: the same as `staged.token`. There on no other turn, nor once it was answered,
    #: replaced or lapsed, nor when the turn did not record what it asked.
    asked: str | None = None


class Relations(EventData):
    """What a proposed requirement replaces, and the areas it says it touches."""

    supersedes: list[int]
    affects: list[str]


class Related(EventData):
    """A requirement the proposal relies on, narrows, repeats or reverses, in the record's words."""

    number: int | None
    kind: str
    text: str


class Proposal(EventData):
    """THE WHOLE REQUIREMENT behind a short proposal, so a page can draw its card: the title,
    every criterion in the record's words, the open questions, the summary the person was shown,
    the language the record is written in and its relations."""

    title: str
    criteria: list[str]
    questions: list[str]
    summary: list[str]
    record_language: str
    relations: Relations
    related: list[Related]


class BatchItem(EventData):
    """One decision of a batch: the card as the board spells it, the line the person reads, the
    cards it waits for, the card a close favours and the person's reason."""

    card: str
    decision: str
    waits: list[str]
    in_favour_of: str
    reason: str


class Batch(EventData):
    """SEVERAL DECISIONS OF ONE KIND behind one question, confirmed by one yes: the act (`waits`,
    `close`), every card and its decision, and the cards past `limit` that come after it."""

    kind: str
    items: list[BatchItem]
    more: list[str]
    limit: int


class Buttons(EventData):
    """The proposal's token, and the words of its two buttons."""

    token: str
    approve: str
    reject: str


class Staged(Buttons):
    """What waits for the person's answer in this conversation: the proposal's token, and the
    words of its two buttons. `proposal` is the requirement a draft stages, whole — `null` for a
    proposal that is not one (a defect, a fact, a card), so a page reloaded draws the card again."""

    proposal: Proposal | None = None
    #: every decision a batch stages for one yes — `null` for any other proposal
    batch: Batch | None = None


class ConfirmationOptions(Buttons):
    """A proposal's confirmation, including the sentence for an answer typed without buttons."""

    typed: str


class Audience(EventData):
    """WHO WILL READ A CONVERSATION, read before a person writes: what
    `product.shared.audience` says. `audience` is `project`, `owner` or `unknown`; `kind` is
    `room`, `shared` or `private`; `readers` is one plain sentence for the page's header; the
    rest only for a shared conversation."""

    audience: str
    kind: str
    readers: str
    name: str | None = None
    shared_by: str | None = None
    shared_at: str | None = None


class SubscribedData(ConversationData):
    """The socket follows a conversation now: the room, or one of the person's own. Its own
    `kind` is `subscribed`; who reads the conversation is `audience`, nested."""

    project: str
    private: bool
    room: bool
    session: str
    audience: Audience


class HistoryData(ConversationData):
    """The conversation's recent turns, handed on (re)subscribing, and after them the messages
    taken and not begun, marked `waiting`. `staged` is what waits for the person's answer, `null`
    when nothing does; `earlier` is the cursor of the page before them, `""` when these are all of
    it."""

    turns: list[Turn]
    staged: Staged | None
    earlier: str


class EarlierData(ConversationData):
    """The page of turns before the one shown, as the page asked."""

    turns: list[Turn]
    earlier: str


class SaidData(ConversationData):
    """A person said something in the conversation."""

    seq: int
    id: str
    text: str
    speaker: str
    mine: bool
    overheard: bool
    attachments: list[dict[str, Any]] | None = None


class ReplyData(ConversationData):
    """The role answered. `options` is its proposal's confirmation, or `null` without one;
    `proposal` is the requirement it stages, whole, or `null`."""

    seq: int
    id: str
    text: str
    type: str
    in_reply_to: str
    options: ConfirmationOptions | None
    proposal: Proposal | None
    #: Every decision of a batch behind its one question; `null` for any other answer.
    batch: Batch | None
    final: bool
    #: How long this answer took, in seconds, from the person's message to the written reply
    #: (#1017); `null` when it was not measured. The page shows it on hover.
    took_s: float | None
    #: What this answer filed into the product's documents (K3); `[]` when it filed nothing.
    filed: list[Filed]
    #: What the person's yes this answer settled performed, card by card; `[]` when it performed
    #: nothing.
    performed: list[Performed]
    #: Where the proposals appended whole lie in `text`; there only when the answer has any.
    folds: list[Fold] | None = None
    #: The whole behind the answer's short text, one click away; there only when it has one.
    see_all: SeeAll | None = None


class ReplyPartialData(EventData):
    """The role is writing its answer: `text` is what it has written so far, WHOLE — not a
    fragment, so a frame lost is made up for by the next — for the conversation's message `turn`
    (the id of the message being answered, the `in_reply_to` its `reply` will carry). `n` only
    grows. The `reply` that follows is the answer, and replaces this; a page that ignores these
    shows the answer when it arrives."""

    conversation: str
    turn: str
    text: str
    n: int


class StatusData(EventData):
    """ONE plain line, in the person's language, of what the role is doing for the message `turn`:
    reading the requirements, looking at the board, writing — or that a message of the person's
    waits behind the answer in progress. The page replaces it in place; `text` is empty when the
    line goes. Never a path, a tool or a person."""

    conversation: str
    turn: str
    text: str


class StagedData(ConversationData):
    """What waits for the person's answer changed; `null` when nothing does any more."""

    staged: Staged | None


class PresenceData(ConversationData):
    """What the role is doing, as this person may see it: `ahead` is how many turns come before
    theirs, `stage` what it is doing while it thinks."""

    state: Literal["idle", "thinking", "answering", "offline"]
    ahead: int
    stage: str | None = None


class AckData(AnswerData):
    """What became of a message the page sent, by the id the page gave it."""

    id: str
    ok: bool
    text: str
    state: str | None = None
    ahead: int | None = None


class RefusedData(AnswerData):
    """What the page asked was refused, and why."""

    why: str
    id: str | None = None


class ResyncData(ConversationData):
    """The socket fell behind: read the conversation again from the transcript."""


# ── the envelope ────────────────────────────────────────────────────────────────────────────────

class Envelope(BaseModel):
    """One event, from any stream. `id` names it within its stream; `at` is when it was sent;
    `project` is the project it is about, when there is one; `product` is the product's key, for
    the kinds in `PRODUCT_KINDS`, and for an answer (`ack`, `refused`) about one."""

    kind: Kind
    id: str = Field(min_length=1)
    at: AwareDatetime
    project: str | None = None
    product: str | None = None
    data: EventData


class _Unowned(Envelope):
    """A kind no product owns: `product` is absent or null."""

    product: None = None


class _Owned(Envelope):
    """A kind a product's conversation emits: `product` is its key."""

    product: str = Field(min_length=1)


class _Answer(Envelope):
    """An answer to what the page sent: `product` is the key of the product it was about, absent
    or null when it was about none."""

    product: str | None = Field(default=None, min_length=1)


class HelloEvent(_Unowned):
    kind: Literal["hello"]
    data: HelloData


class UpdateEvent(_Unowned):
    kind: Literal["update"]
    data: UpdateData


class ByeEvent(_Unowned):
    kind: Literal["bye"]
    data: ByeData


class SubscribedEvent(_Owned):
    kind: Literal["subscribed"]
    data: SubscribedData


class HistoryEvent(_Owned):
    kind: Literal["history"]
    data: HistoryData


class EarlierEvent(_Owned):
    kind: Literal["earlier"]
    data: EarlierData


class SaidEvent(_Owned):
    kind: Literal["said"]
    data: SaidData


class ReplyEvent(_Owned):
    kind: Literal["reply"]
    data: ReplyData


class ReplyPartialEvent(_Owned):
    kind: Literal["reply_partial"]
    data: ReplyPartialData


class StatusEvent(_Owned):
    kind: Literal["status"]
    data: StatusData


class StagedEvent(_Owned):
    kind: Literal["staged"]
    data: StagedData


class PresenceEvent(_Owned):
    kind: Literal["presence"]
    data: PresenceData


class AckEvent(_Answer):
    kind: Literal["ack"]
    data: AckData


class RefusedEvent(_Answer):
    kind: Literal["refused"]
    data: RefusedData


class ResyncEvent(_Owned):
    kind: Literal["resync"]
    data: ResyncData


class JobsEvent(_Unowned):
    kind: Literal["jobs"]
    data: JobsData


class LogEvent(_Unowned):
    kind: Literal["log"]
    data: LogData


class EndedEvent(_Unowned):
    kind: Literal["ended"]
    data: EndedData


#: Any event, read by its `kind`.
Event = Annotated[
    HelloEvent | UpdateEvent | ByeEvent | SubscribedEvent | HistoryEvent | EarlierEvent
    | SaidEvent | ReplyEvent | ReplyPartialEvent | StatusEvent | StagedEvent | PresenceEvent
    | AckEvent | RefusedEvent
    | ResyncEvent | JobsEvent | LogEvent | EndedEvent,
    Field(discriminator="kind")]

_EVENT: TypeAdapter[Any] = TypeAdapter(Event)

#: Each kind's data model, by kind.
DATA_MODELS: dict[str, type[EventData]] = {
    "hello": HelloData, "update": UpdateData, "bye": ByeData, "subscribed": SubscribedData,
    "history": HistoryData, "earlier": EarlierData, "said": SaidData, "reply": ReplyData,
    "reply_partial": ReplyPartialData, "status": StatusData, "staged": StagedData,
    "presence": PresenceData, "ack": AckData, "refused": RefusedData,
    "resync": ResyncData, "jobs": JobsData, "log": LogData, "ended": EndedData,
}


def from_frame(stream: str, frame: dict, *, id: str, at: str | datetime,
               event: str | None = None, project: str | None = None,
               product: str | None = None) -> dict:
    """`frame`, as one of today's `stream`s sends it, on the envelope.

    A socket's frame names its kind and loses it to the envelope. An event stream's names none:
    it is the stream's own kind, or `ended` when the SSE `event` was. The floor's `update` carries
    its `project` on the envelope, and an answer (`ack`, `refused`) the `product` it names.
    Otherwise `product` is written only when given — a kind it does not apply to leaves it
    absent, and `validate` refuses one that names it.

    Raises `ValueError` for a stream that is not one of today's, or a kind it does not emit."""
    kinds = STREAMS.get(stream)
    if kinds is None:
        raise ValueError(f"{stream!r} is not a stream the API pushes ({', '.join(STREAMS)})")
    data = dict(frame)
    if stream in _EVENT_STREAMS:
        kind = ENDED if event == ENDED else kinds[0]
    else:
        kind = str(data.pop("kind", ""))
    if kind not in kinds:
        raise ValueError(f"{stream} does not emit a {kind!r} frame (it emits {', '.join(kinds)})")
    if kind == "update" and "project" in data:
        project = data.pop("project")
    if kind in ANSWER_KINDS and "product" in data:
        product = data.pop("product")
    out: dict[str, Any] = {"kind": kind, "id": id,
                           "at": at.isoformat() if isinstance(at, datetime) else at,
                           "project": project, "data": data}
    if product is not None:
        out["product"] = product
    return out


def validate(envelope: dict) -> Any:
    """`envelope` as its kind's typed event. Raises `pydantic.ValidationError` when it does not fit
    — an unknown kind, data its kind's model refuses, or a `product` where the kind has none or
    none where it must."""
    return _EVENT.validate_python(envelope)


def schema() -> dict:
    """The JSON Schema of an event: one of the kinds, read by `kind`, with the envelope beside."""
    described = _EVENT.json_schema(ref_template="#/$defs/{model}")
    envelope = Envelope.model_json_schema(ref_template="#/$defs/{model}")
    defs = {**described.pop("$defs", {}), **envelope.pop("$defs", {}), "Envelope": envelope}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "BeeverForge event",
        "description": DESCRIPTION,
        **described,
        "$defs": dict(sorted(defs.items())),
    }


def render() -> str:
    """`schema()` as the committed file holds it."""
    return json.dumps(schema(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Write the schema to the path given, or to `COMMITTED` under the current directory."""
    args = sys.argv[1:] if argv is None else argv
    target = Path(args[0]) if args else COMMITTED
    try:
        target.write_text(render(), encoding="utf-8")
    except OSError as exc:
        print(f"could not write {target}: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
