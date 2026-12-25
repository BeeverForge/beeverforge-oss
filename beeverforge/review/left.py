"""What a new review of a change the factory corrected leaves to a person, in words: one sentence
for the card, the gate and whoever reads either, in the project's language.

PURE: `contracts.run.LeftToAPerson` in (a key and what it names), a clause out. The words are in
`techlead/voice.py`, `left.<key>`, in every language the platform speaks."""

from __future__ import annotations

from collections.abc import Sequence

from beeverforge.contracts.run import LeftToAPerson
from beeverforge.policy import switched_off
from beeverforge.techlead.voice import NARRATION, say

#: What a correction did itself, which no further pass undoes: the merge is a person's whatever is
#: settled after it.
OF_THE_CORRECTION = ("pass-tests", "pass-switched-off", "pass-tests-gone", "pass-checks",
                     "pass-suppression", "pass-protected", "pass-unread")
#: What the new review could not look at, or did not approve.
OF_THE_READING = ("not-approved", "review-unread", "commit", "part", "documents", "no-setup",
                  "tests-uncounted", "class-unresolved", "scope")
#: What the project's own policy leaves to a person of any change.
OF_THE_POLICY = ("policy", "checks", "not-met", "by-hand", "not-proven", "suppression", "loosened",
                 "risk", "protected", "unread", "knowledge", "look", "rules")
KEYS = OF_THE_CORRECTION + OF_THE_READING + OF_THE_POLICY

#: The ones that name criteria by their number on the card.
_CRITERIA = frozenset({"not-met", "by-hand", "not-proven"})
#: How many reasons are said, and how many things each names, before the rest is counted.
_REASONS, _NAMED = 3, 4


def by_the_correction(left: Sequence[LeftToAPerson] | None) -> bool:
    """Whether what a correction did itself is among what is left to a person."""
    return any(x.why in OF_THE_CORRECTION for x in left or ())


def said(left: Sequence[LeftToAPerson], language: str | None = None) -> str:
    """Why the merge is a person's, as a clause that follows "because"."""
    def named(x: LeftToAPerson) -> str:
        why = say(NARRATION, f"left.{x.why}", language)
        also = ""
        if d := x.undeferred:
            also = " — " + say(NARRATION, f"merge.undeferred.{d.why}", language,
                               criterion=d.criterion, card=d.card)
        if not x.what:
            return why + also
        if x.why == "pass-switched-off":
            what = "; ".join(switched_off.said(w, language) for w in x.what[:_NAMED])
        else:
            what = ", ".join(x.what[:_NAMED]) if x.why in _CRITERIA else ", ".join(
                f"`{w}`" for w in x.what[:_NAMED])
        more = max(x.n, len(x.what)) - _NAMED
        return f"{why} ({what}" + (
            say(NARRATION, "left.more", language, n=more) if more > 0 else "") + ")" + also

    return "; ".join(named(x) for x in left[:_REASONS])


__all__ = ["KEYS", "OF_THE_CORRECTION", "by_the_correction", "said"]
