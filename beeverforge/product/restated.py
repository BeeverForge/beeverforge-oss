"""Whether a yes that goes on talking only RESTATES what was proposed (the call of 2026-12-12).

THE CALL. The role proposed "record your decision on the card and ask the Tech Lead to queue it".
The person answered "Yes. Record the following decision on card #11 under my name and ask the Tech
Lead to queue and start #11 only", followed by the decision restated — and the role proposed the
same thing again, so a second "Yes, confirm" was needed. The word list reads a yes only when every
word of the message is an assent (`assent.asserts_assent`), which a restatement never is; the
model judge read the restatement as a change.

A RESTATEMENT IS READ HERE, BEFORE ANY JUDGE, by what it is made of:

- it OPENS with a yes — its first clause asserts assent, and the message asks no question;
- it names NO CARD the proposal does not carry, and every card the act is done to or none of them;
- every DICTATED TEXT it carries is the proposal's own — what is written on the record in the
  person's name (an instruction, a decision, a reason) is found in it word for word;
- EVERY OTHER WORD is one of a closed list, the words of THIS act (`assent.of_the_act`): no
  contrast, condition or time ("but", "instead", "mas", "em vez de") is one of them, and no word
  that refuses or holds back ("yes, no", "ok, para"). Up to fifteen words of any kind were let by,
  and "yes, tomorrow", "yes, wait", "sim, se a Ana concordar" and "yes, only the first two" each
  did the whole act.

THE ACT'S OWN ORDER WITH WHAT IT IS DONE TO, or that name alone, and no other word, is a yes to any
act (`consent.says_what_it_is_to`, the session's reader): "yes, write the instruction on #1". WHAT
TAKES SOMETHING AWAY IS RESTATED BY NOTHING ELSE: shown "close #1", "yes, start #1" and "yes, do #1"
closed it.

What this does not settle goes to the judge as before; a judge's "change" is proposed again ONCE,
saying only what changed (`engine._only_what_changed`). PURE.
"""

from __future__ import annotations

import re

#: What a staged entry carries in the person's words — written on the record as theirs.
_DICTATED = ("instruction", "decision", "reason", "text", "body", "new_title", "restated")

_QUOTES = "[\"'“”«»‘’`*]*"

#: The kinds whose yes takes something away.
_TAKES_AWAY = frozenset({"close", "drop", "supersede"})

#: Where a message's opening clause ends.
_CLAUSE = re.compile(r"[.,;:!—–\n]|\s-\s")


def _folded(text: str) -> str:
    return " ".join("".join(c if c.isalnum() or c == "#" else " " for c in
                            str(text or "").casefold()).split())


def _cards(entry: dict) -> set[str]:
    """Every card a staged entry carries — its own, the one it favours, what it waits for, and each
    item's of a batch — canonical."""
    from beeverforge.contracts.refs import canonical_ref

    out: set[str] = set()
    for item in [entry, *[i for i in entry.get("items") or [] if isinstance(i, dict)]]:
        for key in ("number", "in_favour_of", "for_card"):
            if item.get(key):
                out.add(canonical_ref(item[key]))
        out.update(canonical_ref(w) for w in item.get("depends_on") or [] if w)
        out.update(canonical_ref(n) for n in item.get("numbers") or [] if n)
    out.discard("")
    return out


def _dictated(entry: dict) -> list[str]:
    said = []
    for item in [entry, *[i for i in entry.get("items") or [] if isinstance(i, dict)]]:
        said += [str(item[k]) for k in _DICTATED if str(item.get(k) or "").strip()]
    return [s for s in dict.fromkeys(said) if len(_folded(s).split()) >= 3]


def _as_dictated(said: str) -> re.Pattern:
    """`said` as a message repeats it: word for word, whatever stands between them, with the marks
    it ends in and the quotes it is put in."""
    words = r"[\W_]+".join(map(re.escape, _folded(said).split()))
    ends = re.escape(re.search(r"[^\w\s]*$", said).group())
    return re.compile(rf"{_QUOTES}{words}(?:\s*{ends})?{_QUOTES}", re.IGNORECASE)


def _done_to(entry: dict) -> set[str]:
    """The cards the act is done to: not the ones it waits for, or is closed in favour of."""
    from beeverforge.contracts.refs import canonical_ref

    out = {canonical_ref(n) for item in [entry, *[i for i in entry.get("items") or []
                                                  if isinstance(i, dict)]]
           for n in [item.get("number"), *(item.get("numbers") or [])] if n}
    return out - {""}


def _held(entry: dict) -> list[dict]:
    """The acts one entry holds: several decisions of one kind, or several acts under one yes."""
    return [one for one in [*(entry.get("items") or []), *(entry.get("parts") or [])]
            if isinstance(one, dict)] if entry.get("kind") in ("batch", "together") else []


