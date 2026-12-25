"""`make eval-product`: the battery asked of the live product role, and the record written.

    python -m beeverforge.product.evaluation [--fixture DIR] [--questions FILE] [--results DIR]
    python -m beeverforge.product.evaluation compare A.json B.json [--out DIR]

Exit 0 when every question was asked and answered — whatever the score: the battery measures, and
a low number is a finding, not a failed run. 1 when there was nothing to run (no questions, a
question file that does not validate, a fixture the module does not accept) or nowhere to run it.
2 when the role could not answer some question: the record is written and is not a baseline.

`compare` reads two records and calls no model: exit 0, 1 when a file cannot be read, 3 when the
two are not comparable (the comparison is written, and ranks nothing).
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from beeverforge.product.evaluation import compare as comparison
from beeverforge.product.evaluation.battery import BatteryRefused, load_battery
from beeverforge.product.evaluation.run import (
    DEFAULT_FIXTURE,
    DEFAULT_RESULTS,
    QUESTIONS_FILE,
    Answer,
    FixtureRefused,
    LiveRunRefused,
    run,
    write_record,
)

_NAMES = (("correct", "correct"), ("cited", "cited"), ("abstained_correctly",
                                                         "abstained correctly"))


def _progress(n: int, of: int, answer: Answer) -> None:
    marks = "  ".join(f"{name}: {_mark(getattr(answer, key).passed)}" for key, name in _NAMES)
    print(f"[{n}/{of}] {answer.id}  {marks}  ({answer.seconds:.0f}s)", flush=True)


def _mark(passed: bool | None) -> str:
    return "—" if passed is None else ("yes" if passed else "no")


def _compare(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m beeverforge.product.evaluation compare",
        description="Compare two records of the battery. No model is called.")
    ap.add_argument("before", help="the first record (.json): the baseline")
    ap.add_argument("after", help="the second record (.json): the candidate")
    ap.add_argument("--out", default=None,
                    help="where the comparison is written (default: beside the second record)")
    args = ap.parse_args(argv)
    try:
        result = comparison.compare(comparison.read(args.before), comparison.read(args.after),
                                    before=Path(args.before).name, after=Path(args.after).name)
    except comparison.Unreadable as exc:
        print(str(exc), file=sys.stderr)
        return 1
    as_json, as_md = comparison.write(result, args.out or Path(args.after).parent)
    print(comparison.markdown(result))
    print(f"written: {as_json}\n         {as_md}")
    return 0 if result.comparable else 3


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["compare"]:
        return _compare(argv[1:])
    ap = argparse.ArgumentParser(
        prog="python -m beeverforge.product.evaluation",
        description="Ask the product role the evaluation battery — a LIVE model, which spends "
                    "tokens — and write a dated record of the score. `compare A.json B.json` "
                    "compares two records and calls no model.")
    ap.add_argument("--fixture", default=str(DEFAULT_FIXTURE),
                    help="the fixture product: a directory holding context/ and source/")
    ap.add_argument("--questions", default=None,
                    help=f"the question file (default: <fixture>/{QUESTIONS_FILE})")
    ap.add_argument("--results", default=str(DEFAULT_RESULTS),
                    help="where the dated record is written")
    args = ap.parse_args(argv)

    fixture = Path(args.fixture)
    questions = Path(args.questions) if args.questions else fixture / QUESTIONS_FILE
    if not (fixture / "context").is_dir() or not (fixture / "source").is_dir():
        # a wheel does not carry the suite's tree, and the battery's fixture lives there
        print(f"no fixture at {fixture}: the battery runs from a checkout of the core, where "
              f"tests/fixtures/evaluation/ holds it", file=sys.stderr)
        return 1
    try:
        battery = load_battery(questions, fixture=fixture)
        with tempfile.TemporaryDirectory(prefix="beeverforge-evaluation-") as workdir:
            record = run(battery, fixture=fixture, workdir=Path(workdir),
                         questions_file=questions, on_answer=_progress)
    except (BatteryRefused, FixtureRefused, LiveRunRefused) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    as_json, as_md = write_record(record, args.results)
    for key, name in _NAMES:
        t = record.totals[key]
        print(f"{name}: {t.passed} passed, {t.failed} failed, {t.undecided} undecided, "
              f"{t.not_applicable} not applicable")
    print(f"written: {as_json}\n         {as_md}")
    if record.unread:
        print("NOT A MEASURE OF THE ROLE: while it answered, the platform could not read "
              "something, so this record is not a baseline:", file=sys.stderr)
        print("\n".join(f"- {what}" for what in record.unread), file=sys.stderr)
        return 2
    unanswered = sum(bool(a.failed) for a in record.answers)
    if unanswered:
        print(f"the role could not answer {unanswered} of {len(record.answers)} questions: this "
              f"record is not a baseline; `failed` in the JSON says why", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
