"""The parts an agreed requirement lacks, named by whoever compared its cards with it.

SEEN ON A DEPLOYMENT: a requirement lacked two parts that no breakdown had left out and no card
waited on, so nothing recorded them. The product owner knew which they were and could not say it:
the breakdown asked for again found the cards that exist and created nothing, and a card asked for
on its own is refused for an agreed requirement.

NAMED, CONFIRMED, WRITTEN DOWN, AND THEN FILED ALONE. The role's marker or the catalogue's row
carries the titles (`in_the_marker`, `as_given`); the question lists what the yes will file, with
what an earlier breakdown left out, and what has a card already (`asked`, `of`); the yes writes the
list down (`unfiled.name`); and the breakdown that reads it (`order`) files those parts and no other
(`only_those`), with one result for each, filed or not.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from beeverforge.contracts.refs import ref_label
from beeverforge.contracts.waiting import as_titled, whole_title_in

log = logging.getLogger("beeverforge.product.lacking")

_A_WORD = re.compile(r"\w")


# ── the titles, as they arrive ──────────────────────────────────────────────────────────────────

def _titles(said: Iterable[str]) -> list[str]:
    """Each title on one line, once, in the order said."""
    out: dict[str, str] = {}
    for title in said:
        title = " ".join(title.split())
        if _A_WORD.search(title):
            out.setdefault(as_titled(title), title)
    return list(out.values())


def in_the_marker(said: str) -> list[str]:
    """The parts of `[[QUEBRAR: REQ-N; falta: <title> | <title>]]`, from what follows `falta:`."""
    from beeverforge.product.role import _unquoted

    return _titles(_unquoted(part) for part in (said or "").split("|"))


def as_given(value: object) -> list[str] | None:
    """The parts a caller of the catalogue gave: a list of titles, or text with one per line. `[]`
    for nothing given, and None for what cannot be read as titles, which is never "no parts"."""
    if value is None or value == "" or value == [] or value == ():
        return []
    said = [line for line in value.splitlines() if line.strip()] if isinstance(value, str) else (
        list(value) if isinstance(value, list | tuple) else [])
    if not said or not all(isinstance(t, str) and _A_WORD.search(t) for t in said):
        return None
    return _titles(said)


# ── one part, however it is worded ──────────────────────────────────────────────────────────────

#: How much of the shorter title's own words the other must hold for the two to be one part: a
#: clear majority. A WRONG MERGE LOSES A PART, which is worse than listing one twice.
SAME_PART = 0.6
#: The fewest own words a title needs to be compared at all: with fewer, nothing says it is one.
OWN_WORDS = 2
#: The letters of a word that stand for it (`configuration` is `config`).
_STEM = 5
_ID = re.compile(r"^(?:req|\d+)$")


def domain_of(project, number: int, title: str = "") -> frozenset[str]:
    """The words of requirement `number`'s own title, as `_own_words` keeps them: what every part of
    it is about, which says nothing of which part. `title` when the caller holds it; else the
    requirement's record. Nothing for one that cannot be read, said in the log."""
    if not title:
        try:
            from beeverforge.techlead.sight import _product_context

            found = _product_context(project).corpus.by_number(int(number))
            title = getattr(found, "title", "") or ""
        except Exception as exc:  # noqa: BLE001 — only the likeness is less sure
            log.warning("BEEVERFORGE_PRODUCT_REQUIREMENT_TITLE_UNREAD project=%s req=%s (%s) — "
                        "parts are compared without the words of its title",
                        getattr(project, "name", "?"), number, str(exc)[:160])
            return frozenset()
    return frozenset(_own_words(title))


def _own_words(title: str, ignore: Iterable[str] = ()) -> set[str]:
    """What a title says of ITS OWN part: its words of four letters or more, by their first letters,
    without the requirement's id (`REQ-0022`, any number) and without `ignore`, the words of the
    requirement's own title that every part shares."""
    words = re.findall(r"\w{4,}", as_titled(title))
    return {w[:_STEM] for w in words if not _ID.match(w)} - set(ignore)


