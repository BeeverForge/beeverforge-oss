"""What a card waits for — the card's own decision — and the words a wait is said in (#874, #1025).

WHAT A CARD WAITS FOR IS A DECISION, NEVER A MENTION (#1025). It used to be read from the card's
text when the card declared nothing: a criterion that said "the decision tables are NOT delivered
by this card; they belong to #146" held the card behind #146, a title that named "the #30 inbox"
showed the card waiting for #30, and nobody could say no, because nobody had decided anything. A
mention means many things — belongs to, see also, unlike, supersedes, a feature's nickname, another
tracker's number — in every language, and no pattern tells them apart. So:

- a card waits for its `depends_on` and for nothing else (`waits_of`), in every door;
- the card says whether that was decided (`Ticket.waits_decided`): not decided, decided nothing,
  decided these — written with who decided, when, and the sentence it relied on;
- what a card's text names (`named_in`) is read for ONE purpose: to choose which open cards the
  Tech Lead is asked about when an undecided card reaches the queue. It holds nothing.

Pure: nothing here reads a board. `activities._not_while_a_prerequisite_is_open` and the pre-flight
ask these, and post the sentences; the board, the product owner and the Tech Lead say the cause
(`cause`, `cause_of`).
"""

from __future__ import annotations

import logging
import re

from beeverforge.contracts.refs import REF_AS_WRITTEN, canonical_ref
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.waits")
#: The class of the line that names a value of a card's `depends_on` which is not a card.
NOT_A_CARD = "BEEVERFORGE_WAITS_NOT_A_CARD"
#: How much of such a value the line quotes.
QUOTED_NOT_A_CARD = 40
#: A card reference, once `canonical_ref` has read it: `12`, `CONT-412`, `acme/web#1`.
_A_CARD = re.compile(REF_AS_WRITTEN)
#: The values already said, so a board read every few seconds says each once.
_SAID_NOT_A_CARD: BoundedDict[tuple[str, str], bool] = BoundedDict(256)
#: `#N` or `owner/repo#N`, not inside a longer word or a URL fragment (`https://x/y#5`, `C#7`).
_CARD_REF = re.compile(r"(?<![\w/&#.-])((?:[\w.-]+/[\w.-]+)?#\d+)\b(?!\.\d)")
#: "card 31", "cartão 31": a card named by the word before its number.
_NAMED = re.compile(r"\b(?:card|cards|cartão|cartao|cartões|ticket|issue)\s+#?(\d{1,7})\b",
                    re.IGNORECASE)
#: What a card quotes as code names nothing: `see #44 in the code` is a line of the code.
_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)
#: Where one sentence of a card ends.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
#: The longest sentence a judge is shown or a comment quotes.
SENTENCE_LIMIT = 300


def is_a_card(value: object) -> bool:
    """Whether `value`, as a card's `depends_on` holds it, names a card (`#12`, `# 12`, `12`,
    `CONT-412`, `acme/web#1`, `#acme/web#1`) — never a sentence. READ AS THE PICKUP READS IT
    (`canonical_ref`): a value it would match to a card is never dropped here, which would start
    the card beside the one it waits for."""
    return bool(_A_CARD.fullmatch(canonical_ref(value)))


def waits_of(card) -> list[str]:
    """What `card` (a `Ticket`) waits for: its `depends_on` — a decision, never its text.

    ONLY WHAT NAMES A CARD. A value that is not a card reference (a sentence somebody wrote in the
    list) holds nothing — the pickup finds no card by it — so no reader shows it as a card: it is
    left out, and said once by name, the card and the value cut short, for whoever wrote it to
    correct the card."""
    out: list[str] = []
    for value in getattr(card, "depends_on", None) or []:
        text = str(value).strip()
        if not text:
            continue
        if is_a_card(text):
            out.append(str(value))
            continue
        where = f"{getattr(card, 'repo', '') or ''}{getattr(card, 'id', '') or ''}"
        if (where, text) not in _SAID_NOT_A_CARD:
            _SAID_NOT_A_CARD[(where, text)] = True
            cut = text if len(text) <= QUOTED_NOT_A_CARD else text[:QUOTED_NOT_A_CARD] + "…"
            log.warning("%s card=%s value=%r — its depends_on holds what is not a card "
                        "reference: it holds nothing and is shown as no wait; correct the card",
                        NOT_A_CARD, where or "?", cut)
    return out


def decided(card) -> bool:
    """Whether somebody decided what `card` waits for — nothing counts as an answer."""
    return getattr(card, "waits_decided", None) is not None


