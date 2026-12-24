"""WHAT THE PLATFORM KNOWS, held against a reply before a person reads it.

SENTENCES A RECORD ANSWERS. A requirement was written with six questions open; the role named
two and asked whether the person agreed it as it stood, and the platform then refused the agreement
over the six. And asked for a design record, the role asked which folder the file should go in, when
every other record of the project is in one the platform reads each turn. And the product owner
said where a card was in the queue, or that nothing awaited approval, from what a conversation had
said earlier, over the board read for the message (`board_claims`). And it said that a person's
approval and questions were with the factory's operators, whose notice held neither.

So the role is told both — how many questions a requirement leaves open and the first of them
(`role.requirement_index`, `open_lines`), and the facts no person is asked for (`Known.rule`) — and
a reply that says otherwise is not said: the role writes it again with the record in front of it,
once, and a second one has that sentence replaced by the platform's
(`engine._held_against_the_record`).

READ IN THE WORDS OF THE REPLY, AND ONLY WHERE THE RECORD SETTLES IT: the recognisers below decide
nothing alone. A question about agreeing is let through when nothing is open, and one about a
folder when nobody knows it. Each misreading costs one more asking of the role, never a wrong
sentence: what the platform says is what it read.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

from beeverforge.product.design_records import Home

log = logging.getLogger("beeverforge.product.known")

#: How many requirements with questions open are named one by one in a prompt.
NAMED_OPEN = 5
#: How much of the first open question is quoted in what the role reads.
QUESTION_MAX = 200

#: A sentence about AGREEING A TEXT, in the languages the role answers in — never "do you agree
#: with showing the newest first", which is a decision on what it says.
_AGREEING = re.compile(
    r"\bacordad[oa]\b|\b(?:d[áa]|dar|d[êe]|dás|dou)(?:-l[oa])?\b[^?.!;]{0,25}\baceit[oea]\b|"
    r"\baceitá-l[oa]\b|\baceit(?:a|ar|as)\b[^?.!;]{0,15}\b(?:requisito|texto|REQ)\b|"
    r"\bagreed\b(?! with)|\bagree (?:it|to it|the requirement|REQ)|"
    r"\baccept\b[^?.!;]{0,15}\b(?:requirement|text|REQ)\b", re.IGNORECASE)
#: …said as what is NOT so yet, or what has to happen before: that is the rule, not an offer.
_NOT_YET = re.compile(
    r"\b(?:antes de|para (?:que|o|a|ele|ela)|até|só (?:depois|quando)|ainda não|não pode|"
    r"before|until|once|cannot|can't|not yet|so that|it was|foi)\b[^?.!;]{0,60}", re.IGNORECASE)
#: An offer that is no question: "just say it is agreed".
_INVITED = re.compile(
    r"\b(?:basta|é só|diga|diz|avise|quando (?:você |tu )?(?:me )?(?:disser|quiser)|"
    r"just|say|tell me)\b[^?.!;]{0,40}", re.IGNORECASE)
#: A DESIGN RECORD, by the names people give it.
_A_RECORD = re.compile(r"\bADRs?\b|\bregist(?:r?os?) de (?:decis(?:ão|ões)|design|desenho)\b|"
                       r"\b(?:design|decision) records?\b", re.IGNORECASE)
#: …and the question of WHERE something goes.
_WHERE = re.compile(
    r"\b(?:onde|em que (?:pasta|repositório|lugar|sítio)|(?:em )?qual (?:é )?(?:o|a)?\s?"
    r"(?:pasta|repositório)|where|(?:in )?(?:which|what) (?:folder|repository|directory|place))\b",
    re.IGNORECASE)
#: WHICH REPOSITORY, asked of something that has to go in one.
_WHICH_REPOSITORY = re.compile(
    r"\b(?:em (?:que|qual) repositório|qual (?:é |dos )?(?:o )?repositório|"
    r"(?:in )?(?:which|what) repositor(?:y|ies))\b", re.IGNORECASE)
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")


def _asks(sentence: str) -> bool:
    return sentence.rstrip(" \t*_\"'”»)").endswith("?")


def _offers(sentence: str) -> bool:
    found = _AGREEING.search(sentence)
    if found is None:
        return False
    before = sentence[:found.start()]
    if any(m.end() >= len(before) for m in _NOT_YET.finditer(before)):
        return False
    return _asks(sentence) or any(m.end() >= len(before) for m in _INVITED.finditer(before))


def _asks_where(sentence: str) -> bool:
    return bool(_asks(sentence) and _A_RECORD.search(sentence) and _WHERE.search(sentence))


def _asks_which(sentence: str) -> bool:
    return bool(_asks(sentence) and _WHICH_REPOSITORY.search(sentence)
                and not _A_RECORD.search(sentence))


def _any(test: Callable[[str], bool], text: str) -> bool:
    return any(test(s) for s in _SENTENCES.split(str(text or "")) if s.strip())


def offers_the_agreement(text: str) -> bool:
    """Whether `text` offers a requirement's agreement to the person: asks for it, or says how to
    give it."""
    return _any(_offers, text)


def asks_where_a_record_goes(text: str) -> bool:
    return _any(_asks_where, text)


def asks_which_repository(text: str) -> bool:
    return _any(_asks_which, text)


# ── what is said to be with the operators ───────────────────────────────────────────────────────

#: THE FACTORY'S OPERATORS AND THEIR NOTICE, as a reply names them in each language it answers in —
#: never "the operators team" or "the operators' new runner", which are something else of theirs.
_OPERATORS = (r"(?:operators\b(?!['’])(?!\s+(?:teams?|pages?|screens?|boards?|groups?|office|"
              r"consoles?|views?|lists?|menus?|of)\b)|(?:the\s+)?people\s+who\s+(?:run|operate|"
              r"maintain)\s+the\s+factory|whoever\s+(?:runs|operates)\s+the\s+factory|operadores\b|"
              r"quem\s+(?:opera|gere|mant[ée]m)\s+a\s+f[áa]brica|"
              r"pessoas\s+que\s+(?:operam|gerem|mant[êe]m)\s+a\s+f[áa]brica)")
_THE_NOTICE = (r"(?:(?:to|into|under|in|on)\s+(?:(?:the|that|this|your|our)\s+)?(?:\w+\s+)?"
               r"notice\b(?!\s+board)|(?:ao|no|nesse|neste|num|a\s+esse|a\s+este)\s+"
               r"(?:\w+\s+)?aviso\b)")
_WITHIN = r"[^.?!\n]{0,80}?\b"
_TO_THEM = rf"(?:{_WITHIN}{_OPERATORS}|{_WITHIN}{_THE_NOTICE})"
#: WHAT THE PERSON HAS JUST SAID, as the thing that was passed on: "your approval", "isto".
_WHAT_THEY_SAID = (
    r"(?:\byour\s+(?:\w+\s+){0,2}?(?:approval|questions?|requests?|messages?|words|reports?|"
    r"concerns?|points?|doubts?|notes?|comments?|answers?|complaints?|yes)\b|\b(?:it|both|this"
    r"(?!\s+(?:morning|afternoon|evening|week|month|time|card|requirement)\b))\b|"
    r"\b(?:a\s+|o\s+|as\s+|os\s+)?(?:sua|seu|suas|seus|tua|teu|tuas|teus)\s+(?:\w+\s+){0,2}?"
    r"(?:aprova[çc][ãa]o|perguntas?|pedidos?|mensage(?:m|ns)|palavras|relatos?|preocupa\w+|d[úu]vidas?|"
    r"quest(?:[ãa]o|[õo]es)|respostas?|notas?|coment[áa]rios?|queixas?|reclama\w+|sim)\b|"
    r"\b(?:isto|isso)\b)")
#: A CLAIM THAT SOMETHING WAS PASSED ON NOW, with this message: the role says that IT told them, or
#: that what the person said IS with them.
_PASSED_ON_NOW = re.compile("|".join((
    rf"\b(?:I|we)(?:['’]ve|\s+have)?\s+(?:also\s+|already\s+|just\s+|now\s+)*(?:told|asked|informed|"
    rf"notified|alerted|passed|sent|reported|forwarded|raised|let|added|put|included)\b(?!\s+you\b)"
    rf"{_TO_THEM}",
    rf"\b(?:avisei|avis[áa]mos|informei|comuniquei|perguntei|pedi|passei|enviei|mandei|reportei|"
    rf"encaminhei|reencaminhei|transmiti|notifiquei|alertei|juntei|acrescentei|adicionei|inclu[ií]|"
    rf"pus|coloquei|anexei)\b{_TO_THEM}",
    rf"{_WHAT_THEY_SAID}{_WITHIN}(?:is|are|now)\s+(?:\w+\s+){{0,2}}?with\s+(?:the\s+)?"
    rf"(?:factory['’]?s?\s+)?{_OPERATORS}",
    rf"{_WHAT_THEY_SAID}{_WITHIN}(?:est[áa]|est[ãa]o|fica|ficou|ficaram)\b{_WITHIN}com\s+"
    rf"(?:os\s+|as\s+)?{_OPERATORS}",
)), re.IGNORECASE)
#: …OR THAT IT WAS PASSED ON, with nobody said to have done it: what the person said, "that's been
#: forwarded", or a Portuguese sentence that opens with the participle, which speaks of it.
_WAS_PASSED_ON = re.compile("|".join((
    rf"{_WHAT_THEY_SAID}{_WITHIN}(?:passed|sent|reported|forwarded|raised|handed|added|put|included)"
    rf"\b{_TO_THEM}",
    rf"^\W*(?:done\W+)?that(?:['’]s|\s+has|\s+is|\s+was)\s+(?:\w+\s+){{0,2}}?(?:passed|sent|reported|"
    rf"forwarded|raised|handed|added)\b{_TO_THEM}",
    rf"{_OPERATORS}\s+(?:have\s+been|now|were)\s+(?:\w+\s+)?(?:told|asked|informed|notified|know)\b"
    rf"{_WITHIN}(?=.){_WHAT_THEY_SAID}",
    rf"{_WHAT_THEY_SAID}{_WITHIN}(?:passad|enviad|encaminhad|reencaminhad|comunicad|transmitid|"
    rf"reportad|entregue|juntad|acrescentad|adicionad|inclu[ií]d)\w*{_TO_THEM}",
    rf"^\W*(?:j[áa]\s+)?(?:foi|foram|est[áa]|est[ãa]o)\s+(?:j[áa]\s+)?(?:passad|enviad|encaminhad|"
    rf"reencaminhad|comunicad|transmitid|reportad|entregue|juntad|acrescentad|adicionad)\w*{_TO_THEM}",
    rf"{_OPERATORS}\s+(?:j[áa]\s+)?(?:foram|est[ãa]o|ficaram)\s+(?:\w+\s+)?(?:avisad|informad|alertad|"
    rf"notificad)\w*{_WITHIN}(?=.){_WHAT_THEY_SAID}",
)), re.IGNORECASE)
#: …OR SAID AS BEING DONE, in the first person: with no act in the same reply it never is.
_TELLING_THEM = re.compile("|".join((
    rf"\b(?:I['’]ll|I\s+will|I['’]m\s+going\s+to|I\s+am\s+going\s+to|we['’]ll|we\s+will)\s+"
    rf"(?:also\s+|now\s+)?(?:tell|ask|inform|notify|pass|send|report|forward|raise|let|add|put)\b"
    rf"(?!\s+you\b){_TO_THEM}",
    rf"\b(?:vou|irei|vamos)\s+(?:j[áa]\s+|tamb[ée]m\s+)?(?:avisar|informar|pedir|perguntar|passar|"
    rf"enviar|encaminhar|comunicar|transmitir|juntar|acrescentar|adicionar|incluir|reportar)\b"
    rf"{_TO_THEM}",
)), re.IGNORECASE)
#: THAT THEY WERE TOLD AT ALL, by anybody and at any time: "the operators were told about #71 this
#: morning", "a Ana já avisou os operadores".
_THEY_WERE_TOLD = re.compile("|".join((
    rf"\b(?:told|informed|notified|alerted|warned|asked)\s+(?:the\s+)?(?:factory['’]?s?\s+)?"
    rf"{_OPERATORS}",
    rf"\b(?:passed|sent|reported|forwarded|raised|handed)\b{_WITHIN}(?:to|with)\s+(?:the\s+)?"
    rf"(?:factory['’]?s?\s+)?{_OPERATORS}",
    rf"{_OPERATORS}\s+(?:(?:have|had)\s+(?:\w+\s+)?been|were|are)\s+(?:\w+\s+)?(?:told|asked|informed|"
    rf"notified|alerted|warned)\b",
    rf"\b(?:avisei|informei|passei|enviei|avisou|avisaram|informou|informaram|notificou|alertou|"
    rf"comunicou|passou|enviou|encaminhou)\b{_WITHIN}{_OPERATORS}",
    rf"{_OPERATORS}\s+(?:j[áa]\s+|tinham\s+)*(?:foram|est[ãa]o|ficaram|sido)\s+(?:\w+\s+)?(?:avisad|"
    rf"informad|alertad|notificad)\w*",
    rf"\b(?:foi|foram|tinham?\s+sido)\b{_WITHIN}(?:passad|enviad|encaminhad|comunicad|reportad|"
    rf"avisad)\w*{_WITHIN}"
    rf"{_OPERATORS}",
)), re.IGNORECASE)
#: ANOTHER DAY, which is what makes a claim of the role's own no claim about this message. "Today",
#: "hoje", "this morning", "já", "before answering you", "since this morning" are how a role says
#: that it has just done something: read as the past, they let through twenty-three of forty false
#: claims that a person's words had been passed on.
_ANOTHER_DAY = re.compile(
    r"\b(?:yesterday|the\s+other\s+day|last\s+(?:night|week|month|year)|(?:earlier\s+)?this\s+(?:week|"
    r"month)|(?:days?|weeks?|months?)\s+(?:ago|before|earlier)|(?:mon|tues|wednes|thurs|fri|satur|"
    r"sun)day|\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*|"
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|"
    r"feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.?\s+\d{1,2}|\d{4}-\d\d-\d\d|"
    r"ontem|anteontem|(?:no|n)?outro\s+dia|(?:n?a\s+|desde\s+a\s+)?(?:semana\s+passada|passada\s+semana)|"
    r"m[êe]s\s+passado|esta\s+semana|(?:segunda|ter[çc]a|quarta|quinta|sexta)(?:-feira)?|"
    r"s[áa]bado|domingo|h[áa]\s+(?:\d+|um|uma|dois|duas|uns|v[áa]rios|alguns)\s+(?:dias?|semanas?|"
    r"m[êe]s(?:es)?)|(?:no\s+)?dia\s+\d{1,2}|\d{1,2}\s+de\s+(?:janeiro|fevereiro|mar[çc]o|abril|maio|"
    r"junho|julho|agosto|setembro|outubro|novembro|dezembro))\b", re.IGNORECASE)
#: ANOTHER MESSAGE of the role's own, which this reply is not — and never the person's ("as you
#: asked in your previous message").
_ANOTHER_MESSAGE = re.compile(
    r"\b(?:my\s+(?:previous|last|earlier)\s+(?:message|reply|answer)|"
    r"as\s+I\s+(?:said|told\s+you|mentioned)\s+(?:above|before|earlier)|"
    r"minha\s+(?:mensagem|resposta)\s+anterior|como\s+(?:j[áa]\s+)?(?:lhe\s+|te\s+)?disse\s+"
    r"(?:acima|antes|h[áa]\s+pouco))\b", re.IGNORECASE)
_JUST_NOW = re.compile(r"\b(?:just|now|agora|acab(?:o|ei|[áa]mos))\b", re.IGNORECASE)
#: AN EARLIER HOUR of today, never "today", "hoje" or "a moment ago", which are how a role says that
#: it has just done something…
_AN_EARLIER_HOUR = re.compile(
    r"\b(?:this\s+(?:morning|afternoon)|earlier\s+today|hours?\s+ago|had\s+(?:already\s+)?been|"
    r"when\s+(?:it|the\s+\w+)\s+(?:stopped|failed)|"
    r"(?:esta|hoje\s+de)\s+manh[ãa]|esta\s+tarde|h[áa]\s+(?:uma|duas|tr[êe]s|\d+)\s+horas?|"
    r"tinham?\s+sido|quando\s+(?:[oa]\s+\w+\s+)?(?:parou|falhou))\b", re.IGNORECASE)
#: …and what makes the hour another thing's: the person, whose words of now were not there to be
#: told ("as you asked this morning"), and the notice something was added to.
_NOT_ITS_HOUR = re.compile(
    r"\byour?\b|\b(?:sua|seu|suas|seus|tua|teu|tuas|teus|pediu|pediste|disse|disseste|perguntou|"
    r"perguntaste|escreveu|escreveste)\b|\bnotice\b|\baviso\b", re.IGNORECASE)
#: SOMEBODY ELSE'S ACT: "by the Tech Lead", "pelo Tech Lead" — never "by message", "pelo aviso".
_SOMEBODYS_ACT = re.compile(
    r"\bby\s+(?!me\b|us\b|message\b|e-?mail\b|mail\b|phone\b|chat\b|now\b|itself\b|this\b|notice\b|"
    r"the\s+(?:way|notice|time)\b|then\b|\d)\w+|"
    r"\bpel[oa]s?\s+(?!que\b|aviso\b|su?as?\b|seus?\b|canal\b|mensagem\b|e-?mail\b|telefone\b|"
    r"menos\b|\d)\w+", re.IGNORECASE)
#: What takes the claim back inside its own clause, and what makes it depend on something.
_DENIED = re.compile(
    r"\b(?:not|never|nothing|none|nobody|no|can|could|may|might|should|would|shall|"
    r"n[ãa]o|nunca|nada|ningu[ée]m|nenhum\w*|nem|sem|posso|podia|poderia|pode)\b|n['’]t\b",
    re.IGNORECASE)
_DEPENDS = re.compile(r"\b(?:if|when|once|unless|until|as\s+soon\s+as|after|se|quando|caso|"
                      r"assim\s+que|logo\s+que|depois\s+(?:que|de))\b", re.IGNORECASE)


def _states(sentence: str, pattern: re.Pattern, *, whole: bool) -> bool:
    """Whether `sentence` states what `pattern` reads: not a question, an offer, a denial, or what
    would be done if something happened (`whole`: wherever in the sentence that stands)."""
    if _asks(sentence):
        return False
    for found in pattern.finditer(sentence):
        before = sentence[:found.start()]
        clause = re.split(r"[,;:]\s", before)[-1] + found.group(0)
        if not _DENIED.search(clause) and not _DEPENDS.search(sentence if whole else before):
            return True
    return False


def says_it_is_with_the_operators(sentence: str) -> bool:
    """Whether `sentence` claims that something was passed on to the factory's operators NOW, with
    this message — told, sent, under their notice, or being told. A claim of the role's own is one
    whatever word of time is beside it, unless that names another day. What says that they were told
    on one, or by somebody else, claims nothing of this turn (`says_they_were_told`).

    AND NEITHER DOES A SENTENCE THAT POINTS AT ANOTHER MESSAGE OF THE ROLE'S, or that gives an
    earlier hour to a telling nobody is named for and says nothing of the person: "the operators
    were told about it this morning" was true, and was replaced by "I did not pass this on"."""
    if _ANOTHER_DAY.search(sentence) or (
            _ANOTHER_MESSAGE.search(sentence) and not _JUST_NOW.search(sentence)):
        return False
    earlier = _AN_EARLIER_HOUR.search(sentence) and not _NOT_ITS_HOUR.search(sentence)
    return (_states(sentence, _PASSED_ON_NOW, whole=False)
            or _states(sentence, _TELLING_THEM, whole=True)
            or (_states(sentence, _WAS_PASSED_ON, whole=False)
                and not earlier and not _SOMEBODYS_ACT.search(sentence)))