def _likeness(one: str, other: str, ignore: Iterable[str]) -> float:
    a, b = _own_words(one, ignore), _own_words(other, ignore)
    if len(a) < OWN_WORDS or len(b) < OWN_WORDS:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def rewordings(named: Iterable[str], recorded: Iterable[str],
               ignore: Iterable[str] = ()) -> dict[str, str]:
    """`{a title in `named`: the recorded part it is the same part as}` — A PART IS NOT ITS WORDS.
    A recorded missing part and the title a person gives it in other words are one piece of work,
    and a record keeps no number or criterion for a part that has no card yet: what they say is the
    only thing to go by. Two titles are one part when a clear majority (`SAME_PART`) of the shorter
    one's OWN words are in the other: without the requirement's id and the words of its own title
    (`ignore`, `domain_of`), which every part of it shares; a title with fewer than `OWN_WORDS` of
    its own is nobody's rewording. Each recorded part is taken by its likest title, once. A title
    that is, word for word, a recorded one is that part already and is not listed."""
    ignore, named = frozenset(ignore), list(named)
    recorded = [t for t in recorded if _A_WORD.search(t)]
    exact = {as_titled(t) for t in recorded}
    scored = sorted(((_likeness(t, r, ignore), i, j) for i, t in enumerate(named)
                     if as_titled(t) not in exact for j, r in enumerate(recorded)),
                    key=lambda s: (-s[0], s[1], s[2]))
    out: dict[str, str] = {}
    used: set[str] = set()
    for score, i, j in scored:
        if score >= SAME_PART and named[i] not in out and recorded[j] not in used:
            out[named[i]] = recorded[j]
            used.add(recorded[j])
    return out


# ── what the requirement lacks, before the yes ──────────────────────────────────────────────────

@dataclass(frozen=True)
class Lacking:
    """What naming parts of a requirement comes to. `parts` is everything the yes files: the parts
    named that have no card, after the ones already known to have none. `carried` are the ones named
    that have a card, with it. `waiting` are the cards that wait for one of `parts`. `unread`: the
    board could not be read, so nobody knows whether one has a card. `whole`: the requirement has
    no card at all, and its breakdown is of all of it."""

    parts: tuple[str, ...] = ()
    carried: tuple[tuple[str, str], ...] = ()
    waiting: tuple[str, ...] = ()
    unread: bool = False
    whole: bool = False
    #: `(a title in `parts`, the words the part was recorded under)` for each part that is a
    #: recorded one named in other words, said beside it so a wrong merge can be seen and corrected
    reworded: tuple[tuple[str, str], ...] = ()


def cards_of(tickets, number: int, path: str = "") -> dict[str, str]:
    """`{a title, as it is compared: the open or delivered card of requirement `number` (its file
    `path`) that carries it}`. A card closed as given up carries nothing."""
    from beeverforge.lifecycle.ports import withdrawn
    from beeverforge.product.module import _executing

    out: dict[str, str] = {}
    for t in _executing(tickets, number, path=path):
        if not withdrawn(t):
            out.setdefault(as_titled(t.title), ref_label(t.number))
            # A CARD FILED UNDER A SHORTENED TITLE carries the whole one at the top of its body
            if whole := whole_title_in(getattr(t, "body", "") or ""):
                out.setdefault(as_titled(whole), ref_label(t.number))
    return out


def of(module, requirement, titles: Iterable[str]) -> Lacking:
    """What `requirement` lacks of the parts `titles`, over the board as `module` reads it now."""
    from beeverforge.product.module import _parts_missing

    number, path = requirement.number, getattr(requirement, "path", "")
    tickets, error = module._read_board(whole=True)
    there = {} if error else cards_of(tickets, number, path)
    named = {as_titled(t): t for t in titles}
    known = _parts_missing(module, number, [] if error else tickets, path=path)
    parts = {as_titled(title): title for title, _why, _cards in known}
    # A TITLE THAT REWORDS A PART ALREADY RECORDED IS THAT PART, with the person's words
    again = rewordings([t for key, t in named.items() if key not in there and key not in parts],
                       list(parts.values()),
                       ignore=domain_of(module.project, number, getattr(requirement, "title", "")))
    for said, was in again.items():
        parts[as_titled(was)] = said
    parts |= {key: t for key, t in named.items()
              if key not in there and key not in parts and t not in again}
    return Lacking(
        parts=tuple(parts.values()),
        carried=tuple((t, there[key]) for key, t in named.items() if key in there),
        waiting=tuple(dict.fromkeys(c for _title, _why, cards in known for c in cards)),
        reworded=tuple(again.items()),
        unread=bool(error), whole=not error and not there)


