"""A project's lane: how many of its cards run at once, and what is said when one waits.

THE LANE IS THE PROJECT'S OWN (`Project.lane`), else the deployment's
`BEEVERFORGE_JOBS_PER_PROJECT`, else ONE. It sits inside the floor
(`BEEVERFORGE_MAX_CONCURRENT_JOBS`) and nothing starts a card beside it: the poller, the manual
scan and a start by name all ask here, and an admin who forces a start says so (`force=yes`) and
is recorded (`BEEVERFORGE_LANE_FORCED`). A parked job holds its slot and its lane, by design
(ADR-0010).

Pure but for the record at the end: the cut, the sentences (a voice table, `en` and `pt-BR`, as
`runtime/waits.py` has) and the reading the board carries. The record is a small file per project
in the state directory both halves of the deployment share, because the poller that knows which
cards wait runs in the worker and the board that shows them in the panel.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from beeverforge.contracts.project import refuse_a_lane

log = logging.getLogger("beeverforge.lanes")

#: The deployment's lane for a project that says nothing of its own.
LANE_ENV = "BEEVERFORGE_JOBS_PER_PROJECT"
#: One card at a time. A deliberate change from "no lane": cards of one project build on each other.
DEFAULT_LANE = 1
#: The code a forced start leaves in the log.
LANE_FORCED = "BEEVERFORGE_LANE_FORCED"


def lane_of(project) -> int:
    """How many cards of `project` may run at once: its own `lane`, else the deployment's
    `BEEVERFORGE_JOBS_PER_PROJECT`, else `DEFAULT_LANE`. Always one or more. A deployment value
    that is not a whole number above zero (`0` once meant "no lane") is said in the log and reads
    as the default: the floor, not a lane, is where a deployment lets many run."""
    own = getattr(project, "lane", None)
    if own is not None:
        return int(own)
    raw = (os.environ.get(LANE_ENV) or "").strip()
    if not raw:
        return DEFAULT_LANE
    try:
        return int(refuse_a_lane(raw))
    except ValueError as exc:
        log.warning("BEEVERFORGE_LANE_REFUSED %s=%r: %s — the lane is %d", LANE_ENV, raw, exc,
                    DEFAULT_LANE)
        return DEFAULT_LANE


# ── what a lane says ────────────────────────────────────────────────────────────────────────────

_SAID = {
    "waits": {
        "en": "{project} runs {lane} at a time; {card} is waiting behind {behind}.",
        "pt-BR": "{project} roda {lane} por vez; {card} está esperando atrás de {behind}.",
    },
    "cards": {
        "en": ("one card", "{n} cards"),
        "pt-BR": ("um cartão", "{n} cartões"),
    },
    "forced": {
        "en": "{card} was started beyond {project}'s lane of {lane} because {by} forced it.",
        "pt-BR": "{card} foi iniciado além da fila de {lane} de {project} porque {by} forçou.",
    },
    "force_hint": {
        "en": "Put it in TO-DO and it starts in its turn, or an admin can start it now with "
              "force=yes.",
        "pt-BR": "Coloque-o no TO-DO e ele começa na sua vez, ou um admin pode iniciá-lo agora com "
                 "force=yes.",
    },
    "floor": {
        "en": "The floor is full ({running} of {slots} jobs in flight); {card} waits for a slot, "
              "and force=yes does not lift the floor.",
        "pt-BR": "O chão está cheio ({running} de {slots} jobs em andamento); {card} espera uma "
                 "vaga, e force=yes não levanta o limite do chão.",
    },
    "holds": {
        "en": "{card} is parked and holds {project}'s lane until somebody answers it.",
        "pt-BR": "{card} está parado e segura a fila de {project} até alguém responder.",
    },
}


def _lang(language) -> str:
    return "pt-BR" if str(language or "").lower().startswith("pt") else "en"


def shown(ref) -> str:
    """A card as a person writes it: `#47`, or `owner/repo#47`."""
    text = str(ref).strip()
    return text if "#" in text else f"#{text}"


def _cards(lane: int, language) -> str:
    one, many = _SAID["cards"][_lang(language)]
    return one if lane == 1 else many.format(n=lane)


def said_waits(project: str, lane: int, card, behind: list, *, language=None) -> str:
    """"acme runs one card at a time; #58 is waiting behind #56." """
    return _SAID["waits"][_lang(language)].format(
        project=project, lane=_cards(lane, language), card=shown(card),
        behind=", ".join(shown(b) for b in behind))


def said_how_to_go_on(*, language=None) -> str:
    return _SAID["force_hint"][_lang(language)]


def said_forced(project: str, lane: int, card, by: str, *, language=None) -> str:
    return _SAID["forced"][_lang(language)].format(project=project, lane=lane, card=shown(card),
                                                   by=by)


def said_the_floor_is_full(card, running: int, slots: int, *, language=None) -> str:
    return _SAID["floor"][_lang(language)].format(card=shown(card), running=running, slots=slots)


def said_holds(project: str, card, *, language=None) -> str:
    return _SAID["holds"][_lang(language)].format(project=project, card=shown(card))


# ── the cut ─────────────────────────────────────────────────────────────────────────────────────

def refs_running(wf_ids, project_name: str, names: list[str]) -> list[str | None]:
    """The refs of `project_name`'s jobs among the running workflow ids, the longest registered
    name first (a job of `web-admin` is never `web`'s)."""
    from beeverforge.runtime.temporal.view import parse_job_id

    out: list[str | None] = []
    for wf_id in wf_ids:
        name, ref = parse_job_id(wf_id, known_projects=names)
        if name == project_name:
            out.append(ref)
    return out


#: What holds a card started BY NAME (`holds_a_start`): the deployment's floor, or its lane.
FLOOR_FULL = "floor"
LANE_FULL = "lane"


def holds_a_start(wf_ids, project_name: str, card, names: list[str], *, lane: int,
                  slots: int) -> tuple[str, list[str | None]]:
    """`(what holds it, the project's running refs)` for a card started BY NAME -- ONE ANSWER for
    every door that starts one: the action layer's `start` and the command line (ADR-0007).

    "" when it may start, or already runs (the engine refuses a duplicate itself); `FLOOR_FULL`
    when the deployment's floor is full, which NOTHING lifts -- not an admin's force, not the
    command line's `--force`: the floor is the deployment's one budget of agent slots; `LANE_FULL`
    when the project's own lane is full, which a force lifts. A floor of 0 pauses pickup, and a
    start by name is not pickup, so it reads no floor."""
    mine = refs_running(wf_ids, project_name, names)
    if str(card) in mine:
        return "", mine
    if slots >= 1 and len(list(wf_ids)) >= slots:
        return FLOOR_FULL, mine
    if len(mine) >= lane:
        return LANE_FULL, mine
    return "", mine


def cut(lane: int, running: list, admitted: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    """`(kept, waits)`: of `admitted`, the first cards the lane has room for, and for each of the
    others the cards it waits behind (the running ones, then the ones kept).

    A CARD WHOSE JOB ALREADY RUNS IS NOT WAITING: it is left out of both, and takes no place."""
    waiting = [ref for ref in admitted if ref not in running]
    room = max(0, lane - len(running))
    kept, held = waiting[:room], waiting[room:]
    ahead = [str(r) for r in (*running, *kept) if r]
    return kept, {ref: list(ahead) for ref in held}


# ── the record the board reads ──────────────────────────────────────────────────────────────────

def _record_path(project: str) -> Path:
    from beeverforge.namespace import _state_dir

    return _state_dir() / "lanes" / f"{project}.json"


def record(project: str, waits: dict[str, list[str]]) -> None:
    """Leave what waits behind what, for the board to read: one small file per project, replaced
    each pass. Never raises; a board that cannot say it says nothing, and the log says why."""
    path = _record_path(project)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"at": time.time(), "waits": waits}))
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("the lane of %s could not be recorded for the board (%s)", project, exc)


