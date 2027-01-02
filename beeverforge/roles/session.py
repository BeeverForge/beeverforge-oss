"""ONE MESSAGE ANSWERED BY THE CONVERSATION'S SESSION (#1277, ADR-0061).

`product/engine.py::turn` is the door: it records the person's message on arrival and the answer
after, in the same record; it hears the Stop, counts what the turn spent, withdraws the answer of an
attempt that died. The message is answered here.

THE SESSION GOES ON; ITS GROUND IS FRESH. One session per conversation, kept by the harness in the
conversation's own home and gone on with by name. The documents and the code it reads are laid again
at every message, at the same path, from the checkouts the product keeps.

IT IS TOLD WHAT HAPPENED WHILE IT WAS NOT THERE. The platform speaks in a conversation too (a
delivery, a reminder, a question of the tech lead's), and people answer it: a yes given after such a
line was lost eight times of eight on the classic path. So each message brings what was said here
since the session last spoke, from the record.

A SESSION THAT IS LOST COSTS ITS MEMORY, NOT THE CONVERSATION. When the harness cannot go on with
it, another is opened with what was said here, from the same record.
"""

from __future__ import annotations

import functools
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.adapters.agent.base import converses
from beeverforge.roles import (
    at_rest,
    door,
    open_questions,
    places,
    recollection,
    waiting,
)
from beeverforge.roles.desk import Desk, Said, _append, _rows, moment
from beeverforge.roles.door_says import did as _did
from beeverforge.roles.running import Kept, Role, ask, lay_the_ground, one_turn_at_a_time
from beeverforge.roles.tool import Tool
from beeverforge.util.room import CUT, end_within, newest_within, room_left, size

log = logging.getLogger("beeverforge.roles")

#: The page the product role is instructed with, whole, in place of the harness's own.
INSTRUCTIONS = Path(__file__).resolve().parent / "instructions" / "product.md"

#: How much of what was said before a session opens is handed to it, in characters, WHERE NO
#: BUDGET BOUNDS THE PASS (`BEEVERFORGE_PROMPT_BUDGET=off`, or one that could not be read). With
#: one it is what the prompt's budget leaves once the rest of the message is counted (ADR-0056);
#: it is also what the page the person writes from is sized against, so the page keeps the room it
#: had.
PAST = 24_000

#: The same, for what was said here while the session was not there.
MEANWHILE = 8_000

#: The line that says what the budget left out of a record (`transcript.LEFT_OUT_LINE` names the
#: turns; this one is for the lines of what was said meanwhile).
LEFT_OUT_MEANWHILE = "(the earlier part is left out)"

PHASE = "product_answer"


# ── one turn ────────────────────────────────────


def answer(ex, *, arrival_ts: str = "", again: bool = False):
    """What the product role says to the message `ex` holds (`engine.Exchange`), through its
    conversation's session: a reply, with the proposal laid beside it and every act it performed."""
    from beeverforge.product import voice
    from beeverforge.product.semaphore import refuse_a_model_here

    name = getattr(ex.project, "name", "?")
    if not ex.module.context().available:
        return voice.unavailable(language=ex.lang)
    home = places.home(ex.project, ex.thread)
    desk = Desk(ex.project, person=ex.user, conversation=ex.thread, turn=ex.message.id, home=home,
                shelf=places.shelf(ex.project), via=ex.via,
                message=Said(ex.text, moment(arrival_ts or ex.message.at)))
    desk.language = ex.lang
    desk.sent = [one for one in getattr(ex.message, "attachments", None) or ()
                 if isinstance(one, dict)]
    refuse_a_model_here(PHASE)
    agent = _agent_of(ex.module)
    if not converses(agent):
        log.error("BEEVERFORGE_ROLE_SESSION_UNAVAILABLE project=%s: the product role converses in "
                  "a continuing session and the harness %s cannot hold one — choose another "
                  "harness for this role", name, getattr(agent, "name", type(agent).__name__))
        return voice.cannot_answer(alerted=_the_team_is_told(
            ex.project, "the role's harness cannot hold a session"), language=ex.lang)
    try:
        with one_turn_at_a_time(home), at_rest.answering(desk):
            return _answered(ex, desk, agent, arrival_ts=arrival_ts, again=again)
    finally:
        ex.deleted = desk.deleted()     # for the engine, which records what comes back


