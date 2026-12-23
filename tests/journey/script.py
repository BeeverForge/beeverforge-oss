"""THE SCRIPT: what each model says, for each thing it can be asked. A person writes `JOURNEY <name>`
and `STORIES[name]` is what follows: the requirement, and the cards the Tech Lead writes for it.
The words of a card's TITLE say what happens to it in the builder's and the reviewer's hands."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

HOLD = 60.0


def card(word: str, title: str, *after: int) -> dict:
    name = word.upper()
    return {"title": title, "objective": f"A person can use the {word}.",
            "context": f"`{word}.py` at the root is this card's.",
            "criteria": [{"must": f"`{word}.py` defines {name}, which starts at 0", "proof": "test"}],
            **({"builds_on": list(after)} if after else {})}


#: name -> (the requirement's title, what must be true, its cards)
STORIES = {
    "road": ("Balance page", ["The page shows the balance", "The page lists the movements"],
             [card("balance", "Balance page: show the balance"),
              card("history", "History page: list the movements", 1)]),
    # the builder is at work when the machine loses power under the worker
    "power": ("Export page", ["The movements can be exported"],
              [card("export", "Export page, held in the builder's hands")]),
    # the reviewer refuses the first change, and approves the second
    "refused": ("Limits page", ["The page shows the limits"],
                [card("limits", "Limits page, refused once by the review")]),
    # …and refuses the next one twice: the factory mends it once, the Tech Lead the second time
    "again": ("Hours page", ["The page shows the hours"],
              [card("hours", "Hours page, refused twice by the review")]),
    # somebody changes the same file on the main branch while the card is being built
    "conflict": ("Notes page", ["The page shows the notes"],
                 [card("notes", "Notes page, held in the builder's hands")]),
    # the start check divides the first card in two, and the second card waits for both parts
    "split": ("Statement page", ["The statement is there", "The statement can be printed"],
              [card("statement", "Statement page, too big for one card"),
               card("printing", "Printing page", 1)]),
    # the person takes the request back before anything of it began
    "withdrawn": ("Rewards page", ["The page shows the rewards"],
                  [card("rewards", "Rewards page")]),
    # …and here after the first of its two cards was begun
    "begun": ("Vouchers page", ["The page shows the vouchers", "The page shows the stamps"],
              [card("vouchers", "Vouchers page, held in the builder's hands"),
               card("stamps", "Stamps page", 1)]),
    # one correction is said once, and reaches the Tech Lead twice at the same moment
    "twice": ("Fees page", ["The page shows the fees"], [card("fees", "Fees page")]),
    # the builder never gets its own test green, and the Tech Lead sends it back with a hint
    "stopped": ("Taxes page", ["The page shows the taxes"],
                [card("taxes", "Taxes page, wrong until the Tech Lead says how")]),
    # every merge is followed by a deploy, and each of these goes red for a cause of its own
    "deploys": ("Money page", ["The page shows the savings, the loans and the rates"],
                [card("savings", "Savings page, whose deploy meets a service that is away"),
                 card("loans", "Loans page, whose deploy fails because of it", 1),
                 card("rates", "Rates page, deployed on a machine that is full", 2)]),
    # the product's own tests are red on the main branch when the card's turn comes
    "red": ("Alerts page", ["The page shows the alerts"], [card("alerts", "Alerts page")]),
}
#: the two parts the start check makes of the card that is too big
PARTS = [{"title": f"{word.capitalize()} of the statement", "objective": f"The {word} is there.",
          "criteria": [f"[test] `{word}.py` defines {word.upper()}, which starts at 0"]}
         for word in ("header", "lines")]
CORRECTION = card("currency", "Currency of the fees")
MENDS = card("address", "Address of the loans page")
HINT = "It starts at 0, not at 1."
WORDS = ["currency", "address", "vouchers", "stamps", "savings", "loans", "rates", "taxes", "fees", "hours", "balance", "history", "export", "limits", "notes", "header", "lines", "statement",
         "printing", "rewards", "alerts"]


# ── the two people of the platform: the product owner and the Tech Lead ──

def session(message: str, tools) -> str | None:
    """One turn. None: nobody wrote this one, and the journey stops on it."""
    if red := re.search(r"change of card #(\d+) “([^”]*)” is merged, and the deploy", message):
        return _red_deploy(tools, red[1], red[2])
    if stop := re.search(r"#(\d+)", message) if "give_back" in tools.names else None:
        tools("look", number=stop[1])
        tools("give_back", number=stop[1], instruction=HINT, why="Its own test says 0.")
        return "Sent back."
    if "write_cards" in tools.names and "JOURNEY-CORRECTION" in message:
        if CORRECTION["title"] in message:
            tools("no_card_for", because="its card is there already")
            return "Nothing to write."
        tools("write_cards", cards=[CORRECTION])
        return "Written."
    if "write_cards" in tools.names:
        for title, _, cards in STORIES.values():
            if title in message:
                tools("write_cards", cards=cards)
                return "Written."
        return None
    if "This is NOT a person" in message:
        return "NEWS " + " ".join(re.findall(r"(?m)^- What[^:\n]*: (.+)$", message))[:200]
    if asked := re.search(r"JOURNEY (\w+)", message):
        title, true, _ = STORIES[asked[1]]
        tools("requirement", do="propose", title=title, why="People ask support for it.",
              must_be_true=true)
        return f"PROPOSED {title}. Do you agree?"
    if "JOURNEY-YES" in message:
        tools("confirm", which=re.findall(r"`(S[0-9a-f]{4,})`", message)[-1:])
        return "AGREED."
    if "JOURNEY-CORRECTION" in message:
        for _ in range(2):
            tools("hand_over", do="hand", what_they_said=message[-200:], requirement_number=1,
                  build=True)
        return "HANDED OVER."
    if "JOURNEY-DROP" in message:
        tools("take_out", do="requirement", number=1, why="It is no longer needed.")
        return "TAKEN BACK? Do you confirm?"
    return None


def _red_deploy(tools, number: str, title: str) -> str:
    """By its cause: run again, corrected by a card of its own, or told to whoever runs the machine."""
    tools("look", number=number)
    if title.startswith("Savings"):
        tools("run_deploy_again", number=number, why="The registry did not answer.")
        return "It runs again."
    if title.startswith("Loans"):
        said = tools("write_cards", cards=[MENDS], fault=True)
        tools("start", cards=re.findall(r"#(\d+)", said)[:1], first=True,
              why="The page has no address.")
        return "The card that mends it goes first."
    tools("report_outside", what="The machine it is deployed on has no room.",
          evidence="write failed: no space left on device", number=number,
          what_must_be_done="Free the disk of the machine, and run the deploy again.")
    return "Told to who runs it."


# ── the builder ──

def build(where: Path, context, home: Path) -> list[str]:
    title = _of(context)
    word = _word(title)
    if "held in the builder's hands" in title:
        (home / "holding").write_text(word)
        end = time.time() + HOLD
        while not (home / "go").exists() and time.time() < end:
            time.sleep(0.1)
    if "refused" in title and (where / f"{word}.py").exists():      # sent back: goes on from it
        return repair(where, context, "")
    name = word.upper()
    wrong = "wrong until the Tech Lead" in title and HINT not in str(context)
    (where / f"{word}.py").write_text(f"{name} = {int(wrong)}\n", encoding="utf-8")
    (where / "tests" / f"test_{word}.py").write_text(
        f"import {word}\n\n\ndef test_{word}():\n    assert {word}.{name} == 0\n", encoding="utf-8")
    return [f"{word}.py", f"tests/test_{word}.py"]


def repair(where: Path, context, why: str) -> list[str]:
    """A conflict: both sides' lines are kept. The review's finding: the word it asks for."""
    title = _of(context)
    word = _word(title)
    mine = where / f"{word}.py"
    text = mine.read_text(encoding="utf-8")
    if "<<<<<<<" in text:
        mine.write_text("".join(line for line in text.splitlines(True)
                                if not re.match(r"[<=>|]{7}", line)), encoding="utf-8")
    elif "refused" in title:
        more = "SAID_AGAIN" if "SAID = " in text else "SAID"
        mine.write_text(text + f"{more} = '{word}'\n", encoding="utf-8")
    else:
        return []
    return [f"{word}.py", f"tests/test_{word}.py"]


def _of(context) -> str:
    ticket = getattr(context, "ticket", None)
    return _title(f"{getattr(ticket, 'title', '')}\n{ticket or context}")


def account(wrote: list[str]) -> str:
    """The builder's last message: what it did, and the test that proves the criterion."""
    if not wrote:
        return "Nothing had to be written."
    test = next(w for w in wrote if w.startswith("tests/"))
    name = test.removeprefix("tests/").removesuffix(".py")
    return (f"Wrote {' and '.join(wrote)}.\n\n```json\n"
            + json.dumps({"proven_by": {"1": f"{test}::{name}"}}) + "\n```")


