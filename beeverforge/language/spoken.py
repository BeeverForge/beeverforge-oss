"""Which language a person writes in, read from their own words (#1028).

THE PO ANSWERS IN THE LANGUAGE OF THE MESSAGE IT ANSWERS, "exactly like ChatGPT". The project's
language is where the PLATFORM RECORDS (requirements, cards, decisions) and what it says when it
speaks first. It is not the language of a reply: the project is English, a person wrote Portuguese,
and every platform sentence after the first message came back in English.

No model and no network: a count of the words that only one language has. It is a heuristic and
says so by answering `None` when the evidence is thin ("ok", "sim", a ticket number), and the
caller then keeps what the conversation was speaking. A person who changes language is followed at
once because a message with enough evidence decides, whatever came before it.

THE LANGUAGES KNOWN are the ones this platform has people in: English, Portuguese (Brazilian and
European told apart when the words say which), Spanish, French, German and Italian. The platform's
own sentences exist in English and Brazilian Portuguese (`product/voice.py`); every other code
falls back to English there, while the model's prose follows the person.
"""

from __future__ import annotations

import re

_WORDS = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)?", re.UNICODE)

#: Words of one language that the others in this list do not share. Common words every language
#: spells alike (`a`, `no`, `me`, `de`) are left out on purpose: a count of them decides nothing.
_LEXICON: dict[str, frozenset[str]] = {
    "en": frozenset("""
        the and is are were this that these those with for from have had would should could
        can cannot not what which who how why when where please thanks thank you your yours
        we our they their it its of to at by be been being does did done just about there
        then than but if yes need want like make add show tell give let can't don't it's i'm
        i've""".split()),
    "pt": frozenset("""
        um uma uns umas é são foi foram isto isso esse essa com qual quais quem onde não nao
        sim obrigado obrigada olá ola você voce vocês eu meu minha seu sua nós nosso também
        tambem então entao já muito só estou estão tem têm temos preciso quero queria
        gostaria pode podem fazer feito precisa ainda depois aqui ali isso tudo bom boa dia
        noite em na nas ao aos num numa pelos pelas dele dela deles delas disso nele nela
        aquele aquela mesmo sem há devem precisamos precisam querem
        ficar fica ficam seja sejam dias""".split()),
    "es": frozenset("""
        el los las unos unas fue fueron esto eso ese esa cual quien cuando donde sí gracias
        hola usted ustedes yo nosotros pero también entonces ya muy más estoy están tiene
        tienen tengo necesito quiero quería puede pueden hacer hecho todavía después aquí
        allí bueno buena cuándo cómo dónde qué quién cuál""".split()),
    "fr": frozenset("""
        les une est sont était ceci cela ce cette avec pour par quel pourquoi quand où oui
        merci bonjour vous je mon sa nous aussi alors déjà très moins seulement tous toutes
        suis êtes ont ai avons besoin veux voudrais peut peuvent faire fait encore sur après
        avant ici rien tout bon bonne""".split()),
    "de": frozenset("""
        der die das ein eine einen ist sind war waren dies diese mit für von wer wie warum
        wann wo nicht nein danke hallo sie ich mein dein unser aber oder auch dann schon
        sehr mehr weniger nur alle bin habe haben brauche möchte kann können machen noch
        über zwischen nach vor hier nichts alles gut bitte""".split()),
    "it": frozenset("""
        gli uno è erano questo questa per che cosa quale chi perché dove sì grazie ciao lei
        io mio suo noi anche allora già molto più meno tutti tutte sto hanno ho abbiamo
        bisogno voglio vorrei può possono fare fatto ancora tra dopo prima niente tutto
        buono buona""".split()),
}

#: Letters that belong to ONE language of the list, which no other of them writes. A letter two of
#: them write decides nothing, as a word two of them spell alike does not: `ê`, `ç` and `à` are
#: Portuguese as much as French ("você", "faço", "à"), `è` and `à` Italian ("è", "già"), and `ü`
#: Spanish ("pingüino"); counted for French and German they read common Portuguese as French.
_LETTERS: dict[str, str] = {"en": "", "pt": "ãõ", "es": "ñ¿¡", "fr": "œ", "de": "ß", "it": "ì"}

