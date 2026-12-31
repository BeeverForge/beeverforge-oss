"""A person's comment on a card starts its own answer (`techlead/comments.py`).

    the comment ──► CardCommentsWorkflow, every minute and at once when the platform's own board
                    took the comment: reads what people wrote since it last looked
                    (`techlead/comment_watch.py`) and starts, per comment,
                        │
                        ▼
                    CardCommentWorkflow, `card-comment-{project}-{comment}`:
                        says on the card that it was read, how many answers are ahead of it
                        when it is delayed, and about when its own comes
                        waits for its turn in the worker's line (`techlead/comment_room.py`):
                        projects in turn, arrival order inside one, at the deployment's pace
                        works the answer out (one model call at most), and posts it once
                        and, for a person who authorised the merge of what the pass they asked for
                        leaves, waits for that pass and says what came of it (no model)

ONE WORKFLOW PER COMMENT, and the engine holds the rest. Its id is the comment's, so two workers, a
restart or a comment seen at three looks start one; a try that failed is tried again later without
holding a worker; and a comment whose turn is three minutes away is in the engine, not in a list
somebody may lose. Nothing here reads a board, and no comment waits for a round to have room.

THE TURN IS TAKEN WHEN IT COMES. The look used to hand each comment the minutes to wait as it
started it, first come first served, and the workflow slept them: a burst on one project was
given the next minutes the moment it was read, and another project's question written seconds
later waited behind all of it. Now the look only stands the comment in the worker's line, in the
order the comments were written (`_answers_of`), and each workflow asks the line for its turn
until it has it (`work_out_card_comment`, `BUSY`): the next turn goes to the project that has
waited longest.

THE ANSWER IS WORKED OUT IN ONE STEP AND POSTED IN ANOTHER: a post the tracker refused is tried
again with the same words, and the model is not asked twice for one answer.
"""

from __future__ import annotations

import asyncio
import math
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from beeverforge.runtime.temporal.attempts import once
    from beeverforge.runtime.temporal.io import CardComment, CardCommentMerge, CardCommentReply
    from beeverforge.techlead import comments
    from beeverforge.util.bounded import BoundedDict

#: The answer is paid for and written down: posting it is tried for long.
_REPLY = RetryPolicy(maximum_attempts=20, initial_interval=timedelta(seconds=5),
                     maximum_interval=timedelta(minutes=5))
#: THE MARKER OF THE COMMENT QUOTED TO THE TECH LEAD WHOLE: `QUOTED` cut it at 1,500
#: characters whatever room the prompt had. A comment begun before it replays as it was.
A_COMMENT_IS_QUOTED_WHOLE = "a-comment-is-quoted-whole-1"
#: A read or a write of the tracker that blinked is asked again within these.
_TRACKER = RetryPolicy(maximum_attempts=6, initial_interval=timedelta(seconds=5))
#: How long one answer may take, and how soon a worker that died during it is noticed.
ANSWER_LIMIT = timedelta(minutes=10)
ANSWER_HEARTBEAT = timedelta(seconds=45)
#: How long a comment waits for room on a busy worker before it asks again, and how many times it
#: asks (twenty minutes of them) before that is a failure like another.
ROOM_PAUSE = timedelta(seconds=10)
ROOM_TRIES = 120
#: THE LINE (`comment_room`): a comment whose turn has not come asks again at a pause that grows to
#: `ROOM_PAUSE_LONGEST`, and is told once, on its card, that its answer is delayed and by how many.
#: Past `ROOM_LIMIT` of waiting for a busy room it is given up like any other, said to the
#: operators; the bound is hours, because the room being busy is not the comment's failure.
ROOM_PAUSE_LONGEST = timedelta(seconds=20)
ROOM_LIMIT = timedelta(hours=6)
#: The pause after a try that failed; doubled after each.
TRY_PAUSE = timedelta(seconds=20)
#: How often a pass whose merge a person authorised is looked at, and for how long at most: a pass
#: is an agent's run and a review, and may wait for a slot.
LOOK_EVERY = timedelta(minutes=2)
LOOKED_FOR = timedelta(hours=48)


# ── the steps ──────────────────────────────────────────────────────────────────────────────────

def _of(inp: CardComment) -> tuple[Any, Any]:
    """`(the project, its tracker)`."""
    from beeverforge.registry import ProjectRegistry
    from beeverforge.techlead.conversation import tracker_for

    project = ProjectRegistry().get(inp.project)
    tracker = tracker_for(project)
    if tracker is None:
        raise RuntimeError(f"{inp.project} has no tracker that could be built")
    return project, tracker


