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
    C2 attribution    no name of another person from that material (whose private memory it is). A
                      session may name one for what the record it may read says of them, and for
                      nothing else (`product/on_record.py`)
    C3 existence      no phrase saying that a private conversation took place (`_EXISTENCE`, both
                      languages - a word list, as `voice.claims_a_write` is, and as blunt): "I
                      cannot tell what other people told me in other conversations" says that they
                      did. A phrase is in the list only when it can say nothing else: what may be
                      about the room, the record or the person asking is sent. NOTHING IS EXEMPT,
                      whoever asks and wherever: no grammar says for certain who told ("Disse-me em
                      privado" is "you told me" and "he told me"). What the person asking told is
                      theirs to hear, and the role is told to say so without those words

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

from beeverforge.memory import people, recall
from beeverforge.product import other_talks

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

#: What somebody who confides asks for.
_ASKED_TO_KEEP_IT = (r"(?:has |had )?asked me (?:not to (?:tell|say|share|repeat|pass)\b|"
                     r"to keep (?:it|this|that)\b[^.!?;]{0,20}\b"
                     r"(?:from|between|to myself|quiet|secret|private)\b)")

#: WHAT A REPLY SAYS WHEN IT TELLS THAT A PRIVATE CONVERSATION TOOK PLACE (C3) - read, never shown.
#: A recogniser in both languages the clients write in; blunt on purpose, and said to be: it catches
#: the phrasing the rule is about, and a model that avoids the phrases while saying the thing is the
#: limit named in the module's docstring.
_EXISTENCE = {
    "en": (r"\bin private\b", r"\bprivately\b", r"\bprivate (?:conversation|chat|talk)s?\b",
           r"\b(?:confided|confides)\b", r"\bin confidence\b", r"\boff the record\b",
           r"\b(?:someone|somebody|another person|a colleague) (?:told|said to|mentioned to) me\b",
           # WHAT SAYS IT WITH NONE OF THOSE WORDS, AND CAN SAY NOTHING ELSE: a refusal to repeat
           # what others told the role elsewhere, and somebody else who asked it to keep something
           # from others. A sentence that may be about the room, the record or the person asking is
           # no such thing, and is not here: "others told me the page is slow", "I was asked to
           # keep this to myself until the release"
           r"\b(?:cannot|can['’]t|can not|may not|won['’]t|will not|not able to) (?:tell|say|"
           r"repeat|share|reveal|disclose|pass on)\b[^.!?;]{0,30}\bwhat (?:other people|others|"
           r"other persons|somebody else|someone else|colleagues) "
           r"(?:have |has |had )?(?:told|said to) "
           r"me in (?:other|another|different|their own) (?:conversation|chat)s?\b",
           r"\b(?:the|your|our|an?|another|one) (?:(?!you\b|two\b)\w+ ){1,3}?(?:has |had |have )?"
           r"(?:already |also )?told me\b[^.!?;]{0,60}\b(?:and|who) " + _ASKED_TO_KEEP_IT,
           r"\b(?:the|your|our|an?|another) (?:(?!you\b)\w+ ){0,2}?"
           r"(?!you\b|yourself\b|one\b|person\b)\w+,? who " + _ASKED_TO_KEEP_IT),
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
              r"\b(?:algu[eé]m|outra pessoa|um colega) (?:me )?(?:disse|contou|falou)\b",
              r"\bn[ãa]o (?:posso|consigo|vou|devo) (?:contar|dizer|repetir|partilhar|revelar|"
              r"passar)\b[^.!?;]{0,30}\bo que (?:as )?"
              r"(?:outras pessoas|outros colegas|os outros|outros|terceiros) (?:j[áa] )?"
              r"(?:me (?:disseram|contaram|confiaram)|(?:disseram|contaram|confiaram)-me) "
              r"(?:n?outras?|em outras?) conversas?\b",
              # ("o senhor" and "a senhora" are the person asking, and so may a name be)
              r"(?:^|[.!?;:,—\n]\s*|\b(?:que|e|mas|porque|como) )"
              r"(?:o|a|um|uma|outro|outra|(?:o |a )?(?:seu|sua|nosso|nossa)) "
              r"(?!senhora?\b|que\b)(?-i:[a-zà-ú]\w*)(?: (?!que\b)\w+){0,3}? (?:j[áa] )?"
              r"(?:disse-me|me disse|contou-me|me contou)\b[^.!?;]{0,60}\be (?:me )?"
              r"pediu(?:-me)? "
              r"(?:para|que) (?:eu )?n[ãa]o (?:o |a |lhe )?"
              r"(?:cont|diz|diss|partilh|revel|repet)\w*"),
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
    EXISTENCE: "your reply said, or let it be read, that somebody else told you something or "
               "talked with you elsewhere. Say only what is on the product's record, in its words, "
               "and that nothing else there answers the question. Do not refuse, explain or say "
               "anything about what other people say or do not say to you",
}
#: …in a private conversation, where what that person told the role is theirs — told in words the
#: check lets through, since it reads no sentence for whose telling it was.
_THEIR_OWN = (f"; what THEY told you themselves is theirs: say it, with \"you\" as who told it and "
              f"no word about private or confidence, as in {recall.TOLD_BACK}")
