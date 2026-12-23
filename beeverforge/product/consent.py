"""WHETHER A MESSAGE IS A YES, READ BY CODE AND BY NOTHING ELSE (#1276, ADR-0061, ADR-0028).

A YES FIRES SOMETHING DETERMINISTIC. What a person was shown is a stored batch with its exact
parameters (`door.py`), and their yes performs it through the executors a click runs. Between the
yes and the acts there is no model: a session that was asked "did they mean it?" answered a second
and a third "shall I?" to people who had agreed, and on one yes did nothing at all. So which
messages are a yes is a table, and this file is the whole of the reading:

- a PLAIN YES (`plain_yes`): the WHOLE message is an entry of the platform's own table of assent
  (`language/assent.py`), or opens with a yes that can be nothing else (`OPENS`: "yes", "sim") and
  goes on only with words that say "as it was shown". No digit, no card, no requirement. A word of
  the table that is also the verb of a request ("go", "confirm", "pode", "ok" before an order) is
  a yes ALONE: while any word of the table opened one, "go back" and "Confirm the status of every
  card" each queued the cards that were shown. So are the agreements of `ALONE_A_YES` ("concordo",
  "fine", a thumb), which `reads` takes only as the whole message;
- a PLAIN NO (`plain_no`): the whole message is a no. One that goes on ("no, the other one") says
  what they want instead, which only a reader of sentences can take;
- a YES THAT GOES ON (`yes_that_goes_on`): a plain yes of `OPENS`, closed, and after it only words
  that ask to be told what was done ("Yes. Proceed exactly as proposed and report the final state of
  every card mentioned."). The batch is performed exactly as for a plain yes, and only after the
  writes is the session started, to give the report asked for.

EVERY LIST HERE IS A LIST OF WHAT IS ACCEPTED. A word that is in none makes the message not plain,
and a message that is not plain performs nothing: it goes to the session, which shows again what it
would do. So a miss costs one showing, never an act. The words that narrow a yes ("only", "except",
"first", "not", "until", "if") are in no list and never will be (`NEVER`, which a test holds against
the lists).
"""

from __future__ import annotations

import re
from functools import cache

from beeverforge.language import assent

#: Where the yes of a message ends and what follows it begins.
_AFTER_THE_YES = re.compile(r"[.,;:!\n\u2014\u2013]|\s-\s")
#: …and what closes it before an ask to be told: a mark, or "and".
_CLOSED = re.compile(_AFTER_THE_YES.pattern + r"|\s+(?:and|e)\s+|(?<=[\n.,;:!])\s*(?:and|e)\s+",
                     re.IGNORECASE)

#: WHAT MAY FOLLOW A YES, with the table of assent. `OF_WHAT`: words that restate what was shown
#: ("exactly as proposed", "all of the cards") and what a report is about; a yes followed by these
#: alone is a plain yes. `ASKS`: the verbs that ask to be told; with one, it is a yes that goes on.
#: `WHEN`: the moment of the telling, read ONLY beside a verb of `ASKS`: "yes, when done" on its
#: own is a yes to later, and "yes, report when done" is not.
ASKS: dict[str, tuple[str, ...]] = {
    "en": ("report", "tell", "show", "list", "state"),
    "pt": ("relata", "relate", "relatar", "reporta", "reporte", "reportar", "diz", "diga", "dizer",
           "mostra", "mostre", "mostrar", "lista", "liste", "listar", "indica", "indique",
           "indicar", "informa", "informe", "informar"),
}
OF_WHAT: dict[str, tuple[str, ...]] = {
    "en": ("states", "status", "statuses", "final", "result", "results", "outcome", "outcomes",
           "of", "every", "each", "all", "the", "card", "cards", "mentioned", "above", "exactly",
           "as", "proposed", "shown", "described", "me", "us", "back", "to", "continue",
           "them"),
    "pt": ("estado", "estados", "situação", "situacao", "final", "finais", "resultado",
           "resultados", "de", "do", "da", "dos", "das", "cada", "todos", "todas", "todo", "toda",
           "tudo", "o", "a", "os", "as", "cartão", "cartao", "cartões", "cartoes", "mencionado",
           "mencionados", "mencionada", "mencionadas", "referido", "referidos", "acima",
           "exatamente", "exactamente", "como", "conforme", "tal", "proposto", "mostrado",
           "descrito", "me", "nos", "avança", "avance", "avançar", "prossegue", "prossiga",
           "prosseguir", "continua", "continue", "continuar"),
}
WHEN: dict[str, tuple[str, ...]] = {
    "en": ("when", "once", "done", "complete", "completed", "finished", "afterwards", "after",
           "what", "was"),
    "pt": ("quando", "assim", "que", "feito", "concluído", "concluido", "completo", "terminado",
           "fim", "ao", "foi", "ficou"),
}
#: WHAT IS TOLD MUST BE THE RESULT. A verb of telling with no word of these beside it asks to SEE
#: what was proposed ("yes, show me", "ok, tell me what was proposed", "pode mostrar": the classic
#: role reads that last one as "show me the whole text first"), which is no yes at all. Only the
#: verbs of `REPORTS` say "after it is done" by themselves. A STATE is no result: "tell me the
#: status of every card" asks how they stand now.
RESULT: dict[str, tuple[str, ...]] = {
    "en": ("final", "result", "results", "outcome", "outcomes", "done", "complete", "completed",
           "finished"),
    "pt": ("final", "finais", "resultado", "resultados", "feito", "concluído", "concluido",
           "completo", "terminado", "fim", "ficou"),
}
A_STATE: dict[str, tuple[str, ...]] = {
    "en": ("states", "status", "statuses"), "pt": ("estado", "estados", "situação", "situacao"),
}
REPORTS: dict[str, tuple[str, ...]] = {
    "en": ("report",),
    "pt": ("relata", "relate", "relatar", "reporta", "reporte", "reportar"),
}
#: ONE card named by a yes ("yes, the card above") may be one of the several that were shown: with
#: none of `EVERY` beside it the message is not plain.
ONE_OF_THEM: tuple[str, ...] = ("card", "cartão", "cartao")
EVERY: tuple[str, ...] = ("all", "every", "each", "todos", "todas", "cada", "tudo")
#: Thanks said with a yes ask for nothing: the message is a plain yes.
THANKS: dict[str, tuple[str, ...]] = {
    "en": ("thank", "thanks", "you"),
    "pt": ("obrigado", "obrigada", "muito"),
}

