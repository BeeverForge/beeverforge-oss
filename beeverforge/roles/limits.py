"""THE LIMITS OF THE TECH LEAD'S HANDS: every one lives here, in the tool's own code, and counts
from a record on the disk - never from what the model remembers or says it did.

WHY NOT IN THE PROMPT. A session that is told "try at most three times" keeps its own count, and a
session that lost its context, or was woken by a new process, counts from zero. The record is the
desk's home (`Desk.home`): one file of what the Tech Lead did, a row per act that was made, read
again by every call. A second desk on the same home is the same Tech Lead, and finds the same
count.

EVERY REFUSAL SAYS WHAT TO DO INSTEAD. A refusal the role cannot act on is a round wasted, and the
card waits meanwhile, with everything that depends on it.

WHAT THE LIMITS ARE:

- an ATTEMPT is an act that puts a card back to work (`ATTEMPTS`). At most the project's number of
  them per card per day (`contracts.tech_lead.tries_per_day`, 3 unless the project says);
- the same act on the same card at most `SAME_ACT_MOST` times A DAY: a third is the same cause
  treated the same way, and another act may be the one that removes it. NOT FOR EVER: a card may
  stop again next week for a cause that has nothing to do with this one;
- PAST THE DAY'S ATTEMPTS nothing puts the card back to work: what is left is to let in a change
  that is finished (the merge has its own limits), to correct the text, and the EXITS (`EXITS`):
  set it aside, ask a person, report the platform. A card the Tech Lead cannot move is a card a
  person must hear about;
- at most `CARDS_A_DAY` cards of its own a day: a repair that keeps needing another card is a fault
  of the platform, not work for the queue;
- a MERGE needs every fact read again in the same call: the checks green now, the head the one the
  Tech Lead read and the one an independent review read, the project's own merge policy leaving
  nothing of it to a person, and never past a protected file or a test it touched itself;
- a CORRECTION of a card never takes away a criterion that stands on the requirement the card
  cites (`criteria_left_out`): that is a promise to a client, and a question for a person.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from beeverforge.contracts.run import MergeHold
from beeverforge.roles.desk import Desk, _append, _rows
from beeverforge.roles.tool import Refused

log = logging.getLogger("beeverforge.roles")

#: Acts that put a card back to work: each one costs the card a try.
ATTEMPTS = frozenset({"run_checks_again", "carry_on", "give_back", "hand_in", "start",
                      "run_deploy_again"})

#: The acts that are always left: they spend nothing, and end the wait or tell the right person.
EXITS = frozenset({"put_aside", "ask_person", "platform_fault", "report_outside",
                   "pass_on_notice"})

#: The same act on the same card, at most.
SAME_ACT_MOST = 2

#: Cards the Tech Lead may write in one day, on one project.
CARDS_A_DAY = 5

#: The acts the record counts against the same-act limit: every act that changes something. A
#: reading never is one.
COUNTED = frozenset({"run_checks_again", "carry_on", "give_back", "correct_card", "merge",
                     "take", "hand_in", "start", "finish", "run_deploy_again"})


# ── the record ──────────────────────────────────────────────────────────────────────────────────

def _file(desk: Desk) -> Path:
    return desk.beside / "techlead" / "acts.jsonl"


def rows(desk: Desk, card: str | None = None) -> list[dict]:
    """Every act the Tech Lead made on this desk's home, oldest first; on `card` if given."""
    found = _rows(_file(desk))
    return [r for r in found if card is None or str(r.get("card")) == str(card)]


def written(desk: Desk, card: str, act: str, why: str, result: str, *,
            attempt: bool | None = None, **more) -> None:
    """One act that WAS made, on the disk before the tool answers. `attempt` says whether it put the
    card back to work (an act of `ATTEMPTS` does, unless said otherwise), and `more` carries what
    the act's own limit reads later (the head it pushed, the tests it changed)."""
    _file(desk).parent.mkdir(parents=True, exist_ok=True)
    counted = (act in ATTEMPTS) if attempt is None else attempt
    _append(_file(desk), {"at": desk._stamp(), "card": str(card), "act": act, "why": why[:600],
                          "result": result[:600], "attempt": counted, **more})


