"""Replay the door before the lane on cards whose outcome is known — measured like a classifier
(ready-before-the-lane §4).

    python tools/evaluate_readiness.py --cards <cards.json> --labels <labels.json>
        [--project <name>] [--code <dir> --context <dir>] [--answers <json>] [--record <json>]
        [--only <ref,ref>] [--shard <i>/<n>] [--json]

WHAT IT DOES. For every card of `--cards` — a list of `{ref, title, state, outcome, body, criteria,
comments: [{at, author, body}], delivered: [refs]}` (`delivered`, optional: the cards the board
showed delivered WHEN THE CARD WAS JUDGED, so a wait on one of them is judged as the door judges
it then; without it, the replay knows nothing of the board) — it runs the two steps the
door takes, with NO RUN and NO WRITE:
the card's contract (`product/contract.py::validate`, deterministic) against the trees a run of it
would have, and, when the contract is incomplete, the rehearsal (`runtime/rehearsal.py::ask`, the
one pre-flight model call, read only) whose plan the platform then verifies (`rehearsal.verify`).
Nothing is said on any card, nothing is routed, recorded, split or started.

It prints, per card, what was EXPECTED (`--labels`: `{"stopped": [refs], "delivered_clean": [refs],
"made_deliverable": [refs]}` — a card that stopped for a person should be refused, one delivered
without a stop should start), the VERDICT (`start`, `refuse`, or `could-not-run`), the MISSING
items and their CAUSE; and the totals: CAUGHT (a stopped card refused), MISSED (a stopped card
started), WRONGLY REFUSED (a delivered card refused). `--json` prints the same as one JSON document.

A CARD THAT STOPPED FOR WHAT THE FACTORY LACKED THEN, AND HAS NOW (`made_deliverable`) — the
builder could not open the product's documents, and is lent them today — is expected to START: the
cause was removed, and a door that still refused it would hold a card nobody has to change. They
are counted apart (MADE DELIVERABLE: how many of them start), never as caught and never as missed:
that such a card is now delivered is something only a run can prove.

WHERE IT RUNS.
  * In a deployment (`--project <name>`): inside one of its worker containers, with the deployment's
    registry, repository cache and model credential — exactly what a door would read. The card's
    code repository is brought up through the repository cache at the head of its base branch, and
    the product's documents at the commit a run would be lent. A card may name a `commit` (and a
    `context_commit`): its trees are then read at those commits, as they were when it ran.
  * Offline (`--code <dir> --context <dir>`): over two directories standing for the trees, with
    the model's answers recorded beforehand (`--answers`, `{ref: "<the final message>"}`) — the
    repository's own fixture runs this way in CI. `--record <file>` writes the answers a live run
    got, so a set can be replayed without the model.

A LIVE RUN IS LONG, AND IS NEVER PAID FOR TWICE. `--record` writes its file after EVERY card, and
reads it first: a run that stopped is started again with the same command and asks the model only
for the cards it has no answer for (`--answers` and `--record` may be given together, and the same
file may be both). WITH `--answers` AND NO `--record` THE MODEL IS NEVER ASKED: a card the set
holds no answer for could not run, and says so. `--only` judges the cards named; `--shard i/n`
judges every n-th card from the i-th, so n processes share one set, each recording to its own
file. A change to the DETERMINISTIC parts is measured with `--answers` alone, in minutes; only a
change to the rehearsal's prompt or to the shape of its answer needs the model again.

THE LABELLED DATA IS A DEPLOYMENT'S, NEVER THIS REPOSITORY'S: it is a client's cards. Only the small
generic fixture under `tests/fixtures/ready_before_the_lane/` lives here.

THE TOTALS, AND WHAT THEY HIDE. WRONGLY REFUSED is also said by cause (`refused_by_cause`): a card
held to WAIT for another card starts by itself when that card is delivered, and a card sent to the
product owner costs a person's time — the two are not the same mistake. And a label is only as
good as the text it is for: a card whose text was rewritten after it stopped is judged on the text
that was later delivered, and "missed" says nothing there.

A change to the contract or to the rehearsal ships only if this replay does not get worse on either
CAUGHT or WRONGLY REFUSED.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

START, REFUSE, COULD_NOT_RUN = "start", "refuse", "could-not-run"
#: What is expected of a card that stopped for a cause since removed (`made_deliverable`).
START_NOW = "start-now"


@dataclass
class Outcome:
    ref: str
    title: str
    expected: str
    verdict: str
    cause: str = ""
    kind: str = ""
    missing: list[str] = field(default_factory=list)
    pasted: int = 0
    planned: int = 0
    note: str = ""
    #: the details the rehearsal left to the builder: what the door did NOT hold the card for
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"ref": self.ref, "title": self.title, "expected": self.expected,
                "verdict": self.verdict, "cause": self.cause, "kind": self.kind,
                "missing": self.missing, "pasted": self.pasted, "planned": self.planned,
                "note": self.note, "notes": self.notes}


# ── the inputs ──────────────────────────────────────────────────────────────────────────────────

def _load(path: str, what: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"evaluate_readiness: {what} {path!r} could not be read ({exc})") from None


def _ref(value: object) -> str:
    text = str(value or "").strip()
    return text if text.startswith("#") or "-" in text else f"#{text}"


def the_card(raw: dict, *, repo: str = ""):
    """A card of `--cards` as the factory reads it: its body parsed by the tracker's parser, its
    criteria from the list when the body carries none."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.contracts.ticket import AcceptanceCriterion

    ref = _ref(raw.get("ref"))
    ticket = parse_ticket_body(id=ref, title=str(raw.get("title") or ""),
                               body=str(raw.get("body") or ""), repo=repo)
    listed = [str(c).strip() for c in raw.get("criteria") or [] if str(c).strip()]
    if listed and not ticket.acceptance_criteria:
        ticket = ticket.model_copy(update={"acceptance_criteria": [
            AcceptanceCriterion(text=c) for c in listed]})
    return ticket