#: The words that make a yes a yes TO LESS, or TO LATER. In none of the tables above and not in
#: the table of assent: a message that holds one is read by the session, and what it then wants is
#: shown.
NEVER: tuple[str, ...] = (
    "first", "before", "only", "except", "but", "not", "no", "until", "if", "unless", "wait",
    "hold", "without", "instead", "primeiro", "antes", "só", "so", "apenas", "somente", "exceto",
    "excepto", "menos", "mas", "não", "nao", "até", "ate", "se", "salvo", "espera", "espere",
    "aguarda", "aguarde", "sem", "senão", "senao",
    # A YES TO LATER. The table of assent holds "depois" as a filler (it reads "pode registrar
    # depois de ver" for the classic role), so "sim, depois" was a yes to it: here one of these
    # anywhere in the message makes it not plain, whatever the table says
    "later", "tomorrow", "depois", "logo", "amanhã", "amanha", "tarde")


def _flat(table: dict[str, tuple[str, ...]]) -> frozenset[str]:
    return frozenset(w for words in table.values() for w in words)


def _bare(text: str, project) -> str:
    """The message without the role's own address: "@po yes" is a yes, "@ana yes" is not one to the
    role (`product/addressing.py`)."""
    from beeverforge.product.addressing import without_the_roles_address

    return without_the_roles_address(str(text or ""), project)


def _read_whole(text: str, project) -> str | None:
    """The message as the classic role reads a yes (`assent.only_words`), or None when no yes may be
    read in it: something stands beside its words (a sign that does not agree, a quote, a number, a
    question), or one of them is of `NEVER`."""
    said, never = assent.only_words(_bare(text, project)), {plain(w) for w in NEVER}
    return None if said is None or any(
        w in never for w in re.findall(r"[^\W\d_]+", plain(said))) else said


#: The yeses that can be nothing else: none is the verb of what may follow it. ONLY THESE OPEN A
#: MESSAGE THAT SAYS MORE. Not "ok", which opens an order as often, and not "yeah" ("yeah right").
OPENS: dict[str, tuple[str, ...]] = {
    "en": ("yes", "yep", "approved", "confirmed", "agreed"),
    "pt": ("sim", "aprovado", "confirmado"),
}
#: Words of the table of assent that are as much the verb of a request: a yes alone, and nothing
#: may stand beside one ("go back", "podes dizer", "manda a lista").
ALSO_A_VERB: dict[str, tuple[str, ...]] = {
    "en": ("approve", "confirm", "go", "proceed"),
    "pt": ("aprovo", "confirma", "confirmo", "faz", "faça", "faca", "manda", "pode", "podes",
           "segue"),
}
#: …and what such a verb is ABOUT: "confirma isso", "manda isso".
_ITS_OBJECT: dict[str, tuple[str, ...]] = {"en": ("that",), "pt": ("isso",)}
#: Whole sentences of assent the table holds only word by word.
ALSO_YES: dict[str, tuple[str, ...]] = {
    "en": ("please do",),
    "pt": ("isso mesmo", "faz isso", "avança", "avance", "pode avançar", "podes avançar",
           "pode continuar", "podes continuar", "pode registar", "pode registrar"),
}
#: AGREEMENT THAT IS A YES ONLY AS THE WHOLE OF A MESSAGE, to something just shown: "certo" is
#: "understood" as often as "do it", so no other word may stand with one, and nobody reads one
#: inside a longer message. Seen in a review: people who write Portuguese were shown each act once
#: more, because the word they agree with was in no table.
ALONE_A_YES: dict[str, tuple[str, ...]] = {
    "en": ("i agree", "fine", "that is fine", "that's fine"),
    "pt": ("concordo", "de acordo", "estou de acordo", "certo", "está certo", "esta certo",
           "tudo bem", "está bem", "esta bem", "tá bem", "ta bem"),
}
#: …and the one sign that is, by itself: the thumb, in any skin, and as a chat writes it.
_A_THUMB = re.compile("(?:\U0001F44D[\U0001F3FB-\U0001F3FF\uFE0F]?|"
                      r":(?:\+1|thumbsup):(?::skin-tone-\d:)?|\s)+")

#: Fillers of the table that ADD something, or take something away: "yes, also record it".
_ADDS: dict[str, tuple[str, ...]] = {"en": ("also", "just"), "pt": ("tambem", "também")}
_POLITE: dict[str, tuple[str, ...]] = {"en": ("please",), "pt": ("por", "favor")}


def _sentences_of(said: str) -> list[str]:
    return [p for p in (part.strip() for part in _AFTER_THE_YES.split(said)) if p]


