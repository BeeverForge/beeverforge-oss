"""Each project's requirements, published through the metrics/event sink when they change (#1180).

A reader of the sink — a dashboard, a report, an archive — can follow each requirement of a
project from proposed to delivered without asking the deployment, by the rules of
`observability/publication.py`:

  · one row per requirement, keyed by its number: `number`, `title`, `status` (verbatim), `live`,
    `superseded_by` and `filed` (`cards` of `ref`, `stage` and `closed`, and `not_filed`); the
    publication's `meta` carries the `accepted` and `observed` counts;
  · every row, a removal included, and the `meta` carry `source`, the context repository they were
    read from (`forge.base.address_of`). The row's hash covers it, so after a change of repository
    everything is published again, a requirement that reads the same in both included;
  · withheld: the requirement's text and its decisions, `evidence`, `asked_by`, `dropped_reason`
    and the fronts left out with their titles and causes. `title` is cut to 200 characters;
  · bounded: at most 200 card refs, with `more` beyond; a row over 16 KiB is published without
    `cards` and with `more` (the total card count);
  · only changed rows land, and a round with no change publishes nothing;
  · an unreadable corpus publishes the `unreadable` marker, never no requirements; an unreadable
    board publishes each requirement with `filed.cards: null`, as the live read answers it;
  · a requirement that leaves the corpus is published with `removed: true`, once per source;
  · a sink that does not take `requirements` is given nothing and the corpus is not read for it;
  · a publication the sink did not take is offered again next round, the state is saved only
    once it landed, a stopped round remembers nothing for the rows it did not reach, and a held
    lock leaves the read to the holder.

The live list (`catalog.product_requirements`) and these rows are built from the same
`product.filed.filed_by_requirement`, so they agree field for field.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from beeverforge.locks import Lock, Waited, lock_for
from beeverforge.observability import publication
from beeverforge.observability.publication import (
    Publication,
    PublishedRow,
    PublishedState,
    RoundResult,
)

log = logging.getLogger("beeverforge.metrics")

#: The model's name on the sink — what a sink says it `takes`.
MODEL = "requirements"

#: How many characters of a requirement's title are published, as a card's title is bounded.
TITLE_CHARS = 200

#: At most this many card refs in a row, `more` naming how many follow them.
MAX_CARDS = 200

#: A row whose serialized body passes this size is published without `cards` and with `more`.
ROW_BYTES = 16 * 1024

#: How many times a holder reads again for a change made while it read — a bound, never a loop.
_REREADS = 3


@dataclass(frozen=True)
class Snapshot:
    """One read of a project: its requirements, the corpus counts and what the board filed."""

    requirements: list[Any]
    accepted: int
    observed: int
    filed: dict[int, dict] = field(default_factory=dict)
    nothing_filed: dict = field(default_factory=lambda: {"cards": [], "not_filed": 0})
    source: str = ""


@dataclass(frozen=True)
class Unread:
    """A corpus that could not be read, and the repository that was asked for it."""

    source: str = ""


def _said_of(source: str) -> dict:
    """`source` as a field, absent where there is no context repository to name."""
    return {"source": source} if source else {}


def _slim_cards(cards: list) -> list[dict]:
    """The cards a consumer needs: `ref`, `stage` and `closed` — no title (the board has it)."""
    out = []
    for card in cards:
        if isinstance(card, dict):
            out.append({"ref": str(card.get("ref") or ""), "stage": str(card.get("stage") or ""),
                        "closed": bool(card.get("closed"))})
        else:
            out.append({"ref": str(getattr(card, "ref", "") or ""),
                        "stage": str(getattr(card, "stage", "") or ""),
                        "closed": bool(getattr(card, "closed", False))})
    return out


def _row(requirement: Any, entry: dict, source: str = "") -> PublishedRow:
    """One requirement's published row, bounded and with its text withheld."""
    number = int(requirement.number)
    not_filed = int(entry.get("not_filed") or 0)
    cards = entry.get("cards")
    if cards is None:
        filed: dict[str, Any] = {"cards": None, "not_filed": not_filed}
        total = 0
        slim: list[dict] = []
    else:
        slim = _slim_cards(list(cards))
        total = len(slim)
        filed = {"cards": slim[:MAX_CARDS], "not_filed": not_filed}
        if total > MAX_CARDS:
            filed["more"] = total - MAX_CARDS
    body: dict[str, Any] = {
        "number": number,
        "title": str(getattr(requirement, "title", "") or "")[:TITLE_CHARS],
        "status": str(getattr(requirement, "status", "") or ""),
        "live": bool(getattr(requirement, "is_live", False)),
        "superseded_by": getattr(requirement, "superseded_by", None),
        "filed": filed,
        **_said_of(source),
    }
    if len(json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")) > ROW_BYTES:
        # A ROW TOO BIG CARRIES NO CARDS: `more` says how many there are, and `cards` is absent
        # (not null, which is the unreadable-board marker).
        body["filed"] = {"not_filed": not_filed, "more": total}
    return PublishedRow(key=str(number), hash=publication.content_hash(body), body=body)


def _now(clock: Callable[[], datetime]) -> datetime:
    now = clock()
    return now if now.tzinfo else now.replace(tzinfo=UTC)


def _read_snapshot(project) -> Snapshot | Unread | None:
    """The corpus and its filed cards; for a corpus that could not be read, `Unread` where the
    repository asked is known and `None` where it is not."""
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.product.filed import filed_by_requirement
    from beeverforge.product.loader import load_product_context

    try:
        token = forge_token_for(project) or deployment_forge_token(project)
    except Exception as exc:  # noqa: BLE001 — a row that needs none loads without one
        log.info("no forge credential resolved for %s (%s)",
                 getattr(project, "name", "?"), str(exc)[:160])
        token = None
    try:
        ctx = load_product_context(project, token=token)
    except Exception as exc:  # noqa: BLE001 — an unreadable context is the marker, never a crash
        log.warning("BEEVERFORGE_REQUIREMENTS_UNREAD project=%s — the context could not be "
                    "loaded (%s)", getattr(project, "name", "?"), str(exc)[:200])
        return None
    if not ctx.available:
        log.warning("BEEVERFORGE_REQUIREMENTS_UNREAD project=%s — %s",
                    getattr(project, "name", "?"), str(ctx.reason or "")[:200])
        return Unread(ctx.docs_source)
    corpus = ctx.corpus
    filed, nothing = filed_by_requirement(project)
    return Snapshot(requirements=list(corpus.requirements),
                    accepted=len(corpus.promises()), observed=len(corpus.observed()),
                    filed=filed, nothing_filed=nothing, source=ctx.docs_source)


def publish_round(project: str, *, read: Callable[[], object], sink: object,
                  state_path: Path, clock: Callable[[], datetime],
                  until: datetime | None = None,
                  time_left: Callable[[], bool] | None = None,
                  after_action: bool = False) -> RoundResult:
    """One read of `project`'s requirements, publishing only the rows that changed.

    `read` answers a `Snapshot`, or anything else (or a raise) for COULD NOT BE READ. `until` and
    `time_left` bound the round by time; a round stopped before reaching a row publishes and
    remembers nothing for it, and the next round reads again. NEVER RAISES."""
    if not publication.takes(sink, MODEL):
        return RoundResult(project, said=f"the sink does not take {MODEL}")
    lock = publication.lock_path(state_path)
    dirty = lock.with_name(lock.name + ".dirty")
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        held = lock_for(lock)
        done: RoundResult | None = None
        args = (project, read, sink, state_path, clock, until, time_left)
        if _locked(held):
            done = _hold(held, dirty, True, *args, after_action)
        elif not after_action:
            return RoundResult(project, said="a previous read of these requirements is "
                                             "still running")
        else:
            dirty.touch()
            if _locked(held):
                done = _hold(held, dirty, False, *args, True)
        for _ in range(_REREADS):
            if not dirty.exists() or not _locked(held):
                break
            done = _hold(held, dirty, False, *args, True) or done
        return done or RoundResult(project, said="a read of these requirements is running; "
                                                 "it reads once more before it ends")
    except Exception as exc:  # telemetry never fails the work it describes
        log.warning("BEEVERFORGE_REQUIREMENTS_PUBLICATION project=%s — %s: %s", project,
                    type(exc).__name__, str(exc)[:160])
        return RoundResult(project, said="the round failed")


def _locked(held: Lock) -> bool:
    try:
        held.acquire(timeout=0)
        return True
    except (Waited, OSError):
        return False


def _take_dirty(dirty: Path) -> bool:
    try:
        dirty.unlink()
        return True
    except FileNotFoundError:
        return False


def _hold(held: Lock, dirty: Path, first: bool, project: str, read: Callable[[], object],
          sink: object, state_path: Path, clock: Callable[[], datetime],
          until: datetime | None, time_left: Callable[[], bool] | None,
          after_action: bool) -> RoundResult | None:
    done = None
    try:
        if first:
            done = _round(project, read, sink, state_path, clock, until, time_left)
        for _ in range(_REREADS):
            if not _take_dirty(dirty):
                break
            done = _round(project, read, sink, state_path, clock, until, time_left)
    finally:
        held.release()
    return done


def _round(project: str, read: Callable[[], object], sink: object, state_path: Path,
           clock: Callable[[], datetime], until: datetime | None,
           time_left: Callable[[], bool] | None) -> RoundResult:
    state = PublishedState(state_path)
    now = _now(clock)

    def left() -> bool:
        if time_left is not None:
            return bool(time_left())
        return until is None or _now(clock) < until

    if not left():
        return RoundResult(project, said="no time left for a read this round")
    try:
        view = read()
    except Exception as exc:  # noqa: BLE001 — a read that raised has not read: say so
        log.warning("BEEVERFORGE_REQUIREMENTS_UNREAD project=%s — %s: %s", project,
                    type(exc).__name__, str(exc)[:160])
        view = None
    if not isinstance(view, Snapshot):
        pub = Publication(project=project, model=MODEL, ts=now.isoformat(), unreadable=True,
                          meta=_said_of(view.source if isinstance(view, Unread) else ""))
        something = state.header_changed(pub)
        if something and not publication.publish(sink, pub, state):
            return RoundResult(project, said="the sink did not take the publication")
        state.data["last_read"] = now.isoformat()
        state.save()
        return RoundResult(project, pages=1, published=0,
                           said="could not be read; published that it could not" if something
                           else "still could not be read")

    rows: list[PublishedRow] = []
    complete = True
    for requirement in sorted(view.requirements, key=lambda r: int(r.number)):
        if not left():
            complete = False
            break
        entry = view.filed.get(int(requirement.number), view.nothing_filed)
        try:
            rows.append(_row(requirement, entry, view.source))
        except Exception as exc:  # noqa: BLE001 — an unbuilt row is not published, said
            log.warning("a requirement row of %s could not be built (%s)", project,
                        str(exc)[:160])
            complete = False
            continue
    if complete:
        present = {row.key for row in rows}
        for key in sorted(set(state.hashes) - present):
            if not str(key).isdigit():
                continue
            body = {"number": int(key), "removed": True, **_said_of(view.source)}
            removed = PublishedRow(key=str(key), hash=publication.content_hash(body), body=body)
            if state.hashes.get(key) != removed.hash:
                rows.append(removed)
    meta = {"accepted": int(view.accepted), "observed": int(view.observed),
            **_said_of(view.source)}
    pub = Publication(project=project, model=MODEL, ts=now.isoformat(),
                      rows=state.changed(rows), meta=meta)
    something = bool(pub.rows) or state.header_changed(pub)
    if something and not publication.publish(sink, pub, state):
        return RoundResult(project, pages=1, said="the sink did not take the publication")
    state.data["last_read"] = now.isoformat()
    state.save()
    said = f"{len(pub.rows)} changed row(s) published" if something else "nothing changed"
    return RoundResult(project, pages=1, published=len(pub.rows) if something else 0, said=said)


def publish_project(project, *, after_action: bool = False, sink: object | None = None,
                    clock: Callable[[], datetime] | None = None,
                    until: datetime | None = None) -> RoundResult:
    """`project`'s requirements, read through the product's loader and its board and published.

    The sink is asked FIRST: a deployment whose sink does not take `requirements` reads no corpus
    and no board. NEVER RAISES."""
    name = str(getattr(project, "name", "") or "")
    try:
        from beeverforge.observability.registry import deployment_metrics_sink
        from beeverforge.paths import project_memory_dir

        sink = deployment_metrics_sink() if sink is None else sink
        cfg = getattr(project, "product", None)
        if cfg is None or not getattr(cfg, "enabled", True):
            return RoundResult(name, said="this project has no product role; nothing is "
                                          "published")

        def read() -> object:
            return _read_snapshot(project)

        return publish_round(
            name, read=read, sink=sink,
            state_path=project_memory_dir(project) / "requirements.json",
            clock=clock or (lambda: datetime.now(UTC)), until=until, after_action=after_action)
    except Exception as exc:  # telemetry never fails the work it describes
        log.warning("BEEVERFORGE_REQUIREMENTS_PUBLICATION project=%s — %s: %s", name,
                    type(exc).__name__, str(exc)[:160])
        return RoundResult(name, said="the round failed")


def schedule(project: str, publish: Callable[[], object]):
    """Run `publish` on the process's publication worker, after the caller has returned."""
    from beeverforge.observability import board_publication

    return board_publication.schedule(project, publish, key=f"requirements:{project}",
                                      event="REQUIREMENTS_PUBLICATION")


def schedule_for(project) -> None:
    """Schedule one after-action publication of `project`'s requirements. NEVER RAISES."""
    name = str(getattr(project, "name", "") or project)
    if not name:
        return

    def publish() -> None:
        target = project
        if isinstance(project, str):
            try:
                from beeverforge.registry import ProjectRegistry

                target = ProjectRegistry().get(project)
            except Exception as exc:  # noqa: BLE001 — no project to read, said
                log.warning("BEEVERFORGE_REQUIREMENTS_PUBLICATION project=%s — %s: %s", name,
                            type(exc).__name__, str(exc)[:160])
                return
        publish_project(target, after_action=True)

    try:
        schedule(name, publish)
    except Exception as exc:  # telemetry never fails the action it describes
        log.warning("BEEVERFORGE_REQUIREMENTS_PUBLICATION project=%s — %s: %s", name,
                    type(exc).__name__, str(exc)[:160])


def drain(timeout: float = 10.0) -> None:
    """Wait (bounded) for what is scheduled to have run — for a test, or a process ending."""
    from beeverforge.observability import board_publication

    board_publication.drain(timeout)
