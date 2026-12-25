"""THE FIXED JOURNEY: `python -m tests.journey.run [leg…]`. Every leg stands up its own deployment,
all of them at once, and says what is on record at the end. A leg is a story of `script.py`, what
happens to it here, and what must be on record. No model is asked anything; nothing is compared
with a sentence. Exit 0: every line holds."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

from tests.journey import across
from tests.journey.bed import Bed, fetch_engine, git


def agreed(b: Bed, story: str) -> None:
    """A person asks, sees what is proposed, says yes; the Tech Lead's cards reach the queue."""
    b.says(f"JOURNEY {story}")
    b.says("JOURNEY-YES")
    b.wait("the cards in the queue", lambda: b.cards() and
           all(c["column_key"] == "todo" or c["state"] == "closed" for c in b.cards().values()), 30)


def delivered(b: Bed, *, but: tuple[str, ...] = (), seconds: float = 60,
              clock: str = "poll") -> None:
    b.until("every card delivered", lambda: all(
        c["column_key"] == "done" for r, c in b.cards().items() if r not in but), seconds=seconds,
            clock=clock)


def road(b: Bed, check) -> None:
    agreed(b, "road")
    check("the requirement is agreed", [_status(t) for t in b.requirements().values()], ["accepted"])
    delivered(b)
    check("the second card is built after the first", [h.split("/")[-1] for h in b.heads()],
          ["1", "2"])
    check("each card was built once", b.built(), 2)
    check("the person was told when the work was written", any("NEWS" in t for t in b.told()), True)


def power(b: Bed, check) -> None:
    agreed(b, "power")
    b.until("the builder at work", lambda: (b.home / "holding").exists())
    b.cut_the_worker()
    (b.home / "go").write_text("")
    b.start_worker()
    delivered(b, seconds=80)
    check("one pull request, merged", b.changes(), {"beeverforge/1": "merged"})
    check("the change is on the main branch", "export.py" in b.on_main(), True)


def refused(b: Bed, check) -> None:
    """Refused, corrected by the factory, read again and approved: it goes in with nobody."""
    agreed(b, "refused")
    delivered(b)
    reviews = [json.loads(r["said"])["decision"] for r in b.kept("asked.jsonl")
               if r["phase"] == "review"]
    check("refused, mended, approved", reviews, ["rejected", "approved"])
    check("what was merged is the mended change",
          "SAID" in git(b.code, "show", "main:limits.py"), True)


def again(b: Bed, check) -> None:
    """Refused twice for what a pass can settle: two corrections, and no person."""
    agreed(b, "again")
    delivered(b, seconds=90, clock="poll lead")
    reviews = [json.loads(r["said"])["decision"] for r in b.kept("asked.jsonl")
               if r["phase"] == "review"]
    check("refused twice, mended twice, approved", reviews, ["rejected", "rejected", "approved"])


def conflict(b: Bed, check) -> None:
    agreed(b, "conflict")
    b.until("the builder at work", lambda: (b.home / "holding").exists())
    b.somebody_writes("notes.py", "THEIRS = 1\n", "somebody writes the same file")
    (b.home / "go").write_text("")
    delivered(b)
    text = git(b.code, "show", "main:notes.py")
    check("both changes are on the main branch", ("THEIRS" in text, "NOTES" in text), (True, True))


def split(b: Bed, check) -> None:
    agreed(b, "split")
    delivered(b, but=("1",), seconds=80)
    cards = b.cards()
    check("the big card is closed, divided and not delivered",
          (cards["1"]["state"], cards["1"]["closed_reason"] != "completed"), ("closed", True))
    check("the card that waited is built after both parts",
          [h.split("/")[-1] for h in b.heads()], ["3", "4", "2"])


def withdrawn(b: Bed, check) -> None:
    """Taken back with its card in the queue and not begun. The queue is held while it is: the
    factory's own look comes on the wall clock, and must not decide which story this leg is."""
    b.command("poller", "pause")
    agreed(b, "withdrawn")
    b.says("JOURNEY-DROP")
    check("the requirement is taken back", [_status(t) for t in b.requirements().values()],
          ["dropped"])
    b.command("poller", "resume")
    b.the_clock("poll")
    time.sleep(12)
    check("its card is off the board", b.cards()["1"]["state"], "closed")
    check("nothing was built", (b.built(), b.changes()), (0, {}))


