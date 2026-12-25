"""A person's conversations with the product role: what they call them, and deleting one (#335).

A NAME IS THE PERSON'S, NOT THE CONVERSATION'S. A conversation is titled by the first thing its
person asked (`actions/catalog.py::_session_title`) until they name it; the name they give is kept
per product, in a file of that person's alone — named by a digest of their key
(`speaker.sealed`), so the file's name says nobody's — and read only for them.

DELETING IS ERASING, NOT HIDING. A person who deletes a conversation expects what they said in it
to be gone — from their list, and from what the role remembers. The words live in four places,
and each is told:

    the transcript         each line written again with no text (`transcript.erase`)
    the project's memory   the recall index drops its lines (`recall.forget_conversation`)
    the product's index    its lines leave the hybrid index (`Index.forget_conversation`)
    the search record      the searches made in it, whose queries were its words
    its files              each one's claim dropped, and a file no other conversation holds
                           erased, bytes and all (`attachments.forget_conversation`)
    its plan               the requirement titles the role laid out in it (`plans`, #485)
    its session            the role's home for it (the harness's own transcript, the last message
                           it was told, what its tools did), its ground and its proposals
                           (`roles.places.forget`)
    the summaries of a     taken out of the context repository by the next round that writes them
    private one            (`take_summaries_out`, ADR-0070); that repository's history keeps them,
                           and the person is told so

WHAT THE CONVERSATION ALREADY BECAME STAYS: a requirement it drafted, a decision it recorded, a
fact it taught, a card it opened — those are the product's now, written with a person's yes, and
the deletion says so rather than pretending otherwise. The ROOM is everybody's and is never deleted
by one of them; one's own private conversations are, by their owner alone — the first one included —
and a SHARED conversation (`product/shared.py`, #1029) by the person who opened it and the
product's admins. A proposal still waiting in the conversation is dropped with it, unrecorded:
nothing was written.

SHARING A PRIVATE CONVERSATION IS ITS OWN VERB (#1023, `share`): the lines move to a shared
conversation, and the private ones are erased.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("beeverforge.product.sessions")

#: The longest name a person may give a conversation.
MAX_TITLE = 80
#: How the person's first conversation — the one with no session id — is keyed in their names.
FIRST = "_first"
#: How long a deletion waits for each store's lock before it says it could not finish.
WAIT_SECONDS = 10.0


def _names_file(key: str, owner: str) -> Path:
    from beeverforge.paths import product_state_dir
    from beeverforge.product.speaker import sealed

    return product_state_dir(key) / "sessions" / f"{sealed(owner)}.json"


def _slot(session: str) -> str:
    return session or FIRST


def clean_title(title: str) -> str:
    """A name as a person may give one: one line, no control characters, at most `MAX_TITLE`."""
    flat = re.sub(r"[\x00-\x1f\x7f]+", " ", str(title or ""))
    return re.sub(r"\s+", " ", flat).strip()[:MAX_TITLE].strip()


def titles(key: str, owner: str) -> dict[str, str]:
    """`session id → name` for the conversations `owner` named — "" is their first one."""
    path = _names_file(key, owner)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    names = data.get("titles") if isinstance(data, dict) else None
    if not isinstance(names, dict):
        return {}
    return {("" if k == FIRST else str(k)): str(v) for k, v in names.items() if str(v).strip()}


def _write(key: str, owner: str, names: dict[str, str]) -> None:
    from beeverforge.util.filelock import lock_beside, replace_atomically

    path = _names_file(key, owner)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = lock_beside(path)
    lock.acquire(timeout=WAIT_SECONDS)
    try:
        replace_atomically(path, json.dumps(
            {"titles": {_slot(k): v for k, v in sorted(names.items())}},
            ensure_ascii=False, sort_keys=True))
    finally:
        lock.release()


def rename(key: str, owner: str, session: str, title: str) -> str:
    """Name `owner`'s conversation `session` — the name as kept, "" when it was cleared (the
    conversation is then titled by its first question again)."""
    name = clean_title(title)
    names = titles(key, owner)
    if name:
        names[session] = name
    else:
        names.pop(session, None)
    _write(key, owner, names)
    return name


#: What a deletion leaves, in the words the page shows beside the confirmation: the conversation's
#: words go, and what it already became in the product — written with a person's yes — stays.
ERASED = ("the lines said in it", "what the role remembered of it", "its place in the product's "
          "index and the searches made in it", "its files", "the plan laid out in it",
          "a proposal still waiting in it, which was never recorded", "its name")
STAYS = ("requirements it drafted and a person confirmed", "decisions it recorded",
         "facts it taught the product", "cards it opened", "documents filed from it")
#: What a PRIVATE one adds where the product has a context repository (ADR-0070), said of whatever
#: summary there is: whether there is one is in the repository, and a deletion does not wait for it.
SUMMARY_ERASED = ("any summary made of it, from the product's repository, at the factory's next "
                  "round")
SUMMARY_STAYS = "such a summary in the history of that repository, with the names withheld"


@dataclass(frozen=True)
class Deleted:
    """What deleting one conversation erased, store by store — and whether every line of it was
    within reach (`complete`), which is what the person is told. `erased` and `stays` are the two
    lists the page shows BEFORE and AFTER the click: what goes, and what the conversation already
    became in the product and so does not."""

    lines: int
    remembered: int
    indexed: int
    searches: int
    complete: bool
    #: the entries of the role's memory distilled from it (`memory/people.py`)
    memories: int = 0
    #: whether any summary of it in the product's repository goes too (a private one's)
    summarised: bool = False
    erased: tuple[str, ...] = ERASED
    stays: tuple[str, ...] = STAYS


def delete(project, *, conversation: str) -> Deleted:
    """Erase `conversation` — see the module's table. The caller has already decided the caller may
    (one's own private one, or a shared one the caller opened or administers; the room never).
    RAISES `filelock.Waited` when a store stayed locked past the wait, and what the role's memory
    store raised (after every other erasure ran): a deletion that did not run everywhere is never
    reported as done."""
    from beeverforge.memory import sealed, thread, transcript
    from beeverforge.memory.recall import forget_conversation as forget_remembered
    from beeverforge.paths import project_memory_dir
    from beeverforge.product import shared
    from beeverforge.product.conversation import is_private, owner_of, session_of
    from beeverforge.product.index.retrieval import forget_conversation as forget_searches
    from beeverforge.product.index.store import Index
    from beeverforge.product.key import product_key
    from beeverforge.roles import places

    key = product_key(project)
    # A TURN THAT IS RUNNING FIRST: erasing takes a while, and one that ended meanwhile recorded
    # its reply into the conversation being erased
    places.deleting(project, conversation)
    lines, complete = transcript.erase(project, thread=conversation)
    from beeverforge.memory import people

    # THE ROLE'S MEMORY OF IT FIRST (ADR-0060): the events are the source the index folds its
    # memory items from, so the source goes before the index that would be rebuilt from it
    # ...and a failure of it never leaves the other erasures undone: it is said by name, the
    # rest runs, and it is raised at the end - a deletion that did not run everywhere is never
    # reported as done
    memories, memory_failed = 0, None
    try:
        memories = people.forget_conversation(project, conversation)
    except Exception as exc:  # noqa: BLE001 - raised below, after the other erasures
        memory_failed = exc
        log.warning("BEEVERFORGE_PRODUCT_MEMORY_NOT_ERASED product=%s conversation=%s (%s) - the "
                    "other erasures go on and this is raised when they are done",
                    key, conversation, str(exc)[:160])
    summaries = thread.forget(project, conversation)
    remembered = forget_remembered(str(getattr(project, "name", "") or ""), conversation,
                                   index_dir=project_memory_dir(project))
    indexed = Index(key).forget_conversation(conversation, wait=WAIT_SECONDS)
    searches = forget_searches(key, conversation)
    from beeverforge.product.attachments import forget_conversation as forget_files

    files = forget_files(key, conversation)
    from beeverforge.product.plans import forget_conversation as forget_plan

    planned = forget_plan(project, conversation)
    dropped = _drop_what_waits(project, conversation)
    # THE SESSION THE ROLE HELD FOR IT: its transcript, its last message, its proposals. Left, the
    # next message under the same key went on with everything the person was told was erased.
    session_failed = None
    try:
        places.forget(project, conversation)
    except Exception as exc:  # noqa: BLE001 - raised below, after the other erasures
        session_failed = exc
    if is_private(conversation):
        owner = owner_of(conversation)
        names = titles(key, owner)
        if names.pop(session_of(conversation), None) is not None:
            _write(key, owner, names)
    else:
        shared.forget(key, conversation)
    log.warning("BEEVERFORGE_PRODUCT_CONVERSATION_DELETED product=%s lines=%d summaries=%d "
                "remembered=%d indexed=%d searches=%d files=%d plans=%d waiting=%d memories=%d "
                "complete=%s",
                key, lines, summaries, remembered, indexed, searches, files, planned, dropped,
                memories, complete)
    # ITS KEY, LAST OF ITS STORES (ADR-0070): they were asked to forget, and what any copy of them
    # still holds opens nowhere once the key is gone
    sealed.forget(key, conversation)
    # AFTER THE KEY: a note that cannot be written raises, and must not keep the key from going
    summarised = _its_summaries_go(project, conversation)
    if memory_failed is not None:
        raise memory_failed
    if session_failed is not None:
        raise session_failed
    return Deleted(lines=lines, remembered=remembered, indexed=indexed, searches=searches,
                   complete=complete, memories=memories, summarised=summarised,
                   erased=(*ERASED, SUMMARY_ERASED) if summarised else ERASED,
                   stays=(*STAYS, SUMMARY_STAYS) if summarised else STAYS)


def _summaries_file(key: str) -> Path:
    from beeverforge.paths import product_state_dir

    return product_state_dir(key) / "summaries-to-take-out.json"


def _to_take_out(path: Path) -> set[str]:
    """The digests noted in `path`. A file that is there and cannot be read RAISES: read as none
    noted, the next note would write over what it holds."""
    try:
        return {str(d) for d in json.loads(path.read_text(encoding="utf-8"))}
    except FileNotFoundError:
        return set()


def _note(key: str, change) -> None:
    from beeverforge.util.filelock import lock_beside, replace_atomically

    path = _summaries_file(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = lock_beside(path)
    lock.acquire(timeout=WAIT_SECONDS)
    try:
        replace_atomically(path, json.dumps(sorted(change(_to_take_out(path)))))
    finally:
        lock.release()


def _its_summaries_go(project, conversation: str) -> bool:
    """Note that a private conversation's summaries leave the context repository; whether it has
    one to leave. Only noted here: a person's click does not wait for a repository, and one that
    is away does not keep their words from being erased. A room's summary, or a shared
    conversation's, is the project's reading, whoever spoke, and stays."""
    from beeverforge.product.conversation import is_private
    from beeverforge.product.index.items import conversation_digest
    from beeverforge.product.key import product_key

    if not is_private(conversation) or not str(
            getattr(getattr(project, "product", None), "docs_repo", "") or ""):
        return False
    _note(product_key(project), lambda kept: kept | {conversation_digest(conversation)})
    return True


def take_summaries_out(project, *, module) -> int:
    """The summaries of the private conversations deleted since, taken out of the context
    repository; how many went. RUN BY THE ROUND THAT WRITES THEM, BEFORE IT WRITES ANY
    (`activities._do_distil_conversations`): one deleted while a model was reading it is noted, and
    what that round still wrote goes at the next. RAISES when the repository could not be written:
    what is noted stays noted, nothing is written in that round, and the next asks again."""
    from beeverforge.product.key import product_key

    key = product_key(project)
    noted = _to_take_out(_summaries_file(key))
    if not noted:
        return 0
    gone = module.forget_the_distillates_of(noted)
    _note(key, lambda kept: kept - noted)
    log.info("BEEVERFORGE_PRODUCT_SUMMARIES_TAKEN_OUT product=%s conversations=%d summaries=%d",
             key, len(noted), gone)
    return gone


def _drop_what_waits(project, conversation: str) -> int:
    """A proposal staged in a conversation that is gone has nobody to answer it: dropped from this
    process's staging, and its rows closed in the store so nobody writes to it again
    (`staging.forget_conversation`). How many."""
    from beeverforge.product import staging

    dropped = 0
    try:
        if staging.forget(conversation) is not None:
            dropped += 1
        dropped += staging.forget_conversation(project, conversation)
    except Exception as exc:  # noqa: BLE001 — the deletion stands; the log says what stayed
        log.warning("BEEVERFORGE_PRODUCT_STAGING_NOT_DROPPED product=%s conversation=%s (%s)",
                    getattr(project, "name", "?"), conversation, exc)
    return dropped


@dataclass(frozen=True)
class Shared:
    """What sharing a private conversation did — the new conversation, and how many lines moved."""

    thread: str
    lines: int
    files: int
    private_erased: bool


def share(project, *, conversation: str, name: str, by: str) -> Shared:
    """Share `by`'s private `conversation` with the project (#1023): its lines are written under
    a new shared conversation called `name`, its files and plan follow, and the private lines are
    erased — one conversation, never a copy that goes on privately beside the shared one.

    The caller has decided `conversation` is `by`'s own and that nothing waits in it. RAISES when a
    store could not be written: the registry entry and the copy are taken back, and the private
    conversation is untouched (its plan and its files go back to it too). If only the erasure of
    the private lines fails afterwards, the share stands and `private_erased` says so — the lines
    are then in both places and an operator is told by the log."""
    from beeverforge.memory import sealed, thread, transcript
    from beeverforge.memory.recall import forget_conversation as forget_remembered
    from beeverforge.paths import project_memory_dir
    from beeverforge.product import attachments, plans, shared
    from beeverforge.product.conversation import owner_of, session_of
    from beeverforge.product.index.retrieval import forget_conversation as forget_searches
    from beeverforge.product.index.store import Index
    from beeverforge.product.key import product_key
    from beeverforge.roles import places

    key = product_key(project)
    item = shared.create(key, name=name, by=by, from_private=True)
    try:
        lines = transcript.move(project, source=conversation, target=item.key)
        files = attachments.move_conversation(key, conversation, item.key)
        plans.move_conversation(project, conversation, item.key)
    except Exception:
        log.warning("BEEVERFORGE_PRODUCT_CONVERSATION_NOT_SHARED product=%s", key, exc_info=True)
        # EVERY STORE THE SHARE TOUCHED IS TAKEN BACK, EACH ON ITS OWN: the plan too (a move that
        # wrote and then failed leaves it under the new key), and a step that fails does not hide
        # the ones after it. Moving back what never moved is a no-op, so no step asks whether its
        # forward move ran. The first error still reaches the caller.
        for step, undo in (
                ("plan", lambda: plans.move_conversation(project, item.key, conversation)),
                ("files", lambda: attachments.move_conversation(key, item.key, conversation)),
                ("lines", lambda: transcript.erase(project, thread=item.key)),
                ("entry", lambda: shared.forget(key, item.key)),
                ("key", lambda: sealed.forget(key, item.key))):
            try:
                undo()
            except Exception:  # noqa: BLE001 — said, and the rest of the rollback goes on
                log.warning("BEEVERFORGE_PRODUCT_SHARE_NOT_ROLLED_BACK product=%s step=%s "
                            "shared=%s", key, step, item.key, exc_info=True)
        raise
    erased = True
    try:
        transcript.erase(project, thread=conversation)
        from beeverforge.memory import people

        people.forget_conversation(project, conversation)
        thread.forget(project, conversation)
        forget_remembered(str(getattr(project, "name", "") or ""), conversation,
                          index_dir=project_memory_dir(project))
        Index(key).forget_conversation(conversation, wait=WAIT_SECONDS)
        forget_searches(key, conversation)
        places.forget(project, conversation)    # the private session: it held every word of it
        _drop_what_waits(project, conversation)  # what ended in it is told nowhere
        owner = owner_of(conversation)
        names = titles(key, owner)
        if names.pop(session_of(conversation), None) is not None:
            _write(key, owner, names)
        sealed.forget(key, conversation)    # everything of it lives under the new one now
        _its_summaries_go(project, conversation)  # they were made for its person alone
    except Exception:  # noqa: BLE001 — the share stands; the log says what stayed behind
        erased = False
        log.warning("BEEVERFORGE_PRODUCT_PRIVATE_LINES_NOT_ERASED product=%s shared=%s", key,
                    item.key, exc_info=True)
    log.warning("BEEVERFORGE_PRODUCT_CONVERSATION_SHARED product=%s shared=%s lines=%d files=%d "
                "private_erased=%s", key, item.key, lines, files, erased)
    return Shared(thread=item.key, lines=lines, files=files, private_erased=erased)


def forget_names(key: str) -> int:
    """Every name anybody gave a conversation of the product, deleted — and how many people's
    files went (#453, `beeverforge project forget`). A name is a person's words about their own
    conversation; `delete` drops the one of the conversation it erases, and this is the same for
    every conversation at once. Under each file's own lock, as `_write` takes it; RAISES on a
    lock or a file that will not be had."""
    from beeverforge.paths import product_state_dir
    from beeverforge.product import shared
    from beeverforge.util.filelock import lock_beside

    gone = 1 if shared.forget_product(key) else 0  # the registry of shared conversations
    folder = product_state_dir(key) / "sessions"
    if not folder.is_dir():
        return gone
    for one in sorted(folder.glob("*.json")):
        lock = lock_beside(one)
        lock.acquire(timeout=WAIT_SECONDS)
        try:
            one.unlink(missing_ok=True)
        finally:
            lock.release()
        gone += 1
    return gone


__all__ = ["ERASED", "FIRST", "MAX_TITLE", "STAYS", "Deleted", "Shared", "clean_title", "delete",
           "forget_names", "rename", "share", "titles"]