def _of_the_table(sentence: str) -> bool:
    """The sentence IS, whole, an entry of the table of assent, or of `ALSO_YES`."""
    whole = " ".join(assent.words_of(sentence))
    return bool(whole) and (assent.is_bare_assent(sentence) or whole in (
        assent.channel_only_words() | assent.channel_only_phrases() | _flat(ALSO_YES)))


def _a_yes_whole(sentence: str) -> bool:
    """An entry of the table, with nothing beside it but thanks, politeness and another yes."""
    if _of_the_table(sentence):
        return True
    words = assent.words_of(sentence)
    beside = _flat(THANKS) | _flat(_POLITE) | (
        assent.core_words() - _flat(ALSO_A_VERB) - _flat(_ITS_OBJECT))
    while words and words[0] in beside:
        words = words[1:]
    while words and words[-1] in beside:
        words = words[:-1]
    return not words or _of_the_table(" ".join(words))


def _opens(said: str) -> bool:
    return (assent.words_of(said) or [""])[0] in _flat(OPENS)


def plain_yes(text: str, *, project=None) -> bool:
    """A yes and nothing else. What it is a yes TO is not read here (`door.answered`). Thanks said
    with it, and words that only say "as it was shown", are part of it ("yes, thank you", "Yes.
    Proceed exactly as proposed."), the second only after a yes of `OPENS`."""
    said = _read_whole(text, project)
    if said is None or assent.says_it_is_to_do(said):
        return False
    sentences, words = _sentences_of(said), assent.words_of(said)
    if not set(words) & (assent.core_words() | assent.channel_only_words()) and not any(
            map(_of_the_table, sentences)):
        return False                # thanks, and no yes
    if all(map(_a_yes_whole, sentences)):
        return True
    if any(w in ONE_OF_THEM for w in words) and not any(w in EVERY for w in words):
        return False
    return _opens(said) and all(w in _as_it_was_shown() for w in words)


def _as_it_was_shown() -> frozenset[str]:
    """What may follow a yes of `OPENS`: the table's own words, and those that point at what was
    shown. None asks for a result, and none asks to be told."""
    pointing = _flat(OF_WHAT) - _flat(RESULT) - _flat(A_STATE) - {"me", "us", "back", "nos"}
    return (_assents() - _flat(_ADDS)) | _flat(THANKS) | pointing


def plain_no(text: str, *, project=None) -> bool:
    """The whole message is a no: one of the words the platform's rejection opens with
    (`staging.NO_OPENERS`, and "no" alone), and no other word."""
    from beeverforge.product.staging import NO_ALONE, NO_OPENERS

    said = " ".join(_bare(text, project).strip().strip(".,!…").casefold().split())
    return said in {*NO_OPENERS, NO_ALONE}


def _assents() -> frozenset[str]:
    return assent.core_words() | assent.channel_only_words() | assent.filler_words()


def yes_that_goes_on(text: str, *, project=None) -> bool:
    """A plain yes of `OPENS`, closed (a full stop, a comma, a line end, "and"), and after it only
    words that ask to be told the RESULT. NOT a plain yes itself: the caller performs the batch as
    for one, and afterwards starts the session to give the report.

    What stands before the first verb of telling is, by itself, a plain yes; from it on, every word
    is one of `ASKS`, `OF_WHAT`, `WHEN`, `THANKS`, and one says that it is the result that is asked
    for (`RESULT`, `REPORTS`). A question, a digit, a card or a requirement makes it not one."""
    said = _read_whole(text, project)
    if said is None or not _opens(said):
        return False
    asks, sentences = _flat(ASKS), [p.strip() for p in _CLOSED.split(said) if p.strip()]
    at = next((n for n, one in enumerate(sentences) if assent.words_of(one)[:1]
               and assent.words_of(one)[0] in asks), 0)
    if not at or not plain_yes(". ".join(sentences[:at])):
        return False
    words = [w for one in sentences[at:] for w in assent.words_of(one)]
    told = asks | _flat(WHEN) | _flat(OF_WHAT) | _flat(THANKS) | _flat(_POLITE)
    return all(w in told for w in words) and bool(
        set(words) & (_flat(REPORTS) | _flat(RESULT)))


#: The words for what is named, and what may stand beside a name: "the cards #5 and #6", "o #5".
_WHAT_IT_IS: dict[str, tuple[str, ...]] = {
    "en": ("card", "cards", "requirement", "requirements", "file", "files"),
    "pt": ("cartao", "cartão", "cartoes", "cartões", "requisito", "requisitos", "ficheiro",
           "ficheiros", "arquivo", "arquivos"),
}
_BESIDE_A_NAME: dict[str, tuple[str, ...]] = {
    "en": ("the", "and"), "pt": ("o", "a", "os", "as", "e")}


#: …and `BY_ITS_WORD`: the order, with nothing named in it ("close it", "põe na fila").
BY_ORDER, BY_NAME, BY_ITS_WORD = "order", "name", "its word"


