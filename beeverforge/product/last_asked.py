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
question is settled when the person NAMES it — "requirement 8 worked", and no more — or when it is
asked again (the platform's reminder, a reopening). Every deterministic settler asks here: the
staged act's yes and no (and the needs-action answer and a gate's, which are staged acts), the
acceptance's verdict and its judge, a lapsed draft brought back by a yes, the expired-proposal
notice, a card's held question, and the decisions a reply closes.

WHEN THE RECORD CANNOT SAY — no line of the role's here, a line written before this existed, a store
that cannot be read — the settlers keep the order they had: that is how every conversation read
until now, and a record that is silent is not evidence that something else was asked.

IN A ROOM A BARE YES IS TO WHAT WAS JUST SHOWN (`came_between`): whatever somebody else wrote there
since an act was shown to a person, and whatever was said to somebody else, may be what that
person's "yes" answers. Shown "close #1", a person answered a colleague's "are you coming to
lunch?", and the card was closed. No reading of what asks and what only tells decides it: each list
of words for a question missed some. The person is shown the act again and asked for the yes.

EXCEPT FOR THE ACCEPTANCE, WHERE A RECORD THAT WAS READ AND SAYS NOTHING OF THIS PERSON IS AN ANSWER
(`Reader.nothing_asked`): nobody asked them whether a delivery worked, here. The old order took the
newest delivery of the product, and an order that opened with a yes, in a room whose only line had
answered a colleague, closed one nobody there had spoken of. So did a verdict word in passing: "the
meeting worked well, thanks". Only a message that names a delivery and says how it went settles one
then.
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
    """What the last line asked: its kind and the one question (`ref`), the line's own words
    (`text`) and, for an event the platform told, its id (`events._event_id`) — or nothing
    known."""

    kind: str = ""
    ref: str = ""
    at: str = ""
    text: str = ""
    id: str = ""

    @property
    def known(self) -> bool:
        return bool(self.kind)


UNKNOWN = Asked()


def parse(marked: str, *, at: str = "", text: str = "", id: str = "") -> Asked:
    """The `Asked` a recorded mark says; a mark this build does not know reads as nothing known."""
    kind, _, ref = str(marked or "").partition(":")
    return (Asked(kind=kind, ref=ref, at=at, text=text, id=id) if kind in KINDS
            else Asked(at=at, text=text, id=id))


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
    from beeverforge.memory.transcript import unsaid

    cut = _moment(before)
    for row in rows:
        extra = row.get("extra") or {}
        # A STEP KEPT FOR THE SESSION ASKED NOBODY ANYTHING (#1292): a yes answers what was said
        if (str(row.get("role", "")) == "person" or unsaid(row)
                or not str(extra.get("text", "")).strip()):
            continue
        when = _moment(str(row.get("ts", "")))
        if when is None or (cut is not None and when >= cut):
            continue
        yield when, row


def asks_nothing(row: dict) -> bool:
    """Whether `row` is a line of the PLATFORM's that asks nobody anything ("#7 is in the product
    now"): it answers no message, it records that it asked nothing the platform settles, no
    question is in it, and it is none of the lines that put a change in front of a person to try."""
    from beeverforge.memory.transcript import ASKS_MARK
    from beeverforge.product.events import ASKS_TO_TRY

    extra = row.get("extra") or {}
    return (str(extra.get(ASKS_MARK) or "") == SAID and not extra.get("in_reply_to")
            and "?" not in str(extra.get("text") or "")
            and not str(extra.get("id") or "").startswith(tuple(f"{k}-" for k in ASKS_TO_TRY)))


def _asked_of(rows: list[dict], *, before: str, speaker: str, questions: bool = False) -> Asked:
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
        if questions and asks_nothing(row):
            continue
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
                 text=str(extra.get("text") or ""), id=str(extra.get("id") or ""))


def of(project, thread: str, *, before: str = "", speaker: str = "",
       questions: bool = False) -> Asked:
    """What the newest line the role or the platform said in `thread`, before the moment `before`
    (the person's own line, recorded on arrival, and anything later are not it), asked — OF
    `speaker`, when one is named: in a room the role answers several people, and a line that
    answered somebody else's message asked them, not this person; a line that answers nobody (the
    platform's announcement, its question) asked whoever is there. `questions` passes over the
    platform's lines that ask nothing (`asks_nothing`): for a session, whose showing is answered by
    the next yes whatever the platform told in between. NEVER RAISES: a record that cannot be read
    is said in the log and is nothing known."""
    rows = _rows(project, thread)
    return UNKNOWN if rows is None else _asked_of(rows, before=before, speaker=speaker,
                                                  questions=questions)


# ── in a room: what came between a showing and the yes to it ────────────────────────────────────

def _of(row: dict, key: str) -> str:
    return str((row.get("extra") or {}).get(key) or "")