def expected_of(ref: str, labels: dict) -> str:
    stopped = {_ref(r) for r in labels.get("stopped") or []}
    clean = {_ref(r) for r in labels.get("delivered_clean") or []}
    freed = {_ref(r) for r in labels.get("made_deliverable") or []}
    return (REFUSE if ref in stopped else START if ref in clean else START_NOW if ref in freed
            else "")


# ── the trees ───────────────────────────────────────────────────────────────────────────────────

def _listed(root: Path) -> list[str]:
    """Every file under `root`, by its path from it — what a door looks a named material up in."""
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                  if p.is_file() and ".git" not in p.relative_to(root).parts)


def as_it_was(delivered) -> object:
    """`Reach.delivered` as the board stood WHEN THE CARD WAS JUDGED: the cards a card of `--cards`
    lists under `delivered` were delivered then, and every other card was not. None when the card
    lists nothing: the replay then knows nothing of the board, and judges as before."""
    if not isinstance(delivered, list):
        return None
    from beeverforge.product.readiness import ref_key

    done = {ref_key(_ref(d)) for d in delivered}
    return lambda card: ref_key(card) in done


def offline_reach(code: Path, context: Path | None, ticket, delivered=None):
    """The builder's reach over two directories: the code tree and the product's documents.
    `delivered`: the cards delivered when the card was judged (`as_it_was`)."""
    from beeverforge.product import contract, readiness
    from beeverforge.runtime import product_material

    code = code.resolve()

    def in_code(path: str) -> bool:
        # `contract.relative`, never `lstrip("./")`: that eats the dot of `.github/x` and of the
        # project's own manifest folder, and a file that is there reads as absent
        try:
            target = (code / contract.relative(path)).resolve()
            target.relative_to(code)
        except (OSError, ValueError):
            return False
        return target.exists()

    requirement = None
    if context is not None:
        source = product_material.card_source(getattr(ticket, "raw", "") or "")
        if source is not None:
            found = context / source.path if source.path else None
            if (found is None or not found.is_file()) and source.requirement is not None:
                numbered = sorted(context.rglob(f"{source.requirement:04d}-*.md"))
                found = numbered[0] if numbered else None
            requirement = (found.read_text(encoding="utf-8")
                           if found is not None and found.is_file() else "")
    return contract.Reach(
        code=in_code, code_commit="offline",
        context=product_material.reach_in(context) if context is not None else None,
        context_commit="offline" if context is not None else "",
        context_repo="offline" if context is not None else "",
        requirement=requirement, gates=tuple(_offline_gates(code)),
        docs_folders=readiness.DOCS_FOLDERS, delivered=as_it_was(delivered),
        code_files=lambda: _listed(code),
        context_files=(lambda: _listed(context)) if context is not None else None)


def _offline_gates(code: Path) -> list[str]:
    from beeverforge import namespace
    from beeverforge.product import readiness
    from beeverforge.util import yaml_io

    manifest = code / namespace.MANIFEST
    if not manifest.is_file():
        return []
    from beeverforge.contracts.manifest import Manifest

    return readiness.gates_of(Manifest.model_validate(yaml_io.load(manifest.read_text())))