# ── the readings asked without a session ──

def reading(phase: str, prompt: str) -> str | None:
    if phase == "prove":
        return "READY"
    if phase == "size":
        return ready(prompt)
    if phase == "review":
        return review(prompt)
    if phase == "documents_record":         # the hourly reading, when the hour strikes meanwhile
        return json.dumps({"summary": "A requirement of the journey.", "decisions": []})
    return None


def ready(prompt: str) -> str:
    """The start check: the card fits and its test is named, or it is too big and is divided."""
    title = _title(prompt)
    word = _word(title)
    split = "too big for one card" in title
    said = {"verdict": "split" if split else "fit", "reasons": "Written by the journey.",
            "estimated_files": 1, "touches": [f"{word}.py"], "children": PARTS if split else [],
            "questions": [], "waits": [], "missing": [],
            "plan": [{"criterion": 1, "reads": ["code:tests/test_first.py"], "changes": [],
                      "creates": [f"{word}.py", f"tests/test_{word}.py"],
                      "check": f"new test: tests/test_{word}.py"}]}
    return "```json\n" + json.dumps(said) + "\n```"


def review(prompt: str) -> str:
    word = _word(_title(prompt))
    wants = {"refused once": "+SAID", "refused twice": "+SAID_AGAIN"}
    wrong = any(w in _title(prompt) and has not in prompt for w, has in wants.items())
    return json.dumps({
        "decision": "rejected" if wrong else "approved", "score": 40 if wrong else 95,
        "acceptance": [{"criterion": f"1. {word}", "status": "failed" if wrong else "passed",
                        "evidence": "gate:test", "settled_by": "pass" if wrong else None}],
        "findings": [{"severity": "high", "description": "The page does not say what it is.",
                      "file": f"{word}.py", "line": 1, "criterion": "1", "in_scope": True}]
        if wrong else [],
        "summary": "One thing is missing." if wrong else "It does what the card asked."})


def _title(prompt: str) -> str:
    """The card a brief is about, by its title: a part of a divided card before the card it came
    from, which its text names too."""
    for part in PARTS:
        if part["title"] in prompt:
            return part["title"]
    known = [c["title"] for _, _, cards in STORIES.values() for c in cards] + [CORRECTION["title"], MENDS["title"]]
    # its own title comes before what it cites: the requirement, another card
    return min((t for t in known if t in prompt), key=prompt.index, default="")


def _word(title: str) -> str:
    low = title.casefold().split(" of the statement")[0]
    return next((w for w in WORDS if w in low), "unknown")
