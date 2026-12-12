"""What a card waits for, read from the card, and the words the board says it in.

A card waits for the cards in its `depends_on`. A card written before dependencies were data —
card #53, whose criterion said "works once #47 and #48 are delivered" — declares none, and the queue
started it before them. A card with no `depends_on` is therefore also read for the cards its
acceptance criteria name (`#N`, `owner/repo#N`): the criterion says the card cannot be proven
without them. A card that declares its dependencies is read only by them, because what a person
wrote there is the decision and a criterion that mentions a card in passing is not.

Pure: nothing here reads a board. `activities._not_while_a_prerequisite_is_open` asks these, and
posts the sentences.
"""

from __future__ import annotations

import re

#: `#N` or `owner/repo#N`, not inside a longer word or a URL fragment (`https://x/y#5`, `C#7`).
_CARD_REF = re.compile(r"(?<![\w/&#.-])((?:[\w.-]+/[\w.-]+)?#\d+)\b(?!\.\d)")


def refs_in_criteria(criteria, *, own: str = "") -> list[str]:
    """The cards the criteria's texts name, in order of appearance, without repeats and without the
    card itself (`own`, in any spelling of its number)."""
    mine = str(own or "").strip().lstrip("#").lower()
    found: list[str] = []
    for text in criteria or ():
        for ref in _CARD_REF.findall(str(text or "")):
            if ref.lstrip("#").lower() == mine or ref in found:
                continue
            found.append(ref)
    return found


def waits_of(card) -> list[str]:
    """What `card` (a `Ticket`) waits for: its `depends_on`, else the cards its criteria name."""
    declared = [str(d) for d in (getattr(card, "depends_on", None) or []) if str(d).strip()]
    if declared:
        return declared
    return refs_in_criteria([getattr(c, "text", c) for c in getattr(card, "acceptance_criteria", [])
                             or []], own=getattr(card, "id", ""))


_SAID = {
    "waits": {
        "en": "This card waits for {cards} and starts by itself once {they} {are} delivered.",
        "pt-BR": "Este cartão espera por {cards} e começa sozinho quando todos estiverem "
                 "entregues.",
    },
    "waits_one": {
        "en": "This card waits for {cards} and starts by itself once {they} {are} delivered.",
        "pt-BR": "Este cartão espera por {cards} e começa sozinho quando ele estiver entregue.",
    },
    "closed": {
        "en": "This card was waiting for {card}, which was closed and not delivered. It does not "
              "wait for it any more and starts now. If {card} was needed, say so on this card.",
        "pt-BR": "Este cartão esperava pelo {card}, que foi fechado sem ser entregue. Ele não "
                 "espera mais por ele e começa agora. Se o {card} era necessário, diga aqui no "
                 "cartão.",
    },
    "missing": {
        "en": "This card was waiting for {card}, which was not found on the board. It does not "
              "wait for it and starts now. If {card} was needed, say so on this card.",
        "pt-BR": "Este cartão esperava pelo {card}, que não foi encontrado no quadro. Ele não "
                 "espera por ele e começa agora. Se o {card} era necessário, diga aqui no cartão.",
    },
}


def _lang(language) -> str:
    return "pt-BR" if str(language or "").lower().startswith("pt") else "en"


def _shown(ref) -> str:
    """A card as a person writes it: `#47`, or `owner/repo#47`."""
    text = str(ref).strip()
    return text if "#" in text else f"#{text}"


def said_waits(cards: list[str], *, language=None) -> str:
    """The sentence on a card that waits for `cards`."""
    lang = _lang(language)
    listed = ", ".join(_shown(c) for c in cards)
    many = len(cards) > 1
    if lang == "pt-BR":
        return _SAID["waits" if many else "waits_one"][lang].format(cards=listed)
    return _SAID["waits"][lang].format(cards=listed, they="they" if many else "it",
                                       are="are" if many else "is")


def said_dead(card: str, *, closed: bool, language=None) -> str:
    """The sentence on a card whose wait is on a card that will never be delivered."""
    shown = _shown(card)
    return _SAID["closed" if closed else "missing"][_lang(language)].format(card=shown)
