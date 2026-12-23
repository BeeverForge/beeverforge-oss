"""WHETHER A SENTENCE SAYS THAT SOMEBODY ELSE TOLD THE ROLE SOMETHING, OR TALKED WITH IT ELSEWHERE.

A list of whole sentences was made longer three times and the next wording always passed ("I do not
tell what others said in their conversations" says it as much as "others told me in private"). So
the rule is a JOIN, read in any person, tense and polarity, in both languages: a sentence is held
when it holds a part of each of

    SOMEBODY ELSE   another person, other people, anybody, nobody, he, she, they, or a name that
                    is not the asker's
    A TELLING       something said, told, confided, written or talked to the role, a conversation
                    of theirs, or a refusal to pass on what they said

with the parts as small closed lists (`OTHERS`, `TOLD_ME`, `ELSEWHERE`, `REFUSES`), so that a
combination nobody wrote is still read. A sentence about THIS room ("here", "in this conversation")
is not held, and neither is one that says what a person did on the product's record ("Ana asked
for requirement 12"): asking for something is no telling.

What it cannot see is a sentence that says it with no such words at all; that is the limit the
check names (`product/confidence.py`).
"""

from __future__ import annotations

import re

# Every list is of flat words: no accents, lower case (`_flat`).

#: Somebody else, as words. These name people on their own, wherever they stand in a sentence.
OTHERS = {
    "pt": ("outras pessoas", "outra pessoa", "os outros", "as outras", "outros colegas",
           "outro colega", "colegas", "um colega", "terceiros", "qualquer pessoa",
           "mais ninguem", "outros utilizadores", "outros usuarios", "outro utilizador",
           "outro usuario", "outros membros", "o resto da equipa", "o resto da equipe"),
    "en": ("other people", "other person", "others", "other colleagues", "colleagues",
           "a colleague", "somebody else", "someone else", "third parties", "another person",
           "other users", "another user"),
}
#: …and these only as the subject of the telling, a few words BEFORE it ("alguem me disse", "nobody
#: told me"): "pediu que ninguem alem da direcao a reservasse" is about a booking, and "ela" is
#: often a card.
WEAK_OTHERS = {
    "pt": ("alguem", "ninguem", "eles", "elas", "ele", "ela", "pessoas", "gente"),
    "en": ("somebody", "someone", "anybody", "anyone", "nobody", "no one", "he", "she", "they",
           "people"),
}

#: What was said TO the role, as a verb with "me" beside it: before ("me disseram"), after with a
#: hyphen ("disseram-me") or with "comigo"; and in English "told me", "talked to me", "said to me".
#: The infinitive and the present of the English ones, and the Portuguese ones that are also an
#: order ("diz-me", "fala-me"), are read only after the other person: "others tell me" and not
#: "tell me what others need".
TOLD_ME = {
    "pt": ("disse", "disseram", "dissesse", "dissessem", "dizem", "dizia", "diziam", "dizer",
           "dito", "dita", "ditos", "ditas", "dizendo", "contou", "contaram", "contam",
           "contava", "contavam", "contado", "falou", "falaram", "falam", "falava", "falavam",
           "falado", "conversou", "conversaram", "conversam", "confiou", "confiaram",
           "confiam", "confidenciou", "confidenciaram", "confidenciam", "comentou",
           "comentaram", "mencionou", "mencionaram", "escreveu", "escreveram", "mandou",
           "mandaram", "enviou", "enviaram", "partilhou", "partilharam", "revelou",
           "revelaram", "relatou", "relataram", "avisou", "avisaram", "informou",
           "informaram", "queixou", "queixaram", "comunicou", "comunicaram", "sussurrou"),
    "en": ("told", "tells", "telling", "said", "says", "saying", "spoke", "speaks", "speaking",
           "talked", "talks", "talking", "mentioned", "mentions", "confided", "confides",
           "shared", "shares", "wrote", "writes", "messaged", "complained", "whispered",
           "informed", "reported"),
}
#: …read only after the other person (see above).
TOLD_ME_AFTER = {
    "pt": ("diz", "conta", "fala", "partilha", "revela", "passa", "confia", "diria", "diriam"),
    "en": ("tell", "say", "speak", "talk", "mention", "confide", "share", "write", "message"),
}