def _answered(ex, desk: Desk, agent, *, arrival_ts: str, again: bool):
    """The turn itself, inside its hold: everything it reads of the home is read here, while the
    home is open."""
    from beeverforge.product import voice
    from beeverforge.product.engine import Reply

    home = desk.home
    sandbox, ground, desk.ground = lay_the_ground(ex.module, ex.project, ex.thread)
    sent = _files_of(ex, ground, desk.shown)
    # WHAT IT REMEMBERS, by who is in front (`recollection`): read inside the turn's lock, so a
    # message that waited is answered from what is true when it runs
    remembered = recollection.of_a_message(ex.project, thread=ex.thread, user=ex.user,
                                           message=ex.text, module=ex.module)
    state = _Plan(remembered)
    # WHAT THE PLATFORM ASKED AND IS STILL OPEN, read as the message is about to be answered:
    # the same questions are looked for again when it has been
    asked = open_questions.open_now(desk)

    def words(opens: bool, kept: Kept) -> str:
        # THE MOMENT THESE WORDS WERE COMPOSED, kept beside the turn: what the platform says
        # while the turn works is recorded after this and before the answer ends, and the next
        # message must bring it
        composed = datetime.now(UTC).isoformat()
        known = recollection.told(
            ex.project, memory=state.memory, thread=ex.thread, home=home, session=kept.session,
            opens=opens, last_here=_last_spoke_here(ex, arrival_ts) if opens else None,
            room=_room_of_the_others(ex))
        state.told = known

        def less(most: int) -> recollection.Told:
            state.told = state.told.within(most)
            return state.told

        said = said_to_it(ex, kept, opens=opens, again=again,
                          arrival_ts=arrival_ts, sent=sent, home=home,
                          known=known.text, others=known, tell_less=less,
                          asked=_what_is_open(ex, desk, asked),
                          bearing=known.bearing, beside=known.beside,
                          looking=functools.partial(_looking_at, ex))
        _append(home / "composed.jsonl", {"turn": desk.turn, "at": composed})
        return said

    watched = _Watched(agent, desk)
    role = Role(phase=PHASE, instructions=page_of(ex.project), tools=tools_of(ex.project))

    def ask_once() -> str:
        text = ask(watched, role, desk, sandbox=sandbox, ground=ground, words=words)
        if text and state.told is not None:
            state.told.keep(home)        # it heard it: what is told next is only what changed
        return text

    text = ask_once()
    ran = watched.ran
    # WHAT WAS DONE IS SAID WHATEVER THE ANSWER IS: a session that fails after a write leaves the
    # write, and the person is shown it beside the line that says the answer failed
    ex.performed = [_performed()(act=act.act, card=act.on, written=act.written,
                                 unchanged=act.unchanged,
                                 said=_marked(act, _did(act, ex.lang), ex.lang), by=ex.user)
                    for act in _one_line_each((*desk.acts(), *desk.refusals()))]
    ex.filed = desk.filed()
    spoke = bool(text) and (ran is None or getattr(ran, "ok", True))
    if spoke:
        _it_answers_again(ex.project)
    if not text:
        text = _when_it_said_nothing(desk, ran, [], ex.lang)
        if not text and not desk.acts():
            return voice.cannot_answer(alerted=_the_team_is_told(
                ex.project, str(getattr(ran, "summary", "") or "")), language=ex.lang)
    # WHAT IS SHOWN IS WHAT THE ROLE SAYS (record 0066): the platform lays nothing under a reply
    # but the receipt of what was done. What the role put in front of them is staged ONCE as the
    # reply goes out (`door.stage`), for `confirm` to perform. A TURN WHOSE WORDS DID NOT REACH THEM
    # (the usage limit, an error, a stop) SHOWS NOTHING: nothing waits for a yes
    if spoke and not desk.deleted():
        waiting.mark_shown(ex.project, desk.turn)
        # THE ROLE HEARD WHAT ITS MESSAGE GAVE IT; what was kept while it worked waits for the next
        told = desk.beside / "untold.jsonl"
        heard = max(r["at"] for r in _rows(home / "composed.jsonl"))
        if all(r["at"] <= heard for r in _rows(told)):
            told.unlink(missing_ok=True)
    return Reply(text=text)


