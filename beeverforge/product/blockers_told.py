"""WHAT HOLDS THE PRODUCT, AS THE PRODUCT OWNER IS TOLD IT (`product/blockers.py`), for one answer.

THE SAME LIST THE PAGE SHOWS, read for the person the turn answers: the role is not left to work it
out from the board's columns, which read a stopped card "in progress". And the conversation's first
answer of the day opens with what is in this person's hands: nobody has to know to ask.

ONCE PER MODULE, which is once per turn, like the briefing (`module._the_briefing`). It asks the
network nothing the turn has not just asked: the engine's list is the one the parked cards were read
from, the board is its snapshot, and the repositories are the ones this turn mounted. NEVER RAISES.
"""

from __future__ import annotations

import logging

from beeverforge.product import blockers, intents

log = logging.getLogger("beeverforge.product.blockers_told")

#: How many items the prompt carries, and the most one of their texts takes. The count of the rest
#: is said, with where they are.
TOLD = 8
_TEXT = 220

_HEAD = ("# What is holding work now (the Needs Business Review list the product's page shows, "
         "read for this message)")
_RULE = ("Asked whether anything is blocked, stuck, waiting or missing, answer from THIS list "
         "alone, in business words: what it is, who acts, what comes next. It wins over a column "
         "of the board and over anything said earlier in this conversation. An item the factory "
         "or the Tech Lead is settling asks nothing of anybody: say so when asked, never as a "
         "problem the person has.")
_OPENS = ("THIS IS YOUR FIRST ANSWER OF THE DAY IN THIS CONVERSATION, and {n} thing(s) below wait "
          "for the person you are answering. Open with them, in one or two sentences and before "
          "anything else: what each is and what they have to do. Then answer what they said.")
_GROUP = {blockers.YOU: "waits for THE PERSON YOU ARE ANSWERING",
          blockers.OTHERS: "waits for SOMEBODY ELSE",
          blockers.HANDLED: "being settled, nothing is asked of anybody"}


def for_the_role(module) -> list[str]:
    """The prompt's section for the answer `module` is making — `[]` for a pass that answers
    nobody."""
    if not hasattr(module, "_facts_for"):
        return []
    if "_blocked_told" not in vars(module):
        try:
            module._blocked_told = _section(module)
        except Exception:  # the answer stands without the list, and says that it could not look
            log.warning("%s project=%s the product owner answers without the list",
                        blockers.UNREAD, getattr(module.project, "name", "?"), exc_info=True)
            module._blocked_told = [
                "", _HEAD, "", "It could not be read. Asked whether anything is blocked, say that "
                "you could not look just now; never that nothing is."]
    return module._blocked_told


def _read_of(module):
    """The Needs Business Review list for this turn, read once: the facts the role is handed and
    the list the platform writes under its reply are the same read."""
    if "_the_list_read" not in vars(module):
        module._the_list_read = blockers.now(
            module.project, language=getattr(module.project, "language", None),
            by=_reader(module), repositories=_not_mounted(module))
    return module._the_list_read


def _section(module) -> list[str]:
    read = _read_of(module)
    asked = intents.asks_what_needs(str(getattr(module, "_question", "") or ""))
    if asked == intents.TECH_INTERVENTION:
        return _withheld(module, "\n".join(_tech_intervention(module))).split("\n")
    lines = ["", _HEAD, "", _RULE, ""]
    if asked == intents.BUSINESS_REVIEW:
        lines += _business_review(module, read)
        return _withheld(module, "\n".join(lines)).split("\n")
    about = _cards_asked_about(module)
    if about:
        # A QUESTION ABOUT ONE CARD IS ANSWERED FROM THAT CARD: what holds it, and what holds the
        # cards it waits for. The day's list and the troubles of the other cards are not in the
        # facts at all — a reply to "where is #12?" listed the failed deliveries of its neighbours
        return _withheld(module, "\n".join(lines + _about_cards(module, read, about))).split("\n")
    if read.counts[blockers.YOU] and not _about_a_card(module) and _first_of_the_day(module):
        lines += [_OPENS.format(n=read.counts[blockers.YOU]), ""]
    if read.nothing:
        lines.append("Nothing is holding work now.")
    lines += [_line(item) for item in read.items[:TOLD]]
    if len(read.items) > TOLD:
        lines.append(f"- …and {len(read.items) - TOLD} more, on the Needs Business Review list: "
                     "say how many there are, and that asked what needs a business review they "
                     "are all given.")
    lines += _closed_outside(module, read)
    if read.unread:
        lines.append("COULD NOT BE READ, so never say that nothing is blocked: "
                     + " ".join(read.as_data(getattr(module.project, "language", None))[
                         "unread_said"]))
    return _withheld(module, "\n".join(lines)).split("\n")


