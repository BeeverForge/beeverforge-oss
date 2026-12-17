"""What was last asked in a conversation — the one question a bare "yes" or "no" answers.

WHAT IT REPLACES. Every deterministic reader of an assent asked its own question of its own store,
in a fixed order, and the first that had something waiting took the word: a proposal staged under
the person's key, else the newest open "did it work?", else a draft that lapsed, else a proposal
that expired. None of them asked what had just been said in the conversation. On a deployment the
role asked "should #320 come off the queue until #310 and #315 are delivered?", the person said
"yes", and the platform answered in four seconds "I will consider it closed, then (requirement 21)":
an acceptance had been open for them since the morning, and the yes was recorded as its verdict
before the role saw the message.

ONE CONVERSATION HAS ONE "WHAT WAS LAST ASKED HERE" OF EACH PERSON: the newest line the role or
the platform said in it before the message — one that answered this person, or one that answered
nobody (the platform's question to whoever is there); in a room, a line that answered somebody
else asked them — and each records WHAT IT ASKED (`transcript.ASKS_MARK`):

    staged:<token>       a staged act's confirmation — the reply that carried its buttons
    acceptance:<subject> the platform asked whether a delivery, or a release, worked
    card                 the one question a card was held on (`cards.hold_question`)
    said                 anything else — the role's own words, its own question, a platform
                         announcement that asks nothing the platform settles

A bare assent or refusal settles ONLY what that line asked (`Reader.answers`). If it was the role's
own, the message goes to the role, with its question in the conversation it reads. An older waiting
question is settled when the person NAMES it — "it worked", the requirement's number — or when it is
asked again (the platform's reminder, a reopening). Every deterministic settler asks here: the
staged act's yes and no (and the needs-action answer and a gate's, which are staged acts), the
acceptance's verdict and its judge, a lapsed draft brought back by a yes, the expired-proposal
notice, a card's held question, and the decisions a reply closes.

WHEN THE RECORD CANNOT SAY — no line of the role's here, a line written before this existed, a store
that cannot be read — the settlers keep the order they had: that is how every conversation read
until now, and a record that is silent is not evidence that something else was asked.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

log = logging.getLogger("beeverforge.product.last_asked")

STAGED, ACCEPTANCE, CARD, SAID = "staged", "acceptance", "card", "said"
KINDS = (STAGED, ACCEPTANCE, CARD, SAID)

#: How many of a conversation's newest rows are read to find the role's last line before a
#: message: a room may hold several people's lines after it.
ROWS = 24


def mark(kind: str, ref: str = "") -> str:
    """What a line records it asked: `kind`, and `:ref` for the one question it asked."""
    if kind not in KINDS:
        raise ValueError(f"a line asks one of {KINDS}, not {kind!r}")
    ref = str(ref or "").strip()
    return f"{kind}:{ref}" if ref else kind


def staged(token: str) -> str:
    """The mark of a line that staged the act `token` — by a digest of it: what is compared is
    which proposal, never its key, which names a conversation and a person."""
    from hashlib import blake2b

    return mark(STAGED, blake2b(str(token or "").encode(), digest_size=8).hexdigest())


def staged_ref(token: str) -> str:
    """The `ref` a line that staged `token` records (`staged`)."""
    return staged(token).partition(":")[2]


@dataclass(frozen=True)
class Asked:
    """What the last line asked: its kind and the one question (`ref`), and the line's own words
    (`text`) — or nothing known."""

    kind: str = ""
    ref: str = ""
    at: str = ""
    text: str = ""

    @property
    def known(self) -> bool:
        return bool(self.kind)


UNKNOWN = Asked()


def parse(marked: str, *, at: str = "", text: str = "") -> Asked:
    """The `Asked` a recorded mark says; a mark this build does not know reads as nothing known."""
    kind, _, ref = str(marked or "").partition(":")
    return (Asked(kind=kind, ref=ref, at=at, text=text) if kind in KINDS
            else Asked(at=at, text=text))


def _moment(text: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(text or "").strip())
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _rows(project, thread: str) -> list[dict] | None:
    """The conversation's newest rows, or None — said in the log — when they cannot be read."""
    from beeverforge.memory import transcript

    if not str(thread or "").strip():
        return None
    try:
        return transcript.newest_rows(project, thread, limit=ROWS)
    except Exception as exc:  # noqa: BLE001 — nothing known keeps the order the settlers had
        log.warning("BEEVERFORGE_LAST_ASKED_UNREAD thread=%s (%s) — a yes or a no is read in "
                    "the order it always was", thread, str(exc)[:160])
        return None


def _lines(rows: list[dict], *, before: str):
    """`(when, row)` for every line of the role or the platform before `before`, with text."""
    cut = _moment(before)
    for row in rows:
        extra = row.get("extra") or {}
        if str(row.get("role", "")) == "person" or not str(extra.get("text", "")).strip():
            continue
        when = _moment(str(row.get("ts", "")))
        if when is None or (cut is not None and when >= cut):
            continue
        yield when, row