# ── one card ────────────────────────────────────────────────────────────────────────────────────

def judge(ticket, reach, *, answer: str | None, ask=None) -> Outcome:
    """Sections 2 and 3 for one card: its contract, then — when the contract is incomplete — the
    rehearsal's answer (`answer`, recorded; else `ask()`, the model), verified."""
    from beeverforge.product import contract
    from beeverforge.runtime import rehearsal
    from beeverforge.runtime.temporal.activities import _parse_verdict

    out = Outcome(ref=str(ticket.id), title=ticket.title, expected="", verdict=START)
    found = contract.validate(ticket, reach)
    if found.missing:
        out.verdict, out.kind, out.cause = REFUSE, "contract", found.cause
        out.missing = [contract.said(m) for m in found.missing]
        return out
    if found.complete:
        out.kind = "contract"
        return out
    out.kind = "rehearsed"
    text = answer
    if text is None and ask is not None:
        try:
            text = ask()
        except Exception as exc:  # noqa: BLE001 — said in the card's line, and counted apart
            out.verdict, out.note = COULD_NOT_RUN, f"the model could not be asked: {exc}"[:300]
            return out
    if text is None:
        out.verdict, out.note = COULD_NOT_RUN, "no recorded answer, and no model to ask"
        return out
    verdict = _parse_verdict(text)
    if verdict is None:
        out.verdict, out.note = COULD_NOT_RUN, "the answer carried no verdict"
        return out
    if verdict.verdict in ("split", "unclear"):
        out.verdict, out.cause = REFUSE, "card-content"
        out.missing = ([f"the card is more than one outcome: {verdict.reasons}"]
                       if verdict.verdict == "split" else list(verdict.questions)
                       or [verdict.reasons])
        return out
    # A WAIT ON A CARD ALREADY DELIVERED HOLDS NOTHING: the door asks the judge only about cards
    # open on the board (`_waits_to_judge`), and the pickup lets a card by once what it waits for
    # is delivered
    waited = [w for w in verdict.waits if w.get("waits")
              and not contract.delivered(reach, str(w.get("card") or ""))]
    if waited:
        out.verdict, out.cause = REFUSE, "wait"
        out.missing = [f"the delivery of {w['card']} first" for w in waited]
        return out
    plan = rehearsal.parse({"plan": verdict.steps if verdict.planned else None,
                            "missing": verdict.missing if verdict.planned else None})
    checked = rehearsal.verify(plan, ticket, reach)
    out.planned = len(checked.steps)
    out.notes = [f"criterion {n.criterion}: {n.text}" if n.criterion else n.text
                 for n in checked.notes]
    if not checked.ok:
        # as the door routes it: by what the card needs, else by the rehearsal's own failures
        out.verdict, out.cause = REFUSE, contract.cause_of(checked.routed)
        out.missing = [contract.said(m) for m in checked.routed]
    return out


def _pasted(raw: dict, ticket) -> int:
    """How much material its requester pasted in the card's thread — what the door would file as a
    document and cite before asking anybody (`ready.file_what_was_pasted`)."""
    from types import SimpleNamespace

    from beeverforge.product import contract

    thread = [SimpleNamespace(author=str(c.get("author") or ""), body=str(c.get("body") or ""),
                              created_at=str(c.get("at") or ""))
              for c in raw.get("comments") or [] if isinstance(c, dict)]
    return len(contract.pasted(thread))


# ── a deployment ────────────────────────────────────────────────────────────────────────────────

class _Deployment:
    """What a door reads in a deployment, for one project: the registry entry, the card's checkout
    through the repository cache, the product's documents, and the model."""

    def __init__(self, name: str):
        from beeverforge.registry import ProjectRegistry

        self.project = ProjectRegistry().get(name)
        #: one checkout per repository for the whole replay: the repository cache is the live
        #: factory's too, and a fetch per card is a hundred fetches beside its doors
        self._checkouts: dict = {}

    def reach_and_ask(self, ticket, raw: dict):
        from beeverforge.runtime import product_material, rehearsal
        from beeverforge.runtime.card_repo import _ref_repo
        from beeverforge.runtime.temporal import activities as acts

        repo, _bare = _ref_repo(self.project, ticket.id)
        if repo not in self._checkouts:
            self._checkouts[repo] = acts._worker_checkout(self.project, repo)
        checkout, manifest, _url, _token = self._checkouts[repo]
        commit = str(raw.get("commit") or "").strip()
        if commit:
            checkout = _at_commit(checkout, commit)
        reach = acts._the_builders_reach(self.project, ticket, manifest, checkout)
        if isinstance(raw.get("delivered"), list):
            # THE BOARD AS IT WAS when the card was judged, not as it is at the replay
            reach = type(reach)(**{**reach.__dict__, "delivered": as_it_was(raw["delivered"])})
        if raw.get("context_commit") and reach.context_at is not None:
            pinned = str(raw["context_commit"]).strip()
            reach = type(reach)(**{**reach.__dict__, "context": lambda p: reach.context_at(
                p, pinned), "context_commit": pinned})

        def ask() -> str:
            # NO WRITE: lent as to a rehearsal, never recorded as what a run of the card was lent
            material = product_material.lend(self.project, ticket, for_a_run=False)
            try:
                res = rehearsal.ask(self.project, ticket, checkout=checkout, manifest=manifest,
                                    material=material, explore=bool(
                                        manifest.preflight.code_check))
            finally:
                product_material.give_back(material)
            return acts._sizer_result_text(res)

        return reach, ask