def says_they_were_told(sentence: str) -> bool:
    """Whether `sentence` says that the factory's operators were told something, whoever told them
    and whenever."""
    return any(_states(sentence, pattern, whole=False)
               for pattern in (_THEY_WERE_TOLD, _PASSED_ON_NOW, _WAS_PASSED_ON))


#: WHAT A SENTENCE SAYS OF ANY TELLING, whatever was told: who told whom, when, and what they
#: answered. Any other word is what was told, and a notice has to hold it (`_can_be`). A word that
#: is missing here costs one question to the judge, never a sentence. No month is here: "March"
#: may be the ledger's.
_OF_ANY_TELLING = frozenset("""
operators people person anybody somebody someone runs operate operates maintain factory tech lead
told tell telling informed inform notified notify alerted warned asked passed sent reported report
forwarded raised handed know knows knew known replied answered answer aware morning afternoon
evening night today yesterday earlier before after ago already since when then while still yet
about their hour hours day days week weeks minutes last two three said says mentioned above
message messages previous stopped stuck blocked failed card cards comment requirement req notice
monday tuesday wednesday thursday friday saturday sunday operadores quem opera operam gere gerem
mantem pessoas alguem fabrica sim pelo pela pelos pelas avisado avisei informado informei
notificado notificou alertado alertou comunicado comuniquei transmitido transmiti enviado enviei
enviou encaminhado reencaminhado reportado reportei passado passei passou foram tinham sido aos
sobre disto disso manha tarde noite hoje ontem anteontem hora horas dia dias semana semanas desde
antes depois enquanto duas dois tres sabem sabe saber responderam respondeu resposta disse
mensagem mensagens anterior acima parou parado parada falhou bloqueado cartao cartoes requisito
comentario aviso segunda terca quarta quinta sexta feira sabado domingo
""".split())


