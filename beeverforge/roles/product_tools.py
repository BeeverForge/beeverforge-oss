"""THE TOOLS OF THE PRODUCT ROLE: what a session of it can do, each a thin function over the product
module, with the rule that must hold when a MODEL is the one asking (#1276, ADR-0061).

NO SECOND IMPLEMENTATION OF A WRITE, AND NO CONSENT HERE. A tool that acts in a person's name makes
the entry a yes performs and hands it to the door (`door.ask`), which does it through the executor a
click runs: who may is the door's alone to say. What a tool adds is what must hold BEFORE that: the
card is there, the requirement is live, no question holds it. Each is a refusal, raised before
anything is written, that says what was not done and what to do next. The role's own work (a
proposal kept, cards written into the Backlog, a line on a person's own card) is written here,
through the module's verbs.

THE WORDS A PERSON USED ARE READ FROM THE RECORD, never from an argument. `their_words` is still in
some signatures and is read by nothing: what a role copied proved where words were and never what
they meant, and a question agreed to a requirement on three of them.

NO SENTENCE HERE IS SHOWN TO A PERSON. Every text is read by the role, which says what is true in
the person's language; what the platform says beside the reply comes from the acts (`Done.acts`),
which are the record of what was written.

ONE FLOOR PROBLEM IS NOT A REFUSAL HERE, BY WHAT IT IS. A title over the limit IS one, at every door
that writes a card (a breakdown, a small change, a fault, a correction): it said as a warning at
one of them, and boards held cards over the limit. The answer says how long the title was and what
the limit is, and the refusal is kept in the audit (`hands.Hands._kept`). An interface
criterion the project has no browser gate for is a SUSPICION read off the criterion's words
(`readiness.Problem.inferred`), which a component test may well prove: a start door sends such a
card to the rehearsal rather than refusing it, and the floor's own docstring says why. What a card
DECLARES (a gate it names that the project lacks) still refuses.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.contracts.criteria import without_headings
from beeverforge.contracts.labels import label_key
from beeverforge.contracts.project import ADJUST_INSTRUCTION_CHARS
from beeverforge.contracts.refs import ref_label
from beeverforge.contracts.ticket import PRODUCT_OWNER
from beeverforge.contracts.waiting import as_titled
from beeverforge.observability.limits import cut
from beeverforge.product import card_text, existing_cards
from beeverforge.product.authoring import (
    WriteResult,
    on_the_others,
    text_digest,
    with_depends_on,
    with_proves_with,
)
from beeverforge.product.conversation import is_private
from beeverforge.roles import door, own_work
from beeverforge.roles.desk import Desk
from beeverforge.roles.door_says import say
from beeverforge.roles.open_questions import held_by_a_question
from beeverforge.roles.owed import became, keep_owed, none_written, parts_with_no_card
from beeverforge.roles.product_memory_tools import on_record_or_nothing, with_the_record
from beeverforge.roles.tool import (
    NUMBER,
    TEXT,
    TEXTS,
    Act,
    Done,
    Refused,
    Tool,
    arguments,
    said,
)

log = logging.getLogger("beeverforge.roles")

#: The newest delivered cards the overview lists.
DELIVERED_SHOWN = 12


# ── reading what is there ───────────────────────────────────────────────────────────────────────

def _ref(number: object) -> str:
    """A card as the board spells it, `#12` when the tracker numbers its cards."""
    from beeverforge.contracts.refs import ref_label

    return ref_label(number)


def _board(desk: Desk, *, fresh: bool = True):
    return _board_of(desk.module(fresh=fresh))


def _board_of(module):
    """Every card of the board. A board that cannot be read is said as that, never as an empty
    one."""
    rows, error = module._read_board(whole=True)
    if error:
        raise Refused(f"The board could not be read just now ({error}). Nothing is known about it: "
                      f"say so, do not guess, and try again in a moment.")
    return rows


def _requirement(desk: Desk, number: int):
    context = desk.module().context()
    if not context.available:
        raise Refused("The product's documents could not be read just now, so nothing is known "
                      "about its requirements. Say so, do not guess, and try again in a moment.")
    found = context.corpus.by_number(int(number))
    if found is None:
        raise Refused(f"There is no requirement {number}. `look` `do: overview` lists them.")
    return found


def _may(desk: Desk, what: str) -> None:
    """WHO MAY is the product's list; the tool stops it, in the role's own words."""
    if not desk.may_agree():
        from beeverforge.roles.door_says import no_permission

        raise Refused(no_permission(what))


def _cited(card) -> int | None:
    from beeverforge.product.module import _cited_requirement

    return _cited_requirement(getattr(card, "body", "") or "")


def _card_line(card) -> str:
    return (f"- {_ref(card.number)} [{card.column or card.state}"
            + (", CLOSED UNBUILT: not planned" if _unbuilt(card) else "") + f"] {card.title}")


def _unbuilt(card) -> bool:
    """Whether a card was closed as not planned: nothing of it was built or delivered."""
    return str(card.state or "") == "closed" and str(getattr(card, "state_reason", "")
                                                      ) == "not_planned"


def never_built(rows: list) -> set[int]:
    """The requirements whose every card was closed as not planned (and has one): agreed on paper,
    built in no part. Said so wherever they are told, never as done."""
    cards: dict[int, list] = {}
    for t in rows:
        if (n := _cited(t)):
            cards.setdefault(n, []).append(t)
    return {n for n, ts in cards.items() if all(_unbuilt(t) for t in ts)}


def _handed_over(desk: Desk) -> list[str]:
    """What this person handed over to the Tech Lead and has not ended, each with its id."""
    from beeverforge.roles import handed_cards, outbox

    mine = [r for r in outbox.rows(desk.project) if r.get("kind") == outbox.HANDED
            and r.get("actor") == desk.person and r.get("conversation") == desk.conversation
            and r.get("state") in (outbox.BEGUN)]
    return (["", "# Handed to the Tech Lead (take_out `do: handed_over` takes one back by its id)",
             *(handed_cards.listing(r) for r in mine)] if mine else [])


def overview(desk: Desk) -> str:
    from beeverforge.product import corpus as corpus_

    context = desk.module(fresh=True).context(refresh=True)
    out = [f"# Who is talking to you: {desk.person}" + ("" if desk.may_agree() else (
        f" — NOT allowed to change what the product promises, hand over or queue (only: "
        f"{desk.who_may()}). They may ask all the same: `requirement` `do: propose` and their yes "
        f"record it as their request"))]
    out += _handed_over(desk)
    out += _proposed_here(desk)
    requirements = list(context.corpus.requirements) if context.available else []
    out += ["", f"# Requirements: {len(requirements)} in all, every one listed"]
    rows = _board(desk)
    unbuilt = never_built(rows)
    out += [f"- REQ-{r.number:04d} [{r.status}"
            f"{corpus_.never_built_note(r, not r.came_from_the_code and r.number in unbuilt)}"
            f"] {r.title}" for r in requirements] or ["- none yet"]
    out += ["", "# What starts next, in the order the factory takes it",
            _read_after(lambda: order_of_work(desk, titled=False))]
    opened = [t for t in rows if str(t.state or "") != "closed"]
    done = [t for t in rows if str(t.state or "") == "closed"]
    out += ["", f"# Board: {len(opened)} open card(s), every one listed; {len(done)} closed, the "
                f"last {min(len(done), DELIVERED_SHOWN)} listed (`look` `do: card` reads any); "
                "this list is in no order of work"]
    out += [f"- {_ref(t.number)} [{t.column or 'no column'}] {t.title}{_in_another(desk, rows, t)}"
            for t in opened] or ["- no open card"]
    out += [f"- {_ref(t.number)} [closed] {t.title}"
            for t in sorted(done, key=_numbered)[-DELIVERED_SHOWN:]]
    out += ["", *_what_holds_the_work(desk)]
    ground = getattr(desk, "ground", "")
    if ground:
        out += ["", ground]
    return "\n".join(out)


def _proposed_here(desk: Desk) -> list[str]:
    """WHAT WAITS FOR THIS PERSON'S YES HERE, each by its id (`roles/waiting.py`)."""
    from beeverforge.roles import waiting

    text = waiting.told(desk)
    return ["", "# " + text] if text else []


def _in_another(desk: Desk, rows: list, card) -> str:
    """The repository of a card that is not the project's own, where its number does not say it —
    and that it cannot start from here, when it cannot."""
    from beeverforge.runtime import startable

    if not getattr(card, "repo", ""):
        return ""
    why = startable.not_worked_here(desk.project, rows, [card.number], language="en")
    return f" (in `{card.repo}`)" + "".join(f": CANNOT START, {w}" for w in why.values())


def order_of_work(desk: Desk, card: str = "", *, titled: bool = True) -> str:
    """WHAT STARTS NEXT, as the pickup takes it, and a hold WHEN READ; or what is before `card`."""
    from beeverforge.product import queueing
    from beeverforge.roles import pickup_held

    if str(card or "").strip():
        ref = str(card).strip().lstrip("#")
        if ref not in {str(t.number) for t in _board(desk)}:
            raise Refused(f"There is no card {_ref(ref)} on this board. `look` lists them.")
        return f"{_the_path(desk, ref)}\n\n{order_of_work(desk)}"
    said = queueing.queue_said(desk.project, "en")
    if not said:
        raise Refused("The queue could not be read just now. Say so, and try again in a moment.")
    titles = {_ref(t.number): t.title for t in _board(desk)} if titled else {}  # …as they are now
    said += "".join(f"\n- {x}: {titles[x]}" for x in dict.fromkeys(re.findall(r"#?[\w-]+", said))
                    if x in titles)
    held = pickup_held.of(desk.project, box=False)
    return said if held is None else f"{said}\nPICKUP IS HELD: {held.cause}."


#: How many of the causes that hold the work `look` `do: overview` names; the rest are counted.
HOLDS_SHOWN = 12


def _what_holds_the_work(desk: Desk) -> list[str]:
    """WHAT WAITS, AND ON WHOM, read from the facts every time (`product/blockers.py`): the list the
    page shows, with the open questions this person answers here by their id."""
    from beeverforge.actions.base import PRODUCT, Actor
    from beeverforge.policy.vocabulary import REQUESTER
    from beeverforge.product import blockers
    from beeverforge.roles import open_questions

    found = blockers.now(desk.project, language="en", repositories={},
                         by=Actor(id=desk.person, via=desk.via, roles=frozenset({REQUESTER}),
                                  scopes=frozenset({PRODUCT})))
    asked = open_questions.open_now(desk, later=True)
    out = [*_the_lane(desk), "",
           "# What waits, and on whom (answer an open question with `questions` `do: answer`)",
           open_questions.told(asked)]
    mine = _asked_by_this_person_here(desk)
    shown = [one for one in found.items if not one.key.startswith(("outside:", "notice:"))
             or one.key in mine]
    for item in shown[:HOLDS_SHOWN]:
        who = "them" if item.group == blockers.YOU else item.who or item.group
        out.append(f"- [{who}] {item.what}" + (f" {item.why}" if item.why else "")
                   + (f" ({len(item.holds)} cards wait behind it)" if item.holds else ""))
    if len(shown) > HOLDS_SHOWN:
        out.append(f"- and {len(shown) - HOLDS_SHOWN} more")
    if found.unread:
        out.append(f"Not read just now: {', '.join(found.unread)}. Do not say that nothing holds "
                   f"those.")
    return out


def _the_lane(desk: Desk) -> list[str]:
    """THE PROJECT'S LANE: what stops a project is its own lane, never the floor's slots. A role
    told only of the floor answered that two slots were free about a project that could start
    nothing."""
    from beeverforge.product import model, parked
    from beeverforge.runtime import lanes

    jobs = parked._jobs()
    lane = None if jobs is None else model._lane_told(desk.project, jobs)
    return ["# The project's lane",
            *(lanes.told_lines(lane) if lane is not None else
              ["The project's lane could not be read just now: never count the floor's slots as "
               "room for it."])]


def _asked_by_this_person_here(desk: Desk) -> set[str]:
    """What somebody outside has to do, as THIS conversation wrote it: only its own conversation
    reads it, the rest is for the people who act on it."""
    from beeverforge.product import outside

    keys: set[str] = set()
    try:
        keys |= {f"outside:{o.id}" for o in outside.waiting(desk.project)
                 if outside.is_theirs(o, person=desk.person, conversation=desk.conversation,
                                      admin=desk.module().may_resume_parked(desk.person))}
    except Exception as exc:  # noqa: BLE001 — what cannot be read is not told
        log.warning("BEEVERFORGE_ROLE_HOLDS_UNREAD project=%s (%s)",
                    getattr(desk.project, "name", "?"), str(exc)[:160])
    return keys


