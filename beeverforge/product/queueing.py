"""The cards a person puts in the queue, and the orders they give: the move first, the order after.

WHAT HAPPENED (twice in one afternoon). "Put #33 in the queue, first" was staged as a backlog order
of #33, still in the backlog, and four cards already queued. A place is an order among the cards of
ONE column, so the board refused each of the four; #33 stayed in the backlog; and the reply said the
order was recorded and, two lines down, that four cards were not in it.

THE RULE, and everything here holds one part of it:

    `prepare`       what a person asked to queue, as the exact cards and their places: the cards
                    they named, or the ones `select` finds on the board for what they said in words
                    — and why any other is not among them. Nothing chooses for them.
    `plan`          where each card of an order is, from one read of the board: which are queued,
                    which are in the backlog, and which of those are asked AHEAD of a queued one —
                    so they must be queued first, which the proposal says before anybody says yes.
    `put_in_queue`  each card asked of the Tech Lead (`product_ask_queue`, with its start check and
                    ITS authority) and then given its place (`product_ask_reorder`), one by one.
    `queue_said`    the queue once, whole, AS THE BOARD HOLDS IT NOW, read back after the write —
                    and each card that is not where it was asked, with its reason. What could not
                    be read back is said as that. Nothing here says "recorded" of an order it did
                    not read.

NOTHING THE PERSON DID NOT NAME MOVES. A card joins the END of the queue, wherever the board drops a
card that changes column (hosted boards keep its rank, and it landed above cards approved before
it); a card already queued moves only when a place is asked for it — and cards already where they
are asked are no proposal at all (`already_there`): the reply says where they are, and no yes is
asked for a move that changes nothing.

WHO DECIDES IS UNCHANGED: the yes is an approver's (`confirm._may_say_yes`), a card is queued by the
Tech Lead or not at all, and a card is queued only when the proposal the person read said so.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from beeverforge.contracts.refs import canonical_ref, ref_label

log = logging.getLogger("beeverforge.product.queueing")

FIRST, LAST, BEFORE, AFTER = "first", "last", "before", "after"
#: No place said: the end of the queue, and a card already in it keeps the place it has.
ADD = "add"
#: The columns a card waits to start in, by their neutral keys: the only two an order is about.
QUEUE, BACKLOG = "todo", "backlog"
#: How many cards of the backlog, or of one reason, a reply names; the rest are counted. THE QUEUE
#: IS NAMED WHOLE: it is what the person authorised, and a cut of it hid cards they asked about.
NAMED_MAX = 12

#: WHAT IS SAID HERE, per language. `{cards}`, `{anchor}`, `{order}` are refs as the tracker spells
#: them; `{why}` is the board's or the Tech Lead's own reason.
_SAID = {
    "en": {
        "ask.first": "I will put {cards} in the queue, in first place.",
        "ask.last": "I will put {cards} in the queue, after the cards already there.",
        "ask.before": "I will put {cards} in the queue, right before {anchor}.",
        "ask.after": "I will put {cards} in the queue, right after {anchor}.",
        "ask.spends": ("The Tech Lead checks first that it can be built as it is written; if "
                       "not, I say why and nothing moves. From the queue the factory starts the "
                       "work, and that spends money. Is that right?"),
        "ask.waits": "{card} waits in the queue for {deps}, and starts once that is delivered.",
        "ask.page": ("This yes queues the first {n} of {total}. I ask you again right after for "
                     "the other {m}: {cards}."),
        "ask.next": "{m} more to queue.",
        "ask.both": ("One yes does both: first what the cards wait for is written, then the cards "
                     "go in the queue."),
        "ask.accepted": ("One yes does both: first your acceptance is written on the card, then "
                         "it goes in the queue."),
        "alone.who": ("Not in this proposal: put {cards} in the queue, which you asked for — "
                      "only a person who may authorise the queue can, and your yes is not one of "
                      "those. Only the acceptance is proposed."),
        "alone.none": ("Not in this proposal: put {cards} in the queue, which you asked for — it "
                       "cannot go in, as said above. Only the acceptance is proposed."),
        "alone.other": ("Not in this proposal: put {cards} in the queue, which you asked for — "
                        "this yes is for what you tried, and nothing else is written with it. "
                        "Ask me for the queue after it."),
        "already": "{card} is already in the queue, and keeps its place",
        "already.first": "{cards} is already first in the queue, so nothing changes",
        "already.first.many": ("{cards} are already first in the queue, in that order, so "
                               "nothing changes"),
        "already.last": "{cards} is already at the end of the queue, so nothing changes",
        "already.last.many": ("{cards} are already at the end of the queue, in that order, so "
                              "nothing changes"),
        "already.before": ("{cards} is already right before {anchor} in the queue, so nothing "
                           "changes"),
        "already.before.many": ("{cards} are already right before {anchor} in the queue, in that "
                                "order, so nothing changes"),
        "already.after": ("{cards} is already right after {anchor} in the queue, so nothing "
                          "changes"),
        "already.after.many": ("{cards} are already right after {anchor} in the queue, in that "
                               "order, so nothing changes"),
        "select.unread": ("I could not read the board just now, so I do not know which cards fit "
                          "and I proposed none"),
        "select.none": "No card of the backlog can go in the queue for what you asked",
        "left.head": "Not in it:",
        "left.waits": "{card} waits for {deps}, not delivered yet",
        "left.words": "{card}: what it waits for is written on it in words that could not be read",
        "left.front": "{cards}: waits on '{title}', which is not filed yet",
        "left.vague": "{cards}: nothing testable is written on it yet",
        "left.person": "{cards}: a person holds it, or it only groups other cards",
        "left.cannot": "{card}: {why}",
        "not_going": "{card} does not go in the queue: {why}",
        "first.cannot": ("{card} cannot be numbered first: it is in the queue with no number — "
                         "{why}. Nothing changes"),
        "end_unread": "the queue could not be read just now to see which card is last",
        "queue.waiting": "Also in the queue, and not starting yet: {order}.",
        "waits.short": "{card} waits for {deps}",
        "label.short": "{card} needs one of the labels {labels}",
        "turned.short": "{card} has no number in the queue: {why}",
        "turned": "{card} is in the queue with no number: {why}.",
        "queue.stored": ("On the board the queue stands in this order: {order}. What a card waits "
                         "for, or a label the project takes first, changes which starts next."),
        "ask.order": "I will put the cards in this order, top first: {order}.",
        "ask.to_queue": ("{cards} is still in the backlog, so it goes in the queue first."),
        "ask.order_only": ("This only changes the order — nothing starts now; the next batch "
                           "follows it. Is that right?"),
        "queue": "The queue now, in the order the cards start: {order}.",
        "queue.empty": "The queue is empty now: no card stands in it.",
        "backlog": "The backlog now, top first: {order}.",
        "more": "{order} and {n} more",
        "waits": "{card} is in the queue and does not start yet: it waits for {deps}.",
        "label": ("{card} is in the queue and is not picked up: it needs one of the labels "
                  "{labels}."),
        "not_queued": "{card} did not go in the queue: {why}",
        "not_placed": "{card} is in the queue, and not where you asked: {why}",
        "not_ordered": "{card} did not get the place you asked: {why}",
        "unread": ("I could not read the board again afterwards, so I cannot say the order it "
                   "holds now — it is on the board."),
        "took": "The board took {cards}.",
        "left_out": ("{cards}, which you named, is not in this proposal. If it is to go in, say "
                     "\"put {first} in the queue, first\" and I will."),
        "no_reason": "the Tech Lead gave no reason",
        "unasked": "the Tech Lead could not be asked just now",
        "no_such_anchor": "{anchor} is not in the queue",
        "queue_unread": "the queue could not be read just now to see which card is first",
    },
    "pt-BR": {
        "ask.first": "Vou colocar {cards} na fila, em primeiro lugar.",
        "ask.last": "Vou colocar {cards} na fila, depois dos que já estão lá.",
        "ask.before": "Vou colocar {cards} na fila, logo antes do {anchor}.",
        "ask.after": "Vou colocar {cards} na fila, logo depois do {anchor}.",
        "ask.spends": ("O Tech Lead verifica antes se dá para construir como está escrito; se não "
                       "der, digo por quê e nada muda de lugar. Da fila a fábrica começa o "
                       "trabalho, e isso custa dinheiro. Confirma?"),
        "ask.waits": "{card} fica na fila esperando {deps}, e começa quando isso for entregue.",
        "ask.page": ("Este sim coloca na fila os primeiros {n} de {total}. Pergunto de novo logo "
                     "depois pelos outros {m}: {cards}."),
        "ask.next": "Faltam {m} para colocar na fila.",
        "ask.both": ("Um só sim faz as duas coisas: primeiro fica escrito o que os cartões "
                     "esperam, depois os cartões entram na fila."),
        "ask.accepted": ("Um só sim faz as duas coisas: primeiro fica escrito o seu aceite no "
                         "cartão, depois ele entra na fila."),
        "alone.who": ("Fora desta proposta: pôr {cards} na fila, como você pediu — só quem pode "
                      "autorizar a fila o faz, e o seu sim não é um desses. Só o aceite é "
                      "proposto."),
        "alone.none": ("Fora desta proposta: pôr {cards} na fila, como você pediu — não pode "
                       "entrar, como disse acima. Só o aceite é proposto."),
        "alone.other": ("Fora desta proposta: pôr {cards} na fila, como você pediu — este sim é "
                        "para o que você experimentou, e nada mais fica escrito com ele. Peça-me "
                        "a fila depois."),
        "already": "{card} já está na fila e mantém o lugar que tem",
        "already.first": "{cards} já é o primeiro da fila, então nada muda",
        "already.first.many": "{cards} já são os primeiros da fila, nesta ordem, então nada muda",
        "already.last": "{cards} já está no fim da fila, então nada muda",
        "already.last.many": "{cards} já estão no fim da fila, nesta ordem, então nada muda",
        "already.before": "{cards} já está logo antes do {anchor} na fila, então nada muda",
        "already.before.many": ("{cards} já estão logo antes do {anchor} na fila, nesta ordem, "
                                "então nada muda"),
        "already.after": "{cards} já está logo depois do {anchor} na fila, então nada muda",
        "already.after.many": ("{cards} já estão logo depois do {anchor} na fila, nesta ordem, "
                               "então nada muda"),
        "select.unread": ("Não consegui ler o quadro agora, então não sei quais cartões servem e "
                          "não propus nenhum"),
        "select.none": "Nenhum cartão do backlog pode entrar na fila para o que você pediu",
        "left.head": "Não entram:",
        "left.waits": "{card} espera por {deps}, ainda não entregue",
        "left.words": "{card}: o que ele espera está escrito em palavras que não deu para ler",
        "left.front": "{cards}: espera por '{title}', que ainda não foi registrado",
        "left.vague": "{cards}: ainda não há nada escrito ali que se possa testar",
        "left.person": "{cards}: uma pessoa cuida dele, ou ele só agrupa outros cartões",
        "left.cannot": "{card}: {why}",
        "not_going": "{card} não entra na fila: {why}",
        "first.cannot": ("{card} não pode ser o primeiro: está na fila sem número — {why}. Nada "
                         "muda"),
        "end_unread": "não deu para ler a fila agora e ver qual cartão é o último",
        "queue.waiting": "Também na fila, e ainda sem começar: {order}.",
        "waits.short": "{card} espera por {deps}",
        "label.short": "{card} precisa de uma das etiquetas {labels}",
        "turned.short": "{card} não tem número na fila: {why}",
        "turned": "{card} está na fila sem número: {why}.",
        "queue.stored": ("No quadro a fila está nesta ordem: {order}. O que um cartão espera, ou "
                         "uma etiqueta que o projeto pega primeiro, muda qual começa a seguir."),
        "ask.order": "Vou colocar os cartões nesta ordem, de cima para baixo: {order}.",
        "ask.to_queue": "{cards} ainda está no backlog, então entra na fila primeiro.",
        "ask.order_only": ("Isso só muda a ordem — nada começa agora; a próxima leva segue ela. "
                           "Confirma?"),
        "queue": "A fila agora, na ordem em que os cartões começam: {order}.",
        "queue.empty": "A fila está vazia agora: não há nenhum cartão nela.",
        "backlog": "O backlog agora, de cima para baixo: {order}.",
        "more": "{order} e mais {n}",
        "waits": "{card} está na fila e ainda não começa: espera por {deps}.",
        "label": ("{card} está na fila e não é pego pela fábrica: precisa de uma das etiquetas "
                  "{labels}."),
        "not_queued": "{card} não entrou na fila: {why}",
        "not_placed": "{card} está na fila, e não onde você pediu: {why}",
        "not_ordered": "{card} não ficou no lugar que você pediu: {why}",
        "unread": ("Não consegui ler o quadro de novo depois, então não sei dizer a ordem que ele "
                   "tem agora — ela está no quadro."),
        "took": "O quadro aceitou {cards}.",
        "left_out": ("{cards}, que você citou, não está nesta proposta. Se é para entrar, diga "
                     "\"coloca {first} na fila, em primeiro lugar\" e eu coloco."),
        "no_reason": "o Tech Lead não disse o motivo",
        "unasked": "não consegui perguntar ao Tech Lead agora",
        "no_such_anchor": "{anchor} não está na fila",
        "queue_unread": "não deu para ler a fila agora e ver qual cartão é o primeiro",
    },
}


def say(key: str, language: str | None, **params: object) -> str:
    from beeverforge.product.voice import _pick

    return _pick(_SAID, language)[key].format(**params)


def listed(refs) -> str:
    return ", ".join(ref_label(r) for r in refs)


# ── where the cards are ────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class OrderPlan:
    """An order a person gave, read against the board: `numbers` as the board spells them, top
    first; `to_queue` the backlog cards asked ahead of one already queued — queued first, or the
    order cannot be had; `queued` whether any card of it is in the queue; `elsewhere` the cards
    asked for that are in neither column, `(card, its column)`, which are in no order. `read` is
    False when the board could not be read, and then nothing else here is known."""

    numbers: list[str]
    to_queue: list[str] = field(default_factory=list)
    queued: bool = False
    elsewhere: list[tuple[str, str]] = field(default_factory=list)
    read: bool = True


def ahead_of_the_queue(numbers: list[str], stages: dict[str, str]) -> list[str]:
    """The cards of `numbers` in the backlog that come before one already in the queue — a place no
    board can give them where they are. A card no stage is known for is read as waiting in the
    backlog, as a board that maps no column for it files it."""
    last = max((i for i, n in enumerate(numbers) if stages.get(n) == QUEUE), default=-1)
    return [n for i, n in enumerate(numbers) if i < last and stages.get(n, BACKLOG) == BACKLOG]


def plan(module, numbers: list[str]) -> OrderPlan:
    """`numbers` against the board as `module` reads it. A module that cannot say where its cards
    are (a double, an add-on's written before this) is an unread board: the order is staged as it
    was said, and what the yes writes is the module's to judge. Never raises."""
    asked = list(dict.fromkeys(canonical_ref(n) for n in numbers if canonical_ref(n)))
    found = where(module, asked)
    if found is None:
        return OrderPlan(asked, read=False)
    there = [found[n] for n in asked]
    elsewhere = [(ref, column) for ref, stage, column in there
                 if stage not in (QUEUE, BACKLOG, "")]
    stages = {ref: stage or BACKLOG for ref, stage, _column in there
              if stage in (QUEUE, BACKLOG, "")}
    return OrderPlan(list(stages), to_queue=ahead_of_the_queue(list(stages), stages),
                     queued=QUEUE in stages.values(), elsewhere=elsewhere)


def where(module, asked: list[str]) -> dict[str, tuple[str, str, str]] | None:
    """`{card: (as the board spells it, its stage, its column)}` for every card of `asked`, or None
    when the board could not be read or the module cannot say."""
    asks = getattr(module, "where_cards_are", None)
    if not callable(asks):
        return None
    try:
        found = asks(asked)
    except Exception as exc:  # noqa: BLE001 — unread is said as unread, never as "in the backlog"
        log.warning("BEEVERFORGE_QUEUE_ORDER_UNREAD the board could not be read to see where cards "
                    "are (%s) — what was asked is staged as it was said", str(exc)[:160])
        return None
    return {n: found.get(n, (n, "", "")) for n in asked} if isinstance(found, dict) else None


def _is_queued(module, card: str) -> bool:
    """Whether the board SAYS `card` is in the queue — False when it could not be read."""
    found = where(module, [card])
    return found is not None and found[card][1] == QUEUE


def sentence(line: str) -> str:
    """`line` as a sentence of its own: the reasons are written to follow a colon."""
    text = line.strip()
    return (text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) else ".")
            if text else "")


