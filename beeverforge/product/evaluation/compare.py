"""TWO RECORDS OF THE BATTERY, CASE BY CASE (#17). No model is called and nothing is judged again:
what each record says is set beside the other.

A RECORD THAT CANNOT BE RANKED IS NOT RANKED. Two runs of other questions, another fixture, other
judging rules or another judge measure different things: the difference is named, each run's own
numbers are shown, and no case is called better or worse. A record that does not say what it used
is not taken to have used the same.

A CASE IS `worse` WHEN ANY OF ITS THREE VERDICTS WENT FROM PASS TO FAIL, whatever else went up;
otherwise `inconclusive` when any verdict is undecided on either side; otherwise `better` when one
went from fail to pass; otherwise `same`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from beeverforge.product.evaluation.run import Answer, Record, money
from beeverforge.product.evaluation.score import NOT_APPLICABLE, VERDICTS, Verdict

Change = Literal["better", "worse", "same", "inconclusive", "not compared"]
CHANGES: tuple[Change, ...] = ("better", "worse", "same", "inconclusive")
_NAMES = {"correct": "correct", "cited": "cited", "abstained_correctly": "abstained correctly"}


class Unreadable(ValueError):
    """A file that is not a record of the battery."""


class Case(BaseModel):
    id: str
    change: Change
    #: per verdict: what it was and what it is (`pass`, `fail`, `undecided`, `not applicable`,
    #: `missing`)
    verdicts: dict[str, list[str]]
    note: str = ""


class Ratio(BaseModel):
    """Passed, over the cases the verdict applies to; the undecided ones are in the denominator."""

    passed: int
    of: int
    undecided: int


class Comparison(BaseModel):
    before: str
    after: str
    comparable: bool
    #: why the two cannot be ranked, empty when they can
    flags: list[str]
    #: what differs that the comparison is ABOUT (instructions, model, harness, commit)
    changed: list[str]
    #: what neither record says, or what weakens reading the difference as the change's
    notes: list[str]
    cases: list[Case]
    #: how many cases of each change; empty when not comparable
    counts: dict[str, int]
    totals: dict[str, dict[str, Ratio]]
    seconds: dict[str, float]
    #: USD; None is unknown
    cost_usd: dict[str, float | None]
    judge_cost_usd: dict[str, float | None]


def read(path: str | Path) -> Record:
    try:
        return Record.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as exc:
        raise Unreadable(f"{path} is not a record of the battery: {str(exc)[:300]}") from exc


def _state(v: Verdict) -> str:
    if v.decided_by == NOT_APPLICABLE:
        return NOT_APPLICABLE
    return "undecided" if v.passed is None else ("pass" if v.passed else "fail")


def _change(verdicts: dict[str, list[str]]) -> Change:
    pairs = [tuple(v) for v in verdicts.values()]
    if ("pass", "fail") in pairs:
        return "worse"
    if any("undecided" in p or (NOT_APPLICABLE in p and p[0] != p[1]) for p in pairs):
        return "inconclusive"
    return "better" if ("fail", "pass") in pairs else "same"


def _case(ident: str, a: Answer | None, b: Answer | None, *, ranked: bool) -> Case:
    verdicts = {name: [_state(getattr(x, name)) if x else "missing" for x in (a, b)]
                for name in VERDICTS}
    notes = [f"{side}: no answer ({x.failed})" for side, x in (("before", a), ("after", b))
             if x and x.failed]
    if a is None or b is None:
        notes.append("only in one of the two records")
    if not ranked:
        change: Change = "not compared"
    else:
        change = "inconclusive" if a is None or b is None else _change(verdicts)
    return Case(id=ident, change=change, verdicts=verdicts, note="; ".join(notes))


def _flags(a: Record, b: Record) -> list[str]:
    flags = []
    for what, x, y in (("the questions", a.questions_sha256, b.questions_sha256),
                       ("the fixture", a.fixture_sha256, b.fixture_sha256),
                       ("the judging rules", a.judging_sha256, b.judging_sha256)):
        if not x or not y:
            flags.append(f"{what}: unknown in {'both records' if x == y else 'one record'}")
        elif x != y:
            flags.append(f"{what} differ")
    for side, record in (("before", a), ("after", b)):
        if record.unread is None:
            flags.append(f"{side}: whether the role could read the product is unknown")
        elif record.unread:
            flags.append(f"{side}: the platform could not read something while the role answered "
                         f"({record.unread[0]})")
    if a.judge != b.judge:
        flags.append(f"the judge differs ({_engine(a.judge)} / {_engine(b.judge)})")
    elif not a.judge.model:
        flags.append("the judge's model: unknown in both records (name it with "
                     "BEEVERFORGE_REVIEWER_MODEL)")
    return flags


def _engine(h) -> str:
    return f"{h.harness}, model {h.model or 'unknown (the harness default)'}"


def _changed(a: Record, b: Record) -> tuple[list[str], list[str]]:
    changed, notes = [], []
    x, y = a.instructions, b.instructions
    if x is None or y is None:
        notes.append("the effective instructions are unknown in at least one record")
    else:
        if x.page_sha256 != y.page_sha256:
            changed.append(f"the role's page ({x.page} {x.page_sha256[:12]} → {y.page} "
                           f"{y.page_sha256[:12]})")
        if x.tools != y.tools:
            added, gone = sorted(set(y.tools) - set(x.tools)), sorted(set(x.tools) - set(y.tools))
            changed.append(f"the tools (added: {', '.join(added) or 'none'}; removed: "
                           f"{', '.join(gone) or 'none'})")
        elif x.tool_texts_sha256 != y.tool_texts_sha256:
            changed.append("what the tools say of themselves (same names)")
    if a.role.harness != b.role.harness:
        changed.append(f"the role's harness ({a.role.harness} → {b.role.harness})")
    if a.role.model != b.role.model:
        changed.append(f"the role's model ({a.role.model or 'the harness default'} → "
                       f"{b.role.model or 'the harness default'})")
    if not changed:
        notes.append("no difference in instructions or model is visible: what moved is variance "
                     "or something else in the code")
    elif len(changed) > 1:
        notes.append("more than one thing changed: a difference cannot be put down to one of them")
    if a.commit != b.commit:
        notes.append(f"other commits: {a.commit[:12]} → {b.commit[:12]}")
    for side, record in (("before", a), ("after", b)):
        if record.dirty is not False:
            notes.append(f"{side}: the checkout had uncommitted changes, or its state is unknown")
    if not (a.role.model and b.role.model):
        notes.append("the role's model is the harness default in at least one record: which "
                     "model that was is unknown")
    notes.append("one run of a small set: a regression aid, not proof of how the role performs")
    return changed, notes


def _ratios(record: Record) -> dict[str, Ratio]:
    return {name: Ratio(passed=t.passed, of=t.passed + t.failed + t.undecided,
                        undecided=t.undecided) for name, t in record.totals.items()}


def compare(a: Record, b: Record, *, before: str = "before", after: str = "after") -> Comparison:
    flags = _flags(a, b)
    one, two = {x.id: x for x in a.answers}, {x.id: x for x in b.answers}
    cases = [_case(i, one.get(i), two.get(i), ranked=not flags)
             for i in [*one, *(i for i in two if i not in one)]]
    changed, notes = _changed(a, b)
    return Comparison(
        before=before, after=after, comparable=not flags, flags=flags, changed=changed,
        notes=notes, cases=cases,
        counts={} if flags else {c: sum(x.change == c for x in cases) for c in CHANGES},
        totals={"before": _ratios(a), "after": _ratios(b)},
        seconds={"before": round(sum(x.seconds for x in a.answers), 2),
                 "after": round(sum(x.seconds for x in b.answers), 2)},
        cost_usd={"before": a.cost_usd, "after": b.cost_usd},
        judge_cost_usd={"before": a.judge_cost_usd, "after": b.judge_cost_usd})


def markdown(c: Comparison) -> str:
    lines = ["# Product role evaluation — comparison", "", f"- **before:** {c.before}",
             f"- **after:** {c.after}"]
    if not c.comparable:
        lines += ["", "**NOT COMPARABLE: these two runs are not ranked.**", ""]
        lines += [f"- {f}" for f in c.flags]
    lines += ["", "## What changed", ""] + ([f"- {x}" for x in c.changed] or ["- nothing visible"])
    if c.counts:
        total = len(c.cases)
        lines += ["", "## Cases", "",
                  ", ".join(f"{name}: {n} of {total}" for name, n in c.counts.items())]
    lines += ["", "| case | change | correct | cited | abstained correctly | note |",
              "|---|---|---|---|---|---|"]
    for case in c.cases:
        cells = [" → ".join(case.verdicts[name]) for name in VERDICTS]
        note = case.note.replace("|", "/")
        lines.append(f"| {case.id} | {case.change} | {' | '.join(cells)} | {note} |")
    lines += ["", "## Totals (passed of the cases it applies to)", "",
              "| verdict | before | after |", "|---|---|---|"]
    for key, name in _NAMES.items():
        cells = []
        for side in ("before", "after"):
            r = c.totals[side][key]
            undecided = f" ({r.undecided} undecided)" if r.undecided else ""
            cells.append(f"{r.passed} of {r.of}{undecided}")
        lines.append(f"| {name} | {' | '.join(cells)} |")
    lines += [f"| seconds | {c.seconds['before']:.0f} | {c.seconds['after']:.0f} |",
              f"| role cost | {money(c.cost_usd['before'])} | {money(c.cost_usd['after'])} |",
              f"| judge cost | {money(c.judge_cost_usd['before'])} | "
              f"{money(c.judge_cost_usd['after'])} |",
              "", "## Notes", ""] + [f"- {x}" for x in c.notes]
    return "\n".join(lines) + "\n"


def write(c: Comparison, out: str | Path) -> tuple[Path, Path]:
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"compare-{Path(c.before).stem}-vs-{Path(c.after).stem}"
    as_json, as_md = folder / f"{stem}.json", folder / f"{stem}.md"
    as_json.write_text(json.dumps(c.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
    as_md.write_text(markdown(c), encoding="utf-8")
    return as_json, as_md
