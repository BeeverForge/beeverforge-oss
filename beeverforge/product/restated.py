"""Whether a yes that goes on talking only RESTATES what was proposed (the call of 2026-12-12).

THE CALL. The role proposed "record your decision on the card and ask the Tech Lead to queue it".
The person answered "Yes. Record the following decision on card #11 under my name and ask the Tech
Lead to queue and start #11 only", followed by the decision restated — and the role proposed the
same thing again, so a second "Yes, confirm" was needed. The word list reads a yes only when every
word of the message is an assent (`assent.asserts_assent`), which a restatement never is; the
model judge read the restatement as a change.

A RESTATEMENT IS READ HERE, BEFORE ANY JUDGE, by what it is made of:

- it OPENS with a yes — its first clause asserts assent, and the message asks no question;
- it names NO CARD the proposal does not carry;
- every DICTATED TEXT it carries is the proposal's own — what is written on the record in the
  person's name (an instruction, a decision, a reason) is found in it word for word, or it repeats
  none; text of its own beside a proposal that dictates some is a change;
- it says NOTHING THAT CHANGES IT — no contrast or condition (`assent.CHANGES`: "but", "instead",
  "except", "mas", "em vez de"…), outside the proposal's own words.

What this does not settle goes to the judge as before; a judge's "change" is proposed again ONCE,
saying only what changed (`engine._only_what_changed`). PURE.
"""

from __future__ import annotations

import re

#: What a staged entry carries in the person's words — written on the record as theirs.
_DICTATED = ("instruction", "decision", "reason", "text", "body", "new_title", "restated")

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


def restates(text: str, entry: dict | None) -> bool:
    """Whether `text` is a yes to `entry` that only restates it — see the module."""
    from beeverforge.contracts.refs import canonical_ref, refs_written
    from beeverforge.language import assent

    body = str(text or "").strip()
    if not entry or not body or "?" in body:
        return False
    opening = _CLAUSE.split(body, maxsplit=1)[0]
    if not assent.asserts_assent(opening):
        return False
    rest = _folded(body[len(opening):])
    for said in _dictated(entry):
        rest = rest.replace(_folded(said), " ")
    named = {canonical_ref(r) for r in refs_written(body) if canonical_ref(r)}
    if not named <= _cards(entry):
        return False
    if any(w in rest.split() or (" " in w and w in rest) for w in assent.changes()):
        return False
    # TEXT OF ITS OWN beside a proposal that dictates some: a word that is neither a card, nor an
    # act's word, nor one of the proposal's own — the decision said differently is a change
    if _dictated(entry) and _a_text_of_its_own(rest, entry):
        return False
    # …and beside one that dictates none, a restatement names its act in a few words ("yes, go
    # ahead with #11"); a paragraph is something else, and the judge reads it
    if not _dictated(entry) and len([w for w in rest.split() if not w.startswith("#")]) > _BARE:
        return False
    return True


#: How many words a restatement of an act that dictates no text says beside its yes.
_BARE = 15


#: How many words of its own a restatement may say beside a proposal that dictates a text — the
#: description of the act ("record the following decision on card #11 under my name and ask the
#: Tech Lead to queue and start #11 only" is 22). A new decision is longer than its act's name.
_OWN_WORDS = 30


def _a_text_of_its_own(rest: str, entry: dict) -> bool:
    """Whether what is left of a restatement, its cards and the proposal's own words taken out,
    still carries a sentence the proposal's dictated text does not — a text of its own."""
    known = set(_folded(" ".join(_dictated(entry))).split())
    left = [w for w in rest.split() if not w.startswith("#") and not w.isdigit()]
    unknown = [w for w in left if w not in known]
    return len(unknown) > _OWN_WORDS or (bool(unknown) and _changes_the_text(rest, entry))


def _changes_the_text(rest: str, entry: dict) -> bool:
    """A long run of words that overlaps the dictated text without being it: the text, edited."""
    dictated = [_folded(s).split() for s in _dictated(entry)]
    words = rest.split()
    for text in dictated:
        shared = sum(1 for w in set(words) if w in set(text))
        if shared >= max(3, len(set(text)) // 2):
            return True
    return False


__all__ = ["restates"]
