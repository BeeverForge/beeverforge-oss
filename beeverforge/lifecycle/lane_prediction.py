"""A card's predicted paths, computed where a record needs them (#1304, part b).

The hold reads a card's prediction at each scan (`runtime/temporal/activities.py`) and compares it
with the running cards'. The measurement reads, from the card's record, what was predicted and what
the run changed. This module computes the same prediction for a card at the moment its run starts
or its outcomes are applied — ONCE, through `areas.prediction_of` — and never for a project with
one lane or `hold_overlap` off: there it returns None before reading anything.
"""

from __future__ import annotations

import logging

log = logging.getLogger("beeverforge.lifecycle.lane_prediction")

_READ = object()


def as_facts(pred) -> dict:
    """What a card's record keeps of its `areas.Prediction`: its kind and values, and the path
    list a reader compares with `changed_paths`. `{}` for None."""
    if pred is None:
        return {}
    values = [str(v) for v in getattr(pred, "values", ()) or ()]
    kind = str(getattr(pred, "kind", "") or "")
    return {"predicted": {"kind": kind, "values": values,
                          "cause": str(getattr(pred, "cause", "") or ""),
                          "detail": str(getattr(pred, "detail", "") or "")},
            "predicted_kind": kind, "predicted_paths": values}


def _sizer_paths(verdicts, ref: str, card) -> list[str]:
    """The sizer's recorded paths for `card`'s digest, as the hold reads them: a later verdict
    without `touches` does not hide an earlier one's."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.runtime import endings

    found = verdicts.get(canonical_ref(ref)) if verdicts else None
    if not found:
        return []
    digest = endings.digest(card)
    for verdict in found:
        if verdict.touches and verdict.digest == digest:
            return list(verdict.touches)
    return []


def recording_on(project) -> bool:
    """Whether this project records predictions and wait paths at all: a project with a lane above
    one and the hold on. A one-lane project reads and computes nothing new."""
    from beeverforge.runtime import lanes, overlap

    try:
        return bool(overlap.is_on(project, lanes.lane_of(project)))
    except Exception as exc:  # noqa: BLE001 — a lane unknown is not a lane above one
        log.info("BEEVERFORGE_LANE_PREDICTION_UNREAD project=%s — the lane could not be read (%s)",
                 getattr(project, "name", "?"), str(exc)[:120])
        return False


def prediction_for(project, card: str, *, tracker=None, area_map=_READ):
    """The prediction of `card` as the hold reads it, or None when the hold is off — a project with
    one lane, or `hold_overlap: false`, reads and computes nothing. Never raises: what cannot be
    read is an `unknown` prediction with its cause."""
    from beeverforge import areas

    if not recording_on(project):
        return None
    ref = str(card).strip().lstrip("#")
    derived: tuple[str, ...] = ()
    try:
        if area_map is _READ:
            try:
                from beeverforge.loader import load_manifest

                manifest = load_manifest(project)
                area_map = dict(manifest.areas)
                derived = tuple(manifest.derived_files)
            except Exception as exc:  # noqa: BLE001 — not read is not "no map"
                log.info("BEEVERFORGE_LANE_PREDICTION_UNREAD project=%s — the manifest could not "
                         "be read (%s)", getattr(project, "name", "?"), str(exc)[:120])
                area_map = None
        if tracker is None:
            from beeverforge.lifecycle.ports import Ports

            tracker = Ports(project).tracker
        ticket = tracker.get_ticket(ref)
        if ticket is None:
            raise KeyError(f"no card #{ref}")
        from beeverforge.runtime import ready

        verdicts = ready.verdicts_of(project, [ref])
        if verdicts is None:
            return areas.Prediction(
                "unknown", cause="record",
                detail="the record of its predicted paths could not be read")
        sizer = _sizer_paths(verdicts, ref, ticket)
        prediction = areas.prediction_of(ticket, area_map, sizer_paths=sizer, derived=derived)
        if area_map == {} and getattr(prediction, "kind", "") == "paths":
            from beeverforge.runtime import hot_paths

            hot = tuple(hot_paths.read(project).get("paths") or ())
            prediction = hot_paths.touching(prediction, hot, derived=derived)
        return prediction
    except Exception as exc:  # noqa: BLE001 — a prediction that cannot be read is unknown
        log.info("BEEVERFORGE_LANE_PREDICTION_UNREAD project=%s card=%s — %s",
                 getattr(project, "name", "?"), ref, str(exc)[:160])
        return areas.Prediction("unknown", cause="card", detail=str(exc)[:120])


def prediction_facts(project, card: str, *, tracker=None, area_map=_READ) -> dict:
    """`as_facts(prediction_for(...))` — `{}` when the hold is off or the prediction is not read."""
    try:
        return as_facts(prediction_for(project, card, tracker=tracker, area_map=area_map))
    except Exception as exc:  # noqa: BLE001 — measuring never costs a run its outcome
        log.info("BEEVERFORGE_LANE_PREDICTION_UNREAD project=%s card=%s — %s",
                 getattr(project, "name", "?"), str(card), str(exc)[:160])
        return {}
