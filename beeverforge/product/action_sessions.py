"""Needs action is a CONVERSATION, not a form (#1033; ADR-0048 as amended).

Each block, or expected block, that the Tech Lead raised and the PO could not settle from the record
is a chat session of kind `action`, registered with the product's shared conversations
(`product/shared.py`) and readable by the person asked and the product's admins only. "Needs action
is almost a filter of these sessions": the list is the sessions that are not settled, and each can
be opened from there or from the conversation list.

THE KEY IS STABLE PER QUESTION. It is made from the card (`shared.action_key`), and a follow-up
question on the same card — or on the same requirement, whatever its card — finds the conversation
that exists and REOPENS it: the line is appended and the session is open again, never a second
conversation about one thing.

SEEDED WITH THE EXCHANGE, as transcript lines: the Tech Lead's question (role `techlead`), what
the PO looked for in the record and found (role `agent`), and the PO's line to the person (role
`agent`). The card's own comment still happens (`runtime/temporal/asks.py`); the two paths
coexist, and an answer given on either settles both:

  - IN THE CONVERSATION the person says it in their own words, the PO holds it and stages ONE
    confirmation, "your answer for the Tech Lead" (kind `tl_answer`). On yes, `give_answer` does
    exactly what the sweep does for an answer on the card (`asks.apply_answer`): the decision on
    the requirement, the answer on the card, the card requeued or its job resumed — and then the
    Tech Lead's acknowledgement line is appended and the session is marked settled;
  - ON THE CARD, the sweep reads it as ever and calls `settle_card`, which marks the session settled
    with a line saying where it was answered.

THE GROUPS: `now` (a card is stopped), `soon` (a queued card is expected to stop), `gate` (a card
was not accepted into To do). A `gate` question belongs to a card still in Backlog: it is asked in
the conversation and on the card, but nothing parks the card and no sweep reads the card for it —
the Tech Lead is asked to queue it again, and checks once more.

NOTHING HERE RAISES to its caller except `give_answer`, which says what it could not do.
"""

from __future__ import annotations

import logging
import re
import threading

from beeverforge.product import shared

log = logging.getLogger("beeverforge.product.action_sessions")

NOW, SOON, GATE = "now", "soon", "gate"
GROUPS = (NOW, SOON, GATE)
#: The four kinds of block the product owner is asked about, said as the page words them.
DECISION, YES_NO, DOCUMENT, NOT_READY = "decision", "yes-no", "document", "not-ready"
KINDS = (DECISION, YES_NO, DOCUMENT, NOT_READY)
#: How many lines a conversation shows as "the last line" (cut), and how much of an answer is kept
#: in the registry.
MAX_LAST = 160
MAX_ANSWER = 600

#: HOW A QUESTION IS RECOGNISED, per language the product speaks (a recogniser, with its English
#: beside it): one a yes or a no settles, and one that asks for material the builder cannot open.
_RECOGNISE = {
    "yes-no": {
        "en": r"is|are|does|do|did|can|could|should|shall|will|would|must|has|have",
        "pt-BR": r"[eé]|s[aã]o|pode|devo|deve|devemos|vale|existe|h[aá]|tem|precisa",
    },
    "material": {
        "en": r"document|table|section|attachment|spreadsheet|the file|which part|cannot open",
        "pt-BR": r"documento|tabela|se[cç][aã]o|anexo|planilha|arquivo|qual parte",
    },
}
_YES_NO = re.compile(r"^\s*(?:" + "|".join(_RECOGNISE["yes-no"].values()) + r")\b",
                     re.IGNORECASE)
_MATERIAL = re.compile(r"\b(?:" + "|".join(_RECOGNISE["material"].values()) + r")\b",
                       re.IGNORECASE)


def kind_of(question: str, *, group: str, trigger: str = "") -> str:
    """Which of the four kinds of block `question` is: a card not ready to build (`gate`, or the
    start check's own question), a missing document (material the builder cannot open), a yes or a
    no, or a decision."""
    text = " ".join(str(question or "").split())
    if group == GATE or trigger == "gate":
        return NOT_READY
    if trigger == "material" or _MATERIAL.search(text):
        return DOCUMENT
    if text.endswith("?") and _YES_NO.match(text) and " or " not in text.lower():
        return YES_NO
    return DECISION


def _say(key: str, language, **params) -> str:
    from beeverforge.techlead import voice

    return voice.say(voice.NARRATION, key, language, **params)


def _shown(ref) -> str:
    return f"#{str(ref or '').strip().lstrip('#')}"


def _product(project) -> str:
    from beeverforge.product.key import product_key

    return product_key(project)


# ── finding a session ──────────────────────────────────────────────────────────────────────────

