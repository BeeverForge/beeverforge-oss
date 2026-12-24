"""A STOP THE TECH LEAD'S SESSION DID NOT SETTLE BECOMES A PERSON'S, ONCE, WITH WHAT WAS TRIED
(#1294).

THE WAY OUT OF EVERY STOP IT HAS. The session hears of a stop before any person, so somebody must be
told when it gives it up, when it says that only somebody else can act, and when nobody answers for
an hour: else a session that is dead would hold what everybody used to see.

BY THE ROAD THAT STOP ALWAYS HAD. A job tells its own people (`JobWorkflow.the_lead_says`); a deploy
puts its card in the people's column, as its watch did; a notice becomes the notice it would have
been; what belongs to no card goes to the operators' inbox.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from pathlib import Path

from beeverforge.roles.wakes import DEPLOY, NOTICE, Wake, about_of

log = logging.getLogger("beeverforge.roles")

#: How many of its acts a person is given.
ACTS_TOLD = 8

#: Its acts as a person reads them, by the tool's name. One that is not here says nothing of itself:
#: it read, or it is the act that hands the stop over.
_DID = {
    "en": {"run_checks_again": "ran the failed checks again", "carry_on": "let the work go on",
           "give_back": "sent it back to the builder", "correct_card": "corrected the card",
           "merge": "let the change in", "finish": "looked for its delivery again",
           "put_aside": "set the card aside", "start": "put the card in the queue",
           "take": "took the change to mend it", "hand_in": "mended the change by hand",
           "write_cards": "wrote a card that repairs it",
           "run_deploy_again": "ran the failed deploy again",
           "platform_fault": "reported a fault of the factory",
           "": "it looked {n} time(s) and did nothing about it"},
    "pt": {"run_checks_again": "rodou de novo as verificações que falharam",
           "carry_on": "deixou o trabalho continuar", "give_back": "devolveu ao construtor",
           "correct_card": "corrigiu o cartão", "merge": "deixou a mudança entrar",
           "finish": "procurou de novo a entrega", "put_aside": "pôs o cartão de lado",
           "start": "pôs o cartão na fila", "take": "pegou a mudança para consertá-la",
           "hand_in": "consertou a mudança à mão", "write_cards": "escreveu um cartão que conserta",
           "run_deploy_again": "rodou de novo o deploy que falhou",
           "platform_fault": "relatou uma falha da fábrica",
           "": "ele olhou {n} vez(es) e não fez nada a respeito"},
}


def what_it_tried(project, stop: Wake, row: Mapping, at_home: Path) -> str:
    """What the session said of the stop last, and what it did about it since it was first told, for
    the person who hears after it. "" when it never answered."""
    from beeverforge.roles.desk import _rows

    if not int(row.get("times") or 0):
        return ""
    language = str(getattr(project, "language", "") or "en").lower()
    did = _DID["pt" if language.startswith("pt") else "en"]
    since = str(row.get("first") or "")
    made = [f"- {did[act]}: {' '.join(str(r.get('why') or '').split())}"
            for r in _rows(at_home / "techlead" / "acts.jsonl")
            if (act := str(r.get("act") or "")) and act in did
            and str(r.get("at") or "") >= since
            and (not stop.card or str(r.get("card") or "") in (stop.card, "-"))]
    said = " ".join(str(row.get("said") or "").split())
    return "\n".join([x for x in (said, *made[-ACTS_TOLD:]) if x]) or did[""].format(
        n=int(row["times"]))


def to_people(project, stop: Wake, tried: str) -> str:
    """Tell the people of `stop`, by its own road. `tried` is what the session says, or
    `what_it_tried`; "" when it never answered. Answers where it went, for the log; "" when it is
    of the factory's own work and could not be told just now: no operator is told of that (#1275),
    so the session keeps it and it is handed over again."""
    where = (_by_its_job(project, stop, tried) if about_of(stop.key) else
             _its_deploy(project, stop, tried) if stop.key.startswith(DEPLOY) else
             _as_its_notice(project, stop, tried) if stop.key.startswith(NOTICE) else "")
    if not where and _is_the_factorys_own(project, stop):
        log.error("BEEVERFORGE_TECHLEAD_NOT_HANDED_OVER project=%s stop=%s: nobody could be told "
                  "just now; it is tried again at the next look",
                  getattr(project, "name", "?"), stop.key)
        return ""
    if not where:
        _in_the_inbox(project, stop, tried)
        where = "the operators' inbox"
    log.warning("BEEVERFORGE_TECHLEAD_HANDED_OVER project=%s stop=%s to=%s tried=%s",
                getattr(project, "name", "?"), stop.key, where, "yes" if tried else "no")
    return where


def _by_its_job(project, stop: Wake, tried: str) -> str:
    """The job that holds the card tells its own people: which of them, on the card and on the
    channel, with what was tried. "" when no job waits at that stop any more, or it is one from
    before the session heard first, which the operators' inbox then holds as it always did."""
    from beeverforge.runtime.temporal.vocabulary import GIVES_UP

    try:
        who = say_to_the_job(project, stop.card, GIVES_UP, about=about_of(stop.key), said=tried)
    except Exception as exc:  # noqa: BLE001 — said; the inbox takes it
        log.warning("BEEVERFORGE_TECHLEAD_JOB_NOT_TOLD project=%s card=#%s (%s)",
                    getattr(project, "name", "?"), stop.card, str(exc)[:200])
        return ""
    return "its job" if who else ""