def _the_team_is_told(project, why: str) -> bool:
    """The role's own model gave no answer (#437): the operators' notice is opened, once per cause,
    and the board is asked again each time, because the person is about to be told the team knows.
    A usage limit is not one: it has its own line, with its hour, and lifts by itself."""
    from beeverforge.ops import impediment
    from beeverforge.product.model import scrub_credentials

    # SCRUBBED, THEN CUT: the harness's words may echo a credential, and they go to a ticket
    detail = scrub_credentials(why.strip())[:400] or "no cause declared"
    log.warning("BEEVERFORGE_PRODUCT_CANNOT_ANSWER project=%s — %s", getattr(project, "name", "?"),
                detail)
    return bool(impediment.report(project, impediment.PRODUCT_CANNOT_ANSWER, f"answer: {detail}",
                                  recheck=True))


def _it_answers_again(project) -> None:
    """…and the next answered turn closes it."""
    from beeverforge.ops import impediment

    impediment.resolved(project, impediment.PRODUCT_CANNOT_ANSWER,
                        evidence="the product role answered a turn")


def _one_line_each(acts) -> list:
    """ONE LINE FOR EACH THING A PERSON CARES ABOUT: a requirement written and agreed in one yes is
    one line, and the same line is never said twice."""
    from dataclasses import replace

    out = []
    for act in acts:
        if act.act == "accept" and act.written and any(
                o.act == "draft" and o.on == act.on and o.written for o in out):
            at = next(i for i, o in enumerate(out) if o.act == "draft" and o.on == act.on)
            out[at] = replace(out[at], act="agreed")
        elif not any((o.act, o.on, o.written) == (act.act, act.on, act.written) and act.written
                     for o in out):
            out.append(act)
    return out


#: The rows an act done at once leaves (`door.KINDS`), which a person may have put back.
_AT_ONCE = frozenset({"waits", "reorder", "close", "acceptance", "fact", "correct", "file"})


def _marked(act, line: str, lang=None) -> str:
    """A line under the reply: ✔ for what was done, ✗ for what was not."""
    if act.unchanged or line.startswith("✗"):
        return line

    back = f" {door.say('put.back', lang)}" if act.written and act.act in _AT_ONCE else ""
    return ("✔ " if act.written else "✗ ") + line + back


class _Plan:
    """What one turn changes between its asks: the memory it is asked with and what it was last
    told of what it remembers."""

    def __init__(self, memory) -> None:
        self.memory, self.told = memory, None


class _Watched:
    """The harness, with what its last run answered kept on the side: the turn's own record of
    whether it FAILED or only said nothing (a run that ends on a tool call), and of its limit."""

    def __init__(self, agent, desk: Desk) -> None:
        self._agent, self._desk = agent, desk
        self.ran = None

    def __getattr__(self, name):
        return getattr(self._agent, name)

    def converse(self, *given, **named):
        self.ran = self._agent.converse(*given, **named)
        return self.ran


@functools.cache
def _performed():
    """The platform's row of an act a yes performed, with what it says of one that was there
    already (`unchanged`), which the transcript reads and the row of the engine does not carry."""
    from beeverforge.product.engine import PerformedRow

    class PerformedHere(PerformedRow):
        unchanged: bool = False

    return PerformedHere


def _tools() -> tuple[Tool, ...]:
    """What the product role is given to act with."""
    from beeverforge.roles.tools import PARTS

    return PARTS