#: How many closed requests to somebody outside the prompt carries, the newest first.
CLOSED_TOLD = 3
_CLOSED_HEAD = ("Requests to somebody outside that were recorded and then MARKED DONE — they left "
                "the list above because they are closed, and they were recorded: when asked "
                "whether a request was registered, answer from these lines, never from the list "
                "alone.")


def _closed_outside(module, read) -> list[str]:
    """The requests somebody outside had to answer that were closed since, one line each, newest
    first (`outside.told`): a request leaves the list when it is marked done, and a role that saw
    only the list said that nothing was recorded. `[]` when none was closed, and when the ledger
    could not be read (the list already says what could not be read)."""
    from beeverforge.product import outside

    try:
        closed = [o for o in outside.history(module.project) if o.closed][-CLOSED_TOLD:]
        if not closed:
            return []
        said = outside.told_each(module.project, closed)
    except Exception as exc:  # noqa: BLE001 — the answer stands without them
        log.warning("%s project=%s the closed requests could not be read (%s)", blockers.UNREAD,
                    getattr(module.project, "name", "?"), str(exc)[:160])
        return []
    return ["", _CLOSED_HEAD, *(f"- {_short(x)}" for x in reversed(said))]


def _line(item: blockers.Blocker) -> str:
    """One item, on one line: whose it is, what, why, what ends it or comes next."""
    said = [f"- [{_GROUP[item.group]}] {_short(item.what)}", _short(item.why)]
    if item.group != blockers.YOU and item.who:
        said.append(f"Who acts: {_short(item.who)}.")
    if item.next:
        said.append(f"Next: {_short(item.next)}")
    mine = [a["label"] for a in item.acts if a["may"]]
    if item.group == blockers.YOU and mine:
        said.append("On the page they can: " + ", ".join(f"“{label}”" for label in mine) + ".")
    if item.holds:
        said.append(f"Cards behind it: {len(item.holds)}.")
    if item.lane:
        said.append("Nothing else starts until it moves.")
    if item.since:
        said.append(f"Since {item.since[:10]}.")
    return " ".join(x for x in said if x)


def _short(text: str) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= _TEXT else flat[:_TEXT].rstrip() + "…"


def _cards_asked_about(module) -> list[str]:
    """The cards a question about cards asks of — where each is, whether it started, what
    happened on it — in the order asked; `[]` for any other message, and for one that also asks
    for a list."""
    from beeverforge.product import board_claims

    wanted = board_claims.asked(str(getattr(module, "_question", "") or ""))
    if wanted.queue or wanted.approval:
        return []
    return list(dict.fromkeys([*wanted.story, *wanted.states, *wanted.places]))


def _about_cards(module, read, cards: list[str]) -> list[str]:
    """What holds the cards asked about and the cards they wait for, and nothing of another."""
    from beeverforge.contracts.refs import canonical_ref

    near = {canonical_ref(c) for c in cards}
    for card in cards:
        try:
            near |= {canonical_ref(w) for w in module.waits_held(canonical_ref(card)) or ()}
        except Exception as exc:  # noqa: BLE001 — the card's own items are still said
            log.info("what #%s waits for could not be read for its answer (%s)", card,
                     str(exc)[:120])
    mine = [i for i in read.items if i.card and canonical_ref(str(i.card)) in near]
    shown = ", ".join(f"#{canonical_ref(c)}" for c in cards)
    if not mine:
        return [f"Nothing on the Needs Business Review list holds {shown}, "
                "nor a card it waits for."]
    lines = [f"What holds {shown}, and the cards it waits for (nothing else is in this answer):"]
    lines += [_line(item) for item in mine[:TOLD]]
    if read.unread:
        lines.append("COULD NOT BE READ, so never say that nothing holds the card: " + " ".join(
            read.as_data(None)["unread_said"]))
    return lines


