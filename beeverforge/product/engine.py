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

A RELOCATION, NOT A REDESIGN (ADR-0038's word). The judgement is kept line for line, and every
incident comment travelled with the line it explains. `tests/test_the_conversation_is_pinned.py`
pinned it flow by flow against `channel.handle` before any of it moved, and drives THIS module now,
through the neutral `Message`. What changed is the structure the judgement runs in:

    settle  →  intents  →  converse (the answer)  →  gestures  →  staging

— five stages, each a function that takes the one message being answered (`Exchange`) and can be
called on its own. `turn` runs them in that order and nothing else.

ONE WAY OUT (ADR-0051 D13). The engine never calls a channel, and the one callback it takes is not
a way out: `turn(..., progress=)` hears WHAT the turn is doing while it works ("lendo o quadro"),
never anything it says (#395, `product/progress.py`) — presence for a surface that can show it in
place, not a reply, never recorded, never read back to the model. A receipt —
"I am on it" — is a `Reply` of its own kind; a question with buttons is a `Reply` carrying a
`Confirmation`, which each transport renders its own way (ADR-0038 D2): buttons where it has them,
the sentence alone where it has not. What a person says is recorded in the transcript on arrival,
and what the role says is recorded before it is returned — a reply memory has, whatever becomes of
it on the way out (the lesson of ADR-0024's audit).

THE CONVERSATION HAS EXACTLY ONE CONFIRMATION, and where it sits is the design:

    someone describes a need    →  the role answers, and if it heard a REQUEST it drafts
    the draft is shown          →  in the client's words, with any conflict stated FIRST
    the person says yes         →  it is written up for the team

That single "yes" is the PROVENANCE — the record of who wanted this and when. It is asked for in
the conversation with the person who wanted it, rather than on an artefact they would never open.
Anything more is a form; anything less and a requirement enters the corpus that nobody agreed to.

READ IS OPEN, WRITE IS GATED (ADR-0016's model). Asking what the product already promises is not a
privileged operation. Recording a new promise is: only a listed approver's "yes" counts, and an
unauthorised one is answered rather than swallowed — a request that vanishes is indistinguishable
from a broken bot, so the person simply repeats it.

EVERY MESSAGE HAS A PERSON BEHIND IT, AND EACH PERSON THEIR OWN (#266 slice 4). The speaker is a
person of the product with a role in it — client, product admin or engineer (`product/speaker.py`)
— and the role's answer is told which. What a turn stages is staged for that person in that
conversation (`staging.key_for`), so a second person's request in a room no longer displaces the
first's draft; a yes confirms only the speaker's own proposal unless the product lets an admin
accept on the requester's behalf (`confirm.not_theirs`); and a decision the role asked of one
person is closed only by that person, where it was asked. `in_reply_to` is kept in the transcript:
the person's turn records what it replies to, and the role's turn the message it answers.

NOTHING OUTSIDE THIS MODULE CALLS `ProductModule.answer` OR `ProductRole.answer`, and
`tests/test_one_turn_engine.py` walks the package to say so: a second caller of the model's answer
is a second conversation starting over. The factory's own question about a card (`consult`) comes
through here too, for that reason.
"""

from __future__ import annotations

import logging
import re
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from beeverforge.contracts.refs import REF_AS_WRITTEN, canonical_ref, ref_label
from beeverforge.language.assent import asks_to_see_all
from beeverforge.observability import limits
from beeverforge.product import progress as _progress
from beeverforge.product.addressing import without_the_roles_address
from beeverforge.product.authoring import text_digest
from beeverforge.product.confirm import _is_requester, receipt
from beeverforge.product.confirm import confirm as confirm_staged
from beeverforge.product.language import held_in, recorded
from beeverforge.product.staging import (
    PROPOSAL_TTL_SECONDS,
    _expired_recently,
    _proposal_summary,
    a_yes_and_more,
    asked_under,
    asking,
    brings_back,
    consume,
    find_waiting,
    goes_on,
    is_no,
    is_yes,
    key_for,
    lapsed_said_since,
    mention_lapsed,
    peek_lapsed,
    pending_for,
    proposal_token,
    remember,
    requester_of,
    set_aside,
    take_lapsed,
    title_of,
)
from beeverforge.product.voice import (
    admins_must_confirm,
    engine_said,
    only_who_may,
    release_said,
)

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

    def progress(self, stage: str, **counts: int) -> None:
        """THE TURN IS NOW DOING `stage` (#395) — told to whatever surface installed a sink for
        this turn (`turn(..., progress=)`), and to nothing otherwise. NOT the receipt: a receipt
        is one `Reply` per message, said once, "at most once, ever"; a stage is presence, said as
        often as the turn moves on, and never becomes a reply. Stages deeper in the turn — the
        module, and the card loop of #390 (`cards.compose`) — call `product.progress.stage` itself,
        which is the same hook."""
        _progress.stage(stage, **counts)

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

    def close_decisions_if_she_reads_this(self) -> None:
        """A HUMAN SPOKE, SO THE DECISIONS SHE ASKED FOR WERE ANSWERED — once per message.

        BEFORE anything else she says, and before her new reply can open fresh ones: this very
        message is the person responding to what she asked last round. Closing after would either
        close the ones she just opened, or leave last round's open for ever.

        ONLY WHEN THE MESSAGE WILL ACTUALLY REACH HER. The first version closed every open
        decision on ANY inbound message, resting on "a partial answer is safe because she re-asks
        what is still undecided". That holds only if she READS the message — and the intent
        shortcuts (`status`, `triage`, a bare confirmation) answer from data already in hand and
        never reach the model. So a bare "status" silently closed three chased decisions as
        `answered` and nothing would ever ask again: precisely the silent loss the decision ledger
        exists to prevent.

        Deferred to the conversational stage, which is the only one she reads. A message that only
        says "status" leaves the decisions open — one more reminder, which is the cheap
        direction.

        ONLY THE ONES SHE ASKED OF THIS PERSON, HERE (#266 slice 4, ADR-0051 D11). This closed
        every open decision of the project, so one person's "bom dia" answered a decision asked of
        somebody else in another conversation, and nobody was ever chased about it again."""
        if self._closed_decisions:
            return
        self._closed_decisions = True
        if not self.last_asked.the_roles_own():
            # WHAT WAS LAST ASKED HERE WAS THE PLATFORM'S (K2): a "did it work?", a card's held
            # question — this message answers that, not the decisions the role asked before it
            return
        try:
            self.module.close_decisions_answered(
                channel=self.channel,
                **_scoped(self.module.close_decisions_answered, self.thread, self.user))
        except Exception:  # noqa: BLE001 — bookkeeping must never cost the reply
            log.warning("[%s] could not close answered decisions",
                        getattr(self.project, "name", "?"), exc_info=True)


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


def _accepts(fn, name: str) -> bool:
    """Whether `fn` declares the keyword `name` — by name, or through `**kwargs`. Read from the
    signature, like `_accepts_intake` and for its reason: a double or an add-on's module written
    before the keyword existed is called exactly as before, and a `TypeError` raised INSIDE a real
    call is never mistaken for a missing keyword."""
    import inspect

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return True
    return name in params or any(p.kind is inspect.Parameter.VAR_KEYWORD
                                 for p in params.values())


def _scoped(verb, conversation: str, person: str) -> dict:
    """The conversation and the person a decision verb is scoped to (#266 slice 4) — `{}` for a
    module whose verb predates the scope, which keeps the rule it always had."""
    return ({"conversation": conversation, "person": person}
            if _accepts(verb, "person") and _accepts(verb, "conversation") else {})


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
    """The stages (`_stages`), and after what they say the one line about a proposal that lapsed,
    when this message is the one that owes it (#1012). Nothing said means nothing added.

    OR THE CONVERSATION'S OWN SESSION, when the project chose one (ADR-0061). Who answers is all
    that changes: what `turn` does before and after this is the same for both."""
    from beeverforge.roles import session

    if session.chosen(ex.project):
        # A CONVERSATION A QUESTION OPENED TOO (#1276): the session is told the question with each
        # message and answers it by its id, and a turn that leaves it open says so
        # (`roles/open_questions.py`)
        from beeverforge.product import carried_over

        carried_over.take(ex)
        return session.answer(ex, arrival_ts=arrival_ts, again=ex.again)
    ex.lapsed_note = ""
    ex.lapsed_key = ""
    said = _stages(ex, arrival_ts=arrival_ts)
    # WHAT A YES FILED (K3) travels on the executor's sentence; kept before a note is added to it
    ex.filed = list(getattr(said, "filed", ()) or ex.filed)
    # …AND WHAT IT PERFORMED, card by card (the sandbox check of 2026-12-12)
    ex.performed = list(getattr(said, "performed", ()) or ex.performed)
    note = ex.lapsed_note
    if not note or not said:
        return said
    if ex.lapsed_key:
        mention_lapsed(ex.lapsed_key, project=ex.project)
        # THE LINE ASKS ABOUT THE LAPSED DRAFT (K2): a bare yes right after it brings it back
        from beeverforge.product import last_asked

        ex.asks = ex.asks or last_asked.mark(last_asked.STAGED, "lapsed")
    if isinstance(said, Reply):
        return said.model_copy(update={"text": f"{said.text}\n\n{note}"})
    return f"{said}\n\n{note}"


def _stages(ex: Exchange, *, arrival_ts: str = "") -> Reply | str | None:
    """The stages, in their order — and the order is the judgement."""
    # ---- what she asked last is answered first --------------------------------------------------
    # A staged proposal, an open delivery, an expired proposal. What is left below is what the
    # conversation does with a message that answered nothing — typed intents, then the
    # conversation with its staged drafts.
    # ONE "WHAT WAS LAST ASKED HERE" FOR EVERY SETTLER (K2): read from the newest line the role
    # or the platform said before this message, and only when a settler asks
    from beeverforge.product import last_asked

    ex.last_asked = last_asked.Reader(ex.project, ex.thread, before=arrival_ts,
                                      speaker=ex.user)
    settled = settle(ex.project, text=ex.text, user=ex.user, thread=ex.thread, module=ex.module,
                     channel=ex.channel, fingerprint=ex.fingerprint, on_it=ex.on_it, via=ex.via,
                     asked=ex.last_asked)
    ex.lapsed_note = settled.note
    ex.lapsed_key = settled.lapsed_key
    ex.asks = settled.asks or ex.asks
    if settled.not_yet:
        # "NOT YET" AT THE LAST GATE IS ANOTHER PASS, NEVER A PROMISE (#448 slice 4) — staged here,
        # where the conversation it is drafted from can be read
        offered = _offer_another_pass(ex, settled.not_yet, arrival_ts=arrival_ts)
        if offered is not None:
            return offered
    if settled.reply is not None:
        return settled.reply
    waiting = settled.waiting
    ex.replacing = waiting or settled.rejected

    # ---- the answer to the question a card was held on (#383) ----------------------------------
    # BEFORE the intents and the conversation: the person was just asked one thing, and this
    # message is their answer — it goes straight to the card's redraft, never into a whole new
    # turn of the role (see `cards.hold_question`)
    if not waiting:
        resumed = resume_card(ex, arrival_ts=arrival_ts)
        if resumed is not None:
            return resumed

    # ---- an explicit ASK for one of the things this role does on its own -----------------------
    done = intents(ex)
    if done:
        return done

    # ---- everything else is a conversation ----------------------------------------------------
    answer = converse(ex, waiting, arrival_ts=arrival_ts)
    if isinstance(answer, str):
        return answer

    return _the_reply(ex, answer)


# ── the reply, and what became of the acts it announced (2026-12-13) ────────────────────────────

#: The acts that are the role's OWN NOTE about its reply — a plan laid out, a decision asked for —
#: and no claim to the person: the reply is the answer they asked for, and one of these lost twice
#: leaves it standing, with the line that says the note was not kept.
_ITS_OWN_NOTES = frozenset({"plan", "decision"})

#: The acts a model DRAFTS before they are offered. One that came to nothing is not drafted again
#: for the second reply: the same conversation gives the same draft, and the person waits for it.
_DRAFTED_FIRST = frozenset({"request", "defect", "ticket", "adjust", "refine"})


def _the_reply(ex: Exchange, answer) -> Reply | str | None:
    """WHAT THE PERSON READS: the role's reply and what its acts came to — NEVER THE REPLY'S CLAIM
    OF AN ACT THE PLATFORM DID NOT DO (the sandbox check of 2026-12-13).

    THE CLAIM STOOD IN FRONT OF THE REFUSAL. "O seu sim é a aceitação dessa entrega", then "não há
    o que aceitar": every act refused before its yes was said as the reply and then why not, and a
    lost marker's line stood under the sentence that claimed it. Now an act not done — refused
    (`Undone`), or written so no reader could take it (`ProductAnswer.lost_acts`) — has the role
    write its reply AGAIN, once, told what was not done and why, and what it had asked this person
    last (`_said_again`); the platform's own sentence says what happened. The second reply is read
    like the first: it may propose the right act, or the lost one written right. One that claims an
    act not done again, or that did not come, is not said: the platform's sentence stands alone.

    A QUESTION NOBODY READ WAS NOT ASKED: the decisions are recorded only with the reply that is
    said. What it told the operators was told, and is said."""
    lost = [a for a in getattr(answer, "lost_acts", None) or []]
    if lost:
        # BEFORE ANYTHING OF IT IS DONE: a reply with one act lost may carry another that would be
        # staged, and the reply written again carries both
        again = _said_again(ex, answer, _not_done_said(ex, lost))
        if again is None or getattr(again, "lost_acts", None):
            return _with_a_lost_act(ex, again or answer)
        return _acted(ex, again, asked_again=True)
    moved = _overtaken(ex, answer)
    if moved:
        # WHAT IT WAS ABOUT TO REPORT IS NO LONGER SO (2026-12-14): the card was merged while the
        # role wrote that it had not been, and the operators were told so. Read again, said again
        again = _said_again(ex, answer, "", note=_IT_MOVED_NOTE.format(
            said=str(answer.text or "").strip() or "(only the marker)", now="; ".join(moved)))
        if again is not None and not getattr(again, "lost_acts", None):
            return _acted(ex, again, asked_again=True)
        return _acted(ex, answer)
    named = _named_and_not_marked(ex, answer)
    missing = [] if named else _asked_and_not_staged(ex, answer)
    if missing and getattr(answer, "gesture", "") in ("waits", "queue"):
        # THE CARDS THE PERSON ASKED TO QUEUE ARE THE PLATFORM'S TO COMPARE (2026-12-14): a wait
        # and a card to queue were asked in one message, the reply answered the wait and put the
        # queue off. Asked once more, told which; a second reply that still leaves one out has it
        # named under the proposal
        again = _said_again(ex, answer, "", note=_EVERY_ACT_NOTE.format(
            said=str(answer.text or "").strip() or "(only the marker)",
            cards=", ".join(ref_label(n) for n in missing)))
        if again is not None and not getattr(again, "lost_acts", None):
            _mark_not_staged(again, _asked_and_not_staged(ex, again))
            for held in _held_against_the_record(ex, again):
                again.text = held.out_of(again.text)
            return _acted(ex, again, asked_again=True)
    _mark_not_staged(answer, missing)
    if not named and _claims_unwritten(ex, answer):
        return _without_the_claim(ex, answer)
    if not named:
        against = _held_against_the_record(ex, answer)
        if against:
            return _from_the_record(ex, answer, against)
    if named:
        # THE CARDS THE PERSON ASKED FOR ARE THE ACT (the queue of 2026-12-14): "put #12 right
        # after #11" was answered with a sentence that named #12 over a marker that named none,
        # six times, and each time the platform planned a queue of five others. Asked once more
        # with the marker that names them; a second reply that still names none means the start of
        # the agreed work, and its proposal says which named card it leaves out
        again = _said_again(ex, answer, "", note=_NAME_THE_CARDS_NOTE.format(
            said=str(answer.text or "").strip() or "(only the marker)",
            cards=", ".join(ref_label(n) for n in named)))
        if again is not None and not getattr(again, "lost_acts", None):
            return _acted(ex, again, asked_again=True)
    return _acted(ex, answer)


def _held_against_the_record(ex: Exchange, answer) -> list:
    """What the reply says that the platform's record settles otherwise (`known`): an agreement
    offered over open questions, a place it knows asked for."""
    from beeverforge.product import known

    return known.against_the_record(ex.module, answer, asked=ex.text,
                                    conversation=ex.conversation, where=ex.thread,
                                    language=ex.lang)


def _from_the_record(ex: Exchange, answer, against: list) -> Reply | str | None:
    """The reply written again with the record in front of the role, once; one that says the same
    again, or that did not come, has that sentence replaced by the platform's."""
    log.info("BEEVERFORGE_PRODUCT_REPLY_HELD project=%s — %s", getattr(ex.project, "name", "?"),
             "; ".join(a.note for a in against)[:300])
    again = _said_again(ex, answer, "", note=_THE_RECORD_NOTE.format(
        said=str(answer.text or "").strip(), record="; ".join(a.note for a in against)))
    if again is None or getattr(again, "lost_acts", None):
        again = answer
    else:
        against = _held_against_the_record(ex, again)
    for a in against:
        again.text = a.out_of(again.text)
    return _acted(ex, again, asked_again=True)


#: What the role is told when its reply offers, or asks for, what the record already settles.
_THE_RECORD_NOTE = (
    "[YOUR REPLY WAS NOT SENT: {record}. You wrote:\n«{said}»\nWrite your reply to the person's "
    "message again, whole, as if the first had never been written, with the same markers where it "
    "had any. Do not mention this note.]")


def _state_now(ex: Exchange, card: str):
    """The card's state READ NOW, by the one reading (`card_state.of`) — None for no card, and when
    it could not be read: a notice is never held back for what could not be read."""
    from beeverforge.runtime import card_state

    if not card:
        return None
    try:
        return card_state.of(ex.project, card)
    except Exception as exc:  # noqa: BLE001 — the notice goes as it was written
        log.info("[%s] the state of %s could not be read before a notice (%s)",
                 getattr(ex.project, "name", "?"), card, str(exc)[:160])
        return None


def _moved_past(ex: Exchange, card: str, now) -> str:
    """What `card` is now, in a clause, when it was merged or closed AFTER the role's files were
    read for this turn — "" when it was not, or what the files said of it is not known."""
    from beeverforge.runtime import card_state

    past = (card_state.MERGED, card_state.CLOSED)
    if now is None or now.kind not in past:
        return ""
    model = vars(ex.module).get("_product_model") if hasattr(ex.module, "__dict__") else None
    states = ((getattr(model, "now", None) or {}).get(getattr(ex.project, "name", ""))
              or {}).get("states") or {}
    given = (states.get(canonical_ref(card)) or {}).get("kind")
    return "" if given is None or given in past else card_state.said(now, language=ex.lang)


def _named_cards(ex: Exchange, card: str, said: dict) -> list[str]:
    """The card a notice is about and every other card its text names."""
    from beeverforge.ops import notice

    return notice.named_cards({"card": card, "seen": said.get("seen", "")})


def _what_it_rests_on(ex: Exchange, card: str, said: dict) -> dict:
    """The state of every card a notice names, as the board reads it now, kept with the notice so
    that it is held against the board later (`ops.notice.changes_since`). `{}` when the board could
    not be read: the notice is raised all the same, as it was."""
    from beeverforge.ops import notice
    from beeverforge.product.board import read_board

    try:
        tickets, error = read_board(ex.project, limit=0)
        return {} if error else notice.readings(tickets, _named_cards(ex, card, said))
    except Exception as exc:  # noqa: BLE001 — raised without the readings
        log.info("[%s] the cards a notice names could not be read (%s)",
                 getattr(ex.project, "name", "?"), str(exc)[:160])
        return {}


def _notice_card(ex: Exchange, said: dict) -> str:
    return str(said.get("card") or (getattr(ex, "context", None) or {}).get("card") or "")


def _overtaken(ex: Exchange, answer) -> list[str]:
    """What each card the reply's notices are about IS NOW, for the ones that moved past what the
    role read — `[]` when every notice still stands."""
    moved = []
    for said in getattr(answer, "notices", None) or []:
        card = _notice_card(ex, said)
        past = _moved_past(ex, card, _state_now(ex, card))
        if past:
            moved.append(past)
    return list(dict.fromkeys(moved))


def _withdraw_what_moved(ex: Exchange) -> list[str]:
    """The line of each notice the product owner raised, in any conversation, whose WHOLE cause the
    board now contradicts — the card it is about closed since (`ops.notice.withdraw_what_moved`).
    A notice only partly stale stays, and is shown with the state now. Never raises."""
    from beeverforge.ops import notice
    from beeverforge.product.board import read_board

    try:
        tickets, error = read_board(ex.project, limit=0)
        if error:
            return []
        return notice.withdraw_what_moved(ex.project, tickets, language=ex.lang,
                                          conversation=ex.thread)
    except Exception as exc:  # noqa: BLE001 — a notice left open costs the operators one look
        log.info("[%s] whether a notice rests on a card that moved could not be read (%s)",
                 getattr(ex.project, "name", "?"), str(exc)[:160])
        return []


def _withdraw_what_the_merge_overtook(ex: Exchange) -> list[str]:
    """The line of each notice of this conversation taken back because its card, which stood at its
    merge when it was raised, is merged now (`ops.notice.overtaken`)."""
    from beeverforge.ops import notice
    from beeverforge.runtime import card_state

    lines = []
    for token, record in notice.overtaken_by_the_merge(ex.project, conversation=ex.thread):
        now = _state_now(ex, str(record["card"]))
        if now is not None and now.kind in (card_state.MERGED, card_state.CLOSED):
            lines.append(notice.overtaken(ex.project, token=token, record=record, language=ex.lang,
                                         state=card_state.said(now, language=ex.lang)))
    return [x for x in lines if x]


#: What the role is told when the card it reports on moved while it wrote.
_IT_MOVED_NOTE = (
    "[YOUR REPLY WAS NOT SENT AND THE OPERATORS WERE NOT TOLD: the card was read again just now, "
    "and it is not what you read — {now}. You wrote:\n«{said}»\nWrite your reply to the person's "
    "message again, whole, as if the first had never been written, from what the card is now. "
    "Report it to "
    "the operators only if something is still wrong with that.]")


def _claims_unwritten(ex: Exchange, answer) -> bool:
    """Whether the reply says something was written that was not — READ BY A MODEL, only when the
    word list met a claim on this turn (which wrote nothing), against what the platform recorded in
    this conversation (`ProductModule.claims_what_was_not_written`). Anything but a plain "false" —
    a true one, an honest reference to an earlier write, a doubt, a model that could not answer, a
    module with no such reading — leaves the reply as it is, and the log says it (ADR-0031: a wrong
    correction contradicts the role in front of the person)."""
    from beeverforge.product.voice import claims_a_write

    claim = claims_a_write(str(getattr(answer, "text", "") or ""))
    judge = getattr(ex.module, "claims_what_was_not_written", None)
    if not claim or not ex.claim or not callable(judge):
        return False
    verdict = judge(answer.text, claim=claim, record=_what_was_written_here(ex))
    log.warning("BEEVERFORGE_PRODUCT_CLAIM_JUDGED project=%s claim=%r verdict=%s",
                getattr(ex.project, "name", "?"), claim, verdict or "unread")
    return verdict == "false"


def _what_was_written_here(ex: Exchange) -> str:
    """What every yes of this conversation did, as the platform recorded it, for whoever reads a
    claim of it. Said as not known when it could not be read."""
    from beeverforge.memory import transcript
    from beeverforge.product.facts import render_written

    try:
        return render_written(transcript.rows_of(ex.project, ex.thread))
    except Exception as exc:  # noqa: BLE001 — unread is said, never "nothing was written"
        log.info("[%s] what was written in %s could not be read (%s)",
                 getattr(ex.project, "name", "?"), ex.thread, str(exc)[:160])
        return "(the record of this conversation could not be read: what was written is not known)"


def _without_the_claim(ex: Exchange, answer) -> Reply | str | None:
    """The reply whose claim of a write is false. Beside an act it proposes, the sentence goes and
    the platform says that nothing is written yet: the proposal is what the person needed. On its
    own, the role writes it again once, told that nothing was written — most often the act it did
    not stage is then proposed — and a reply that still claims it stands with the line that it was
    not recorded."""
    from beeverforge.product.voice import claim_not_written

    if _announced(answer):
        answer.text = claim_not_written("proposed", language=ex.lang)
        return _acted(ex, answer)
    again = _said_again(ex, answer, "", note=_NOT_WRITTEN_NOTE.format(
        said=str(answer.text or "").strip()))
    if again is None or getattr(again, "lost_acts", None):
        again = answer
    if not _announced(again) and (again is answer or _claims_unwritten(ex, again)):
        again.text = "\n\n".join((str(again.text or "").strip(),
                                   claim_not_written("alone", language=ex.lang)))
    for held in _held_against_the_record(ex, again):
        again.text = held.out_of(again.text)
    return _acted(ex, again, asked_again=True)


#: What the role is told when its reply says something was written and nothing was.
_NOT_WRITTEN_NOTE = (
    "[YOUR REPLY WAS NOT SENT: it says that something was recorded, and NOTHING WAS WRITTEN with "
    "this message. You wrote:\n«{said}»\nWrite your reply to the person's message again, whole, as "
    "if the first had never been written. If they decided or confirmed something that has to be "
    "written — what cards wait for, cards for the queue, a decision — say you will prepare it and "
    "end with its marker, one [[ESPERA: …]] line per card: the platform then shows it and asks for "
    "their yes. If there is nothing to write, answer without saying or implying that anything was "
    "recorded with this message. What an earlier yes wrote is in `decisions.md`, card by card.]")


def _named_and_not_marked(ex: Exchange, answer) -> list[str]:
    """The cards waiting to be queued that the person, or the role's own sentence, names beside a
    marker that only starts the agreed work — `[]` when there is none, or the board cannot say
    where they are."""
    from beeverforge.product import queueing

    if getattr(answer, "gesture", "") != "queue" or _queue_acts(answer):
        return []
    named = sorted(_cards_a_sentence_names(ex.text) | _cards_a_sentence_names(answer.text))
    found = queueing.where(ex.module, named) if named else None
    return [ref for ref, stage, _column in (found or {}).values() if stage == queueing.BACKLOG]


def _asked_and_not_staged(ex: Exchange, answer) -> list[str]:
    """The cards the PERSON'S message asks to put in the queue (`queueing.asked_to_queue`) that no
    queue marker of the reply names — `[]` for a reply with no act, for one whose queue is a
    selection in words (its cards are found after the reply), and when nothing is missing."""
    from beeverforge.product import queueing

    if not getattr(answer, "gesture", ""):
        return []
    asked = queueing.asked_to_queue(ex.text)
    if not asked:
        return []
    written: set[str] = set()
    for act in [*_queue_acts(answer), *(getattr(answer, "queue_left", None) or [])]:
        if act.get("select"):
            return []
        written |= {canonical_ref(r).upper() for r in queueing.refs_of(act.get("numbers"))}
        if act.get("anchor"):
            written.add(canonical_ref(act["anchor"]).upper())
    return [ref for ref in asked if canonical_ref(ref).upper() not in written]


def _mark_not_staged(answer, missing: list[str]) -> None:
    """`missing` said where it belongs: beside what cards wait for, or alone, the queue goes in the
    proposal, so a card left out is one the reply did not prepare; beside any other act, one
    proposal cannot hold it, and it is named with the other acts it holds no room for."""
    if not missing:
        return
    if getattr(answer, "gesture", "") in ("waits", "queue", "accept"):
        answer.asked_not_staged = list(missing)
        return
    answer.queue_left = [*(answer.queue_left or []), {"numbers": ", ".join(missing)}]
    if "queue" not in (answer.acts_left or []):
        answer.acts_left = [*(answer.acts_left or []), "queue"]


#: What the role is told when the person asked for cards in the queue its reply does not stage.
_EVERY_ACT_NOTE = (
    "[YOUR REPLY WAS NOT SENT: the person's message also asks to put {cards} in the queue, and "
    "your reply has no [[FILA: …]] marker for it. You wrote:\n«{said}»\nWrite your reply to the "
    "person's message again, whole, as if the first had never been written, with a marker for "
    "EVERY act they asked for — [[FILA: …]] beside [[ESPERA: …]] is one proposal. Never say that "
    "only one thing can be proposed at a time. If they did not ask for that card in the queue, "
    "write your reply as it was. Do not mention this note.]")

#: THE ROLE'S OWN "ONE AT A TIME" (2026-12-14): never true of what cards wait for beside the queue,
#: and of anything else the platform says itself, naming what is left out (`_later`).
_ONE_AT_A_TIME = re.compile(
    r"\bone (?:thing|act|action|proposal|request|decision|change|step)s? at a time\b|"
    r"\bone at a time\b|\bonly (?:propose|prepare|stage|do|handle) one\b|"
    r"\buma (?:coisa|proposta|ação|acção|decisão|alteração|mudança|de) (?:de )?cada vez\b|"
    r"\bu(?:m|ma) de cada vez\b|\bsó (?:posso|consigo|dá para|é possível) (?:propor|preparar|"
    r"fazer|tratar|registar|registrar) (?:uma|um)\b", re.IGNORECASE)


def _without_one_at_a_time(text: str) -> str:
    """`text` without its sentences that say only one thing can be proposed at a time."""
    text = str(text or "")
    if not _ONE_AT_A_TIME.search(text):
        return text
    kept = []
    for paragraph in re.split(r"\n\s*\n", text):
        sentences = re.split(r"(?<=[.!?])\s+", paragraph)
        kept.append(" ".join(x for x in sentences if not _ONE_AT_A_TIME.search(x)).strip())
    return "\n\n".join(x for x in kept if x)


def _later(ex: Exchange, answer, *, also: tuple[str, ...] = ()) -> str:
    """What the message asked for that the proposal below does not hold, each named with why
    (`voice.not_in_this_proposal`), and a blank line — "" for nothing. `also` are acts the caller
    knows it leaves out (an order beside the queue)."""
    from beeverforge.product import queueing
    from beeverforge.product.voice import not_in_this_proposal, one_act_at_a_time

    acts = [*(getattr(answer, "acts_left", None) or []), *also]
    cards = [ref_label(n) for act in getattr(answer, "queue_left", None) or []
             for n in queueing.refs_of(act.get("numbers"))]
    asked = [ref_label(n) for n in getattr(answer, "asked_not_staged", None) or []]
    said = not_in_this_proposal(acts, cards=cards, asked=asked, language=ex.lang)
    if not said and getattr(answer, "acts_not_staged", 0):
        said = one_act_at_a_time(language=ex.lang)
    return f"{said}\n\n" if said else ""


def _acted(ex: Exchange, answer, *, asked_again: bool = False,
           before: str = "") -> Reply | str | None:
    """The answer's acts done, and what is said: the reply whole, what it proposes, or — for an act
    refused — the reply written again (`asked_again`: not a third time) over the platform's
    sentence. `before` is the platform's sentence about an act of the reply this one replaced."""
    # THE ROLE'S OWN "ONE AT A TIME" IS NEVER SAID: the platform names what it leaves out
    if getattr(answer, "text", None):
        answer.text = _without_one_at_a_time(answer.text)
    # THE PLAN FIRST: a draft of one of its items is linked to it (`_plan_link`)
    _record_the_plan(ex.project, ex.thread, ex.user, answer)
    notices = [*_tell_the_operators(ex, answer), *_write_what_is_outside(ex, answer)]
    # THE EVIDENCE OF A CARD'S TESTS, read and written by the platform under the reply
    evidence, to_run = _the_test_evidence(ex, answer)
    notices = [*notices, *evidence]
    withdrawn = [*_withdraw_what_the_merge_overtook(ex), *_withdraw_what_moved(ex)]
    if withdrawn:
        answer.text = "\n\n".join(x for x in (str(answer.text or "").strip(), *withdrawn) if x)
    offered = _what_its_acts_came_to(ex, answer)
    if isinstance(offered, Undone) and (answer.text or "").strip():
        why = _sentence(offered.alone)
        log.info("BEEVERFORGE_PRODUCT_CLAIM_REPLACED project=%s act=%s asked_again=%s — the reply "
                 "announced an act that was not done: %s",
                 getattr(ex.project, "name", "?"), getattr(answer, "gesture", "") or "draft",
                 asked_again, why[:160])
        again = None if asked_again else _said_again(ex, answer, why)
        if again is not None and not getattr(again, "lost_acts", None) and not (
                _announced(again) in _DRAFTED_FIRST and _announced(again) == _announced(answer)):
            if notices:
                # THE OPERATORS WERE TOLD ONCE, by the reply this one replaces — and its evidence
                # was read once
                again.notices, again.tests_of, again.outside = [], [], []
                again.tests_filed = []
            return _joined(_acted(ex, again, asked_again=True, before=why),
                           tail=[*notices, *withdrawn])
        return "\n\n".join(dict.fromkeys(x for x in (before, why, *notices, *withdrawn) if x))
    _record_the_decisions(ex, answer)
    if not offered:
        said = "\n\n".join(x for x in (str(answer.text or "").strip(), before) if x)
        # WHAT THE PERSON ASKED OF THE BOARD IS SAID IN THE BOARD'S WORDS, whatever the reply left
        # out (`board_claims.facts`)
        from beeverforge.product import board_claims

        board_said = _the_boards_facts(ex, said)
        if board_said and board_claims.states_a_merge(board_said.split("\n"), ex.lang):
            # THE PLATFORM'S LINE IS THE ONE STATEMENT OF THE MERGE (column, who, by hand): the
            # model's own sentence about it would say it twice
            said = board_claims.without_the_merge(said)
        said = "\n\n".join(x for x in (said, board_said,
                                        _the_story_facts(ex, said), _the_list_said(ex)) if x)
        # ONE QUESTION A REPLY: the run is offered for a yes when no act of the reply asks for one
        return _offer_the_test_run(ex, said, to_run) if to_run is not None else said
    # what is proposed ends with its question: the sentence about the act not done goes first
    return _joined(offered, head=before)


def _the_boards_facts(ex: Exchange, said: str) -> str:
    """THE BOARD'S FACTS FOR WHAT THE PERSON ASKED OF IT (the re-check of 2026-12-14): asked what
    still needed their approval, the reply listed a requirement's open questions and none of the
    cards ready and awaiting it. The cards awaiting approval, the queue, a card's place or state —
    each in the platform's sentence, read from the board the turn's files were written from, under
    the reply; one the reply already says in those words is not said again. "" for a message that
    asks none of it."""
    from beeverforge.product import board_claims

    lines = [x for x in board_claims.facts(ex.module, ex.text, ex.lang,
                                           merged_by=_who_merged(ex)) if x not in said]
    lines += [x for x in _what_was_asked_outside(ex) if x not in said]
    return "\n".join(lines)


def _who_merged(ex: Exchange):
    """The reader of who merged a card by hand, from its record (`story.who_merged`): "" for a
    card whose record names nobody or could not be read (said in the log)."""
    from beeverforge.lifecycle import record, story

    def of(card: str) -> str:
        try:
            return story.who_merged(record.read(record.keyed_sink(), ex.project.name, card))
        except Exception as exc:  # noqa: BLE001 — the line is said without the person
            log.info("[%s] who merged #%s could not be read (%s)",
                     getattr(ex.project, "name", "?"), card, str(exc)[:160])
            return ""

    return of


def _what_was_asked_outside(ex: Exchange) -> list[str]:
    """WHAT WAS WRITTEN DOWN FOR SOMEBODY OUTSIDE ABOUT THE CARDS THE PERSON ASKED ABOUT, open or
    closed (`outside.told`): asked where a card is, the reply said it saw no sign that a request
    to the network team had been registered — it had, and had been marked done a minute later. The
    lines are the ledger's, said when and by whom, under the reply. `[]` for a message that asks
    about no card."""
    from beeverforge.product import board_claims, outside

    wanted = board_claims.asked(ex.text)
    return outside.told(ex.project, [*wanted.states, *wanted.places], language=ex.lang)


def _joined(said: Reply | str | None, *, head: str = "", tail=()) -> Reply | str | None:
    """`said` with the platform's own lines around it, its options kept: a proposal interpolated
    into a plain string was posted twice."""
    lines = [x for x in tail if x]
    if not said or not (head or lines):
        return said
    text = "\n\n".join(x for x in (head, _text_of(said), *lines) if x)
    return said.model_copy(update={"text": text}) if isinstance(said, Reply) else text


def _what_its_acts_came_to(ex: Exchange, answer) -> Reply | str | None:
    """What the reply's acts came to — a proposal with its question, a question of the platform's,
    an act not done (`Undone`) — or None for a reply that announces none.

    A QUESTION ends with the reply. A REQUEST becomes a draft, shown back for the one confirmation
    — this is the only route from a conversation to something written down, and without it the whole
    write path is unreachable from the conversation: every message would get a polite answer and
    nothing would ever be recorded. A GESTURE the role read comes first, in its own order."""
    reopened = _reopen_what_was_settled(ex, answer)
    if reopened is not None:
        return reopened
    offered = _offer_the_answer(ex, answer) or gestures(ex, answer) or staging(ex, answer)
    announced = _announced(answer)
    if offered is None and announced:
        # NOTHING CAME OF IT AND NOTHING WAS SAID: a draft the drafter refused, a "fact" that is a
        # question. The reply announced it, so it is an act not done like any other
        from beeverforge.product.voice import acts_not_done

        return undone("", acts_not_done([announced], language=ex.lang, shape="unprepared"))
    # A PROPOSAL MADE AGAIN AFTER A YES THAT CHANGED IT SAYS ONLY WHAT CHANGED (2026-12-12);
    # anything else is returned WHOLE and untouched, so the confirmation it carries survives
    return _only_what_changed(ex, answer, offered)


def _announced(answer) -> str:
    """The act the reply announced, by the name the platform's sentences give it
    (`voice.acts_not_done`) — "" for a reply that announced none."""
    from beeverforge.product.role import ACT_FILE_OF_GESTURE

    gesture = str(getattr(answer, "gesture", "") or "")
    if gesture:
        return ACT_FILE_OF_GESTURE.get(gesture, gesture)
    return next((act for act, said in (
        ("defect", getattr(answer, "is_defect", False)),
        ("ticket", getattr(answer, "is_ticket", False)),
        ("order", getattr(answer, "is_reorder", False)),
        ("request", getattr(answer, "is_request", False))) if said), "")


def _sentence(text: str) -> str:
    """A platform sentence written to follow a reply, standing on its own."""
    text = str(text or "").strip()
    return text[:1].upper() + text[1:]


def _not_done_said(ex: Exchange, lost: list[str]) -> str:
    from beeverforge.product.voice import acts_not_done

    return acts_not_done(lost, language=ex.lang, shape="alone")


def _with_a_lost_act(ex: Exchange, answer) -> Reply | str | None:
    """A reply whose act no reader could take, twice: only what was not done is said — except for
    the role's own notes (`_ITS_OWN_NOTES`), where the reply is the answer and the line goes under
    it, and the rest of its acts are done as ever."""
    lost = list(getattr(answer, "lost_acts", None) or [])
    if set(lost) <= _ITS_OWN_NOTES:
        _say_what_was_not_done(ex, answer)
        return _acted(ex, answer, asked_again=True)
    notices = [*_tell_the_operators(ex, answer), *_write_what_is_outside(ex, answer)]
    return "\n\n".join(x for x in (_not_done_said(ex, lost), *notices) if x)


def _said_again(ex: Exchange, answer, why: str, *, note: str = ""):
    """The role's reply written AGAIN, told that an act of the first was not done and `why`, and
    what it had asked this person last — or None when it could not be. ONE MODEL CALL, only for a
    reply that announced an act the platform did not do; not shown while it is written. Never
    raises: the platform's sentence is enough."""
    from beeverforge.product import streaming

    if ex.ask_again is None:
        return None
    said = str(getattr(answer, "text", "") or "").strip() or "(only the marker)"
    note = note or _NOT_DONE_NOTE.format(said=said, why=why, asked=_asked_last(ex))
    try:
        ex.progress("answering")
        with streaming.unheard():
            again = ex.ask_again(note)
    except Exception:  # noqa: BLE001 — the platform's sentence is said alone
        log.warning("BEEVERFORGE_PRODUCT_NOT_SAID_AGAIN project=%s — the role could not write its "
                    "reply again without the act that was not done; the platform's sentence is "
                    "said alone", getattr(ex.project, "name", "?"), exc_info=True)
        return None
    if not getattr(again, "ok", False) or not str(getattr(again, "text", "") or "").strip():
        log.warning("BEEVERFORGE_PRODUCT_NOT_SAID_AGAIN project=%s (%s) — the platform's sentence "
                    "is said alone", getattr(ex.project, "name", "?"),
                    str(getattr(again, "error", "") or "nothing was written")[:160])
        return None
    return again


#: What the role is told when an act its reply announced was not done. It names the reply, so the
#: model knows which claim goes; the platform's sentence, so it is not said twice; and what was
#: asked last, because the act is most often a bare yes read as the answer to something else.
_NOT_DONE_NOTE = (
    "[THE PLATFORM DID NOT DO THE ACT YOUR REPLY ANNOUNCED, so that reply was not sent. You "
    "wrote:\n«{said}»\nWhat happened instead, which the platform says to the person in these "
    "words, beside your new reply:\n«{why}»\n{asked}Write your reply to the person's message "
    "again, whole, as if the first had never been written. Never say, announce or imply that the "
    "act was done or is being done, and do not repeat the platform's words. If what they wrote "
    "answers what you had asked LAST, do what you had offered. End with a marker only for an act "
    "they asked for that is not the one refused, or for one you wrote wrong and now write right.]")


#: What the role is told when its reply names cards over a marker that names none. English, as
#: everything the role reads.
_NAME_THE_CARDS_NOTE = (
    "[YOUR REPLY WAS NOT SENT: it names {cards} and ends with [[FILA]], which starts the agreed "
    "work and puts NO named card in the queue — the platform would propose other cards. You "
    "wrote:\n"
    "«{said}»\nWrite your reply to the person's message again, whole, as if the first had never "
    "been written. If they asked for those cards to go in the queue, end with "
    "[[FILA: <the cards>; <where>]] — `primeiro`, `antes de <card>`, `depois de <card>`, `no "
    "fim` — exactly the ones they asked for, where they said. If they asked a question, answer it "
    "with no marker. Keep [[FILA]] only when they asked for the agreed work to start and named no "
    "card for it.]")


def _asked_last(ex: Exchange) -> str:
    """What the role, or the platform, asked this person last in this conversation, for the note
    — "" when the record does not say."""
    asked = ex.last_asked.asked
    words = " ".join(str(getattr(asked, "text", "") or "").split())
    return (f"The last line said to this person, and so what you had asked LAST, was:\n"
            f"«{words[-600:]}»\n" if words else "")


# ── stage 1: settle — the message read as an ANSWER to what the role asked last ─────────────────

@dataclass(frozen=True)
class Settled:
    """What one message settled BEFORE it is read as conversation.

    `reply` is the sentence to say when the message answered something the role had asked — a
    staged proposal (a yes, or a no), an open delivery ("did it work?"), or a proposal that
    expired while the person was away — or the proposal its answer staged, with its options: a
    delivery that did not work is a defect for their yes (#448 slice 5). `None` means the message
    settled nothing and the turn goes
    on to intents and conversation, carrying `waiting`: the proposal still staged, or None once a
    rejection destroyed it. ONE fact per value: `reply=None` never means "stay quiet" — a branch
    with nothing to say answers "" and the caller stays quiet on that, exactly as it always did.

    ONLY WHAT A CALLER READS. The key the proposal is staged under travelled here for one day and
    was read by nobody — every consume happens inside this stage — so it went; a field nothing
    reads is a promise the next reader keeps for it.
    """

    reply: Reply | str | None
    waiting: dict | None
    #: THE CARD WHOSE CHANGE, AT THE LAST GATE, A PERSON SAID IS NOT RIGHT YET (#448 slice 4) —
    #: `_answer`, which holds the whole exchange, stages another pass on it from the conversation
    #: (`_offer_another_pass`), and `reply` is what is said where none can be staged. "" otherwise.
    not_yet: str = ""
    #: THE PROPOSAL THIS MESSAGE'S "NO" TOOK OFF THE TABLE (#661) — a conditional yes is a
    #: rejection, and it is usually a correction of that proposal: the draft that follows is
    #: written from it. None when nothing was rejected.
    rejected: dict | None = None
    #: THE ONE LINE THAT A PROPOSAL LAPSED (#1012), said after this message's own answer — "" when
    #: there is none to say.
    note: str = ""
    #: THE KEY OF THE LAPSED DRAFT THAT LINE IS ABOUT, marked said when the line is shown — not
    #: before: a message answered with nothing used to spend it unseen.
    lapsed_key: str = ""
    #: WHAT THE REPLY STILL ASKS (K2, `product/last_asked.py`): a yes refused out loud leaves the
    #: act staged, and the line that refused it asks it still — the next yes answers it.
    asks: str = ""


def settle(project, *, text: str, user: str, thread: str, module, channel: str = "",
           fingerprint: str = "", on_it=None, via: str = "api", asked=None) -> Settled:
    """The message read as an ANSWER to what the role asked last — before it is read as anything.

    THE ONE STAGE EVERY SURFACE SHARES, and until 2026-08-25 it was reached from exactly one:
    these branches lived inside the Slack handler, so `ProductModule.settle_acceptance` — the
    client's "worked / did not work" that closes the acceptance loop (ADR-0025), with the client's
    release behind it — had ONE production caller, in `runtime/slack/`, while the panel's turn
    went straight to `module.answer`. On a deployment without Slack the sweep opened acceptance
    loops that no client could ever close. The turn engine is its one caller now, and every
    surface reaches it through the engine.

    THE GAP IT ONCE HAD ON THE PANEL IS CLOSED (#266 slice 2). For a year the typed yes and the
    expiry notice ran on the panel's path and found nothing, because nothing STAGED a proposal
    under the panel's key: the producers (`offer_draft`, the typed intents) lived in the chat
    handler alone, and the panel proposed through its own button. The panel's turn is this engine
    now, the producers with it, so a draft staged there is confirmed by a yes typed there — by the
    executor the click uses, not by a second copy of it.

    `via` IS PROVENANCE, NOT PERMISSION — the transport this message arrived through, handed to
    every gate this stage reaches (`confirm`, the rejection, `_maybe_release`) so the record of who
    authorised a write says where they were speaking from. Defaulted like `may_act` is; the
    engine hands down what the message says.

    RENDERED SENTENCES, ON PURPOSE. Every branch answers in the client's voice (`product/voice`),
    which is core and takes the project's language; nothing here knows how a transport shows a
    reply, and no confirmation options come out of it — offering one belongs to the stages after.

    The order is load-bearing and each line of it was paid for:
      the staged proposal first — a pending proposal is a question just asked, and it wins;
      the acceptance second — "sim, resolveu" would otherwise be swallowed by the conversational
      model: a polite reply, and a delivery still recorded as unconfirmed;
      the expiry last — with a delivery loop open, a bare "sim" answers "did it work?".

    AND EACH OF THEM ONLY WHEN IT IS WHAT WAS LAST ASKED HERE (K2 of the call of 2026-12-11,
    `product/last_asked.py`). `asked` reads the newest line the role or the platform said in this
    conversation before the message. A bare yes or no settles only that: the staged act whose
    buttons it carried, the acceptance it asked, the draft whose lapse it said. When it was the
    role's own words the message goes on to the role, with the act still staged and the acceptance
    still open; a message that NAMES a delivery and says only how it went
    ("o requisito 8 funcionou") settles that one whatever was asked last. No `asked` — a caller
    that names no conversation — keeps the order above.
    """
    from beeverforge.product import last_asked
    from beeverforge.product.followup import names_an_acceptance, reads_as_a_reply
    from beeverforge.product.module import may_act, unauthorized_message

    asked = asked or last_asked.NOTHING_KNOWN
    lang = getattr(project, "language", None)
    # A person confirms wherever they happen to be typing: inside the thread Nina replied in, or
    # back at channel level. The proposal must be findable from both, and consumed from wherever
    # it was staged — an approval that misses the draft falls through to the conversational model,
    # which answers politely and writes NOTHING (the audit's worst simulated conversation).
    # THEIR OWN FIRST (#266 slice 4): in a room each person's proposal waits under a key of its
    # own, and somebody else's is found after it — to be refused out loud, or confirmed on the
    # requester's behalf where the product allows it (`confirm.not_theirs`).
    waiting_key, waiting = find_waiting(thread, channel, project=project, person=user)

    # "RECORD IT" IS TESTED BEFORE THE WAITING PROPOSAL (#1012). The line that says a draft was
    # set aside is printed above the proposal that displaced it, which IS waiting: read as a plain
    # yes, "record it" filed THAT one. The draft's own words bring it back over the displacer
    # (`remember` sets the displacer aside in its turn); a plain yes is the displacer's.
    # …BUT ONLY WHEN ITS LINE WAS SAID WITH, OR AFTER, WHAT WAITS NOW: the word is otherwise about
    # what waits, which is what the person was shown last
    if waiting and brings_back(text) and lapsed_said_since(
            thread, channel, person=user, project=project,
            since=float(waiting.get("staged_at") or 0)):
        held = take_lapsed(thread, channel, person=user, project=project)
        if held is not None:
            key, entry, why = held
            _expired_recently(thread, channel, project=project)   # spent: not told twice
            # THE DRAFT IT TAKES THE PLACE OF is the one the person just read: it is set aside and
            # said, never overwritten in silence
            over = waiting if waiting_key == key and waiting is not entry else None
            return Settled(_offer_again(project, key, entry, why, user=user, lang=lang,
                                        over=over), None)

    # "SHOW IT": THE WHOLE TEXT OF A STAGED REQUIREMENT, ONE STEP AWAY (ADR-0047, amended
    # 2026-12-09). The proposal's message is short, so the person asks for the rest in words: a
    # word list, no model, and the proposal stays staged — the yes that follows records exactly
    # this text. Before the judge on purpose: "mostra" is not a yes, a no or a question to answer.
    if waiting and proposal_of(waiting, project) is not None and asks_to_see_all(
            without_the_roles_address(text, project)):
        return Settled(offer(project, waiting_key, _the_whole_proposal(project, waiting)),
                       waiting)

    # …AND THE QUESTIONS A DRAFT WAITS ON, when nothing is staged (#670): the chat asked one, the
    # whole list is the same step away.
    if not waiting and asks_to_see_all(without_the_roles_address(text, project)):
        from beeverforge.product.voice import asked_all

        waits = asked_under(thread, channel, person=user)
        if waits:
            return Settled(asked_all(questions=waits, language=lang), None)

    # A REPLY THE WORD LIST CANNOT READ IS NOT A "NO". `is_yes` is deliberately narrow (it accepts
    # "sim", "pode registrar", and nothing needing interpretation); everything else used to fall
    # straight through to conversation, so "Sim — registre." wrote nothing while the reply said it
    # had. When a proposal is pending and neither gate fires, a model reads the sentence — the only
    # thing that can tell an affirmation from a word that appears inside one (ADR-0028).
    # initialised BEFORE the gate: the branches below read them unconditionally, and they are only
    # assigned when the model is consulted at all
    judged_yes = judged_no = False
    rejected = None
    # IS THE STAGED ACT WHAT WAS LAST ASKED HERE? (K2) — the line that carried its buttons is the
    # newest the role said; a question the role asked since, or the platform's, is answered first
    staged_last = waiting is not None and asked.answers(
        last_asked.STAGED, last_asked.staged_ref(proposal_token(waiting_key, waiting)))
    if (not staged_last and waiting is not None
            and (may_act(project, user, via=via) or _is_requester(waiting, user))):
        # IN A ROOM AN ACT IS OFFERED TO ITS REQUESTER AND ASKED OF WHOEVER MAY CONFIRM IT: an
        # admin's yes right after the offer answers it, though the offer answered somebody else
        staged_last = asked.offered_since(
            last_asked.staged_ref(proposal_token(waiting_key, waiting)))
    # A YES THAT ONLY RESTATES WHAT WAS PROPOSED CONFIRMS IT (the call of 2026-12-12): "Yes.
    # Record the following decision on card #11 under my name…", the decision restated, was read
    # by the judge as a change and the same proposal was made again. Read before the judge, by
    # what it is made of (`restated.restates`); anything it does not settle is judged as before
    from beeverforge.product.consent import plain_no
    from beeverforge.product.restated import names_it, restates

    if (staged_last and not is_yes(text, project=project) and not is_no(text, project=project)
            and restates(without_the_roles_address(text, project), waiting)):
        log.info("BEEVERFORGE_PRODUCT_YES_RESTATED key=%s kind=%s — a yes that restates the "
                 "proposal, confirmed without the judge", waiting_key, waiting.get("kind"))
        judged_yes = True
    elif (staged_last and not is_yes(text, project=project) and not is_no(text, project=project)
            and reads_as_a_reply(text)):
        verdict = "neither"
        try:
            verdict = module.confirmed(text, proposal=_proposal_summary(waiting))
        except Exception:  # noqa: BLE001 — an unreadable judgment leaves the proposal pending
            log.warning("[%s] could not judge the confirmation", getattr(project, "name", "?"),
                        exc_info=True)
        # THE VERDICT IS CARRIED, NOT WRITTEN OVER THE MESSAGE. Replacing `text` with "sim"/"não"
        # was destructive in the reject direction: a rejection falls THROUGH to the conversation, so
        # she received the bare word "não" instead of what the person wrote. It happened on the
        # first real one — the product owner answered her open question, confirmed the #288 origin
        # and agreed which number is authoritative, all in one message; the judge correctly read it
        # as "revise before recording", and every word of it was then thrown away. She got "não"
        # with three things on the table and rightly refused to guess which one it meant.
        #
        # A conditional yes IS a rejection of what is staged — and it is also the most informative
        # message in the exchange. Both are true, and only one of them used to survive.
        judged_yes = verdict == "approve"
        judged_no = verdict == "reject"
        # THE WORDS OF A YES THAT IS NO PLAIN ONE ("sim, depois", "ok 20", "yeah right"): when the
        # judge reads a yes there, the two disagree, so nothing is done and it is asked once more
        if judged_yes and a_yes_and_more(text, project=project):
            from beeverforge.product.voice import was_it_a_yes

            return Settled(offer(project, waiting_key, was_it_a_yes(language=lang)), waiting)

    # IN A ROOM A BARE YES IS TO WHAT WAS JUST SHOWN (`last_asked.came_between`): after anything
    # somebody else wrote there, or was told, nothing is done on it, and what waits is put in front
    # of them again. A yes that says what it is to is to that (`restated.names_it`), and a click is
    # to the buttons it is on. A bare no drops nothing then: it goes on to the role
    agreed = is_yes(text, project=project) or judged_yes
    if staged_last and not fingerprint and (agreed or plain_no(text, project=project)):
        between = asked.came_between(last_asked.staged_ref(proposal_token(waiting_key, waiting)),
                                     asked_by=requester_of(waiting))
        if between and not (agreed and names_it(without_the_roles_address(text, project), waiting,
                                                between=between)):
            from beeverforge.product.confirm import _may_say_yes, not_theirs
            from beeverforge.product.voice import still_waits

            if not agreed:
                staged_last = False
            elif not (_may_say_yes(project, waiting, user, via=via, module=module)
                      or not_theirs(project, waiting, user)):
                return Settled(offer(project, waiting_key, still_waits(
                    waiting, language=lang, takes=lambda said: (
                        restates(said, waiting) and names_it(said, waiting, between=[])))), waiting)

    # THE CONFIRMATION IS ONE CALL NOW (#105). Ten branches lived here — eight typed kinds, a
    # generic yes on a draft, and the rejection below — and the eight opened with an IDENTICAL
    # preamble: `may_act`, then a compare-and-swap pop, then "somebody answered first". That
    # preamble and every body moved to `beeverforge/product/confirm.py`, which the panel and the
    # `product_answer` row now call as well: one implementation, three transports (ADR-0039).
    #
    # The receipt goes with it. A confirmed write is always the slow path — every branch reaches a
    # checkout, the client's board or an agent — and `confirm` fires `on_it` before the
    # authorisation, so nobody approves something irreversible and then waits in silence.
    if staged_last and agreed:
        # A YES THAT POINTS AT THE PERSON'S OWN MESSAGE writes that message, read from the
        # conversation (the live defect of 2026-12-12); one that is not there writes nothing
        restated = ""
        if waiting.get("kind") == "instruct" and points_at_their_previous_message(text):
            restated = their_previous_message(project, thread, user)
            if not restated.strip():
                from beeverforge.product.voice import instruction_refused

                return Settled(instruction_refused("not_found", card=str(
                    waiting.get("number") or ""), language=lang), waiting)
        said = confirm_staged(project, key=waiting_key, entry=waiting, fingerprint=fingerprint,
                              module=module, user=user, lang=lang, on_it=on_it, via=via,
                              restated=restated)
        # A YES REFUSED OUT LOUD CONSUMED NOTHING, AND AN EXECUTOR MAY HAVE STAGED THE NEXT YES (a
        # draft that landed stages its cards' acceptance) (K2): what waits here now is asked
        still = pending_for(waiting_key, project=project)
        return Settled(said, waiting, asks=(last_asked.staged(proposal_token(waiting_key, still))
                                            if still is not None else ""))

    # THE REJECTION STAYS HERE, and it is not the executor's tenth branch. It performs nothing: it
    # destroys the proposal and FALLS THROUGH, so whatever the person wrote is answered as the
    # correction it usually is. `confirm` returns a sentence; this one has to keep going.
    if staged_last and (is_no(text, project=project) or judged_no):
        # REFUSING IS AN ACT, so it is gated — but NOT by the approval rule, which would be wrong.
        # Two different people can say "não" here and they are not the same case: the person whose
        # request this is, saying "não, não é isso" to CORRECT their own wording, and a third party
        # who would simply be destroying a proposal an admin was about to approve. The first is the
        # point of the draft loop; the second is vandalism. So: an admin, or the requester.
        # …and the line that refuses it is about the act still, like the one that refuses a yes
        still_asks = last_asked.staged(proposal_token(waiting_key, waiting))
        if not may_act(project, user, via=via) and not _is_requester(waiting, user):
            return Settled(unauthorized_message(project), waiting, asks=still_asks)
        # THE QUESTION ABOUT A CARD A PERSON VERIFIES IS ITS REQUESTER'S ALONE (#1085): an admin's
        # no dropped it, and nothing asked again
        from beeverforge.product.confirm import not_theirs_to_refuse

        said_no_to_anothers = not_theirs_to_refuse(project, waiting, user)
        if said_no_to_anothers:
            return Settled(said_no_to_anothers, waiting, asks=still_asks)
        # the same compare-and-swap the approvals use, and the return is deliberately unread: a
        # refusal that lost its race destroyed nothing, which is the outcome we wanted anyway. What
        # replaced it announced itself when it was staged (`remember` returns that notice).
        # A NO IS RECORDED AS A NO (#272). This passed `approved=True` — the approval's
        # compare-and-swap reused with the approval's flag — so the durable store said the person
        # who refused a draft had approved it, and their intake case sat in `confirmed` with
        # nothing ever filed: shown as in progress, and handed to the model as confirmed. The flag
        # is the record of who agreed to what; a refusal says `reject` and drops the case, which
        # is what the same "não" given by click always recorded (`confirm.answer_staged`).
        consume(waiting_key, waiting, fingerprint=fingerprint, project=project, by=user,
                approved=False)
        # the discarded proposal must not survive in this turn's PROMPT either: `waiting` fed the
        # "still pending" section of the conversation, so after a rejection she was told the thing
        # the person had just thrown away was still on the table — and said so. It is CARRIED, as
        # what a redraft is written from (#661), never as what is pending.
        rejected, waiting_key, waiting = waiting, None, None
        # fall through: whatever they said next is the correction, and it deserves an answer

    # ---- an answer to "did it work?" — the loop that makes this a product role ----------------
    # AFTER the staging block on purpose: a pending proposal is a question just asked, and it wins.
    # BEFORE intents and conversation, because "sim, resolveu" would otherwise be swallowed by the
    # conversational model — a polite reply, and a delivery still recorded as unconfirmed.
    # ONLY WHEN THE ACCEPTANCE WAS WHAT WAS LAST ASKED, OR THE PERSON NAMES IT (K2): a bare "yes"
    # to the role's own question is the role's to read, never a verdict on a delivery. A verdict
    # word only opens the door here: which delivery the message names, and whether the whole of it
    # is about that, is `settle_acceptance`'s to read (`followup.says_only_how_it_went`)
    if not staged_last and (asked.answers(last_asked.ACCEPTANCE) or names_an_acceptance(text)):
        # WHERE IT IS WRITTEN (#267 slice 3): a delivery announced in somebody's own conversation
        # is answered there, and a "funcionou" in the room neither closes it nor learns of it
        # …AND NOTHING ASKED OF THEM HERE is no question a "sim" answers (`Reader.nothing_asked`):
        # only a message that names a delivery and says how it went settles one then
        last = (last_asked.Asked(kind=last_asked.SAID) if asked.nothing_asked else asked.asked)
        answered = module.settle_acceptance(
            text, **({"conversation": thread}
                     if _accepts(module.settle_acceptance, "conversation") else {}),
            **({"asked": last} if _accepts(module.settle_acceptance, "asked") else {}))
        if answered:
            from beeverforge.product.followup import accepted_text, rejected_text

            verdict, loop, ambiguous = answered
            cfg = getattr(project, "product", None)
            agent = getattr(cfg, "agent_name", "") or ""
            # THE ONE ANSWER THAT SPENDS SOMETHING (board #6). A release loop's "funcionou" does
            # not merely record an opinion: it puts software in front of the client's own users.
            # So it leaves this shared path immediately and is handled where its extra rules live.
            released = _maybe_release(project, module, loop, verdict, user, agent, lang,
                                      ambiguous=ambiguous, via=via, said=text)
            if released is not None:
                from beeverforge.product.followup import is_release

                # A "NÃO FUNCIONOU" THAT NAMED ONE RELEASE goes on to another pass (#448 slice 4)
                return Settled(released, waiting,
                               not_yet=(is_release(loop) or "")
                               if verdict != "worked" and not ambiguous else "")
            if verdict == "did-not-work":
                # WHAT THEY SAID IS THE REPORT (#448 slice 5): a defect linked to what was
                # delivered, staged for their yes — never a request to say it all again
                staged = _a_defect_for_what_did_not_work(
                    project, loop, text=text, user=user, thread=thread, channel=channel,
                    lang=lang, module=module)
                if staged is not None:
                    return Settled(staged, waiting)
            say = accepted_text if verdict == "worked" else rejected_text
            # THE REPLY NAMES WHAT WAS SETTLED, always (`followup._which`): a silent choice quietly
            # marked the wrong delivery accepted, with one waiting as much as with two.
            # …AS IT WAS FILED when its requirement is gone (#490): its number may be another's
            return Settled(say(loop, agent_name=agent, language=lang, corpus=_the_corpus(module)),
                           waiting)

    # A DRAFT THAT WENT AWAY WITHOUT A YES IS SAID, AND OFFERED AGAIN (#1012). Expired after two
    # hours, or set aside by another act, it left in silence: the person believed it was waiting.
    # Their next message, whatever it is, hears so and gets the proposal back with its own question.
    #
    # IT NEVER TAKES OVER THE NEXT MESSAGE. A plain assent (the same word list that confirms a
    # staged proposal) or "record it" was the person trying to say yes to it: it is offered again.
    # Anything else is answered as it always was, with ONE line after the answer — said once.
    if not waiting:
        held = peek_lapsed(thread, channel, person=user, project=project)
        if held is not None:
            key, entry, why, mentioned = held
            # a bare yes brings it back only right after a line about it (K2); "record it"
            # names it, whatever was asked since
            if ((is_yes(text, project=project) and asked.answers(last_asked.STAGED))
                    or brings_back(text)):
                take_lapsed(thread, channel, person=user, project=project)
                _expired_recently(thread, channel, project=project)   # spent: not told twice
                return Settled(_offer_again(project, key, entry, why, user=user, lang=lang),
                               None)
            if not mentioned:
                from beeverforge.product.voice import proposal_lapsed_line

                # marked said by `_answer`, once the line is on a reply the person reads
                return Settled(None, waiting, rejected=rejected, lapsed_key=key,
                               note=proposal_lapsed_line(title=title_of(entry), why=why,
                                                         language=lang))

    # A LATE CONFIRMATION OF AN EXPIRED PROPOSAL HEARS SO. Without this, the "sim" of somebody who
    # stepped away past the TTL found nothing staged and fell through to the conversational model —
    # a polite answer to a confirmation of nothing, with the person left believing they confirmed.
    # After the acceptance check on purpose: with a delivery loop open, a bare "sim" answers "did
    # it work?", and the ledger read first.
    # THE NOTICE IS READ FROM THE STORE TOO (#452): the expiry may have been found before a restart,
    # or by another worker, and a late yes reaching this process is owed it all the same
    # A "NO" THAT ASKS FOR SOMETHING IS A REQUEST, NOT THE REFUSAL OF WHAT EXPIRED: it goes to the
    # role. Only a bare no is answered here
    if (not waiting and (is_yes(text, project=project) or plain_no(text, project=project))
            and asked.answers(last_asked.STAGED)
            and _expired_recently(thread, channel, project=project)):
        from beeverforge.product.voice import proposal_expired

        return Settled(proposal_expired(language=lang), waiting)

    return Settled(None, waiting, rejected=rejected)


#: A YES THAT POINTS AT THE PERSON'S OWN EARLIER MESSAGE — "as stated in my previous message" — in
#: each language a person writes in (the live defect of 2026-12-12).
_THEIR_PREVIOUS_MESSAGE = {
    "en": (r"(?:my |the )?(?:previous|last|earlier) message|message above|"
           r"as (?:i )?(?:stated|said|wrote|written|described) (?:above|before|earlier)"),
    "pt-BR": (r"(?:minha |na |da )?mensagem anterior|(?:minha )?[úu]ltima mensagem|mensagem acima|"
              r"como (?:eu )?(?:disse|escrevi|indiquei|descrevi) (?:acima|antes)"),
}
_POINTS_BACK = re.compile(r"\b(?:" + "|".join(_THEIR_PREVIOUS_MESSAGE.values()) + r")\b",
                          re.IGNORECASE)


def points_at_their_previous_message(text: str) -> bool:
    """Whether a person's message points at their own earlier message for its content."""
    return bool(_POINTS_BACK.search(str(text or "")))


def their_previous_message(project, thread: str, speaker: str) -> str:
    """The text of `speaker`'s message before the one being answered in `thread`, read from the
    conversation's record — never anybody else's, never the role's, never a model's memory of it —
    or "" when there is none or the record cannot be read (said in the log)."""
    from beeverforge.memory import transcript

    try:
        rows = transcript.rows_of(project, thread)
    except Exception as exc:  # noqa: BLE001 — "" is "not found", said to the person by the caller
        log.warning("[%s] could not read the conversation for the previous message (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        return ""
    theirs = [transcript._turn(r) for r in rows  # noqa: SLF001 — the one row-to-turn read
              if str(r.get("role", "")) == "person"
              and str((r.get("extra") or {}).get("actor") or "") == str(speaker or "")]
    return theirs[-2].text if len(theirs) >= 2 else ""


def _the_whole_proposal(project, entry: dict) -> str:
    """Every criterion and every open question of the staged draft, in the frame it always had."""
    from beeverforge.product.voice import confirmation_request, still_open

    lang = getattr(project, "language", None)
    draft = entry["answer"].draft
    touches = str(entry.get("touches") or "")
    return (f"{touches}\n\n" if touches else "") + (confirmation_request(
        title=draft.title, must_be_true=draft.must_be_true,
        conflicts=[(c.kind, _conflict_line(c, lang)) for c in draft.conflicts], language=lang)
        + still_open(questions=list(draft.questions or []), language=lang))


def _offer_again(project, key: str, entry: dict, why: str, *, user: str, lang,
                 over: dict | None = None) -> Reply | str:
    """The draft that lapsed, staged anew for the same person and shown whole, under the sentence
    that says why it was gone (#1012). Written as it was, `seq` included: its yes re-checks
    whatever was saved since the check it came from.

    `over`, the draft waiting under the same key, is set aside and said, never overwritten."""
    from beeverforge.product.voice import proposal_lapsed, proposal_lapsed_line

    again = {k: v for k, v in entry.items() if k != "staged_at"}
    aside = ""
    if over is not None and set_aside(key, over, project=project):
        aside = proposal_lapsed_line(title=title_of(over), why="set_aside",
                                     language=lang) + "\n\n"
    replaced = remember(key, again, lang=lang, project=project, person=user)
    draft = getattr(entry.get("answer"), "draft", None)
    return offer(project, key, aside + replaced + proposal_lapsed(title=title_of(entry), why=why,
                                                          language=lang) + "\n\n"
                 + (shown_of(project, entry) if draft is not None
                    else f"**{title_of(entry)}**\n\n{entry['card']}"))


def _a_defect_for_what_did_not_work(project, loop, *, text: str, user: str, thread: str,
                                    channel: str, lang, module=None) -> Reply | str | None:
    """A "did not work" about a delivery, staged as the defect it is — linked to the cards the
    delivery was about, with what the person said, for their yes (#448 slice 5). None when the
    acceptance names no card — one asked before it carried them — and the reply is as it was.

    MEASURED BEFORE IT WAS ADDED. The acceptance closed as `did-not-work` — the record that
    matters — and the reply (`followup.rejected_text`, Portuguese whatever the project spoke) asked
    the person to describe it all again "so I register it as a defect". Nothing was staged: the
    next message went to the conversation like any other, a defect was filed only if the model
    happened to read one there, it named no card, and its yes needed an approver even when the
    person was the one the delivery was for.

    THE CARD AND THE WORDS ARE ALREADY KNOWN. The acceptance carries the cards it delivered
    (`followup.acceptance_of`), and the message that said it did not work is the report. The
    defect is titled from the card, so two cards' reports never share a title; it cites the
    requirement a requirement's delivery was owed against; and the yes files it through
    `file_defect`, which writes the link both ways.

    WHOSE YES. The acceptance names its requester when the delivery knew one; when that is the
    person speaking, it is THEIR delivery, and their yes files it (`confirm._their_delivery_did_
    not_work`). Anybody else's is staged like any other report, and the approvers are named."""
    from beeverforge.product.module import may_act
    from beeverforge.product.speaker import sealed
    from beeverforge.product.voice import defect_after_delivery_title, delivery_did_not_work

    ctx = loop.context or {}
    cards = [canonical_ref(n) for n in str(ctx.get("issues") or "").split(",") if n.strip()]
    said = str(text or "").strip()
    if not cards or not said:
        return None
    title = str(ctx.get("title") or "") if ctx.get("ticket") else ""
    violates = _violated_promise(loop, module)
    agent = getattr(getattr(project, "product", None), "agent_name", "") or ""
    theirs = bool(ctx.get("requester")) and sealed(user) == str(ctx.get("requester"))
    key = key_for(thread, user)
    replaced = remember(key, {"kind": "defect",
                              "title": defect_after_delivery_title(ref=cards[0], title=title,
                                                                   language=lang),
                              "restated": said[:400], "reported": said[:1500],
                              "reported_by": user or "", "violates": violates,
                              "linked": ",".join(cards),
                              **({"their_delivery": "1"} if theirs else {}),
                              "source": "", "channel": channel},
                        lang=lang, project=project, person=user)
    ask = delivery_did_not_work(cards=cards, title=title, language=lang, agent_name=agent)
    if not theirs and not may_act(project, user):
        admins = _admin_mentions(project)
        if admins:
            ask += admins_must_confirm(admins, "record", language=lang)
    return offer(project, key, replaced + ask)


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


# ── stage 2: intents — an explicit ASK for one of the things this role does on its own ──────────

def intents(ex: Exchange) -> Reply | str | None:
    """The typed intent this message names, carried out — or None, and the turn goes on.

    Matched before the corpus is consulted: "who are you" and "how are we doing" must answer even
    when the requirements cannot be read, which is exactly when someone asks."""
    from beeverforge.product.intents import match_intent

    matched = match_intent(ex.text)
    if not matched:
        return None
    intent, captures = matched
    return _run_intent(ex.project, intent, captures, module=ex.module, lang=ex.lang,
                       user=ex.user, on_it=ex.on_it, thread=ex.thread, channel=ex.channel,
                       asked=ex.message.id, key=ex.key)


# ── the read-only fast path — answered without a turn ───────────────────────────────────────────

#: THE INTENTS THAT ONLY SHOW SOMETHING, AND SPEND NO MODEL CALL TO DO IT (ADR-0051 D6, decision
#: 5). A conversation takes one turn at a time and nobody jumps its queue — except for these: a
#: person who asks where things stand while the role is busy answering someone else in the same
#: room is shown it at once, because the answer is a read of the corpus, the board and the ledger,
#: and holding it behind a model turn would buy nothing.
#:
#: `needs_action` IS NOT HERE, though it only reads: it spends one model call per parked card
#: (`ProductModule.review_needs_action`), which is a turn's cost and waits like one. Every other
#: intent writes or stages, and stages go through the turn so the conversation's one staged
#: proposal is never displaced from beside it.
FAST = frozenset({"announce", "status", "triage"})


def reads_only(text: str) -> bool:
    """Whether a message asks only for one of the `FAST` intents — decided by the word list, with
    no model, so the door can decide it (`product/door.py`)."""
    from beeverforge.product.intents import match_intent

    matched = match_intent(text or "")
    return bool(matched) and matched[0] in FAST


def fast(project, message: Message, *, module=None, again: bool = False) -> list[Reply]:
    """A message that only asks to be SHOWN something, answered without a turn (ADR-0051 D6).

    `again` is `turn`'s: the read run a second time after its first attempt failed (#394).

    Only the intents stage runs: nothing is settled, nothing conversed, nothing staged — so no
    model is called and no proposal is touched, which is what lets this run beside a turn in the
    same conversation rather than behind it. The person's words and the answer are recorded in the
    product's memory like any turn's; the replies come back addressed like `turn`'s.

    Handed a message that is not read-only, it answers that something broke rather than taking a
    turn out of order: the door and the worker decide `reads_only` with the same word list, so the
    only way here is a door and a worker that disagree about it.

    NEVER FOR A PROJECT WHOSE ROLE IS A SESSION (ADR-0061): the door marks none of its messages, and
    one marked before the project changed is the session's to answer, as any other."""
    from beeverforge.memory import transcript
    from beeverforge.product.voice import broke
    from beeverforge.roles import session

    if session.chosen(project):
        return turn(project, message, module=module, again=again)
    name = getattr(project, "name", "?")
    if message.project != name:
        raise ValueError(f"a message for {message.project!r} was handed the project {name!r}")
    thread, channel = message.conversation, message.room
    reply: Reply | str | None = None
    ex: Exchange | None = None
    arrival_ts = ""
    try:
        arrival_ts = transcript.record(
            project, thread=thread, role="person", text=message.text, actor=message.speaker,
            channel=channel, message_id=message.id,
            in_reply_to=message.in_reply_to, at=message.at, **_files_of(message)) or ""
    except Exception:  # noqa: BLE001 — the record must never cost the person their answer
        log.warning("[%s] could not record the incoming turn", name, exc_info=True)
    try:
        if not reads_only(message.text):
            log.error("BEEVERFORGE_PRODUCT_NOT_READ_ONLY project=%s thread=%s — a message the "
                      "fast path was handed asks for more than a read", name, thread)
            reply = broke(language=getattr(project, "language", None))
        else:
            project, module = held_in(project, message, module)
            ex = Exchange(project, message, module)
            reply = intents(ex)
    except Exception:  # noqa: BLE001 — a read that broke is said, never swallowed
        log.exception("[%s] the read-only answer failed", name)
        reply = broke(language=getattr(project, "language", None))
    finally:
        if reply:
            took = _answered(project, message, reply, again=again,
                             received=arrival_ts or message.at)
            if took is not None:
                reply = (reply if isinstance(reply, Reply) else Reply(text=str(reply))
                         ).model_copy(update={"took_s": took})
        release(ex.module if ex is not None else module)
    said = list(ex.replies) if ex is not None else []
    if reply:
        said.append(reply if isinstance(reply, Reply) else Reply(text=str(reply)))
    return [r.model_copy(update={"addressed_to": message.speaker, "in_reply_to": message.id,
                                 "conversation": thread}) for r in said]


# ── stage 3: converse — the answer ──────────────────────────────────────────────────────────────

def _accepts_intake(module) -> bool:
    """Whether this module's `answer` declares `intake` — by name, or through `**kwargs`. Read from
    the signature, not by trying and catching: a `TypeError` raised INSIDE a real `answer` would
    otherwise be mistaken for a module that does not take the keyword, and answered without it. A
    callable with no readable signature is treated as taking it, because the shipped module does."""
    import inspect

    try:
        params = inspect.signature(module.answer).parameters
    except (TypeError, ValueError):
        return True
    return "intake" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD
                                     for p in params.values())


def _looking_at(ex: Exchange, module) -> dict:
    """WHERE THE PERSON WROTE FROM, as the role's current state (#266 slice 5, ADR-0051 D1) — the
    keyword to hand `answer`, or none.

    "Why did this stop?" typed on card #42's page is a question about #42, and until the message
    carried its page the role was handed the words alone. The context was admitted where the
    message came in (`product/page.py::admit`); this reads it — the card through the project's
    own tracker — into the section of the prompt `answer` already has for it. Handed only when
    there is something to say and only to a module whose `answer` takes it, for the reason
    `_accepts_intake` gives: a double that predates the keyword must keep answering."""
    if not ex.message.context:
        return {}
    from beeverforge.product.page import looking_at

    state = looking_at(ex.project, ex.message.context)
    if not state:
        return {}
    import inspect

    try:
        params = inspect.signature(module.answer).parameters
    except (TypeError, ValueError):
        return {"context": state}
    takes = "context" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD
                                       for p in params.values())
    return {"context": state} if takes else {}


def _could_not(project, error: str, *, step: str, language: str | None) -> str:
    """The role's own model call failed (#437): the harness crashed, refused the model, or is not
    logged in. By this point the requirements were READ, so `voice.unavailable` ("I can't see the
    requirements… I've flagged it to the team") would be false twice over, and it was: the cause
    was dropped, nothing was logged, and no impediment was filed.

    So the cause is logged, an impediment is opened for it (once per cause: `impediment.report`
    files one, under a lock, and asks the board again on every later occurrence), and the person is
    told a sentence that names no requirement and promises an alert only when one is open on the
    board. Any failure of the role reaches here, whatever the harness printed.

    ONE FAILED TURN IS ENOUGH TO FILE, and the next answered turn closes it: the corpus and mount
    seams (`module._tell_the_factory`) behave the same way, so a harness that fails once and then
    answers leaves one ticket opened and closed, with the cause and the evidence on it. Waiting for
    a second failure would leave the first person told nothing reached the team."""
    from beeverforge.ops import impediment
    from beeverforge.product import voice
    from beeverforge.product.model import scrub_credentials

    cause = impediment.PRODUCT_CANNOT_ANSWER
    # SCRUBBED, THEN CUT (#437's review): the harness's own text can echo the prompt, a path or a
    # credential, and this goes to the log AND to a ticket on the factory board, which may be a
    # tracker other people read. Truncation is not redaction (`util/causes.scrubbed`).
    detail = scrub_credentials((error or "").strip())[:400] or "no cause declared"
    log.warning("BEEVERFORGE_PRODUCT_CANNOT_ANSWER project=%s step=%s — the product role's model "
                "call failed: %s", getattr(project, "name", "?"), step, detail)
    # RECHECKED: the person is about to be told the team knows, so the board is asked again rather
    # than this process's memory, which a person closing the ticket would have made a lie
    ref = impediment.report(project, cause, f"{step}: {detail}", recheck=True)
    alerted = bool(ref)
    said = voice.cannot_draft if step == "draft" else voice.cannot_answer
    return said(alerted=alerted, language=language)


def _answered_again(project) -> None:
    """The role answered, so an impediment opened for its model call closes (#437), the way the
    corpus seam closes its own: by observation. Free on the ordinary path (`impediment.resolved`
    skips a cause it already saw working)."""
    from beeverforge.ops import impediment

    impediment.resolved(project, impediment.PRODUCT_CANNOT_ANSWER,
                        evidence="the product role answered a turn")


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


def _this_conversation(ex: Exchange, *, arrival_ts: str = "") -> tuple[str, list]:
    """This conversation as the role reads it — the rendered block and the turns it came from.

    ONE RENDERING FOR THE ANSWER AND FOR THE CARD LOOP'S RESUMPTION (#383), which skips the answer
    and still drafts from the conversation."""
    from beeverforge.memory import thread as thread_memory
    from beeverforge.memory import transcript
    from beeverforge.product import clock

    project = ex.project
    agent_name = getattr(getattr(project, "product", None), "agent_name", "")
    # THE WHOLE CONVERSATION, READ BY ITS KEY (#1035). It used to be the newest turns
    # within 6,000 characters, cut from the product's newest 300 rows of every conversation; the
    # role lost its line of reasoning in a quiet conversation of a busy product. Above
    # `thread.THRESHOLD` the oldest turns are one rolling summary and the thread's notes, and the
    # recent ones stay verbatim (`memory/thread.py`).
    # the CURRENT message is excluded by the ts it was recorded under: it is already the
    # "## Question" of this prompt, and history is strictly what came before it. Excluded BEFORE
    # the budget (#713): after it, the arrival took the newest slot and the role's long reply was
    # dropped — and what the budget still leaves out is named in the block (ADR-0056). AND AN
    # EARLIER ATTEMPT'S ANSWER TO IT IS NOT HISTORY EITHER: `answering` is the message's id, and a
    # retry (`again`) does not read the answer of the attempt that did not finish.
    window = transcript.recent_window(project, thread=ex.thread, channel=ex.channel,
                                      excluding=arrival_ts, whole=True,
                                      answering=getattr(getattr(ex, "message", None), "id", "")
                                      or "")
    before = _not_the_platform(window.turns)
    got = thread_memory.reading(before, thread_memory.read(project, ex.thread or ex.channel))
    ex.thread_tail = sum(len(t.text) for t in got.verbatim)
    ex.held_from = min((str(t.ts) for t in got.verbatim if t.ts), default="")
    # WHEN EACH LINE WAS SAID, AND WHEN THIS TURN IS (`product/clock.py`): without them five days
    # of silence read as one sitting, and the role said "ontem" about last week
    zone, _zone_name = clock.zone_of(project)
    said = thread_memory.render(
        got,
        agent_name=agent_name,
        # THE CLIENT'S LANGUAGE, said here rather than welded into the renderer (#168). This block
        # is read by a model that is answering a pt-BR client; the tech-lead's identical block is
        # read by one whose whole surface is English.
        heading=engine_said("conversation", language=ex.lang),
        you=engine_said("you", language=ex.lang),
        somebody=engine_said("somebody", language=ex.lang),
        stamp=lambda ts: clock.stamp(ts, zone),
        # WHAT A YES PERFORMED IS THE PLATFORM'S LINE, card by card (the sandbox check of
        # 2026-12-12): the role read "Feito: 2 de 2" as its own words and retracted it
        platform=(engine_said("platform", language=ex.lang),
                  engine_said("performed_written", language=ex.lang),
                  engine_said("performed_not_written", language=ex.lang),
                  engine_said("performed_unchanged", language=ex.lang)))
    return said, before


def _hand_the_plan(project, thread: str, module) -> None:
    """The plan the role laid out in this conversation, rendered, told to the module before its
    answer (#485) — "" for none, and "" when the store can't be read, so a module never keeps
    an earlier turn's block; a module without the verb is answered as it always was."""
    hand = getattr(module, "hand_the_plan", None)
    if not callable(hand):
        return
    from beeverforge.product import plans

    try:
        block = plans.block(plans.current(project, thread))
    except Exception:  # the plan is bookkeeping; the reply is the act
        log.info("[%s] could not read the conversation's plan", getattr(project, "name", "?"),
                 exc_info=True)
        block = ""
    hand(block)


def _record_the_plan(project, thread: str, user: str, answer) -> None:
    """The plan the role laid out in this reply, recorded for its conversation (#485) — never at
    the reply's cost."""
    laid_out = getattr(answer, "plan", None)
    if not laid_out:
        return
    from beeverforge.product import plans

    try:
        plans.record(project, thread, list(laid_out), by=user)
    except Exception:  # the plan is bookkeeping; the reply is the act
        log.warning("[%s] could not record the plan the role laid out",
                    getattr(project, "name", "?"), exc_info=True)


def converse(ex: Exchange, waiting: dict | None, *, arrival_ts: str = ""):
    """The role's answer to the message — a `ProductAnswer`, or the sentence to say instead when
    the product cannot be read or the model could not answer.

    ADR-0024 layer 1. Without the conversation handed over, every message was turn 1: no "e o
    segundo?", no correction, no knowing she had asked something when the answer arrived."""
    from beeverforge.product.voice import unavailable

    project, module, lang = ex.project, ex.module, ex.lang
    text, user, thread = ex.text, ex.user, ex.thread
    ctx = module.context()
    if not ctx.available:
        log.warning("[%s] product module unavailable: %s", project.name, ctx.reason)
        return unavailable(language=lang)

    # THE RECEIPT GOES FIRST — before the transcript query, before the model. Everything below
    # this line is work the person is waiting through, and the whole point is that they should not
    # have to guess whether anything is happening.
    ex.on_it()
    # AND FROM HERE THE TURN SAYS WHAT IT IS DOING (#395): the receipt is said once, and the
    # stages go on replacing each other where a surface can show them — the conversation and the
    # product's memory first, then the model, which is where the minutes go
    ex.progress("reading")

    agent_name = getattr(getattr(project, "product", None), "agent_name", "")
    said, before = _this_conversation(ex, arrival_ts=arrival_ts)
    from beeverforge.product import clock

    zone, zone_name = clock.zone_of(project)
    now = clock.now_block(clock.current(), last_ts=before[-1].ts if before else "",
                          zone=zone, zone_name=zone_name)
    # AND WHAT WAS SAID ABOUT IT ELSEWHERE IN THE PROJECT (#33 hole 3) — the panel's turn carried
    # this block alone for a year; one engine carries it for every surface.
    ex.conversation = said
    from beeverforge.product import turn_log

    turn_log.note_conversation(len(said))
    # …KEPT APART FROM THE CONVERSATION (lot 6): the conversation only grows at its end between two
    # turns and sits where a prompt cache keeps it; what was said elsewhere changes with the
    # question, and goes with the volatile blocks. A module that does not take it is handed both,
    # joined, as it always was.
    merged = _with_elsewhere(project, said, text, own=thread, agent_name=agent_name or "")
    elsewhere = _the_elsewhere(said, merged)
    apart = bool(elsewhere) and _accepts(module.answer, "elsewhere")
    if not apart:
        said, elsewhere = merged, ""
    # AND WHAT THE ROLE REMEMBERS of this person and of the product, and what other people's
    # private conversations taught it (lot 6, ADR-0060): ONE block, apart from the conversation,
    # appended to the volatile part (`_with_memory`) - the elsewhere block, or the joined text of a
    # module that takes no such block
    memory = _memory_of_the_turn(ex, before=ex.conversation)
    ex.close_decisions_if_she_reads_this()

    # WHAT IS STILL WAITING — the fact whose absence let her announce five registered requirements
    # she had only proposed. `waiting` is the staged entry, read by the settling stage.
    # THIS PERSON'S INTAKE IN THIS CONVERSATION, TYPED (#33 hole 7) — beside the transcript, so
    # the fourth turn of "which screen?" is a continuation and not a re-reading.
    from beeverforge.product import case as _case
    intake = _case.block_for(project, thread, user)
    ex.intake = intake or ""
    # PASSED ONLY WHEN THERE IS ONE, AND ONLY TO A MODULE THAT TAKES IT. "Only when there is one"
    # alone deferred the break instead of preventing it: a module whose `answer` predates the
    # intake answered the FIRST turn, and on the second — `note_turn` having opened a case with
    # facts — received a keyword it did not declare, raised, and took the mute path, paging on
    # every turn for a day (review of #66, 2026-09-06). The shipped module declares it; a double
    # or an add-on that does not is answered as before, every turn.
    # WHO IS ASKING, AND IN WHICH ROLE (#266 slice 4), to a module that takes it — the shipped
    # one does; a double or an add-on written before it is answered as it always was. AND WHETHER
    # THE CONVERSATION IS THEIRS ALONE (#267 slice 2): the briefing quotes the tech-lead's
    # diagnosis only to an engineer in private (ADR-0052 D10). AND WHERE IT IS ASKED (#267 slice
    # 3): the role reads the agenda this conversation may see — told to a module that has the
    # verb; a double or an add-on's module without it is answered as it always was
    from beeverforge.product.door import is_direct

    answering_in = getattr(module, "answering_in", None)
    if callable(answering_in):
        answering_in(thread)
    holding_from = getattr(module, "holding_from", None)
    if callable(holding_from):
        holding_from(ex.held_from)
    _hand_the_plan(project, thread, module)
    ex.progress("answering")
    def ask(carried: str):
        # `carried` is what `_guarded` hands over: the volatile text with the memory block on it
        return module.answer(
            text, conversation=said if apart else carried,
            **({"elsewhere": carried} if apart and carried else {}),
            pending=_proposal_summary(waiting) if waiting else "",
            **({"speaker": ex.person} if _accepts(module.answer, "speaker") else {}),
            **({"now": now} if _accepts(module.answer, "now") else {}),
            **({"attachments": list(ex.message.attachments)}
               if ex.message.attachments and _accepts(module.answer, "attachments") else {}),
            **({"private": is_direct(ex.message)} if _accepts(module.answer, "private") else {}),
            **_looking_at(ex, module),
            **({"intake": intake} if intake and _accepts_intake(module) else {}))

    carried = elsewhere if apart else said
    # WHAT HAPPENED ON A CARD THE PERSON ASKS ABOUT, from its record, built here and not left to
    # the role to reconstruct from the pull request's comments (`_the_story_of`)
    carried = _with_the_story(carried, _the_story_of(ex))
    # THE SAME QUESTION, ASKED ONCE MORE WITH A NOTE, when an act the reply announced is not done
    # (`_said_again`): checked for what is held in confidence like the first
    ex.ask_again = lambda note: _guarded(ex, ask, f"{carried}\n\n{note}".strip(), memory)
    answer = _guarded(ex, ask, carried, memory)
    if not answer.ok:
        return _could_not(project, getattr(answer, "error", ""), step="answer", language=lang)
    _answered_again(project)
    try:
        _case.note_turn(project, thread, user, text, answer, message_id=ex.message.id)
    except Exception:  # noqa: BLE001 — the case is bookkeeping; the reply is the act
        log.info("[%s] could not note the intake turn", project.name, exc_info=True)

    # SHE CANNOT SEE WHETHER A WRITE HAPPENED, so a reply that says one did is a claim she has no
    # standing to make. This turn wrote nothing — the write paths are the staged-confirmation
    # branches of `settle`, which all return before reaching here. Detected rather than edited: a
    # wrong correction is worse than a flagged sentence, and what shipped was worse than both — a
    # confirmation went unrecognised, nothing was written, and the reply announced five registered
    # requirements to somebody who believed it.
    from beeverforge.product.voice import claims_a_write

    # OBSERVED, NOT ACTED ON — and that is a retreat justified by evidence, not a shrug.
    #
    # The append shipped, and in production it fired TWICE, both times on sentences that were
    # correct. Once on a retraction ("eu disse 'Registrado o Requisito 1' … Não foi") and once on an
    # accurate history ("o texto foi gravado, o pedido de revisão não abriu"). Zero true positives
    # in the same window. A word list cannot tell "I recorded it just now" from "it was recorded
    # last time": that needs tense and temporal reference, which this is not able to read.
    #
    # And a WRONG correction is expensive in a way a missed one is not. It contradicts the agent in
    # front of the client, so the reader learns to distrust both voices — and it lands hardest on
    # exactly the honest, self-correcting messages the rule exists to produce.
    #
    # What actually removed the original harm was the prompt: she is now told, every turn, that this
    # reply writes nothing and what is still pending, and she says so herself unprompted. This stays
    # as an OBSERVATION so a real false claim is still visible to us — and if one appears in this
    # log without a matching write, the append comes back with a model reading the sentence rather
    # than a regex matching a word.
    #
    # AND A TRUE ONE APPEARED (2026-12-14): a person confirmed what twelve cards wait for, the reply
    # said they were recorded, and nothing was. So the correction is back, as ADR-0031 said it would
    # be: a model reads the sentence, against what the platform did record (`_claims_unwritten`).
    claim = claims_a_write(getattr(answer, "text", "") or "")
    ex.claim = claim
    if claim:
        # WARNING, not ERROR — recalibrated on the record: four firings in production, four false
        # positives ("Anotado", "Anotei" — her acknowledging what she UNDERSTOOD, which no word
        # list can tell from a write claim), zero true ones. An ERROR that is always wrong teaches
        # whoever watches the log to ignore ERRORs, which is how the real one gets missed. The
        # marker stays greppable; if a true positive ever shows up here, the promised model-read
        # correction is what comes back — not the louder level.
        log.warning("BEEVERFORGE_PRODUCT_FALSE_CLAIM project=%s claim=%r — the reply mentions a "
                    "completed write and this turn wrote nothing (a model reads it next, and only "
                    "a false one is corrected; see ADR-0031)", project.name, claim)
    # STORED AND READ AS PLAIN TEXT: the transcript, the model's history and the platform's own
    # parsers of the role's sentence read these words; the links a page shows are added where the
    # answer is served to it (`links.served`, `api/product_chat.py`)
    return answer


def _record_the_decisions(ex: Exchange, answer) -> None:
    """WHAT SHE ASKED A HUMAN FOR BECOMES A TRACKED LOOP. The product owner's second real
    conversation ended with three decisions requested and NOTHING recorded: loops were only ever
    opened by the board sweep, so a request made in conversation lived in a chat message and died
    when it scrolled away. Nobody would have been reminded, which is the silent-wait failure this
    platform exists to make impossible.

    ASKED OF THIS PERSON, IN THIS CONVERSATION (#266 slice 4): only they, there, close it."""
    if not getattr(answer, "decisions", None):
        return
    try:
        ex.module.record_decisions(
            answer.decisions, channel=ex.channel,
            **_scoped(ex.module.record_decisions, ex.thread, ex.user))
    except Exception:  # noqa: BLE001
        log.warning("[%s] could not record the decisions she asked for — "
                    "BEEVERFORGE_PRODUCT_DECISIONS_UNRECORDED: it asked a human for "
                    "something and nothing is tracking it", ex.project.name, exc_info=True)


def _the_elsewhere(conversation: str, merged: str) -> str:
    """What `_with_elsewhere` added to `conversation` to make `merged`: "" when it added nothing,
    and when `merged` is not the conversation followed by something (a double that returns what it
    likes) — then it is the conversation's, whole, as before."""
    if merged == conversation:
        return ""
    if not conversation:
        return merged
    if merged.startswith(conversation):
        return merged[len(conversation):].strip("\n")
    return ""


def _with_elsewhere(project, conversation: str, message: str, *, own: str,
                    agent_name: str = "") -> str:
    """The conversation in front of the role, plus what was said about the same thing ELSEWHERE in
    the project (#33 hole 3) — other conversations, other people, the channel — from the project's
    memory index. The current conversation is already there and is left out; a private
    conversation's turns reach only their own person (#46's key, kept). A memory that cannot be
    read costs the block and never the reply.

    MOVED FROM THE WORKER'S TWO TURNS (#266 slice 2), where it was the one piece of judgement the
    panel's paths had and the chat handler did not. One engine carries it for every surface.

    THE CONVERSATIONS ARE THE PRODUCT'S (ADR-0051 D2): what is read is every conversation of the
    product this project belongs to — its other registry projects' included — while the index
    itself, and the channel's messages it also reads, stay this registry project's."""
    try:
        from beeverforge.memory import transcript
        from beeverforge.memory.recall import recall, render_recall
        from beeverforge.paths import project_memory_dir
        hits = recall(getattr(project, "name", "") or "", message,
                      index_dir=project_memory_dir(project), own=own, exclude_where=own,
                      partition=transcript.partition(project))
        # NOBODY IS NAMED ACROSS CONVERSATIONS (ADR-0051 D9): the block informs the answer, and the
        # model is never handed a name from another conversation that it could repeat here.
        # WHAT THIS PERSON SAID THEMSELVES, in another private conversation of theirs, is marked
        # as theirs: a confidence of theirs was withheld from them
        elsewhere = render_recall(hits, agent_name=agent_name, name_people=False, own=own)
    except Exception:  # noqa: BLE001 — the project's memory is a bonus on top of the thread's
        log.warning("[%s] could not read the project memory", getattr(project, "name", "?"),
                    exc_info=True)
        return conversation
    if not elsewhere:
        return conversation
    return f"{conversation}\n\n{elsewhere}" if conversation else elsewhere


def _memory_of_the_turn(ex: Exchange, *, before: str):
    """What the role remembers for THIS turn (`product/confidence.py`): never raises, and gives an
    empty memory - which the check passes - when there is none or it could not be read."""
    from beeverforge.product import confidence

    return confidence.of_the_turn(ex.project, thread=ex.thread, user=ex.user, message=ex.text,
                                  before=before, module=ex.module)


def _with_the_story(carried: str, story: str) -> str:
    """`carried` — what the role is handed beside the question — with the account of the card the
    person asks about on it: beside the question, so nothing above the conversation moves."""
    return f"{carried}\n\n{story}".strip() if story else carried


def _the_story_of(ex: Exchange) -> str:
    """THE ACCOUNT OF EACH CARD THE MESSAGE ASKS "WHAT HAPPENED" ABOUT (`board_claims.asked`),
    read from its record (`lifecycle.story.account`): the setup repair, each pass and who asked for
    it, what it changed or put back, the reviews, the merge and the deploy — in the order they
    happened. Only for the cards asked about, so the prompt carries nothing for any other message.
    "" when none is asked, and for a card whose record could not be read (said in the log: the
    role is never told there was nothing)."""
    from beeverforge.lifecycle import story

    said = [story.account(history, card=card) for card, history in _the_records_asked(ex)]
    return "\n\n".join(x for x in said if x)


def _the_records_asked(ex: Exchange) -> list[tuple[str, object]]:
    """`(card, record)` for each card the message asks "what happened" about, at most three. A card
    whose record could not be read is left out, said in the log: never "nothing happened"."""
    from beeverforge.lifecycle import record
    from beeverforge.product import board_claims

    cards = list(dict.fromkeys(board_claims.asked(ex.text).story))[:3]
    if not cards:
        return []
    try:
        sink = record.keyed_sink()
    except record.Unrecordable as exc:
        log.info("[%s] no record to tell what happened on %s (%s)",
                 getattr(ex.project, "name", "?"), ", ".join(cards), str(exc)[:160])
        return []
    found = []
    for card in cards:
        try:
            found.append((card, record.read(sink, ex.project.name, card)))
        except Exception as exc:  # noqa: BLE001 — told nothing, and never "nothing happened"
            log.warning("[%s] the record of #%s could not be read for its account (%s)",
                        getattr(ex.project, "name", "?"), card, str(exc)[:160])
    return found


def _the_list_said(ex: Exchange) -> str:
    """THE LIST A PERSON ASKED FOR — what needs a business review, what needs tech intervention —
    written by the platform under the reply (`blockers_told.the_list_said`): the count and the
    items, grouped as the list groups them. The role writes the opening and nothing of the list:
    asked twice about one list, it grouped twelve items as 7 and 5, and as 6 and 6. "" for a
    message that asks for neither."""
    from beeverforge.product import blockers_told

    return blockers_told.the_list_said(ex.module, ex.lang)


def _the_story_facts(ex: Exchange, said: str) -> str:
    """THE KEY LINES OF WHAT HAPPENED ON THE CARDS THE PERSON ASKED ABOUT, said by the platform
    under the reply (`story.key_lines`), as the board's facts are (`_the_boards_facts`): the same
    question was answered once without the repair and once without the file or who asked for the
    pass, because the account reached the role as text to retell. A line the reply already says
    word for word is not said again. "" for a message that asks none."""
    from beeverforge.lifecycle import story

    out: list[str] = []
    for card, history in _the_records_asked(ex):
        lines = story.key_lines(history, card=card, language=ex.lang)
        rest = [x for x in lines[1:] if x.removeprefix("- ") not in said]
        out += [lines[0], *rest] if rest else []
    return "\n".join(out)


def _with_memory(conversation: str, memory) -> str:
    """The turn's ONE memory block appended to what the role is handed: the person's card, the
    product's memory and, apart, `Held in confidence` - the only prompt addition of lot 6."""
    block = getattr(memory, "block", "")
    if not block:
        return conversation
    return f"{conversation}\n\n{block}" if conversation else block


def _guarded(ex: Exchange, ask, elsewhere: str, memory):
    """The role's answer, checked before it is sent when private material is in play (`_checked`)
    — AND NOT SHOWN WHILE IT IS WRITTEN, then: a reply that fails the check is never sent, so the
    text the model writes is no partial and is not kept as what a person was shown when they
    press Stop (`streaming.unheard`). An answer with nothing private in play streams as ever."""
    from beeverforge.product import streaming

    if not getattr(memory, "guarded", False):
        return _checked(ex, ask, elsewhere, memory)
    with streaming.unheard():
        return _checked(ex, ask, elsewhere, memory)


def _checked(ex: Exchange, ask, elsewhere: str, memory):
    """The role's answer, checked before it is sent (ADR-0060 C1 to C3): a reply that reproduces
    private material, names another person or says that a private conversation took place is
    asked again ONCE with the rule named, then asked again WITHOUT the confidence block, and when
    that fails too the platform says it would rather not - never the failing text, which is logged
    nowhere. A reply that is not an answer passes untouched."""
    from beeverforge.product import classic_check as confidence
    from beeverforge.product.role import ProductAnswer

    answer = ask(_with_memory(elsewhere, memory))
    if not getattr(answer, "ok", False) or not memory.guarded:
        return answer
    verdict = confidence.check(answer.text or "", memory, asker=ex.user)
    if verdict.ok:
        return answer
    confidence.breach(ex.project, verdict.rule, step="reply")
    noted = _with_memory(elsewhere, memory) + "\n\n" + confidence.reask_note(
        verdict.rule, alone=memory.alone)
    again = ask(noted)
    if getattr(again, "ok", False):
        verdict = confidence.check(again.text or "", memory, asker=ex.user)
        if verdict.ok:
            return again
        confidence.breach(ex.project, verdict.rule, step="asked-again")
    bare = memory.without_confidence()
    last = ask(_with_memory(elsewhere, bare))
    if getattr(last, "ok", False):
        verdict = confidence.check(last.text or "", bare, asker=ex.user)
        if verdict.ok:
            log.warning("BEEVERFORGE_PRIVATE_GUARD_WITHOUT_BLOCK project=%s - the reply was sent "
                        "after a run without the confidence block", ex.project.name)
            return last
        confidence.breach(ex.project, verdict.rule, step="without-the-block")
    return ProductAnswer(ok=True, text=confidence.held_back(ex.lang))


# ── stage 4: gestures — what the role read the message as asking FOR ────────────────────────────

def gestures(ex: Exchange, answer) -> Reply | str | None:
    """A gesture the role read in the message, staged for its one yes — or None.

    THE ORDER IS LOAD-BEARING rather than aesthetic: `remember` holds ONE staged entry per
    conversation (see its docstring), so two branches staging in the same turn displace each other
    in silence. A broken promise outranks a request to start — it is about work already owed — and
    asking to START the agreed work is not asking for something NEW, so it must not fall through
    into a draft proposal."""
    from beeverforge.product.module import may_act

    project, module, lang = ex.project, ex.module, ex.lang
    # `thread` IS THE STAGING KEY in this stage (#266 slice 4): everything below stages for this
    # person in this conversation (`ex.key`), which is all this stage uses it for
    text, user, thread, channel, source = ex.text, ex.user, ex.key, ex.channel, ex.source
    if getattr(answer, "gesture", "") == "adjust" and getattr(answer, "gesture_card", ""):
        # FIRST, because it names the one card whose change waits on this person: what they
        # tried is not a broken promise of the product nor a new wish, it is "not yet" (#448)
        offered = _offer_adjust(ex, answer)
        if offered is not None:
            return offered
    if getattr(answer, "gesture", "") == "accept" and getattr(answer, "gesture_card", ""):
        # …AND "THAT'S IT" IS ITS OTHER HALF (#448 slice 3): a yes to what they tried, recorded
        # against the head the preview was built from — never a request, never a requirement
        offered = _offer_accept(ex, answer)
        if offered is not None:
            return offered
    if getattr(answer, "is_defect", False):
        # Who can actually unlock the pen. Asking the REPORTER to confirm and then refusing their
        # confirmation — with a refusal written for the requirement flow ("registrar como
        # requisito acordado") — was the single worst conversation the audit simulated: the person
        # confirms their own report and gets turned away in the wrong vocabulary, with no hint of
        # WHO to ask. The admins are known by id; name them.
        # SHE decided this breaks an existing promise (the corpus is hers to know); the person
        # confirms the restatement, an admin's yes files it. No requirement ceremony: the promise
        # already exists — what is being recorded is that reality disagrees with it.
        # THE DEFECT IS DRAFTED FROM THE CONVERSATION TOO (#392). It staged the person's message
        # as its restatement, so the card a coding agent read was "percebi que a caixa de texto…
        # veja o screenshot" with a title cut mid-word — #383's defect on its sibling path. It now
        # runs the same loop as a requested card: draft, floor, judge, the whole card before the
        # yes, and a held question when it is not good enough.
        compose = getattr(module, "compose_card", None)
        if callable(compose):
            composed = compose(request=text, conversation=ex.conversation,
                               reply=answer.text or "", intake=ex.intake, kind="defect",
                               language=recorded(ex.project), **_replacing(ex, compose))
            return _offer_card(ex, composed, request=text,
                               preamble=(answer.text + "\n\n") if answer.text else "",
                               kind="defect", extra={"violates": getattr(answer, "violates",
                                                                         None)})
        # a module written before the card loop — an add-on's or a double — stages the report as
        # it always did
        from beeverforge.product.voice import defect_confirmation

        replaced = remember(thread, {"kind": "defect", "restated": text.strip()[:400],
                          "reported_by": user or "",
                          "violates": getattr(answer, "violates", None),
                          # the sequence this turn's check saw: the yes re-checks what came after
                          "seq": ex.seen,
                          # no severity: nobody judged one, and printing "média" as if somebody
                          # had is a fabricated classification the fix queue would sort by
                          "source": source or "", "channel": channel},
                            lang=lang, project=project, person=user)
        ask = defect_confirmation(violates=getattr(answer, "violates", None), language=lang)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "record", language=lang)
        # the defect proposal, offered with its options. The agent's own words stay in front of
        # it: the person confirms a RESTATEMENT, so they must read it.
        body = replaced + ((answer.text + "\n\n") if answer.text else "") + ask
        return offer(project, thread, body)

    # AN ACT ON A REQUIREMENT THE ROLE PROPOSED (#565): agree, drop, record a decision, note a
    # fact. Each was reached by a fixed sentence alone, before the model — "pode aceitar o 66"
    # matched nothing, and the model that understood it had no act to hand it to. Staged by the
    # branch the sentence reached, so what is checked before the question and what the yes
    # executes are the same; the role's reply goes in front of the question or of why nothing was
    # staged.
    from beeverforge.product.role import GESTURE_INTENT

    intent = GESTURE_INTENT.get(getattr(answer, "gesture", ""))
    if intent == "waits" and getattr(answer, "queue_acts", None):
        # WHAT CARDS WAIT FOR, AND CARDS PUT IN THE QUEUE, IN ONE MESSAGE: one proposal of both
        # (2026-12-14) — the twelve waits a person confirmed beside a request to queue a card were
        # lost to a proposal of other cards, and the reply said they were recorded
        return _stage_together(ex, answer)
    if intent:
        # A SECOND ACT IN THE SAME REPLY IS NOT STAGED (one entry per conversation), and the
        # person who asked for both is told which, and why, before the one question they get
        later = _later(ex, answer)
        # …BUT SEVERAL OF ONE KIND ARE ONE PROPOSAL (the call of 2026-12-12): the waits of a dozen
        # cards, staged as one entry, confirmed by one yes, each written through its own card
        if len(getattr(answer, "gesture_batch", None) or []) > 1:
            proposed = _stage_batch(ex, answer, intent, later=later)
            if proposed:
                return proposed
        proposed = _run_intent(project, intent,
                               {**(getattr(answer, "gesture_args", None) or {}),
                                "preamble": f"{answer.text}\n\n" if answer.text else "",
                                "later": later},
                               module=module, lang=lang, user=user,
                               on_it=ex.on_it, thread=ex.thread, channel=channel, key=thread)
        if proposed:
            return proposed

    # A GESTURE THE MODEL RECOGNISED that the word list did not (role.QUEUE_MARKER). The pattern
    # in `product_intents` still runs first and still short-circuits — this is the escape for the
    # phrasings it does not carry, and it costs nothing extra because this call already happened.
    #
    # AFTER `is_defect` AND BEFORE `is_request` — see this stage's docstring for why.
    if getattr(answer, "is_ticket", False):
        # SHE decided the person asked for a card, as described — not a broken promise and not a
        # wish to be argued into a requirement. The same gate as a defect, for the same reason: it
        # puts a card on the client's board.
        #
        # THE CARD IS DRAFTED FROM THE CONVERSATION, NOT FROM THIS MESSAGE (#383). In a real
        # conversation the description comes first and the gesture last, so the message that
        # read as "open a card" was the whole card. Now the role drafts it from everything the
        # conversation established, the floor and the judge check it (`product/cards.py`), and
        # the person reads the WHOLE card before the yes. Twice not good enough: nothing is
        # staged, the question that would make it possible is asked instead, and the person's
        # answer goes straight to one redraft (`resume_card`), never into a whole new turn.
        compose = getattr(module, "compose_card", None)
        preamble = (answer.text + "\n\n") if answer.text else ""
        if not callable(compose):
            # a module written before the card was drafted — an add-on's or a double — is staged
            # as it always was, rather than refused: it cannot draft, and it said a card was asked
            return _stage_ticket_as_said(ex, answer)
        composed = compose(request=text, conversation=ex.conversation, reply=answer.text or "",
                           intake=ex.intake, title=getattr(answer, "ticket_title", "") or "",
                           language=recorded(ex.project), **_replacing(ex, compose))
        return _offer_card(ex, composed, request=text, preamble=preamble)
    if getattr(answer, "gesture", "") == "queue" and _queue_acts(answer):
        # CARDS NAMED FOR THE QUEUE, before an order in the same reply: the move first
        return _queue_these(ex, answer)
    if getattr(answer, "is_reorder", False) and getattr(answer, "order", None):
        # SHE READ AN ORDER (#33 slice 9, the chat half of `reorder`). Staged like the queue: the
        # person reads the order back and confirms it, an admin's yes writes it. Not the queue
        # gesture — writing the order starts nothing — but it decides what the next start spends
        # on, so it waits for the same yes. THE ORDER TRAVELS UNTOUCHED: no sort, no set, top first
        # as they said it.
        #
        # READ AGAINST THE BOARD BEFORE IT IS ASKED (`queueing.plan`): a backlog card asked ahead
        # of a queued one goes in the queue first, or no board can hold the order — so the question
        # says it, and that it spends, and the yes queues exactly those (`to_queue`)
        from beeverforge.product import queueing

        order = queueing.plan(module, [str(n) for n in answer.order])
        # A CARD THAT WAITS NOWHERE HAS NO PLACE TO BE GIVEN, said before the question, with why
        told = "".join(f"{queueing.sentence(why)}\n\n"
                       for why in queueing.elsewhere_text(order, lang))
        if not order.numbers:
            return ((answer.text + "\n\n") if answer.text else "") + told.strip()
        replaced = remember(thread, {"kind": "reorder", "numbers": order.numbers,
                                     "to_queue": order.to_queue, "channel": channel},
                            lang=lang, project=project, person=user)
        ask = told + queueing.ask_to_order_text(order, lang)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "order", language=lang)
        body = replaced + ((answer.text + "\n\n") if answer.text else "") + ask
        return offer(project, thread, body)
    if getattr(answer, "gesture", "") == "queue":
        # HER ANSWER TRAVELS WITH IT. Both sibling branches carry `answer.text` in front of what
        # they stage — a person confirms a proposal, so they must read what she said about it —
        # and this one dropped it: she answered the question and the reply was replaced by a bare
        # queue. The gesture was recognised BY reading the message; throwing away the reading is
        # the one thing that makes the marker path worse than the pattern it exists to rescue.
        # A sentence naming cards OTHER than the staged ones is dropped in `_queue_reply` (#475):
        # "only card #1" beside a button that queues #1-#3 is a yes to something unread.
        proposed = _run_intent(project, "queue",
                               {"preamble": f"{answer.text}\n\n" if answer.text else "",
                                # what the person wrote: the cards they named are told to whoever
                                # proposes, and one left out is said
                                "words": text},
                               module=module, lang=lang, user=user,
                               on_it=ex.on_it, thread=ex.thread, channel=channel, key=thread)
        if proposed:
            # WHOLE AND UNTOUCHED, like `offered` in the staging stage: `_queue_reply` can return a
            # proposal carrying its confirmation, and interpolating one into an f-string used to
            # turn it into a plain `str` — the boundary then could not tell it was already posted
            # and the proposal went out twice.
            return proposed
    return None


def _queue_acts(answer) -> list[dict]:
    """What the role's reply puts in the queue (`role._queue_named`), each the cards named, or
    selected in words, and where — `[]` for the bare start of the agreed work."""
    args = getattr(answer, "gesture_args", None) or {}
    return (list(getattr(answer, "queue_acts", None) or [])
            or ([dict(args)] if args.get("numbers") or args.get("select") else []))


def _stage_together(ex: Exchange, answer) -> Reply | str | None:
    """THE DECISIONS ABOUT WHAT CARDS WAIT FOR, AND THE CARDS PUT IN THE QUEUE, AS ONE PROPOSAL with
    one yes: `{"kind": "together", "parts": [<the waits>, <the queue>]}`, each part exactly the
    entry it is on its own, shown whole before the question and performed in that order by its own
    executor (`confirm._confirm_together`). When nothing is left of one half, the other is proposed
    as it always was, with why the first is not."""
    from beeverforge.product import queueing
    from beeverforge.product.module import may_act, unauthorized_message
    from beeverforge.product.role import BATCH_LIMIT
    from beeverforge.product.voice import batch_confirmation, waits_confirmation

    project, lang, user = ex.project, ex.lang, ex.user
    preamble = f"{answer.text}\n\n" if answer.text else ""
    if not may_act(project, user) and not _admin_mentions(project):
        return undone(preamble, unauthorized_message(project),
                      name=getattr(getattr(project, "product", None), "agent_name", "") or "")
    said = list(getattr(answer, "gesture_batch", None) or []) or [dict(answer.gesture_args)]
    items, _kept, left, more = _read_batch(ex, said, "waits")
    # THE QUEUE IS READ AS IT WILL BE AFTER THE YES, which writes the decisions first
    decided = {i["number"]: list(i["depends_on"]) for i in items}
    moves, told = queueing.prepare(ex.module, _queue_acts(answer), lang, decided=decided)
    preamble = _as_staged(answer, moves)
    told_queue = "".join(f"{line}\n\n" for line in told)
    if not moves:
        told_queue = _later(ex, answer) + told_queue
        if len(said) > 1:
            return _stage_batch(ex, answer, "waits", later=told_queue, preamble=preamble)
        return _run_intent(project, "waits", {**said[0], "preamble": preamble,
                                              "later": told_queue},
                           module=ex.module, lang=lang, user=user, on_it=ex.on_it,
                           thread=ex.thread, channel=ex.channel, key=ex.key)
    told_waits = _left_out_said(left, lang)
    if not items:
        return _queue_these(ex, answer, told=told_waits)
    told_waits = _later(ex, answer) + told_waits
    waits = (items[0] if len(items) == 1 and not more else
             {"kind": "batch", "of": "waits", "items": items, "more": more, "channel": ex.channel,
              "asked_by": user or ""})
    queue = queueing.staged(moves, channel=ex.channel, limit=BATCH_LIMIT)
    replaced = remember(ex.key, {"kind": "together", "parts": [waits, queue],
                                 "channel": ex.channel, "asked_by": user or ""},
                        lang=lang, project=project, person=user)
    asks = [waits_confirmation(number=waits["number"], waits=waits["depends_on"],
                               reason=waits["reason"], language=lang)
            if waits["kind"] == "waits" else
            batch_confirmation("waits", items, more=more, language=lang),
            told_queue + queueing.ask_to_queue_text(queue, ex.module, lang, decided=decided),
            queueing.say("ask.both", lang)]
    ask = "\n\n".join(asks)
    if not may_act(project, user):
        ask += admins_must_confirm(_admin_mentions(project), _BATCH_ADMIN_WORD["waits"],
                                   language=lang)
    return offer(project, ex.key, replaced + preamble + told_waits + ask)


def _as_staged(answer, moves: list[dict]) -> str:
    """THE REPLY OVER A QUEUE PROPOSAL SAYS WHAT THE PROPOSAL DOES (the re-check of 2026-12-14):
    "#41 goes to the end of the queue", the role's own sentence, stood right above the platform's
    "#41 does not go in the queue". Once `moves` are staged, the reply's sentences that say a card
    goes in that the moves do not take, or a place they do not give, are left out of what goes in
    front of the proposal (`board_claims.as_staged`): the platform's sentence about the card is in
    the reply already. Returns what is left of the reply, "" for nothing. `answer.text` is left as
    it was: a reply whose act is refused is written again from it (`_acted`)."""
    from beeverforge.product import board_claims

    said = board_claims.as_staged(answer.text, _queue_acts(answer), moves) if answer.text else ""
    return (said + "\n\n") if said else ""


def _queue_these(ex: Exchange, answer, *, told: str = ""):
    """THE CARDS A PERSON NAMED, STAGED TO GO IN THE QUEUE WHERE THEY ASKED. Nothing chooses among
    them: what they asked for is what the question names and what the yes does, through the ask to
    the Tech Lead and its start check (`confirm._confirm_named_queue`). "Put #33 first" was handed
    to a second model that proposes what should start, and it proposed four other cards."""
    from beeverforge.product import queueing
    from beeverforge.product.module import may_act
    from beeverforge.product.role import BATCH_LIMIT

    # WHAT THE BOARD ALREADY SAYS NO TO is said before the question (`queueing.prepare`): a card the
    # factory took up has no queue to go in, a place beside a card that is not queued is no place,
    # and a selection said in words is the exact cards the board has for it. The start check is the
    # Tech Lead's, after the yes: it may ask a model for minutes
    moves, said = queueing.prepare(ex.module, _queue_acts(answer), ex.lang)
    preamble = _as_staged(answer, moves)
    told += "".join(f"{line}\n\n" for line in said)
    if not moves:
        return preamble + told.strip()
    if not may_act(ex.project, ex.user) and not _admin_mentions(ex.project):
        # NO YES COULD COUNT: nothing is staged and nobody is asked, they are told who may at once
        from beeverforge.product.module import unauthorized_message

        return undone(preamble, unauthorized_message(ex.project),
                      name=getattr(getattr(ex.project, "product", None), "agent_name", "") or "")
    entry = queueing.staged(moves, channel=ex.channel, limit=BATCH_LIMIT)
    replaced = remember(ex.key, entry, lang=ex.lang, project=ex.project, person=ex.user)
    ask = queueing.ask_to_queue_text(entry, ex.module, ex.lang)
    if not may_act(ex.project, ex.user):
        # TOLD BEFORE THE QUESTION, not after their yes: who may, and that it is kept for them
        ask = only_who_may(_admin_mentions(ex.project), language=ex.lang) + "\n\n" + ask
    later = _later(ex, answer, also=("order",) if getattr(answer, "is_reorder", False) else ())
    return offer(ex.project, ex.key, replaced + preamble + later + told + ask)


def _say_what_was_not_done(ex: Exchange, answer) -> None:
    """THE REPLY SAYS WHAT IT DID NOT KEEP (the sandbox check of 2026-12-12): every note of its own
    the reply carried that no reader could take (`role._sweep`, `ProductAnswer.lost_acts`) is named
    in one line at its end, in the person's language. For a note of the role's own only
    (`_ITS_OWN_NOTES`): the claim of any other act is replaced, never kept above this line
    (`_the_reply`)."""
    from beeverforge.product.voice import acts_not_done

    lost = list(getattr(answer, "lost_acts", None) or [])
    said = acts_not_done(lost, language=ex.lang) if lost else ""
    if said:
        answer.text = "\n\n".join(x for x in (str(answer.text or "").strip(), said) if x)


def _tell_the_operators(ex: Exchange, answer) -> list[str]:
    """THE ROLE TELLS THE FACTORY'S OPERATORS WHAT ONLY THEY CAN FIX (the call of 2026-12-12): each
    notice its reply carries (`role.NOTICE_MARKER`) goes to them at once (`ops/notice.py`) — what
    it saw, the card or this conversation, and the person's words — and the line that says it was
    reported, and how the person hears back, ends the reply. It needs no yes: it changes nothing in
    the product. The role, without it, told a business person to find the platform team. Returns
    the lines it added, for a reply that is written again (`_the_reply`).

    WHAT THEY SAY OF A MATTER ALREADY RAISED GOES UNDER ITS NOTICE: the one the marker names, the
    one the person named, or today's about the same card (`notice.notify`). WHAT DID NOT REACH THE
    OPERATORS IS SAID AS THAT, and the role's own sentence that it did is not said over it."""
    notices = list(getattr(answer, "notices", None) or [])
    if not notices:
        return []
    from beeverforge.ops import notice
    from beeverforge.product.known import without_what_is_with_the_operators
    from beeverforge.product.voice import operators_not_told

    lines, not_there = [], False
    for said in notices:
        # THE CARD IS READ AGAIN BEFORE ANYBODY IS TOLD: one merged since the role read it is not
        # reported as waiting for its merge
        card = _notice_card(ex, said)
        now = _state_now(ex, card)
        # ONLY THE CARD IT IS ABOUT decides: a card the notice merely names is a side remark, kept
        # with the notice (`_what_it_rests_on`) and shown with its state now, and never stops it
        past = _moved_past(ex, card, now)
        if past:
            log.warning("BEEVERFORGE_OPERATOR_NOTICE_OVERTAKEN project=%s card=%s — not sent: %s",
                        getattr(ex.project, "name", "?"), card, past)
            lines.append(operators_not_told(state=past, language=ex.lang))
            not_there = True
            continue
        made = _under_the_notice_named(ex, said, card) or notice.notify(
            ex.project, seen=notice.without_its_name(said.get("seen", "")), words=ex.text,
            card=card, conversation=ex.thread, by=notice.PRODUCT, language=ex.lang, state=now,
            rests_on=_what_it_rests_on(ex, card, said), who=ex.user)
        not_there = not_there or made.added is False
        if made.said and made.said not in lines:
            lines.append(made.said)
    if not_there:
        answer.text = without_what_is_with_the_operators(answer.text or "")
    answer.text = "\n\n".join(x for x in (str(answer.text or "").strip(), *lines) if x)
    return lines


def _under_the_notice_named(ex: Exchange, said: dict, card: str):
    """What the reply tells the operators, put under the notice it names by its id — or under the
    one the PERSON named, when the marker is about that notice's card or about none ("add it to
    N-…, open no other"). None when neither names one that was raised: it is then raised as any
    other."""
    from beeverforge.ops import notice

    theirs = notice.named(ex.text)
    wanted = notice.named(f"{said.get('seen', '')} {said.get('card', '')}")
    try:
        for one in notice.raised(ex.project, *(wanted or theirs)) if wanted or theirs else ():
            # ONE THEY HAVE ANSWERED, and that only the person mentions, takes nothing more: what is
            # told now is raised as any other, or it would reach nobody
            if not wanted and not one["open"]:
                continue
            about = canonical_ref(one.get("card") or "")
            if wanted or (len(theirs) == 1 and (not card or not about
                                                or canonical_ref(card) == about)):
                return notice.under(
                    ex.project, one["id"], words=notice.without_its_name(said.get("seen", "")),
                    theirs=ex.text, who=ex.user, conversation=ex.thread, language=ex.lang)
    except Exception as exc:  # noqa: BLE001 — it is raised as any other, and the log says why
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNREAD project=%s (%s) — the notice named could "
                    "not be looked up", getattr(ex.project, "name", "?"), str(exc)[:160])
    return None


def _write_what_is_outside(ex: Exchange, answer) -> list[str]:
    """WHAT SOMEBODY OUTSIDE HAS TO DO, written down on this person's word (`role.OUTSIDE_MARKER`,
    `outside.written`): the line that says so, with the text to send them, ends the reply. Returns
    the lines, for a reply that is written again (`_the_reply`)."""
    from beeverforge.product import outside

    lines = outside.written(ex.project, getattr(answer, "outside", None) or [],
                            by=ex.user, language=ex.lang)
    if lines:
        answer.text = "\n\n".join(filter(None, [str(answer.text or "").strip(), *lines]))
    return lines


def _the_test_evidence(ex: Exchange, answer) -> tuple[list[str], object | None]:
    """THE EVIDENCE THAT A CARD'S TESTS PASS, written under the reply by the platform
    (`role.TESTS_MARKER`, `runtime/test_evidence.py`): the run, its commit, its date, its
    environment, the tests and their results, and what could not be read. `(what was added, the
    first card's evidence a run of the project's pipeline would complete, or None)`. Never raises:
    a read that failed is said in it."""
    cards = list(getattr(answer, "tests_of", None) or [])
    if not cards:
        return [], None
    from beeverforge.product.module import may_act
    from beeverforge.runtime import test_evidence

    may_run = may_act(ex.project, ex.user)
    found = [test_evidence.of_card(ex.project, card) for card in cards]
    lines = [test_evidence.told(one, language=ex.lang, may_run=may_run) for one in found]
    asked = set(getattr(answer, "tests_filed", None) or [])
    filing = _the_evidence_to_file(ex, answer, [one for one in found if one.card in asked])
    lines += [filing] if filing else []
    said = str(answer.text or "").strip()
    answer.text = "\n\n".join(x for x in (said, *lines) if x)
    return lines, next((one for one in found if one.offers), None) if may_run else None


def _the_evidence_to_file(ex: Exchange, answer, found: list) -> str:
    """THE EVIDENCE FILED AS A DOCUMENT, ON THE PERSON'S WORD (the live check of 2026-12-15): asked
    to file it, the role only wrote it under its reply. Each piece of `found` is kept as a file of
    this conversation (`test_evidence.as_document`, in the language the product records in) and the
    reply's act becomes the one that files any file a conversation holds (`file`, `[[ARQUIVAR]]`):
    staged for the yes by its own branch, filed into the context repository on it, its path said.
    Returns the platform's sentence for a filing that is not proposed here — another act of the
    reply holds the one proposal, or nothing could be kept — and "" when it is."""
    from beeverforge.product.voice import not_in_this_proposal
    from beeverforge.runtime import test_evidence

    if not found:
        return ""
    if _announced(answer) or getattr(answer, "queue_acts", None):
        # ONE PROPOSAL A REPLY: the filing is named as not in it, never staged over the other act
        return not_in_this_proposal(["file"], language=ex.lang)
    kept = _keep_the_evidence(ex.project, ex.thread, found, lang=ex.lang)
    if not kept:
        return test_evidence.say("not_kept", ex.lang)
    answer.gesture, answer.gesture_args = "file", {"files": "; ".join(kept)}
    return ""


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


def _offer_the_test_run(ex: Exchange, said: str, evidence) -> Reply | str:
    """The run of the project's pipeline that would hold a card's results, staged for this
    person's yes: it spends the project's build service, so nothing runs before it."""
    from beeverforge.runtime import test_evidence

    replaced = remember(ex.key, {"kind": "tests", "number": evidence.card,
                                 "pipeline": evidence.pipeline, "branch": evidence.branch,
                                 "channel": ex.channel, "asked_by": ex.user or ""},
                        lang=ex.lang, project=ex.project, person=ex.user)
    ask = test_evidence.say("ask", ex.lang)
    return offer(ex.project, ex.key, f"{replaced}{said}\n\n{ask}")


def _the_same_act(before: dict, now: dict) -> bool:
    """Whether `now` is `before` proposed again: the same act on the same card — or a batch of the
    same act — never a requirement draft, whose whole text the page shows anyway."""
    if str(now.get("kind") or "") != str(before.get("kind") or ""):
        return False
    if str(now.get("kind") or "") == "batch":
        return str(now.get("of") or "") == str(before.get("of") or "")
    number = canonical_ref(now.get("number")) if now.get("number") else ""
    return bool(number) and number == (canonical_ref(before.get("number"))
                                       if before.get("number") else "")


def _what_moved(old: str, new: str) -> tuple[str, str]:
    """`(before, now)` of one changed line, cut to the words that differ when the line is long —
    "February" for "March" in a sentence that is otherwise the same, never the sentence twice.
    A short line, or one that changed nearly whole, is said whole."""
    from difflib import SequenceMatcher

    a, b = old.split(), new.split()
    if not a or not b or len(b) <= 8:
        return old, new
    spans = [(" ".join(a[i1:i2]), " ".join(b[j1:j2]))
             for tag, i1, i2, j1, j2 in SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes()
             if tag != "equal"]
    if not spans or sum(len(n.split()) for _o, n in spans) > len(b) // 2:
        return old, new
    return " … ".join(o for o, _n in spans if o), " … ".join(n for _o, n in spans if n)


def _only_what_changed(ex: Exchange, answer, offered):
    """THE SAME ACT PROPOSED AGAIN, AFTER A YES THAT CHANGED IT, SAYS ONLY WHAT CHANGED (the call
    of 2026-12-12): a person who answered "yes, but…" was shown the whole proposal over, and could
    not see what their "but" had moved. Read off the two proposals' own summaries
    (`staging._proposal_summary`), line by line, in the conversation's language: the role's reply,
    then what changed, then one question. Anything else is offered as it was."""
    from beeverforge.product.staging import _proposal_summary
    from beeverforge.product.voice import only_what_changed

    before = getattr(ex, "replacing", None)
    if not isinstance(offered, Reply) or offered.options is None or not isinstance(before, dict):
        return offered
    now = pending_for(ex.key, project=ex.project)
    if now is None or now is before or not _the_same_act(before, now):
        return offered
    old = _proposal_summary(before, language=ex.lang).splitlines()
    new = _proposal_summary(now, language=ex.lang).splitlines()
    was = {line.partition(": ")[0]: line.partition(": ")[2] for line in old}
    changed: list[tuple[str, str, str]] = []
    for line in new:
        label, _sep, value = line.partition(": ")
        if line not in old:
            changed.append((label, *_what_moved(was.get(label, ""), value)))
    labels = {label for label, *_rest in changed}
    changed += [(line.partition(": ")[0], line.partition(": ")[2], "") for line in old
                if line not in new and line.partition(": ")[0] not in labels]
    if not changed:
        return offered
    log.info("BEEVERFORGE_PRODUCT_PROPOSED_AGAIN key=%s kind=%s changed=%d — said as what "
             "changed", ex.key, now.get("kind"), len(changed))
    said = str(getattr(answer, "text", "") or "").strip()
    text = "\n\n".join(x for x in (said, only_what_changed(changed, language=ex.lang)) if x)
    return offered.model_copy(update={"text": text})


def _reopen_what_was_settled(ex: Exchange, answer) -> str | None:
    """THE ROLE REOPENS AN ACCEPTANCE THE PLATFORM SETTLED BY MISTAKE (K2): its act
    (`role.REOPEN_MARKER`), performed now — it only asks a question again, so nobody's yes is
    needed. Each acceptance named, asked in THIS conversation, is reopened
    (`followup.reopen_acceptance`) and asked again UNDER the role's reply, whose line records it
    asks it (`Exchange.asks`), so the person's next yes answers it. What could not be reopened is
    said in the person's language. None when the reply reopens nothing."""
    from beeverforge.product import followup, last_asked

    named = [str(x) for x in (getattr(answer, "reopen", None) or []) if str(x).strip()][:3]
    if not named:
        return None
    lines: list[str] = []
    refused = 0
    for what in named:
        # WHO MAY: the person that question was asked of, or a product admin (`speaker`) — anybody
        # else in the room cannot have the role undo another person's answer. And the person's
        # own words are not copied into the permanent ledger: the reason says who and where.
        done = followup.reopen_acceptance(ex.project, what, by=ex.user, conversation=ex.thread,
                                          ask=False, language=ex.lang, speaker=ex.user,
                                          why="the role reopened it on the person's word")
        if done.state == followup.REOPENED and done.loop is not None:
            agent = getattr(getattr(ex.project, "product", None), "agent_name", "") or ""
            lines.append(followup.acceptance_question(done.loop, agent_name=agent,
                                                      language=ex.lang))
            ex.asks = last_asked.mark(last_asked.ACCEPTANCE, done.subject)
        else:
            lines.append(done.said)
            refused += 1
    # THE ROLE'S OWN SENTENCE CLAIMS THE REOPENING ("Reabro a pergunta…"): when nothing was
    # reopened it is left out, and the outcome is said alone
    said = "" if refused == len(named) else str(getattr(answer, "text", "") or "").strip()
    return "\n\n".join(x for x in (said, *lines) if x)


def _offer_the_answer(ex: Exchange, answer) -> Reply | str | None:
    """The person's answer in a needs-action conversation, staged as ONE confirmation, "your answer
    for the Tech Lead" (#1033) — or None when this message is no such answer.

    A NEEDS-ACTION CONVERSATION IS AN ORDINARY ONE: the person's messages are ordinary turns of the
    role, with the question for context, and a question put to the role is a conversation and not
    an answer. The role's reply stays in front; what is staged is the person's own words (and the
    files they attached), which they confirm before the Tech Lead is given anything."""
    from beeverforge.product import action_sessions, shared
    from beeverforge.product.voice import tl_answer_confirmation

    if not str(ex.thread or "").startswith(shared.PREFIX):
        return None
    session = action_sessions.session_of(ex.project, ex.thread)
    if session is None or session.about.get("settled_at"):
        return None
    if not action_sessions.is_the_person_asked(ex.project, session, ex.user):
        # ONLY THE PERSON ASKED GIVES THE TECH LEAD THE ANSWER (#1094): an admin reads the
        # conversation and talks in it, and what they say is a turn — never staged as the answer
        return None
    text = " ".join(str(ex.text or "").split())
    files = [{"id": str(f.get("id") or ""), "name": str(f.get("name") or "")}
             for f in (ex.message.attachments or ()) if isinstance(f, dict)]
    if not text and not files:
        return None
    if text.endswith("?") and not files:
        return None
    card = str(session.about.get("card") or "")
    ref = card or (f"REQ-{int(session.about['requirement']):04d}"
                   if str(session.about.get("requirement") or "").isdigit() else "")
    # COMPOSED BY THE PO FROM THE WHOLE DIALOGUE, not the latest line (flow v2 lot 5): one model
    # call that judges whether the person has settled the point and, if so, writes what will be
    # passed on in the record's language and in the person's. A correction composes it again.
    from beeverforge.product.language import recorded

    try:
        composed = action_sessions.compose_answer(
            ex.project, ex.module, question=str(session.about.get("question") or ""),
            dialogue=str(getattr(ex, "conversation", "") or ""), latest=text or "(a file)",
            record_language=recorded(ex.project), person_language=ex.lang or "",
            # THE REQUIREMENT'S OPEN QUESTIONS, for the same call to say which the answer settles
            questions=[] if card else _the_requirements_open_questions(ex, session))
        if composed is None:
            return None
    except Exception:  # noqa: BLE001 — the person's own words are the answer, and it is said
        waits = pending_for(ex.key, project=ex.project)
        if waits is not None and waits.get("kind") == "tl_answer" and (
                waits.get("thread") == ex.thread):
            # AN ANSWER THAT WAITS FOR THEIR YES IS NEVER REPLACED BY A MESSAGE NOBODY COULD READ: a
            # "thank you", while the model was away, became the answer the next yes sent. What
            # waits is put in front of them again, as it is
            log.warning("BEEVERFORGE_NEEDS_ACTION_ANSWER_KEPT project=%s thread=%s — the latest "
                        "message could not be read; the answer that waits is offered again",
                        getattr(ex.project, "name", "?"), ex.thread, exc_info=True)
            before = (answer.text + "\n\n") if getattr(answer, "text", "") else ""
            return offer(ex.project, ex.key, before + tl_answer_confirmation(
                ref=ref, text=str(waits.get("shown") or waits.get("text") or ""),
                files=[str(f.get("name") or "") for f in waits.get("attachments") or ()],
                language=ex.lang))
        log.warning("[%s] could not compose the answer for the Tech Lead — the person's own "
                    "words are offered", getattr(ex.project, "name", "?"), exc_info=True)
        # NAMING NO QUESTION IS NOT "SETTLES NONE": with no `settles` the yes reads the
        # requirement's document for the questions this answer settles (asks.apply_the_answer_on
        # _the_card); an empty list there would close none and ask the first one again, for ever
        composed = {"record": text, "shown": text, "spoken": {}}
    # `settles` only when the composing call named them (see above): its absence is the signal
    named = {"settles": composed.get("settles") or []} if "settles" in composed else {}
    replaced = remember(ex.key, {"kind": "tl_answer", "thread": ex.thread, "card": card,
                                 "text": composed["record"], "shown": composed["shown"],
                                 "spoken": composed.get("spoken") or {},
                                 "attachments": files, "seq": ex.seen, "source": ex.source or "",
                                 "channel": ex.channel, **named},
                        lang=ex.lang, project=ex.project, person=ex.user)
    ask = tl_answer_confirmation(ref=ref, text=composed["shown"],
                                 files=[f["name"] for f in files], language=ex.lang)
    preamble = (answer.text + "\n\n") if getattr(answer, "text", "") else ""
    return offer(ex.project, ex.key, replaced + preamble + ask)


def _the_requirements_open_questions(ex: Exchange, session) -> list[str]:
    """The open questions of the requirement a conversation is about, as its document says them NOW
    (an answer given anywhere closes them there) — the session's own list only when the document
    cannot be read. Never raises: no questions named lets the yes read the document itself."""
    number = str(session.about.get("requirement") or "")
    if number.isdigit() and ex.module is not None:
        try:
            from beeverforge.product.corpus import open_questions

            req = ex.module.context().corpus.by_number(int(number))
            if req is not None:
                return open_questions(str(getattr(req, "body", "") or ""))
        except Exception as exc:  # noqa: BLE001 — the session's list is said instead
            log.warning("BEEVERFORGE_GATE_QUESTIONS_UNREAD REQ-%s (%s): the conversation's own "
                        "list is used", number, str(exc)[:160])
    kept = [str(q) for q in session.about.get("questions") or [] if str(q).strip()]
    return kept or [q for q in str(session.about.get("question") or "").split(" / ") if q.strip()]


def _offer_adjust(ex: Exchange, answer) -> Reply | str | None:
    """Another pass on the change that waits on this person, staged for their yes — or what
    happens instead, said in the conversation (#448). None for a module that cannot prepare one
    (an add-on's, a double), and the turn goes on as before.

    THE ROLE'S UNDERSTANDING, THEN THE PROPOSAL. Its reply stays in front — the person confirms a
    restatement of what they said, so they must read it — and the proposal under it names the
    pass, the bar it is judged against, and that the card is corrected to match. When no pass can
    be sent (not theirs, nothing waiting, a pass already running, the project's passes spent) the
    reply says why and what happens next, and nothing is staged: NEVER A BARE REFUSAL."""
    prepare = getattr(ex.module, "prepare_adjustment", None)
    if not callable(prepare):
        return None
    number = canonical_ref(getattr(answer, "gesture_card", "") or "")
    preamble = (answer.text + "\n\n") if answer.text else ""
    ex.on_it()
    prepared = prepare(number, actor=ex.user, conversation=ex.conversation,
                       reply=answer.text or "", request=ex.text, language=ex.lang)
    if not prepared.ok:
        return undone(preamble, prepared.said)
    return _stage_the_pass(ex, number, prepared, preamble)


def _offer_another_pass(ex: Exchange, card: str, *, arrival_ts: str = "") -> Reply | str | None:
    """"NOT YET" ON A CHANGE AT THE LAST GATE, staged as another pass for the person's yes — or
    what happens instead, said plainly (#448 slice 4). None for a module that cannot prepare one
    (an add-on's, a double), and the settling stage's own sentence is said.

    IT WAS A PROMISE NOBODY KEPT. "I will take this back to the team with what you said, and come
    back when it is fixed" — and nothing took anything to anybody: the job waited out its window at
    the gate and held, and the requester's words were in no record a pass could read. Now it is
    slice 1's proposal, drafted from THIS conversation by the same module (`prepare_adjustment`),
    worded for a change already in (`Gate.merged`): the pass is a new change and what is live
    stays as it is. When no pass can be sent — not theirs, passes spent, the engine unreachable —
    the reply says why and what happens next, and nothing is staged: NEVER A PROMISE."""
    from beeverforge.product.voice import engine_said

    prepare = getattr(ex.module, "prepare_adjustment", None)
    if not callable(prepare):
        return None
    number = canonical_ref(card)
    agent = getattr(getattr(ex.project, "product", None), "agent_name", "") or ""
    preamble = (f"{agent}: " if agent else "") + engine_said("nothing_released",
                                                             language=ex.lang) + "\n\n"
    ex.on_it()
    # FROM THE CONVERSATION, NEVER THE MESSAGE ALONE (ADR-0054 D1): read here, as the answer
    # stage reads it, because the settling stage that heard "não funcionou" never builds it
    said, _before = _this_conversation(ex, arrival_ts=arrival_ts)
    ex.conversation = said
    prepared = prepare(number, actor=ex.user, conversation=said, reply="", request=ex.text,
                       language=ex.lang)
    if not prepared.ok:
        why = prepared.said or ""
        return preamble + (why[:1].upper() + why[1:])
    return _stage_the_pass(ex, number, prepared, preamble)


def _stage_the_pass(ex: Exchange, number: str, prepared, preamble: str) -> Reply | str:
    """A prepared pass staged for this person's yes, under the proposal that names it — the one
    staging of another pass, whether the role read the gesture or a "not yet" at the last gate."""
    from beeverforge.product.voice import adjust_confirmation

    gate = prepared.gate
    this = (gate.passes - gate.left + 1
            if gate is not None and gate.passes is not None and gate.left is not None else None)
    replaced = remember(ex.key, {"kind": "adjust", "number": number,
                                 "instruction": prepared.instruction,
                                 "criteria": list(prepared.criteria),
                                 "keeps": prepared.keeps,
                                 "pr_url": getattr(gate, "pr_url", "") or "",
                                 "seq": ex.seen, "source": ex.source or "",
                                 "channel": ex.channel},
                        lang=ex.lang, project=ex.project, person=ex.user)
    ask = adjust_confirmation(number=number, instruction=prepared.instruction,
                              criteria=prepared.criteria, keeps=prepared.keeps,
                              pass_number=this, passes=getattr(gate, "passes", None),
                              language=ex.lang, merged=bool(getattr(gate, "merged", False)))
    return offer(ex.project, ex.key, replaced + preamble + ask)


def _offer_accept(ex: Exchange, answer) -> Reply | str | None:
    """The requester's yes to the change that waits on them, staged for their confirmation — or
    why nothing can be recorded, said in the conversation (#448 slice 3). None for a module that
    cannot prepare one (an add-on's, a double), and the turn goes on as before.

    THE HEAD IS FIXED HERE, when it is staged: the one the preview was built from, which is what
    the person tried. The yes records THAT head, and is refused if the preview was rebuilt from
    another in between (`ProductModule.accept_change`) — a yes never stands for a later push.
    Nothing is staged when there is nothing to accept (not theirs, nothing waiting, a pass
    running, nothing tried, the change moved since): NEVER A BARE REFUSAL."""
    from beeverforge.product.voice import accept_change_confirmation

    prepare = getattr(ex.module, "prepare_acceptance", None)
    if not callable(prepare):
        return None
    number = canonical_ref(getattr(answer, "gesture_card", "") or "")
    preamble = (answer.text + "\n\n") if answer.text else ""
    ex.on_it()
    wanted = _queue_asked_beside_an_accept(ex, answer)
    by_hand = _offer_manual_verify(ex, number, preamble, answer=answer, wanted=wanted)
    if by_hand is not None:
        return by_hand
    # WHAT THIS YES WRITES IS ALL IT SAYS: a queue asked beside the change they tried is not
    # staged with it, so the reply names it as left out and never promises it
    preamble = _queue_left_beside(ex, answer, wanted, preamble, "other")
    prepared = prepare(number, actor=ex.user, language=ex.lang)
    if not prepared.ok:
        return undone(preamble, prepared.said)
    # WHERE IT WAS SAID travels as every staged entry's `conversation` (`staging.remember`): it
    # is where "it went in" is told when no delivery of the card names one (`merged_for_you`)
    replaced = remember(ex.key, {"kind": "accept_change", "number": number,
                                 "head": prepared.head, "pr_url": prepared.pr_url,
                                 "seq": ex.seen, "source": ex.source or "",
                                 "channel": ex.channel},
                        lang=ex.lang, project=ex.project, person=ex.user)
    ask = accept_change_confirmation(number=number, merges=prepared.merges, language=ex.lang)
    return offer(ex.project, ex.key, replaced + preamble + ask)


def _queue_asked_beside_an_accept(ex: Exchange, answer) -> list[dict]:
    """The queue acts the PERSON asked for in the message that carries their acceptance — never a
    card they did not ask for. Read from their words (`queueing.asked_to_queue`): the reply's own
    markers are kept, with the place they give, only where every card they name is one the person
    asked for; the cards asked and not marked are one more act, at the end of the queue."""
    from beeverforge.product import queueing

    said = queueing.asked_to_queue(ex.text)
    if not said:
        return []
    wanted = {canonical_ref(r).upper() for r in said}
    acts, covered = [], set()
    for act in _queue_acts(answer):
        cards = [canonical_ref(r).upper() for r in queueing.refs_of(act.get("numbers"))]
        if act.get("select") or not cards or not all(c in wanted for c in cards):
            continue
        acts.append(dict(act))
        covered |= set(cards)
    rest = [r for r in said if canonical_ref(r).upper() not in covered]
    return [*acts, *([{"numbers": ", ".join(rest)}] if rest else [])]


def _queue_left_beside(ex: Exchange, answer, wanted: list[dict], preamble: str, why: str,
                       told: str = "") -> str:
    """`preamble` for a proposal that does NOT hold the queue the person asked for beside it: the
    reply's sentences that promise those cards go in the queue are left out
    (`board_claims.as_staged`), and the platform says what is not done and why (`why` is a
    `queueing` `alone.` key). `preamble` is returned as it was when nothing was asked."""
    from beeverforge.product import board_claims, queueing

    if not wanted:
        return preamble
    kept = board_claims.as_staged(answer.text, wanted, []) if answer.text else ""
    cards = queueing.listed([n for act in wanted for n in queueing.refs_of(act.get("numbers"))])
    return ((kept + "\n\n") if kept else "") + told + queueing.say(
        f"alone.{why}", ex.lang, cards=cards) + "\n\n"


def _offer_manual_verify(ex: Exchange, number: str, preamble: str, *, answer=None,
                         wanted: list[dict] | None = None) -> Reply | str | None:
    """THE REQUESTER'S YES ABOUT A CARD HELD UNTIL A PERSON ACCEPTS VERIFYING IT BY HAND, staged for
    their confirmation whoever wrote the card (`ProductModule.prepare_manual_verify`) — or what is
    said instead (somebody else's, already accepted). None for a card that waits for no such
    acceptance: the person meant the change they tried, and `_offer_accept` goes on.

    SEEN ON A DEPLOYMENT: the requester accepted in the conversation, nothing could record it on a
    card this conversation had not written, and the product owner asked again in a loop.

    THE QUEUE ASKED IN THE SAME MESSAGE IS ONE PROPOSAL WITH IT (2026-12-15): "I accept; then put
    it in the queue" staged the acceptance alone while the reply promised both, and the card was
    not queued. `wanted` (`_queue_asked_beside_an_accept`) is staged beside it — the acceptance
    first, since the start check needs it — as `{"kind": "together"}`, one yes for both, and what
    cannot be staged with it is named and never promised."""
    from beeverforge.product import queueing
    from beeverforge.product.module import may_act
    from beeverforge.product.role import BATCH_LIMIT
    from beeverforge.product.voice import manual_verify_question

    prepare = getattr(ex.module, "prepare_manual_verify", None)
    if not callable(prepare):
        return None
    entry, said = prepare(number, actor=ex.user, language=ex.lang)
    if entry is None:
        return undone(preamble, said) if said else None
    entry = {**entry, "seq": ex.seen, "source": ex.source or "", "channel": ex.channel,
             "asked_by": ex.user}
    ask = manual_verify_question(ref=number, criteria=list(entry.get("criteria") or []),
                                 language=ex.lang)
    wanted = wanted or []
    moves, told = [], []
    allowed = may_act(ex.project, ex.user)
    if wanted and allowed:
        # THE START CHECK READS THE CARD AS IT WILL BE AFTER THE YES: accepted
        moves, told = queueing.prepare(ex.module, wanted, ex.lang, accepted=(number,),
                                       by=ex.user or "")
    if not moves:
        # NOTHING STAGED BESIDE IT: the reply says what is not done and why, and promises nothing
        why = "who" if wanted and not allowed else "none"
        preamble = _queue_left_beside(ex, answer, wanted, preamble, why,
                                      "".join(f"{line}\n\n" for line in told))
        replaced = remember(ex.key, entry, lang=ex.lang, project=ex.project, person=ex.user)
        return offer(ex.project, ex.key, replaced + preamble + ask)
    queue = queueing.staged(moves, channel=ex.channel, limit=BATCH_LIMIT)
    replaced = remember(ex.key, {"kind": "together", "parts": [entry, queue],
                                 "channel": ex.channel, "asked_by": ex.user or ""},
                        lang=ex.lang, project=ex.project, person=ex.user)
    preamble = _as_staged(answer, moves) if answer is not None else preamble
    asks = [ask, "".join(f"{line}\n\n" for line in told) + queueing.ask_to_queue_text(
        queue, ex.module, ex.lang), queueing.say("ask.accepted", ex.lang)]
    return offer(ex.project, ex.key, replaced + preamble + "\n\n".join(asks))


def _refused_before(project, module, entry: dict, lang) -> str:
    """WHAT A YES TO `entry` WOULD BE REFUSED FOR, said instead of the question
    (`ProductModule.refused_before`) — `""` when nothing is known against it, and from a module that
    cannot say (a double, an add-on's written before this). Asked at EVERY site that stages an act
    whose write may be refused, so nobody reads a proposal, says yes, and only then learns the
    platform does not do it."""
    from beeverforge.product.confirm import _client_detail

    ask = getattr(module, "refused_before", None)
    said = ask(entry) if callable(ask) else ""
    # A DECISION, by what `refused_before` is: it says nothing of what could not be read
    return (_client_detail(said, lang, project=project, refused=True)
            if isinstance(said, str) and said else "")


def _offer_card(ex: Exchange, composed, *, request: str, preamble: str = "",
                kind: str = "ticket", extra: dict | None = None) -> Reply | str:
    """What the card loop ended with, said to the person: the whole card staged for their yes, or
    the one question held for their answer (`cards.hold_question`). `kind` is the card's —
    `ticket` or `defect` (#392) — and `extra` what its gesture carried beside it (a defect's
    cited requirement)."""
    from beeverforge.product import cards
    from beeverforge.product.module import may_act
    from beeverforge.product.voice import (
        card_needs,
        card_not_drafted,
        ticket_confirmation,
    )

    project, lang, user = ex.project, ex.lang, ex.user
    if not composed.ok:
        if composed.draft is None and not composed.ask:
            return undone(preamble, card_not_drafted(language=lang))
        # HELD IN THE STORE (#452), so the process the answer reaches finds it — not only this one
        cards.hold_question(ex.key, composed, request, kind=kind, extra=extra,
                            project=project, conversation=ex.thread)
        # THE LINE ASKS THE CARD'S QUESTION (K2): the answer right after it is the card's
        from beeverforge.product import last_asked

        ex.asks = last_asked.CARD
        return preamble + card_needs(ask=composed.ask, language=lang)
    title = composed.draft.title
    # WHAT THE PERSON IS TOLD THE REVIEW STILL SAYS, in their language (#677) — the findings stay
    # on the record (`_judged`) for the redraft and the team
    disputed = (tuple(cards.review_said([], composed.ruling, lang))
                if composed.disputed and composed.ruling else ())
    if kind == "defect":
        return _offer_defect(ex, composed, request=request, preamble=preamble,
                             violates=(extra or {}).get("violates"), disputed=disputed)
    card = {"title": title, "card": composed.card,
            # the request that asked for it, kept as the source — never as the card's body
            "described": request.strip()[:1500]}
    refused = _refused_before(project, ex.module, {"kind": "ticket", **card}, lang)
    if refused:
        return preamble + refused
    replaced = remember(ex.key, {"kind": "ticket", **card,
                                 "judged": _judged(composed),
                                 "seq": ex.seen,
                                 "reported_by": user or "",
                                 "source": ex.source or "", "channel": ex.channel},
                        lang=lang, project=project, person=user)
    ask = ticket_confirmation(title=title, card=composed.card, unjudged=composed.unjudged,
                              disputed=disputed, language=lang)
    if not may_act(project, user):
        admins = _admin_mentions(project)
        if admins:
            ask += admins_must_confirm(admins, "card", language=lang)
    return offer(project, ex.key, replaced + preamble + ask)


def _offer_defect(ex: Exchange, composed, *, request: str, preamble: str, violates,
                  disputed) -> Reply | str:
    """The defect card staged for its yes (#392). `restated` stays on the entry — the semaphore
    compares it and the pending summary shows it — and is now the card's own description, never
    the message that reported it."""
    from beeverforge.product.module import may_act
    from beeverforge.product.voice import defect_confirmation

    project, lang, user = ex.project, ex.lang, ex.user
    draft = composed.draft
    refused = _refused_before(project, ex.module, {"kind": "defect", "title": draft.title}, lang)
    if refused:
        return preamble + refused
    replaced = remember(ex.key, {"kind": "defect", "title": draft.title, "card": composed.card,
                                 "restated": f"{draft.title}: {draft.description}"[:400],
                                 "reported": request.strip()[:1500],
                                 "judged": _judged(composed),
                                 "reported_by": user or "", "violates": violates,
                                 "seq": ex.seen, "source": ex.source or "",
                                 "channel": ex.channel},
                        lang=lang, project=project, person=user)
    ask = defect_confirmation(violates=violates, title=draft.title, card=composed.card,
                              unjudged=composed.unjudged, disputed=disputed, language=lang)
    if not may_act(project, user):
        admins = _admin_mentions(project)
        if admins:
            ask += admins_must_confirm(admins, "record", language=lang)
    return offer(project, ex.key, replaced + preamble + ask)


def resume_card(ex: Exchange, *, arrival_ts: str = "") -> Reply | str | None:
    """The person's answer to the question a card was held on, taken straight to its redraft — or
    None when no question is held for them here, or they declined it ("não", "esquece"), and the
    message is a conversation like any other."""
    from beeverforge.product import cards
    from beeverforge.product import case as _case
    from beeverforge.product import last_asked as _last_asked

    held = cards.held_question(ex.key, project=ex.project)
    if held is not None and not ex.last_asked.answers(_last_asked.CARD):
        # ASKED SINCE (K2): the role or the platform asked something else after the card's
        # question, and this message answers that — the card's question stays held
        return None
    if held is None:
        return _a_question_that_ended(ex, arrival_ts=arrival_ts)
    if is_no(ex.text, project=ex.project):
        # DECLINED ("não", "esquece"): closed as an answer closes it
        cards.close_question(ex.key, project=ex.project)
        return None
    compose = getattr(ex.module, "compose_card", None)
    if not callable(compose):
        return None
    ex.on_it()
    said, _before = _this_conversation(ex, arrival_ts=arrival_ts)
    ex.conversation = said
    composed = compose(request=held.request, conversation=said,
                       intake=_case.block_for(ex.project, ex.thread, ex.user) or "",
                       title=held.draft.title,
                       answered=cards.Answered(question=held.ask, answer=ex.text,
                                               draft=held.draft, findings=held.findings),
                       kind=held.kind, language=recorded(ex.project))
    # CLOSED NOW, WITH THE REDRAFT IN HAND (#452) — not when it was read: a worker that died in the
    # redraft's minutes left it for the turn's retry. Before `_offer_card`, which may hold the
    # question again under the same key, and that new hold must stay open.
    cards.close_question(ex.key, project=ex.project)
    return _offer_card(ex, composed, request=held.request, kind=held.kind,
                       extra=dict(held.extra))


def _what_agreeing_replaces(corpus, req, lang) -> str:
    """The sentence naming the agreed requirements the text of `req` was to replace and could not,
    when its writer might not take them out of force."""
    from beeverforge.product.authoring import would_replace
    from beeverforge.product.voice import accept_replaces

    out = ""
    for n in would_replace(getattr(req, "body", "")):
        old = corpus.by_number(n) if corpus is not None else None
        if old is not None and old.is_live and old.is_promise:
            out += accept_replaces(old=n, title=old.title or old.slug, language=lang)
    return out


def _names_the_card(text: str) -> bool:
    """Whether the words go on with the card or its question by name: the ones the platform teaches
    ("retomar o cartão"), which always work. A bare "continua" is about it only right after."""
    return bool(re.search(r"\b(cart\wo|pergunta|card|question)\b", text or "", re.I))


def _talked_of_since(ex: Exchange, since: float, arrival_ts: str) -> bool:
    """Whether the person said something in this conversation after `since` and before the message
    being read. A conversation that cannot be read is one nothing was said in."""
    from beeverforge.memory import transcript

    try:
        rows = transcript.rows_of(ex.project, ex.thread)
    except Exception:  # noqa: BLE001 — the question is asked again, as it always was
        log.info("could not read the conversation to see what was said since", exc_info=True)
        return False
    return any(str(r.get("role", "")) == "person" and since < (at := _epoch(str(r.get("ts", ""))))
               and (not arrival_ts or at < _epoch(arrival_ts)) for r in rows)


def _epoch(stamp: str) -> float:
    from beeverforge.memory.transcript import _said_at

    when = _said_at(stamp)
    return when.timestamp() if when is not None else 0.0


def _a_question_that_ended(ex: Exchange, *, arrival_ts: str = "") -> str | None:
    """A card's question that waited its time with no answer: said once, after the answer to
    whatever the person wrote, with the words that go on with it; and asked again, its draft as it
    was, when they say them. The answer that came late used to start the card over, from nothing."""
    from beeverforge.product import cards, last_asked
    from beeverforge.product.voice import card_needs, card_question_ended

    found = cards.ended_question(ex.key, project=ex.project)
    if found is None:
        return None
    held, told = found
    # A BARE "CONTINUE" IS ABOUT THE QUESTION ONLY WHEN NOTHING ELSE WAS TALKED OF SINCE IT ENDED;
    # after other talk it is a word of that talk
    if goes_on(ex.text) and (_names_the_card(ex.text) or not _talked_of_since(
            ex, held.at + PROPOSAL_TTL_SECONDS, arrival_ts)):
        cards.hold_again(ex.key, held, project=ex.project, conversation=ex.thread)
        ex.asks = last_asked.CARD
        return card_needs(ask=held.ask, language=ex.lang)
    if not told and not ex.lapsed_note:
        ex.lapsed_note = card_question_ended(title=held.draft.title, language=ex.lang)
        cards.tell_ended(ex.key, project=ex.project)
    return None


def _judged(composed) -> dict:
    """What the judge said about a staged card, kept on the entry so the yes can be read back
    against the verdict it followed — or `{}` for a card no judge reviewed."""
    said = composed.ruling
    if said is None:
        return {"unjudged": True, "rubric": composed.rubric} if composed.unjudged else {}
    return {"rubric": composed.rubric, "average": said.average, "scores": dict(said.scores),
            "attempts": composed.attempts,
            **({"disputed": list(said.findings)} if composed.disputed else {})}


def _stage_ticket_as_said(ex: Exchange, answer) -> Reply | str:
    """The card staged from the title alone, for a module that cannot draft one — the path every
    card took before #383, kept for the modules that predate it."""
    from beeverforge.product.module import may_act
    from beeverforge.product.voice import ticket_confirmation

    project, lang, user = ex.project, ex.lang, ex.user
    title = (getattr(answer, "ticket_title", "") or "").strip() or ex.text.strip()
    asked = {"title": title, "described": ex.text.strip()[:1500]}
    refused = _refused_before(project, ex.module, {"kind": "ticket", **asked}, lang)
    if refused:
        return ((answer.text + "\n\n") if answer.text else "") + refused
    replaced = remember(ex.key, {"kind": "ticket", **asked, "seq": ex.seen,
                                 "reported_by": user or "", "source": ex.source or "",
                                 "channel": ex.channel},
                        lang=lang, project=project, person=user)
    ask = ticket_confirmation(title=title, language=lang)
    if not may_act(project, user):
        admins = _admin_mentions(project)
        if admins:
            ask += admins_must_confirm(admins, "card", language=lang)
    return offer(project, ex.key, replaced + ((answer.text + "\n\n") if answer.text else "")
                 + ask)


# ── stage 5: staging — a request becomes a draft, staged for one yes ────────────────────────────

def staging(ex: Exchange, answer) -> Reply | str | None:
    """The draft of what was asked for, staged and shown back — or None when the role heard no
    request, or heard one and could draft nothing testable (the conversation continues)."""
    if answer.is_request:
        user = ex.user
        offered = offer_draft(ex.project, request=ex.text, user=user, thread=ex.thread,
                              key=ex.key, module=ex.module, on_it=ex.on_it, channel=ex.channel,
                              seen=ex.seen, plan_item=getattr(answer, "plan_item", None),
                              preamble=f"{answer.text}\n\n" if answer.text else "",
                              asked_by=user or "", source=ex.source or "",
                              conversation=ex.conversation, reply=answer.text or "",
                              replacing=the_draft_it_replaces(ex.replacing))
        if offered:
            # returned WHOLE and untouched, so the confirmation survives: interpolating it here is
            # exactly what posted the proposal twice
            return offered
    return None


def _not_yet_asked(questions: list[str], reply: str) -> list[str]:
    """The questions `reply` does not already carry — each read off the drafter's field, never a
    scan of the prose for a question mark (review of #670): "Posso seguir?" above a hold showed
    neither of the two questions it waited on, and the person's "sim" settled nothing. Case,
    spacing and trailing punctuation aside; a question the reply did not ask is always listed."""
    said = " ".join(str(reply or "").casefold().split())
    return [q for q in questions
            if " ".join(q.casefold().split()).rstrip(" ?.!…:;") not in said]


def the_draft_it_replaces(entry: dict | None) -> str:
    """The draft `entry` holds, whole, as a drafter reads what it is replacing — "" when it holds
    none: an act, a queue, an order (#661).

    WHOLE, NOT THE SUMMARY THE JUDGE READS (`_proposal_summary`): a redraft keeps everything the
    person did not change, and it can only keep what it is shown — the out-of-scope line and the
    `why` included."""
    if not entry:
        return ""
    import json

    answer = entry.get("answer")
    draft = answer.get("draft") if isinstance(answer, dict) else getattr(answer, "draft", None)
    if draft is not None:
        fields = draft.model_dump() if hasattr(draft, "model_dump") else dict(draft)
        kept = {k: v for k, v in fields.items() if k not in ("conflicts", "supersedes") and v}
        return json.dumps(kept, ensure_ascii=False, indent=1)
    if entry.get("card"):
        return f"# {entry.get('title', '')}\n\n{entry['card']}".strip()
    return ""


def _replacing(ex: Exchange, compose) -> dict:
    """`replacing=` for a card drafter that takes it, when this turn replaces a draft (#661)."""
    return _drafted_from(compose, replacing=the_draft_it_replaces(ex.replacing))


def _drafted_from(drafter, **values: str) -> dict:
    """What a draft is written from, as keywords `drafter` takes — each only when it holds text, so
    a drafter written before it took them is called exactly as before (#661)."""
    return {name: value for name, value in values.items() if value and _accepts(drafter, name)}


def offer(project, key: str, text: str) -> Reply | str:
    """The proposal staged at `key`, offered as a question with options — or the text alone when
    nothing is staged there to be answered.

    ONE HELPER FOR EVERY STAGING SITE, because four copies of "try buttons, else prose" is how
    three of them end up without the button and nobody notices — the shape of this repository's
    signature defect. The engine never posts anything: it says what the options ARE, and each
    transport renders them its own way (ADR-0038 D2) — `channel.deliver` with buttons where the
    chat surface has them, the panel with its own, anything else as the sentence, which always
    asks in words."""
    entry = pending_for(key, project=project)
    if entry is None:
        return text
    from beeverforge.product.voice import confirm_labels, or_just_reply

    lang = getattr(project, "language", None)
    approve, reject = confirm_labels(language=lang)
    return Reply(text=text, options=Confirmation(token=proposal_token(key, entry),
                                                 approve=approve, reject=reject,
                                                 typed=or_just_reply(language=lang)),
                 proposal=proposal_of(entry, project), batch=batch_of(entry, project))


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


def _cards_waited_for(asked: str) -> list[str]:
    """The cards `asked` names, in the order written — `[]` when it cannot be told which: a number
    written bare among other words may be a count ("waits for 2 cards: #146, #147"), and a wait on
    card 2 would be one nobody asked for."""
    from beeverforge.contracts.refs import refs_written

    words = re.sub(r"\b(?:e|and|y)\b|[\s,;&.]", "", re.sub(REF_AS_WRITTEN, " ", asked))
    if words and any(r.isdigit() for r in re.findall(REF_AS_WRITTEN, asked)):
        return []
    return refs_written(asked)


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


def offer_draft(project, *, request: str, user: str, thread: str, module,
                asked_by: str = "", plan_item: int | None = None, source: str = "", on_it=None,
                preamble: str = "", channel: str = "",
                seen: int | None = None, key: str = "", conversation: str = "",
                reply: str = "", replacing: str = "") -> Reply | str | None:
    """Draft what was asked for and show it back for confirmation.

    Separate from the conversation because drafting is a deliberate step: it costs a model call and
    it is what puts a proposal in front of a person, so the conversation decides when a message
    deserves one rather than every remark becoming a draft.

    `seen` is the product's write sequence as the turn's check saw it (ADR-0051 D8): the draft
    keeps it, so its confirmation re-checks only what was saved after the check it came from.

    `key` is where the draft is staged — the turn's `key_for(conversation, person)`, so it waits
    for `user` beside anybody else's in the same room (#266 slice 4). A caller that gives none
    stages under `thread` itself, the conversation alone, as every caller did before.

    `conversation`, `reply` and `replacing` are what the draft is written FROM (#661): this
    conversation as the role read it, the role's reply that proposed the draft, and the draft it
    replaces — still waiting for the person's yes, or just taken off the table by their "no". The
    request alone is the conversation's last message, and an adjustment drafted from it alone
    drops everything the adjustment did not repeat.

    `plan_item` is the position of the item of the conversation's plan the role said this draft
    writes (#485): the staged draft keeps that item's id — never its position, which a restated
    plan renumbers — and only while the item is still to write, so its yes marks it written."""
    linked = _plan_link(project, thread, plan_item)
    thread = key or thread
    lang = getattr(project, "language", None)
    if on_it:
        on_it()
    _progress.stage("drafting")    # a model call of its own, after the answer's (#395)
    answer = module.draft(request, asked_by=asked_by or user, **_drafted_from(
        module.draft, conversation=conversation, reply=reply, replacing=replacing))
    if not answer.ok and getattr(answer, "harness_failed", False):
        # THE DRAFT'S MODEL CALL FAILED (#437), which is not "there was nothing to draft": the
        # answer before it may have promised one. Said after that answer, and reported. A draft
        # that came back and was refused (no testable outcome, an unreadable shape) is not this:
        # the model ran, and the conversation goes on as it always did.
        return undone(preamble, _could_not(project, getattr(answer, "error", ""), step="draft",
                                           language=lang))
    if not answer.ok or answer.draft is None:
        return None  # nothing to confirm; the conversation continues

    draft = answer.draft
    # A DOCUMENT IT WAS NOT WRITTEN FROM WHOLE is said before what was written, by its name
    from beeverforge.product.voice import documents_left_out

    unused = documents_left_out(getattr(answer, "documents_left_out", None), language=lang)
    unused = f"{unused}\n\n" if unused else ""
    # NOTHING IS PROPOSED WHILE ITS TEXT WAITS ON AN ANSWER (#670). Read off the drafter's field,
    # never off the role's prose: a draft that names what it cannot write without
    # (`RequirementDraft.ask_first`) stages nothing — what was on the table stays there — and the
    # person is asked. Journey 0 had a proposal under "I need two answers before I close the
    # text" that chose both for them.
    first = [str(q).strip() for q in (getattr(draft, "ask_first", None) or []) if str(q).strip()]
    if first:
        from beeverforge.product.voice import asked_first

        log.info("BEEVERFORGE_PRODUCT_DRAFT_ASKS_FIRST project=%s questions=%d",
                 getattr(project, "name", "?"), len(first))
        # ONE QUESTION, IN THE PERSON'S LANGUAGE (#670): the first still unanswered — the drafter
        # is written again from every answer, so its first entry is always the next one — said as
        # the drafter said it for the person (`ask_first_spoken`), the record's own words when it
        # gave none. The rest wait behind it, counted, and "show it" lists all of them.
        spoken = [str(q).strip() for q in (getattr(draft, "ask_first_spoken", None) or [])
                  if str(q).strip()] or first
        asking(thread, spoken)
        # A LEAD THAT ALREADY ASKS ONE OF THEM IS THE QUESTION: nothing is appended to it, and the
        # line counts only what it has not asked.
        unasked = _not_yet_asked(spoken, preamble)
        shown = unasked[:1] if len(unasked) == len(spoken) else []
        return preamble + unused + asked_first(
            questions=shown, more=len(unasked) - len(shown), language=lang)
    asking(thread, None)
    touched = what_it_touches(module, draft, asked_by=asked_by or user, lang=lang)
    replaced = remember(thread, {"answer": answer, "asked_by": asked_by or user, "date": "",
                                 "source": source, "kind": "draft", "channel": channel,
                                 "seq": seen, **touched, **linked}, lang=lang,
                        project=project, person=user)
    replaced = unused + replaced
    # THE REASONING GOES ABOVE THE BUTTONS, IN THE SAME MESSAGE. Returned separately it was posted
    # separately — and after the block it justifies, so the person read "confirm this?" before the
    # argument for it. Worse, concatenating an already-posted proposal into an f-string produced a
    # plain `str`, the boundary could no longer tell it had been posted, and the whole proposal
    # went out TWICE. A sentinel that survives only until somebody interpolates it is not a
    # sentinel — which is why the preamble is an argument here and never glued on outside.
    return offer(project, thread, preamble + replaced + shown_of(
        project, {"answer": answer, **touched}))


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


def _plan_link(project, conversation: str, position: int | None) -> dict:
    """What links a staged draft to item `position` of the conversation's plan (#485) — `{}` for
    no item, or one that is not still to write: never linked by guess, the item then stays next.

    THE LINK IS THE ITEM'S ID, NOT ITS POSITION. The role may restate its plan before the person's
    yes, and an item inserted ahead of the drafted one renumbers it: a position would then mark
    the inserted item written, and the drafted one would be drafted again."""
    if position is None:
        return {}
    from beeverforge.product import plans

    try:
        open_item = plans.to_write_at(plans.current(project, conversation), position)
    except Exception:  # the plan is bookkeeping; the draft is the act
        log.info("could not read the plan the draft names", exc_info=True)
        return {}
    if open_item is None:
        log.info("BEEVERFORGE_PRODUCT_PLAN_ITEM_NOT_LINKED project=%s item=%s — not an item of "
                 "this conversation's plan still to write", getattr(project, "name", "?"),
                 position)
        return {}
    return {"plan_item": open_item.id, "plan_conversation": conversation}


def _conflict_line(conflict, lang=None) -> str:
    ref = (engine_said("conflict_requirement", language=lang, number=conflict.requirement)
           if conflict.requirement else engine_said("conflict_decided", language=lang))
    return f"{ref} — {conflict.explanation}"


# ── the factory's own question, which is not a turn ────────────────────────────────────────────

def consult(project, question: str, *, context: str = "", module=None):
    """A question the FACTORY puts to the role about a card — never a person's turn.

    The job's gather asks the role what an undescribed file does before work starts (ADR-0048).
    Nobody said it, so nothing is recorded in a conversation, nothing is settled and nothing is
    staged: this is the model's answer and only that. It lives here because `ProductModule.answer`
    has one caller — this module — and a guard holds it to that (ADR-0051 D12).

    WHERE THE ROLE IS A SESSION, THE SESSION'S ROLE ANSWERS IT (ADR-0061), in a place of its own and
    with nothing but what reads (`roles/asked_by_the_factory.py`)."""
    from beeverforge.product import streaming
    from beeverforge.product.module import ProductModule
    from beeverforge.roles import asked_by_the_factory, session

    # THE FACTORY'S OWN QUESTION IS NOT A PERSON'S ANSWER: nothing of it is streamed or kept as
    # what somebody was shown, though a Stop still ends it
    with streaming.unheard():
        if session.chosen(project):
            return asked_by_the_factory.answer(project, question, context=context, module=module)
        return (module or ProductModule(project, via="api")).answer(question, context=context)


# ── the typed intents, carried out ──────────────────────────────────────────────────────────────

def _waiting_line(project) -> str:
    """What she is still waiting on, appended to the status.

    A DELIVERY, NOT A CALCULATION (C-24). Opening the memory store, filtering loop kinds and
    writing the Portuguese used to happen right here — the product role's own logic inside one
    provider's adapter. It now lives in `product/followup.waiting_line`, where the panel and any
    other channel can ask the same question and get the same sentence."""
    from beeverforge.product.followup import waiting_line

    line = waiting_line(getattr(project, "name", "") or "",
                        language=getattr(project, "language", None))
    return f"\n{line}" if line else ""


def _status_answer(project, module, lang: str | None) -> str:
    """The answer to "como estamos?": the corpus's count, then what she is still waiting on.

    The agreements a revision carries are said here as they are on the panel's head (#488):
    beside the promise count, never in it."""
    from beeverforge.product.voice import corpus_state

    ctx = module.context()
    corpus = getattr(ctx, "corpus", None)
    if not ctx.available:
        log.warning("[%s] status asked while the product base is unreadable: %s",
                    getattr(project, "name", "?"), str(getattr(ctx, "reason", ""))[:200])
    return corpus_state(
        available=bool(ctx.available),
        requirements=len(getattr(corpus, "requirements", []) or []) if corpus else 0,
        promises=len(corpus.promises()) if corpus else 0,
        carried=len(getattr(corpus, "carried_agreements", lambda: ())()) if corpus else 0,
        language=lang) + _waiting_line(project)


#: words that carry no identity — a term must not begin or end with one. Portuguese runs on
#: articles and prepositions, which is why "first six words" produced handles like "a firma usa
#: Primavera para a": truncated mid-article, unfindable in a glossary, and colliding with every
#: other sentence that starts the same way.
_STOPWORDS = frozenset(
    "a o as os um uma uns umas de do da dos das em no na nos nas para pra por com sem que e ou "
    "se ao aos à às é são foi ser estar tem têm há aí ai lá la isso isto aquilo the of in on at "
    "to for and or is are was be".split())


def _term_of(fact: str) -> str:
    """A findable handle for one fact: strip leading/trailing stopwords, keep up to five words.

    Deterministic on purpose (no model call for a dictation), and honest about its limits: the
    person is shown the term and can re-dictate. What it must never do is what "first six words"
    did — cut mid-article and index a glossary by sentence fragments."""
    words = fact.split()
    while words and words[0].lower().strip(",.;:") in _STOPWORDS:
        words.pop(0)
    picked = words[:5]
    while picked and picked[-1].lower().strip(",.;:") in _STOPWORDS:
        picked.pop()
    return " ".join(picked) if picked else " ".join(fact.split()[:4])


#: THE ACTS A PERSON SAYS YES TO FOR THEMSELVES (K3): filing what they shared, and their own
#: instruction to a card they asked for — whose yes `confirm._may_say_yes` reads, never only an
#: admin's.
_THE_PERSONS_OWN_ACTS = frozenset({"file", "instruct"})


def _acts_staged_for_a_yes() -> frozenset[str]:
    """The intent of every act the role proposes, read off `role.ACTS`: each is staged for a yes."""
    from beeverforge.product.role import GESTURE_INTENT

    return frozenset(GESTURE_INTENT.values())


def _admin_mentions(project) -> str:
    """The people whose yes unlocks the pen, NAMED AS THE PLATFORM KNOWS THEM — the ids the
    deployment's `product.admins` lists, which are people of the platform (#266 slice 6).

    NO VENDOR'S MENTION SHAPE. This wrapped each id in one chat vendor's mention syntax, which the
    panel showed as literal punctuation and every other surface as noise; how a transport notifies
    a person it names is that transport's own (ADR-0038 D2).

    ONLY WHERE THEIR YES CAN COUNT (#266 slice 4). The note these names go into sits under a
    proposal staged by somebody off the admin list, telling the admins it needs their
    confirmation. Since the first yes is bound to the requester, an admin's yes on it counts only
    when the product lets admins accept on the requester's behalf (`accept_on_behalf`); anywhere
    else the note would send them to a refusal, so there is nobody to name."""
    cfg = getattr(project, "product", None)
    if not getattr(cfg, "accept_on_behalf", False):
        return ""
    admins = list(cfg.admins or [])[:3]
    return " ".join(str(a) for a in admins)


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


class Undone(str):
    """WHAT THE PLATFORM SAYS OF AN ACT THE ROLE'S REPLY ANNOUNCED AND IT DID NOT DO: the reply in
    front and why, as every refusal before a yes was said — and `alone`, the platform's sentence
    without the reply. The turn (`_the_reply`) never says the first: the reply's claim is written
    again without it, or dropped (2026-12-13)."""

    alone: str = ""


def undone(preamble: str, sentence: str, *, name: str = "") -> Undone:
    """`sentence` as an act not done, behind the role's reply when it announced one (`preamble`),
    else behind the role's name — a typed request, with no reply to contradict."""
    head = preamble or (f"{name}: " if name else "")
    said = Undone(f"{head}{sentence}")
    said.alone = sentence
    return said


def _run_intent(project, intent: str, captures: dict, *, module, lang: str | None,
                user: str = "", thread: str = "", on_it=None,
                channel: str = "", asked: str = "", key: str = "") -> Reply | str | None:
    """Do the thing that was asked for. `None` falls back to conversation — a recognised intent
    that cannot be carried out must not swallow the message.

    `key` is where what an intent stages waits — the turn's `key_for(conversation, person)`
    (#266 slice 4) — and `thread` the conversation it was asked in. A caller that gives no key
    stages under the conversation itself, as every caller did before."""
    # IMPORTED ONCE, AT THE TOP. It used to be imported inside the `fact` branch, which makes it a
    # function-local name for the WHOLE function — so the next branch added above that line raised
    # UnboundLocalError on its authorisation check and the client got "algo quebrou do meu lado".
    # A landmine that arms itself for whoever writes the next intent is worth removing, not
    # documenting. (Its refusal left with the two writes that ran on the match alone, #565.)
    from beeverforge.product.module import may_act, unauthorized_message
    from beeverforge.product.voice import triage_report

    name = getattr(getattr(project, "product", None), "agent_name", "") or ""
    # FROM HERE ON `thread` IS THE STAGING KEY — every proposal below is staged for this person in
    # this conversation — and `conversation` is where the message was said (the first pass reports
    # back to it)
    conversation, thread = thread, (key or thread)
    # WHAT THE ROLE SAID BEFORE ITS MARKER (#565). An act the role proposed is staged here from
    # `gestures`, and its reply goes in front of what this branch says — the question, or why
    # nothing was staged — with no name before the sentence, because the reply is already the
    # role's own. A proposal it displaced is said first, as `_offer_card` says it.
    preamble = captures.get("preamble", "")
    # …AND, IN FRONT OF A QUESTION ONLY, that a second act in the same reply waits for it: where
    # nothing is staged there is no first act to have prepared
    asking = preamble + captures.get("later", "")

    def said(sentence: str) -> Undone:
        return undone(preamble, sentence, name=name)

    # NO QUESTION NOBODY CAN ANSWER, FOR EVERY ACT THE ROLE PROPOSES (#634, #638, #667). The
    # requester's own yes counts only from somebody who may act, and an admin's counts for them
    # only where the product lets admins accept on their behalf (`_admin_mentions`). Anywhere else
    # a staged question waits for a yes nobody can give, and the person who asked reads it as if
    # theirs would do: refused at once, naming who can. ONE RULE, READ OFF THE ACTS' TABLE
    # (`role.ACTS`): it was written into the breakdown and the refine alone, and the note a person
    # off the list asked for was staged in their name for a yes that never came (journey 0, C-13).
    if (intent in _acts_staged_for_a_yes() and intent not in _THE_PERSONS_OWN_ACTS
            and not may_act(project, user) and not _admin_mentions(project)):
        return said(unauthorized_message(project))

    if intent == "announce":
        return module.introduce()

    if intent == "fact":
        fact = (captures.get("fact") or "").strip().rstrip(".")
        # "lembra que semana passada o sistema caiu?" is a rhetorical QUESTION, not a dictation —
        # staging it produced "Vou anotar assim — *semana passada o sistema caiu?*", which reads
        # as a bot that cannot tell being asked from being told. A question mark ends the intent.
        if not fact or fact.endswith("?"):
            return None
        term = _term_of(fact)
        from beeverforge.product.voice import fact_confirmation

        replaced = remember(thread, {"kind": "fact", "term": term, "body": fact,
                                     "said_by": user or "", "source": "",
                                     "channel": channel},
                            lang=lang, project=project, person=user)
        ask = fact_confirmation(term=term, body=fact, language=lang)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "note", language=lang)
        return offer(project, thread, replaced + asking + ask)

    if intent == "status":
        # COMPOSED HERE, NEVER `status_line()`. That one is `ProductContext.health()` — an operator
        # line carrying the repository slug, English prose, a warning count and a manifest path,
        # and it was the answer this channel gave to "como estamos?", the most-asked question on
        # the surface, every day. The diagnostics still exist and still reach the panel and the log;
        # what changes is who they are written for (ADR-0026).
        return _status_answer(project, module, lang)

    if intent == "triage":
        if on_it:
            on_it()
        _progress.stage("board")
        report, error = module.triage_board()
        if report is None:
            # `error` is loader/board prose written for an operator — English, with the repo slug
            # in it. There is no client-readable version of it: the log keeps the diagnosis whole,
            # the channel hears that the problem is ours.
            log.warning("[%s] triage could not read the board: %s",
                        getattr(project, "name", "?"), str(error)[:400])
            return engine_said("board_unread", language=lang)
        return triage_report(report, language=lang, agent_name=name)

    if intent == "needs_action":
        # the REAL classification, not a proxy: it reads the diagnosis already on each ticket and
        # decides whose problem it is
        if on_it:
            on_it()
        _progress.stage("board")
        review, error = module.review_needs_action()
        if review is None:
            log.warning("[%s] needs-action could not read the board: %s",
                        getattr(project, "name", "?"), str(error)[:400])
            return engine_said("stuck_unread", language=lang)
        return _needs_action_reply(review, name, language=lang)

    if intent == "breakdown":
        number = int(captures.get("number") or 0)
        # STAGED FOR A YES LIKE EVERY OTHER WRITE (#565 slice c). It wrote on the match alone, the
        # declared exception of `intents.py`, while the person could not know which sentence
        # reached it: "ok, pode escrever o card e colocar no backlog" matched nothing and filed a
        # free-standing card beside the breakdown already running (#563). The role proposes it
        # now (`[[QUEBRAR: REQ-N]]`), what is checked before the question is checked here, and the
        # yes starts it on the worker (`confirm._confirm_breakdown`, #563 slice 18b).
        # NO QUESTION NOBODY CAN ANSWER (review of #634): refused above, for every act.
        req, _corpus, instead = _named_requirement(project, module, number,
                                                   "" if preamble else name, lang)
        if instead:
            return undone(preamble, instead)
        if not req.is_promise:
            from beeverforge.product.module import _not_a_promise

            return said(_not_a_promise(number, req, language=lang))
        from beeverforge.product import lacking
        from beeverforge.product.voice import (
            breakdown_confirmation,
            broken_down_whole,
            missing_confirmation,
            parts_have_cards,
        )

        # THE PARTS IT LACKS, WHEN THE ROLE NAMED THEM (`[[QUEBRAR: REQ-N; falta: …]]`), or when
        # some confirmed before still wait for a breakdown: the question lists what the yes files
        lacks = lacking.asked(project, module, req,
                              lacking.in_the_marker(str(captures.get("missing") or "")))
        title = req.title or req.slug
        if lacks is not None and not lacks.whole and not lacks.parts:
            return undone(preamble, parts_have_cards(lacks.carried, number=number, language=lang))
        if lacks is None or lacks.whole:
            ask = breakdown_confirmation(number=number, title=title, language=lang)
            if lacks is not None:
                ask = broken_down_whole(number=number, language=lang) + "\n\n" + ask
            parts = {}
        else:
            ask = missing_confirmation(
                number=number, title=title, parts=lacks.parts, carried=lacks.carried,
                waiting=lacks.waiting, unread=lacks.unread, reworded=lacks.reworded,
                language=lang)
            parts = {"missing": list(lacks.parts)}
        body = remember(thread, {"kind": "breakdown", "number": number, "channel": channel,
                                 "asked_by": user or "", **parts},
                        lang=lang, project=project, person=user)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "breakdown", language=lang)
        return offer(project, thread, body + asking + ask)

    if intent == "accept":
        number = int(captures.get("number") or 0)
        req, _corpus, instead = _named_requirement(project, module, number,
                                                   "" if preamble else name, lang)
        if instead:
            return undone(preamble, instead)
        if req.is_promise:
            return said(engine_said("already_agreed", language=lang, number=number))
        if not req.is_live:
            # THE MODULE'S OWN QUESTION, ASKED HERE TOO — `drop` reads this same flag one branch
            # below. This one compared a raw status to "accepted", so a retired requirement bought
            # a confirmation from a person; and `module.accept` refuses only what is ALREADY
            # agreed, so that yes would have written a text the client had taken off the table
            # back into force as a promise the factory defends.
            return said(engine_said("accept_dropped", language=lang, number=number))
        from beeverforge.product.action_sessions import why_not_agreed_yet
        from beeverforge.product.voice import accept_confirmation

        # NO AGREEMENT IS OFFERED THAT THE YES WOULD BE REFUSED (2026-12-13): the questions still
        # open are named here, where they can be answered
        held = why_not_agreed_yet(module, number, actor=user, language=lang)
        if held:
            return said(held)

        body = remember(thread, {"kind": "accept", "number": number, "channel": channel,
                                 "as_read": text_digest(getattr(req, "body", "")),
                                 "asked_by": user or ""},
                        lang=lang, project=project, person=user)
        ask = accept_confirmation(number=number, title=req.title or req.slug, language=lang)
        ask += _what_agreeing_replaces(_corpus, req, lang)
        # NAMED UNDER IT, as under every other act (#667): the one act that said nothing of whose
        # yes it waits for, where an admin's counts for the person who asked
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "agreement", language=lang)
        return offer(project, thread, body + asking + ask)

    if intent == "drop":
        number = int(captures.get("number") or 0)
        req, _corpus, instead = _named_requirement(project, module, number,
                                                   "" if preamble else name, lang)
        if instead:
            return undone(preamble, instead)
        if not req.is_live:
            # already off the table — saying "confirm and I'll drop it" would stage a write that
            # changes nothing, and the person would believe they had decided something
            return said(engine_said("already_dropped", language=lang, number=number))
        from beeverforge.product.voice import drop_confirmation, supersede_confirmation

        if captures.get("in_favour_of"):
            # ANOTHER THAT EXISTS TOOK ITS PLACE (#1308): marked so, never given up
            entry, refused = module.prepare_supersede(number, int(captures["in_favour_of"]),
                                                      language=lang)
            if entry is None:
                return undone(preamble, refused)
            body = remember(thread, {"kind": "supersede", **entry, "channel": channel,
                                     "asked_by": user or ""},
                            lang=lang, project=project, person=user)
            ask = supersede_confirmation(entry, language=lang)
            if not may_act(project, user):
                ask += admins_must_confirm(_admin_mentions(project), "decision", language=lang)
            return offer(project, thread, body + asking + ask)
        was_a_promise = req.is_promise
        reason = (captures.get("reason") or "").strip()
        if len(reason) > DICTATED_LIMIT:
            return said(engine_said("too_long_to_record", language=lang, length=len(reason),
                                    limit=DICTATED_LIMIT))
        body = remember(thread, {"kind": "drop", "number": number, "channel": channel,
                                 "reason": reason,
                                 "as_read": text_digest(getattr(req, "body", "")),
                                 "was_a_promise": was_a_promise,
                                 "asked_by": user or ""},
                        lang=lang, project=project, person=user)
        ask = drop_confirmation(number=number, title=req.title or req.slug,
                                was_a_promise=was_a_promise, reason=reason, language=lang)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "decision", language=lang)
        return offer(project, thread, body + asking + ask)

    if intent == "decision":
        number = int(captures.get("number") or 0)
        decision = (captures.get("decision") or "").strip().rstrip(".")
        if len(decision) > DICTATED_LIMIT:
            return said(engine_said("too_long_to_record", language=lang, length=len(decision),
                                    limit=DICTATED_LIMIT))
        req, _corpus, instead = _named_requirement(project, module, number,
                                                   "" if preamble else name, lang)
        if instead:
            return undone(preamble, instead)
        if not req.is_live:
            # writing into a document nobody is executing records the decision where nobody will
            # go looking for it — and the person would believe it had landed somewhere useful
            return said(engine_said("decision_on_dropped", language=lang, number=number))
        from beeverforge.product.voice import decision_confirmation

        body = remember(thread, {"kind": "decision", "number": number, "channel": channel,
                                 "decision": decision,
                                 "asked_by": user or ""},
                        lang=lang, project=project, person=user)
        # THE SENTENCE IS SHOWN BACK VERBATIM, and that is the point of staging this at all: the
        # whole value of the register is that somebody reads these exact words in three months, so
        # a paraphrase approved today is a paraphrase found then.
        ask = decision_confirmation(number=number, decision=decision, language=lang)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "decision", language=lang)
        return offer(project, thread, body + asking + ask)

    if intent == "close":
        # A CARD, NOT A REQUIREMENT (C-05) — the tracker's own ref, whatever shape it takes.
        # `int(... or 0)` sat on both of these and would have raised on a Jira ref, inside the
        # chat handler, where the client sees "algo quebrou do meu lado".
        # A SURVIVOR NAMED WITHOUT A `#` cost a question here while a pattern read the sentence: it
        # could not tell "duplicate of 288" from a number in passing. The role names the survivor
        # as the board spells it, or names none (#565 slice b), so there is nothing left to ask.
        # "ALREADY CLOSED" AND "NO SUCH CARD" ARE READ FIRST, as everything a yes would be refused
        # for is (`_refused_before`) — they were said after the yes. So is, for a close in favour of
        # another card, what the closed card carries that the survivor does not (#567): the
        # person's yes is given on it. The role offered to close one card "or" another as equals,
        # and the one closed was the only card carrying the requirement's first front. The read
        # is the board snapshot the module keeps, inside the turn — not the listener thread this
        # branch once avoided reading on, which the turn no longer runs on (ADR-0051).
        from beeverforge.product.voice import close_confirmation

        entry, refused = _close_entry(captures, channel=channel, user=user, lang=lang)
        if entry is None:
            return said(refused) if refused else None
        refused = _refused_before(project, module, {**entry, "kind": "close"}, lang)
        if refused:
            return said(refused)
        number, in_favour_of, reason = entry["number"], entry["in_favour_of"], entry["reason"]
        carried, unread = _what_only_it_carries(module, number, in_favour_of)

        # THE KIND SAID AT THE SITE THAT STAGES IT, where the executors' guard reads it
        body = remember(thread, {**entry, "kind": "close"}, lang=lang, project=project,
                        person=user)
        ask = close_confirmation(number=number, in_favour_of=in_favour_of, reason=reason,
                                 carried=carried, unread=unread, language=lang)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "closing", language=lang)
        return offer(project, thread, body + asking + ask)

    if intent == "correct":
        # A CARD (C-05), and what it should say instead (#156). Nothing is read first, for the
        # reason `close` gives: the board read belongs behind the confirmation, and `correct_card`
        # answers "not mine", "already started" and "no such card" as sentences a client can read.
        number = canonical_ref(captures.get("number"))
        text = (captures.get("text") or "").strip()
        new_title = (captures.get("title") or "").strip()[:200]
        if not number or not (text or new_title):
            return None
        if len(text) > DICTATED_LIMIT:
            return said(engine_said("too_long_to_record", language=lang, length=len(text),
                                    limit=DICTATED_LIMIT))
        from beeverforge.product.voice import (
            correct_confirmation,
            correction_refused,
            correction_through_requirement,
        )

        # WHAT `correct_card` REFUSES AFTER THE YES, ASKED BEFORE THE QUESTION (#994: twelve
        # confirmed corrections were refused). Who may is still checked after the yes, as ever.
        blocked = getattr(module, "correction_blocked", None)
        why, requirement = blocked(number) if blocked is not None else ("", 0)
        if why == "requirement":
            return said(correction_through_requirement(number=number, requirement=requirement,
                                                       language=lang))
        if why:
            return said(correction_refused(why, number=number, language=lang))
        body = remember(thread, {"kind": "correct", "number": number, "text": text,
                                 "new_title": new_title, "channel": channel,
                                 "asked_by": user or ""},
                        lang=lang, project=project, person=user)
        ask = correct_confirmation(number=number, text=text, title=new_title, language=lang)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "correction", language=lang)
        return offer(project, thread, body + asking + ask)

    if intent == "align":
        # THE TWO AXES IN ONE GESTURE, and the reason bare `number` is not a safe name to guard
        # on: `number` is the CARD (the tracker's ref, any shape) and `requirement` is a REQ
        # number this platform mints itself, which is genuinely an integer.
        number = canonical_ref(captures.get("number"))
        requirement = int(captures.get("requirement") or 0)
        if not number or not requirement:
            return None
        req, corpus, instead = _named_requirement(project, module, requirement,
                                                  "" if preamble else name, lang)
        if instead:
            return undone(preamble, instead)
        if not req.is_promise:
            return said(_align_refusal(project, corpus, req, number=number,
                                       requirement=requirement, lang=lang))
        from beeverforge.product.voice import align_confirmation

        refused = _refused_before(project, module, {"kind": "align", "number": number}, lang)
        if refused:
            return said(refused)
        body = remember(thread, {"kind": "align", "number": number, "requirement": requirement,
                                 "channel": channel,
                                 "asked_by": user or ""},
                        lang=lang, project=project, person=user)
        ask = align_confirmation(number=number, requirement=requirement,
                                 title=req.title or req.slug, language=lang)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "change", language=lang)
        return offer(project, thread, body + asking + ask)

    if intent == "file":
        # WHAT A PERSON SHARED, FILED ON THEIR WORD (K3): the files they said are official
        # documents of the product, as they were sent HERE, each with who shared it and when —
        # staged for their yes; never "go to the Documents tab"
        from beeverforge.product import shared_files
        from beeverforge.product.voice import file_confirmation, files_missing

        named = shared_files.files_of(captures)
        if not named:
            return None
        here = shared_files.shared_here(project, conversation, [n for n, _t, _a in named])
        if here.missing:
            _the_evidence_again(project, conversation, here.missing, lang=lang)
            here = shared_files.shared_here(project, conversation, [n for n, _t, _a in named])
        if not here.found:
            return said(files_missing(names=here.missing, language=lang))
        meant = {n.lower(): (t, a) for n, t, a in named}
        files = [{**f, "title": meant.get(f["name"].lower(), ("", ""))[0] or f["name"],
                  "audience": meant.get(f["name"].lower(), ("", ""))[1] or "internal"}
                 for f in here.found]
        # NO QUESTION NOBODY CAN ANSWER (#667): the person's own yes counts for what THEY shared;
        # for somebody else's files only an admin's does, as for every other act
        from beeverforge.product.speaker import is_guest

        theirs = not is_guest(user) and all(f.get("shared_by") == user for f in files)
        if not theirs and not may_act(project, user) and not _admin_mentions(project):
            return said(unauthorized_message(project))
        card = shared_files.card_of(captures)
        body = remember(thread, {"kind": "file", "files": files, "for_card": card,
                                 "conversation": conversation, "channel": channel,
                                 "asked_by": user or ""},
                        lang=lang, project=project, person=user)
        ask = file_confirmation(files=files, card=card, language=lang)
        if shared_files.left_out(captures):
            from beeverforge.product.voice import files_beyond

            ask = files_beyond(names=shared_files.left_out(captures), limit=shared_files.MAX_FILES,
                               language=lang) + "\n\n" + ask
        if here.missing:
            ask = files_missing(names=here.missing, language=lang) + "\n\n" + ask
        return offer(project, thread, body + asking + ask)

    if intent == "instruct":
        # A CARD'S INSTRUCTION, AS THE PERSON'S, AND THE ASK TO QUEUE IT (K3) — staged for their
        # yes; never "send it back from its card page"
        from beeverforge.product.voice import instruct_confirmation

        number = canonical_ref(captures.get("number"))
        words = " ".join(str(captures.get("instruction") or "").split())
        if not number:
            return None
        if not words:
            # AN EMPTY INSTRUCTION IS SAID, never staged and never left to the role's prose
            from beeverforge.product.voice import instruction_refused

            return said(instruction_refused("empty", card=number, language=lang))
        if len(words) > DICTATED_LIMIT:
            return said(engine_said("too_long_to_record", language=lang, length=len(words),
                                    limit=DICTATED_LIMIT))
        # NO QUESTION NOBODY CAN ANSWER (#667): the card's own requester says yes to their
        # instruction; anybody else's yes counts only from an admin
        requester = getattr(module, "may_send_back", None)
        theirs = callable(requester) and bool(requester(number.lstrip("#"), user))
        if not theirs and not may_act(project, user) and not _admin_mentions(project):
            return said(unauthorized_message(project))
        refused = _refused_before(project, module, {"kind": "instruct", "number": number}, lang)
        if refused:
            return said(refused)
        body = remember(thread, {"kind": "instruct", "number": number, "instruction": words,
                                 "conversation": conversation, "channel": channel,
                                 "asked_by": user or ""},
                        lang=lang, project=project, person=user)
        return offer(project, thread, body + asking + instruct_confirmation(
            card=number, text=words, language=lang))

    if intent == "waits":
        # WHAT A CARD WAITS FOR, DECIDED BY A PERSON (#1025): the cards, or none, and their reason.
        # What `correct_split` refuses — already started, no such card, a circle of waits — is asked
        # before the question (`_refused_before`)
        from beeverforge.product.voice import waits_confirmation

        entry, refused = _waits_entry(captures, channel=channel, user=user, lang=lang)
        if entry is None:
            return said(refused) if refused else None
        refused = _refused_before(project, module, {**entry, "kind": "waits"}, lang)
        if refused:
            return said(refused)
        number, refs, reason = entry["number"], entry["depends_on"], entry["reason"]
        # THE KIND SAID AT THE SITE THAT STAGES IT, where the executors' guard reads it
        body = remember(thread, {**entry, "kind": "waits"}, lang=lang, project=project,
                        person=user)
        ask = waits_confirmation(number=number, waits=refs, reason=reason, language=lang)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "change", language=lang)
        return offer(project, thread, body + asking + ask)

    if intent == "refine":
        # A CARD (C-05) — see `close` above.
        number = canonical_ref(captures.get("number"))
        if not number:
            return None
        # STAGED FOR A YES LIKE EVERY OTHER WRITE (#565 slice c), and `breakdown` beside it: it
        # edited a client's card on the match alone. The yes writes the criteria
        # (`confirm._confirm_refine`), which it still writes only where there are none.
        from beeverforge.product.voice import refine_confirmation

        refused = _refused_before(project, module, {"kind": "refine", "number": number}, lang)
        if refused:
            return said(refused)
        body = remember(thread, {"kind": "refine", "number": number, "channel": channel,
                                 "asked_by": user or ""},
                        lang=lang, project=project, person=user)
        ask = refine_confirmation(number=number, language=lang)
        if not may_act(project, user):
            admins = _admin_mentions(project)
            if admins:
                ask += admins_must_confirm(admins, "refine", language=lang)
        return offer(project, thread, body + asking + ask)

    if intent == "baseline":
        return _baseline_reply(project, module, name, user, on_it, conversation=conversation,
                               room=channel, asked=asked)

    if intent == "queue":
        return _queue_reply(project, module, name, thread, channel=channel,
                            preamble=captures.get("preamble", ""), user=user,
                            words=captures.get("words", ""))

    return None