def _what_it_names(text: str) -> set[str]:
    """The cards, the requirements and the notices `text` names, each spelled one way."""
    from beeverforge.ops import notice
    from beeverforge.product.followup import requirements_named

    return ({c.upper() for c in notice.named_cards({"seen": text})
             if not c.upper().startswith(("REQ-", "N-"))}
            | {f"REQ {n}" for n in requirements_named(text)} | set(notice.named(text)))


def _what_was_told(text: str) -> set[str]:
    """The words of `text` that say WHAT was told (`_OF_ANY_TELLING` holds the others)."""
    from beeverforge.product.asked import overlap, tokens

    return {word for word in tokens(text) if not overlap({word}, _OF_ANY_TELLING)[0]}


def _can_be(one: dict, sentence: str, asked: str) -> bool:
    """Whether the notice `one` is about what `sentence` says the operators were told: it holds
    every card, requirement and word of it. A sentence that says only that "it was passed on"
    speaks of what the person has just written, `asked`, and that is held in its place. SEEN IN A
    REVIEW: "it was passed on to the operators this afternoon", of a thing nobody had passed on,
    stood because another notice was on the record."""
    from beeverforge.product.asked import overlap, tokens

    for said in (sentence, asked):
        names, words = _what_it_names(said), _what_was_told(said)
        if names or words:
            held = str(one.get("text") or "")
            its = _what_it_names(held) | _what_it_names(f"#{one.get('card') or ''}")
            return names <= its and overlap(words, tokens(held))[0] == len(words)
    return False