def _at_commit(checkout: Path, commit: str) -> Path:
    """`commit`'s tree, exported beside the checkout — the code as the card's run had it."""
    import subprocess
    import tarfile

    dest = Path(tempfile.mkdtemp(prefix="beeverforge-replay-"))
    proc = subprocess.run(["git", "-C", str(checkout), "archive", "--format=tar", commit],
                          capture_output=True, check=False)
    if proc.returncode != 0:
        raise SystemExit(f"evaluate_readiness: the commit {commit} is not in the checkout "
                         f"({proc.stderr.decode('utf-8', 'replace').strip()[:200]})")
    import io

    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r") as tar:
        tar.extractall(dest, filter="data")
    return dest


# ── the run ─────────────────────────────────────────────────────────────────────────────────────

def evaluate(cards: list[dict], labels: dict, *, project: str = "", code: str = "",
             context: str = "", answers: dict | None = None,
             record: dict | None = None, only: set[str] | None = None,
             shard: tuple[int, int] | None = None, keep=None) -> dict:
    """Every card judged, and the totals. `answers` are recorded model answers by ref; `record`,
    when given, receives the answers a live run got — and answers a card it already holds, so a
    run that stopped is not paid for twice; `keep()` is called after each answer it receives.
    `only` are the refs judged (all when None); `shard` is `(i, n)`: every n-th card from the
    i-th."""
    deployment = _Deployment(project) if project else None
    results: list[Outcome] = []
    for position, raw in enumerate(cards):
        if not isinstance(raw, dict):
            continue
        if shard is not None and position % shard[1] != shard[0] % shard[1]:
            continue
        ticket = the_card(raw, repo=project or "offline")
        if only is not None and ticket.id not in only:
            continue
        known = {**(record or {}), **(answers or {})}
        recorded = known.get(ticket.id) or known.get(ticket.id.lstrip("#"))
        if deployment is not None:
            reach, ask = deployment.reach_and_ask(ticket, raw)
            if answers is not None and record is None:
                # RECORDED ANSWERS AND NOWHERE TO RECORD: the replay of a set, never a live run. A
                # card the set has no answer for could not run — it is not asked, and its answer
                # thrown away, behind the back of whoever asked for a replay "without the model"
                ask = None
        else:
            reach = offline_reach(Path(code), Path(context) if context else None, ticket,
                                  delivered=raw.get("delivered"))
            ask = None

        def asked(ask=ask, ref=ticket.id) -> str:
            text = ask()
            if record is not None:
                record[ref] = text
                if keep is not None:
                    keep()
            return text

        outcome = judge(ticket, reach, answer=recorded, ask=asked if ask is not None else None)
        outcome.expected = expected_of(ticket.id, labels)
        outcome.pasted = _pasted(raw, ticket)
        results.append(outcome)
    return {"cards": [r.as_dict() for r in results], "totals": totals(results)}


def totals(results: list[Outcome]) -> dict:
    caught = sum(1 for r in results if r.expected == REFUSE and r.verdict == REFUSE)
    missed = sum(1 for r in results if r.expected == REFUSE and r.verdict == START)
    wrong = [r for r in results if r.expected == START and r.verdict == REFUSE]
    by_cause: dict[str, int] = {}
    for r in wrong:
        by_cause[r.cause or "card-content"] = by_cause.get(r.cause or "card-content", 0) + 1
    freed = [r for r in results if r.expected == START_NOW]
    return {"cards": len(results), "caught": caught, "missed": missed,
            "wrongly_refused": len(wrong), "refused_by_cause": by_cause,
            "made_deliverable": len(freed),
            "made_deliverable_start": sum(1 for r in freed if r.verdict == START),
            "could_not_run": sum(1 for r in results if r.verdict == COULD_NOT_RUN),
            "unlabelled": sum(1 for r in results if not r.expected),
            "stopped": sum(1 for r in results if r.expected == REFUSE),
            "delivered_clean": sum(1 for r in results if r.expected == START)}


