"""What holds a merge for a person, in words: one sentence for every surface that says it - the
reply on a held card, the job's own page, and the refusal a Tech Lead's session is given.

PURE: the hold as it was named where it was decided (`orchestrator/merge_policy.py::hold_of`, a
`MergeHold` or its dump) in, a clause in the project's language out."""

from __future__ import annotations

from beeverforge.techlead.voice import NARRATION, say

#: `MergeHold.kind` of every hold of the policy, in the order it asks them.
KINDS = ("policy", "checks", "rejected", "not-met", "by-hand", "not-proven", "not-verified",
         "review-unread", "suppression", "suppression-unread", "loosened", "risk", "protected",
         "floor", "diff", "tests", "class-unresolved", "class", "knowledge", "look")
#: …and what a Tech Lead's session is also held by: what a reading after a pass did not measure
#: again, and a policy that could not be read.
OF_A_SESSION = ("tests-uncounted", "knowledge-unread", "policy-unread")
#: …and a verdict read again whose first decision was too long to be handed to the box that reads.
NOT_DECIDED_AGAIN = "decision-unsent"
#: The merge is a person's because something was pushed after the review: `what` is why
#: (`contracts.run.WHY_A_PERSON_MERGES`) and the detail its sentence names.
AFTER_A_PASS = "after-a-pass"

#: THE HOLDS THAT ARE THE PROJECT'S OWN RULE FOR ITS PEOPLE: its merges are a person's, a criterion
#: a person said they verify by hand, what it calls risky, protected or not described, a look before
#: the merge. No pass takes one away, so it is theirs at once; every other hold is about the change
#: or about what could not be read of it, which the Tech Lead's session looks at before them.
THE_PEOPLES = frozenset({"policy", "by-hand", "risk", "protected", "class", "knowledge", "look"})
#: …and those of them that nothing pushed since can have changed.
_WHATEVER_IS_PUSHED = frozenset({"policy", "by-hand", "look"})

#: What releases each hold, by the voice line that says it; a hold not named here is released by a
#: person who reads the change and merges it. The policy's own says already that a person merges.
_RELEASED_BY = {
    "checks": "checks", "checks-none": "checks", "rejected": "change",
    "not-met": "change", "by-hand": "by-hand", "not-proven": "proof", "not-verified": "proof",
    "review-unread": "review", "suppression": "give-back", "suppression-unread": "give-back",
    "loosened": "give-back", "tests": "give-back", "look": "look",
}

#: How many paths or lines are named before they are counted.
_SHOWN = 4


def a_persons(hold, *earlier) -> bool:
    """Whether `hold` (a `MergeHold`, its dump, or None) is a rule of the project for its people.
    `earlier` are the holds named on what was read before: after a pass the last reading names the
    pass, and a rule that stands whatever is pushed still holds under it."""
    def kind(one) -> str:
        return str((one.get("kind") if isinstance(one, dict) else getattr(one, "kind", "")) or "")

    return kind(hold) in THE_PEOPLES or any(kind(h) in _WHATEVER_IS_PUSHED for h in earlier)


def said(hold, language: str | None = None) -> str:
    """The clause for `hold` with what releases it, or "" for none and for a kind this module has
    no words for."""
    if hold is None:
        return ""
    facts = hold if isinstance(hold, dict) else hold.model_dump()
    kind, what = str(facts.get("kind") or ""), [str(w) for w in facts.get("what") or []]
    if kind == AFTER_A_PASS:
        because = say(NARRATION, f"job.after-a-pass.because.{what[0]}", language,
                      detail=what[1] if len(what) > 1 else "")
        return _released(because, kind, language)
    if kind not in (*KINDS, *OF_A_SESSION, NOT_DECIDED_AGAIN):
        return ""
    if kind == "checks" and not what:
        kind = "checks-none"
    shown = ", ".join(what[:_SHOWN]) + (f" (+{len(what) - _SHOWN})" if len(what) > _SHOWN else "")
    line = "not-verified.which" if kind == "not-verified" and what else kind
    clause = say(NARRATION, f"merge.held.{line}", language, what=shown or "-", n=facts.get("n"),
                 total=facts.get("total"))
    out = _released(clause, kind, language)
    if waits := facts.get("undeferred"):
        out += " — " + say(NARRATION, f"merge.undeferred.{waits.get('why')}", language,
                           criterion=waits.get("criterion"), card=waits.get("card"))
    return out


def _released(clause: str, kind: str, language: str | None) -> str:
    if kind == "policy":
        return clause
    how = say(NARRATION, f"merge.released.{_RELEASED_BY.get(kind, 'read')}", language)
    return say(NARRATION, "merge.released", language, held=clause, how=how)


__all__ = ["AFTER_A_PASS", "KINDS", "NOT_DECIDED_AGAIN", "OF_A_SESSION", "THE_PEOPLES", "a_persons",
           "said"]
