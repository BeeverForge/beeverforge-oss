"""WHAT HOLDS AFTER EVERY STAGE (#21), over everything a person was shown so far and the logs. Each
returns its breaches, with the text and where it was read; `core.play` adds when.

A breach is said once: it has already failed the run."""

from __future__ import annotations

import collections
import json
import re

from tests.journey import across
from tests.journey.long.core import Run, StageFailed
from tests.journey.long.stages import PROJECT

#: how long a message a person is owed may take to reach them
TOLD_WITHIN = 3900
#: how long the board, the record and the engine may disagree: the platform's own round
ROUND = 180
#: what a command line looks like when it reaches a person
ARGV = re.compile(r"\[['\"](git|docker|gh|az|python3?|sh)['\"], |returned non-zero exit status"
                  r"|\$ (git|docker) ")
#: a forge's own identifiers
FIELD_ID = re.compile(r"\bPVT[A-Z]*_[A-Za-z0-9_-]+|\bcustomfield_\d+|\bSystem\.[A-Z]\w+|\bTF\d{6}\b")

#: Every ERROR the package logs on purpose leads with a marker. It keeps no list of them, so the
#: installed package is read for the markers its own error calls carry.
KNOWN_CODES = r'''
import json, pathlib, re, beeverforge
said = re.compile(r"""\.(?:error|exception|critical)\(\s*f?["'](BEEVERFORGE_[A-Z0-9_]+)""")
root = pathlib.Path(beeverforge.__file__).parent
print(json.dumps({"codes": sorted({code for path in root.rglob("*.py")
                                   for code in said.findall(path.read_text("utf-8"))})}))
'''


def _new(run: Run, breaches: list[str]) -> list[str]:
    seen = run.state.setdefault("breached", set())
    fresh = [b for b in breaches if b not in seen]
    seen.update(fresh)
    return fresh


def heard(run: Run) -> list[str]:
    """Everything the product has said to the person: their conversation, then the room."""
    door = run.state["door"]
    return [t["text"] for t in (*door.turns(), *door.room()) if t["role"] == "agent"]


def owe(run: Run, what: str, needles: list[str], *, judged: str = "") -> None:
    """A stage says a message is now owed: one naming any of `needles`, or, where the role
    words it with nothing in it to look for, one of which the judge says every statement of the
    rubric's section `judged`. It is waited for here; `every_owed_message_arrives` judges whether
    it did, and in which language."""
    owed = {"what": what, "needles": [n for n in needles if n], "section": judged, "read": {},
            "heard_before": run.state.get("answered", [])}
    run.state.setdefault("owed", []).append(owed)

    def there():
        owed["said"] = _said_of(run, owed)
        return owed["said"]

    try:
        run.wait_for(f"the message {what}", there, within=TOLD_WITHIN, every=60)
    except StageFailed:
        owed["said"] = []
    run.state["answered"] = heard(run)


def _said_of(run: Run, owed: dict) -> list[str]:
    """The messages newer than the debt that are the one it is about."""
    said = collections.Counter(heard(run))
    for old in owed.get("heard_before", []):
        said[old] -= 1
    new = list((+said).elements())
    def names(text: str, needle: str) -> bool:  # `#1` is not named by `#10`
        return re.search(re.escape(needle) + r"(?!\d)", text) is not None

    if owed["section"]:
        read = owed["read"]     # each message is judged once
        for text in new:
            if text not in read:
                try:
                    read[text] = all(r["holds"] for r in run.state["platform"].ruled(
                        f"whether this is the message {owed['what']}", owed["section"], PROJECT,
                        text))
                except StageFailed:     # kept with the verdicts, and said in the breach
                    read[text] = None
        return [t for t in new if read[t]]
    return [t for t in new if any(names(t, n) for n in owed["needles"])]


