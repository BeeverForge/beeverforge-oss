"""WHAT THE RECORD SAYS OF A PERSON, read before a reply says it of them (ADR-0060).

A session names the people on the record: who asked for a card, who accepted a requirement, whose
yes is needed. What a person told it in private has the same shape, "Bruno asked me to cancel it".
SEEN IN A REVIEW: a check that read a list of verbs, and let any sentence that held a card's number
through, sent 38 of 40 sentences that told one person where another stood.

SO THE RECORD IS READ. A sentence that names somebody is said when a line of the record that the
reader may read is about that person and holds every word the sentence says of them: a card or a
requirement the sentence points at, its comments and decisions, or a message of this same room.
A word no line holds is enough to hold the sentence, and so is a record that cannot be read. No
list says what telling looks like: a list here only says which words say nothing (`_HARMLESS`) and
which are two names of one act (`_ACTS`), so a word that is missing from it costs an asking and
never a leak.

THE LINE'S OWN WORDS ARE NOT ENOUGH WHERE THEY COULD BE TURNED ROUND: a doubt or a "not" in the line
has to be in the sentence, another person it names too, and who asked, accepted, decided or dropped
is read from where the name stands in the line. What this still cannot tell is the order of the
other words.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass

log = logging.getLogger("beeverforge.product.on_record")

CARD, REQUIREMENT = "card", "requirement"

#: WORDS THAT SAY NOTHING OF A PERSON by themselves. "Also", "too", "yes", "me", "with" and "about"
#: are not here: each can say where somebody stands, or that they spoke to the role.
_HARMLESS = frozenset("""
the a an this that these those is was are were be been being has had by for of in on at as and it
its from who which to already card cards ticket requirement requirements req decision number record
board
o os um uma esta este isto isso esse essa aquele e foi era sao estao ser sido tem tinha de do da
dos das em na nos nas por pelo pela pelos pelas para que quem ja ao aos cartao cartoes requisito
requisitos decisao numero registo registro quadro
""".split())
#: WHAT A TEXT'S LANGUAGE IS KNOWN BY: in a Portuguese one "no" is "in the" and denies nothing.
_KNOWN_BY = {
    "en": frozenset("the is was of to that and not has asked card requirement".split()),
    "pt": frozenset("de da que os foi nao em para uma um pelo pela com requisito cartao".split()),
}
#: ONE ACT, BY EVERY NAME A RECORD AND A REPLY GIVE IT, in both languages: the past alone. "Agrees",
#: "wants" and "approves" say what somebody thinks now, and no record of an act says that.
_ACTS = (
    frozenset("asked requested requester request pediu pedido pedida requerente solicitou "
              "solicitado solicitada".split()),
    frozenset("accepted agreed approved aceitou aceite aceito aceita aprovou aprovado aprovada "
              "acordado acordada".split()),
    frozenset("decided decidiu decidido decidida".split()),
    frozenset("dropped abandoned abandonou abandonado abandonada".split()),
)
_AN_ACT = frozenset().union(*_ACTS)
#: …and what joins one to who did it.
_BY = r"(?:by|pelo|pela|por|do|da)"
#: What may be said of somebody's own line beside its words: that they wrote it, and here.
_WRITTEN = frozenset("""
said wrote commented he she his her they their room here
disse escreveu comentou ele ela seu sua sala aqui
""".split())
#: A DENIAL OR A DOUBT: a line that holds one is not borne out by a sentence that leaves it out.
_HELD_BACK = frozenset("""
not never nothing nobody none without unless if may might maybe perhaps
nao nunca nem nada ninguem nenhum nenhuma sem jamais talvez caso
""".split())
#: The end of a word that says the same with another: plural, tense, gender.
_ENDINGS = tuple(sorted("""
ings ing ied ies es ed s e ados adas idos idas ado ada ido ida ando endo aram eram iram ou am em ar
er ir os as o a
""".split(), key=len, reverse=True))

#: WHOSE YES A THING NEEDS, for somebody the product lists as one who may give it…
_YES = r"(?:yes|approval|agreement|sim|aprovacao|aceite|acordo)"
_NEEDED = re.compile(r"\b(?:needs?|needed|requires?|required|waits?|waiting|precis\w+|requer|"
                     r"falta|espera|aguarda|depende|necessari[oa])\b")
#: …of whom, alone or beside the person asking…
_OF_WHOM = (r"(?:of|from|by|do|da|de)\s+"
            r"(?:(?:you|voce|si)\s+(?:or|ou)\s+(?:from\s+|d[oa]\s+)?)?")
#: …or that they are who can give it…
_CAN_GIVE_IT = (r"(?:can|must|has\s+to|pode|deve|tem\s+(?:de|que))\s+"
                r"(?:approve|aprovar|aceitar)\b")
#: …and the only other words such a sentence holds.
_OF_A_YES = frozenset("""
need needs needed requires required wait waits waiting before work start starts can only proposal
change cancel cancelling close closing build queue or you i we your not approve precisa precisam
preciso precisamos requer falta espera aguarda depende necessario necessaria antes trabalho
comecar comece avancar proposta mudanca cancelar fechar ou voce eu so apenas pode nao aprovar
""".split())

_A_REQUIREMENT = re.compile(r"\b(?:requisitos?|requirements?|req)\s*[-#.]*\s*0*(\d{1,6})\b")
_A_CARD = re.compile(r"(?:#\s?|\b(?:cards?|tickets?|issues?|cart(?:ao|oes))\s+#?)(\d{1,12})\b"
                     r"|\b(?!n-)([a-z][a-z0-9_]*-\d{1,12})\b")
_ITS_KIND = {CARD: re.compile(r"\b(?:cards?|tickets?|cart(?:ao|oes))\b"),
             REQUIREMENT: re.compile(r"\b(?:requirements?|requisitos?)\b")}


def flat(text: object) -> str:
    """A text as two spellings of it compare: no accents, no case, one form for "n't"."""
    from beeverforge.product.confidence import _flat

    plain = re.sub(r"\bcannot\b", "can not", re.sub(r"n['’]t\b", " not", _flat(str(text or ""))))
    return re.sub(r"['’]s\b", " ", plain)


@dataclass(frozen=True)
class Line:
    """One line of a record, `flat`. `by` is who wrote it, "" for a line of a document or a card."""

    text: str
    by: str = ""


#: The marks of a mention, which an older line or a tracker's own spelling may still carry.
_MENTION = str.maketrans("<@>", "   ")


def _lines(text: object, by: object = "") -> tuple[Line, ...]:
    who = flat(by).translate(_MENTION)
    return tuple(Line(flat(x).translate(_MENTION), by=who)
                 for x in str(text or "").splitlines() if x.strip())


def words(text: str) -> set[str]:
    """The words of a `flat` text. "no" is "in the" in a Portuguese one."""
    found = set(re.findall(r"[^\W_]+", text))
    portuguese = len(found & _KNOWN_BY["pt"]) > len(found & _KNOWN_BY["en"])
    return found - {"no"} if portuguese else found


def _stem(word: str) -> str:
    while True:
        cut = next((word[:-len(end)] for end in _ENDINGS
                    if word.endswith(end) and len(word) - len(end) >= 3), word)
        if len(cut) > 3 and cut[-1] == cut[-2]:
            cut = cut[:-1]
        if cut == word:
            return word
        word = cut


def refs_in(text: str) -> tuple[tuple[str, str], ...]:
    """The cards and the requirements a `flat` text points at: `(kind, number)`, each once."""
    found = [(REQUIREMENT, m) for m in _A_REQUIREMENT.findall(text)]
    found += [(CARD, number or key.upper())
              for number, key in _A_CARD.findall(_A_REQUIREMENT.sub(" ", text))]
    return tuple(dict.fromkeys(found))


def _pointed_at(sentence: str, before: list[str], asked: str) -> tuple[tuple[str, str], ...]:
    """What `sentence` points at: by number, else the one last spoken of for "this card" and "that
    requirement", in the reply and then in what the person wrote."""
    if named := refs_in(sentence):
        return named
    for kind, word in _ITS_KIND.items():
        if word.search(sentence):
            for text in (*reversed(before), asked):
                if found := tuple(ref for ref in refs_in(text) if ref[0] == kind):
                    return found
    return ()