def _numbered(card) -> int:
    return int(card.number) if str(card.number).isdigit() else 0


#: How many of a card's comments are read, and how many of them are handed, the newest.
COMMENTS_READ, COMMENTS_SHOWN = 60, 24


#: The most of one comment the Tech Lead reads, which is as much as a builder is given of one.
_WHOLE = 20000


def read_card(desk: Desk, number: str, tests: bool = False) -> str:
    from beeverforge.product.breaking import on_its_way

    ref = str(number).lstrip("#")
    card = next((t for t in _board(desk) if str(t.number) == ref), None)
    if card is None:
        raise Refused(f"There is no card {_ref(ref)} on this board. `look` lists them.")
    existing_cards.has_read(desk, card)
    from beeverforge.techlead.conversation import author_as_read

    tracker = desk.module()._tracker()
    read = _readable(desk, tracker.comments(ref, limit=COMMENTS_READ) or [])
    happened = []
    if len(read) > COMMENTS_SHOWN:
        happened.append(f"(the newest {COMMENTS_SHOWN} of the {len(read)} comments read here; "
                        f"older ones are on the card itself, so do not say that something was "
                        f"never written on it)")
    for one in read[-COMMENTS_SHOWN:]:
        when = getattr(one, "created_at", "") or getattr(one, "at", "")
        # WHAT A PERSON WROTE ON A CARD IS READ WHOLE by the Tech Lead, as the builder is given it:
        # a table or a path past the cut was the very thing it needed
        shown = _WHOLE if getattr(desk, "via", "") == "techlead" else 1500
        happened.append(f"[{when}] {author_as_read(one)}: "
                        + cut(str(getattr(one, "body", "") or ""), shown, limit="product.comment",
                              project=str(getattr(desk.project, "name", "") or "")))
    return (f"{_ref(ref)} [{card.column or 'no column'} / {card.state}] {card.title}\n\n"
            f"{getattr(card, 'body', '') or ''}"
            f"{on_its_way(desk.project, ref, _cited(card), desk.turn)}\n\n## What it waits for, as "
            f"the board is now\n\n{_what_it_waits_for(desk, ref)}{_behind_its_waits(desk, ref)}"
            f"\n\n## What happened on it (newest last)\n\n"
            + ("\n\n".join(happened) or "nothing yet")
            + _its_record(desk, ref) + (_its_checks(desk, ref) if tests else ""))


def _its_record(desk: Desk, ref: str) -> str:
    """What the factory's record holds of the card, line by line (`story.key_lines`): who merged it
    and how, each pass and what it changed, the deploy. A record that could not be read is said."""
    from beeverforge.lifecycle import record, story

    try:
        lines = story.key_lines(record.read(record.keyed_sink(), desk.project.name, ref),
                                card=ref, language="en")
    except record.Unrecordable:
        return ""
    except Exception as exc:  # noqa: BLE001 — said, and never "nothing happened"
        log.warning("BEEVERFORGE_ROLE_CARD_RECORD_UNREAD project=%s card=%s (%s)",
                    getattr(desk.project, "name", "?"), ref, str(exc)[:160])
        return "\n\n## The factory's record of it\n\nIt could not be read just now."
    return ("\n\n## The factory's record of it\n\n" + "\n".join(lines)) if lines else ""


def _its_checks(desk: Desk, ref: str) -> str:
    """The evidence that the card's tests pass, as the platform reads it (`test_evidence`)."""
    from beeverforge.runtime import test_evidence

    found = test_evidence.of_card(desk.project, ref)
    return "\n\n## Its checks\n\n" + test_evidence.told(found, language="en",
                                                          may_run=desk.may_agree())


def _what_it_waits_for(desk: Desk, ref: str) -> str:
    """Each card this one waits for AS THE FACTORY READS IT, by the reading the pickup decides with
    (`activities.the_verdict_on_a_wait`) and in its words (`waits.said_blocked`); a card that was
    split, by its parts. A wait only a person ends is said as that. Nothing here reads the board a
    second way: a role told that a dead wait would end by itself left a card that never starts."""
    from beeverforge.runtime import predecessors
    from beeverforge.runtime.waits import said_blocked, unread_of, waits_of

    tracker = desk.module()._tracker()
    try:
        # the factory's own reading, which an install without the engine's library does not hold:
        # it is said then that nothing could be read, and no second reading is made up here
        from beeverforge.runtime.temporal.activities import the_verdict_on_a_wait

        card = tracker.get_ticket(ref)
    except Exception as exc:  # noqa: BLE001 — said, never "it waits for nothing"
        log.warning("BEEVERFORGE_ROLE_WAITS_UNREAD project=%s card=%s (%s)",
                    getattr(desk.project, "name", "?"), ref, str(exc)[:160])
        return "It could not be read just now: say so, and do not say it waits for nothing."
    waits, words = waits_of(card), unread_of(card)
    if not waits and not words:
        return "Nothing."
    rows = {str(t.number): t for t in _board(desk, fresh=False)}
    lines = []
    for named in waits:
        verdict, found = the_verdict_on_a_wait(desk.project, str(named), tracker=tracker,
                                               beside=rows)
        title = str(getattr(found, "title", "") or "")
        shown = f"{_ref(named)}" + (f" “{title}”" if title else "")
        if verdict.kind == predecessors.DELIVERED:
            lines.append(f"- {shown}: delivered.")
        elif verdict.kind == predecessors.OPEN and not verdict.part:
            row = rows.get(str(named).lstrip("#"))
            lines.append(f"- {shown}: open" + (f", in {row.column}" if row is not None
                                               and row.column else "")
                         + ". The card starts by itself once it is delivered.")
        else:
            said = said_blocked(verdict, str(named), card=ref, language="en")
            lines.append(f"- {shown}: {said}" + (
                " ONLY A PERSON ENDS THIS WAIT: tell them, and ask what the card waits for "
                "instead." if verdict.kind in predecessors.A_PERSON_ENDS else ""))
    if words:
        lines.append("- Written in words that name no card: " + "; ".join(
            f"“{w}”" for w in words) + ". The factory does not start it until a person says which "
            "card they mean.")
    return "\n".join(lines)


def _the_path(desk: Desk, ref: str) -> str:
    """BEHIND EACH CARD THIS ONE WAITS FOR, WHAT THAT ONE WAITS FOR, down to the cards that wait for
    nothing: the whole of what has to be delivered before it starts. SEEN IN A REHEARSAL: asked for
    "the updated execution path", the role told the first step of it and left out, without knowing
    it, that one of those cards itself waits. Given whole, so nothing is left out by not looking."""
    from beeverforge.runtime import circles

    rows = _board(desk, fresh=False)
    board = {circles.key(t.number): t for t in rows}
    graph = circles.with_the_splits(circles.of_the_board(rows), rows)
    start, lines, todo, seen = circles.key(ref), [], [circles.key(ref)], set()
    for at in todo:
        if at in seen or len(seen) >= circles.FOLLOWED:
            continue
        seen.add(at)
        waits = list(graph.get(at) or ())
        todo += waits
        if at != start:
            card = board.get(at)
            where = str(getattr(card, "column", "") or getattr(card, "state", "") or "")
            lines.append(f"- {_ref(at)}"
                         + (f" “{card.title}” [{where}]" if card is not None else "")
                         + (" waits for " + ", ".join(_ref(w) for w in waits) if waits
                            else " waits for nothing open"))
    left = [w for w in todo if w not in seen]
    if not lines:
        return f"Nothing open stands in front of {_ref(ref)}."
    return (f"Everything open that has to be delivered before {_ref(ref)} can start:\n"
            + "\n".join(lines)
            + (f"\n- and what stands behind {', '.join(_ref(w) for w in left)}, which was not "
               f"followed" if left else ""))


def _behind_its_waits(desk: Desk, ref: str) -> str:
    """The path of a card under its waits, for a card that waits for something open."""
    path = _read_after(lambda: _the_path(desk, ref))
    return "" if path.startswith("Nothing open") else f"\n\n{path}"


def _readable(desk: Desk, comments: list) -> list:
    """What a card's thread holds that this speaker may be given. The tech lead's raw diagnosis goes
    only to an engineer of the product, in a conversation that is theirs alone (ADR-0052 D10): in
    any other the reader gets the platform's own account of a stop, not that."""
    from beeverforge.product.board import is_diagnosis
    from beeverforge.product.briefing import raw_for
    from beeverforge.product.conversation import is_private
    from beeverforge.product.speaker import person

    # THE TECH LEAD READS ITS OWN: its earlier diagnoses on the card are what it needs most, and
    # it is no client that must be spared them
    if getattr(desk, "via", "") == "techlead":
        return comments
    if raw_for(person(desk.project, desk.person, via=desk.via),
               private=is_private(desk.conversation)):
        return comments
    return [one for one in comments if not is_diagnosis(str(getattr(one, "body", "") or ""))]


def read_requirement(desk: Desk, number: int) -> str:
    found = _requirement(desk, number)
    existing_cards.has_read_the_criteria(desk, found)
    rows = _board(desk)
    mine = [t for t in rows if _cited(t) == int(number)]
    return (f"REQ-{found.number:04d} [{found.status}] {found.title}\n\n{found.body or ''}\n\n"
            + ("EVERY CARD OF IT WAS CLOSED AS NOT PLANNED: none delivered it. Read why on each "
               "before you say that it is, or is not, done.\n\n"
               if not found.came_from_the_code and int(number) in never_built(rows) else "")
            + "## Its cards\n\n" + ("\n".join(_card_line(t) for t in mine) or "none yet")
            + parts_with_no_card(desk.module(), found, rows)
            + _work_never_prepared(desk, found, mine))


def _work_never_prepared(desk: Desk, found, cards: list) -> str:
    """An agreed requirement no card was ever written for, where the Tech Lead writes them: written
    before the work was prepared by a yes, or whose start failed. Said to whoever asks, with the
    one word that starts it."""
    if not (found.is_promise and not cards and not found.came_from_the_code):
        return ""
    return (f"\n\nITS WORK WAS NEVER PREPARED: it is agreed and no card was written for it. Tell "
            f"them so, and that one word starts it: call `hand_over` `do: prepare` with "
            f"`requirement_number` {found.number}. Nothing is built until they ask (`build`).")


# ── what will be true: proposed, shown, agreed ──────────────────────────────────────────────────

def write_requirement(desk: Desk, title: str, why: str, must_be_true: list,
                      out_of_scope: list | None = None, decided_by_you: list | None = None,
                      replaces: int | None = None, cards: list | None = None,
                      build: bool = True, for_the_tech_lead: str = "",
                      instead_of: str = "", heard: dict | None = None) -> Done:
    """WHAT THEY DICTATE IS WRITTEN AT ONCE, agreed, in their name (the one commit `confirm`
    performs). A YES WITH A CHANGE is this with `instead_of`: that proposal is done by it. `heard`
    is `confirm`'s: what the yes touches as it was when they heard the proposal."""
    from beeverforge.roles import waiting

    if instead_of:
        from beeverforge.roles.tools.confirm import _why_not

        if no := _why_not(desk, waiting.get(desk.project, str(instead_of).strip())):
            raise Refused(f"Nothing was written in place of {instead_of}: {no}.")
    done = propose_requirement(desk, title, why, must_be_true, out_of_scope, decided_by_you,
                               replaces, cards, build, for_the_tech_lead, at_once=True,
                               heard=heard)
    if instead_of and any(a.written or a.unchanged for a in done.acts):
        waiting.settle(desk.project, str(instead_of).strip(), waiting.DONE,
                       "written with their change")
    return done


