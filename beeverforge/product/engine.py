"""The product role's ONE turn engine: a message in, the replies it earns out (#266 slice 2).

THREE DOORS DRIFTED APART, AND THIS IS WHAT THEY BECAME (ADR-0051 D12). Until 2026-09-24 the
product conversation had four partial copies. `product/channel.py::handle` held the whole of it —
settle, fourteen typed intents, the intake, the gestures, the staged draft — and was called only
by the external Slack add-on. The panel reached `activities._product_draft` through `product_ask`,
which answered and drafted and never settled, so a typed "sim" there confirmed nothing.
`activities._product_conversation`, behind `product_say`, settled and answered and never drafted,
and nothing called it. And `catalog._say_as_an_intent` routed four read-only intents a third way.
Everything those held is here now, in one place, and every surface reaches it the same way:
through the one door (`product/door.py`, #266 slice 3) onto its conversation, whose turns the
worker takes one at a time (`runtime/temporal/conversation.py`) — the panel's row, the CLI and the
chat adapter that `channel.handle` still is alike.

WHAT A TURN IS (ADR-0061). `turn` takes one message (`Exchange`), records it, hands it to the
conversation's session (`roles/session.py`), and records and returns what was said, with the Stop,
the cost and the view of the product looked after around it.

ONE WAY OUT (ADR-0051 D13). The engine never calls a channel, and the one callback it takes is not
a way out: `turn(..., progress=)` hears WHAT the turn is doing while it works ("lendo o quadro"),
never anything it says (#395, `product/progress.py`) — presence for a surface that can show it in
place, not a reply, never recorded, never read back to the model. A receipt —
"I am on it" — is a `Reply` of its own kind; a question with buttons is a `Reply` carrying a
`Confirmation`, which each transport renders its own way (ADR-0038 D2): buttons where it has them,
the sentence alone where it has not. What a person says is recorded in the transcript on arrival,
and what the role says is recorded before it is returned — a reply memory has, whatever becomes of
it on the way out (the lesson of ADR-0024's audit).

EVERY MESSAGE HAS A PERSON BEHIND IT, AND EACH PERSON THEIR OWN (#266 slice 4). The speaker is a
person of the product with a role in it — client, product admin or engineer (`product/speaker.py`)
— and the role's answer is told which. What a turn stages is staged for that person in that
conversation (`staging.key_for`), so a second person's request in a room no longer displaces the
first's draft; a yes confirms only the speaker's own proposal unless the product lets an admin
accept on the requester's behalf (`confirm.not_theirs`); and a decision the role asked of one
person is closed only by that person, where it was asked. `in_reply_to` is kept in the transcript:
the person's turn records what it replies to, and the role's turn the message it answers.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from beeverforge.contracts.refs import ref_label
from beeverforge.observability import limits
from beeverforge.product import progress as _progress
from beeverforge.product.confirm import receipt
from beeverforge.product.language import held_in, recorded
from beeverforge.product.staging import (
    key_for,
)
from beeverforge.product.voice import engine_said

log = logging.getLogger("beeverforge.product.engine")

#: The most characters of what a person dictates that the platform records (a decision, the reason
#: of a drop or a close, the text of a card's correction). A longer text is refused before any
#: confirmation, never shortened: the person would be shown, and would approve, words that are not
#: the ones that get written.
DICTATED_LIMIT = 4000


# ── the contract: a message in, replies out ─────────────────────────────────────────────────────

class Confirmation(BaseModel):
    """The two answers a staged proposal can be given, as options a transport may render.

    `token` names what was SHOWN — the proposal's key and fingerprint (`staging.proposal_token`) —
    so a click answers that proposal and never its replacement. `typed` is the sentence that says
    a typed answer works too: a click only reaches the worker where the transport's buttons are
    wired, and a proposal that waits for a click that cannot arrive waits for ever
    (`channel.deliver` puts it beside the buttons)."""

    model_config = ConfigDict(frozen=True)

    token: str
    approve: str
    reject: str
    typed: str


class Relation(BaseModel):
    """A requirement a proposal relies on, narrows, repeats or reverses, with the record's whole
    explanation of it — what the chat says in one line (`voice.relations_block`)."""

    model_config = ConfigDict(frozen=True)

    number: int | None = None
    kind: str = "contradicts"
    text: str = ""


class Proposal(BaseModel):
    """A staged requirement, WHOLE, as a page may show it collapsed (ADR-0047, amended 2026-12-09).

    The message that proposes it is short; this is what is never short. Every criterion, in the
    record's words, the open questions, the language the record is written in, and the summary the
    person was shown. A reply that stages a requirement draft always carries it."""

    model_config = ConfigDict(frozen=True)

    title: str
    criteria: list[str]
    questions: list[str] = []
    record_language: str = ""
    summary: list[str] = []
    #: every related requirement with its whole explanation, in the record's words
    relations: list[Relation] = []
    #: what the draft replaces (by number) and the areas it says it affects, verbatim
    supersedes: list[int] = []
    affects: list[str] = []
    #: WHAT THE CHAT DOES NOT CARRY, for a page to draw closed under the short text: what is left
    #: out, what the role decided, each card as it reads, and the short text itself
    out: list[str] = []
    decided: list[str] = []
    cards: list[str] = []
    in_short: str = ""
    #: the criteria as the record has them, when `criteria` are in the reader's other language
    recorded: list[str] = []

    def framed(self) -> dict:
        """This proposal as the panel's frames carry it (`events.Proposal`)."""
        return proposal_frame(self.model_dump(mode="json")) or {}


class SeeAllPart(BaseModel):
    """One part of what a page opens under a short text: `kind` says what it is (`rules`, `out`,
    `decided`, `cards`, or `text` for a whole text said as it is), `title` is its heading in the
    person's language, `items` its lines (numbered by the page when they are rules), `text` the
    whole words of a `text` part."""

    model_config = ConfigDict(frozen=True)

    kind: str
    title: str = ""
    items: list[str] = []
    text: str = ""


class SeeAll(BaseModel):
    """THE WHOLE BEHIND A SHORT TEXT, as a page draws it: one quiet line (`label`, in the person's
    language, the number from the data) that opens `parts`. `line_start`/`line_end` say where the
    plain line that names the same step lies in `Reply.text` (code points; `-1` when none), so a
    page that draws the control leaves that line out and every other transport keeps it as text."""

    model_config = ConfigDict(frozen=True)

    label: str
    parts: list[SeeAllPart]
    line_start: int = -1
    line_end: int = -1


def proposal_frame(dumped: dict | None) -> dict | None:
    """A dumped `Proposal` as a frame says it: `relations` is what it supersedes and affects, and
    `related` the requirements it relies on, narrows, repeats or reverses, whole. A proposal that
    is already framed, or none, is handed back as it came."""
    if not dumped or isinstance(dumped.get("relations"), dict):
        return dumped or None
    framed = {k: v for k, v in dumped.items() if k not in ("relations", "supersedes", "affects")}
    framed["relations"] = {"supersedes": list(dumped.get("supersedes") or []),
                           "affects": list(dumped.get("affects") or [])}
    framed["related"] = list(dumped.get("relations") or [])
    return framed


class BatchItem(BaseModel):
    """One decision of a batch, as the proposal lists it: the card as the board spells it, the
    line the person reads in their language, and what it carries — the cards it waits for, the
    card a close favours, the person's reason."""

    model_config = ConfigDict(frozen=True)

    card: str
    decision: str
    waits: list[str] = []
    in_favour_of: str = ""
    reason: str = ""


class Batch(BaseModel):
    """SEVERAL DECISIONS OF ONE KIND, staged as one proposal for one yes (the call of
    2026-12-12), whole, so a page can draw each card and its decision beside the buttons: `kind` is
    the act (`waits`, `close`), `more` the cards past `limit` that come after this yes."""

    model_config = ConfigDict(frozen=True)

    kind: str
    items: list[BatchItem]
    more: list[str] = []
    limit: int


