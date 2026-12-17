"""A role that meets what only the factory's operators can fix TELLS THEM — never the person in
front of it (the call of 2026-12-12).

THE CALL. The product owner, told of a platform defect, answered a business person: "I can't send
reports to the platform team, so someone who handles the factory's tooling needs to hear about it
from you." The day before, in another project, told of a blocker the factory could not fix, it
said "you'll need to find whoever has write access". Both are the defect `ops/impediment.py` was
written against — the honesty right and the addressee wrong — on the path that module never
reached: a defect the ROLE recognises in conversation, in its own words, that no capability check
can name. The role had no act for it, so it handed the person a support ticket they could not work.

NOW BOTH ROLES HAVE ONE (`[[AVISO_OPERADORES: …]]` in the product owner's reply, the same tag in the
Tech Lead's), and this is what it does — at once, with no yes: a notice changes nothing in the
product, so there is nothing to confirm.

WHERE OPERATORS LOOK, every place that exists:

- the log line `BEEVERFORGE_OPERATOR_NOTICE`, always — the floor of every deployment;
- the project's messages, the operators' inbox on the panel (`/api/messages/{project}`): an open
  question under the token `notice:<day>:<digest>`, with two answers — resolved, or not the
  factory's — and the notice's own record in its payload;
- the project's channel, where parked jobs and impediments arrive, when it is not the panel (whose
  channel IS the inbox above);
- a comment on the card, through the card's door's own port (`lifecycle.ports.Ports.comment`), when
  the notice is about one.

WHAT IT HOLDS: what the role saw, the card or the conversation, and the person's words — each
through `product.model.scrub_credentials`, because a person pasting an error pastes its token.

THE SAME DEFECT IS NOT FILED TWICE IN A DAY, WHICHEVER ROLE RAISES IT: the same card (the one the
raiser gave, else the one card its words name), or — with no card — the same words in
the same conversation, is one notice that day, found by its token in the inbox (so a restart or a
second worker finds it too) and in this process's bounded memory. AND IT IS BOUNDED: past
`PER_DAY` notices of one project in one day, a notice is the log line alone, said so.

A NOTICE OVERTAKEN BY A MERGE IS WITHDRAWN (`overtaken_by_the_merge`, `withdraw`): raised while its
card stood at its merge, it says what was read before somebody merged it. The role reads the card
again before it raises one, and a later turn of the same conversation takes back the one whose
card is merged since, in the inbox, on the card and in one line to the person.

HOW THE PERSON HEARS BACK: an operator's answer in the inbox (`answered`) is told in the
conversation the notice came from, through the conversation's door — or, for the Tech Lead's,
in the project's messages where its thread lives.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import blake2b

from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.ops.notice")

#: The prefix of a notice's token in the project's messages: `notice:<day>:<digest>`.
TOKEN = "notice:"
#: Who raised it, which decides where its answer is told.
PRODUCT, TECH_LEAD = "product", "tech-lead"
#: The two answers an operator gives in the inbox (`messages.answer`'s words).
RESOLVED, NOT_OURS = "approve", "reject"
#: …and the one the role gives its own notice, when the card moved past what it says.
WITHDRAWN = "withdrawn"
#: At most this many notices of one project reach the inbox in one day; past it, the log line
#: alone holds a notice, and says so.
PER_DAY = 20
#: The most characters of what the role saw, and of the person's words, a notice carries.
SEEN_CHARS = 1200
WORDS_CHARS = 1200

#: The notices this process filed, `token -> id`, so a repeat costs no read of the store.
_FILED: BoundedDict[str, str] = BoundedDict(512)
#: One filing at a time per project: the check and the write of one token are one step.
_LOCK = threading.Lock()


@dataclass(frozen=True)
class Notice:
    """What became of one notice. `id` is what the person and the operators call it; `again` is
    the same defect, already reported today; `bounded` a notice past `PER_DAY`, held by the log
    line alone; `inbox` whether it is in the operators' inbox; `said` the one line for the
    person."""

    id: str
    token: str
    again: bool = False
    bounded: bool = False
    inbox: bool = False
    card: str = ""
    said: str = ""


def _clean(text: str, at_most: int) -> str:
    from beeverforge.product.model import scrub_credentials

    said = " ".join(str(text or "").split())
    return scrub_credentials(said)[:at_most]


def _fold(text: str) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in text.casefold()).split())


def token_of(project_name: str, *, day: str, card: str, conversation: str, seen: str) -> str:
    """The notice's identity: one per defect per day — the same card, or with no card the same
    words in the same conversation."""
    same = f"card:{card}" if card else f"said:{conversation}|{_fold(seen)}"
    digest = blake2b(f"{project_name}|{day}|{same}".encode(), digest_size=5).hexdigest()
    return f"{TOKEN}{day}:{digest}"


def id_of(token: str) -> str:
    return "N-" + token.rsplit(":", 1)[-1]


def _today_in_the_inbox(name: str, day: str) -> list[str] | None:
    """The tokens of today's notices in the project's inbox — None when it could not be read."""
    from beeverforge.memory import messages

    try:
        return [m.token for m, _closed in messages.asked(name)
                if m.token.startswith(f"{TOKEN}{day}:")]
    except Exception as exc:  # noqa: BLE001 — the notice is still logged; the count is unknown
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNREAD project=%s (%s) — today's notices could "
                    "not be counted", name, str(exc)[:160])
        return None


def _the_one_card_named(seen: str) -> str:
    """THE CARD A NOTICE IS ABOUT WHEN ITS RAISER GAVE NONE: the one card its own words name, `""`
    for words that name none or several. A notice's identity is its card (`token_of`), so a role
    that raised the same failure without the card field (the product owner, asked in a
    conversation) is the notice the Tech Lead already raised, whichever role comes first."""
    cards = [c for c in named_cards({"seen": seen}) if not str(c).upper().startswith("REQ")]
    return cards[0] if len(cards) == 1 else ""


def notify(project, *, seen: str, words: str = "", card: str = "", conversation: str = "",
           by: str = PRODUCT, language: str | None = None, now: datetime | None = None,
           state=None, rests_on: dict | None = None) -> Notice:
    """Tell the factory's operators what a role saw and cannot fix. NEVER RAISES: the person's
    answer must not be lost to a notice that could not be written — and the log line is written
    first, whatever happens after it. `state` is the card's (`card_state.CardState`) as read for
    this notice, kept with it, and `rests_on` the state of every card it names as read now
    (`readings`), so that a notice whose cards moved is told apart from one that did not."""
    from beeverforge.contracts.refs import canonical_ref, ref_label
    from beeverforge.product.voice import operators_told

    name = getattr(project, "name", "") or ""
    lang = language or getattr(project, "language", None)
    seen = _clean(seen, SEEN_CHARS)
    words = _clean(words, WORDS_CHARS)
    card = canonical_ref(card) if card else _the_one_card_named(seen)
    day = (now or datetime.now(UTC)).date().isoformat()
    token = token_of(name, day=day, card=card, conversation=conversation, seen=seen)
    notice_id = id_of(token)
    with _LOCK:
        again = token in _FILED
        inbox = False
        bounded = False
        if not again:
            today = _today_in_the_inbox(name, day)
            again = today is not None and token in today
            bounded = not again and today is not None and len(today) >= PER_DAY
        log.warning("BEEVERFORGE_OPERATOR_NOTICE project=%s role=%s id=%s card=%s "
                    "conversation=%s again=%s bounded=%s — seen: %s | their words: %s", name, by,
                    notice_id, ref_label(card) or "-", conversation or "-", again, bounded, seen,
                    words or "-")
        if not again and not bounded:
            inbox = _to_the_inbox(project, token, notice_id, seen=seen, words=words, card=card,
                                  conversation=conversation, by=by, language=lang, state=state,
                                  rests_on=rests_on)
            if inbox:
                _FILED[token] = notice_id
        elif again:
            _FILED[token] = notice_id
    if bounded:
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_BOUND project=%s id=%s — %d notices reached the "
                    "inbox today; this one is held by the line above alone", name, notice_id,
                    PER_DAY)
    # THE CARD IS TOLD OF A NEW NOTICE whatever became of the inbox: it is another place operators
    # look, and the one the person can open
    if card and not again:
        _on_the_card(project, card, notice_id, seen, by=by, language=lang)
    said = operators_told(notice_id, card=card, again=again, answers=inbox or again,
                          language=lang)
    return Notice(id=notice_id, token=token, again=again, bounded=bounded, inbox=inbox,
                  card=card, said=said)


def _to_the_inbox(project, token: str, notice_id: str, *, seen: str, words: str, card: str,
                  conversation: str, by: str, language, state=None,
                  rests_on: dict | None = None) -> bool:
    """The notice as an open question in the project's messages — and on its channel, when that is
    not the panel. Whether the inbox has it."""
    from beeverforge.adapters.channel.registry import channel_destination
    from beeverforge.memory import messages
    from beeverforge.product.voice import operator_notice_text

    name = getattr(project, "name", "") or ""
    text = operator_notice_text(notice_id, seen=seen, words=words, card=card,
                                conversation=conversation, by=by, language=language)
    resolved, not_ours = _answers(language)
    where = ""
    try:
        where = channel_destination(project) or name
    except Exception as exc:  # noqa: BLE001 — the project's own name is its panel room
        log.info("BEEVERFORGE_OPERATOR_NOTICE_CHANNEL_UNREAD project=%s (%s) — the notice goes "
                 "to the project's own room", name, str(exc)[:120])
        where = name
    payload = json.dumps({"id": notice_id, "conversation": conversation, "card": card,
                          "by": by, "language": language or "", "seen": seen,
                          "state": str(getattr(state, "kind", "") or ""),
                          "waiting_on": str(getattr(state, "waiting_on", "") or ""),
                          "rests_on": dict(rests_on or {})},
                         ensure_ascii=False)
    try:
        landed = messages.ask(name, text, token=token, approve=resolved, reject=not_ours,
                              channel=where, payload=payload)
    except Exception as exc:  # noqa: BLE001 — the log line above still holds it
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNFILED project=%s id=%s (%s) — the log line "
                    "holds it", name, notice_id, str(exc)[:160])
        landed = False
    if not landed:
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNFILED project=%s id=%s — the inbox did not "
                    "take it; the log line holds it", name, notice_id)
    _on_the_channel(project, where, text)
    return bool(landed)


def _answers(language) -> tuple[str, str]:
    from beeverforge.product.voice import operator_notice_answers

    return operator_notice_answers(language=language)


def _on_the_channel(project, where: str, text: str) -> None:
    """The notice on the project's channel when that channel is not the panel — whose channel is
    the inbox already."""
    try:
        from beeverforge.adapters.channel import build_channel
        from beeverforge.adapters.channel.panel import PanelChannel

        channel = build_channel(project)
        if isinstance(channel, PanelChannel) or not where:
            return
        if not channel.say(project=project, channel=where, text=text):
            log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNSAID project=%s — the channel did not take "
                        "it; the inbox and the log hold it", getattr(project, "name", "?"))
            return
        _wrote()
    except Exception as exc:  # noqa: BLE001 — the inbox and the log line hold it
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNSAID project=%s (%s) — the inbox and the log "
                    "hold it", getattr(project, "name", "?"), str(exc)[:160])


def _on_the_card(project, card: str, notice_id: str, seen: str, *, by: str, language) -> None:
    """A comment on the card, through its door's own port, saying the operators were told."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.product.voice import operator_notice_on_the_card

    try:
        Ports(project).comment(ref_label(card), operator_notice_on_the_card(
            notice_id, seen=seen, by=by, language=language))
    except Exception as exc:  # noqa: BLE001 — the inbox and the log hold it
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNCOMMENTED project=%s card=%s id=%s (%s)",
                    getattr(project, "name", "?"), card, notice_id, str(exc)[:160])
        return
    _wrote()