def propose_requirement(desk: Desk, title: str, why: str, must_be_true: list,
                        out_of_scope: list | None = None, decided_by_you: list | None = None,
                        replaces: int | None = None, cards: list | None = None,
                        build: bool = True, for_the_tech_lead: str = "",
                        at_once: bool = False, instead_of: str = "",
                        heard: dict | None = None) -> Done:
    """The terms, kept under a number and laid under the reply; for a person whose yes is enough,
    ONE ACT of everything that yes does: the terms, the cards word for word, the queue. Nothing
    runs between their yes and those writes, so what would be written after it is shown before.

    ONE WHO MAY NOT AGREE ASKS ALL THE SAME (record 0061: "the request waits for the one who may"):
    theirs is recorded as proposed, in their name, and builds nothing until one who may agrees."""
    from beeverforge.product.speaker import is_guest

    own = not desk.may_agree()
    if own and is_guest(desk.person):
        _may(desk, "write")
    if own and cards:
        raise Refused(f"{desk.person} may ask and may not have it built: leave `cards` out. It is "
                      f"recorded as proposed and waits for {desk.who_may()}. Nothing was kept.")
    build = bool(build) and not own
    if cards:
        raise Refused("A proposal here has no cards: the Tech Lead writes them after their yes. "
                      "Give what you found for it in `for_the_tech_lead`. Nothing was kept.")
    found = len(str(for_the_tech_lead or ""))
    if found > ADJUST_INSTRUCTION_CHARS:
        raise Refused(f"`for_the_tech_lead` is {found} characters, over "
                      f"{ADJUST_INSTRUCTION_CHARS}: keep what the Tech Lead cannot find itself "
                      f"(where this lives, what exists), not what is in the requirement. Nothing "
                      f"was kept.")
    # SHOWN AS IT IS RECORDED: the record takes a heading for no criterion (`RequirementDraft`), and
    # a person counted more of them in what they agreed to than the requirement has
    criteria = without_headings([str(one) for one in must_be_true or []])
    if not [one for one in criteria if one.strip()]:
        raise Refused("A requirement says what must be true: give at least one statement somebody "
                      "can check. Nothing was kept.")
    if not str(title).strip() or not str(why).strip():
        raise Refused("A requirement needs a title and the problem it solves (`why`). Nothing was "
                      "kept.")
    if replaces and not _requirement(desk, int(replaces)).is_live:
        raise Refused(f"REQ-{int(replaces):04d} is not in force, so nothing takes its place: leave "
                      f"`replaces` out. Nothing was kept.")
    terms = {"title": " ".join(str(title).split()), "why": str(why).strip(),
             "must_be_true": criteria,
             "out_of_scope": [str(x) for x in out_of_scope or []],
             "decided_by_you": [str(x) for x in decided_by_you or []], "replaces": replaces}
    if not at_once:
        return _kept(desk, terms, build, for_the_tech_lead, instead_of)
    number = desk.propose(lay=False, **terms, cards=[], queue=bool(build), tech_lead=True,
                          for_the_tech_lead=str(for_the_tech_lead or "").strip())
    _the_intake(desk, number)
    # THE PLATFORM LOOKS FOR THE SAME WISH, whether or not the model noticed a title in `look`:
    # what it finds goes back WITH the proposal, before the person is shown anything
    wish = [title, why, must_be_true]
    found = on_record_or_nothing(desk, _join(wish), skip=number)
    try:
        told = _put_in_front(desk, number, heard)
    except Refused as no:
        raise Refused(with_the_record(Done(str(no)), found).text) from no
    return with_the_record(Done(told.text, told.acts), found)


def _kept(desk: Desk, terms: dict, build: bool, for_the_tech_lead: str,
          instead_of: str) -> Done:
    """THE ROLE'S OWN TERMS, kept under an id until the person agrees (`roles/waiting.py`): nothing
    is written, nothing is shown, and no other row is touched; `instead_of` names the one these
    replace, and only that one is dropped."""
    from beeverforge.roles import waiting

    if instead_of:
        old = waiting.get(desk.project, instead_of)
        if not old or old.get("person") != desk.person or old.get(
                "conversation") != desk.conversation or old.get("state") != waiting.WAITS:
            raise Refused(f"`instead_of` is the id of something of theirs that waits, here: "
                          f"{instead_of} is not. Nothing was kept.")
    row = waiting.put(
        desk.project, person=desk.person, conversation=desk.conversation, message=desk.turn,
        draft={**terms, "cards": [], "build": bool(build),
               "for_the_tech_lead": str(for_the_tech_lead or "").strip()},
        heard=what_it_touches(desk, terms).read)
    if instead_of:
        waiting.settle(desk.project, instead_of, waiting.DROPPED, "replaced by " + row["id"])
    more = "" if desk.may_agree() else (
        f"\n{desk.person} may ask for this and may not agree to it: their yes records it as their "
        f"request, and nothing is built until it is agreed by {desk.who_may()}. Say so.")
    found = on_record_or_nothing(desk, _join([terms["title"], terms["why"], terms["must_be_true"]]))
    return with_the_record(Done(
        f"KEPT as `{row['id']}`, and NOTHING WAS WRITTEN. Tell them in your own words what you "
        f"propose, what you decided yourself, what their yes will do, and ask. When their next "
        f"message agrees to it, call `confirm` with `{row['id']}`; it writes it exactly as it is "
        f"kept. Other terms are another proposal (`instead_of` drops this one).{more}"), found)






def what_it_touches(desk: Desk, terms: dict, *, fresh: bool = False):
    """What a yes to `terms` does to the requirements and the cards that are there
    (`new_text.Does`); `fresh` reads them from the repository again."""
    module = desk.module(fresh=fresh)
    if fresh:
        module.context(refresh=True)
    draft, who = _as_a_draft(desk, terms)
    return module.what_a_yes_does(draft, asked_by=who)


def _put_in_front(desk: Desk, number: int, heard: dict | None = None) -> Done:
    """Proposal `number` under this reply: its text, and the act their yes performs when this
    person's yes is enough."""
    kept = desk.proposals()[number]
    does = what_it_touches(desk, kept)
    entry = {"kind": "session", "act": "proposal", "proposal": number,
             **{k: kept.get(k) for k in ("title", "why", "must_be_true", "out_of_scope",
                                         "decided_by_you", "replaces")},
             "cards": kept.get("cards") or [], "queue": bool(kept.get("queue", True)),
             # (`tech_lead` is read by a worker of a version before #1636, beside which a new one
             # may run during an upgrade: without it that worker prepares no work at the yes)
             "tech_lead": True, "for_the_tech_lead": kept.get("for_the_tech_lead") or "",
             "revises": does.number, "by": kept.get("by") or desk.person,
             # WHAT THEY READ OF WHAT THEIR YES TOUCHES, held against what is there at the write
             "as_read": heard or does.read, "touches": _beside_the_terms(
                 desk, does, int(kept.get("replaces") or 0)),
             "touched": _touched(does, int(kept.get("replaces") or 0)),
             "asked_in": kept.get("conversation") or desk.conversation,
             **what_it_replaces(desk, kept)}
    # WHAT TELLS ONE PROPOSAL FROM ANOTHER ON A BUTTON is every word of it (`staging.
    # _proposal_summary` reads `body` whole)
    entry["body"] = json.dumps([entry[k] for k in ("title", "why", "must_be_true", "out_of_scope",
                                                   "decided_by_you", "replaces", "cards",
                                                   "queue")], ensure_ascii=False)
    desk.lay(number)
    if no := door.may_not(desk, entry):
        raise Refused(f"Nothing was done: {no}")
    desk.answering()        # …or the refusal: a turn that no message of theirs began
    told = door._now(desk, entry, str(kept.get("title") or _handle(number)))
    return Done(told.text + _cards_to_write_again(does), told.acts)


def _cards_to_write_again(does) -> str:
    """What becomes of the cards written from the text of before, as the role is told it."""
    if does.cards is None or not does.cards.waiting:
        return ""
    cards = "; ".join(f"{_ref(t.number)} “{t.title}”" for t in does.cards.waiting)
    return (f" WRITTEN FROM THE TEXT OF BEFORE, and stopped by their yes: {cards}. The Tech "
            f"Lead writes them again from the new text, over themselves.")


def revises_one(desk: Desk, terms: dict) -> int:
    """The number of the requirement proposed `terms` are the new text of, which keeps it, or 0: one
    nobody has agreed to yet, of the same person's (`authoring.on_the_others`)."""
    if not terms.get("replaces"):
        return 0
    context, (draft, who) = desk.module().context(), _as_a_draft(desk, terms)
    return on_the_others(context.corpus, draft, asked_by=who).as_read()["revises"]


def _as_a_draft(desk: Desk, terms: dict):
    """What of `terms` says which requirements they touch, and whose request they are."""
    from beeverforge.product.role import RequirementDraft

    return (RequirementDraft(title=str(terms.get("title") or ""),
                             supersedes=[int(terms["replaces"])] if terms.get("replaces") else []),
            str(terms.get("by") or desk.person))


def _beside_the_terms(desk: Desk, does, named: int) -> str:
    """What the showing says of it under the terms: the cards written from the text of before; or,
    of the one `named` as replaced, whose request it is when it is somebody else's, and of any other
    it takes the place of, which one."""
    from beeverforge.product import new_text
    from beeverforge.product.corpus import requester_identity
    from beeverforge.product.voice import asked_by_another

    language = door.language_of(desk)
    if does.revises is not None:
        return new_text.said_of_its_cards(does.cards, language=language)
    return "\n\n".join(
        asked_by_another(number=one.number, who=requester_identity(one.asked_by),
                         language=language) if one.number == named
        else new_text.said_of_one(does, one, language=language)
        for one in does.replaces if one.number != named or one in does.anothers())


def _touched(does, named: int) -> dict:
    """WHAT THE YES TOUCHES BESIDE ITS OWN TEXT, as numbers the short text says in one line
    : the work of the text of before that is held, that goes on, and the
    other requirements it takes out of force or leaves in it."""
    from beeverforge.product.corpus import requester_identity

    out: dict = {}
    if does.revises is not None:
        cards = does.cards
        out = {"unread": True} if cards is None else {
            "held": len(cards.waiting), "going": len(cards.going) + len(cards.delivered)}
    others = [{"number": one.number, "title": one.title or one.slug, "agreed": bool(one.is_promise),
               "stays": one in does.keeps,
                "by": requester_identity(one.asked_by) if one in does.anothers() else ""}
              for one in does.replaces if one.number != named]
    return {**out, **({"others": others} if others else {})}


def what_it_replaces(desk: Desk, terms: dict) -> dict:
    """WHAT A YES TO `terms` PUTS OUT OF FORCE, as the question says it (`door_acts.out_of_force`):
    `{"takes_off": the requirement's number, its title, whether it is agreed, and its open cards}`,
    {} when there is none. SEEN IN A REVIEW: a proposal replaced an agreed requirement with an open
    card, the person read nothing of it, and their yes did it."""
    number = int(terms.get("replaces") or 0)
    if not number:
        return {}
    context = desk.module().context()
    old = context.corpus.by_number(number) if context.available else None
    if old is None or not old.is_live or revises_one(desk, terms):
        return {}
    cards, faults = desk.module()._open_cards_of(number)
    from beeverforge.product.corpus import requester_identity

    asked = requester_identity(old.asked_by)
    return {"takes_off": {"number": number, "title": old.title or old.slug,
                          "agreed": bool(old.is_promise),
                          "by": asked if asked and asked != desk.person else "",
                          "cards": None if cards is None else [*cards, *faults]}}



def _handle(number: int) -> str:
    """How a proposal is called to the role: never a number of its own beside the requirements'.
    SEEN IN A REHEARSAL: "I accept REQ-0021" was asked back, because proposal 21 existed too."""
    return f"P-{int(number)}"


def _join(parts: list) -> str:
    return "\n".join(str(p) for part in parts
                     for p in (part if isinstance(part, (list, tuple)) else [part]) if p)


def show_proposal(desk: Desk, proposal: str) -> Done:
    """What waits under `proposal` (an id), whole, as it is kept: for the role to tell again."""
    from beeverforge.roles import waiting

    row = waiting.get(desk.project, str(proposal).strip())
    if (row is None or row.get("state") != waiting.WAITS
            or not waiting.heard_whole(row, desk.person, desk.conversation)):
        raise Refused(f"There is nothing waiting under {proposal}.")
    return Done(json.dumps(row["draft"], ensure_ascii=False, indent=1))


def record_requirement(desk: Desk, requirement_number: int = 0, proposal: str | int = "",
                       their_words: str = "") -> Done:
    """Agree to a requirement written before: by the classic role, an import, a person's own first
    yes. A PROPOSAL HAS NO SUCH ROAD: its agreement is their plain yes to what they were shown,
    which the platform performs before a session is started; asked for here it is put in front of
    them again, or, when that yes was this message, told as done."""
    if proposal:
        raise Refused("A proposal is agreed with `confirm`, by its id. Nothing was done.")
    _may(desk, "agree")
    number = int(requirement_number)
    found = _requirement(desk, number)
    on = f"REQ-{number:04d}"
    if found.is_promise or not found.is_live:
        raise Refused(f"{on} is {found.status}: there is nothing to agree to. Nothing was "
                      f"written.")
    done = door.ask(desk, {"kind": "session", "act": "agree", "number": number,
                           "as_read": text_digest(found.body),
                           "title": found.title or found.slug,
                           # WHERE THE TECH LEAD WRITES THE CARDS the yes has the work prepared
                           # right after, as a proposal's does (nothing built until they ask)
                           # (`tech_lead`: for a worker of a version before #1636, as above)
                           "tech_lead": True, "asked_in": desk.conversation,
                           "by": found.asked_by or desk.person}, on=on)
    if not any(a.act == "started" and a.written for a in done.acts):
        # NOTHING WAS STARTED (it was agreed already, or the start did not go): not said to be
        return done
    return _and_then(done, _after_the_agreement(desk))


