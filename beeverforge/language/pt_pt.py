"""The platform's Brazilian Portuguese sentences, as they read in Portugal (#1028).

The voice tables exist in English and Brazilian Portuguese. A person writing European Portuguese
was served the Brazilian ones ("registrado", "arquivo", "o time", "está fazendo"), which a reader in
Portugal takes for a message written for somebody else. A table of its own for every sentence is
a hundred translations to keep in step; this is the cheap rendering: a vocabulary, the articles
that follow a changed gender, and the gerund that Portugal says with "a" and an infinitive.

WHAT IT NEVER TOUCHES: text inside `*…*`, backticks, links and `{placeholders}` — the first three
hold what the person wrote (a title, a name), and the last is filled in after this runs. "Você"
stays: it is used in Portugal too.

IT IS A POST-PROCESSOR AND CLAIMS NO MORE: of the words that agree with one it changed it follows
the article and the participle beside it ("O time foi avisado" is "A equipa foi avisada"), nothing
further away. It is applied only to a sentence read from a Brazilian table
(`product/voice.py::_pick` and, for the Tech Lead's, `techlead/voice.py::pick`), never to a table
written in European Portuguese.
"""

from __future__ import annotations

import re

#: what is left as it is: links, `code`, *italics* (a title), {placeholders}
_KEEP = re.compile(r"https?://\S+|`[^`]*`|\*[^*\n]*\*|\{[^}]*\}")

#: WHAT PORTUGAL WRITES DIFFERENTLY, in the shape every language table here has: keyed by language,
#: English beside it (#429). English has one written form, so its row is empty; the Portugal row is
#: the vocabulary, the articles that follow a changed gender, and the patterns that find them.
_PORTUGAL: dict[str, dict] = {
    "en": {},
    "pt-PT": {
        # words whose Portugal spelling differs, with their inflections
        "words": {
            "registrar": "registar", "registrado": "registado", "registrada": "registada",
            "registrados": "registados", "registradas": "registadas", "registrei": "registei",
            "registrou": "registou", "registro": "registo", "registros": "registos",
            "registramos": "registámos", "registre": "registe", "registrem": "registem",
            "registrá-lo": "registá-lo", "registrá-la": "registá-la",
            "arquivo": "ficheiro", "arquivos": "ficheiros",
            "usuário": "utilizador", "usuários": "utilizadores", "usuária": "utilizadora",
            "fato": "facto", "fatos": "factos",
            "contato": "contacto", "contatos": "contactos",
            "equipe": "equipa", "equipes": "equipas",
        },
        # the article or possessive that follows the gender of "time" (masculine) → "equipa"
        # (feminine)
        "to_feminine": {
            "o": "a", "do": "da", "ao": "à", "no": "na", "pelo": "pela", "um": "uma",
            "os": "as", "dos": "das", "aos": "às", "nos": "nas", "pelos": "pelas",
            "uns": "umas", "seu": "sua", "seus": "suas", "nosso": "nossa", "nossos": "nossas",
            "meu": "minha", "meus": "minhas", "teu": "tua", "teus": "tuas", "este": "esta",
            "esse": "essa", "aquele": "aquela"},
        # …and the ones that follow "tela" (feminine) → "ecrã" (masculine)
        "to_masculine": {
            "a": "o", "da": "do", "à": "ao", "na": "no", "pela": "pelo", "uma": "um",
            "as": "os", "das": "dos", "às": "aos", "nas": "nos", "pelas": "pelos",
            "umas": "uns", "sua": "seu", "suas": "seus", "nossa": "nosso", "nossas": "nossos",
            "minha": "meu", "esta": "este", "essa": "esse", "aquela": "aquele"},
        "time": re.compile(
            r"\b(?:(o|do|ao|no|pelo|um|os|dos|aos|nos|pelos|uns)\s+)?"
            r"(?:(seus?|nossos?|meus?|teus?|este|esse|aquele)\s+)?times?\b", re.IGNORECASE),
        # …and the participle that says what was done to it, right after its verb
        "of_the_team": re.compile(
            r"\b(equipa(?:\s+(?:já|ainda|também|não|só))*\s+"
            r"(?:foi|é|está|fica|ficou|será|era|estava|seja))\s+(\w+?)([ai]d)o\b", re.IGNORECASE),
        "tela": re.compile(
            r"\b(?:(a|da|à|na|pela|uma|as|das|às|nas|pelas|umas)\s+)?"
            r"(?:(suas?|nossas?|minha|esta|essa|aquela)\s+)?(telas?)\b", re.IGNORECASE),
        "gerund": re.compile(
            r"\b(estou|está|estás|estamos|estão|estava|estavam|estive|esteve|estiveram|estar|"
            r"fico|fica|ficas|ficamos|ficam|ficava|ficavam|ficou|ficar|"
            r"continuo|continua|continuas|continuamos|continuam|continuava|continuou|continuar)"
            r"\s+(\w+?)(ando|endo|indo)\b", re.IGNORECASE),
        "a_gente": re.compile(r"\b(para|por|de|entre|sem)\s+a\s+gente\b", re.IGNORECASE),
        "infinitive": {"ando": "ar", "endo": "er", "indo": "ir"},
        # words that end in -ando, -endo or -indo and are no gerund: after "está" or "fica" they
        # are an adjective, a noun or a conjunction, and an infinitive made of them is nonsense
        "not_gerunds": frozenset("""lindo findo mundo fundo segundo profundo redondo quando brando
            blando mando comando bando grando dividendo fecundo jucundo moribundo
            vagabundo oriundo estupendo horrendo""".split()),
        # the verbs whose stem is a single letter: their gerund is a real one (ter, ver, ser, vir,
        # dar, ler, rir); any other stem must hold a vowel
        "short_gerunds": frozenset("tendo vendo sendo vindo dando lendo rindo".split()),
        "vowel": re.compile("[aeiouáéíóúâêôãõàü]", re.IGNORECASE),
        "us": "nós",
        "team": ("equipa", "equipas"),
        "screen": ("ecrã", "ecrãs"),
    },
}
_RULES = _PORTUGAL["pt-PT"]
_WORDS: dict[str, str] = _RULES["words"]
_WORD = re.compile(r"\b(" + "|".join(sorted(map(re.escape, _WORDS), key=len, reverse=True)) +
                   r")\b", re.IGNORECASE)


