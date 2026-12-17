"""A person's comment on a card starts its own answer (`techlead/comments.py`).

    the comment ──► CardCommentsWorkflow, every minute and at once when the platform's own board
                    took the comment: reads what people wrote since it last looked
                    (`techlead/comment_watch.py`) and starts, per comment,
                        │
                        ▼
                    CardCommentWorkflow, `card-comment-{project}-{comment}`:
                        says on the card that it was read and when the answer comes
                        waits for its minute, when more was written than one minute answers
                        works the answer out (one model call at most), and posts it once
                        and, for a person who authorised the merge of what the pass they asked for
                        leaves, waits for that pass and says what came of it (no model)

ONE WORKFLOW PER COMMENT, and the engine holds the rest. Its id is the comment's, so two workers, a
restart or a comment seen at three looks start one; a try that failed is tried again later without
holding a worker; and a comment whose turn is three minutes away is in the engine, not in a list
somebody may lose. Nothing here reads a board, and no comment waits for a round to have room.

THE ANSWER IS WORKED OUT IN ONE STEP AND POSTED IN ANOTHER: a post the tracker refused is tried
again with the same words, and the model is not asked twice for one answer.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from beeverforge.runtime.temporal.io import CardComment, CardCommentMerge, CardCommentReply
    from beeverforge.techlead import comments
    from beeverforge.util.bounded import BoundedDict

_ONCE = RetryPolicy(maximum_attempts=1)
#: A read or a write of the tracker that blinked is asked again within these.
_TRACKER = RetryPolicy(maximum_attempts=6, initial_interval=timedelta(seconds=5))
#: How long one answer may take, and how soon a worker that died during it is noticed.
ANSWER_LIMIT = timedelta(minutes=10)
ANSWER_HEARTBEAT = timedelta(seconds=45)
#: How long a comment waits for room on a busy worker before it asks again, and how many times it
#: asks (twenty minutes of them) before that is a failure like another.
ROOM_PAUSE = timedelta(seconds=10)
ROOM_TRIES = 120
#: THE FAIR ROOM (`comment_room`): a comment that finds it full asks again at a pause that grows to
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

def _of(inp: CardComment):
    """`(the project, its tracker)`."""
    from beeverforge.registry import ProjectRegistry
    from beeverforge.techlead.conversation import tracker_for

    project = ProjectRegistry().get(inp.project)
    tracker = tracker_for(project)
    if tracker is None:
        raise RuntimeError(f"{inp.project} has no tracker that could be built")
    return project, tracker


#: The turns of this worker's minutes, and the comments it started the answer of.
_TURNS = None
_STARTED = None


def _this_workers():
    global _TURNS, _STARTED
    if _TURNS is None or _STARTED is None:
        from beeverforge.techlead.comment_watch import Turns
        from beeverforge.util.bounded import BoundedDict

        _TURNS, _STARTED = Turns(), BoundedDict(5000)
    return _TURNS, _STARTED


#: The comment workflows this worker started and has not seen end, by project (the cap's count).
_RUNNING: BoundedDict[str, set[str]] = BoundedDict(512)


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


async def _answers_of(client, project) -> str:
    """One project's new comments, each one's answer started. Never raises: the next minute looks
    again from the same place, and the others' comments are not its price."""
    from datetime import UTC, datetime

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
    turns, started = _this_workers()
    room = await _room_for_more(client, project)
    over = 0
    waits: list[tuple[str, int]] = []
    left: list[str] = []
    begun = 0
    for one in look.comments:
        if started.get(f"{name}/{one.id}"):
            continue
        if f"card-comment-{name}-{one.id}" in _running_of(name):
            continue
        if room is not None and room <= 0:
            # PAST THE PROJECT'S CAP: stays on its card, read again at the next look, never dropped
            left.append(one.card)
            over += 1
            continue
        wait = turns.take(datetime.now(UTC))
        try:
            await client.start_workflow(
                "CardCommentWorkflow",
                CardComment(project=name, card=one.card, comment=one.id, wait=wait),
                id=f"card-comment-{name}-{one.id}", task_queue=TASK_QUEUE,
                # ONE PER COMMENT, whoever asks: only one that FAILED may be started again
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
                execution_timeout=LOOKED_FOR + timedelta(hours=6))
        except WorkflowAlreadyStartedError:
            turns.give_back()
        except Exception as exc:  # noqa: BLE001 — that card is read again in a minute
            turns.give_back()
            left.append(one.card)
            activity.logger.warning("%s project=%s card=%s (%s) — its answer could not be started; "
                                    "asked again in a minute", comments.UNANSWERED, name, one.card,
                                    str(exc)[:160])
            continue
        else:
            begun += 1
            room = None if room is None else room - 1
            _running_of(name).add(f"card-comment-{name}-{one.id}")
            if wait:
                waits.append((one.card, wait))
        started[f"{name}/{one.id}"] = True
    comment_watch.taken(project, look, left=left)
    if over:
        cap = int(project.comments_waiting_cap)
        await asyncio.to_thread(comments.tell_of_a_burst, project, cap)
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
    projects = [p for p in await asyncio.to_thread(lambda: ProjectRegistry().list())
                if comments.answered_here(p)]
    return list(await asyncio.gather(*(_answers_of(client, p) for p in projects)))


@activity.defn
async def acknowledge_card_comment(inp: CardComment) -> bool:
    """The comment was read, and when its answer comes — on the card. No model."""
    return await asyncio.to_thread(
        lambda: comments.acknowledge(*_of(inp), inp.card, inp.comment, wait=inp.wait))


@activity.defn
async def work_out_card_comment(inp: CardComment) -> dict:
    """One try at the answer (`comments.answer`): what it says, and nothing posted."""
    from beeverforge.runtime.temporal.activities import _turning

    return await _turning(
        lambda _abandoned: comments.answer(*_of(inp), inp.card, inp.comment),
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
            read_card_comments, start_to_close_timeout=timedelta(minutes=3), retry_policy=_ONCE)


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
            await workflow.sleep(timedelta(minutes=inp.wait))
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
            retry_policy=RetryPolicy(maximum_attempts=20, initial_interval=timedelta(seconds=5),
                                     maximum_interval=timedelta(minutes=5)))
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
                    retry_policy=_TRACKER if inp.last else _ONCE)
            except ActivityError:
                continue        # a look that failed is looked again
            if came == comments.OVER:
                return

    async def _worked_out_in_turn(self, inp: CardComment) -> dict | None:
        """The answer, or None when `MAX_ATTEMPTS` tries did not give one or the room stayed busy
        for `ROOM_LIMIT`. The room lets waiting comments in by arrival, project by project in turn;
        the person is told ONCE that the answer is delayed, and by how many."""
        tries = 0
        pause = TRY_PAUSE
        room_pause = ROOM_PAUSE
        told = False
        gave_up_at = workflow.now() + ROOM_LIMIT
        while True:
            try:
                got = await workflow.execute_activity(
                    work_out_card_comment, inp, start_to_close_timeout=ANSWER_LIMIT,
                    heartbeat_timeout=ANSWER_HEARTBEAT, retry_policy=_ONCE)
            except ActivityError:
                got = {"state": comments.AGAIN}
            if got["state"] in (comments.DONE, comments.NOTHING):
                return got
            if got["state"] == comments.BUSY:
                if workflow.now() >= gave_up_at:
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
                    heartbeat_timeout=ANSWER_HEARTBEAT, retry_policy=_ONCE)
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
