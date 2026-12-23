"""THE NEW TEXT OF A REQUIREMENT NOBODY HAS AGREED TO, AND THE CARDS WRITTEN FROM THE ONE BEFORE.

A person who changes their mind before their second yes has their requirement written anew under the
number it had (`authoring.on_the_others`). Its first yes had opened cards from the text of before,
each pinned to the commit that text was read at: they kept its criteria and its pin, so the factory
built the text the person had just taken back. Three things follow a new text, in the same act:

* A CARD THAT HAS NOT STARTED does not start from the text of before. It is pinned to the new one
  and marked (`Ticket.earlier_text`), which every start refuses, until it is written again: by the
  breakdown, over the card itself, or by whoever aligns or corrects it.
* A CARD BEING BUILT, OR DELIVERED, IS NOT TOUCHED. The person reads which, before their yes.
* WHAT THE ACT LEFT BEHIND IS TAKEN BY THE HOURLY REPAIR: a worker that died after the write, a
  tracker that refused, a text that reached the base an hour later (`behind`).

WHAT A YES TO A DRAFT DOES IS READ ONCE, FOR THE QUESTION (`what_a_yes_does`), AND CARRIED BY IT.
The write compares it with what is there, and writes nothing when that is another thing by now
(`what_changed`).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from beeverforge.contracts.refs import canonical_ref, ref_label, ref_sort_key
from beeverforge.contracts.ticket import EARLIER_TEXT
from beeverforge.product import card_text
from beeverforge.product.authoring import (
    NOT_REFUSED,
    NOT_VALID,
    WriteResult,
    filed_by_the_product_role,
    on_the_others,
    terms_digest,
    text_digest,
)
from beeverforge.product.corpus import PROPOSED, _status_of, requester_identity

log = logging.getLogger("beeverforge.product")

WAITING, GOING, DELIVERED = "waiting", "going", "delivered"


# ── the mark on a card ──────────────────────────────────────────────────────────────────────────

_MARK_RE = re.compile(rf"^{EARLIER_TEXT}:[^\n]*\n", re.MULTILINE)


def _fence(body: str) -> tuple[str, str] | None:
    """`(the front matter's lines, the rest of the body)`, or None for a body that opens with none
    the tracker reads."""
    from beeverforge.adapters.tracker.parse import front_matter_of

    text = (body or "").replace("\r\n", "\n")
    if not front_matter_of(text):
        return None
    _, fence, rest = text.split("---", 2)
    return fence.strip("\n"), rest


def is_held(body: str) -> bool:
    """Whether a card says it was written from an earlier text of its requirement."""
    from beeverforge.adapters.tracker.parse import front_matter_of

    return EARLIER_TEXT in (body or "") and bool(front_matter_of(body).get(EARLIER_TEXT))


def held(body: str, *, number: int, path: str, commit: str) -> str:
    """`body` marked as written from an earlier text of requirement `number`, and citing the text
    that stands now: the file and the commit a builder is lent it at."""
    from beeverforge.product.module import _FILED_AT_RE, _section_of, _with_section

    source = _section_of(body or "", "Source")
    at = source.find(f"REQ-{number:04d}")
    now = f"`{path}`" + (f" @ `{commit[:12]}`" if commit else "")
    if at >= 0:
        cited = _FILED_AT_RE.sub(lambda _m: now, source[at:], count=1)
        body = _with_section(body, "Source", source[:at] + cited)
    if is_held(body):
        return body
    line = f"{EARLIER_TEXT}: {json.dumps(f'REQ-{number:04d}')}"
    there = _fence(body)
    if there is None:
        return f"---\n{line}\n---\n{body or ''}"
    return f"---\n{there[0]}\n{line}\n---{there[1]}"


def lifted(body: str) -> str:
    """`body` without the mark: what it asks was written from the text that stands now."""
    there = _fence(body) if is_held(body) else None
    if there is None:
        return body
    left = _MARK_RE.sub("", there[0] + "\n").strip("\n")
    return f"---\n{left}\n---{there[1]}" if left else there[1].lstrip("\n")


# ── the cards of a requirement ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Cards:
    """The cards written from a requirement's text, by what may become of them: the ones that have
    not started, the ones the factory is building, the ones it delivered."""

    waiting: tuple = ()
    going: tuple = ()
    delivered: tuple = ()

    @property
    def untouched(self) -> list[str]:
        return [ref_label(t.number) for t in (*self.going, *self.delivered)]


def _standing(module, card) -> str:
    """What the factory did of `card`. Past the queue the column does not say whether a job holds
    it, so the engine does (`card_state`); one that could not be told is being built, because such
    a card is never changed."""
    from beeverforge.adapters.board.base import stage_key
    from beeverforge.adapters.board.columns import has_finished, has_started
    from beeverforge.runtime import card_state

    if str(getattr(card, "state", "") or "open") == "closed":
        return DELIVERED
    column = str(getattr(card, "column", "") or "").strip()
    board = module._board_to_ask()
    stage = stage_key(board, column) if column else "backlog"
    if has_finished(stage):
        return DELIVERED
    if stage and not has_started(stage):
        return WAITING
    state = card_state.of(module.project, card.number, board=board, column=(column, stage))
    untold = state.kind in (card_state.UNREADABLE, card_state.UNKNOWN)
    return GOING if state.started or untold else WAITING


def cards_of(module, number: int, path: str = "") -> Cards | None:
    """The cards of requirement `number`, or None when the board could not be read. A fault reported
    against it restores what it promises and is none of these, nor is a card closed as not done."""
    from beeverforge.lifecycle.ports import withdrawn
    from beeverforge.product.module import _executing

    tickets, error = module._read_board(whole=True, fresh=True)
    if error:
        return None
    by: dict[str, list] = {WAITING: [], GOING: [], DELIVERED: []}
    for card in sorted(_executing(tickets, number, path=path),
                       key=lambda t: ref_sort_key(t.number)):
        if withdrawn(card) or filed_by_the_product_role(card.body or "") == "defect":
            continue
        by[_standing(module, card)].append(card)
    return Cards(*(tuple(by[k]) for k in (WAITING, GOING, DELIVERED)))


# ── before the yes ──────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Does:
    """What a yes to a draft does to what is there, as it is now: `read` what the yes carries of it
    (plain data), and what the question is said from."""

    read: dict
    revises: object = None
    replaces: tuple = ()
    #: the cards of the one written anew; None when the board could not be read
    cards: Cards | None = None
    asked_by: str = ""
    #: the agreed ones it would replace that the person may not take out of force, and the people
    #: whose yes may (`module.propose`): they stay in force when this person's yes records it
    keeps: tuple = ()
    who_may: tuple = ()

    @property
    def number(self) -> int:
        return int(self.read["revises"])

    def anothers(self) -> list:
        """The ones it replaces that somebody else asked for."""
        mine = requester_identity(self.asked_by)
        return [one for one in self.replaces if requester_identity(one.asked_by) not in ("", mine)]


def what_a_yes_does(module, draft, *, asked_by: str) -> Does:
    """Read for the question, and again when the write found another thing."""
    ctx = module.context()
    does = on_the_others(ctx.corpus, draft, asked_by=asked_by)
    read, one, cards = does.as_read(), does.revises, None
    if one is not None:
        cards = cards_of(module, one.number, one.path)
        # THE ONES THEY READ ARE NOT TOUCHED: another that started by the time of the yes was read
        # as one that is written again
        read["untouched"] = None if cards is None else cards.untouched
    keeps, who_may = (), ()
    from beeverforge.product.module import approvers_of, may_act

    if does.replaces and not may_act(module.project, asked_by, via=getattr(module, "_via", "api")):

        keeps = tuple(one for one in does.replaces if one.is_promise)
        who_may = tuple(approvers_of(module.project)) if keeps else ()
    return Does(read=read, revises=one, replaces=does.replaces, cards=cards,
                asked_by=asked_by, keeps=keeps, who_may=who_may)


def said(does: Does, *, language: str | None) -> str:
    """What the question says of it, in a person's words: "" for a requirement that touches none."""
    from beeverforge.product import voice

    if does.revises is not None:
        return "\n\n".join(x for x in (
            voice.a_revision("ask", number=does.number, language=language),
            said_of_its_cards(does.cards, language=language)) if x)
    return "\n\n".join(
        voice.it_stays_in_force(number=one.number, title=one.title or one.slug,
                                who=list(does.who_may), language=language) if one in does.keeps
        else said_of_one(does, one, language=language) for one in does.replaces)