def says_what_it_is_to(text: str, *, kind: str, things: tuple[tuple[str, str], ...],
                       instead: tuple[tuple[str, str], ...] = (),
                       titles: dict[str, tuple[str, str]] | None = None, project=None) -> str:
    """A YES THAT SAYS WHAT IT IS A YES TO, to a showing of ONE act of `kind` done to `things`
    (`instead`: what a card is closed in favour of). After the yes, beside a courtesy, stands one
    of two things and no other word: THE ACT'S OWN ORDER in its fixed form ("sim, fecha o #5",
    `order`; "yes, queue it", `AFTER_A_YES`), or THE NAME OF EVERYTHING IT IS DONE TO, by reference
    or by whole title (`titles`): "sim, a #5", to #5 and #6, is a yes to half of it. `BY_ORDER`,
    `BY_ITS_WORD`, `BY_NAME`, or "" for neither.

    ANY OTHER WORD IS THE ROLE'S TO READ. SEEN IN A REVIEW: the words of the platform's own question
    were let by, so "yes, stop closing #1" closed it, with 37 more of 50 that refused in them."""
    said = assent.only_words(_by_reference(_bare(text, project), titles or {}), names=True)
    if said is None or not things or not _opens(said):
        return ""
    rest = re.sub(r"^\W*[^\W\d_]+[^\w#]*", "", " ".join(plain(said).split()))
    orders = [one for one in _SENTENCES.split(rest) if one and not _CIVIL.fullmatch(one)]
    if len(orders) == 1 and any(order(orders[0], kind, on=on)[0]
                                for on in (things, (*things, *instead))):
        return BY_ORDER
    if len(orders) == 1 and (how := _the_order_shown(orders[0], kind, things)):
        return how
    named = _named_in(said)
    for one in (which for what, which in things if what == "file" and holds(rest, which)):
        named, rest = named | {("file", one)}, rest.replace(one, " ")
    beside = {plain(w) for w in _flat(_WHAT_IT_IS) | _flat(_BESIDE_A_NAME)}
    left = " ".join(w for w in re.split(r"[^\w]+", _without_names(rest)) if w and w not in beside)
    return BY_NAME if named == set(things) and (not left or _CIVIL.fullmatch(left)) else ""


def names_any(lines: list[str], things) -> bool:
    """Whether any of `lines` names one of `things`."""
    return any(_named_in(line) & set(things) for line in lines)


def names_all(text: str, things) -> bool:
    """Whether `text` names every one of `things`."""
    return bool(things) and set(things) <= _named_in(text)


def _by_reference(text: str, titles: dict[str, tuple[str, str]]) -> str:
    """`text` with the reference of a thing where its whole title stands AS A NAME: in quotes, or
    after the word for what it is. Most titles are orders themselves: "yes, add the PDF export", to
    the closing of the card of that title, asks for the opposite."""
    from beeverforge.contracts.refs import ref_label

    of_it = "|".join(_flat(_WHAT_IT_IS))
    for title, (what, which) in titles.items():
        words = r"[\W_]+".join(re.findall(r"\w+", title))
        if not words:
            continue
        ref = {"card": ref_label(which), "requirement": f"REQ-{which}"}.get(what, which)
        for as_a_name in (rf"()[\"“«‘'`]{words}[\"”»’'`]", rf"\b({of_it}) {words}\b"):
            text = re.sub(as_a_name, lambda m, ref=ref: f"{m[1]} {ref}", text, flags=re.IGNORECASE)
    return text


def _without_names(text: str, name: str = " ") -> str:
    """`text` with `name` where it names a card or a requirement."""
    from beeverforge.product.followup import _REQUIREMENT_NAMED

    return _A_CARD.sub(name, _REQUIREMENT_NAMED.sub(name, text))


def _alone_a_yes(text: str, project) -> bool:
    """The whole message is an agreement of `ALONE_A_YES`, or the thumb. READ FOR A SESSION ALONE
    (`reads`), whose showing is the last thing they were asked: the classic role's readers ask a
    judge for these."""
    bare = _bare(text, project).strip()
    if bare and _A_THUMB.fullmatch(bare):
        return True
    said = assent.only_words(bare)
    return said is not None and " ".join(
        said.casefold().replace("\u2019", "'").strip(" .!").split()) in _flat(ALONE_A_YES)


def reads(text: str, *, project=None) -> str:
    """How code reads a whole message: `yes`, `no`, `yes_and_tell` or "" (not plain: the
    session's)."""
    if plain_yes(text, project=project) or _alone_a_yes(text, project):
        return "yes"
    if plain_no(text, project=project):
        return "no"
    if yes_that_goes_on(text, project=project):
        return "yes_and_tell"
    return ""


# ── an order: a message that is not a yes, and does an act at once ───────────────────────────────
#
# AN ACT IS DONE ON AN ORDER ONLY WHEN THE WHOLE MESSAGE IS MADE OF THE FIXED FORMS BELOW. What is
# not is SHOWN (the platform puts it in front of the person, and their yes does it), so a form that
# is missing costs one showing and never an act. NOTHING HERE UNDERSTANDS A SENTENCE. A reading that
# looked for the card, an order word and the words that forbid was tried on seven hundred messages,
# and each fresh hundred still held a few it did wrongly ("close #8, not #7" closed #7): a reading
# that is cleverer keeps a tail, and one that reads less keeps none.
#
#   1. the sentence names EXACTLY what the act touches, each thing in its own place, and no other;
#   2. beside a person's own words, no negation, contrast, exception, condition or doubt stands;
#   3. what has a direction ("#a waits for #b") is read by the place of each name;
#   4. a decision goes into a requirement when the message names that one and nothing else;
#   5. one order in a sentence, and every other sentence is a courtesy or another such order.

