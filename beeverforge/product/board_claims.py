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

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from beeverforge.contracts.refs import canonical_ref, ref_label, refs_written

log = logging.getLogger("beeverforge.product.board_claims")

#: What the role is told beside the board: the conversation is the past, the board is now.
PAST_RULE = (
    "WHAT A CARD IS NOW — its column, its place in the queue, whether it started, and what awaits "
    "approval — is what this reading says. What this conversation, or another one, said of a "
    "card's place or state was so WHEN it was said: never repeat it as now, read it here.")

#: A card as a sentence names one: `#12`, `acme/web#1`, `CONT-412`. A bare number is not a card.
_CARD = re.compile(r"(?<![\w/#])(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#\d{1,12}|#\d{1,12}"
                   r"|[A-Z][A-Z0-9_]*-\d{1,12})")
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")
#: A sentence about the queue at all — without one, "#12 is the first card of the list" is not.
_QUEUE_WORDS = re.compile(r"\b(?:queue|fila|start|starts|started|next|começ\w*|arranc\w*|"
                          r"próxim\w*)\b", re.IGNORECASE)
_NEGATED = re.compile(r"\b(?:not|no longer|isn't|aren't|never|não|já não|deixou de|nunca)\b|"
                      r"n't\b", re.IGNORECASE)

#: "#12 is first", "#12 starts next", "o #12 está em primeiro lugar na fila", "é o próximo".
_FIRST = re.compile(
    r"\b(?:is|stays|remains|sits|comes)\s+(?:already\s+|still\s+)?(?:first|next|the next|"
    r"number one|at the (?:top|front|head))\b|\bfirst in (?:the |your )?queue\b|"
    r"\b(?:at|on) the (?:top|front|head) of the queue\b|\bstarts? next\b|\bnext to start\b|"
    r"\b(?:está|fica|continua|segue|é|vem)\s+(?:já\s+|ainda\s+)?(?:em\s+)?(?:primeiro|o primeiro|"
    r"1\.?º|o próximo|a seguir)\b|\bprimeir[oa] (?:lugar )?(?:da|na) fila\b|"
    r"\b(?:no topo|à cabeça|à frente|na frente) da fila\b|"
    r"\bpróximo a (?:começar|arrancar|entrar)\b", re.IGNORECASE)
_ORDINALS = {"second": 2, "third": 3, "fourth": 4, "fifth": 5, "segundo": 2, "segunda": 2,
             "terceiro": 3, "terceira": 3, "quarto": 4, "quarta": 4, "quinto": 5, "quinta": 5}
#: "#12 is No. 3 in the queue", "third in the queue", "o #12 está em 3.º lugar", "é o terceiro".
_NUMBER = re.compile(
    r"\b(?:no\.|number|position|place|n\.?º|número|posição|lugar)\s*(?P<n>\d{1,3})\b|"
    r"\b(?P<nth>\d{1,3})(?:st|nd|rd|th|\.?º|\.?ª)\s*(?:in|lugar|da|na|place|position)\b|"
    r"\b(?P<word>second|third|fourth|fifth|segund[oa]|terceir[oa]|quart[oa]|quint[oa])\b"
    r"(?=\s+(?:in (?:the |your )?queue|lugar|da fila|na fila|a (?:começar|arrancar)|to start))",
    re.IGNORECASE)
#: "#12 is in the queue", "o #12 já está na fila".
_IN = re.compile(
    r"\b(?:is|are|stays|remains|sits)\s+(?:already\s+|still\s+)?in (?:the |your )?queue\b|"
    r"\b(?:está|estão|fica|continua|segue)\s+(?:já\s+|ainda\s+)?na fila\b|\bjá entrou na fila\b",
    re.IGNORECASE)
#: "#12 is not in the queue", "o #12 saiu da fila".
_OUT = re.compile(
    r"\b(?:is|are)\s*(?:not|n't|no longer)\s+in (?:the |your )?queue\b|\b(?:left|is out of) the "
    r"queue\b|\b(?:não|já não) (?:está|estão|entrou) na fila\b|\bsaiu da fila\b|\bfora da fila\b",
    re.IGNORECASE)
#: "#26 is still in the backlog", "o #26 continua em Backlog": a card said to be in a column, read
#: as the stage the column's word names (`_STAGE_WORDS`).
_IN_COLUMN = re.compile(
    r"\b(?:is|are|stays|remains|sits)\s+(?:already\s+|still\s+)?(?:in|on)\s+(?:the |your )?"
    r"(?P<en>backlog|to-?do|todo|progress|review)\b|"
    r"\b(?:está|estão|continua|continuam|segue|seguem|fica|ficam|permanece|permanecem)\s+"
    r"(?:já\s+|ainda\s+)?(?:em|no|na)\s+(?P<pt>backlog|to-?do|andamento|revisão)\b",
    re.IGNORECASE)
#: the stages (`adapters.board.columns`) each column's word may name
_STAGE_WORDS = {"backlog": ("backlog",), "todo": ("todo",), "to-do": ("todo",),
                "progress": ("in_progress",), "andamento": ("in_progress",),
                "review": ("in_review", "needs_review"), "revisão": ("in_review", "needs_review")}