def _after_the_agreement(desk: Desk) -> str:
    """What follows an agreement made here, as the role is told it: the work is prepared by the Tech
    Lead, and the role writes no card."""
    return ("Its work is prepared by the Tech Lead right after, and nothing of it is built "
            "until they ask: you write no card.")


def _and_then(done: Done, more) -> Done:
    """`done`, with what comes after it when it was done and not only shown: a text, or what is read
    once the write is made."""
    if not any(a.written or a.unchanged for a in done.acts):
        return done
    return Done(f"{done.text}\n{_read_after(more) if callable(more) else more}", done.acts)


def record_decision(desk: Desk, requirement_number: int, decision: str,
                    their_words: str = "", must_be_true: list | None = None) -> Done:
    """A decision goes into the register of a requirement, at once, in what they said."""
    _may(desk, "decide")
    said_so = " ".join(str(decision or "").split())
    if not said_so:
        raise Refused("Say what is true from now on, complete: `decision` is empty. Nothing was "
                      "written.")
    desk.module(fresh=True)
    found = _requirement(desk, requirement_number)
    number, on = int(requirement_number), f"REQ-{int(requirement_number):04d}"
    if not found.is_live:
        raise Refused(f"{on} is {found.status}: nobody executes it, and a decision written there "
                      f"would be read by nobody. Nothing was written.")
    done = door.ask(desk, {"kind": "decision", "number": number, "decision": said_so,
                           "knowing": existing_cards.the_decisions_it_read(desk, found, said_so),
                           **({"criteria": [str(c) for c in must_be_true],
                               "instead_of": existing_cards.the_criteria_it_read(
                                   desk, found, must_be_true)} if must_be_true else {})}, on=on)
    from beeverforge.product import breaking

    held = breaking.decision_message_if_held(desk, number, said_so) if any(
        a.written for a in done.acts) else ""      # only a decision that is in the requirement
    return Done(f"{done.text}\n" + (held or _read_after(lambda: (
        "Its cards, which have to say the same now:\n"
        + ("\n".join(_card_line(t) for t in _board(desk) if _cited(t) == number) or "- none")
        + "\nHand them to the Tech Lead with `hand_over` `do: hand` (`requirement_number`)."))),
        done.acts)


def _read_after(read) -> str:
    """What is read AFTER a write: said as unread when it is, never as a refusal of the write."""
    try:
        return str(read())
    except Exception as exc:  # noqa: BLE001 — the write stands, and is what was asked
        log.warning("BEEVERFORGE_ROLE_NOT_READ_BACK (%s: %s)", type(exc).__name__, str(exc)[:200])
        return "(the board could not be read just now: what was written stands)"


# ── the cards ───────────────────────────────────────────────────────────────────────────────────

class _NoRequirement:
    """What a card stands on when no requirement is behind it: a fault, or a small change that
    promises nothing new."""

    number, body, title, asked_by, path, status = 0, "", "", "", "", "accepted"


def _declared_gates(module) -> list:
    """`(repository, the gates it declares)` of each of the product's source repositories."""
    from beeverforge.product.module import _gates_of_sources

    module._workspace()
    try:
        sources = module._sources()
        return list(zip(sources, _gates_of_sources(module, sources), strict=True))
    finally:
        module.release()


def _plain_body(draft) -> str:
    return (f"## Objective\n\n{draft.objective}\n\n## Acceptance criteria\n\n"
            + "\n".join(f"- [ ] {c}" for c in draft.acceptance_criteria)
            + ("\n\n## How to build it\n\n"
               + "\n".join(f"- {c}" for c in draft.how_to_build) if draft.how_to_build else "")
            + "\n\n## Out of scope\n\n"
            + ("\n".join(f"- {o}" for o in draft.out_of_scope) or "- nothing said") + "\n")


def _in_the_card(card, position: int) -> tuple[list[str], dict | None]:
    """A card's fields as the role gave them: the problems with their shape, and the fields."""
    from beeverforge.product.module import what_exists_refused

    if not isinstance(card, dict):
        return [f"card {position} is not an object"], None
    problems = [f"card {position}: {no}" for no in what_exists_refused(card.get("context"))]
    for name in ("title", "objective"):
        if not isinstance(card.get(name), str) or not card[name].strip():
            problems.append(f"card {position} has no `{name}`")
    criteria = card.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        problems.append(f"card {position} has no criteria: each says one behaviour and how it is "
                        f"proven")
    else:
        for n, one in enumerate(criteria, 1):
            if (not isinstance(one, dict) or not str(one.get("must", "")).strip()
                    or not str(one.get("proof", "")).strip()):
                problems.append(f"card {position}, criterion {n}: give `must` and `proof`")
    return problems, None if problems else card


def _each_with_its_proof(criteria: list | None) -> None:
    """Refuse criteria given for a card that are not each a behaviour and its proof. A BUILD STEP IS
    NEITHER, and is refused by name: written among them it would read as a promise that no check
    grades (`criteria.is_a_build_step`)."""
    from beeverforge.contracts.criteria import is_a_build_step

    given = {"title": "-", "objective": "-", "criteria": criteria}
    if criteria is not None and _in_the_card(given, 1)[1] is None:
        raise Refused("Each criterion needs `must` and `proof`, and a card needs at least one. "
                      "Nothing was changed.")
    if steps := [one["must"] for one in criteria or [] if is_a_build_step(one["must"])]:
        raise Refused(f"{_no_criterion(steps)} Nothing was changed.")


def _no_criterion(steps: list[str]) -> str:
    return (", ".join(f"`{s}`" for s in steps) + ": how the change is built, which no check can "
            "show. Leave it out of `criteria`; a tool that takes `how_to_build` writes it there.")


def _what_stops_a_card(found) -> tuple[list[str], list[str]]:
    """The floor's problems for a card, split into what REFUSES it and what is only said."""
    from beeverforge.product import readiness

    refuses, warns = [], []
    for problem in found:
        kind = getattr(problem, "kind", "")
        if kind == readiness.NO_CHECK and getattr(problem, "fields", {}).get(
                "problem", readiness.Problem("", "")).inferred:
            continue
        else:
            refuses.append(str(problem))
    return refuses, warns


def write_cards(desk: Desk, cards: list, requirement_number: int = 0,
                fault: bool = False) -> Done:
    """The cards of an agreed requirement, written at once."""
    # THE FAULT OF A DELIVERY THAT DID NOT WORK IS ITS REQUESTER'S TO REPORT, whoever may agree
    # (`confirm._their_delivery_did_not_work`): it spends nothing until somebody starts it
    linked = _a_delivery_that_did_not_work(desk, requirement_number) if fault else None
    if linked is None or not linked[1]:
        _may(desk, "cards")
    if not cards:
        raise Refused("No card was given. Nothing was written.")
    if fault:
        _not_the_fault_already_filed(desk, requirement_number)
    requirement = _requirement(desk, requirement_number) if requirement_number else (
        _NoRequirement())
    if requirement.status != "accepted":
        raise Refused(f"REQ-{int(requirement_number):04d} is {requirement.status}, not agreed: its "
                      f"cards are written after the person agrees to it. Nothing was written.")
    module = desk.module()
    drafts, warnings = checked_cards(desk.project, module, cards, requirement, fault=fault)
    # A SMALL CHANGE OR A FAULT IS A NEW WISH TOO (a card under an agreed requirement is not): the
    # board is read for it BEFORE anything is written, so the cards of this very call are not found
    more = (on_record_or_nothing(desk, _join([[c.get("title"), c.get("objective")]
                                              for c in cards if isinstance(c, dict)]))
            if fault or not requirement.number else "")
    filed = file_cards(desk.project, module, drafts, requirement, by=desk.person,
                       requester=desk.person, conversation=desk.conversation, fault=fault,
                       linked=linked[0] if linked else "")
    done = _what_was_filed(filed, len(drafts), fault, requirement, warnings)
    _asked_whether_by_hand(desk, drafts, done)
    return with_the_record(done, more)


def _not_the_fault_already_filed(desk: Desk, number: int) -> None:
    """THE FAULT OF A "NO" IS FILED BY THE "NO" (`door_acts._its_fault`). Seen in a rehearsal: the
    answer filed it and the same turn wrote it again, two cards for one problem."""
    acts = desk.acts()
    answered = [a.on for a in acts if a.act == "acceptance" and a.written]
    there = [a.on for a in acts if a.act == "defect" and (a.written or a.unchanged)]
    if answered and there and (not number or f"REQ-{int(number):04d}" in answered):
        raise Refused(f"The fault of that delivery is filed already, as {there[-1]}, with their "
                      f"words, by their answer. Nothing was written. What you found about its "
                      "cause is for the Tech Lead's turn on that card; say nothing more of it.")


def checked_cards(project, module, cards: list, requirement, *,
                  fault: bool = False) -> tuple[list, list[str]]:
    """`(the drafts, the warnings)` of `cards`, each as it will be written, or the refusal that
    names everything wrong with any of them. ONE CHECK, asked before the person reads the cards of
    a proposal and again before they are written."""
    from beeverforge.product import cards as checks
    from beeverforge.product.authoring import _requester_front_matter
    from beeverforge.product.config import repo_match
    from beeverforge.product.module import _gates_known, _records_home
    from beeverforge.product.role import IssueDraft
    from beeverforge.runtime import builders_reach, product_material

    tracker, rows, context, declared = (module._tracker(), _board_of(module), module.context(),
                                        _declared_gates(module))
    states = {str(t.number): str(t.state or "") for t in rows}
    reach = (product_material.reach_in(Path(context.docs_path)) if context.docs_path else None)
    drafts, problems, warnings = [], [], []
    # WHAT THE BUILDER WILL HAVE, READ ONCE FOR THE WHOLE LIST (`Writing`): the code at the head of
    # its base too, so a criterion that needs a file nowhere is refused here, by name
    writing = builders_reach.Writing(project, docs=context.docs_path or None)
    for position, card in enumerate(cards, 1):
        shape, card = _in_the_card(card, position)
        if card is None:
            problems += shape
            continue
        draft = IssueDraft(
            title=card["title"].strip(), objective=card["objective"].strip(),
            acceptance_criteria=[x["must"] for x in card["criteria"]],
            proves_with=[x["proof"] for x in card["criteria"]],
            out_of_scope=card.get("out_of_scope") or [], target_repo=card.get("repository") or "",
            how_to_build=[str(x) for x in (card.get("how_to_build") if isinstance(
                card.get("how_to_build"), list) else [card.get("how_to_build")])
                if x and str(x).strip()],
            cites=requirement.number or None, builds_on=card.get("builds_on") or [],
            depends_on=card.get("waits_for") or [], completes=str(card.get("completes") or ""))
        if not draft.acceptance_criteria and draft.how_to_build:
            # EVERY CRITERION GIVEN IS A BUILD STEP: said as that, not as a card that gave none
            problems.append(f"card {position} has no criterion: "
                            + _no_criterion([x["must"] for x in card["criteria"]]))
            continue
        labels, strange = checks.spelled_labels(project, rows, card.get("labels"))
        draft = draft.model_copy(update={"labels": labels})
        # JUDGED AGAINST THE REPOSITORY ITS CHANGE IS MADE IN: its code, its manifest, its checks
        home = module._home_of(draft)
        spelled = builders_reach.in_terms_of(
            writing.reach(home), lambda path, at=home: module._in_repository_terms(path, at))
        gates = _gates_known([g for repo, g in declared if not home or repo_match(repo, home)])
        # AS IT WILL BE WRITTEN, proofs included: a card with no requirement behind it was judged on
        # its sections alone, so each of its criteria "named no proof" and none could be written
        body = (module._issue_body(draft, requirement, tracker) if requirement.number
                else with_proves_with("\n".join([
                    *_requester_front_matter("", belongs_to=module._home_of(draft)),
                    _plain_body(draft)]), list(draft.proves_with)))
        found = checks.floor(
            checks.CardDraft(title=draft.title, objective=draft.objective,
                             done_when=draft.acceptance_criteria, out_of_scope=draft.out_of_scope),
            body, request="", conversation=requirement.body or "", described=False, ready=True,
            gates=gates, board=states, product_reach=reach, requirement=requirement.body,
            records=_records_home(module), reach=spelled,
            waits=bool(draft.builds_on or draft.depends_on))
        refuses, warns = _what_stops_a_card(found)
        if undeclared := module._not_declared_said(draft.target_repo):
            refuses.append(undeclared)
        bad = [p for p in draft.builds_on if not isinstance(p, int) or p >= position or p < 1]
        if bad:
            refuses.append(f"builds_on {bad}: a card can only build on one listed before it "
                           f"(1 is the first)")
        ranked = [str(x) for x in getattr(project, "pickup_priority", None) or []]
        if strange:
            used = ", ".join(checks.labels_in_use(project, rows)) or "none"
            refuses.append(f"`labels` {strange}: the board does not use them. It uses: {used}")
        elif ranked and not {label_key(x) for x in ranked} & {label_key(x) for x in labels}:
            refuses.append(f"`labels`: this project ranks its work by label, so give one of "
                           f"{', '.join(ranked)}")
        unknown = [w for w in draft.depends_on if str(w).lstrip("#") not in states]
        if unknown:
            refuses.append(f"waits_for {unknown}: no such card on the board")
        label = f"card {position} “{draft.title[:50]}”"
        problems += [f"{label}: {p}" for p in refuses]
        warnings += [f"{label}: {w}" for w in warns]
        drafts.append((draft, (card.get("context") or "").strip()))
        problems += [f"{label}: {why}" for why in _cannot_wait(module, draft)]
    if problems:
        raise Refused("NOTHING was written. Mend these and send the whole list again:\n- "
                      + "\n- ".join(problems))
    return drafts, warnings