#: `{1}` is what the act is done to, `{2}` the other thing it is on, `{text}` the words it records.
#: Each is matched WHOLE, over plain text (no case, no accents). `no_waits` takes a wait away.
FORMS: dict[str, dict[str, tuple[str, ...]]] = {
    "close": {
        "en": ("(?:close|cancel|discard) {1}", "{1}: close it", "close {1} in favour of {2}"),
        "pt": ("(?:fecha|feche|cancela|cancele|descarta|descarte|encerra|encerre) {1}",
               "(?:fecha|feche) {1} a favor (?:de|do|da) {2}")},
    "waits": {
        "en": ("{1} (?:waits for|must wait for|depends on) {2}",),
        "pt": ("{1} (?:espera|tem de esperar) (?:por|pelo|pela) {2}",
               "{1} depende (?:de|do|da) {2}")},
    "no_waits": {
        "en": ("{1} no longer (?:waits for|depends on) {2}",),
        "pt": ("{1} (?:ja nao espera|deixa de esperar) (?:por|pelo|pela) {2}",
               "{1} ja nao depende (?:de|do|da) {2}")},
    "reorder": {
        "en": ("(?:put )?{1} first", "(?:put )?{1} first,? then {2}"),
        "pt": ("(?:(?:poe|ponha) )?{1} (?:em )?primeiro", "{1} primeiro,? depois {2}",
               "primeiro {1},? depois {2}")},
    "manual_verify": {
        "en": ("i will (?:check|verify|test) {1} (?:by hand|myself|manually)",),
        "pt": ("eu (?:verifico|confiro|testo) {1}(?: a mao)?",
               "vou (?:verificar|conferir|testar) {1} a mao")},
    "agree": {
        "en": ("i (?:accept|approve) {1}", "i agree with {1}",
               "i(?: have)? read {1} and it is (?:fine|good|ok),? i accept(?: it)?"),
        "pt": ("(?:aceito|aprovo) {1}", "concordo com {1}",
               "li {1} e (?:esta|ta) (?:bom|bem),? (?:aceito|aprovo)")},
    "correct": {
        "en": ("change the title of {1} to {text}", "rename {1} to {text}"),
        "pt": ("(?:muda|mude|altera|altere) o titulo (?:de|do|da) {1} para {text}",)},
    "file": {
        "en": ("(?:file|save) {1}", "(?:file|save) {1} (?:with|under|on) {2}"),
        "pt": ("(?:arquiva|arquive|guarda|guarde) {1}",
               "(?:arquiva|arquive|guarda|guarde) {1} (?:em|no|na) {2}")},
    "fact": {
        "en": ("(?:write down|note|remember) that {text}", "{text}, write that down"),
        "pt": ("(?:anota|anote|regista|registe|registra|registre) que {text}",)},
}

#: THE ORDERS READ ONLY AFTER A YES, as a yes to the act that was just shown and to nothing else: of
#: the acts that are always shown, and the order that points at what was shown ("close it"). As
#: messages of their own they are the role's to read. `{it}` is everything the act is done to, by
#: name and in the order shown, or a word that points at it; `#` is its names alone. What can as
#: well be about the showing ("cancel it", "pass") is in none.
AFTER_A_YES: dict[str, dict[str, tuple[str, ...]]] = {
    "close": {
        "en": ("close{it}",),
        "pt": ("(?:fecha|feche|podes? fechar){it}?",)},
    "queue": {
        "en": ("(?:queue|start|build){it}", "start",
               "(?:put|add){it} (?:in|into|on|to) the queue"),
        "pt": ("(?:poe|ponha|coloca|coloque|mete|meta|(?:podes?|para) (?:por|colocar|meter))"
               "(?:{it}? na fila| na fila #)",
               "(?:comeca|comece|arranca|arranque|inicia|inicie|podes? (?:comecar|arrancar|"
               "iniciar))(?:{it}?| com #)")},
    "decision": {
        "en": ("(?:record|write|save|register|add|note) (?:it|(?:the|this|that) decision)(?: down)?"
               "(?: (?:in|into|on|to) #)?(?: under my name)?", "(?:this|that) decision"),
        "pt": ("(?:regista|registe|registra|registre|escreve|escreva|grava|grave|guarda|guarde|"
               "anota|anote|podes? (?:registar|registrar|escrever|gravar|guardar|anotar)) (?:isso|"
               "(?:a|essa|esta) decisao)(?: (?:em|no|na) #)?", "(?:essa|esta) decisao")},
    "instruct": {
        "en": ("(?:write|record|save|add|send|give) (?:it|(?:the|this|that) instruction)(?: down)?"
               "(?: (?:in|into|on|to) #)?",),
        "pt": ("(?:escreve|escreva|regista|registe|registra|registre|passa|passe|envia|envie|"
               "podes? (?:escrever|registar|registrar|passar|enviar)) (?:isso|(?:a|essa|esta) "
               "instrucao)(?: (?:em|no|na|ao) #)?",)},
    "tl_answer": {
        "en": ("pass (?:it|(?:the|this|that|my) answer) on(?: to the tech lead)?",
               "(?:pass on|send|give) (?:it|(?:the|this|that|my) answer)(?: about #)?"
               "(?: to the tech lead)?", "(?:tell|to) the tech lead"),
        "pt": ("(?:passa|passe|envia|envie|entrega|entregue) (?:isso|(?:a|essa|esta)(?: minha)? "
               "resposta)(?: sobre #)?(?: (?:ao|para o) tech lead)?",
               "(?:passa|passe|envia|envie|entrega|entregue) (?:ao|para o) tech lead",
               "podes? (?:passar|enviar|entregar)(?: (?:isso|(?:a|essa|esta)(?: minha)? resposta))?"
               "(?: (?:ao|para o) tech lead)?", "(?:ao|para o) tech lead")},
    "agree": {
        "en": ("i agree(?: (?:to|with) #)?", "agree (?:to|with) #", "(?:approve|accept){it}"),
        "pt": ("(?:aprova|aprove|aprovo|aceita|aceite|aceito|podes? aprovar){it}?",
               "(?:de acordo|concordo)(?: com #)?")},
}
#: What points at what was shown: at one thing, and at several.
_POINTS: dict[str, tuple[str, str]] = {
    "en": (" (?:it|this|that)", " (?:them|them all|all of them)"),
    "pt": (r"-[oa]| (?:isso|isto)", r"-[oa]s| (?:todos|todas|tudo)"),
}