# ── which cards, and where ─────────────────────────────────────────────────────────────────────

def _tickets(module) -> list | None:
    """The whole board as `module` reads it — None when it could not, or the module has no such
    read (a double, an add-on's written before this)."""
    read = getattr(module, "_read_board", None)
    if not callable(read):
        return None
    try:
        tickets, error = read(whole=True)
    except Exception as exc:  # noqa: BLE001 — unread, said by the caller
        tickets, error = None, str(exc)
    if error or tickets is None:
        log.warning("BEEVERFORGE_QUEUE_SELECT_UNREAD the board could not be read to see which "
                    "cards were asked for (%s)", str(error)[:160])
        return None
    return list(tickets)


# ── what a person's own message asks to put in the queue ──────────────────────────────────────

#: A REQUEST TO PUT CARDS IN THE QUEUE, in a person's words: a verb that puts, then where — the
#: queue, first, next. "Put #14 in the queue", "start with #14", "põe o #14 na fila", "mete o #14
#: em primeiro", "começa pelo #14". Read by the platform to compare with what the reply staged
#: (`engine._asked_and_not_staged`): a reply that answered one act of two dropped the other.
_PUTS = re.compile(
    r"\b(?:put|add|place|move|queue(?=\s+(?:up\s+)?(?:#|[A-Za-z]\w*-\d|[\w.-]+/))|bump|push|p[oôõ]e|p[oô]r|ponha|coloca|coloque|colocar|mete|"
    r"meta|meter|bota|bote|adiciona|adicione|junta|junte|inclui|inclua|passa|passe)\b"
    r"(?P<rest>[^.?!;\n]{0,80}?)\b(?:in(?:to)? (?:the |your )?queue|on the queue|first|next|"
    r"at the (?:top|front|end)|na fila|para a fila|em primeiro|à frente|no topo|no fim da fila)\b"
    r"|\b(?:start|begin|go on) with\b(?P<start>[^.?!;\n]{0,40})"
    r"|\b(?:começa|comece|começar|arranca|arranque|avança|avance)\s+(?:pelo|pela|com o|com a|"
    r"com)\b(?P<begin>[^.?!;\n]{0,40})", re.IGNORECASE)