def _waits_entry(captures: dict, *, channel: str, user: str,
                 lang) -> tuple[dict | None, str]:
    """`(entry, "")` — what a card waits for, as a person decided it, ready to stage — or
    `(None, sentence)` when it cannot be (`""` when the marker named no act at all). The one
    reading of `[[ESPERA: …]]`, for one card and for each card of a batch."""
    from beeverforge.product.role import NOTHING_WAITED

    number = canonical_ref(captures.get("number"))
    said = " ".join(str(captures.get("waits") or "").split())
    if not number or not said:
        return None, ""
    nothing = said.lower().strip(" .") in {w for words in NOTHING_WAITED.values() for w in words}
    refs = [] if nothing else _cards_waited_for(said)
    if not nothing and not refs:
        return None, ""
    if refs and any(re.match(rf"{re.escape(w)}\b", said.lower())
                    for words in NOTHING_WAITED.values() for w in words):
        return None, ""     # "nenhum, #146 é a outra metade": none AND a card is no answer
    reason = " ".join(str(captures.get("reason") or "").split())
    if len(reason) > DICTATED_LIMIT:
        return None, engine_said("too_long_to_record", language=lang, length=len(reason),
                                 limit=DICTATED_LIMIT)
    return {"kind": "waits", "number": number, "depends_on": refs, "reason": reason,
            "channel": channel, "asked_by": user or ""}, ""