def find(product: str, *, card: str = "", requirement: str = "") -> shared.Shared | None:
    """The needs-action conversation of this card or, when no card is given, of this requirement
    (one that is about the requirement and no card) — settled or not, because a follow-up REOPENS
    it. A card never takes the conversation of another card of its requirement."""
    mine = [i for i in shared.listed(product) if i.kind == shared.KIND_ACTION]
    card, requirement = _bare(card), str(requirement or "").strip()
    for item in mine:
        about = item.about
        if card and (about.get("card") == card or card in (about.get("cards") or [])):
            return item
    # THE REQUIREMENT'S OWN CONVERSATION, never another card's (review of #1060): a card matched
    # nothing, and the fallback gave it the conversation of a sibling card, replacing its card,
    # question and requester, so the sibling lost its access and its loop was never answered.
    # Only a conversation that is about the requirement and no card is found by the requirement.
    if requirement and not card:
        for item in mine:
            if (str(item.about.get("requirement") or "") == requirement
                    and not item.about.get("card") and not item.about.get("cards")):
                return item
    return None


def _bare(ref) -> str:
    return str(ref or "").strip().lstrip("#")


def thread_of_card(project, card: str) -> str:
    """The OPEN needs-action conversation of `card`, or "" — what the board says of a stopped
    card, and what a request the Tech Lead put to the person answers with."""
    try:
        item = find(_product(project), card=card)
    except Exception as exc:  # noqa: BLE001 — the board stands without it, and the log says why
        log.warning("BEEVERFORGE_NEEDS_ACTION_UNREAD product=%s (%s)", _product(project),
                    str(exc)[:120])
        return ""
    return item.key if item is not None and not item.about.get("settled_at") else ""


def open_by_card(project) -> dict[str, str]:
    """`{card: thread}` for every open needs-action conversation of the product — the board's."""
    out: dict[str, str] = {}
    try:
        for item in shared.listed(_product(project)):
            if item.kind != shared.KIND_ACTION or item.about.get("settled_at"):
                continue
            for card in [item.about.get("card"), *(item.about.get("cards") or [])]:
                if card:
                    out.setdefault(str(card), item.key)
    except Exception as exc:  # noqa: BLE001 — said; the board draws without the links
        log.warning("BEEVERFORGE_NEEDS_ACTION_UNREAD product=%s (%s)", _product(project),
                    str(exc)[:120])
    return out


# ── opening, and reopening ─────────────────────────────────────────────────────────────────────

def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


#: The latest moment a line was stamped with in this process (`_moment`) — one value, under a lock.
_LAST_STAMPED = None
_LAST_LOCK = threading.Lock()


def _moment(offset: int = 0) -> str:
    """Now, and `offset` milliseconds on: a row is keyed by its moment and its role, so lines
    written in one breath must not share one or the later replaces the earlier.

    NEVER BEFORE A LINE ALREADY STAMPED: the seed's second and third lines are 1 and 2 ms ahead,
    and a line written within those 2 ms — the Tech Lead saying the card was answered — sorted
    before them, so the conversation read its acknowledgement above its question (the CI of
    #1061). Each moment is after the last one this process handed out."""
    from datetime import timedelta

    global _LAST_STAMPED
    with _LAST_LOCK:
        moment = _now() + timedelta(milliseconds=offset)
        if _LAST_STAMPED is not None and moment <= _LAST_STAMPED:
            moment = _LAST_STAMPED + timedelta(microseconds=1)
        _LAST_STAMPED = moment
    return moment.isoformat()


def _record(project, thread: str, role: str, text: str, *, actor: str, offset: int = 0) -> None:
    from beeverforge.memory import transcript

    if not transcript.record(project, thread=thread, role=role, text=text, actor=actor,
                             at=_moment(offset)):
        log.warning("BEEVERFORGE_NEEDS_ACTION_LINE_NOT_RECORDED thread=%s role=%s — the "
                    "conversation is open and this line is missing", thread, role)