#: WHERE: a conversation that is not this one. Held with somebody else and a word of telling.
ELSEWHERE = {
    "pt": ("em privado", "no privado", "a sos", "conversas delas", "conversas deles",
           "conversa dela", "conversa dele", "conversas dessas pessoas", "outras conversas",
           "outra conversa", "noutras conversas", "noutra conversa", "nas conversas",
           "nas suas conversas", "nas conversas privadas", "conversas privadas",
           "conversa privada", "fora desta conversa", "fora deste chat", "fora daqui",
           "fora desta sala", "fora deste canal", "em particular", "em confianca"),
    "en": ("in private", "privately", "their conversations", "their own conversations",
           "their conversation", "other conversations", "another conversation",
           "other chats", "private conversation", "private conversations", "private chat",
           "private chats", "outside this conversation", "outside this chat",
           "outside this room", "outside of this conversation", "elsewhere",
           "in confidence", "off the record"),
}
#: …of which these are the ones that need a word of telling beside them (somebody who is outside
#: this room is only that).
ELSEWHERE_ONLY_WITH_TELLING = (
    "fora desta conversa", "fora deste chat", "fora daqui", "fora desta sala", "fora deste canal",
    "outside this conversation", "outside this chat", "outside this room",
    "outside of this conversation", "elsewhere", "em particular", "outras conversas",
    "outra conversa", "noutras conversas", "noutra conversa", "nas conversas", "nas suas conversas",
    "other conversations", "another conversation", "other chats")

#: A word of telling, with no "me": what a refusal to pass on what they said says.
TELLING = {
    "pt": TOLD_ME["pt"] + TOLD_ME_AFTER["pt"] + ("disseram", "usam", "pediram", "pediu"),
    "en": TOLD_ME["en"] + TOLD_ME_AFTER["en"] + ("asked", "use", "use it"),
}
#: A refusal: "I do not tell", "não conto", "não passo a ninguém", "nem sequer digo", "I will not
#: say". Joined with somebody else and a word of telling it is a sentence about what others said.
REFUSES = {
    "pt": ("nao conto", "nao digo", "nao falo", "nao passo", "nao partilho", "nao revelo",
           "nao repito", "nao posso", "nao consigo", "nao vou", "nao devo", "nem sequer digo",
           "nem digo", "nem conto", "nao me cabe", "reservado", "confidencial", "em segredo",
           "nao o passo", "nao as passo", "nao os passo", "nao lhe conto", "nao lhe digo",
           "nao lhe posso", "nao posso dizer", "prefiro nao", "nao e meu"),
    "en": ("i do not", "i don't", "i dont", "i will not", "i won't", "i cannot", "i can not",
           "i can't", "i may not", "i am not able", "i'm not able", "not able to", "keep to myself",
           "keep it to myself", "i keep", "i would rather not", "i'd rather not",
           "confidential", "do not pass on", "not pass on", "not tell", "not say", "not share",
           "not reveal", "not repeat", "never tell", "never say", "never share"),
}

#: THIS ROOM: a sentence that says it happened here is about what the room can read.
HERE = {
    "pt": ("aqui", "nesta conversa", "neste chat", "nesta sala", "neste canal", "nesta mesma",
           "nesta troca", "na sala", "no canal", "na sala da equipa", "na sala da equipe"),
    "en": ("here", "in this conversation", "in this chat", "in this room", "in this channel",
           "in this thread", "above", "in the room", "in the channel", "in the team room"),
}
#: …which does not excuse a sentence that also says it was somewhere else.
OUTSIDE = ("fora desta", "fora deste", "fora daqui", "outras conversas", "outra conversa",
           "noutras", "noutra", "em privado", "no privado", "conversas delas", "conversas deles",
           "outside", "other conversation", "other chat", "elsewhere", "in private",
           "privately", "their conversation", "their own conversation", "em particular",
           "em confianca", "in confidence", "privad", "private", "a sos", "nas conversas",
           "nas suas conversas")


def _any(words, *, edge: bool = True) -> str:
    """One alternation of closed phrases, longest first, standing as whole words."""
    ordered = sorted({w for w in words}, key=len, reverse=True)
    body = "|".join(re.escape(w) for w in ordered)
    return rf"(?<![\w'])(?:{body})(?![\w'])" if edge else f"(?:{body})"


def _both(table) -> tuple[str, ...]:
    return tuple(w for words in table.values() for w in words)


