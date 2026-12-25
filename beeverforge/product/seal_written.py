"""What an installation wrote before what a person says rested sealed, sealed now (ADR-0070).

ONE WALK, TWO USES. `walk` goes place by place over every product: without `act` it only counts
what rests readable and what rests sealed; with it, each readable thing is sealed by the function
its own store writes with, read back, and only then removed. What fails stays readable, is counted
and is named, and the next run takes it up again.

NO WORD OF A PERSON'S IS IN ANY LINE THIS SAYS: a conversation is named by its digest.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import shutil
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from beeverforge.memory import messages, recall, sealed, thread, transcript
from beeverforge.paths import journal_stem, project_memory_dir
from beeverforge.product import attachments, case
from beeverforge.product.index import retrieval, sync
from beeverforge.product.index.items import conversation_digest
from beeverforge.product.index.store import Index
from beeverforge.roles import at_rest, desk, news, places, waiting

log = logging.getLogger("beeverforge.product.seal_written")

(LINES, SUMMARIES, PROPOSALS, DRAFTS, TERMS, QUESTIONS, FILES, HOMES, LAID, INDEX, SEARCHES,
 RECALL, CASES) = PLACES = (
    "record lines", "conversation summaries", "waiting proposals", "drafts kept for a yes",
    "proposal terms", "card questions held", "files sent", "session homes",
    "files laid beside a session", "search index lines", "searches recorded",
    "recall index files", "intake cases")

#: A token the staging layer makes (`staging.proposal_token`): the key, and the proposal's print.
_STAGED = re.compile(r"\|[0-9a-f]{12}$")
#: A home whose name carries a digest of its conversation's: the name cannot be read off it.
_DIGESTED = re.compile(r"(^|-)[0-9a-f]{12}$")


class Refused(RuntimeError):
    """Nothing was touched; the sentence says why."""


@dataclass
class Tally:
    readable: int = 0
    sealed: int = 0
    #: the place could not be read: its numbers are not all of it
    unread: bool = False


@dataclass
class Walked:
    """`counts[product][place]`, what failed (one line each) and what the operator should know."""

    counts: dict[str, dict[str, Tally]] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def readable(self) -> int:
        return sum(t.readable for places_ in self.counts.values() for t in places_.values())


def refuse_unless_sealing() -> None:
    """RAISES `Refused` when nothing could be sealed here: before anything is touched."""
    if not sealed.sealing_on():
        raise Refused(f"sealing is switched off here ({sealed.SWITCH_ENV}=off): switch it on "
                      f"first, or nothing can be sealed")
    try:
        # A KEYS FOLDER THAT NEITHER THE WORKER NOR THE PANEL STARTED WITH IS NOT THE WORKER'S. A
        # key made for this run would seal every conversation where the worker cannot read them,
        # and the readable copies would be gone. Asked by the folder's id, which only those two
        # starts make: any other command that talks to the engine makes a key
        now = sealed.state()
        if not now.problem and not (sealed._mark() and now.folder_id):
            raise Refused(f"the keys folder {sealed.keys_dir()} was never used by the worker: "
                          f"start it once, so that it is ready, or give this command the worker's "
                          f"own ({sealed.KEYS_ENV})")
        sealed.derived(b"seal what was written")
    except sealed.SealError as exc:
        raise Refused(f"the installation's key is not available: {exc}") from None
    except OSError as exc:
        raise Refused(f"the keys folder {sealed.keys_dir()} could not be read or written "
                      f"({exc.strerror or type(exc).__name__})") from None


class _Product:
    """One product: its registry projects, its partition and the conversations it knows of."""

    def __init__(self, key: str, projects: list, registry) -> None:
        self.key, self.projects = key, projects
        self.project = projects[0]
        self.where = transcript.partition(self.project, registry=registry)
        self.names: set[str] = set()

    def knows(self, name) -> None:
        if name:
            self.names.add(str(name))

    def candidates(self) -> set[str]:
        out = set(self.names)
        for project in self.projects:
            out |= {project.name, f"techlead:{project.name}"}
        return out


def _products(name: str | None) -> list[_Product]:
    from beeverforge.product.key import product_key
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    everyone = list(registry.all_registered())
    if name is not None and name not in {p.name for p in everyone}:
        raise Refused(f"no project named {name!r}")
    grouped: dict[str, list] = {}
    for project in everyone:
        grouped.setdefault(product_key(project), []).append(project)
    return [_Product(key, projects, registry) for key, projects in sorted(grouped.items())
            if name is None or name in {p.name for p in projects}]


def _sink():
    from beeverforge.observability.registry import deployment_metrics_sink

    return deployment_metrics_sink()


def _stored(name: str, kind: str) -> list[dict]:
    """Every live row of one kind in one partition, as the store keeps it."""
    from beeverforge.observability.metrics import KindScanningSink
    from beeverforge.observability.query import records_of_kind

    sink = _sink()
    if not isinstance(sink, KindScanningSink):
        return records_of_kind(name, kind, limit=10**9)
    out: list[dict] = []
    after = ("", "")
    while got := sink.records_of_kind_after(name, kind, after=after, limit=transcript.PAGE_ROWS):
        out += got
        after = (str(got[-1].get("ts", "")), str(got[-1].get("sk", "")))
    return out


class _Gone(sealed.SealError):
    """The row was deleted since it was read."""


def _same_row(one: dict, other: dict) -> bool:
    return all(str(one.get(n, "")) == str(other.get(n, "")) for n in ("sk", "ts", "role"))


def _as_it_is_now(row: dict) -> dict | None:
    """The row read again, or None: it is no longer there, or a deletion blanked it."""
    from beeverforge.observability.metrics import TicketReadingSink

    sink = _sink()
    project, kind = str(row.get("project") or row.get("pk")), str(row.get("kind", ""))
    ticket = str(row.get("ticket", ""))
    if isinstance(sink, TicketReadingSink):
        rows, before = [], ""
        while page := sink.records_of_ticket(project, kind, ticket, before=before,
                                             limit=transcript.WHOLE_PAGE):
            rows += page
            if any(_same_row(one, row) for one in page) or str(page[0].get("sk", "")) == before:
                break
            before = str(page[0].get("sk", ""))
    else:
        rows = _stored(project, kind)
    found = next((one for one in rows if _same_row(one, row)), None)
    if found is None or (found.get("extra") or {}).get(transcript.ERASED_MARK):
        return None
    return found


@contextlib.contextmanager
def _keyed(scope: str, conversation: str) -> Iterator[None]:
    """A row sealed in here. When it turns out to have been deleted meanwhile, a key made only for
    it goes again: its conversation is gone, and nothing else would delete that key."""
    new = not sealed._key_path(scope, conversation).exists()
    try:
        yield
    except _Gone:
        if new:
            sealed.forget(scope, conversation)
        raise


def _rewrite(row: dict, extra: dict) -> None:
    """One row written again with `extra`, where it is and only if it still says what was read. A
    store that cannot do both in one step is asked just before the write; what is deleted between
    the two is why the worker and the panel are stopped first."""
    sink = _sink()
    project = str(row.get("project") or row.get("pk"))
    in_place = getattr(sink, "rewrite_extra", None)
    if in_place is not None:
        if not in_place(project, str(row["sk"]), was=row.get("extra") or {}, now=extra):
            _refuse_the_changed(row)
        return
    now = _as_it_is_now(row)
    if now is None or (now.get("extra") or {}) != (row.get("extra") or {}):
        _refuse_the_changed(row)
    # the way `transcript.erase` writes a line again: the same key replaces the row
    from beeverforge.observability.metrics import MetricRecord

    if not sink.record(MetricRecord(
            project=project, ticket=str(row.get("ticket", "")), ts=str(row.get("ts", "")),
            kind=str(row.get("kind", "")), role=str(row.get("role", "")),
            expires_at=row.get("expires_at"), extra=extra)):
        raise sealed.SealError("the store did not take the sealed row")


def _refuse_the_changed(row: dict) -> None:
    if _as_it_is_now(row) is None:
        raise _Gone("the row was deleted while it was being sealed")
    raise sealed.SealError("the row changed while it was being sealed")


def _why(exc: Exception) -> str:
    """What failed, in words of ours. An error of somebody else's may quote what it was reading,
    or a path that names a conversation, so of those only the kind is said."""
    if isinstance(exc, TimeoutError):
        return "it is in use now: stop the worker and the panel and run this again"
    if isinstance(exc, sealed.SealError):
        return str(exc)[:200]
    said = exc.strerror if isinstance(exc, OSError) else None
    return f"{type(exc).__name__}: {said}" if said else type(exc).__name__


def _again(scope: str, conversation: str, value: str, place: str) -> str:
    """`value` sealed, and read back before anything readable is replaced by it."""
    made = sealed.seal(scope, conversation, value, place=place)
    if not sealed.is_sealed(made) or sealed.unseal(scope, conversation, made,
                                                   place=place) != value:
        raise sealed.SealError("a sealed value did not read back")
    return made


def _bare(value) -> bool:
    return bool(value) and not sealed.is_sealed(value)


def _each(walked: Walked, place: str, what: str, act: Callable[[], None]) -> None:
    """`act` on one item; a failure leaves it as it is, and is named."""
    try:
        act()
    except Exception as exc:  # noqa: BLE001 - one item never stops the others
        walked.failed.append(f"{place}: {what}: {_why(exc)}")


# ── the metrics store ───────────────────────────────────────────────────────────────────────────

def _lines(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    for page in transcript._stored_pages(p.where, since="", page=transcript.PAGE_ROWS):
        for row in page:
            extra = row.get("extra") or {}
            conversation = str(row.get("ticket", ""))
            p.knows(conversation)
            bare = [n for n in transcript.SEALED_FIELDS if _bare(extra.get(n))]
            if not bare:
                tally.sealed += any(extra.get(n) for n in transcript.SEALED_FIELDS)
                continue
            tally.readable += 1
            if not act:
                continue

            def one(row=row, extra=extra, bare=bare, conversation=conversation) -> None:
                scope = str(extra.get(transcript.PRODUCT_MARK) or p.where.key)
                plain = {n: extra[n].removeprefix(sealed.ESCAPE)
                         if isinstance(extra[n], str) else extra[n] for n in bare}
                with _keyed(scope, conversation):
                    made = transcript._sealed_extra(plain, scope, conversation)
                    opener = sealed.Opener(scope, conversation)
                    for n in bare:
                        back = opener.text(made[n], place=transcript._place(n))
                        if n != "text":
                            back = json.loads(back)
                        if not sealed.is_sealed(made[n]) or back != plain[n]:
                            raise sealed.SealError("a sealed line did not read back")
                    _rewrite(row, {**extra, **made})

            _each(walked, LINES, f"conversation {conversation_digest(conversation)} at "
                                 f"{row.get('ts', '')}", one)


def _summaries(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    fields = (("summary", "summary"), ("notes", "summary.notes"))
    for name in transcript._partitions_of(p.where):
        for row in _stored(name, thread.KIND):
            if not transcript._of_this_product(p.where, name, row):
                continue
            extra = row.get("extra") or {}
            conversation = str(row.get("ticket", ""))
            p.knows(conversation)
            bare = [(n, place) for n, place in fields if _bare(extra.get(n))]
            if not bare:
                tally.sealed += any(extra.get(n) for n, _ in fields)
                continue
            tally.readable += 1
            if not act:
                continue

            def one(row=row, extra=extra, bare=bare, conversation=conversation) -> None:
                scope = str(extra.get(transcript.PRODUCT_MARK) or p.where.key)
                with _keyed(scope, conversation):
                    _rewrite(row, {**extra, **{
                        n: _again(scope, conversation,
                                  str(extra[n]).removeprefix(sealed.ESCAPE), place)
                        for n, place in bare}})

            _each(walked, SUMMARIES, f"conversation {conversation_digest(conversation)}", one)


def _is_proposal(extra: dict) -> bool:
    """A row `product/staging.py` wrote for a proposal waiting for its yes, told from the
    factory's own questions by what that layer alone writes: a token that ends in the proposal's
    print, and a payload its own reader thaws. A row that carries a `scope` was sealed for a
    conversation, which only that layer asks for."""
    from beeverforge.product import staging

    if extra.get("msg_kind") != messages.ASKED:
        return False
    if extra.get("scope"):
        return True
    return bool(_STAGED.search(str(extra.get("token", "")))) \
        and staging._thaw(str(extra.get("payload", ""))) is not None


def _is_card_question(extra: dict) -> bool:
    """A card held on its one question, as versions with the classic conversation wrote it."""
    from beeverforge.product.waiting import QUESTION_TOKEN

    return extra.get("msg_kind") == messages.HELD \
        and str(extra.get("token", "")).startswith(QUESTION_TOKEN) \
        and bool(extra.get("text") or extra.get("payload"))


def _proposals(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    _said_in_rows(p, tally, walked, act, PROPOSALS, _is_proposal)


def _questions(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    _said_in_rows(p, tally, walked, act, QUESTIONS, _is_card_question)


def _said_in_rows(p: _Product, tally: Tally, walked: Walked, act: bool, place_name: str,
                  wanted: Callable[[dict], bool]) -> None:
    """The message rows of one kind that are still the conversation they were said in."""
    from beeverforge.product.staging import DELETED

    #: keys made only for proposals of a conversation that was deleted: forgotten again
    dead: set[tuple[str, str]] = set()
    for project in p.projects:
        rows = _stored(project.name, messages.MESSAGE_KIND)
        deleted = {str((r.get("extra") or {}).get("token", "")) for r in rows
                   if (r.get("extra") or {}).get("answer") == DELETED}
        for row in rows:
            extra = row.get("extra") or {}
            conversation = str(extra.get("channel", ""))
            p.knows(conversation)
            if not wanted(extra):
                continue
            bare = [(n, place) for n, place in messages._SEALED_PLACES if _bare(extra.get(n))]
            if not bare:
                tally.sealed += 1
                continue
            tally.readable += 1
            if not act:
                continue

            gone = str(extra.get("token", "")) in deleted

            def one(row=row, extra=extra, bare=bare, conversation=conversation,
                    project=project, gone=gone) -> None:
                scope = str(extra.get("scope") or "") \
                    or sealed.Opener(project, conversation).scope
                new = not sealed._key_path(scope, conversation).exists()
                with _keyed(scope, conversation):
                    made = {n: _again(scope, conversation,
                                      str(extra[n]).removeprefix(sealed.ESCAPE)
                                      if extra.get("scope") else str(extra[n]), place)
                            for n, place in bare}
                    _rewrite(row, {**extra, **made, "scope": scope})
                if not gone:
                    dead.discard((scope, conversation))
                elif new:
                    dead.add((scope, conversation))

            _each(walked, place_name, f"conversation {conversation_digest(conversation)} at "
                                      f"{row.get('ts', '')}", one)
    for scope, conversation in dead:
        sealed.forget(scope, conversation)


# ── the files under the product's state ─────────────────────────────────────────────────────────

def _each_held(p: _Product, tally: Tally, walked: Walked, act: bool, place: str, held: list,
               seal: Callable) -> None:
    """`held` is (id, conversation, readable) for each thing a store holds words in."""
    for ident, conversation, bare in held:
        p.knows(conversation)
        tally.readable += bare
        tally.sealed += not bare
        if act and bare:
            _each(walked, place, f"{ident} of conversation {conversation_digest(conversation)}",
                  lambda ident=ident: seal(ident))


def _drafts(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    _each_held(p, tally, walked, act, DRAFTS, waiting.words_at_rest(p.project),
               lambda ident: waiting.seal_row(p.project, ident))


def _terms(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    where = places.shelf(p.project)
    if (where / "proposals.jsonl").is_file():
        shelf = desk.Shelf(where, p.project)
        _each_held(p, tally, walked, act, TERMS, shelf.words_at_rest(), shelf.seal_proposal)


def _files(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    by_digest = {attachments._digest(name): name for name in p.candidates()}
    claims = attachments.readable_claims(p.key)
    tally.readable += len(claims)
    for ident, mine in claims if act else ():
        def one(ident=ident, mine=mine) -> None:
            if mine not in by_digest:
                raise sealed.SealError("no conversation this installation knows of claims it, "
                                       "so there is no key to seal it with")
            attachments.seal_claim(p.key, conversation=by_digest[mine], ident=ident)

        _each(walked, FILES, f"file {ident[:16]}", one)
    tally.sealed += attachments.sealed_claims(p.key)


def _home_dirs(p: _Product):
    """Every session home of the product, with whether it is a role's own."""
    shelf = places.shelf(p.project)
    for folder, own in ((shelf / "conversations", False), (shelf / "roles", True)):
        if folder.is_dir():
            for home in sorted(one for one in folder.iterdir() if one.is_dir()):
                yield home, own