def _asked_of(rows: list[dict], *, before: str, speaker: str) -> Asked:
    from beeverforge.memory.transcript import ASKS_MARK

    theirs = {str((r.get("extra") or {}).get("id") or "") for r in rows
              if str(r.get("role", "")) == "person"
              and str((r.get("extra") or {}).get("actor") or "") == speaker} - {""}
    newest: tuple[datetime, dict] | None = None
    of_others = False
    for when, row in _lines(rows, before=before):
        answered = str((row.get("extra") or {}).get("in_reply_to") or "")
        if speaker and answered and answered not in theirs:
            of_others = True
            continue      # it answered somebody else: it asked them, not this person
        if newest is None or when >= newest[0]:
            newest = (when, row)
    if newest is None:
        # THE WINDOW IS FULL AND ITS ROLE LINES ALL ANSWERED OTHER PEOPLE: a busy room's newest
        # rows, and nothing in them asked THIS person — known (what they were asked is further
        # back), not "cannot say". Their yes is the role's to read; the old order would hand it
        # to whatever happened to be waiting. A window not full is the whole conversation, and a
        # record that says nothing of this person keeps the order it had.
        return Asked(kind=SAID) if (of_others and len(rows) >= ROWS) else UNKNOWN
    extra = newest[1].get("extra") or {}
    return parse(str(extra.get(ASKS_MARK) or ""), at=str(newest[1].get("ts", "")),
                 text=str(extra.get("text") or ""))


def of(project, thread: str, *, before: str = "", speaker: str = "") -> Asked:
    """What the newest line the role or the platform said in `thread`, before the moment `before`
    (the person's own line, recorded on arrival, and anything later are not it), asked — OF
    `speaker`, when one is named: in a room the role answers several people, and a line that
    answered somebody else's message asked them, not this person; a line that answers nobody (the
    platform's announcement, its question) asked whoever is there. NEVER RAISES: a record that
    cannot be read is said in the log and is nothing known."""
    rows = _rows(project, thread)
    return UNKNOWN if rows is None else _asked_of(rows, before=before, speaker=speaker)


class Reader:
    """What was last asked in one conversation before one message, read ONCE per message, by the
    first settler that asks (`answers`): the engine asks for every message that is not a staged
    yes, so every turn reads the conversation's newest rows — `ROWS` of them, or the whole
    conversation on a store that cannot read a window."""

    def __init__(self, project, thread: str, *, before: str = "", speaker: str = "") -> None:
        self.project, self.thread, self.before = project, thread, before
        self.speaker = speaker
        self._asked: Asked | None = None
        self._seen: list[dict] = []

    @property
    def asked(self) -> Asked:
        if self._asked is None:
            rows = _rows(self.project, self.thread)
            self._seen = rows or []
            self._asked = UNKNOWN if rows is None else _asked_of(rows, before=self.before,
                                                                 speaker=self.speaker)
        return self._asked

    def offered_since(self, ref: str) -> bool:
        """Whether the act `ref` was OFFERED — its buttons on a line, whoever that line answered —
        after the last line asked of this person: in a room the role offers one person's act, and
        somebody who may confirm it (a product admin, its requester) is asked it too. The caller
        says who may (`engine.settle`)."""
        asked = self.asked
        mark = f"{STAGED}:{ref}"
        from beeverforge.memory.transcript import ASKS_MARK

        offered = [when for when, row in _lines(getattr(self, "_seen", []), before=self.before)
                   if str((row.get("extra") or {}).get(ASKS_MARK) or "") == mark]
        if not offered:
            return False
        last = _moment(asked.at) if asked.known else None
        return last is None or max(offered) >= last

    def answers(self, kind: str, ref: str = "") -> bool:
        """Whether a bare yes or no here answers the `kind` question `ref` (any of the kind, for
        no `ref`): it is what was last asked — or the record cannot say."""
        asked = self.asked
        if not asked.known:
            return True
        if asked.kind != kind:
            return False
        return not ref or not asked.ref or asked.ref == str(ref)

    def the_roles_own(self) -> bool:
        """Whether the last line was the role's own words (where it asks its decisions) — or the
        record cannot say."""
        return not self.asked.known or self.asked.kind in (SAID, STAGED)


class _Unknown(Reader):
    """The reader of a caller that names no conversation: nothing known, the order as it was."""

    def __init__(self) -> None:
        super().__init__(None, "")
        self._asked = UNKNOWN


#: For a settler called with no reader — every caller before this, and a test that drives one
#: settler alone: the record cannot say, and the order is the one it always was.
NOTHING_KNOWN: Reader = _Unknown()


__all__ = ["ACCEPTANCE", "CARD", "KINDS", "NOTHING_KNOWN", "SAID", "STAGED", "UNKNOWN", "Asked",
           "Reader", "mark", "of", "parse", "staged", "staged_ref"]
