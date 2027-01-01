"""What a person says rests sealed, delivery 2 (ADR-0070): the engine.

Two layers, each held on the raw history of a real workflow on the engine's test server: what a
person said and what the role answered are sealed with their conversation's key before they enter
(read with a client that has no codec, so only that layer is at work), and every other payload is
sealed by the codec of the factory's own data converter."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.memory import sealed
from beeverforge.product import door, engine
from beeverforge.product.engine import Reply
from beeverforge.product.key import product_key
from beeverforge.runtime.temporal import TASK_QUEUE
from beeverforge.runtime.temporal.activities import (
    conversation_overheard,
    conversation_report,
    conversation_turn,
)
from beeverforge.runtime.temporal.conversation import HEARD_CHARS, ConversationWorkflow
from beeverforge.runtime.temporal.io import Arrival, ConversationInput, JobParams, TicketRef
from tests.test_the_one_door import (  # noqa: F401 — the fixture, imported to be requested here
    ALICE,
    BOB,
    QUICK,
    _answer,
    _message,
    _until,
    registry,
)

pytestmark = pytest.mark.owns_its_engine

ASKED = "the pumpernickel merger closes in march"
ANSWERED = "the rutabaga audit is already signed"


def _converter():
    """The data converter the factory makes its own clients with."""
    try:
        from beeverforge.runtime.temporal import sealing
    except ImportError:
        return pydantic_data_converter
    return sealing.data_converter()


@pytest.fixture(autouse=True)
def _a_keys_folder_of_its_own_read_afresh(monkeypatch, tmp_path):
    monkeypatch.setenv(sealed.KEYS_ENV, str(tmp_path / "keys"))
    try:
        from beeverforge.runtime.temporal import sealing
    except ImportError:
        return
    monkeypatch.setattr(sealing, "_KEY", None)


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.fixture
def role(monkeypatch):
    """The engine behind the worker's real turn: what it was asked, and an answer to plant."""
    from beeverforge.product import module as module_mod

    heard: list[str] = []
    files: list[list] = []

    def turn(project, message, *, partial=None, **_kw):
        heard.append(message.text)
        files.append([dict(f) for f in message.attachments])
        if partial is not None:
            partial(ANSWERED)
        return [Reply(text=f"{ANSWERED}: {message.text}", in_reply_to=message.id,
                      conversation=message.conversation, addressed_to=message.speaker)]

    monkeypatch.setattr(engine, "turn", turn)
    monkeypatch.setattr(module_mod, "ProductModule", lambda project, *, via="": object())
    turn.heard, turn.files = heard, files
    return turn


def _client(env, converter) -> Client:
    return Client(**{**env.client.config(), "data_converter": converter})


def _conversing(client, **kw) -> Worker:
    return Worker(client, task_queue=TASK_QUEUE, workflows=[ConversationWorkflow],
                  activities=[conversation_turn, conversation_overheard, conversation_report], **kw)


async def _send(client, message, project) -> door.Ack:
    ack = await door.receive(message, project=project, client=client, settings=QUICK)
    assert ack.accepted, ack.reason
    return ack


async def _wait(client, ack) -> list[str]:
    replies = await door.wait(ack, client=client, bound=15.0)
    assert replies is not None, f"{ack.id} was never answered"
    return [r.text for r in replies]


async def _raw(client, wid: str) -> bytes:
    """The history's events as the engine keeps them: no payload is decoded."""
    history = await client.get_workflow_handle(wid).fetch_history()
    return b"".join(event.SerializeToString() for event in history.events)


async def _shown(client, ack, conversation="sala") -> str:
    got = await door.watch(client, ack.workflow_id, 0)
    from beeverforge.product import engine_words

    return str(engine_words.open_watched(got, ack.product, conversation)["entries"])