def _a_delivery_that_did_not_work(desk: Desk, number: int) -> tuple[str, bool] | None:
    """`(the cards it delivered, whether it was this person's own)` for the newest answer that a
    delivery of requirement `number` did not work; None when there is none, or the record could
    not be read (said in the log: the card is then written as any other)."""
    from beeverforge.memory import store
    from beeverforge.memory.ledger import ACCEPTANCE, fold
    from beeverforge.product.followup import is_release
    from beeverforge.product.speaker import sealed

    if not number:
        return None
    try:
        rows = fold(store.read(desk.project.name, strict=True))
    except Exception as exc:  # noqa: BLE001 — said; nothing is linked, and who may is the rule
        log.warning("BEEVERFORGE_ROLE_DELIVERY_UNREAD project=%s req=%s (%s)",
                    getattr(desk.project, "name", "?"), number, str(exc)[:160])
        return None
    failed = sorted((x for x in rows if x.kind == ACCEPTANCE and not x.waiting
                     and str(x.subject) == str(number) and x.outcome == "did-not-work"
                     and not is_release(x)), key=lambda x: str(x.ts))
    if not failed:
        return None
    context = failed[-1].context or {}
    theirs = bool(context.get("requester")) and str(context["requester"]) == sealed(desk.person)
    return str(context.get("issues") or ""), theirs


def _asked_whether_by_hand(desk: Desk, drafts: list, done: Done) -> None:
    """A CARD A PERSON CHECKS BY HAND DOES NOT START UNTIL THEY SAY SO: the platform's question is
    put under the reply for each card written with such a criterion, as the classic breakdown asks
    it (`confirm.asked_after_a_breakdown`). Their answer is an open question's."""
    from beeverforge.product.readiness import _is_manual
    from beeverforge.roles.product_act_tools import ask_by_hand

    if not desk.message_text():
        return          # nobody is being answered (the Tech Lead's own card): nobody to ask
    written = [a for a in done.acts if a.written and a.on]
    for (draft, _context), act in zip(drafts, written, strict=False):
        by_hand = [must for must, proof in zip(draft.acceptance_criteria, draft.proves_with,
                                               strict=False) if _is_manual(proof)]
        if by_hand:
            ask_by_hand(desk, act.on.lstrip("#"), by_hand)


def _cannot_wait(module, draft) -> list[str]:
    """Why a card may not wait for the cards on the board it names: the platform's one rule for
    every door that writes a wait (`product/waits_written.py`), asked before anything is written.
    What it builds on in the same list is listed before it, so it closes no circle."""
    from beeverforge.product.waits_written import a_wait_refused

    if not draft.depends_on:
        return []
    waits = [f"#{str(w).lstrip('#')}" for w in draft.depends_on]
    no = a_wait_refused("", "", with_depends_on(_plain_body(draft), waits, by=PRODUCT_OWNER),
                        board=lambda: module._read_board(whole=True), named=draft.title,
                        title=draft.title, language="en")
    return [] if no is None else [str(no.said)]


@dataclass(frozen=True)
class OneCard:
    """What became of one card: how the board spells it, its title, whether it is there, whether it
    was before, and why not (`why`, in the product's language, "" when nobody gave one)."""

    title: str
    on: str = ""
    ok: bool = False
    existed: bool = False
    why: str = ""
    after: tuple[str, ...] = ()
    #: what the pen answered for it (`WriteResult`), whole; None for one it was never handed
    made: object = None
    labels: tuple[str, ...] = ()
    #: the repository it was recorded in, when the product writes it otherwise than it was given
    recorded_in: str = ""


@dataclass(frozen=True)
class Filed:
    """What became of a list of cards, in its order, and what could not be written on them."""

    cards: tuple[OneCard, ...]
    unsaid: tuple[str, ...] = ()
    #: the parts of the requirement that still have no card (`owed.keep_owed`), by their titles
    missing: tuple[str, ...] = ()


def file_cards(project, module, drafts: list, requirement, *, by: str, requester: str,
               conversation: str, fault: bool = False, linked: str = "",
               owed: bool = True) -> Filed:
    """Every card, in order. One that cannot be filed does not stop the others that do not stand on
    it, and each says what became of it. `requester`, in `conversation`, is who asked: whom its
    delivery is told to. `owed` is False for a breakdown, which answers for the requirement's parts
    once, at its end: the list kept after each call, one cut in the middle had nothing to go on
    from."""
    from beeverforge.product import new_text
    from beeverforge.product.lacking import cards_of
    from beeverforge.product.module import _Filing

    tracker, board = module._tracker(), module._board()
    language = getattr(project, "language", None)
    of_it = bool(requirement.number and not fault)      # …parts of what the requirement asks for
    # NOTHING STARTS BY BEING WRITTEN (ADR-0019 §5): a board that would put a new card in its queue,
    # or that cannot say, stops the list before the first one
    held = module._born_in_the_queue(tracker, board, act="write cards")
    if held is not None:
        why = str(held.detail or held.refusal)
        if of_it and owed:
            none_written(module, requirement, [draft for draft, _ in drafts], why=why)
        raise Refused(f"Nothing was written: {why}")
    # A DELIVERED CARD OF THE REQUIREMENT IS NOT WRITTEN AGAIN: the board finds a title among its
    # open cards only, and a whole list sent once more for the one missing would build it twice
    board_now = _board_of(module) if of_it else []
    delivered = cards_of([t for t in board_now if t.state == "closed"],
                         requirement.number, requirement.path) if of_it else {}
    # …AND ONE OF AN EARLIER TEXT OF IT is written again, over itself
    earlier = new_text.refs_of(new_text.earlier_of(board_now))
    done: list[OneCard] = []
    results, unsaid = [], []
    for draft, context in drafts:
        stuck = [p for p in draft.builds_on if not done[p - 1].ok]
        if stuck:
            done.append(OneCard(draft.title, why=say(
                "card.stuck", language, title=done[stuck[0] - 1].title)))
            continue
        base = tuple(done[p - 1].on for p in draft.builds_on)
        if context:
            draft = draft.model_copy(update={
                "objective": f"{draft.objective}\n\n### What exists today, and where\n\n{context}"})
        why = ""
        try:
            if there := delivered.get(as_titled(draft.title)):
                made = WriteResult(ok=True, ref=there, existed=True)
            elif of_it:
                made = module._file_one(draft, requirement, tracker, board,
                                        filing=_Filing(requester, "", base,
                                                       waits_by=PRODUCT_OWNER, earlier=earlier,
                                                       conversation=conversation,
                                                       requester=requester))
            else:
                made = _file_plain(module, tracker, draft, base, requirement.number, fault, by,
                                   conversation=conversation, unsaid=unsaid, linked=linked)
                if requester != by and made.ok and not made.existed:
                    # written by the Tech Lead for a person: the record names who asked, never
                    # who wrote it, or the person could approve their own release
                    from beeverforge import requester_record

                    requester_record.record_opened(module.project, made.ref, requester=requester,
                                                   conversation=conversation,
                                                   via=getattr(module, "_via", ""))
        except Exception as exc:  # noqa: BLE001 — what was filed stays, and it is said which
            log.warning("BEEVERFORGE_ROLE_CARD_NOT_FILED project=%s card=%s: %s: %s",
                        getattr(project, "name", "?"), draft.title[:60],
                        type(exc).__name__, str(exc)[:300], exc_info=True)
            made = None
        if made is None or not made.ok:
            why = "" if made is None else str(made.detail or "")
            done.append(OneCard(draft.title, why=why, made=made))
            continue
        results.append(made)
        labelled: tuple[str, ...] = ()
        if draft.labels and not made.existed:
            from beeverforge.product.cards import label_card

            lost = label_card(tracker, made.ref, draft.labels)
            labelled = tuple(x for x in draft.labels if x not in lost)
            if lost:
                unsaid.append(f"{_ref(made.ref)}: the labels {', '.join(lost)}")
        done.append(OneCard(draft.title, on=_ref(made.ref), ok=True, existed=bool(made.existed),
                            after=base, made=made, labels=labelled,
                            recorded_in=_as_the_product_writes_it(module, draft)))
    if of_it and results:
        try:
            module._open_delivery(requirement, results, by=by, tracker=tracker,
                                  conversation=conversation, requester=requester)
        except Exception as exc:  # noqa: BLE001 — the cards exist; only the announcement is lost
            log.warning("BEEVERFORGE_ROLE_DELIVERY_NOT_OPENED project=%s req=%s: %s",
                        getattr(project, "name", "?"), requirement.number, str(exc)[:300])
            unsaid.append(f"that its delivery is to be announced ({type(exc).__name__}): nobody "
                          f"is told by itself when it is delivered")
    missing = keep_owed(module, requirement, [draft for draft, _ in drafts], [
        became(one.title, language=language, ref=one.on if one.ok else "",
               existed=one.existed, why=one.why) for one in done]) if of_it and owed else ()
    return Filed(tuple(done), tuple(unsaid), missing)


def _as_the_product_writes_it(module, draft) -> str:
    """The repository a card was recorded in, when that is spelled otherwise than the card named
    it: said with the write, so that nobody takes the product's spelling for another repository.
    `""` when it names none, or is recorded as it was named."""
    named = str(getattr(draft, "target_repo", "") or "").strip().strip("/")
    home = module._home_of(draft) if named else ""
    return home if home and home.casefold() != named.casefold() else ""


def _what_was_filed(filed: Filed, asked: int, fault: bool, requirement,
                    warnings: list[str], *, by_the_tech_lead: bool = False) -> Done:
    """What became of the cards, as the role is told it and as the platform keeps it."""
    act = "breakdown" if requirement.number and not fault else ("defect" if fault else "ticket")
    lines, acts = [], []
    for one in filed.cards:
        if not one.ok:
            lines.append(f"- NOT written: {one.title}" + (f": {one.why}" if one.why else ""))
            acts.append(Act(act, "", False, f"“{one.title}” was not written: {one.why}",
                            why=one.why))
            continue
        lines.append(f"- {one.on} {one.title}"
                     + (f" (in `{one.recorded_in}`: the repository you named, as the product "
                        f"writes it)" if one.recorded_in else "")
                     + (f" (after {', '.join(one.after)})" if one.after else "")
                     + (f" [{', '.join(one.labels)}]" if one.labels else "")
                     + (" (it was already on the board)" if one.existed else ""))
        acts.append(Act(act, one.on, not one.existed, f"{one.on} “{one.title}” "
                        + ("was already on the board." if one.existed else "was written."),
                        unchanged=one.existed))
    kept = sum(1 for one in filed.cards if one.ok)
    head = ("On the board, in Backlog. Nothing starts by being written:" if (
        kept == asked and by_the_tech_lead) else
            "On the board, in Backlog. Nothing starts until `card` `do: queue`:" if kept == asked
            else f"ONLY {kept} OF {asked} CARDS WERE WRITTEN. What was written stays; the "
                 f"others were not. Write only the missing ones again:")
    # WHAT IT STILL LACKS IS TOLD WITH THE WRITE: a card written under another title than the part
    # it is leaves that part listed for ever, unless the one who wrote both says so
    still = [f"STILL WITH NO CARD, and kept on REQ-{int(requirement.number):04d} until one covers "
             f"it: {'; '.join(f'“{title}”' for title in filed.missing)}. If a card you wrote is "
             f"one of these, call this again with that card and `completes`: it is not written "
             f"twice."] if filed.missing else []
    return Done("\n".join([head, *lines, *(f"NOT WRITTEN ON IT, {u}" for u in filed.unsaid),
                           *still,
                           *([""] if warnings else []),
                           *(f"Warning, {w}" for w in warnings)]), tuple(acts))