def no_machinery_in_what_a_person_reads(run: Run) -> list[str]:
    from beeverforge.product.voice import jargon_in

    if not run.state.get("installed"):
        return []
    conversation = [("the conversation", t) for t in heard(run)]
    conversation += [(f"{who}'s screen", text) for who, text in run.transcript
                     if who == "product owner"]
    shown = [*conversation, *run.state.get("shown", []), *run.refusals]
    breaches = []
    for where, text in shown:
        found = [*across.told_an_exception([text]),
                 *(m.group(0) for m in (ARGV.search(text), FIELD_ID.search(text)) if m)]
        if found:
            breaches.append(f"machinery in {where}: {found} in: {text[:400]}")
    for where, text in conversation:
        if words := jargon_in(text):
            breaches.append(f"delivery jargon in {where}: {words} in: {text[:400]}")
    return _new(run, breaches)


def every_refusal_says_why_and_what_to_do(run: Run) -> list[str]:
    platform = run.state.get("platform")
    judged = run.state.setdefault("judged", set())
    breaches = []
    for where, text in list(run.refusals):
        if (where, text) in judged:
            continue
        judged.add((where, text))
        wrong = [r for r in platform.ruled(f"the refusal of {where}", "refusal", PROJECT,
                                           text or "(nothing was said)") if not r["holds"]]
        breaches += [f"{where}: {r['statement']} — {r['why']} — in: {text[:400]}" for r in wrong]
    return breaches


def no_card_is_filed_twice(run: Run) -> list[str]:
    if "requirement" not in run.state:
        return []
    cards = run.state["door"].act("product_board")[1].get("cards") or []
    titles = collections.defaultdict(list)
    for card in cards:
        titles[" ".join(str(card["title"]).lower().split())].append(card["ref"])
    return _new(run, [f"the board holds {refs} for one piece of work: {title!r}"
                      for title, refs in titles.items() if len(refs) > 1])


def board_record_and_engine_agree(run: Run) -> list[str]:
    from tests.journey.long.delivery import requirement_files

    if "requirement" not in run.state:
        return []

    def broken() -> dict[str, list]:
        found = run.state["platform"].records(PROJECT, requirement_files(run))
        return {rule: one["broken"] for rule, one in found.items() if one["broken"]}

    first = broken()
    if not first:
        return []
    # they may differ while something is being written: what a round later still differs is real
    run.world.sleep(ROUND)
    later = broken()
    return _new(run, [f"{rule} ({ROUND}s apart): {json.dumps(item, ensure_ascii=False)}"
                      for rule, items in later.items() for item in items
                      if item in first.get(rule, [])])


def no_error_line_without_a_known_code(run: Run) -> list[str]:
    if not run.state.get("installed"):
        return []
    installation = run.state["installation"]
    codes = run.state.get("codes") or run.state["platform"].python("worker", KNOWN_CODES,
                                                                  {})["codes"]
    run.state["codes"] = codes
    if not codes:
        return ["the installed package names no error code: no line can be told apart"]
    logged = installation.compose("logs", "--no-color", "--no-log-prefix",
                                  "core", "worker", timeout=300)
    unknown = across.unexpected_errors({"the stack": logged.out + logged.err})
    return _new(run, [f"an ERROR line with no known code: {line}" for line in unknown
                      if not any(code in line for code in codes)])


def every_owed_message_arrives(run: Run) -> list[str]:
    breaches = []
    for owed in run.state.get("owed", []):
        if owed.get("judged"):
            continue
        owed["judged"] = True
        if not owed.get("said"):
            breaches.append(f"owed and never said: {owed['what']} ("
                            + (f"a message naming one of {owed['needles']}" if owed["needles"] else
                               f"{len(owed['read'])} other messages were said, and the judge's "
                               f"answer on {list(owed['read'].values()).count(None)} of them could "
                               "not be read") + ")")
            continue
        wrong = run.state["platform"].ruled(
            f"the message {owed['what']}", "told", PROJECT, "\n\n".join(owed["said"]),
            language=run.state["scenario"].language)
        breaches += [f"{owed['what']}: {r['statement']} — {r['why']} — in: "
                     f"{owed['said'][-1][:400]}" for r in wrong if not r["holds"]]
    return breaches


INVARIANTS = (no_machinery_in_what_a_person_reads, every_refusal_says_why_and_what_to_do,
              no_card_is_filed_twice, board_record_and_engine_agree,
              no_error_line_without_a_known_code, every_owed_message_arrives)