def _key(ref: object) -> str:
    return str(ref or "").strip().lstrip("#").lower()


def _texts(card) -> list[str]:
    """Every text of a card a person reads, in the order they read it."""
    return [str(getattr(card, "title", "") or ""), str(getattr(card, "objective", "") or ""),
            str(getattr(card, "context", "") or ""), str(getattr(card, "from_parent", "") or ""),
            *(str(x) for x in getattr(card, "in_scope", None) or []),
            *(str(getattr(c, "text", c)) for c in getattr(card, "acceptance_criteria", None)
              or []),
            *(str(x) for x in getattr(card, "out_of_scope", None) or [])]


def named_in(card, *, repo: str = "") -> list[tuple[str, str]]:
    """`(ref, the sentence that names it)` for every card `card`'s text names, in reading order,
    each once: `#N`, `card N`, `owner/repo#N` of the card's own repository (`repo`, else the card's)
    and, on a board that keys its cards (`PROJ-31`), a key of the same project. Never the card
    itself, never the card it was split from (the split closed it, and its own words name it),
    never a card of another repository, never a URL fragment, a word or a line of code.

    READ ONLY TO CHOOSE WHAT THE TECH LEAD IS ASKED (#1025): no door waits on what it finds."""
    from beeverforge.contracts.refs import split_parent_of

    own = _key(str(getattr(card, "id", "")).rpartition("#")[2])   # `#4`, `acme/web#4`, `PROJ-4`
    parent = _key(split_parent_of(getattr(card, "title", "")))
    here = (repo or str(getattr(card, "repo", "") or "")).strip().lower()
    jira = re.fullmatch(r"([A-Za-z][A-Za-z0-9]+)-\d+", str(getattr(card, "id", "") or "").strip())
    keyed = re.compile(rf"\b{re.escape(jira.group(1))}-\d+\b", re.IGNORECASE) if jira else None
    found: dict[str, str] = {}
    seen: set[str] = set()
    for text in _texts(card):
        for sentence in _SENTENCE_END.split(_CODE.sub(" ", text)):
            sentence = " ".join(sentence.split())
            refs = [*_CARD_REF.findall(sentence), *(f"#{n}" for n in _NAMED.findall(sentence)),
                    *(keyed.findall(sentence) if keyed else [])]
            for ref in refs:
                owner, hashed, number = ref.rpartition("#")
                if owner and here and owner.lower() != here:
                    continue        # another repository's card: another board's decision
                key = _key(number if hashed else ref)
                if key in (own, parent) or key in seen:
                    continue
                seen.add(key)
                found[ref] = sentence[:SENTENCE_LIMIT]
    return list(found.items())


def judged(answers, asked: list[tuple[str, str]]) -> tuple[list[str], str] | None:
    """What the Tech Lead decided about the cards it was `asked` about, from its `answers` — the
    sizer's `waits` entries, `{"card", "waits", "because"}` — as `(the cards it waits for, the
    sentence the decision relied on)`; None when an asked card has no answer, or one that says
    neither true nor false, because half an answer is not a decision."""
    said = {_key(a.get("card")): a for a in answers or ()
            if isinstance(a, dict) and isinstance(a.get("waits"), bool)}
    if not asked or any(_key(ref) not in said for ref, _ in asked):
        return None
    waits = [ref for ref, _ in asked if said[_key(ref)].get("waits") is True]
    relied = [str(said[_key(ref)].get("because") or "").strip() or sentence
              for ref, sentence in asked if not waits or ref in waits]
    because = " / ".join(dict.fromkeys(" ".join(r.split()) for r in relied if r.strip()))
    return waits, because[:SENTENCE_LIMIT]


# ── the words ───────────────────────────────────────────────────────────────────────────────────