#: What a person says around an order and means nothing by.
COURTESY: dict[str, tuple[str, ...]] = {
    "en": ("please", "ok", "okay", "yes", "thanks", "thank you", "thanks for that", "hello", "hi",
           "good morning", "good afternoon"),
    "pt": ("por favor", "pf", "sff", "sim", "obrigado", "obrigada", "ola", "bom dia", "boa tarde"),
}

CONDITION = re.compile(
    r"\b(?:if|unless|when|whenever|once|until|whether|maybe|perhaps|wonder(?:ing)?|"
    r"(?:should|could|can|shall|may) (?:we|i|you)|what if|se|caso|quando|assim que|ate que|"
    r"talvez|sera que|e se|a menos que|salvo se|"
    # …and what agrees to LESS than the whole of it
    r"but|however|except|only|partly|partially|in part|mostly|almost|mas|porem|contudo|exceto|"
    r"excepto|apenas|somente|em parte|quase)\b")

DOUBT = re.compile(
    r"\b(?:may|might|maybe|perhaps|whether|wonder(?:ing)?|think|thinking|thought|believe|guess|"
    r"suppose|seems?|looks? like|later|tomorrow|soon|eventually|some ?day|next (?:week|month|time)|"
    r"for now|for the moment|por agora|por enquanto|"
    r"talvez|sera que|acho|achava|penso|pensei|parece|suponho|mais tarde|amanha|um dia|"
    r"(?:na|para a) (?:proxima|semana))\b")

NEGATION = re.compile(
    r"\b(?:do not|don'?t|does not|doesn'?t|not|never|no longer|nao|nunca|jamais|ainda nao)\b")

def plain(text: str) -> str:
    """`text` with no case and no accents, and one apostrophe."""
    import unicodedata

    spread = unicodedata.normalize("NFKD", str(text or "").casefold().replace("\u2019", "'"))
    return "".join(c for c in spread if not unicodedata.combining(c))


_A_NO: dict[str, tuple[str, ...]] = {"en": ("no",), "pt": ("nao",)}
#: That it did not work, each a whole message: one that says what is wrong is read.
IT_DOES_NOT: dict[str, tuple[str, ...]] = {
    "en": ("it does not work", "it doesn't work", "does not work", "doesn't work",
           "it did not work", "it didn't work", "did not work", "didn't work", "it is not working",
           "it's not working", "not working", "still not working", "still broken"),
    "pt": ("nao funciona", "nao funcionou", "nao esta a funcionar", "nao ta a funcionar",
           "nao esta funcionando", "nao resolveu", "ainda nao funciona"),
}


def how_it_went(text: str, *, own: set[tuple[str, str]], project=None) -> str:
    """`worked`, `did-not-work`, or "" for a message that is not, whole, one of these answers about
    the delivery `own` names (its requirement, and its cards: all of them, or none).

    READ BY THE CLASSIC ROLE'S READER (`followup.verdict_whole`), with the courtesies taken out. A
    list of this file's own read the words and dropped the rest: "funcionou 👎" was "it worked"."""
    from beeverforge.product import followup

    said = _bare(text, project)
    # (the name of a sign is no card's: ":+1::skin-tone-3:")
    named = _named_in(assent.only_words(said, names=True) or said)
    cards = {one for one in own if one[0] == "card"}
    if named - own or (named & cards and not cards <= named):
        return ""
    bare = " ".join(_without_names(plain(said), followup._IT).split())
    whole = " ".join(p for p in re.split(r"[\s,.!;:]+", bare) if p)
    if plain_no(bare, project=project) or any(
            whole == one or whole.partition(" ") in ((no, " ", one) for no in _flat(_A_NO))
            for one in _flat(IT_DOES_NOT)):
        return "did-not-work"
    # A COURTESY IS TAKEN WHOLE: word by word, "boa tarde" let "funciona tarde" through. It comes
    # to "ok", which is no verdict, and leaves a no beside it no bare no ("não, por favor")
    civil = sorted(_flat(COURTESY) - {"yes", "sim"}, key=len, reverse=True)
    return followup.verdict_whole(said, lambda one: re.sub(
        rf"\b(?:{'|'.join(civil)})\b", "ok", _without_names(plain(one), followup._IT)))


def own(message: str) -> str:
    """The message without the lines it quotes (`> close #7`): somebody else's words, or the role's
    own, put there to be answered. Nothing is ordered, decided or said by them."""
    return "\n".join(line for line in str(message or "").splitlines()
                     if not line.lstrip().startswith((">", "&gt;")))


def holds(message: str, words: str) -> bool:
    """Whether `words` stand in `message`, one after another: WHERE words are, and no more."""
    wanted, there = re.findall(r"\w+", plain(words)), re.findall(r"\w+", plain(message))
    return bool(wanted) and any(there[i:i + len(wanted)] == wanted
                                for i in range(len(there) - len(wanted) + 1))