def _about_a_card(module) -> bool:
    """Whether the message asks about a card — where it is, whether it started, what happened on
    it. Such a reply never OPENS with what waits for the person ("7 things wait for you"): they
    asked about one card, and that is what the first sentence answers. The list is still below, for
    the question that asks for it."""
    from beeverforge.product import board_claims

    wanted = board_claims.asked(str(getattr(module, "_question", "") or ""))
    return bool(wanted.story or wanted.states or wanted.places)


def _reader(module):
    """Who the turn answers, as the acts know them: the floor is theirs when they run it."""
    from beeverforge.actions.base import Actor
    from beeverforge.identity.base import Subject
    from beeverforge.policy import authz
    from beeverforge.policy.vocabulary import OPERATOR

    who = str(getattr(module, "_facts_for", "") or "")
    via = str(getattr(module, "_facts_via", "") or "") or "api"
    runs_it = bool(who) and authz.is_admin(Subject(id=who, via=via), module.project,
                                           scope=authz.FLOOR)
    return Actor(id=who, display=who, via=via, admin=runs_it,
                 roles=frozenset({OPERATOR}) if runs_it else frozenset())


def _not_mounted(module) -> dict[str, str]:
    """The product's repositories this turn could not read, as the turn itself found them."""
    from beeverforge.ops.impediment import PRODUCT_NO_CODE

    missing = [f"{m.repo}: {m.why}" for m in module.mounts() or () if not m.path]
    return {PRODUCT_NO_CODE: "; ".join(missing)} if missing else {}


def _first_of_the_day(module) -> bool:
    """Whether nothing was answered in this conversation today, in the product's own day. False
    where there is no conversation, or it could not be read: what waits is still in the list."""
    from beeverforge.memory import transcript
    from beeverforge.product import clock

    conversation = str(getattr(module, "_conversation", "") or "")
    if not conversation:
        return False
    zone, _name = clock.zone_of(module.project)
    today = clock.stamp(clock.current().isoformat(), zone)[:10]
    try:
        rows = transcript.rows_of(module.project, conversation)
    except Exception as exc:  # noqa: BLE001 — the list is said without the opening
        log.warning("[%s] could not read the conversation for the day's first answer (%s)",
                    getattr(module.project, "name", "?"), str(exc)[:160])
        return False
    return not any(str(r.get("role", "")) == "agent"
                   and clock.stamp(str(r.get("ts", "")), zone)[:10] == today for r in rows)


def _withheld(module, text: str) -> str:
    """THE FILES' OWN RULE (`model.finish`): nobody is named but the person being answered, and no
    credential or spend is carried. The page, which each person opens for themselves, names them."""
    from beeverforge.product.model import Names, finish

    model = vars(module).get("_product_model")
    people = [*(getattr(model, "people", ()) or ()),
              *(getattr(module.project, "admins", None) or []),
              *(getattr(getattr(module.project, "product", None), "admins", None) or [])]
    return finish(text, Names([str(p) for p in people],
                              speaker=str(getattr(module, "_facts_for", "") or "")))


# ── THE TURN THAT ASKS WHAT NEEDS A BUSINESS REVIEW: the list whole, composed here ───────────────

_ASKED_BUSINESS = (
    "THE PERSON ASKED WHAT NEEDS A BUSINESS REVIEW. THE PLATFORM WRITES THE WHOLE LIST UNDER YOUR "
    "REPLY: the count and every item, grouped as the list groups them. Write ONLY a short opening "
    "sentence that answers them and says what to do first, if anything. Never list, count, group "
    "or name an item yourself, and never regroup them by kind, by card or by who moves them: "
    "whatever you list is dropped. Call the list Needs Business Review. The facts below are what "
    "the platform writes.")
