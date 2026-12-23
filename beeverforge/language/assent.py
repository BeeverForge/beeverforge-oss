"""Does this message ASSENT to what the platform just staged? — one table, every surface (#161).

Three hand-rolled vocabularies answered this before: `product/staging.py`, `runtime/slack/bot.py`
and (at phrase level) `actions/floor_intents.py`. The measured drift was `certo` — CORE on the
product channel, allowed-but-not-core on the operator channel, and audited OUT of the floor's
table with a reason ("understood as often as do it"). One word, three answers, same situation:
replying to a question the platform had just staged.

TWO BARS, DECLARED RATHER THAN ACCIDENTAL. The floor's gesture presses a button that MERGES, so
it asks that the whole message BE an assent (`is_bare_assent`). The product and operator channels
approve a staged proposal in conversation, where "sim, pode registrar" is the most Brazilian
confirmation there is, so they ask that every word be catalogued and at least one assert
(`asserts_assent`). Different bars, one vocabulary — which is the only way they can be compared
at all.

THE ADMISSION RULE FOR A NEW ROW, and every existing entry was audited against it: a word is CORE
only if, as the whole of a reply to a staged question, it can mean nothing but assent in EVERY
catalogued language. `ta` is out (British "thanks"); `certo` is out ("understood" as often as "do
it"); `pode ser` is out (it agrees with a suggestion rather than ordering it). A word that fails
is NOT dropped — dropping it lets the other list decide alone — it goes to FILLER, where it may
accompany a yes and never be one.
"""

from __future__ import annotations

import re

#: Single words that ASSERT assent, per language. Adding a language is a row here.
CORE: dict[str, tuple[str, ...]] = {
    "en": ("yes", "yep", "yeah", "sure", "ok", "okay", "confirm", "confirmed", "approved",
           "approve", "agreed", "go", "proceed", "lgtm"),
    # `tá` CARRIES ITS ACCENT ON PURPOSE — see the note beside `ta` in FILLER. It is how a
    # Brazilian answers a yes/no question, and it was dropped into FILLER when these three tables
    # were consolidated (c9096d7, mine): the pilot typing a bare `tá` beside a staged merge button
    # got nothing, and no guard noticed because the assertion was rewritten to `tá bom` in the
    # same commit. Restored with a guard on BOTH halves.
    "pt-br": ("sim", "tá", "isso", "confirmo", "confirma", "confirmado", "claro", "exato",
              "perfeito",
              "beleza", "blz", "fechado", "combinado", "aprovado", "aprovo", "pode", "podes",
              "manda", "bora", "segue", "faz", "faça", "faca"),
}

#: MULTI-WORD assents. They exist because the word tier cannot express them: `vai` alone is a
#: hedge (and, in Portuguese, the future auxiliary — "vai quebrar" is a warning), while `vai lá`
#: is nothing but "go ahead". Matched as a whole message, never searched inside one.
CORE_PHRASES: dict[str, tuple[str, ...]] = {
    "en": ("go ahead", "do it", "ship it", "sounds good", "sure thing", "that's right",
           "thats right"),
    "pt-br": ("pode seguir", "pode ir", "pode prosseguir", "pode mandar", "manda ver",
              "segue o baile", "vai lá", "vá lá", "tá bom", "ta bom", "isso aí", "isso ai"),
}

#: ASSENT ONLY THE CHANNEL READS (#1012): a person answering "shall I record it?" says "exactly" or
#: "that's it", and the channel's bar accepts it beside a staged proposal. NOT in `CORE`: the
#: FLOOR's bar (`is_bare_assent`) merges a pull request, and "exactly" after an opinion is
#: agreement with the opinion, never a merge.
CHANNEL_ONLY: dict[str, tuple[str, ...]] = {"en": ("exactly",)}
CHANNEL_ONLY_PHRASES: dict[str, tuple[str, ...]] = {"en": ("that's it", "thats it", "that is it")}

#: Words a yes may CARRY without being one: an echo of the question, a politeness, a hedge.
FILLER: dict[str, tuple[str, ...]] = {
    "en": ("please", "ahead", "right", "thats", "that's", "it", "then", "now", "also", "and",
           "do", "just",
           # what a person says when the question was "shall I record it?": the verb the
           # proposal itself asked with (#1012). Filler only — "record it later" has no core
           "record", "register", "save", "write", "up"),
    # NO PHRASE-ONLY WORDS HERE. `seguir`, `mandar`, `bom` and friends exist only inside
    # CORE_PHRASES, which is matched as a WHOLE message — putting them here would let them
    # accompany a yes anywhere, and it did: "isso mesmo, pode mandar" became a fast-path approval
    # and promoted a queue the judge never saw. The existing money guard caught it in one run.
    "pt-br": ("certo", "correto", "mesmo", "registrar", "registra", "anotar", "anota", "vai",
              "lá", "la", "aí", "ai",
              # the European spelling of what the proposal asks ("registar"), and its imperatives
              "registar", "regista", "guardar", "guarda", "salvar", "salva",
              "por", "favor", "então", "entao", "e", "depois", "agora",
              # `ta` — NOT `tá` — because in British English a bare "ta" is *thanks*, and
              # thanking a bot is not approving a merge. The accented form collides with no
              # catalogued language, so it lives in CORE above. This is the collision discipline,
              # not an oversight: `test_the_collision_discipline_holds` names both.
              "também", "tambem", "ta"),
}