def _close_entry(captures: dict, *, channel: str, user: str,
                 lang) -> tuple[dict | None, str]:
    """`(entry, "")` — a close as the role proposed it, ready to stage — or `(None, sentence)`,
    as `_waits_entry` says it. The one reading of `[[FECHAR: …]]`."""
    number = canonical_ref(captures.get("number"))
    in_favour_of = canonical_ref(captures.get("in_favour_of")) or None
    reason = (captures.get("reason") or "").strip()
    if not number:
        return None, ""
    if len(reason) > DICTATED_LIMIT:
        return None, engine_said("too_long_to_record", language=lang, length=len(reason),
                                 limit=DICTATED_LIMIT)
    return {"kind": "close", "number": number, "in_favour_of": in_favour_of, "reason": reason,
            "channel": channel, "asked_by": user or ""}, ""


def _what_only_it_carries(module, number: str, in_favour_of: str | None):
    """`(carried, unread)` of a close in favour of another card (#567): what the closed card
    carries that the survivor does not, and whether the two could not be compared."""
    compare = getattr(module, "what_only_it_carries", None)
    if not in_favour_of or compare is None:
        return None, False
    carried = compare(number, in_favour_of)
    return carried, carried is None


#: How each act of a batch is read into the entry its own executor performs.
_BATCH_ENTRIES = {"waits": _waits_entry, "close": _close_entry}
#: …and the word `admins_must_confirm` names it by, as its single act does.
_BATCH_ADMIN_WORD = {"waits": "change", "close": "closing"}