def tools_of(project) -> tuple[Tool, ...]:
    """What the product role of `project` is given: `_tools`, but none that takes a card's text,
    for the Tech Lead writes every card (`product_tools.for_the_tech_lead`)."""
    from beeverforge.roles import product_tools
    from beeverforge.roles.tools import grouped

    return grouped(product_tools.for_the_tech_lead(_tools()))


def page_of(project) -> Path:
    """The page the product role reads: one, whatever the project, with no card to write in it."""
    return INSTRUCTIONS


def _agent_of(module):
    """The harness the product role speaks through."""
    given = getattr(module, "_agent", None)
    if given is not None:
        return given
    from beeverforge.adapters.agent import build_product

    return build_product(module.project)


# ── what is said to it ───────────────────────────────


def said_to_it(ex, kept: Kept, *, opens: bool, again: bool, arrival_ts: str, sent: str = "",
               home: Path | None = None, known: str = "",
               asked: str = "", looking: Callable[[int], str] | None = None,
               bearing: str = "", beside: Callable[[str], str] | None = None,
               others: recollection.Told | None = None,
               tell_less: Callable[[int], recollection.Told] | None = None) -> str:
    """The person's message as the session reads it: what it has not heard, who writes and when,
    what their yes is worth now, and their words. A session that opens is told what was said here
    before it. `known` is what it is told of what the platform remembers (`recollection.told`),
    `asked` what the platform asked them and is open (`open_questions.told`), `bearing` what people
    said that bears on this message (`said_on_this`), and `beside` the same less what the record
    handed here holds. `others` is where `known` came from, and `tell_less` tells it again
    with fewer bytes for the person's other conversations. `looking` says the page they write
    from, in the room all the rest leaves: it is given the bytes of this message without it. THE
    PROMPT BUDGET IS ITS ONLY BOUND: a session's message is handed on standard input and is never
    an argument of a command line (`claude_code.converse`)."""
    head = [_who_you_are(ex)] if opens else []
    tail: list[str] = []
    if again:
        tail.append("Your answer to the message below was cut by a restart, and the person has "
                    "not seen it. Go on from where you were: what your tools reported done is "
                    "done; look before doing anything twice. Then answer it.")
    tail += [asked] if asked else []
    last = [f"[{_now(ex.project)}, {ex.user} writes.]\n{ex.text}", *([sent] if sent else [])]

    def around(known: str, bearing: str) -> tuple[list[str], list[str], list[str]]:
        """What stands before the record, after it, and after the page."""
        knows, bears = [known] if known else [], [bearing] if bearing else []
        if opens:
            return [*head, *knows], tail, [*bears, *last]
        return head, [*knows, *tail], [*bears, *last]

    first, then, after = around(known, bearing)
    # THE RECORD TAKES WHAT THE BUDGET LEAVES once everything else is counted, the page the person
    # writes from at the room it had when the record was at its old ceiling: the page is measured
    # first, then the record is given the rest
    own = page_of(ex.project).stat().st_size
    rest = size("\n\n".join([*first, *then, *after, ""]))

    def said_before(room: int | None) -> str:
        if opens:
            return _said_before(ex, arrival_ts, room)
        return _said_meanwhile(ex, kept, arrival_ts, home, room)

    # THE PAGE IS MEASURED AGAINST WHAT THE RECORD WILL TAKE, up to what it took before the budget
    # bounded it, and the record is given what the page leaves: a conversation of a few lines
    # leaves the page all the room it had, a long one never costs it more than it did. SO ARE THE
    # PERSON'S OTHER CONVERSATIONS: what they take past their old ceiling is not counted here, and
    # is given back below where the page or the record needs it
    heading = _BEFORE if opens else _MEANWHILE_HEADING
    framed = size(heading) + 4          # its words, and the two blank lines around them
    ceiling = PAST if opens else MEANWHILE
    what = "what was said in the conversation"
    counted = rest - (others.past if others else 0)
    said = said_before(room_left(counted + own + framed, what=what))
    least = size(said[-ceiling:])
    page = looking(counted + framed + least) if looking else ""
    if others and tell_less:
        def beside_them(told: recollection.Told) -> int:
            return size("\n\n".join([*(x for part in around(told.text, told.bearing)
                                       for x in part), ""]))

        others = giving_way(others, tell_less, lambda told: room_left(
            beside_them(told) - told.past + own + framed + size(page) + least, what=what))
        bearing, beside = others.bearing, others.beside
        first, then, after = around(others.text, bearing)
        rest = beside_them(others)
    room = room_left(rest + own + framed + size(page), what=what)
    if room is not None and size(said) > room:
        said = said_before(room)
    record = f"{heading}\n\n{said}" if said else ""
    if bearing and beside and record:
        # MEASURED WHOLE, THEN SAID WITHOUT WHAT THE RECORD HOLDS: what goes only leaves room
        after[:1] = [less] if (less := beside(record)) else []
    parts = [*first, *([record] if record else []), *then]
    if page:
        parts.append(page)
    parts += after
    return "\n\n".join(parts)


