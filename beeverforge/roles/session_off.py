"""WHAT IS LEFT OF A TECH LEAD'S SESSION WHEN IT IS SWITCHED OFF (#1294, ADR-0061).

A session is told of a stop and works on it: people see its words on the card and leave it to it.
Switched off, nobody looks any more, and the card said nothing of that: it waited for a hand that
was gone. So each stopped card the session was told of, and that is still stopped, says ONCE that it
goes back to the road of the mode the project has now; the session's own record of the stops is put
away, so that one switched on again starts from what it sees; and the changes it had taken to mend
by hand and never handed in are removed from the disk (nothing of them was pushed).

A STOP NO PERSON WAS TOLD OF, because the session had it first, is told to them now by the road it
always had (`handed_over.py`): at its job, at its deploy, as its notice.

FOUND BY THE LOOK, NOT DONE BY THE ACT. The look at every project (`TechLeadWakeWorkflow`) runs
where the session's records are, whoever changed the word: the act, or a hand in the registry file.
Of the rest, only cards the session was TOLD of are spoken of: the others never left their road.
"""

from __future__ import annotations

import logging
import shutil
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.contracts import tech_lead as authority
from beeverforge.ops import notice
from beeverforge.roles import places
from beeverforge.roles import techlead_session as session
from beeverforge.roles.wakes import DEPLOY, NOTICE, Wake, about_of, stops
from beeverforge.runtime.temporal.vocabulary import the_lead_has_it

log = logging.getLogger("beeverforge.roles")

#: What a stopped card says, by the project's language: that the tech lead let go of it, then what
#: it waits for now.
WORDS = {
    "en": {
        "let_go": "I no longer work on the stopped cards of this project by myself.",
        "had_it": "It was switched off on this project before it settled this. {tried}",
        "paused": "It does not look at this project while its pickup is off. {tried}",
        "person": "This one is still stopped, and waits for a person again. Reply "
                  "*{resume}* to try again, or *{skip}* to free the queue.",
        "answer": "This one still waits for a person's answer to its question.",
        "merge": "The change of this one still waits for a person: merge it, or say what to "
                 "change.",
        "plays": "This one is still stopped: at my next hourly round I try the few things this "
                 "project lets me try, and what they do not solve waits for a person.",
    },
    "pt": {
        "let_go": "Não trabalho mais por conta própria nos cartões parados deste projeto.",
        "had_it": "Ele foi desligado neste projeto antes de resolver isto. {tried}",
        "paused": "Ele não olha para este projeto enquanto a fila dele está desligada. {tried}",
        "person": "Este continua parado e volta a esperar por uma pessoa. Responda "
                  "*{resume}* para tentar de novo, ou *{skip}* para liberar a fila.",
        "answer": "Este continua à espera da resposta de uma pessoa à pergunta dele.",
        "merge": "A mudança deste continua à espera de uma pessoa: integre-a, ou diga o que "
                 "mudar.",
        "plays": "Este continua parado: na minha próxima ronda, de hora em hora, tento as poucas "
                 "coisas que este projeto me deixa tentar, e o que elas não resolverem espera por "
                 "uma pessoa.",
    },
}


def _taken(project) -> Path:
    """Where the platform keeps its side of the changes the session took
    (`techlead_tools._work`)."""
    return places.shelf(project) / "techlead-changes" / session.home(project).name


def owed(project) -> bool:
    """Whether a session that is no more left something of `project` to put right. Reads two paths
    and no more: it is asked of every project at every look."""
    if session.chosen(project):
        return False
    taken, kept = _taken(project), session._read(session.home(project))
    return bool(kept.get("told") or kept.get("first")) or (
        taken.is_dir() and any(taken.iterdir()))


def hand_back(project, *, jobs: list[dict] | None = None, now: datetime | None = None) -> list[str]:
    """Put right what the session left; the cards told. Nothing is done while its last turn is
    still being ended, or when the engine could not be asked which cards are stopped: the next look
    does it."""
    at_home = session.home(project)
    if session._busy(at_home):
        return []
    kept = session._read(at_home)
    told, first = dict(kept.get("told") or {}), list(kept.get("first") or {})
    if jobs is None:
        jobs, _room = session._the_floor(project)
    if jobs is None and (told or first):
        return []
    here, _seen = stops(jobs or (), (), now=now or datetime.now(UTC), seen={}, board=False)
    live = {stop.key: stop for stop in here}
    waits = {str(job.get("issue")): job.get("action") or {} for job in jobs or ()}
    cards = _what_it_had_first(project, here, waits, told, first, at_home, "had_it")
    if cards or first:
        session._write(at_home, {"seen": {}, "told": told})
    for key, row in list(told.items()):
        stop = live.get(key)
        # one it gave up on is with whoever runs the factory already; they were told
        if stop is not None and not row.get("given_up"):
            _say(project, stop, waits.get(stop.card) or {})
            cards.append(stop.card)
        # PUT DOWN CARD BY CARD: a worker that dies between two of them says none twice
        del told[key]
        session._write(at_home, {"seen": {}, "told": told})
    _put_away(project)
    log.info("BEEVERFORGE_TECHLEAD_SESSION_OFF project=%s mode=%s handed_back=[%s]",
             getattr(project, "name", "?"), authority.mode_of(project), ", ".join(cards))
    return cards