def _out_of_a_batch(intent: str, entry: dict, module, lang, *, project=None) -> str:
    """Why one prepared decision is NOT put in a batch, in the person's words — `""` when it is.

    WHAT ITS WRITE WOULD REFUSE (`_refused_before`): a card closed already, one the board does not
    hold — asked of each before the one yes, as a single act's is.

    A CLOSE THE PERSON MUST READ ON ITS OWN (#567): a card closed in favour of another that carries
    what the other does not, or that could not be compared with it. Its single proposal lists what
    it carries above the yes; a line in a list of twenty would not."""
    from beeverforge.product.voice import batch_left_out_why

    refused = _refused_before(project, module, {**entry, "kind": intent}, lang)
    if refused:
        return refused
    if intent != "close" or not entry.get("in_favour_of"):
        return ""
    carried, unread = _what_only_it_carries(module, entry["number"], entry["in_favour_of"])
    if unread or (carried is not None and not getattr(carried, "stated", True)):
        return batch_left_out_why("uncompared", other=entry["in_favour_of"], language=lang)
    if carried:
        items = [str(c) for c in getattr(carried, "criteria", ()) or ()]
        if getattr(carried, "executes", None) is not None:
            items.append(f"REQ-{int(carried.executes):04d}")
        return batch_left_out_why("carries", other=entry["in_favour_of"],
                                  items="; ".join(items), language=lang)
    return ""