def open_session(project, *, ticket, to_person: list[str], found: str = "", trigger: str = "",
                 group: str = NOW, requester: str = "", marker: str = "", language=None,
                 asked_at: str = "") -> str:
    """Open — or reopen — the conversation bound to the question `to_person` about `ticket`, and
    seed it. Returns its thread; RAISES when the registry cannot be written (the caller logs it:
    the card's comment is the path that still stands).

    `found` is what the PO looked for in the record and found, as a sentence; `marker` is the
    question's own mark on the card. A repeat of the same marker is the same question and appends
    nothing."""
    card = _bare(getattr(ticket, "id", ""))
    from beeverforge.product.readiness import requirement_of

    requirement = requirement_of(ticket)
    questions = [q for q in (" ".join(str(x).split()) for x in to_person) if q][:4]
    product = _product(project)
    existing = find(product, card=card, requirement=str(requirement or ""))
    if (existing is not None and marker and existing.about.get("marker") == marker
            and not existing.about.get("settled_at")):
        return existing.key
    key = existing.key if existing is not None else shared.action_key(product, f"card:{card}")
    group = group if group in GROUPS else NOW
    kind = kind_of(questions[0] if questions else "", group=group, trigger=trigger)
    title = f"{_shown(card)} {str(getattr(ticket, 'title', '') or '').strip()}".strip()
    about = {"card": card, "requirement": requirement or "", "group": group, "kind": kind,
             "question": " / ".join(questions), "requester": requester, "marker": marker,
             "trigger": trigger, "asked_at": asked_at, "blocks": _say(
                 f"action.blocks.{group}", language, card=_shown(card)),
             "settled_at": "", "settled_by": "", "settled_where": "", "answer": ""}
    item, reopened = shared.ensure_action(product, key, name=title or _shown(card),
                                          by=requester or "techlead", about=about, at=asked_at)
    bullets = "\n".join(f"- {q}" for q in questions)
    _record(project, item.key, "techlead", _say(
        "action.seed.reopened" if reopened else "action.seed.question", language,
        card=_shown(card), questions=bullets), actor="techlead")
    _record(project, item.key, "agent", _say("action.seed.found", language, found=found or _say(
        "action.seed.found-nothing", language)), actor="po", offset=1)
    _record(project, item.key, "agent", _say("action.seed.po", language,
                                             who=requester or "you"), actor="po", offset=2)
    return item.key


# ── the list ───────────────────────────────────────────────────────────────────────────────────

def row_of(item: shared.Shared, *, turns: int = 0, last: str = "", last_ts: str = "") -> dict:
    """One needs-action row, as the page draws it: the thread and title, what it blocks (a plain
    sentence), the group, the requirement and the card, since when, whether it is settled, the last
    line — and who raised it."""
    about = item.about
    return {"thread": item.key, "title": item.name, "kind": about.get("kind", DECISION),
            "blocks": about.get("blocks", ""), "group": about.get("group", NOW),
            "requirement": about.get("requirement", ""), "card": about.get("card", ""),
            "cards": list(about.get("cards") or []), "since": about.get("asked_at")
            or item.created_at, "settled": bool(about.get("settled_at")),
            "settled_at": about.get("settled_at", ""), "settled_where": about.get(
                "settled_where", ""), "raised_by": "techlead", "looked_in_the_record": True,
            "question": about.get("question", ""), "turns": turns, "last": last[:MAX_LAST],
            "last_ts": last_ts or item.created_at}


# ── settling ───────────────────────────────────────────────────────────────────────────────────

def _settle(project, item: shared.Shared, *, where: str, by: str, answer: str) -> bool:
    from datetime import UTC, datetime

    done = shared.settle_action(
        _product(project), item.key, settled_at=datetime.now(UTC).isoformat(timespec="seconds"),
        settled_by=by, settled_where=where, answer=" ".join(str(answer or "").split())[:MAX_ANSWER])
    return done is not None


def settle_card(project, card: str, *, by: str, answer: str, language=None) -> list[str]:
    """The answer was given ON THE CARD (the sweep read it): the card's open conversation is
    settled, with the Tech Lead's line saying where it was answered. Returns the threads settled;
    a card with no conversation settles none, and a registry that cannot be read is logged."""
    try:
        item = find(_product(project), card=card)
        if item is None or item.about.get("settled_at"):
            return []
        _record(project, item.key, "techlead", _say(
            "action.ack.card", language, who=by or "the requester", card=_shown(card)),
            actor="techlead")
        return [item.key] if _settle(project, item, where="card", by=by, answer=answer) else []
    except Exception as exc:  # noqa: BLE001 — the card is answered; the log says what was left
        log.warning("BEEVERFORGE_NEEDS_ACTION_NOT_SETTLED card=%s (%s) — the answer stands on "
                    "the card and the conversation still shows as open", card, str(exc)[:120])
        return []


def session_of(project, thread: str) -> shared.Shared | None:
    """The needs-action conversation `thread` of this product, or None when it is not one."""
    try:
        item = shared.get(_product(project), thread) if shared.is_shared_key(thread) else None
    except Exception as exc:  # noqa: BLE001 — said, and a conversation is then not one
        log.warning("BEEVERFORGE_NEEDS_ACTION_UNREAD product=%s (%s)", _product(project),
                    str(exc)[:120])
        return None
    return item if item is not None and item.kind == shared.KIND_ACTION else None


def is_the_person_asked(project, item: shared.Shared, user: str) -> bool:
    """Whether `user` is the person the needs-action conversation `item` asked — as the product
    area names them, or as the tracker does (`Project.people`). An admin reads the conversation,
    and is not the person asked for it."""
    from beeverforge.product.requester import forge_identity_for

    try:
        identity = forge_identity_for(project, user)
    except Exception as exc:  # noqa: BLE001 — "" is the narrow reading: only the id itself
        log.info("could not map %s to a tracker identity (%s)", user, str(exc)[:80])
        identity = ""
    return shared.may_read(item, user, admin=False, identity=identity)