def _wrote() -> None:
    """A WRITE OF THE RUNNING TURN'S, when a turn raised the notice (#1016): a post on the
    project's channel, or a comment on the card, that landed — what a person can read whatever the
    turn says next, so a Stop heard after it never says that nothing was recorded. The inbox's row
    is counted by the messages' own door (`memory.messages.write`); the log line is no write."""
    from beeverforge.product import stop

    stop.wrote()


def unanswered(project) -> list[dict]:
    """The notices no operator has answered, oldest first — each one's record (`id`, `seen`, `card`,
    `conversation`, `by`) with its `token` and when it was raised (`at`). RAISES when the messages
    could not be read: unread is never "every notice was answered"."""
    from beeverforge.memory import messages

    found = []
    for ask in messages.pending(getattr(project, "name", "") or ""):
        if ask.token.startswith(TOKEN):
            try:
                record = json.loads(ask.payload or "{}")
            except ValueError:
                record = {}             # raised all the same: its token and its date stand
            record = record if isinstance(record, dict) else {}
            found.append({**record, "seen": record.get("seen") or _seen_in(ask.text),
                          "token": ask.token, "at": ask.ts, "id": id_of(ask.token)})
    return found


def _seen_in(text: str) -> str:
    """What was seen, out of the words the operators were sent — for a notice raised before its
    record kept it. `""` for a text that is not a notice as the operators read it: the rest of it
    carries somebody's own words, which are not the product's to read."""
    from beeverforge.product.voice import operator_notice_seen

    return operator_notice_seen(text)