def _printed(report: dict) -> str:
    lines = []
    for r in report["cards"]:
        head = (f"{r['ref']:>8}  expected {r['expected'] or '-':<9} verdict {r['verdict']:<13} "
                f"{r['cause'] or '':<20} {r['title'][:60]}")
        lines.append(head)
        for item in r["missing"]:
            lines.append(f"          - {item[:300]}")
        for item in r.get("notes") or ():
            lines.append(f"          note: {item[:300]}")
        if r["pasted"]:
            lines.append(f"          ({r['pasted']} pasted in its thread: the door would file it)")
        if r["note"]:
            lines.append(f"          ({r['note']})")
    t = report["totals"]
    lines += ["", f"cards {t['cards']}  stopped {t['stopped']}  delivered clean "
                  f"{t['delivered_clean']}  unlabelled {t['unlabelled']}",
              f"CAUGHT {t['caught']}  MISSED {t['missed']}  WRONGLY REFUSED "
              f"{t['wrongly_refused']}  could not run {t['could_not_run']}"]
    if t.get("refused_by_cause"):
        lines.append("wrongly refused, by cause: " + ", ".join(
            f"{cause} {n}" for cause, n in sorted(t["refused_by_cause"].items())))
    if t.get("made_deliverable"):
        lines.append(f"MADE DELIVERABLE {t['made_deliverable_start']} of {t['made_deliverable']} "
                     f"start (they stopped for what the factory lacked then, and has now)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cards", required=True, help="the cards: a JSON list")
    ap.add_argument("--labels", required=True,
                    help='{"stopped": [refs], "delivered_clean": [refs]}')
    ap.add_argument("--project", default="", help="the registered project (in a deployment)")
    ap.add_argument("--code", default="", help="offline: the code tree")
    ap.add_argument("--context", default="", help="offline: the product's documents")
    ap.add_argument("--answers", default="", help="recorded model answers, {ref: text}")
    ap.add_argument("--record", default="", help="write the answers a live run got here, after "
                                                 "every card; read first, so a run resumes")
    ap.add_argument("--only", default="", help="judge only these refs (comma-separated)")
    ap.add_argument("--shard", default="", help="i/n: every n-th card from the i-th (0-based)")
    ap.add_argument("--json", action="store_true", help="print one JSON document")
    args = ap.parse_args(argv)
    if not args.project and not args.code:
        ap.error("name the deployment's project (--project) or the trees (--code [--context])")
    if args.project:
        # THE DEPLOYMENT'S OWN SETTINGS, read as the worker reads them at its start (and as the
        # command-line starter does): the working directory's `.env`, then the operator file,
        # which fills only what the container's environment did not set
        from dotenv import load_dotenv

        from beeverforge.namespace import operator_path

        load_dotenv(Path.cwd() / ".env")
        load_dotenv(operator_path("env"))
    cards = _load(args.cards, "the cards")
    labels = _load(args.labels, "the labels")
    if not isinstance(cards, list) or not isinstance(labels, dict):
        ap.error("--cards is a JSON list and --labels a JSON object")
    answers = _load(args.answers, "the answers") if args.answers else None
    record: dict | None = None
    if args.record:
        record = _load(args.record, "the recorded answers") if Path(args.record).is_file() else {}
        if not isinstance(record, dict):
            ap.error("--record is a JSON object of answers by ref")

    def keep() -> None:
        Path(args.record).write_text(json.dumps(record, ensure_ascii=False, indent=2),
                                     encoding="utf-8")

    shard = None
    if args.shard:
        try:
            i, n = (int(x) for x in args.shard.split("/", 1))
            shard = (i, n) if n > 0 and 0 <= i < n else None
        except ValueError:
            shard = None
        if shard is None:
            ap.error("--shard is i/n, with 0 <= i < n")
    only = {_ref(r) for r in args.only.split(",") if r.strip()} or None
    report = evaluate(cards, labels, project=args.project, code=args.code, context=args.context,
                      answers=answers, record=record, only=only, shard=shard,
                      keep=keep if record is not None else None)
    if record is not None:
        keep()
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else _printed(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