def said_of_one(does: Does, one, *, language: str | None) -> str:
    """What the question says of requirement `one`, which the draft takes the place of: whose
    request it was, when it was somebody else's, and whether it was agreed to."""
    from beeverforge.product.voice import it_replaces

    return it_replaces(number=one.number, title=one.title or one.slug, agreed=one.is_promise,
                       asked_by=requester_identity(one.asked_by) if one in does.anothers() else "",
                       language=language)


def said_of_its_cards(cards: Cards | None, *, language: str | None) -> str:
    from beeverforge.product import voice

    if cards is None:
        return voice.earlier_cards("unread", (), language=language)
    return "\n\n".join(voice.earlier_cards(kind, [t.number for t in some], language=language)
                       for kind, some in ((WAITING, cards.waiting), (GOING, cards.going),
                                          (DELIVERED, cards.delivered)) if some)


# ── at the write ────────────────────────────────────────────────────────────────────────────────

def started_since(module, read: dict) -> list[str] | None:
    """Of the cards of the requirement a yes writes anew, the ones that started after they were read
    as not started; None when the board cannot be read, and then nothing is written: a card nobody
    could hold would start from the text of before."""
    found = module.context().corpus.by_number(int(read["revises"]))
    now = cards_of(module, int(read["revises"]), getattr(found, "path", ""))
    if now is None:
        return None
    was = read.get("untouched")
    # A BOARD UNREAD AT THE QUESTION says nothing of what was going: every one that is going now was
    # not read, so none is touched and the person reads which, and is asked again
    return list(now.untouched) if was is None else [c for c in now.untouched if c not in was]