#: A card the request names: `#14`, `acme/web#1`, `CONT-14`, or a bare number right after "o",
#: "card" or a comma — never one that counts ("os 3 cartões").
_ASKED_CARD = re.compile(
    r"(?<![\w/#])(?P<ref>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#\d{1,12}|#\d{1,12}"
    r"|[A-Z][A-Z0-9_]*-\d{1,12})"
    r"|(?:\b(?:o|a|os|as|card|cards|cartão|cartões|ticket|e|and)|,)\s+(?P<bare>\d{1,12})\b"
    r"(?!\s*(?:cart|card|ite|tick|coisa|thing|vez|dia|hora|min))", re.IGNORECASE)
#: …and a card named as where the others go, or as what they wait for, is not asked for itself.
_ANCHORED = re.compile(r"(?:after|before|behind|ahead of|for|on|depois d[oa]s?|antes d[oa]s?|"
                       r"a seguir a[os]?|após|pelo|pela|por|de|do|da)\s+(?:o |a |card |cartão )?$",
                       re.IGNORECASE)
_THE_QUEUE = re.compile(r"\b(?:queue|fila)\b", re.IGNORECASE)
_NOT = re.compile(r"\b(?:don't|do not|never|não|nunca|nem)\s+(?:\w+\s+){0,2}$", re.IGNORECASE)
#: A question that is a request ("can you put #14 in the queue?") — any other question asks.
_ASKS_FOR = re.compile(r"^\W*(?:can|could|would|will) you\b|^\W*(?:pode|podes|podia|podias|"
                       r"consegue|consegues|dá para|dava para)\b", re.IGNORECASE)