def paused(project, *, jobs: list[dict] | None = None, now: datetime | None = None) -> list[str]:
    """The project's pickup is off, so its session looks at nothing: each stop it had before any
    person is given to them, and all else of it stays for when the pickup is on again. The cards."""
    at_home = session.home(project)
    if jobs is None:
        jobs, _room = session._the_floor(project)
    if jobs is None or session._busy(at_home):      # …and while its last turn still works
        return []
    here, _seen = stops(jobs, (), now=now or datetime.now(UTC), seen={}, board=False)
    kept = session._read(at_home)
    return _what_it_had_first(
        project, here, {str(job.get("issue")): job.get("action") or {} for job in jobs},
        dict(kept.get("told") or {}), list(kept.get("first") or {}), at_home, "paused")


def _what_it_had_first(project, here: list[Wake], waits: dict, told: dict, first: list[str],
                       at_home: Path, why: str) -> list[str]:
    """What the session had before any person, given to them by the road each stop always had: the
    jobs that hold a stop for it, the deploys it was told of, the notices it kept. Each is given
    once, for then it is its people's. The cards; what is given leaves `told`."""
    its_own = [s for s in here if about_of(s.key) and the_lead_has_it(waits.get(s.card))]
    cards = [_to_its_people(project, stop, told.pop(stop.key, {}), at_home, why)
             for stop in [*its_own, *_its_deploys(project, first)]]
    if any(key.startswith(NOTICE) for key in first):
        notice.back_to_people(project)
    return cards


def _its_deploys(project, keys) -> list[Wake]:
    """The red deploys among `keys` whose card still says that the tech lead has them."""
    from beeverforge.lifecycle import reading
    from beeverforge.runtime import endings

    found = []
    for key in keys:
        if key.startswith(DEPLOY):
            card = key.split(":")[1]
            history = endings.history_of(project, card)
            if history is not None and reading.with_the_tech_lead(history):
                found.append(Wake(key=key, text="", card=card))
    return found


def _to_its_people(project, stop: Wake, row: dict, at_home: Path, why: str) -> str:
    """One stop the session had before any person, given to them with what it tried. Its card."""
    from beeverforge.roles import handed_over

    handed_over.to_people(project, stop, _words(project)[why].format(
        tried=handed_over.what_it_tried(project, stop, row, at_home)).strip())
    return stop.card


def _words(project) -> dict[str, str]:
    language = str(getattr(project, "language", "") or "en").lower()
    return WORDS["pt"] if language.startswith("pt") else WORDS["en"]


def _say(project, stop: Wake, action: dict) -> None:
    """One card told, in the project's language. A card that cannot be written on is told to
    whoever runs the factory instead: it must not wait unseen."""
    from beeverforge.contracts.commands import render_command
    from beeverforge.contracts.refs import ref_label
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.techlead.comments import note

    words = _words(project)
    road = ("merge" if action.get("kind") == "merge_wait" else
            "answer" if action.get("decision") else
            "plays" if authority.mode_of(project) == authority.ON else "person")
    said = words[road].format(resume=render_command("resume", stop.card),
                              skip=render_command("skip", stop.card))
    text = f"**Tech Lead:** {words['let_go']} {said}"
    try:
        Ports(project).comment(ref_label(stop.card), note(text))
    except Exception as exc:  # noqa: BLE001 — said to the operators, below
        log.warning("BEEVERFORGE_TECHLEAD_CARD_NOT_TOLD card=#%s: %s", stop.card, str(exc)[:200])
        notice.notify(project, by="techlead", card=stop.card,
                      seen=f"The tech lead's session was switched off while it worked on this "
                           f"stop, and the card could not be told. {stop.text}")


def _put_away(project) -> None:
    """The changes taken and never handed in: a whole checkout each, which only the next `take` of
    a session that is no more would have swept. Its own notes stay."""
    taken = _taken(project)
    bench = session.home(project) / session.BENCH
    for one in list(taken.iterdir()) if taken.is_dir() else ():
        for gone in (bench / one.name, one):
            shutil.rmtree(gone, ignore_errors=True)
