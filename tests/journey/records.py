"""WHAT MUST ALWAYS BE TRUE IN THE RECORDS, read at the end of every leg. READS ONLY, and shares no
judgement with the product: it reads rows and files, never what the factory or a role concluded
from them. No model. For each rule, how many places were looked at and which of them break it (card
and requirement numbers with a reason, never a card's text).

The numbers in the rules' names are stable; a gap is a number with no rule here."""

from __future__ import annotations

import collections
import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta

import yaml

RULES = (
    "I1 working card <-> live job",
    "I2 nobody waits for what will not come",
    "I3 requirements in force",
    "I4 every open card is on the board",
    "I6 a question open here is open there",
    "I11 an open change has an owner",
    "I12 every stop says why",
    "I15 nothing twice",
)
WORKING = {"in_progress", "in_review"}
PERSON = {"needs_review", "needs_action"}


def bare(ref) -> str:
    return str(ref or "").strip().lstrip("#")


def header(body: str) -> dict:
    """The card's header, `{}` when it has none."""
    text = (body or "").replace("\r\n", "\n")
    if not text.startswith("---") or text.count("---") < 2:
        return {}
    try:
        found = yaml.safe_load(text.split("---", 2)[1])
    except yaml.YAMLError:
        return {"_unreadable": True}
    return found if isinstance(found, dict) else {}


def promised(body: str) -> str:
    """The number of the requirement the card says it carries out, or ""."""
    found = re.search(r"Executes \*\*REQ-0*(\d+)\*\*", body or "")
    return found[1] if found else ""


def statuses(files: dict[str, str]) -> dict[int, tuple[str, int | None]]:
    """number -> (status, replaced by), from the text of the requirement files."""
    found = {}
    for path, text in files.items():
        number = re.match(r"(?:REQ-?)?0*(\d+)", path.rsplit("/", 1)[-1], re.I)
        if not number:
            continue
        status = re.search(r"^[-*\s]*\**status:?\**:?\s*`?([A-Za-z]+)", text, re.I | re.M)
        by = re.search(r"^[-*\s]*\**status:?\**:?\s*`?superseded[- ]by\s+\[?`?(?:REQ-)?0*(\d+)",
                       text, re.I | re.M)
        found[int(number[1])] = (status[1].lower() if status else "?", int(by[1]) if by else None)
    return found


async def open_jobs(project: str) -> list[str]:
    """The cards of `project` the engine holds a job, or the watch of a deploy, for."""
    from beeverforge.runtime.temporal import view

    client = await view.connect()
    found = []
    async for run in client.list_workflows('ExecutionStatus="Running"'):
        if run.workflow_type == "JobWorkflow":
            owner, ref = view.parse_job_id(run.id)
        elif run.workflow_type == "DeployWatchWorkflow":  # merged, and not yet delivered
            owner, ref, _ = view.parse_watch_id(run.id)
        else:
            continue
        if owner == project:
            found.append(bare(ref))
    return found


def _rows(path, sql: str, *given) -> list[sqlite3.Row]:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=20)
    db.row_factory = sqlite3.Row
    try:
        return db.execute(sql, given).fetchall()
    finally:
        db.close()


def _events(metrics_db, project: str) -> dict[str, list[dict]]:
    found = collections.defaultdict(list)
    for row in _rows(metrics_db, "select sk,ts,data from metrics where kind='card_transition' "
                                 "and pk=? order by sk", project):
        if "#effect#" in row["sk"]:
            continue
        data = json.loads(row["data"])
        extra = data.get("extra") or {}
        facts = extra.get("facts") or {}
        if isinstance(facts, str):
            facts = json.loads(facts)
        if extra.get("event"):
            found[bare(data.get("ticket"))].append({
                "e": extra["event"], "ts": data.get("ts") or row["ts"],
                "why": extra.get("why") or "", "by": extra.get("by") or "", "f": facts})
    return found


def _last(events: list[dict], among: set[str]) -> dict | None:
    return next((e for e in reversed(events) if e["e"] in among), None)


