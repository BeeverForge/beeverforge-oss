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
second worker finds it too) and in this process's bounded memory. AND THE INBOX IS NOT FLOODED:
past `PER_DAY` notices of one project in one day, the next ones are gathered, a line each, in one
notice (`_gather`), and none is held by the log line alone: the twenty-first stop of a bad day is
the one that keeps the factory standing.

WHAT A PERSON SAYS OF A MATTER ALREADY RAISED GOES UNDER ITS NOTICE (`under`), never to the log
alone. Seen in rehearsal: a person's approval and their two questions for the operators met a notice
already raised that day; the person read "already reported, you do not need to tell anyone", and
the operators read nothing. What could not go under it is said as that.

A NOTICE OVERTAKEN BY A MERGE IS WITHDRAWN (`overtaken_by_the_merge`, `withdraw`): raised while its
card stood at its merge, it says what was read before somebody merged it. The role reads the card
again before it raises one, and a later turn of the same conversation takes back the one whose
card is merged since, in the inbox, on the card and in one line to the person.

WHERE THE PROJECT'S TECH LEAD IS A SESSION, A TECHNICAL NOTICE IS ITS WORK BEFORE IT IS ANY
PERSON'S (#1294). It is kept (`messages.hold`), in no inbox and on no channel; the session is woken
by it (`for_the_tech_lead`), answers it with what it did (`settled`), or passes it on, and only then
does it become a person's, with what was tried (`to_people`). One about something that is no longer
stopped is taken back, whoever had it (`withdraw_what_is_over`). A notice the session raises itself
goes to the people at once: it tried already.

HOW THE PERSON HEARS BACK: an operator's answer in the inbox (`answered`) is told in the
conversation the notice came from, through the conversation's door — or, for the Tech Lead's,
in the project's messages where its thread lives.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import blake2b

from beeverforge.contracts.tech_lead import a_session_looks, is_a_session
from beeverforge.observability import limits
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.ops.notice")

#: The prefix of a notice's token in the project's messages: `notice:<day>:<digest>`.
TOKEN = "notice:"
#: Who raised it, which decides where its answer is told.
PRODUCT, TECH_LEAD = "product", "tech-lead"
#: …and the Tech Lead that is a session, which is told of notices and raises its own to people.
SESSION_LEAD = "techlead"
#: The two answers an operator gives in the inbox (`messages.answer`'s words).
RESOLVED, NOT_OURS = "approve", "reject"
#: …and the one the role gives its own notice, when the card moved past what it says.
WITHDRAWN = "withdrawn"
#: How a notice the Tech Lead's session had leaves it for a person.
PASSED_ON = "passed-on"
#: What a card was when a notice was raised about it (`card_state`'s kinds) for which a job that
#: works on it now says that the stop is over.
_STOPPED_THEN = frozenset({"parked", "ended", "left_unanswered", "not_started"})
#: THE KIND A RAISER DECLARES WHEN IT KNOWS IT (`notify(kind=…)`): the Tech Lead's own words
#: (`techlead.stops.KINDS`), spelled here so raising a notice never imports the Tech Lead; a guard
#: holds the two spellings equal. A notice whose raiser says none is read by the Tech Lead's rules.
INFORMATION, TECHNICAL, OUTSIDE, DEFECT = "information", "technical", "outside", "defect"
#: This many notices of one project reach the inbox one by one in one day; the next ones are
#: gathered. Not a setting: it is what a person answers one by one, and nothing is lost past it.
PER_DAY = 20
#: How many notices one gathering holds (each writes the whole of it again), and how many
#: gatherings a day has: past them all, a thousand notices in a day, the log line holds the rest.
GATHERED, GATHERINGS = 20, 50
#: The most characters of what the role saw, and of the person's words, a notice carries.
SEEN_CHARS = 1200
WORDS_CHARS = 1200

#: The most characters of the Tech Lead's report a notice carries.
REPORT_CHARS = 3000

#: At most this many things are added to one notice: each writes the whole notice again.
ADDITIONS = 20
#: A message of at least this many words that is already under a notice is the same message, however
#: the role words it the second time; a shorter one ("yes") may be said of two things.
SAME_MESSAGE_WORDS = 6
#: A notice as it is written to a person: `id_of`.
_NAMED = re.compile(r"\bN-[0-9a-f]{10}\b", re.IGNORECASE)

#: The notices this process filed, `token -> id`, so a repeat costs no read of the store.
_FILED: BoundedDict[str, str] = BoundedDict(512)
#: One filing at a time per project: the check and the write of one token are one step.
_LOCK = threading.Lock()


@dataclass(frozen=True)
class Notice:
    """What became of one notice. `id` is what the person and the operators call it; `again` is
    the same defect, already reported today; `bounded` a notice past `PER_DAY`, a line of the
    notice that gathers them, which `id` then names; `inbox` whether it is in the operators'
    inbox; `said` the one line for the person. `added` is whether what a person said of a notice
    already raised is under it now: True, False when it could not be put there, None when there was
    nothing new to add."""

    id: str
    token: str
    again: bool = False
    bounded: bool = False
    inbox: bool = False
    card: str = ""
    said: str = ""
    added: bool | None = None


def _clean(text: str, at_most: int) -> str:
    from beeverforge.product.model import scrub_credentials

    said = " ".join(str(text or "").split())
    return scrub_credentials(said)[:at_most]


def _clean_lines(text: str, at_most: int) -> str:
    """`_clean`, with the lines kept: a report is read as a list."""
    from beeverforge.product.model import scrub_credentials

    lines = (" ".join(line.split()) for line in str(text or "").splitlines())
    return scrub_credentials("\n".join(line for line in lines if line))[:at_most]


