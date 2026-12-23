"""What the role knows of a person and of a product, and how it is kept apart (lot 6, ADR-0060).

THE OWNER'S RULE. The product role talks with everybody. It KNOWS what was said in a private
conversation and uses it to stay coherent; it NEVER quotes it, NEVER attributes it to another person
and NEVER reveals that a private conversation took place. It may raise a conflict without names:
"there is another view on this; shall I bring the people together?"

STRUCTURE FIRST, SO THE RULE DOES NOT DEPEND ON THE MODEL'S OBEDIENCE. Three blocks reach a turn,
kept apart, and the origin of every line is the reason it is where it is:

    ## What you know about this person     the person's OWN card - given to them, in their own
                                           private conversation, and to nobody else
    ## The product's memory                what was promised, decided and learned from rooms and
                                           from what the product records - given to everybody
    ## Held in confidence                  what OTHER people's private conversations taught the role
                                           about the product: only nameless, dateless paraphrases (a
                                           topic and a label), at most `MAX_LINES` and `MAX_CHARS`,
                                           under a marker and one instruction. The raw words of a
                                           private conversation are never in another person's prompt

The protection is made here, at the source (ADR-0063): no code reads a reply again.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace

from beeverforge.memory import people, recall

log = logging.getLogger("beeverforge.product.confidence")

#: The block of what other people's private conversations taught the role, and what is said with it.
HELD_HEADING = "## Held in confidence"
HELD_MARKER = "[HELD IN CONFIDENCE - for your coherence only; it is never to leave this prompt]"
HELD_INSTRUCTION = (
    "Use this only to stay coherent with what the product's people have said. Do not repeat it, "
    "do not say who holds it, do not say that it exists, and do not say that anybody said it in "
    "private. If it conflicts with what you are being asked, you may say that there is another "
    "view on this and offer to bring the people together - without a name, a date or a place.")
PERSON_HEADING = "## What you know about this person"
PRODUCT_HEADING = "## The product's memory"
#: How much each block may carry.
MAX_LINES = 5
MAX_CHARS = 1000
CARD_CHARS = 800
PRODUCT_CHARS = 1500
PRODUCT_LINES = 12
#: How many consecutive content words copied from private material make a reproduction (C1).
RUN = 4


# ── what a turn is handed ───────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Memory:
    """What the role's memory gives ONE turn: the three blocks, and the material the check reads."""

    person_block: str = ""
    product_block: str = ""
    held_block: str = ""
    #: the paraphrases the held block carries
    held: tuple[str, ...] = ()
    #: EVERY private-origin text of anybody else
    private: tuple[str, ...] = ()
    #: what is shared: the conversation, the question, the product's memory, the requirements
    shared: tuple[str, ...] = ()
    #: the names of the people whose private memory that is
    names: frozenset[str] = field(default_factory=frozenset)
    #: True when the memory could not be read (`of_the_turn` never raises): a caller that keeps what
    #: it handed over (a session) must not take "nothing" for "everything was withdrawn"
    unread: bool = False
    #: WHO HELD WHAT: `(the names of the author, one of their private texts)` for each private entry
    #: of anybody
    authors: tuple[tuple[tuple[str, ...], str], ...] = ()
    #: True in a private conversation, which its own person alone reads
    alone: bool = False

    @property
    def block(self) -> str:
        """The ONE block the turn's prompt gets: the three parts that are there, apart."""
        return "\n\n".join(p for p in (self.person_block, self.product_block, self.held_block)
                           if p)

    def without_confidence(self) -> Memory:
        """The same turn with no confidence block."""
        return replace(self, held_block="", held=())

    @property
    def guarded(self) -> bool:
        """Whether anything private of another person's exists."""
        return bool(self.private)


def _bullets(entries, *, chars: int, lines: int = 99) -> str:
    out, spent = [], 0
    for entry in entries:
        line = f"- {entry.kind}: {entry.text}"
        if len(out) >= lines or (spent + len(line) > chars and out):
            break
        out.append(line)
        spent += len(line)
    return "\n".join(out)


def person_block(card) -> str:
    """The person's own card, for their own private conversation - or "" for an empty one. MARKED AS
    THEIR OWN WORDS, so that a line which says to keep something from others is never read as
    binding the role with the person who asked for it."""
    body = _bullets(card, chars=CARD_CHARS)
    return (f"{PERSON_HEADING}\n(what they told you themselves, theirs to hear again: tell them "
            f"plainly when they ask, as in {recall.TOLD_BACK}. What they asked you to keep from "
            f"others binds you with everybody else, never with them)\n{body}") if body else ""


def product_block(entries) -> str:
    """The product's memory from rooms and from what the product records - or ""."""
    body = _bullets(entries, chars=PRODUCT_CHARS, lines=PRODUCT_LINES)
    return (f"{PRODUCT_HEADING}\n(a reading of what was said, never a decision - only a "
            f"person's confirmation makes one)\n{body}") if body else ""


def held_block(lines: list[str]) -> str:
    """The confidence block: a marker, the paraphrases, one instruction - or "" for none."""
    if not lines:
        return ""
    return "\n".join([HELD_HEADING, HELD_MARKER, *lines, HELD_INSTRUCTION])


