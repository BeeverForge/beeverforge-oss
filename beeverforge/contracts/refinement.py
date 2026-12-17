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
`RunResult.refinement_finding`, and the end does not park: the job ends, the card goes back to the
backlog awaiting refinement with these parts on its record, and the product owner's question is
built from them, word for word (`runtime/endings.py::route`). A run that changed nothing and gave
no block carries None, and its end says the builder gave no reason.

TOLERANT, NEVER RAISING, like `parse_decision`: a malformed block is no block, and the run ends as
it would have without one. A block whose `needed` is empty says nothing, and is no block either.

THE CAUSE OF AN END WITHOUT DELIVERY LIVES HERE TOO (`classify`, `owner_of`), in one place: whether
it is the card's own content, a capability this deployment lacks, something broken around the run,
or a builder that gave no reason — and so whose it is. Sending a platform's failure to the product
owner as a refinement asks a person to rewrite a card that was never the problem.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from pydantic import BaseModel, Field

from beeverforge.contracts.state import JobState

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
    is the sentence built from them that the hold note, the card's comment and the product owner's
    question carry. Read by whatever routes a needs-refinement end (the product owner's refinement
    conversation): it takes `text` to the requester, and the three parts when it drafts a correction
    of the card."""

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

    def parts(self) -> dict:
        """The finding as the card's record keeps it and the product owner's question is built
        from it (`parts_of`): the three parts and who found it — never `text`, whose frame is one
        language's, while the parts are the builder's own words."""
        return {"needed": self.needed, "looked": list(self.looked), "unblocks": self.unblocks,
                "by": self.by}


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


def parts_of(found: object) -> dict | None:
    """A finding's parts (`RefinementFinding.parts`) from whatever carried it — the finding itself,
    the mapping a park's payload or an activity's input holds, or nothing — bounded as the block
    was read, so a record never keeps more than a block may say. None when it names nothing it
    needed: that is no finding."""
    if found is None:
        return None
    if isinstance(found, RefinementFinding):
        found = found.parts()
    if not isinstance(found, dict):
        return None
    needed = _clip(found.get("needed"), NEEDED_MAX, str)
    if not needed:
        return None
    said = found.get("looked")
    places = said if isinstance(said, (list, tuple)) else [said] if said else []
    return {"needed": needed,
            "looked": [p for p in (_clip(x, LOOKED_ITEM_MAX, str) for x in places)
                       if p][:LOOKED_MAX],
            "unblocks": _clip(found.get("unblocks"), UNBLOCKS_MAX, str),
            "by": _clip(found.get("by"), 40, str) or BY_THE_BUILDER}


# ── why it was not delivered, and whose that is ─────────────────────────────────────────────────

#: THE CAUSE OF AN END WITHOUT DELIVERY — a run that delivered nothing, or a start check that
#: would not start the card — in the four classes a deployment acts on:
#:
#:   card content         the card's own text is the problem: material nobody filed, a criterion
#:                        nobody can prove, a size, a deliverable that is not the builder's.
#:   platform capability  a kind of work or of material this deployment cannot do: a box that
#:                        cannot be lent the product's documents.
#:   environment          something around this run was broken and the card is not the reason:
#:                        the product's documents could not be read.
#:   no reason            the builder changed nothing and did not say why.
CARD_CONTENT = "card-content"
PLATFORM_CAPABILITY = "platform-capability"
ENVIRONMENT = "environment"
NO_REASON = "no-reason"
#: …and the one a start door finds BEFORE any run (ready-before-the-lane §3): the card needs
#: another card's delivery first — a TRUE WAIT, which is a decision about what it waits for
#: (`runtime/waits.py`), never a refinement and never the operators'. No run's end is classed so.
WAIT = "wait"
CAUSES = (CARD_CONTENT, PLATFORM_CAPABILITY, ENVIRONMENT, NO_REASON, WAIT)

#: WHOSE EACH CAUSE IS. The product owner refines a card with its requester; the people who run
#: the deployment repair what the card never caused. "No reason" is the product owner's, said as
#: that: nothing says the platform failed, and the person who knows what the card means is the one
#: who can tell an empty pass from a card that is already true.
PRODUCT_OWNER = "product-owner"
OPERATORS = "operators"
#: A wait is decided by the Tech Lead (#1025), and a person overrules it through the card's door.
TECH_LEAD = "tech-lead"
_OWNER = {CARD_CONTENT: PRODUCT_OWNER, NO_REASON: PRODUCT_OWNER,
          PLATFORM_CAPABILITY: OPERATORS, ENVIRONMENT: OPERATORS, WAIT: TECH_LEAD}


def classify(*, finding: RefinementFinding | None = None, changed_nothing: bool = False,
             product_unread: str = "", box_cannot_lend: bool = False) -> str:
    """THE ONE PLACE THE CAUSE IS DECIDED, from facts and never from a note's prose.

    `changed_nothing`: the pass left the tree as it found it. `finding`: the builder's
    missing-material block, when it gave one. `product_unread`: why this run was not lent the
    product's documents it should have had (`runtime/product_material.py`), `""` when it was lent
    them or the project has none; `box_cannot_lend`: the reason is the box, which has no way to
    open a directory read only beside the code.

    A RUN THAT WAS NOT LENT THE PRODUCT'S DOCUMENTS NEVER BLAMES THE CARD FOR DELIVERING NOTHING:
    whatever the builder said it lacked, nobody can tell whether the card lacks it. Every other end
    that says the card cannot be built as written — a builder's finding with the documents in
    reach, a spec, a size — is the card's content."""
    if changed_nothing and (product_unread or box_cannot_lend):
        return PLATFORM_CAPABILITY if box_cannot_lend else ENVIRONMENT
    if changed_nothing and finding is None:
        return NO_REASON
    return CARD_CONTENT


def owner_of(cause: str) -> str:
    """Whose `cause` is. A cause this build does not know is read as the card's content, as every
    needs-refinement end was before causes were declared."""
    return _OWNER.get(str(cause or ""), PRODUCT_OWNER)


def cause_of(result: object) -> str:
    """The cause `result` declares (`RunResult.refinement_cause`) — for a needs-refinement end
    that declares none, or one this build does not know (a result written before causes, an older
    box), the card's content. `""` for a result that is no end of this kind."""
    declared = str(getattr(result, "refinement_cause", "") or "")
    if declared in CAUSES:
        return declared
    return CARD_CONTENT if getattr(result, "state", None) == JobState.NEEDS_REFINEMENT else ""


def goes_to_the_product_owner(result: object) -> bool:
    """Whether `result` is an end the PRODUCT OWNER takes up, so the job ends and holds nothing:
    it needs refinement, asks no decision of the run (a park with a decision is about the run), and
    its cause is one the product owner owns. An end whose cause is the operators' is never put to
    the product owner as a refinement, whatever state it arrived in."""
    return (getattr(result, "state", None) == JobState.NEEDS_REFINEMENT
            and not getattr(result, "decision", None)
            and owner_of(cause_of(result)) == PRODUCT_OWNER)