_ITS_WORD: dict[str, tuple[str, ...]] = {
    "en": ("card", "cards", "ticket", "issue"),
    "pt": ("cartão", "cartao", "cartões", "cartoes"),
}
_A_CARD = re.compile(
    r"(?:[\w.-]+/[\w.-]+)?#\s?(?:\d+(?![\w]|-\w)|[A-Z][\w-]*)|\b[A-Z][A-Z0-9]+-\d+\b|\b(?:"
    + "|".join(_flat(_ITS_WORD)) + r")\s+(?:n[.ºo]*\s*)?\d+\b", re.IGNORECASE)


def _named_in(sentence: str) -> set[tuple[str, str]]:
    """The cards and requirements a sentence names, each `(what, which)`."""
    from beeverforge.contracts.refs import canonical_ref, refs_written
    from beeverforge.product.followup import _REQUIREMENT_NAMED, requirements_named

    # "REQ-0003" has the shape of a card's key too, and is the requirement
    marked = " ".join(_A_CARD.findall(_REQUIREMENT_NAMED.sub(" ", str(sentence))))
    found = {("card", canonical_ref(ref).upper()) for ref in refs_written(marked)}
    found |= {("requirement", str(int(n))) for n in requirements_named(sentence)
              if str(n).isdigit()}
    return found


def names(kind: str, which: object) -> tuple[str, str]:
    """One thing an act is on, as `order` compares it: a `card`, a `requirement` or a `file`."""
    from beeverforge.contracts.refs import canonical_ref

    if kind == "card":
        return (kind, canonical_ref(str(which).strip()).upper())
    if kind == "requirement":
        return (kind, str(int(which)))
    return (kind, plain(str(which)).strip())


_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+|;\s*")
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|«[^»]*»|'[^']{3,}'")


#: What may stand right before a name: "the card #7", "o #7".
_BEFORE_A_NAME: dict[str, tuple[str, ...]] = {
    "en": ("the", "card", "requirement"), "pt": ("o", "a", "cartao", "requisito")}


#: A number as it is written, with what stands inside it ("1.5", "10:30", "20-25"); a word; or any
#: other mark.
_WORD_OR_MARK = re.compile(r"\d+(?:[.,:/-]\d+)*|[^\W\d_]+|[^\w\s]")
#: The marks of a sentence, which say nothing of what it says. A minus is none of them: "-5".
_OF_A_SENTENCE = frozenset(
    ".,;:!?'\"()[]*_`>\u2026\u201c\u201d\u2018\u2019\u00ab\u00bb\u2014\u2013")


def _exactly(text: str) -> list[str]:
    """`text` as its words, its numbers and the signs, units and comparisons beside them."""
    said, out = plain(text), []
    for found in _WORD_OR_MARK.finditer(said):
        one, after = found.group(), said[found.end():found.end() + 2].lstrip()
        of_a_number = one in "->" and (after[:1].isdigit() or after[:1] == "=")
        if one in _OF_A_SENTENCE and not of_a_number:
            continue
        if one == "-" and not of_a_number:
            continue            # a dash between words, or the mark of a list
        out.append(one)
    return out


def same_words(one: str, other: str) -> bool:
    """Whether two texts are the same words in the same order, WITH THE SAME NUMBERS, SIGNS, UNITS
    AND COMPARISONS. SEEN IN A REVIEW, while only the words were compared: "< 20" was recorded as
    "> 20", "20%" as "20 €" and "-5" as "5"."""
    said = _exactly(one)
    return bool(said) and said == _exactly(other)


@cache
def _compiled(kind: str) -> tuple[re.Pattern, ...]:
    """The forms of `kind`, in every language, with what a name looks like and courtesy around."""
    from beeverforge.product.followup import _REQUIREMENT_NAMED

    name = (rf"(?:(?:{'|'.join(_flat(_BEFORE_A_NAME))}) ){{0,2}}(?P<n{{k}}>"
            + rf"{_REQUIREMENT_NAMED.pattern}|{_A_CARD.pattern}|"
            + r"[\w-]+(?:\.[\w-]+)*\.[a-z][a-z0-9]{1,4})")
    civil = "|".join(sorted(_flat(COURTESY), key=len, reverse=True))
    return tuple(re.compile(
        rf"(?:(?:{civil})[,.!]? )*"
        + form.replace("{1}", name.replace("{k}", "1")).replace("{2}", name.replace("{k}", "2"))
              .replace("{text}", r"(?P<text>.+?)")
        + rf"(?:,? (?:{civil}))*[.!]?", re.IGNORECASE)
        for forms in FORMS.get(kind, {}).values() for form in forms)


_CIVIL = re.compile("(?:(?:" + "|".join(_flat(COURTESY)) + ")[ ,.!]*)+")


@cache
def _a_name() -> re.Pattern:
    """A card or a requirement, as a message names one."""
    from beeverforge.product.followup import _REQUIREMENT_NAMED

    return re.compile(f"{_REQUIREMENT_NAMED.pattern}|{_A_CARD.pattern}", re.IGNORECASE)


@cache
def _shown_orders(kind: str, several: bool) -> tuple[re.Pattern, ...]:
    """`AFTER_A_YES` of `kind`, to one thing or to several, with courtesy around."""
    civil = "|".join(sorted(_flat(COURTESY), key=len, reverse=True))
    it = "(?: #|" + "|".join(points[several] for points in _POINTS.values()) + ")"
    return tuple(re.compile(
        rf"(?:(?:{civil})[,.!]? )*(?:(?:go ahead,?(?: and)?|you (?:can|may)) )?"
        + form.replace("{it}", it) + rf"(?:,? (?:{civil}))*[.!]*")
        for forms in AFTER_A_YES.get(kind, {}).values() for form in forms)


