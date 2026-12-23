"""The rows a deployment forwards to an external collector, and the allowlists they come from.

A collector outside the cell reads `job`, `agent_run` and `card_transition` rows. Nothing
downstream needs the ticket's title or the card record's free-text `why`: text that describes a
client's work would leave the cell on every row and be stored by whoever collects it. So a
forwarded row is built from an EXPLICIT ALLOWLIST per kind — never by copying the local row and
deleting fields — and a field added to a local row later is not sent until somebody adds it here.

THE CELL'S OWN STORE IS UNTOUCHED. `SqliteMetricsSink` and the sinks behind it keep writing whole
`MetricRecord` rows, so the panel still shows titles and `card_transition.why` readers still read
it. Only the payload this module builds crosses the boundary.

A CARD RECORD'S `facts` IS NOT AN ALLOWLISTED FIELD. It is a free-form bag the card door fills with
the ticket's title and a composed note (`lifecycle/card.py`: `known.setdefault("title", …)`), so
forwarding it wholesale would put the title back on the wire.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from beeverforge.lifecycle.record import KIND as CARD_TRANSITION

#: The fields of a `job` row that may leave the cell. The job's seven numbers are beside the
#: outcome's identifiers, state, cost and arm; `title` and `pr_url` are not here. `ending` is the
#: local row's own mark (`extra.ending`) of a job that ended, as against an attempt of it: without
#: it a collector counts the ending as one more attempt.
JOB_FIELDS: tuple[str, ...] = (
    "project", "ticket", "ts", "kind",
    "state", "wall_s", "total_cost_usd", "knowledge",
    "repair_passes", "review_rounds", "recoveries", "turns_total",
    "effort_budget_turns", "lanes", "queue_position", "ending",
)

#: The fields of an `agent_run` row that may leave the cell: which pass, on which model, what it
#: spent and how much it did (#271). Its `ticket` is a card's number or a platform word (`chat`).
AGENT_RUN_FIELDS: tuple[str, ...] = (
    "project", "ticket", "ts", "kind",
    "role", "model", "harness", "wall_s",
    "cost_usd", "num_turns", "input_tokens", "output_tokens",
    "cache_read_tokens", "cache_creation_tokens", "prompt_chars",
    "tool_calls", "repeated_calls", "refused_calls", "turns_to_first_edit",
)

#: The fields of a `card_transition` row that may leave the cell. Its transition fields live in
#: the local row's `extra`; `why`, `by`, `event_id` and `facts` are not here, and neither is an
#: effect's outcome row (it has no `event`).
CARD_RECORD_FIELDS: tuple[str, ...] = (
    "project", "ticket", "ts", "kind",
    "event", "before", "after", "effects",
)


def _plain(row: Any) -> Mapping[str, Any] | None:
    """A local row as a mapping — a stored dict, or a `MetricRecord` its caller did not dump."""
    if isinstance(row, Mapping):
        return row
    dump = getattr(row, "model_dump", None)
    if callable(dump):
        dumped = dump()
        return dumped if isinstance(dumped, Mapping) else None
    return None


def forward_row(row: Any) -> dict[str, Any] | None:
    """The allowlisted payload of ONE local row, or None for a kind that is not forwarded.

    Only the fields named for its kind are copied. WHAT A JOB OR A PASS DID NOT MEASURE IS ABSENT,
    never null and never a 0: an ending has no number of its attempts, and a queue that could not
    be read places nobody. A `card_transition` row without an `event` is an effect's outcome, not
    a transition, and is not forwarded. The source row is never modified, so the cell's own store
    and panel keep every field they had."""
    plain = _plain(row)
    if plain is None:
        return None
    kind = str(plain.get("kind") or "")
    if kind == "job":
        fields = JOB_FIELDS
    elif kind == "agent_run":
        fields = AGENT_RUN_FIELDS
    elif kind == CARD_TRANSITION:
        fields = CARD_RECORD_FIELDS
    else:
        return None
    extra = plain.get("extra")
    extra = extra if isinstance(extra, Mapping) else {}
    # An effect's outcome shares the kind but has no `event`: not a transition, never forwarded.
    if kind == CARD_TRANSITION and not (plain.get("event") or extra.get("event")):
        return None
    out: dict[str, Any] = {}
    for field in fields:
        if field in plain:
            value = plain[field]
        elif field in extra:
            value = extra[field]
        else:
            continue
        if value is None and kind != CARD_TRANSITION:
            continue
        out[field] = value
    return out


def forward_rows(rows: Iterable[Any]) -> list[dict[str, Any]]:
    """The forwarded payloads of `rows`: one per job, agent pass or card-record row, none for any
    other kind."""
    sent: list[dict[str, Any]] = []
    for row in rows:
        payload = forward_row(row)
        if payload is not None:
            sent.append(payload)
    return sent