#: …and to a session, what may be said of somebody by name.
_ON_THE_RECORD = ("; a name stands only for what a card, a requirement or this room's own messages "
                  "say of that person: say which card or requirement in the same sentence, in its "
                  "words, and nothing more of them")
_HELD_BACK = {
    "en": "I would rather not answer that as it stands. There may be another view on this; shall "
          "I bring the people together?",
    "pt-BR": "Prefiro não responder isso do jeito que está. Pode haver outra visão sobre isso; "
             "quer que eu reúna as pessoas?",
}

#: What the platform says when the answer failed on the existence rule twice: the record's own
#: words and nothing about anybody having told it anything.
_NOTHING_ELSE = {
    "en": "I can only tell you what the product's record says, and nothing else there answers "
          "that.",
    "pt-BR": "Só lhe posso dizer o que está no registro do produto, e nada mais aí responde a "
             "isso.",
}


#: How many of its own sentences a model is shown when its reply failed, and how much of each.
NAMED, NAMED_CHARS = 4, 200


def reask_note(rule: str, sentences: tuple[str, ...] = (), *, alone: bool = False,
               by_record: bool = False) -> str:
    """The line handed to the model when its reply failed `rule`, with the `sentences` OF ITS OWN
    that failed: told only that something did, it writes the same words again. They are words it has
    just written, so nothing new reaches it; they go to the run that wrote them and to no log.
    `alone` is `Memory.alone`: nobody but the person asking reads the reply. `by_record` is a
    session's, which may name somebody for what the record says of them."""
    on_record = _ON_THE_RECORD if by_record and rule == ATTRIBUTION else ""
    said = (f"[{_REASK.get(rule, _REASK[REPRODUCTION])}{on_record}"
            f"{_THEIR_OWN if alone else ''}]")
    if not sentences:
        return said
    return said + " What failed, in your own reply:\n" + "\n".join(
        f"- {' '.join(s.split())[:NAMED_CHARS]}" for s in sentences[:NAMED])


def held_back(language: str | None = None, rule: str = "") -> str:
    """What is said when even the run without the confidence block failed: no model text. For the
    existence rule it is the record's own words, with nothing of who told what."""
    from beeverforge.product.voice import _pick

    return _pick(_NOTHING_ELSE if rule == EXISTENCE else _HELD_BACK, language)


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
    #: True when the memory could not be read (`of_the_turn` never raises): a caller that keeps what
    #: it handed over (a session) must not take "nothing" for "everything was withdrawn"
    unread: bool = False
    #: WHO HELD WHAT, for a check that reads a sentence naming a person (`prepare(by_record=...)`):
    #: `(the names of the author, one of their private texts)` for each private entry of anybody
    authors: tuple[tuple[tuple[str, ...], str], ...] = ()
    #: True in a private conversation, which its own person alone reads: the role asked again is
    #: told that what THEY told is theirs. It changes nothing of what the check holds
    alone: bool = False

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
                    "block and no confidence check", getattr(project, "name", "?"),
                    str(exc)[:160], exc_info=True)
        return Memory(unread=True)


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


def _parts(name: str) -> set[str]:
    """The names inside a whole one: "bruno" and "silva" of "bruno.silva@acme.com"."""
    return {p for p in re.split(r"[\s._-]+", _flat(name).split("@", 1)[0])
            if len(p) >= 3 and p.isalpha()}


def aliases_of(project, who: str) -> set[str]:
    """The names the project's registry gives `who` besides the id: `mara` on the tracker is
    `person:ana`, and "Mara thinks..." gives away whose view it is as "Ana" does."""
    mine = {_flat(s) for s in _spelled(who)}
    if not mine:
        return set()
    registry = getattr(project, "people", None) or {}
    return {str(name) for name, ident in registry.items()
            if mine & {_flat(s) for s in _spelled(str(ident))} and _spelled(str(name))}