def _read_batch(ex: Exchange, said: list[dict],
                intent: str) -> tuple[list[dict], list[dict], list[tuple[str, str]], list[str]]:
    """`(items, kept, left, more)` of the decisions of one kind a reply carries: each item the entry
    its single act would stage, `kept` what the reply said for it, `left` the cards that are not in
    the proposal with why, `more` the ones past `role.BATCH_LIMIT`."""
    from beeverforge.product.role import BATCH_LIMIT
    from beeverforge.product.voice import batch_left_out_why

    project, module, lang = ex.project, ex.module, ex.lang
    read = _BATCH_ENTRIES[intent]
    items: list[dict] = []
    kept: list[dict] = []
    left: list[tuple[str, str]] = []
    more: list[str] = []
    seen: set[str] = set()
    for captures in said:
        entry, refused = read(captures, channel=ex.channel, user=ex.user, lang=lang)
        card = canonical_ref(captures.get("number")) or str(captures.get("number") or "")
        if entry is None:
            if refused and card:
                left.append((card, refused))
            continue
        if entry["number"] in seen:
            left.append((entry["number"], batch_left_out_why("twice", language=lang)))
            continue
        why = _out_of_a_batch(intent, entry, module, lang, project=project)
        if why:
            left.append((entry["number"], why))
            continue
        seen.add(entry["number"])
        if len(items) >= BATCH_LIMIT:
            more.append(ref_label(entry["number"]))
            continue
        items.append(entry)
        kept.append(captures)
    if left:
        log.info("BEEVERFORGE_PRODUCT_BATCH_LEFT_OUT act=%s cards=%s — said in the proposal",
                 intent, ",".join(card for card, _why in left))
    return items, kept, left, more