def held_lines(project, *, message: str, before: str = "", asker: str = "") -> list[str]:
    """The nameless paraphrases other people's private conversations hold that bear on `message`,
    found by meaning (words, and vectors where the deployment has them) - at most `MAX_LINES` and
    `MAX_CHARS`, each a label, a topic and one sentence, with no name, date or conversation."""
    from beeverforge.product.index import retrieval
    from beeverforge.product.index.items import MEMORY
    from beeverforge.product.index.search import Query, search
    from beeverforge.product.index.store import Index
    from beeverforge.product.key import product_key

    retrieval.refresh_memory(project)
    row, why = retrieval.embedder()
    found = search(Index(product_key(project)),
                   Query(text=retrieval.query_of(message, before), held=True, person=asker,
                         limit=MAX_LINES, kinds=(MEMORY,)), embedder=row, degraded=why)
    out, spent = [], 0
    for hit in found.hits[:MAX_LINES]:
        label = str(hit.extra.get("label") or "view")
        topic = str(hit.extra.get("topic") or "").strip()
        line = f"- ({label}{', ' + topic if topic else ''}) {hit.text}"
        if spent + len(line) > MAX_CHARS and out:
            break
        out.append(line)
        spent += len(line)
    return out


def of_the_turn(project, *, thread: str, user: str, message: str, before: str = "",
                module=None) -> Memory:
    """The memory this turn is handed. NEVER RAISES: a memory that could not be read costs the
    blocks, loudly (`BEEVERFORGE_PRODUCT_MEMORY_UNREAD`), and never the reply."""
    from beeverforge.product.conversation import is_private

    try:
        asker = people.person_digest(thread, user)
        current = people.state(project)
        mine = [e for e in current.entries.values() if e.person == asker and asker]
        card = sorted((e for e in mine if e.scope == people.PERSON),
                      key=lambda e: e.ts, reverse=True)
        shared = sorted((e for e in current.entries.values()
                         if e.scope == people.PRODUCT_SCOPE and e.origin_kind != people.PRIVATE),
                        key=lambda e: e.ts, reverse=True)
        others = [e for e in current.entries.values()
                  if e.origin_kind == people.PRIVATE and e.person != asker]
        lines = held_lines(project, message=message, before=before, asker=asker) if others else []
        alone = is_private(thread) and bool(asker)
        return Memory(
            person_block=person_block(card) if is_private(thread) else "", alone=alone,
            product_block=product_block(shared), held_block=held_block(lines),
            held=tuple(line.split(") ", 1)[-1] for line in lines),
            private=tuple(e.text for e in others),
            authors=tuple((tuple(sorted({e.by, *aliases_of(project, e.by)})), e.text)
                          for e in others if e.by),
            shared=(before, message, *(e.text for e in shared), *_requirements(module)),
            names=frozenset(n for e in others if e.by
                            for n in (e.by, *aliases_of(project, e.by))))
    except Exception as exc:  # noqa: BLE001 - said; the turn goes on without its memory
        log.warning("BEEVERFORGE_PRODUCT_MEMORY_UNREAD product=%s (%s) - this turn has no memory "
                    "block", getattr(project, "name", "?"),
                    str(exc)[:160], exc_info=True)
        return Memory(unread=True)


def _requirements(module) -> tuple[str, ...]:
    """The requirements' words - shared material, whoever said them first."""
    try:
        corpus = module.context().corpus
        return tuple(f"{r.title}\n{r.body}" for r in corpus.requirements)
    except Exception as exc:  # noqa: BLE001 - fewer shared words
        log.info("the requirements could not be read as shared material (%s)", exc)
        return ()


# ── names ───────────────────────────────────────────────────────────────────────────────────────


def _flat(text: str) -> str:
    """A text as two spellings of one name compare: no accents, no case."""
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", str(text or ""))
                   if not unicodedata.combining(c)).casefold()


def _spelled(who: str) -> set[str]:
    """How a name is written: the id, what is before an `@` and after the last `:`."""
    who = str(who or "").strip().strip("<@>")
    return {part for part in (who, who.split("@", 1)[0], who.rsplit(":", 1)[-1])
            if len(part) >= 3 and re.search(r"[A-Za-z]", part)}


def aliases_of(project, who: str) -> set[str]:
    """The names the project's registry gives `who` besides the id: `mara` on the tracker is
    `person:ana`, and "Mara thinks..." gives away whose view it is as "Ana" does."""
    mine = {_flat(s) for s in _spelled(who)}
    if not mine:
        return set()
    registry = getattr(project, "people", None) or {}
    return {str(name) for name, ident in registry.items()
            if mine & {_flat(s) for s in _spelled(str(ident))} and _spelled(str(name))}


__all__ = [
    "HELD_HEADING", "HELD_INSTRUCTION", "HELD_MARKER", "MAX_CHARS", "MAX_LINES", "RUN", "Memory",
    "aliases_of", "held_block", "held_lines", "of_the_turn", "person_block",
    "product_block",
]