def _fold(text: str) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in text.casefold()).split())


def token_of(project_name: str, *, day: str, card: str, conversation: str, seen: str,
             matter: str = "") -> str:
    """The notice's identity: one per defect per day — the same card, or with no card the same
    words in the same conversation."""
    same = (f"card:{card}" + (f"|{_fold(matter)}" if matter else "") if card else
            f"said:{conversation}|{_fold(seen)}")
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
           state=None, rests_on: dict | None = None, kind: str = "", who: str = "",
           on_the_card: bool = True, matter: str = "", whole: bool = False) -> Notice:
    """Tell the factory's operators what a role saw and cannot fix. NEVER RAISES: the person's
    answer must not be lost to a notice that could not be written — and the log line is written
    first, whatever happens after it. `state` is the card's (`card_state.CardState`) as read for
    this notice, kept with it, and `rests_on` the state of every card it names as read now
    (`readings`), so that a notice whose cards moved is told apart from one that did not.

    ALREADY RAISED TODAY, what the person said (`words`, by `who`) goes under that notice
    (`under`), and `said` says whether it did. `on_the_card` is False for a raiser that said it on
    the card itself.

    EVERY NOTICE GETS A KIND WHEN IT IS RAISED (#1294): `kind` is the
    raiser's word when it knows it — `information`, `technical`, `outside`, `defect`
    (`techlead.stops.KINDS`) — and "" when it does not, which is a role's notice in its own words:
    the Tech Lead's rules read it then, and where none runs it is kept as `technical`, so that no
    notice is without one. On a project whose Tech Lead's loop is `on`, the kind
    decides where the notice goes (`_the_tech_leads_route`): a technical notice to the Tech Lead's
    loop and not to a person; one outside the factory's limits to a person WITH the loop's report;
    a defect of the factory to who maintains it, never to the project's people; information as
    before. Off — the default — and in shadow, every notice goes exactly as before, and in shadow
    the loop records on the card what it would have done."""
    from beeverforge.contracts.refs import canonical_ref, ref_label
    from beeverforge.product.voice import operators_told

    name = getattr(project, "name", "") or ""
    lang = language or getattr(project, "language", None)
    # `whole`: the Tech Lead's own words, which nothing cuts before a person reads them
    seen = _clean(seen, 10**6 if whole else SEEN_CHARS)
    words = _clean(words, WORDS_CHARS)
    card = canonical_ref(card) if card else _the_one_card_named(seen)
    day = (now or datetime.now(UTC)).date().isoformat()
    # `matter`: THE SESSION MEETS SEVERAL THINGS ON ONE CARD IN A DAY, and each is told
    token = token_of(name, day=day, card=card, conversation=conversation, seen=seen, matter=matter)
    notice_id = id_of(token)
    if _is_the_sessions_first(project, kind=kind, by=by):
        return _to_the_session(project, token, notice_id, seen=seen, words=words, card=card,
                               conversation=conversation, by=by, language=lang, state=state,
                               rests_on=rests_on, kind=kind, who=who)
    routed = _the_tech_leads_route(project, seen=seen, card=card, kind=kind,
                                   notice_id=notice_id, now=now)
    if routed is not None and routed.route in _NOT_A_PERSONS:
        return _not_to_a_person(project, routed, notice_id=notice_id, token=token, card=card,
                                seen=seen, by=by, language=lang)
    report = routed.report.said() if routed is not None and routed.report is not None else ""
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
                                  rests_on=rests_on, report=report,
                                  kind=(routed.kind if routed is not None else "") or kind
                                  or TECHNICAL)
            if inbox:
                _FILED[token] = notice_id
        elif again:
            _FILED[token] = _FILED.get(token, notice_id)
        else:
            gathering, again = _gather(project, day, notice_id, seen=seen, words=words, card=card,
                                       conversation=conversation, by=by, language=lang)
            inbox = bool(gathering)
            if inbox:
                _FILED[token] = gathering
            log.warning("BEEVERFORGE_OPERATOR_NOTICE_BOUND project=%s id=%s — %d notices reached "
                        "the inbox today; this one is %s", name, notice_id, PER_DAY,
                        f"a line of {gathering}" if inbox else "held by the line above alone")
            if not inbox:
                limits.reached("operators.notices", name, shown=len(today or ()),
                               of=len(today or ()) + 1, what="notices of the day")
        # THE ONE OPERATORS ANSWER IS THE ONE NAMED: a line of a gathering is told, added to and
        # answered by the gathering's own id
        notice_id = _FILED.get(token, notice_id)
    # THE CARD IS TOLD OF A NEW NOTICE whatever became of the inbox: it is another place operators
    # look, and the one the person can open
    if card and not again and on_the_card:
        _on_the_card(project, card, notice_id, seen, by=by, language=lang)
    if again and words:
        there = under(project, notice_id, words=seen, theirs=words, who=who,
                      conversation=conversation, language=lang)
        if there is not None:
            return there
    said = operators_told(notice_id, card=card, again=again, answers=inbox or again,
                          language=lang)
    return Notice(id=notice_id, token=token, again=again, bounded=bounded, inbox=inbox,
                  card=card, said=said)