#: Said when the question called the list by a name it had before. The answer just gives the list.
_OLD_NAME = {
    "en": "The person called this list by its old name, \"needs action\": it is the same list as "
          "Needs Business Review. Give the list at once, without correcting the name and without "
          "saying that no such list exists.",
    "pt-BR": "A pessoa chamou esta lista pelo nome antigo, \"needs action\": é a mesma lista "
             "Needs Business Review. Dê a lista de uma vez, sem corrigir o nome e sem dizer que "
             "essa lista não existe."}
_YOU = {blockers.YOU: "wait for the person you are answering",
        blockers.HANDLED: "are being settled, nothing is asked of anybody",
        blockers.OTHERS: "wait for somebody else"}
_NOBODY = {blockers.YOU: "the person you are answering",
           blockers.HANDLED: "the factory or the Tech Lead", blockers.OTHERS: "somebody else"}


def _business_review(module, read) -> list[str]:
    """The Needs Business Review list WHOLE for the turn that asks for it: the count is the list's
    count, every item has its line, and the lines are the platform's, so the role retells them
    and has nothing to invent. Nothing outside the list is added, which is why the closed
    requests are not here."""
    said = [_ASKED_BUSINESS, ""]
    if intents.uses_the_old_name_of_the_business_list(str(getattr(module, "_question", "") or "")):
        from beeverforge.product.voice import _pick

        said += [_pick(_OLD_NAME, getattr(module.project, "language", None)), ""]
    if not read.items:
        said.append("Needs Business Review is empty: nothing is holding work now."
                    if not read.unread else "Needs Business Review is empty of what could be read.")
    else:
        parts = ", ".join(f"{n} {_YOU[g]}" for g, n in read.counts.items() if n)
        said.append(f"COUNT: {len(read.items)} item(s) on Needs Business Review: {parts}.")
        for group in blockers.GROUPS:
            mine = [i for i in read.items if i.group == group]
            if mine:
                said += ["", f"{len(mine)} {_YOU[group]}:",
                         *(_whole_line(i) for i in mine)]
    if read.unread:
        said.append("COULD NOT BE READ, so never say that nothing is blocked: " + " ".join(
            read.as_data(None)["unread_said"]))
    return said


def _whole_line(item: blockers.Blocker) -> str:
    named = [f"card #{item.card}" if str(item.card).isdigit() else f"card {item.card}"
             if item.card else "", f"requirement {item.requirement}" if item.requirement else ""]
    what = _short(item.what)
    tags = ", ".join(x for x in named if x and x.split()[-1] not in what)
    who = _short(item.who) or _NOBODY[item.group]
    return (f"- {what}" + (f" ({tags})" if tags else "") + (f". {_short(item.why)}"
                                                           if item.why else "")
            + f" Who moves it: {who}.").replace("..", ".")


# ── THE TURN THAT ASKS WHAT NEEDS TECH INTERVENTION: the board's column, and only it ─────────────

_ASKED_TECH = (
    "THE PERSON ASKED WHAT NEEDS TECH INTERVENTION: the board's Needs Tech Intervention column, "
    "the cards whose job stopped and need the technical side. THE PLATFORM WRITES THE CARDS UNDER "
    "YOUR REPLY, each with why it stopped and what moves it: write ONLY a short opening sentence, "
    "and never list or count a card yourself. The operators' notices are not this list: "
    "they belong to Needs Business Review, so never name them here. A card that is first in To do "
    "is not stopped.")
_EMPTY = {"en": "No card is in Needs Tech Intervention.",
          "pt-BR": "Nenhum cartão está em Needs Tech Intervention."}
_UNREAD = {"en": "The board could not be read for this message: say that you could not look, "
                 "never that the column is empty.",
           "pt-BR": "O quadro não pôde ser lido para esta mensagem: diga que não conseguiu olhar, "
                    "nunca que a coluna está vazia."}