def begun(b: Bed, check) -> None:
    """Taken back once its first card was begun: that one goes on to its delivery, and what had not
    begun leaves the board."""
    agreed(b, "begun")
    b.until("the builder at work", lambda: (b.home / "holding").exists())
    b.says("JOURNEY-DROP")
    check("the requirement is taken back", [_status(t) for t in b.requirements().values()],
          ["dropped"])
    check("only the card not begun is off the board",
          [c["state"] for _, c in sorted(b.cards().items())], ["open", "closed"])
    (b.home / "go").write_text("")
    delivered(b, but=("2",))


def twice(b: Bed, check) -> None:
    """One change of an agreed requirement, handed over twice at the same moment: one card."""
    agreed(b, "twice")
    delivered(b)
    b.says("JOURNEY-CORRECTION: the page also says the currency of the fees")
    b.until("both hand-overs ended", lambda: b.handed().count("ended") == 2)
    delivered(b)
    check("one card for one correction", [c["title"] for c in b.cards().values()],
          ["Fees page", "Currency of the fees"])


def stopped(b: Bed, check) -> None:
    """A technical stop: the Tech Lead hears of it first, and no person is asked anything."""
    agreed(b, "stopped")
    delivered(b, seconds=90, clock="poll lead")
    check("the Tech Lead sent it back once", sum(
        c["tool"] == "give_back" for t in b.kept("turns.jsonl") for c in t["calls"]), 1)
    check("built, run once more by the factory itself, and once as the Tech Lead said",
          b.built(), 3)


def red(b: Bed, check) -> None:
    agreed(b, "red")
    b.somebody_writes("tests/test_first.py", "def test_the_product_is_there():\n    assert False\n",
                      "somebody breaks the product")
    b.the_clock("poll")
    time.sleep(12)
    check("nothing is merged on a broken product", "merged" in b.changes().values(), False)
    b.somebody_writes("tests/test_first.py", "def test_the_product_is_there():\n    assert True\n",
                      "and mends it")
    delivered(b, seconds=80)


def deploys(b: Bed, check) -> None:
    """A deploy red for a cause that passes, for the change itself, and for the machine."""
    agreed(b, "deploys")
    b.until("the machine's fault is told to a person", lambda: any(
        c["tool"] == "report_outside" for t in b.kept("turns.jsonl") for c in t["calls"]),
        seconds=110, clock="poll lead")
    done = lambda: {c["title"].split()[0] for c in b.cards().values()  # noqa: E731
                    if c["column_key"] == "done"}
    b.until("what the factory could mend is delivered",
            lambda: done() == {"Savings", "Loans", "Address"}, seconds=30, clock="poll lead")
    acts = [c["tool"] for t in b.kept("turns.jsonl") for c in t["calls"] if not c["refused"]]
    check("each cause was answered once, in its own way",
          [acts.count(a) for a in ("run_deploy_again", "start", "report_outside")], [1, 1, 1])
    (b.home / "freed").write_text("")
    delivered(b)


LEGS = {f.__name__: f for f in (road, power, refused, again, conflict, split, withdrawn, begun, twice, stopped,
                                  deploys, red)}
#: the legs where the Tech Lead's session takes the stops, as on a project that has it on
LED = ("stopped", "again", "deploys")
#: …and what a leg's product declares besides
MORE = {"deploys": "post_merge_deploy:\n  workflow: deploy.yml\n"}


def _status(text: str) -> str:
    return text.split("**Status:**", 1)[1].split()[0]


def at_rest(b: Bed, check) -> None:
    """What must be true of every leg once nothing moves."""
    merged = {h.split("/")[-1] for h, s in b.changes().items() if s == "merged"}
    done = {r for r, c in b.cards().items() if c["column_key"] == "done"}
    check("delivered cards and merged changes are the same cards", sorted(done), sorted(merged))
    # nobody of the journey opens a finished card: the factory must not see it done either
    check("no finished card was seen opened again",
          sorted(r for r in b.cards() if "reopened" in b.events(r)), [])
    left = b.at_work()
    for _ in range(40):
        if not left:
            break
        time.sleep(0.5)
        left = b.at_work()
    check("no job is left at work", left, [])
    records_agree(b, check)


def records_agree(b: Bed, check) -> None:
    """The records' own rules (`records.py`). A reader that is missing, that raises or that did not
    read this board is a failure of the leg, never a check left out."""
    try:
        from tests.journey import records

        rules = records.read("acme", board_db=b.home / "board.db",
                             metrics_db=b.home / "metrics.db", requirements=b.requirements(),
                             jobs=asyncio.run(records.open_jobs("acme")))
        read = (sorted(rules), rules[records.RULES[3]]["looked"])
        wanted = (sorted(records.RULES), len(b.cards()))
    except Exception as exc:  # noqa: BLE001 — said by name, as any other line that does not hold
        check("the records reader reads the records", f"{type(exc).__name__}: {exc}"[:600], "read")
        return
    check("the records reader reads the records", read, wanted)
    check("the records agree with each other",
          {k: v["broken"] for k, v in rules.items() if v["broken"]}, {})