#: The comments this worker started the answer of.
_STARTED = None


def _this_workers():
    global _STARTED
    if _STARTED is None:
        from beeverforge.util.bounded import BoundedDict

        _STARTED = BoundedDict(5000)
    return _STARTED


#: The comment workflows this worker started and has not seen end, by project (the cap's count).
_RUNNING: BoundedDict[str, set[str]] = BoundedDict(512)
#: The comments held on their cards by a project's cap that were told so there (`_tell_the_held`),
#: so that a comment held for ten looks is not read ten times: an evicted one costs one read of
#: its card's thread, and the mark on the card keeps it from being told twice.
_HELD_TOLD: BoundedDict[str, bool] = BoundedDict(5000)


def _running_of(name: str) -> set[str]:
    mine = _RUNNING.get(name)
    if mine is None:
        mine = set()
        _RUNNING[name] = mine
    return mine


async def _room_for_more(client, project) -> int | None:
    """How many more comment workflows this project may start: its cap less those this worker
    started that are still running. None for no cap. Each is asked of the engine by its id, so the
    count follows the engine and a restart of the worker only forgets (briefly uncapped)."""
    from temporalio.client import WorkflowExecutionStatus

    cap = int(getattr(project, "comments_waiting_cap", 0) or 0)
    if cap <= 0:
        return None
    mine = _running_of(project.name)
    for ident in list(mine):
        try:
            gone = (await client.get_workflow_handle(ident).describe()
                    ).status is not WorkflowExecutionStatus.RUNNING
        except Exception as exc:  # noqa: BLE001 — not known to be over: it still counts
            activity.logger.warning("%s project=%s — whether a comment's answer ended could not "
                                    "be read (%s); it still counts", comments.UNANSWERED,
                                    project.name, str(exc)[:160])
            gone = False
        if gone:
            mine.discard(ident)
    return cap - len(mine)


async def _tell_the_held(project, tracker, held: list) -> None:
    """Each comment the project's cap holds on its card is told there that it was read, how many
    answers are ahead of it and about when its own comes (`comments.acknowledge`) — WHEN IT IS
    HELD, not when its turn to start comes: above the cap a person heard nothing at first (seen
    on a deployment: 24 and 84 seconds of silence). Once per comment. Never raises: one that could
    not be told is told at the next look, or by its own workflow when it starts."""
    name = project.name
    for one in held:
        key = f"{name}/{one.id}"
        # CLAIMED BEFORE IT IS POSTED, not marked after: the post is awaited, and a second look
        # that overlapped this one found the comment untold for the whole of it and told it again
        # (seen on a deployment: six of seven held comments told twice, 40 to 90 ms apart). The
        # check and the claim have no await between them, so on one loop only one look gets it.
        if _HELD_TOLD.get(key):
            continue
        _HELD_TOLD[key] = True
        try:
            await asyncio.to_thread(comments.acknowledge, project, tracker, one.card, one.id)
        except Exception as exc:  # noqa: BLE001 — said by name; told at the next look
            # NOT TOLD: the claim is given back, or no later look would ever tell it
            _HELD_TOLD.pop(key)
            activity.logger.warning("%s project=%s card=%s (%s) — a comment held by the project's "
                                    "cap could not be told it was read; told at the next look",
                                    comments.UNANSWERED, name, one.card, str(exc)[:160])