def _cause(stop: dict) -> str:
    ended = stop["f"].get("ended_without_delivery")
    ended = ended if isinstance(ended, dict) else {}
    return (stop["why"] or stop["f"].get("reason") or stop["f"].get("note")
            or ended.get("reason") or "")


def read(project: str, *, board_db, metrics_db, requirements: dict[str, str],
         jobs: list[str]) -> dict[str, dict]:
    """Every rule of `RULES` over a deployment that is at rest. `requirements`: the files of the
    context repository, path to text; `jobs`: `open_jobs`."""
    from beeverforge.memory import ledger, store

    out: dict[str, dict] = {}

    def rule(name, looked, broken):
        out[name] = {"looked": looked, "broken": sorted(set(broken))}

    def board(sql):
        return _rows(board_db, sql, project)

    cards = {str(r["ref"]): dict(r) for r in board(
        "select ref,title,body,state,closed_reason,column_key from cards where project=?")}
    columns = {r["key"] for r in board("select key from columns where project=?")}
    gone = {str(r["ref"]) for r in board("select ref from removed_cards where project=?")}
    parts = collections.defaultdict(list)
    for row in board("select parent_ref,child_ref from links where project=?"):
        parts[bare(row[0])].append(bare(row[1]))
    events = _events(metrics_db, project)
    opened = {k: c for k, c in cards.items() if c["state"] == "open"}
    live = collections.Counter(jobs)

    # I1 a card in a working column has a live job, and a live job's card is open and not at rest
    broken = [(f"#{k}", f"in {c['column_key']} with no job") for k, c in opened.items()
              if c["column_key"] in WORKING and not live[k]]
    for job in jobs:
        card = cards.get(job)
        if card is None:
            broken.append((f"#{job}", "a job runs and the card does not exist"))
        elif card["state"] != "open":
            broken.append((f"#{job}", f"a job runs and the card is closed ({card['closed_reason']})"))
        elif card["column_key"] == "backlog":
            broken.append((f"#{job}", "a job runs and the card rests in backlog"))
    rule(RULES[0], sum(c["column_key"] in WORKING for c in opened.values()) + len(jobs), broken)

    # I2 nothing waits for what will never come
    waits = {k: [bare(x) for x in (header(c["body"]).get("depends_on") or []) if str(x).strip()]
             for k, c in opened.items()}

    def circle(start):  # whoever is reached from what it waits for, itself among them
        seen, todo = set(), list(waits.get(start, []))
        while todo:
            ref = todo.pop()
            if ref == start:
                return True
            if ref not in seen:
                seen.add(ref)
                todo += waits.get(ref, [])
        return False

    broken, looked = [], 0
    for k, on in waits.items():
        for w in on:
            looked += 1
            card = cards.get(w)
            if w == k:
                broken.append((f"#{k}", "waits for itself"))
            elif card is None and not re.fullmatch(r"[A-Za-z]*-?\d+", w):
                broken.append((f"#{k}", "waits for something in words, which names no card"))
            elif card is None:
                how = "was removed" if w in gone else "does not exist"
                broken.append((f"#{k}", f"waits for #{w}, which {how}"))
            elif card["state"] != "open" and card["closed_reason"] != "completed":
                how = f" (split into {len(parts[w])})" if parts.get(w) else ""
                broken.append((f"#{k}", f"waits for #{w}, closed undelivered{how}"))
    broken += [(f"#{k}", "waits in a circle") for k in waits if k not in waits[k] and circle(k)]
    broken += [(f"#{k}", "its header cannot be read") for k, c in opened.items()
               if header(c["body"]).get("_unreadable")]
    rule(RULES[1], looked, broken)

    # I3 requirements point at what is in force, and no open card carries out a retired one
    kept = statuses(requirements)
    broken, looked = [], len(kept)
    for number, (status, by) in kept.items():
        if status == "superseded" and by is None:
            broken.append((f"REQ-{number}", "replaced, and does not say by which"))
        if status == "superseded" and by is not None:
            if by not in kept:
                broken.append((f"REQ-{number}", f"replaced by REQ-{by}, which does not exist"))
            elif kept[by][0] == "dropped":
                broken.append((f"REQ-{number}", f"replaced by REQ-{by}, which was dropped"))
        if status == "?":
            broken.append((f"REQ-{number}", "has no readable status"))
    for k, card in opened.items():
        number = promised(card["body"])
        if not number:
            continue
        looked += 1
        found = kept.get(int(number))
        if found is None:
            broken.append((f"#{k}", f"carries out REQ-{number}, which does not exist"))
        elif found[0] in ("superseded", "dropped"):
            broken.append((f"#{k}", f"open, and carries out REQ-{number}, which is {found[0]}"))
    rule(RULES[2], looked, broken)

    # I4 an open card stands in a column of the board, a closed one in none that works
    broken = [(f"#{k}", f"open in '{c['column_key']}', which is no column where work waits")
              for k, c in opened.items()
              if c["column_key"] not in columns or c["column_key"] == "done"]
    broken += [(f"#{k}", f"closed and still in {c['column_key']}") for k, c in cards.items()
               if c["state"] != "open" and c["column_key"] in WORKING | PERSON | {"todo"}]
    rule(RULES[3], len(cards), broken)

    # I6 a question is open in the ledger exactly when the card's last word on it is the question
    over = {"question_answered", "closed", "withdrawn", "removed", "delivered", "discarded",
            "merged", "picked_up", "pr_opened"}
    asked = {k for k, es in events.items()
             if (last := _last(es, over | {"question_asked"})) and last["e"] == "question_asked"}
    owed = set()
    for item in ledger.fold(store.read(project, strict=True)):
        if item.kind == ledger.CARD_QUESTION and item.state in (ledger.OPEN, ledger.CHASED):
            said = str((item.context or {}).get("card") or item.subject)
            owed.add(bare(said.split("|")[0].split(":")[0]))
    broken = [(f"#{k}", "a question is owed on a card that "
               + ("does not exist" if k not in cards else "is closed"))
              for k in owed if k.isdigit() and (k not in cards or cards[k]["state"] != "open")]
    broken += [(f"#{k}", "the card asked and nothing in the ledger waits for the answer")
               for k in asked if k in opened and k not in owed]
    broken += [(f"#{k}", "the ledger waits for an answer the card already has")
               for k in owed if k in opened and k not in asked and events.get(k)]
    rule(RULES[4], len(owed) + len(asked), broken)

    # I11 a change that was opened belongs to somebody: a job, a person's column, or it ended
    ends = {"merged", "discarded", "closed", "withdrawn", "removed", "delivered", "stopped",
            "skipped", "reopened"}
    changes = {k: last for k, es in events.items()
               if (last := _last(es, ends | {"pr_opened"})) and last["e"] == "pr_opened"}
    rule(RULES[5], len(changes), [
        (f"#{k}", "a change is open, no job, card in "
         + (opened[k]["column_key"] if k in opened else "closed" if k in cards else "no list"))
        for k in changes if not live[k]
        and (k not in opened or opened[k]["column_key"] not in PERSON)])

    # I12 every stop of the last fortnight says why
    since = (datetime.now(UTC) - timedelta(days=14)).isoformat()
    stops = [(k, e) for k, es in events.items() for e in es
             if e["e"] in ("parked", "stopped", "skipped", "refused") and str(e["ts"]) >= since]
    rule(RULES[6], len(stops), [
        (f"#{k}", f"{e['e']} by {e['by'] or 'a person'} with no cause")
        for k, e in stops if not _cause(e)])

    # I15 nothing twice: one job a card, one open card a promise
    broken = [(f"#{k}", f"{n} jobs at once") for k, n in live.items() if n > 1]
    same = collections.defaultdict(list)
    for k, card in opened.items():
        same[(" ".join(card["title"].split()).casefold(), promised(card["body"]))].append(k)
    broken += [("#" + ", #".join(sorted(v, key=int)), "open cards with one title and requirement")
               for v in same.values() if len(v) > 1]
    rule(RULES[7], len(opened), broken)
    return out