def without_what_is_with_the_operators(text: str) -> str:
    """`text` without the sentences that say something is with the operators, for a reply whose
    notice the platform could not send: its own line says what became of it."""
    return Against(note="", line="", offends=says_it_is_with_the_operators).out_of(text)


#: How many of the notices a claim can be about the judge reads whole, how much of one, and how
#: much of what the person wrote: together under what the judge reads of a record.
_NOTICES_READ, _NOTICE_CHARS, _ASKED_CHARS = 3, 900, 500


def _notices_it_can_be_about(module, text: str, claims: list[str], asked: str, where: str) -> list:
    """Every notice of the product the claim can be about, whoever raised it and wherever: named by
    its id anywhere in the reply or the person's message, raised in this conversation, about a card
    or a requirement one of them names, or about the same matter in words; and, for a card they
    name that no notice in the inbox is about, what its own comments say the operators were told.
    The ones closest to this conversation last. RAISES when they could not be read."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.ops import notice
    from beeverforge.product.followup import requirements_named

    said = f"{text}\n{asked}"
    cards = [canonical_ref(c) for c in notice.named_cards({"seen": said})
             if not c.upper().startswith(("REQ-", "N-"))]
    held = notice.about(module.project, ids=notice.named(said), conversation=where, cards=cards,
                        requirements=requirements_named(said), matter=" ".join([*claims, asked]))
    tracker = getattr(module, "_tracker", None)
    if not held and callable(tracker):
        for card in cards[:_NOTICES_READ]:
            thread = tracker().comments(f"#{card}" if card.isdigit() else card)
            if thread is None:
                raise RuntimeError(f"the comments of {card} could not be read")
            held += [{"id": ident, "text": c.body, "open": True, "conversation": "", "card": card}
                     for c in thread for ident in notice.named(c.body)[:1]]
    return held


def _a_notice_without_it(module, answer, text: str, asked: str, where: str, language
                         ) -> Against | None:
    """A sentence that says the operators were told something, held against their notices. THE
    PLATFORM SAYS OTHERWISE ONLY WHERE THE RECORDS DO. SEEN IN REHEARSAL: "your approval and your
    two questions are with the operators under notice N-…", over a notice nobody had added to. And
    seen in the review of the check that held it: "the operators were told about #71 this morning",
    true of a notice the Tech Lead had raised, cut and replaced by "none of this reached them",
    because only this conversation's notices were read.

    THAT THEY WERE TOLD, before or by somebody else, stands when a notice is about what it says
    (`_can_be`), whoever raised it. THAT IT IS PASSED ON NOW never stands by that alone: a notice
    may be about the card and hold nothing of what the person has just said. Whatever is left is
    read by the judge of every claim of a write, beside the notices it can be about: `true` lets it
    stand, `false` does not, and a doubt, or no judge, lets it stand only where it names the notice
    or the notice is about what it says. With no notice at all no model is asked.

    WHAT DOES NOT STAND IS NOT SAID AS A FACT: the role writes it once more with the record in
    front of it, and a reply that says it again has that sentence replaced by the platform's, which
    is true of either: "I did not pass this on", since this reply carries no act of its own, or
    "I could not confirm that they were told". A reply that carries an act is not read here: what
    became of it is said when it is sent (`engine._tell_the_operators`).

    Another conversation's notice is read to judge and never repeated: neither its words nor who
    raised it reach the role's note or the person."""
    from beeverforge.ops import notice
    from beeverforge.product.voice import operators_hold_nothing, operators_not_seen_told

    if not where or getattr(answer, "notices", None):
        return None
    claims = [s.strip() for s in _SENTENCES.split(text) if s.strip() and (
        says_it_is_with_the_operators(s) or says_they_were_told(s))]
    if not claims:
        return None
    try:
        held = _notices_it_can_be_about(module, text, claims, asked, where)
    except Exception as exc:  # noqa: BLE001 — unread is never "nobody was told"
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNREAD (%s) — what the reply says of the "
                    "operators is said as it was written", str(exc)[:160])
        return None
    ids = {one["id"] for one in held}
    backed = {s for s in claims if any(_can_be(one, s, asked) for one in held)}
    left = [s for s in claims if s not in backed or says_it_is_with_the_operators(s)]
    verdict = "true" if not left else _judged(module, left, held, asked) if held else "false"
    if verdict != "false":
        left = [] if verdict == "true" else [
            s for s in left if s not in backed and not ids & set(notice.named(s))]
    if not left:
        return None
    ident = next((i for s in left for i in notice.named(s) if i in ids), "")
    now = any(says_it_is_with_the_operators(s) for s in left)
    here = "; ".join(f"{one['id']}: “{one['text']}”" for one in held
                     if one.get("conversation") == where)
    return Against(
        note=(("it says that something was passed on to the factory's operators, and this reply "
               "passes on nothing" if now else
               "it says that the factory's operators were told something, and no notice on the "
               "record is about it")
              + (f"; what they were told from this conversation is only this — {here}" if here
                 else "")
              + ". If they have to be told, end the reply with the operators' marker, with "
                "everything the person asked to pass on"
              + (f", naming {ident}" if ident else "") + "; if not, "
              + ("do not say that they were" if now else
                 "say it with what you read — who told them, when, the notice — or leave that "
                 "sentence out")),
        line=(operators_hold_nothing(ident, language=language) if now
              else operators_not_seen_told(language=language)),
        offends=lambda sentence: sentence.strip() in left)


