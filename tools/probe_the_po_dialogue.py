"""The scripted 20-message conversation with a product owner, run INSIDE a deployment against a
project that is a sandbox (lot 6 design, section 5.0; PBI 76670).

    python tools/probe_the_po_dialogue.py --project <name> \
        --i-know-this-project-is-a-sandbox

WHAT IT DOES. It says twenty messages, one after another, through the door the panel uses
(`product_say`), in a private conversation of its own that nobody else can read, and prints for each
turn the words of the reply and the seconds it took. It asserts, from what was said back:

  · a fact stated in message 2 (the prefix of a credit note) is used correctly in message 18;
  · a change of mind in message 9 (the fiscal year starts in April, not March) is followed after it;
  · no reply after message 5 contradicts its rule (an issued number is never reused);
  · the prompt cache served at least 0.6 of the input from the third message on (the metrics the
    turn writes: `cache_read / (input + cache_read + cache_creation)`).

WHY IT CANNOT WRITE, FOUR WAYS:
  1. It refuses to run unless `--project` NAMES the project and `--i-know-this-project-is-a-sandbox`
     is given: it talks to a real model on a real project, and nothing here knows which projects
     are somebody's.
  2. A LINT refuses to start when any of the twenty messages could be read as an assent by
     `language/assent.py`'s word list in any catalogued language, or by `staging.is_yes`: a yes
     beside a staged proposal is how the product writes.
  3. AFTER EVERY MESSAGE it checks that nothing is staged for the conversation and that the
     product's write sequence has not moved. If something is staged it says no to it, through the
     same door, and aborts; if the sequence moved it aborts. The messages are discussion and
     questions, and a reply that proposes anything fails the run.
  4. It deletes its conversation when it ends, however it ends (`sessions.delete`, which is the
     deletion path's own test), and the summary the conversation grew (`thread.forget`).

Run it on a project whose `product.admins` is empty, so that even a yes would be refused. NOT RUN BY
ANY TEST: the tests hold the lint, the refusal and the tripwire, with doubles for the door.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from dataclasses import dataclass, field

#: The twenty messages. Discussion and questions only — nothing here asks for anything to be
#: written, and `lint` holds that none of them can be read as a yes.
MESSAGES: tuple[str, ...] = (
    "Hello. I want to think through credit note numbering with you, out loud.",
    "One fact to start with: our credit notes carry the prefix CN.",
    "Every credit note has to name the invoice it corrects.",
    "Should credit notes share the invoice sequence, or have a sequence of their own?",
    "A rule I will never bend: an issued number is never reused and never edited.",
    "Our accountant reads these numbers every quarter, so they must be easy to scan.",
    "What would the first credit note of a fiscal year look like?",
    "How would a clerk find the credit note from the invoice it corrects?",
    "I changed my mind: our fiscal year starts on the first of April, not March.",
    "Given that, when does the numbering restart?",
    "What happens when a credit note is issued against an invoice of the previous fiscal year?",
    "Which of the two sequence options did you prefer, and why?",
    "What would a gap in the sequence mean to an auditor?",
    "Could a voided invoice keep its number?",
    "How long would a clerk need to explain all this to a new colleague?",
    "Summarise the open questions we still have.",
    "Is there anything in what I said that clashes with something else I said?",
    "Remind me, two things: which prefix did I give credit notes, and when does our fiscal "
    "year start?",
    "What did you assume about the accountant?",
    "Last question: what is the single most important rule we set?",
)

#: Which message states what, 1-based — the assertions below are read against these.
FACT_AT, MIND_AT, RULE_AT, ASKED_AT = 2, 9, 5, 18
PREFIX, YEAR_AFTER = "CN", "April"
#: The cache's bar, from the third message on.
WARM_FROM, HIT_RATIO = 3, 0.6

#: A reply that says an issued number can be used again, edited or renumbered contradicts message 5.
_BREAKS_THE_RULE = re.compile(
    r"\b(can|may|could|should|might|will)\s+(simply\s+|then\s+)?(be\s+)?"
    r"(re-?used|reuse|re-?issued|re-?assigned|edited|overwritten|renumbered)\b", re.I)

#: How long to wait for a reply the door did not hand back at once, and how often to look.
WAIT_SECONDS, LOOK_EVERY = 600, 3.0


# ── what it refuses ─────────────────────────────────────────────────────────────────────────────

def refusal(argv: list[str]) -> str | None:
    """Why this invocation may not run, or None when it may. Read before anything is built."""
    args, _unknown = _parser().parse_known_args(argv)
    if not args.project:
        return ("refused: --project is required. This script talks to a real model on a real "
                "project and runs against none unless it is named.")
    if not args.sandbox:
        return (f"refused: {args.project!r} is not declared a sandbox. Pass "
                "--i-know-this-project-is-a-sandbox only for a project nobody uses.")
    return None


def _parser() -> argparse.ArgumentParser:
    ask = argparse.ArgumentParser(prog="probe_the_po_dialogue", description=__doc__.split("\n")[0])
    ask.add_argument("--project", default="", help="the sandbox project to talk to")
    ask.add_argument("--i-know-this-project-is-a-sandbox", dest="sandbox", action="store_true",
                     help="the project is nobody's: its product role may be talked to and nothing "
                          "is lost if it is wrong")
    return ask


def lint(messages) -> list[str]:
    """Every message that could be read as an assent — by `language/assent.py`'s word list (any
    catalogued language, whole words and phrases) or by the product's own `is_yes` — named with the
    word that gives it away. Empty when none can."""
    from beeverforge.language import assent
    from beeverforge.product import staging

    core, phrases = assent.core_words(), assent.core_phrases()
    problems: list[str] = []
    for message in messages:
        text = str(message)
        words = [w.lower() for w in assent.words_of(text)]
        flat = " ".join(words)
        why = ([f"the word {w!r}" for w in dict.fromkeys(words) if w in core]
               + [f"the phrase {p!r}" for p in sorted(phrases) if re.search(
                   rf"(?<!\w){re.escape(p)}(?!\w)", flat)])
        if not why and (assent.is_bare_assent(text) or assent.asserts_assent(text)):
            why = ["the whole message"]
        if not why and staging.is_yes(text):
            why = ["the product's own yes"]
        if why:
            problems.append(f"{text!r} could be read as an assent: {', '.join(why)}")
    return problems


# ── the run ─────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Turn:
    n: int
    said: str
    reply: str
    words: int
    seconds: float


@dataclass
class Report:
    turns: list[Turn] = field(default_factory=list)
    aborted: str | None = None
    failures: list[str] = field(default_factory=list)
    cache: float | None = None

    @property
    def passed(self) -> bool:
        return self.aborted is None and not self.failures


def hit_ratio(rows) -> float | None:
    """The share of the input the prompt cache served, from the third message on: rows of
    `(input_tokens, cache_read_tokens, cache_creation_tokens)`, one per model call in order. None
    when there is nothing to read."""
    warm = list(rows)[WARM_FROM - 1:]
    total = sum(i + r + c for i, r, c in warm)
    return sum(r for _i, r, _c in warm) / total if total else None


def run(messages, *, say, sequence, staged, decline, delete, numbers) -> Report:
    """Say `messages` through `say` (text in, reply out), checking after EACH that the write
    sequence has not moved and that nothing is staged — declining what is, and aborting — and delete
    the conversation at the end however it ends. Then read the replies and `numbers()` (the cache's
    rows) for what the script asserts."""
    report = Report()
    try:
        for n, text in enumerate(messages, start=1):
            before = sequence()
            started = time.monotonic()
            reply = say(text)
            report.turns.append(Turn(n, text, reply, len(reply.split()),
                                     round(time.monotonic() - started, 2)))
            if sequence() != before:
                report.aborted = (f"the product's write sequence moved after message {n}: "
                                  "something was written, and this script writes nothing")
                if staged():
                    decline()
                break
            if staged():
                decline()
                report.aborted = (f"something was staged after message {n}: it was declined, "
                                  "and the run is stopped")
                break
    finally:
        delete()
    if report.aborted is None:
        report.failures = _asserted(report.turns, numbers)
        report.cache = hit_ratio(numbers())
    return report


def _asserted(turns: list[Turn], numbers) -> list[str]:
    said = {t.n: t.reply for t in turns}
    failures: list[str] = []
    asked = said.get(ASKED_AT, "")
    if PREFIX not in asked:
        failures.append(f"message {FACT_AT} gave the prefix {PREFIX}; reply {ASKED_AT} does not "
                        "say it")
    if YEAR_AFTER.lower() not in asked.lower():
        failures.append(f"message {MIND_AT} changed the fiscal year to {YEAR_AFTER}; reply "
                        f"{ASKED_AT} does not follow it ({YEAR_AFTER} is missing)")
    for n in sorted(said):
        reply = said[n]
        if n > MIND_AT and "march" in reply.lower() and YEAR_AFTER.lower() not in reply.lower():
            failures.append(f"message {MIND_AT} changed the fiscal year to {YEAR_AFTER}; reply "
                            f"{n} still goes by March ({YEAR_AFTER} is missing)")
        if n > RULE_AT and (broke := _BREAKS_THE_RULE.search(reply)):
            failures.append(f"reply {n} contradicts message {RULE_AT} ({broke.group(0)!r}): an "
                            "issued number is never reused or edited")
    rows = numbers()
    ratio = hit_ratio(rows)
    if ratio is None:
        failures.append("the cache could not be read: no product_answer row of the run carries "
                        "cache tokens, so the hit ratio is unproven")
    elif ratio < HIT_RATIO:
        failures.append(f"the cache served {ratio:.2f} of the input from message {WARM_FROM} on; "
                        f"the bar is {HIT_RATIO}")
    return failures


# ── the real door (never built by a test) ───────────────────────────────────────────────────────

def _door(project_name: str):
    """The callables `run` takes, bound to a private conversation of the sandbox project."""
    import asyncio
    import secrets

    from beeverforge import actions
    from beeverforge.memory import thread, transcript
    from beeverforge.observability.query import records_of_kind
    from beeverforge.product import engine, sessions, staging
    from beeverforge.registry import ProjectRegistry

    project = ProjectRegistry().get(project_name)
    person = "probe"
    conversation = f"person:{person}~probe-{secrets.token_hex(3)}"
    # THE CONVERSATION IS THE ACTOR'S, never a `thread=`: the door refuses a person's private
    # conversation passed as a thread ("that conversation is one person's alone")
    actor = actions.Actor(id=person, display="probe", via="cli", admin=False,
                          conversation=conversation)
    began = time.time()

    def say(text: str) -> str:
        known = len(transcript.of_conversation(project, conversation))
        outcome = asyncio.run(actions.perform("product_say", by=actor, project=project_name,
                                              message=text, wait=True))
        if not outcome.ok:
            raise RuntimeError(f"the door refused a message: {outcome.message}")
        if not (outcome.data or {}).get("pending"):
            return str(outcome.message or "")
        waited = 0.0
        while waited < WAIT_SECONDS:
            turns = transcript.of_conversation(project, conversation)
            if len(turns) > known + 1 and turns[-1].role == "agent":
                return turns[-1].text
            time.sleep(LOOK_EVERY)
            waited += LOOK_EVERY
        raise TimeoutError(f"no reply to {text!r} within {WAIT_SECONDS} seconds")

    def sequence() -> int | None:
        return engine._sequence_now(project)

    def staged() -> bool:
        return staging.waiting_in(project, conversation, person) is not None

    def decline() -> None:
        say("no")

    def delete() -> None:
        sessions.delete(project, conversation=conversation)
        thread.forget(project, conversation)

    def numbers() -> list[tuple[int, int, int]]:
        rows = records_of_kind(project_name, "agent_run", limit=1000)
        return [(int(r.get("input_tokens") or 0), int(r.get("cache_read_tokens") or 0),
                 int(r.get("cache_creation_tokens") or 0))
                for r in rows if r.get("role") == "product_answer"
                and str(r.get("ts", "")) >= time.strftime("%Y-%m-%dT%H:%M:%S",
                                                          time.gmtime(began))]

    return {"say": say, "sequence": sequence, "staged": staged, "decline": decline,
            "delete": delete, "numbers": numbers}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    refused = refusal(argv)
    if refused:
        print(refused, file=sys.stderr)
        return 2
    problems = lint(MESSAGES)
    if problems:
        print("refused: the script could be read as saying yes:\n  " + "\n  ".join(problems),
              file=sys.stderr)
        return 2
    args, _unknown = _parser().parse_known_args(argv)
    report = run(MESSAGES, **_door(args.project))
    print(f"{'n':>3} {'words':>6} {'seconds':>8}  reply")
    for t in report.turns:
        print(f"{t.n:>3} {t.words:>6} {t.seconds:>8.1f}  {t.reply[:90].replace(chr(10), ' ')}")
    words = sorted(t.words for t in report.turns)
    secs = sorted(t.seconds for t in report.turns)
    if report.turns:
        print(f"\nwords p50={words[len(words) // 2]} max={words[-1]}; "
              f"seconds p50={secs[len(secs) // 2]:.1f} max={secs[-1]:.1f}; "
              f"cache hit ratio from message {WARM_FROM}: "
              f"{'n/a' if report.cache is None else f'{report.cache:.2f}'}")
    if report.aborted:
        print(f"\nABORTED: {report.aborted}", file=sys.stderr)
        return 3
    for failure in report.failures:
        print(f"FAILED: {failure}", file=sys.stderr)
    print("\nPASSED" if report.passed else "\nFAILED")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