def asked_to_queue(text: str) -> list[str]:
    """The cards `text` — a PERSON'S message — asks to put in the queue, in the order written, each
    as `canonical_ref` spells it; `[]` for none. Narrow on purpose: a verb that puts and where it
    puts, never a mention; a card named as the place of another ("after #7") or as what it waits
    for is not asked for itself; a negation, or a question that is no request, asks nothing."""
    found: list[str] = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", str(text or "")):
        if sentence.rstrip(" \t*_\"'”»)").endswith("?") and not _ASKS_FOR.search(sentence):
            continue
        for m in _PUTS.finditer(sentence):
            if _NOT.search(sentence[:m.start()]):
                continue
            group = "rest" if m.group("rest") is not None else (
                "start" if m.group("start") is not None else "begin")
            if group == "rest" and not _THE_QUEUE.search(sentence):
                # "put #9 first" alone may be an order of the backlog (`[[ORDEM]]`)
                continue
            # from the verb on: a card named before it is not what it puts
            span = sentence[m.start():m.end()] if group == "rest" else m.group(group) or ""
            for card in _ASKED_CARD.finditer(span):
                which = "ref" if card.group("ref") else "bare"
                if _ANCHORED.search(span[:card.start(which)][-24:]):
                    continue
                found.append(canonical_ref(card.group(which)))
    return list(dict.fromkeys(r for r in found if r))