def _kinds(entry: dict) -> set[str]:
    """What a yes to `entry` does: its kind, or the kind of each act it holds."""
    return {kind for one in _held(entry) for kind in _kinds(one)} or {str(entry.get("kind") or "")}


def _things(entry: dict) -> tuple[tuple[str, str], ...]:
    """What the act is done to, as a message names it (`consent.names`)."""
    from beeverforge.product import consent
    from beeverforge.product.confirm import _ON_A_REQUIREMENT

    if held := _held(entry):
        return tuple(dict.fromkeys(thing for one in held for thing in _things(one)))
    of = "requirement" if entry.get("kind") in _ON_A_REQUIREMENT else "card"
    return tuple(consent.names(of, n) for n in entry.get("numbers") or [entry.get("number")] if n)


def _says_what_it_is_to(body: str, entry: dict) -> str:
    """How `body` is a yes that says, whole, what it is to (`consent.says_what_it_is_to`)."""
    from beeverforge.product import consent

    beside = [entry["in_favour_of"]] if entry.get("in_favour_of") else []
    return "" if len(kinds := _kinds(entry)) > 1 else consent.says_what_it_is_to(
        body, kind=next(iter(kinds)), things=_things(entry),
        instead=tuple(consent.names("card", n) for n in beside))


def names_it(text: str, entry: dict, *, between: list[str]) -> bool:
    """Whether a yes says what it is a yes to: the act's own order, the words it records, or the
    name of everything it is done to, unless one of the lines `between` it and the showing names
    the same ("should we build #1 first?", "yes, #1")."""
    from beeverforge.product import consent

    if _says_what_it_is_to(text, entry) == consent.BY_ORDER or any(
            consent.holds(text, said) for said in _dictated(entry)):
        return True
    things = _things(entry)
    return consent.names_all(text, things) and not consent.names_any(between, things)


def restates(text: str, entry: dict | None) -> bool:
    """Whether `text` is a yes to `entry` that only restates it — see the module."""
    from beeverforge.contracts.refs import canonical_ref, refs_written
    from beeverforge.language import assent
    from beeverforge.product import consent

    body = str(text or "").strip()
    if not entry or "?" in body or assent.says_it_is_to_do(body):
        return False
    kinds, how = _kinds(entry), _says_what_it_is_to(body, entry)
    if kinds & _TAKES_AWAY or how in (consent.BY_ORDER, consent.BY_NAME):
        return consent.plain_yes(body) or bool(how)
    if not assent.asserts_assent(_CLAUSE.split(body, maxsplit=1)[0]):
        return False
    left = body
    for said in _dictated(entry):
        left = _as_dictated(said).sub(" ", left)
    left = assent.only_words(left, names=True)
    if left is None:
        return False
    after_the_yes = _CLAUSE.split(left, maxsplit=1)[1:]
    rest = _folded(assent.without_what_joins("".join(after_the_yes)))
    named = {canonical_ref(r) for r in refs_written(body) if canonical_ref(r)}
    if not named <= _cards(entry) or (named and not _done_to(entry) <= named):
        return False
    # "#11 ONLY" beside every card there is takes nothing away
    rest = _ONLY.sub(lambda m: m.group(1) or " ", f" {rest} ")
    rest = _ITS_CARD.sub("", rest)
    # "#27 waits for #26", read by the place of each: the other way round is another wait
    waited = _cards(entry) - _done_to(entry)
    if any(canonical_ref(m.group(1)) not in waited for m in _WAITS_FOR.finditer(rest)):
        return False
    rest = _WAITS_FOR.sub(r"\1", rest)
    words = assent.of_the_act(*kinds)
    return all(w in words or canonical_ref(w) in named for w in rest.split())


#: "only #11", "#11 only", once every card the act is done to is named.
_ONLY = re.compile(r"(?<=\s)(?:only|só|apenas)\s+(?:(?:the|o|a)\s+)?(?=#)|"
                   r"(#\S+)\s+(?:only|só|apenas)(?=\s)")
#: …and "card #11", whose number says which, and the "que" of "regista que o #11 espera pelo #12".
_ITS_CARD = re.compile(r"\b(?:card|cartão|cartao|que(?=\s+(?:[oa]s?\s+)?#))\s+(?=#|[oa]s?\s+#)")
#: One card waiting for another. "Wait" and "espera" alone are said to the role ("sim, espera").
_WAITS_FOR = re.compile(
    r"\b(?:(?:waits?|waiting)\s+for|esperam?\s+(?:por|pel[oa]s?))\s+(?:the\s+)?(#\S+)")


__all__ = ["names_it", "restates"]