def day_of(stamp: str) -> str:
    return str(stamp)[:10]


def tries_today(desk: Desk, card: str) -> int:
    today = day_of(desk._stamp())
    return sum(1 for r in rows(desk, card) if r.get("attempt") and day_of(r.get("at", "")) == today)


def times_done(desk: Desk, card: str, act: str) -> int:
    """How often `act` was made on `card` TODAY."""
    today = day_of(desk._stamp())
    return sum(1 for r in rows(desk, card)
               if r.get("act") == act and day_of(r.get("at", "")) == today)


def allowed_tries(desk: Desk) -> int:
    from beeverforge.contracts.tech_lead import tries_per_day

    return tries_per_day(desk.project)


def check(desk: Desk, card: str, act: str) -> None:
    """Refuse `act` on `card` when a limit says so. Called by a tool BEFORE it writes anything."""
    if act in EXITS:
        return
    others = ", ".join(sorted(EXITS))
    if act in COUNTED and times_done(desk, card, act) >= SAME_ACT_MOST:
        raise Refused(
            f"Nothing was done: `{act}` was already made {times_done(desk, card, act)} times "
            f"today on #{card}, and it is stopped again, so the cause is another one. Say it in "
            f"one sentence: if another act removes it, make that one; if the platform is what "
            f"fails, platform_fault with the evidence; if only a person can decide, ask_person; "
            f"otherwise put_aside, saying what it needs.")
    most = allowed_tries(desk)
    spent = tries_today(desk, card)
    if act in ATTEMPTS and spent >= most:
        raise Refused(
            f"Nothing was done: #{card} already went back to work {spent} times today, and {most} "
            f"is the most. If its change is finished and green, `merge` is still open. Otherwise "
            f"what is left is {others}: set it aside saying what it needs, ask "
            f"the person who can decide, or report the platform's fault if that is what stops it.")


def check_cards(desk: Desk, asked: int) -> None:
    """Refuse `asked` more cards of the Tech Lead's own when the day has had its number."""
    today = day_of(desk._stamp())
    had = sum(int(r.get("count") or 1) for r in rows(desk) if r.get("act") == "write_cards"
              and day_of(r.get("at", "")) == today)
    if had + asked > CARDS_A_DAY:
        raise Refused(
            f"Nothing was written: you wrote {had} card(s) today and {CARDS_A_DAY} is the most. "
            f"Work that keeps needing repair cards has one cause: platform_fault with what keeps "
            f"breaking, or put_aside the card that stopped, naming what it needs.")


# ── what the Tech Lead has read of a change: the head it saw ───────────────────────────────────

def saw(desk: Desk, card: str, head: str) -> None:
    """The head commit of a change as the Tech Lead read it (`read_change`, `take`; `look` shows no
    diff and does not count): a merge is of THAT commit, never of one that came after. What it
    pushed itself is not read by that."""
    if head:
        _append(_seen_file(desk), {"at": desk._stamp(), "card": str(card), "head": head})


def _seen_file(desk: Desk) -> Path:
    path = desk.beside / "techlead" / "seen.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def unread_head(desk: Desk, card: str, head: str) -> str:
    """Why `head` of `card` is not a change the Tech Lead read, in words; \"\" when it did."""
    seen = head_seen(desk, card)
    if not seen:
        return ("you have not read this change: only `read_change` (the whole diff) counts, not "
                "`look`")
    if seen != head:
        return (f"the change moved since you read it (you read {seen[:10]}, it is at "
                f"{head[:10]} now): read it again with `read_change`")
    return ""


def head_seen(desk: Desk, card: str) -> str:
    mine = [r for r in _rows(_seen_file(desk)) if str(r.get("card")) == str(card)]
    return str(mine[-1].get("head") or "") if mine else ""


# ── tests the Tech Lead changed itself ──────────────────────────────────────────────────────────

#: Folders whose every file belongs to the tests: what a test expects (a recorded answer, a
#: fixture, a snapshot) decides whether it passes as much as the test's own code does.
_TEST_FOLDERS = frozenset({"test", "tests", "__tests__", "spec", "specs", "e2e", "testdata",
                           "fixtures", "__snapshots__", "__fixtures__"})