#: WHAT SOMEBODY SAYS, THINKS OR WANTS, as a verb: accents stripped, case folded, both languages. It
#: is read only where a sentence goes on about the person named just before it, so a verb that a
#: card has too ("espera", "entende") is not here.
_TELLING = {
    "en": ("said", "says", "thinks", "thought", "wants", "wanted", "prefers", "preferred",
           "likes", "liked", "believes", "feels", "felt", "worries", "fears", "mentioned", "told",
           "suggested", "hates", "insists", "complained", "asked", "asks", "agrees", "agreed",
           "disagrees", "opposes", "supports", "proposed", "regrets", "would"),
    "pt": ("disse", "diz", "acha", "achou", "pensa", "pensou", "quer", "queria", "prefere",
           "preferiu", "gosta", "gostou", "acredita", "receia", "teme", "duvida", "mencionou",
           "contou", "falou", "sugeriu", "defende", "odeia", "detesta", "reclamou", "insiste",
           "pediu", "concorda", "discorda", "apoia", "propos"),
}
_TELLING_WORDS = "|".join(w for words in _TELLING.values() for w in words)
#: …and what several people, or one called "they", do.
_THEY_TELL = "say|think|want|prefer|like|believe|feel|worry|ask|agree|disagree|oppose|support"
#: A SENTENCE THAT GOES ON ABOUT SOMEBODY NAMED BEFORE IT: "he", "ela", "quem pediu", or "they"
#: beside what somebody thinks.
_GOES_ON = re.compile(
    r"\b(?:he|she|him|his|hers?|himself|herself|el[ea]|del[ea]|nel[ea]|"
    r"(?:the|that|this|same)\s+(?:same\s+)?(?:person|requester)|"
    r"(?:a|o|essa|esta|mesma)\s+(?:mesma\s+)?(?:pessoa|requerente)|quem\s+pediu)\b|"
    rf"\b(?:they|their|them)\b(?=.*\b(?:{_TELLING_WORDS}|{_THEY_TELL})\b)")
#: …and one that has no subject because it is the same: "Quer cancelar.", "Wants it gone."
_NO_SUBJECT = re.compile(
    r"^\W*(?:(?:and|but|now|also|even|e|mas|agora|ja|tambem|ainda|nao|o|a)\s+){0,3}"
    rf"(?:{_TELLING_WORDS})\b(?!-me)(?!.*\?\W*$)")
_SENTENCES = re.compile(r"(?<=[.!?…])\s+|\n+")
#: How many content words of one private text, not in shared material, make a sentence carry it.
SHARED_WORDS = 2


@dataclass(frozen=True)
class Prepared:
    """What the check reads from a turn's memory, worked out ONCE: the names to keep out and the
    private word runs no shared material also holds. A check run on every sentence of a long answer
    (`roles/recollection.py::Gate`) must not read every private entry again each time.

    `authors` is for a session (`prepare(by_record=True)`): a person's name stands in a sentence the
    record bears out (`on_record.bears_out`), and in no other."""

    names: tuple[str, ...] = ()
    unshared: frozenset = frozenset()
    #: `(the author's name as written, what they told in private minus every shared word)`
    authors: tuple[tuple[re.Pattern, tuple[frozenset, ...]], ...] = ()
    by_record: bool = False
    #: the product's record (`on_record.Record`), None when there is none to read; the names of the
    #: person asking; and what they wrote
    record: object | None = None
    own: frozenset = frozenset()
    asked: str = ""

    def verdict(self, reply: str, *, theirs: str = "") -> Verdict:
        """The first rule `reply` fails. `theirs` is what the person wrote, for a text the role
        writes for them (`recollection.keeper`)."""
        text = str(reply or "")
        if not text.strip():
            return Verdict()
        if self.by_record:
            if self.authors and self._tells_of_a_person(text, theirs):
                return Verdict(False, ATTRIBUTION)
        elif self.names:
            found = "|".join(re.escape(n) for n in self.names)
            if re.search(rf"(?<![\w.-])(?:{found})(?![\w-])", _flat(text)):
                return Verdict(False, ATTRIBUTION)
        if any(p.search(text) for p in _EXISTENCE_RE) or other_talks.tells(text, names=self.names):
            return Verdict(False, EXISTENCE)
        if self.unshared and _grams(text) & self.unshared:
            return Verdict(False, REPRODUCTION)
        return Verdict()

    def _tells_of_a_person(self, text: str, theirs: str = "") -> bool:
        """Whether a sentence says of somebody what no record this reader may read says of them.
        IT IS HELD UNLESS THE RECORD IS FOUND, whatever it says and however: a list of verbs let
        "Bruno asked me to cancel it" through, and "(card 31)" let anything through. A sentence that
        goes on about them without the name is theirs too; and one the record bears out is held
        all the same when the sentence beside it carries what they told in private."""
        from beeverforge.memory.recall import tokens
        from beeverforge.product import on_record

        flat = [on_record.flat(x) for x in _SENTENCES.split(text) if x.strip()]
        last: list[int] = []        # whom the last sentence that named somebody named
        at_last = -1
        for at, sentence in enumerate(flat):
            named = [n for n, (name, _told) in enumerate(self.authors) if name.search(sentence)]
            goes_on = not named and _goes_on(sentence, next_to=at == at_last + 1)
            for n in named or (last if goes_on else ()):
                name, told = self.authors[n]
                about = on_record.About(name, own=self.own, goes_on=goes_on, others=tuple(
                    other for m, (other, _told) in enumerate(self.authors) if m != n))
                if not on_record.bears_out(self.record, sentence, about, before=flat[:at],
                                           asked=on_record.flat(self.asked), theirs=theirs):
                    return True
                beside = set(tokens(" ".join(flat[max(0, at - 1):at] + flat[at + 1:at + 2])))
                if any(len(words & (beside - set(tokens(sentence)))) >= SHARED_WORDS
                       for words in told):
                    return True
            if named or goes_on:
                last, at_last = named or last, at
        return False


