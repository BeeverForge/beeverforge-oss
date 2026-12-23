"""The fronts a requirement's breakdown did not file, kept where the requirement is shown (#564).

A breakdown answers with a sentence per front it could not file — the vet refused it, the clock
ran out, the tracker failed — and on the panel that sentence was a toast, gone in seconds, while
the requirement's row went on looking like everything had been filed. The fronts not filed are a
loop of the ledger (`ledger.UNFILED`): opened when a breakdown ends leaving some out, and kept
until every part it records has an outcome that settles it.

A PART LEAVES THE LIST WITH `filed` (the card's ref) OR `covered` (an existing card, and the
criterion of it that covers the part, quoted), AND WITH NOTHING ELSE. One the breakdown could not
file stays, with why (`not_filed`); one it did not answer for stays, saying so
(`NOT_ANSWERED`). The first version closed the loop "whatever it filed": a requirement's part left
the list after 12 days with no card made and nothing recorded, and a person had to read the
requirement, three cards and the code to learn that cards covered it. Each part's outcome is kept
with the loop (`outcomes`), shown by the requirements read and handed to the product role, and
said in the breakdown's own message (`outcomes_said`). The requirements read carries them
(`catalog._product_requirements`), and the page shows them beside the retry.

WHAT THE ROW SHOWS OF THEM IS A COUNT AND A SHORT CAUSE, NEVER THE SENTENCE (#488). Pasted onto the
row, the sentences were hundreds of words nobody could act on; reduced to a count alone, the reason
was gone with the toast for a breakdown asked from the panel, which has no conversation behind it.
So each front left out also keeps its whole title and its short cause, the ones the breakdown's
summary says (`WriteResult.front` and `.because`, #487), and `left_out` reads them back.

AND WHAT THE CHECKS FOUND, WORD FOR WORD (`WriteResult.found`): "the operators were told" is the
cause a person reads, and it says nothing to whoever completes the breakdown. The row shows it one
click away, and the requirement's next breakdown is handed it (`ProductModule._parts_missing`).

AND THE PARTS A PERSON NAMED (`name`, `product/lacking.py`): a requirement may lack a part that no
breakdown left out. Confirmed by a yes, it is kept here like the others and marked, and the
breakdown that finds marked parts files those alone. The mark goes when that breakdown has answered
for the part, with no round left that asks for it again: the part it could not file stays, as one
left out, and the next breakdown is of the whole requirement. One that never answered for it, as a
breakdown that was running already, leaves the mark where it is.

NOBODY IS CHASED ABOUT THEM: the loop's owner is this module, not the product role, so no agenda,
sweep or reminder that reads the role's loops ever sees it.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from beeverforge.contracts.waiting import as_titled

log = logging.getLogger(__name__)

#: The owner of these loops — nobody's agenda.
OWNER = "breakdown"
#: How much of what the checks found is kept for one front.
FOUND_KEPT = 600
#: The outcome a loop closes with when a breakdown has settled every part it records, and when it
#: has settled some and a new loop keeps the rest.
ANSWERED = "every_part_answered"
PARTLY_ANSWERED = "some_parts_still_listed"
#: What became of a part recorded as missing, in the breakdown that followed.
FILED, COVERED, NOT_FILED, NOT_ANSWERED = "filed", "covered", "not_filed", "not_answered"
#: How much of a criterion or a cause an outcome keeps.
OUTCOME_KEPT = 300
#: The lines said when a requirement that is out of force has its parts with no card closed.
RETIRED_CLOSED = "BEEVERFORGE_UNFILED_RETIRED_CLOSED"
RETIRED_NO_CARRIER = "BEEVERFORGE_UNFILED_RETIRED_NO_CARRIER"


@dataclass(frozen=True)
class Retired:
    """A requirement that is out of force, and what carries its need: `carrier`, the requirement in
    force at the end of its chain of replacements, or None when nothing does (dropped with no
    replacement, replaced by one that was itself dropped, or by one that cannot be read)."""

    number: int
    carrier: int | None
    why: str

    @property
    def outcome(self) -> str:
        """How the loop for its parts ends: with why, never a bare "closed"."""
        if self.carrier is not None:
            return f"superseded_by_{self.carrier}"
        return "dropped" if self.why == "dropped" else "superseded_without_carrier"


def retirement(corpus, number: int) -> Retired | None:
    """Whether requirement `number` is out of force (superseded or dropped), by the record: None for
    one in force, proposed or observed too, and for one the corpus does not hold (not read is never
    "retired"). A requirement that is out of force asks nobody for its parts: what replaced it
    carries the need, and a chain that ends in a dropped text carries nothing."""
    by_number = getattr(corpus, "by_number", None)
    first = by_number(number) if callable(by_number) else None
    if first is None or getattr(first, "is_live", True):
        return None
    if getattr(first, "status", "") == "dropped":
        return Retired(int(number), None, "dropped")
    seen, current = {int(number)}, first
    while getattr(current, "superseded_by", None) is not None:
        following = by_number(current.superseded_by)
        if following is None or int(following.number) in seen:
            break
        seen.add(int(following.number))
        current = following
    if current is not first and getattr(current, "is_live", False):
        return Retired(int(number), int(current.number), f"superseded by {current.number}")
    hop = getattr(first, "superseded_by", None)
    return Retired(int(number), None, "superseded" if hop is None else
                   f"superseded by {hop}, which nothing in force carries")


def retired_of(corpus) -> dict[int, Retired]:
    """`{number: Retired}` for every requirement of `corpus` that is out of force."""
    found = (retirement(corpus, r.number) for r in getattr(corpus, "requirements", None) or ())
    return {r.number: r for r in found if r is not None}


def settle_retired(project, corpus) -> list[Retired]:
    """Close the open loops of parts with no card of every requirement that is out of force
    (`retirement`), each recorded with why (`Retired.outcome`), and return the ones closed. What
    replaced a requirement is read from its own record: its parts with no card are listed under its
    own number. RAISES when the ledger cannot be read or written; the caller says so, and the
    readers leave these requirements out all the same."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import UNFILED, close_by_observation, waiting

    name = getattr(project, "name", "") or str(project)
    retired = retired_of(corpus)
    open_now = [loop for loop in waiting(loop_store.read(name, strict=True), kind=UNFILED,
                                         owner=OWNER)
                if loop.subject.isdigit() and int(loop.subject) in retired]
    if not open_now:
        return []
    out = close_by_observation(open_now, {
        (UNFILED, loop.subject, loop.about): retired[int(loop.subject)].outcome
        for loop in open_now})
    if out:
        loop_store.write(name, out)
    closed = [retired[int(loop.subject)] for loop in open_now]
    for one in dict.fromkeys(closed):
        log.warning("%s project=%s req=%s — %s: its parts with no card ask nobody for anything",
                    RETIRED_CLOSED if one.carrier is not None else RETIRED_NO_CARRIER, name,
                    one.number, one.why)
    return closed