def what_changed(module, read: dict, now: Does, *, language: str | None) -> str:
    """What is there `now` that is not what the person read, each in a sentence."""
    from beeverforge.product import voice

    out, was = [], {int(number): (text, agreed) for number, text, agreed in read["texts"]}
    for number, (text, agreed) in was.items():
        one = module.context().corpus.by_number(number)
        how = ("gone" if one is None or not one.is_live else
               "agreed" if one.is_promise and not agreed else
               "another" if text_digest(one.body) != text else "")
        if how:
            out.append(voice.changed_since(how, number=number, language=language))
    out += [voice.changed_since("written", number=number, language=language)
            for number, _text, _agreed in now.read["texts"] if number not in was]
    return " ".join(out)


def hold(module, number: int) -> tuple[list[str], list[str]]:
    """`(the cards kept from starting, the ones that could not be)`: every card of requirement
    `number` that has not started, once its new text is in the base. NEVER RAISES: the text is
    written, and what is left here the hourly repair takes (`hold_the_behind`)."""
    try:
        one = module.context().corpus.by_number(number)
        cards = cards_of(module, number, one.path)
        if cards is None:
            raise RuntimeError("the board could not be read")
    except Exception as exc:  # noqa: BLE001 — said, and taken within the hour
        log.error("BEEVERFORGE_PRODUCT_CARDS_NOT_HELD project=%s req=%s (%s) — its cards still ask "
                  "for the text of before; the hourly repair holds them",
                  getattr(module.project, "name", "?"), number, str(exc)[:200])
        return [], []
    results = [_hold_one(module, card, one) for card in cards.waiting]
    return _apart(results)


def is_new_text(was: str | None, now: str, *, exact: bool = False) -> bool:
    """Whether `now` is another text than `was` for the cards written from it: what a mend of
    letters, punctuation, quotes or spaces leaves alone is not (`terms_digest`). A text that did not
    stand before is new. `exact` is for what a person's yes wrote: there an accent is a change."""
    return was is None or terms_digest(was, exact=exact) != terms_digest(now, exact=exact)


def _apart(results: list[tuple[str, bool]]) -> tuple[list[str], list[str]]:
    return ([ref for ref, held in results if held], [ref for ref, held in results if not held])