def is_a_test(path: str) -> bool:
    """Whether `path` is a test: as the platform's own inventory reads a path, or ANYTHING under a
    test folder (an expected-result file is `configuration` to the inventory, and changing it
    changes what passes)."""
    from beeverforge.knowledge.inventory import classify

    parts = str(path).replace("\\", "/").lower().split("/")[:-1]
    return classify(path)[0] == "test" or any(p in _TEST_FOLDERS for p in parts)


def is_a_pipeline(path: str) -> bool:
    from beeverforge.knowledge.inventory import classify

    return classify(path)[0] == "pipeline-definition"


def tests_touched(desk: Desk, card: str) -> list[str]:
    """The test files the Tech Lead itself changed on this card, from what `hand_in` recorded."""
    out: list[str] = []
    for row in rows(desk, card):
        for path in row.get("tests") or ():
            if path not in out:
                out.append(str(path))
    return out


def loosened_by_hand(desk: Desk, card: str) -> list[str]:
    """What the Tech Lead's own edits on this card loosen of the project's checks (`hand_in`
    records it): a switch-off in configuration is no test file, and is held to the same rule."""
    out: list[str] = []
    for row in rows(desk, card):
        for said in row.get("loosens") or ():
            if said not in out:
                out.append(str(said))
    return out


# ── the merge ───────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Read:
    """What the merge tool read, all of it just now: the head, the checks, whether it goes in, the
    files it changes."""

    head: str
    again: str
    checks: str
    mergeable: str
    paths: tuple[str, ...] | None
    floor_unreadable: bool = False
    protected: tuple[str, ...] = ()
    #: what the project's merge policy leaves to a person of it (`runtime/merge_asked.py`)
    held: MergeHold | None = None


def before_merge(desk: Desk, card: str, read: Read, checked: Sequence[object]) -> None:
    """Refuse a merge unless every limit of it holds. `read` is what the tool read inside this call;
    nothing here is taken from an earlier answer."""
    done = [str(c).strip() for c in checked or () if str(c or "").strip()]
    if not done:
        raise Refused(
            "Not merged: `checked` names nothing. A merge on green checks alone is the platform's "
            "own gate; what you add is what no test shows. Read the change against the card's "
            "criteria, name at least one thing you verified and how, and call again.")
    if read.head != read.again:
        raise Refused(
            "Not merged: the change moved while it was read (its head was one commit, then "
            "another). Nothing was merged. Look at it again, whole, and call merge again.")
    seen = head_seen(desk, card)
    if not seen:
        raise Refused(
            "Not merged: you have not read this change. Only `read_change` (the whole diff, at the "
            "commit it is at now) counts as reading it, not `look`. Read it, check it against the "
            "card's criteria, and call merge again.")
    if seen != read.head:
        raise Refused(
            f"Not merged: the change moved since you read it (you read {seen[:10]}, it is at "
            f"{read.head[:10]} now). Read it again with `read_change`, check what changed, and "
            f"call merge again.")
    if read.checks != "success":
        raise Refused(
            f"Not merged: its checks are not all green now (they read `{read.checks}`). "
            f"`wait_for_checks` if they run; `read_log` and `give_back` or `run_checks_again` if "
            f"one failed. A merge is never made on a check that is pending, absent or red.")
    if read.mergeable != "clean":
        raise Refused(
            f"Not merged: the forge says it cannot be merged as it stands (`{read.mergeable}`). If "
            f"it is behind or in conflict, `take` it, mend it and `hand_in`.")
    if read.paths is None:
        raise Refused(
            "Not merged: the files this change touches could not be read, so nothing says it "
            "touches no protected file. Try again; if it persists, platform_fault.")
    if read.floor_unreadable:
        raise Refused(
            "Not merged: this installation could not read its own list of protected paths, so no "
            "change can be cleared by itself. platform_fault with that, and ask_person.")
    hits = list(read.protected) + [p for p in read.paths if is_a_pipeline(p)
                                   and p not in read.protected]
    if hits:
        raise Refused(
            f"Not merged: it changes {', '.join(sorted(hits)[:8])}: a pipeline definition, "
            f"the project's own file for the factory (`.beeverforge/project.yaml`) or a policy "
            f"file, which only a person lets in. ask_person, with "
            f"what the change does to it.")
    loosens = loosened_by_hand(desk, card)
    if loosens:
        raise Refused(
            f"Not merged: your own edit on this card loosens the project's checks "
            f"({'; '.join(loosens[:4])}). A person reads that before it goes in: ask_person, or "
            f"put_aside.")
    mine = tests_touched(desk, card)
    if mine:
        raise Refused(
            f"Not merged: you changed {', '.join(mine[:6])} yourself on this card. A change whose "
            f"tests the same hand edited is not merged by that hand: the checks may be green "
            f"because the test was changed. ask_person so someone else reads it, or put_aside.")
    if read.held is not None:
        raise Refused(_left_to_a_person(read.held))