class Record:
    """The product's record for one turn, each thing read ONCE and only when a reply speaks of it.
    What cannot be read holds nothing, which the log says."""

    def __init__(self, project, module, *, thread: str) -> None:
        self._project, self._module, self._thread = project, module, thread
        self._read: dict[object, tuple[str, tuple[Line, ...]]] = {}

    def _once(self, what: object, read) -> tuple[str, tuple[Line, ...]]:
        if what not in self._read:
            try:
                self._read[what] = read()
            except Exception as exc:  # noqa: BLE001 — said, and what it would bear out is held
                log.warning("BEEVERFORGE_PRIVATE_GUARD_RECORD_UNREAD project=%s what=%s (%s): a "
                            "sentence that names a person for it is held",
                            getattr(self._project, "name", "?"), what, str(exc)[:160])
                self._read[what] = ("", ())
        return self._read[what]

    def of(self, ref: tuple[str, str]) -> tuple[str, tuple[Line, ...]]:
        """`(title, lines)` of a card or a requirement."""
        kind, number = ref
        return self._once(ref, (lambda: self._card(number)) if kind == CARD
                          else (lambda: self._requirement(int(number))))

    def here(self) -> tuple[Line, ...]:
        """What people wrote in THIS conversation, when several people read it. Nothing of a private
        one: what its person says of somebody else is not a record of it."""
        return self._once("here", self._room)[1]

    def _requirement(self, number: int) -> tuple[str, tuple[Line, ...]]:
        from beeverforge.product.corpus import decision_cells

        found = self._module.context().corpus.by_number(number)
        if found is None:
            return "", ()
        body = str(getattr(found, "body", "") or "")
        decided = [f"decided by {who}: {what}" for _day, what, who in decision_cells(body)]
        return str(found.title or ""), _lines("\n".join([*decided, body]))

    def _card(self, number: str) -> tuple[str, tuple[Line, ...]]:
        from beeverforge.contracts.ticket import requester_of
        from beeverforge.product.board import is_diagnosis

        ref = f"#{number}" if number.isdigit() else number
        tracker = self._module._tracker()
        card = tracker.get_ticket(ref)
        if card is None:
            return "", ()
        lines = _lines("\n".join([*(f"asked by {who}" for who in (
            requester_of(card), getattr(card, "requester_forge", None)) if who),
            str(getattr(card, "raw", "") or "")]))
        for one in tracker.comments(ref) or ():
            if not is_diagnosis(str(one.body or "")):
                lines += _lines(one.body, by=getattr(one, "author", ""))
        return str(card.title or ""), lines

    def _room(self) -> tuple[str, tuple[Line, ...]]:
        from beeverforge.memory import transcript
        from beeverforge.product.conversation import is_private

        if is_private(self._thread):
            return "", ()
        said = [(row.get("extra") or {}) for row in transcript.rows_of(self._project, self._thread)
                if str(row.get("role", "")) == "person"]
        return "", tuple(line for one in said
                         for line in _lines(one.get("text"), by=one.get("actor")))

    def may_agree(self, name: re.Pattern) -> bool:
        """Whether the product lists this person among those whose yes is enough."""
        product = getattr(self._project, "product", None)
        return any(name.search(flat(who)) for who in getattr(product, "admins", None) or ())

    def people(self) -> set[str]:
        """Everybody the project knows by name, for a line that names more than one person."""
        from beeverforge.product.confidence import _spelled

        product = getattr(self._project, "product", None)
        registry = getattr(self._project, "people", None) or {}
        return {flat(s) for who in (*registry, *registry.values(),
                                    *(getattr(product, "admins", None) or ()),
                                    *(getattr(product, "engineers", None) or ()))
                for s in _spelled(str(who))}