def _tech_rows(module):
    """`None` when the board could not be read, else `[(ref, title, why it stopped, what moves
    it)]` for each card in Needs Tech Intervention — the platform's reading, in its words: `why`
    and the answers are the record's, and "" says it is not on record."""
    from beeverforge.product import board_claims

    board = board_claims.read(module)
    if board is None:
        return None
    cards = sorted((ref for ref, stage in board.stages.items()
                    if stage == "needs_action" and board.kinds.get(ref) != "closed"),
                   key=lambda r: int(r) if str(r).isdigit() else 0)
    titles = _titles(module)
    states = (getattr(vars(module).get("_product_model"), "now", None) or {})
    states = (states.get(getattr(module.project, "name", "")) or {}).get("states") or {}
    parked = {}
    for found in (vars(module).get("_parked_read") or {}).values():
        parked.update(found or {})
    rows = []
    for ref in cards:
        held = parked.get(ref) or parked.get(f"#{ref}")
        rows.append((ref, _short(titles.get(ref, "")),
                     _short((states.get(ref) or {}).get("said") or ""),
                     list(held.asks) if held and held.asks else []))
    return rows


def _tech_intervention(module) -> list[str]:
    from beeverforge.product.voice import _pick

    language = getattr(module.project, "language", None)
    lines = ["", "# What needs tech intervention now (the board's column, read for this message)",
             "", _ASKED_TECH, ""]
    rows = _tech_rows(module)
    if rows is None:
        return lines + [_pick(_UNREAD, language)]
    if not rows:
        return lines + ["Say, in the person's language: " + _pick(_EMPTY, language)]
    lines.append(f"COUNT: {len(rows)} card(s) in Needs Tech Intervention.")
    for ref, title, stopped, asks in rows:
        moves = (("an answer, one of: " + ", ".join(asks)) if asks
                 else "a resume or a skip by the technical side, from the card's page")
        lines.append(f"- #{ref} {title}: {stopped or 'why it stopped is not on record'} "
                     f"What moves it: {moves}.".replace("  ", " "))
    return lines


def _titles(module) -> dict[str, str]:
    out: dict[str, str] = {}
    model = vars(module).get("_product_model")
    for history in (getattr(model, "history", None) or {}).values():
        for card in ((history or {}).get("board") or {}).get("cards") or []:
            out[str(card.get("ref"))] = str(card.get("title") or "")
    return out


# ── THE LIST, WRITTEN BY THE PLATFORM under the reply, in the person's language ──────────────────
#: The model writes the opening sentence and nothing else of a list: asked twice about the same
#: list, it grouped twelve items as 7 and 5, and as 6 and 6, against the rule it was given.
_LIST_SAID = {
    "en": {
        "business_count": "{n} on Needs Business Review: {parts}.",
        "business_empty": "Needs Business Review is empty: nothing is holding work now.",
        "business_unread": "Part of Needs Business Review could not be read just now: {why}",
        "count_you": "waiting for you",
        "count_handled": "being settled, nothing is asked of anybody",
        "count_others": "waiting for somebody else",
        "tag_card": "card {ref}",
        "tag_requirement": "requirement {ref}",
        "group_" + blockers.YOU: "Waiting for you ({n}):",
        "group_" + blockers.HANDLED: "Being settled, nothing is asked of anybody ({n}):",
        "group_" + blockers.OTHERS: "Waiting for somebody else ({n}):",
        "who": "Who moves it: {who}.",
        "nobody_" + blockers.YOU: "you",
        "nobody_" + blockers.HANDLED: "the factory or the Tech Lead",
        "nobody_" + blockers.OTHERS: "somebody else",
        "tech_count": "{n} card(s) in Needs Tech Intervention:",
        "tech_empty": "No card is in Needs Tech Intervention.",
        "tech_unread": "I could not read the board just now, so I cannot say what is in Needs "
                       "Tech Intervention.",
        "tech_why_unknown": "why it stopped is not on record.",
        "tech_answer": "an answer, one of: {asks}",
        "tech_resume": "a resume or a skip by the technical side, from the card's page",
        "tech_moves": "What moves it: {moves}.",
    },
    "pt-BR": {
        "business_count": "{n} na Needs Business Review: {parts}.",
        "business_empty": "A Needs Business Review está vazia: nada está segurando o trabalho "
                          "agora.",
        "business_unread": "Parte da Needs Business Review não pôde ser lida agora: {why}",
        "count_you": "esperando por você",
        "count_handled": "sendo resolvidos, nada é pedido a ninguém",
        "count_others": "esperando por outra pessoa",
        "tag_card": "cartão {ref}",
        "tag_requirement": "requisito {ref}",
        "group_" + blockers.YOU: "Esperando por você ({n}):",
        "group_" + blockers.HANDLED: "Sendo resolvidos, nada é pedido a ninguém ({n}):",
        "group_" + blockers.OTHERS: "Esperando por outra pessoa ({n}):",
        "who": "Quem move: {who}.",
        "nobody_" + blockers.YOU: "você",
        "nobody_" + blockers.HANDLED: "a fábrica ou o Tech Lead",
        "nobody_" + blockers.OTHERS: "outra pessoa",
        "tech_count": "{n} cartão(ões) na Needs Tech Intervention:",
        "tech_empty": "Nenhum cartão está na Needs Tech Intervention.",
        "tech_unread": "Não consegui ler o quadro agora, então não posso dizer o que está na "
                       "Needs Tech Intervention.",
        "tech_why_unknown": "o motivo da parada não está registrado.",
        "tech_answer": "uma resposta, uma destas: {asks}",
        "tech_resume": "retomar ou pular, pelo lado técnico, na página do cartão",
        "tech_moves": "O que move: {moves}.",
    },
}


