"""A project's lane: how many of its cards run at once, and what is said when one waits.

THE LANE IS THE PROJECT'S OWN (`Project.lane`), else the deployment's
`BEEVERFORGE_JOBS_PER_PROJECT`, else ONE. It sits inside the floor
(`BEEVERFORGE_MAX_CONCURRENT_JOBS`) and nothing starts a card beside it: the poller, the manual
scan and a start by name all ask here, and an admin who forces a start says so (`force=yes`) and
is recorded (`BEEVERFORGE_LANE_FORCED`). IT COUNTS THE JOBS THAT WORK (ADR-0065): one that waits
for a person holds neither a slot nor the lane, and takes the next place free once it is answered
(`lane_places`).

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
from beeverforge.runtime.temporal.vocabulary import ASKED, HELD, WAITING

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
    "depends": {
        "en": "{card} depends on {behind} and starts by itself once that is done.",
        "pt-BR": "{card} depende de {behind} e começa sozinho quando isso estiver pronto.",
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
    "away": {
        "en": "{card} waits for a person and holds no place in {project}'s lane. It goes on when "
              "somebody answers it.",
        "pt-BR": "{card} espera por uma pessoa e não ocupa vaga na fila de {project}. Continua "
                 "quando alguém responder.",
    },
    "turn": {
        "en": "{card} was answered and takes the next place in {project}'s lane, before any new "
              "card.",
        "pt-BR": "{card} foi respondido e ocupa a próxima vaga da fila de {project}, antes de "
                 "qualquer cartão novo.",
    },
}


#: What a card held for an overlap of areas says (#1163) — one sentence by cause, `en` and `pt-BR`.
_SAID_OVERLAP: dict[str, dict[str, str]] = {
    "overlaps": {
        "en": "{card} is waiting behind {behind}: both would change {area}, and {project} does "
              "not start two cards in the same area.",
        "pt-BR": "{card} está esperando atrás de {behind}: os dois mexeriam em {area}, e "
                 "{project} não inicia dois cartões na mesma área.",
    },
    "overlaps_path": {
        "en": "{card} is waiting behind {behind}: both would change {area}, and {project} does "
              "not start two cards that change the same path.",
        "pt-BR": "{card} está esperando atrás de {behind}: os dois mudariam {area}, e {project} "
                 "não inicia dois cartões que mudam o mesmo caminho.",
    },
    "overlaps_unknown": {
        "en": "{card} is waiting behind {behind}: the areas of one of them are not known, so they "
              "may change the same files.",
        "pt-BR": "{card} está esperando atrás de {behind}: as áreas de um dos dois não são "
                 "conhecidas, então podem mexer nos mesmos arquivos.",
    },
    "overlaps_unread": {
        "en": "{card} is waiting behind {behind}: the areas of {unread} could not be read, so it "
              "is held rather than started on a guess.",
        "pt-BR": "{card} está esperando atrás de {behind}: as áreas de {unread} não puderam ser "
                 "lidas, então fica retido em vez de começar por palpite.",
    },
    "overlaps_unknown_cause": {
        "en": "{card} is waiting behind {behind}: {reason}, so it is held rather than started "
              "beside it on a guess.",
        "pt-BR": "{card} está esperando atrás de {behind}: {reason}, então fica retido em vez de "
                 "começar ao lado dele por palpite.",
    },
    # THE SERIAL PATHS (#1323): the path, or the cause, is named in the one sentence — the cause as
    # a word said in the sentence's own language (`_SAID_SERIAL_CAUSE`, `areas.SERIAL_REFUSED`),
    # never another sentence pasted in (review F3)
    "serial": {
        "en": "{card} is waiting behind {behind}: both would change the serial path {detail}, "
              "where {project} never runs two cards at once.",
        "pt-BR": "{card} está esperando atrás de {behind}: os dois mexeriam no caminho serial "
                 "{detail}, onde {project} nunca roda dois cartões ao mesmo tempo.",
    },
    "serial_unread": {
        "en": "{card} is waiting behind {behind}: {reason}, so it is held rather than started "
              "beside a serial path on a guess.",
        "pt-BR": "{card} está esperando atrás de {behind}: {reason}, então fica retido em vez de "
                 "começar ao lado de um caminho serial por palpite.",
    },
    "serial_refused": {
        "en": "{card} is waiting behind {behind}: the manifest's serial paths are refused "
              "({reason}), so no card starts beside another.",
        "pt-BR": "{card} está esperando atrás de {behind}: os caminhos seriais do manifesto "
                 "foram recusados ({reason}), então nenhum cartão começa ao lado de outro.",
    },
}

#: WHY A CARD'S PREDICTED PATHS ARE UNKNOWN (#1304), by cause, in each language — `{unread}` is
#: the card ahead. What the failing read answered is the record's and the log's to keep: a forge's
#: words are in its own language, not the project's.
_SAID_PREDICTION_CAUSE: dict[str, dict[str, str]] = {
    "forge": {"en": "the forge did not answer what {unread} changed on its branch",
              "pt-BR": "o forge não respondeu o que {unread} mudou no branch"},
    "files": {"en": "the files of the pull request of {unread} could not be read",
              "pt-BR": "não foi possível ler os arquivos do pull request de {unread}"},
    "record": {"en": "the record of what {unread} is predicted to touch could not be read",
               "pt-BR": "não foi possível ler o registro do que {unread} deve alterar"},
    "predicting": {"en": "the paths of {unread} are being predicted now",
                   "pt-BR": "os caminhos de {unread} estão sendo previstos agora"},
    "tried": {"en": "its paths were asked for before holding it and none could be predicted for "
                    "{unread}",
              "pt-BR": "os caminhos foram pedidos antes de reter o cartão e nenhum pôde ser "
                       "previsto para {unread}"},
    "predict_failed": {"en": "the prediction of the paths of {unread} failed",
                       "pt-BR": "a previsão dos caminhos de {unread} falhou"},
    "predict_timeout": {"en": "the prediction of the paths of {unread} timed out",
                        "pt-BR": "a previsão dos caminhos de {unread} excedeu o tempo"},
    "": {"en": "what {unread} is predicted to touch could not be read",
         "pt-BR": "não foi possível ler o que {unread} deve alterar"},
}

#: Which read failed, for a card held on a serial path because what one touches is not known
#: (`overlap.UNREAD_CAUSES`). What the failing read answered is the record's and the log's to keep:
#: a forge's words are in its own language, not the project's.
_SAID_SERIAL_CAUSE: dict[str, dict[str, str]] = {
    "card": {"en": "the card {unread} could not be read",
             "pt-BR": "não foi possível ler o cartão {unread}"},
    "forge": {"en": "the forge did not say whether {unread} has a pull request",
              "pt-BR": "o forge não disse se {unread} tem um pull request"},
    "files": {"en": "the files of the pull request of {unread} could not be read",
              "pt-BR": "não foi possível ler os arquivos do pull request de {unread}"},
    "": {"en": "what {unread} touches could not be read",
         "pt-BR": "não foi possível ler o que {unread} altera"},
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


def said_depends(card, behind: list, *, language=None) -> str:
    """One sentence for a queued card that waits for the cards it depends on (#965): the lane may be
    free, and it starts only once they are done."""
    return _SAID["depends"][_lang(language)].format(
        card=shown(card), behind=", ".join(shown(b) for b in behind))


def said_overlaps(project: str, card, behind, area: str, *, unread="", detail="", cause="",
                  path: bool = False, language=None) -> str:
    """One sentence for a card held beside a card that touches the same area (#1163): which card
    and which area — or that the areas are not known, or that those of `unread` (the card ahead,
    or the waiting card itself) could not be read. A shared predicted path (#1304) is `path=True`
    and says "the same path", never "the same area". A serial path's hold (#1323) names the path
    (`detail`), or which read failed (`cause`), or why the manifest's list was refused (`cause`,
    and the entry, `detail`) — each in the sentence's own language. A path hold whose read failed
    (#1304) is `unknown` with the `cause` (`forge`, `files` or `record`), said in one sentence."""
    from beeverforge.areas import UNKNOWN, said_serial_refusal
    from beeverforge.runtime.overlap import SERIAL, SERIAL_REFUSED, SERIAL_UNREAD, UNREAD

    lang = _lang(language)
    key = {UNKNOWN: "overlaps_unknown", UNREAD: "overlaps_unread", SERIAL: "serial",
           SERIAL_UNREAD: "serial_unread",
           SERIAL_REFUSED: "serial_refused"}.get(area, "overlaps_path" if path else "overlaps")
    who = shown(unread or behind)
    reason = ""
    if area == SERIAL_UNREAD:
        reason = _SAID_SERIAL_CAUSE.get(cause, _SAID_SERIAL_CAUSE[""])[lang].format(unread=who)
    elif area == SERIAL_REFUSED:
        reason = said_serial_refusal(cause, detail, lang)
    elif area == UNKNOWN and cause:
        reason = _SAID_PREDICTION_CAUSE.get(cause, _SAID_PREDICTION_CAUSE[""])[lang].format(
            unread=who)
        return _SAID_OVERLAP["overlaps_unknown_cause"][lang].format(
            project=project, card=shown(card), behind=shown(behind), reason=reason)
    return _SAID_OVERLAP[key][lang].format(
        project=project, card=shown(card), behind=shown(behind), area=area,
        unread=who, detail=detail, reason=reason)


def said_how_to_go_on(*, language=None) -> str:
    return _SAID["force_hint"][_lang(language)]


def said_forced(project: str, lane: int, card, by: str, *, language=None) -> str:
    return _SAID["forced"][_lang(language)].format(project=project, lane=lane, card=shown(card),
                                                   by=by)


def said_the_floor_is_full(card, running: int, slots: int, *, language=None) -> str:
    return _SAID["floor"][_lang(language)].format(card=shown(card), running=running, slots=slots)


def said_away(project: str, card, *, language=None) -> str:
    """What is said of a card that waits for a person (ADR-0065)."""
    return _SAID["away"][_lang(language)].format(project=project, card=shown(card))


def said_turn(project: str, card, *, language=None) -> str:
    """What is said of a card that was answered and waits for a place."""
    return _SAID["turn"][_lang(language)].format(project=project, card=shown(card))


def place_of(row: dict) -> str:
    """Where the place of the job on a row of `view.list_jobs` stands: the job's own word, and for
    a row that carries none (an older caller) what its state says."""
    from beeverforge.floor.ladder import waits_on_a_person
    return str(row.get("place") or "") or (
        WAITING if waits_on_a_person(row) and not row.get("wedged")
        and (row.get("action") or {}).get("kind") not in ("rate_limit", "self_healing") else HELD)


# ── the cut ─────────────────────────────────────────────────────────────────────────────────────

#: What holds a card started BY NAME (`holds_a_start`): the deployment's floor, or its lane.
FLOOR_FULL = "floor"
LANE_FULL = "lane"


def holds_a_start(floor, project_name: str, card, *, sized: dict[str, int], slots: int,
                  given: dict | None = None) -> tuple[str, list[str]]:
    """`(what holds it, the cards of the project it waits behind)` for a card started BY NAME --
    ONE ANSWER for every door that starts one: the action layer's `start` and the command line
    (ADR-0007). `floor` is what runs now (`lane_places.floor`), `sized` each project's lane, and
    `given` the places just given.

    "" when it may start, or already runs (the engine refuses a duplicate itself); `FLOOR_FULL`
    when the deployment's floor is full, which NOTHING lifts -- not an admin's force, not the
    command line's `--force`: the floor is the deployment's one budget of agent slots; `LANE_FULL`
    when the project's own lane is full, which a force lifts. A floor of 0 pauses pickup, and a
    start by name is not pickup, so it reads no floor."""
    from beeverforge.runtime import lane_places

    mine = lane_places.ahead(floor, project_name, given)
    if str(card) in {j.ref for j in floor.of(project_name)}:
        return "", mine
    if slots >= 1 and lane_places.used(floor, sized, slots, given) >= slots:
        return FLOOR_FULL, mine
    if len(mine) >= sized.get(project_name, DEFAULT_LANE):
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


def _waits_path(project: str) -> Path:
    from beeverforge.namespace import _state_dir

    return _state_dir() / "lanes" / f"{project}.recorded.json"


def waits_lock(project: str):
    """The lock that serializes the read-modify-write of the recorded-waits file, one project's at
    a time: the poller and the panel's scan button can record a wait at the same moment (#1304)."""
    from beeverforge.util.filelock import lock_beside

    return lock_beside(_waits_path(project))


def recorded_waits(project: str) -> dict[str, str]:
    """The waits with a `held_behind` row on a card's record and no `hold_lifted` row yet, as
    `{card: cause}`, as `note_recorded_waits` last left them (#1304); `{}` when none or unread.
    A door that records a wait on the cards writes here too, so any later scan — the poller's or
    the panel button's — lifts the wait it did not itself leave waiting."""
    try:
        data = json.loads(_waits_path(project).read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("the recorded waits of %s could not be read (%s)", project, exc)
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(card): str(cause or "overlap") for card, cause in data.items()
            if isinstance(cause, str)}


def note_recorded_waits(project: str, waits: dict[str, str]) -> None:
    """Leave the waits on the cards' records as `{card: cause}`; an empty map removes the file.
    Never raises: a wait record that cannot be written costs the measurement one open wait, never
    a scan."""
    path = _waits_path(project)
    try:
        if not waits:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({str(card): str(cause) for card, cause in waits.items()}))
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("the recorded waits of %s could not be recorded (%s)", project, exc)


def _hot_waits(overlaps: dict | None) -> dict[str, int]:
    """How many cards waited behind each hot path (#1304 part c), from the holds' `hot` paths."""
    counts: dict[str, int] = {}
    for hold in (overlaps or {}).values():
        for path in getattr(hold, "hot", ()) or ():
            counts[str(path)] = counts.get(str(path), 0) + 1
    return counts


def record(project: str, waits: dict[str, list[str]], overlaps: dict | None = None,
           depends: dict[str, list[str]] | None = None, *,
           lane_full: dict[str, list[str]] | None = None) -> None:
    """Leave what waits behind what, for the board to read: one small file per project, replaced
    each pass. `overlaps` is, for the waits that are an overlap of areas (#1163), the `Hold` of
    each card — the board says those in their own sentence. `depends` is, for each queued card held
    because it `depends_on` another, the cards it waits for (`behind`). `lane_full` is the cards
    left waiting because every place in the lane is busy, each behind the cards ahead (#1304). `hot`
    counts the cards that waited behind each hot path (#1304 part c). Never raises; a board that
    cannot say it says nothing, and the log says why."""
    path = _record_path(project)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "at": time.time(), "waits": waits,
            "depends": {str(c): [str(d) for d in on] for c, on in (depends or {}).items()},
            "lane_full": {str(c): [str(a) for a in ahead]
                          for c, ahead in (lane_full or {}).items()},
            "overlaps": {str(c): {"behind": str(h.behind), "area": str(h.area),
                                  "unread": str(getattr(h, "unread", "") or ""),
                                  # only a path hold has it; the record of every other keeps its
                                  # shape (#1323, #1304)
                                  **({"path": True} if getattr(h, "path", False) else {}),
                                  # only a serial path's hold has them: the record of every
                                  # other keeps its shape (#1323)
                                  **{k: str(getattr(h, k)) for k in ("detail", "cause")
                                     if getattr(h, k, "")},
                                  **({"hot": list(h.hot)} if getattr(h, "hot", ()) else {})}
                         for c, h in (overlaps or {}).items()},
            "hot": _hot_waits(overlaps)}))
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("the lane of %s could not be recorded for the board (%s)", project, exc)