_SAID = {
    "en": {
        "waits_one": "This card waits for {cards} and starts by itself once it is delivered.",
        "waits_many": "This card waits for {cards} and starts by itself once they are delivered.",
        "none_one": "This card waits for no other card: it names {cards}, which does not have to "
                    "be delivered first.",
        "none_many": "This card waits for no other card: it names {cards}, none of which has to "
                     "be delivered first.",
        "by_tech_lead": "The Tech Lead decided it",
        "by_product_owner": "The product owner decided it",
        "by_person": "{who} decided it",
        "by_nobody": "It is written on the card",
        "on": " on {date}",
        "from": ", from: “{because}”",
        "change_waits": "To change it, a product admin tells the product owner “{card} does not "
                        "wait for {first}” — or which cards it waits for. Without a product "
                        "owner on the project, take {first} out of `depends_on` in the front "
                        "matter of {card}, or write `none` there when it waits for no card.",
        "change_none": "To change it, a product admin tells the product owner “{card} waits for "
                       "{first}”. Without a product owner on the project, write the cards it "
                       "waits for in `depends_on` in the front matter of {card}.",
        "undecided": "The Tech Lead could not decide yet whether this card waits for {cards}, "
                     "which its text names: it is not started and stays in the queue, and the "
                     "decision is tried again at the next poll.",
        "question": "Must {cards} be delivered before {card} can be done and proven? The card "
                    "names it in “{because}”. Tell the product owner “{card} waits for {first}” or "
                    "“{card} does not wait for {first}”, and it is written on the card. Without a "
                    "product owner on the project, write the answer in `depends_on` in the front "
                    "matter of {card}: {first}, or `none`.",
        "closed": "This card was waiting for {card}, which was closed and not delivered. It does "
                  "not wait for it any more and starts now. If {card} was needed, say so on this "
                  "card.",
        "missing": "This card was waiting for {card}, which was not found on the board. It does "
                   "not wait for it and starts now. If {card} was needed, say so on this card.",
        "part_dead": "This card waits on {card}, the part before it, which was closed without "
                     "being delivered, so it does not start, because it builds on that part "
                     "(remove {card} from `depends_on` in the front matter of this card if not "
                     "needed).",
    },
    "pt-BR": {
        "waits_one": "Este cartão espera por {cards} e começa sozinho quando ele estiver "
                     "entregue.",
        "waits_many": "Este cartão espera por {cards} e começa sozinho quando todos estiverem "
                      "entregues.",
        "none_one": "Este cartão não espera por nenhum outro: ele cita {cards}, que não precisa "
                    "ser entregue antes.",
        "none_many": "Este cartão não espera por nenhum outro: ele cita {cards}, e nenhum deles "
                     "precisa ser entregue antes.",
        "by_tech_lead": "O Tech Lead decidiu isso",
        "by_product_owner": "O PO decidiu isso",
        "by_person": "{who} decidiu isso",
        "by_nobody": "Isso está escrito no cartão",
        "on": " em {date}",
        "from": ", a partir de: “{because}”",
        "change_waits": "Para mudar, um administrador do produto diz ao PO “o {card} não espera "
                        "pelo {first}” — ou por quais cartões ele espera. Num projeto sem PO, "
                        "tire {first} de `depends_on`, no cabeçalho (front matter) do {card}, ou "
                        "escreva `none` quando ele não espera por nenhum cartão.",
        "change_none": "Para mudar, um administrador do produto diz ao PO “o {card} espera pelo "
                       "{first}”. Num projeto sem PO, escreva os cartões pelos quais ele espera em "
                       "`depends_on`, no cabeçalho (front matter) do {card}.",
        "undecided": "O Tech Lead ainda não conseguiu decidir se este cartão espera por {cards}, "
                     "que o texto dele cita: ele não começa e fica na fila, e a decisão é tentada "
                     "de novo na próxima leitura da fila.",
        "question": "{cards} precisa ser entregue antes de o {card} poder ser feito e provado? O "
                    "cartão cita isso em “{because}”. Diga ao PO “o {card} espera pelo {first}” ou "
                    "“o {card} não espera pelo {first}”, e isso fica escrito no cartão. Num "
                    "projeto sem PO, escreva a resposta em `depends_on`, no cabeçalho (front "
                    "matter) do {card}: {first}, ou `none`.",
        "closed": "Este cartão esperava pelo {card}, que foi fechado sem ser entregue. Ele não "
                  "espera mais por ele e começa agora. Se o {card} era necessário, diga aqui no "
                  "cartão.",
        "missing": "Este cartão esperava pelo {card}, que não foi encontrado no quadro. Ele não "
                   "espera por ele e começa agora. Se o {card} era necessário, diga aqui no "
                   "cartão.",
        "part_dead": "Este cartão espera pelo {card}, a parte anterior, que foi fechada sem ser "
                     "entregue, e por isso não começa, porque se apoia nessa parte (tire o {card} "
                     "de `depends_on`, no cabeçalho (front matter) deste cartão, se ele não for "
                     "necessário).",
    },
}