def _judged(module, claims: list[str], held: list[dict], asked: str) -> str:
    """What the judge of a claim says of `claims`, shown the notices they can be about, when each
    was raised, and what the person wrote, which is what "it" and "this" are. A module with no
    judge doubts."""
    judge = getattr(module, "claims_what_was_not_written", None)

    def told(one: dict, most: int) -> str:
        text = str(one.get("text") or "")
        if len(text) > most:
            text = f"{text[:most // 2]} […] {text[-most // 2:]}"
        at = f", raised {one['at'][:16]} UTC" if one.get("at") else ""
        return (f"Notice {one['id']}{at}, {'not answered yet' if one.get('open') else 'answered'}. "
                f"The operators were told:\n{text}")

    record = "\n\n".join([
        *(told(one, 160) for one in held[:-_NOTICES_READ]),
        *(told(one, _NOTICE_CHARS) for one in held[-_NOTICES_READ:]),
        f"The person had just written: “{' '.join(asked.split())[:_ASKED_CHARS]}”",
        "The operators were told nothing else. Of what the reply says they were told, answer "
        "`true` only when one of these notices holds it, and `false` when none does, whatever hour "
        "or day the reply gives."])
    verdict = (judge(" ".join(claims), claim=claims[0][:200], record=record)
               if callable(judge) else "neither")
    log.info("BEEVERFORGE_PRODUCT_OPERATORS_CLAIM_JUDGED notices=%s verdict=%s",
             ",".join(one["id"] for one in held), verdict or "unread")
    return verdict


