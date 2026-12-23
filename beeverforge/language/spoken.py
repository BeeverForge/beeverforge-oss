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
import unicodedata

_WORDS = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)?", re.UNICODE)

#: Words of one language that the others in this list do not share. Common words every language
#: spells alike (`a`, `no`, `me`, `de`) are left out on purpose: a count of them decides nothing.
#:
#: THE WORDS OF A SHORT COMMAND. Seen on a test product: "Mete o #41 no fim da fila e faz o #92
#: esperar pelo #93." counted no word for Portuguese, and was answered in English. What a product
#: owner writes to order the queue is claimed in both languages where the word is its language's
#: alone ("faz", "fim", "aprova", "primeiro"; "put", "first", "after", "wait"). The verbs
#: and nouns Portuguese shares with Spanish or Italian ("mete", "fila", "esperar", "pelo") stay no
#: evidence, as every shared word is: claimed, they read "Mete el #12 en la fila" as Portuguese.
#: What tells a Portuguese command is its article before the card (`_THE_CARD`): "mete O #12",
#: where Spanish writes "el #12", Italian "il #12" and English nothing
#: (`test_a_short_portuguese_command_is_answered_in_portuguese.py`).
_LEXICON: dict[str, frozenset[str]] = {
    "en": frozenset("""
        the and is are were this that these those with for from have had would should could
        can cannot not what which who how why when where please thanks thank you your yours
        we our they their it its of to at by be been being does did done just about there
        then than but if yes need want like make add show tell give let can't don't it's i'm
        i've put first after before approve wait drop end last next""".split()),
    "pt": frozenset("""
        um uma uns umas é são foi foram isto isso esse essa com qual quais quem onde não nao
        sim obrigado obrigada olá ola você voce vocês eu meu minha seu sua nós nosso também
        tambem então entao já muito só estou estão tem têm temos preciso quero queria
        gostaria pode podem fazer feito precisa ainda depois aqui ali isso tudo bom boa dia
        noite em na nas ao aos num numa pelos pelas dele dela deles delas disso nele nela
        aquele aquela mesmo sem há devem precisamos precisam querem
        ficar fica ficam seja sejam dias
        faz fim põe pôr começa comece começar aprova aprove aprovar primeiro
        primeira porquê cadê
        ninguem ninguém qd tb tbm pq obg vlw blz mt mto mta hj amanha pra pro vc vcs
        produto produtos minuto minutos""".split()),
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

#: WHAT EACH LANGUAGE WRITES EVERY DAY, WHOEVER ELSE WRITES IT. `_LEXICON` says what a language
#: claims; this says what it writes, and A CLAIM THAT ANOTHER LANGUAGE WRITES IS NO EVIDENCE
#: (`_evidence`). The English claims held `do` and `no` and the Italian ones `da`, which are the
#: commonest Portuguese contractions: "Erro no relatório" was read as English and "Erro da nota"
#: as Italian, on a Portuguese project. Taking those three out mends three words. Nothing said
#: that `das` is as Portuguese as it is German, `for` as Portuguese as English ("quando for"),
#: `ai` as Italian as French, and each of them was a claim.
#:
#: A word belongs in its language's row when everyday sentences of that language hold it: the
#: articles, contractions, prepositions, pronouns and conjunctions, the short forms of its
#: commonest verbs, and the few nouns another language also has as a word of its own (`lei`,
#: `voce`, `prima`, `sur`). It need not be known to collide with anything: the next claim somebody
#: adds may be that word.
_EVERYDAY: dict[str, frozenset[str]] = {
    "en": frozenset("""
        the a an and or but if because as that than then so though while of to in on at by for
        with from into about over under after before between through during without within
        against per not no yes also too very more less much many few just only still already
        again now today yesterday tomorrow always never here there where when why how what which
        who whom whose i you he she it we they me him her us them my your his its our their mine
        yours this these those all any some none each every other another same such is are was
        were be been being am do does did done doing have has had having will would shall should
        can could may might must go goes went gone get got make made say said see saw seen know
        knew take took come came want need like use day days time times year years way thing
        things home part form case type name new good great error one two three please thanks
        thank die dies war bin ai""".split()),
    "pt": frozenset("""
        a o as os um uma uns umas de do da dos das em no na nos nas ao aos à às por pelo pela
        pelos pelas para pra com sem sob sobre entre até após desde contra e ou mas se que porque
        pois como quando onde quem qual quais quanto nem já só não sim também ainda mais menos
        muito muita muitos muitas pouco bem mal aqui aí ali lá agora hoje ontem amanhã sempre
        nunca depois antes então assim eu tu ele ela nós eles elas você vocês me te lhe lhes vos
        mim ti si meu minha meus minhas teu tua seu sua seus suas nosso nossa dele dela deles
        delas este esta estes estas esse essa esses essas aquele aquela isto isso aquilo todo
        toda todos todas tudo nada algo cada outro outra outros outras mesmo mesma é são era
        eram foi foram ser sendo sido for forem fosse está estão estava estar estou tem têm
        tinha ter tenho temos há havia vai vão vou ir ia pode podem posso poder deve devem faz
        fazem fazer fez feito diz dizer disse dá dar deu der vem vir vier ver vê viu quer quero
        querem sei sabe saber fica ficar dia dias vez vezes ano anos casa coisa tempo parte
        forma modo caso tipo nome novo nova bom boa grande erro favor lei par show dois
        duas três""".split()),
    "es": frozenset("""
        a el la los las lo un una unos unas de del al en con sin por para sobre entre hasta desde
        contra tras ante bajo y e o u pero mas si sí que porque pues como cómo cuando cuándo
        donde dónde quien quién cual cuál cuanto ni ya solo no también aún todavía más menos muy
        mucho mucha muchos muchas poco bien mal aquí ahí allí ahora hoy ayer mañana siempre nunca
        después antes entonces así yo tú él ella nosotros ellos ellas usted ustedes me te se le
        les nos os mí ti mi mis tu tus su sus mío mía nuestro nuestra este esta estos estas ese
        esa esos esas aquel aquella esto eso aquello todo toda todos todas nada algo cada otro
        otra otros otras mismo misma es son era eran fue fueron ser siendo sido está están estaba
        estar estoy tiene tienen tenía tener tengo he has ha han hay había va van voy ir iba
        puede pueden puedo poder debe deben hace hacen hacer hizo hecho dice decir dijo da dar
        dio viene venir ver ve vio quiere quiero sé sabe saber día días vez veces año años casa
        cosa tiempo parte forma modo caso tipo nombre nuevo nueva bueno buena gran grande error
        favor sur prima par uno dos tres""".split()),
    "fr": frozenset("""
        à a le la les l un une des de du d au aux en dans sur sous avec sans pour par entre vers
        chez depuis contre et ou mais si que qu car comme quand où qui quel quelle quels quelles
        combien ni déjà seulement ne pas non oui aussi encore plus moins très beaucoup peu bien
        mal ici là maintenant hier demain toujours jamais après avant alors ainsi donc je j tu il
        elle on nous vous ils elles me m te t se s lui leur y moi toi mon ma mes ton ta tes son
        sa ses notre nos votre vos leurs ce c cet cette ces ceci cela ça tout toute tous toutes
        rien chaque autre autres même est sont était étaient être été suis es êtes sommes ont
        avait avoir ai as avons avez eu va vont vais aller peut peuvent peux pouvoir doit
        doivent fait font faire dit dire donne donner vient venir voir voit vu veut veux sais
        sait savoir jour jours fois an ans maison chose temps part partie forme mode cas type
        nom nouveau nouvelle bon bonne grand grande erreur but ciao deux trois""".split()),
    "de": frozenset("""
        der die das den dem des ein eine einen einem einer eines und oder aber wenn weil dass ob
        als wie wo wer was wann warum welche welcher welches in im an am auf aus bei mit nach von
        vom vor zu zum zur über unter um durch für gegen ohne bis seit zwischen nicht kein keine
        nein ja doch auch noch schon nur sehr mehr weniger viel viele wenig gut schlecht hier da
        dort jetzt heute gestern morgen immer nie dann danach so also ich du er sie es wir ihr
        mich dich sich mir dir ihm ihn ihnen uns euch mein meine dein deine sein seine ihre unser
        unsere dieser diese dieses dies alle alles nichts etwas jemand niemand jeder jede andere
        anderen selbst ist sind war waren gewesen bin bist hat haben hatte habe hast wird werden
        wurde geht gehen gehe ging kann können konnte muss müssen soll sollen will wollen macht
        machen gemacht sagt sagen gibt geben kommt kommen sehen sieht weiß wissen tag tage mal
        jahr jahre haus sache zeit teil art fall name neu neue groß fehler bitte danke man los
        ciao it zwei drei""".split()),
    "it": frozenset("""
        a il lo la i gli le un uno una di del dello della dei degli delle da dal dalla dai dalle
        in nel nello nella nei negli nelle su sul sulla sui con col per tra fra e ed o ma se che
        perché però come quando dove chi quale quali qual quanto né già solo non sì no anche
        ancora più meno molto molta molti molte poco bene male qui qua lì là ora adesso oggi ieri
        domani sempre mai dopo prima poi allora così io tu lui lei noi voi loro mi ti si ci vi
        ne li me te sé ce mio mia miei mie tuo tua suo sua suoi sue nostro nostra questo questa
        questi queste quello quella quel quelli quelle ciò tutto tutta tutti tutte niente nulla
        ogni altro altra altri altre stesso stessa è sono era erano essere stato sta stanno
        stava stare sto ha hanno aveva avere ho hai abbiamo va vanno vado andare può possono
        posso potere deve devono fa fanno fare fatto dice dire detto dà dare viene venire vedere
        vede vuole voglio so sa sapere giorno giorni volta volte anno anni casa cosa tempo parte
        forma modo caso tipo nome nuovo nuova buono buona grande errore favore voce it ai al
        alla alle agli allo due tre""".split()),
}

#: Every accented letter and mark of each language's spelling, whoever else writes it.
_ACCENTS: dict[str, str] = {"en": "", "pt": "áâãàçéêíóôõú", "es": "áéíóúüñ¿¡",
                            "fr": "àâæçéèêëîïôœùûüÿ", "de": "äöüß", "it": "àèéìòù"}


def _bare(word: str) -> str:
    """The word as people type it when they leave its accents out: "dias" for "días"."""
    return "".join(ch for ch in unicodedata.normalize("NFD", word) if not unicodedata.combining(ch))


def _evidence() -> tuple[dict[str, frozenset[str]], dict[str, str]]:
    """WHAT COUNTS FOR A LANGUAGE: the words it claims that no other language of the list writes,
    and every letter it writes that no other of them writes.

    A language WRITES its claims and its everyday words, each also in the spelling without
    accents: a Spanish "Buenos dias" is typed that way every day, so `dia` says nothing of
    Portuguese. The accented spelling is another matter: only a Portuguese types `já`, and it
    counts although `ja` is German. An everyday word is never evidence by itself: a claim is a
    word somebody chose, and this only takes away the ones that were chosen wrongly."""
    writes = {code: _LEXICON[code] | _EVERYDAY[code] for code in _LEXICON}
    typed = {code: words | {_bare(word) for word in words} for code, words in writes.items()}
    spelt = {code: set(_LETTERS[code]) | set(_ACCENTS[code]) for code in _LEXICON}
    counted: dict[str, frozenset[str]] = {}
    marks: dict[str, str] = {}
    for code in _LEXICON:
        others = [other for other in _LEXICON if other != code]
        taken = frozenset().union(*(typed[other] for other in others))
        counted[code] = frozenset(word for word in _LEXICON[code] if word not in taken)
        marks[code] = "".join(sorted(spelt[code] - set().union(*(spelt[o] for o in others))))
    return counted, marks


#: The claimed words that count, and the letters that count, by language.
_COUNTED, _MARKS = _evidence()


#: Portuguese's article before a card ("mete o #12", "O #41 vai para o fim"): one word of
#: evidence each. Never after a card ("#3 o #4" is Spanish's and Italian's "or").
_THE_CARD = re.compile(r"(?<![\w#])o\s+(?=#\d)", re.IGNORECASE)


def _articles(text: str) -> int:
    """How many times `text` writes Portuguese's article before a card (`_THE_CARD`)."""
    return sum(1 for m in _THE_CARD.finditer(text)
               if not text[:m.start()].rstrip()[-1:].isdigit())


#: THE PAST OF A PORTUGUESE VERB IS NOT IN ANY LIST OF WORDS: "falhou", "passou", "terminou",
#: "quebrou", "fizeram". A short question about a deploy ("Porque falhou o deploy do #165?") is
#: made of one verb, loanwords and words every Latin language writes, and counted no evidence, so it
#: was read as English. What tells it is how the verb ends: `-ou` (the third person, five letters
#: or more) and `-aram`, `-eram`, `-iram` (the third person plural), which no other language of the
#: list ends a verb with. The few French nouns that end `-ou`, and English `bayou`, are not verbs.
_PAST = re.compile(r"^(?:[^\W\d_]{3,}ou|[^\W\d_]{3,}(?:aram|eram|iram))$", re.UNICODE)
_NOT_A_PAST = frozenset("bijou genou hibou caillou coucou joujou bayou tatou".split())

#: Portuguese's article at the head of a sentence, before a word ("O pipeline passou?", "O card
#: está parado"). Spanish and Italian write `o` there only as "or", and Spanish's "o sea" is a
#: phrase of its own; a `o` before a card is `_THE_CARD`'s.
_THE_HEAD = re.compile(r"(?:^|[.!?]\s+)o\s+(?!sea\b)(?=[^\W\d_])", re.IGNORECASE | re.UNICODE)


#: PORTUGUESE TYPED WITHOUT ITS TILDE OR CEDILLA ("rececao", "direçao", "operacoes"): `-ao` after
#: three letters, and `-coes`, which no other language of the list writes ("shoes" and "does" end in
#: `-oes` without a `c`; the few `-ao` nouns of other languages are listed).
_UNACCENTED = re.compile(r"^(?:[^\W\d_]{3,}ao|[^\W\d_]*[c\xe7]oes)$", re.UNICODE)
_NOT_UNACCENTED = frozenset("cacao bacalao macao makao".split())


#: Words Portuguese claims that English writes too ("pro users only"): they count only beside
#: another word that is not one of these.
_ALSO_ENGLISH = frozenset({"pro"})


def _score(text: str) -> dict[str, int]:
    lowered = text.lower()
    words = _WORDS.findall(lowered)
    score = {code: sum(1 for w in words if w in counted) for code, counted in _COUNTED.items()}
    shared = [w for w in words if w in _ALSO_ENGLISH and w in _COUNTED["pt"]]
    if shared and score["pt"] == len(shared):
        score["pt"] = 0
    score["pt"] += sum(1 for w in words
                       if w not in _NOT_UNACCENTED and w not in _COUNTED["pt"]
                       and _UNACCENTED.match(w))
    score["pt"] += _articles(text) + len(_THE_HEAD.findall(text.strip()))
    score["pt"] += sum(1 for w in words if w not in _NOT_A_PAST and _PAST.match(w))
    for code, letters in _MARKS.items():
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


def leaning(text: str) -> str | None:
    """The one language a LONG message has any evidence of, or None when it has none, or of two.
    `read` asks for two words of it there, and said nothing of "Quero poder ordenar as salas pelo
    número de lugares": one Portuguese word, and not one of any other language in fourteen. A
    sentence that long in another language holds words of that one."""
    if len(_WORDS.findall((text or "").lower())) <= 6:
        return None
    ranked = sorted(_score(text).items(), key=lambda kv: kv[1], reverse=True)
    (best, top), (_other, second) = ranked[0], ranked[1]
    if not top or second:
        return None
    return (_portuguese(text) or "pt") if best == "pt" else best


def speaking(text: str, *, before: list[str] = (), project: str | None = None,
             portuguese: str | None = None) -> str:
    """THE LANGUAGE A REPLY TO `text` IS IN: what the message says, else what the conversation was
    already speaking (`before`: the person's earlier messages, newest first), else the project's.

    A change of language is followed at once, because a message with evidence decides before the
    history is asked. A Portuguese that names no variant takes the variant the conversation last
    showed, then `portuguese` (what the installation says: the project's setting, else the
    environment's, `product/language.py::installation_portuguese`), then the project's own
    language when it is Portuguese, then Brazilian."""
    return heard(text, before=before, project=project, portuguese=portuguese) or project or "en"


def heard(text: str, *, before: list[str] = (), project: str | None = None,
          portuguese: str | None = None, lean: bool = False) -> str | None:
    """`speaking`, and None when neither the message nor what came before it says. With `lean`, a
    long message whose only evidence is of one language says that one (`leaning`)."""
    found = read(text) or (leaning(text) if lean else None)
    # A SHORT MESSAGE WITH ONE WORD OF ANOTHER LANGUAGE ("Manda o PDF, please") IS NOT A CHANGE OF
    # LANGUAGE: a change is followed at once on two words of evidence, and one word yields to what
    # the conversation was already speaking
    if found is not None and read(text, firm=True) is None and not (lean and leaning(text)):
        spoke = next((read(earlier) for earlier in before if read(earlier)), None)
        if spoke is not None and not (spoke == found or spoke.startswith(found)
                                      or found.startswith(spoke)):
            found = None
    if found is None:
        for earlier in before:
            found = read(earlier) or (leaning(earlier) if lean else None)
            if found:
                break
    if found is None:
        return None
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