def _words(language) -> dict[str, str]:
    """The table for `language` — the product voice's choice, so Portugal reads its own."""
    from beeverforge.product.voice import _pick

    return _pick(_SAID, language)


def _shown(ref) -> str:
    """A card as a person writes it: `#47`, `owner/repo#47`, `PROJ-31`."""
    text = str(ref).strip()
    return text if "#" in text or re.fullmatch(r"[A-Za-z][A-Za-z0-9]*-\d+", text) else f"#{text}"


def _listed(cards) -> str:
    return ", ".join(_shown(c) for c in cards)


def cause(decision, *, card: str, waits_for, named=(), language=None, about: str = "") -> str:
    """WHY A CARD WAITS AS IT DOES, IN ONE OR TWO SENTENCES (#1025): who decided, when, from which
    sentence, and how a person changes it. `waits_for` is what it waits for (empty: nothing), and
    `named` the cards it was decided not to wait for. The "how" names `about`, the wait somebody
    asked about, else the first."""
    from beeverforge.contracts.ticket import PRODUCT_OWNER, TECH_LEAD

    words = _words(language)
    by = str(getattr(decision, "by", "") or "").strip()
    head = (words["by_tech_lead"] if by == TECH_LEAD else
            words["by_product_owner"] if by == PRODUCT_OWNER else
            words["by_person"].format(who=by) if by else words["by_nobody"])
    when = str(getattr(decision, "at", "") or "")[:10]
    because = " ".join(str(getattr(decision, "because", "") or "").split())
    said = head + (words["on"].format(date=when) if when else "") + (
        words["from"].format(because=because) if because else "") + "."
    first = about or next(iter([*(waits_for or ()), *(named or ())]), "")
    if not first:
        return said
    change = words["change_waits" if waits_for else "change_none"]
    return f"{said} {change.format(card=_shown(card), first=_shown(first))}"


def said_waits(cards: list[str], *, language=None, decision=None, card: str = "") -> str:
    """The sentence on a card that waits for `cards` — and, when the card says who decided it
    (`decision`), the cause: who, when, from which sentence, and how to change it."""
    words = _words(language)
    said = words["waits_many" if len(cards) > 1 else "waits_one"].format(cards=_listed(cards))
    if decision is None:
        return said
    return f"{said} {cause(decision, card=card, waits_for=cards, language=language)}"


def said_no_wait(named: list[tuple[str, str]], *, decision, card: str, language=None) -> str:
    """The sentence on a card decided to wait for none of the cards its text `named`."""
    refs = [ref for ref, _ in named]
    words = _words(language)
    said = words["none_many" if len(refs) > 1 else "none_one"].format(cards=_listed(refs))
    return f"{said} {cause(decision, card=card, waits_for=[], named=refs, language=language)}"


def said_undecided(named: list[tuple[str, str]], *, language=None) -> str:
    """The sentence, said once, on a card whose wait the Tech Lead could not decide yet."""
    return _words(language)["undecided"].format(cards=_listed(ref for ref, _ in named))


def asked_of_a_person(named: list[tuple[str, str]], *, card: str, language=None) -> str:
    """The question a person is asked when the Tech Lead could not decide what `card` waits for:
    the cards, the sentence that names them, and the words that decide it."""
    refs = [ref for ref, _ in named]
    because = " / ".join(dict.fromkeys(sentence for _, sentence in named if sentence))
    return _words(language)["question"].format(cards=_listed(refs), card=_shown(card),
                                               first=_shown(refs[0]) if refs else "",
                                               because=because[:SENTENCE_LIMIT])


def said_dead(card: str, *, closed: bool, language=None) -> str:
    """The sentence on a card whose wait is on a card that will never be delivered."""
    return _words(language)["closed" if closed else "missing"].format(card=_shown(card))


def said_part_dead(card: str, *, language=None) -> str:
    """The sentence on a split part held because the part before it was closed undelivered."""
    return _words(language)["part_dead"].format(card=_shown(card))


def cause_of(card, *, language=None, about: str = "") -> dict | None:
    """What the board shows beside a card's `waits_for` (#1025): who decided it, when, the sentence
    it relied on, and `said` — the cause as a person reads it, whose "how to change it" names
    `about` when one of its waits is the one asked about; None when nobody decided."""
    decision = getattr(card, "waits_decided", None)
    if decision is None:
        return None
    return {"by": decision.by, "at": decision.at, "because": decision.because,
            "said": cause(decision, card=str(getattr(card, "id", "")), waits_for=waits_of(card),
                          language=language, about=about)}