def _gather(project, day: str, notice_id: str, *, seen: str, words: str, card: str,
            conversation: str, by: str, language: str | None) -> tuple[str, bool]:
    """`(the notice that holds this one as a line, whether it already did)` — `("", False)` when no
    inbox took it. THE CALLER HOLDS `_LOCK`. Each gathering is a notice like any other, answered
    once for every line of it: the conversations its lines came from all hear the answer (`also`).
    A gathering already answered, or full, is left as it is and the next one is opened."""
    from beeverforge.memory import messages
    from beeverforge.product.voice import operator_notice_line, operator_notices_gathered

    name = getattr(project, "name", "") or ""
    line = operator_notice_line(notice_id, seen=seen, words=words, card=card, language=language)
    try:
        for n in range(1, GATHERINGS + 1):
            token = token_of(name, day=day, card="", conversation="gathered", seen=str(n))

            def asked(token=token):
                return next(((m, closed) for m, closed in messages.asked(name)
                             if m.token == token), (None, None))

            if asked()[0] is None and not _to_the_inbox(
                    project, token, id_of(token), words="", card="", conversation=conversation,
                    seen=operator_notices_gathered(PER_DAY, language=language), by=by,
                    language=language):
                return "", False
            found, closed = asked()
            if found is None:
                return "", False
            record = _record_of(found)
            held = list(record.get("gathered") or [])
            if notice_id in held:
                return id_of(token), True
            if closed or len(held) >= GATHERED:
                continue
            also = dict(record.get("also") or {})
            if conversation and conversation != record.get("conversation"):
                also[conversation] = language or ""
            if messages.ask(name, f"{found.text}\n{line}", token=token, approve=found.approve,
                            reject=found.reject, channel=found.channel,
                            payload=json.dumps({**record, "gathered": [*held, notice_id],
                                                "also": also}, ensure_ascii=False)):
                _on_the_channel(project, found.channel, f"{id_of(token)}: {line}")
                return id_of(token), False
            return "", False
    except Exception as exc:  # noqa: BLE001 — the caller says that the log line holds it
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNFILED project=%s id=%s (%s) — it could not be "
                    "gathered", name, notice_id, str(exc)[:160])
    return "", False


def named(text: str) -> list[str]:
    """The notices `text` names by their id, as `id_of` spells them."""
    return list(dict.fromkeys("N-" + m[2:].lower() for m in _NAMED.findall(str(text or ""))))


def without_its_name(text: str) -> str:
    """`text` without the ids of the notices it names, and without what joined them to it."""
    return re.sub(r"\s+", " ", _NAMED.sub("", str(text or ""))).strip(" :;,.-–—")


def raised(project, *ids: str) -> list[dict]:
    """The notices named by `ids`, or every one when none is named, oldest first: each one's record
    with its `id`, its `token`, when it was raised (`at`), what the operators read (`text`) and
    whether it waits for their answer (`open`). RAISES when the messages could not be read: unread
    is never "nobody was told"."""
    from beeverforge.memory import messages

    wanted = {str(i).upper() for i in ids if i}
    name = getattr(project, "name", "") or ""
    rows = list(messages.asked(name))
    if is_a_session(project):
        # …AND THE ONES THE TECH LEAD'S SESSION HAS OR ANSWERED ITSELF, which no person was asked
        passed_on = {ask.token for ask, _closed in rows}
        rows = sorted([*rows, *((kept, closed) for kept, closed in messages.held(name)
                                if kept.token.startswith(TOKEN) and kept.token not in passed_on)],
                      key=lambda row: row[0].ts)
    return [{**_record_of(ask), "id": id_of(ask.token), "token": ask.token, "at": ask.ts,
             "text": ask.text, "open": closed is None}
            for ask, closed in rows
            if ask.token.startswith(TOKEN) and (not ids or id_of(ask.token).upper() in wanted)]