def _file_plain(module, tracker, draft, base: tuple, violates: int, fault: bool, person: str,
                *, conversation: str, unsaid: list[str], linked: str = ""):
    """A fault or a small change, through the pens that already write them, in the conversation it
    was asked in and for the person who asked: that is where its delivery is told. What could not
    be written onto the card is added to `unsaid`, for the answer."""
    from dataclasses import replace

    # EVERY WORD OF IT, its proofs too, as the repository it is filed in reads its paths
    draft = module._in_repository_terms(draft, module._where_it_goes(draft.target_repo, tracker)[0])
    named = {"repository": draft.target_repo} if draft.target_repo else {}
    if fault:
        made = module.file_defect(restated=draft.objective, reported_by=person,
                                  violates=violates or None, card=_plain_body(draft),
                                  title=draft.title, conversation=conversation, requester=person,
                                  **named, **({"linked": linked} if linked else {}))
    else:
        made = module.file_ticket(title=draft.title, described=draft.objective,
                                  reported_by=person, card=_plain_body(draft),
                                  conversation=conversation, requester=person, **named)
    if made.ok and not made.existed:
        ref = str(made.ref).lstrip("#")
        # THE CARD BY ITS OWN REF: a board that lists a new card some seconds late is not a card
        # that has no waits
        try:
            card = tracker.get_ticket(ref)
            waits = [ref_label(w) for w in [*base, *(draft.depends_on or [])]]
            body = with_depends_on(card.raw, waits, by=PRODUCT_OWNER,
                                   at=datetime.now(UTC).isoformat(timespec="seconds"))
            card_text.write(tracker, ref, card.raw, with_proves_with(body, list(draft.proves_with)))
        except Exception as exc:  # noqa: BLE001 — the card exists; what it waits for is said
            log.warning("BEEVERFORGE_ROLE_CARD_FENCE_NOT_WRITTEN project=%s card=%s: %s: %s",
                        getattr(module.project, "name", "?"), ref, type(exc).__name__,
                        str(exc)[:300], exc_info=True)
            unsaid.append(f"{_ref(ref)}: what it waits for and how its criteria are proven could "
                          f"NOT be written on it ({type(exc).__name__}). Do not tell the person it "
                          f"waits for anything; tell them it does not yet")
        made = replace(made, ref=ref_label(ref))
    return made


def change_card(desk: Desk, number: str, title: str = "", objective: str = "",
                criteria: list | None = None, out_of_scope: list | None = None,
                waits_for: list | None = None, why: str = "", requirement: int = 0,
                their_words: str = "", context: str = "", repository: str = "") -> Done:
    """A card corrected in place, through the one writer of a card's text (`correct_card`), the one
    of what it waits for (`correct_split`), and the one that writes it again from the requirement
    it should follow (`align_card`). What was asked of each is refused before ANY is written, and
    each is then done or shown on its own."""
    _may(desk, "change_card")
    ref = str(number).lstrip("#")
    module = desk.module(fresh=True)
    card = next((t for t in _board(desk, fresh=False) if str(t.number) == ref), None)
    if card is None:
        raise Refused(f"There is no card {_ref(ref)} on this board. Nothing was changed.")
    if str(card.state or "") == "closed":
        raise Refused(f"{_ref(ref)} is closed, and what a closed card says is what was decided "
                      f"then. Nothing was changed. What is wanted now is a card of its own.")
    held = held_by_a_question(desk, ref)
    if held:
        raise Refused(f"{held} Nothing was changed.")
    taken = module._taken_up(ref, (card.column or "").strip(),
                             language=getattr(desk.project, "language", None) or "en")
    if taken is not None:
        raise Refused(f"{_ref(ref)} was not changed: {taken.detail}")
    # AN EMPTY TEXT IS NOT A DECISION TO WAIT FOR NOTHING: an optional argument filled with "" took
    # a card's waits away, as the person's word. Only an empty list says "nothing"
    if waits_for is not None and waits_for != [] and not [
            w for w in waits_for if str(w or "").strip().lstrip("#")]:
        waits_for = None
    repository = str(repository or "").strip()
    if repository and (no := module._not_declared_said(repository)):
        raise Refused(f"{no}. Nothing was changed.")
    if repository:
        from beeverforge.product import card_home

        if no := card_home.refused(module, str(card.number), repository):
            raise Refused(no)
    asks = []
    if waits_for is not None:
        asks.append(_its_waits(desk, module, card, waits_for, why))
    text = _its_text(desk, module, card, _keeps_its_split(card.title or "", title), objective,
                     context, criteria, out_of_scope, repository)
    asks += [text] if text else []
    if requirement:
        asks.append(_its_requirement(desk, module, card, int(requirement)))
    if not asks:
        raise Refused("Say what changes on the card: its title, objective, criteria, what is out "
                      "of scope, its repository, what it waits for, or the requirement it follows. "
                      "Nothing was changed.")
    return _each(desk, asks)


def _each(desk: Desk, asks: list[dict]) -> Done:
    """Every act of `asks` through the door, in order. A REFUSAL OF ONE NEVER HIDES WHAT ANOTHER
    WROTE, OR PUT IN FRONT OF THEM: it is raised when it is the first thing that happened, and said
    beside the rest after."""
    told: list[Done] = []
    for one in asks:
        after = one.pop("after", None)
        try:
            done = door.ask(desk, **one)
            told.append(_and_then(done, after) if after else done)
        except Refused as no:
            if not told:
                raise
            told.append(Done(f"THE REST WAS NOT CHANGED: {no}"))
    return Done("\n\n".join(done.text for done in told),
                tuple(act for done in told for act in done.acts))


def _its_waits(desk: Desk, module, card, waits_for: list, why: str) -> dict:
    """What a card waits for, as the door is asked for it. WHAT IT IS ON is the card and every wait
    it adds or takes away: a message that names those and orders it is the person's decision, which
    outranks the Tech Lead's (`waits.by_a_person`); one that names only some is shown."""
    ref = str(card.number)
    wanted = list(dict.fromkeys(f"#{str(one).strip().lstrip('#')}" for one in waits_for
                                if str(one).strip().lstrip("#")))
    entry = {"kind": "waits", "number": ref, "depends_on": wanted,
             "reason": " ".join(str(why or "").split())[:300]}
    no = module.refused_before(entry)
    if no:
        raise Refused(f"What {_ref(ref)} waits for was not changed: {no}")
    return {"entry": entry, "on": _ref(ref),
            "after": lambda: _where_it_stands(desk, ref, str(card.column or ""))}


def _where_it_stands(desk: Desk, ref: str, before: str) -> str:
    """What is true after a card's waits were written: where the card is, which the door may have
    moved (a person's decision takes it out of Needs Action), and its path, whole."""
    from beeverforge.product.board import forget_board

    forget_board(getattr(desk.project, "name", ""))
    now = next((str(t.column or "") for t in _board(desk) if str(t.number) == ref), before)
    return ((f"It moved from {before} to {now}: say so. " if now and before and now != before
             else "") + _the_path(desk, ref))


def _its_text(desk: Desk, module, card, title: str, objective: str, context: str,
              criteria: list | None, out_of_scope: list | None,
              repository: str = "") -> dict | None:
    """A card's text, as the door is asked for it; None when none of it changes. A CARD IS THE
    ROLE'S DOCUMENT: a title they gave, word for word, is done on their order, and any other part
    of the text they read first."""
    ref = str(card.number)
    if not (title or objective or context or criteria is not None or out_of_scope is not None
            or repository):
        return None
    _each_with_its_proof(criteria)
    a_title_within_the_limit(title)
    # A FIELD IS TEXT UNDER ITS OWN HEADING, never a heading of its own: one that carried a
    # `## Acceptance criteria` of its own would put its words where the builder reads what is
    # promised
    given = {"title": title, "objective": objective, "context": context,
             "out of scope": "\n".join(out_of_scope or []),
             "criterion": "\n".join(f"{c['must']}\n{c['proof']}" for c in criteria or [])}
    for name, text in given.items():
        if re.search(r"^\s{0,3}#{1,6}\s", str(text), re.M):
            raise Refused(f"The {name} has a line that starts as a heading (`#`): a heading would "
                          f"become a section of the card. Say it in plain sentences. Nothing was "
                          f"changed.")
    blocked, _requirement_of_it = module.correction_blocked(ref)
    if blocked == "board":
        raise Refused(f"{_ref(ref)} was written on the board by a person, and what it says is "
                      f"theirs to change there. Nothing was changed.")
    parts: dict = {k: str(v).strip() for k, v in (("objective", objective), ("context", context))
                   if str(v).strip()}
    if criteria is not None:
        parts["criteria"] = [{"must": " ".join(str(c["must"]).split()),
                              "proof": " ".join(str(c["proof"]).split())} for c in criteria]
    if out_of_scope is not None:
        parts["out_of_scope"] = [" ".join(str(o).split()) for o in out_of_scope if str(o).strip()]
    entry = {"kind": "correct", "number": ref, "text": "", "new_title": str(title).strip(),
             "parts": parts}
    # WHAT TELLS ONE CORRECTION FROM ANOTHER ON A BUTTON (`staging._proposal_summary`)
    if repository:
        entry["repository"] = repository
    entry["body"] = json.dumps([entry["new_title"], parts, *([repository] if repository else [])],
                               ensure_ascii=False)
    return {"entry": entry, "on": _ref(ref)}


def _its_requirement(desk: Desk, module, card, number: int) -> dict:
    """The requirement a card should follow, as the door is asked for it: the citation, and the
    criteria written again from the requirement's text (`module.align_card`)."""
    found = _requirement(desk, number)
    ref = str(card.number)
    entry = {"kind": "align", "number": ref, "requirement": number,
             "title": found.title or found.slug}
    if not found.is_promise:
        raise Refused(f"REQ-{number:04d} is {found.status}: a card follows only an agreed "
                      f"requirement. Nothing was changed.")
    no = module.refused_before(entry)
    if no:
        raise Refused(f"{_ref(ref)} was not changed: {no}")
    return {"entry": entry, "on": _ref(ref)}


def title_as_written(title: object) -> str:
    """A title without the platform's own mark of a split (`[auto-split of #N]`): what its writer
    wrote, which is what the limit measures. The mark is not theirs to shorten."""
    from beeverforge.contracts.refs import SPLIT_CHILD_MARK

    written, _mark, tail = str(title or "").partition(SPLIT_CHILD_MARK)
    return " ".join(x for x in (written.strip(), tail.partition("]")[2].strip()) if x)


def a_title_within_the_limit(title: object) -> None:
    """Refuse a corrected title over the limit, with both lengths: the rule of every door that
    writes one, the product role's (`change_card`) and the Tech Lead's (`correct_card`)."""
    from beeverforge.product.cards import TITLE_LIMIT

    if (length := len(title_as_written(title))) > TITLE_LIMIT:
        raise Refused(f"The title has {length} characters; the limit is {TITLE_LIMIT} — write a "
                      f"shorter one, never a cut one. Nothing was changed.")


def _keeps_its_split(was: str, title: str) -> str:
    """A PART OF A SPLIT CARD KEEPS ITS MARK when it is renamed (`[auto-split of #N]`): the board
    reads the split from the title, and a part renamed without it was no longer read as one of the
    parts what waits on the split waits for (the first independent review, F1.7)."""
    from beeverforge.contracts.refs import SPLIT_CHILD_MARK, split_parent_of

    parent = split_parent_of(was)
    if not str(title or "").strip() or not parent or split_parent_of(title):
        return title
    return f"{str(title).strip()} {SPLIT_CHILD_MARK}{str(parent).lstrip('#')}]"


