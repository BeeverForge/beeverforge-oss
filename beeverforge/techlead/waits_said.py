"""What a person said in a comment about the cards another card WAITS FOR.

A card is held for refinement because its "waits for" names no card. A product admin writes on it
"it waits for #7", or that it waits for no card: that is the decision the product owner writes when
asked in a chat, and it is the same decision here. READ BY RULE, NEVER BY GUESS: only an explicit
"#N" (or a list of them), or an explicit "no card", is a decision. A question, a condition, a
negated card and the words of another card are none.
"""

from __future__ import annotations

import re

_CARD = r"#\d{1,7}"
_AND = r"(?:\s*[,;&]\s*|\s+(?:and|e)\s+)(?:(?:for|on|pel[oa]s?|por)\s+)?"
_LIST = rf"{_CARD}(?:{_AND}{_CARD})*"
_NONE = (r"(?:no\s+(?:other\s+)?card|nothing|none|nenhum(?:a)?(?:\s+(?:outro\s+)?cart[ãa]o)?|"
         r"nada|ningu[ée]m)")
_WAITS = re.compile(
    rf"(?P<subject>{_CARD})?\s*(?P<no>(?:does\s*n[o']t|doesn't|n[ãa]o)\s+)?"
    rf"(?:waits?\s+(?:for|on)|esperam?\s+(?:pel[oa]s?|por)|aguardam?\s+(?:pel[oa]s?|por))\s+"
    rf"(?P<what>{_LIST}|{_NONE})\b", re.IGNORECASE)
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")
#: A sentence that sets a condition says nothing about what is.
_CONDITIONAL = re.compile(r"^\W*(?:if|se|caso|unless)\b", re.IGNORECASE)


def read(body: str, card: str) -> list[str] | None:
    """The cards `card` waits for, as the comment `body` says it: `["#7"]`, `[]` for "it waits for
    no card", None for a comment that says neither. A sentence that asks, sets a condition, says
    another card's waits, negates a card or names the card itself is not a decision; two sentences
    that say different things are none."""
    me = str(card).lstrip("#")
    said: list[list[str]] = []
    for sentence in _SENTENCES.split(str(body or "")):
        text = sentence.strip()
        if not text or text.rstrip(" \t*_\"'”»)").endswith("?") or _CONDITIONAL.search(text):
            continue
        found = _WAITS.search(text)
        if found is None:
            continue
        subject = (found["subject"] or "").lstrip("#")
        if subject and subject != me:
            continue
        what = found["what"]
        refs = re.findall(_CARD, what)
        if not refs:
            said.append([])
        elif found["no"] or me in {r.lstrip("#") for r in refs}:
            continue
        else:
            said.append(list(dict.fromkeys(refs)))
    if not said or any(s != said[0] for s in said):
        return None
    return said[0]