def about(project, *, ids=(), conversation: str = "", cards=(), requirements=(),
          matter: str = "") -> list[dict]:
    """The notices that can be about what somebody says, WHOEVER RAISED THEM AND WHEREVER
    (`raised`): named by `ids`, raised in `conversation`, about or naming one of `cards` or
    `requirements`, or, for one that names no card, about the same `matter` in words. The closest
    last: what names nothing of it but the words, then a card or a requirement, then this
    conversation's, then one named by its id. With nothing to tell them by — no card, no requirement
    and no id — every notice can be it. RAISES as `raised` does."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product.asked import _plausible, overlap, tokens
    from beeverforge.product.followup import requirements_named

    cards = {canonical_ref(c).upper() for c in cards}
    requirements, wanted = set(requirements), {str(i).upper() for i in ids}
    nothing_named = not (cards or requirements or wanted)
    found = []
    for one in raised(project):
        its = {c.upper() for c in named_cards(one)}
        near = (4 if one["id"].upper() in wanted
                else 3 if conversation and one.get("conversation") == conversation
                else 2 if cards & its or requirements & requirements_named(one["text"])
                else 1 if nothing_named or (not its and _plausible(
                    *overlap(tokens(matter), tokens(one.get("seen") or "")))) else 0)
        if near:
            found.append((near, one))
    return [one for _near, one in sorted(found, key=lambda x: x[0])]


def _record_of(ask) -> dict:
    try:
        record = json.loads(ask.payload or "{}")
    except ValueError:
        return {}                       # raised all the same: its token and its text stand
    return record if isinstance(record, dict) else {}


def under(project, notice_id: str, *, words: str, theirs: str, who: str = "",
          conversation: str = "", language: str | None = None) -> Notice | None:
    """What a person said of a matter already raised, put under its notice whichever role raised
    it, with the line that says what became of it — None when no notice was ever raised by that id,
    and nothing was done. NEVER RAISES: an inbox that could not be read or written took nothing,
    and that is what is said."""
    from beeverforge.product.voice import operators_not_added

    lang = language or getattr(project, "language", None)
    closed, token, card = False, "", ""
    try:
        known = raised(project, notice_id)
        if not known:
            return None
        token, card = known[-1]["token"], str(known[-1].get("card") or "")
        closed = not known[-1]["open"]
        there = None if closed else add_to(project, notice_id, words=words, theirs=theirs,
                                           who=who, by="", conversation=conversation,
                                           language=lang)
        if there is not None and there.inbox:
            return there
    except Exception as exc:  # noqa: BLE001 — said to the person and in the log, never raised
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNREAD project=%s id=%s (%s) — what the person "
                    "said of it was not added", getattr(project, "name", "?"), notice_id,
                    str(exc)[:160])
    log.warning("BEEVERFORGE_OPERATOR_NOTICE_NOT_ADDED project=%s id=%s closed=%s — the person is "
                "told so", getattr(project, "name", "?"), notice_id, closed)
    return Notice(id=notice_id, token=token, again=True, card=card, added=False,
                  said=operators_not_added(notice_id, closed=closed, language=lang))


def add_to(project, notice_id: str, *, words: str, theirs: str = "", who: str = "",
           by: str = PRODUCT, conversation: str = "", language: str | None = None
           ) -> Notice | None:
    """WHAT A PERSON ADDS TO A NOTICE ALREADY RAISED goes under it, never into a second one: the
    notice `notice_id`, raised by `by` and not answered yet, is asked again under its own token
    with `words` (and the person's own, `theirs`) beneath it. The inbox keeps the latest ask of a
    token (`messages.asked`), so the operators read one notice, whole, and answer it once.

    Seen in use: asked to add a person's approval and two questions to the notice the role had
    raised, the role could only say that it had no way to reach the operators but a new notice.

    None when no such notice is open: answered, withdrawn, or raised by another role (`by=""`
    takes one any role raised). RAISES when the messages could not be read: unread is never "there
    is no such notice".

    ONCE: a message already under it (a turn run again, the same words twice) adds nothing, told by
    a digest of it, since the notice's record is read into prompts and a person's words are not
    (`unanswered`). One at a time per process: what is added is the notice written whole again, and
    two at once would keep the last alone. At most `ADDITIONS`.

    WHERE THEY ASKED, THEY HEAR THE ANSWER: the line says "when they answer, I tell you here", so
    the `conversation` they wrote in is kept with the notice (`also`) and `answered` tells it too.
    Only the one the notice was raised in heard it."""
    from beeverforge.memory import messages
    from beeverforge.product.voice import operator_notice_added, operators_added, operators_told

    name = getattr(project, "name", "") or ""
    lang = language or getattr(project, "language", None)
    wanted = str(notice_id or "").strip().upper()
    added, said = _clean(words, WORDS_CHARS), _clean(theirs, WORDS_CHARS)
    line = operator_notice_added(words=added, who=who or "-", theirs=said, language=lang)
    with _LOCK:
        found = next((p for p in messages.pending(name)
                      if p.token.startswith(TOKEN) and id_of(p.token).upper() == wanted), None)
        kept = (_kept_for_the_session(name, wanted)
                if found is None and is_a_session(project) else None)
        found = found or kept
        if found is None:
            return None
        record = _record_of(found)
        if by and str(record.get("by") or PRODUCT) != by:
            return None
        ident, card = id_of(found.token), str(record.get("card") or "")
        before, heard = list(record.get("added") or []), list(record.get("heard") or [])
        also, mine = dict(record.get("also") or {}), _heard(said)
        told_here = not conversation or conversation in {record.get("conversation"), *also}
        if not told_here:
            also[conversation] = lang or ""
        if told_here and mine in heard and (added in before or added == record.get("seen")
                              or len(said.split()) >= SAME_MESSAGE_WORDS):
            return Notice(id=ident, token=found.token, again=True, inbox=True, card=card,
                          said=operators_told(ident, card=card, again=True, language=lang))
        payload = json.dumps({**record, "added": [*before, added], "also": also,
                              "heard": [*heard, *([mine] if mine else [])]}, ensure_ascii=False)
        landed = len(before) < ADDITIONS and (
            messages.hold(name, f"{found.text}\n{line}", token=found.token, channel=found.channel,
                          payload=payload) if kept is not None else
            messages.ask(name, f"{found.text}\n{line}", token=found.token, approve=found.approve,
                         reject=found.reject, channel=found.channel, payload=payload))
    log.warning("BEEVERFORGE_OPERATOR_NOTICE_ADDED project=%s id=%s landed=%s — added: %s", name,
                ident, bool(landed), added)
    if landed and kept is None:
        _on_the_channel(project, found.channel, f"{ident}: {line}")
    return Notice(id=ident, token=found.token, again=True, inbox=bool(landed), added=bool(landed),
                  card=card, said=operators_added(ident, answers=bool(landed), language=lang))


def _heard(theirs: str) -> str:
    """A person's message as a notice's record keeps it: a digest, never the words."""
    return blake2b(theirs.encode(), digest_size=8).hexdigest() if theirs else ""


def raised_in(project, conversation: str, *, by: str = PRODUCT) -> list[tuple[str, str]]:
    """`(its id, what it says)` of every notice `by` raised in `conversation` that nobody answered,
    oldest first, whoever has it. RAISES when the messages could not be read, like `add_to`."""
    from beeverforge.memory import messages

    found, name = [], getattr(project, "name", "") or ""
    kept = ([held for held, closed in messages.held(name) if closed is None]
            if is_a_session(project) else [])
    for one in [*messages.pending(name), *kept]:
        if not one.token.startswith(TOKEN):
            continue
        try:
            record = json.loads(one.payload or "{}")
        except ValueError:
            record = {}
        record = record if isinstance(record, dict) else {}
        if str(record.get("by") or PRODUCT) == by and conversation and str(
                record.get("conversation") or "") == conversation:
            found.append((id_of(one.token), _clean(str(record.get("seen") or one.text), 160)))
    return found


# ── the Tech Lead's loop decides where a notice goes (#1294) ─────────────────────────────────────

#: The routes that do not reach the project's people at all: the Tech Lead owns the stop, or it is
#: a defect of the factory for who maintains it. Read off `techlead.loop`'s own names.
_NOT_A_PERSONS = frozenset({"tech-lead", "maintainers"})


def _the_tech_leads_route(project, *, seen: str, card: str, kind: str, notice_id: str,
                          now: datetime | None = None):
    """The Tech Lead's loop on this notice (`techlead.loop.handle_stop`), or None when its switch on
    this project is off — the default, where nothing here is even imported. NEVER RAISES: a loop
    that failed routes the notice as before.

    THE PLAYS ACT THROUGH THE CATALOGUE only where the project turned the loop and the play on;
    in shadow the loop records what it would do and routes nothing differently."""
    from beeverforge.contracts import tech_lead as authority

    try:
        mode = authority.loop_mode(project)
        if mode == authority.OFF:
            return None
        from beeverforge.techlead import loop, stops

        stop = stops.Stop(project=getattr(project, "name", "") or "", card=card or "",
                          where=stops.NOTICE, note=seen,
                          kind=kind if kind in stops.KINDS else "", notice=notice_id)
        return loop.handle_stop(stop, project=project,
                                acts=loop.catalogue_acts() if mode == authority.ON else None,
                                withdraw=withdraw_for_the_tech_lead, now=now)
    except Exception as exc:  # noqa: BLE001 — the notice goes where it always went
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNROUTED project=%s id=%s (%s) — routed as "
                    "before", getattr(project, "name", "?"), notice_id, str(exc)[:160])
        return None


# ── the Tech Lead's session has it first (#1294) ────────────────────────────────────────────────

def _is_the_sessions_first(project, *, kind: str, by: str) -> bool:
    """Whether this notice is the session's before any person's: the project's Tech Lead is one, and
    the notice is technical, or its raiser declared no kind. Never one it raised itself, nor a
    defect of the factory, what somebody outside must do, or information: no hand of it mends
    those."""
    return kind in (TECHNICAL, "") and by != SESSION_LEAD and a_session_looks(project)


def _kept_for_the_session(name: str, notice_id: str):
    """The open notice `notice_id` the session has and no person was told of, or None. RAISES when
    the messages could not be read."""
    from beeverforge.memory import messages

    return next((kept for kept, closed in messages.held(name)
                 if closed is None and kept.token.startswith(TOKEN)
                 and id_of(kept.token).upper() == str(notice_id).upper()), None)


def _to_the_session(project, token: str, notice_id: str, *, seen: str, words: str, card: str,
                    conversation: str, by: str, language, state, rests_on, kind: str,
                    who: str) -> Notice:
    """KEPT FOR THE SESSION: no inbox, no channel, nothing on the card. The log line holds it for
    whoever runs the deployment, and the raiser is told in one line who has it. One already raised
    today, whoever has it, takes what the person said under it. One that could not be kept goes to
    the people as it always did: a notice is never lost for want of a place to keep it."""
    from beeverforge.memory import messages
    from beeverforge.product.voice import notice_to_the_tech_lead, operator_notice_text

    name = getattr(project, "name", "") or ""
    with _LOCK:
        try:
            again = any(one["token"] == token for one in raised(project, notice_id))
        except Exception as exc:  # noqa: BLE001 — raised as new: the log line below holds it
            log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNREAD project=%s (%s)", name, str(exc)[:160])
            again = False
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_TO_THE_TECH_LEAD project=%s role=%s id=%s card=%s "
                    "again=%s — seen: %s | their words: %s", name, by, notice_id, card or "-",
                    again, seen, words or "-")
        kept = again or messages.hold(
            name, operator_notice_text(notice_id, seen=seen, words=words, card=card,
                                       conversation=conversation, by=by, language=language),
            token=token, payload=_payload(notice_id, conversation=conversation, card=card, by=by,
                                          language=language, seen=seen, state=state,
                                          rests_on=rests_on, kind=kind or TECHNICAL, words=words))
    if not kept:
        inbox = _to_the_inbox(project, token, notice_id, seen=seen, words=words, card=card,
                              conversation=conversation, by=by, language=language, state=state,
                              rests_on=rests_on, kind=kind or TECHNICAL)
        from beeverforge.product.voice import operators_told

        return Notice(id=notice_id, token=token, inbox=inbox, card=card, said=operators_told(
            notice_id, card=card, again=False, answers=inbox, language=language))
    if words and again:
        there = under(project, notice_id, words=seen, theirs=words, who=who,
                      conversation=conversation, language=language)
        if there is not None:
            return there
    return Notice(id=notice_id, token=token, again=again, card=card,
                  said=notice_to_the_tech_lead(notice_id, card=card, language=language))


def for_the_tech_lead(project) -> list[dict]:
    """The open notices that are the session's to settle, oldest first: each one's record with its
    `id`, its `token`, when it was raised (`at`) and `first`, whether no person was told of it. The
    ones people were told of before are its work too, when they are technical or their raiser
    declared no kind; never one it raised itself. RAISES as `unanswered` does."""
    from beeverforge.memory import messages

    name = getattr(project, "name", "") or ""
    mine = [{**_record_of(kept), "id": id_of(kept.token), "token": kept.token, "at": kept.ts,
             "first": True}
            for kept, closed in messages.held(name)
            if closed is None and kept.token.startswith(TOKEN)]
    theirs = [{**one, "first": False} for one in unanswered(project)
              if str(one.get("kind") or "") in (TECHNICAL, "") and one.get("by") != SESSION_LEAD]
    return sorted([*mine, *theirs], key=lambda one: str(one["at"]))


def _of_the_session(project, notice_id: str) -> dict | None:
    wanted = str(notice_id or "").strip().upper()
    return next((one for one in for_the_tech_lead(project) if one["id"].upper() == wanted), None)


def settled(project, notice_id: str, *, done: str) -> dict | None:
    """The session settled the notice: closed, whoever had it, and whoever raised it is told what
    was `done`, where they raised it. Its record, or None when no such notice is open. RAISES when
    the messages could not be read or did not take it: never said as settled when it was not."""
    from beeverforge.memory import messages
    from beeverforge.product.voice import notice_settled_by_the_tech_lead

    one = _of_the_session(project, notice_id)
    if one is None:
        return None
    name, lang = getattr(project, "name", "") or "", one.get("language") or getattr(
        project, "language", None)
    close = messages.release if one["first"] else messages.answer
    if not close(name, token=one["token"], answer=RESOLVED, by=SESSION_LEAD):
        raise RuntimeError("the messages did not take the answer")
    log.warning("BEEVERFORGE_OPERATOR_NOTICE_SETTLED project=%s id=%s by the Tech Lead: %s", name,
                one["id"], _clean(done, SEEN_CHARS))
    _told_where_it_was_raised(project, one, RESOLVED, lambda spoken: (
        notice_settled_by_the_tech_lead(one["id"], card=str(one.get("card") or ""),
                                        done=_clean(done, SEEN_CHARS), language=spoken)), lang)
    return one


def to_people(project, notice_id: str, *, tried: str) -> dict | None:
    """The session could not settle the notice: IT BECOMES A PERSON'S NOW, whole, with what was
    `tried` under it: in the inbox, on the channel and on the card, as a notice always went. One
    people had already gets what was tried, and they are not told a second time. Its record, or None
    when no such notice is open. RAISES as `settled` does."""
    from beeverforge.memory import messages

    one = _of_the_session(project, notice_id)
    if one is None:
        return None
    name, lang = getattr(project, "name", "") or "", one.get("language") or getattr(
        project, "language", None)
    if not one["first"]:
        if not str(tried).strip():
            return one          # they have it, and there is nothing to add
        add_to(project, one["id"], words=tried, by="", who=SESSION_LEAD, language=lang)
        return one
    report = _clean_lines(tried, REPORT_CHARS)
    if not _to_the_inbox(project, one["token"], one["id"], seen=str(one.get("seen") or ""),
                         words="", card=str(one.get("card") or ""),
                         conversation=str(one.get("conversation") or ""),
                         by=str(one.get("by") or PRODUCT), language=lang,
                         rests_on=one.get("rests_on"), report=report, kind=TECHNICAL,
                         also=dict(one.get("also") or {})):
        raise RuntimeError("the operators' inbox did not take it")
    messages.release(name, token=one["token"], answer=PASSED_ON, by=SESSION_LEAD)
    if one.get("card"):
        _on_the_card(project, str(one["card"]), one["id"], str(one.get("seen") or ""),
                     by=str(one.get("by") or PRODUCT), language=lang)
    return one


def back_to_people(project) -> int:
    """EVERY NOTICE THE SESSION STILL HAS, GIVEN TO THE PEOPLE: for a project whose Tech Lead is a
    session no more, where nobody would read them again. How many. NEVER RAISES."""
    given = 0
    try:
        for one in for_the_tech_lead(project):
            if one["first"] and to_people(project, one["id"], tried="") is not None:
                given += 1
    except Exception as exc:  # noqa: BLE001 — asked again at the next round
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_NOT_GIVEN_BACK project=%s (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
    return given


def over(record: dict, *, closed: bool, job: dict | None) -> bool:
    """Whether what a notice was raised about is no longer stopped: its card is `closed`, or the
    card's live `job` works on it, and it either began after the notice was raised or was stopped
    when it was (`state`, as the raiser read it). A notice about no card is never over by a card's
    state, and a doubt leaves it open."""
    if not record.get("card"):
        return False
    if closed:
        return True
    if not job or job.get("status") != "running":
        return False
    action = job.get("action") if isinstance(job.get("action"), dict) else {}
    if action and not action.get("working"):
        return False
    return (str(job.get("start_time") or "") > str(record.get("at") or "~")
            or record.get("state") in _STOPPED_THEN)


def withdraw_what_is_over(project, jobs, cards) -> list[str]:
    """Take back each technical notice about something that is no longer stopped (`over`), whoever
    has it, and tell where it was raised. `jobs` are the project's rows and `cards` the board's, as
    the look that asks this read them. The ids taken back. NEVER RAISES."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product.blockers import _words

    try:
        rows = for_the_tech_lead(project)
    except Exception as exc:  # noqa: BLE001 — a notice left open costs one look
        log.info("BEEVERFORGE_OPERATOR_NOTICE_UNREAD project=%s (%s)",
                 getattr(project, "name", "?"), str(exc)[:160])
        return []
    by_card = {canonical_ref(c.number): c for c in cards or ()}
    live = {canonical_ref(str(j.get("issue"))): j for j in jobs or ()
            if j.get("status") == "running"}
    gone = []
    for one in rows:
        card = canonical_ref(one["card"]) if one.get("card") else ""
        closed = str(getattr(by_card.get(card), "state", "") or "") == CLOSED
        if not over(one, closed=closed, job=live.get(card)):
            continue
        lang = one.get("language") or getattr(project, "language", None)
        words = _words(lang)["notice"]
        state = words["over_closed"] if closed else words["over_moves"]
        if one["first"]:
            from beeverforge.memory import messages
            from beeverforge.product.voice import operators_notice_withdrawn

            if not messages.release(getattr(project, "name", "") or "", token=one["token"],
                                    answer=WITHDRAWN, by=SESSION_LEAD):
                continue
            _told_where_it_was_raised(
                project, one, WITHDRAWN, lambda spoken, one=one, state=state:
                operators_notice_withdrawn(one["id"], state=state, language=spoken), lang)
        else:
            said = overtaken(project, token=one["token"], record=one, state=state, language=lang,
                             by=TECH_LEAD)
            if not said:
                continue
            if where := str(one.get("conversation") or ""):
                _told_there(project, one["token"], where, said)
        gone.append(one["id"])
    return gone


def _told_where_it_was_raised(project, one: dict, how: str, text, language) -> None:
    """What became of a notice of the session's, in the conversation it was raised in and in each
    that added to it. NEVER RAISES."""
    from beeverforge.product import door

    if where := str(one.get("conversation") or ""):
        try:
            door.announce_now(project, id=f"{one['token']}:{how}", conversation=where,
                              text=text(language))
        except Exception as exc:  # noqa: BLE001 — settled all the same; only the telling is lost
            log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNTOLD project=%s token=%s (%s)",
                        getattr(project, "name", "?"), one["token"], str(exc)[:160])
    _told_who_added(project, one["token"], one, how, text)