def _left_out_said(left: list[tuple[str, str]], lang) -> str:
    from beeverforge.product.voice import batch_left_out

    told = batch_left_out(left, language=lang)
    return f"{told}\n\n" if told else ""


def _stage_batch(ex: Exchange, answer, intent: str, *, later: str = "",
                 preamble: str | None = None) -> Reply | str | None:
    """SEVERAL DECISIONS OF ONE KIND, STAGED AS ONE PROPOSAL FOR ONE YES (the call of 2026-12-12).

    A person with a consolidated list of a dozen dependency corrections was told the role could
    put one forward per reply, and answered "yes" and "next" twelve times. Now every marker of one
    kind in a reply is ONE staged entry, `{"kind": "batch", "of": <act>, "items": [...]}` — each
    item exactly the entry its single act would stage, performed after the yes by that act's own
    executor, through its own card's door (`confirm._confirm_batch`).

    THE PROPOSAL LISTS EVERY CARD AND ITS DECISION before the one question (`voice.
    batch_confirmation`), the cards past `role.BATCH_LIMIT` by name — they come after this yes —
    and the cards the role named that are NOT in it, each with why (`voice.batch_left_out`). The
    rule of the single act stands: no question nobody can answer. A batch whose cards all fell
    out is said, and stages nothing; one whose cards all fell out but one is that one act, staged
    as it always was. `preamble` is what goes in front of it when the caller read the reply
    against a proposal beside it (`_as_staged`); the reply whole, else."""
    from beeverforge.product.module import may_act, unauthorized_message
    from beeverforge.product.voice import batch_confirmation

    project, module, lang, user, channel = ex.project, ex.module, ex.lang, ex.user, ex.channel
    if preamble is None:
        preamble = f"{answer.text}\n\n" if answer.text else ""
    name = getattr(getattr(project, "product", None), "agent_name", "") or ""
    if not may_act(project, user) and not _admin_mentions(project):
        return undone(preamble, unauthorized_message(project), name=name)
    items, kept, left, more = _read_batch(ex, list(answer.gesture_batch), intent)
    told = _left_out_said(left, lang)
    if not items:
        return undone(preamble, told.strip()) if told else None
    if len(items) == 1 and not more:
        # ONE DECISION LEFT IS THE SINGLE ACT, asked as it always was
        return _run_intent(project, intent, {**kept[0], "preamble": preamble + told,
                                             "later": later},
                           module=module, lang=lang, user=user, on_it=ex.on_it,
                           thread=ex.thread, channel=channel, key=ex.key)
    log.info("BEEVERFORGE_PRODUCT_BATCH_STAGED act=%s items=%d more=%d", intent, len(items),
             len(more))
    body = remember(ex.key, {"kind": "batch", "of": intent, "items": items, "more": more,
                             "channel": channel, "asked_by": user or ""},
                    lang=lang, project=project, person=user)
    ask = batch_confirmation(intent, items, more=more, language=lang)
    if not may_act(project, user):
        admins = _admin_mentions(project)
        if admins:
            ask += admins_must_confirm(admins, _BATCH_ADMIN_WORD[intent], language=lang)
    return offer(project, ex.key, body + preamble + later + told + ask)