def _hold_one(module, card, requirement) -> tuple[str, bool]:
    """`(the card, whether it is kept from starting)`. TWO WRITES, TWO OUTCOMES: the first keeps it
    from starting, and the second tells it why."""
    from beeverforge.product.board import forget_board
    from beeverforge.product.voice import earlier_text_note

    ref, number = f"#{card.number}", requirement.number
    tracker, project = module._tracker(), module.project
    body = held(card.body or "", number=number, path=module._requirement_path(requirement),
                commit=module.context().docs_commit)
    try:
        if body != (card.body or ""):
            card_text.write(tracker, ref, card.body or "", body)
    except Exception as exc:  # noqa: BLE001 — one card must not lose the others
        log.error("BEEVERFORGE_PRODUCT_CARDS_NOT_HELD project=%s req=%s card=%s (%s) — it still "
                  "asks for the text of before; the hourly repair tries again",
                  getattr(project, "name", "?"), number, ref, str(exc)[:200])
        return ref_label(card.number), False
    forget_board(getattr(project, "name", ""))
    log.info("BEEVERFORGE_PRODUCT_CARD_HELD project=%s req=%s card=%s — written from an earlier "
             "text of its requirement", getattr(project, "name", "?"), number, ref)
    try:
        tracker.comment(ref, earlier_text_note(
            number=number, language=getattr(project, "language", None),
            agent_name=module._name()))
    except Exception as exc:  # noqa: BLE001 — it is held; only the sentence is lost
        log.warning("BEEVERFORGE_PRODUCT_CARD_HELD_UNEXPLAINED card=%s (%s)", ref, str(exc)[:200])
    return ref_label(card.number), True


# ── the card written again ──────────────────────────────────────────────────────────────────────

def earlier_of(cards) -> list:
    """Of the cards of a requirement, the open ones held for its new text."""
    return [t for t in cards or () if t.state == "open" and is_held(t.body or "")]


def refs_of(cards) -> frozenset[str]:
    return frozenset(canonical_ref(t.number) for t in cards)


def _held_still(tracker, ref: str, number: int):
    """The card `ref` as it is now, while it is an open one of requirement `number` held for its new
    text; else None, and one that cannot be read is none."""
    from beeverforge.product.module import _cited_requirement

    try:
        card = tracker.get_ticket(ref)
    except Exception as exc:  # noqa: BLE001 — it stays held, and is said as any card that was there
        log.warning("BEEVERFORGE_PRODUCT_CARD_UNREAD card=%s (%s) — not known whether it is to be "
                    "written again", ref, str(exc)[:200])
        return None
    body = str(getattr(card, "raw", "") or "")
    ours = (str(getattr(card, "state", "") or "open") == "open" and is_held(body)
            and _cited_requirement(body) == number)
    return card if ours else None


def write_again(module, tracker, ref: str, *, title: str, body: str,
                number: int) -> WriteResult | None:
    """Card `ref` written whole from the text that stands now, over what it said: its number and its
    thread stay, and the thread keeps the words that went. A refusal, with nothing written, when it
    would wait for a card that waits for it: it had a place among the others already. None when it
    is held for its new text no more, or cannot be read."""
    from beeverforge.adapters.abilities import TRACKER
    from beeverforge.product.board import forget_board
    from beeverforge.product.voice import written_again_note
    from beeverforge.product.waits_written import a_wait_refused
    from beeverforge.runtime import circles

    ref = ref if "#" in ref else f"#{ref}"
    card = _held_still(tracker, ref, number)
    if card is None:
        return None
    language = getattr(module.project, "language", None)
    # A WAIT A PERSON DECIDED IS THEIRS, NOT THE NEW TEXT'S: it goes over to the card as it was
    # decided, and is judged as new, so one the board makes impossible is said and not dropped
    body, judged_from = _with_the_waits_a_person_decided(card, body)
    refused = a_wait_refused(
        ref_label(ref), judged_from, body, title=title, language=language,
        board=lambda: module._read_board(whole=True, fresh=True),
        default_repo=circles.repo_of(module.project))
    if refused is not None:
        return _the_wait_said(refused, ref)
    card_text.write(tracker, ref, getattr(card, "raw", "") or "", body)
    forget_board(getattr(module.project, "name", ""))
    rename = TRACKER.ask(tracker, "update_title")
    if rename is not None and title != (card.title or "").strip():
        rename(ref, title)
    try:
        tracker.comment(ref, written_again_note(
            number=number, title=card.title or "", was=lifted(card.raw or ""), language=language,
            agent_name=module._name()))
    except Exception as exc:  # noqa: BLE001 — it is written; what it said before is in the tracker's
        log.warning("BEEVERFORGE_PRODUCT_CARD_REWRITTEN_UNEXPLAINED card=%s (%s)", ref,
                    str(exc)[:200])
    return WriteResult(ok=True, ref=ref, rewritten=True)