def the_list_said(module, language: str | None = None) -> str:
    """THE LIST THE PERSON ASKED FOR, written by the platform: `""` for a message that asks for
    neither list. The count and the items, grouped exactly as the list groups them
    (`blockers.GROUPS`), one line each, in the person's language; the same text for the same list.
    Written under the reply, where the model's own words are only the opening."""
    from beeverforge.product.voice import _pick

    if not hasattr(module, "_facts_for"):
        return ""
    asked = intents.asks_what_needs(str(getattr(module, "_question", "") or ""))
    if not asked:
        return ""
    said = _pick(_LIST_SAID, language)
    try:
        if asked == intents.TECH_INTERVENTION:
            lines = _tech_said(module, said)
        else:
            lines = _business_said(module, said)
    except Exception:  # the opening stands alone, and the facts the role was handed still say it
        log.warning("%s project=%s the list could not be composed under the reply",
                    blockers.UNREAD, getattr(module.project, "name", "?"), exc_info=True)
        return ""
    return _withheld(module, "\n".join(lines))


def _business_said(module, said: dict[str, str]) -> list[str]:
    read = _read_of(module)
    if not read.items:
        return [said["business_empty"] if not read.unread else
                said["business_unread"].format(why=" ".join(read.as_data(None)["unread_said"]))]
    parts = ", ".join(f"{n} {said['count_' + g]}" for g, n in read.counts.items() if n)
    lines = [said["business_count"].format(n=len(read.items), parts=parts)]
    for group in blockers.GROUPS:
        mine = [i for i in read.items if i.group == group]
        if mine:
            lines += ["", said["group_" + group].format(n=len(mine)),
                      *(_whole_said(i, said) for i in mine)]
    if read.unread:
        lines += ["", said["business_unread"].format(
            why=" ".join(read.as_data(None)["unread_said"]))]
    return lines


def _whole_said(item: blockers.Blocker, said: dict[str, str]) -> str:
    ref = f"#{item.card}" if str(item.card).isdigit() else str(item.card or "")
    named = [said["tag_card"].format(ref=ref) if item.card else "",
             said["tag_requirement"].format(ref=item.requirement) if item.requirement else ""]
    what = _short(item.what)
    tags = ", ".join(x for x in named if x and x.split()[-1] not in what)
    who = _short(item.who) or said["nobody_" + item.group]
    return (f"- {what}" + (f" ({tags})" if tags else "") + (f". {_short(item.why)}"
                                                           if item.why else "")
            + " " + said["who"].format(who=who)).replace("..", ".")


def _tech_said(module, said: dict[str, str]) -> list[str]:
    rows = _tech_rows(module)
    if rows is None:
        return [said["tech_unread"]]
    if not rows:
        return [said["tech_empty"]]
    lines = [said["tech_count"].format(n=len(rows))]
    for ref, title, stopped, asks in rows:
        moves = (said["tech_answer"].format(asks=", ".join(asks)) if asks
                 else said["tech_resume"])
        lines.append(f"- #{ref} {title}: {stopped or said['tech_why_unknown']} "
                     + said["tech_moves"].format(moves=moves))
    return [x.replace("  ", " ") for x in lines]