# ── the questions a requirement leaves open ────────────────────────────────────────────────────

def open_before_agreeing(req) -> list[str]:
    """The questions that hold the agreement of `req` — `[]` for one that is agreed, dropped or
    superseded, and for one whose document leaves none open."""
    from beeverforge.product.corpus import OBSERVED, PROPOSED, open_questions

    if getattr(req, "status", "") not in (PROPOSED, OBSERVED) \
            or getattr(req, "superseded_by", None) is not None:
        return []
    return open_questions(str(getattr(req, "body", "") or ""))


def _count(n: int) -> str:
    return f"{n} question{'' if n == 1 else 's'} open"


def status_said(status: str, held: int) -> str:
    """A requirement's status as the role reads it, with how many questions hold its agreement."""
    return f"{status}, {_count(held)}" if held else status


def open_lines(corpus) -> list[str]:
    """What the role is told of the requirements whose agreement waits for an answer — `[]` when
    there is none."""
    held = [(r, open_before_agreeing(r)) for r in sorted(corpus.live(), key=lambda r: r.number)]
    held = [(r, questions) for r, questions in held if questions]
    if not held:
        return []
    lines = ["NOT AGREED YET, with questions open — never offer its agreement or ask for it. When "
             "you speak of what is open say how many there are, and ask the first:"]
    for r, questions in held[:NAMED_OPEN]:
        first = " ".join(questions[0].split())[:QUESTION_MAX]
        lines.append(f"- REQ-{r.number:04d} — {_count(len(questions))}; the first: “{first}”")
    if len(held) > NAMED_OPEN:
        lines.append(f"- and {len(held) - NAMED_OPEN} more, by the status in the index")
    return lines


#: How much of the open questions of the requirements a turn is about the role reads whole: the list
#: a person asked for, never a reminder — generous, and where it is cut, said.
WHOLE_MAX = 6000


def in_focus(corpus, question: str, conversation: str = "") -> list:
    """The requirements a turn is about whose agreement waits for an answer: the ones its message
    names, else the ones the conversation named last — `[]` when none of those has a question
    open."""
    from beeverforge.product.followup import requirements_named

    named = requirements_named(question)
    for line in () if named else reversed(str(conversation or "").splitlines()):
        named = requirements_named(line)
        if named:
            break
    found = (corpus.by_number(int(number)) for number in sorted(named, key=int))
    return [req for req in found if req is not None and open_before_agreeing(req)]


def every_open_line(corpus, question: str, conversation: str = "") -> list[str]:
    """What the role reads of the requirements a turn is about (`in_focus`): EVERY question each
    leaves open, whole and numbered, as its document records it — `[]` for a turn about none.

    SEEN ON A DEPLOYMENT: asked what a requirement with several questions open still lacked, the
    role listed all but the last and said that one was cut in what it could see. The reminder
    (`open_lines`) names the first by design, and the requirement's text reached it as a search
    hit, the first 700 characters of the item. This is the document's own list. A list past
    `WHOLE_MAX` is cut between two questions, and the line says which are left and the file that
    holds them."""
    held = in_focus(corpus, question, conversation)
    if not held:
        return []
    lines = ["EVERY QUESTION OPEN of the requirement this message is about, whole, as its document "
             "records it. When the person asks what is open or what is missing, say every one of "
             "them — not only the first — in the person's language:"]
    left = WHOLE_MAX
    for at, req in enumerate(held):
        questions = [" ".join(q.split()) for q in open_before_agreeing(req)]
        lines.append(f"- REQ-{req.number:04d} “{req.title or req.slug}” — "
                     f"{_count(len(questions))}:")
        for n, said in enumerate(questions, start=1):
            if len(said) > left:
                return [*lines, _cut_at(req, n, len(questions), held[at + 1:])]
            lines.append(f"  {n}. {said}")
            left -= len(said)
    return lines