#: WORDS A YES IS PUT OFF WITH ("sim, depois"): a yes to later is no yes to act on now.
LATER: dict[str, tuple[str, ...]] = {
    "en": ("later", "tomorrow"),
    "pt-br": ("depois", "logo", "tarde", "amanhã", "amanha"),
}
#: Fillers that ask for more than was shown, or for less of it ("yes, just record it").
MORE_OR_LESS: dict[str, tuple[str, ...]] = {
    "en": ("also", "just"),
    "pt-br": ("também", "tambem"),
}
#: WHAT TURNS THE YES BESIDE IT ROUND ("yeah, right", "sure, right"), and where it does not.
TWISTS: dict[str, tuple[str, ...]] = {"en": ("right",)}
_RIGHT = re.compile(r"\b(?:yes|yep|that'?s)\W+right\b|\bright\s+now\b")
#: THE SIGNS THAT AGREE with the yes they stand beside, each with the names a chat writes it by
#: (":+1:"). A sign in no row says something more ("yes 👎", "ok ⏳"): no code acts on that yes.
AGREES: dict[str, tuple[str, ...]] = {
    "👍": ("+1", "thumbsup"), "👌": ("ok_hand",), "✅": ("white_check_mark",),
    "✔": ("heavy_check_mark",), "☑": ("ballot_box_with_check",), "💯": ("100",),
    "🙏": ("pray",), "🙌": ("raised_hands",), "👏": ("clap",), "🤝": ("handshake",),
    "💪": ("muscle",), "🚀": ("rocket",), "🎉": ("tada",), "🥳": ("partying_face",),
    "✨": ("sparkles",), "❤": ("heart",), "🙂": ("slightly_smiling_face",), "😊": ("blush",),
    "😀": ("grinning",), "😃": ("smiley",), "😄": ("smile",), "😁": ("grin",), "😉": ("wink",),
}
#: …with the skin a hand may have, and the faces people type.
_AGREEING = re.compile(
    "(?:" + "|".join(AGREES) + ")[\U0001F3FB-\U0001F3FF\uFE0F]*|"
    ":(?:" + "|".join(re.escape(n) for names in AGREES.values() for n in names) + "):"
    r"(?::skin-tone-\d:)?|[:;=]-?(?:\)|d\b)", re.IGNORECASE)
#: Any sign a chat writes by its name.
_BY_NAME = re.compile(r":[\w+'-]+:")

_A_WORD = r"[a-zà-ÿ]+(?:['’][a-zà-ÿ]+)*"
#: A card, a requirement, a number: "acme/web#4", "REQ-0029", "#15".
_A_NAME = r"#?[0-9a-zà-ÿ]+(?:[-_/#.'’][0-9a-zà-ÿ]+)*"
#: The marks of a sentence, each where a sentence has it: not two dots ("yes..." trails off), nor
#: the pieces of a face (":(", "-.-").
_MARKS = r"[\s,!()]|\.(?!\s*\.)|(?<!\s)[:;](?!\S)|[-–—]+(?![.(])"
_WORDS_ONLY = re.compile(f"{_A_WORD}|{_MARKS}", re.IGNORECASE)
_WORDS_AND_NAMES = re.compile(f"{_A_NAME}|{_MARKS}", re.IGNORECASE)


def only_words(text: str, *, names: bool = False) -> str | None:
    """`text` without the signs that agree, or None when anything else stands beside its words: a
    sign that does not agree, a quote, a question, a letter no row here writes, three dots.

    ASKED FIRST BY EVERY READER OF A YES, AND OF "IT WORKED", of the classic role and of a session
    alike. One of them took the words and dropped the rest, so "sim 👎" closed a card. `names` lets
    cards, requirements and numbers stand in it: the caller reads them."""
    left = _AGREEING.sub(" ", text or "")
    return None if (_WORDS_AND_NAMES if names else _WORDS_ONLY).sub("", left) else left


