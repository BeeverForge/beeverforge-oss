"""WHO ASKED EACH CHANGE OF A CARD, WHAT IT SAID BEFORE AND WHAT IT SAYS NOW.

SEEN IN USE (the twelfth hard conversation, 2026-12-23). Two people changed different things on one
card in the same minute, and both changes were on it. The note each left said only "Corrected for a
change asked on its requirement", so the product role, telling one of them, found on the card a
change this person had not asked for, called it a mistake and offered to undo it. They said yes:
what the other had asked, and had been told was done, was gone, and nobody told them. Four cards of
six. Of two opposite orders the later one stood, and neither person heard of the other.

Each change of a card's text is one row beside the card, with the person and the conversation it was
asked in and the lines it took off and put on, part by part, as the builder reads them. From it:

  the card's note             who asked, what it said before, what it says now (`note`)
  the notice of an order      the same, and what else was changed on it (`with_what_changed`)
  whoever asked what is gone  is told that a later request changed it (`tell_whose_went`)
  a question open about it    shows what was changed on the card since (`since`)
  a question put about it     is told with what was changed on it lately (`lately`)

FACTS, AND NOTHING ELSE: which lines came and went is compared as they are written, and what they
mean, and what to say of them, is the role's. A NAME IS ON THE CARD, where a correction has always
said who asked for it, and in no message: what comes from another conversation is told as somebody
else's (ADR-0051 D9)."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from beeverforge.contracts.refs import canonical_ref, ref_label

log = logging.getLogger("beeverforge.roles")

ROWS = "changes.jsonl"
#: Whose change a row is: of an order somebody gave the product role, of the Tech Lead by itself, or
#: made on the card's own page or board, by no role.
ORDER, LEAD, BOARD = "order", "tech lead", "board"
#: The most of a change told to a role: whole lines, and how many more the card has.
TOLD = 900
#: How far back somebody else's change is news for whoever reads the notice of their own.
RECENT = timedelta(days=1)

_NOTE = {
    "en": {"asked": "Corrected at the request of {by}.", "change": "Corrected for a change asked "
           "on its requirement.", "gone": "It said before:", "new": "It says now:",
           "at": "Asked at {at} UTC.", "repository": "Repository: {name}"},
    "pt": {"asked": "Corrigido a pedido de {by}.", "change": "Corrigido por uma mudança pedida no "
           "requisito dele.", "gone": "Antes dizia:", "new": "Agora diz:",
           "at": "Pedido às {at} UTC.", "repository": "Repositório: {name}"},
}


def _file(project, ref: str):
    from beeverforge.roles import places

    return places.shelf(project) / "cards" / canonical_ref(ref).lstrip("#") / ROWS


def _rows(project, ref: str) -> list[dict]:
    from beeverforge.roles.desk import _rows

    return [r for r in _rows(_file(project, ref)) if _FIELDS <= r.keys()]


_FIELDS = {"at", "id", "by", "whose", "conversation", "gone", "new", "says"}


def _lines(card) -> dict[str, list[str]]:
    from beeverforge.product.module import HOW_PROVEN, parts_read

    read = {"the title": str(card.title or ""), **parts_read(str(card.body or ""))}
    return {part: [" ".join(line.split()) for line in text.splitlines() if line.strip()]
            for part, text in read.items() if part != HOW_PROVEN}


def _apart(before: dict, after: dict) -> tuple[dict, dict]:
    """The lines of `before` that `after` has not, part by part, and the other way round."""
    return tuple({part: only for part, said in one.items()
                  if (only := [x for x in said if x not in other.get(part, ())])}
                 for one, other in ((before, after), (after, before)))


def keep(desk, ref: str, was, now, asked: dict | None = None) -> None:
    """The card `was` and is `now`: one row, for whoever `asked` (an order), or the Tech Lead's own.
    What was changed on it by no role since the last row (its page, the board) is a row before it,
    so that nothing is told as standing that somebody took off by hand. NEVER RAISES: the card is
    written."""
    from beeverforge.roles.desk import _append

    try:
        path, before, after = _file(desk.project, ref), _lines(was), _lines(now)
        at, last = datetime.now(UTC).isoformat(), (_rows(desk.project, ref) or [None])[-1]
        # a part a row written before it was read never said is not a change made by hand
        if last is not None and any(gone_new := _apart({**before, **last["says"]}, before)):
            _append(path, {"at": at, "id": "", "by": "", "whose": BOARD, "conversation": "",
                           "gone": gone_new[0], "new": gone_new[1], "says": before})
        gone, new = _apart(before, after)
        if gone or new:
            who = asked or {}
            _append(path, {
                "at": at, "id": str(who.get("id") or desk.turn),
                "by": str(who.get("actor") or who.get("by") or ""),
                "whose": ORDER if asked else LEAD,
                "conversation": str(who.get("asked_in") or ""),
                "asked_at": str(who.get("asked_at") or ""),
                "gone": gone, "new": new, "says": after})
    except Exception as exc:  # noqa: BLE001 — written, and what it said before is not known
        log.warning("BEEVERFORGE_CARD_CHANGE_NOT_KEPT card=%s (%s)", ref, str(exc)[:160])


#: One line of a card, with the part it is in.
Line = tuple[str, str]


def _net(rows: list[dict]) -> tuple[list[Line], list[Line]]:
    """What `rows`, one after another, took off and put on, in all: a line one of them put on and a
    later one took off is neither."""
    gone, new = [], []
    for row in rows:
        for said, here, there in ((row["gone"], gone, new), (row["new"], new, gone)):
            for one in ((part, line) for part, lines in said.items() for line in lines):
                (there.remove if one in there else here.append)(one)
    return gone, new


def _as_it_is_now(project, ref: str) -> set[Line]:
    """The lines of the card as it is AT THIS MOMENT. What is told of a change is judged against
    them and never from the rows alone: an order writes a card twice, whoever asked first asks
    again, somebody edits it by hand, and a person was told that their text was gone with the card
    in front of them saying it. A card that cannot be read is as its last row left it, and so is one
    read exactly as it was before a row of this same minute: a board may answer late what was just
    written.

    NOT UNDER THE WATCH OF THE WRITES: a read that failed there files a card saying that a write
    did, on the project's own board, and this is asked with a person's every message."""
    from types import SimpleNamespace

    from beeverforge.product.module import ProductModule

    last = _rows(project, ref)[-1]
    try:
        card = ProductModule(project, via="api").read_unwatched(canonical_ref(ref).lstrip("#"))
        said = _flat(_lines(SimpleNamespace(title=card.title,
                                            body=getattr(card, "raw", "") or "")))
        gone, new = _net([last])
        late = said == _flat(last["says"]).difference(new).union(gone) and (
            datetime.now(UTC) - datetime.fromisoformat(last["at"])) < JUST_WRITTEN
    except Exception as exc:  # noqa: BLE001
        log.warning("BEEVERFORGE_CARD_NOT_READ_AS_IT_IS card=%s (%s)", ref, str(exc)[:160])
        late = True
    return _flat(last["says"]) if late else said


#: How long a board may go on answering what a card said before it was written.
JUST_WRITTEN = timedelta(minutes=1)


def _flat(said: dict[str, list[str]]) -> set[Line]:
    return {(part, line) for part, lines in said.items() for line in lines}


def _said(lines: list[Line]) -> str:
    texts = [line for _part, line in lines]
    shown = texts[:1]
    for line in texts[1:]:
        if sum(map(len, shown)) + len(line) > TOLD:
            break
        shown.append(line)
    more = len(texts) - len(shown)
    return ("; ".join(f"“{line}”" for line in shown)
            + (f"; and {more} more, on the card" if more else "")) or "nothing in its place"


def _told(gone: list[Line], new: list[Line]) -> str:
    return " ".join(x for x in (f"It said: {_said(gone)}." if gone else "",
                                f"It says now: {_said(new)}." if new or gone else "") if x)


def _words(project) -> dict[str, str]:
    language = str(getattr(project, "language", "") or "en").lower()
    return _NOTE["pt" if language.startswith("pt") else "en"]


def before_and_now(project, ref: str, order: str) -> str:
    """The lines that the correction `order` took off the card and put on it, for its note. NEVER
    RAISES: the card is written, and a note that says less is still its note."""
    from beeverforge.product.module import REPOSITORY

    try:
        lines = _net([r for r in _rows(project, ref) if r["id"] == order])
        words = _words(project)
        return "".join(f"\n\n{words[what]}\n\n" + "\n".join(
            "- " + (words["repository"].format(name=x) if part == REPOSITORY else x)
            for part, x in said)
            for what, said in zip(("gone", "new"), lines, strict=True) if said)
    except Exception as exc:  # noqa: BLE001
        log.warning("BEEVERFORGE_CARD_CHANGES_UNREAD card=%s (%s)", ref, str(exc)[:160])
        return ""


def note(project, ref: str, order: dict) -> str:
    """What the correction `order` leaves on the card, for whoever opens it and for the roles.
    `order` is who asked too, when its row could not be kept."""
    by, words = str(order.get("actor") or order.get("by") or ""), _words(project)
    at = _moment(order)
    return ((words["asked"].format(by=by) if by else words["change"])
            + (" " + words["at"].format(at=f"{at:%Y-%m-%d %H:%M:%S}") if at else "")
            + before_and_now(project, ref, str(order["id"])))


def _moment(asked: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(str(asked.get("asked_at") or "")).astimezone(UTC)
    except ValueError:
        return None


def at_said(order: dict) -> str:
    """" at … UTC", the moment the person asked for `order`; "" when it is not known."""
    at = _moment(order)
    return f" at {at:%Y-%m-%d %H:%M:%S} UTC" if at else ""


def _asked(one: dict, than: dict) -> str:
    """Whether what `one` says was asked "before" or "after" what `than` says, by the moment each
    person asked; "" when it is not known. NEVER BY THE ORDER THEY WERE WRITTEN IN (the thirteenth
    hard conversation): two people asked for opposite things three seconds apart, the first one's
    was written last, and both were told that it had been asked last."""
    a, b = _moment(one), _moment(than)
    return "" if a is None or b is None or a == b else "before" if a < b else "after"


def last_asked(project, ref: str, order: dict | None) -> str:
    """For the turn that writes `order` on a card somebody else's order was written on: which of the
    two was asked first; "" when there is none, or it is not known. NEVER RAISES."""
    try:
        rows = [r for r in _rows(project, ref) if r["whose"] == ORDER]
        when = _asked(rows[-1], order) if rows and order and rows[-1]["id"] != str(
            order.get("id")) else ""
        return f" The last change asked for on it was asked {when} what you write now." if (
            when) else ""
    except Exception as exc:  # noqa: BLE001 — the card is given all the same
        log.warning("BEEVERFORGE_CARD_CHANGES_UNREAD card=%s (%s)", ref, str(exc)[:160])
        return ""


def _anothers(row: dict, mine: dict) -> bool:
    return (row["whose"] != ORDER or row["conversation"] != mine["conversation"]) and not (
        mine["by"] and row["by"] == mine["by"])


def _whose_went(rows: list[dict], order: str,
                now: set[Line]) -> dict[str, tuple[list[Line], str]]:
    """The conversations whose text the change `order` took off the card, which lines (what it took
    off IN ALL, and is not on the card), and whether theirs was asked before or after it: said of
    all the lines at once, so of none when they were asked in more than one message, on both sides
    of it."""
    went: dict[str, tuple[list[Line], str]] = {}
    for one in _net([r for r in rows if r["id"] == order])[0]:
        part, line = one
        at = max(n for n, r in enumerate(rows)
                 if r["id"] == order and line in r["gone"].get(part, ()))
        # …before this order: one that took it off, put it back and took it off again is not its own
        whose = next((r for r in reversed(rows[:at])
                      if r["id"] != order and line in r["new"].get(part, ())), None)
        if one not in now and whose is not None and whose["conversation"] and _anothers(
                whose, rows[at]):
            when = _asked(whose, rows[at])
            lines, was = went.get(whose["conversation"], ([], when))
            went[whose["conversation"]] = ([*lines, one], when if when == was else "")
    return went


def tell_whose_went(project, ref: str, order: str, *, now: bool = True) -> int:
    """TOLD THAT WHAT THEY ASKED FOR IS NOT ON THE CARD AS THEY ASKED IT: they had been told that it
    was done. `now`: by the role, in a message of its own; else with their next message, for the
    Tech Lead, whose own turn waits for nobody's. How many were. NEVER RAISES: the card is written,
    and it is told once however often this is run."""
    from beeverforge.product import events

    told = 0
    try:
        rows, name = _rows(project, ref), ref_label(canonical_ref(ref))
        asked_in = {r["conversation"] for r in rows if r["conversation"]}
        if len(rows) < 2 or not asked_in:
            return 0
        card = _as_it_is_now(project, ref)
        # WHAT WAS KEPT TO BE TOLD AND IS NOT SO ANY MORE, whoever put it back, is not told
        for one in {r["id"] for r in rows}:
            for conversation in asked_in - _whose_went(rows, one, card).keys():
                events.not_changed_after_all(project, card=name, conversation=conversation, key=one)
        new = [one for one in _net([r for r in rows if r["id"] == order])[1] if one in card]
        for conversation, (lines, theirs) in _whose_went(rows, order, card).items():
            told += bool(events.changed_again(
                project, card=name, conversation=conversation, key=order,
                said=_told(lines, new), now=now, by_the_lead=not now, theirs=theirs))
    except Exception as exc:  # noqa: BLE001 — written; who asked the earlier text is not told now
        log.warning("BEEVERFORGE_CARD_CHANGED_AGAIN_NOT_TOLD card=%s (%s)", ref, str(exc)[:160])
    return told


def _corrected(results: list) -> list:
    from beeverforge.product.existing_cards import RECEIPT

    return [one for one in results if one.ref and str(one.detail or "").startswith(RECEIPT)]


def with_what_changed(project, order: dict, results: list) -> list:
    """`results` of an order that ended, each corrected card's with what it said, what it says now
    and what else was changed on it: what the notice is written from."""
    who, cards = str(order["id"]), _corrected(results)
    return [replace(one, detail=f"{one.detail} {_facts(project, one.ref, who)}".strip())
            if any(one is c for c in cards) else one for one in results]


def tell_the_others(project, order: dict, results: list) -> list:
    """`results`, once whoever asked for what the order took off was told (`tell_whose_went`).
    AFTER THE ORDER'S OWN RECORD IS KEPT: a run cut here is run again to tell, not to write."""
    for one in _corrected(results):
        tell_whose_went(project, one.ref, str(order["id"]))
    return results


