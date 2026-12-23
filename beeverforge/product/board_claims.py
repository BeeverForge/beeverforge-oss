"""What a reply says of a card's place and state is what the board read for this turn says.

SEEN ON A TEST PRODUCT, in one evening. The product owner said where a queued card was from a
conversation earlier that day; said it could not confirm whether a card had started; offered to put
a card first when it was already first; gave the queue's order from another conversation two
minutes stale; answered "nothing waits for your approval" over a board that listed eighteen cards
ready and not approved; and wrote "at the end of the queue, after #71" when #71 had left the queue.
Every one of those facts was in front of it, in `board.md`, read for that message. What it said came
from somewhere else: an earlier message, or what another conversation said. And only one claim
about cards was checked before a reply went out: that a card was written.

TWO HALVES, BOTH NEEDED, because either alone fails. The role is told that what a conversation said
of a card's place or state was so WHEN it was said, and that the board read for this message is
what is so now (`PAST_RULE`, beside the board in its prompt). A model told so still repeats a
sentence it read a minute ago, so what it says anyway is held against that same reading before the
person reads it (`against`): a sentence that places a card in the queue, says a card is in it or
not, gives the queue as a list of cards (`_queue_listed`), offers to put a card first, says it
cannot tell whether a card started, or says nothing awaits approval, where the board says
otherwise. The role then writes the reply again with the board's
facts in front of it, once, and a second reply that says it again has that sentence replaced by the
platform's, which is the board's (`known.Against`, `engine._from_the_record`).

READ ONLY WHERE THE BOARD SETTLES IT. No board read for the turn, a queue whose order could not be
read, or a backlog nobody could check: nothing is held against what is not known. A card the
reply's own acts put in the queue is the proposal's, not a claim about now — until the proposal is
staged: what the reply says of it is then held against what was staged (`as_staged`), and a
sentence that puts in the queue a card the proposal does not take, or gives it a place the proposal
does not give, is left out under the platform's own sentence about that card. Each recogniser is
narrow, and a misreading costs one more asking of the role, never a wrong sentence: what the
platform writes is what the board says.

AND WHAT A PERSON ASKS ABOUT THE BOARD, THE PLATFORM SAYS ITSELF (`facts`). Asked what still needed
their approval, the product owner listed a requirement's open questions and none of the cards ready
and waiting for that approval; nothing above caught it, because the reply said nothing false — it
left the cards out. Recognising every way a reply can leave a fact out is a race against the next
phrasing. So a person's QUESTION about what awaits their approval, the queue, or where a card is or
whether it started — read narrowly, in either language — has the board's facts said under the
reply in the platform's own sentences, as the queue's own reply says the queue after a write. The
question is read, not the reply: the guarantee holds whatever the reply wrote.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from beeverforge.contracts.refs import canonical_ref

#: What the role is told beside the board: the conversation is the past, the board is now.
PAST_RULE = (
    "WHAT A CARD IS NOW — its column, its place in the queue, whether it started, and what awaits "
    "approval — is what this reading says. What this conversation, or another one, said of a "
    "card's place or state was so WHEN it was said: never repeat it as now, read it here.")

#: A card as a sentence names one: `#12`, `acme/web#1`, `CONT-412`. A bare number is not a card.
_CARD = re.compile(r"(?<![\w/#])(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#\d{1,12}|#\d{1,12}"
                   r"|[A-Z][A-Z0-9_]*-\d{1,12})")
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")

_APPROVAL = re.compile(r"\bapprov|\baprova", re.IGNORECASE)

# ── what a PERSON asks: read narrowly, and only in a question ──
#: A sentence that asks, when it does not end with "?": how it opens.
_ASKS_OPENS = re.compile(
    r"^\W*(?:what|what's|which|where|where's|when|is|are|has|have|did|does|do|was|were|any|"
    r"anything|o que|qual|quais|onde|quando|há|existe|existem|tem|temos|já|algum|alguma)\b",
    re.IGNORECASE)
#: …about what awaits the person's approval: what is left, pending, waiting — never a request to
#: approve one card ("can you approve #12?").
_ASKS_APPROVAL = re.compile(
    r"\b(?:what|what's|which|any|anything|something|left|pending|waits?|waiting|awaits?|"
    r"awaiting|needs?|o que|quais|qual|algo|alguma coisa|algum|falta\w*|pendente\w*|precis\w*|"
    r"espera\w*|aguard\w*|há|tem)\b", re.IGNORECASE)
#: …about the queue, or what starts next.
_ASKS_QUEUE = re.compile(
    r"\b(?:queue|fila)\b|\bstarts? next\b|\bnext to start\b|\bwhat(?:'s| is| comes)? next\b|"
    r"\bpróxim[oa]s? a (?:começar|arrancar|entrar)\b|\b(?:começa|arranca|entra|vem) a seguir\b",
    re.IGNORECASE)
#: …about where a card is.
_ASKS_PLACE = re.compile(r"\b(?:where|place|position|onde|lugar|posição)\b", re.IGNORECASE)
#: …about whether a card started, or what it is now.
_ASKS_STATE = re.compile(
    r"\b(?:start|starts|started|began|begun|running|status|state|progress|merged|delivered|"
    r"começ\w*|arranc\w*|inici\w*|estado|situação|andamento|em curso|a correr|entregue|"
    r"integrad\w*|em que ponto|ponto de situação|ponto da situação)\b", re.IGNORECASE)

#: …about what happened on a card: its story, from its record.
_ASKS_STORY = re.compile(
    r"\b(?:happen\w*|story|history|timeline|went on|aconteceu|aconteceram|passou|passaram|história|"
    r"histórico|historial|cronologia)\b|"
    # …and WHY ITS DEPLOY (OR ANYTHING ON IT) FAILED, which the card's record answers
    r"\bwhy\b[^?.!]*\b(?:fail\w*|broke|red)\b|"
    r"\bpor\s*qu[eê]\b[^?.!]*\b(?:falh\w*|quebr\w*|vermelh\w*)\b", re.IGNORECASE)


def _key(ref: object) -> str:
    return canonical_ref(ref).upper()


@dataclass
class Board:
    """The board as read for this turn, as far as it settles a card's place and state: `None`
    for what could not be read, which then settles nothing."""

    #: the queue, in the order it starts, each card with its number or `None`
    queue: list[tuple[str, int | None]] | None = None
    #: why a queued card has no number: what it waits for, a label, a start door
    held: dict[str, str] = field(default_factory=dict)
    unread_places: set[str] = field(default_factory=set)
    columns: dict[str, str] = field(default_factory=dict)
    stages: dict[str, str] = field(default_factory=dict)
    #: what each card the factory has taken is now, by its kind (`card_state`)
    kinds: dict[str, str] = field(default_factory=dict)
    #: who merged a card by hand, by display name, for the cards whose record says one
    merged_by: dict[str, str] = field(default_factory=dict)
    #: the backlog cards ready and not approved
    awaiting: list[str] | None = None


def read(module) -> Board | None:
    """The board this turn's files were written from (`module._product_model`), or None when there
    is none: a module without a read model, or one whose board was not read."""
    model = vars(module).get("_product_model") if hasattr(module, "__dict__") else None
    if model is None:
        return None
    board, seen = Board(), False
    for name, history in (getattr(model, "history", None) or {}).items():
        read_ = (history or {}).get("board") or {}
        if not read_.get("board") or read_.get("cards") is None:
            continue
        seen = True
        stage_of = read_.get("stage_of") or {}
        for card in read_.get("cards") or []:
            ref = _key(card.get("ref"))
            board.columns[ref] = str(card.get("column") or "")
            board.stages[ref] = str(stage_of.get(card.get("column") or "", "") or "")
            if card.get("state") == "closed":
                board.kinds[ref] = "closed"
        queue = read_.get("queue")
        if queue is not None:
            board.queue = (board.queue or []) + [
                (_key(c.get("ref")), c.get("position")) for c in queue if not c.get("unread")]
            board.unread_places |= {_key(c.get("ref")) for c in queue if c.get("unread")}
            for c in queue:
                why = _held_why(c)
                if why:
                    board.held[_key(c.get("ref"))] = why
        standing = read_.get("standing")
        if standing is not None:
            board.awaiting = (board.awaiting or []) + [_key(c.get("ref"))
                                                       for c in standing.get("ready") or []]
        for ref, state in (((getattr(model, "now", None) or {}).get(name) or {})
                           .get("states") or {}).items():
            kind = str((state or {}).get("kind") or "")
            if kind:
                board.kinds[_key(ref)] = kind
    return board if seen else None


def _held_why(card: dict) -> str:
    if card.get("position"):
        return ""
    turned = str(card.get("turned_away") or "")
    if turned:
        # WHAT IT WAS SAID FROM travels with it: said again in the person's language (`_why`)
        from beeverforge.runtime import startable

        return startable.Turned.of(card.get("turned_why") or ()) if card.get("turned_why") \
            else startable.Turned([startable.Why("", turned)])
    if card.get("held_by"):
        return "waits:" + ", ".join(str(r) for r in card["held_by"])
    if card.get("needs_label"):
        return "label:" + ", ".join(str(r) for r in card["needs_label"])
    return ""


# ── the sentences ──────────────────────────────────────────────────────────────────────────────

def _asks(sentence: str) -> bool:
    return sentence.rstrip(" \t*_\"'”»)").endswith("?")


def _cards_in(sentence: str) -> list[tuple[int, str]]:
    out = []
    for m in _CARD.finditer(sentence):
        ref = _key(m.group(0))
        if re.fullmatch(r"REQ-\d+", ref) or re.fullmatch(r"[A-Z]+-0\d*", ref):
            continue
        out.append((m.start(), ref))
    return out


# ── what a person asks about the board, said in the board's words ─────────────────────────────

@dataclass
class Asked:
    """What a person's message asks of the board: the queue, what awaits their approval, and the
    cards whose place (`places`) or state (`states`) it asks."""

    queue: bool = False
    approval: bool = False
    places: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    #: the cards whose story — what happened on them, from their record — it asks
    story: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.queue or self.approval or self.places or self.states)


def asked(text: str) -> Asked:
    """What `text` — a PERSON'S message — asks of the board, read narrowly: only a sentence that
    asks (a "?", or how it opens), never one that asks to put a card in the queue
    (`queueing.asked_to_queue`), and only about the queue, what awaits approval, or where a named
    card is and whether it started."""
    from beeverforge.product.queueing import asked_to_queue

    out = Asked()
    for sentence in _SENTENCES.split(str(text or "")):
        if not sentence.strip() or not (_asks(sentence) or _ASKS_OPENS.search(sentence)) \
                or asked_to_queue(sentence):
            continue
        if _APPROVAL.search(sentence) and _ASKS_APPROVAL.search(sentence):
            out.approval = True
        queue = bool(_ASKS_QUEUE.search(sentence))
        out.queue = out.queue or queue
        cards = [ref for _pos, ref in _cards_in(sentence)]
        if _ASKS_STORY.search(sentence):
            out.story += cards
        if _ASKS_STATE.search(sentence):
            out.states += cards
        elif queue or _ASKS_PLACE.search(sentence):
            out.places += cards
    return out


#: A SENTENCE THAT SAYS A CHANGE IS MERGED, and the words that make it a statement of the board's
#: own and not a claim about something else (a negation, a question, another card).
_MERGE_SAID = re.compile(r"\b(?:merged|merge[sd]?|integrad[oa]s?|mergead[oa]s?|mesclad[oa]s?|"
                         r"incorporad[oa]s?)\b", re.IGNORECASE)
_NOT_YET = re.compile(r"\b(?:not|never|isn't|wasn't|hasn't|n[ãa]o|nunca)\b",
                      re.IGNORECASE)


def without_the_merge(text: str) -> str:
    """`text` without the sentences that say a change is merged: THE PLATFORM STATES THE MERGE
    (once, with the column and who), so the reply's own sentence about it would say it twice.
    Chosen over dropping the platform's line when the reply "already says it": the reply never
    names the column or the person, so that line must stay, and a test of whether the reply
    'says the same' is a guess; here the platform's line is the one statement, whatever the model
    wrote. A sentence that asks, denies or says the merge has not happened is kept, and so is one
    that names another card."""
    kept: list[str] = []
    for line in str(text or "").split("\n"):
        sentences = re.split(r"(?<=[.!])\s+", line)
        keep = [s for s in sentences
                if not (_MERGE_SAID.search(s) and "?" not in s and not _NOT_YET.search(s)
                        and len(set(re.findall(r"#\d+", s))) <= 1)]
        kept.append(" ".join(keep))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


# ── what the reply over a staged queue proposal says it does ──────────────────────────────────


__all__ = ["PAST_RULE", "Asked", "Board", "asked", "read"]