async def _answers_of(client, project) -> str:
    """One project's new comments, each one's answer started. Never raises: the next minute looks
    again from the same place, and the others' comments are not its price.

    EVERY COMMENT READ STANDS IN THE WORKER'S LINE FROM HERE (`comments._ROOM`), in the order
    the comments were written — the ones the project's cap keeps on their cards too (`held`), so a
    comment started at a later look is still before the ones written after it (seen on a
    deployment: two held comments answered 36 seconds before one written before them). Whose turn
    is next is the line's to say, when the turn comes; nothing is handed out here."""
    from temporalio.common import WorkflowIDReusePolicy
    from temporalio.exceptions import WorkflowAlreadyStartedError

    from beeverforge.runtime.temporal import TASK_QUEUE
    from beeverforge.techlead import comment_watch
    from beeverforge.techlead.conversation import tracker_for

    name = project.name
    try:
        tracker = await asyncio.to_thread(tracker_for, project)
        if tracker is None:
            return f"{name}: no tracker"
        look = await asyncio.to_thread(comment_watch.new, project, tracker)
    except Exception as exc:  # noqa: BLE001 — said by name; looked at again in a minute
        activity.logger.warning("%s project=%s — what was said on its cards could not be read "
                                "(%s); it is read again in a minute", comment_watch.UNREAD, name,
                                str(exc)[:160])
        return f"{name}: unread"
    started = _this_workers()
    line = comments._ROOM
    room = await _room_for_more(client, project)
    held: list = []
    waits: list[tuple[str, int]] = []
    left: list[str] = []
    begun = 0
    for one in look.comments:
        if started.get(f"{name}/{one.id}"):
            continue
        if f"card-comment-{name}-{one.id}" in _running_of(name):
            continue
        if room is not None and room <= 0:
            # PAST THE PROJECT'S CAP: stays on its card, read again at the next look, never
            # dropped — and keeps its place in the line meanwhile
            left.append(one.card)
            line.arrive(name, one.id, held=True)
            held.append(one)
            continue
        try:
            await client.start_workflow(
                "CardCommentWorkflow",
                CardComment(project=name, card=one.card, comment=one.id),
                id=f"card-comment-{name}-{one.id}", task_queue=TASK_QUEUE,
                # ONE PER COMMENT, whoever asks: only one that FAILED may be started again
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
                execution_timeout=LOOKED_FOR + timedelta(hours=6))
        except WorkflowAlreadyStartedError:
            # SOMEBODY IS ANSWERING IT ALREADY, or did: it is given no place here, so nobody
            # waits behind a comment that will not ask this worker for a turn
            pass
        except Exception as exc:  # noqa: BLE001 — that card is read again in a minute
            left.append(one.card)
            activity.logger.warning("%s project=%s card=%s (%s) — its answer could not be started; "
                                    "asked again in a minute", comments.UNANSWERED, name, one.card,
                                    str(exc)[:160])
            continue
        else:
            begun += 1
            room = None if room is None else room - 1
            _running_of(name).add(f"card-comment-{name}-{one.id}")
            # IT STANDS IN THE LINE FROM HERE, before the next comment of the look is read: its
            # place is the order it was written in, whenever its workflow first asks
            ahead, seconds = line.place(name, one.id)
            if comments.delayed(ahead):
                waits.append((one.card, max(1, math.ceil(seconds / 60))))
        started[f"{name}/{one.id}"] = True
    comment_watch.taken(project, look, left=left)
    await asyncio.to_thread(comments.pass_over, project, look.closed)
    await asyncio.to_thread(comments.tell_of_the_late, project, look.late)
    if held:
        cap = int(project.comments_waiting_cap)
        await asyncio.to_thread(comments.tell_of_a_burst, project, cap)
        await _tell_the_held(project, tracker, held)
    if waits:
        await asyncio.to_thread(comments.tell_what_waits, project, waits)
    return f"{name}: {begun}"


@activity.defn
async def read_card_comments() -> list[str]:
    """What people wrote on every project's cards since the last look, each comment's answer
    started. The projects are read side by side: a slow tracker holds nobody else's comments."""
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal.activities import engine_client

    client = engine_client()
    # ONE LOOK AT A TIME ON THIS WORKER. The schedule's overlap policy decides from what the
    # engine has recorded as running, and a tick and a manual trigger (`read_the_comments_now`)
    # arriving together can both be started before either is recorded: two looks ran at once, 70
    # ms apart (seen on a deployment). A look that finds one running WAITS for it and then runs,
    # not joins it: it exists because a comment was written while the first read, and the first
    # look's result would not have it. After the first, the comment watch has moved on, so the
    # second finds only what is new.
    async with _look_lock():
        projects = [p for p in await asyncio.to_thread(lambda: ProjectRegistry().list())
                    if comments.answered_here(p)]
        return list(await asyncio.gather(*(_answers_of(client, p) for p in projects)))


_LOOK: list = []


def _look_lock() -> asyncio.Lock:
    """The worker's one lock for the look, made for the running loop: a lock belongs to the loop
    that first waits on it, and a process may run activities on more than one over its life."""
    loop = asyncio.get_running_loop()
    if not _LOOK or _LOOK[0] is not loop:
        _LOOK[:] = [loop, asyncio.Lock()]
    return _LOOK[1]


@activity.defn
async def acknowledge_card_comment(inp: CardComment) -> bool:
    """The comment was read, how many answers are ahead of it when it is delayed, and about when
    its own comes — on the card. No model."""
    return await asyncio.to_thread(
        lambda: comments.acknowledge(*_of(inp), inp.card, inp.comment))


def _still_answered_here(name: str) -> bool:
    """Whether this deployment answers the project's comments now (`comments.answered_here`), from
    the registry's file. One that could not be read changes nothing: the comment waits on."""
    from beeverforge.registry import ProjectRegistry

    try:
        return comments.answered_here(ProjectRegistry().get(name))
    except Exception as exc:  # noqa: BLE001 — not known to be off; its turn reads it again
        activity.logger.info("whether %s's comments are answered here could not be read (%s)", name,
                             str(exc)[:160])
        return True