def _no_such_requirement(number: int, name: str, lang) -> str:
    """Three gestures name a requirement by number and all three can miss. One sentence, said the
    same way each time — the third hand-written copy is where the wording drifts."""
    from beeverforge.product.voice import requirement_not_found

    missing = requirement_not_found(number=number, language=lang)
    return f"{name}: {missing}" if name else missing


def _named_requirement(project, module, number: int, name: str, lang):
    """What a gesture that names a requirement by number is really asking for:
    `(requirement, corpus, "")`, or `(None, None, what to say instead)`.

    "I COULD NOT READ THE BASE" IS NOT "THAT REQUIREMENT DOES NOT EXIST", and the second was said
    for the first. Loading never raises: an unavailable `ProductContext` carries an EMPTY corpus,
    so `by_number` answers None for every number while the documentation base is unreachable. And
    the conversation's `ctx.available` gate is reached only when the dispatcher falls through,
    while each of these three branches returns a sentence — so on a docs outage the product owner
    told an accounting client, flatly, that a requirement they had written themselves does not
    exist. It is the same state that once answered "how many requirements are there" with "zero".

    Read once for the three. `requirement_not_found` was written to stop the wording drifting
    between them, and unified the wrong sentence across all three instead.
    """
    ctx = module.context()
    if not ctx.available:
        log.warning("[%s] a requirement gesture arrived while the base could not be read: %s",
                    getattr(project, "name", "?"), ctx.reason)
        from beeverforge.product.voice import unavailable

        return None, None, unavailable(language=lang)
    req = ctx.corpus.by_number(number) if number else None
    if req is None:
        return None, None, _no_such_requirement(number, name, lang)
    return req, ctx.corpus, ""