def _like(old: str, new: str) -> str:
    """`new`, written the way `old` was: UPPER, Capitalised or lower."""
    if old.isupper() and len(old) > 1:
        return new.upper()
    return new[:1].upper() + new[1:] if old[:1].isupper() else new


def _article(word: str, table: dict[str, str]) -> str:
    return _like(word, table[word.lower()])


def _time(match: re.Match) -> str:
    article, possessive = match.group(1), match.group(2)
    if not article and not possessive:
        return match.group(0)
    plural = match.group(0).lower().endswith("s")
    out = []
    if article:
        out.append(_article(article, _RULES["to_feminine"]))
    if possessive:
        out.append(_article(possessive, _RULES["to_feminine"]))
    out.append(_RULES["team"][1] if plural else _RULES["team"][0])
    return " ".join(out)


def _tela(match: re.Match) -> str:
    article, possessive, word = match.group(1), match.group(2), match.group(3)
    out = []
    if article:
        out.append(_article(article, _RULES["to_masculine"]))
    if possessive:
        out.append(_article(possessive, _RULES["to_masculine"]))
    singular, plural = _RULES["screen"]
    out.append(_like(word, plural if word.lower().endswith("s") else singular))
    return " ".join(out)


def _gerund(match: re.Match) -> str:
    verb, stem, ending = match.groups()
    word = (stem + ending).lower()
    if word in _RULES["not_gerunds"]:
        return match.group(0)
    if word not in _RULES["short_gerunds"] and not _RULES["vowel"].search(stem):
        return match.group(0)
    infinitive = _RULES["infinitive"][ending.lower()]
    return f"{verb} a {stem}{infinitive}"


def _plain(text: str) -> str:
    text = _WORD.sub(lambda m: _like(m.group(0), _WORDS[m.group(0).lower()]), text)
    text = _RULES["time"].sub(_time, text)
    text = _RULES["of_the_team"].sub(r"\1 \2\3a", text)
    text = _RULES["tela"].sub(_tela, text)
    text = _RULES["gerund"].sub(_gerund, text)
    return _RULES["a_gente"].sub(lambda m: f"{m.group(1)} {_RULES['us']}", text)


def to_pt_pt(text: str) -> str:
    """`text`, a Brazilian Portuguese sentence, as it reads in Portugal. What lies inside `*…*`,
    backticks, links and `{placeholders}` is left exactly as it is."""
    out, at = [], 0
    for kept in _KEEP.finditer(text):
        out.append(_plain(text[at:kept.start()]))
        out.append(kept.group(0))
        at = kept.end()
    out.append(_plain(text[at:]))
    return "".join(out)