@activity.defn
async def work_out_card_comment(inp: CardComment) -> dict:
    """One try at the answer (`comments.answer`): what it says, and nothing posted. A comment whose
    turn has not come is told so from the line (`comments.not_its_turn`), and one whose project's
    rounds were turned off while it waited ends there: `project_set_rounds off` stopped the looks,
    and every answer already waiting was still posted (#1682)."""
    from beeverforge.runtime.temporal.activities import _turning

    waiting = comments.not_its_turn(inp.project, inp.comment)
    if waiting is not None:
        if not await asyncio.to_thread(_still_answered_here, inp.project):
            return comments.not_answered_here(inp.project, inp.comment)
        return waiting
    return await _turning(
        lambda _abandoned: comments.answer(*_of(inp), inp.card, inp.comment, whole=inp.whole),
        f"answering a comment on {inp.project}#{inp.card}")


@activity.defn
async def say_card_comment_is_delayed(inp: CardComment) -> bool:
    """The person is told on the card that the answer is delayed (`comments.say_it_is_delayed`)."""
    return await asyncio.to_thread(
        lambda: comments.say_it_is_delayed(*_of(inp), inp.card, inp.comment, inp.ahead))


@activity.defn
async def post_card_comment_reply(inp: CardCommentReply) -> bool:
    """The answer on the card, once (`comments.post_reply`)."""
    return await asyncio.to_thread(
        lambda: comments.post_reply(*_of(inp), inp.card, inp.comment, inp.text, inp.outcome))


@activity.defn
async def look_at_authorised_merge(inp: CardCommentMerge) -> str:
    """One look at the merge a comment authorised (`comments.look_at_the_merge`)."""
    return await asyncio.to_thread(lambda: comments.look_at_the_merge(
        *_of(inp), inp.card, inp.comment, inp.left, last=inp.last))


@activity.defn
async def give_up_card_comment(inp: CardComment) -> None:
    """Nobody could work it out: said on the card and to the operators (`comments.give_up`)."""
    await asyncio.to_thread(lambda: comments.give_up(*_of(inp), inp.card, inp.comment))


CARD_COMMENT_ACTIVITIES = [read_card_comments, acknowledge_card_comment, work_out_card_comment,
                           post_card_comment_reply, look_at_authorised_merge,
                           give_up_card_comment, say_card_comment_is_delayed]


# ── the workflows ──────────────────────────────────────────────────────────────────────────────

@workflow.defn
class CardCommentsWorkflow:
    """The minute's look at what people wrote (`schedule.COMMENTS_SCHEDULE_ID`)."""

    @workflow.run
    async def run(self) -> list[str]:
        return await workflow.execute_activity(
            read_card_comments, start_to_close_timeout=timedelta(minutes=3),
            retry_policy=once(read_card_comments))


