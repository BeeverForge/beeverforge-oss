"""What a person is asked when the factory could not put a change and its base together (#1303).

THE PERSON WATCHING THE BOARD IS OFTEN NOT A DEVELOPER, and what a conflict asked of them was a git
rebase. It is asked only when every step is used, as one sentence with both cards and the files, and
its two answers are the factory's to carry out: try again, or skip the card. Pure text, in the
project's language: the runner asks it where its own passes did not settle the conflict, and the
merge watch where the pull request conflicts again after them.
"""

from __future__ import annotations

from beeverforge.contracts import ConflictRecord, DecisionRequest, canned
from beeverforge.contracts.decision import CONFLICT, SKIP, TRY_AGAIN
from beeverforge.techlead import voice

#: how many files, and how many cards, the sentence names before it counts the rest
_NAMED = 4


def _say(key: str, language: str | None, **params: object) -> str:
    return voice.say(voice.NARRATION, f"conflict.{key}", language, **params)


def _listed(names: list[str], language: str | None) -> str:
    more = len(names) - _NAMED
    return ", ".join(names[:_NAMED]) + (_say("more", language, count=more) if more > 0 else "")


def question(card: str, met: ConflictRecord, language: str | None) -> str:
    """The one sentence, ending in what is asked."""
    if met.kind != "conflict":
        return _say("asked.red", language, card=card)
    return _say("asked", language, card=card,
                theirs=_listed(met.cards, language) or _say("theirs", language),
                files=_listed([f"`{f}`" for f in met.files], language)
                or _say("files", language))


def asked(card: str, met: ConflictRecord, language: str | None, *,
          context: str = "") -> DecisionRequest:
    """The question with its two answers. `context` is what was tried."""
    return canned(CONFLICT, question(card, met, language), [
        (key, _say(key, language), _say(f"{key}.then", language)) for key in (TRY_AGAIN, SKIP)],
        default=TRY_AGAIN, context=context)


def answers(language: str | None) -> str:
    """How the question is answered, where it is read as text."""
    return _say("answers", language, retry=TRY_AGAIN, skip=SKIP)


def asked_by(decision: DecisionRequest | dict | None) -> str:
    """The question, when `decision` (a park's, as the model or as its mapping) is a conflict's."""
    said = decision.model_dump() if isinstance(decision, DecisionRequest) else (decision or {})
    return str(said.get("question") or "") if said.get("stage") == CONFLICT else ""
