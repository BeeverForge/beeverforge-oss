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
  Tech Lead is asked about when an undecided card reaches the queue. It holds nothing;
- A WAIT WRITTEN IN WORDS THAT NAME NO CARD (`unread_of`: "card 3 — the list") is neither dropped
  nor guessed. Every reader says it could not be read (`cause`), and the card does not start on the
  rest: at its start the Tech Lead is shown the words and the cards they can mean (`can_mean`,
  `meant`), or the person who wrote them is asked.

Pure: nothing here reads a board. `activities._not_while_a_prerequisite_is_open` and the pre-flight
ask these, and post the sentences; the board, the product owner and the Tech Lead say the cause
(`cause`, `cause_of`).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from beeverforge.contracts.refs import (
    canonical_ref,
    is_card_ref,
    project_keys,
    read_entries,
    ref_label,
    ref_sort_key,
)
from beeverforge.util.bounded import BoundedDict
from beeverforge.util.cut import line_of

log = logging.getLogger("beeverforge.waits")
#: The class of the line that names a value of a card's `depends_on` which is not a card.
NOT_A_CARD = "BEEVERFORGE_WAITS_NOT_A_CARD"
#: How much of such a value the line quotes.
QUOTED_NOT_A_CARD = 40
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
#: The most cards a judge is shown for the waits that name none: a breakdown's cards and a range of
#: another's. What is left out is counted, and told to the judge.
CARDS_SHOWN = 40
#: How many of those waits a sentence quotes, and how much of each.
ENTRIES_QUOTED, ENTRY_QUOTED = 4, 160


def is_a_card(value: object) -> bool:
    """Whether `value`, as a card's `depends_on` holds it, names a card (`#12`, `# 12`, `12`,
    `CONT-412`, `acme/web#1`, `#acme/web#1`) — never a sentence. READ AS THE PICKUP READS IT
    (`canonical_ref`): a value it would match to a card is never dropped here, which would start
    the card beside the one it waits for."""
    return is_card_ref(value)


def _read(card) -> tuple[list[str], list[str]]:
    """`(the cards, the words that name none)` of what `card` waits for: its `depends_on`, and what
    its writer left in words (`Ticket.waits_unread`). A key is the card's own board's (`PROJ-31` on
    a card keyed `PROJ-…`), so words kept when it was not known are a card once it is."""
    keys = project_keys([getattr(card, "id", "")])
    cards, unread = read_entries(getattr(card, "depends_on", None) or (), keys)
    kept, still = read_entries(getattr(card, "waits_unread", None) or (), keys)
    have = {_key(c) for c in cards}
    return [*cards, *(c for c in kept if _key(c) not in have)], list(
        dict.fromkeys([*unread, *still]))


def waits_of(card) -> list[str]:
    """What `card` (a `Ticket`) waits for: the cards of its decision, never of its text.

    ONLY WHAT NAMES A CARD (`contracts.refs.card_named`). Words that name none hold nothing — the
    pickup finds no card by them — so no reader shows them as a card: they are `unread_of`'s, said
    in the log once by name, the card and the words cut short, and settled before it starts."""
    cards, unread = _read(card)
    where = f"{getattr(card, 'repo', '') or ''}{getattr(card, 'id', '') or ''}"
    for text in unread:
        if (where, text) not in _SAID_NOT_A_CARD:
            _SAID_NOT_A_CARD[(where, text)] = True
            cut = text if len(text) <= QUOTED_NOT_A_CARD else text[:QUOTED_NOT_A_CARD] + "…"
            log.warning("%s card=%s value=%r — what it waits for holds words that name no card: "
                        "they hold nothing, and which card they mean is asked before it starts",
                        NOT_A_CARD, where or "?", cut)
    return cards


def unread_of(card) -> list[str]:
    """What `card` waits for in words that name no card, as written — `[]` for a card whose every
    wait is a card, or that waits for nothing."""
    return _read(card)[1]


def by_a_person(card) -> bool:
    """Whether a PERSON decided what `card` waits for — by name, or by hand on the board with no
    name on it. The Tech Lead's decision and the product role's are the platform's own to settle; a
    person's is theirs, and nobody's on a card nobody decided for."""
    from beeverforge.contracts.ticket import PRODUCT_OWNER, TECH_LEAD

    decision = getattr(card, "waits_decided", None)
    return decision is not None and decision.by not in (TECH_LEAD, PRODUCT_OWNER)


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
                found[ref] = line_of(sentence, SENTENCE_LIMIT, "this sentence")
    return list(found.items())