def staged(moves: list[dict], *, channel: str, limit: int) -> dict:
    """`moves` as the entry one yes is asked for: at most `limit` cards (`numbers`, with the place
    of a single move at the top and each one in `moves` when there are several), and `rest` the
    moves of the cards past it, `more` their names — asked next, never left out unsaid."""
    now, rest, room = [], [], limit
    for move in moves:
        here, later = move["numbers"][:room], move["numbers"][room:]
        room -= len(here)
        if here:
            now.append({**move, "numbers": here})
        if later:
            rest.append({**move, "numbers": later, "continues": bool(here)})
    entry = {"kind": "queue", "named": True, "channel": channel,
             "numbers": [n for m in now for n in m["numbers"]],
             "place": now[0]["place"], "anchor": now[0]["anchor"]}
    if len(now) > 1:
        entry["moves"] = now
    if rest:
        entry.update(rest=rest, more=[n for m in rest for n in m["numbers"]])
    return entry


def moves_of(entry: dict) -> list[dict]:
    """The moves a yes to `entry` makes — one, for an entry of one place."""
    return [dict(m) for m in entry.get("moves") or ()] or [
        {"numbers": [str(n) for n in entry["numbers"]], "place": str(entry.get("place") or LAST),
         "anchor": str(entry.get("anchor") or "")}]