def _left_out(results) -> list:
    """The results of a breakdown that are fronts it did not file — never a card that landed,
    one that already existed, the module's verdict that nothing is to be built (#182), or that
    the product's code has not started (#992)."""
    return [r for r in results or []
            if not getattr(r, "ok", False) and not getattr(r, "nothing_to_build", False)
            and not getattr(r, "waits_for_code", False)
            and str(getattr(r, "detail", "") or "").strip()]


def not_filed(results) -> list[str]:
    """The module's sentence for each front a breakdown did not file (`_left_out`)."""
    return [str(getattr(r, "detail", "") or "").strip() for r in _left_out(results)]


def _one_line(value) -> str:
    return " ".join(str(value or "").split())


def _entry(kept) -> dict[str, str]:
    """One front's whole title and short cause, or two empty strings for what was not kept — and
    `found`, what the checks found against it, for a front they found something against."""
    kept = kept if isinstance(kept, dict) else {}
    found = _one_line(kept.get("found"))[:FOUND_KEPT]
    return {"front": _one_line(kept.get("front")), "why": _one_line(kept.get("why")),
            **({"found": found} if found else {}),
            **({"named": "yes"} if kept.get("named") else {}),
            **_identity(kept),
            **({"was": _one_line(kept.get("was"))} if kept.get("was") and _identity(kept)
               else {})}


def _identity(kept: dict) -> dict[str, str]:
    """`{"key": …}` when a part is known by the words it was FIRST recorded under and now goes by
    others (a person's rewording, `name`): the part is that key, whatever it is called. Nothing for
    a part that was never reworded — a record written before there was a key reads as it did."""
    key = _one_line(kept.get("key"))
    return {"key": key} if key and key != as_titled(_one_line(kept.get("front"))) else {}