# ── a notice raised on cards that have moved since ─────────────────────────────────────────────

#: A card the board holds closed.
CLOSED = "closed"


def named_cards(record: dict) -> list[str]:
    """The cards a notice is about or names, each as `canonical_ref` spells it: its own card first,
    then every card its text writes with `#` (or as a key). `[]` for none."""
    import re

    from beeverforge.contracts.refs import REF_AS_WRITTEN, canonical_ref

    found = [canonical_ref(record["card"])] if record.get("card") else []
    for match in re.findall(REF_AS_WRITTEN, str(record.get("seen") or "")):
        if not str(match).isdigit():
            found.append(canonical_ref(match))
    return list(dict.fromkeys(c for c in found if c))


def readings(tickets, cards) -> dict[str, dict]:
    """`{card: {"kind": "closed"|"open", "column": …, "at": …}}` for each of `cards` the board read
    `tickets` holds — the reading a notice keeps (`rests_on`) and is held against later."""
    from beeverforge.contracts.refs import canonical_ref

    by_ref = {canonical_ref(t.number): t for t in tickets or ()}
    return {c: {"kind": CLOSED if by_ref[c].state == CLOSED else "open",
                "column": str(by_ref[c].column or ""), "at": str(by_ref[c].updated_at or "")[:10]}
            for c in dict.fromkeys(canonical_ref(x) for x in cards or ()) if c in by_ref}