#: Whose another change of the card is, in the notice of one: what is known, and no more.
_ELSE = {ORDER: "Somebody else asked for another change of it{when}, and it stands.",
         LEAD: "The tech lead changed it too, says why on the card, and it stands.",
         BOARD: "It was changed another way too, and it stands."}
_WHEN = {"before": ", before this person asked", "after": ", after this person asked", "": ""}


def _facts(project, ref: str, order: str) -> str:
    """What an order's notice is told of one card, as the card is now."""
    try:
        rows = _rows(project, ref)
        mine = [r for r in rows if r["id"] == order]
        if not mine:
            return ""
        now = _as_it_is_now(project, ref)
        gone, new = _net(mine)
        stands = [one for one in new if one in now]
        said = [_told([one for one in gone if one not in now], stands)]
        if left := [one for one in new if one not in now]:
            said.append(f"It was changed again since, and does not say this any more: "
                        f"{_said(left)}.")
        for when in dict.fromkeys(w for _lines, w in _whose_went(rows, order, now).values()):
            said.append(f"What it said before had been asked by somebody else{_WHEN[when]}"
                        + (": this one was written last all the same." if when == "after" else "."))
        after = (datetime.now(UTC) - RECENT).isoformat()
        for row in rows:
            if row["id"] == order or row["at"] < after or not _anothers(row, mine[-1]):
                continue
            gone, new = _net([row])
            stands = [one for one in new if one in now]
            if stands or not new and not any(one in now for one in gone):
                said.append(f"{_ELSE[row['whose']].format(when=_WHEN[_asked(row, mine[-1])])} "
                            f"{_told([one for one in gone if one not in now], stands)}")
        return " ".join(filter(None, said))
    except Exception as exc:  # noqa: BLE001 — the receipt says which parts changed all the same
        log.warning("BEEVERFORGE_CARD_CHANGES_UNREAD card=%s (%s)", ref, str(exc)[:160])
        return ""