@pytest.mark.parametrize("converter", ["the conversation's key alone", "the factory's converter"])
async def test_a_conversation_is_nowhere_readable_in_its_history_and_still_answers(
        env, registry, role, converter, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    client = env.client if converter.startswith("the conversation") else _client(env, _converter())
    report = {"id": "f1", "name": "kohlrabi-salaries.xlsx", "type": "text/csv", "size": 3}
    async with _conversing(client):
        ack = await _send(client, _message(ASKED, speaker=ALICE).model_copy(
            update={"attachments": (report,)}), registry["books"])
        said = await _wait(client, ack)
        # a room's line to somebody else is kept by an activity, and is as sealed
        aside = await _send(client, _message("the turnip memo stays with us", speaker=BOB,
                                             mentions_role=False), registry["books"])
        await _until(lambda: True)
        shown = await _shown(client, ack)
        history = await client.get_workflow_handle(ack.workflow_id).fetch_history()
        for _ in range(200):
            if sum(e.HasField("activity_task_completed_event_attributes")
                   for e in history.events) >= 2:
                break
            await asyncio.sleep(0.05)
            history = await client.get_workflow_handle(ack.workflow_id).fetch_history()
        raw = await _raw(client, aside.workflow_id)

    from beeverforge.memory import transcript

    assert "the turnip memo stays with us" in [
        turn.text for turn in transcript.of_conversation(registry["books"], "sala",
                                                          overheard=True)]
    assert role.heard == [ASKED] and role.files == [[report]]
    assert said == [f"{ANSWERED}: {ASKED}"]
    assert ASKED in shown and ANSWERED in shown and "kohlrabi-salaries.xlsx" in shown
    for planted in (ASKED, ANSWERED, "kohlrabi", "turnip memo"):
        assert planted.encode() not in raw, planted
    if converter.startswith("the factory"):
        assert ALICE.encode() not in raw, "a payload is readable"


async def test_a_long_message_and_a_burst_reach_the_role_exactly_as_written(
        env, registry, role):  # noqa: F811
    """The workflow joins a speaker's burst and keeps the first `HEARD_CHARS` of a message for the
    room: it does both on the sealed strings, and neither loses a word of what is answered."""
    long = "A first paragraph.\n\nçã " * 400 + "THE END"
    async with _conversing(env.client):
        first = await _send(env.client, _message(long, speaker=ALICE), registry["books"])
        second = await _send(env.client, _message("and one more thing", speaker=ALICE),
                             registry["books"])
        await _wait(env.client, second)
        shown = (await door.watch(env.client, first.workflow_id, 0))["entries"]
        from beeverforge.product import engine_words

        opened = engine_words.open_watched({"entries": shown}, first.product, "sala")["entries"]

    assert role.heard == [f"{long}\n\nand one more thing"]
    assert engine_words.HEARD_CHARS == HEARD_CHARS
    kept = opened[0]["text"].removesuffix(engine_words.CUT_MARK)
    assert long.startswith(kept) and len(kept.encode()) > 2900 and len(shown[0]["text"]) <= \
        HEARD_CHARS


async def test_a_message_of_six_thousand_characters_is_shown_with_a_mark_that_it_was_cut(
        env, request, role):
    """The display copy of a long message says it was cut and where the whole is read; the engine
    still holds nothing of it readable, and a short message carries no mark."""
    from beeverforge.product import engine_words

    books = request.getfixturevalue("registry")["books"]
    long = ("word " * 1200).strip() + " THE END"
    async with _conversing(env.client):
        first = await _send(env.client, _message(long, speaker=ALICE), books)
        second = await _send(env.client, _message("short one", speaker=BOB), books)
        await _wait(env.client, second)
        shown = (await door.watch(env.client, first.workflow_id, 0))["entries"]
        opened = engine_words.open_watched({"entries": shown}, first.product, "sala")["entries"]
        raw = repr(shown).encode()

    assert len(long) > 6000 - 10
    assert b"word word" not in raw
    texts = [e["text"] for e in opened if e.get("type") == "said"]
    text = next(t for t in texts if t.startswith("word word"))
    assert engine_words.CUT_MARK in text and "transcript" in text
    assert "THE END" not in text
    assert "short one" in texts


def _in_the_room(product: str, text: str, *, by_an_older_worker: bool = False) -> str:
    """`text` as the workflow keeps it for the room and as whoever watches the room is shown it."""
    from beeverforge.product import engine_words

    kept = ConversationWorkflow(ConversationInput(product=product, conversation="sala"))
    kept._hear(Arrival(project=product, conversation="sala", id="m", speaker=ALICE,
                       text=engine_words.seal_text(product, "sala", text)))
    [entry] = kept._heard
    if by_an_older_worker:
        del entry["cut"]
    [shown] = engine_words.open_watched({"entries": [entry]}, product, "sala")["entries"]
    return shown["text"]


def test_a_cut_entry_of_an_older_worker_opens_as_it_did(request):
    """An entry that was cut and does not say so: what is left of it is shown, with no mark."""
    product = product_key(request.getfixturevalue("registry")["books"])
    long = "word " * 1200

    shown = _in_the_room(product, long, by_an_older_worker=True)

    assert long.startswith(shown) and 2_900 < len(shown) < len(long)


@pytest.mark.parametrize("sealing", ["on", "off"])
def test_a_message_is_marked_as_cut_from_the_first_character_that_is_not_shown(
        request, monkeypatch, sealing):
    from beeverforge.product import engine_words

    product = product_key(request.getfixturevalue("registry")["books"])
    monkeypatch.setenv("BEEVERFORGE_SEAL", sealing)
    fits = engine_words.HEAD_BYTES if sealing == "on" else HEARD_CHARS

    assert _in_the_room(product, "x" * fits) == "x" * fits
    assert _in_the_room(product, "x" * (fits + 1)) == "x" * fits + engine_words.CUT_MARK


async def test_a_deleted_conversation_opens_nowhere_and_stops_no_other(
        env, registry, role):  # noqa: F811
    client = _client(env, _converter())
    async with _conversing(client):
        ack = await _send(client, _message(ASKED, speaker=ALICE, conversation="gone"),
                          registry["books"])
        assert await _wait(client, ack)
        other = await _send(client, _message("still here", speaker=BOB, conversation="kept"),
                            registry["books"])
        await _wait(client, other)

        assert sealed.forget(product_key(registry["books"]), "gone")

        assert await door.wait(ack, client=client, bound=15.0) == []
        assert ASKED not in await _shown(client, ack, "gone")
        assert "still here" in await _shown(client, other, "kept")
        history = await client.get_workflow_handle(ack.workflow_id).fetch_history()
        # even with the installation's key, what the history holds of it says nothing
        opened = []
        codec = client.data_converter.payload_codec
        for event in history.events:
            for field, value in event.ListFields():
                if not field.name.endswith("_attributes"):
                    continue
                for name in ("input", "result"):
                    if name in value.DESCRIPTOR.fields_by_name and value.HasField(name):
                        opened += await codec.decode(getattr(value, name).payloads)
        again = await _send(client, _message("a new one", speaker=ALICE, conversation="gone"),
                            registry["books"])
        assert await _wait(client, again)

    assert opened, "nothing was read from the history"
    for planted in (ASKED, ANSWERED):
        assert not any(planted.encode() in p.data for p in opened), planted


def test_a_file_of_before_a_deletion_does_not_silence_what_is_said_after_it(registry):  # noqa: F811
    """The workflow joins what one person said, so a turn may hold both."""
    from beeverforge.product import engine_words

    product = product_key(registry["books"])

    def sent(text, name):
        return (engine_words.seal_text(product, "sala", text),
                engine_words.seal_attachments(product, "sala", [{"id": name, "name": name}]))

    before, old = sent("the old question", "old.pdf")
    assert sealed.forget(product, "sala")
    after, new = sent("the new question", "new.pdf")

    opener = sealed.Opener(product, "sala")
    assert engine_words.open_text(opener, f"{before}\n\n{after}") == "the new question"
    assert [f["name"] for f in engine_words.open_attachments(opener, old + new)] == ["new.pdf"]


@pytest.mark.parametrize("sealed_when_said", [True, False])
async def test_a_conversation_deleted_while_it_is_answered_keeps_nothing_of_the_answer(
        env, registry, role, monkeypatch, sealed_when_said):  # noqa: F811
    """No new key is made for the late answer nor for the words shown while it is written."""
    product, answer = product_key(registry["books"]), engine.turn

    def deleted_meanwhile(project, message, *, partial=None, **kw):
        assert sealed.forget(product, "gone")
        return answer(project, message, partial=partial, **kw)

    monkeypatch.setattr(engine, "turn", deleted_meanwhile)
    client = _client(env, _converter())
    async with _conversing(client):
        if not sealed_when_said:            # as the version before handed it to the engine
            monkeypatch.setattr(door, "_sealed_words", lambda arrival, product, **_: arrival)
        ack = await _send(client, _message(ASKED, speaker=ALICE, conversation="gone"),
                          registry["books"])
        assert await _wait(client, ack) == []
        assert ANSWERED not in await _shown(client, ack, "gone")

    assert role.heard == [ASKED]
    assert not sealed._key_path(sealed._scope(product), "gone").exists()


@pytest.mark.parametrize("sent", ["a message", "a long message", "a burst", "a file alone"])
def test_a_turn_makes_no_key_for_a_conversation_deleted_since_it_was_opened(registry, sent):  # noqa: F811
    from beeverforge.product import engine_words
    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import TurnInput

    product = product_key(registry["books"])
    text = engine_words.seal_text(product, "gone", ASKED * (200 if sent == "a long message" else 1))
    files = engine_words.seal_attachments(product, "gone", [{"id": "f", "name": "f.pdf"}])
    if sent == "a burst":
        text = f"{text}\n\n{text}"
    turn = TurnInput(product=product, project="books", conversation="gone", id="m", speaker=ALICE,
                     text="" if sent == "a file alone" else text,
                     attachments=files if sent == "a file alone" else [])
    assert sealed.forget(product, "gone")

    assert activities._keyed(turn)

    assert not sealed._key_path(product, "gone").exists()


async def test_a_late_answer_makes_no_key_for_a_conversation_deleted_as_it_is_reported(
        registry, monkeypatch):  # noqa: F811
    from beeverforge.product import engine_words
    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import ReportInput

    product, opened = product_key(registry["books"]), engine_words.open_replies
    late = ReportInput(project="books", conversation="gone", id="m:late", in_reply_to="m",
                       replies=engine_words.seal_replies(product, "gone", [
                           Reply(text=ANSWERED, conversation="gone").model_dump(mode="json")]))

    def deleted_meanwhile(opener, replies):
        found = opened(opener, replies)
        sealed.forget(product, "gone")
        return found

    monkeypatch.setattr(engine_words, "open_replies", deleted_meanwhile)
    monkeypatch.setattr(activities, "engine_client", lambda: None)

    with pytest.raises(RuntimeError, match="refused the late answer"):
        await conversation_report(late)

    assert not sealed._key_path(product, "gone").exists()
    assert (await conversation_report(late))["accepted"]    # tried again: nothing is left to say


async def test_a_conversation_started_before_the_upgrade_goes_on_after_it(
        env, registry, role, monkeypatch):  # noqa: F811
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")          # the version before: nothing sealed
    async with _conversing(env.client, max_cached_workflows=0):
        old = await _send(env.client, _message(ASKED, speaker=ALICE), registry["books"])
        await _wait(env.client, old)
    assert ASKED.encode() in await _raw(env.client, old.workflow_id)
    monkeypatch.delenv(sealed.SWITCH_ENV)
    client = _client(env, _converter())
    before = (await client.get_workflow_handle(old.workflow_id).describe()).run_id

    async with _conversing(client, max_cached_workflows=0):    # replays what was written readable
        new = await _send(client, _message("the second question", speaker=ALICE),
                          registry["books"])
        said = await _wait(client, new)
        first = await _wait(client, old)
        shown = await _shown(client, new)

    assert said == [f"{ANSWERED}: the second question"] and first == [f"{ANSWERED}: {ASKED}"]
    assert ASKED in shown and "the second question" in shown
    assert b"the second question" not in await _raw(client, new.workflow_id)
    assert (await client.get_workflow_handle(old.workflow_id).describe()).run_id == before


async def test_a_jobs_inputs_its_title_and_its_memo_are_not_readable(env):
    from beeverforge.runtime.temporal.workflow import JobWorkflow

    @activity.defn(name="fetch_ticket_title")
    async def title(ref: TicketRef) -> str:
        return "rename the rhubarb ledger"

    client = _client(env, _converter())
    handle = await client.start_workflow(
        JobWorkflow.run, JobParams(project="books", issue="7", another_pass="the parsnip total"),
        id="beeverforge-books-7", task_queue=TASK_QUEUE)
    async with Worker(client, task_queue=TASK_QUEUE, workflows=[JobWorkflow], activities=[title]):
        for _ in range(200):
            if await (await handle.describe()).memo():
                break
            await asyncio.sleep(0.05)
        memo = await (await handle.describe()).memo()
        raw = await _raw(client, handle.id)
        await handle.terminate()

    assert memo == {"title": "rename the rhubarb ledger"}
    assert b"rhubarb" not in raw and b"parsnip" not in raw


@workflow.defn(name="Refuses")
class _Refuses:
    @workflow.run
    async def run(self) -> None:
        await workflow.execute_activity(
            "refuse", start_to_close_timeout=timedelta(seconds=10),
            retry_policy=RetryPolicy(maximum_attempts=1))


async def test_a_failure_says_nothing_readable_and_its_caller_still_reads_it(env):
    @activity.defn(name="refuse")
    async def refuse() -> None:
        raise ApplicationError("the radish clause is void", {"clause": "the radish annex"})

    client = _client(env, _converter())
    async with Worker(client, task_queue=TASK_QUEUE, workflows=[_Refuses], activities=[refuse],
                      workflow_runner=UnsandboxedWorkflowRunner()):
        handle = await client.start_workflow("Refuses", id="refuses", task_queue=TASK_QUEUE)
        with pytest.raises(Exception) as lost:
            await handle.result()
        raw = await _raw(client, handle.id)

    assert "radish clause" in str(lost.value.cause.cause)
    assert b"radish" not in raw


async def test_what_a_running_step_says_of_itself_is_not_readable(env):
    done = asyncio.Event()

    @activity.defn(name="refuse")
    async def beats() -> None:
        activity.heartbeat("the turnip round")
        await done.wait()

    client = _client(env, _converter())
    async with Worker(client, task_queue=TASK_QUEUE, workflows=[_Refuses], activities=[beats],
                      workflow_runner=UnsandboxedWorkflowRunner()):
        handle = await client.start_workflow("Refuses", id="beats", task_queue=TASK_QUEUE)
        kept = []
        for _ in range(200):
            pending = (await handle.describe()).raw_description.pending_activities
            if kept := [p for one in pending for p in one.heartbeat_details.payloads]:
                break
            await asyncio.sleep(0.05)
        done.set()
        await handle.result()

    assert kept and not any(b"turnip" in p.SerializeToString() for p in kept)
    [read] = await client.data_converter.decode(kept)
    assert read == "the turnip round"


async def test_with_the_switch_off_the_engine_holds_what_it_always_held(monkeypatch):
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    value = {"text": ASKED}
    converter = _converter()

    assert await converter.encode([value]) == await pydantic_data_converter.encode([value])
    assert converter.failure_converter_class is pydantic_data_converter.failure_converter_class
    assert not sealed.sealing_on() and not (sealed.keys_dir() / "installation.key").exists()

    monkeypatch.delenv(sealed.SWITCH_ENV)
    written = await _converter().encode([value])
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    assert ASKED.encode() not in written[0].data
    assert await _converter().decode(written) == [value], "off must still read what is sealed"


async def test_what_was_sealed_opens_after_the_key_moves_to_one_the_operator_names(monkeypatch):
    from beeverforge.runtime.temporal import sealing

    written = await _converter().encode([ASKED])
    monkeypatch.setenv(sealed.SECRET_NAME, "an operator's own secret, long enough")
    monkeypatch.setattr(sealing, "_KEY", None)          # the next process
    fresh = await _converter().encode(["after the move"])

    assert not (sealed.keys_dir() / "installation.key").exists()
    assert await _converter().decode([*written, *fresh]) == [ASKED, "after the move"]


@pytest.mark.parametrize("text", ["bf1: see the notes. Thanks", "bf1:QUJD.QUJD. And so on"])
def test_a_message_that_looks_sealed_is_shown_to_the_room_whole(registry, monkeypatch, text):  # noqa: F811
    from beeverforge.product import engine_words

    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    product = product_key(registry["books"])
    sent = engine_words.seal_text(product, "sala", text)

    shown = engine_words.open_watched({"entries": [{"type": "said", "text": sent}]}, product, "sala")

    assert shown["entries"][0]["text"] == text


async def test_a_worker_whose_keys_folder_cannot_be_written_says_so(monkeypatch):
    import errno

    from beeverforge.runtime.temporal import worker

    def read_only(path, data):
        raise OSError(errno.EROFS, "Read-only file system", str(path))

    monkeypatch.setattr(sealed, "_write", read_only)

    with pytest.raises(SystemExit) as stopped:
        await worker.born()
    assert "keys folder" in str(stopped.value) and "Read-only" in str(stopped.value)


async def test_a_process_without_its_key_seals_nothing_and_a_worker_does_not_start(monkeypatch):
    from beeverforge.runtime.temporal import worker

    monkeypatch.setenv(sealed.SECRET_NAME, "short")
    reached: list[str] = []

    async def connect(**_kw):
        reached.append("engine")
        raise AssertionError("the worker went on to the engine")

    monkeypatch.setattr(worker, "connect_at_birth", connect)

    with pytest.raises(sealed.NoInstallationKey):
        await _converter().encode([ASKED])
    with pytest.raises(SystemExit) as stopped:
        await worker.born()
    assert "16 characters" in str(stopped.value) and reached == []