#: "The cards #5, #6 and #7", once each name is `#`.
_LISTED = re.compile(r"(?:\b(?:{0}) )*#(?:,?(?: and| e)? (?:(?:{0}) )*#)*".format("|".join(sorted(
    {plain(w) for w in _flat(_WHAT_IT_IS) | _flat(_BESIDE_A_NAME)} - {"and", "e"}))))


def _the_order_shown(sentence: str, kind: str, things: tuple[tuple[str, str], ...]) -> str:
    """Whether `sentence`, which follows a yes, is whole the order of the act of `kind` that was
    just shown, done to `things` (`AFTER_A_YES`): `BY_ORDER` when it names them, every one and in
    their order, `BY_ITS_WORD` when it names nothing, "" when it is no such order."""
    named = tuple(thing for name in _a_name().finditer(sentence) for thing in _named_in(name[0]))
    said = _LISTED.sub("#", _a_name().sub("#", sentence))
    if (named and named != things) or not any(
            form.fullmatch(said) for form in _shown_orders(kind, len(things) > 1)):
        return ""
    return BY_ORDER if named else BY_ITS_WORD


def _read(kind: str, said: str) -> tuple[tuple[tuple[str, str], ...], str] | None:
    """`(the things it names, each in its place, the words it records)` when `said`, whole, is a
    fixed form of `kind`; None when it is not."""
    for pattern in _compiled(kind):
        hit = pattern.fullmatch(said)
        if hit is None:
            continue
        found = hit.groupdict()
        things = tuple(next(iter(_named_in(found[n])), ("file", found[n])) for n in ("n1", "n2")
                       if found.get(n))
        return things, str(found.get("text") or "")
    return None


def order(message: str, kind: str, *, on: tuple[tuple[str, str], ...] = (),
          takes: tuple[tuple[str, str], ...] = (), words: str = "") -> tuple[bool, str]:
    """`(whether `message` is the order to do now, exactly, an act of `kind`, why it is not)`.

    `on` are the things the act is on or adds (`names`), what it is done to first; `takes` what it
    takes away from it, which no form does beside adding; `words` what it records as theirs."""
    said = " ".join(plain(own(message)).split())
    key = f"no_{kind}" if takes else kind
    things = (*on[:1], *takes) if takes else on
    if key not in FORMS or (takes and len(on) > 1) or (
            bool(words) != ("{text}" in str(FORMS[key]))):
        return False, "No message does this at once."
    if words:
        got = _read(key, said)
        if got is None or not same_words(got[1], words):
            return False, ("Their message is not, whole, one of the fixed forms that record these "
                           "very words.")
        if set(_named_in(said)) != set(things):
            return False, "Their message names another thing, or something else too."
        if "?" in said or any(net.search(got[1]) for net in (
                NEGATION, CONDITION, DOUBT, _NOT_YET)):
            return False, "What they said holds a no, a contrast, a condition or a doubt."
        return True, ""
    mine = 0
    for sentence in _SENTENCES.split(plain(own(message))):
        sentence = " ".join(sentence.split())
        if not sentence or _CIVIL.fullmatch(sentence):
            continue
        got = _read(key, sentence)
        if got is not None and got[0] == things:
            mine += 1
        elif (things and things[0] in _named_in(sentence)) or not any(
                _read(other, sentence) for other in FORMS if "{text}" not in str(FORMS[other])):
            return False, ("Something in their message is not one of the fixed forms, and may "
                           "change what they ordered.")
    return (True, "") if mine == 1 else (False, "No sentence of their message is, whole, one of "
                                                "the fixed forms that order this very act.")


#: WHAT IS NOT SETTLED YET. Like every list here it only holds back: a fact they ask to be written
#: down that says one of these is read by them first.
NOT_THE_ANSWER_YET: dict[str, tuple[str, ...]] = {
    "en": ("let me", "i will ask", "i'll ask", "i will check", "i'll check", "i need to ask",
           "i need to check", "talking to", "i will talk to", "get back to you", "tomorrow",
           "later",
           "not yet", "not sure", "maybe", "perhaps", "i do not know", "i don't know", "no idea",
           "one moment", "hold on", "wait"),
    "pt": ("deixa-me", "deixe-me", "vou ver", "vou perguntar", "vou confirmar", "vou falar",
           "tenho de ver", "tenho de perguntar", "falo com", "a falar com", "falando com", "amanha",
           "mais tarde", "depois digo", "ainda nao", "nao sei", "nao tenho a certeza", "talvez",
           "um momento", "espera"),
}
_NOT_YET = re.compile(r"\b(?:" + "|".join(
    re.escape(one) for one in _flat(NOT_THE_ANSWER_YET)) + r")\b")


def forbids(message: str, *, orders: str, on: tuple[tuple[str, str], ...]) -> bool:
    """Whether they said NOT to do this very act ("do not close #7"): then it is neither done nor
    shown. Read clause by clause, so a no about another card forbids nothing here."""
    pattern = re.compile(rf"\b(?:{orders})\b")
    for sentence in _SENTENCES.split(_QUOTED.sub(" ", own(message))) if orders and on else ():
        for clause in re.split(r"[,;:]", plain(sentence)):
            hit = pattern.search(clause)
            if hit is not None and NEGATION.search(clause[:hit.start()]) and (
                    _named_in(clause) or _named_in(sentence)) == {on[0]}:
                return True
    return False


#: Where one order of a sentence ends and the next begins.
_CLAUSES = re.compile(r"[,;:]|\s+(?:and|e)\s+")