#: The words that say WHICH Portuguese. Keyed by language with English beside it, like every table
#: that holds a language's words (#429): English has no variant, so its row is empty.
_VARIANT: dict[str, dict] = {
    "en": {},
    "pt-PT": {
        "words": frozenset("""utilizador utilizadores ficheiro ficheiros equipa equipas ecrã ecrãs
            telemóvel telemóveis autocarro secção bué casa-de-banho registo registos connosco
            planeamento contacto contactos facto""".split()),
        # NO WORD OR FORM A BRAZILIAN ALSO SAYS. Each of these was here and told a pt-BR project to
        # write in EUROPEAN Portuguese: `gostaria`, `consigo`, `consegue`, `faz`, `diz`, `estamos`;
        # `pretendo`, `pois`, `porquê`, `encomenda`, `gostava` and `miúdos`; the forms of `tu`
        # (`tu`, `tens`, `podes`, `queres`, `estás`), said across the south and north-east of
        # Brazil; the pronoun after the verb ("envie-me", "informe-nos"), which formal Brazilian
        # writing uses; and "a ver", "a fazer", "a trabalhar" ("tem a ver com", "começar a
        # trabalhar"). The progressive is told by a form of `estar`, then `a`, then an
        # infinitive: "está a caminho" and "estou a par" are Brazilian too.
        "progressive": ("estou", "está", "estás", "estamos", "estão"),
    },
    "pt-BR": {
        "words": frozenset("""você vocês vc vcs usuário usuários arquivo arquivos time tela telas
            pra pro né legal celular fazendo gerente cadastro cadastrar bacana beleza
            valeu""".split()),
    },
}
_EUROPEAN = _VARIANT["pt-PT"]["words"]
_BRAZILIAN = _VARIANT["pt-BR"]["words"]
#: A form of `estar`, `a` and an infinitive, as whole words of the spaced text ("par" is no verb).
_PROGRESSIVE = re.compile(r" (?:" + "|".join(_VARIANT["pt-PT"]["progressive"])
                          + r") a (?!par )[^\W\d_]*(?:ar|er|ir)(?= )")


def _score(text: str) -> dict[str, int]:
    lowered = text.lower()
    words = _WORDS.findall(lowered)
    score = {code: sum(1 for w in words if w in lexicon) for code, lexicon in _LEXICON.items()}
    for code, letters in _LETTERS.items():
        # a letter only this language has counts as two words, once
        if any(ch in letters for ch in lowered):
            score[code] += 2
    return score


def _portuguese(text: str) -> str | None:
    """`pt-PT`, `pt-BR` or None when the words do not say which."""
    lowered = text.lower()
    words = set(_WORDS.findall(lowered))
    # A PHRASE IS WHOLE WORDS: "protestou a mudar" holds "estou a mudar" inside a word
    spaced = " " + " ".join(_WORDS.findall(lowered)) + " "
    european = len(words & _EUROPEAN) + len(_PROGRESSIVE.findall(spaced))
    brazilian = len(words & _BRAZILIAN) + (1 if "fazendo" in lowered else 0)
    if european > brazilian:
        return "pt-PT"
    if brazilian > european:
        return "pt-BR"
    return None


def read(text: str, *, firm: bool = False) -> str | None:
    """The language a message is written in, or None when its words do not say.

    Portuguese comes back as `pt-PT` or `pt-BR` when the words tell them apart, and as bare `pt`
    when they do not (the caller chooses: the conversation's variant, the project's, else
    Brazilian). Others come back as their two-letter code. `firm` asks for two words of evidence:
    one word is too little to say a conversation changed language."""
    words = _WORDS.findall((text or "").lower())
    if not words:
        return None
    score = _score(text)
    ranked = sorted(score.items(), key=lambda kv: kv[1], reverse=True)
    (best, top), (_other, second) = ranked[0], ranked[1]
    # enough evidence: two words of one language and a clear lead, or ONE word of a short
    # message (six words or fewer: "Preciso do relatório no sistema") nobody else claims, which
    # is how a bare "sim" is still Portuguese
    if top == 0 or top == second:
        return None
    if top < 2 and (firm or len(words) > 6):
        return None
    if best == "pt":
        return _portuguese(text) or "pt"
    return best


def speaking(text: str, *, before: list[str] = (), project: str | None = None,
             portuguese: str | None = None) -> str:
    """THE LANGUAGE A REPLY TO `text` IS IN: what the message says, else what the conversation was
    already speaking (`before`: the person's earlier messages, newest first), else the project's.

    A change of language is followed at once, because a message with evidence decides before the
    history is asked. A Portuguese that names no variant takes the variant the conversation last
    showed, then `portuguese` (what the installation says: the project's setting, else the
    environment's, `product/language.py::installation_portuguese`), then the project's own
    language when it is Portuguese, then Brazilian."""
    found = read(text)
    # A SHORT MESSAGE WITH ONE WORD OF ANOTHER LANGUAGE ("Manda o PDF, please") IS NOT A CHANGE OF
    # LANGUAGE: a change is followed at once on two words of evidence, and one word yields to what
    # the conversation was already speaking
    if found is not None and read(text, firm=True) is None:
        spoke = next((read(earlier) for earlier in before if read(earlier)), None)
        if spoke is not None and not (spoke == found or spoke.startswith(found)
                                      or found.startswith(spoke)):
            found = None
    if found is None:
        for earlier in before:
            found = read(earlier)
            if found:
                break
    if found is None:
        return project or "en"
    if found == "pt":
        for earlier in (text, *before):
            variant = _portuguese(earlier)
            if variant:
                return variant
        if portuguese in ("pt-PT", "pt-BR"):
            return portuguese
        mine = (project or "").replace("_", "-")
        return mine if mine.lower().startswith("pt-") else "pt-BR"
    return found