def _not_to_a_person(project, routed, *, notice_id: str, token: str, card: str, seen: str,
                     by: str, language) -> Notice:
    """A notice the loop kept from the project's people: the Tech Lead took it, or it is a defect
    of the factory. NOTHING lands in their inbox or on their card; the log line holds it for the
    operators of the deployment, with the report, and the raiser gets one line saying where it
    went — never "I told the operators", which is the sentence that made a business person the
    operator of every technical stop."""
    from beeverforge.product.voice import notice_to_maintainers, notice_to_the_tech_lead

    name = getattr(project, "name", "") or ""
    report = routed.report.said() if routed.report is not None else ""
    if routed.route == "maintainers":
        log.warning("BEEVERFORGE_FACTORY_DEFECT project=%s id=%s card=%s — %s | report: %s", name,
                    notice_id, card or "-", seen, " / ".join(report.splitlines())[:REPORT_CHARS])
        said = notice_to_maintainers(notice_id, card=card, language=language)
    else:
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_TO_THE_TECH_LEAD project=%s id=%s card=%s play=%s "
                    "result=%s — %s", name, notice_id, card or "-", routed.play or "-",
                    routed.result or "-", seen)
        said = notice_to_the_tech_lead(notice_id, card=card, language=language)
    return Notice(id=notice_id, token=token, card=card, said=said)