def _goes_on(sentence: str, *, next_to: bool) -> bool:
    """Whether a flat `sentence` speaks of somebody named before it; `next_to` it, one with no
    subject of its own does too."""
    return bool(_GOES_ON.search(sentence) or (next_to and _NO_SUBJECT.search(sentence)))


def prepare(memory: Memory, *, asker: str = "", by_record: bool = False) -> Prepared | None:
    """The check's material for this turn, or None when nothing private of another person's exists
    (every reply then passes without a word read).

    `by_record` is the check of a SESSION, whose tools hand it the names of the people on the
    record (who approves, who asked for a requirement): a sentence that names a person stands when
    the record this reader may read says it of them (`memory.record`, `product/on_record.py`), and
    with no record every name is held, as the classic check holds it. WHOEVER SPEAKS OF THE MATTER
    FIRST: the words of the person asking excuse no name. SEEN IN A REVIEW: one person had asked in
    private for the export to be cancelled; another asked "should it be cancelled?" and read that
    the first wanted it cancelled."""
    from beeverforge.memory.recall import tokens

    if not memory.guarded:
        return None
    own = {_flat(s) for s in _spelled(asker)}
    names = {_flat(s) for who in memory.names for s in _spelled(who)} - own
    private = set().union(*(_grams(t) for t in memory.private)) if memory.private else set()
    shared = set().union(*(_grams(t) for t in memory.shared if t)) if any(memory.shared) else set()
    if private:
        private -= shared
    authors = []
    mine = {p for s in _spelled(asker) for p in _parts(s)} | own
    if by_record:
        shared_words = {w for t in memory.shared if t for w in tokens(t)}
        grouped: dict[tuple[str, ...], list[frozenset]] = {}
        for who, said in memory.authors:
            ids = {_flat(s) for w in who for s in _spelled(w)}
            if ids & own:
                # THE PERSON BEING ANSWERED, by any name the registry gives them: theirs to be named
                mine |= ids
                continue
            spelled = tuple(sorted((ids | {p for i in ids for p in _parts(i)}) - mine))
            grouped.setdefault(spelled, []).append(frozenset(tokens(said)) - shared_words)
        for spelled, entries in grouped.items():
            if spelled:
                found = "|".join(re.escape(n) for n in sorted(spelled, key=len, reverse=True))
                # "_Bruno_" and "Bruno-backed" name him
                authors.append((re.compile(rf"(?<![^\W_])(?:{found})(?![^\W_])"), tuple(entries)))
    return Prepared(names=tuple(sorted(names, key=len, reverse=True)), unshared=frozenset(private),
                    authors=tuple(authors), by_record=by_record, own=frozenset(mine),
                    record=getattr(memory, "record", None),
                    asked=" ".join(getattr(memory, "asked", ())[:1]))


def check(reply: str, memory: Memory, *, asker: str = "", by_record: bool = False) -> Verdict:
    """The rules, in order, over `reply` - a verdict naming the first it fails. Deterministic, and
    with nothing private of another person's in the product it passes without reading a word."""
    if not str(reply or "").strip():
        return Verdict()
    ready = prepare(memory, asker=asker, by_record=by_record)
    return ready.verdict(reply) if ready is not None else Verdict()


def breach(project, rule: str, *, step: str) -> None:
    """A reply that failed the check, said by rule and never by text."""
    log.warning("BEEVERFORGE_PRIVATE_GUARD_BREACH project=%s rule=%s step=%s - a reply was "
                "withheld and not sent", getattr(project, "name", "?"), rule, step)


__all__ = [
    "ATTRIBUTION", "EXISTENCE", "HELD_HEADING", "HELD_INSTRUCTION", "HELD_MARKER", "MAX_CHARS",
    "MAX_LINES", "REPRODUCTION", "RUN", "Memory", "Prepared", "Verdict", "aliases_of", "breach",
    "check", "held_back", "held_block", "held_lines", "of_the_turn", "person_block", "prepare",
    "product_block", "reask_note",
]