#: What a session that opens is told before the record of the conversation, and what one that goes
#: on is told before what was said while it was away.
_BEFORE = ("What was said in this conversation before, from the platform's record, oldest first. "
           "You have not read it yet:")
_MEANWHILE_HEADING = ("Said in this conversation since your last answer, not by you. Their message "
                      "may be about it:")


def giving_way(others: recollection.Told, tell_less: Callable[[int], recollection.Told],
               left: Callable[[recollection.Told], int | None]) -> recollection.Told:
    """What the person said in their other conversations, told again with less where what they take
    past their old ceiling is needed by what comes before it: this conversation up to ITS old
    ceiling, and the page they write from. `left` is the bytes free for that part, None where no
    budget bounds. By what is missing first; then, if need be, all of it."""
    for to_the_old in (False, True):
        room = left(others) if others.past else None
        if room is None or room >= others.past:
            break
        others = tell_less(others.others - others.past + (0 if to_the_old else room))
    return others


def _room_of_the_others(ex) -> int | None:
    """The bytes what the person said in their other conversations may take."""
    return half_the_room(ex.project, what="the person's other conversations")


def half_the_room(project, *, what: str) -> int | None:
    """Half of what the budget leaves beside the role's page: the most the person's other
    conversations take, so the conversation itself keeps the rest. None where no budget bounds."""
    room = room_left(page_of(project).stat().st_size, what=what)
    return None if room is None else room // 2


def _what_is_open(ex, desk: Desk, asked: open_questions.Found) -> str:
    """What stands between the platform and this person as their message arrives, read from the
    records: the questions open for them, what was shown and their message did not agree to, and
    the language they are answered in."""
    language = "Answer in the language their message is written in."
    from beeverforge.roles import news

    untold = news.untold(desk.project, desk.conversation)
    return "\n\n".join(x for x in (untold, open_questions.told(asked), waiting.told(desk),
                                   language) if x)


def _looking_at(ex, beside: int) -> str:
    """The page the person writes from, as the classic role is told it (`product/page.py`): "why did
    this stop?" typed on a card's page is a question about that card. `beside` is the bytes of the
    message it goes into: with the role's own page, all of its prompt that the card is not."""
    from beeverforge.product.page import looking_at

    return looking_at(ex.project, getattr(ex.message, "context", None),
                      around=beside + page_of(ex.project).stat().st_size)


def _who_you_are(ex) -> str:
    cfg = getattr(ex.project, "product", None)
    called = str(getattr(cfg, "agent_name", "") or "").strip()
    product = str(getattr(ex.module.context(), "name", "") or getattr(ex.project, "name", ""))
    return (f"The product is {product}." + (f" People call you {called}." if called else "")
            + _who_they_are(ex))