def withdraw_for_the_tech_lead(stop, why: str) -> bool:
    """Take back the open notice `stop.notice` (an id, `N-…`) because the Tech Lead's loop read its
    stop again and it is over — closed in the operators' inbox as withdrawn BY THE TECH LEAD, and
    said on the card. Whether it was taken back. NEVER RAISES."""
    from beeverforge.memory import messages

    name = str(getattr(stop, "project", "") or "")
    wanted = str(getattr(stop, "notice", "") or "")
    if not name or not wanted:
        return False
    try:
        token, record = next(((a.token, json.loads(a.payload or "{}"))
                              for a in messages.pending(name)
                              if a.token.startswith(TOKEN) and id_of(a.token) == wanted),
                             ("", {}))
    except Exception as exc:  # noqa: BLE001 — the notice stands; said in the log
        log.info("BEEVERFORGE_OPERATOR_NOTICE_UNREAD project=%s (%s)", name, str(exc)[:160])
        return False
    if not token:
        return False
    from beeverforge.registry import ProjectRegistry

    try:
        project = ProjectRegistry().get(name)
    except Exception as exc:  # noqa: BLE001 — a project the registry lost keeps its notice; said
        log.info("BEEVERFORGE_OPERATOR_NOTICE_NO_PROJECT project=%s (%s)", name, str(exc)[:160])
        return False
    return bool(overtaken(project, token=token, record=record if isinstance(record, dict) else {},
                          state=why, language=getattr(project, "language", None),
                          by=TECH_LEAD))