def _homes(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    by_stem = {journal_stem(name): name for name in p.candidates()}
    for home, own in _home_dirs(p):
        records = [*sorted((home / "turns").glob("*.jsonl")), home / "filed.jsonl"]
        readable = at_rest.readable_in(home) or news.bare_untold(home) \
            or any(desk.bare_lines(one) for one in records)
        if not readable:
            tally.sealed += (home / at_rest.PACK).is_file()
            continue
        tally.readable += 1
        if not act:
            continue

        def one(home=home, own=own, records=records) -> None:
            name = by_stem.get(home.name)
            if own and home.name.startswith("factory_"):
                name = "factory:"
            elif name is None and not _DIGESTED.search(home.name):
                name = home.name
            if name is None:
                raise sealed.SealError("no conversation this installation knows of has this "
                                       "home, so there is no key to seal it with")
            conversation = at_rest.key_of(name)
            # raises when a turn is answering there now: it packs its own home when it ends
            lock = places.lock_of(home / "turn.lock")
            lock.acquire(timeout=0)
            try:
                for record in records:
                    if desk.bare_lines(record):
                        desk.seal_lines(record, sealing=(p.project, conversation))
                if news.bare_untold(home):
                    news.seal_untold(p.project, conversation, home)
                at_rest.seal_home(p.project, conversation, home)
                if at_rest.readable_in(home):
                    raise sealed.SealError("files of the session are still readable")
            finally:
                lock.release()

        _each(walked, HOMES, f"home {conversation_digest(home.name)}", one)


def _laid(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    """The copies of people's files an earlier version laid into a session's ground and left
    there between two messages. The files themselves are kept with what was sent."""
    homes = {home.name: home for home, _own in _home_dirs(p)}
    for project in p.projects:
        grounds = places._ground_root(project, None)
        for found in sorted(grounds.glob("*/found")):
            if found.is_symlink() or not found.is_dir():
                continue
            count = sum(1 for one in found.rglob("*") if one.is_file())
            tally.readable += count
            if not act or not count:
                continue

            def one(found=found) -> None:
                home = homes.get(found.parent.name)
                lock = places.lock_of(home / "turn.lock") if home else None
                if lock:
                    lock.acquire(timeout=0)
                try:
                    shutil.rmtree(found)
                finally:
                    if lock:
                        lock.release()

            _each(walked, LAID, f"ground {conversation_digest(found.parent.name)}", one)


# ── what search kept ────────────────────────────────────────────────────────────────────────────

def _index(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    index = Index(p.key)
    if not index.path.is_file():
        return
    if act:
        def one() -> None:
            _removed, due = sync.remove_lines(index)
            if due:
                walked.notes.append(f"{p.key}: a reader held the search index, so the bytes of "
                                    f"the removed lines may still be in it: run this again")

        _each(walked, INDEX, p.key, one)
    tally.readable += len(index.groups_as_they_are("turn:"))


def _searches(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    if act and retrieval.words_kept(p.key)[0]:
        _each(walked, SEARCHES, p.key, lambda: retrieval.drop_words(p.key))
    held, without = retrieval.words_kept(p.key)
    tally.readable += held
    tally.sealed += without


def _recall(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    for project in p.projects:
        path = Path(project_memory_dir(project)) / recall.INDEX_FILE
        if act and path.is_file():
            def one(path=path, name=project.name) -> None:
                recall._remove_the_file(name, path)
                if path.is_file():
                    raise sealed.SealError("the file could not be removed")

            _each(walked, RECALL, project.name, one)
        tally.readable += path.is_file()


def _held_cases(path: Path) -> list:
    if not path.is_file():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [case.Case.model_validate(one) for one in raw.get("cases", [])]


def _cases(p: _Product, tally: Tally, walked: Walked, act: bool) -> None:
    for project in p.projects:
        path = case._path(project)
        if path is None:
            continue

        def seal_them(path=path, project=project) -> None:
            bare = [c for c in _held_cases(path) if any(_bare(w) for w in case._words_of(c))]
            if not bare:
                return
            for one in bare:
                if not one.thread:
                    raise sealed.SealError(f"case {one.id} belongs to no conversation, so there "
                                           f"is no key to seal its words with")
                again = case._opened_case(project, case._as_stored(project, one))
                if case._words_of(again) != case._words_of(case._opened_case(project, one)):
                    raise sealed.SealError(f"case {one.id} did not read back")
            case._seal_what_is_readable(project, path)
            if any(_bare(w) for c in _held_cases(path) for w in case._words_of(c)):
                raise sealed.SealError("the file of cases could not be written sealed")

        if act:
            _each(walked, CASES, project.name, seal_them)
        for one in _held_cases(path):
            p.knows(one.thread)
            words = case._words_of(one)
            bare = any(_bare(w) for w in words)
            tally.readable += bare
            tally.sealed += bool(words) and not bare


#: In the order they are walked: the places that name conversations come before those that are
#: only found by a conversation's name.
_WALK = ((LINES, _lines), (SUMMARIES, _summaries), (PROPOSALS, _proposals), (DRAFTS, _drafts),
         (TERMS, _terms), (QUESTIONS, _questions), (CASES, _cases), (FILES, _files),
         (HOMES, _homes), (LAID, _laid), (INDEX, _index), (SEARCHES, _searches),
         (RECALL, _recall))


def walk(name: str | None = None, *, act: bool = False) -> Walked:
    """Count every place of every product, or of the product of project `name`; with `act`, seal
    what is readable first. RAISES `Refused` before anything is touched."""
    if act:
        refuse_unless_sealing()
    walked = Walked()
    products = _products(name)
    if act:
        # rows past their period are not read by anything, so they are deleted and not sealed
        purge = getattr(_sink(), "purge_expired", None)
        if purge is not None:
            purge()
    for p in products:
        tallies = walked.counts[p.key] = {place: Tally() for place in PLACES}
        for place, step in _WALK:
            try:
                step(p, tallies[place], walked, act)
            except Exception as exc:  # noqa: BLE001 - said, and the other places are still walked
                tallies[place].unread = True
                walked.failed.append(f"{place}: {p.key}: could not be read ({_why(exc)})")
    if act:
        _scrub(walked)
    return walked


def _scrub(walked: Walked) -> None:
    sink = _sink()
    scrub = getattr(sink, "scrub", None)
    if scrub is None:
        walked.notes.append(f"the metrics store ({type(sink).__name__}) cannot be scrubbed from "
                            f"here: what its replaced rows held may stay in its own files and "
                            f"backups until it discards them")
    else:
        try:
            done = scrub()
        except Exception as exc:  # noqa: BLE001 - the rows are sealed; the old bytes are said
            done = False
            log.warning("could not scrub the metrics store (%s)", exc)
        if not done:
            walked.notes.append("the metrics store was in use, so the bytes of the replaced rows "
                                "may still be in its files: stop the worker and the panel and "
                                "run this again")
    walked.notes.append("removed and replaced files are not overwritten on the disk; backups, "
                        "disk snapshots and the durable engine keep what they already held")


__all__ = ["PLACES", "Refused", "Tally", "Walked", "refuse_unless_sealing", "walk"]