def said_state(reading: dict, *, language=None) -> str:
    """A reading in a clause: closed, or in its column, or open."""
    from beeverforge.product.blockers import _words

    words = _words(language)["notice"]
    if reading.get("kind") == CLOSED:
        return words["state_closed"]
    column = str(reading.get("column") or "")
    return words["state_in"].format(column=column) if column else words["state_open"]


@dataclass(frozen=True)
class Change:
    """One card a notice rested on, as it was read when raised and as the board reads it now."""

    card: str
    was: dict
    now: dict

    @property
    def over(self) -> bool:
        return self.now.get("kind") == CLOSED and self.was.get("kind") != CLOSED


def changes_since(record: dict, now: dict[str, dict]) -> list[Change]:
    """The cards the notice `record` rested on whose state the board no longer reads as it did:
    closed, or in another column. `[]` for a notice that kept no readings (`rests_on`), and for the
    cards the board does not hold."""
    kept = record.get("rests_on") if isinstance(record.get("rests_on"), dict) else {}
    return [Change(card, was, now[card]) for card, was in kept.items()
            if isinstance(was, dict) and card in now
            and (was.get("kind"), was.get("column")) != (now[card].get("kind"),
                                                         now[card].get("column"))]


def whole_cause(record: dict, moved: list[Change]) -> bool:
    """Whether the card state was the notice's WHOLE cause: the card the notice is ABOUT closed
    since it was raised. A card a notice only names is a side remark of it — its cause may be a
    rule or a fault the closed card has nothing to do with — and a notice about no card has no
    cause that is a card state to read: neither is ever withdrawn on a named card's state, which
    is shown beside it instead."""
    from beeverforge.contracts.refs import canonical_ref

    own = canonical_ref(record["card"]) if record.get("card") else ""
    return bool(own) and any(c.card == own and c.over for c in moved)