class PerformedRow(BaseModel):
    """One act a person's yes performed, as the platform records it (the sandbox check of
    2026-12-12): the act, what it was on — the card as the board spells it, a requirement as
    `REQ-NNNN`, or "" — whether it was written, and the executor's own sentence for it."""

    model_config = ConfigDict(frozen=True)

    act: str = ""
    card: str = ""
    written: bool = False
    said: str = ""
    #: the person whose yes it was
    by: str = ""


class FiledDoc(BaseModel):
    """One document a reply filed into the product's documents (K3): its id as the Documents rows
    give it (`documents_view.doc_id`), the title the person agreed to, the cards it was cited on."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str = ""
    cards: list[str] = []


class Fold(BaseModel):
    """WHERE A PROPOSAL APPENDED WHOLE BEGINS in the reply's text, as data: the characters
    `[start, end)` of `text` (code points) are one proposal's terms, and a page may draw them
    closed. The words stay in the text for every transport that has no fold; the counts let the
    closed card say what is inside without reading it."""

    model_config = ConfigDict(frozen=True)

    title: str = ""
    start: int
    end: int
    terms: int = 0
    out: int = 0
    decided: int = 0


class Reply(BaseModel):
    """One thing the role says back (ADR-0051 D13).

    `kind="receipt"` is the acknowledgement before the slow part — NOT recorded in the transcript
    (`confirm.receipt` says why) and carrying no information but that somebody is on it.
    `kind="handoff"` is the conversation's own word when a turn outlived its bound (ADR-0051 D6):
    presence, like a receipt and likewise unrecorded — the work goes on, and its answer comes back
    through the door when it is done (`product/door.py`). Every other reply is `answer`. `options`
    is present when the reply asks for a yes or a no on something staged; a transport without
    buttons shows `text`, which always asks in words."""

    model_config = ConfigDict(frozen=True)

    text: str
    kind: Literal["receipt", "answer", "handoff"] = "answer"
    options: Confirmation | None = None
    #: THE WHOLE REQUIREMENT behind a short proposal (`Proposal`); None for every other reply
    proposal: Proposal | None = None
    #: WHERE THE PROPOSALS APPENDED WHOLE ARE in `text` (`Fold`); empty for every other reply
    folds: list[Fold] = []
    #: EVERY DECISION OF A BATCH behind its one question (`Batch`); None for every other reply
    batch: Batch | None = None
    #: THE WHOLE BEHIND THE SHORT TEXT a page opens in one click (`SeeAll`); None for a reply that
    #: has none, and for every reply of a Core older than this
    see_all: SeeAll | None = None
    addressed_to: str = ""
    in_reply_to: str = ""
    conversation: str = ""
    #: HOW LONG THIS ANSWER TOOK, in seconds (#1017): from the person's message being received
    #: to the moment the reply was written, as the transcript's row for it says. `None` for a reply
    #: that is not recorded as an answer (a receipt, a hand-off) and for one whose duration could
    #: not be measured - unknown, never zero.
    took_s: float | None = None
    #: WHAT THIS REPLY FILED into the product's documents (K3), `[]` for one that filed nothing
    filed: list[FiledDoc] = []
    #: WHAT A PERSON'S YES PERFORMED, card by card (`PerformedRow`); `[]` for a reply that
    #: performed nothing
    performed: list[PerformedRow] = []


class Message(BaseModel):
    """One message to the product role, in no transport's shape (ADR-0051 D1).

    WHAT EVERY TRANSPORT HANDS OVER, and nothing a vendor decided. The fields are the ones the
    conversation already needed — `channel.handle` took all of them as loose keywords — named for
    what they are rather than for where the first transport kept them:

    - `conversation` is the key the conversation is remembered and staged under: a thread, a
      room, a person's private key (`product/conversation.py`). Which conversation a message
      belongs to is the TRANSPORT's to say (a chat thread, the panel's scope); the engine never
      parses an event to find out.
    - `room` is the conversation a thread lives inside, when it lives inside one: a bare "sim"
      typed there still finds a proposal staged in the thread, and the thread's history carries
      the room's rolling exchange. Empty where there is no such room (the panel).
    - `speaker` is who said it: a PERSON OF THE PLATFORM, never a vendor's user id (#266 slice
      6, ADR-0051 D16) — the panel names them from the credential, the CLI from the shell, and a
      chat add-on maps its own users to people through its port before the message is built
      (`product/channel.py::handle`, `adapters/channel/base.py::PeopleOfAChannel`). Their ROLE in
      this product — client, product admin or engineer, client by default — is the registry's to
      say, never the message's: the engine resolves it (`product/speaker.py`, #266 slice 4) from
      the product's configuration.
    - `mentions_role` and `direct` are what the TRANSPORT knows about who the message is for
      (#266 slice 6, ADR-0051 D14): whether it detected the role named in the message, its own
      way, and whether the conversation is a direct one with the role. The core decides from them
      — and from whether the role takes part in the conversation — whether the message is
      addressed to the role at all (`product/addressing.py`); one that is not is kept and
      searchable, and starts no turn. BOTH DEFAULT TO NO, the direction a transport that forgot
      them fails in: a room message nobody marked is kept, never put in front of the role.
    - `source` is where the message can be found again (a permalink), carried onto what it stages.
    - `fingerprint` is what a CLICK already verified, carried to the compare-and-swap that
      performs the proposal: empty for a typed message, which has verified nothing yet.
    - `via` is the transport it came through — PROVENANCE for every gate and write record, never
      permission. `api` when a caller did not say, the core's own name for a caller of its
      interface; the chat adapter says its own.
    - `context` is what the speaker was looking at when they wrote (#266 slice 5): the panel's
      page and, on a card's page, the card — ADMITTED where the message came in
      (`product/page.py::admit`), never as the browser said it, and read into the role's current
      state by `converse`. Empty for a transport with no pages.

    `id` names this message, so a reply can say which one it answers (`Reply.in_reply_to`); the
    door deduplicates on it (`product/door.py`). `in_reply_to` is the message this one replies to,
    and both are kept in the transcript (#266 slice 4): the person's turn under its own id and what
    it replies to, the role's turn as the reply to this id. FROZEN: a message is what was said, and
    no stage may rewrite it — the verdict of the confirmation judge is carried beside the text,
    never written over it (see `settle`).

    `replies` is empty for everything a PERSON says. It is how an INTERNAL EVENT comes through the
    same door (ADR-0051 D1, D6): the outcome of an asynchronous task the role started — the first
    pass over a codebase, an answer that outlived its turn — carried as the replies to publish,
    already recorded by whoever produced them. An event starts no turn and reaches no stage."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    project: str
    conversation: str
    room: str = ""
    speaker: str = ""
    text: str
    in_reply_to: str = ""
    source: str = ""
    fingerprint: str = ""
    via: str = "api"
    replies: tuple[Reply, ...] = ()
    context: dict[str, str] = Field(default_factory=dict)
    mentions_role: bool = False
    direct: bool = False
    #: THE FILES THE MESSAGE CARRIES (#336), in no transport's shape: `{id, name, type, size}` of
    #: each — the bytes are the product's to keep (`product/attachments.py`), and a turn reads them
    #: only in the conversation they were sent in.
    attachments: tuple[dict, ...] = ()
    #: WHEN IT WAS SAID (#394): the moment the message was built where it came in — the door's
    #: moment for every transport — in UTC ISO. The person's line in the transcript is written
    #: under it, so a turn run again after its worker died writes the SAME row and not a second
    #: one; a worker rebuilding the message from the conversation's input hands it back as it was
    #: stamped, never its own clock.
    at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class Exchange:
    """ONE MESSAGE BEING ANSWERED — what every stage reads, and what the turn has said so far.

    Built fresh per message, like the module it holds: one conversation must not carry
    another's state. The stages take it rather than eleven loose keywords, which is what lets
    each of them be called on its own."""

    def __init__(self, project, message: Message, module=None) -> None:
        from beeverforge.product.module import ProductModule

        #: THE PRODUCT'S WRITE SEQUENCE AS THIS TURN'S CHECK SAW IT (ADR-0051 D8), noted FIRST —
        #: before the module reads a corpus, a board or a ledger — so whatever the turn's search
        #: could not have seen arrived after it. What this turn stages carries it, and the
        #: confirmation re-checks only what came after. None when it could not be read: the
        #: staging then notes the sequence it finds, the confirmation's own check stands.
        self.seen = _sequence_now(project)
        self.project = project
        self.message = message
        self.text = message.text
        self.user = message.speaker
        self.thread = message.conversation
        self.channel = message.room
        self.source = message.source
        self.fingerprint = message.fingerprint
        self.via = message.via
        self.lang = getattr(project, "language", None)
        self._person = None
        #: WHERE WHAT THIS TURN STAGES WAITS: this person's own place in this conversation
        #: (`staging.key_for`), so their draft and another person's in the same room never
        #: displace one another
        self.key = key_for(message.conversation, message.speaker)
        self.module = module or ProductModule(project, via=message.via)
        #: whether an earlier attempt at this message did not finish (`turn(again=…)`)
        self.again = False
        #: the receipts said so far, in order; the answer is appended by `turn`
        self.replies: list[Reply] = []
        #: THIS CONVERSATION AS THE ROLE READ IT, and the typed intake beside it — kept for the
        #: gestures, which run after the answer (#383). The card a person asks for is drafted from
        #: what the conversation established, and the conversation was built for the answer and
        #: then dropped: the gesture had only the last message, and filed it. Only THIS
        #: conversation — never what `_with_elsewhere` adds from others, which must not reach a card
        #: on the board.
        self.conversation = ""
        #: How many characters of the conversation stood after the summary's cut when the role
        #: read it (lot 6): near `thread.THRESHOLD`, the turn ends by asking for a summary.
        self.thread_tail = 0
        #: the `ts` of the oldest line the prompt carries word for word ("" when it carries none)
        self.held_from = ""
        self.intake = ""
        #: THE DRAFT THIS TURN MAY REPLACE (#661): the proposal still waiting for this person's
        #: yes, or the one this message's "no" just took off the table. A draft written after it
        #: is written FROM it — the request alone redrafted "o filtro também por situação" into a
        #: filter on the list, and the CSV export the person had asked for was dropped.
        self.replacing: dict | None = None
        # ONE RECEIPT PER MESSAGE, and the factory is in the core so the click path gets the same
        # one: seeded by the message, so consecutive questions differ while the same message
        # always produces the same acknowledgement (deterministic tests, answerable support).
        # Said INTO THIS TURN'S REPLIES, never to a channel — the engine has none to call.
        self.on_it = receipt(project, self._receipt, seed=message.text)
        self._closed_decisions = False
        #: WHAT WAS LAST ASKED IN THIS CONVERSATION before this message (K2,
        #: `product/last_asked.py`), read once, when a settler first asks; set by `_stages`.
        from beeverforge.product import last_asked

        self.last_asked: last_asked.Reader = last_asked.NOTHING_KNOWN
        #: WHAT THIS TURN'S REPLY ASKS, when a stage knows (a card's held question, the line that
        #: a draft lapsed): recorded with the reply (`_answered`). A reply that stages an act
        #: says so by its buttons; anything else asks nothing the platform settles.
        self.asks = ""
        #: THE ROLE ASKED THIS MESSAGE ONCE MORE, with a note (`_said_again`): set by `converse`
        #: once it has read the conversation; None for a turn that never asked the role
        self.ask_again: Callable[[str], object] | None = None
        #: WHAT THIS TURN FILED into the product's documents (K3), as the executor said it:
        #: carried on the reply and its row (`_answered`)
        self.filed: list[dict] = []
        #: WHAT THE YES THIS TURN SETTLED PERFORMED, card by card (`confirm.Performed`)
        self.performed: list[dict] = []
        #: what the word list read in this turn's reply as a claim of a write (`converse`), or ""
        self.claim = ""

    def _receipt(self, said: str) -> None:
        self.replies.append(Reply(text=said, kind="receipt"))

    @property
    def person(self):
        """WHO IS SPEAKING, as a person of this product with a role in it (#266 slice 4) — read
        from the registry, never from the message. Resolved when a stage first needs it: the
        answer does; a yes performed by `settle` asks the allowlist itself, at its own gate, and a
        turn that never reaches the answer never asks twice."""
        if self._person is None:
            from beeverforge.product.speaker import person

            self._person = person(self.project, self.message.speaker, via=self.message.via)
        return self._person


def turn(project, message: Message, *, module=None, again: bool = False,
         progress=None, partial=None, halt=None) -> list[Reply]:
    """One message to the product role. Returns every reply it earned, receipts first.

    `again` says this message was being answered before, by an attempt that did not finish — the
    worker's retry after a worker loss (#394). The person's line is written under the moment it
    was said (`Message.at`), so the second attempt lands on the first's row whatever it is told;
    what `again` changes is the answer: whatever an earlier attempt recorded as its answer to this
    message is withdrawn before this attempt's is recorded (`transcript.supersede`), because the
    conversation publishes this attempt's answer and memory must hold the one the person saw.

    `project` is the registry project the message is for, and `message.project` must name it: the
    door resolves one from the other (slice 3), and a mismatch here is a caller's bug, raised
    rather than answered in the wrong project's voice. `module` is the product module to answer
    with — built fresh for this message when none is handed in — and its per-turn view of the
    product is released when the turn ends, whoever built it.

    NEVER RAISES otherwise: a chat caller runs this inside its listener (Socket Mode, for one), and
    the worker inside an activity with one attempt, where an exception takes the answer down with
    it. An empty list means the role stays quiet.

    `progress` is the sink the turn's stages are told to while it works (#395): `(stage, counts)`,
    one of `product.progress.STAGES`. The worker's turn hands its conversation one, so the panel
    can say "lendo o quadro…" in place of minutes of nothing; a caller that hands none (a chat
    add-on calling directly, a test) gets exactly the turn it always got.

    `partial` is the sink the answer's text is told to WHILE THE MODEL WRITES IT (#1030): the
    text so far, whole, throttled (`product/streaming.py`). The final reply is what it always was.

    `halt` is the turn's stop (#1016, `product/stop.py`): a person ended it. The harness is
    killed, the turn's next step raises `TurnStopped` — at the model call, and at the staging door
    — and this answers with what the person had been shown, marked as stopped, and the platform's
    line. Nothing the turn had not recorded is recorded: no reply is, no draft, no proposal.
    A TURN THAT WAS GIVEN UP WITH NOBODY PRESSING STOP (`halt.cancel`: its activity was cancelled)
    ends the same way and says nothing: no reply, and no "Stopped" line in the conversation or in
    its record. The log says it, with `BEEVERFORGE_PRODUCT_TURN_CANCELLED`."""
    from beeverforge.memory import transcript
    from beeverforge.product import stop, streaming, turn_log

    name = getattr(project, "name", "?")
    if message.project != name:
        raise ValueError(f"a message for {message.project!r} was handed the project {name!r}")
    text, user, thread, channel = message.text, message.speaker, message.conversation, message.room
    # WHAT THIS TURN SPENDS is counted from here to its end and said in one line (lot 6)
    spent, spending = turn_log.begin()
    reply: Reply | str | None = None
    halted: list[Reply] = []
    gone = False
    ex: Exchange | None = None
    # ADR-0024 layer 0, the PERSON's turn: recorded on ARRIVAL, not after the reply. An answer here
    # can take minutes (a model call, a checkout), and a follow-up message that lands meanwhile
    # used to find no trace of this one — the handler answered the second message with amnesia
    # about the first. The GSI may or may not surface this row to a concurrent read; late is the
    # eventual-consistency cost either way, and absent-by-design was strictly worse.
    # Recorded in the PRODUCT's memory (ADR-0051 D2): handed the registry project, the transcript
    # keeps it under the product that project belongs to.
    # AND WHICH MESSAGE IT IS, AND WHAT IT REPLIES TO (#266 slice 4): the role's turn below is
    # recorded as the reply to this id, so the record says which answer answers which message.
    arrival_ts = ""
    try:
        # UNDER THE MOMENT IT WAS SAID (#394), so a retried turn writes this row again rather
        # than a second one — and `arrival_ts` is that moment, so the retry's own prompt leaves
        # the message out of its history as the first attempt's did
        arrival_ts = transcript.record(project, thread=thread, role="person", text=text,
                                       actor=user, channel=channel, message_id=message.id,
                                       in_reply_to=message.in_reply_to, at=message.at,
                                       **_files_of(message)) or ""
    except Exception:  # noqa: BLE001 — the record must never cost the person their answer
        log.warning("[%s] could not record the incoming turn", name, exc_info=True)
    # THE LANGUAGE OF THE MESSAGE, not the project's (#1028): the reply, the platform's sentences
    # in it and the model's words follow the person; what is recorded keeps the project's
    project, module = held_in(project, message, module)
    try:
        ex = Exchange(project, message, module)
        ex.again = again
        # WHAT THE TURN WRITES IS COUNTED ON ITS STOP (`stop.wrote`, by the doors writes go
        # through), and the module it answers with is handed the stop, so `_wrote_so_far` reads both
        _the_turn_of(ex.module, halt)
        if again and halt is not None:
            # A RETRIED TURN MAY HAVE WRITTEN IN THE ATTEMPT THAT DIED, and what it wrote is not
            # known here: a Stop of this attempt never says that nothing was recorded (counted as a
            # write it cannot rule out; `activities._conversation_turn` says the same for a retry
            # stopped while it waits for its slot)
            halt.wrote()
        # THE STAGES ARE TOLD FOR AS LONG AS THE STAGES RUN, and not a moment after (#395)
        with _progress.reporting(progress), streaming.partials(partial), stop.holding(halt):
            # THE STOP IS LENT TO EVERY MODEL CALL OF THE TURN, whoever makes it. It is HEARD at
            # the model calls and at the staging door; one that comes after the last of them is
            # too late, and the turn says what it did — never "nothing was recorded" over a
            # proposal it has just staged or a write it has just made
            with streaming.lent():
                reply = _answer(ex, arrival_ts=arrival_ts)
    except stop.TurnStopped as ended:
        # A PERSON ENDED THE TURN: no reply to record, nothing staged — what was shown, and the
        # platform's line
        reply = None
        halted = stopped_replies(project, message, shown=ended.shown, again=again,
                                 late=ended.late, done=halt.done if halt is not None else (),
                                 received=arrival_ts or message.at,
                                 wrote=_wrote_so_far(ex.module if ex is not None else module))
    except stop.TurnCancelled as given_up:
        # NOBODY PRESSED STOP: the activity running this turn was cancelled (the turn's ceiling, a
        # worker going down) and its harness was killed with it. "Stopped" is a person's word, and
        # this used to record it; whoever gave the turn up answers for it (the conversation's own
        # line at the ceiling, the retry on another worker). Nothing is said or recorded here.
        reply, gone = None, True
        log.warning("BEEVERFORGE_PRODUCT_TURN_CANCELLED project=%s thread=%s — the turn was given "
                    "up (%s) %s; nothing is said or recorded for it", name, thread,
                    given_up.why or "no reason given",
                    "after a write that stays" if _wrote_so_far(
                        ex.module if ex is not None else module) else "before any write")
    except Exception:  # noqa: BLE001 — a bad message must never kill the socket
        # SILENCE IS THE WORST ANSWER. Returning None here meant the person wrote to their PO and
        # got nothing — indistinguishable from being ignored, and invisible to us until they
        # complained. It also broke the platform's own standing invariant: every stall either
        # self-heals or asks a human; none of them is a quiet nothing.
        log.exception("[%s] product channel handler failed", name)
        # a distinct marker so ONE occurrence pages, rather than blending into the generic error
        # burst threshold — a client hearing nothing is not a transient
        log.error("BEEVERFORGE_PRODUCT_MUTE project=%s thread=%s — the client got no "
                  "answer", name, thread)
        from beeverforge.product.voice import broke

        reply = broke(language=getattr(project, "language", None))
    finally:
        # the AGENT's turn still lands after: what she said only exists once the stages return
        if reply:
            # recorded from the TEXT even when it carries options — her memory must hold the
            # proposal she made, whichever way it reaches the person
            # AND HOW LONG IT TOOK (#1017): from the person's line to this reply
            filed = transcript.filed_rows(ex.filed if ex is not None else [])
            # WHAT A YES PERFORMED, card by card: recorded as the platform's record of a write,
            # which the role reads as such at its next turn (the sandbox check of 2026-12-12)
            performed = transcript.performed_rows(ex.performed if ex is not None else [])
            took = _answered(project, message, reply, again=again,
                             received=arrival_ts or message.at, asks=_what_it_asks(ex, reply),
                             filed=filed, performed=performed)
            if took is not None or filed or performed:
                reply = (reply if isinstance(reply, Reply) else Reply(text=str(reply))
                         ).model_copy(update={"took_s": took,
                                              "filed": [FiledDoc(**f) for f in filed],
                                              "performed": [PerformedRow(**p)
                                                            for p in performed]})
        release(ex.module if ex is not None else module)
        turn_log.finish(spent, spending, project=name)
    said = list(ex.replies) if ex is not None else []
    said.extend(halted)
    if halted or gone:
        # A TURN THAT WAS ENDED ASKS NO MODEL AGAIN, the conversation's summary included: it is
        # folded at the next turn that ends as an answer
        ex = None
    if reply:
        said.append(reply if isinstance(reply, Reply) else Reply(text=str(reply)))
    if ex is not None and ex.thread_tail >= thread_memory_headroom():
        _keep_the_thread(project, thread, channel)
    return [r.model_copy(update={"addressed_to": user, "in_reply_to": message.id,
                                 "conversation": thread}) for r in said]


#: The key a turn's module holds its turn's stop under (`_the_turn_of`).
_TURN_OF = "_turn_stop"


def _the_turn_of(module, halt) -> None:
    """Hand `module` the stop of the turn it answers, whose count of writes `_wrote_so_far`
    reads. A module that cannot be written on (a stand-in) is left as it is."""
    if halt is None:
        return
    try:
        vars(module)[_TURN_OF] = halt
    except TypeError:
        pass


def _wrote_so_far(module) -> bool:
    """Whether this turn had written something before it was stopped, or cannot rule it out: a
    count on the turn's stop (`stop.wrote`, raised by the doors a write goes through — the
    product's record, the ledger, the message store, the plans, the cases, the card door, the
    knowledge inbox — by a confirmed act, and once for a retried turn), or on its module
    (`ProductModule._checked_write`, `confirm.wrote`)."""
    own = vars(module) if hasattr(module, "__dict__") else {}
    if getattr(own.get(_TURN_OF), "writes", 0):
        return True
    return "written" in (own.get("_write_outcomes") or ())


def stopped_replies(project, message: Message, *, shown: str = "", again: bool = False,
                    arrived: bool = True, received: str = "", wrote: bool = False,
                    late: bool = False, done=()) -> list[Reply]:
    """What a stopped turn says and keeps (#1016): the words the person had been shown, recorded
    as the role's line and marked `stopped`, and the platform's own line in the person's language —
    the two replies, and the two rows the transcript keeps. `wrote`: something was written before
    the stop was heard, and the line says it stays instead of saying nothing was recorded.

    `late`: nobody pressed Stop, the turn reached its time (`TurnStop.out_of_time`); the line says
    so, names what was written before it (`done`) and says what to do.

    THE ONLY THINGS A STOPPED TURN WRITES. `arrived` is False for a turn stopped before the engine
    began (it waited for a slot), whose arrival line was never written: it is written here, under
    the moment it was said, as `turn` writes it.

    `received` is the moment the person's line was recorded (what `turn` holds as its arrival),
    so each line says how long it took (#1017): the LAST line, the platform's own, is the
    answer, and the one the person's time is read from. Empty is the message's own moment."""
    from beeverforge.memory import transcript
    from beeverforge.product import voice

    received = received or message.at
    if not arrived:
        project, _ = held_in(project, message, None)    # `turn` has done this for one that began
    lang = getattr(project, "language", None)
    line = voice.stopped(language=lang, wrote=wrote)
    if late:
        line = voice.took_too_long(language=lang, wrote=wrote, done=done)
        limits.reached("conversation.turn", str(getattr(project, "name", "") or ""), shown=0,
                       said="the turn was ended at its time")
    text = str(shown or "").strip()
    lines = ([text] if text else []) + [line]
    took: list[float | None] = []
    try:
        if not arrived:
            received = transcript.record(
                project, thread=message.conversation, role="person", text=message.text,
                actor=message.speaker, channel=message.room, message_id=message.id,
                in_reply_to=message.in_reply_to, at=message.at,
                **_files_of(message)) or received
        if again:
            transcript.supersede(project, thread=message.conversation, answering=message.id)
        for said in lines:
            moment = transcript.clock()
            transcript.record(project, thread=message.conversation, role="agent", text=said,
                              channel=message.room, in_reply_to=message.id, kind=STOPPED,
                              at=moment.isoformat(), received=received)
            took.append(transcript.seconds_between(received, moment))
    except Exception:  # noqa: BLE001 — the stop is the answer; a record that failed is logged
        log.warning("[%s] could not record the stopped turn", getattr(project, "name", "?"),
                    exc_info=True)
    took += [None] * (len(lines) - len(took))
    return [Reply(text=said, addressed_to=message.speaker, in_reply_to=message.id,
                  conversation=message.conversation, took_s=how_long)
            for said, how_long in zip(lines, took, strict=True)]


#: The kind a stopped turn's lines are recorded as: neither the role's answer nor a platform line a
#: later turn should read as one it said.
STOPPED = "stopped"


def thread_memory_headroom() -> int:
    """How near `thread.THRESHOLD` a conversation's tail must be, after this turn's own line and its
    reply have been added, for the turn to end by asking for a summary: a turn's two lines are a
    few thousand characters at the most, and a conversation further from it cannot be due."""
    from beeverforge.memory import thread as thread_memory

    return thread_memory.THRESHOLD - thread_memory.HEADROOM


def _keep_the_thread(project, thread: str, channel: str) -> None:
    """Fold the conversation's oldest turns into its summary when they are due — OFF THE TURN'S
    PATH: the replies are returned, and a thread of its own reads the conversation, and when it has
    outgrown `thread.THRESHOLD` asks a cheap model for the summary (`memory/thread.py`). Never
    raises, never waits: a summary that did not get written is read as far as it fits."""
    try:
        from beeverforge.memory import thread as thread_memory

        if not (thread or channel):
            return
        thread_memory.after_the_reply(
            project, thread=thread or channel, channel=channel if thread else "",
            ask_with=lambda: _summariser(project), keep=_not_the_platform)
    except Exception:  # noqa: BLE001 — the summary is a convenience of the next turn
        log.warning("[%s] could not start the conversation's summary",
                    getattr(project, "name", "?"), exc_info=True)


def _summariser(project):
    """The call that writes a summary: the judge's harness — the reviewer axis, a cheaper model
    than the planner's — in a room of its own, metered as `thread.PHASE`. Raises when the
    deployment has none, and the caller says so."""
    from beeverforge.adapters.agent.registry import build_asker
    from beeverforge.memory import thread as thread_memory
    from beeverforge.product import cards

    return cards.in_a_room(project, build_asker(project, role=cards.JUDGE_ROLE),
                           thread_memory.PHASE)


def _what_it_asks(ex, reply: Reply | str) -> str:
    """WHAT THE REPLY ASKS, recorded with it (K2, `product/last_asked.py`): the act whose buttons
    it carries, else what the stage that wrote it said it asks (`Exchange.asks`), else nothing the
    platform settles."""
    from beeverforge.product import last_asked

    options = reply.options if isinstance(reply, Reply) else None
    if options is not None and getattr(options, "token", ""):
        return last_asked.staged(options.token)
    return (getattr(ex, "asks", "") if ex is not None else "") or last_asked.SAID


def _answered(project, message: Message, reply: Reply | str, *, again: bool,
              received: str = "", asks: str = "", filed=None,
              performed=None) -> float | None:
    """Record the role's answer to `message` — ONE answer per message (#394) — and return how long
    it took in seconds (#1017), or `None` when that could not be measured.

    A turn run again answers again, and the conversation publishes only this attempt's answer; an
    earlier attempt's, recorded before its worker died, is withdrawn first so it is not kept as
    something the person was told. Only on a retry: a first attempt has nothing to withdraw, and
    the read it would cost is paid by the rare turn that needs it.

    HOW LONG IT TOOK is measured from `received` - the moment the person's line was recorded - to
    the moment THIS line is written: the final reply, whatever streamed before it. The line is
    written under that moment, so the row and the number the reply carries are one."""
    from beeverforge.memory import transcript

    if again:
        transcript.supersede(project, thread=message.conversation, answering=message.id)
    moment = transcript.clock()
    transcript.record(project, thread=message.conversation, role="agent",
                      text=_text_of(reply), channel=message.room, in_reply_to=message.id,
                      kind=_reply_kind(reply), at=moment.isoformat(), received=received,
                      asks=asks, filed=filed, performed=performed,
                      folds=getattr(reply, "folds", None),
                      see_all=getattr(reply, "see_all", None))
    return transcript.seconds_between(received, moment) if received else None


def _text_of(reply: Reply | str) -> str:
    return reply.text if isinstance(reply, Reply) else str(reply)


def _reply_kind(reply: Reply | str) -> str:
    """WHAT KIND OF REPLY the role's line was, for the transcript (#457): a `Reply` that already
    names a kind other than the model's answer carries it (a hand-off); otherwise the platform's
    own sentences are recognised by their text (`voice.own_voice_kind`) — a crash reply, an
    unavailable — and everything else is the role's answer (`""`, which `transcript.record` leaves
    unmarked, so it reads as an answer like every row written before this)."""
    from beeverforge.product import voice

    if isinstance(reply, Reply) and reply.kind not in ("", "answer", "receipt"):
        return reply.kind
    return voice.own_voice_kind(_text_of(reply))


def _files_of(message) -> dict:
    """The keyword that records a message's files (#336) — none for a message without any, so a
    store written before files existed records it as it always did."""
    files = list(getattr(message, "attachments", ()) or ())
    return {"attachments": files} if files else {}


def _sequence_now(project) -> int | None:
    """The product's write sequence, or None when it could not be read — never a raise: a turn is
    never refused for its bookkeeping (`product/semaphore.py`)."""
    try:
        from beeverforge.product import semaphore

        return semaphore.sequence(project)
    except Exception:  # noqa: BLE001 — the confirmation's own check still stands
        log.warning("[%s] could not read the product's write sequence",
                    getattr(project, "name", "?"), exc_info=True)
        return None


def release(module) -> None:
    """The module's per-turn view of the product, removed (ADR-0051 D11) — when it has one.

    A module a caller built without one, or a stand-in that knows nothing of views, is left as it
    is: the view is the module's own to remove, and only what it composed itself is ever
    deleted."""
    done = getattr(module, "release", None)
    if not callable(done):
        return
    try:
        done()
    except Exception:  # noqa: BLE001 — a view that could not be removed costs disk, never a reply
        log.warning("could not release the turn's view of the product", exc_info=True)


def _answer(ex: Exchange, *, arrival_ts: str = "") -> Reply | str | None:
    """What the conversation's own session says to the message (ADR-0061). What `turn` does before
    and after this is the record, the Stop and the cost."""
    from beeverforge.product import carried_over
    from beeverforge.roles import session

    # A CONVERSATION A QUESTION OPENED TOO (#1276): the session is told the question with each
    # message and answers it by its id, and a turn that leaves it open says so
    # (`roles/open_questions.py`)
    carried_over.take(ex)
    return session.answer(ex, arrival_ts=arrival_ts, again=ex.again)


# ── what a delivery and an acceptance are read against ──────────────────────────────────────────


def _violated_promise(loop, module) -> int | None:
    """The requirement a delivery's defect breaks: the number a requirement's delivery was owed
    against — None for a defect's or a card's delivery, and for a requirement since removed, whose
    number may be another text's now (#490): the defect then links the cards it delivered."""
    from beeverforge.product.followup import a_requirements_loop

    violates = int(loop.subject) if a_requirements_loop(loop) else None
    if violates is not None and _filed_from_a_removed_requirement(loop, module):
        violates = None  # another text carries its number now (#490): the cards are linked
    return violates


def _filed_from_a_removed_requirement(loop, module) -> bool:
    """Whether the requirement `loop` was filed from is gone from the corpus — its number may be
    another text's now (#490, `followup.gone_from`). False when the corpus cannot be read: the
    defect then cites the number as it always did."""
    from beeverforge.product.followup import gone_from

    corpus = _the_corpus(module)
    return corpus is not None and gone_from(loop, corpus)


def _the_corpus(module):
    """The module's corpus, or None when it cannot be read — what a delivery's requirement is
    resolved against (#490). Never raises: a reply is said whatever the corpus says, as before."""
    try:
        ctx = module.context() if module is not None else None
    except Exception as exc:  # the reply goes out whatever the corpus says
        log.info("could not read the corpus to resolve the delivery's requirement (%s)", exc)
        return None
    if ctx is None or not getattr(ctx, "available", False):
        return None
    return getattr(ctx, "corpus", None)


# ── the conversation's turns ────────────────────────────────────────────────────────────────────


def _not_the_platform(turns: list) -> list:
    """The conversation without the platform's own sentences (#437): a crash reply, an
    unavailable, a could-not-answer. They are the platform's, not the role's, and a model that
    reads them as its own earlier answers explains them, falsely ("I said I couldn't see anything,
    but I hadn't actually tried to look"). The person's lines stay, so an unanswered question
    still reads as asked.

    NOR WHAT A STOPPED TURN LEFT (#1016, review of #1066): the words the person had been shown
    when they pressed Stop are recorded as the role's line with the kind `STOPPED`, and they are
    not an answer the role gave. Read by their text alone they went back to the model as one."""
    from beeverforge.product import voice

    turns = [t for t in turns
             if not (getattr(t, "role", "") == "agent" and getattr(t, "kind", "") == STOPPED)]
    return [t for t in turns
            if not (getattr(t, "role", "") == "agent" and voice.own_voice_kind(t.text))]


# ── the evidence a person sent ──────────────────────────────────────────────────────────────────


def _keep_the_evidence(project, conversation: str, found: list, *, lang: str | None) -> list[str]:
    """Each piece of `found` kept as a file of `conversation` (`test_evidence.as_document`, in the
    language the product records in). Returns the act's `name | title | internal` for each kept; one
    that could not be kept is logged by name and left out."""
    from datetime import UTC, datetime

    from beeverforge.product import attachments
    from beeverforge.product.key import product_key
    from beeverforge.runtime import test_evidence

    at, kept = datetime.now(UTC).isoformat(), []
    for one in found:
        name, data, _title = test_evidence.as_document(one, language=recorded(project), at=at)
        title = test_evidence.as_document(one, language=lang, at=at)[2]
        try:
            attachments.store(product_key(project), conversation=conversation, name=name,
                              data=data)
        except Exception as exc:  # noqa: BLE001 — said under the reply, and in the log by name
            log.warning("BEEVERFORGE_TEST_EVIDENCE_NOT_KEPT project=%s card=%s — the evidence "
                        "could not be kept to be filed: %s", getattr(project, "name", "?"),
                        one.card, str(exc)[:160])
            continue
        kept.append(f"{name} | {title} | internal")
    return kept


def _the_evidence_again(project, conversation: str, names: list[str], *,
                        lang: str | None) -> None:
    """EVIDENCE SHOWN IN AN EARLIER TURN, FILED ON A LATER ONE: a file the act names as
    `test-evidence-<card>.md` that this conversation does not hold is the evidence of that card,
    read from the records again (`test_evidence.of_card`) and kept as a file of the conversation, so
    the filing finds it as it finds one the person sent. Names that are not evidence are left."""
    from beeverforge.runtime import test_evidence

    cards = [found.group(1) for found in (
        re.fullmatch(r"test-evidence-(\d+)\.md", name.strip(), re.IGNORECASE) for name in names)
        if found]
    if cards:
        _keep_the_evidence(project, conversation,
                           [test_evidence.of_card(project, card) for card in cards], lang=lang)


# ── what is laid beside a proposal ──────────────────────────────────────────────────────────────


def batch_of(entry: dict, project=None) -> Batch | None:
    """Every decision `entry` stages for one yes, whole — None when it stages no batch."""
    from beeverforge.product.role import BATCH_LIMIT
    from beeverforge.product.voice import batch_line

    if str(entry.get("kind") or "") != "batch":
        return None
    kind = str(entry.get("of") or "")
    lang = getattr(project, "language", None) if project is not None else None
    items = [BatchItem(card=ref_label(i.get("number")),
                       decision=batch_line(kind, i, language=lang),
                       waits=[ref_label(w) for w in i.get("depends_on") or []],
                       in_favour_of=ref_label(i.get("in_favour_of")),
                       reason=str(i.get("reason") or ""))
             for i in entry.get("items") or [] if isinstance(i, dict)]
    return Batch(kind=kind, items=items, more=[str(m) for m in entry.get("more") or []],
                 limit=BATCH_LIMIT)


def _told_briefly(draft) -> list[str]:
    """What a person is shown of a draft before the whole text (`RequirementDraft.told_briefly`),
    for a draft object that is not one — a stand-in with the criteria alone says its first two."""
    told = getattr(draft, "told_briefly", None)
    if told is not None:
        return told()
    return [str(c) for c in list(getattr(draft, "must_be_true", None) or [])[:2]]


def _replaced_by(entry: dict, draft) -> list[int]:
    """The requirements a yes to a staged draft puts out of force, as its question said them."""
    read = entry.get("as_read")
    if isinstance(read, dict):
        return [] if read["revises"] else [int(number) for number, *_ in read["texts"]]
    return [int(n) for n in getattr(draft, "supersedes", None) or []]


def proposal_of(entry: dict, project=None) -> Proposal | None:
    """The requirement `entry` stages, whole — None when it stages no requirement draft."""
    draft = getattr(entry.get("answer"), "draft", None)
    if entry.get("kind") != "draft" or draft is None:
        return None
    return Proposal(title=str(draft.title or ""),
                    criteria=[str(c) for c in getattr(draft, "must_be_true", None) or []],
                    questions=[str(q) for q in getattr(draft, "questions", None) or []],
                    record_language=recorded(project) if project is not None else "",
                    summary=_told_briefly(draft),
                    supersedes=_replaced_by(entry, draft),
                    affects=[str(a) for a in getattr(draft, "affects", None) or []],
                    relations=[Relation(number=c.requirement, kind=c.kind, text=c.explanation)
                               for c in getattr(draft, "conflicts", None) or []])


def what_it_touches(module, draft, *, asked_by: str, lang=None) -> dict:
    """WHAT A YES TO `draft` DOES TO WHAT IS THERE, as the entry that stages it keeps it: said
    before the yes (`touches`), and carried by it (`as_read`, `new_text.Does`), so that the write
    does that or nothing. The requirement written anew under its own number, or the ones put out of
    force, whose they are, and the cards written from the text of before. A module that does not
    say (a double, an add-on's) is asked nothing."""
    does = getattr(module, "what_a_yes_does", None)
    if does is None:
        return {"number": _next_number(module)}
    from beeverforge.product import new_text

    found = does(draft, asked_by=asked_by)
    return {"as_read": found.read, "revises": found.number,
            "touches": new_text.said(found, language=lang),
            "number": found.number or _next_number(module)}


def shown_of(project, entry: dict) -> str:
    """What a person is shown of a staged draft: what its yes touches, then the draft in short."""
    touches = str(entry.get("touches") or "")
    return (f"{touches}\n\n" if touches else "") + _the_short_proposal(
        project, entry["answer"].draft)


def _the_short_proposal(project, draft) -> str:
    """The proposal a person first reads (`voice.short_confirmation`): short, in their language,
    with the whole text one step away — "show it", or the structured reply that carries it."""
    from beeverforge.product.voice import short_confirmation

    lang = getattr(project, "language", None)
    return short_confirmation(
        title=draft.title, summary=_told_briefly(draft), criteria=len(draft.must_be_true),
        questions=len(draft.questions or []),
        relations=[(c.kind, c.requirement, str(getattr(c, "gist", "") or ""))
                   for c in draft.conflicts],
        recorded=recorded(project), language=lang)


# ── the factory's own question, which is not a turn ────────────────────────────────────────────

def consult(project, question: str, *, context: str = "", module=None):
    """A question the FACTORY puts to the role about a card — never a person's turn.

    The job's gather asks the role what an undescribed file does before work starts (ADR-0048).
    Nobody said it, so nothing is recorded in a conversation, nothing is settled and nothing is
    staged. The session's role answers it (ADR-0061), in a place of its own and with nothing but
    what reads (`roles/asked_by_the_factory.py`)."""
    from beeverforge.product import streaming
    from beeverforge.roles import asked_by_the_factory

    # THE FACTORY'S OWN QUESTION IS NOT A PERSON'S ANSWER: nothing of it is streamed or kept as
    # what somebody was shown, though a Stop still ends it
    with streaming.unheard():
        return asked_by_the_factory.answer(project, question, context=context, module=module)


# ── the acts at the last gate ───────────────────────────────────────────────────────────────────


def _next_number(module) -> int:
    """The number the next requirement will carry — counting every RETIRED one (#490) through the
    module's one gathering; a module without it (a double) is read from its corpus, as before."""
    try:
        return _the_next_number(module)
    except Exception as exc:  # noqa: BLE001 — a number is cosmetic in a chat message
        log.info("could not work out the next requirement number (%s) — showing none", exc)
        return 0


def _the_next_number(module) -> int:
    from beeverforge.product.authoring import next_number

    gathered = getattr(module, "next_requirement_number", None)
    if callable(gathered):
        return gathered()
    return next_number(module.context().corpus)


def _waiting_release_refs(project) -> list[str]:
    """The refs of every release still waiting on the client's word, oldest first — or [].

    Best-effort: this feeds ONE parenthesis in a chat reply, and an unreadable ledger must cost
    the parenthesis, never the answer."""
    try:
        from beeverforge.memory import store as loop_store
        from beeverforge.memory.ledger import ACCEPTANCE, waiting
        from beeverforge.product.followup import OWNER, is_release

        loops = [x for x in waiting(loop_store.read(project.name), owner=OWNER)
                 if x.kind == ACCEPTANCE and is_release(x)]
        # ONCE EACH (#448 slice 4): a release asked in the room AND of its requester is two loops
        # and one release — "(#12, #12, #13)" asks the person to choose between a thing and itself
        return list(dict.fromkeys(is_release(x) for x in sorted(loops, key=lambda x: x.ts)))
    except Exception as exc:  # noqa: BLE001 — the parenthesis is decoration; the ask is not
        log.info("could not list the waiting releases for the ambiguity reply (%s)", exc)
        return []


def _at_the_last_gate(project, loop, event, *, user: str, why: str = "",
                      facts: dict | None = None, act=None):
    """`event` through the card's door for the release `loop` asks about (#448 slice 6) — the
    verdict that counts on a change parked at its last gate. What follows is the door's table: the
    release question closed, every copy of it — the room's and the requester's, one question asked
    in two places and answered once — with the verdict (`lifecycle/loops.py::release_answered`).
    It closed beside the door until slice 6 (`_close_release`, #273, #448 slice 4).

    The card's door reads the card where it is and refuses one the factory no longer holds; a
    refusal is logged, never raised: the reply is already earned. `act` is the engine's half — the
    sealed approval a release delivers — and its refusal is returned as the transition's answer."""
    from beeverforge.lifecycle import transition
    from beeverforge.product.followup import is_release

    context = loop.context or {}
    known = {"gate": "last", "run": str(context.get("run") or loop.ts or ""),
             "where": str(context.get("where") or ""), **(facts or {})}
    moved = transition(project, is_release(loop), event, by=user, why=why, facts=known, act=act)
    if moved.refused:
        log.info("[%s] the card's door did not take %s for %s (%s)", getattr(project, "name", "?"),
                 event, ref_label(is_release(loop)), moved.refused[:160])
    return moved


def _maybe_release(project, module, loop, verdict: str, user: str, agent: str, lang,
                   *, ambiguous: bool, via: str = "api", said: str = "") -> str | None:
    """The client's answer to "is it ready to go live?" — or None when this was an ordinary one.

    None rather than a boolean, so the caller's normal path is untouched by a branch that does not
    apply: every other acceptance still reads exactly as it did.

    THREE THINGS MAKE THIS DIFFERENT FROM ITS SIBLINGS, and each is a rule the ordinary acceptance
    does not need:

    1. AMBIGUITY IS REFUSED, NOT NAMED. With two deliveries waiting, `settle_acceptance` settles
       the newest and the reply says which — a wrong guess costs one correction. Here a wrong guess
       PUTS THE WRONG SOFTWARE IN FRONT OF THE CLIENT'S USERS, so the guess is not offered: they
       are asked which one, and nothing is released.
    2. AUTHORISATION IS RE-CHECKED. Reading a message is not an act; releasing is. `may_act` is the
       deployment's own declared list, so who may do this is a registry line and never "whoever is
       in the room". ON EVERY SURFACE THAT REACHES THIS STAGE (2026-08-25): a "funcionou o #12"
       typed in the panel's product box reaches this same gate — by design, the panel is the
       reference surface (ADR-0038 D1) and the product box is not a second, softer approver — and
       `via` records which surface the approver was speaking from, never who may approve.
    3. THE ACT IS OBSERVED BEFORE IT IS CLAIMED. `release()` re-asks the workflow whether it is
       still parked, and returns the honest sentence when it is not. A client told "subiu" over a
       signal that reached nothing is the worst outcome available on this path.

    A "não funcionou" releases NOTHING and says so plainly, and closes the loop as
    `did-not-work`, which is the record that matters. What it does next is another pass, staged
    by the turn that holds the conversation (`_offer_another_pass`, #448 slice 4) — this says only
    what is said where none can be staged, and never promises one. An AMBIGUOUS one closes and
    stages nothing: a pass sent on a guess would rebuild the wrong card.

    WHO MAY SAY "IT WORKED" (#448 slice 4). A product admin (`may_act`), as always — and the
    card's own requester (`ProductModule.asked_for`), whose word releases it only where the
    project says so (`Project.release_by_requester`, the operator's, off by default). Where it
    does not, their yes is RECORDED, not refused: their copy of the question closes as `worked`,
    the room's stays open, the room is told once that they say it is right, and they hear who puts
    it in front of everyone (`_the_requesters_yes`).

    THE LOOP IS CLOSED HERE, AND ONLY ONCE THE VERDICT COUNTS (#273). `settle_acceptance` used to
    close it as `worked` before this asked who was speaking, so a refused "funcionou" released
    nothing and still took the question away from the admin who could have answered it — and the
    ledger said the release was accepted. It hands a release loop back open now, and this is the
    one place that closes it: on a "não funcionou", and on a "funcionou" after `may_act` passes.

    THROUGH THE CARD'S DOOR (#448 slice 6, ADR-0055 amended 2026-10-05): a "not yet" that counts is
    `stage_rejected`, the release is `released` — its act the sealed approval, so a release the job
    did not take closes nothing and records nothing — and the requester's yes their word does not
    release is `accepted` at the last gate. Each closes the question through the door's table.
    `said` is what the person wrote: a "not yet"'s words travel on its transition.
    """
    # IMPORTED AT THE TOP OF THIS FUNCTION, never inside the branch that uses them. `may_act` was
    # imported inside one branch of `_run_intent` earlier today; the client read "algo quebrou do
    # meu lado" for an UnboundLocalError. The gate is the last thing that may be reached by luck.
    from beeverforge.product.followup import is_release
    from beeverforge.product.module import may_act, unauthorized_message

    issue = is_release(loop)
    if not issue:
        return None                      # an ordinary delivery acceptance; the caller handles it

    head = f"{agent}: " if agent else ""
    if verdict != "worked":
        if ambiguous:
            # NOR IS A "NOT YET" GUESSED (#448 slice 4): it closes the question it lands on and
            # sends that card back for another pass, and the newest of two is a guess — nothing
            # is closed, and the person is asked which one, in the sentence the parser reads
            listed = _waiting_release_refs(project)
            which = f" ({', '.join(ref_label(r) for r in listed)})" if listed else ""
            return head + engine_said("not_yet_ambiguous", language=lang, which=which)
        # A "NÃO FUNCIONOU" CLOSES THE LOOP from whoever says it, as it did when the module closed
        # it: it spends nothing, and a release that did not work is not waiting on anybody's yes.
        # Through the card's door: `stage_rejected`, the words on its record (#448 slice 6)
        from beeverforge.lifecycle import CardEvent

        _at_the_last_gate(project, loop, CardEvent.STAGE_REJECTED, user=user,
                          why=" ".join(str(said or "").split())[:280])
        return head + engine_said("release_declined", language=lang, card=ref_label(issue))
    if ambiguous:
        # NOTHING was released AND nothing was closed (module.settle_acceptance hands every release
        # back open — #24 item 2, #273): the question below is still pending, so the reply that
        # names the ref settles the right loop and releases it. The instruction gives the exact
        # sentence the parser understands, because "me diga o número" alone used to instruct a
        # reply no code path could read — an unfollowable instruction from the platform's own
        # mouth.
        listed = _waiting_release_refs(project)
        which = f" ({', '.join(ref_label(r) for r in listed)})" if listed else ""
        return head + engine_said("release_ambiguous", language=lang, which=which)
    admin = may_act(project, user, via=via)
    theirs = not admin and _asked_for(module, issue, user)
    if not admin and not (theirs and getattr(project, "release_by_requester", False) is True):
        if theirs:
            # THEIR YES IS RECORDED, AND THE ROOM'S QUESTION STAYS FOR AN ADMIN (#448 slice 4)
            return _the_requesters_yes(project, loop, issue, user, head=head, lang=lang)
        # THE QUESTION STAYS OPEN FOR SOMEBODY WHO MAY ANSWER IT (#273). Nothing has closed the
        # loop before this line, so it is still waiting — still chased — and an admin's own
        # "funcionou" lands on it and releases.
        return unauthorized_message(project)
    # WHOSE YES IT WAS, IN THE RECORD THE RELEASE LEAVES (#448 slice 4): the requester's own, where
    # the project lets it count; an admin's after the requester had said it is right; an admin's.
    whose = ("released_by_requester" if not admin
             else "released_after_the_requester" if _the_requester_said_right(project, loop)
             else "released_by_client")
    # THROUGH THE CARD'S DOOR (#448 slice 6): `released`, whose act is the release — `release()`
    # re-asks the workflow whether it is still parked and says, honestly, when it was not. Once the
    # job took it, every copy of the question closes as worked, by the verdict of somebody who may
    # act (#273).
    from beeverforge.lifecycle import CardEvent

    def _release() -> str | None:
        from beeverforge.product.release import release

        ok, why = release(project, issue, approver=user,
                          comment=engine_said(whose, language=lang))
        return None if ok else why

    moved = _at_the_last_gate(project, loop, CardEvent.RELEASED, user=user,
                              facts={"note": ""}, act=_release)
    if moved.answer is not None:
        # THE JOB WAS NO LONGER THERE TO TAKE IT, AND THE VERDICT STILL COUNTS (#273): the question
        # closes as worked whatever the release answered — left open, it would be chased about a
        # release nobody can make any more. Nothing was released, so the record says what was
        # said, `accepted` at the last gate, with why nothing went out — never `released`
        _at_the_last_gate(project, loop, CardEvent.ACCEPTED, user=user,
                          facts={"unreleased": str(moved.answer)[:280], "note": ""})
        return f"{head}{moved.answer}"
    if moved.refused:
        return f"{head}{moved.refused}"
    return head + engine_said("releasing", language=lang, card=ref_label(issue))


def _asked_for(module, issue: str, user: str) -> bool:
    """Whether `user` is the person `issue`'s card records as having asked for it — the rule
    another pass is sent back by (`ProductModule.asked_for`: never a guest, never nobody). False
    for a module that cannot say (an add-on's, a double), and for one that could not read it."""
    asks = getattr(module, "asked_for", None)
    if not callable(asks):
        return False
    try:
        return bool(asks(issue, user))
    except Exception:  # noqa: BLE001 — "could not tell" authorises nobody
        log.info("could not tell whether %s asked for %s", user, ref_label(issue), exc_info=True)
        return False


def _the_requesters_yes(project, loop, issue: str, user: str, *, head: str, lang) -> str:
    """THE CARD'S REQUESTER SAYS IT WORKED, AND THE PROJECT DOES NOT LET THEIR WORD RELEASE IT
    (#448 slice 4, `Project.release_by_requester` off). Their yes is the input the last gate waits
    for, so it is RECORDED rather than refused: their copy of the question closes as `worked`, the
    room's stays open for a product admin, the room is told once (`events.tried_and_right`, per
    card and run), and they hear that it is recorded and who puts it in front of everyone. Before
    this they read "you cannot approve this" about their own change. Never raises."""
    from beeverforge.lifecycle import CardEvent
    from beeverforge.product.voice import requester_said_right

    # THROUGH THE CARD'S DOOR (#448 slice 6): `accepted` at the last gate — their copy closed as
    # worked and the room told, by the door's table, once per card and run
    moved = _at_the_last_gate(project, loop, CardEvent.ACCEPTED, user=user,
                              facts={"who": _name_of(user), "note": ""})
    told = any(name == "tell:tried" and outcome in ("told", "told already")
               for name, outcome in moved.effects)
    from beeverforge.product.module import approvers_of

    return head + requester_said_right(ref=issue, told=told, language=lang,
                                       approvers=approvers_of(project))


def _the_requester_said_right(project, loop) -> bool:
    """Whether the card's requester said "it worked" to THIS asking of the release — a copy asked
    in their conversation, opened with the room's in the same round (the same `ts`), closed as
    `worked` (#448 slice 4). For the record an admin's release leaves. Never raises."""
    try:
        from beeverforge.memory import store as loop_store
        from beeverforge.memory.ledger import ACCEPTANCE, CLOSED, fold
        from beeverforge.product.followup import is_release

        issue = is_release(loop)
        return any(x.kind == ACCEPTANCE and is_release(x) == issue and x.ts == loop.ts
                   and (x.context or {}).get("conversation") and x.state == CLOSED
                   and x.outcome == "worked"
                   for x in fold(loop_store.read(getattr(project, "name", "") or "")))
    except Exception:  # noqa: BLE001 — a plainer record, never a lost release
        log.info("could not read whether the requester said it was right", exc_info=True)
        return False


def _name_of(user: str) -> str:
    """The name the platform's people store knows `user` by, or "" — "the person who asked for
    it" is said then. Never the id itself: an identity provider's key is not a name a room reads.
    Never raises."""
    try:
        from beeverforge.identity.people import PeopleStore

        person = PeopleStore().snapshot().people.get(str(user or ""))
    except Exception:  # noqa: BLE001 — a vaguer sentence, never a lost one
        log.info("could not read the people store for a display name — the room hears \"the "
                 "person who asked for it\"", exc_info=True)
        return ""
    display = str(getattr(person, "display", "") or "").strip()
    return display if display and display != str(user) else ""