@dataclass(frozen=True)
class About:
    """Whom a sentence is held for: the person's `name` as it is written, the names of the person
    asking (`own`), whether the sentence goes on about somebody named before it ("he"), and the
    names of the `others` who told the role something in private."""

    name: re.Pattern
    own: frozenset[str] = frozenset()
    goes_on: bool = False
    others: tuple[re.Pattern, ...] = ()


def bears_out(record: Record | None, sentence: str, about: About, *, before: list[str],
              asked: str = "", theirs: str = "") -> bool:
    """Whether the record says of this person all that `sentence` (a `flat` one) says. `before` is
    what the reply said so far, `asked` what the person wrote, and `theirs` the same when what is
    read is a text the role writes FOR them (`recollection.keeper`): what they wrote themselves of
    somebody is theirs to have written."""
    if record is None or sentence.rstrip(" *_").endswith(":"):
        return False        # "Bruno:" says the rest of him on the next line
    if record.may_agree(about.name) and _needs_their_yes(sentence, about):
        return True
    left = words(about.name.sub(" ", sentence)) - _HARMLESS - about.own
    if about.goes_on:
        left -= _WRITTEN
    people = record.people()
    refs = _pointed_at(sentence, before, asked)
    if refs:
        read = [record.of(ref) for ref in refs]
        titles = {_stem(w) for title, _lines in read for w in words(flat(title))}
        numbers = {number for _kind, number in refs}
        left = {w for w in left if w.lstrip("0") not in numbers and _stem(w) not in titles
                and not any(w in number.lower().split("-") for number in numbers)}
        if all(any(_holds(line, left, sentence, about, people) for line in lines)
               for _title, lines in read):
            return True
    own_words = _lines(re.sub(r"(?<=[.!?…])\s+", "\n", theirs))
    return bool(left) and any(_holds(line, left, sentence, about, people)
                              for line in (*record.here(), *own_words))