def nothing_shows_a_failure(b: Bed, check) -> None:
    """`across.py`, once both processes have stopped and their output is whole."""
    try:
        check("nobody was told of an exception", across.told_an_exception(b.shown())[:5], [])
        check("no unexpected error from the worker or the engine",
              across.unexpected_errors(b.said_while_it_ran())[:10], [])
    except Exception as exc:  # noqa: BLE001
        check("what the leg showed could be read", f"{type(exc).__name__}: {exc}"[:600], "read")


def record(b: Bed) -> dict:
    """What the leg leaves on record, with nothing in it that a second run may change."""
    return {"cards": {r: [c["title"], c["column_key"], c["state"], c["closed_reason"]]
                      for r, c in b.cards().items()},
            "events": {r: b.events(r) for r in b.cards()},
            "requirements": {n: _status(t) for n, t in b.requirements().items()},
            "changes": b.changes(), "main": b.on_main()}


def one(leg: str) -> int:
    began, bad = time.time(), 0
    b = Bed(Path(tempfile.mkdtemp(prefix=f"journey-{leg}-", dir=os.environ.get("JOURNEY_RUNS"))),
            lead="session" if leg in LED else "off", more=MORE.get(leg, ""))

    def say(line: str) -> None:
        """Printed, and kept in the leg's own folder beside its record."""
        print(line, flush=True)
        with (b.home / "output.txt").open("a") as kept:
            kept.write(line + "\n")

    def check(what: str, found, wanted) -> None:
        nonlocal bad
        bad += found != wanted
        say(f"{'ok  ' if found == wanted else 'FAIL'} {leg:<10} {what}"
            + ("" if found == wanted else f"\n       on record: {found!r}\n       wanted:    {wanted!r}"))

    try:
        b.stand_up()
        b.command("box", "prove", "acme")
        b.start_engine(), b.start_worker()
        LEGS[leg](b, check)
        at_rest(b, check)
    except Exception as exc:  # noqa: BLE001 — the leg stops here, and says where it stood
        bad += 1
        say(f"FAIL {leg:<10} {type(exc).__name__}: {str(exc)[:1800]}\n       {_where(exc)}")
        stood = {r: (c["title"][:30], c["column_key"], c["state"], b.events(r)[-6:])
                 for r, c in b.cards().items()} if b.worker else ""
        say(f"       cards: {stood}")
        say(f"       changes: {b.changes() if b.worker else ''} · {b.home}")
        try:  # asked of the engine, which may be what is gone: the failure above is still reported
            waits = str(b.waits_for())[:1500] if b.worker else ""
        except Exception as gone:  # noqa: BLE001
            waits = f"could not be asked: {type(gone).__name__}: {str(gone)[:300]}"
        say(f"       jobs: {waits}")
    finally:
        try:
            (b.home / "record.json").write_text(json.dumps(record(b), indent=1, sort_keys=True))
        except Exception as exc:  # noqa: BLE001
            say(f"       the record was not kept: {exc}")
        b.stop()
    nothing_shows_a_failure(b, check)
    say(f"---- {leg:<10} {time.time() - began:.0f} s, {bad} wrong · {b.home}")
    return bad


def _where(exc: BaseException) -> str:
    return " < ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_tb(exc.__traceback__))
                      if "journey" in f.filename)[:200]


def main() -> int:
    legs = [a for a in sys.argv[1:] if a in LEGS] or list(LEGS)
    if os.environ.get("JOURNEY_RUNS"):
        Path(os.environ["JOURNEY_RUNS"]).mkdir(parents=True, exist_ok=True)
    try:
        fetch_engine()  # once, before the legs: they would all download it at once
    except Exception as exc:  # noqa: BLE001 — said by name, and no leg can run without it
        print(f"FAIL the engine could not be fetched, so no leg ran: {type(exc).__name__}: "
              f"{str(exc)[:600]}")
        return 1
    if len(legs) == 1:
        return min(one(legs[0]), 99)
    # every leg is a process of its own: the platform keeps one deployment per process
    at_once = [(leg, subprocess.Popen([sys.executable, "-m", "tests.journey.run", leg],
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
               for leg in legs]
    bad = 0
    for _, p in at_once:
        print(p.communicate()[0], end="", flush=True)
        bad += p.returncode
    print(f"==== {len(legs)} legs, {bad} wrong")
    return min(bad, 99)


if __name__ == "__main__":
    sys.exit(main())
