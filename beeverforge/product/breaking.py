"""A requirement's breakdown, started from the conversation (#563 slice 18b, ADR-0051 D18).

The conversation's two doors — "quebra o requisito 7" and the acceptance's second act — ran
`module.break_down` in their own process, while the panel, the command line and the API started
`ProductBreakdownWorkflow` under one id per requirement. Nothing shared told the two kinds of door
apart, so one requirement could be broken down twice at once and file its cards twice (#563).

Every door now starts the same workflow, under the same id (`io.breakdown_workflow_id`), and the
engine runs one execution of it at a time. A conversation does not wait on it: a breakdown drafts
for minutes, longer than a turn's ceiling (D6), so the door starts it and says so, and the
workflow tells that conversation what was filed when it ends (`activities._tell_the_breakdown`).

No temporalio import at the top: on an install without the runtime extra the door answers why the
engine cannot be reached, through its caller's own sentence (#178).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

log = logging.getLogger(__name__)

#: The breakdown was started by this door.
STARTED = "started"
#: One of the same requirement was already running, and this door started nothing (D18 item 2).
RUNNING = "running"
#: The product started before its code (#992): nothing was started, because a breakdown files cards
#: worked in a code repository the product does not have yet. The door says why, in its own words
#: (`voice.breakdown_waits_for_code`), and no engine was asked.
WAITS = "waits"


async def start(project, number: int, *, actor: str, asked_for: bool, conversation: str = "",
                room: str = "", requester: str = "", language: str = "", client=None,
                for_the_tech_lead: str = "", build: bool = False) -> str:
    """Start the requirement's breakdown on the worker: `STARTED`, or `RUNNING` when the engine
    refused a second start of it. RAISES when the engine cannot be reached — the caller says that
    nothing was filed, in its own words.

    `asked_for` says whether a person asked for it or it is an acceptance's second act (#182);
    `conversation`, `room` and `requester` are where it was asked, and that conversation is told
    what was filed when it ends, in `language`. `WAITS`, and nothing started, for a product that
    started before its code (#992)."""
    from beeverforge.contracts.project import before_its_code
    from beeverforge.product.door import _engine

    if before_its_code(project):
        log.info("BEEVERFORGE_PRODUCT_BREAKDOWN_WAITS_FOR_CODE project=%s req=%s — the product has "
                 "no code repository yet; nothing was started",
                 getattr(project, "name", "") or project, number)
        return WAITS
    from beeverforge.product.before_code import onboarding_missing_step

    # OFF THE LOOP: on a hosted repository this may fetch the code to look for its manifest
    step = await asyncio.to_thread(onboarding_missing_step, project)
    if step:
        log.info("BEEVERFORGE_PRODUCT_BREAKDOWN_WAITS_FOR_ONBOARDING project=%s req=%s step=%s — "
                 "nothing was started", getattr(project, "name", "") or project, number, step)
        return WAITS

    try:
        from temporalio.exceptions import WorkflowAlreadyStartedError

        from beeverforge.runtime.temporal import TASK_QUEUE
        from beeverforge.runtime.temporal.io import ProductBreakdownInput, breakdown_workflow_id
    except ImportError as exc:
        # AN INSTALL WITHOUT THE RUNTIME EXTRA (#178): said through the caller's own sentence
        from beeverforge.runtime.host import why_the_engine_cannot_be_read

        raise RuntimeError(why_the_engine_cannot_be_read(exc)) from exc

    name = getattr(project, "name", "") or str(project)
    client = client or await _engine()
    if await former_running(client, name, number):
        log.info("BEEVERFORGE_PRODUCT_BREAKDOWN_RUNNING project=%s req=%s — OpenFactory 0.7's "
                 "breakdown of it is running; nothing was started", name, number)
        return RUNNING
    try:
        await client.start_workflow(
            "ProductBreakdownWorkflow",
            ProductBreakdownInput(project=name, number=number, actor=actor, asked_for=asked_for,
                                  conversation=conversation, room=room, requester=requester,
                                  language=language or "",
                                  for_the_tech_lead=for_the_tech_lead, build=bool(build)),
            id=breakdown_workflow_id(name, number), task_queue=TASK_QUEUE)
    except WorkflowAlreadyStartedError:
        log.info("BEEVERFORGE_PRODUCT_BREAKDOWN_RUNNING project=%s req=%s — the conversation "
                 "asked while one runs; nothing was started", name, number)
        return RUNNING
    return STARTED


async def former_running(client, project: str, number: int) -> str:
    """The id of OpenFactory 0.7's breakdown of this requirement when it is running now, else
    "" — until 1.0 (`FORMER_WORKFLOW_ID_PREFIX`). A breakdown 0.7 started keeps 0.7's id, so the
    engine's one-execution-per-id refusal never sees it: `start`, `running` and the catalog's door
    ask this first, or a second breakdown files every card again beside it (review of #500).
    NOT_FOUND is "not running"; any other refusal RAISES, as the engine's other answers do."""
    try:
        from temporalio.client import WorkflowExecutionStatus
        from temporalio.service import RPCError, RPCStatusCode

        from beeverforge.runtime.temporal.io import breakdown_workflow_id
    except ImportError as exc:
        # AN INSTALL WITHOUT THE RUNTIME EXTRA (#178), said as `start` and `running` say it
        from beeverforge.runtime.host import why_the_engine_cannot_be_read

        raise RuntimeError(why_the_engine_cannot_be_read(exc)) from exc
    from beeverforge.runtime.temporal import FORMER_WORKFLOW_ID_PREFIX

    former = FORMER_WORKFLOW_ID_PREFIX + breakdown_workflow_id(project, number).removeprefix(
        "beeverforge-")
    try:
        described = await client.get_workflow_handle(former).describe()
    except RPCError as exc:
        if exc.status == RPCStatusCode.NOT_FOUND:
            return ""
        raise
    return former if described.status == WorkflowExecutionStatus.RUNNING else ""


def start_now(project, number: int, **kwargs) -> str:
    """`start`, for the conversation's code, which is not async."""
    from beeverforge.product.door import _run

    return _run(start(project, number, **kwargs))


async def running(project, number: int, *, client=None) -> bool:
    """Whether the requirement's breakdown is running on the engine now (#563 slice 18c) — the
    shared id's execution, asked of the engine itself. RAISES when the engine cannot be asked; a
    breakdown that ended, or never ran, is not running."""
    from beeverforge.product.door import _engine

    try:
        from temporalio.client import WorkflowExecutionStatus
        from temporalio.service import RPCError, RPCStatusCode

        from beeverforge.runtime.temporal.io import breakdown_workflow_id
    except ImportError as exc:
        from beeverforge.runtime.host import why_the_engine_cannot_be_read

        raise RuntimeError(why_the_engine_cannot_be_read(exc)) from exc

    name = getattr(project, "name", "") or str(project)
    client = client or await _engine()
    if await former_running(client, name, number):
        return True
    try:
        described = await client.get_workflow_handle(breakdown_workflow_id(name, number)).describe()
    except RPCError as exc:
        if exc.status == RPCStatusCode.NOT_FOUND:
            return False
        raise
    return described.status == WorkflowExecutionStatus.RUNNING


def running_now(project, number: int) -> bool:
    """`running`, for the module's code, which is not async."""
    from beeverforge.product.door import _run

    return bool(_run(running(project, number)))


def _a_change_at_work(project, number: int, but: str = "") -> bool:
    """Whether another change of REQ-`number` is being written now. TWO AT ONCE
    READ THE SAME BOARD: neither saw the card the other wrote, and one correction said once, in the
    requirement and to the Tech Lead, was two cards of the same work, both built."""
    from beeverforge.roles import handing, outbox

    return any(handing.running_now(project, row["id"]) for row in outbox.rows(
        project, state=outbox.BEGUN) if row.get("kind") == outbox.HANDED and row["id"] != but
        and not row.get("held_by")
        and int((row.get("order") or {}).get("requirement") or 0) == number)


def wait_behind(project, number: int, row: dict) -> None:
    """ONE REQUIREMENT, ONE PREPARATION AT A TIME (person.md P3): a hand-over about REQ-`number`'s
    own breakdown or change, still running, is kept here — never started on the engine, never
    prepared from nothing beside it — until that one ends (`release_waiting`). The waiting is the
    engine's, not the role's: durable (`outbox`), and survives a restart."""
    from beeverforge.roles import outbox

    outbox.begin_anew(project, {**row, "held_by": number, "running": False})


def _handed_row(order: dict) -> dict:
    from beeverforge.roles import outbox

    return {"kind": outbox.HANDED, "id": order["id"], "order": order, "turn": order["turn"],
           "build": bool(order["build"]), "conversation": order["asked_in"],
           "room": order["channel"], "actor": order["by"], "language": order["language"]}


def _running(project, number: int) -> bool:
    """False when the engine cannot say: the caller's own door tries anyway, as it always did."""
    if not number:
        return False
    try:
        return running_now(project, number)
    except Exception as exc:  # noqa: BLE001 — not known running: treated as not running
        log.warning("could not ask whether REQ-%s's breakdown runs (%s)", number, exc)
        return False


def hand_over_now_or_wait(project, number: int, order: dict) -> str:
    """A hand-over started now, through `outbox`'s one door — unless REQ-`number`'s own breakdown
    is running, or another change of it, when it is `wait_behind` instead. `outbox.BEGUN`, or
    whatever else `outbox.start` answers; `"waits"` when it was kept."""
    from beeverforge.roles import outbox

    row = _handed_row(order)
    if _running(project, number):
        wait_behind(project, number, row)
        return "waits"
    try:
        behind_a_change = bool(number) and _a_change_at_work(project, number)
    except Exception as exc:  # noqa: BLE001 — not known: the start itself says what is wrong
        log.warning("could not ask whether a change of REQ-%s is written now (%s)", number, exc)
        behind_a_change = False
    if behind_a_change:         # …its own word says whether it is built, never the breakdown's
        wait_behind(project, number, {**row, "own_word": True})
        return "waits"
    return outbox.start(project, row)


def decision_message_if_held(desk, number: int, said_so: str) -> str:
    """"" unless REQ-`number`'s own breakdown is running (person.md R1): a decision then reaches
    the same door and the same treatment a hand-over does — carried, never read here, kept
    (`wait_behind`) and applied once that breakdown ends, said plainly instead of "its cards:
    none"."""
    from beeverforge.roles import handing, who_writes_cards

    if not (who_writes_cards.the_tech_lead(desk.project) and _running(desk.project, number)):
        return ""
    order = {"said": said_so, "found": "", "fault": False, "requirement": number, "card": "",
             "started": False, "build": False, "linked": "", "by": desk.person,
             "asked_in": desk.conversation, "turn": desk.turn, "language": desk.language or "",
             "channel": desk.conversation, "id": handing.order_id(), "actor": desk.person}
    wait_behind(desk.project, number, _handed_row(order))
    return (f"REQ-{number:04d}'s work is being prepared now: this change is applied when it "
            "ends.")


def prepared_message(number: int, running: bool, build: bool) -> str:
    """What `prepare_the_work` answers (person.md P4): already running, no second one started, and
    what was asked about queuing it was not recorded there — or begun now, and told it as what the
    outbox record says will happen: queued once it is ready, or waiting for a person to say so,
    never a promise the engine does not keep."""
    if running:
        held = " What was just asked about queuing it was not recorded." if build else ""
        return (f"REQ-{number:04d}'s work is being prepared already: no second one was "
                f"started.{held}")
    queued = "it will be queued" if build else "nothing starts until they say so"
    return (f"The Tech Lead prepares REQ-{number:04d}'s work now, in the background. It takes "
            f"minutes; the person is told here when it ends, and {queued}.")


def with_its_build(project, row: dict) -> dict:
    """A row kept behind a breakdown (`wait_behind`), as it is started once that ended: queued when
    ready if its own order said so, or the requirement's did (person.md U1). The requirement's
    word is not taken from work that was taken back, for a card that is there already (it keeps
    its place), nor for somebody who may not queue. Any other row, as it is."""
    from beeverforge.product.module import may_act
    from beeverforge.roles import outbox

    if not row.get("held_by"):
        return row
    if row.get("own_word"):
        return {**row, "held_by": 0}
    its = outbox.get(project, outbox.breakdown_id(project, int(row["held_by"]))) or {}
    order = row.get("order") or {}
    build = bool(row.get("build") or (
        its.get("build") and its.get("state") != outbox.LET_GO and not order.get("card")
        and may_act(project, str(row.get("actor") or ""))))
    return {**row, "held_by": 0, "build": build, "order": {**order, "build": build}}


def release_waiting(project, number: int, ending: bool = False, but: str = "") -> list[str]:
    """What is kept behind REQ-`number`'s breakdown or change (`wait_behind`): THE FIRST OF IT is
    started, now that nothing else of the requirement is being written; the next when that one
    ends. It then reads what was filed before it and changes it, through the one door every
    hand-over goes through. `ending`: called by the breakdown's own last round, and `but`: by the
    hand-over that ends, whose execution the engine still lists as running. Started as
    `with_its_build` says (person.md U1)."""
    from beeverforge.roles import outbox

    try:
        if not ending and running_now(project, number) or _a_change_at_work(project, number, but):
            return []
    except Exception as exc:  # noqa: BLE001 — tried again next round
        log.warning("could not ask what of REQ-%s is being written (%s)", number, exc)
        return []
    held = sorted((row for row in outbox.rows(project, state=outbox.BEGUN)
                   if row.get("held_by") == number), key=lambda row: float(row.get("since") or 0))
    return [row["id"] for row in held[:1]
            if outbox.start(project, with_its_build(project, row)) == outbox.BEGUN]


def on_its_way(project, ref: str, number: int | None, turn: str) -> str:
    """"" or the section that says a change was asked for that may touch card `ref` and has not
    ended: one handed over on the card itself, or on REQ-`number`, which it is of. Somebody who
    asked while the Tech Lead wrote a change another person had asked for was told that it "never
    reached" the card, fifteen seconds before it was on it. WHAT THE CHANGE IS is not said: it was
    told in somebody's conversation, and this reader may not be in it. NEVER THAT IT IS NOT WRITTEN
    YET: an order ends only once it was told. One that is on this card already (`written`) is not
    on its way to it: told as "another change", it was the one the reader was looking at. And never
    the order that `turn` itself writes or tells: it knows what became of that one."""
    from beeverforge.roles import outbox

    try:
        begun = outbox.rows(project, state=outbox.BEGUN)
    except Exception as exc:  # noqa: BLE001 — said, and the card is read all the same
        log.warning("whether a change of #%s is on its way could not be read (%s)", ref, exc)
        return ("\n\n## A change on its way\n\nWhether one was asked for and has not ended could "
                "not be read just now.")
    now = [row for row in begun
           if (order := row.get("order")) and row["id"] not in turn
           and ref not in (row.get("written") or ()) and (
               str(order.get("card") or "") == ref or (number and not order.get("card") and int(
                   order.get("requirement") or 0) == number))]
    if not now:
        return ""
    since = datetime.fromtimestamp(min(float(row.get("since") or 0) for row in now), UTC)
    return (f"\n\n## A change on its way\n\n{len(now)} asked for since {since:%Y-%m-%d %H:%M} UTC, "
            f"on it or on its requirement, and not told as finished: the Tech Lead was handed it, "
            f"and the text above may have it already, or not yet.")


def held_note(project, number: int) -> str:
    """"" unless something still waits behind REQ-`number`'s own breakdown (`wait_behind`) as it
    ends: a sentence added to what that end is told (person.md U2), so the telling never names the
    first card alone — a change already accepted, with no card of its own yet, read here as what it
    is, never asked about again as though it had not been, and never read from what the person
    said."""
    from beeverforge.roles import outbox

    held = [row for row in outbox.rows(project, state=outbox.BEGUN)
            if row.get("held_by") == number]
    if not held:
        return ""
    one = len(held) == 1
    return (f" {len(held)} more change{' to it was' if one else 's to it were'} accepted while it "
            f"was being prepared, and {'goes' if one else 'go'} to the Tech Lead next: no yes is "
            f"needed for {'it' if one else 'them'}.")


def holds(project, row: dict) -> bool:
    """Whether an outbox row is kept behind work of its requirement that still runs
    (`wait_behind`), or that the engine cannot say of: the hourly round never starts it beside."""
    try:
        return bool(row.get("held_by")) and (running_now(project, int(row["held_by"]))
                                             or _a_change_at_work(project, int(row["held_by"])))
    except Exception as exc:  # noqa: BLE001 — asked again next round
        log.warning("could not ask whether REQ-%s's breakdown runs (%s)", row["held_by"], exc)
        return True


#: The breakdowns running now, as the engine's visibility lists them: ONE query for the product,
#: never one per requirement.
_RUNNING = 'WorkflowType = "ProductBreakdownWorkflow" AND ExecutionStatus = "Running"'


async def running_numbers(project, *, client=None) -> set[int]:
    """The requirements of `project` whose breakdown is running now (#563 slice 18e) — what the
    role reads about each requirement. RAISES when the engine cannot be asked: the caller says
    "unknown", never "not running". The visibility store lags a start by a moment, so a breakdown
    started a second ago may not be listed yet."""
    from beeverforge.product.door import _engine

    try:
        from beeverforge.runtime.temporal.io import breakdown_workflow_id
    except ImportError as exc:
        from beeverforge.runtime.host import why_the_engine_cannot_be_read

        raise RuntimeError(why_the_engine_cannot_be_read(exc)) from exc

    from beeverforge.runtime.temporal import FORMER_WORKFLOW_ID_PREFIX

    name = getattr(project, "name", "") or str(project)
    prefix = breakdown_workflow_id(name, 0)[:-1]
    # …and OpenFactory 0.7's, until 1.0: a breakdown it started keeps 0.7's id, and one read as
    # not running would be started again beside it (`FORMER_WORKFLOW_ID_PREFIX`)
    prefixes = (prefix, FORMER_WORKFLOW_ID_PREFIX + prefix.removeprefix("beeverforge-"))
    client = client or await _engine()
    out: set[int] = set()
    async for wf in client.list_workflows(_RUNNING):
        wid = str(wf.id)
        tail = next((wid[len(p):] for p in prefixes if wid.startswith(p)), "")
        if tail.isdigit():
            out.add(int(tail))
    return out


def running_numbers_now(project) -> set[int]:
    """`running_numbers`, for the module's code, which is not async."""
    from beeverforge.product.door import _run

    return set(_run(running_numbers(project)))


def written_from(project, number: int) -> str:
    """The conversation requirement `number` was asked in, as its delivery loop keeps it (the
    promise the first yes opened, `module._owed`) — "" when no loop names one. What a breakdown the
    panel, the command line or the API started is told to (#563 slice 18e, ADR-0051 D18 item 3).
    The latest loop that names a conversation wins. RAISES when the ledger cannot be read."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import DELIVERY, fold
    from beeverforge.product.events import OWNER

    name = getattr(project, "name", "") or str(project)
    subject = str(int(number))
    loops = [x for x in fold(loop_store.read(name))
             if x.kind == DELIVERY and x.owner == OWNER and x.subject == subject]
    for loop in sorted(loops, key=lambda x: x.ts, reverse=True):
        where = str((loop.context or {}).get("conversation") or "").strip()
        if where:
            return where
    return ""