def _with_the_waits_a_person_decided(card, body: str) -> tuple[str, str]:
    """`(body, what it is judged against)`: `body` with the waits a person decided for `card`
    written into its fence, who decided them, when and why; and the text those waits are judged
    from — nothing, so every one counts as added. What nobody or the factory decided is the new
    text's own, and the card's old text stays what it is judged against."""
    from beeverforge.contracts.ticket import PRODUCT_OWNER, TECH_LEAD
    from beeverforge.product.authoring import with_depends_on

    decided = getattr(card, "waits_decided", None)
    if decided is None or decided.by in ("", TECH_LEAD, PRODUCT_OWNER):
        return body, card.raw or ""
    try:
        return with_depends_on(body, list(card.depends_on or ()), by=decided.by, at=decided.at,
                               because=decided.because,
                               unread=list(getattr(card, "waits_unread", None) or ())), ""
    except ValueError:
        log.warning("BEEVERFORGE_PRODUCT_CARD_WAITS_NOT_CARRIED card=%s",
                    getattr(card, "number", ""))
        return body, card.raw or ""


def _the_wait_said(refused, ref: str) -> WriteResult:
    """A card not written again for what it would wait for (`waits_written.Refused`): it stays
    stopped. A board that could not be read is a failure, and a wait it cannot have a refusal."""
    if refused.unread:
        return WriteResult(ok=False, refusal=NOT_REFUSED, ref=ref_label(ref), detail=refused.said,
                           because=refused.said)
    return WriteResult(ok=False, refusal=NOT_VALID, ref=ref_label(ref), detail=refused.said,
                       because=refused.said)


# ── the hourly repair ───────────────────────────────────────────────────────────────────────────

def behind(module) -> list[tuple[object, int]]:
    """`(the card, its requirement)` of every open card not started that asks for an earlier text of
    a requirement in force, and does not say so. Read-only, and no model.

    PROVEN BY THE CARD'S OWN PIN: the text at the commit it was read at was one nobody had agreed
    to, and its title or a section of it is another now. What an agreement, a decision or an answer
    writes in the document is no other text (`terms_digest`), and a card pinned to a text that was
    agreed is not this repair's. A pin that cannot be read says nothing."""
    from beeverforge.product.module import _cited_identity
    from beeverforge.runtime.product_material import _text_at

    ctx = module.context()
    tickets, error = module._read_board(whole=True)
    if not ctx.available or error:
        return []
    docs, at_the_pin, out = Path(ctx.docs_path), {}, []
    for card in sorted(tickets, key=lambda t: ref_sort_key(t.number)):
        cited = _cited_identity(card.body or "")
        if (card.state != "open" or cited is None or not cited.path or not cited.commit
                or is_held(card.body or "") or filed_by_the_product_role(card.body) == "defect"):
            continue
        one = ctx.corpus.by_number(cited.number)
        if one is None or not one.is_live or ctx.docs_commit.startswith(cited.commit):
            continue
        pin = (cited.commit, cited.path)
        if pin not in at_the_pin:
            at_the_pin[pin] = _text_at(docs, *pin)
        was = at_the_pin[pin]
        if was is None or _status_of(was, cited.path)[0] != PROPOSED:
            continue
        if is_new_text(was, one.body) and _standing(module, card) == WAITING:
            out.append((card, one))
    return out


def hold_the_behind(module) -> tuple[list[str], list[str]]:
    """Keep every card `behind` finds from starting until it is written again: `(the ones kept, the
    ones that could not be)`. NOBODY IS ASKED, as for `repoint_orphans`, and it is safe inside one
    boundary: it changes nothing a card asks, it only stops one from being built from a text that
    was taken back."""
    return _apart([_hold_one(module, card, one) for card, one in behind(module)])