def recorded(project: str) -> dict[str, list[str]]:
    """What `record` last left for `project`, `{}` when nothing was left or it cannot be read."""
    try:
        data = json.loads(_record_path(project).read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("the lane record of %s could not be read (%s)", project, exc)
        return {}
    waits = data.get("waits") if isinstance(data, dict) else None
    return {str(k): [str(b) for b in v] for k, v in (waits or {}).items()} \
        if isinstance(waits, dict) else {}


def reading(project: str, lane: int, jobs: list[dict], waits: dict[str, list[str]], *,
            language=None) -> dict:
    """What the board shows of one project's lane: `lane`, `running` (the count and the cards),
    `waiting` (each card and the cards it waits behind), `parked` (the cards that hold the lane
    while they wait on a person) and `said`, the sentence for each.

    `jobs` are the rows of `view.list_jobs`. A waiting card whose job has since started is not
    waiting (the poller's record is from its last pass)."""
    from beeverforge.floor.ladder import waits_on_a_person

    live = [j for j in jobs if j.get("project") == project and j.get("status") == "running"]
    cards = [str(j.get("issue")) for j in live if j.get("issue") not in (None, "")]
    parked = [str(j.get("issue")) for j in live if waits_on_a_person(j)
              and j.get("issue") not in (None, "")]
    waiting = [{"card": card, "behind": behind, "said": said_waits(project, lane, card, behind,
                                                                   language=language)}
               for card, behind in waits.items() if card not in cards]
    return {"lane": lane, "running": len(live), "cards": cards, "waiting": waiting,
            "parked": [{"card": c, "said": said_holds(project, c, language=language)}
                       for c in parked]}