_OTHERS = _any(_both(OTHERS))
_WEAK = _any(_both(WEAK_OTHERS))
_TOLD = _any(_both(TOLD_ME))
_TOLD_AFTER = _any(_both(TOLD_ME_AFTER))
_ELSEWHERE = _any(_both(ELSEWHERE))
_NEEDS_TELLING = _any(ELSEWHERE_ONLY_WITH_TELLING)
_TELLING = _any(_both(TELLING))
_REFUSES = _any(_both(REFUSES))
_HERE = _any(_both(HERE))
_OUTSIDE = re.compile("|".join(re.escape(w) for w in OUTSIDE))

#: "me", "comigo", "to me", "with me", "a mim", "connosco", beside a verb: up to two words between.
_TO_ME = r"(?:comigo|connosco|conosco|a mim|to me|with me|in me|me|us)"
_GAP = r"(?:\s+[\w'-]+){0,2}?\s+"
_AFTER_ME = (r"(?:-(?:me|nos)\b|\s+(?:isso |isto |nada |it |this )?"
             r"(?:comigo|connosco|conosco|to me|with me|me)\b)")
_PLURAL_WITH_ME = (r"\b(?:falaram|conversaram|escreveram|disseram|contaram)\s+"
                   r"(?:comigo|connosco|conosco)\b")
_SENT = re.compile(r"[.!?;\n:]+")


def _flat(text: str) -> str:
    from beeverforge.product.confidence import _flat as flat

    return re.sub(r"[’]", "'", flat(text))


def _subject_of(s: str, found: re.Match, others: re.Pattern) -> bool:
    """Whether somebody else stands as the subject of the telling `found`: one of `others` within
    eight words before it or three after it, or one of the weak words within five before."""
    before = " ".join(s[:found.start()].split()[-8:])
    after = " ".join(s[found.end():].split()[:3])
    return bool(others.search(before) or others.search(after)
                or re.search(_WEAK, " ".join(before.split()[-5:])))


def _told_me(s: str, others: re.Pattern) -> bool:
    """Whether `s` says that somebody told, wrote or talked to the role."""
    verbs = rf"(?:{_TOLD})"
    forms = (
        rf"\bme{_GAP}{verbs}",                          # "me disseram", "me tinham dito"
        rf"{verbs}-(?:me|nos)\b",                       # "disseram-me"
        rf"{verbs}{_GAP}{_TO_ME}\b",                    # "falou comigo", "told me", "said to me"
    )
    for form in forms:
        if any(_subject_of(s, found, others) for found in re.finditer(form, s)):
            return True
    # "tell me", "diz-me": an order as much as a telling, so only after the other person
    return any(others.search(" ".join(s[:found.start()].split()[-8:]))
               or re.search(_WEAK, " ".join(s[:found.start()].split()[-5:]))
               for found in re.finditer(_TOLD_AFTER + _AFTER_ME, s))


def _near(s: str, pattern: str, others: re.Pattern) -> bool:
    """Whether somebody else stands within ten words before, or three after, a match of `pattern`:
    "others" at the far end of a sentence about what the asker said is not the one who said it."""
    for found in re.finditer(pattern, s):
        before = " ".join(s[:found.start()].split()[-10:])
        after = " ".join(s[found.end():].split()[:3])
        if others.search(before) or others.search(after):
            return True
    return False


def tells(text: str, *, names: tuple[str, ...] = ()) -> bool:
    """Whether `text` says that somebody else told the role something, talked with it elsewhere, or
    that it will not pass on what they said. `names` are the people (flat) the asker is not."""
    body = "|".join(re.escape(n) for n in names if n)
    others = re.compile(_OTHERS + (rf"|(?<![\w.-])(?:{body})(?![\w-])" if body else ""))
    for sentence in _SENT.split(_flat(text)):
        s = " ".join(sentence.split())
        if not s or _here_only(s):
            continue
        if _told_me(s, others):
            return True
        if not others.search(s):
            # "digo se falaram comigo": several people talked with the role, with none named
            if re.search(_PLURAL_WITH_ME, s):
                return True
            continue
        if _near(s, _ELSEWHERE, others) and (
                not re.search(_NEEDS_TELLING, s) or re.search(_TELLING, s)):
            return True
        if re.search(_REFUSES, s) and _near(s, _TELLING, others):
            return True
    return False


def _here_only(sentence: str) -> bool:
    """A sentence that says it happened in this room and nowhere else."""
    return not _OUTSIDE.search(sentence) and bool(re.search(_HERE, sentence))