def key_of(entry: dict) -> str:
    """The identity of the part `entry` records: the key it was first recorded under, else its words
    (`as_titled`). Two entries with the same key are one part."""
    return str(entry.get("key") or as_titled(entry.get("front", "")))


def _is_one_part(one: dict, other: dict) -> bool:
    """Whether two entries record one part: the same words, or one's key is the other's words or key
    (a reworded title keeps the key of the first wording)."""
    ours = {as_titled(one.get("front", "")), key_of(one)} - {""}
    theirs = {as_titled(other.get("front", "")), key_of(other)} - {""}
    return bool(ours & theirs)


def _why_not_filed(results) -> list[dict[str, str]]:
    """For each front a breakdown did not file, in `not_filed`'s order: its whole title and its
    short cause, as the breakdown's summary says them (`WriteResult.front`, `.because`, #487).
    `""` for what a result does not carry: a refusal of the whole breakdown names no front, and
    an older worker's result has neither."""
    return [_entry({"front": getattr(r, "part", "") or getattr(r, "front", ""),
                    "why": getattr(r, "because", ""), "found": getattr(r, "found", "")})
            for r in _left_out(results)]


def record(project, number: int, results, *, now: str | None = None,
           whole: bool = True) -> list[str]:
    """What the requirement's breakdown just left out, written over what the last one did, and what
    became of each part that was recorded as missing: one outcome for each (`outcomes`). A part
    leaves the list with `filed` or `covered` only; one the breakdown could not file stays with
    why, and one it did not answer for stays saying so. The loops that were open are closed, and
    one is opened for what is still listed — with the parts a person named that it did not file
    (`_with_the_named`). The loops close as `ANSWERED` when nothing is listed any more. Returns the
    fronts recorded. RAISES when the ledger cannot be written — the caller logs it; the cards
    stand.

    `whole=False` is for cards written apart from a breakdown (a session writes one, or two): they
    answer for themselves alone, and every other part stays as it was recorded (`_apart`)."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CLOSED, UNFILED, waiting

    name = getattr(project, "name", "") or str(project)
    subject = str(int(number))
    ts = now or datetime.now(UTC).isoformat()
    rows = loop_store.read(name)
    # THIS REQUIREMENT'S, BY THE KEY: every other requirement's fronts stay as they were
    open_now = [loop for loop in waiting(rows, kind=UNFILED, owner=OWNER)
                if loop.subject == subject and not loop.about]
    previous = _of_the_loops(open_now).get(int(number), [])
    apart = [] if whole else _apart(previous, results)
    previous = [part for part in previous if part not in apart]
    fresh = list(zip(not_filed(results), _why_not_filed(results), strict=True))
    left = _with_the_named(fresh, previous, results)
    answered, left = _answered_for(previous, left, fresh, results, project=project, ts=ts)
    left = [*apart, *left]
    kept = [*(o for o in _latest_outcomes(rows, subject) if o["outcome"] in (FILED, COVERED)
              and as_titled(o["front"]) not in {as_titled(a["front"]) for a in answered}),
            *(o for o in _latest_outcomes(rows, subject) if o["outcome"] not in (FILED, COVERED)
              and as_titled(o["front"]) in {as_titled(e["front"]) for _said, e in apart}),
            *answered]
    text = json.dumps(kept, ensure_ascii=False)
    out = [replace(loop, state=CLOSED, outcome=PARTLY_ANSWERED if left else ANSWERED,
                   context={**(loop.context or {}), "outcomes": text}) for loop in open_now]
    if left:
        out.append(_loop_of(subject, left, ts=ts, outcomes=text))
    if out:
        loop_store.write(name, out)
    return [sentence for sentence, _entry in left]


def _apart(previous, results) -> list[tuple[str, dict]]:
    """The parts of `previous` no result answers for. One that names no front is a breakdown that
    ended whole: no card will ever carry its title, so the first one that lands answers for it."""
    landed = any(getattr(r, "ok", False) and getattr(r, "ref", "") for r in results or ())
    return [(said, entry) for said, entry in previous
            if (_answer_of(results, as_titled(entry["front"])) is None if entry["front"]
                else not landed)]


def _answer_of(results, key: str):
    """The result of a breakdown that answers for the part `key`, a card first: by the part it
    says it is for, or by its own title."""
    mine = [r for r in results or ()
            if key in (as_titled(getattr(r, "part", "")), as_titled(getattr(r, "front", "")))]
    return next((r for r in mine if getattr(r, "ok", False) and getattr(r, "ref", "")),
                next(iter(mine), None))


def _cut(text) -> str:
    return _one_line(text)[:OUTCOME_KEPT]


def _answered_for(previous, left, fresh, results, *, project, ts: str):
    """`(outcomes, left)`: what became of each part in `previous`, and `left` with the parts that
    stay. `fresh` is what this breakdown said it did not file: a part among those stays with the
    cause it gave. A part no result answers for stays too, with `NOT_ANSWERED`'s words — it is
    added to `left` when nothing there carries it."""
    from beeverforge.product.voice import breakdown_said

    why_not = breakdown_said("because_not_answered", language=getattr(project, "language", None))
    said_again = {as_titled(e["front"]): e for _s, e in fresh if e["front"]}
    outcomes: list[dict[str, str]] = []
    unanswered: dict[str, tuple[str, dict]] = {}
    for said, entry in previous:
        if not entry["front"]:
            continue
        key, one = as_titled(entry["front"]), {"front": entry["front"], "at": ts,
                                               **_identity(entry),
                                               **({"was": entry["was"]} if entry.get("was")
                                                  and _identity(entry) else {})}
        hit = _answer_of(results, key)
        if hit is not None and getattr(hit, "ok", False) and getattr(hit, "ref", ""):
            outcomes.append({**one, "ref": str(hit.ref), **(
                {"outcome": COVERED, "criterion": _cut(getattr(hit, "criterion", ""))}
                if getattr(hit, "existed", False) else {"outcome": FILED})})
        elif key in said_again:
            outcomes.append({**one, "outcome": NOT_FILED,
                             "why": _cut(said_again[key]["why"] or entry["why"])})
        else:
            outcomes.append({**one, "outcome": NOT_ANSWERED, "why": why_not})
            unanswered[key] = (said, entry)
    present = {as_titled(e["front"]) for _s, e in left if e["front"]}
    stays = [(said, _entry({**e, "why": why_not})) if as_titled(e["front"]) in unanswered
             else (said, e) for said, e in left]
    stays += [(said, _entry({**entry, "why": why_not}))
              for key, (said, entry) in unanswered.items() if key not in present]
    return outcomes, stays


def _latest_outcomes(rows, subject: str) -> list[dict[str, str]]:
    """The outcomes the newest loop of requirement `subject` that kept some carries, open or
    closed: what each part recorded as missing has become, over the breakdowns that ran."""
    from beeverforge.memory.ledger import UNFILED, fold

    kept = [loop for loop in fold(rows) if loop.kind == UNFILED and loop.owner == OWNER
            and loop.subject == subject and (loop.context or {}).get("outcomes")]
    if not kept:
        return []
    text = max(kept, key=lambda loop: loop.ts).context["outcomes"]
    try:
        found = json.loads(text)
    except (ValueError, TypeError):
        log.warning("what became of the parts of requirement %r could not be read", subject)
        return []
    return [{k: str(v) for k, v in o.items()} for o in found
            if isinstance(o, dict) and o.get("front") and o.get("outcome")] \
        if isinstance(found, list) else []


def outcomes(project) -> dict[int, list[dict[str, str]]]:
    """Requirement number → what became of each part its breakdowns recorded as missing:
    `{"front", "outcome": filed | covered | not_filed | not_answered, "ref", "criterion", "why",
    "at"}`, the criterion of the covering card quoted. A requirement none was recorded for is not
    here. RAISES when the ledger cannot be read; the caller says so."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import UNFILED, fold

    name = getattr(project, "name", "") or str(project)
    rows = loop_store.read(name, strict=True)
    subjects = {loop.subject for loop in fold(rows)
                if loop.kind == UNFILED and loop.owner == OWNER and loop.subject.isdigit()}
    found = {int(sub): _latest_outcomes(rows, sub) for sub in subjects}
    return {n: o for n, o in found.items() if o}