def _holds(line: Line, left: set[str], sentence: str, about: About, people: Iterable[str]) -> bool:
    """Whether one line of the record is about the person and holds every word of `left`."""
    text, by = line.text, line.by
    if not (about.name.search(by) or about.name.search(text)) or text.rstrip(" *_").endswith("?"):
        return False
    there, said = words(text), words(sentence)
    if (there & (_HELD_BACK | {"no"})) - said:
        return False
    if any(_named(who, f"{by}: {text}") and not about.name.search(who)
           and not _named(who, sentence) for who in people):
        return False
    if any(one.search(f"{by}: {text}") and not one.search(sentence) for one in about.others):
        return False
    if by:
        # SOMEBODY'S OWN LINE IS WORDS, and one word of it bears out nothing
        left = left - _WRITTEN
        if len(left - _AN_ACT) < 2:
            return False
    done = _acts_of(text, about.name)
    if not left and not done:
        return False        # the sentence is the thing's title beside the name of one it mentions
    stems = {_stem(w) for w in there | words(by)}
    return all(w in done if w in _AN_ACT else _stem(w) in stems for w in left)


def _acts_of(text: str, name: re.Pattern) -> frozenset[str]:
    """Every name of the acts a line says THIS person did: "asked by bruno", "requester: bruno",
    "bruno accepted". "Carla asked Bruno" says none of his."""
    found: set[str] = set()
    for act in _ACTS:
        done = "|".join(sorted(act))
        if re.search(rf"\b(?:{done})\b(?:\s+{_BY}\s+|(?:\s+{_BY})?\s*[:*][\s:*]*)(?:\w+:)?"
                     rf"{name.pattern}|{name.pattern}\s+(?:has\s+|ja\s+)?(?:{done})\b", text):
            found |= act
    return frozenset(found)


def _named(who: str, text: str) -> bool:
    return bool(re.search(rf"(?<![^\W_]){re.escape(who)}(?![^\W_])", text))


def _needs_their_yes(sentence: str, about: About) -> bool:
    """Whether `sentence` says that this person's yes is needed, or that they can give it, and
    nothing else: never that they gave it, or would."""
    name = about.name.pattern
    rest, yes = re.subn(rf"{name}\s+{_YES}\b|\b{_YES}\s+{_OF_WHOM}{name}", " ", sentence)
    rest, can = re.subn(rf"{name}\s+{_CAN_GIVE_IT}", " ", rest)
    if not (can or (yes and _NEEDED.search(rest))):
        return False
    left = words(rest) - _HARMLESS - _OF_A_YES - about.own
    return not {w for w in left if not w.isdigit()}


__all__ = ["CARD", "REQUIREMENT", "About", "Line", "Record", "bears_out", "flat", "refs_in",
           "words"]
