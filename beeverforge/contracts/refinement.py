"""RefinementFinding — what the builder says it lacked, as data.

WHAT HAPPENED. Cards whose work is a document or an analysis ended, run after run, "the agent
finished its pass and changed nothing", and the sentence asked the card's author to "name the file
or behaviour that should change". The builder had stopped because the material the card relies on
was not where it could open it, and it had no way to say so: the only structured way out it knew
was a choice between options (`DecisionRequest`). So "the material I needed was missing", "the card
is already true" and "the card cannot be done" all read as one generic sentence nobody could act on.

THE SECOND WAY OUT. Beside the decision block, the builder's role (`org_defaults/roles/
executor.md`, "When the material the card needs is missing") gives it a MISSING-MATERIAL block,
the last fenced json block of its final message:

    {"missing_material": {"needed": "...", "looked": ["...", "..."], "unblocks": "..."}}

`parse_missing_material` reads it into a `RefinementFinding`: what it needed, where it looked and
what would unblock it, IN ITS OWN WORDS (bounded, never rewritten), plus `text`, the one sentence
the hold's note carries. The run then ends as needing refinement with this on
`RunResult.refinement_finding`. A run that changed nothing and gave no block carries None, and
its end says the builder gave no reason.

TOLERANT, NEVER RAISING, like `parse_decision`: a malformed block is no block, and the run ends as
it would have without one. A block whose `needed` is empty says nothing, and is no block either.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from pydantic import BaseModel, Field

#: The key the builder's block is written under — the one word that tells it from a decision block
#: (`question` / `options`) and from any other json an agent quotes.
MISSING_MATERIAL = "missing_material"

#: Bounds of each part, in characters — the builder's words are kept whole up to these, and cut
#: with a marker past them, never silently.
NEEDED_MAX = 600
UNBLOCKS_MAX = 600
LOOKED_MAX = 8
LOOKED_ITEM_MAX = 200

#: Who found it. Only the builder's block makes one today; the field is there so a later finder
#: (the reviewer, a gate) is never mistaken for the builder.
BY_THE_BUILDER = "builder"


class RefinementFinding(BaseModel):
    """THE CARD'S REFINEMENT FINDING: why a run could not deliver the card, as the builder said it.

    `needed`, `looked` and `unblocks` are the builder's own words, word for word (bounded); `text`
    is the sentence built from them that the hold note and the card's comment carry."""

    #: what the builder needed and could not find
    needed: str
    #: each place it looked: a path, a folder, a document
    looked: list[str] = Field(default_factory=list)
    #: what would unblock it: the document, the answer, or who could provide it
    unblocks: str = ""
    #: the finding as one sentence, quoting the three parts
    text: str = ""
    #: who found it (`BY_THE_BUILDER`)
    by: str = BY_THE_BUILDER


def _clip(value: object, limit: int, withhold: Callable[[str], str]) -> str:
    """One value as the builder wrote it, on one line, cut at `limit` with a marker. `withhold` RUNS
    BEFORE THE CUT: a credential cut in two has no shape left to recognise, and its first half
    would reach the card."""
    text = " ".join(withhold(str(value or "")).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def finding_text(needed: str, looked: list[str], unblocks: str) -> str:
    """The one sentence a finding is said in: the builder's words, quoted, never paraphrased."""
    where = ", ".join(f"`{place}`" for place in looked) if looked else "nowhere it could name"
    then = f"; what would unblock it: “{unblocks}”" if unblocks else ""
    return (f"the builder could not deliver it without material it did not have — it needed "
            f"“{needed}”; it looked in {where}{then}.")


def _blocks(text: str) -> list[str]:
    """The fenced json blocks of `text`, in order (the same reading `parse_decision` makes)."""
    blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if not blocks:  # maybe a bare object
        bare = re.search(r"\{[\s\S]*\"" + MISSING_MATERIAL + r"\"[\s\S]*\}", text)
        blocks = [bare.group(0)] if bare else []
    return blocks


def parse_missing_material(text: str, *,
                           withhold: Callable[[str], str] = str) -> RefinementFinding | None:
    """The builder's missing-material block in `text` — the LAST fenced json block carrying
    `missing_material` with a `needed` — as a `RefinementFinding`, or None when there is none.
    `withhold` takes the credentials out of each of the builder's words, by the run's own rule."""
    if not text:
        return None
    for raw in reversed(_blocks(text)):
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        block = data.get(MISSING_MATERIAL) if isinstance(data, dict) else None
        if not isinstance(block, dict):
            continue
        needed = _clip(block.get("needed"), NEEDED_MAX, withhold)
        if not needed:
            continue
        said = block.get("looked")
        places = said if isinstance(said, list) else [said] if said else []
        looked = [p for p in (_clip(x, LOOKED_ITEM_MAX, withhold) for x in places)
                  if p][:LOOKED_MAX]
        unblocks = _clip(block.get("unblocks"), UNBLOCKS_MAX, withhold)
        return RefinementFinding(needed=needed, looked=looked, unblocks=unblocks,
                                 text=finding_text(needed, looked, unblocks))
    return None
