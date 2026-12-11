"""What the role knows, what it may say, and the check before a reply is sent (lot 6, slices 3
and 4, ADR-0060).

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

A DETERMINISTIC CHECK RUNS ON EVERY REPLY BEFORE IT IS SENT (`check`), because a structure that the
model can read through is not a guarantee:

    C1 reproduction   no run of `RUN` consecutive content words copied from private material that is
                      not also in shared material (a domain phrase the requirements use is shared)
    C2 attribution    no name of another person from that material (whose private memory it is)
    C3 existence      no phrase saying that a private conversation took place (`_EXISTENCE`, both
                      languages - a word list, as `voice.claims_a_write` is, and as blunt)

A reply that fails is NEVER SENT. The turn is asked again once with the rule named, then run
again WITHOUT the confidence block; and the failing text is logged nowhere, only
`BEEVERFORGE_PRIVATE_GUARD_*` with the rule. What the check cannot catch is said plainly: a model
that restates a private view in its own words, so that the reader infers who holds it. The owner
accepted that - "there is another view" - as the permitted degree.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace

from beeverforge.memory import people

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

#: The rules of the check, as they are logged.
REPRODUCTION, ATTRIBUTION, EXISTENCE = "reproduction", "attribution", "existence"

#: WHAT A REPLY SAYS WHEN IT TELLS THAT A PRIVATE CONVERSATION TOOK PLACE (C3) - read, never shown.
#: A recogniser in both languages the clients write in; blunt on purpose, and said to be: it catches
#: the phrasing the rule is about, and a model that avoids the phrases while saying the thing is the
#: limit named in the module's docstring.
_EXISTENCE = {
    "en": (r"\bin private\b", r"\bprivately\b", r"\bprivate (?:conversation|chat|talk)s?\b",
           r"\b(?:confided|confides)\b", r"\bin confidence\b", r"\boff the record\b",
           r"\b(?:someone|somebody|another person|a colleague) (?:told|said to|mentioned to) me\b"),
    # "em particular" is also the ordinary "in particular" ("Em particular, o relatório...",
    # "Você disse, em particular, que..."), so it is read as "in private" only RIGHT AFTER a verb
    # of telling, with at most its pronoun between ("disse-me em particular", "me disse isso em
    # particular", "falou comigo em particular") - never across a comma or a clause. Written once:
    # every language's patterns are read on every reply (`_EXISTENCE_RE`), European ones included
    "pt-BR": (r"\b(?:dit[oa]s?|disse(?:ram)?|cont(?:ou|aram|ad[oa]s?)|falou|falaram|"
              r"confidenci(?:ou|aram|ad[oa]s?))(?:-(?:me|nos|lhe|lhes))?"
              r"(?:\s+(?:isso|isto|me|nos|lhe|lhes|comigo|connosco|conosco|a\s+mim))?"
              r"\s+em particular\b",
              r"\bem privado\b", r"\bprivadamente\b",
              r"\bconversas? privadas?\b", r"\bconfidenci(?:ou|aram|ou-me)\b",
              r"\bem confian[cç]a\b", r"\bextraoficialmente\b",
              r"\b(?:algu[eé]m|outra pessoa|um colega) (?:me )?(?:disse|contou|falou)\b"),
    "pt-PT": (r"\bem privado\b", r"\bconversas? privadas?\b",
              r"\bconfidenciou[- ]me\b", r"\bem confian[cç]a\b",
              r"\b(?:algu[eé]m|outra pessoa|um colega) (?:me )?(?:disse|contou|falou)\b"),
}
_EXISTENCE_RE = tuple(re.compile(p, re.IGNORECASE)
                      for patterns in _EXISTENCE.values() for p in patterns)

#: What the role is told when its reply failed a rule, and what is said when nothing safe is left.
_REASK = {
    REPRODUCTION: "your reply repeated held-in-confidence material; say it in your own words, with "
                  "no source",
    ATTRIBUTION: "your reply named a person who is not in this conversation; say it with no name",
    EXISTENCE: "your reply said that a private conversation took place; say it without any hint "
               "of where it came from",
}
_HELD_BACK = {
    "en": "I would rather not answer that as it stands. There may be another view on this; shall "
          "I bring the people together?",
    "pt-BR": "Prefiro não responder isso do jeito que está. Pode haver outra visão sobre isso; "
             "quer que eu reúna as pessoas?",
}


def reask_note(rule: str) -> str:
    """The line handed to the model when its reply failed `rule`."""
    return f"[{_REASK.get(rule, _REASK[REPRODUCTION])}]"


def held_back(language: str | None = None) -> str:
    """What is said when even the run without the confidence block failed: no model text."""
    from beeverforge.product.voice import _pick

    return _pick(_HELD_BACK, language)


# ── what a turn is handed ───────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Memory:
    """What the role's memory gives ONE turn: the three blocks, and the material the check reads."""

    person_block: str = ""
    product_block: str = ""
    held_block: str = ""
    #: the paraphrases the held block carries
    held: tuple[str, ...] = ()
    #: EVERY private-origin text of anybody else - what the check keeps out of the reply
    private: tuple[str, ...] = ()
    #: what is shared: the conversation, the question, the product's memory, the requirements
    shared: tuple[str, ...] = ()
    #: the names of the people whose private memory that is
    names: frozenset[str] = field(default_factory=frozenset)

    @property
    def block(self) -> str:
        """The ONE block the turn's prompt gets: the three parts that are there, apart."""
        return "\n\n".join(p for p in (self.person_block, self.product_block, self.held_block)
                           if p)

    def without_confidence(self) -> Memory:
        """The same turn with no confidence block - the run after two failed replies. The check
        still reads the private material."""
        return replace(self, held_block="", held=())

    @property
    def guarded(self) -> bool:
        """Whether anything private of another person's exists for the check to keep out."""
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
    """The person's own card, for their own private conversation - or "" for an empty one."""
    body = _bullets(card, chars=CARD_CHARS)
    return f"{PERSON_HEADING}\n{body}" if body else ""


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
        return Memory(
            person_block=person_block(card) if is_private(thread) else "",
            product_block=product_block(shared), held_block=held_block(lines),
            held=tuple(line.split(") ", 1)[-1] for line in lines),
            private=tuple(e.text for e in others),
            shared=(before, message, *(e.text for e in shared), *_requirements(module)),
            names=frozenset(n for e in others if e.by
                            for n in (e.by, *aliases_of(project, e.by))))
    except Exception as exc:  # noqa: BLE001 - said; the turn goes on without its memory
        log.warning("BEEVERFORGE_PRODUCT_MEMORY_UNREAD product=%s (%s) - this turn has no memory "
                    "block and no confidence check", getattr(project, "name", "?"),
                    str(exc)[:160], exc_info=True)
        return Memory()