def _a_plain_answer(row: dict | None, project) -> bool:
    """Whether a person's line is, whole, a plain yes or a plain no, by the one reader of a yes:
    one that came with a file says more."""
    from beeverforge.product import consent

    return row is not None and not (row.get("extra") or {}).get("attachments") and (
        consent.plain_yes(_of(row, "text"), project=project)
        or consent.plain_no(_of(row, "text"), project=project))


def _said(rows: list[dict], before: datetime | None):
    """`(when, row, whether a person wrote it, the person's line it is or answers)` for every line
    said here before `before`, oldest first."""
    from beeverforge.memory.transcript import unsaid

    wrote = {_of(r, "id"): r for r in rows if str(r.get("role", "")) == "person" and _of(r, "id")}
    for row in rows:
        when = _moment(str(row.get("ts", "")))
        if (when is None or unsaid(row) or not _of(row, "text").strip()
                or (before is not None and when >= before)):
            continue
        person = str(row.get("role", "")) == "person"
        yield when, row, person, row if person else wrote.get(_of(row, "in_reply_to"))


def _about_the_showing(row: dict, person: bool, behind: dict | None, *, ref: str, project) -> bool:
    """Whether a line somebody else wrote, or was told, is about the showing `ref` itself: their
    own plain yes or no, or the platform's fixed line that answers it, which carries the showing's
    mark ("that needs an admin's yes", `engine.Settled.asks`)."""
    from beeverforge.memory.transcript import ASKS_MARK

    return _a_plain_answer(behind, project) and (
        person or _of(row, ASKS_MARK) == f"{STAGED}:{ref}")


def came_between(rows: list[dict], *, project, speaker: str, ref: str, before: datetime | None,
                 since: datetime | None = None, asked_by: str = "") -> list[str]:
    """WHAT STANDS, IN A ROOM, BETWEEN THE LAST SHOWING OF `ref` AND WHAT `speaker` WROTE AT
    `before`: every line somebody else wrote, and every line the role or the platform said to
    somebody else, but for the two that are about that showing. `since` is a moment it is known to
    have been in front of them, for a record that does not hold the line. What was said to
    `speaker`, or to everybody, is read by the caller.

    A SHOWING IS SAID TO `speaker`, TO EVERYBODY, OR ONCE TO `asked_by`, who asked for the act and
    for whom `speaker` may say yes. Any other line about the act ("that needs an admin's yes", to a
    colleague's "yes, close #1") counts for nothing with the line it answers, and hides nothing that
    was said before."""
    from beeverforge.memory.transcript import ASKS_MARK

    between, shown = [], False
    for when, row, person, behind in _said(rows, before):
        who = _of(behind or {}, "actor")
        others = (person or bool(_of(row, "in_reply_to"))) and who != speaker
        if others and _about_the_showing(row, person, behind, ref=ref, project=project):
            continue
        if _of(row, ASKS_MARK) == f"{STAGED}:{ref}":
            a_showing = not others or (not shown and who in ("", asked_by))
            between = [] if a_showing else [one for one in between if one is not behind]
            shown = True
        elif others and (since is None or when > since):
            between.append(row)
    return [_of(row, "text") for row in between]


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
        self._read = False

    @property
    def asked(self) -> Asked:
        if self._asked is None:
            rows = _rows(self.project, self.thread)
            self._seen, self._read = rows or [], rows is not None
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

    def came_between(self, ref: str, *, asked_by: str = "") -> list[str]:
        """What stands between the last showing of the act `ref`, which `asked_by` asked for, and
        this message, in a room: a bare yes after any of it does nothing (`came_between`). Nothing
        does in a private conversation. A showing that is not in the window read is further back
        than all of it."""
        from beeverforge.product.conversation import is_private

        asked = self.asked
        if not self._read or not self.speaker or is_private(self.thread):
            return []
        # …and a record written before lines said what they asked: since the last one said to them
        since = None if asked.known else _moment(asked.at)
        return came_between(self._seen, project=self.project, speaker=self.speaker, ref=ref,
                            before=_moment(self.before), since=since, asked_by=asked_by)

    def answers(self, kind: str, ref: str = "") -> bool:
        """Whether a bare yes or no here answers the `kind` question `ref` (any of the kind, for
        no `ref`): it is what was last asked — or the record cannot say."""
        asked = self.asked
        if not asked.known:
            return True
        if asked.kind != kind:
            return False
        return not ref or not asked.ref or asked.ref == str(ref)

    @property
    def nothing_asked(self) -> bool:
        """Whether the record was read and NO line of the role or the platform here asked this
        person anything — for a settler whose record may not be closed on a guess, the acceptance's.

        `answers` KEEPS THE OLD ORDER WHEN THE RECORD SAYS NOTHING OF THIS PERSON, and for a
        delivery that order is the newest one of the product. In a room whose only line of the
        role's had answered a colleague, "yes, do what she asked" closed an old delivery as
        working; so did the first message of a new conversation, as not working. A record that
        could not be read, and a line written before lines said what they asked, are not this."""
        asked = self.asked
        return self._read and not asked.known and not asked.at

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