@workflow.defn
class CardCommentWorkflow:
    """One comment, from the moment it was read to its answer. Returns how it ended."""

    @workflow.run
    async def run(self, inp: CardComment) -> str:
        try:
            await workflow.execute_activity(
                acknowledge_card_comment, inp, start_to_close_timeout=timedelta(minutes=1),
                retry_policy=_TRACKER)
        except ActivityError:
            workflow.logger.warning("a comment on %s#%s could not be acknowledged — it is "
                                    "answered all the same", inp.project, inp.card)
        if inp.wait > 0:
            # A COMMENT STARTED BEFORE THE TURN WAS TAKEN IN THE LINE was handed its minutes to
            # wait here, and sleeps them as its history says; none is started with any now
            await workflow.sleep(timedelta(minutes=inp.wait))
        if workflow.patched(A_COMMENT_IS_QUOTED_WHOLE):
            # the Tech Lead's reading of the comment is handed the room its prompt has: said in the
            # input, which a history recorded before the marker never carries
            inp = inp.model_copy(update={"whole": True})
        if workflow.patched("fair-comment-room-1"):
            worked = await self._worked_out_in_turn(inp)
        else:
            worked = await self._worked_out(inp)
        if worked is None:
            await workflow.execute_activity(
                give_up_card_comment, inp, start_to_close_timeout=timedelta(minutes=2),
                retry_policy=_TRACKER)
            return "gave_up"
        if worked["state"] == comments.NOTHING:
            return comments.NOTHING
        await workflow.execute_activity(
            post_card_comment_reply, CardCommentReply(
                project=inp.project, card=inp.card, comment=inp.comment, text=worked["text"],
                outcome=worked["outcome"]),
            start_to_close_timeout=timedelta(minutes=2),
            # THE WORDS ARE WORKED OUT AND PAID FOR: posting them is tried for as long as a
            # tracker's outage lasts (about an hour), never given up in a minute
            retry_policy=_REPLY)
        if worked["merge_at"] >= 0:
            await self._merged_if_met(CardCommentMerge(
                project=inp.project, card=inp.card, comment=inp.comment, left=worked["merge_at"]))
        return worked["outcome"]

    async def _merged_if_met(self, inp: CardCommentMerge) -> None:
        """The pass looked at until it ends, or until it has been looked at for long enough: the
        last look says so on the card."""
        until = workflow.now() + LOOKED_FOR
        while not inp.last:
            await workflow.sleep(LOOK_EVERY)
            inp.last = workflow.now() >= until
            try:
                came = await workflow.execute_activity(
                    look_at_authorised_merge, inp, start_to_close_timeout=timedelta(minutes=3),
                    retry_policy=_TRACKER if inp.last else once(look_at_authorised_merge))
            except ActivityError:
                continue        # a look that failed is looked again
            if came == comments.OVER:
                return

    async def _worked_out_in_turn(self, inp: CardComment) -> dict | None:
        """The answer, or None when `MAX_ATTEMPTS` tries did not give one or its turn did not
        come after `ROOM_LIMIT` of waiting. The line gives the turns by arrival, project by
        project in turn, at the deployment's pace; a person whose answer is delayed is told ONCE,
        and by how many — by the acknowledgement when it was delayed from the start, and here
        otherwise (the note is one per comment, by its mark: `comments.say_it_is_delayed`)."""
        tries = 0
        pause = TRY_PAUSE
        room_pause = ROOM_PAUSE
        told = False
        gave_up_at = workflow.now() + ROOM_LIMIT
        # ONLY WAITING THAT WAS SERVED COUNTS (#1470): the engine's clock runs while the worker is
        # stopped, and a comment waiting then was given up at the first busy answer after, never
        # worked out. A pause is counted once a worker has come back from it
        by_waiting = workflow.patched("comment-room-waited-1")
        waited = timedelta()
        while True:
            try:
                got = await workflow.execute_activity(
                    work_out_card_comment, inp, start_to_close_timeout=ANSWER_LIMIT,
                    heartbeat_timeout=ANSWER_HEARTBEAT, retry_policy=once(work_out_card_comment))
            except ActivityError:
                got = {"state": comments.AGAIN}
            if got["state"] in (comments.DONE, comments.NOTHING):
                return got
            if got["state"] == comments.BUSY:
                if waited >= ROOM_LIMIT if by_waiting else workflow.now() >= gave_up_at:
                    return None
                if not told and got.get("ahead", 0) > 0:
                    told = True
                    try:
                        await workflow.execute_activity(
                            say_card_comment_is_delayed,
                            inp.model_copy(update={"ahead": got["ahead"]}),
                            start_to_close_timeout=timedelta(minutes=1), retry_policy=_TRACKER)
                    except ActivityError:
                        workflow.logger.warning("a comment on %s#%s could not be told it is "
                                                "delayed — it waits all the same", inp.project,
                                                inp.card)
                await workflow.sleep(room_pause)
                waited += room_pause
                room_pause = min(room_pause * 2, ROOM_PAUSE_LONGEST)
                continue
            tries += 1
            if tries >= comments.MAX_ATTEMPTS:
                return None
            await workflow.sleep(pause)
            pause *= 2

    async def _worked_out(self, inp: CardComment) -> dict | None:
        """The answer, or None when `MAX_ATTEMPTS` tries did not give one. A worker with no room
        is no try."""
        tries = 0
        pause = TRY_PAUSE
        for _ in range(ROOM_TRIES + comments.MAX_ATTEMPTS):
            try:
                got = await workflow.execute_activity(
                    work_out_card_comment, inp, start_to_close_timeout=ANSWER_LIMIT,
                    heartbeat_timeout=ANSWER_HEARTBEAT, retry_policy=once(work_out_card_comment))
            except ActivityError:
                got = {"state": comments.AGAIN}
            if got["state"] in (comments.DONE, comments.NOTHING):
                return got
            if got["state"] == comments.BUSY:
                await workflow.sleep(ROOM_PAUSE)
                continue
            tries += 1
            if tries >= comments.MAX_ATTEMPTS:
                return None
            await workflow.sleep(pause)
            pause *= 2
        return None