def asked(project, module, requirement, titles: list[str]) -> Lacking | None:
    """What a breakdown asked for now is of: the parts `titles`, and the ones already confirmed
    that no breakdown has answered for — None when it is the whole one. A ledger that cannot be
    read is said in the log, and what was asked for now stands: the breakdown reads it again
    (`order`), and files nothing if it cannot."""
    if not titles:
        from beeverforge.product import unfiled

        try:
            if not unfiled.named(project, requirement.number):
                return None
        except Exception as exc:  # noqa: BLE001 — see the docstring
            log.warning("BEEVERFORGE_PRODUCT_UNFILED_UNREAD project=%s req=%s (%s) — whether parts "
                        "of it wait for a breakdown of their own is not known",
                        getattr(project, "name", "?"), requirement.number, str(exc)[:160])
            return None
    lacks = module.what_it_lacks(requirement, titles)
    return None if lacks.whole and not titles else lacks


# ── the breakdown that was told which ───────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Order:
    """What a breakdown of named parts goes by: the `parts` to file, as `_parts_missing` lists them
    (title, why, the cards that wait on it), and the results of the ones that have a card by now.
    `there` are the requirement's cards by title (`cards_of`)."""

    parts: list[tuple[str, str, tuple[str, ...]]]
    carried: list
    there: dict[str, str]


def order(module, requirement, tickets, missing, *, unread: bool = False) -> Order | None:
    """The parts a person confirmed that this breakdown is of, over the board `tickets` — None for
    the whole breakdown: nobody named any, or the requirement has no card, so the rest of it would
    be left without one. `missing` is what is known to lack a card, `unread` that the board could
    not be read. RAISES when the ledger cannot be read."""
    from beeverforge.product import unfiled
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.voice import breakdown_said

    named = unfiled.named(module.project, requirement.number)
    there = cards_of(tickets, requirement.number, getattr(requirement, "path", ""))
    if not named or not (there or unread):
        return None
    told = {as_titled(part[0]): part for part in missing}
    return Order(
        parts=[told.get(as_titled(t), (t, "", ())) for t in named if as_titled(t) not in there],
        carried=[WriteResult(ok=True, existed=True, ref=there[as_titled(t)], front=t, part=t,
                             criterion=quote(tickets, there[as_titled(t)], t),
                             detail=breakdown_said("title_exists", language=getattr(
                                 module.project, "language", None)))
                 for t in named if as_titled(t) in there],
        there=there)


@dataclass(frozen=True)
class Chosen:
    """The fronts of a decomposition a breakdown of named parts goes on with: `fronts`, with their
    positions written again; the part each is, by its index (`part`); the ones that are no part
    and that a part builds on, which are never filed (`beside`); and the parts no front is of."""

    fronts: list = field(default_factory=list)
    part: dict[int, str] = field(default_factory=dict)
    beside: frozenset[int] = frozenset()
    unwritten: tuple[str, ...] = ()


def only_those(drafts, parts: Iterable[str]) -> Chosen:
    """The fronts of `drafts` that are one of `parts`, one for each: by what a front says it
    `completes`, or by its own title. A front that is no part is left out, and said in the log, but
    for the ones a part builds on: dropping those would drop what the part waits for."""
    drafts, left = list(drafts), {as_titled(t): t for t in parts}
    part: dict[int, str] = {}
    for named_by in ("completes", "title"):
        for i, front in enumerate(drafts):
            key = as_titled(getattr(front, named_by, ""))
            if i not in part and key in left:
                part[i] = left.pop(key)
    needed = {base - 1 for i in part for base in getattr(drafts[i], "builds_on", None) or []
              if 0 < base <= len(drafts)}
    kept = sorted(needed | set(part))
    at = {old + 1: new + 1 for new, old in enumerate(kept)}
    for i, front in enumerate(drafts):
        if i not in kept:
            log.info("BEEVERFORGE_PRODUCT_NOT_A_PART_NAMED “%s” is none of the parts a person "
                     "confirmed: it is not filed", str(getattr(front, "title", ""))[:80])
    return Chosen(
        fronts=[drafts[i].model_copy(update={
            "builds_on": [at[b] for b in getattr(drafts[i], "builds_on", None) or [] if b in at]})
            for i in kept],
        part={at[i + 1] - 1: title for i, title in part.items()},
        beside=frozenset(at[i + 1] - 1 for i in kept if i not in part),
        unwritten=tuple(left.values()))