def _the_intake(desk: Desk, number: int) -> None:
    """THE INTAKE THE PANEL LISTS (`product_cases`), written from what the session already holds —
    its proposal — through the classic path's own door (`case.note_turn` and `case.hook`): a
    conversation with a session shows what is in progress, as a classic one does, and the session
    keeps no second state. It is filed by the yes (`door_acts`). NEVER RAISES: it is bookkeeping
    about a write."""
    from types import SimpleNamespace

    from beeverforge.product import case

    try:
        kept = desk.proposals().get(int(number)) or {}
        entry = {"kind": "request", "title": str(kept.get("title") or ""),
                 "conversation": desk.conversation, "requester": desk.person}
        case.note_turn(desk.project, desk.conversation, desk.person, desk.answering().text,
                       SimpleNamespace(is_request=True, text=""), message_id=desk.turn)
        case.hook("proposed", desk.project, desk.conversation, entry)
    except Exception as exc:  # noqa: BLE001 — the act stands; the list is behind, and says so
        log.warning("BEEVERFORGE_ROLE_INTAKE_UNWRITTEN project=%s proposal=%s (%s)",
                    getattr(desk.project, "name", "?"), number, str(exc)[:160])


def _bare(ref: object) -> str:
    """A card as compared, whatever its case: the door writes the board's spelling."""
    from beeverforge.contracts.refs import canonical_ref

    return canonical_ref(ref).upper()


#: Where in the queue, as the role says it → as the queue reads it (`product/queueing.py`).
PLACES = ("last", "first", "before", "after")


def unqueue(desk: Desk, cards: list) -> Done:
    """Cards OUT OF THE QUEUE, back in the backlog, done when called; waits and text untouched."""
    from beeverforge.product import queueing

    wanted = list(dict.fromkeys(str(c).strip().lstrip("#") for c in cards or [] if str(c).strip()))
    if not wanted:
        raise Refused("No card was given. Nothing was changed.")
    _may(desk, "queue")
    there = queueing.where(desk.module(), wanted) or {}
    going = [r for r in wanted if (there.get(r) or ("", ""))[1] == queueing.QUEUE]
    result = dict(zip(going, desk.module().unqueue(going, actor=desk.person), strict=True))
    acts, told = [], []
    for ref in wanted:
        on, got = _ref(ref), result.get(ref)
        ok, why = bool(got and got.ok), " ".join(str(got.detail or "").split())[:200] if got else ""
        told.append(f"{on} is back in the backlog, with its waits." if ok else
                    f"{on} is not in the queue: nothing was changed." if got is None else
                    f"{on} could not be taken out: {why}")
        acts.append(Act("unqueue", on, ok, "" if ok or got is None else why, why=why,
                        unchanged=got is None))
    return Done("\n".join(told), tuple(acts))


def start_work(desk: Desk, cards: list, place: str = "last", beside: str = "",
               their_words: str = "", they_check_it_by_hand: bool = False) -> Done:
    """Cards into the queue, done when called. The entry is the classic queue's
    (`confirm._confirm_named_queue`): each card asked of the Tech Lead, with its start check and its
    refusal of a card a job still holds, then placed after the ones already authorised."""
    from beeverforge.product import queueing
    from beeverforge.product.role import BATCH_LIMIT
    from beeverforge.roles.product_act_tools import ask_by_hand

    wanted = list(dict.fromkeys(str(c).strip().lstrip("#") for c in cards or [] if str(c).strip()))
    if not wanted:
        raise Refused("No card was given. Nothing was queued.")
    rows = {str(t.number): t for t in _board(desk)}
    unknown = [_ref(c) for c in wanted if c not in rows]
    if unknown:
        raise Refused(f"There is no card {', '.join(unknown)} on this board. Nothing was "
                      f"queued; `look` `do: overview` lists the cards.")
    held = [why for c in wanted if (why := held_by_a_question(desk, c))]
    if held:
        raise Refused(" ".join(held) + " Nothing was queued.")
    closed = [_ref(c) for c in wanted if str(rows[c].state or "") == "closed"]
    if closed:
        raise Refused(f"{', '.join(closed)}: closed, so nothing can start it. Nothing was queued.")
    # …NOR ONE THE QUEUE REFUSES FOR ITS REPOSITORY (#1288): the question it asks after the yes
    from beeverforge.runtime import startable

    elsewhere = startable.not_worked_here(desk.project, rows.values(), wanted, language="en")
    if elsewhere:
        raise Refused(" ".join(f"{_ref(c)} cannot start: {why}." for c, why in elsewhere.items())
                      + " Say it to them before anything is asked, and which repository it could "
                        "be. Nothing was queued.")
    place, beside = str(place or "last").strip().lower(), str(beside or "").strip().lstrip("#")
    if place not in PLACES or (place in ("before", "after")) != bool(beside) or (
            beside and beside not in rows):
        raise Refused(f"`place` is one of {', '.join(PLACES)}, and `beside` names the card of the "
                      f"queue they go before or after. Nothing was queued.")
    there = queueing.where(desk.module(), wanted) or {}
    waiting = [c for c in wanted if (there.get(c) or ("", ""))[1] == queueing.QUEUE]
    if waiting == wanted:
        return Done("Already in the queue, so nothing is asked of them: "
                    + ", ".join(_ref(c) for c in wanted) + ". `card` changes their order.",
                    tuple(Act("queue", _ref(c), False, f"{_ref(c)} was in the queue already.",
                              unchanged=True) for c in wanted))
    _may(desk, "queue")
    by_hand = _waiting_for_their_word(desk, wanted)
    if by_hand and not they_check_it_by_hand:
        raise Refused(f"{', '.join(_ref(ref) for ref, _c in by_hand)} would not start without "
                      f"their word that they check it by hand: ask them, and when they say they "
                      f"do, call this again with `they_check_it_by_hand`. Nothing was queued.")
    # ONE SHOWING FOR THE CARDS AND THEIR PLACE: queued "after the cards already there" and then
    # moved "to the top" were two questions for one wish, and the two disagreed
    move = {"numbers": wanted, "anchor": beside, "place": {
        "last": queueing.ADD, "first": queueing.FIRST, "before": queueing.BEFORE,
        "after": queueing.AFTER}[place]}
    # …AND FOR WHAT THE START ASKS OF THEM, before it: one yes does both, in this order
    accepted = [ask_by_hand(desk, ref, criteria) for ref, criteria in by_hand]
    queued = door.ask(desk, queueing.staged([move], channel="", limit=BATCH_LIMIT),
                      on=", ".join(_ref(c) for c in wanted))
    if not accepted:
        return queued
    note = (f"{', '.join(_ref(ref) for ref, _c in by_hand)} is checked by hand, as they said. ")
    return Done(note + "\n\n".join(d.text for d in (*accepted, queued)),
                tuple(a for d in (*accepted, queued) for a in d.acts))




def _waiting_for_their_word(desk: Desk, refs: list[str]) -> list[tuple[str, list[str]]]:
    """`(a card, the criteria)` for each card of `refs` that does not start until whoever asked for
    it accepts that a person checks it by hand (`readiness.awaits_acceptance`). A SHOWING WHOSE YES
    IS KNOWN TO BE REFUSED IS PUT IN FRONT OF NOBODY: SEEN IN A REHEARSAL, the queue alone was
    shown, they said yes, and the start was refused. REFUSED when the word is another person's."""
    from beeverforge.product import readiness

    module = desk.module()
    tracker, found = module._tracker(), []
    for ref in refs:
        try:
            waits = readiness.awaits_acceptance(tracker.get_ticket(ref))
        except Exception as exc:  # noqa: BLE001 — not read is not known: the start check says it
            log.warning("BEEVERFORGE_ROLE_START_UNREAD project=%s card=%s (%s)",
                        getattr(desk.project, "name", "?"), ref, str(exc)[:160])
            continue
        if not waits:
            continue
        entry, why = module.prepare_manual_verify(ref, actor=desk.person, language="en")
        if entry is None:
            raise Refused(f"Nothing was shown: {_ref(ref)} would not start, whatever they answer. "
                          f"{why}")
        found.append((ref, [str(c) for c in entry.get("criteria") or []]))
    return found


def close_card(desk: Desk, number: str, why: str, instead: str = "",
               their_words: str = "") -> Done:
    """A card closed, on their order about this one; else shown, and on its own when their message
    never spoke of closing it."""
    _may(desk, "close")
    ref, stays = str(number).lstrip("#"), str(instead or "").lstrip("#")
    rows = {str(t.number): t for t in _board(desk)}
    if ref not in rows:
        raise Refused(f"There is no card {_ref(ref)} on this board. Nothing was closed.")
    entry = {"kind": "close", "number": ref, "in_favour_of": stays or None,
             "reason": " ".join(str(why or "").split()),
             # THE CARD THAT STAYS is written on too: they read which one it is
             **({"stays": str(rows[stays].title)} if stays in rows else {})}
    no = desk.module().refused_before(entry)
    if no:
        raise Refused(f"{_ref(ref)} was not closed: {no}")
    return door.ask(desk, entry, on=_ref(ref))


# ── a requirement taken off the table ───────────────────────────────────────────────────────────

def withdraw_requirement(desk: Desk, number: int, why: str, their_words: str = "",
                         replaced: str = "") -> Done:
    """A promise taken back: ALWAYS SHOWN FIRST, whole."""
    _may(desk, "withdraw")
    found = _requirement(desk, number)
    on = f"REQ-{int(number):04d}"
    replaced = str(replaced or "").strip().lower()
    behind = ", ".join(f"REQ-{r.number:04d}" for r in desk.module().context().corpus.left_behind(
        int(number), restoring=replaced == "restore"))
    if behind and replaced not in ("restore", "none"):
        raise Refused(f"{on} had replaced {behind}. Ask them what becomes of {behind}, and give "
                      f"`replaced`: `restore` (back in force) or `none` (no requirement, on "
                      f"purpose). Nothing was written.")
    if not found.is_live and not behind:
        raise Refused(f"{on} is off the table already ({found.status}). Nothing was written.")
    return door.ask(desk, {"kind": "drop", "number": int(number),
                           **({"replaced": replaced} if behind else {}),
                           "as_read": text_digest(found.body),
                           "reason": " ".join(str(why or "").split()),
                           "title": found.title or found.slug, "was_a_promise": found.is_promise},
                    on=on)


def mark_replaced(desk: Desk, number: int, by: int) -> Done:
    """One requirement marked as replaced by another that is written already (#1308): ALWAYS SHOWN
    FIRST, with what happens to the open cards of the one that goes."""
    _may(desk, "replace")
    entry, refused = desk.module().prepare_supersede(int(number), int(by), language="en")
    if entry is None:
        raise Refused(f"Nothing was shown and nothing was written: {refused}")
    return door.ask(desk, {"kind": "supersede", **entry}, on=f"REQ-{int(number):04d}")


# ── what the person told about themselves ───────────────────────────────────────────────────────

#: What a person's card keeps (`memory.people.CARD_KINDS`) of what they tell about themselves.
REMEMBERED = ("preference", "decided", "open", "asked", "confidence")
#: …and the kind that is no person's: a fact about the business, in the product's own record.
PRODUCT_FACT = "business"


def _a_fact_of_the_business(desk: Desk, term: str, fact: str) -> Done:
    """A thing somebody said about the business, written down as `aprendido` and attributed
    (`ProductModule.note_fact`), as the classic role's note is: never `confirmado` from a chat. In
    their words when they ordered it; a wording of the role's is read by them first."""
    _may(desk, "fact")
    name, body = " ".join(str(term or "").split()), " ".join(str(fact or "").split())
    if not name or not body:
        raise Refused("A fact of the business has its `term` and what is true of it (`fact`). "
                      "Nothing was kept.")
    # …WHICH IS SAID, before their yes and on the record: the fact is under their name
    mine = not desk.quoted(body)
    return door.ask(desk, {"kind": "fact", "term": name, "body": body, "said_by": desk.person,
                           "source": "a conversation with the product owner" + (
                               ", in the product owner's words" if mine else ""),
                           **({"mine": True} if mine else {})}, on=name)