#: THE WORDS THAT ASK TO READ A STAGED REQUIREMENT IN FULL (ADR-0047, amended 2026-12-09), as the
#: WHOLE of a message. The proposal a person is first shown is short; this is the step to the whole
#: text, so it is a word list and never a model's reading of a sentence: a message that merely
#: contains one of these ("mostra o relatório de ontem") is not it. Adding a language is a row.
SHOW_IT: dict[str, tuple[str, ...]] = {
    "en": ("show it", "show me", "show it all", "show me all", "show all", "show everything",
           "show me everything", "show the full text", "full text", "the full text", "see it all",
           "see everything", "show the whole thing"),
    "pt-br": ("mostra", "mostre", "mostrar", "mostra tudo", "mostre tudo", "mostrar tudo",
              "mostra me", "mostra me tudo", "mostra o texto completo",
              "mostre o texto completo", "mostrar o texto completo", "texto completo",
              "ver tudo", "ver o texto completo", "quero ver tudo"),
}

#: what may stand before the request without changing it
_SHOW_IT_POLITE = ("please", "por favor", "pode", "podes")


def asks_to_see_all(text: str) -> bool:
    """The whole message asks to read the staged requirement in full: one of `SHOW_IT`, with
    punctuation and a politeness ("please", "por favor") allowed around it. No model."""
    body = " ".join(words_of(text))
    for polite in _SHOW_IT_POLITE:
        body = body.removeprefix(polite + " ").removesuffix(" " + polite)
    return body in _flat(SHOW_IT)


def _flat(table: dict[str, tuple[str, ...]]) -> frozenset[str]:
    """THE UNION, NOT THE CONFIGURED LANGUAGE'S ROW — for the reason #157 measured: the pilot's
    project is configured `en` and he answers in Portuguese, because people reply in their own
    tongue whatever the config says. Keying on the setting would refuse the exact word the card
    was filed about. Safe here because assent is only consulted when something is actually staged,
    and because the message must be made ENTIRELY of catalogued words."""
    return frozenset(w for row in table.values() for w in row)


def core_words() -> frozenset[str]:
    return _flat(CORE)


def core_phrases() -> frozenset[str]:
    return _flat(CORE_PHRASES)


def channel_only_words() -> frozenset[str]:
    return _flat(CHANNEL_ONLY)


def channel_only_phrases() -> frozenset[str]:
    return _flat(CHANNEL_ONLY_PHRASES)


def filler_words() -> frozenset[str]:
    return _flat(FILLER)


#: The letters a word is made of, accents kept — English and Portuguese alike.
_WORD_LETTERS = r"[a-zà-ÿ']+"


def words_of(text: str) -> list[str]:
    """The message as words, accents kept — the split all three callers used to write themselves."""
    return re.findall(_WORD_LETTERS, (text or "").lower())



def is_bare_assent(text: str) -> bool:
    """The whole message IS an assent — the FLOOR's bar, because that gesture merges (#156).

    Anchored on purpose: a miss costs a rephrase, a false positive lands a pull request on a
    sentence that was agreement with an opinion. Trailing punctuation is allowed; a question mark
    is left for the caller's own question test, which every other gesture in `floor_intents` goes
    through — a second notion of "this is a question" is how two surfaces come to disagree.
    """
    body = (text or "").strip().rstrip(".!?…").strip()
    if not body:
        return False
    normalised = " ".join(body.lower().split())
    return normalised in core_words() or normalised in core_phrases()


def asserts_assent(text: str) -> bool:
    """Every word catalogued, at least one CORE, and nothing beside them — the CHANNEL's bar,
    where a yes travels with politeness and an echo of the question. The words alone were read, so
    "ok 20", "sim, depois" and "yeah right" each did the act that was waiting.

    Deliberately narrow, and narrowing it was tried and abandoned in both previous homes: no
    vocabulary list can tell an affirmation from a word that happens to appear in one. Anything
    this refuses is NOT a no — it goes to the model judge, which is the only thing that can read a
    sentence (ADR-0028/ADR-0029).
    """
    body = only_words(text)
    if body is None:
        return False
    if is_bare_assent(body):
        return True  # a phrase the word tier cannot see ("vai lá", "go ahead")
    if " ".join(body.strip().rstrip(".!").strip().lower().split()) in channel_only_phrases():
        return True
    flat = body.lower()
    if _flat(TWISTS) & set(words_of(flat)) and not _RIGHT.search(flat):
        return False
    return _of_the_table(words_of(flat), filler_words() - _flat(LATER) - _flat(MORE_OR_LESS))


def _of_the_table(words: list[str], beside: frozenset[str]) -> bool:
    """At least one of `words` asserts, and every other is in `beside`."""
    core = core_words() | channel_only_words()
    return any(w in core for w in words) and all(w in core or w in beside for w in words)