def rest_of(entry: dict, done: list[Outcome]) -> list[dict]:
    """The moves still to ask for after `entry` was performed. A move cut in two goes on after the
    last of its cards that went in: asked "first" again, the second half would go ahead of the
    first."""
    rest = [dict(m) for m in entry.get("rest") or ()]
    if rest and rest[0].pop("continues", False) and rest[0]["place"] not in (ADD, LAST):
        mine = set(moves_of(entry)[-1]["numbers"])
        went = [c.ref for c in done if c.queued and c.ref in mine]
        if went:
            rest[0].update(place=AFTER, anchor=went[-1])
    for move in rest:
        move.pop("continues", None)
    return rest


# ── what a person is asked ─────────────────────────────────────────────────────────────────────

def ask_to_queue_text(entry: dict, module, language, *, decided=None) -> str:
    """The question before cards go in the queue: which, one by one when there are several, where,
    what each still waits for, the check, and that it spends — and, past the bound of one yes, how
    many this one queues and which come after it."""
    from beeverforge.techlead import sight

    tickets = _tickets(module) or []
    titles = {canonical_ref(t.number): str(t.title or "") for t in tickets}
    parts = []
    for move in moves_of(entry):
        numbers = move["numbers"]
        key = LAST if move["place"] == ADD else move["place"]
        parts.append(say(f"ask.{key}", language, cards=listed(numbers),
                         anchor=ref_label(move["anchor"])))
        if len(numbers) > 1 and any(titles.get(n) for n in numbers):
            parts[-1] += "\n" + "\n".join(
                f"- {ref_label(n)}" + (f" — {titles[n]}" if titles.get(n) else "")
                for n in numbers)
    waits = sight.still_waits(getattr(module, "project", None), tickets,
                              entry["numbers"], decided=decided) if tickets else {}
    held = [say("ask.waits", language, card=ref_label(n), deps=listed(waits[n][0]))
            for n in entry["numbers"] if waits.get(n, ([], []))[0]]
    if held:
        parts.append("\n".join(held))
    more = entry.get("more") or []
    if more:
        n = len(entry["numbers"])
        parts.append(say("ask.page", language, n=n, total=n + len(more), m=len(more),
                         cards=listed(more)))
    parts.append(say("ask.spends", language))
    return "\n\n".join(parts) if len(parts) > 2 or "\n" in parts[0] else " ".join(parts)


# ── doing it ───────────────────────────────────────────────────────────────────────────────────

@dataclass
class Outcome:
    """What one card came to: `queued` whether it is in the queue now, `moved` whether anything of
    it was written, `why` what kept it from where it was asked — "" when it is there."""

    ref: str
    queued: bool = False
    moved: bool = False
    why: str = ""
    #: whether it was in the queue before the yes
    already: bool = False
    #: whether `why` is what somebody decided (`techlead_asks.DECIDED`), or what went wrong
    refused: bool = False


def _ask(row: str, project, card: str, *, by: str, **where: str) -> dict:
    """One ask to the Tech Lead through its row, answered as the row's data. Never raises."""
    from beeverforge import actions
    from beeverforge.actions.base import Actor
    from beeverforge.product.door import _run

    try:
        from beeverforge.policy.vocabulary import REQUESTER

        got = _run(actions.perform(row, by=Actor(id=by, via="product",
                                                 roles=frozenset({REQUESTER})),
                                   project=getattr(project, "name", ""), card=f"#{card}", **where))
    except Exception as exc:  # noqa: BLE001 — said to the person, in their language
        log.warning("BEEVERFORGE_QUEUE_ASK_FAILED row=%s card=%s (%s)", row, card, str(exc)[:160])
        return {"ok": False, "outcome": "unasked", "said": ""}
    data = dict(getattr(got, "data", None) or {})
    data.setdefault("said", str(getattr(got, "message", "") or ""))
    # THE ANSWER'S OWN `ok`, and a row that refused before it was asked has none
    data["ok"] = bool(getattr(got, "ok", False)) and bool(data.get("ok", False))
    return data


def _why(answer: dict, language) -> str:
    """The reason alone: the sentence it goes in says that the card did not go in the queue."""
    from beeverforge.product import techlead_asks

    said = str(answer.get("said") or "").strip()
    said = said.removeprefix(techlead_asks.refused_head(language)).strip()
    return said or say("unasked" if answer.get("outcome") == "unasked" else "no_reason", language)


#: How many cards are asked of the Tech Lead at once: each ask reads the board and the floor, and
#: answers alone; their order is written after (`put_in_queue`), one by one.
SIDE_BY_SIDE = 4