def _who_they_are(ex) -> str:
    """WHO IS IN FRONT, so that what the record says of them is said TO them. Seen in a rehearsal:
    in one answer of three the role told a person "it was <her name> who told me", because the
    record names its speakers and nothing said that this speaker is the one reading."""
    from beeverforge.product.conversation import is_private

    user = str(getattr(ex, "user", "") or "").strip()
    if not user:
        return ""
    if is_private(str(getattr(ex, "thread", "") or "")):
        return (f" The person you are talking to here is {user}, and nobody else reads this "
                f"conversation. Whatever the record, your memory or a tool says that {user} or "
                f"“the person” said, asked or decided, THEY did: say it to them (“you told me on "
                f"the 9th”), never of them by name.")
    return (" Several people read this conversation; each message says who writes. Answer whoever "
            "writes, and say to them, not of them, what the record says they said themselves.")


def _now(project) -> str:
    from beeverforge.product import clock

    zone, zone_name = clock.zone_of(project)
    return f"{clock.current().astimezone(zone):%A %Y-%m-%d %H:%M} {zone_name}"


def _said_before(ex, arrival_ts: str, room: int | None = None) -> str:
    """What the record holds of this conversation, newest first kept, oldest first said: up to
    `room` bytes of the prompt's budget, or `PAST` characters where no budget bounds the pass. What
    is left out is counted in a line under the heading, the line itself counted in `room`."""
    from beeverforge.memory import transcript

    try:
        # with a budget the WHOLE conversation is read by its key (no 300-row window over every
        # conversation of the product), and what does not fit is counted below
        window = transcript.recent_window(
            ex.project, thread=ex.thread, channel=ex.channel, excluding=arrival_ts,
            budget=PAST, keep_last_reply=False, whole=room is not None, unread_raises=True)
    except Exception as exc:  # noqa: BLE001 — a past that cannot be read costs the past
        log.warning("BEEVERFORGE_ROLE_RECORD_UNREAD project=%s: %s",
                    getattr(ex.project, "name", "?"), str(exc)[:200])
        return "(the record could not be read just now: if it matters, ask them)"
    cfg = getattr(ex.project, "product", None)
    turns, left_turns, left_chars = window.turns, window.left_out_turns, window.left_out_chars
    lines = transcript.render_lines(
        turns, agent_name=str(getattr(cfg, "agent_name", "") or ""), you="you",
        somebody="somebody", platform=("the platform", "written", "not written", "unchanged"))
    if room is not None:
        mark = size(transcript.LEFT_OUT_LINE.format(kept=10**6, of=10**6, turns=10**6,
                                                    chars=10**9)) + 1
        if size("\n".join(lines)) > room:
            avail = max(room - mark, 0)
            kept, end = newest_within(lines, avail), ""
            if kept == 0:       # the newest turn alone does not fit: it keeps its end, marked cut
                end = end_within(lines[-1], avail, lead=lines[-1].removesuffix(turns[-1].text))
            dropped = turns[:len(turns) - kept]
            left_turns += len(dropped)
            left_chars += max(sum(len(t.text) for t in dropped)
                              - len(end.partition(CUT)[2]), 0)
            lines = lines[len(lines) - kept:]
            return "\n".join([*transcript._left_out_lines(kept, (left_turns, left_chars)), *lines,
                              *([end] if end else [])])
    return "\n".join([*transcript._left_out_lines(len(lines), (left_turns, left_chars)), *lines])


def _done_so_far(desk: Desk) -> str:
    """What this turn's tools have done and laid so far, as lines: for a session that opens in the
    middle of the turn and would otherwise do it again."""
    lines = [f"- {act.act} on {act.on or '-'}: " + " ".join(str(act.said or "").split())[:200]
             for act in desk.acts()]
    return "\n".join(lines)