def outcomes_said(project, number: int, *, language: str | None = None) -> str:
    """What became of each part requirement `number` was recorded as lacking, one sentence each, in
    `language` — "" for none, and for a ledger that cannot be read (said in the log)."""
    from beeverforge.product.voice import breakdown_said

    try:
        kept = outcomes(project).get(int(number), [])
    except Exception as exc:  # noqa: BLE001 — the breakdown's own message stands without it
        log.warning("BEEVERFORGE_PRODUCT_UNFILED_UNREAD project=%s req=%s (%s) — what became of "
                    "its missing parts is not said", getattr(project, "name", "?"), number,
                    str(exc)[:160])
        return ""
    lines = []
    for o in kept:
        say = {"part": o["front"], "reworded": (
            breakdown_said("reworded", was=o["was"], language=language) if o.get("was") else ""),
               "ref": o.get("ref", ""), "criterion": o.get("criterion", ""),
               "why": o.get("why", "")}
        key = {FILED: "part_filed", NOT_FILED: "part_not_filed", NOT_ANSWERED: "part_not_answered",
               COVERED: "part_covered" if o.get("criterion") else "part_covered_whole"}.get(
                   o["outcome"])
        if key:
            lines.append(breakdown_said(key, language=language, **say))
    return " ".join(lines)