def queue_each(project, numbers, *, by: str, language) -> list[Outcome]:
    """Each card asked of the Tech Lead, SIDE BY SIDE (the asks are independent; measured one by
    one they cost the read of the board each time): queued, already there, or why not, in the
    order given."""
    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    from beeverforge.product.techlead_asks import DECIDED

    def ask(number):
        return contextvars.copy_context().run(
            _ask, "product_ask_queue", project, number, by=by, language=str(language or ""))

    with ThreadPoolExecutor(max_workers=max(1, min(SIDE_BY_SIDE, len(numbers)))) as pool:
        answers = list(pool.map(ask, numbers))
    out = []
    for number, answer in zip(numbers, answers, strict=True):
        ok = bool(answer.get("ok"))
        out.append(Outcome(ref=number, queued=ok,
                           moved=ok and answer.get("outcome") != "already",
                           already=answer.get("outcome") == "already",
                           refused=not ok and answer.get("outcome") in DECIDED,
                           why="" if ok else _why(answer, language)))
    return out


def put_in_queue(project, numbers, *, place: str, anchor: str, by: str,
                 language) -> list[Outcome]:
    """`numbers` in the queue, where the person asked: each one asked of the Tech Lead, then the
    first of them given its place and each next one put right after the one before it. A card whose
    place the Tech Lead or the board refused stays in the queue, with the reason.

    AT THE END IS WRITTEN TOO (`_the_end`): a board that keeps a card's rank when it changes column
    drops it anywhere, and it then started ahead of cards approved before it."""
    from beeverforge.product.techlead_asks import DECIDED

    done = queue_each(project, numbers, by=by, language=language)
    going = [c for c in done if c.queued and not (place == ADD and c.already)]
    if place in (ADD, LAST) and going:
        place, anchor, there = _the_end(project, [c.ref for c in going])
        if there:
            return done
        if not place:
            for card in going:
                card.why = say("end_unread", language)
            return done
    previous = ""
    for card in going:
        if previous:
            side = {"after": previous}
        elif place in (BEFORE, AFTER):
            side = {place: anchor} if anchor else {}    # none: the first stays, the rest follow it
        else:
            starts = starting_order(project)
            if starts is None:
                card.why = say("queue_unread", language)
            others = [r for r in starts or () if r not in numbers]
            side = {"before": others[0]} if others else {}
        previous = card.ref
        if not side:
            continue
        answer = _ask("product_ask_reorder", project, card.ref, by=by,
                      language=str(language or ""), **side)
        if not answer.get("ok"):
            card.refused = answer.get("outcome") in DECIDED
            card.why = (say("no_such_anchor", language, anchor=ref_label(anchor))
                        if answer.get("outcome") == "invalid" else _why(answer, language))
        else:
            card.moved = card.moved or answer.get("outcome") == "moved"
    return done


def _the_end(project, going: list[str]) -> tuple[str, str, bool]:
    """`(AFTER, the last of the other cards of the queue, whether `going` is there already)` by
    the board's own column, read now — `("", "", False)` when it could not be read. A card that
    waits for one of `going` is passed over: nothing is put after a card that waits for it."""
    from beeverforge.runtime.waits import waits_of

    found = _read_queue(project)
    if found is None:
        return "", "", False
    column = [canonical_ref(r) for r in found.column]
    others = [r for r in column if r not in going]
    # THEY WERE QUEUED SIDE BY SIDE, so among themselves they stand as each one landed: they are
    # there only when the column holds them in the order they were asked in
    in_order = [r for r in column if r in going] == going
    if in_order and column == [*others, *going]:
        return AFTER, "", True
    if not others:
        return AFTER, "", False
    waits = {canonical_ref(c.id): {canonical_ref(w) for w in waits_of(c)} for c in found.cards}
    free = [r for r in others if not waits.get(r, set()) & set(going)]
    return AFTER, free[-1] if free else "", not free and in_order


def starting_order(project) -> list[str] | None:
    """The queued cards that have a number, in the order they start — None when the queue could
    not be read, which is never an empty one."""
    found = _queue(project)
    return None if found is None else [r for r, place in found if getattr(place, "position", None)]


def places_told(project) -> dict[str, str]:
    """The place of every queued card, as a role is told it: IN THE ORDER THEY START, the one
    `queue_said` says — counted as the board is read, a person was told four times that a card was
    first when it was second — and none for one that something holds. RAISES when unread: a caller
    then says nothing of the queue, never that a card is out of it."""
    found = _queue(project)
    if found is None:
        raise RuntimeError("the queue could not be read")
    starts = [r for r, place in found if getattr(place, "position", None)]
    # THE SIZE OF THE QUEUE BESIDE THE PLACE: "place 4 of 4" was told as a queue of four, with
    # seven cards in it, three of them waiting for others
    whole = str(len(starts)) if len(starts) == len(found) else (
        f"the {len(starts)} that can start, in a queue of {len(found)}")
    return {ref: f"place {starts.index(ref) + 1} of {whole}" if ref in starts else
            _held_line(ref, place, "en", short=True) or "with no place yet"
            for ref, place in found}