def say_to_the_job(project, card: str, word: str, *, about: str, said: str = "") -> str:
    """One word to the job that holds `card`, about the stop it is in (`view.the_lead_says`), from a
    thread. Answers who has that stop, as the job says it; "" when no job is at it."""
    from beeverforge.runtime.temporal import view
    from beeverforge.runtime.temporal.standing import from_a_thread

    async def asked() -> str:
        return await view.the_lead_says(await view.connect(), project.name, card, word=word,
                                        about=about, said=said)

    return from_a_thread(asked)


def _its_deploy(project, stop: Wake, tried: str) -> str:
    """The card goes to the people's column with why the deploy failed and what was tried, as its
    watch put it there before, and the operators are told once. A card they had already says only
    what was tried. "" when its record could not be read or written."""
    from beeverforge.lifecycle import CardEvent, reading, transition
    from beeverforge.runtime import endings
    from beeverforge.runtime.failure_evidence import of_deploy
    from beeverforge.techlead.voice import NARRATION, say

    language = getattr(project, "language", None)
    history = endings.history_of(project, stop.card)
    if history is None:
        return ""
    deploy = reading.deploy_evidence(history)
    note = say(NARRATION, "lead.leaves-the-deploy", language,
               why=of_deploy(deploy).said(language=language),
               tried=tried or say(NARRATION, "lead.nobody-answered", language))
    if not reading.with_the_tech_lead(history):
        return "the people who had it" if not tried else ""
    moved = transition(project, stop.card, CardEvent.PARKED, by=reading.BY_THE_WORKFLOW,
                       facts={"note": note, "job_state": "on_hold",
                              **({"deploy": deploy} if deploy else {})},
                       event_id=f"deploy-left-{stop.key.split(':', 2)[2]}")
    if moved.refused:
        log.warning("BEEVERFORGE_TECHLEAD_DEPLOY_NOT_HANDED project=%s card=#%s (%s)",
                    getattr(project, "name", "?"), stop.card, str(moved.refused)[:200])
        return ""
    _in_the_inbox(project, stop, tried, on_the_card=False)      # the card says it already
    return "its card and the operators' inbox"


def _as_its_notice(project, stop: Wake, tried: str) -> str:
    from beeverforge.ops import notice

    try:
        there = notice.to_people(project, stop.key.removeprefix(NOTICE), tried=tried)
    except Exception as exc:  # noqa: BLE001 — said, and the inbox takes it
        log.warning("BEEVERFORGE_TECHLEAD_NOTICE_NOT_PASSED project=%s %s (%s)",
                    getattr(project, "name", "?"), stop.key, str(exc)[:200])
        return ""
    return "its own notice" if there is not None else "nobody: it is answered"


def _is_the_factorys_own(project, stop: Wake) -> bool:
    from beeverforge.ops import notice

    if not stop.key.startswith(NOTICE):
        return False
    try:
        return notice.is_the_factorys_own(project, stop.key.removeprefix(NOTICE))
    except Exception as exc:  # noqa: BLE001 — whose it is cannot be read: tried again, not guessed
        log.warning("BEEVERFORGE_TECHLEAD_NOTICE_UNREAD project=%s %s (%s)",
                    getattr(project, "name", "?"), stop.key, str(exc)[:200])
        return True


#: What stopped, for a person, by what its key begins with; the address it names is added.
_WHAT = {
    "en": {"deploy": "The deploy of card #{card} did not go green.",
           "main": "The main line is red.",
           "merged": "The change of card #{card} is merged, and the card was never finished.",
           "idle": "Nothing is being built, and cards wait in the queue.",
           "": "Card #{card} is stopped.",
           "tried": "The Tech Lead looked at it and could not settle it. What it found and tried: "
                    "{tried}",
           "silent": "The Tech Lead did not answer about it: its session cannot run, failed, or is "
                     "at its limit. Nobody acts on it until somebody looks.",
           "held": "Pickup is held, so nothing starts, and the Tech Lead has nothing to do about "
                   "it: {held} Only a person ends it."},
    "pt": {"deploy": "O deploy do cartão #{card} não ficou verde.",
           "main": "A linha principal está vermelha.",
           "merged": "A mudança do cartão #{card} foi integrada, e o cartão nunca foi finalizado.",
           "idle": "Nada está sendo construído, e há cartões esperando na fila.",
           "": "O cartão #{card} está parado.",
           "tried": "O Tech Lead olhou e não conseguiu resolver. O que encontrou e tentou: {tried}",
           "silent": "O Tech Lead não respondeu sobre isso: a sessão dele não roda, falhou ou está "
                     "no limite de uso. Ninguém cuida disso até alguém olhar.",
           "held": "A retirada de cartões está retida, então nada começa, e o Tech Lead não tem "
                   "o que fazer: {held} Só uma pessoa a encerra."},
}


def said_to_people(stop: Wake, tried: str, language: str | None) -> str:
    """What stopped and what was tried, as a person reads it: never the words the session is told
    it in, which are written for it."""
    words = _WHAT["pt" if str(language or "en").lower().startswith("pt") else "en"]
    what = words.get(stop.key.partition(":")[0], words[""]).format(card=stop.card or "?")
    where = re.search(r"https?://\S+", stop.text)
    after = words["tried" if tried else "held" if stop.held else "silent"].format(
        tried=tried, held=stop.held)
    return " ".join(x for x in (what, where and where.group(0), after) if x)


def _in_the_inbox(project, stop: Wake, tried: str, *, on_the_card: bool = True) -> None:
    from beeverforge.ops import notice

    notice.notify(project, by=notice.SESSION_LEAD, card=stop.card, kind=notice.TECHNICAL,
                  on_the_card=on_the_card, matter=stop.key, whole=True,
                  seen=said_to_people(stop, tried, getattr(project, "language", None)))