def _replacement(corpus, number: int):
    """The last requirement a supersession chain NAMES, whatever its status — None when it names
    nothing that can be read.

    NOT A SECOND ANSWER TO `_successor`'S QUESTION, A DIFFERENT ONE. `_successor` says which
    PROMISE took over, and it is the reading the repair path stands on; it answers None both when
    the chain dangles and when the text that took over is merely proposed. Those two are not the
    same fact and the person cannot act on them the same way: one is a text they can read and
    agree to, the other is an inconsistency of ours. Telling them apart is what this reads, and
    nothing else — where both answer they must agree, and a test holds them to it.
    """
    seen: set[int] = set()
    current = corpus.by_number(number)
    while current is not None and current.superseded_by is not None:
        if current.number in seen:
            return None
        seen.add(current.number)
        current = corpus.by_number(current.superseded_by)
    return current if current is not None and current.number != number else None


def _align_refusal(project, corpus, req, *, number: str, requirement: int, lang) -> str:
    """Why this card will not be written from this requirement — said HERE, before anybody is asked.

    THE PRE-CHECK IS THE MODULE'S OWN GATE. `align_card` writes only from a PROMISE; this branch
    admitted anything still `is_live`, so a proposed requirement bought a "this changes what gets
    built — Confirma?" from a person, displaced whatever else was awaiting confirmation in the
    thread, and was refused one call deeper by a gate that had never moved. Asking somebody to
    authorise an act that cannot happen spends the only thing this surface asks of a human.

    THE DAMAGE THIS ACT EXISTS TO UNDO, ARRIVING FROM THE OTHER DIRECTION. Writing a card's
    criteria out of a retired text is what left thirteen cards executing REQ-0004 under a rule
    telling whoever works them not to go beyond it. Refused, and the refusal names the sentence
    that would work — a dead end is how somebody stops asking.

    THE END OF THE CHAIN, NOT THE NEXT LINK, and "unagreed" is not "unreadable". `superseded_by`
    is a claim about one hop; a replacement written in the same commit that retires its
    predecessor is `proposed` for as long as nobody has said yes. Reading that as a broken chain
    told a client our base pointed at a text nobody could open — about a requirement that reads
    perfectly well — and raised an operator alarm with nothing behind it. What it needs is the
    fourth answer: the replacement exists, and confirming it is the step that unlocks this one.

    AND "UNAGREED" IS NOT "REFUSED". `_replacement` answers which requirement the chain NAMES,
    whatever became of it; what this has to know is whether the person can still say yes to it. A
    replacement the client themselves dropped is neither missing nor pending, and offered as
    pending it invited them to reinstate the text they had cancelled — which `accept` would have
    written back into force. The status is read here, once, rather than assumed by the sentence.
    """
    from beeverforge.product.module import _not_a_promise, _successor
    from beeverforge.product.voice import (
        align_refused,
        align_to_dropped_replacement,
        align_to_unagreed,
    )

    if req.superseded_by is not None:
        promise = _successor(corpus, requirement)
        if promise:
            return align_refused(number=number, requirement=requirement, successor=promise,
                                 language=lang)
        replacement = _replacement(corpus, requirement)
        if replacement is not None:
            if not replacement.is_live:
                return align_to_dropped_replacement(number=number, requirement=requirement,
                                                    successor=replacement.number, language=lang)
            return align_to_unagreed(number=number, requirement=requirement,
                                     successor=replacement.number, language=lang)
        log.warning("BEEVERFORGE_PRODUCT_CHAIN_BROKEN project=%s requirement=%s superseded_by=%s — "
                    "a retired requirement points at a text the corpus cannot read, so nothing can "
                    "be re-aimed at it", getattr(project, "name", "?"), requirement,
                    req.superseded_by)
        return align_refused(number=number, requirement=requirement, replaced=True, language=lang)
    if not req.is_live:
        return align_refused(number=number, requirement=requirement, language=lang)
    # Live, and still not something the factory may be aimed at. THE MODULE'S OWN SENTENCE, not a
    # second one written here: `_not_a_promise` is what `align_card` and `break_down` both answer
    # with, and it separates a proposal from a reading of the code — a person told two different
    # things about one rule learns the rule is arbitrary.
    return _not_a_promise(requirement, req, language=lang)


def _cards_a_sentence_names(text: str) -> set[str]:
    """The cards a role sentence names, each in its one spelling, key refs upper-cased (#475).

    A NUMBER COUNTS ONLY WRITTEN WITH `#`: "os 3 cards prontos" counts cards, it names none.
    Jira keys and `owner/repo#N` count as `REF_AS_WRITTEN` writes them."""
    named = set()
    for match in re.findall(REF_AS_WRITTEN, str(text or "")):
        if match.isdigit():
            continue
        named.add(canonical_ref(match).upper())
    return named


def _takes(call, param: str) -> bool:
    """Whether `call` takes `param` — a module written before it (a double, an add-on's) does not,
    and is asked as it always was."""
    import inspect

    try:
        return param in inspect.signature(call).parameters
    except (TypeError, ValueError):
        return False


def _staged_numbers(proposal) -> list[str]:
    """The numbers a queue proposal stages — the ONE list both staged and shown (#475)."""
    return [i.ticket for i in getattr(proposal, "items", None) or []]


def _preamble_beside(preamble: str, numbers: list[str], *, project=None) -> str:
    """`preamble`, or "" when it names cards other than the staged `numbers` (#475).

    A person approves what they read and the staged act is what runs (ADR-0029), so a sentence
    naming a subset, a superset or other cards never reaches them beside the confirmation. The
    sentence is dropped, never parsed into a narrower act (ADR-0028)."""
    named = _cards_a_sentence_names(preamble)
    staged = {canonical_ref(n).upper() for n in numbers}
    if not named or named == staged:
        return preamble
    log.info("[%s] the role's sentence named %s beside a staged queue of %s — dropped",
             getattr(project, "name", "?"), sorted(named), sorted(staged))
    return ""


def _queue_reply(project, module, name: str, thread: str, *, channel: str = "",
                 preamble: str = "", user: str = "", words: str = "") -> Reply | str | None:
    """Propose what to start next, and stage it for one yes.

    The proposal is the argument; the yes is the decision. Staged like a draft because it is the
    same kind of commitment: approving a specific ordered list, not a direction. Staged for `user`
    (#266 slice 4): the yes that spends money is the one who asked for the start's, like every
    other.

    WHAT IS STAGED IS WHAT IS NAMED (#475): the list the person reads is read from the staged
    numbers, and the role's own sentence travels in front only when it names no card or exactly
    the staged ones — "only card #1" beside a button that queues #1, #2 and #3 is dropped.

    `words` IS WHAT THE PERSON WROTE, when the role read it as a start: whoever proposes is told
    the cards they named, and a named card that is waiting and not in the proposal is said, with
    how to put it there — a proposal without the one card somebody asked for was read and approved
    as if it held it."""
    from beeverforge.product.module import may_act
    from beeverforge.product.voice import queue_proposal

    lang = getattr(project, "language", None)
    _progress.stage("board")
    named = sorted(_cards_a_sentence_names(words))
    tells = named and _takes(module.propose_queue, "named")
    state, proposal, error = (module.propose_queue(named=named) if tells
                              else module.propose_queue())
    if state is None:
        log.warning("[%s] queue proposal could not read the board: %s",
                    getattr(project, "name", "?"), str(error)[:400])
        return engine_said("queue_unread", language=getattr(project, "language", None))

    titles = {}
    try:
        titles = {t.number: t.title for t in module._board_tickets or []}
    except Exception as exc:  # noqa: BLE001 — titles are decoration, the numbers still go out
        log.info("could not read ticket titles (%s) — the message will carry numbers only", exc)
        titles = {}

    numbers = _staged_numbers(proposal)
    text = queue_proposal(state, proposal, titles=titles, language=lang, agent_name=name,
                          numbers=numbers)
    missing = list(getattr(proposal, "named_left_out", None) or [])
    if missing:
        from beeverforge.product.queueing import left_out_text

        text = f"{left_out_text(missing, lang)}\n\n{text}"
    if numbers:
        replaced = remember(thread, {"kind": "queue", "channel": channel, "numbers": numbers},
                            lang=lang, project=project, person=user)
        preamble = _preamble_beside(preamble, numbers, project=project)
        if not may_act(project, user):
            text = only_who_may(_admin_mentions(project), language=lang) + "\n\n" + text
        # THE PREAMBLE GOES INSIDE, never around the return: an offered proposal interpolated
        # into an f-string turned into a plain `str`, and it went out twice. Same reason
        # `offer_draft` takes its preamble as an argument.
        return offer(project, thread, preamble + replaced + text)
    return text


def _needs_action_reply(review, name: str, *, language=None) -> str:
    """The composer moved to `beeverforge/product/voice.py` (#105); this is the engine's call
    into it.

    It was the only sentence in the product's VOICE that lived in the channel's package, and it was
    hardcoded pt-BR — so a client on another language read Portuguese and a deployment without
    Slack could not reach the words at all. `language` is threaded through rather than defaulted
    here, because defaulting in the transport is how the hardcoding happened the first time."""
    from beeverforge.product.voice import needs_action_report

    return needs_action_report(review, language=language, agent_name=name)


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
    # FOUR EYES, BEFORE THE CARD'S DOOR: refused there, the question would close as answered, and
    # it is still another approver's to answer. A requester whose own word would have released it
    # is heard as one whose word does not
    from beeverforge import four_eyes

    no = four_eyes.refusal(project, issue, user)
    if no is not None:
        if theirs and no.why == four_eyes.THE_REQUESTER:
            return _the_requesters_yes(project, loop, issue, user, head=head, lang=lang)
        return head + release_said(no.why, ref=issue, language=lang)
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


# ── `_where_it_came_from`, `_also_broke_it_down` and `_breakdown_reply` moved with the executor ──
#
# They are the confirmation's own prose: the provenance cell of a decision row, the acceptance's
# automatic breakdown, and what the client reads afterwards. A breakdown the role proposed starts,
# on the person's yes, the same breakdown the acceptance does (#563 slice 18b, #565 slice c), and
# the sentence about what it filed is `confirm.breakdown_told`'s — one voice, whether it was asked
# for or followed an acceptance. `_refine_reply` followed them when the refine became a yes (#565).


def _baseline_reply(project, module, name: str, user: str, on_it=None, *,
                    conversation: str = "", room: str = "", asked: str = "") -> str:
    """Somebody asked for the brownfield first pass — a read of the whole codebase written up as
    OBSERVATIONS for a person to confirm (`brownfield.py`, ADR-0019).

    ANNOUNCED, THEN RUN, OFF THE LISTENER THREAD. It reads an entire repository through an agent
    and comes back with a pull request: minutes, not seconds. Blocking here would time out the
    Socket Mode handler and take the channel down for everyone; saying nothing until it finishes
    is the "looks broken while working" failure this whole layer exists to remove.

    THE RECEIPT IS SAID BEFORE THE PASS STARTS, not inside it (#266 slice 2): a receipt is a reply
    of THIS turn, and one said from the thread after the turn returned would reach nobody.

    THE OUTCOME COMES BACK THROUGH THE DOOR (ADR-0051 D6, #266 slice 3). It is an asynchronous
    task the role started and reports back on, so its result is an INTERNAL EVENT on the
    conversation it was asked in (`door.tell`): recorded in the product's memory, then published
    to that conversation — never a bare `say` on a channel from this thread, which reached a room
    the asker may not have been in and left memory without the answer. `conversation` is where it
    was asked (the project's room when a caller did not say), `asked` the message the outcome
    answers.

    For a while this replied that the pass was not wired — an honest admission that was better
    than pretending, and worse than doing it."""
    from beeverforge.product.module import may_act, unauthorized_message
    from beeverforge.product.voice import baseline_done, baseline_started

    if not may_act(project, user):
        return unauthorized_message(project)

    lang = getattr(project, "language", None)
    where = conversation or getattr(project, "name", "") or ""
    if on_it:
        on_it()

    def _run() -> None:
        try:
            result = module.baseline()
            text = baseline_done(ok=result.ok, url=result.url, detail=result.detail,
                                 existed=result.existed,
                                 refused=bool(getattr(result, "refusal", "")),
                                 language=lang, agent_name=name)
        except Exception as exc:  # noqa: BLE001 — a thread dying silently is the worst outcome
            log.exception("the baseline pass crashed for %s", getattr(project, "name", "?"))
            text = baseline_done(ok=False, detail=str(exc)[:200], language=lang, agent_name=name)
        finally:
            # the pass may have composed a view of its own after the turn released its one
            release(module)
        try:
            from beeverforge.product import door

            told = door.tell(project, conversation=where, text=text, room=room,
                             in_reply_to=asked, addressed_to=user)
        except Exception as exc:  # noqa: BLE001 — the work happened; only the telling failed
            told = False
            log.error("the baseline finished but could not be announced (%s) — the pull request "
                      "may exist and nobody was told", exc)
        if not told:
            # the door reports a refusal by returning False, not only by raising — an engine that
            # is down, a project that lost its product role — and the error above never fires
            # for it, which is precisely the silence this marker exists to name
            log.error("BEEVERFORGE_PRODUCT_BASELINE_UNANNOUNCED project=%s — the baseline outcome "
                      "never reached the conversation; the client is still waiting on a 'done' "
                      "that was computed and not delivered", getattr(project, "name", "?"))

    threading.Thread(target=_run, daemon=True, name="product-baseline").start()
    return baseline_started(language=lang, agent_name=name)