def _loop_of(subject: str, parts: list[tuple[str, dict]], *, ts: str, outcomes: str = ""):
    """The loop that keeps `parts`: each front's sentence, and beside it its title and short cause
    (#488), which is what the row shows."""
    from beeverforge.memory.ledger import UNFILED, open_loop

    loop = open_loop(UNFILED, subject, owner=OWNER, ts=ts, context={
        "fronts": json.dumps([sentence for sentence, _ in parts], ensure_ascii=False),
        "why": json.dumps([entry for _, entry in parts], ensure_ascii=False)})
    # WHAT BECAME OF EACH PART RECORDED, beside the parts that stay (`outcomes`)
    return replace(loop, context={**loop.context, "outcomes": outcomes}) if outcomes else loop


def _with_the_named(left: list[tuple[str, dict]], kept: list[tuple[str, dict]],
                    results) -> list[tuple[str, dict]]:
    """`left`, what a breakdown did not file, with the parts of `kept` a person named that it has no
    card for. Each keeps its mark unless a result answered for it (`WriteResult.part`) and no other
    round asks for it again (`retry`). Beside those, a refusal of the whole breakdown, which names
    no front, is no part."""
    named = {as_titled(e["front"]): (said, e) for said, e in kept if e.get("named")}
    has_a_card = {as_titled(t) for r in results or () if getattr(r, "ok", False)
                  for t in (getattr(r, "part", ""), getattr(r, "front", ""))}
    answered = {as_titled(getattr(r, "part", "")) for r in results or ()
                if not getattr(r, "retry", False)}
    said_again = {as_titled(e["front"]) for _said, e in left}
    stay = [v for key, v in named.items() if key not in has_a_card | said_again]
    marked = set(named) - answered
    return [*((said, _entry({**e, "named": as_titled(e["front"]) in marked}))
              for said, e in left if e["front"] or not stay), *stay]


def name(project, number: int, titles, *, language: str | None = None,
         now: str | None = None) -> None:
    """The parts `titles` a person confirmed that requirement `number` lacks, kept where its next
    breakdown reads them. A LOOP OF ITS OWN, beside what the last breakdown left out: nothing is
    read and written back, so a breakdown ending at the same moment loses none of them. RAISES
    when the ledger did not take it: the caller starts nothing, because the breakdown would then be
    the whole one."""
    from beeverforge.memory import store as loop_store
    from beeverforge.product.voice import breakdown_said

    titles = list(titles)
    again = _rewordings_of_the_recorded(project, number, titles)
    parts = [(breakdown_said("named", title=title, language=language),
              _entry({"front": title, "named": True,
                      "key": key_of(again[title]) if title in again else "",
                      "was": (again[title].get("was") or again[title]["front"])
                      if title in again else "",
                      "why": breakdown_said("because_named", language=language)}))
             for title in titles]
    wrote = loop_store.write(getattr(project, "name", "") or str(project), [
        _loop_of(str(int(number)), parts, ts=now or datetime.now(UTC).isoformat())])
    if not wrote:
        raise RuntimeError("the ledger did not keep the parts")