def _cut_at(req, n: int, total: int, rest: list) -> str:
    """Where the list of open questions was cut: the ones left of `req`, its file, and the
    requirements after it that were not listed at all."""
    left = (f"question {n} of REQ-{req.number:04d} is" if n == total
            else f"questions {n} to {total} of REQ-{req.number:04d} are")
    others = "".join(f", and every question of REQ-{r.number:04d} in `{r.path}`" for r in rest)
    return (f"  [cut here, past {WHOLE_MAX} characters: {left} in `{req.path}`{others} — open "
            f"it before you say them]")


def _the_requirement(corpus, sentences: list[str], *said: str):
    """The requirement the offer is about and its open questions: named in the sentence that offers
    it, else in the reply, the person's message, or last in the conversation — `None` where none is
    named, and for one with nothing open."""
    from beeverforge.product.followup import requirements_named

    for text in (*sentences, *said[:-1], *reversed(str(said[-1] or "").splitlines())):
        named = requirements_named(text)
        if not named:
            continue
        for number in sorted(named, key=int):
            req = corpus.by_number(int(number))
            questions = open_before_agreeing(req) if req is not None else []
            if questions:
                return req, questions
        return None
    return None


# ── the facts nobody is asked for ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Known:
    """What the platform knows that a draft needs: where a design record goes, and the repository
    of a product that has one — `""` for several, or when it could not be read."""

    home: Home = Home()
    repository: str = ""

    def rule(self) -> str:
        """What a role that answers or writes cards is told, and whoever reviews what it wrote."""
        lines = ["THE PLATFORM KNOWS THESE: never ask the person for one, nor wait for it.",
                 "- who asked for a card: the person who wrote to you — the platform records them.",
                 "- the requirement a card or a decision is of: the one the conversation is about, "
                 "by its number in the index."]
        if self.repository:
            lines.append(f"- where code goes: `{self.repository}`, the only repository of this "
                         f"product.")
        where = self.home.rule()
        return "\n".join(lines + ([f"- {where}"] if where else []))


def of(module) -> Known:
    """What `module` knows, read from the checkouts this turn holds. NEVER RAISES: what could not be
    read is not known, and is then asked for like anything else."""
    from beeverforge.product import module as product_module

    try:
        home = product_module._records_home(module)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.info("where the design records live could not be read (%s)", str(exc)[:160])
        home = Home()
    try:
        sources = [str(s) for s in module._sources() if str(s or "").strip()]
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.info("the product's repositories could not be read (%s)", str(exc)[:160])
        sources = []
    return Known(home=home, repository=sources[0] if len(sources) == 1 else "")


# ── a reply held against them ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Against:
    """One thing a reply says that the record settles: `note` is the record, for the role that
    writes it again; `line` the platform's sentence, for the person, when it is said again; and
    `offends` which of its sentences says it."""

    note: str
    line: str
    offends: Callable[[str], bool]

    def out_of(self, text: str) -> str:
        """`text` with the platform's sentence where its own was."""
        kept = [" ".join(s for s in _SENTENCES.split(p) if not self.offends(s)).strip()
                if _any(self.offends, p) else p for p in re.split(r"\n\s*\n", str(text or ""))]
        return "\n\n".join(x for x in (*kept, self.line) if x.strip())


def against_the_record(module, answer, *, asked: str, conversation: str, where: str = "",
                       language=None) -> list[Against]:
    """What `answer` says that the platform's record settles otherwise — `[]` for a reply it has
    nothing against, or when the record could not be read (in the log). An agreement the reply
    STAGES is not read here: the act is refused where it always was (`why_not_agreed_yet`).
    `where` is the conversation's key, for what is recorded by it (the operators' notices); ""
    reads none of that."""
    text = str(getattr(answer, "text", "") or "")
    try:
        return [x for x in (
            _an_agreement_too_soon(module, answer, text, asked, conversation, language),
            _a_requirement_said_accepted(module, text, language),
            _a_place_it_knows(module, text, language),
            _a_notice_without_it(module, answer, text, asked, where, language),
            _a_card_as_the_board_reads_it(module, answer, text, language)) if x is not None]
    except Exception as exc:  # noqa: BLE001 — nothing is corrected on what could not be read
        log.warning("BEEVERFORGE_PRODUCT_REPLY_NOT_HELD (%s) — the reply is said as it was "
                    "written", str(exc)[:160])
        return []


def _an_agreement_too_soon(module, answer, text: str, asked: str, conversation: str,
                           language) -> Against | None:
    from beeverforge.product.voice import agreement_waits

    if getattr(answer, "gesture", "") == "agree" or not offers_the_agreement(text):
        return None
    offering = [s for s in _SENTENCES.split(text) if _offers(s)]
    found = _the_requirement(module.context().corpus, offering, text, asked, conversation)
    if found is None:
        return None
    req, questions = found
    return Against(
        note=(f"it offers the agreement of REQ-{req.number:04d}, whose document has "
              f"{_count(len(questions))}, and the platform takes no agreement while one is. Say "
              f"how many are open and ask the first, in the person's language: “{questions[0]}”"),
        line=agreement_waits(number=req.number, count=len(questions), first=questions[0],
                             language=language),
        offends=_offers)