def _to_the_inbox(project, token: str, notice_id: str, *, seen: str, words: str, card: str,
                  conversation: str, by: str, language, state=None,
                  rests_on: dict | None = None, report: str = "", kind: str = "",
                  also: dict | None = None) -> bool:
    """The notice as an open question in the project's messages — and on its channel, when that is
    not the panel. Whether the inbox has it. `report` is the Tech Lead's (`techlead/loop.py`), when
    its loop routed the notice to a person: what stopped, the evidence, what was tried, who acts
    and what they do — kept whole, line by line, under the notice's own text."""
    from beeverforge.adapters.channel.registry import channel_destination
    from beeverforge.memory import messages
    from beeverforge.product.voice import operator_notice_report, operator_notice_text

    name = getattr(project, "name", "") or ""
    text = operator_notice_text(notice_id, seen=seen, words=words, card=card,
                                conversation=conversation, by=_role(by), language=language)
    if report:
        text = f"{text}\n{operator_notice_report(report[:REPORT_CHARS], language=language)}"
    resolved, not_ours = _answers(language)
    where = ""
    try:
        where = channel_destination(project) or name
    except Exception as exc:  # noqa: BLE001 — the project's own name is its panel room
        log.info("BEEVERFORGE_OPERATOR_NOTICE_CHANNEL_UNREAD project=%s (%s) — the notice goes "
                 "to the project's own room", name, str(exc)[:120])
        where = name
    payload = _payload(notice_id, conversation=conversation, card=card, by=by, language=language,
                       seen=seen, state=state, rests_on=rests_on, kind=kind, words=words,
                       report=report[:REPORT_CHARS], **({"also": also} if also else {}))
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


