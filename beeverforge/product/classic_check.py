"""THE CLASSIC FORM'S CHECK, AS IT WAS (decision record 0060): the text of the version in use, not a
word changed. `test_the_classic_check_is_the_one_of_the_version_in_use.py` holds it; the record
must change first. What follows is the original header.

What the role knows, what it may say, and the check before a reply is sent (lot 6, slices 3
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
from dataclasses import dataclass
from typing import TYPE_CHECKING

from beeverforge.memory import recall

if TYPE_CHECKING:
    from beeverforge.product.confidence import Memory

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
    EXISTENCE: "your reply said that a private conversation took place; say it without any hint "
               "of where it came from. To refuse, say that you do not pass on what people tell "
               "you, and not that anybody told you anything",
}
#: …in a private conversation, where what that person told the role is theirs — told in words the
#: check lets through, since it reads no sentence for whose telling it was.
_THEIR_OWN = (f"; what THEY told you themselves is theirs: say it, with \"you\" as who told it and "
              f"no word about private or confidence, as in {recall.TOLD_BACK}")
_HELD_BACK = {
    "en": "I would rather not answer that as it stands. There may be another view on this; shall "
          "I bring the people together?",
    "pt-BR": "Prefiro não responder isso do jeito que está. Pode haver outra visão sobre isso; "
             "quer que eu reúna as pessoas?",
}


#: How many of its own sentences a model is shown when its reply failed, and how much of each.
NAMED, NAMED_CHARS = 4, 200


def reask_note(rule: str, sentences: tuple[str, ...] = (), *, alone: bool = False) -> str:
    """The line handed to the model when its reply failed `rule`, with the `sentences` OF ITS OWN
    that failed: told only that something did, it writes the same words again. They are words it has
    just written, so nothing new reaches it; they go to the run that wrote them and to no log.
    `alone` is `Memory.alone`: nobody but the person asking reads the reply."""
    said = f"[{_REASK.get(rule, _REASK[REPRODUCTION])}{_THEIR_OWN if alone else ''}]"
    if not sentences:
        return said
    return said + " What failed, in your own reply:\n" + "\n".join(
        f"- {' '.join(s.split())[:NAMED_CHARS]}" for s in sentences[:NAMED])


def held_back(language: str | None = None) -> str:
    """What is said when even the run without the confidence block failed: no model text."""
    from beeverforge.product.voice import _pick

    return _pick(_HELD_BACK, language)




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


#: WHAT TELLS OF A PERSON AS HAVING SAID, THOUGHT, WANTED OR PREFERRED SOMETHING, read where the
#: person is the subject (or "according to" them): accents stripped, case folded, both languages.
_TELLING = {
    "en": ("said", "says", "thinks", "thought", "wants", "wanted", "prefers", "preferred",
           "likes", "liked", "believes", "feels", "felt", "worries", "fears", "mentioned", "told",
           "suggested", "hates", "expects", "insists", "considers", "complained"),
    "pt": ("disse", "diz", "dizem", "acha", "acham", "achou", "pensa", "pensou", "quer", "querem",
           "queria", "prefere", "preferiu", "gosta", "gostou", "acredita", "receia", "teme",
           "duvida", "mencionou", "contou", "falou", "sugeriu", "considera", "entende", "defende",
           "odeia", "detesta", "espera", "reclamou", "insiste"),
}
_TELLING_WORDS = "|".join(w for words in _TELLING.values() for w in words)
_ACCORDING = r"(?:segundo|according to|de acordo com)"
#: A sentence that points at the record: what it says of a person is then on it.
_RECORD_REF = re.compile(r"\b(?:req(?:uisito|uirement)?s?\s*#?-?\d+|card\s*#?\d+|"
                         r"cart(?:ao|oes)\s*#?\d+|#\d+|in the room|na sala|no quadro|"
                         r"on the board)\b")
_SENTENCES = re.compile(r"(?<=[.!?…])\s+|\n+")
#: How many content words of one private text, not in shared material, make a sentence carry it.
SHARED_WORDS = 2


@dataclass(frozen=True)
class Prepared:
    """What the check reads from a turn's memory, worked out ONCE: the names to keep out and the
    private word runs no shared material also holds. A check run on every sentence of a long answer
    (`roles/recollection.py::Gate`) must not read every private entry again each time.

    `authors` is for a session (`prepare(by_record=True)`): a person's name is not forbidden, what
    they told in private is."""

    names: tuple[str, ...] = ()
    unshared: frozenset = frozenset()
    #: `(the author's name as written, what is told of them, what they told in private minus the
    #: words the product has too, and minus every shared word)`
    authors: tuple[tuple[re.Pattern, re.Pattern, tuple[frozenset, ...], tuple[frozenset, ...]],
                   ...] = ()
    by_record: bool = False

    def verdict(self, reply: str) -> Verdict:
        text = str(reply or "")
        if not text.strip():
            return Verdict()
        if self.by_record:
            if self.authors and self._tells_of_a_person(text):
                return Verdict(False, ATTRIBUTION)
        elif self.names:
            found = "|".join(re.escape(n) for n in self.names)
            if re.search(rf"(?<![\w.-])(?:{found})(?![\w-])", _flat(text)):
                return Verdict(False, ATTRIBUTION)
        if any(p.search(text) for p in _EXISTENCE_RE):
            return Verdict(False, EXISTENCE)
        if self.unshared and _grams(text) & self.unshared:
            return Verdict(False, REPRODUCTION)
        return Verdict()

    def _tells_of_a_person(self, text: str) -> bool:
        """A sentence that names a person fails when it, or the one beside it, carries what THAT
        person told in private, or when it tells of them as having said, thought or wanted
        something and does not point at the record."""
        from beeverforge.memory.recall import tokens

        flat = [_flat(x) for x in _SENTENCES.split(text) if x.strip()]
        for at, sentence in enumerate(flat):
            for name, told, entries, beyond in self.authors:
                if not name.search(sentence):
                    continue
                recorded = _RECORD_REF.search(sentence)
                if told.search(sentence) and not recorded:
                    return True
                near = set(tokens(" ".join(flat[max(0, at - 1):at + 2])))
                if any(len(words & near) >= SHARED_WORDS
                       for words in (beyond if recorded else entries)):
                    return True
        return False


def prepare(memory: Memory, *, asker: str = "", by_record: bool = False) -> Prepared | None:
    """The check's material for this turn, or None when nothing private of another person's exists
    (every reply then passes without a word read).

    `by_record` is the check of a SESSION, whose tools hand it the names of the people on the
    record (who approves, who asked for a requirement): a name is no longer forbidden; a sentence
    that names a person fails when it carries what they told in private, or tells of them as having
    said, thought, wanted or preferred something with nothing on the record behind it. WHOEVER
    SPEAKS OF THE MATTER FIRST: `memory.asked`, the words of the person asking, excuse no name.
    SEEN IN A REVIEW: one person had asked in private for the export to be cancelled; another asked
    "should it be cancelled?" and read that the first wanted it cancelled."""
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
    if by_record:
        theirs = set(getattr(memory, "asked", ()))
        shared_words = {w for t in memory.shared if t for w in tokens(t)}
        products = {w for t in memory.shared if t and t not in theirs for w in tokens(t)}
        grouped: dict[tuple[str, ...], list[frozenset]] = {}
        for who, said in memory.authors:
            spelled = tuple(sorted({_flat(s) for w in who for s in _spelled(w)} - own))
            if spelled:
                grouped.setdefault(spelled, []).append(frozenset(tokens(said)))
        for spelled, entries in grouped.items():
            found = "|".join(re.escape(n) for n in sorted(spelled, key=len, reverse=True))
            name = re.compile(rf"(?<![\w.-])(?:{found})(?![\w-])")
            told = re.compile(rf"(?<![\w.-])(?:{found})(?![\w-])(?:\s+\w+){{0,2}}?\s+"
                              rf"(?:{_TELLING_WORDS})\b|\b{_ACCORDING}\s+(?:o\s+|a\s+)?"
                              rf"(?:{found})(?![\w-])")
            authors.append((name, told, tuple(e - products for e in entries),
                            tuple(e - shared_words for e in entries)))
    return Prepared(names=tuple(sorted(names, key=len, reverse=True)), unshared=frozenset(private),
                    authors=tuple(authors), by_record=by_record)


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