#: The holds another pass of the builder can take away: what is wrong is in the change.
_THE_CHANGES_OWN = frozenset({"checks", "rejected", "not-met", "not-proven", "not-verified",
                              "suppression", "suppression-unread", "loosened"})


def _left_to_a_person(hold: MergeHold) -> str:
    """A hold of the project's own merge policy, named, with what is left to do about it."""
    from beeverforge.review import holds

    mend = ("If the change is what is wrong, `give_back` saying what must become true; if it is "
            "right as it stands, ask_person" if hold.kind in _THE_CHANGES_OWN else "ask_person")
    return (f"Not merged: {holds.said(hold, 'en')}. The project leaves such a merge to a person, "
            f"and reading it yourself does not change that. {mend}, with what you found and what "
            f"you would pick.")


# ── a correction of a card ──────────────────────────────────────────────────────────────────────

def _norm(text: str) -> str:
    from beeverforge.product.authoring import norm_criterion

    return norm_criterion(text)


def criteria_left_out(standing: Iterable[str], old: Iterable[str], new: Iterable[str]) -> list[str]:
    """The criteria of the card that STAND ON its requirement (word for word, as `norm_criterion`
    compares, one of its `must be true`) and that `new` does not carry as they were. One reworded
    or split in two is left out: IN DOUBT IT IS A QUESTION FOR A PERSON, because the promise is the
    client's. Criteria the requirement does not name may be reworded, split, added or taken away."""
    stand = {_norm(c) for c in standing}
    carried = {_norm(c) for c in new}
    return [c for c in old if _norm(c) in stand and _norm(c) not in carried]


def requirement_of(body: str) -> int | None:
    from beeverforge.product.module import _cited_requirement

    return _cited_requirement(body or "")


# ── tests the Tech Lead changed: what they asserted before and after ────────────────────────────

_ASSERTS = re.compile(
    r"^\s*(?:assert\b|self\.assert\w*|assert_\w+|(?:await\s+)?expect\s*\(|(?:Assert|Should)\.|"
    r"\w+\.should|EXPECT_\w+|ASSERT_\w+|require\.\w+|assert\w*\s*\()", re.M)


def assertions_of(text: str) -> list[str]:
    """The lines of a test file that assert something, as written and trimmed."""
    return [" ".join(m.strip().split())[:200] for m in text.splitlines() if _ASSERTS.match(m)]


def what_a_test_asserted(path: str, before: str | None, after: str | None) -> str:
    """One sentence of record for a test file the Tech Lead changed: how many assertions it had, how
    many it has, which went and which came. Written on the card, so a reviewer reads it."""
    was = assertions_of(before or "")
    now = assertions_of(after or "")
    gone = [a for a in was if a not in now]
    new = [a for a in now if a not in was]
    state = ("did not exist" if before is None else "was removed" if after is None else "changed")
    lines = [f"`{path}` {state}: it asserted {len(was)} thing(s) before and {len(now)} after."]
    if gone:
        lines.append("No longer asserted: " + "; ".join(f"`{a}`" for a in gone[:6])
                     + (f" (and {len(gone) - 6} more)" if len(gone) > 6 else ""))
    if new:
        lines.append("Now asserted: " + "; ".join(f"`{a}`" for a in new[:6])
                     + (f" (and {len(new) - 6} more)" if len(new) > 6 else ""))
    return " ".join(lines)