def _payload(notice_id: str, *, conversation: str, card: str, by: str, language, seen: str, state,
             rests_on: dict | None, kind: str, words: str, **more) -> str:
    """A notice's own record, as its message carries it."""
    return json.dumps({"id": notice_id, "conversation": conversation, "card": card, "by": by,
                       "language": language or "", "seen": seen,
                       "state": str(getattr(state, "kind", "") or ""),
                       "waiting_on": str(getattr(state, "waiting_on", "") or ""),
                       "rests_on": dict(rests_on or {}), "kind": kind or "",
                       "heard": [_heard(words)] if words else [], "report": "", **more},
                      ensure_ascii=False)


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


def _role(by: str) -> str:
    """The role a person reads as the raiser: the Tech Lead is one, whichever form it has."""
    return TECH_LEAD if by == SESSION_LEAD else by


def _on_the_card(project, card: str, notice_id: str, seen: str, *, by: str, language) -> None:
    """A comment on the card, through its door's own port, saying the operators were told."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.product.voice import operator_notice_on_the_card

    try:
        Ports(project).comment(ref_label(card), operator_notice_on_the_card(
            notice_id, seen=seen, by=_role(by), language=language))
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


def overtaken(project, *, token: str, record: dict, state: str, language=None,
              by: str = PRODUCT) -> str:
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
        if not messages.answer(name, token=token, answer=WITHDRAWN, by=by):
            raise RuntimeError("the inbox did not take the answer")
    except Exception as exc:  # noqa: BLE001 — said in the log; the notice stands as it was
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_NOT_WITHDRAWN project=%s id=%s (%s)", name,
                    notice_id, str(exc)[:160])
        return ""
    log.warning("BEEVERFORGE_OPERATOR_NOTICE_WITHDRAWN project=%s id=%s card=%s — %s", name,
                notice_id, ref_label(card), state)
    said = operators_notice_withdrawn(notice_id, state=state, language=language)
    _told_who_added(project, token, record, WITHDRAWN,
                    lambda spoken: operators_notice_withdrawn(notice_id, state=state,
                                                              language=spoken))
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

    def text(language) -> str:
        return operators_answered(str(record.get("id") or id_of(token)),
                                  resolved=answer == RESOLVED, card=str(record.get("card") or ""),
                                  language=language)

    conversation = str(record.get("conversation") or "")
    log.info("BEEVERFORGE_OPERATOR_NOTICE_ANSWERED project=%s id=%s answer=%s by=%s", name,
             record.get("id"), answer, by or "-")
    _told_who_added(project, token, record, answer, text)
    try:
        if record.get("by") == TECH_LEAD or not conversation:
            return messages.say(name, text(lang), channel=conversation or name)
        from beeverforge.product import door

        return door.announce_now(project, id=f"{token}:{answer}", conversation=conversation,
                                 text=text(lang))
    except Exception as exc:  # noqa: BLE001 — the answer is recorded; only the telling is lost
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNTOLD project=%s token=%s (%s)", name, token,
                    str(exc)[:160])
        return False


def _told_who_added(project, token: str, record: dict, how: str, text) -> None:
    """What became of the notice, told in each other conversation somebody added to it from
    (`add_to`), in its language (`text`). NEVER RAISES: one that could not be told is in the log and
    costs the others nothing."""
    from beeverforge.product import door

    for n, (where, language) in enumerate(dict(record.get("also") or {}).items(), start=1):
        try:
            door.announce_now(project, id=f"{token}:{how}:{n}", conversation=where,
                              text=text(language or None))
        except Exception as exc:  # noqa: BLE001 — see the docstring
            log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNTOLD project=%s token=%s (%s)",
                        getattr(project, "name", "?"), token, str(exc)[:160])


def _reset_for_tests() -> None:
    _FILED.clear()


__all__ = ["ADDITIONS", "Change", "DEFECT", "INFORMATION", "NOT_OURS", "Notice", "OUTSIDE",
           "PASSED_ON", "PER_DAY", "PRODUCT", "RESOLVED", "SESSION_LEAD", "TECHNICAL", "TECH_LEAD",
           "TOKEN", "WITHDRAWN", "about", "add_to", "answered", "back_to_people", "changes_since",
           "for_the_tech_lead", "id_of", "named", "named_cards", "notify", "over", "overtaken",
           "overtaken_by_the_merge", "raised", "readings", "said_state", "settled", "to_people",
           "token_of", "under", "what_changed", "whole_cause", "withdraw_for_the_tech_lead",
           "withdraw_what_is_over", "withdraw_what_moved", "without_its_name"]