def is_open(project, thread: str) -> bool:
    item = session_of(project, thread)
    return item is not None and not item.about.get("settled_at")


# ── the answer, given in the conversation ──────────────────────────────────────────────────────

class Given:
    """What `give_answer` did: `ok`, a `detail` when not, and the sentence the Tech Lead said in
    the conversation (`ack`) — or `already`, where it was already settled."""

    def __init__(self, ok: bool, *, detail: str = "", ack: str = "", already: str = "",
                 refusal: str = ""):
        self.ok, self.detail, self.ack, self.already = ok, detail, ack, already
        self.refusal = refusal
        self.existed, self.ref, self.url = bool(already), "", ""


def give_answer(project, module, entry: dict, *, by: str) -> Given:
    """The person's confirmed answer, given to the Tech Lead: what the sweep does for an answer on
    the card (`asks.apply_answer`) — the decision on the requirement, the answer written on the
    card, the card requeued or its parked job resumed — then the Tech Lead's acknowledgement in the
    conversation and the session marked settled.

    A document attached in the conversation is filed and cited first, as `from_chat` does, so the
    card carries where it is. NEVER SETTLES A QUESTION THAT DID NOT LAND: a decision that was not
    written, or a card the door refused, is `ok=False` with what happened, and the session stays
    open."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CARD_QUESTION, waiting
    from beeverforge.runtime.temporal import asks

    language = getattr(project, "language", None)
    item = session_of(project, str(entry.get("thread") or ""))
    if item is None:
        return Given(False, detail="there is no needs-action conversation for this answer.")
    if item.about.get("settled_at"):
        return Given(True, already=_where_settled(item))
    card = str(item.about.get("card") or entry.get("card") or "")
    text = " ".join(str(entry.get("text") or "").split())
    filed = _file_the_documents(module, project, entry, by=by)
    if filed:
        text = f"{text} ({'; '.join(filed)})".strip()
    gate = item.about.get("group") == GATE
    loop = None
    if not gate:
        try:
            loop = next((x for x in waiting(loop_store.read(project.name), kind=CARD_QUESTION)
                         if _bare(x.subject) == _bare(card)), None)
        except Exception as exc:  # noqa: BLE001 — a ledger that cannot be read settles nothing
            return Given(False, detail=f"the question's record could not be read ({str(exc)[:80]})")
        if loop is None:
            # answered on the card meanwhile, or never parked: the session follows the card
            _settle(project, item, where="card", by=by, answer=text)
            return Given(True, already=_where_settled(shared.get(_product(project), item.key)
                                                      or item))
    applied = (asks.apply_the_answer_on_the_card(
        project, module._tracker(), card, question=str(item.about.get("question") or ""),
        requirement=str(item.about.get("requirement") or ""), answer=text, who=by,
        lang=language) if gate else asks.apply_answer(
        project, module._tracker(), loop, answer=text, who=by, lang=language,
        now=asks.stamp()))
    if applied.refused:
        return Given(False, detail=applied.refused, refusal=applied.refusal)
    ack = _say("action.ack.gate" if gate else "action.ack.conversation", language,
               card=_shown(card))
    _record(project, item.key, "techlead", ack, actor="techlead")
    _settle(project, item, where="conversation", by=by, answer=text)
    return Given(True, ack=ack)


def _where_settled(item) -> str:
    where = item.about.get("settled_where") or "conversation"
    return f"answered on the {'card' if where == 'card' else 'conversation'}"


def _file_the_documents(module, project, entry: dict, *, by: str) -> list[str]:
    """Every file the person attached to the answer, filed into the product's documents and read
    (`from_chat.file_attachment`): the paths, for the card to cite. A file that could not be filed
    is said in the log and left out — the answer stands without it."""
    from beeverforge.product import attachments as files
    from beeverforge.product import from_chat
    from beeverforge.product.key import product_key

    key, conversation = product_key(project), str(entry.get("thread") or "")
    out: list[str] = []
    for named in entry.get("attachments") or []:
        found = files.find(key, conversation=conversation, ident=str(named.get("id") or ""))
        data = files.data_of(key, found) if found else None
        if found is None or data is None:
            log.warning("BEEVERFORGE_NEEDS_ACTION_FILE_GONE name=%s", named.get("name"))
            continue
        filing = from_chat.file_attachment(module, project, key=key, conversation=conversation,
                                           found=found, data=data, by=by)
        if filing.ok:
            out.append(f"{found.name}: {filing.path}")
        else:
            log.warning("BEEVERFORGE_NEEDS_ACTION_FILE_NOT_FILED name=%s (%s)", found.name,
                        filing.why)
    return out