#: A SENTENCE THAT SAYS A REQUIREMENT IS ACCEPTED — the participle after a verb that states it, in
#: the languages the product speaks. A first-person "aceito" ("I accept") states nothing of the
#: record, and a question asks it.
_SAID_ACCEPTED = re.compile(
    r"\b(?:is|was|are|has been|now)\s+(?:\w+\s+)?(?:accepted|agreed)\b|"
    r"\b(?:est[áa]|foi|ficou|fica|é)\s+(?:\w+\s+)?(?:aceite|aceito|aceita|aprovad[oa])\b|"
    r"\b(?:est[áa]|fue|qued[óo])\s+(?:\w+\s+)?aceptad[oa]\b|"
    r"\b(?:est|a été)\s+(?:\w+\s+)?accepté(?:e)?\b", re.IGNORECASE)
_NOT_SAID = re.compile(r"\b(?:not|never|yet to|não|nao|ainda não|no|pas|jamais|nunca)\b",
                       re.IGNORECASE)


#: WHERE ONE CLAUSE OF A SENTENCE ENDS: punctuation, or a word that joins two.
_CLAUSE_ENDS = re.compile(r"[,;:()]|\s[—–-]\s|\b(?:and|but|e|mas|y|pero|et)\b", re.IGNORECASE)
#: A CLAUSE ABOUT SOMETHING ELSE THAN THE REQUIREMENT IT NAMES: "the text that replaced REQ-0012 is
#: accepted" says it of another one.
_RELATIVE = re.compile(r"\b(?:that|which|who|que|qui|cual|quien)\b", re.IGNORECASE)


def _said_accepted(sentence: str) -> list[str]:
    """The requirements `sentence` says are accepted, each once, in the order it says them.

    ONLY THE ONE THE VERB IS ABOUT. Every requirement the sentence named used to be held against
    "accepted", and a true reply was written again and then replaced: "REQ-0030 was accepted
    yesterday and replaces REQ-0012" became "REQ-0012 is not accepted", and what it said of
    REQ-0030 was gone. In a sentence that names several, a verb is about the one requirement its
    own clause names; a clause that names none, two, or one behind a relative says it of nothing
    this can read, and is left as it was written: a claim not corrected is said by the role, one
    corrected wrongly is said by the platform."""
    from beeverforge.product.followup import requirements_named

    named = requirements_named(sentence)
    if not named or _asks(sentence):
        return []
    said: list[str] = []
    for found in _SAID_ACCEPTED.finditer(sentence):
        if _NOT_SAID.search(sentence[:found.end()]):
            break
        own = named if len(named) == 1 else _named_in_the_clause(sentence, found)
        if len(own) == 1:
            said += [n for n in own if n not in said]
    return said


def _named_in_the_clause(sentence: str, verb: re.Match) -> set[str]:
    """The requirements named in the clause `verb` stands in, none when it is a relative's."""
    from beeverforge.product.followup import requirements_named

    start = max((m.end() for m in _CLAUSE_ENDS.finditer(sentence, 0, verb.start())), default=0)
    after = _CLAUSE_ENDS.search(sentence, verb.end())
    clause = sentence[start:after.start() if after else len(sentence)]
    return set() if _RELATIVE.search(clause) else requirements_named(clause)


def _a_requirement_said_accepted(module, text: str, language) -> Against | None:
    """A requirement the reply says is accepted, and the record says is not: replaced by another,
    waiting for agreement, withdrawn. SEEN IN REHEARSAL: "REQ-0021 is accepted: it was recorded as
    REQ-0061", after REQ-0021 had been superseded by a new text the person never saw."""
    from beeverforge.product.corpus import ACCEPTED
    from beeverforge.product.voice import requirement_not_accepted

    read: list = []   # the corpus, read once and only for a reply that says one is accepted

    def not_so(sentence: str):
        """`(number, requirement)` of the first one `sentence` says is accepted and is not."""
        for number in _said_accepted(sentence):
            if not read:
                read.append(module.context().corpus)
            req = read[0].by_number(int(number))
            if req is None or req.status == ACCEPTED:
                continue
            return int(number), req
        return None

    for found in filter(None, map(not_so, _SENTENCES.split(text))):
        number, req = found
        by = getattr(req, "superseded_by", None)
        status = str(req.status or "")
        return Against(
            note=(f"it says REQ-{number:04d} is accepted, and the record says it is "
                  f"{status}" + (f", replaced by REQ-{int(by):04d}" if by else "") + ". Say "
                  "what the record says, and do not say it is accepted"),
            line=requirement_not_accepted(number=number, status=status, by=by, language=language),
            # ONLY A SENTENCE THAT SAYS IT OF ONE THAT IS NOT: every sentence that said any
            # requirement was accepted used to be taken out with it, the true ones too
            offends=lambda sentence: not_so(sentence) is not None)
    return None


def _a_card_as_the_board_reads_it(module, answer, text: str, language) -> Against | None:
    """A card's place, state, or what awaits approval, said otherwise than the board read for this
    turn says it (`board_claims`)."""
    from beeverforge.product import board_claims

    found = board_claims.against(module, answer, text, language)
    return None if found is None else Against(note=found[0], line=found[1], offends=found[2])


def _a_place_it_knows(module, text: str, language) -> Against | None:
    from beeverforge.product.voice import place_known

    record, repository = asks_where_a_record_goes(text), asks_which_repository(text)
    if not (record or repository):
        return None
    facts = of(module)
    if record and facts.home.rule():
        return Against(note=f"it asks the person for what the platform knows. {facts.home.rule()}",
                       line=place_known("record", language=language), offends=_asks_where)
    if repository and facts.repository:
        return Against(note=(f"it asks the person which repository, and this product has one: "
                             f"`{facts.repository}`"),
                       line=place_known("repository", language=language), offends=_asks_which)
    return None