def _last_spoke_here(ex, arrival_ts: str) -> datetime | None:
    """When the person last wrote in this conversation before this message, or None."""
    from beeverforge.memory import transcript

    try:
        rows = transcript.rows_of(ex.project, ex.thread)
    except Exception as exc:  # noqa: BLE001 — the other conversations are read from a few days back
        log.warning("BEEVERFORGE_ROLE_RECORD_UNREAD project=%s: %s",
                    getattr(ex.project, "name", "?"), str(exc)[:200])
        return None
    times = [at for row in rows if str(row.get("role")) == "person"
             and str(row.get("ts", "")) != arrival_ts
             and (at := moment(str(row.get("ts", "")))) is not None]
    return max(times, default=None)


def _last_heard(kept: Kept, home: Path | None) -> datetime | None:
    """When the session last had the record put in front of it: the moment its last answered
    message's words were composed, which is before the platform's lines of that turn were recorded
    and not after, as the end of its answer is."""
    if home is not None:
        composed = [row.get("at") for row in _rows(home / "composed.jsonl")
                    if kept.turn and row.get("turn") == kept.turn]
        if composed and (at := moment(str(composed[-1]))) is not None:
            return at
    return moment(kept.at)


def _said_meanwhile(ex, kept: Kept, arrival_ts: str, home: Path | None = None,
                    room: int | None = None) -> str:
    """What was said here since the session last spoke, by the platform or by people to each other:
    everything but its own last answer and the message it is being handed."""
    from beeverforge.memory import transcript

    since = _last_heard(kept, home)
    if since is None:
        return ""
    try:
        rows = transcript.rows_of(ex.project, ex.thread)
    except Exception as exc:  # noqa: BLE001 — as `_said_before`
        log.warning("BEEVERFORGE_ROLE_RECORD_UNREAD project=%s: %s",
                    getattr(ex.project, "name", "?"), str(exc)[:200])
        return "(the record could not be read just now)"
    lines = []
    for row in rows:
        extra = row.get("extra") or {}
        said, at = str(extra.get("text", "")).strip(), moment(str(row.get("ts", "")))
        if not said or at is None or at <= since or str(row.get("ts", "")) == arrival_ts:
            continue
        if str(extra.get("in_reply_to", "")) == kept.turn and str(row.get("role")) == "agent":
            continue        # its own answer, recorded a moment after it was given
        if str(extra.get("message_id", "")) == ex.message.id:
            continue
        if kept.turn and kept.turn in (str(extra.get("id", "")), str(extra.get("message_id", ""))):
            continue        # the news it wrote itself (`news.py`): announced under its event's id
        who = ("the platform" if str(row.get("role")) == "agent"
               else str(extra.get("actor", "")) or "somebody")
        lead = f"[{at:%Y-%m-%d %H:%M} UTC] {who}: "
        lines.append(lead + said)
    text = "\n".join(lines)
    if room is None:
        if len(text) <= MEANWHILE:
            return text
        return f"{LEFT_OUT_MEANWHILE}\n{text[-MEANWHILE:]}"
    if size(text) <= room:
        return text
    avail = max(room - size(LEFT_OUT_MEANWHILE) - 1, 0)
    kept_lines = newest_within(lines, avail)
    if kept_lines == 0 and lines:       # the newest line alone does not fit: it keeps its end
        end = end_within(lines[-1], avail, lead=lead)
        return "\n".join([LEFT_OUT_MEANWHILE, *([end] if end else [])])
    return "\n".join([LEFT_OUT_MEANWHILE, *lines[len(lines) - kept_lines:]])


# ── the files sent with a message ────────────────────