def what_changed(record: dict, moved: list[Change], *, language=None) -> str:
    """The clause that says what the notice rested on and what the board says now."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.product.blockers import _words

    words = _words(language)["notice"]
    return "; ".join(words["rested"].format(
        card=ref_label(c.card), was=said_state(c.was, language=language),
        now=said_state(c.now, language=language)) if whole_cause(record, moved)
        else words["was_now"].format(card=ref_label(c.card),
                                     was=said_state(c.was, language=language),
                                     now=said_state(c.now, language=language)) for c in moved)


def withdraw_what_moved(project, tickets, *, language=None, conversation: str = "") -> list[str]:
    """Take back each notice the product owner raised whose WHOLE cause the board now contradicts —
    the card it is about closed since it was raised (`whole_cause`): closed in the operators' inbox
    as withdrawn by the product owner, with the reason said on the card and to whoever was told. A
    notice whose cause only partly moved stays (`changes_since` is shown beside it wherever it is
    listed). Returns the lines for `conversation`, the one asking now; the notice of another
    conversation is told there. NEVER RAISES."""
    from beeverforge.memory import messages

    name = getattr(project, "name", "") or ""
    try:
        pending = [(a.token, json.loads(a.payload or "{}")) for a in messages.pending(name)
                   if a.token.startswith(TOKEN)]
    except Exception as exc:  # noqa: BLE001 — a notice left open costs the operators one look
        log.info("BEEVERFORGE_OPERATOR_NOTICE_UNREAD project=%s (%s) — whether one rested on a "
                 "card that moved is not known", name, str(exc)[:160])
        return []
    lines = []
    for token, record in pending:
        if not isinstance(record, dict) or record.get("by") != PRODUCT:
            continue
        moved = changes_since(record, readings(tickets, record.get("rests_on") or {}))
        if not moved or not whole_cause(record, moved):
            continue
        said = overtaken(project, token=token, record=record, language=language,
                         state=what_changed(record, moved, language=language))
        if not said:
            continue
        where = str(record.get("conversation") or "")
        if where and where != conversation:
            _told_there(project, token, where, said)
        else:
            lines.append(said)
    return lines


def _told_there(project, token: str, conversation: str, text: str) -> None:
    """The line of a withdrawal, said in the conversation the notice was raised in."""
    try:
        from beeverforge.product import door

        door.announce_now(project, id=f"{token}:{WITHDRAWN}", conversation=conversation, text=text)
    except Exception as exc:  # noqa: BLE001 — withdrawn all the same; only the telling is lost
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNTOLD project=%s token=%s (%s)",
                    getattr(project, "name", "?"), token, str(exc)[:160])


def overtaken_by_the_merge(project, *, conversation: str) -> list[tuple[str, dict]]:
    """`(token, record)` of each notice the product owner raised in `conversation` that is still
    open and whose card STOOD AT ITS MERGE when it was raised — the only ones a merge can make
    stale. Whether it merged is the caller's to read. `[]`, said in the log, when the inbox could
    not be read. NEVER RAISES."""
    from beeverforge.memory import messages

    name = getattr(project, "name", "") or ""
    found = []
    try:
        for ask in messages.pending(name):
            if not ask.token.startswith(TOKEN):
                continue
            record = json.loads(ask.payload or "{}")
            if (record.get("by") == PRODUCT and record.get("conversation") == conversation
                    and record.get("card")
                    and str(record.get("waiting_on") or "").endswith("merge")):
                found.append((ask.token, record))
    except Exception as exc:  # noqa: BLE001 — a notice left open costs the operators one look
        log.info("BEEVERFORGE_OPERATOR_NOTICE_UNREAD project=%s (%s) — whether one was overtaken "
                 "is not known", name, str(exc)[:160])
        return []
    return found


def overtaken(project, *, token: str, record: dict, state: str, language=None) -> str:
    """Take back the notice `token`, whose card moved past what it says: closed in the operators'
    inbox, said on the card, and the one line for the person — "" when the inbox did not take it,
    and the notice then stands. `state` is what the card is now, in a clause."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.memory import messages
    from beeverforge.product.voice import operators_notice_withdrawn

    name = getattr(project, "name", "") or ""
    notice_id, card = str(record.get("id") or id_of(token)), str(record.get("card") or "")
    try:
        if not messages.answer(name, token=token, answer=WITHDRAWN, by=PRODUCT):
            raise RuntimeError("the inbox did not take the answer")
    except Exception as exc:  # noqa: BLE001 — said in the log; the notice stands as it was
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_NOT_WITHDRAWN project=%s id=%s (%s)", name,
                    notice_id, str(exc)[:160])
        return ""
    log.warning("BEEVERFORGE_OPERATOR_NOTICE_WITHDRAWN project=%s id=%s card=%s — %s", name,
                notice_id, ref_label(card), state)
    said = operators_notice_withdrawn(notice_id, state=state, language=language)
    try:
        Ports(project).comment(ref_label(card), said)
        _wrote()
    except Exception as exc:  # noqa: BLE001 — the inbox holds it
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNCOMMENTED project=%s card=%s id=%s (%s)", name,
                    card, notice_id, str(exc)[:160])
    return said