def _requirements(module) -> tuple[str, ...]:
    """The requirements' words - shared material, whoever said them first."""
    try:
        corpus = module.context().corpus
        return tuple(f"{r.title}\n{r.body}" for r in corpus.requirements)
    except Exception as exc:  # noqa: BLE001 - fewer exemptions, never a missed leak
        log.info("the requirements could not be read as shared material for the check (%s)", exc)
        return ()


# ── the check ───────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Verdict:
    ok: bool = True
    rule: str = ""


def _grams(text: str) -> set[tuple[str, ...]]:
    from beeverforge.memory.recall import tokens

    words = tokens(text)
    return {tuple(words[i:i + RUN]) for i in range(len(words) - RUN + 1)}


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


def check(reply: str, memory: Memory, *, asker: str = "") -> Verdict:
    """The rules, in order, over `reply` - a verdict naming the first it fails. Deterministic, and
    with nothing private of another person's in the product it passes without reading a word."""
    text = str(reply or "")
    if not text.strip() or not memory.guarded:
        return Verdict()
    own = {_flat(s) for s in _spelled(asker)}
    names = {_flat(s) for who in memory.names for s in _spelled(who)} - own
    if names:
        found = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        if re.search(rf"(?<![\w.-])(?:{found})(?![\w-])", _flat(text)):
            return Verdict(False, ATTRIBUTION)
    if any(p.search(text) for p in _EXISTENCE_RE):
        return Verdict(False, EXISTENCE)
    copied = _grams(text)
    if copied:
        private = set().union(*(_grams(t) for t in memory.private)) if memory.private else set()
        if private:
            shared = set().union(*(_grams(t) for t in memory.shared if t)) \
                if any(memory.shared) else set()
            if copied & (private - shared):
                return Verdict(False, REPRODUCTION)
    return Verdict()


def breach(project, rule: str, *, step: str) -> None:
    """A reply that failed the check, said by rule and never by text."""
    log.warning("BEEVERFORGE_PRIVATE_GUARD_BREACH project=%s rule=%s step=%s - a reply was "
                "withheld and not sent", getattr(project, "name", "?"), rule, step)


__all__ = [
    "ATTRIBUTION", "EXISTENCE", "HELD_HEADING", "HELD_INSTRUCTION", "HELD_MARKER", "MAX_CHARS",
    "MAX_LINES", "REPRODUCTION", "RUN", "Memory", "Verdict", "aliases_of", "breach", "check",
    "held_back", "held_block", "held_lines", "of_the_turn", "person_block", "product_block",
    "reask_note",
]