def since(project, ref: str, at: str) -> str:
    """What was changed on the card since `at` (ISO), or just before, for a question asked about it
    then; "" when nothing was, or it cannot be told."""
    from beeverforge.product.action_sessions import LATELY

    if not at:
        return ""
    try:
        said = _changed_from(project, ref, (
            datetime.fromisoformat(at) - timedelta(seconds=LATELY)).astimezone(UTC))
    except Exception as exc:  # noqa: BLE001 — a question is told as it was
        log.warning("BEEVERFORGE_CARD_CHANGES_UNREAD card=%s (%s)", ref, str(exc)[:160])
        return ""
    return f"Changed on the card since, or just before: {said}" if said else ""


def lately(project, refs) -> str:
    """What the cards said a day ago and what they say now, for a question that is told about them;
    "" when none was changed.

    SEEN ON THE TRIAL (two of eight such questions): the Tech Lead asked a person to choose between
    what they wanted and what somebody else had, and the product role told them that the card still
    said what they had last been told, with the other's change on it. They chose believing that the
    other's was not written. NEVER RAISES: the question is told all the same."""
    out = []
    for ref in refs:
        try:
            said = _changed_from(project, ref, datetime.now(UTC) - RECENT)
        except Exception as exc:  # noqa: BLE001 — see the docstring
            log.warning("BEEVERFORGE_CARD_CHANGES_UNREAD card=%s (%s)", ref, str(exc)[:160])
            said = "it was changed or not, and that could not be read now: read it before saying it"
        if said:
            out.append(f" {ref_label(ref)}: {said}")
    return "" if not out else (
        " What the cards it is about say NOW, where that was changed lately, whoever asked for it "
        "and whatever was said here before:" + "".join(out))


def _changed_from(project, ref: str, start: datetime) -> str:
    """What the card said at `start` and does not say now, and what it says now and did not then;
    "" when it is the same. What was changed on it by hand after the last row counts too."""
    rows = [r for r in _rows(project, ref) if datetime.fromisoformat(r["at"]) >= start]
    if not rows:
        return ""
    gone, new = _net(rows[:1])
    was, now = _flat(rows[0]["says"]).difference(new).union(gone), _as_it_is_now(project, ref)
    return _told(sorted(was - now), sorted(now - was))
