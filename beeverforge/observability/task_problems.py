"""The tasks that went badly, and why, read off the records that already exist (#19).

An operator's numbers (`observability/autonomy.py`, the cost dashboard) say how often a card was
repaired, parked or expensive; this names the cards, and shows what each one's records hold. No
store of its own: the metrics rows (`agent_run`, `job`), the card record (`card_transition`) and
the job journals' `review` and `validation` lines.

NOT RECORDED IS NOT ZERO. A number whose source holds nothing for the card is `None`: a card with
no pass recorded was not repaired zero times, and a card with no journal was not reviewed cleanly.

A CARD IS IN THE WINDOW when anything recorded about it falls in it, and its numbers cover its
whole record: the passes of a job are written when it ends, so bounding them by time would split
one card's repairs (`autonomy.py`'s rule).

PURE: rows and journal events in, dicts out. The routes (`api/app.py`) do the reading.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime

from beeverforge.contracts.refs import canonical_ref
from beeverforge.contracts.review import UNREAD_WORDS
from beeverforge.contracts.rubric import TOP_LEVEL
from beeverforge.lifecycle import record
from beeverforge.observability.autonomy import INTERVENTIONS, PARKED, PROMOTED, REPAIR_ROLES

#: Why a task can be on the list, in the order it is said.
REASONS = ("repair", "intervention", "inconclusive_review", "cost")

#: How much of one task's history its detail carries, newest kept; totals say how many there are.
MAX_REVIEWS, MAX_GATES, MAX_PARKS, MAX_ATTEMPTS = 20, 50, 20, 20


def _said(key: str, language: str | None, **params: object) -> str:
    from beeverforge.techlead import voice

    return voice.say(voice.TASKS, key, language, **params)


def _moment(value: object) -> datetime | None:
    from beeverforge.observability.query import _moment as moment

    return moment(value)


def review_criteria(review: Mapping, language: str | None = None) -> dict:
    """THE CRITERIA ONE REVIEW USED, from `review` — that attempt's own recorded data, never the
    configuration in force now. A review from before rubrics (ADR-0071) recorded none, and one whose
    rubric was refused used none; each says so."""
    seen = review.get("rubric")
    seen = seen if isinstance(seen, Mapping) else {}
    used = {name: str(seen[name]) if seen.get(name) else None
            for name in ("id", "version", "hash", "source")}
    levels = seen.get("levels") if used["id"] else None
    # a record with no level is a review that did not score every criterion
    levels = {str(k): v for k, v in levels.items()} if isinstance(levels, Mapping) else {}
    if used["id"]:
        said = _said("criteria.used", language, id=used["id"], version=used["version"] or "?",
                     source=used["source"] or "?")
        said += " " + (_said("criteria.levels", language, top=TOP_LEVEL, levels=", ".join(
            f"{k} {v}" for k, v in levels.items())) if levels
            else _said("criteria.no_levels", language))
    elif used["source"]:
        said = _said("criteria.refused", language, source=used["source"])
    else:
        said = _said("criteria.none", language)
    return {"recorded": bool(used["id"]), **used, "levels": levels or None, "said": said}


def inconclusive(event: Mapping) -> bool:
    """Whether a journal `review` line judged nothing (`contracts.review.unread_words`)."""
    return str(event.get("message") or "").startswith(UNREAD_WORDS)


def _of(event: Mapping, kind: str) -> bool:
    return event.get("kind") == kind


class _Card:
    def __init__(self, ref: str) -> None:
        self.ref = ref
        self.runs: list[dict] = []
        self.jobs: list[dict] = []
        self.history: record.History | None = None
        self.journal: list[dict] | None = None

    # ── the four facts, each `None` when nothing recorded it ───────────────────────────────────

    def repairs(self) -> int | None:
        if not self.runs:
            return None
        return sum(1 for r in self.runs if str(r.get("role") or "") in REPAIR_ROLES)

    def interventions(self) -> int | None:
        """A card the record met after its promotion had passed can show a park, never that
        nobody stepped in."""
        if self.history is None:
            return None
        count = sum(1 for r in self.history.rows if r.event in INTERVENTIONS)
        if count:
            return count
        return 0 if any(r.event == PROMOTED for r in self.history.rows) else None

    def reviews(self) -> list[dict]:
        return [e for e in self.journal or [] if _of(e, "review")]

    def inconclusive_reviews(self) -> int | None:
        reviews = self.reviews()
        return sum(1 for e in reviews if inconclusive(e)) if reviews else None

    def cost(self) -> float | None:
        priced = [float(r["cost_usd"]) for r in self.runs
                  if isinstance(r.get("cost_usd"), int | float)]
        return round(sum(priced), 4) if priced else None

    # ── what names it ──────────────────────────────────────────────────────────────────────────

    def _times(self) -> list[datetime]:
        stamps = [r.get("ts") for r in [*self.runs, *self.jobs]]
        stamps += [r.ts for r in (self.history.rows if self.history else ())]
        stamps += [e.get("ts") for e in self.journal or []]
        return [t for t in map(_moment, stamps) if t is not None]

    def within(self, since: datetime, until: datetime) -> datetime | None:
        """The newest moment recorded about it inside the window, or `None`."""
        inside = [t for t in self._times() if since <= t <= until]
        return max(inside) if inside else None

    def _newest_job(self, key: str) -> str:
        rows = sorted(self.jobs, key=lambda r: str(r.get("ts") or ""), reverse=True)
        return next((str(r[key]) for r in rows if r.get(key)), "")

    def pr_url(self) -> str | None:
        opened = [str((r.facts or {}).get("pr_url") or "")
                  for r in (self.history.rows if self.history else ())]
        return self._newest_job("pr_url") or next((u for u in reversed(opened) if u), None)

    def head(self) -> dict:
        return {
            "ref": self.ref,
            "title": self._newest_job("title") or None,
            "state": self._newest_job("state") or None,
            "pr_url": self.pr_url(),
            "repairs": self.repairs(),
            "interventions": self.interventions(),
            "inconclusive_reviews": self.inconclusive_reviews(),
            "cost_usd": self.cost(),
            # passes whose harness reported no price: the cost above does not hold them
            "unpriced_passes": sum(1 for r in self.runs
                                   if not isinstance(r.get("cost_usd"), int | float))
            if self.runs else None,
        }


def _cards(rows: Iterable[dict], journals: Mapping[str, list[dict]]) -> dict[str, _Card]:
    """Every CARD the records name: one with a job row, a card record or a journal. A pass alone
    names none — the product role and the backfill record passes under no card."""
    rows = list(rows)
    cards: dict[str, _Card] = {}

    def card(ref: object) -> _Card:
        key = canonical_ref(ref)
        return cards.setdefault(key, _Card(key))

    for ref, history in record.histories(
            [r for r in rows if r.get("kind") == record.KIND]).items():
        card(ref).history = history
    for row in rows:
        if row.get("kind") == "job":
            card(row.get("ticket")).jobs.append(row)
    for ref, events in journals.items():
        card(ref).journal = events
    for row in rows:
        if row.get("kind") == "agent_run":
            found = cards.get(canonical_ref(row.get("ticket")))
            if found is not None:
                found.runs.append(row)
    return cards


def _why(head: dict, language: str | None, min_repairs: int, min_cost: float | None) -> list[dict]:
    """Why this task is on the list: each reason with the sentence that says it."""
    said = []
    repairs, stepped = head["repairs"], head["interventions"]
    unread, cost = head["inconclusive_reviews"], head["cost_usd"]
    if repairs is not None and repairs >= min_repairs:
        said.append(("repair", _said("reason.repair", language, count=repairs)))
    if stepped:
        said.append(("intervention", _said("reason.intervention", language, count=stepped)))
    if unread:
        said.append(("inconclusive_review",
                     _said("reason.inconclusive_review", language, count=unread)))
    # no cost is "too much" on its own: only against the figure the caller names
    if min_cost is not None and cost is not None and cost >= min_cost:
        said.append(("cost", _said("reason.cost", language, cost=f"{cost:.2f}",
                                   floor=f"{min_cost:.2f}")))
    return [{"reason": r, "said": s} for r, s in said]


def task_list(rows: Iterable[dict], journals: Mapping[str, list[dict]], *, project: str,
              since: datetime, until: datetime, language: str | None = None,
              reason: str = "", min_repairs: int = 1, min_cost: float | None = None,
              offset: int = 0, limit: int = 50) -> dict:
    """One page of the project's tasks that went badly in the window, newest first. `rows` are the
    project's store rows; `journals` its journals' events by card ref."""
    found: list[tuple[datetime, dict]] = []
    unrecorded = dict.fromkeys(("repairs", "interventions", "inconclusive_reviews",
                                "cost_usd"), 0)
    in_window = 0
    for one in _cards(rows, journals).values():
        newest = one.within(since, until)
        if newest is None:
            continue
        in_window += 1
        head = one.head()
        for key in unrecorded:
            unrecorded[key] += head[key] is None
        why = _why(head, language, min_repairs, min_cost)
        if not why or (reason and reason not in [w["reason"] for w in why]):
            continue
        found.append((newest, {**head, "last_recorded": newest.isoformat(), "why": why}))
    found.sort(key=lambda pair: (pair[0], pair[1]["ref"]), reverse=True)
    page = [task for _, task in found[offset:offset + limit]]
    after = offset + len(page)
    return {
        "project": project,
        "since": since.isoformat(),
        "until": until.isoformat(),
        "tasks": page,
        "total": len(found),
        "in_window": in_window,
        "not_recorded": unrecorded,
        "next_cursor": str(after) if after < len(found) else "",
        "said": {"title": _said("title", language, project=project,
                                since=since.date().isoformat(), until=until.date().isoformat()),
                 "scope": _said("scope", language),
                 "not_recorded": _said("not_recorded", language)},
    }


def task_detail(rows: Iterable[dict], ref: str, journal: list[dict] | None, *,
                journal_unreadable: bool = False, language: str | None = None) -> dict | None:
    """Everything the records hold about one card, or `None` when they hold nothing. `journal` is
    its events; empty or `None` is no journal here."""
    from beeverforge.techlead.classify import classify

    ref = canonical_ref(ref)
    cards = _cards(rows, {ref: journal} if journal else {})
    one = cards.get(ref)
    if one is None:
        return None
    head = one.head()
    history = one.history.rows if one.history else ()
    parks = []
    for r in history:
        if r.event == PARKED:
            facts = r.facts or {}
            note = str(facts.get("note") or facts.get("reason") or r.why or "")
            state = str(facts.get("job_state") or "")
            parks.append({"ts": r.ts, "by": r.by, "note": note or None,
                          "cause": classify(note, state=state, stop=facts.get("stop")).cause})
    reviews = []
    for e in one.reviews():
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        reviews.append({
            "ts": e.get("ts"), "verdict": e.get("message"), "inconclusive": inconclusive(e),
            "findings_count": data.get("findings"), "findings": data.get("detail"),
            "cost_usd": data.get("cost_usd"), "criteria": review_criteria(data, language),
        })
    gates = [{"ts": e.get("ts"), "result": e.get("message"),
              "command": (e.get("data") or {}).get("command"),
              "exit_code": (e.get("data") or {}).get("exit_code")}
             for e in one.journal or [] if _of(e, "validation")]
    attempts = [{"ts": j.get("ts"), "state": j.get("state") or None,
                 **{k: j.get(k) for k in ("repair_passes", "review_rounds", "recoveries",
                                          "total_cost_usd", "wall_s")}}
                for j in sorted(one.jobs, key=lambda r: str(r.get("ts") or ""))
                if not (j.get("extra") or {}).get("ending")]
    journal_state = ("unreadable" if journal_unreadable else "read" if journal else "absent")
    said = {"not_recorded": _said("not_recorded", language),
            "acceptance": _said("acceptance.none", language),
            # said once for the task too: a task with no review line still has this place
            "criteria": review_criteria({}, language)["said"]}
    if journal_state != "read":
        said["journal"] = _said(f"journal.{journal_state}", language)
    return {
        **head,
        "why": _why(head, language, 1, None),
        "journal": journal_state,
        "acceptance": None,
        "reviews": reviews[-MAX_REVIEWS:],
        "reviews_total": len(reviews) if journal_state == "read" else None,
        "gates": gates[-MAX_GATES:],
        "gates_total": len(gates) if journal_state == "read" else None,
        "parks": parks[-MAX_PARKS:],
        "parks_total": len(parks) if one.history else None,
        "attempts": attempts[-MAX_ATTEMPTS:],
        # a card with no job row is one nothing recorded an attempt of
        "attempts_total": len(attempts) if one.jobs else None,
        "said": said,
    }