def answers(drafts, parts: Iterable[str]) -> dict[int, str]:
    """`{the index of a front of `drafts`: the part of `parts` it answers for}`: by what the front
    says it `completes`, or by its own title, one front for each part — the matching `only_those`
    does, leaving every front in place. A breakdown of the whole requirement uses it to say which
    recorded part each front is."""
    left = {as_titled(t): t for t in parts}
    out: dict[int, str] = {}
    for named_by in ("completes", "title"):
        for i, front in enumerate(drafts):
            key = as_titled(getattr(front, named_by, ""))
            if i not in out and key in left:
                out[i] = left.pop(key)
    return out


_CRITERION = re.compile(r"^\s*[-*]\s*\[[ xX]\]\s*(?P<text>.+?)\s*$")


def criterion_of(body: str, part: str) -> str:
    """The acceptance criterion of a card's `body` that covers `part`, quoted whole: the one that
    shares the most words with the part's title. "" when the card has no criterion that shares any
    word, and no criterion is then quoted: the card is named all the same, never a guess."""
    from beeverforge.product.module import _section_of

    words = {w for w in re.findall(r"\w{4,}", as_titled(part))}
    best, score = "", 0
    for line in _section_of(body or "", "Acceptance criteria").splitlines():
        m = _CRITERION.match(line)
        if m:
            text = " ".join(m.group("text").split())
            shared = len(words & set(re.findall(r"\w{4,}", as_titled(text))))
            if shared > score:
                best, score = text, shared
    return best


def quote(tickets, ref: str, part: str) -> str:
    """The criterion of the card `ref`, of `tickets`, that covers `part` (`criterion_of`)."""
    from beeverforge.contracts.refs import canonical_ref

    for t in tickets or ():
        if canonical_ref(getattr(t, "number", "")) == canonical_ref(ref):
            return criterion_of(getattr(t, "body", "") or "", part)
    return ""


def carded_by_title(module, requirement, tickets) -> list:
    """One result for each part the requirement's last breakdown recorded as missing that a card
    carries by its title now (`cards_of`): `WriteResult(existed=True)` with that card and the
    criterion that covers it. They are not in what a breakdown is asked to file (`_parts_missing`),
    so nothing else would answer for them. [] when the ledger cannot be read, said in the log."""
    from beeverforge.product import unfiled
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.voice import breakdown_said

    try:
        kept = unfiled.left_out(module.project).get(int(requirement.number), [])
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning("BEEVERFORGE_PRODUCT_UNFILED_UNREAD project=%s req=%s (%s) — the parts it was "
                    "recorded as lacking are not checked against its cards",
                    getattr(module.project, "name", "?"), requirement.number, str(exc)[:160])
        return []
    there = cards_of(tickets, requirement.number, getattr(requirement, "path", ""))
    lang = getattr(module.project, "language", None)
    return [WriteResult(ok=True, existed=True, ref=there[as_titled(e["front"])], front=e["front"],
                        part=e["front"], criterion=quote(tickets, there[as_titled(e["front"])],
                                                         e["front"]),
                        detail=breakdown_said("title_exists", language=lang))
            for e in kept if e["front"] and as_titled(e["front"]) in there]


def card_for(front, known, there: dict[str, str]) -> str:
    """The card a front that is no part says it is, or that carries its title — "" for none the
    board is known to hold. `known` are the refs the writer was shown, None when the board could
    not be read."""
    claimed = str(getattr(front, "already_on_board", "") or "")
    if claimed and claimed in (known or ()):
        return ref_label(claimed)
    return there.get(as_titled(getattr(front, "title", "")), "")


def each_part(result, parts: Iterable[str]) -> list:
    """A breakdown that ended whole, as one result for each part it was to file: what a person
    confirmed by name is answered by name."""
    from dataclasses import replace

    return [replace(result, front=title, part=title, because=result.because or result.detail)
            for title in parts]