def answered(project, *, token: str, answer: str, by: str = "") -> bool:
    """An operator answered the notice `token` in the inbox: the person hears it where the notice
    came from. Whether it was told. NEVER RAISES."""
    from beeverforge.memory import messages
    from beeverforge.product.voice import operators_answered

    name = getattr(project, "name", "") or ""
    if not str(token or "").startswith(TOKEN):
        return False
    try:
        row = next((m for m, _closed in messages.asked(name) if m.token == token), None)
        record = json.loads(row.payload or "{}") if row is not None else {}
    except Exception as exc:  # noqa: BLE001 — the answer is recorded; only the telling is lost
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNTOLD project=%s token=%s (%s)", name, token,
                    str(exc)[:160])
        return False
    if not record:
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNTOLD project=%s token=%s — no record of where "
                    "it came from", name, token)
        return False
    lang = record.get("language") or getattr(project, "language", None)
    text = operators_answered(str(record.get("id") or id_of(token)), resolved=answer == RESOLVED,
                              card=str(record.get("card") or ""), language=lang)
    conversation = str(record.get("conversation") or "")
    log.info("BEEVERFORGE_OPERATOR_NOTICE_ANSWERED project=%s id=%s answer=%s by=%s", name,
             record.get("id"), answer, by or "-")
    try:
        if record.get("by") == TECH_LEAD or not conversation:
            return messages.say(name, text, channel=conversation or name)
        from beeverforge.product import door

        return door.announce_now(project, id=f"{token}:{answer}", conversation=conversation,
                                 text=text)
    except Exception as exc:  # noqa: BLE001 — the answer is recorded; only the telling is lost
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNTOLD project=%s token=%s (%s)", name, token,
                    str(exc)[:160])
        return False


def _reset_for_tests() -> None:
    _FILED.clear()


__all__ = ["NOT_OURS", "PER_DAY", "PRODUCT", "RESOLVED", "TECH_LEAD", "TOKEN", "Notice",
           "WITHDRAWN", "answered", "id_of", "notify", "overtaken_by_the_merge", "token_of",
           "overtaken", "Change", "changes_since", "named_cards", "readings", "said_state",
           "what_changed", "whole_cause", "withdraw_what_moved"]