def a_yes_and_more(text: str) -> bool:
    """A message made of the words of a yes that is no plain one: put off ("sim, depois"), with a
    number ("ok 20"), turned round ("yeah right"), or beside a sign that does not agree ("ok 🙄").
    Code does not act on it, and a judge that reads a yes there disagrees with the code: the person
    is asked once more."""
    body = text or ""
    return "?" not in body and not asserts_assent(body) and _of_the_table(
        words_of(_BY_NAME.sub(" ", body)), filler_words() | _flat(LATER))


#: WHAT A YES THAT RESTATES THE PROPOSAL IS MADE OF, beside the table of assent, the cards and the
#: text the proposal carries (`product/restated.py`): the words for the act and for pointing at it.
#: None says when, how many, which of them, "but", "instead" or "if": one card is named ("card
#: #11"), never pointed at ("yes, the card above"). AND NONE REFUSES OR HOLDS BACK IN ANY LANGUAGE
#: ("no", "para", "waiting", "esperas"): "yes, no" and "ok, para" each did the act. Where such a
#: word joins, it is read by its place (`without_what_joins`).
OF_THE_ACT: dict[str, tuple[str, ...]] = {
    "en": ("a", "an", "the", "them", "this", "these", "those", "that", "of", "on", "in",
           "for", "under", "my", "name", "as", "exactly", "following", "listed", "proposed",
           "shown", "above", "all", "cards", "thank", "thanks", "you", "with"),
    "pt-BR": ("a", "o", "as", "os", "ao", "aos", "de", "do", "da", "dos", "das", "em", "na",
              "nos", "nas", "por", "meu", "nome", "esta", "este", "estas",
              "estes", "seguinte", "seguintes", "como", "conforme", "proposto", "acima", "tudo",
              "todos", "todas", "exatamente", "exactamente", "obrigado", "obrigada", "muito",
              "cartões", "cartoes"),
}
#: …AND THE WORDS OF ONE ACT, WHICH SAY NOTHING OF ANOTHER: shown the waits of #11, "yes, start"
#: wrote them.
OF_ONE_ACT: dict[str, dict[str, tuple[str, ...]]] = {
    "queue": {"en": ("queue", "start", "put", "to"),
              "pt-BR": ("fila", "colocar", "coloca", "pôr", "põe")},
    "decision": {"en": ("decision", "decisions"),
                 "pt-BR": ("decisão", "decisao", "decisões", "decisoes")},
    "tell": {"en": ("ask", "tech", "lead", "to"), "pt-BR": ("pedir", "pede", "tech", "lead")},
}
#: What the yes to each kind of staged act does, of those three. A kind in no row does none.
_DOES: dict[str, tuple[str, ...]] = {
    "queue": ("queue",), "instruct": ("queue", "decision", "tell"), "tl_answer": ("tell",),
    "decision": ("decision",), "waits": ("decision",),
}
#: A word that refuses, or holds back, WHERE IT IS NONE: the Portuguese "no" after a word and before
#: what it is in ("regista no #11"; "yes, no #11" is a no), "para" before the verb it is for ("para
#: colocar"; "para por favor" is a stop), and the waits as a thing ("the waits of #301").
_JOINING = re.compile(
    r"(?<=[a-zà-ÿ] )no(?=\s+(?:#|[a-z]+-\d|(?:cart[ãa]o|requisito|meu\s+nome)\b))|"
    r"\bpara(?=\s+(?:\w+(?:ar|er|ir)|p[ôo]r(?!\s+favor))\b)|\bthe\s+waits\b|\bas\s+esperas\b")


#: What is still TO DO says the opposite of a yes to closing it, in words that are each of a yes.
#: "To do it" is another thing.
_STILL_OPEN = re.compile(r"\bto[\s-]+do\b(?!\s+(?:it|that|this|so)\b)", re.IGNORECASE)


def says_it_is_to_do(text: str) -> bool:
    """"Yes, to do": no yes to act on, in either role."""
    return bool(_STILL_OPEN.search(text or ""))


def without_what_joins(text: str) -> str:
    """`text`, lower-cased, without the words of refusal that refuse nothing where they stand. One
    that is left is a refusal, and no table of a yes holds it."""
    return _JOINING.sub(" ", (text or "").lower())


def of_the_act(*kinds: str) -> frozenset[str]:
    """What may stand in a yes that restates a proposal of `kinds`: a plain yes's words, those that
    point at it, and those of what it does."""
    its = [_flat(OF_ONE_ACT[what]) for kind in kinds for what in _DOES.get(kind, ())]
    return ((core_words() | filler_words() | _flat(OF_THE_ACT).union(*its))
            - _flat(LATER) - _flat(MORE_OR_LESS) - _flat(TWISTS))