def _files_of(ex, ground: Path, shown: Path | None = None) -> str:
    """The files sent with this message, and the ones sent earlier in the conversation, read into
    `found/`, and the lines that say so. The ground is laid again at every message, so a file read
    for an earlier one is laid again too: the session was told its name."""
    from beeverforge.product import attachments
    from beeverforge.product.key import product_key

    idents = [str(one.get("id") or "") for one in (ex.message.attachments or ())
              if isinstance(one, dict)]
    key = product_key(ex.project)
    try:
        earlier = attachments.sent_earlier(key, ex.thread, besides=idents)
    except Exception as exc:  # noqa: BLE001 — the message's own files are handed all the same
        log.warning("BEEVERFORGE_ROLE_EARLIER_FILES_UNLISTED project=%s: %s",
                    getattr(ex.project, "name", "?"), str(exc)[:200])
        earlier = []
    if not idents and not earlier:
        return ""
    if shown is not None:
        # IN MEMORY, AND REACHED FROM THE GROUND BY A LINK: the ground stays on the disk between
        # two messages, and what a person sent must not stay with it
        (ground / "found").symlink_to(shown.resolve(), target_is_directory=True)
    lines: list[str] = []
    own = 0
    if idents:
        files, why = attachments.resolve(key, conversation=ex.thread, idents=idents)
        if why:
            lines.append(f"They sent files with this message, and they could not be read: {why}.")
        else:
            own = len(files)
            lines.append("They sent with this message:\n"
                         + _laid_files(ex, ground, files, False, 1))
    if earlier:
        lines.append("Sent earlier in this conversation, laid again:\n"
                     + _laid_files(ex, ground, earlier, True, own + 1))
    return "\n".join(lines)


def _laid_files(ex, ground: Path, files, earlier: bool, first: int) -> str:
    from beeverforge.product import attachments

    texts, images, listed = attachments.for_the_turn(ex.project, files, conversation=ex.thread,
                                                     earlier=earlier, first=first)
    for name, text in texts.items():
        _put(ground / name, text.encode("utf-8"))
    for name, data in images:
        _put(ground / name, data)
    return "\n".join(f"- {row['name']}: {'open ' + row['file'] if row.get('file') else row['said']}"
                     for row in listed)


def _put(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


# ── what the person reads when the role said nothing ────────────────────────────────────────────

_NOTHING_SAID = {
    "en": {"head": "What was done meanwhile:", "lead": "I put this in front of you:",
           "limit": "I have reached the usage limit of the model service, so I could not answer.",
           "limit_at": " It lifts at {when}: write to me again after that.",
           "limit_later": " Write to me again in a few hours."},
    "pt-BR": {"head": "O que ficou feito entretanto:", "lead": "Pus isto à sua frente:",
              "limit": "Atingi o limite de uso do serviço do modelo, por isso não consegui "
                       "responder.",
              "limit_at": " Volta às {when}: escreva-me outra vez depois disso.",
              "limit_later": " Escreva-me outra vez daqui a umas horas."},
}

_AT_HOUR = re.compile(r"resets?\s+(?:at\s+)?([^\n·]{3,40})", re.I)


def _when_it_lifts(ran) -> str:
    """The hour a usage limit lifts, as the harness said it, or ''. An instant reads as a time in
    UTC; the CLI's own words ("10:30pm (UTC)") as they are."""
    found = _AT_HOUR.search(str(getattr(ran, "summary", "") or ""))
    said = found.group(1).strip() if found else str(getattr(ran, "retry_at", "") or "")
    when = moment(said) if re.match(r"\d{4}-\d\d-\d\d", said) else None
    return f"{when:%H:%M} UTC" if when is not None else said


def _when_it_said_nothing(desk: Desk, ran, laid: list[dict], language) -> str:
    """ONE PLAIN LINE WHEN THERE IS NO ROLE TO SPEAK: the model cannot be reached (a usage limit,
    with its hour). When the role only gave no words, the receipt of what was done stands alone."""
    from beeverforge.product import voice
    from beeverforge.product.voice import _pick

    stopped = ran is not None and not getattr(ran, "ok", True)
    if not stopped:
        return ""
    limited = getattr(ran, "pause_reason", None) == "rate_limit" or bool(
        re.search(r"limit", str(getattr(ran, "summary", "") or ""), re.I))
    if not limited:
        return voice.cannot_answer(alerted=_the_team_is_told(
            desk.project, str(getattr(ran, "summary", "") or "")),
            language=language) if desk.acts() else ""
    words = _pick(_NOTHING_SAID, language)
    when = _when_it_lifts(ran)
    return words["limit"] + (words["limit_at"].format(when=when) if when else words["limit_later"])