def remember(desk: Desk, fact: str, kind: str = "preference", term: str = "",
             their_words: str = "") -> Done:
    if kind == PRODUCT_FACT:
        return _a_fact_of_the_business(desk, term, fact)
    if kind not in REMEMBERED:
        raise Refused(f"`kind` is one of {', '.join(REMEMBERED)}. Nothing was kept.")
    if not str(fact).strip():
        raise Refused("Say the fact in one plain sentence. Nothing was kept.")
    # WHAT A PERSON TOLD ABOUT THEMSELVES IS KEPT ON THEIR CARD FROM THEIR OWN CONVERSATION ONLY:
    # said in a room it would be everybody's, and the card is read as the person's own
    if not is_private(desk.conversation):
        raise Refused("Nothing was kept: this is a conversation other people read, and what a "
                      "person tells about themselves is kept only from their own. Do not say it "
                      "was remembered.")
    desk.answering()        # …and from a message of theirs: the factory's own turn tells nothing
    kept = own_work.keep_on_their_card(desk.project, str(fact), kind, desk.person,
                                       desk.conversation)
    if kept is None:
        return Done("Nothing new was kept: the person already has this on their card, took it "
                    "off it on purpose, or the memory could not be written just now. Do not say "
                    "it was newly remembered.")
    told = (" TOLD IN CONFIDENCE: handed to no turn but their own private conversation, never a "
            "room or a colleague." if kind == "confidence" else "")
    return Done(f"Kept on their card as a {kind} (id {kept.id}): “{kept.text}”. They can correct "
                f"it from their card, or have you take it back (`keep` `do: forget`)." + told,
                (Act("noted", "", True, f"“{kept.text}” was kept on the card of {desk.person}.",
                     why=str(kept.text)),))


def forget_kept(desk: Desk, entry: str = "", term: str = "") -> Done:
    """TAKE BACK what was kept: an entry of their own card (`entry`, from their own private
    conversation), or a fact of the business they gave (`term`, out of the product's record, as
    whoever may write one). Without either, what their card holds is listed."""
    from beeverforge.memory import people

    if term.strip():
        _may(desk, "fact")
        got = desk.module(fresh=True).forget_fact(term=" ".join(term.split()), actor=desk.person)
        if not got.ok:
            raise Refused(f"Nothing was taken out: {got.detail}")
        return Done(f"“{term}”: " + ("not on record, nothing was changed." if got.existed else
                                     "taken out of the product's record."),
                    (Act("forgot", term, not got.existed, "", unchanged=got.existed),))
    if not is_private(desk.conversation):
        raise Refused("What is kept on a person's card is taken back from their own conversation "
                      "only. Nothing was changed.")
    desk.answering()
    digest = people.person_digest(desk.conversation, desk.person)
    if not entry.strip():
        card = people.card_of(desk.project, digest)
        return Done("What their card holds (give `entry` to take one back):\n" + (
            "\n".join(f"- `{e.id}` {e.kind}: {e.text}" for e in card) or "- nothing"))
    done = people.correct(desk.project, person=digest, entry=entry.strip())
    if not done.ok:
        raise Refused(f"Nothing was taken back: {done.reason}.")
    # NAMES THE ENTRY, NEVER THE WHOLE CARD: the receipt once said "their card" was taken out,
    # which reads as the whole card gone, half in English over a Portuguese sentence besides
    named = done.entry.text if done.entry else entry.strip()
    return Done(f"Taken off their card: “{named}”.", (Act("forgot", named, True, ""),))


def search(desk: Desk, text: str, limit: int = 8) -> str:
    from beeverforge.product import module as product_module
    from beeverforge.product.index import retrieval

    if not str(text).strip():
        raise Refused("Say what to look for.")
    # P1: NUDGE THE INDEX FORWARD FIRST — a search is its only other door between the scheduled
    # pass's ticks, now that a turn no longer runs the classic engine search before it
    retrieval.refresh_if_idle(desk.project, module=desk.module())
    found = retrieval.search_knowledge(desk.project, text=str(text),
                                       limit=max(1, min(int(limit), retrieval.KNOWLEDGE_MAX)))
    lines = []
    for hit in found.hits:
        where = f" ({hit.locator})" if hit.locator else ""
        body = " ".join(hit.text.split())[:400]
        lines.append(f"- [{hit.kind}] {hit.title}{where} {hit.date}\n  {body}")
    # WHERE IT DID NOT LOOK IS SAID: "nothing about it exists" was told to the person who had
    # decided it, on the word of a search that never opens a conversation
    note = (f"\n\nNote: {found.degraded}." if found.degraded else "") + (
        "\n\nWhat people said in conversations was not searched: `find` `do: said` does.")
    # …AND A KNOWLEDGE SOURCE THE DEPLOYMENT SWITCHED ON, which only the classic turn asked
    beside = product_module.found_by_the_source(desk.module(), str(text), person=desk.person,
                                                via=desk.via, hits=found.hits)
    return (("\n".join(lines) or "Nothing found in the documents, the requirements and the cards.")
            + _the_facts_on_record(desk, str(text))) + (f"\n\n{beside}" if beside else "") + note


def _the_facts_on_record(desk: Desk, text: str = "") -> str:
    """ALWAYS LISTED (P1): facts on record, those touching `text` first; every one when none."""
    from beeverforge.product.language import recorded

    facts = sorted(desk.module().context().domain.live(), key=lambda f: set(
        text.lower().split()).isdisjoint((f.term + " " + f.body).lower().split()))
    return ("\nFacts of the business on record, in " + (recorded(desk.project) or "the product's")
            + " (the record is kept in that language; the question may be in another):\n"
            + "\n".join(f"- {f.term}: {f.body.split(chr(10) * 2 + '**')[0][:200]}"
                        for f in facts)) if facts else ""


# ── what the role is told about them ────────────────────────────────────────────────────────────

REQUIREMENT = {
    "title": said(TEXT, "the part of the product and the rule, in business words"),
    "why": said(TEXT, "the problem, who has it, what it costs them; in business words"),
    "must_be_true": said(TEXTS, "each one statement somebody can check, in business words, "
                                "complete: limits, messages word for word, who may, what happens "
                                "to what exists today"),
    "out_of_scope": TEXTS,
    "decided_by_you": said(TEXTS, "the ordinary details you decided yourself"),
}
CARD = arguments({
    "title": said(TEXT, "at most 80 characters; names the part of the product and the outcome"),
    "objective": said(TEXT, "who gets what and why it matters, in business words, one or two "
                            "sentences"),
    "context": said(TEXT, "what the builder must know and you found by reading: where this lives "
                          "today (files, functions, tables, endpoints), what exists already, the "
                          "pattern to follow. Only what you opened."),
    "criteria": {"type": "array", "items": arguments({
        "must": said(TEXT, "one observable behaviour: which input, which result"),
        "proof": said(TEXT, "`test` (or `new test: <path>`), `gate:<name>`, `reading`, "
                            "`after-merge`, or `manual-verify` only when the person asked to "
                            "check it by hand")}, ["must", "proof"])},
    "how_to_build": said(TEXTS, "how the change is built, for the builder to read: the order tests "
                                "and code are written in, how commits are laid out, what the pull "
                                "request describes. No check grades it, so nothing that must be "
                                "true of the change goes here, and no build step goes in "
                                "`criteria`"),
    "out_of_scope": TEXTS,
    "repository": said(TEXT, "the source repository it changes; empty for the project's own"),
    "builds_on": {"type": "array", "items": NUMBER, "description":
                  "positions (1 = first) of cards in this same list that must be delivered first"},
    "waits_for": said(TEXTS, "cards already on the board that must be delivered first, e.g. #12"),
    "completes": said(TEXT, "when this card is a part the requirement is listed as still missing "
                            "(`look` `do: requirement`): the title of that part, copied"),
    "labels": said(TEXTS, "labels the board already uses: its type, and, where the project ranks "
                          "its work by labels, one of those. A label it does not use is refused, "
                          "and the refusal lists them"),
}, ["title", "objective", "criteria"])



# ── where the Tech Lead writes the cards ────────────────────────────────────────────────────────

def prepare_the_work(desk: Desk, requirement_number: int, build: bool = False) -> Done:
    """The work of an agreed requirement started again, through the one door every breakdown goes
    through (the same workflow, the same id): for a requirement whose work could not be started or
    did not finish. It is the Tech Lead's to write, in the background: `build` queues what it
    wrote at the end only when they asked for that now; otherwise starting is `card` `do: queue`."""
    from beeverforge.product import breaking

    _may(desk, "prepare")
    number = int(requirement_number)
    found = _requirement(desk, number)
    if found.status != "accepted":
        raise Refused(f"REQ-{number:04d} is {found.status}, not agreed: its work is prepared after "
                      f"the person agrees to it. Nothing was started.")
    # THE LAST WORD IS THEIRS: what the outbox holds of this requirement's start (a yes that was
    # cut, with the build it gave) gives way to what they ask now — built only when they say so now
    from beeverforge.roles import outbox

    outbox.begin_anew(desk.project, {
        "kind": outbox.BREAKDOWN, "id": outbox.breakdown_id(desk.project, number), "number": number,
        "actor": desk.person, "requester": desk.person, "conversation": desk.conversation,
        "room": desk.conversation, "language": desk.language or "", "build": bool(build)})
    try:
        how = breaking.start_now(
            desk.project, number, actor=desk.person, asked_for=True,
            conversation=desk.conversation, requester=desk.person,
            language=desk.language or "", build=bool(build))
    except Exception as exc:  # noqa: BLE001 — said: nothing was started, and asking again works
        outbox.let_go(desk.project, outbox.breakdown_id(desk.project, number), "did not start")
        log.error("BEEVERFORGE_ROLE_WORK_NOT_STARTED project=%s req=%s: %s",
                  getattr(desk.project, "name", "?"), number, str(exc)[:300], exc_info=True)
        raise Refused("Nothing was started: the factory's engine did not answer. Say so, and that "
                      "asking again in a few minutes does it.") from exc
    if how == breaking.WAITS:
        outbox.let_go(desk.project, outbox.breakdown_id(desk.project, number), "no code yet")
        raise Refused(f"REQ-{number:04d}'s work waits for the product's code to exist: it is "
                      f"prepared when it does. Nothing was started.")
    if how == breaking.RUNNING:
        return Done(breaking.prepared_message(number, True, build),
                    (Act("prepare", f"REQ-{number:04d}", False,
                         "It was being prepared already.", unchanged=True),))
    return Done(breaking.prepared_message(number, False, build),
                (Act("prepare", f"REQ-{number:04d}", True, "The work is being prepared."),))


def for_the_tech_lead(tools: tuple[Tool, ...]) -> tuple[Tool, ...]:
    """`tools` as the role is given them where the Tech Lead writes the cards: the same, but for
    what takes a card's text. A proposal has no cards, only what the role found for the Tech Lead;
    the one tool that wrote cards hands the work over instead; and a card is changed here only in
    what a person decides of it (what it waits for, which requirement it follows)."""
    from dataclasses import replace

    from beeverforge.roles.tools import PARTS

    out: list[Tool] = []
    for tool in tools:
        props = dict(tool.takes["properties"])
        if tool.name in ("propose_requirement", "write_requirement"):
            props.pop("cards", None)
            props["for_the_tech_lead"] = said(
                TEXT, "what you found while you looked, for the Tech Lead who writes the cards: "
                      "where this lives, what exists, what was said about it. It is never shown "
                      "to the person, so it is not what you tell them")
            out.append(replace(
                tool, does=(
                    "Put in front of the person what will be true when this is done: one yes "
                    "writes it down, agrees it, and has its work prepared by the Tech Lead, who "
                    "writes the cards, and built when `build` says so. You write no card. Use it "
                    "when you understood the need and have looked at what exists. Other terms "
                    "are another proposal: call it again when they change their mind."),
                takes=arguments(props, tool.takes["required"])))
        elif tool.name == "send_card_on":
            # THE PERSON'S INSTRUCTION, as they said it: what a card must promise is the Tech
            # Lead's to write, so no criterion of the role's goes through here
            props.pop("criteria", None)
            out.append(replace(tool, takes=arguments(props, tool.takes["required"])))
        elif tool.name == "write_cards":
            out.append(next(t for t in PARTS if t.name == "hand_to_the_tech_lead"))
        elif tool.name == "change_card":
            for gone in ("title", "objective", "context", "criteria", "out_of_scope",
                         "repository"):
                props.pop(gone, None)
            out.append(replace(
                tool, does=("Change what a person decides about a card: what it waits for "
                            "(`waits_for`), or the requirement it follows (`requirement`). Never "
                            "its text: what it says is the Tech Lead's, and is handed over with "
                            "`hand_over` `do: hand`. Not for a card already taken up by the "
                            "factory. `look` says what each wait is, as the factory reads "
                            "it."),
                takes=arguments(props, tool.takes["required"])))
        else:
            out.append(tool)
    out.append(next(t for t in PARTS if t.name == "take_back"))
    from beeverforge.roles.tools.hand_over import PREPARE

    out.append(PREPARE)
    return tuple(out)