def forget(project: str) -> bool:
    """Delete the lane record `record` last left for `project` and the recorded waits beside it —
    they go with the project's other records (`product/forget.py`). Returns whether a file was
    removed. Never raises."""
    removed = False
    for path in (_record_path(project), _waits_path(project)):
        try:
            path.unlink()
            removed = True
        except FileNotFoundError:
            continue
        except OSError as exc:
            log.warning("the lane record of %s could not be forgotten (%s)", project, exc)
    return removed


def recorded(project: str, what: str = "waits") -> dict[str, list[str]]:
    """What `record` last left for `project` — what waits on the lane, or with `what="depends"` what
    waits for a card it depends on — `{}` when nothing was left or it cannot be read."""
    try:
        data = json.loads(_record_path(project).read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("the lane record of %s could not be read (%s)", project, exc)
        return {}
    waits = data.get(what) if isinstance(data, dict) else None
    return {str(k): [str(b) for b in v] for k, v in (waits or {}).items()} \
        if isinstance(waits, dict) else {}


def recorded_overlaps(project: str) -> dict:
    """The `Hold` of each card `record` last left as waiting for an overlap of areas, `{}` when
    none or when the record cannot be read."""
    return last_holds(project) or {}


def recorded_hot(project: str) -> dict[str, int]:
    """How many cards `record` last left waiting behind each hot path (#1304 part c), `{}` when
    none or when the record cannot be read."""
    try:
        data = json.loads(_record_path(project).read_text())
    except (OSError, ValueError):
        return {}
    held = data.get("hot") if isinstance(data, dict) else None
    if not isinstance(held, dict):
        return {}
    out = {}
    for path, count in held.items():
        try:
            out[str(path)] = int(count)
        except (TypeError, ValueError):
            continue
    return out


def last_lane_full(project: str) -> dict[str, list[str]] | None:
    """The cards the last pass left waiting because every place in the lane was busy, each
    behind the cards ahead; None when there is no record or it cannot be read (#1304)."""
    try:
        data = json.loads(_record_path(project).read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("the lane record of %s could not be read (%s)", project, exc)
        return None
    held = data.get("lane_full") if isinstance(data, dict) else None
    if held is None:
        return {}
    if not isinstance(held, dict):
        return None
    return {str(c): [str(a) for a in ahead] for c, ahead in held.items()
            if isinstance(ahead, list)}


def last_holds(project: str) -> dict | None:
    """`recorded_overlaps`, but None when there is no record or it cannot be read — what the last
    pass held is then NOT KNOWN, which is not "it held nothing" (the serial waits' record reads
    every card once for it, #1323)."""
    from beeverforge.runtime.overlap import Hold

    try:
        data = json.loads(_record_path(project).read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("the lane record of %s could not be read (%s)", project, exc)
        return None
    held = data.get("overlaps") if isinstance(data, dict) else None
    if not isinstance(held, dict):
        return None
    return {str(c): Hold(behind=str(h.get("behind", "")), area=str(h.get("area", "")),
                         unread=str(h.get("unread", "") or ""),
                         detail=str(h.get("detail", "") or ""),
                         cause=str(h.get("cause", "") or ""),
                         path=bool(h.get("path")),
                         hot=tuple(str(p) for p in h.get("hot") or ()))
            for c, h in held.items() if isinstance(h, dict)}


def _hold_overlap_of(project: str) -> bool | None:
    """`hold_overlap` as the registry has it for `project`, or None when nobody said or the
    registry could not be read — unset is on, as `overlap.is_on` reads it (#1304 review F2)."""
    try:
        from beeverforge.registry import ProjectRegistry

        return getattr(ProjectRegistry().get(project), "hold_overlap", None)
    except Exception as exc:  # noqa: BLE001 — an unread setting is the default, on
        log.info("BEEVERFORGE_LANE_HOLD_UNREAD %s (%s) — hold_overlap reads as unset, which is on",
                 project, str(exc)[:120])
        return None


def hot_paths_shown(project: str, lane: int) -> dict:
    """`{"hot_paths": [{path, waited}]}` when the hold is on, else `{}` (#1304 part c) — each hot
    path and how many cards waited behind it; one lane or `hold_overlap: false` reads none."""
    if int(lane) <= 1 or _hold_overlap_of(project) is False:
        return {}
    from beeverforge.runtime import hot_paths

    learned = hot_paths.read(project)
    behind = recorded_hot(project)
    return {"hot_paths": [{"path": str(p), "waited": behind.get(str(p), 0)}
                          for p in learned.get("paths") or ()]}


def reading(project: str, lane: int, jobs: list[dict], waits: dict[str, list[str]], *,
            overlaps: dict | None = None, depends: dict[str, list[str]] | None = None,
            language=None) -> dict:
    """What the board shows of one project's lane: `lane`, `running` (how many cards hold a place,
    and `cards`, which), `waiting` (each card and the cards it waits behind, those that wait for a
    card they depend on, `depends`, included), `turns` (the cards a
    person answered, which take the next places), `parked` (the cards that wait for a person, and
    hold no place) and `said`, the sentence for each.

    `jobs` are the rows of `view.list_jobs`. A waiting card whose job has since started is not
    waiting (the poller's record is from its last pass)."""
    live = [j for j in jobs if j.get("project") == project and j.get("status") == "running"]
    where = {at: [str(j.get("issue")) for j in live if place_of(j) == at
                  and j.get("issue") not in (None, "")] for at in (HELD, WAITING, ASKED)}
    has_a_job = {str(j.get("issue")) for j in live}
    overlaps = overlaps or {}

    def said(card, behind) -> str:
        if card in overlaps:  # an overlap is waiting, and says which card and area or path
            hold = overlaps[card]
            return said_overlaps(project, card, hold.behind, hold.area,
                                 unread=getattr(hold, "unread", ""),
                                 detail=getattr(hold, "detail", ""),
                                 cause=getattr(hold, "cause", ""),
                                 path=getattr(hold, "path", False), language=language)
        return said_waits(project, lane, card, behind, language=language)

    waiting = [{"card": card, "behind": behind, "said": said(card, behind)}
               for card, behind in waits.items() if card not in has_a_job]
    waiting += [{"card": card, "behind": on, "said": said_depends(card, on, language=language)}
                for card, on in (depends or {}).items()
                if on and card not in waits and card not in has_a_job]
    return {"lane": lane, "running": sum(1 for j in live if place_of(j) == HELD),
            "cards": where[HELD], "waiting": waiting,
            "turns": [{"card": c, "said": said_turn(project, c, language=language)}
                      for c in where[ASKED]],
            "parked": [{"card": c, "said": said_away(project, c, language=language)}
                       for c in where[WAITING]],
            **hot_paths_shown(project, lane)}


# ── what the roles are told of a lane ───────────────────────────────────────────────────────────
#
# THE ROLES WERE TOLD THE FLOOR, NEVER THE LANE. What a live job costs reached the product owner
# role as "one of this deployment's N job slots", and asked why nothing moved it answered "it is not
# a capacity problem" about a project whose lane of one was taken. Whatever describes a live or
# waiting job to the product owner role and to the Tech Lead says the project's lane, from here: who
# works in it, who takes the next place, and who waits for a person and holds none of it (ADR-0065);
# the floor only as the deployment's ceiling. ENGLISH, as every fact the roles read: it is read by a
# model, which answers in the person's language.

def told(project: str, lane: int, jobs: list[dict], waits: dict[str, list[str]], *,
         slots: int, every_project: bool = True) -> dict:
    """One project's lane as the roles read it: `lane` (how many of its cards it builds at once),
    `running` (how many hold a place), `holders` (each card with a job, `since` when it stands where
    it stands, and its `place`: `held` while it works, `waiting` while it waits for a person and
    holds none, `asked` once it was answered and takes the next one), `waiting` (the cards the
    poller last left behind it), `full`, and the floor: `slots` (the deployment's ceiling, every
    project together) and `in_flight` (its jobs at work now — None when `jobs` are this project's
    alone, `every_project=False`, and the floor's count is not known)."""
    live = [j for j in jobs if j.get("project") == project and j.get("status") == "running"]
    holders = [{"card": str(j.get("issue")),
                "since": str((j.get("action") or {}).get("parked_at") or j.get("start_time")
                             or ""),
                "place": place_of(j),
                # its job did not answer (#145): where it stands is not known
                **({"unread": True} if j.get("unread") else {}),
                # merged, and its job still in its last steps: nobody is waited for
                **({"merged": True} if j.get("state") == "merged" else {})}
               for j in live if j.get("issue") not in (None, "")]
    with_a_job = {h["card"] for h in holders}
    places = [place_of(j) for j in live]
    return {"project": project, "lane": int(lane), "running": places.count(HELD),
            "full": places.count(HELD) + places.count(ASKED) >= int(lane), "holders": holders,
            "waiting": [str(c) for c in waits if str(c) not in with_a_job],
            "slots": int(slots),
            "in_flight": (sum(1 for j in jobs if j.get("status") == "running"
                              and place_of(j) == HELD) if every_project else None)}


def told_lines(lane: dict, *, card=None) -> list[str]:
    """`told`, as the lines the roles read — about `card` when one is named (a job's own lines),
    else about the project. Never says another slot of the floor is free for this project: the
    floor is said as the deployment's ceiling, and as full only when it is."""
    project = lane["project"]
    size = lane["lane"]
    cards = "one card" if size == 1 else f"{size} cards"
    turns = sum(1 for h in lane["holders"] if h["place"] == ASKED)
    room = size - lane["running"] - turns
    state = ("the lane is full" if lane["full"] else
             f"there is room in the lane for {room} more")
    lines = [f"- {project}'s lane: it builds {cards} at a time, and {lane['running']} of its cards "
             f"are at work now — {state}"]
    for holder in lane["holders"]:
        mine = card is not None and str(holder["card"]) == str(card).lstrip("#")
        since = f"since {holder['since'] or 'a moment it did not say'}"
        what = ("waits for a person and holds no place in the lane, "
                f"{since}: other cards start meanwhile, and it goes on when it is answered"
                if holder["place"] == WAITING else
                f"was answered and takes the next place in the lane, before any new card, {since}"
                if holder["place"] == ASKED else
                f"holds a place in the lane {since} — "
                + ("its change is merged and its job is doing its last steps: nobody is waited for"
                   if holder.get("merged") else
                   "its job did not answer: whether it is being worked on or waits for a person is "
                   "not known" if holder.get("unread") else "it is being worked on"))
        lines.append(f"- {shown(holder['card'])} {'(this card) ' if mine else ''}{what}")
    waiting = [shown(c) for c in lane["waiting"]]
    lines.append(f"- waiting behind {'it' if lane['full'] else 'the lane'}: {', '.join(waiting)}"
                 if waiting else f"- no card of {project} is waiting behind the lane")
    lines.append("- what frees the lane: the card at work merging, stopping or waiting for a "
                 "person — never an answer to a card that waits")
    in_flight = lane.get("in_flight")
    floor_full = in_flight is not None and lane["slots"] >= 1 and in_flight >= lane["slots"]
    lines.append(
        f"- the floor is the deployment's ceiling — {lane['slots']} jobs at once over every "
        f"project" + (f", {in_flight} at work now" if in_flight is not None else "")
        + (" — and it is full too" if floor_full else "")
        + f"; it is not {project}'s limit: a project's cards wait on its own lane, whatever the "
          f"floor has")
    return lines


# ── cards that wait behind one a person holds (the stop of 2026-12-12) ──────────────────────────

#: THE KNOB: how long cards may wait behind a pull request a person holds before the requester and
#: the operators are told — hours, the deployment's, bounded `HELD_TELL_BOUNDS`. Since ADR-0065 a
#: card waits behind it only when it `depends_on` it.
HELD_TELL_ENV = "BEEVERFORGE_LANE_HELD_TELL_AFTER_HOURS"
HELD_TELL_DEFAULT = 4.0
HELD_TELL_BOUNDS = (1.0, 72.0)


def held_tell_after_hours() -> float:
    """`BEEVERFORGE_LANE_HELD_TELL_AFTER_HOURS`, bounded 1 to 72; the default, 4, when it is unset
    or does not read as a number — said in the log, never a refusal."""
    raw = os.environ.get(HELD_TELL_ENV, "").strip()
    if not raw:
        return HELD_TELL_DEFAULT
    try:
        hours = float(raw)
    except ValueError:
        log.warning("%s=%r is not a number of hours — %s is used", HELD_TELL_ENV, raw[:40],
                    HELD_TELL_DEFAULT)
        return HELD_TELL_DEFAULT
    low, high = HELD_TELL_BOUNDS
    return min(max(hours, low), high)


def behind(project: str, card: str) -> list[str]:
    """The queued cards that wait for `card`, in their order: behind it on the lane while it works,
    and because they depend on it whatever it does (`record`) — `[]` when none does or the record
    cannot be read."""
    mine = str(card or "").strip().lstrip("#")
    return list(dict.fromkeys(
        waiting for what in ("waits", "depends")
        for waiting, ahead in recorded(project, what).items()
        if mine and mine in {str(a).strip().lstrip("#") for a in ahead}))