@dataclass(frozen=True)
class Meant:
    """A card that words of a wait can mean: its reference, its title, and whether it is open (a
    delivered one is offered too: what the words mean may have been delivered since)."""

    ref: str
    title: str = ""
    open: bool = True


@dataclass(frozen=True)
class Unread:
    """The waits of one card that name no card (`unread_of`), and who says which card they mean: the
    Tech Lead, shown `cards` — or, when a person decided them (`theirs`), that person (`who`, ""
    when the card does not name them)."""

    entries: tuple[str, ...] = ()
    cards: tuple[Meant, ...] = ()
    #: how many more cards they could mean than were offered
    more: int = 0
    theirs: bool = False
    who: str = ""
    #: the cards the card waits for beside those words
    beside: tuple[str, ...] = ()
    #: why the board could not be read, so `cards` is not known to be empty
    board: str = ""

    def __bool__(self) -> bool:
        return bool(self.entries)

    def shown(self) -> list[str]:
        """Each card as a judge reads it: `#74 (open) Store the list`."""
        return [f"{c.ref} ({'open' if c.open else 'delivered'}) {' '.join(c.title.split())}".strip()
                for c in self.cards]


#: Two cards with a dash between them: every number from one to the other.
_RANGE = re.compile(r"#(\d{1,7})\s*[–—-]\s*#?(\d{1,7})\b")
_REQUIREMENTS = re.compile(r"\bREQ-0*(\d+)\b", re.IGNORECASE)


