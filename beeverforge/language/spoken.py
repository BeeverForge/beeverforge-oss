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
    "en": frozenset("""the and is are was were this that these those with for from have has had
        will would should could can cannot not what which who how why when where please thanks
        thank you your yours we our they their it its an of to in on at by be been being do does
        did done just also about there then than but or if so yes no need want like make add show
        tell give let can't don't it's i'm i've""".split()),
    "pt": frozenset("""um uma uns umas é são foi foram isto isso este esta esse essa com
        para por pelo pela que qual quais quem como porque quando onde não nao sim obrigado
        obrigada olá ola você voce vocês eu meu minha seu sua nós nosso mas ou se também tambem
        então entao já ja muito mais menos só todos todas estou está esta estão tem têm temos
        preciso quero queria gostaria pode podem fazer feito precisa ainda sobre entre depois antes
        aqui ali isso nada tudo bom boa dia tarde noite por-favor favor""".split()),
    "es": frozenset("""el los las un una unos unas es son fue fueron esto eso este esta ese esa con
        para por que cual quien como porque cuando donde sí si gracias hola usted ustedes yo mi su
        nosotros pero también entonces ya muy más menos solo todos todas estoy está están tiene
        tienen tengo necesito quiero quería puede pueden hacer hecho todavía sobre entre después
        antes aquí allí nada todo bueno buena por-favor favor""".split()),
    "fr": frozenset("""le la les un une des est sont était ceci cela ce cette avec pour par que qui
        quel comment pourquoi quand où non oui merci bonjour vous je mon ma son sa nous mais ou
        aussi alors déjà très plus moins seulement tous toutes suis êtes ont ai avons besoin veux
        voudrais peut peuvent faire fait encore sur entre après avant ici rien tout bon
        bonne""".split()),
    "de": frozenset("""der die das ein eine einen ist sind war waren dies diese mit für von was wer
        wie warum wann wo nicht ja nein danke hallo sie ich mein dein unser aber oder auch dann
        schon sehr mehr weniger nur alle bin habe haben brauche möchte kann können machen noch über
        zwischen nach vor hier nichts alles gut bitte""".split()),
    "it": frozenset("""il lo gli le un una uno è sono era erano questo questa con per da che cosa
        quale chi come perché quando dove non sì grazie ciao lei io mio suo noi ma anche allora già
        molto più meno solo tutti tutte sto sei hanno ho abbiamo bisogno voglio vorrei può possono
        fare fatto ancora su tra dopo prima qui niente tutto buono buona""".split()),
}

#: Letters that belong to one language of the list among the others.
_LETTERS: dict[str, str] = {"en": "", "pt": "ãõ", "es": "ñ¿¡", "fr": "èêàçœ", "de": "ßü", "it": "ì"}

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


def read(text: str) -> str | None:
    """The language a message is written in, or None when its words do not say.

    Portuguese comes back as `pt-PT` or `pt-BR` when the words tell them apart, and as bare `pt`
    when they do not (the caller chooses: the conversation's variant, the project's, else
    Brazilian). Others come back as their two-letter code."""
    words = _WORDS.findall((text or "").lower())
    if not words:
        return None
    score = _score(text)
    ranked = sorted(score.items(), key=lambda kv: kv[1], reverse=True)
    (best, top), (_other, second) = ranked[0], ranked[1]
    # enough evidence: two words of one language and a clear lead, or ONE word of a short message
    # nobody else claims ("sim", "yes") — which is how a bare "sim" is still Portuguese
    if top == 0 or top == second:
        return None
    if top < 2 and len(words) > 3:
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