#: "#26 hasn't started yet", "o #26 ainda não começou", "#26 is still open": a card said to be open.
_STILL_OPEN = re.compile(
    r"\bhas(?:n't| not)\s+(?:started|begun|been started)\b|\bnot started yet\b|"
    r"\b(?:is|stays|remains) still open\b|\bainda não (?:começou|arrancou|foi iniciad[oa])\b|"
    r"\b(?:continua|segue|ainda está) (?:aberto|em aberto)\b", re.IGNORECASE)
#: "after #71", "depois do #71", "a seguir ao #71", "antes do #71" — in a sentence about the queue.
_NEXT_TO = re.compile(
    r"\b(?:after|before|behind|ahead of|depois d[oa]s?|antes d[oa]s?|a seguir a[os]?|após o?)\s+"
    r"(?:o |a |card |cartão )?(?P<card>#\d{1,12}|[A-Z][A-Z0-9_]*-\d{1,12}|"
    r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#\d{1,12})", re.IGNORECASE)
#: …said as what a card waits for, which is not a place in the queue: "after #71 is delivered".
_A_WAIT = re.compile(r"^\W{0,3}(?:is |be |ser |estar |for |estiver )?(?:delivered|merged|done|"
                     r"finished|closed|entregue|conclu\w*|termin\w*|fechad\w*|feito|pronto)\b",
                     re.IGNORECASE)
#: "Do you want me to put #12 first?", "Quer que eu o ponha em primeiro?"
_PUT_FIRST = re.compile(
    r"\b(?:put|move|place|bump|push)\b[^?]{0,50}\b(?:first|to the (?:top|front)|at the "
    r"(?:top|front)|ahead)\b|\b(?:pôr|por|ponha|ponho|pomos|colo[cq]\w*|pass\w*|mov\w*|met\w*|"
    r"subir|sub\w*)\b[^?]{0,50}\b(?:em primeiro|primeiro lugar|à frente|na frente|no topo|"
    r"à cabeça|para primeiro)\b", re.IGNORECASE)
#: "I can't confirm whether #12 started", "não consigo confirmar se o #12 já arrancou".
_CANNOT_TELL = re.compile(
    r"\b(?:can(?:no|')t|could(?:n't| not)|unable to|not able to|don't know|do not know)\s+"
    r"(?:confirm|tell|see|say|check|know|verify)?\b[^.?!]{0,60}\b(?:start\w*|running|began|"
    r"begun|picked up|taken)\b|"
    r"\bnão (?:consigo|posso|sei|tenho como|dá para|conseguimos)\s+(?:confirmar|dizer|ver|saber|"
    r"verificar|garantir)?\b[^.?!]{0,60}\b(?:começ\w*|arranc\w*|inici\w*|pegou|apanh\w*|"
    r"entrou|a correr|em curso|a ser feito|em execução)", re.IGNORECASE)
#: "nothing awaits your approval", in either language.
_NOTHING_AWAITS = re.compile(
    r"\b(?:nothing|no cards?|none)\b[^.?!]{0,50}\b(?:awaits?|awaiting|waiting for|waits for|needs?|"
    r"left|still|pending|to be)\b[^.?!]{0,30}\bapprov\w*|"
    r"\b(?:nada|nenhum(?: cartão)?|não há (?:nada|cartões|cartão|nenhum))\b[^.?!]{0,50}"
    r"\b(?:espera\w*|aguard\w*|falta\w*|pendente\w*|precis\w*|por aprovar|para aprovar)\b"
    r"[^.?!]{0,30}(?:aprova\w*)?", re.IGNORECASE)
_APPROVAL = re.compile(r"\bapprov|\baprova", re.IGNORECASE)
#: A sentence about the queue or its order, for a list of cards: "the order does not change: …".
_QUEUE_OR_ORDER = re.compile(r"\b(?:queue|fila|order|ordem)\b", re.IGNORECASE)
#: What stands between two cards of a list: commas, arrows, the numbers of a list, "and" — never
#: a word that says something of them ("#30 goes after #7").
_GAP = r"[\s,;:>→⇒\-–—.)(\dº°ª]*"
_LIST_GAP = re.compile(rf"^{_GAP}(?:\b(?:and|then|e|depois)\b{_GAP})?$", re.IGNORECASE)
#: …said as an order, not only as who is in it.
_ORDER_SAID = re.compile(r"\b(?:order|ordem|sequence|sequência)\b|→|->|⇒|(?:^|\s)1[.)º]",
                         re.IGNORECASE)
#: …said as the cards that are NOT in the queue: "not in the queue: …", "fora da fila".
_LISTED_OUT = re.compile(r"\b(?:not|não|nem)\b[^.,;:]{0,20}\b(?:queue|fila)\b", re.IGNORECASE)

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

_SAID = {
    "en": {
        "first": "{card} is first in the queue",
        "number": "{card} is No. {n} in the queue",
        "held": "{card} is in the queue without a number yet: {why}",
        "unread": "{card} is in the queue, and its place could not be read",
        "out": "{card} is not in the queue",
        "out.in": "{card} is not in the queue: it is in {column}",
        "queue": "The queue, as the board reads it now: {cards}.",
        "queue.empty": "The queue is empty now.",
        "awaiting.none": "No card is ready and still to be approved.",
        "already_first": "{card} is already first in the queue.",
        "state": "{card}: {said}.",
        "awaiting": "{count} card(s) are ready and still to be approved: {cards}.",
        "more": "{cards} and {more} more",
        "facts": "{facts}.",
        "waits": "it waits for {cards}",
        "label": "it needs one of the labels {labels}",
        "kind.running": "a job is working on it now",
        "kind.parked": "it is stopped, waiting for a person",
        "kind.merged": "its change is merged{by} and its delivery is still to come",
        "merged.by": " by {by}, by hand,",
        "in.column": "{card} is in {column}",
        "kind.awaiting_refinement": "it waits for refinement with the product owner",
        "kind.ended": "it ended without being delivered",
        "kind.asked": "a question on it waits for an answer",
        "kind.not_started": "it has not started",
        "kind.closed": "it is closed",
        "closed.delivered": "{card} is closed: it was delivered",
        "closed.withdrawn": "{card} is closed, without being delivered",
        "closed.closed": "{card} is closed",
    },
    "pt-BR": {
        "first": "{card} é o primeiro da fila",
        "number": "{card} é o n.º {n} da fila",
        "held": "{card} está na fila ainda sem número: {why}",
        "unread": "{card} está na fila, e o lugar dele não pôde ser lido",
        "out": "{card} não está na fila",
        "out.in": "{card} não está na fila: está em {column}",
        "queue": "A fila, como o quadro a lê agora: {cards}.",
        "queue.empty": "A fila está vazia agora.",
        "awaiting.none": "Nenhum cartão está pronto e ainda por aprovar.",
        "already_first": "{card} já é o primeiro da fila.",
        "state": "{card}: {said}.",
        "awaiting": "{count} cartão(ões) estão prontos e ainda por aprovar: {cards}.",
        "more": "{cards} e mais {more}",
        "facts": "{facts}.",
        "waits": "espera por {cards}",
        "label": "precisa de uma das etiquetas {labels}",
        "kind.running": "um job está trabalhando nele agora",
        "kind.parked": "está parado, esperando uma pessoa",
        "kind.merged": "a mudança dele foi integrada{by} e a entrega ainda está por vir",
        "merged.by": " por {by}, à mão,",
        "in.column": "{card} está em {column}",
        "kind.awaiting_refinement": "espera refinamento com o product owner",
        "kind.ended": "terminou sem ser entregue",
        "kind.asked": "uma pergunta nele espera resposta",
        "kind.not_started": "ainda não começou",
        "kind.closed": "está fechado",
        "closed.delivered": "{card} está fechado: foi entregue",
        "closed.withdrawn": "{card} está fechado, sem ter sido entregue",
        "closed.closed": "{card} está fechado",
    },
}

#: How many cards the platform's sentence names before it counts the rest.
NAMED = 8


def _say(key: str, language, **params) -> str:
    from beeverforge.product.voice import _pick

    return _pick(_SAID, language)[key].format(**params)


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

    def queued(self) -> set[str]:
        return {r for r, _ in self.queue or ()} | self.unread_places

    def position(self, ref: str) -> int | None:
        return dict(self.queue or ()).get(ref)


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


def _the_card(sentence: str, at: int) -> str:
    """The card a claim at `at` is about: the last one named before it, else the first after."""
    cards = _cards_in(sentence)
    before = [ref for pos, ref in cards if pos < at]
    after = [ref for pos, ref in cards if pos >= at]
    return (before or after or [""])[-1 if before else 0]


def _negated_before(sentence: str, at: int) -> bool:
    return any(m.end() <= at + 1 and at - m.end() < 25 for m in _NEGATED.finditer(sentence))


@dataclass(frozen=True)
class _Found:
    card: str
    line: str
    note: str


def _closed_reader(module) -> Callable[[str], str]:
    """What the tracker says of a card the board read for the turn does not hold: `delivered`,
    `withdrawn` (closed as not delivered) or `closed` — `""` when it is open, or could not be read
    (said in the log: nothing is said on what could not be read). One read per card."""
    from beeverforge.lifecycle.ports import NOT_DELIVERED

    get = getattr(module, "_tracker", None)
    seen: dict[str, str] = {}

    def of(card: str) -> str:
        if card in seen or not callable(get):
            return seen.get(card, "")
        seen[card] = ""
        try:
            ticket = get().get_ticket(ref_label(card))
        except Exception as exc:  # noqa: BLE001 — not known, and so not said
            log.info("BEEVERFORGE_PRODUCT_CARD_OFF_THE_BOARD_UNREAD %s (%s)", ref_label(card),
                     str(exc)[:120])
            return ""
        if str(getattr(ticket, "state", "") or "open").lower() != "closed":
            return ""
        reason = str(getattr(ticket, "state_reason", "") or "").lower()
        seen[card] = ("withdrawn" if reason in NOT_DELIVERED
                      else "delivered" if reason == "completed" else "closed")
        return seen[card]

    return of


class _Reader:
    """Every sentence of a reply held against `board`: what each says that the board does not.
    `closed` says what the tracker has of a card the board does not hold (`_closed_reader`)."""

    def __init__(self, board: Board, *, proposed: set[str], named: list[str], language,
                 closed: Callable[[str], str] | None = None) -> None:
        self.board, self.proposed, self.language = board, proposed, language
        self.named = named
        self.closed = closed or (lambda _card: "")

    def _held(self, card: str) -> bool:
        """Whether the board read for the turn holds `card`."""
        return card in self.board.columns or card in self.board.queued()

    def _closed_said(self, card: str, language) -> str:
        """`card`, which the board does not hold, as the tracker has it — `""` when it is open or
        could not be read."""
        state = self.closed(card)
        return f"{_say(f'closed.{state}', language, card=ref_label(card))}." if state else ""

    def _where(self, ref: str, language) -> str:
        """Where `ref` is in the queue, in a clause — the board's own words."""
        board, label = self.board, ref_label(ref)
        position = board.position(ref)
        if position == 1:
            return _say("first", language, card=label)
        if position:
            return _say("number", language, card=label, n=position)
        if ref in board.unread_places:
            return _say("unread", language, card=label)
        if ref in board.queued():
            return _say("held", language, card=label, why=self._why(board.held.get(ref, ""),
                                                                    language))
        column = board.columns.get(ref, "")
        return (_say("out.in", language, card=label, column=column) if column
                else _say("out", language, card=label))

    def _why(self, held: str, language) -> str:
        if getattr(held, "whys", None):
            from beeverforge.runtime import startable

            return startable.said_again(held, language)
        if held.startswith("waits:"):
            cards = ", ".join(ref_label(r) for r in held[6:].split(", ") if r)
            return _say("waits", language, cards=cards)
        if held.startswith("label:"):
            return _say("label", language, labels=held[6:])
        return held

    def _queue_said(self, language) -> str:
        numbered = [(r, n) for r, n in self.board.queue or () if n]
        if not numbered:
            return _say("queue.empty", language)
        return _say("queue", language, cards=_listed([f"{n}. {ref_label(r)}" for r, n in numbered],
                                                     language))

    def _state(self, ref: str, language) -> str:
        """What `ref` is now, when the board settles it — "" when it does not."""
        kind = self.board.kinds.get(ref, "")
        if kind == "merged":
            return self._merged(ref, language)
        if kind and f"kind.{kind}" in _SAID["en"]:
            return _say("state", language, card=ref_label(ref), said=_say(f"kind.{kind}", language))
        stage = self.board.stages.get(ref, "")
        if ref in self.board.queued() or stage in ("backlog", "todo"):
            not_yet = _say("kind.not_started", language)
            return _say("state", language, card=ref_label(ref),
                        said=f"{not_yet} — {self._where(ref, language)}"
                        if ref in self.board.queued() else not_yet)
        return ""

    def _merged(self, ref: str, language) -> str:
        """THE PLATFORM'S ONE STATEMENT OF A MERGED CARD: the column the board shows now, that
        its change is merged, by whom and that it was by hand, and that delivery is still to
        come. The reply says none of it again (`without_the_merge`)."""
        who = self.board.merged_by.get(ref, "")
        said = _say("kind.merged", language,
                    by=_say("merged.by", language, by=who) if who else "")
        column = self.board.columns.get(ref, "")
        if not column:
            return _say("state", language, card=ref_label(ref), said=said)
        where = _say("in.column", language, card=ref_label(ref), column=f"«{column}»")
        return _say("facts", language, facts=f"{where}; {said}")

    def found(self, sentence: str) -> list[_Found]:
        out: list[_Found] = []
        for check in (self._first, self._number, self._in_or_out, self._next_to,
                      self._put_first, self._cannot_tell, self._nothing_awaits,
                      self._queue_listed, self._in_column, self._off_the_board):
            try:
                out += check(sentence)
            except Exception as exc:  # noqa: BLE001 — a recogniser that fails holds nothing
                log.info("a claim about a card could not be read (%s)", str(exc)[:160])
        # A CARD THE TRACKER HAS CLOSED is said closed, and nothing else: "not in the queue" is
        # true of it, and says less
        closed = {f.card for f in out if f.card and not self._held(f.card)
                  and f.line == self._closed_said(f.card, self.language)}
        return [f for f in out if f.card not in closed
                or f.line == self._closed_said(f.card, self.language)]

    def _placed(self, sentence: str, pattern: re.Pattern) -> list[tuple[re.Match, str]]:
        """Each match of `pattern` in a sentence about the queue, with the card it is about: none
        in a question, a negation, or for a card the reply's own acts put in the queue."""
        if self.board.queue is None or _asks(sentence) or not _QUEUE_WORDS.search(sentence):
            return []
        out = []
        for m in pattern.finditer(sentence):
            card = _the_card(sentence, m.start())
            if card and card not in self.proposed and not _negated_before(sentence, m.start()):
                out.append((m, card))
        return out

    def _wrong_place(self, card: str) -> _Found:
        return _Found(card, f"{self._where(card, self.language)}.", self._where(card, "en"))

    def _first(self, sentence: str) -> list[_Found]:
        return [self._wrong_place(card) for _m, card in self._placed(sentence, _FIRST)
                if self.board.position(card) != 1]

    def _number(self, sentence: str) -> list[_Found]:
        out = []
        for m, card in self._placed(sentence, _NUMBER):
            said = m.group("n") or m.group("nth")
            n = int(said) if said else _ORDINALS.get((m.group("word") or "").lower(), 0)
            if n and self.board.position(card) != n:
                out.append(self._wrong_place(card))
        return out

    def _in_or_out(self, sentence: str) -> list[_Found]:
        if self.board.queue is None or _asks(sentence):
            return []
        queued = self.board.queued()
        out = []
        for m in _IN.finditer(sentence):
            card = _the_card(sentence, m.start())
            if (card and card not in self.proposed and card not in queued
                    and not _negated_before(sentence, m.start())):
                out.append(self._wrong_place(card))
        for m in _OUT.finditer(sentence):
            card = _the_card(sentence, m.start())
            if card and card not in self.proposed and card in queued:
                out.append(self._wrong_place(card))
        return out

    def _in_column(self, sentence: str) -> list[_Found]:
        """A card on the board said to be in a column whose stage is not the one it is in."""
        if _asks(sentence):
            return []
        out = []
        for m in _IN_COLUMN.finditer(sentence):
            card = _the_card(sentence, m.start())
            said = _STAGE_WORDS.get(re.sub(r"\s+", " ", (m.group("en") or m.group("pt") or "")
                                           .lower()).replace("to do", "todo"), ())
            stage = self.board.stages.get(card, "")
            if (not card or card in self.proposed or not self._held(card) or not said
                    or not stage or stage in said or _negated_before(sentence, m.start())):
                continue
            if self.board.kinds.get(card) and card not in self.board.queued():
                line = self._state(card, self.language)
                out.append(_Found(card, line, self._state(card, "en").rstrip(".")))
            else:
                out.append(self._wrong_place(card))
        return out

    def _off_the_board(self, sentence: str) -> list[_Found]:
        """A card the board read for the turn does not hold — closed — said to be in a column, in
        the queue, first or numbered in it, still open or not started: held against the tracker.
        SEEN ON A TEST PRODUCT: "#26 … continua em Backlog", #26 closed and delivered, went out:
        the board read holds the open cards only, and the claim had nothing to be held against."""
        if _asks(sentence):
            return []
        out = []
        for pattern, negatable in ((_IN, True), (_FIRST, True), (_NUMBER, True),
                                   (_IN_COLUMN, True), (_STILL_OPEN, False)):
            for m in pattern.finditer(sentence):
                card = _the_card(sentence, m.start())
                if (not card or card in self.proposed or self._held(card)
                        or negatable and _negated_before(sentence, m.start())):
                    continue
                line = self._closed_said(card, self.language)
                if line:
                    out.append(_Found(card, line, self._closed_said(card, "en").rstrip(".")))
        return list({f.card: f for f in out}.values())

    def _next_to(self, sentence: str) -> list[_Found]:
        if (self.board.queue is None or _asks(sentence)
                or not re.search(r"\b(?:queue|fila)\b", sentence, re.IGNORECASE)):
            return []
        queued = self.board.queued()
        out = []
        for m in _NEXT_TO.finditer(sentence):
            card = _key(m.group("card"))
            if card in queued or card in self.proposed or _A_WAIT.match(sentence[m.end():]):
                continue
            out.append(_Found(card, " ".join((f"{self._where(card, self.language)}.",
                                              self._queue_said(self.language))),
                              f"{self._where(card, 'en')}; {self._queue_said('en')}"))
        return out

    def _put_first(self, sentence: str) -> list[_Found]:
        if self.board.queue is None or not _asks(sentence) or not _PUT_FIRST.search(sentence):
            return []
        cards = [ref for _pos, ref in _cards_in(sentence)] or self.named[:1]
        return [_Found(card, _say("already_first", self.language, card=ref_label(card)),
                       _say("already_first", "en", card=ref_label(card)).rstrip("."))
                for card in cards[:1] if self.board.position(card) == 1]

    def _cannot_tell(self, sentence: str) -> list[_Found]:
        m = _CANNOT_TELL.search(sentence)
        if m is None:
            return []
        cards = [ref for _pos, ref in _cards_in(sentence)] or (
            self.named if len(self.named) == 1 else [])
        out = []
        for card in cards:
            said = self._state(card, self.language)
            if said:
                out.append(_Found(card, said, self._state(card, "en").rstrip(".")))
        return out

    def _nothing_awaits(self, sentence: str) -> list[_Found]:
        awaiting = self.board.awaiting
        if (not awaiting or _asks(sentence) or not _APPROVAL.search(sentence)
                or not _NOTHING_AWAITS.search(sentence)):
            return []
        line = _say("awaiting", self.language, count=len(awaiting),
                    cards=_listed([ref_label(r) for r in awaiting], self.language))
        return [_Found("", line, _say("awaiting", "en", count=len(awaiting), cards=_listed(
            [ref_label(r) for r in awaiting], "en")).rstrip("."))]

    def _queue_listed(self, sentence: str) -> list[_Found]:
        """A QUEUE GIVEN AS A LIST — three cards or more, one after the other — in a sentence about
        the queue or its order, that holds a card the queue does not, or, said as an order, the
        queue's cards in another order. Seen: "the order does not change: #28, #27, #32, #47, #50,
        #70, #77", two minutes after #50 left the queue; no check read a queue given as a list.
        Not a list of the reply's own proposal, one with no queued card in it (it is about
        something else), nor one said as the cards that are NOT in the queue."""
        board = self.board
        if (board.queue is None or _asks(sentence) or not _QUEUE_OR_ORDER.search(sentence)
                or _OUT.search(sentence) or _LISTED_OUT.search(sentence)):
            return []
        queued, out = board.queued(), []
        for run in _runs(sentence):
            if set(run) & self.proposed or not set(run) & queued:
                continue
            places = [board.position(r) for r in run if board.position(r)]
            reordered = bool(_ORDER_SAID.search(sentence)) and places != sorted(places)
            if set(run) <= queued and not reordered:
                continue
            listed = ", ".join(ref_label(r) for r in run)
            out.append(_Found("", " ".join(self._queue_whole(self.language)),
                              f"{listed} given as the queue; " + " ".join(
                                  self._queue_whole("en")).rstrip(".")))
        return out

    def _queue_whole(self, language) -> list[str]:
        """The queue as the board reads it: the cards that start, in their order, then each card
        in it that has no number yet, with why."""
        board = self.board
        waiting = [r for r, n in board.queue or () if not n] + sorted(board.unread_places)
        numbered = any(n for _r, n in board.queue or ())
        lines = [self._queue_said(language)] if numbered or not waiting else []
        return lines + [f"{self._where(ref, language)}." for ref in dict.fromkeys(waiting)]


def _runs(sentence: str) -> list[list[str]]:
    """Each list of three cards or more `sentence` names one after the other, nothing but commas,
    arrows, a list's numbers or "and" between them."""
    runs: list[list[str]] = []
    run: list[str] = []
    end = 0
    for m in _CARD.finditer(sentence):
        ref = _key(m.group(0))
        if re.fullmatch(r"REQ-\d+", ref) or re.fullmatch(r"[A-Z]+-0\d*", ref):
            continue
        if run and not _LIST_GAP.match(sentence[end:m.start()]):
            runs.append(run)
            run = []
        run.append(ref)
        end = m.end()
    runs.append(run)
    return [r for r in runs if len(r) >= 3]


def _listed(cards: list[str], language) -> str:
    if len(cards) <= NAMED:
        return ", ".join(cards)
    return _say("more", language, cards=", ".join(cards[:NAMED]), more=len(cards) - NAMED)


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


def facts(module, text: str, language,
          merged_by: Callable[[str], str] | None = None) -> list[str]:
    """THE BOARD'S FACTS FOR WHAT `text` — a person's message — ASKS OF IT, each a sentence of the
    platform's, from the board read for this turn: where each card it names is, or what it is now;
    the queue whole, in the order it starts, when it asks about the queue or a card in it; and the
    cards ready and still to be approved. `[]` for a message that asks none of it, and for what the
    board read for the turn does not settle. Never raises."""
    try:
        wanted = asked(text)
        board = read(module) if wanted else None
        if board is not None and merged_by is not None:
            for card in dict.fromkeys([*wanted.states, *wanted.places]):
                if board.kinds.get(card) == "merged":
                    board.merged_by[card] = merged_by(card)
        return [] if board is None else _Facts(board, language,
                                               closed=_closed_reader(module)).of(wanted)
    except Exception as exc:  # noqa: BLE001 — the reply is said as it was written
        log.warning("BEEVERFORGE_PRODUCT_BOARD_FACTS_UNSAID (%s) — the reply goes without the "
                    "board's facts", str(exc)[:160])
        return []


#: A SENTENCE THAT SAYS A CHANGE IS MERGED, and the words that make it a statement of the board's
#: own and not a claim about something else (a negation, a question, another card).
_MERGE_SAID = re.compile(r"\b(?:merged|merge[sd]?|integrad[oa]s?|mergead[oa]s?|mesclad[oa]s?|"
                         r"incorporad[oa]s?)\b", re.IGNORECASE)
_NOT_YET = re.compile(r"\b(?:not|never|isn't|wasn't|hasn't|n[ãa]o|nunca)\b",
                      re.IGNORECASE)


def states_a_merge(lines: list[str], language) -> bool:
    """Whether the platform's `lines` hold its statement of a merged card (`_Reader._merged`)."""
    from beeverforge.product.voice import _pick

    stem = _pick(_SAID, language)["kind.merged"].split("{by}")[0]
    return any(stem in line for line in lines)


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


class _Facts(_Reader):
    def __init__(self, board: Board, language, closed=None) -> None:
        super().__init__(board, proposed=set(), named=[], language=language, closed=closed)

    def of(self, wanted: Asked) -> list[str]:
        board, language = self.board, self.language
        read_ = board.queue is not None
        queued = board.queued() if read_ else set()
        known = set(board.columns) | queued
        lines: list[str] = []
        whole = wanted.queue
        for card in dict.fromkeys(wanted.states):
            said = self._state(card, language)
            if not said and read_ and card in known:
                said = f"{self._where(card, language)}."
            lines += [said] if said else []
            whole = whole or card in queued
        for card in dict.fromkeys(wanted.places):
            if board.kinds.get(card) == "merged":
                lines.append(self._merged(card, language))
            elif read_ and card in known:
                lines.append(f"{self._where(card, language)}.")
                whole = whole or card in queued
        # A CARD THE BOARD READ DOES NOT HOLD is asked of the tracker: closed, it is said so
        for card in dict.fromkeys([*wanted.states, *wanted.places]):
            if card not in known and card not in board.columns:
                lines += [x for x in (self._closed_said(card, language),) if x]
        if whole and read_:
            lines += self._queue_whole(language)
        if wanted.approval and board.awaiting is not None:
            # WHAT AWAITS APPROVAL IS SAID WHOLE, AND BESIDE WHAT IS ALREADY AUTHORISED (seen on a
            # live check: "10 cards are ready and still to be approved: #75 … and 2 more" left two
            # out with no way to see them, and said nothing of the queue already approved): every
            # ready card by name, then the queue in its order, each card that waits said with why
            awaiting = board.awaiting
            lines.append(_say("awaiting", language, count=len(awaiting), cards=", ".join(
                ref_label(r) for r in awaiting)) if awaiting
                else _say("awaiting.none", language))
            if read_:
                lines += self._queue_whole(language)
        return list(dict.fromkeys(lines))



# ── what the reply over a staged queue proposal says it does ──────────────────────────────────

#: A PLACE A SENTENCE GIVES A CARD, as a proposal says it: first…
_SAYS_FIRST = re.compile(
    r"\bfirst (?:in|of) (?:the |your )?(?:queue|line)\b|\bin first(?: place)?\b|\bfirst place\b|"
    r"\b(?:go|goes|going|put|puts|move|moves|stay|stays|is|be|come|comes)\s+(?:it\s+|them\s+)?"
    r"first\b|\bto the (?:top|front)\b|\bat the (?:top|front|head)\b|"
    r"\bem primeiro\b|\bprimeiro lugar\b|\bpara primeiro\b|\bprimeir[oa] da fila\b|"
    r"\bno topo\b|\bà frente\b|\bna frente\b|\bà cabeça\b", re.IGNORECASE)
#: …at the end.
_SAYS_END = re.compile(
    r"\b(?:at|to) the (?:end|back|bottom)\b|\blast in (?:the |your )?queue\b|"
    r"\b(?:go|goes|put|is|be|come|comes) last\b|\bafter the (?:cards|ones) already\b|"
    r"\b(?:no|ao|para o) (?:fim|final)\b|\bem último\b|\bpor último\b|\búltim[oa] da fila\b|"
    r"\bdepois d(?:os|as) que já\b", re.IGNORECASE)
#: …and of the places beside another card (`_NEXT_TO`), the ones after it.
_AFTER_WORDS = re.compile(r"^(?:after|behind|depois|a seguir|após)", re.IGNORECASE)


def as_staged(text: str, acts: list[dict], moves: list[dict]) -> str:
    """`text` — the reply over the queue acts `acts` — without each sentence that says what the
    proposal STAGED does not: a card the acts name that goes in the queue when the staged `moves`
    (`queueing.prepare`) do not take it — refused, already where it was asked, taken up, beside a
    card not queued — or a place the moves do not give it. The platform's own sentence about that
    card is in the reply already. Never raises: what could not be read is left as written.

    SEEN ON A TEST PRODUCT: "#41 goes to the end of the queue", the reply's own sentence, right
    above the platform's "#41 does not go in the queue". A card the reply's own act names is the
    proposal's (`_proposed`) while the reply is read before anything is staged; once it is staged,
    the proposal is known, and what the reply says of it is held against it."""
    try:
        return _As_staged(acts, moves).text(str(text or ""))
    except Exception as exc:  # noqa: BLE001 — the reply is said as it was written
        log.warning("BEEVERFORGE_PRODUCT_PROPOSAL_NOT_READ (%s) — the reply over the proposal is "
                    "said as it was written", str(exc)[:160])
        return text


class _As_staged:
    def __init__(self, acts: list[dict], moves: list[dict]) -> None:
        #: what each card the moves take may be said to get: its place, or right after the card
        #: before it in the same move (where `put_in_queue` puts it)
        self.staged: dict[str, set[tuple[str, str]]] = {}
        for move in moves or ():
            place = str(move.get("place") or "add")
            anchor = _key(move.get("anchor")) if move.get("anchor") else ""
            previous = ""
            for number in move.get("numbers") or ():
                ref = _key(number)
                ways = self.staged.setdefault(ref, set())
                ways.add((place, anchor))
                if previous:
                    ways.add(("after", previous))
                previous = ref
        self.asked = {_key(r) for act in acts or ()
                      for r in refs_written(str((act or {}).get("numbers") or ""))}
        self.asked |= set(self.staged)

    def text(self, text: str) -> str:
        if not self.asked or not text.strip():
            return text
        paragraphs = []
        for paragraph in re.split(r"\n\s*\n", text):
            lines = []
            for line in paragraph.split("\n"):
                said = re.split(r"(?<=[.!?])\s+", line)
                kept = [x for x in said if not self._offends(x)]
                if len(kept) == len(said):
                    lines.append(line)
                elif kept:
                    lines.append(" ".join(kept))
            if lines:
                paragraphs.append("\n".join(lines))
        return "\n\n".join(paragraphs)

    def _offends(self, sentence: str) -> bool:
        if not sentence.strip() or _asks(sentence):
            return False
        named = [ref for _pos, ref in _cards_in(sentence) if ref in self.asked]
        if not named:
            return False
        claims, anchors = self._claims(sentence)
        for card in dict.fromkeys(named):
            said = claims.get(card, [])
            if card not in self.staged:
                if card in anchors and not said:
                    continue
                if ((_QUEUE_WORDS.search(sentence) or said) and not _NEGATED.search(sentence)
                        and not _OUT.search(sentence)):
                    log.info("BEEVERFORGE_PRODUCT_PROPOSAL_SENTENCE_HELD %s — the proposal does "
                             "not take it: «%s»", ref_label(card), sentence[:160])
                    return True
            elif said and not any(_agrees(kind, anchor, self.staged[card])
                                  for kind, anchor in said):
                log.info("BEEVERFORGE_PRODUCT_PROPOSAL_SENTENCE_HELD %s — the proposal gives it "
                         "another place: «%s»", ref_label(card), sentence[:160])
                return True
        return False

    @staticmethod
    def _claims(sentence: str) -> tuple[dict[str, list[tuple[str, str]]], set[str]]:
        """`({card: [(the place said, its anchor)]}, the cards named as where another goes)`."""
        out: dict[str, list[tuple[str, str]]] = {}

        def said(at: int, kind: str, anchor: str = "", *, before_only: bool = False) -> None:
            if _negated_before(sentence, at):
                return
            card = (_the_card(sentence, at) if not before_only else
                    ([ref for pos, ref in _cards_in(sentence) if pos < at] or [""])[-1])
            if card:
                out.setdefault(card, []).append((kind, anchor))

        for m in _SAYS_FIRST.finditer(sentence):
            said(m.start(), "first")
        for m in _SAYS_END.finditer(sentence):
            said(m.start(), "last")
        for m in _NUMBER.finditer(sentence):
            n = m.group("n") or m.group("nth")
            n = int(n) if n else _ORDINALS.get((m.group("word") or "").lower(), 0)
            if n:
                said(m.start(), "first" if n == 1 else "number")
        anchors: set[str] = set()
        for m in _NEXT_TO.finditer(sentence):
            if _A_WAIT.match(sentence[m.end():]):
                continue
            anchor = _key(m.group("card"))
            anchors.add(anchor)
            said(m.start(), "after" if _AFTER_WORDS.match(m.group(0)) else "before", anchor,
                 before_only=True)
        return out, anchors


def _agrees(kind: str, anchor: str, ways: set[tuple[str, str]]) -> bool:
    """Whether a place said of a card (`kind`, beside `anchor`) is one the staged moves may give
    it: first is first, or before a card; the end is the end, or after a card; a number past the
    first is anything but first."""
    for place, beside in ways:
        place = "last" if place == "add" else place
        if (kind == "first" and place in ("first", "before")
                or kind == "last" and place in ("last", "after")
                or kind == "after" and (place == "last" or place == "after" and beside == anchor)
                or kind == "before" and (place == "first"
                                         or place == "before" and beside == anchor)
                or kind == "number" and place != "first"):
            return True
    return False


def _proposed(answer) -> set[str]:
    """The cards the reply's own acts put in the queue or order: what it proposes, not what it
    claims is so now."""
    acts = list(getattr(answer, "queue_acts", None) or [])
    args = getattr(answer, "gesture_args", None) or {}
    if getattr(answer, "gesture", "") in ("queue", "order") and args:
        acts.append(dict(args))
    out: set[str] = set()
    for act in acts:
        out |= {_key(r) for r in refs_written(str((act or {}).get("numbers") or ""))}
    if getattr(answer, "is_reorder", False):
        out |= {_key(r) for r in getattr(answer, "order", None) or ()}
    return out


def against(module, answer, text: str, language) -> tuple[str, str, Callable[[str], bool]] | None:
    """`(note, line, offends)` for what `text` says of cards that the board read for this turn says
    otherwise — None when it says nothing the board settles, or there is no board to hold it
    against. `note` is for the role that writes it again, `line` the platform's sentence for the
    person, `offends` which sentence said it."""
    board = read(module)
    if board is None or not str(text or "").strip():
        return None
    named = [ref for _pos, ref in _cards_in(text)]
    reader = _Reader(board, proposed=_proposed(answer), named=list(dict.fromkeys(named)),
                     language=language, closed=_closed_reader(module))
    found: dict[str, list[_Found]] = {}
    for sentence in _SENTENCES.split(str(text)):
        hits = reader.found(sentence)
        if hits:
            found[sentence] = hits
    if not found:
        return None
    every = [f for hits in found.values() for f in hits]
    lines = list(dict.fromkeys(f.line for f in every))
    notes = list(dict.fromkeys(f.note for f in every))
    log.info("BEEVERFORGE_PRODUCT_CARD_CLAIM_HELD — %s", "; ".join(notes)[:300])
    note = (f"it says of a card what the board read for this message does not: "
            f"{'; '.join(notes)}. {PAST_RULE}")
    return note, " ".join(lines), lambda sentence: bool(reader.found(sentence))


__all__ = ["PAST_RULE", "Asked", "Board", "against", "as_staged", "asked", "facts", "read"]