def can_mean(card, tickets) -> Unread:
    """THE CARDS `card`'S WORDS CAN MEAN, out of the board's `tickets` (`triage.Ticket`): the ones
    the words themselves number, a range included; the ones that execute the card's own requirement,
    as the breakdown that wrote it counts them; and the ones of a requirement the words name. A card
    it waits for already is one of them: the words may name it a second time. Never the card itself,
    one closed without delivery, nor one that waits for this card, which this card cannot wait for.
    Open cards first, at most `CARDS_SHOWN`.

    READ ONLY TO CHOOSE WHAT THE TECH LEAD IS ASKED, as `named_in` is: nothing here decides."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.lifecycle.ports import withdrawn
    from beeverforge.product.module import _executing
    from beeverforge.runtime.product_material import card_source

    beside, unread = _read(card)
    tickets = sorted(tickets or (), key=lambda t: ref_sort_key(t.number))
    by_ref = {_key(t.number): t for t in tickets}
    me, words = _key(canonical_ref(getattr(card, "id", ""))), " ".join(unread)
    home = me.rpartition("#")[0]             # a bare number is a card of the card's OWN repository
    said = {m.lower() for m in re.findall(r"[\w.-]+/[\w.-]+#\d+", words)} | {
        f"{home}#{n}" if home else n for n in [
            *re.findall(r"(?<![\w/&.-])#(\d+)", words),
            *(str(n) for low, high in _RANGE.findall(words) if int(high) - int(low) <= 200
              for n in range(int(low), int(high) + 1))]} | {
        m.lower() for key in project_keys([me])
        for m in re.findall(rf"\b{re.escape(key)}-\d+\b", words, re.IGNORECASE)}
    source = card_source(getattr(card, "raw", "") or "")
    said |= {_key(canonical_ref(w)) for w in beside}
    found = [by_ref[ref] for ref in sorted(said & set(by_ref), key=ref_sort_key)]
    if source is not None and source.requirement is not None:
        found += _executing(tickets, source.requirement, source.path)
    for number in dict.fromkeys(_REQUIREMENTS.findall(words)):
        found += _executing(tickets, int(number))

    declared: dict[str, list[str]] = {}

    def waits_on(ref: str) -> list[str]:
        if ref not in declared:
            other = by_ref[ref]
            try:
                declared[ref] = [_key(canonical_ref(w)) for w in _read(parse_ticket_body(
                    id=other.number, title="", body=other.body or "", repo=""))[0]]
            except Exception as exc:  # noqa: BLE001 — one malformed card never hides the others
                log.warning("BEEVERFORGE_WAITS_OTHER_UNREAD %s could not be read for what it waits "
                            "for (%s): it is offered as a card that waits for none", other.number,
                            str(exc)[:120])
                declared[ref] = []
        return declared[ref]

    def waits_for_me(ref: str) -> bool:
        seen, todo = set(), [ref]
        while todo:
            at = todo.pop()
            if at == me:
                return True
            if at not in seen and at in by_ref:
                seen.add(at)
                todo += waits_on(at)
        return False

    kept = [t for ref, t in {_key(t.number): t for t in found}.items()
            if ref != me and not withdrawn(t) and not waits_for_me(ref)]
    cards = sorted((Meant(ref_label(t.number), str(t.title or ""),
                          str(t.state or "open").lower() != "closed") for t in kept),
                   key=lambda c: not c.open)
    return Unread(entries=tuple(unread), cards=tuple(cards[:CARDS_SHOWN]),
                  more=max(0, len(cards) - CARDS_SHOWN), beside=tuple(beside))


#: A number said with the word before it ("card 2"): a place in a list, never a word of a title.
_PLACE = re.compile(r"\b\w+\s+\d+\b")


def _stems(text: str) -> set[str]:
    """The words of `text` that can name a card — four letters or more, without accents, case or
    a plural s — once the place a wait says ("card 2") is taken off."""
    import unicodedata

    flat = unicodedata.normalize("NFKD", _PLACE.sub(" ", text)).encode("ascii", "ignore").decode()
    return {w[:-1] if w.endswith("s") else w for w in re.findall(r"[a-z]{4,}", flat.lower())}


def the_cards_its_words_name(unread: Unread) -> list[Meant] | None:
    """THE CARDS THE WORDS OF A WAIT MEAN WHEN EACH WAIT MATCHES EXACTLY ONE CARD: out of the cards
    the words can mean (`can_mean`), the ones whose title holds every word of the wait that can name
    a card. `[card, ...]`, one per wait, only when every wait matches exactly one open card; None
    for words that name none, several, or no word at all — what is not certain is not settled, and
    the card is asked about as it was. A card delivered or closed is never the one."""
    if not unread.entries or unread.theirs or unread.board:
        return None
    found: list[Meant] = []
    for entry in unread.entries:
        wanted = _stems(entry)
        if not wanted:
            return None
        matches = [c for c in unread.cards if wanted <= _stems(c.title)]
        if len(matches) != 1 or not matches[0].open:
            return None
        found.append(matches[0])
    return list({c.ref: c for c in found}.values())


def meant(answers, unread: Unread) -> list[str] | None:
    """The cards the Tech Lead says the words of `unread` mean, from its `answers` — the sizer's
    `waits` entries of the shape `{"wait": N, "cards": [...]}`, N the wait's place, 1 the first.
    None when one of them has no answer, an empty one, or a card that was not offered: what cannot
    be said for every wait is not a decision, and no card is taken from outside what was shown."""
    shown = {_key(canonical_ref(c.ref)): c.ref for c in unread.cards}
    said = {a["wait"]: a for a in answers or () if isinstance(a, dict) and "wait" in a}
    out: list[str] = []
    for place in range(1, len(unread.entries) + 1):
        cards = [_key(canonical_ref(c)) for c in (said.get(place) or {}).get("cards") or ()]
        if not cards or any(c not in shown for c in cards):
            return None
        out += [shown[c] for c in cards]
    return list(dict.fromkeys(out))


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
    return waits, line_of(because, SENTENCE_LIMIT, "this reason")


# ── the words ───────────────────────────────────────────────────────────────────────────────────

_SAID = {
    "en": {
        "waits_one": "This card waits for {cards} and starts by itself once it is delivered.",
        "waits_many": "This card waits for {cards} and starts by itself once they are delivered.",
        "unqueued_one": "This card waits for {cards}. It is not in the queue, so it does not "
                        "start by itself: once that one is delivered, put it in the queue.",
        "unqueued_many": "This card waits for {cards}. It is not in the queue, so it does not "
                         "start by itself: once they are delivered, put it in the queue.",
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
        "delivered_one": "This card waits for {cards}, which is already delivered, so that wait "
                         "does not hold it.",
        "delivered_many": "This card waits for {cards}, which are already delivered, so those "
                          "waits do not hold it.",
        "unread_one": "One wait written on it names no card and could not be read: {entries}.",
        "unread_many": "Some waits written on it name no card and could not be read: {entries}.",
        "which_tech_lead": "The Tech Lead says which card is meant before this one starts.",
        "which_person": "{who} is asked which card is meant before this one starts.",
        "which_somebody": "A person is asked which card is meant before this one starts.",
        "unsettled": "The Tech Lead could not say yet which card this card waits for where it says "
                     "{entries}: it is not started and stays in the queue, and the decision is "
                     "tried again at the next poll.",
        "question_words": "{card} waits for {entries}, and that names no card of the board. Which "
                          "card is it? Tell the product owner every card it waits for, “{card} "
                          "waits for {example}” with the number in place of N, or “{card} does not "
                          "wait for any other card”, and it is written on the card.",
        "question_theirs": "{who} decided that {card} waits for {entries}, and that names no card "
                           "of the board. Which card is it? Tell the product owner every card it "
                           "waits for, “{card} waits for {example}” with the number in place of N, "
                           "or “{card} does not wait for any other card”, and it is written on the "
                           "card.",
        "undecided": "The Tech Lead could not decide yet whether this card waits for {cards}, "
                     "which its text names: it is not started and stays in the queue, and the "
                     "decision is tried again at the next poll.",
        "question": "Must {cards} be delivered before {card} can be done and proven? The card "
                    "names it in “{because}”. Tell the product owner “{card} waits for {first}” or "
                    "“{card} does not wait for {first}”, and it is written on the card. Without a "
                    "product owner on the project, write the answer in `depends_on` in the front "
                    "matter of {card}: {first}, or `none`.",
        "withdrawn": "This card waits for {card}, which was closed without being delivered. "
                     "{until}",
        "missing": "This card waits for {card}, which was not found on the board. {until}",
        "until": "It is not started, and keeps its place in the queue, until a product admin says "
                 "what to do: telling the product owner “{me} does not wait for {first}”, or which "
                 "card it waits for instead.",
        "merged": "This card waits for {card}, whose change is merged and not delivered yet: the "
                  "deploy its project declares has not been seen green. It starts by itself once "
                  "it is delivered.",
        "merged_since": "This card waits for {card}, whose change is merged since {at} and not "
                        "delivered yet: the deploy its project declares has not been seen green. "
                        "It starts by itself once it is delivered.",
        "merged_red": "This card waits for {card}, whose change is merged: its deploy did not go "
                      "green on {at}, and the Tech Lead is looking at it. This card starts "
                      "by itself once that one is delivered.",
        "merged_theirs": "This card waits for {card}, whose change is merged: its deploy did not "
                         "go green on {at}, and the people who run the factory have to look at it. "
                         "This card starts by itself once that one is delivered.",
        "unread": "This card waits for {card}, and whether that was delivered could not be read "
                  "for a while. {me} is not started until it can be, and it is asked again every "
                  "time the queue is looked at.",
        "part_dead": "This card waits on {card}, the part before it, which was closed without "
                     "being delivered, so it does not start, because it builds on that part "
                     "(remove {card} from `depends_on` in the front matter of this card if not "
                     "needed).",
        "waits_part": "This card waits for {card}, which was split into other cards. It starts by "
                      "itself once every one of them is delivered.",
        "a_part": "{part}, a part of {card}",
        "by_platform": "Settled by the platform, not by a person: {cards} is the only card that "
                       "carries the part “{title}”, so this card waits for it.",
        "could_be": "Cards it could be: {cards}.",
        "amended_filed": "The part “{title}”, which this card says it builds on and is not filed "
                         "yet, is filed as {cards}: its sentence says so now.",
        "amended_gone": "The part “{title}”, which this card says it builds on and is not filed "
                        "yet, is not waited for any more ({why}): its sentence is taken out.",
    },
    "pt-BR": {
        "waits_one": "Este cartão espera por {cards} e começa sozinho quando ele estiver "
                     "entregue.",
        "waits_many": "Este cartão espera por {cards} e começa sozinho quando todos estiverem "
                      "entregues.",
        "unqueued_one": "Este cartão espera por {cards}. Ele não está na fila, por isso não "
                        "começa sozinho: quando esse estiver entregue, coloque-o na fila.",
        "unqueued_many": "Este cartão espera por {cards}. Ele não está na fila, por isso não "
                         "começa sozinho: quando todos estiverem entregues, coloque-o na fila.",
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
        "delivered_one": "Este cartão espera por {cards}, que já foi entregue, então essa espera "
                         "não o segura.",
        "delivered_many": "Este cartão espera por {cards}, que já foram entregues, então essas "
                          "esperas não o seguram.",
        "unread_one": "Uma espera escrita nele não nomeia nenhum cartão e não pôde ser lida: "
                      "{entries}.",
        "unread_many": "Algumas esperas escritas nele não nomeiam nenhum cartão e não puderam ser "
                       "lidas: {entries}.",
        "which_tech_lead": "O Tech Lead diz de qual cartão se trata antes de este começar.",
        "which_person": "Perguntamos a {who} de qual cartão se trata antes de este começar.",
        "which_somebody": "Perguntamos a uma pessoa de qual cartão se trata antes de este "
                          "começar.",
        "unsettled": "O Tech Lead ainda não conseguiu dizer por qual cartão este espera onde está "
                     "escrito {entries}: ele não começa e fica na fila, e a decisão é tentada de "
                     "novo na próxima leitura da fila.",
        "question_words": "O {card} espera por {entries}, e isso não nomeia nenhum cartão do "
                          "quadro. Qual é o cartão? Diga ao PO todos os cartões pelos quais ele "
                          "espera, “o {card} espera por {example}” com o número no lugar do N, "
                          "ou “o {card} não espera por nenhum outro cartão”, e isso fica escrito "
                          "no cartão.",
        "question_theirs": "{who} decidiu que o {card} espera por {entries}, e isso não nomeia "
                           "nenhum cartão do quadro. Qual é o cartão? Diga ao PO todos os cartões "
                           "pelos quais ele espera, “o {card} espera por {example}” com o número "
                           "no lugar do N, ou “o {card} não espera por nenhum outro cartão”, e "
                           "isso fica escrito no cartão.",
        "undecided": "O Tech Lead ainda não conseguiu decidir se este cartão espera por {cards}, "
                     "que o texto dele cita: ele não começa e fica na fila, e a decisão é tentada "
                     "de novo na próxima leitura da fila.",
        "question": "{cards} precisa ser entregue antes de o {card} poder ser feito e provado? O "
                    "cartão cita isso em “{because}”. Diga ao PO “o {card} espera pelo {first}” ou "
                    "“o {card} não espera pelo {first}”, e isso fica escrito no cartão. Num "
                    "projeto sem PO, escreva a resposta em `depends_on`, no cabeçalho (front "
                    "matter) do {card}: {first}, ou `none`.",
        "withdrawn": "Este cartão espera por {card}, que foi fechado sem ser entregue. {until}",
        "missing": "Este cartão espera por {card}, que não foi encontrado no quadro. {until}",
        "until": "Ele não começa, e mantém seu lugar na fila, até um administrador do produto "
                 "dizer o que fazer: falar ao PO “o {me} não espera pelo {first}”, ou por qual "
                 "cartão ele espera no lugar.",
        "merged": "Este cartão espera por {card}, cuja mudança já foi integrada e ainda não foi "
                  "entregue: o deploy que o projeto declara ainda não foi visto com sucesso. Ele "
                  "começa sozinho quando ela for entregue.",
        "merged_since": "Este cartão espera por {card}, cuja mudança foi integrada em {at} e ainda "
                        "não foi entregue: o deploy que o projeto declara ainda não foi visto "
                        "com sucesso. Ele começa sozinho quando ela for entregue.",
        "merged_red": "Este cartão espera por {card}, cuja mudança foi integrada: o deploy dela "
                      "não ficou verde em {at}, e o Tech Lead está cuidando. Este cartão começa "
                      "sozinho quando ela for entregue.",
        "merged_theirs": "Este cartão espera por {card}, cuja mudança foi integrada: o deploy dela "
                         "não ficou verde em {at}, e quem opera a fábrica tem de olhar. Este "
                         "cartão começa sozinho quando ela for entregue.",
        "unread": "Este cartão espera por {card}, e há algum tempo não é possível ler se ele foi "
                  "entregue. O {me} não começa enquanto não for possível, e isso é verificado de "
                  "novo a cada leitura da fila.",
        "part_dead": "Este cartão espera pelo {card}, a parte anterior, que foi fechada sem ser "
                     "entregue, e por isso não começa, porque se apoia nessa parte (tire o {card} "
                     "de `depends_on`, no cabeçalho (front matter) deste cartão, se ele não for "
                     "necessário).",
        "waits_part": "Este cartão espera por {card}, que foi dividido em outros cartões. Ele "
                      "começa sozinho quando todos eles estiverem entregues.",
        "a_part": "{part}, uma parte do {card}",
        "by_platform": "Resolvido pela plataforma, não por uma pessoa: {cards} é o único cartão "
                       "que traz a parte “{title}”, então este cartão espera por ele.",
        "could_be": "Cartões que podem ser: {cards}.",
        "amended_filed": "A parte “{title}”, em que este cartão diz se apoiar e que ainda não "
                         "estava registrada, está registrada como {cards}: a frase dele diz isso "
                         "agora.",
        "amended_gone": "A parte “{title}”, em que este cartão diz se apoiar e que ainda não "
                        "estava registrada, já não é esperada ({why}): a frase dele foi "
                        "retirada.",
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


def _quoted(entries) -> str:
    """Words that name no card, as a sentence quotes them: a few, each cut, the rest counted."""
    shown = [e if len(e) <= ENTRY_QUOTED else e[:ENTRY_QUOTED].rstrip() + "…" for e in entries]
    rest = len(shown) - ENTRIES_QUOTED
    return ", ".join(f"“{e}”" for e in shown[:ENTRIES_QUOTED]) + (f" (+{rest})" if rest > 0 else "")


def _said_unread(decision, entries, words: dict[str, str]) -> str:
    """That waits of a card could not be read, and who says which cards they mean: the Tech Lead,
    unless a person decided them — `""` when there are none."""
    from beeverforge.contracts.ticket import PRODUCT_OWNER, TECH_LEAD

    if not entries:
        return ""
    by = None if decision is None else str(getattr(decision, "by", "") or "").strip()
    who = (words["which_tech_lead"] if by in (None, TECH_LEAD, PRODUCT_OWNER) else
           words["which_person"].format(who=by) if by else words["which_somebody"])
    said = words["unread_many" if len(entries) > 1 else "unread_one"]
    return f"{said.format(entries=_quoted(entries))} {who}"


def cause(decision, *, card: str, waits_for, named=(), language=None, about: str = "",
          unread=()) -> str:
    """WHY A CARD WAITS AS IT DOES, IN ONE OR TWO SENTENCES (#1025): who decided, when, from which
    sentence, and how a person changes it. `waits_for` is what it waits for (empty: nothing), and
    `named` the cards it was decided not to wait for. The "how" names `about`, the wait somebody
    asked about, else the first. `unread` are its waits that name no card (`unread_of`): said as
    waits that could not be read, so a card is never told as waiting for the rest alone."""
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
    if unread:
        said = f"{said} {_said_unread(decision, unread, words)}"
    first = about or next(iter([*(waits_for or ()), *(named or ())]), "")
    if not first:
        return said
    change = words["change_waits" if waits_for else "change_none"]
    return f"{said} {change.format(card=_shown(card), first=_shown(first))}"


def said_waits(cards: list[str], *, language=None, decision=None, card: str = "",
               unread=(), queued: bool = True) -> str:
    """The sentence on a card that waits for `cards` — and, when the card says who decided it
    (`decision`), the cause: who, when, from which sentence, and how to change it. `unread`: its
    waits that name no card, said beside them. `queued` False, a card left in the backlog: the
    pickup reads only the queue, so it is not told that it starts by itself."""
    words = _words(language)
    key = ("waits_" if queued else "unqueued_") + ("many" if len(cards) > 1 else "one")
    said = words[key].format(cards=_listed(cards))
    if decision is None:
        return f"{said} {_said_unread(None, unread, words)}".rstrip()
    return f"{said} {cause(decision, card=card, waits_for=cards, language=language, unread=unread)}"


def said_by_platform(cards: list[str], *, title: str, language=None) -> str:
    """The sentence on a card whose wait in words the platform wrote as `cards`: who did it, and
    why — they are the only cards that carry the part `title`."""
    return _words(language)["by_platform"].format(cards=_listed(cards), title=" ".join(
        str(title).split()))


def said_amended(title: str, cards: list[str], *, why: str = "", language=None) -> str:
    """Why a card's sentence about a part "not filed yet" was brought up to date, for the card's
    record: the part now has `cards`, or — with none — it is not waited for any more, `why`."""
    words = _words(language)
    said = " ".join(str(title).split())
    if cards:
        return words["amended_filed"].format(title=said, cards=_listed(cards))
    return words["amended_gone"].format(title=said, why=" ".join(str(why).split()))


def said_candidates(unread: Unread, *, language=None) -> str:
    """The cards the words of `unread` could mean, as a question names them — `""` for none."""
    if not unread.cards:
        return ""
    shown = [f"{c.ref} “{' '.join(c.title.split())[:80]}”" if c.title else c.ref
             for c in unread.cards[:ENTRIES_QUOTED + 1]]
    more = len(unread.cards) - len(shown)
    return _words(language)["could_be"].format(
        cards="; ".join(shown) + (f" (+{more})" if more > 0 else ""))


def said_delivered(cards: list[str], *, decision, card: str, language=None) -> str:
    """The sentence on a card whose words were settled as `cards`, every one delivered already."""
    said = _words(language)["delivered_many" if len(cards) > 1 else "delivered_one"]
    return (f"{said.format(cards=_listed(cards))} "
            f"{cause(decision, card=card, waits_for=cards, language=language)}")


def said_unsettled(unread: Unread, *, language=None) -> str:
    """The sentence, said once, on a card whose words the Tech Lead could not settle yet."""
    return _words(language)["unsettled"].format(entries=_quoted(unread.entries))


def which_card(unread: Unread, *, card: str, language=None) -> str:
    """The question a person is asked about words that name no card: the words, who wrote them when
    a person did, and what to say — with the cards it waits for beside them, which an answer that
    left them out would drop."""
    words = _words(language)
    asked = words["question_theirs" if unread.who else "question_words"].format(
        who=unread.who, card=_shown(card), entries=_quoted(unread.entries),
        example=_listed([*unread.beside, "#N"]))
    return f"{asked} {said_candidates(unread, language=language)}".rstrip()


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
                                               because=line_of(because, SENTENCE_LIMIT,
                                                                "this reason"))


def since_when(history) -> tuple[str, str]:
    """`(which sentence, the moment it names)` for a card merged and not delivered, from its record:
    since when it is merged, or when its deploy was said not to have gone green and who has it. Two
    empty words for a record that says neither. The moment and never a count of hours: the sentence
    is said once, and one that changed every hour would be said every hour."""
    from beeverforge.lifecycle import reading

    rows = tuple(getattr(history, "rows", ()) or ())
    if reading.held_by_its_deploy(history):
        red = next(r for r in reversed(rows) if r.event == "parked")
        return "merged_red" if reading.with_the_tech_lead(history) else "merged_theirs", red.ts
    merged = next((r for r in reversed(rows) if r.event == "merged"), None)
    return ("merged_since", merged.ts) if merged is not None and merged.ts else ("", "")


def said_blocked(verdict, waits_for: str, *, card: str, language=None,
                 since: tuple[str, str] = ("", "")) -> str:
    """The sentence on `card`, held by `waits_for`, a card that is not delivered and not merely open
    (`predecessors.Verdict`): the real reason, and what ends the wait — a delivery, or a person's
    word. It never says the card starts: nothing but those two starts it."""
    from beeverforge.runtime import predecessors

    words = _words(language)
    shown = first = _shown(waits_for)
    if verdict.part:
        shown = words["a_part"].format(part=_shown(verdict.part), card=first)
    if verdict.kind == predecessors.OPEN:
        return words["waits_part"].format(card=first)
    if verdict.kind == predecessors.MERGED and since[0]:
        at = since[1]
        return words[since[0]].format(card=shown, at=f"{at[:10]} {at[11:16]} UTC")
    return words[verdict.kind].format(card=shown, me=_shown(card),
                                      until=words["until"].format(me=_shown(card), first=first))


def said_part_dead(card: str, *, language=None) -> str:
    """The sentence on a split part held because the part before it was closed undelivered."""
    return _words(language)["part_dead"].format(card=_shown(card))


def cause_of(card, *, language=None, about: str = "") -> dict | None:
    """What the board shows beside a card's `waits_for` (#1025): who decided it, when, the sentence
    it relied on, and `said` — the cause as a person reads it, whose "how to change it" names
    `about` when one of its waits is the one asked about; None when nobody decided. `unread` are
    the waits that name no card, which `said` says could not be read — on a card nobody decided for
    too, whose cause is then that alone."""
    decision, unread = getattr(card, "waits_decided", None), unread_of(card)
    if decision is None:
        return None if not unread else {
            "by": "", "at": "", "because": "", "unread": unread,
            "said": _said_unread(None, unread, _words(language))}
    return {"by": decision.by, "at": decision.at, "because": decision.because, "unread": unread,
            "said": cause(decision, card=str(getattr(card, "id", "")), waits_for=waits_of(card),
                          language=language, about=about, unread=unread)}