def _read_queue(project):
    """`sight.queue` out of the board read, or None when it could not be read."""
    from beeverforge.techlead import sight

    try:
        found = sight.queue(project, from_the_board=True)
    except Exception as exc:  # noqa: BLE001 — unread, never an empty queue
        log.info("BEEVERFORGE_QUEUE_READBACK_UNREAD the queue could not be read back (%s)",
                 str(exc)[:160])
        return None
    return None if found.cards is None else found


def _queue(project, found=None) -> list[tuple[str, object]] | None:
    """Every queued card with its place, IN THE ORDER THEY START — the one order the board, the
    pickup and the Tech Lead say (`sight.queue`, T6) — the ones that wait last; None unread."""
    from beeverforge.techlead import sight

    found = found or _read_queue(project)
    if found is None:
        return None
    refs = [canonical_ref(c.id) for c in found.cards]
    return [(r, found.place(r)) for r in sight.in_the_order_they_start(found, refs)]


def backlog_now(module) -> list[str] | None:
    """The backlog as the board holds it, top first — None when it could not be read, or `module`
    cannot say."""
    read = getattr(module, "backlog_order", None)
    now = read() if callable(read) else None
    return now if isinstance(now, list) else None


# ── what is said after ─────────────────────────────────────────────────────────────────────────

def _cut(refs: list[str], language) -> str:
    return _bounded([ref_label(r) for r in refs], language)


def _bounded(said: list[str], language) -> str:
    """The first `NAMED_MAX` of `said`, and how many more there are."""
    if len(said) <= NAMED_MAX:
        return ", ".join(said)
    return say("more", language, order=", ".join(said[:NAMED_MAX]), n=len(said) - NAMED_MAX)


def queue_said(project, language, *, about=()) -> str:
    """THE QUEUE AS IT IS NOW, read back, WHOLE — every card that starts in the order it starts, for
    each card of `about` with no number what it waits for, and the others with none in one clause,
    each with what holds it. The board's own order is said too when it is not the order they start
    in. `""` when it could not be read, and never for a queue with no card: told as unread, a
    person was answered twice that it could not be seen."""
    found = _read_queue(project)
    if found is None:
        return ""
    read = _queue(project, found)
    if not read:        # …with cards an act has just put there it is a read that is behind
        return "" if about else say("queue.empty", language)
    numbered = [r for r, place in read if getattr(place, "position", None)]
    lines = [say("queue", language, order=listed(numbered))] if numbered else []
    waiting = []
    for ref, place in read:
        if ref in numbered:
            continue
        if ref not in about:
            waiting.append(_held_line(ref, place, language, short=True) or ref_label(ref))
        elif _held_line(ref, place, language):
            lines.append(_held_line(ref, place, language))
    if waiting:
        lines.append(say("queue.waiting", language, order=_bounded(waiting, language)))
    column = [canonical_ref(r) for r in found.column]
    starts = [r for r, _place in read]
    if sorted(column) == sorted(starts) and column != starts:
        lines.append(say("queue.stored", language, order=listed(column)))
    return "\n".join(lines)


def _held_line(ref: str, place, language, *, short: bool = False) -> str:
    """Why the queued card `ref` has no number, as the queue read back says it — `""` when nothing
    holds it. A start door's reason is said again in the person's language (`startable`)."""
    from beeverforge.runtime import startable

    held = list(getattr(place, "held_by", ()) or ())
    lacks = list(getattr(place, "needs_label", ()) or ())
    turned = startable.said_again(place, language)
    end = ".short" if short else ""
    if turned:
        return say(f"turned{end}", language, card=ref_label(ref), why=turned)
    if held:
        return say(f"waits{end}", language, card=ref_label(ref), deps=listed(held))
    if lacks:
        return say(f"label{end}", language, card=ref_label(ref), labels=", ".join(lacks))
    return ""


def order_said(project, module, language, *, stages: set[str], about=()) -> str:
    """The columns an order touched, each AS THE BOARD HOLDS IT NOW. `""` when a column of them
    could not be read: a half of the truth is not said as the whole."""
    parts = []
    if QUEUE in stages:
        parts.append(queue_said(project, language, about=about))
    if BACKLOG in stages:
        now = backlog_now(module)
        parts.append(say("backlog", language, order=_cut(now, language)) if now else "")
    return "\n".join(parts) if parts and all(parts) else ""