def _rewordings_of_the_recorded(project, number: int, titles: list[str]) -> dict[str, dict]:
    """`{a title among `titles`: the entry of the part of requirement `number` already recorded that
    it rewords}` (`lacking.rewordings`) — so naming a part in other words is the same part in the
    record. A record that cannot be read pairs nothing, said in the log: the title is then a part
    of its own."""
    from beeverforge.product import lacking

    try:
        entries = {e["front"]: e for _s, e in _open(project).get(int(number), []) if e["front"]}
    except Exception as exc:  # noqa: BLE001 — the part is kept under its own words
        log.warning("BEEVERFORGE_PRODUCT_UNFILED_UNREAD project=%s req=%s (%s) — a part named in "
                    "other words is not matched to one already recorded",
                    getattr(project, "name", "?"), number, str(exc)[:160])
        return {}
    pairs = lacking.rewordings(titles, list(entries), ignore=lacking.domain_of(project, number))
    return {title: entries[recorded] for title, recorded in pairs.items()}


def _kept_why(text, subject) -> list:
    """What a loop kept of why its fronts were not filed — `[]` for a loop written before the
    cause was kept, and for one whose record of it cannot be read, which the log says: the count
    stands either way."""
    try:
        kept = json.loads(text or "[]")
    except (ValueError, TypeError):
        kept = None
    if not isinstance(kept, list):
        log.warning("why the fronts of requirement %r were not filed could not be read; the row "
                    "says how many, with no reason", subject)
        return []
    return kept


def _open(project) -> dict[int, list[tuple[str, dict]]]:
    """Requirement number → each part of it with no card, its sentence and its `_entry`, for every
    requirement that has some. RAISES when the ledger cannot be read."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import UNFILED, waiting

    return _of_the_loops(waiting(loop_store.read(getattr(project, "name", "") or str(project)),
                                 kind=UNFILED, owner=OWNER))


def _of_the_loops(loops) -> dict[int, list[tuple[str, dict]]]:
    """`_open`, of `loops`: what a breakdown left out and what a person named are two loops of one
    requirement, and a part in both is one part — marked, with what the checks found."""
    out: dict[int, list[tuple[str, dict]]] = {}
    for loop in loops:
        context = loop.context or {}
        try:
            fronts = [str(f) for f in json.loads(context.get("fronts") or "[]") if str(f).strip()]
            why = _kept_why(context.get("why"), loop.subject)
            parts = out.setdefault(int(loop.subject), [])
        except (ValueError, TypeError):
            log.warning("an unreadable unfiled-fronts loop for requirement %r was skipped",
                        loop.subject)
            continue
        for i, sentence in enumerate(fronts):
            entry = _entry(why[i] if i < len(why) else None)
            same = next((at for at, (_s, e) in enumerate(parts)
                         if e["front"] and entry["front"] and _is_one_part(e, entry)), None)
            if same is None:
                parts.append((sentence, entry))
            else:
                # THE WORDS A PERSON GAVE THE PART (the entry that carries a key) are its title
                said, kept = parts[same]
                newer = entry if entry.get("key") and not kept.get("key") else kept
                older = kept if newer is entry else entry
                parts[same] = (sentence if newer is entry else said,
                               _entry({**older, **newer}))
    return out


def open_fronts(project) -> dict[int, list[str]]:
    """Requirement number → the fronts its last breakdown did not file, for every requirement that
    has some. RAISES when the ledger cannot be read; the caller says so."""
    return {number: [sentence for sentence, _entry in parts]
            for number, parts in _open(project).items()}


def named(project, number: int) -> list[str]:
    """The parts of requirement `number` a person confirmed it lacks (`name`) that no breakdown has
    answered for, in the order named. RAISES when the ledger cannot be read: "nobody named any" is
    what makes a breakdown the whole one."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import UNFILED, waiting

    rows = loop_store.read(getattr(project, "name", "") or str(project), strict=True)
    kept = _of_the_loops(waiting(rows, kind=UNFILED, owner=OWNER)).get(int(number), [])
    return [e["front"] for _said, e in kept if e.get("named")]


def left_out(project) -> dict[int, list[dict[str, str]]]:
    """Requirement number → one `{"front", "why"}` for each front its last breakdown did not file:
    the front's whole title and its short cause, never the sentence (#488), with `found` beside them
    when the checks found something against it.

    ONE ENTRY PER FRONT `open_fronts` COUNTS, so the row's count and its reasons cannot disagree. A
    front whose cause was not kept — a loop written before it was, a refusal of the whole
    breakdown — is an entry of two empty strings, and the page says no short reason was recorded.
    RAISES when the ledger cannot be read; the caller says so."""
    return {number: [entry for _sentence, entry in parts]
            for number, parts in _open(project).items()}
